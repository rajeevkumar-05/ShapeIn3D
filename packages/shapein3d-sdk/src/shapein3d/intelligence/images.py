"""Image preparation: the boundary between an uploaded image and what a model sees.

A provider is never given the uploaded file. It is given a rendition: a PNG
derived from the upload by one fixed policy and described by an
``ImageRendition`` (see ``shapein3d.contracts.operations``). This module holds
the types at that boundary:

- ``ImageLimits``: the size limits an image must meet before it is decoded.
- ``PreparedImage``: the PNG bytes of one rendition and the ``ImageRendition``
  that describes them.
- ``ImagePreparer``: the synchronous protocol for anything that turns an
  ``ImageInput`` and its bytes into a ``PreparedImage``.
- ``prepare_image``: the SDK's own preparation, with Pillow, in this process.

Applications may supply their own ``ImagePreparer``, for example one that runs
Pillow in an isolated worker process, which Pillow's security handbook
recommends for untrusted images. The SDK provides no worker infrastructure:
``prepare_image`` decodes in the calling process, and its limits reduce the
risk of a malicious image but do not isolate the process from a vulnerability
in a native decoder.

Pillow
------
Pillow is optional. It is installed with the ``images`` extra
(``pip install "shapein3d-sdk[images]"``) and may be imported only inside
functions of this module, never at module level, so importing ``shapein3d``,
``shapein3d.intelligence`` or this module never imports Pillow. The import
boundary tests enforce both rules.

``prepare_image`` needs a final release of Pillow 13 (``>=13.0.0,<14.0.0``, as
pyproject.toml declares). ``PIL.__version__`` must be a canonical PEP 440
version whose first release number is 13; a post-release (``13.0.0.post1``)
and a local label (``13.0.0+build.1``) are accepted. Anything else is
``image_support_unavailable``: a missing Pillow, an older or newer one, any
pre-release or development release (``13.0.0rc1``, ``13.1.0.dev0``,
``14.0.0.dev0``), an epoch, and every non-canonical spelling (``v13.0.0``,
``13.0.0-1``, ``13.0.0post1``, surrounding spaces). Pillow's own version
strings are canonical, so a non-canonical one means a modified build.

Pillow must also provide what the image needs (the capability matrix). The
output is always PNG, so Pillow's zlib encoder (``features.check_codec("zlib")``)
is needed for every input. The input needs the decoder of the format that
``media_type`` selects: JPEG needs ``PIL.Image.core.jpeg_decoder``, PNG needs
``PIL.Image.core.zip_decoder`` and WebP needs ``features.check_module("webp")``.
Pillow 13 has no public check for decoders, so the two decoder attributes are
read from ``PIL.Image.core``; nothing in Pillow is changed. Capabilities that
the selected format does not need are not checked, so a Pillow without WebP
support still prepares JPEG and PNG. When a required capability is missing, or
checking it fails, preparation raises ``image_support_unavailable`` before any
decoder is built. The matrix was verified against Pillow 13.0.0 and must be
checked again whenever the supported Pillow range changes.

Preparation
-----------
``prepare_image(media, data)`` works in this order, and stops at the first
problem with an ``IntelligenceError`` whose code is given in brackets:

1. Arguments of the wrong type raise ``TypeError``: they are programming
   errors, not image problems.
2. ``data`` must not be longer than ``ImageLimits.max_bytes``
   [``image_too_large``]. This is checked first, before the bytes are hashed.
3. ``media`` must give ``media_type``, ``byte_size`` and ``sha256``
   [``image_unverified``], and ``data`` must have exactly that length and
   digest [``image_integrity_mismatch``].
4. ``media_type`` must be ``image/jpeg``, ``image/png`` or ``image/webp``
   [``unsupported_image_format``].
5. Pillow must be a supported release with the capabilities described above
   [``image_support_unavailable``].
6. ``PIL.ImageFile.LOAD_TRUNCATED_IMAGES`` must be false, and
   ``PIL.Image.MAX_IMAGE_PIXELS`` must be valid [``image_settings_unsafe``];
   see "Pillow's global settings and warnings". Steps 5 and 6 do not depend on
   the image, so they come before every check that does: an unsafe setting is
   reported whatever the image's size.
7. For WebP data, the canvas size is read from the file header and checked
   against the limits before any Pillow plugin is built on the file, because
   Pillow's WebP decoder allocates the whole canvas when it is built
   [``image_too_large``]. A WebP header whose size cannot be read is rejected
   [``image_decode_failed``].
8. The format is detected from the first bytes: ``FF D8 FF`` is JPEG, the PNG
   signature is PNG and ``RIFF....WEBP`` is WebP. Data with none of these is
   rejected [``image_decode_failed``]. Exactly one Pillow plugin, the one for
   the detected format, is then built on the data; ``Image.open`` is never
   used, so no other decoder ever parses the data. A PNG is first checked by
   the SDK's own scanner (see "PNG input"), whose verdict is applied in step 9.
9. Still before any pixel is decoded: the image's pixel count must not exceed
   ``MAX_IMAGE_PIXELS`` [``image_too_large``] (for WebP this is also checked
   against the header's canvas before the plugin is built); for WebP, Pillow's
   size must equal the canvas size the SDK read [``image_decode_failed``];
   the image must have exactly one frame [``image_multi_frame``]; Pillow's
   format must be one of the three [``unsupported_image_format``] and must
   match ``media_type`` [``image_format_mismatch``]; the width and height
   must be positive [``image_decode_failed``] and within ``max_side`` and
   ``max_pixels`` [``image_too_large``]; and a PNG must pass the scanner and
   the transparency rules [``image_decode_failed``].
10. The pixels are decoded. Data that fails to decode is reported as
    [``image_decode_failed``]. For PNG this is reliable, because every chunk
    and checksum before the image data is checked. For lossy JPEG and WebP,
    corruption detection is best-effort: some damaged payloads still decode
    without error and give a damaged rendition.
11. The fixed rendition policy ``oriented-png-rgb-white-v1`` is applied: the
    EXIF orientation is applied; an image with transparency is converted to
    RGBA and composited over opaque white (255, 255, 255); any other image is
    converted to RGB; a new image is built from the raw RGB pixels, so no
    metadata, palette or ICC profile is carried over; and that image is saved
    as a PNG with only the IHDR, IDAT and IEND chunks. The image is never
    resized, and no color management is applied.
12. When ``media.image_size`` is known, it must equal the size of the result
    [``image_integrity_mismatch``], because a rendition's size must match its
    media input (AnalysisResult rule A10).

The result is the PNG bytes and the ``ImageRendition`` that describes them.
The same input bytes always give the same PNG bytes with the same Pillow and
zlib versions; different versions may encode the same pixels differently.

PNG input
---------
Pillow tolerates some malformed PNG structure, mostly in chunks after the
image data, so the SDK scans every PNG itself first. The scan reads the chunk
headers from the signature to the first IEND, in one pass over the bytes. It
never decompresses image data and copies no chunk body, so its extra memory is
constant, and its time is linear in ``len(data)``, which ``max_bytes`` bounds.
There is no limit on the number of chunks. The scan rejects
[``image_decode_failed``]:

- a chunk that is truncated, or whose length is above 2**31 - 1 or runs past
  the data, and data that ends before IEND;
- a chunk type that is not four ASCII letters;
- an IHDR that is not the first chunk, has a length other than 13, appears
  twice, or has a bad checksum, and a bad checksum in PLTE or tRNS;
- an IEND with a non-zero length (its checksum is not checked, and anything
  after an empty IEND is ignored, as Pillow ignores it);
- no IDAT;
- a PLTE in the wrong place or form: more than one; after tRNS or after the
  first IDAT; a length that is zero, not a multiple of 3 or above 768 (256
  entries); any PLTE in a greyscale image (colour types 0 and 4) or an
  invalid colour type; a palette image (colour type 3) without PLTE or with
  more entries than its bit depth can index. A truecolour image (colour types
  2 and 6) may carry a suggested palette of 1 to 256 entries, as the PNG
  specification allows;
- a tRNS that appears twice, after the first IDAT, or with more than 256
  bytes.

Checksums of IDAT and of other chunks are left to Pillow, which checks the
chunks before the image data.

Transparency
------------
Pillow 13.0.0 applies some forms of PNG tRNS transparency incorrectly or not
at all. The SDK accepts tRNS only in the forms that were verified to be
applied pixel-correctly, and rejects every other form [``image_decode_failed``]
before the pixels are decoded:

- greyscale at bit depth 1, with a 2-byte key of 0 or 1;
- greyscale at bit depth 8, with a 2-byte key of at most 255;
- RGB at bit depth 8, with a 6-byte key whose samples are at most 255;
- a palette at bit depth 1, 2, 4 or 8, with a tRNS after PLTE of 1 to as many
  bytes as the palette has entries.

Greyscale at bit depths 2, 4 and 16, RGB at bit depth 16, and tRNS in the
alpha colour types 4 and 6 are rejected. This allow-list was verified against
Pillow 13.0.0 and must be checked again whenever the supported Pillow range
changes. The SDK's scanner decides; what Pillow reports is only cross-checked
against it, after the header is read and again after decoding.

``alpha_composited`` is true when at least one pixel had alpha below 255
before it was composited: an alpha channel with such a value, a palette entry
below 255 that a pixel uses, or a transparent colour that a pixel matches. It
is false when every pixel is opaque, even if the image has an alpha channel or
transparency data that no pixel uses. The rendition's pixels are the same
either way.

Orientation
-----------
The orientation is read with Pillow's ``getexif()``, which also falls back to
an XMP ``tiff:Orientation`` value, as ``PIL.ImageOps.exif_transpose`` does.
Only a plain integer from 1 to 8 is used. A missing, malformed or out-of-range
value, a value of another type (such as a RATIONAL 6/1, which Pillow reads as
a number equal to 6), or EXIF data that cannot be parsed, counts as 1, which
means no change. The value is recorded in the rendition as
``exif_orientation``. Orientations 5 to 8 swap the width and the height.

Pillow's global settings and warnings
-------------------------------------
The SDK reads ``PIL.Image.MAX_IMAGE_PIXELS`` and
``PIL.ImageFile.LOAD_TRUNCATED_IMAGES`` but never changes them, never changes
``warnings.filters`` or any other process-wide setting, and installs no
warning handler.

- ``LOAD_TRUNCATED_IMAGES`` makes Pillow accept truncated files silently, and
  it cannot be overridden per image, so preparation refuses to run while it
  is true [``image_settings_unsafe``].
- ``MAX_IMAGE_PIXELS`` (M) must be ``None`` or a plain ``int`` of at least 1.
  Any other value (a float, including a finite one such as ``1000.0``, NaN or
  infinity; a boolean; an ``int`` subclass; zero or a negative number; or any
  other type) is [``image_settings_unsafe``], whatever the image's size.
- Any image with more pixels than a valid M is [``image_too_large``], whatever
  the warning filters are. The pixel count is computed as Pillow computes it.
  Pillow's own check, which would warn between M and twice M and decide the
  outcome by the process's warning filters, is not used: the SDK builds the
  plugin directly, so no ``DecompressionBombWarning`` is emitted. A
  ``DecompressionBombError`` or ``DecompressionBombWarning`` that Pillow still
  raises is reported as ``image_too_large``.
- ``None`` disables only Pillow's threshold. The SDK's own limits are checked
  on every image, whatever the globals are.

Both globals are read once, at the start of each call. Another thread can
change either of them while an image is being decoded; the SDK provides no
isolation between threads.

Pillow may emit other ``UserWarning`` warnings while it reads an image, for
example about malformed EXIF or TIFF metadata, a malformed multi-picture JPEG,
an APNG, or a WebP module that cannot be loaded. They go through the
application's warning filters like any other warning; the SDK does not
suppress, filter or record them.

Limitations
-----------
Pillow 13.0.0 clips 16-bit greyscale samples to 255 when it converts them to
RGB, instead of scaling them, and reduces 16-bit RGB samples to their high
byte. A 16-bit PNG can therefore lose tonal detail in its rendition. This is
documented, not corrected: the SDK applies no color management.
"""

