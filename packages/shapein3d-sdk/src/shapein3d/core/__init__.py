"""Shared foundations for the ShapeIn3D SDK: errors, configuration and logging."""

from shapein3d.core.config import ShapeIn3DConfig
from shapein3d.core.exceptions import (
    ConfigurationError,
    ExportError,
    GeometryError,
    ProviderError,
    ShapeIn3DError,
    ValidationError,
)
from shapein3d.core.logging import SDK_LOGGER_NAME, get_logger

__all__ = [
    "SDK_LOGGER_NAME",
    "ConfigurationError",
    "ExportError",
    "GeometryError",
    "ProviderError",
    "ShapeIn3DConfig",
    "ShapeIn3DError",
    "ValidationError",
    "get_logger",
]
