"""Limits that control media ingestion."""

from dataclasses import dataclass

from shapein3d.core.exceptions import ConfigurationError
from shapein3d.ingestion.sniff import SUPPORTED_MEDIA_TYPES

DEFAULT_CHUNK_SIZE = 64 * 1024
"""Default number of bytes requested from the input stream per read."""


@dataclass(frozen=True)
class IngestionLimits:
    """Limits applied while ingesting content.

    Instances are immutable and are validated when created. Invalid values
    raise ConfigurationError: limits are configuration chosen by the
    application, not untrusted input.

    Attributes:
        max_bytes: Largest accepted content size, in bytes. It applies from
            the first byte read, including the bytes read to detect the
            media type. Values smaller than the 12 bytes needed to check
            every signature are allowed. Must be a positive ``int``;
            booleans are rejected.
        allowed_media_types: Media types to accept. Must be a non-empty
            ``frozenset`` of strings from ``SUPPORTED_MEDIA_TYPES``, which is
            also the default.
        chunk_size: Number of bytes requested from the input stream per
            read, 64 KiB by default. Must be a positive ``int``; booleans
            are rejected. It controls memory use, not the size limit.
    """

    max_bytes: int
    allowed_media_types: frozenset[str] = SUPPORTED_MEDIA_TYPES
    chunk_size: int = DEFAULT_CHUNK_SIZE

    def __post_init__(self) -> None:
        _require_positive_int("max_bytes", self.max_bytes)
        _require_positive_int("chunk_size", self.chunk_size)
        _require_media_types(self.allowed_media_types)


def _require_positive_int(name: str, value: object) -> None:
    """Raise ConfigurationError unless value is a plain positive int."""
    if type(value) is not int:
        raise ConfigurationError(f"{name} must be an int, got {type(value).__name__}")
    if value <= 0:
        raise ConfigurationError(f"{name} must be positive, got {value}")


def _require_media_types(value: object) -> None:
    """Raise ConfigurationError unless value is a non-empty frozenset of
    supported media types."""
    if not isinstance(value, frozenset):
        raise ConfigurationError(
            f"allowed_media_types must be a frozenset, got {type(value).__name__}"
        )
    if not value:
        raise ConfigurationError("allowed_media_types must not be empty")
    unsupported = [
        item for item in value if type(item) is not str or item not in SUPPORTED_MEDIA_TYPES
    ]
    if unsupported:
        names = ", ".join(sorted(repr(item) for item in unsupported))
        raise ConfigurationError(
            f"allowed_media_types contains unsupported media types: {names}"
        )