import hashlib
import io
import re
import struct
import zlib
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, NamedTuple, Protocol, Self, runtime_checkable

from pydantic import ConfigDict, Field, ValidationError, field_validator, model_validator

from shapein3d.contracts import ContractModel, ImageInput, ImageRendition, ImageSize
from shapein3d.core.exceptions import ConfigurationError
from shapein3d.intelligence.errors import IntelligenceError, IntelligenceErrorCode

PILLOW_DEFAULT_MAX_IMAGE_PIXELS = 89_478_485
"""Pillow 13's documented default for ``PIL.Image.MAX_IMAGE_PIXELS``.

Pillow warns when an image has more pixels than this and refuses one with
more than twice as many. ``ImageLimits.max_pixels`` may not exceed it, so an
SDK limit can never be looser than Pillow's own default. The value is fixed
here on purpose: ``PIL.Image.MAX_IMAGE_PIXELS`` is a mutable global that an
application or another library can change at run time. ``ImageLimits`` never
reads the global. ``prepare_image`` reads it at call time, as one more limit,
and never changes it.
"""

DEFAULT_MAX_BYTES = 25 * 1024 * 1024
"""Default largest encoded image accepted for preparation: 25 MiB."""

DEFAULT_MAX_PIXELS = 40_000_000
"""Default largest image accepted for preparation, in pixels (width times height).

This is below Pillow's default of 89,478,485 on purpose. Pillow's limit only
guards against decompression bombs. These are estimates, not measurements: at
that size one decoded copy is 89,478,485 x 3 bytes (about 256 MiB) as 8-bit RGB
and x 4 bytes (about 341 MiB) as RGBA, and preparation makes further copies for
orientation, compositing and PNG encoding. At 40 megapixels one copy is
40,000,000 x 3 bytes (about 114 MiB) as RGB and x 4 bytes (about 153 MiB) as
RGBA, less than half. An application that needs larger images may raise the
limit, up to Pillow's default.
"""

