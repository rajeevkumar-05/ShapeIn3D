"""The repository layout, Pack names and the path rules of the request router (standard library only)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

PACK_NAME_RE = re.compile(r"(TL|PT)([1-9][0-9]*)_[a-z0-9_]+")
NUMBERED_RE = re.compile(r"(TL|PT)([1-9][0-9]*)_")
PACK_NAME_MAX = 80
SEGMENT_RE = re.compile(r"[A-Za-z0-9_.\-]+")

PackKind = Literal["tool", "part"]
_PREFIX: dict[PackKind, str] = {"tool": "TL", "part": "PT"}
_DEFAULT_SLUG: dict[PackKind, str] = {"tool": "tool", "part": "part"}


@dataclass(frozen=True)
class WorkshopPaths:
    """Every location BenchKeeper uses. Each one can be overridden, so tests can point at a temporary repository."""

    root: Path
    workshop: Path
    tools: Path
    parts: Path
    examples: Path
    example_tools: Path
    example_parts: Path
    catalogue: Path
    kiro: Path
    venv: Path
    logs: Path
    log_file: Path
    state: Path
    settings_file: Path
    shelf_file: Path
    print_log: Path
    photos: Path
    assets: Path

    @classmethod
    def discover(cls, root: Path | str | None = None, **overrides: Path | str) -> WorkshopPaths:
        """Build the layout from `root`, or from this module's own location (my_apps/BenchKeeper/ -> repository)."""
        base = Path(root) if root is not None else Path(__file__).resolve().parents[2]
        workshop = base / "my_apps" / "BenchKeeper"
        venv = base / ".venv"
        logs = venv / "_logs"
        found = cls(
            root=base,
            workshop=workshop,
            tools=workshop / "tools",
            parts=workshop / "parts",
            examples=workshop / "examples",
            example_tools=workshop / "examples" / "tools",
            example_parts=workshop / "examples" / "parts",
            catalogue=base / "catalogue",
            kiro=base / ".kiro",
            venv=venv,
            logs=logs,
            log_file=logs / "workshop.log",
            state=workshop / "state.json",
            settings_file=workshop / "workshop.json",
            shelf_file=workshop / "shelf.json",
            print_log=workshop / "print_log.csv",
            photos=workshop / "photos",
            assets=workshop / "Assets",
        )
        if not overrides:
            return found
        unknown = set(overrides) - set(cls.__dataclass_fields__)
        if unknown:
            raise TypeError(f"unknown WorkshopPaths field(s): {sorted(unknown)}")
        return replace(found, **{key: Path(value) for key, value in overrides.items()})


def is_pack_name(name: object) -> bool:
    """True for `TL<n>_<name>` or `PT<n>_<name>` with n from 1, lowercase letters, digits and `_`, at most 80 characters."""
    return isinstance(name, str) and len(name) <= PACK_NAME_MAX and PACK_NAME_RE.fullmatch(name) is not None


def pack_kind(name: object) -> PackKind | None:
    """`"tool"` for a Tool_Pack name, `"part"` for a Part_Pack name, None for anything else."""
    if not isinstance(name, str) or not is_pack_name(name):
        return None
    return "tool" if name.startswith("TL") else "part"


def _real(path: Path | str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _resolve_inside(parent: Path, name: str) -> Path | None:
    """The real folder `name`, only when, with links followed, it lies directly inside the real `parent`."""
    try:
        real_parent = _real(parent)
        resolved = os.path.realpath(Path(real_parent) / name)
        if os.path.dirname(os.path.normcase(resolved)) != real_parent:
            return None
        if os.path.basename(resolved) != name:
            return None
        if not os.path.isdir(resolved):
            return None
    except (OSError, ValueError):
        return None
    return Path(resolved)


def pack_dir(paths: WorkshopPaths, name: object) -> Path | None:
    """The real folder of a Pack, or None.

    The folder is returned only when `name` is a Pack name and, with links followed, the folder's parent is the real
    `tools/` (for `TL`) or the real `parts/` (for `PT`) and its name is exactly `name`.
    """
    kind = pack_kind(name)
    if kind is None or not isinstance(name, str):
        return None
    return _resolve_inside(paths.tools if kind == "tool" else paths.parts, name)


def example_dir(paths: WorkshopPaths, name: object) -> Path | None:
    """The real folder of an Example_Pack, or None.

    Same rules as `pack_dir`, with the real `examples/tools/` (for `TL`) or the real `examples/parts/` (for `PT`).
    """
    kind = pack_kind(name)
    if kind is None or not isinstance(name, str):
        return None
    return _resolve_inside(paths.example_tools if kind == "tool" else paths.example_parts, name)


def _slug(text: str, kind: PackKind, room: int) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[: max(room, 1)].strip("_")
    return slug or _DEFAULT_SLUG[kind][: max(room, 1)]


def next_pack_name(paths: WorkshopPaths, kind: PackKind, name: str) -> str:
    """The next free Pack name of `kind`: one more than the highest number in `tools/` or `parts/`, then `_<name>`.

    `name` is reduced to lowercase letters, digits and single `_`; the result is at most 80 characters. The folder
    is not created here: the caller makes it with `os.mkdir` and asks again if the name was taken meanwhile.
    """
    folder = paths.tools if kind == "tool" else paths.parts
    prefix = _PREFIX[kind]
    highest = 0
    try:
        entries = os.listdir(folder)
    except OSError:
        entries = []
    for entry in entries:
        # Any entry counts, even one that is not a valid Pack, when its name starts with `TL<n>_` or `PT<n>_`.
        match = NUMBERED_RE.match(entry)
        if match is not None and match.group(1) == prefix:
            highest = max(highest, int(match.group(2)))
    head = f"{prefix}{highest + 1}_"
    return head + _slug(name, kind, PACK_NAME_MAX - len(head))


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
