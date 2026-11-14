"""Upload ingestion: turn an uploaded byte stream into a media input contract.

``ingest_upload`` reads an untrusted upload from a binary stream, detects its
media type from its leading bytes, enforces the configured size limit,
copies the bytes into a sink the application provides, computes their
SHA-256 digest, and returns an ``ImageInput``, ``VideoInput`` or
``DocumentInput``. The type a client declares, such as a Content-Type
header or file extension, and any length it reports, are never used.

Stream and sink
---------------
The input stream needs only ``read(size)`` returning ``bytes``; it may be
non-seekable. The sink needs ``write(data)`` and ``flush()``. The SDK never
seeks, tells, truncates, rewinds or closes either object, and never takes
ownership of them. It creates no files and uses no storage of its own.

The caller must provide an empty, writable, binary sink positioned at the
intended write location. The SDK writes from the current position and does
not inspect or guarantee the sink's previous contents; ``byte_size`` and
``sha256`` describe only the bytes written by this ingestion operation. The
sink is flushed on success. After any failure the sink's contents are
undefined, and the caller must discard them.

No byte is written until the content has passed the initial checks: it is
not empty, its leading bytes fit the size limit, its media type is detected
and allowed, and its kind is the expected one. A rejected upload of the
wrong type therefore leaves the sink untouched.

Failures
--------
Exceptions from the stream and sink are wrapped, with the original kept as
``__cause__``: OSError from ``read`` becomes ``read_failed``, OSError from
``write`` or ``flush`` becomes ``write_failed``, and ValueError or TypeError
from any of them, as raised by closed or text-mode objects, becomes
``invalid_stream``. Other exceptions, such as RuntimeError or
KeyboardInterrupt, propagate unchanged.

``write`` may accept fewer bytes than it is given. The rest is written again
until the whole chunk is accepted, and a chunk is added to the digest only
after all of it has been written. Each ``write`` must report a plain int from
1 to the number of bytes still to write; any other result is
``invalid_stream``.

Errors caused by an invalid file name, or by a result that fails contract
validation, carry neither the Pydantic error nor the rejected values, not
even as ``__cause__`` or ``__context__``.
Size limit
----------
``limits.max_bytes`` applies from the first byte read, including the bytes
read to detect the media type. Every read asks for at most the remaining
allowance plus one byte, so at most one byte beyond the limit is read before
the upload is rejected, and the bytes that would exceed the limit are never
written.

Security boundary
-----------------
An accepted upload has a likely media type, not a proven one; see
``shapein3d.ingestion.sniff``. Nothing is decoded, validated structurally or
scanned for malware here. Image size and video metadata are left as None.
"""

import hashlib
from collections.abc import Mapping
from types import MappingProxyType
from typing import Protocol

from pydantic import ValidationError as PydanticValidationError

from shapein3d.contracts.media import (
    DocumentInput,
    ImageInput,
    UploadSource,
    UrlSource,
    VideoInput,
)
from shapein3d.contracts.units import MediaKind, MediaSourceKind
from shapein3d.ingestion.errors import IngestionError, IngestionErrorCode
from shapein3d.ingestion.limits import IngestionLimits
from shapein3d.ingestion.sniff import SNIFF_BYTES, detect_media_type


class _ReadableBinary(Protocol):
    """An input stream: ``read(size)`` returns at most size bytes, b"" at the end."""

    def read(self, size: int, /) -> bytes: ...


class _WritableBinary(Protocol):
    """An output sink: ``write(data)`` returns the number of bytes written."""

    def write(self, data: bytes, /) -> int: ...

    def flush(self) -> None: ...


_MediaInputClass = type[ImageInput] | type[VideoInput] | type[DocumentInput]

_KINDS: Mapping[str, tuple[MediaKind, _MediaInputClass]] = MappingProxyType(
    {
        "image": (MediaKind.IMAGE, ImageInput),
        "video": (MediaKind.VIDEO, VideoInput),
        "application": (MediaKind.DOCUMENT, DocumentInput),
    }
)
"""Media kind and contract class for each top-level media type."""