DEFAULT_MAX_SIDE = 12_000
"""Default largest width or height accepted for preparation, in pixels.

The pixel limit alone allows extreme shapes, such as an image 40,000,000 pixels
wide and 1 pixel high. The side limit rejects them.
"""

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_MAX_CHUNK_LENGTH = 2**31 - 1
"""The largest chunk length the PNG specification allows."""


@dataclass(frozen=True, kw_only=True)
class ImageLimits:
    """Limits an image must meet before it is decoded for preparation.

    Instances are immutable and are validated when created. Invalid values
    raise ``ConfigurationError``: limits are configuration chosen by the
    application, not untrusted input. Fields are keyword-only, so two limits
    cannot be swapped by position, and an unknown keyword raises ``TypeError``.
    An application may choose stricter limits than the defaults.

    Attributes:
        max_bytes: Largest encoded image, in bytes. 25 MiB by default. Must be
            a positive ``int``; booleans and floats are rejected.
        max_pixels: Largest image, as width times height after orientation.
            40,000,000 by default. Must be a positive ``int`` and at most
            ``PILLOW_DEFAULT_MAX_IMAGE_PIXELS`` (89,478,485).
        max_side: Largest width or height, in pixels. 12,000 by default. Must be
            a positive ``int``.
    """

    max_bytes: int = DEFAULT_MAX_BYTES
    max_pixels: int = DEFAULT_MAX_PIXELS
    max_side: int = DEFAULT_MAX_SIDE

    def __post_init__(self) -> None:
        _require_positive_int("max_bytes", self.max_bytes)
        _require_positive_int("max_pixels", self.max_pixels)
        _require_positive_int("max_side", self.max_side)
        if self.max_pixels > PILLOW_DEFAULT_MAX_IMAGE_PIXELS:
            raise ConfigurationError(
                f"max_pixels must be at most {PILLOW_DEFAULT_MAX_IMAGE_PIXELS:,}, "
                f"Pillow's default decompression-bomb limit; got {self.max_pixels:,}"
            )


def _require_positive_int(name: str, value: object) -> None:
    """Raise ConfigurationError unless value is a plain positive int."""
    if type(value) is not int:
        raise ConfigurationError(f"{name} must be an int, got {type(value).__name__}")
    if value <= 0:
        raise ConfigurationError(f"{name} must be positive, got {value}")


_MSG_SIGNATURE = "data must be a PNG image"
_MSG_STRUCTURE = "data must be a complete PNG with valid chunk lengths and checksums"
_MSG_LAYOUT = "data must hold only a PNG header and image data, in that order"
_MSG_END = "data must finish with one empty end marker and nothing after it"
_MSG_PIXEL_FORMAT = (
    "data must be a truecolour PNG with eight bits per channel and standard compression and filtering"
)
_MSG_SIZE = "the PNG size does not equal rendition.size"
_MSG_DIGEST = "the SHA-256 of data does not equal rendition.sha256"


