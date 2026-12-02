"""Bounded reads, strict JSON, atomic writes, line-ending detection and the Studio_Log.

Standard library only. Every other Mold & Magic module reads and writes files through these functions and logs through
``get_logger()``.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import math
import os
import tempfile
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any

#: The longest ``report.txt``, ``answers.json`` or ``notes.md`` that Mold & Magic reads (1 MB).
MAX_TEXT_BYTES = 1_000_000
#: ``design.json`` is read up to this many bytes: one more than ``load_design`` accepts, so a file that is too large
#: is seen as too large.
DESIGN_READ_BYTES = 1_000_001
#: The Studio_Log is rotated at this size; one old copy is kept.
LOG_MAX_BYTES = 1_000_000

UTF8_BOM = b"\xef\xbb\xbf"


class FileTooLargeError(OSError):
    """A file is longer than the limit it was read with."""


class StrictJSONError(ValueError):
    """Text is not strict JSON: bad syntax, a repeated key, NaN, Infinity or a number too large to hold."""


# --- Bounded reads ---------------------------------------------------------------------------------------------------


def read_bounded(path: str | os.PathLike[str], max_bytes: int = MAX_TEXT_BYTES) -> bytes:
    """Read a whole file of at most ``max_bytes`` bytes; raise ``FileTooLargeError`` when it is longer.

    At most ``max_bytes + 1`` bytes are ever read.
    """
    with open(path, "rb") as handle:
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise FileTooLargeError(f"{os.fspath(path)} is longer than {max_bytes} bytes")
    return data


def read_design_bytes(path: str | os.PathLike[str]) -> bytes:
    """Read ``design.json``: at most 1,000,001 bytes, and never an error for size (the caller sees ``len > 1_000_000``)."""
    with open(path, "rb") as handle:
        return handle.read(DESIGN_READ_BYTES)


# --- Strict JSON -----------------------------------------------------------------------------------------------------


def _no_repeated_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise StrictJSONError(f"repeated key {key!r}")
        result[key] = value
    return result


def _refuse_constant(name: str) -> Any:
    raise StrictJSONError(f"{name} is not allowed")


def _strict_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise StrictJSONError("a number is too large")
    return value


def parse_strict_json(data: bytes | str) -> Any:
    """Parse JSON with no repeated key, no NaN or Infinity, and (for bytes) strict UTF-8, a BOM allowed.

    Raises ``StrictJSONError`` for every failure, and never anything else.
    """
    try:
        text = data.decode("utf-8-sig") if isinstance(data, bytes) else data
        return json.loads(
            text,
            object_pairs_hook=_no_repeated_keys,
            parse_constant=_refuse_constant,
            parse_float=_strict_float,
        )
    except StrictJSONError:
        raise
    except (ValueError, RecursionError) as error:  # includes UnicodeDecodeError and JSONDecodeError
        raise StrictJSONError(str(error)) from error


# --- Writes ----------------------------------------------------------------------------------------------------------


def atomic_write(path: str | os.PathLike[str], data: bytes) -> None:
    """Write ``data`` to ``path`` through a temporary file in the same folder, flushed and synced, then ``os.replace``.

    The temporary file is removed on every way out, so a failure leaves the old file as it was.
    """
    target = Path(path)
    descriptor, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def append_line(path: str | os.PathLike[str], line: str) -> None:
    """Append ``line`` and one ``\\n`` with a single ``write``, then flush and sync. The line holds no line break."""
    if "\n" in line or "\r" in line:
        raise ValueError("a line holds no line break")
    payload = line.encode("utf-8") + b"\n"
    with open(path, "ab") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())


# --- Newline style and BOM -------------------------------------------------------------------------------------------


def detect_newline(data: bytes) -> str:
    """``"\\r\\n"`` when the file has more CRLF than lone LF, otherwise ``"\\n"``."""
    crlf = data.count(b"\r\n")
    lone_lf = data.count(b"\n") - crlf
    return "\r\n" if crlf > lone_lf else "\n"


def split_bom(data: bytes) -> tuple[bytes, bytes]:
    """``(bom, rest)``: the UTF-8 BOM when the file starts with one, otherwise ``b""``."""
    if data.startswith(UTF8_BOM):
        return UTF8_BOM, data[len(UTF8_BOM) :]
    return b"", data


def with_newline(text: str, newline: str) -> str:
    """``text`` with every line break (``\\r\\n``, ``\\n`` or a lone ``\\r``) written as ``newline``."""
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", newline)


# --- The Studio_Log --------------------------------------------------------------------------------------------------

LOGGER_NAME = "studio"

_log_lock = threading.Lock()
_secrets: set[str] = set()


class _RedactFilter(logging.Filter):
    """Replaces every registered secret (the token) in a record's text with ``[redacted]``."""

    def filter(self, record: logging.LogRecord) -> bool:
        if _secrets:
            text = record.getMessage()
            for secret in _secrets:
                text = text.replace(secret, "[redacted]")
            record.msg = text
            record.args = None
        return True


def get_logger() -> logging.Logger:
    """The one logger that every Mold & Magic module uses. It writes nothing until ``configure_log`` is called."""
    return logging.getLogger(LOGGER_NAME)


def register_secret(secret: str) -> None:
    """Make the log replace ``secret`` (for example the token) with ``[redacted]``. Empty strings are ignored."""
    if secret:
        with _log_lock:
            _secrets.add(secret)


def configure_log(path: str | os.PathLike[str]) -> logging.Logger:
    """Send the Studio_Log to ``path``, rotated at 1 MB with one old copy (``studio.log.1``). Safe to call again."""
    logger = get_logger()
    with _log_lock:
        for handler in list(logger.handlers):
            if getattr(handler, "_studio_handler", False):
                logger.removeHandler(handler)
                handler.close()
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            target, maxBytes=LOG_MAX_BYTES, backupCount=1, encoding="utf-8", delay=True
        )
        handler._studio_handler = True  # type: ignore[attr-defined]
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(threadName)s %(message)s"))
        handler.addFilter(_RedactFilter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def close_log() -> None:
    """Remove and close the Studio_Log's file handler (for the shutdown and for tests)."""
    logger = get_logger()
    with _log_lock:
        for handler in list(logger.handlers):
            if getattr(handler, "_studio_handler", False):
                logger.removeHandler(handler)
                handler.close()


def log_event(event: str, **codes: str | int | bool | Iterable[str]) -> None:
    """Log ``event`` with short code fields (``key=value``). Callers pass codes and counts, never text."""
    parts = [event] + [f"{key}={value}" for key, value in codes.items()]
    get_logger().info(" ".join(parts))