def ingest_upload(
    stream: _ReadableBinary,
    sink: _WritableBinary,
    *,
    limits: IngestionLimits,
    original_filename: str | None = None,
    expected_kind: MediaKind | None = None,
) -> ImageInput | VideoInput | DocumentInput:
    """Ingest an uploaded stream into sink and describe it as a media input.

    See the module documentation for the stream and sink requirements, the
    size limit and the security boundary.

    Args:
        stream: Binary input stream, read until ``read`` returns b"". It
            may be non-seekable. It is not closed.
        sink: Empty writable binary sink, positioned where the content
            should start. It receives exactly the bytes described by the
            result, and is flushed on success. It is not closed.
        limits: Size limit, allowed media types and read size.
        original_filename: File name the client reported. It is untrusted
            display text, stored exactly as given; None stays None.
        expected_kind: Media kind the upload must have, or None to accept
            any allowed kind.

    Returns:
        An ``ImageInput``, ``VideoInput`` or ``DocumentInput`` with an
        ``UploadSource``, the detected ``media_type``, and the ``byte_size``
        and ``sha256`` of the bytes written to sink. Image and video
        metadata fields are None, and ``id`` is generated.

    Raises:
        TypeError: If limits is not an ``IngestionLimits`` or expected_kind
            is not None or a ``MediaKind``.
        IngestionError: If the upload is rejected or the stream or sink does
            not behave as required. Its ``code`` says why. After any
            IngestionError the sink's contents must be discarded.
    """
    _check_arguments(stream, sink, limits, expected_kind)
    try:
        source = UploadSource(
            kind=MediaSourceKind.UPLOAD, original_filename=original_filename
        )
    except PydanticValidationError:
        source = None
    if source is None:
        # Raised outside the except block, so the Pydantic error, which
        # contains the rejected name, is neither the cause nor the context.
        raise IngestionError(IngestionErrorCode.INVALID_FILENAME)
    return _ingest_stream(
        stream, sink, source, limits=limits, expected_kind=expected_kind
    )


def _ingest_stream(
    stream: _ReadableBinary,
    sink: _WritableBinary,
    source: UploadSource | UrlSource,
    *,
    limits: IngestionLimits,
    expected_kind: MediaKind | None,
) -> ImageInput | VideoInput | DocumentInput:
    """Copy stream into sink and return a media input with the given source.

    This is the pipeline behind ``ingest_upload``. It accepts any prepared
    media source, so other ingestion paths can reuse it. The argument checks
    are repeated, so it is safe to call directly.
    """
    _check_arguments(stream, sink, limits, expected_kind)
    max_bytes = limits.max_bytes

    # Read only the bytes needed to detect the type, and never more than one
    # byte beyond the size limit. Nothing is written until the head passes.
    target = min(SNIFF_BYTES, max_bytes + 1)
    head = b""
    while len(head) < target:
        data = _read(stream, target - len(head))
        if not data:
            break
        head += data

    if not head:
        raise IngestionError(IngestionErrorCode.EMPTY_CONTENT)
    if len(head) > max_bytes:
        raise IngestionError(IngestionErrorCode.TOO_LARGE)
    media_type = detect_media_type(head)
    if media_type is None or media_type not in limits.allowed_media_types:
        raise IngestionError(IngestionErrorCode.UNSUPPORTED_MEDIA_TYPE)
    kind, input_class = _KINDS[media_type.split("/", 1)[0]]
    if expected_kind is not None and kind is not expected_kind:
        raise IngestionError(IngestionErrorCode.MEDIA_KIND_MISMATCH)

    digest = hashlib.sha256()
    _write_all(sink, head)
    digest.update(head)
    total = len(head)
    while True:
        data = _read(stream, min(limits.chunk_size, max_bytes - total + 1))
        if not data:
            break
        if total + len(data) > max_bytes:
            raise IngestionError(IngestionErrorCode.TOO_LARGE)
        _write_all(sink, data)
        digest.update(data)
        total += len(data)
    _flush(sink)

    try:
        media = input_class(
            kind=kind,
            source=source,
            media_type=media_type,
            byte_size=total,
            sha256=digest.hexdigest(),
        )
    except PydanticValidationError:
        media = None
    if media is None:
        raise IngestionError(IngestionErrorCode.INVALID_MEDIA_INPUT)
    return media


