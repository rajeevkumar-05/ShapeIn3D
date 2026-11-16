"""Errors raised by the intelligence layer.

Every failure the intelligence layer reports on purpose raises
``IntelligenceError``, which carries a stable, machine-readable ``code`` from
``IntelligenceErrorCode``. Applications should branch on ``code``, not on the
message text. The codes defined so far are those of image preparation.

Messages are fixed text chosen by the code. They never include the values that
caused the failure: no image bytes, file names, paths, metadata, digests or
dimensions. Errors are raised without a cause and without a context, so the
exception chain carries no Pillow exception, whose text can repeat values read
from an untrusted file.
"""

from enum import StrEnum
from types import MappingProxyType

from shapein3d.core.exceptions import ShapeIn3DError


class IntelligenceErrorCode(StrEnum):
    """Why an intelligence operation failed. The values are stable identifiers."""

    IMAGE_SUPPORT_UNAVAILABLE = "image_support_unavailable"
    """Pillow is missing, is not a final release in ``>=13.0.0,<14.0.0``, or lacks the
    decoder for the image's format or the zlib encoder for the PNG output; install
    the ``images`` extra."""

    IMAGE_SETTINGS_UNSAFE = "image_settings_unsafe"
    """Pillow is configured to accept truncated images, or ``PIL.Image.MAX_IMAGE_PIXELS``
    is neither None nor a plain int of at least 1, so preparation refuses to run."""

    IMAGE_UNVERIFIED = "image_unverified"
    """The media input lacks the media type, byte size or SHA-256 needed to verify the bytes."""

    IMAGE_INTEGRITY_MISMATCH = "image_integrity_mismatch"
    """The bytes do not match the media input's byte size, SHA-256 or image size."""

    IMAGE_TOO_LARGE = "image_too_large"
    """The image exceeds a byte, side or pixel limit, or is a likely decompression bomb."""

    UNSUPPORTED_IMAGE_FORMAT = "unsupported_image_format"
    """The image is not JPEG, PNG or WebP."""

    IMAGE_FORMAT_MISMATCH = "image_format_mismatch"
    """The image's actual format differs from the media input's media type."""

    IMAGE_MULTI_FRAME = "image_multi_frame"
    """The image has more than one frame, such as an animation."""

    IMAGE_DECODE_FAILED = "image_decode_failed"
    """The image data is corrupt, truncated or otherwise cannot be decoded."""


_MESSAGES = MappingProxyType(
    {
        IntelligenceErrorCode.IMAGE_SUPPORT_UNAVAILABLE: (
            "Image preparation needs a final release of Pillow >=13.0.0,<14.0.0 with support for "
            "the image's format and PNG output; install shapein3d-sdk[images]."
        ),
        IntelligenceErrorCode.IMAGE_SETTINGS_UNSAFE: (
            "Image preparation refuses to run while Pillow accepts truncated images or "
            "MAX_IMAGE_PIXELS is invalid."
        ),
        IntelligenceErrorCode.IMAGE_UNVERIFIED: (
            "The image cannot be verified: its media type, byte size or digest is missing."
        ),
        IntelligenceErrorCode.IMAGE_INTEGRITY_MISMATCH: (
            "The image bytes do not match the media input."
        ),
        IntelligenceErrorCode.IMAGE_TOO_LARGE: "The image exceeds the image limits.",
        IntelligenceErrorCode.UNSUPPORTED_IMAGE_FORMAT: (
            "The image is not a supported format; JPEG, PNG and WebP are supported."
        ),
        IntelligenceErrorCode.IMAGE_FORMAT_MISMATCH: (
            "The image format does not match the media type of the media input."
        ),
        IntelligenceErrorCode.IMAGE_MULTI_FRAME: (
            "The image has more than one frame; only still images are supported."
        ),
        IntelligenceErrorCode.IMAGE_DECODE_FAILED: "The image could not be decoded.",
    }
)
"""Fixed message for each code. None of them contains input values."""


class IntelligenceError(ShapeIn3DError):
    """An intelligence operation failed for the reason given by ``code``.

    Attributes:
        code: Why the operation failed.

    The message is fixed by the code and contains no input values; see the
    module documentation.
    """

    def __init__(self, code: IntelligenceErrorCode) -> None:
        """Create an error for code.

        Args:
            code: An ``IntelligenceErrorCode`` member or its string value.

        Raises:
            ValueError: If code is not an intelligence error code.
        """
        self.code = IntelligenceErrorCode(code)
        super().__init__(_MESSAGES[self.code])

    def __reduce__(self) -> tuple[type["IntelligenceError"], tuple[IntelligenceErrorCode]]:
        # Rebuild from the code, so pickled errors keep their code.
        return (type(self), (self.code,))
