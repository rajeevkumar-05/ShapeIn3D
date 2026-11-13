"""Logging helpers for the ShapeIn3D SDK.

The SDK follows the standard library's guidance for libraries. It logs to
loggers named ``shapein3d`` and ``shapein3d.*``, and attaches only a single
NullHandler to the ``shapein3d`` logger. It does not set levels, add output
handlers or touch the root logger. Applications decide where SDK log
records go by configuring logging themselves, for example with
``logging.basicConfig()``.
"""

import logging

from shapein3d.core.exceptions import ValidationError

SDK_LOGGER_NAME = "shapein3d"
"""Name of the top-level SDK logger."""


def _install_null_handler() -> None:
    """Attach one NullHandler to the SDK logger if it does not have one."""
    sdk_logger = logging.getLogger(SDK_LOGGER_NAME)
    if not any(isinstance(h, logging.NullHandler) for h in sdk_logger.handlers):
        sdk_logger.addHandler(logging.NullHandler())


# Runs once, when this module is first imported.
_install_null_handler()


def get_logger(name: str | None = None) -> logging.Logger:
    """Return the SDK logger or a logger beneath it.

    Calling this repeatedly with the same name returns the same logger and
    never adds handlers.

    Args:
        name: ``None`` returns the top-level ``shapein3d`` logger. A name
            that already starts with ``shapein3d.``, such as a module's
            ``__name__``, is used unchanged. Any other name is placed under
            ``shapein3d.``, so ``"geometry"`` becomes ``shapein3d.geometry``.

    Raises:
        ValidationError: If name is not a string, or is an empty or blank
            string. An empty name would otherwise return the root logger.
    """
    if name is None or name == SDK_LOGGER_NAME:
        return logging.getLogger(SDK_LOGGER_NAME)
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Logger name must be a non-empty string")
    if name.startswith(f"{SDK_LOGGER_NAME}."):
        return logging.getLogger(name)
    return logging.getLogger(f"{SDK_LOGGER_NAME}.{name}")