class PreparedImage(ContractModel):
    """The PNG bytes of one rendition and the ``ImageRendition`` describing them.

    ``data`` must be a PNG in the form the rendition policy produces, and it is
    checked without decoding the image: the PNG signature; IHDR first, once,
    with bit depth 8, colour type 2 (RGB), compression method 0 and filter
    method 0 (any interlace method); one or more IDAT chunks; one empty IEND
    last, with nothing after it; no other chunk types; every chunk length
    within the data and every chunk checksum valid. The IHDR width and height
    must equal ``rendition.size``, and the SHA-256 of ``data`` must equal
    ``rendition.sha256``. ``data`` accepts ``bytes`` or ``bytearray``; a
    ``bytearray`` is copied into immutable ``bytes``.

    Validation messages are fixed text: they never repeat dimensions, digests,
    chunk names, lengths, offsets or checksums from the data. The bytes never
    appear in ``repr``, in the text of a validation error or in serialized
    output, so a ``PreparedImage`` cannot be rebuilt from its serialized form;
    store the rendition, not the image. ``ValidationError.errors()`` still
    lists rejected inputs unless it is called with ``include_input=False``.
    """

    model_config = ConfigDict(hide_input_in_errors=True)

    data: bytes = Field(
        min_length=1,
        repr=False,
        exclude=True,
        description=(
            "The PNG bytes of the rendition. Never shown in repr, error text or "
            "serialized output."
        ),
    )
    rendition: ImageRendition = Field(
        description="The rendition the bytes are; its sha256 is the digest of data."
    )

    @field_validator("data", mode="before")
    @classmethod
    def _require_bytes(cls, value: Any) -> Any:
        # bytes() copies a bytearray into immutable bytes. Pydantic would
        # otherwise encode text, so anything else is rejected here.
        if isinstance(value, bytes):
            return value
        if isinstance(value, bytearray):
            return bytes(value)
        raise ValueError("data must be bytes or bytearray")

    @model_validator(mode="after")
    def _check_bytes_match_rendition(self) -> Self:
        problem = _policy_png_problem(self.data, self.rendition.size, self.rendition.sha256)
        if problem is not None:
            raise ValueError(problem)
        return self


def _policy_png_problem(data: bytes, size: ImageSize, sha256: str) -> str | None:
    """The fixed message for the first way ``data`` breaks the policy PNG form, or None."""
    if not data.startswith(_PNG_SIGNATURE):
        return _MSG_SIGNATURE
    total = len(data)
    pos = len(_PNG_SIGNATURE)
    header: tuple[int, int] | None = None
    idat_count = 0
    ended = False
    with memoryview(data) as view:
        while pos < total:
            if ended:
                return _MSG_END  # bytes after IEND, including a second IEND
            if total - pos < 12:
                return _MSG_STRUCTURE
            (length,) = struct.unpack_from(">I", data, pos)
            if length > _MAX_CHUNK_LENGTH or length > total - pos - 12:
                return _MSG_STRUCTURE
            (crc,) = struct.unpack_from(">I", data, pos + 8 + length)
            if zlib.crc32(view[pos + 4 : pos + 8 + length]) != crc:
                return _MSG_STRUCTURE
            kind = data[pos + 4 : pos + 8]
            if header is None:
                if kind != b"IHDR" or length != 13:
                    return _MSG_LAYOUT
                width, height, depth, colour, compression, method = struct.unpack_from(">IIBBBB", data, pos + 8)
                if (depth, colour, compression, method) != (8, 2, 0, 0):
                    return _MSG_PIXEL_FORMAT
                header = (width, height)
            elif kind == b"IDAT":
                idat_count += 1
            elif kind == b"IEND":
                if length != 0:
                    return _MSG_END
                ended = True
            else:
                return _MSG_LAYOUT  # a second IHDR or any other chunk type
            pos += 12 + length
    if header is None or idat_count == 0:
        return _MSG_LAYOUT
    if not ended:
        return _MSG_END
    if header != (size.width_px, size.height_px):
        return _MSG_SIZE
    if hashlib.sha256(data).hexdigest() != sha256:
        return _MSG_DIGEST
    return None


@runtime_checkable
class ImagePreparer(Protocol):
    """Anything that prepares an image for a provider.

    ``prepare`` takes the ``ImageInput`` that describes an upload and the
    upload's bytes, both by position, and returns the ``PreparedImage`` a
    provider is given. It is synchronous and has no other methods: no
    lifecycle, storage, network or provider calls.

    ``isinstance(x, ImagePreparer)`` checks only that ``x`` has a callable
    ``prepare``; it cannot check the signature.
    """

    def prepare(self, media: ImageInput, data: bytes, /) -> PreparedImage:
        """Prepare ``data``, the bytes of the image ``media`` describes."""
        ...


# --- prepare_image ------------------------------------------------------------

_RENDITION_POLICY = "oriented-png-rgb-white-v1"
"""The one rendition policy, as recorded in ``ImageRendition.policy``."""

_PILLOW_FORMATS = ("JPEG", "PNG", "WEBP")
"""The only Pillow formats a decoded image may report."""

