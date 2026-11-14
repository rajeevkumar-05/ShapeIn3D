"""Errors raised by media ingestion.

Every ingestion failure raises ``IngestionError``, which carries a stable,
machine-readable ``code`` from ``IngestionErrorCode``. Applications should
branch on ``code``, not on the message text.

Messages are fixed text chosen by the code. They never include the
untrusted values that caused the failure: no file names, content bytes,
URLs, credentials or Pydantic validation input. Details that are safe to
keep are available through exception chaining instead: when ingestion
wraps a lower-level exception it raises with ``from``, so the original is
kept as ``__cause__``::

    try:
        data = stream.read(size)
    except OSError as exc:
        raise IngestionError(IngestionErrorCode.READ_FAILED) from exc

Applications must still take care when logging ``__cause__``, which comes
from their own streams and sinks.
"""

from enum import StrEnum
from types import MappingProxyType

from shapein3d.core.exceptions import ShapeIn3DError


class IngestionErrorCode(StrEnum):
    """Why media ingestion failed. The values are stable identifiers."""

    INVALID_FILENAME = "invalid_filename"
    """The reported file name is not a valid display name."""

    EMPTY_CONTENT = "empty_content"
    """The content has no bytes."""

    UNSUPPORTED_MEDIA_TYPE = "unsupported_media_type"
    """The content's type could not be detected or is not allowed."""

    MEDIA_KIND_MISMATCH = "media_kind_mismatch"
    """The detected kind differs from the kind the caller expected."""

    TOO_LARGE = "too_large"
    """The content exceeds the configured size limit."""

    INVALID_STREAM = "invalid_stream"
    """The input stream or output sink does not behave as a binary stream."""

    READ_FAILED = "read_failed"
    """Reading from the input stream failed."""

    WRITE_FAILED = "write_failed"
    """Writing to or flushing the output sink failed."""

    INVALID_MEDIA_INPUT = "invalid_media_input"
    """The result could not be built as a valid media input contract."""


_MESSAGES = MappingProxyType(
    {
        IngestionErrorCode.INVALID_FILENAME: "The reported file name is not valid.",
        IngestionErrorCode.EMPTY_CONTENT: "The content is empty.",
        IngestionErrorCode.UNSUPPORTED_MEDIA_TYPE: (
            "The content is not a supported media type."
        ),
        IngestionErrorCode.MEDIA_KIND_MISMATCH: (
            "The content's media kind does not match the expected kind."
        ),
        IngestionErrorCode.TOO_LARGE: "The content exceeds the size limit.",
        IngestionErrorCode.INVALID_STREAM: (
            "The input stream or the output sink did not behave as a binary stream."
        ),
        IngestionErrorCode.READ_FAILED: "Reading the content failed.",
        IngestionErrorCode.WRITE_FAILED: "Writing the content to the sink failed.",
        IngestionErrorCode.INVALID_MEDIA_INPUT: (
            "The ingested content could not be described as a valid media input."
        ),
    }
)
"""Fixed message for each code. None of them contains input values."""


class IngestionError(ShapeIn3DError):
    """Media ingestion failed for the reason given by ``code``.

    Attributes:
        code: Why ingestion failed.

    The message is fixed by the code and contains no input values; see the
    module documentation.
    """

    def __init__(self, code: IngestionErrorCode) -> None:
        """Create an error for code.

        Args:
            code: An ``IngestionErrorCode`` member or its string value.

        Raises:
            ValueError: If code is not an ingestion error code.
        """
        self.code = IngestionErrorCode(code)
        super().__init__(_MESSAGES[self.code])

    def __reduce__(self) -> tuple[type["IngestionError"], tuple[IngestionErrorCode]]:
        # Rebuild from the code, so pickled errors keep their code.
        return (type(self), (self.code,))
