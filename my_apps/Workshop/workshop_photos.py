"""Photos of Shelf_Entries: the type from the first bytes, the saved name, removal and the lookup of a served file.

Standard library only. A Photo lives only in ``photos/`` (Requirement 8.7) under a name the Workshop makes:
``<pack>-<16 hex>.<ext>``. The type comes from the first bytes and must agree with the request's ``Content-Type``
(Requirement 2.6); the request's own name for the file is never used. The server reads the upload in 64 KB pieces
(``workshop_server``); this module checks it and saves it.
"""

from __future__ import annotations

import os
import re
import secrets
import tempfile
from collections.abc import Callable
from pathlib import Path

from workshop_files import get_logger
from workshop_paths import pack_kind
from workshop_server import MAX_PHOTO_BYTES, MSG_NOT_A_PHOTO, PHOTO_CHUNK_BYTES

__all__ = [
    "MAX_PHOTO_BYTES",
    "PHOTO_NAME_RE",
    "PhotoRefused",
    "check_photo",
    "content_type_of",
    "photo_file",
    "photo_type",
    "remove_photo",
    "save_photo",
]

#: A served or stored Photo name (Requirement 2.4; the design's Photos section).
PHOTO_NAME_RE = re.compile(r"(TL|PT)[1-9][0-9]*_[a-z0-9_]+-[0-9a-f]{16}\.(jpg|png|webp)")

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_EXTENSION_OF_TYPE = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
_TYPE_OF_EXTENSION = {ext: content_type for content_type, ext in _EXTENSION_OF_TYPE.items()}
#: How many random names are tried when one is already taken (a clash needs a 64-bit coincidence).
NAME_ATTEMPTS = 100


class PhotoRefused(Exception):
    """An upload that is not a Photo the Workshop keeps: ``status`` 413 (too large) or 415 (not JPEG, PNG or WebP)."""

    code = "not_a_photo"

    def __init__(self, status: int, message: str = MSG_NOT_A_PHOTO) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def photo_type(first_bytes: bytes) -> str | None:
    """``jpg`` for ``FF D8 FF``, ``png`` for the PNG signature, ``webp`` for ``RIFF????WEBP``, otherwise None."""
    if first_bytes.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if first_bytes.startswith(_PNG_SIGNATURE):
        return "png"
    if len(first_bytes) >= 12 and first_bytes[:4] == b"RIFF" and first_bytes[8:12] == b"WEBP":
        return "webp"
    return None


def check_photo(data: bytes | None, content_type: str | None) -> str:
    """The extension of an upload that may be kept; raise ``PhotoRefused`` otherwise.

    The upload is kept exactly when it is at most 10,485,760 bytes, its first bytes are a JPEG, PNG or WebP signature
    and the declared ``Content-Type`` names that same type.
    """
    if data is None or len(data) > MAX_PHOTO_BYTES:
        raise PhotoRefused(413)
    declared = _EXTENSION_OF_TYPE.get((content_type or "").strip().lower())
    found = photo_type(data[:16])
    if declared is None or found is None or declared != found:
        raise PhotoRefused(415)
    return found


def save_photo(
    photos: Path,
    pack: str,
    data: bytes,
    ext: str,
    *,
    random_hex: Callable[[int], str] = secrets.token_hex,
) -> str:
    """Write ``data`` into ``photos/`` and return its name ``<pack>-<16 hex>.<ext>``.

    The bytes go to a temporary file in the same folder, in 64 KB pieces, flushed and synced, and the file is then
    renamed. Raises ``OSError`` when it cannot be written; the temporary file is removed then.
    """
    if pack_kind(pack) is None or ext not in _TYPE_OF_EXTENSION:
        raise ValueError("not a Pack name or a Photo type")
    os.makedirs(photos, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(prefix=".upload-", suffix=".tmp", dir=photos)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            for start in range(0, len(data), PHOTO_CHUNK_BYTES):
                handle.write(data[start : start + PHOTO_CHUNK_BYTES])
            handle.flush()
            os.fsync(handle.fileno())
        for _ in range(NAME_ATTEMPTS):
            name = f"{pack}-{random_hex(8)}.{ext}"
            target = photos / name
            if PHOTO_NAME_RE.fullmatch(name) is None:
                raise ValueError("the Photo name does not follow the pattern")
            if target.exists():
                continue
            os.replace(temp_name, target)
            return name
        raise OSError("no free Photo name")
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def remove_photo(photos: Path, name: str | None) -> None:
    """Remove the Photo ``name`` from ``photos/``. A name that is not of the Photo pattern is ignored, and so is a
    file that is already gone; any other failure is logged and does not stop the caller."""
    if not isinstance(name, str) or PHOTO_NAME_RE.fullmatch(name) is None:
        return
    try:
        os.unlink(photos / name)
    except FileNotFoundError:
        pass
    except OSError as error:
        get_logger().warning("a photo could not be removed: %s", error.__class__.__name__)


def photo_file(photos: Path, name: object) -> Path | None:
    """The real file of the Photo ``name``, or None.

    The name must be of the Photo pattern and, with links followed, the file must lie directly inside the real
    ``photos/`` and be a file.
    """
    if not isinstance(name, str) or PHOTO_NAME_RE.fullmatch(name) is None:
        return None
    try:
        real_folder = os.path.normcase(os.path.realpath(photos))
        resolved = os.path.realpath(Path(real_folder) / name)
        if os.path.dirname(os.path.normcase(resolved)) != real_folder or os.path.basename(resolved) != name:
            return None
        if not os.path.isfile(resolved):
            return None
    except (OSError, ValueError):
        return None
    return Path(resolved)


def content_type_of(name: str) -> str:
    """The fixed content type of a Photo name, from its extension."""
    return _TYPE_OF_EXTENSION[name.rsplit(".", 1)[1]]
