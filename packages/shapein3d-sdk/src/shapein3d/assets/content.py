"""Asset content: computing a digest and reading stored bytes with verification.

The application owns storage. It stores an asset's bytes wherever it likes and
supplies an ``AssetReader`` that can fetch them again from the asset's
``AssetMetadata``. This module defines that protocol and ``read_verified_asset``,
the SDK's step that calls the reader and checks what came back, so that no bytes
are used before they are known to be the content the metadata describes. The SDK
never opens a file, a stream or a connection, has no storage implementation and
keeps no state. ``ShapeIn3DConfig.storage_dir`` is not used by any asset
contract or function.

Verification
------------
``read_verified_asset(metadata, reader)`` works in this order and stops at the
first problem. The code of each ``AssetError`` is given in brackets:

1. Arguments of the wrong type raise ``TypeError``. ``metadata`` must be a valid
   ``AssetMetadata`` (an instance changed without validation is a ``TypeError``),
   ``reader`` must have a callable ``read`` attribute (a ``Mock`` and a reader
   that provides ``read`` through ``__getattr__`` are accepted, so
   ``isinstance(reader, AssetReader)`` is not used) and ``max_bytes`` must be
   None or an ``int`` of at least 1.
2. When ``max_bytes`` is given, the declared ``byte_size`` must not be larger
   [``asset_too_large``]. This is checked before the reader is called, so
   storage is not touched for an asset the caller would refuse.
3. The reader is called once, as ``reader.read(metadata, metadata.byte_size)``.
   ``metadata`` is the revalidated ``AssetMetadata``: equal to the input, but not
   necessarily the same object. Anything the reader raises propagates unchanged.
4. The result must be exactly ``bytes``; anything else is a ``TypeError``.
5. The result must have exactly ``metadata.byte_size`` bytes
   [``asset_integrity_mismatch``]. A longer result is rejected before it is
   hashed.
6. The SHA-256 of the result must equal ``metadata.digest.value``
   [``asset_integrity_mismatch``].

The verified bytes are returned unchanged. Errors are raised with fixed messages,
without a cause and without a context.

Current implementation decisions (not architecture requirements)
-----------------------------------------------------------------
- The reader limit passed to ``read`` is the declared ``byte_size``, which the
  reader may read plus one byte to see that a stored object is longer. The SDK
  rejects every result of a different length.
- Two codes exist, ``asset_too_large`` and ``asset_integrity_mismatch``.
- The size limit is optional. An application that accepts metadata from an
  untrusted source should set ``max_bytes``, because the declared size decides
  how much the reader is asked to return.
"""

import hashlib
from typing import Protocol, runtime_checkable

from pydantic import ValidationError

from shapein3d.assets.errors import AssetError, AssetErrorCode
from shapein3d.contracts import AssetMetadata, ContentDigest


def compute_content_digest(data: bytes) -> ContentDigest:
    """Return the SHA-256 ``ContentDigest`` of ``data``.

    The result is deterministic: equal bytes always give an equal digest.

    Args:
        data: The content. Must be exactly ``bytes``; ``bytearray``, ``memoryview``
            and text are rejected rather than converted.

    Raises:
        TypeError: If ``data`` is not ``bytes``.
    """
    if type(data) is not bytes:
        raise TypeError(f"data must be bytes, got {type(data).__name__}")
    return ContentDigest(algorithm="sha256", value=hashlib.sha256(data).hexdigest())


@runtime_checkable
class AssetReader(Protocol):
    """Anything that returns the stored bytes of an asset.

    The application implements it and owns the storage behind it. ``read`` takes
    the ``AssetMetadata`` of the content to fetch and a byte limit, both by
    position, and returns the stored bytes. It is synchronous and has no other
    methods. For example::

        class StoredAssets:
            def read(self, metadata, max_bytes, /):
                return storage.read(metadata.digest.value, limit=max_bytes + 1)

    ``max_bytes`` is the metadata's declared ``byte_size``. The reader should
    return at most ``max_bytes + 1`` bytes, so that an object longer than declared
    shows up as longer without being read in full. The SDK rejects any result
    that is not exactly ``byte_size`` bytes. The reader must not rely on object
    identity of ``metadata`` and, if shared across worker threads, must be
    thread-safe; the SDK keeps no state.
    """

    def read(self, metadata: AssetMetadata, max_bytes: int, /) -> bytes:
        """Return the stored bytes described by ``metadata``, at most ``max_bytes + 1`` of them."""
        ...


def read_verified_asset(
    metadata: AssetMetadata, reader: AssetReader, /, *, max_bytes: int | None = None
) -> bytes:
    """Read an asset's bytes through ``reader`` and verify them against ``metadata``.

    See the module documentation for every step and the error codes.

    Args:
        metadata: The description of the content to read.
        reader: The application's reader for the stored bytes.
        max_bytes: A size limit, or None for none. An asset whose declared size is
            above it is refused without calling the reader.

    Returns:
        The bytes, unchanged, whose length and SHA-256 match ``metadata``.

    Raises:
        AssetError: ``asset_too_large`` or ``asset_integrity_mismatch``. The error
            has a fixed message and neither a cause nor a context.
        TypeError: If an argument has the wrong type, or the reader returned
            something other than ``bytes``.
        ValueError: If ``max_bytes`` is below 1.

    Exceptions raised by ``reader`` propagate unchanged.
    """
    if not isinstance(metadata, AssetMetadata):
        raise TypeError(f"metadata must be an AssetMetadata, got {type(metadata).__name__}")
    checked: AssetMetadata | None = None
    try:
        checked = AssetMetadata.model_validate(metadata)
    except ValidationError:
        # Raised after this block: a validation error repeats the input values.
        pass
    if checked is None:
        raise TypeError("metadata does not satisfy the AssetMetadata contract")
    if not callable(getattr(reader, "read", None)):
        raise TypeError("reader must have a callable read method")
    if max_bytes is not None:
        if type(max_bytes) is not int:
            raise TypeError(f"max_bytes must be an int or None, got {type(max_bytes).__name__}")
        if max_bytes < 1:
            raise ValueError("max_bytes must be at least 1")

    if max_bytes is not None and checked.byte_size > max_bytes:
        raise AssetError(AssetErrorCode.ASSET_TOO_LARGE)

    data = reader.read(checked, checked.byte_size)

    if type(data) is not bytes:
        raise TypeError(f"reader must return bytes, got {type(data).__name__}")
    if len(data) != checked.byte_size:
        raise AssetError(AssetErrorCode.ASSET_INTEGRITY_MISMATCH)
    if hashlib.sha256(data).hexdigest() != checked.digest.value:
        raise AssetError(AssetErrorCode.ASSET_INTEGRITY_MISMATCH)
    return data