def _check_arguments(
    stream: object, sink: object, limits: object, expected_kind: object
) -> None:
    """Check argument types, then that stream and sink can be used."""
    if not isinstance(limits, IngestionLimits):
        raise TypeError(f"limits must be IngestionLimits, got {type(limits).__name__}")
    if expected_kind is not None and not isinstance(expected_kind, MediaKind):
        raise TypeError(
            f"expected_kind must be a MediaKind or None, got {type(expected_kind).__name__}"
        )
    if not _usable(stream, ("read",), "readable") or not _usable(
        sink, ("write", "flush"), "writable"
    ):
        raise IngestionError(IngestionErrorCode.INVALID_STREAM)


def _usable(obj: object, methods: tuple[str, ...], capability: str) -> bool:
    """Return whether obj has the methods, is not closed, and does not report
    that it lacks the capability (``readable()`` or ``writable()``)."""
    if not all(callable(getattr(obj, name, None)) for name in methods):
        return False
    try:
        if getattr(obj, "closed", False):
            return False
        check = getattr(obj, capability, None)
        if callable(check) and not check():
            return False
    except ValueError:
        # io objects raise ValueError when asked about a closed file.
        return False
    return True


def _read(stream: _ReadableBinary, size: int) -> bytes:
    """Read at most size bytes from stream.

    OSError from the stream becomes ``read_failed``. ValueError and
    TypeError, as raised by a closed or text-mode stream, become
    ``invalid_stream``, as does a result that is not ``bytes`` or is longer
    than requested. Other exceptions propagate unchanged.
    """
    try:
        data = stream.read(size)
    except OSError as exc:
        raise IngestionError(IngestionErrorCode.READ_FAILED) from exc
    except (ValueError, TypeError) as exc:
        raise IngestionError(IngestionErrorCode.INVALID_STREAM) from exc
    if type(data) is not bytes or len(data) > size:
        raise IngestionError(IngestionErrorCode.INVALID_STREAM)
    return data


def _write_all(sink: _WritableBinary, data: bytes) -> None:
    """Write all of data to sink, retrying after partial writes.

    Each ``write`` must report a plain int from 1 to the number of bytes
    still to write; anything else, including 0, None or a bool, is
    ``invalid_stream``. After a partial write the rest is passed again as a
    ``bytes`` slice, so sinks that accept only ``bytes`` work. OSError from
    the sink becomes ``write_failed``; ValueError and TypeError, as raised
    by a closed or text-mode sink, become ``invalid_stream``. Other
    exceptions propagate unchanged.
    """
    remaining = data
    while remaining:
        try:
            written = sink.write(remaining)
        except OSError as exc:
            raise IngestionError(IngestionErrorCode.WRITE_FAILED) from exc
        except (ValueError, TypeError) as exc:
            raise IngestionError(IngestionErrorCode.INVALID_STREAM) from exc
        if type(written) is not int or not 1 <= written <= len(remaining):
            raise IngestionError(IngestionErrorCode.INVALID_STREAM)
        remaining = remaining[written:]


def _flush(sink: _WritableBinary) -> None:
    """Flush sink, mapping its exceptions as ``_write_all`` does."""
    try:
        sink.flush()
    except OSError as exc:
        raise IngestionError(IngestionErrorCode.WRITE_FAILED) from exc
    except (ValueError, TypeError) as exc:
        raise IngestionError(IngestionErrorCode.INVALID_STREAM) from exc
