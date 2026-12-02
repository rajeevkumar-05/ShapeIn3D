"""The repository layout, pack names and the path rules of the request router (standard library only)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, replace
from pathlib import Path

PACK_NAME_RE = re.compile(r"OB[1-9][0-9]*_[a-z0-9_]+")
PACK_NAME_MAX = 255
SEGMENT_RE = re.compile(r"[A-Za-z0-9_.\-]+")


@dataclass(frozen=True)
class StudioPaths:
    """Every location Mold & Magic uses. Each one can be overridden, so tests can point at a temporary repository."""

    root: Path
    packs: Path
    catalogue: Path
    kiro: Path
    venv: Path
    logs: Path
    state: Path
    printer_file: Path
    assets: Path

    @classmethod
    def discover(cls, root: Path | str | None = None, **overrides: Path | str) -> StudioPaths:
        """Build the layout from `root`, or from this module's own location (my_apps/MoldAndMagic/ -> repository)."""
        base = Path(root) if root is not None else Path(__file__).resolve().parents[2]
        venv = base / ".venv"
        found = cls(
            root=base,
            packs=base / "packs",
            catalogue=base / "catalogue",
            kiro=base / ".kiro",
            venv=venv,
            logs=venv / "_logs",
            state=base / "my_apps" / "MoldAndMagic" / "state.json",
            printer_file=base / "my_printer.json",
            assets=Path(__file__).resolve().parent / "Assets",
        )
        if not overrides:
            return found
        unknown = set(overrides) - set(cls.__dataclass_fields__)
        if unknown:
            raise TypeError(f"unknown StudioPaths field(s): {sorted(unknown)}")
        return replace(found, **{key: Path(value) for key, value in overrides.items()})


def is_pack_name(name: object) -> bool:
    """True for `OB<n>_<name>` with n from 1 and lowercase letters, digits and `_`, at most 255 characters."""
    return isinstance(name, str) and len(name) <= PACK_NAME_MAX and PACK_NAME_RE.fullmatch(name) is not None


def _real(path: Path | str) -> str:
    return os.path.normcase(os.path.realpath(path))


def pack_dir(paths: StudioPaths, name: object) -> Path | None:
    """The real folder of a pack, or None.

    The folder is returned only when `name` is a pack name and, with links followed, the folder's parent is the real
    `packs/` and its name is exactly `name`.
    """
    if not isinstance(name, str) or not is_pack_name(name):
        return None
    try:
        real_packs = _real(paths.packs)
        resolved = os.path.realpath(Path(real_packs) / name)
        if os.path.dirname(os.path.normcase(resolved)) != real_packs:
            return None
        if os.path.basename(resolved) != name:
            return None
        if not os.path.isdir(resolved):
            return None
    except (OSError, ValueError):
        return None
    return Path(resolved)


def split_target(target: object) -> tuple[str, ...] | None:
    """The segments of a request path, or None when the path rules refuse it.

    `target` is the path part only (no query). Refused before any parsing: an absolute-form target (anything that
    does not start with a single `/`), control characters, `%`, `\\`, `//`, `.` and `..` segments, and any segment
    with a character other than letters, digits, `_`, `-` and `.`. `/` gives the empty tuple.
    """
    if not isinstance(target, str) or not target.startswith("/"):
        return None
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in target):
        return None
    if "%" in target or "\\" in target or "//" in target or "://" in target:
        return None
    if target == "/":
        return ()
    segments = target[1:].split("/")
    for segment in segments:
        if segment in ("", ".", "..") or SEGMENT_RE.fullmatch(segment) is None:
            return None
    return tuple(segments)