_FORMAT_BY_MEDIA_TYPE = MappingProxyType(
    {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
)
"""The Pillow format each supported media type must decode as."""

_FACTORY_BY_FORMAT = MappingProxyType(
    {
        "JPEG": ("JpegImagePlugin", "jpeg_factory"),
        "PNG": ("PngImagePlugin", "PngImageFile"),
        "WEBP": ("WebPImagePlugin", "WebPImageFile"),
    }
)
"""The Pillow plugin module and constructor for each detected format.

``jpeg_factory`` is what ``Image.open`` uses for JPEG; it returns an
``MpoImageFile`` for a multi-picture file, which is then rejected as
multi-frame.
"""

_DECODER_ATTRIBUTE = MappingProxyType({"JPEG": "jpeg_decoder", "PNG": "zip_decoder"})
"""The ``PIL.Image.core`` attribute each format's decoder needs. WebP uses
``features.check_module("webp")`` instead."""

_PILLOW_VERSION = re.compile(
    r"(?:(?P<epoch>[1-9][0-9]*)!)?"
    r"(?P<release>(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*))*)"
    r"(?P<pre>(?:a|b|rc)(?:0|[1-9][0-9]*))?"
    r"(?P<post>\.post(?:0|[1-9][0-9]*))?"
    r"(?P<dev>\.dev(?:0|[1-9][0-9]*))?"
    r"(?:\+(?P<local>[a-z0-9]+(?:\.[a-z0-9]+)*))?"
)
"""A canonical PEP 440 version (Appendix B form) with an optional local label.

Only ASCII digits are matched, and the whole string must match."""

_MISSING = object()
"""Stands for a ``MAX_IMAGE_PIXELS`` attribute that does not exist."""

_EXIF_ORIENTATION = 0x0112
_WHITE = (255, 255, 255, 255)
_PNG_COMPRESS_LEVEL = 6
"""zlib level for the output PNG, fixed so the output does not depend on Pillow's default."""

_TRANSPOSE_BY_ORIENTATION = MappingProxyType(
    {
        2: "FLIP_LEFT_RIGHT",
        3: "ROTATE_180",
        4: "FLIP_TOP_BOTTOM",
        5: "TRANSPOSE",
        6: "ROTATE_270",
        7: "TRANSVERSE",
        8: "ROTATE_90",
    }
)
"""``PIL.Image.Transpose`` member for each EXIF orientation, as in ``ImageOps.exif_transpose``."""

_TRNS_ALLOWED = frozenset({(0, 1), (0, 8), (2, 8), (3, 1), (3, 2), (3, 4), (3, 8)})
"""(colour type, bit depth) pairs whose tRNS Pillow 13.0.0 applies pixel-correctly.

Verified against Pillow 13.0.0 only. Check again, by running the transparency
tests, whenever the supported Pillow range changes."""

_PLTE_OPTIONAL = frozenset({2, 6})
"""Colour types that may carry a suggested palette of 1 to 256 entries."""

_PLTE_REQUIRED = frozenset({3})
"""Colour types that need a palette of 1 to 256 entries and at most 2**depth.

A PLTE in any other colour type (0, 4 and invalid values) is rejected."""

_MAX_PLTE_LENGTH = 768
_MAX_TRNS_LENGTH = 256

_Code = IntelligenceErrorCode


@dataclass(frozen=True)
class _Pillow:
    """The Pillow modules preparation uses, imported once per call."""

    Image: Any
    ImageFile: Any
    features: Any
    JpegImagePlugin: Any
    PngImagePlugin: Any
    WebPImagePlugin: Any
    bomb: tuple[type[Exception], ...]


class _Header(NamedTuple):
    """What a plugin read from the header, before any pixel is decoded."""

    format: object
    size: object
    n_frames: object
    is_animated: object


class _PngScan(NamedTuple):
    """What the input-PNG scanner found in a structurally valid PNG."""

    width: int
    height: int
    depth: int
    colour: int
    plte_entries: int | None
    trns: tuple[int, int] | None
    """Offset and length of the tRNS body, or None."""


def prepare_image(
    media: ImageInput, data: bytes, /, *, limits: ImageLimits | None = None
) -> PreparedImage:
    """Prepare an uploaded image for a provider, in this process, with Pillow.

    ``media`` describes the upload and ``data`` is its bytes. ``limits``
    defaults to ``ImageLimits()``. See the module documentation for every step,
    the rendition policy and the error codes.

    Args:
        media: The image's media input, with ``media_type``, ``byte_size`` and
            ``sha256`` set by ingestion.
        data: The uploaded bytes. Must be ``bytes``.
        limits: The limits to enforce, or None for the defaults.

    Returns:
        The PNG bytes of the rendition and the ``ImageRendition`` that describes
        them.

    Raises:
        IntelligenceError: If the image cannot be prepared; see the module
            documentation for the codes. The error has a fixed message and
            neither a cause nor a context.
        TypeError: If ``media`` is not a valid ``ImageInput``, ``data`` is not
            ``bytes``, or ``limits`` is not an ``ImageLimits``.
    """
    if not isinstance(media, ImageInput):
        raise TypeError(f"media must be an ImageInput, got {type(media).__name__}")
    if type(data) is not bytes:
        raise TypeError(f"data must be bytes, got {type(data).__name__}")
    if limits is None:
        limits = ImageLimits()
    elif not isinstance(limits, ImageLimits):
        raise TypeError(f"limits must be an ImageLimits, got {type(limits).__name__}")
    media = _revalidated(media)

    if len(data) > limits.max_bytes:
        raise IntelligenceError(_Code.IMAGE_TOO_LARGE)
    if media.media_type is None or media.byte_size is None or media.sha256 is None:
        raise IntelligenceError(_Code.IMAGE_UNVERIFIED)
    if len(data) != media.byte_size or hashlib.sha256(data).hexdigest() != media.sha256:
        raise IntelligenceError(_Code.IMAGE_INTEGRITY_MISMATCH)
    expected_format = _FORMAT_BY_MEDIA_TYPE.get(media.media_type)
    if expected_format is None:
        raise IntelligenceError(_Code.UNSUPPORTED_IMAGE_FORMAT)

    pillow = _import_pillow()
    if pillow is None or not _capabilities_present(pillow, expected_format):
        raise IntelligenceError(_Code.IMAGE_SUPPORT_UNAVAILABLE)
    if pillow.ImageFile.LOAD_TRUNCATED_IMAGES:
        raise IntelligenceError(_Code.IMAGE_SETTINGS_UNSAFE)
    # Read once, so the validity check and every comparison see the same value.
    max_image_pixels = getattr(pillow.Image, "MAX_IMAGE_PIXELS", _MISSING)
    if not _valid_max_image_pixels(max_image_pixels):
        raise IntelligenceError(_Code.IMAGE_SETTINGS_UNSAFE)

    # From here on the checks depend on the image itself. The WebP canvas is
    # read from the header and checked before any plugin is constructed.
    canvas = None
    if _is_webp(data):
        canvas = _webp_canvas_size(data)
        problem = _Code.IMAGE_DECODE_FAILED if canvas is None else _size_problem(canvas, limits)
        if problem is not None:
            raise IntelligenceError(problem)

    fmt = _detected_format(data)
    if fmt is None:
        raise IntelligenceError(_Code.IMAGE_DECODE_FAILED)
    scan = _png_structure_scan(data) if fmt == "PNG" else None

    problem, rendered = _render(pillow, data, fmt, expected_format, limits, max_image_pixels, canvas, scan)
    if problem is not None or rendered is None:
        raise IntelligenceError(problem or _Code.IMAGE_DECODE_FAILED)
    png, width, height, orientation, alpha_composited = rendered

    size = ImageSize(width_px=width, height_px=height)
    if media.image_size is not None and media.image_size != size:
        raise IntelligenceError(_Code.IMAGE_INTEGRITY_MISMATCH)
    rendition = ImageRendition(
        media_id=media.id,
        sha256=hashlib.sha256(png).hexdigest(),
        size=size,
        exif_orientation=orientation,
        alpha_composited=alpha_composited,
        policy=_RENDITION_POLICY,
    )
    return PreparedImage(data=png, rendition=rendition)


def _revalidated(media: ImageInput) -> ImageInput:
    """Validate ``media`` again; an instance changed without validation is a TypeError.

    The error is raised outside the ``except`` block and carries no detail,
    because a validation error of a media input can repeat its file name.
    """
    try:
        return ImageInput.model_validate(media)
    except ValidationError:
        pass
    raise TypeError("media must be a valid ImageInput")


def _import_pillow() -> _Pillow | None:
    """Import Pillow, or return None when it is missing or not a supported release.

    The version is checked before any Pillow submodule is imported, so an
    unsupported Pillow runs no more of its code than ``import PIL``.
    """
    try:
        import PIL
    except ImportError:
        return None
    if not _pillow_version_supported(getattr(PIL, "__version__", None)):
        return None
    try:
        from PIL import Image, ImageFile, JpegImagePlugin, PngImagePlugin, WebPImagePlugin, features
        from PIL.Image import DecompressionBombError, DecompressionBombWarning
    except ImportError:
        return None
    return _Pillow(
        Image=Image,
        ImageFile=ImageFile,
        features=features,
        JpegImagePlugin=JpegImagePlugin,
        PngImagePlugin=PngImagePlugin,
        WebPImagePlugin=WebPImagePlugin,
        bomb=(DecompressionBombError, DecompressionBombWarning),
    )


def _pillow_version_supported(version: object) -> bool:
    """Whether ``version`` is a canonical final (or post) release of Pillow 13.

    This implements ``>=13.0.0,<14.0.0`` as pip applies it, without the
    ``packaging`` library: pre-releases, development releases and epochs are
    rejected, and so is every spelling that PEP 440 would first normalise.
    """
    if type(version) is not str:
        return False
    match = _PILLOW_VERSION.fullmatch(version)
    if match is None or match["epoch"] or match["pre"] or match["dev"]:
        return False
    return match["release"].split(".")[0] == "13"


def _capabilities_present(pillow: _Pillow, fmt: str) -> bool:
    """Whether Pillow can decode ``fmt`` and encode the PNG output.

    Only Pillow calls run inside the ``try``. A warning that the application's
    filters turn into an exception, such as the one ``check_module`` emits for
    a WebP module that cannot be loaded, counts as missing support.
    """
    attribute = _DECODER_ATTRIBUTE.get(fmt)
    webp = attribute is None
    try:
        decoder = pillow.features.check_module("webp") if webp else hasattr(pillow.Image.core, attribute)
        encoder = pillow.features.check_codec("zlib")
    except MemoryError:
        raise
    except Exception:
        return False
    return decoder is True and encoder is True


def _valid_max_image_pixels(value: object) -> bool:
    """Whether ``MAX_IMAGE_PIXELS`` is None or a plain int of at least 1."""
    return value is None or (type(value) is int and value >= 1)


def _is_webp(data: bytes) -> bool:
    return data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def _detected_format(data: bytes) -> str | None:
    """The format implied by the first bytes, by the same tests as Pillow's plugins."""
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if data.startswith(_PNG_SIGNATURE):
        return "PNG"
    if _is_webp(data):
        return "WEBP"
    return None


def _webp_canvas_size(data: bytes) -> tuple[int, int] | None:
    """Read a WebP file's canvas size from its first chunk, without decoding.

    The first chunk of a WebP file is VP8 (lossy), VP8L (lossless) or VP8X
    (extended). Returns None when it is none of these or is too short.
    """
    chunk = data[12:16]
    if chunk == b"VP8 " and len(data) >= 30 and data[23:26] == b"\x9d\x01\x2a":
        width, height = struct.unpack_from("<HH", data, 26)
        return width & 0x3FFF, height & 0x3FFF
    if chunk == b"VP8L" and len(data) >= 25 and data[20] == 0x2F:
        (bits,) = struct.unpack_from("<I", data, 21)
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8X" and len(data) >= 30:
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
        return width, height
    return None


def _size_problem(size: object, limits: ImageLimits) -> IntelligenceErrorCode | None:
    """Check a width and height against the limits, before any pixel is decoded."""
    if not isinstance(size, tuple) or len(size) != 2:
        return _Code.IMAGE_DECODE_FAILED
    width, height = size
    if type(width) is not int or type(height) is not int or width < 1 or height < 1:
        return _Code.IMAGE_DECODE_FAILED
    if width > limits.max_side or height > limits.max_side:
        return _Code.IMAGE_TOO_LARGE
    if width * height > limits.max_pixels:
        return _Code.IMAGE_TOO_LARGE
    return None


def _pillow_bomb_problem(size: object, max_image_pixels: int | None) -> IntelligenceErrorCode | None:
    """``image_too_large`` when a header size has more pixels than ``MAX_IMAGE_PIXELS``.

    The pixel count is Pillow's, ``max(1, width) * max(1, height)``, and the
    comparison is Pillow's strict "greater than". A size of the wrong shape
    returns None; ``_size_problem`` reports it.
    """
    if max_image_pixels is None:
        return None
    if not isinstance(size, tuple) or len(size) != 2:
        return None
    width, height = size
    if type(width) is not int or type(height) is not int:
        return None
    if max(1, width) * max(1, height) > max_image_pixels:
        return _Code.IMAGE_TOO_LARGE
    return None


def _header_problem(source: Any, expected_format: str, limits: ImageLimits) -> IntelligenceErrorCode | None:
    """Check what Pillow read from the header, before any pixel is decoded."""
    frames = getattr(source, "n_frames", 1)
    if type(frames) is not int or frames != 1 or getattr(source, "is_animated", False) is not False:
        return _Code.IMAGE_MULTI_FRAME
    if source.format not in _PILLOW_FORMATS:
        return _Code.UNSUPPORTED_IMAGE_FORMAT
    if source.format != expected_format:
        return _Code.IMAGE_FORMAT_MISMATCH
    return _size_problem(source.size, limits)


# --- input-PNG scanner ---------------------------------------------------------


def _png_structure_scan(data: bytes) -> _PngScan | None:
    """Scan a PNG's chunks up to the first IEND; None means structurally invalid.

    ``data`` starts with the PNG signature. See the module documentation for
    the rules. The scan never raises for any ``bytes``.
    """
    return _png_structure_walk(data)[0]


def _png_structure_walk(data: bytes) -> tuple[_PngScan | None, int, int]:
    """``_png_structure_scan`` plus its two iteration counts.

    Returns the scan, the number of complete chunk headers examined (loop
    passes that found at least 12 bytes and read a length) and the number of
    loop entries (which also counts a final pass that found fewer than 12
    bytes and rejected). Each examined header that does not end the scan
    advances by at least 12 bytes, so headers <= (len(data) - 8) // 12 and
    entries <= headers + 1.

    Fields are read with ``struct.unpack_from`` at offsets checked first, and
    checksums are computed over a ``memoryview``. The only slice taken is the
    4-byte chunk type. No chunk body is copied and image data is never
    decompressed, so the extra memory is constant.
    """
    total = len(data)
    pos = len(_PNG_SIGNATURE)
    headers = entries = 0
    header: tuple[int, int, int, int] | None = None
    plte_entries: int | None = None
    trns: tuple[int, int] | None = None
    idat_seen = False
    with memoryview(data) as view:
        while True:
            entries += 1
            if total - pos < 12:
                return None, headers, entries  # a partial header, or no IEND
            headers += 1
            (length,) = struct.unpack_from(">I", data, pos)
            if length > _MAX_CHUNK_LENGTH or length > total - pos - 12:
                return None, headers, entries
            kind = data[pos + 4 : pos + 8]
            if not kind.isalpha():  # bytes.isalpha accepts ASCII letters only
                return None, headers, entries
            body = pos + 8
            if header is None:
                if kind != b"IHDR" or length != 13 or not _crc_ok(view, data, pos, length):
                    return None, headers, entries
                header = struct.unpack_from(">IIBB", data, body)
            elif kind == b"IHDR":
                return None, headers, entries
            elif kind == b"PLTE":
                depth, colour = header[2], header[3]
                if plte_entries is not None or idat_seen or trns is not None:
                    return None, headers, entries
                if colour not in _PLTE_OPTIONAL and colour not in _PLTE_REQUIRED:
                    return None, headers, entries
                if length == 0 or length % 3 != 0 or length > _MAX_PLTE_LENGTH:
                    return None, headers, entries
                if colour in _PLTE_REQUIRED and length // 3 > 1 << depth:
                    return None, headers, entries
                if not _crc_ok(view, data, pos, length):
                    return None, headers, entries
                plte_entries = length // 3
            elif kind == b"tRNS":
                if trns is not None or idat_seen or length > _MAX_TRNS_LENGTH:
                    return None, headers, entries
                if not _crc_ok(view, data, pos, length):
                    return None, headers, entries
                trns = (body, length)
            elif kind == b"IDAT":
                idat_seen = True
            elif kind == b"IEND":
                if length != 0:
                    return None, headers, entries
                break  # nothing after IEND is read
            pos = body + length + 4
    width, height, depth, colour = header
    if not idat_seen or (colour in _PLTE_REQUIRED and plte_entries is None):
        return None, headers, entries
    return _PngScan(width, height, depth, colour, plte_entries, trns), headers, entries


def _crc_ok(view: memoryview, data: bytes, pos: int, length: int) -> bool:
    """Whether the chunk at ``pos`` has a valid checksum, computed without a copy."""
    return zlib.crc32(view[pos + 4 : pos + 8 + length]) == struct.unpack_from(">I", data, pos + 8 + length)[0]


def _trns_accepted(data: bytes, scan: _PngScan) -> bool:
    """Whether the scanned tRNS, if any, is in a form on the allow-list."""
    if scan.trns is None:
        return True
    if (scan.colour, scan.depth) not in _TRNS_ALLOWED:
        return False
    offset, length = scan.trns
    if scan.colour == 0:
        return length == 2 and struct.unpack_from(">H", data, offset)[0] <= (1 << scan.depth) - 1
    if scan.colour == 2:
        return length == 6 and max(struct.unpack_from(">HHH", data, offset)) <= 255
    return scan.plte_entries is not None and 1 <= length <= scan.plte_entries


def _png_problem(fmt: str, data: bytes, scan: _PngScan | None, info_has_transparency: bool) -> IntelligenceErrorCode | None:
    """The scanner's verdict, and its cross-check against what Pillow reports.

    Pillow must report transparency exactly when the scanner found one accepted
    tRNS. JPEG and WebP must never report it.
    """
    if fmt != "PNG":
        return _Code.IMAGE_DECODE_FAILED if info_has_transparency else None
    if scan is None or not _trns_accepted(data, scan):
        return _Code.IMAGE_DECODE_FAILED
    if info_has_transparency is not (scan.trns is not None):
        return _Code.IMAGE_DECODE_FAILED
    return None


# --- decoding --------------------------------------------------------------------


def _render(
    pillow: _Pillow,
    data: bytes,
    fmt: str,
    expected_format: str,
    limits: ImageLimits,
    max_image_pixels: int | None,
    canvas: tuple[int, int] | None,
    scan: _PngScan | None,
) -> tuple[IntelligenceErrorCode | None, tuple[bytes, int, int, int, bool] | None]:
    """Build the plugin, check the header, decode and re-encode the image.

    Returns an error code and None, or None and the PNG bytes, the effective
    width and height, the orientation and whether alpha was composited. No
    exception from Pillow leaves this function, except ``MemoryError``; the
    caller raises the ``IntelligenceError``, outside any ``except`` block.
    Every ``try`` holds only Pillow calls; the SDK's own decisions run between
    them, so an error in SDK code is not reported as a corrupt image.
    """
    bomb = pillow.bomb
    module_name, factory_name = _FACTORY_BY_FORMAT[fmt]
    plugin = getattr(pillow, module_name)
    try:
        accepted = plugin._accept(data[:16])
        factory = getattr(plugin, factory_name)
    except MemoryError:
        raise
    except Exception:
        return _Code.IMAGE_DECODE_FAILED, None
    # Exactly True: Pillow's WebP plugin returns a message string when its
    # module is missing, which a truth test would take for acceptance.
    if accepted is not True:
        return _Code.IMAGE_DECODE_FAILED, None
    if fmt == "WEBP":
        problem = _pillow_bomb_problem(canvas, max_image_pixels)
        if problem is not None:
            return problem, None

    try:
        source = factory(io.BytesIO(data))
    except bomb:
        return _Code.IMAGE_TOO_LARGE, None
    except MemoryError:
        raise
    except Exception:
        return _Code.IMAGE_DECODE_FAILED, None

    with source:
        try:
            header = _Header(
                source.format, source.size, getattr(source, "n_frames", 1), getattr(source, "is_animated", False)
            )
            header_transparency = "transparency" in source.info
        except MemoryError:
            raise
        except Exception:
            return _Code.IMAGE_DECODE_FAILED, None
        problem = _pillow_bomb_problem(header.size, max_image_pixels)
        if problem is None and fmt == "WEBP" and header.size != canvas:
            problem = _Code.IMAGE_DECODE_FAILED
        if problem is None:
            problem = _header_problem(header, expected_format, limits)
        if problem is None:
            problem = _png_problem(fmt, data, scan, header_transparency)
        if problem is not None:
            return problem, None

        try:
            source.load()
            loaded_size = source.size
            transparency_data = source.has_transparency_data
            loaded_transparency = "transparency" in source.info
        except bomb:
            return _Code.IMAGE_TOO_LARGE, None
        except MemoryError:
            raise
        except Exception:
            return _Code.IMAGE_DECODE_FAILED, None
        if loaded_size != header.size:
            return _Code.IMAGE_DECODE_FAILED, None
        problem = _png_problem(fmt, data, scan, loaded_transparency)
        if problem is not None:
            return problem, None
        transparent = transparency_data is True

        orientation = _valid_orientation(_exif_orientation_value(source))
        method = _TRANSPOSE_BY_ORIENTATION.get(orientation)
        image = source
        if method is not None:
            try:
                image = source.transpose(getattr(pillow.Image.Transpose, method))
            except bomb:
                return _Code.IMAGE_TOO_LARGE, None
            except MemoryError:
                raise
            except Exception:
                return _Code.IMAGE_DECODE_FAILED, None

        extrema: object = None
        if transparent:
            try:
                rgba = image.convert("RGBA")
                # One single-band copy; getextrema on it allocates nothing more.
                extrema = rgba.getchannel("A").getextrema()
                background = pillow.Image.new("RGBA", rgba.size, _WHITE)
                rgb = pillow.Image.alpha_composite(background, rgba).convert("RGB")
                del rgba, background
            except bomb:
                return _Code.IMAGE_TOO_LARGE, None
            except MemoryError:
                raise
            except Exception:
                return _Code.IMAGE_DECODE_FAILED, None
        else:
            try:
                rgb = image.convert("RGB")
            except bomb:
                return _Code.IMAGE_TOO_LARGE, None
            except MemoryError:
                raise
            except Exception:
                return _Code.IMAGE_DECODE_FAILED, None
        del image
        alpha_composited = _below_opaque(extrema)

        try:
            # A new image from the raw pixels carries no info, palette, EXIF,
            # XMP, ICC profile or text from the source.
            clean = pillow.Image.frombytes("RGB", rgb.size, rgb.tobytes())
            del rgb
            buffer = io.BytesIO()
            clean.save(buffer, format="PNG", compress_level=_PNG_COMPRESS_LEVEL)
            width, height = clean.size
            png = buffer.getvalue()
        except bomb:
            return _Code.IMAGE_TOO_LARGE, None
        except MemoryError:
            raise
        except Exception:
            return _Code.IMAGE_DECODE_FAILED, None
    return None, (png, width, height, orientation, alpha_composited)


def _below_opaque(extrema: object) -> bool:
    """Whether an alpha band's (minimum, maximum) has a minimum below 255."""
    if not isinstance(extrema, tuple) or len(extrema) != 2:
        return False
    minimum = extrema[0]
    return type(minimum) is int and minimum < 255


def _exif_orientation_value(source: Any) -> object:
    """The raw EXIF orientation value, or None when it is missing or unreadable."""
    try:
        return source.getexif().get(_EXIF_ORIENTATION)
    except MemoryError:
        raise
    except Exception:
        return None


def _valid_orientation(value: object) -> int:
    """The orientation, 1 to 8, or 1 for any value that is not a plain int in range."""
    if type(value) is int and 1 <= value <= 8:
        return value
    return 1
