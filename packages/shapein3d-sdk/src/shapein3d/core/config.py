"""Configuration for the ShapeIn3D SDK."""

import os
from dataclasses import dataclass
from pathlib import Path

from shapein3d.core.exceptions import ConfigurationError


@dataclass(frozen=True)
class ShapeIn3DConfig:
    """Settings that control SDK behavior.

    Instances are immutable and are validated when created. Invalid values
    raise ConfigurationError.

    The SDK does not read environment variables or ``.env`` files. The
    application decides where settings come from and passes them in.

    Attributes:
        app_name: Name of the application using the SDK.
        environment: Deployment environment label, for example
            ``"development"`` or ``"production"``.
        debug: Whether debug behavior is enabled.
        storage_dir: Directory for files managed by the SDK, or None if not
            set. A string or path-like value is converted to Path. The
            directory is not created or checked for existence.
    """

    app_name: str = "ShapeIn3D"
    environment: str = "development"
    debug: bool = False
    storage_dir: Path | None = None

    def __post_init__(self) -> None:
        _require_text("app_name", self.app_name)
        _require_text("environment", self.environment)
        if not isinstance(self.debug, bool):
            raise ConfigurationError(
                f"debug must be a bool, got {type(self.debug).__name__}"
            )
        if self.storage_dir is not None:
            # The dataclass is frozen, so normal assignment is blocked.
            object.__setattr__(
                self, "storage_dir", _to_path("storage_dir", self.storage_dir)
            )


def _require_text(name: str, value: object) -> None:
    """Raise ConfigurationError unless value is a non-blank string."""
    if not isinstance(value, str):
        raise ConfigurationError(
            f"{name} must be a str, got {type(value).__name__}"
        )
    if not value.strip():
        raise ConfigurationError(f"{name} must not be empty")


def _to_path(name: str, value: object) -> Path:
    """Convert value to a Path, raising ConfigurationError if it is not a path."""
    try:
        path = Path(value)  # type: ignore[arg-type]
    except TypeError as exc:
        raise ConfigurationError(
            f"{name} must be a str or path-like object, got {type(value).__name__}"
        ) from exc
    # Path("") silently becomes Path("."), so check the original text.
    if not os.fspath(value).strip():  # type: ignore[arg-type]
        raise ConfigurationError(f"{name} must not be empty")
    return path
