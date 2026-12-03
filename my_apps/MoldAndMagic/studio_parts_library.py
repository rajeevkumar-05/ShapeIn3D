"""The parts library: common maker parts with their real sizes, read from ``Assets/parts_library.json``.

``load_library`` reads and checks the file and never crashes on a bad entry: it raises ``LibraryError`` with one plain
line per problem (``parts[3] "n20_motor": "box" needs 3 numbers above 0 mm``). ``library_or_error`` is what Mold &
Magic calls when it starts: the library, or the error text to show instead of the "Parts inside" list.

Frame of a part: x along its length, y across, z up, origin at the min corner of its outer box; all sizes in mm.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

LIBRARY_FILE = Path(__file__).resolve().parent / "Assets" / "parts_library.json"
MAX_LIBRARY_BYTES = 1_000_000
MAX_MM = 1000.0
SIDES = ("-x", "+x", "-y", "+y", "top", "bottom")
MOUNTS = ("posts", "floor", "wall", "stack", "top", "bracket")
KINDS = ("board", "battery", "motor", "display", "switch", "other")
ID_RE = re.compile(r"[a-z0-9][a-z0-9_]{0,39}")


class LibraryError(ValueError):
    """The library file is missing, not JSON, or has bad entries; ``problems`` holds one line for each."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = tuple(problems)
        super().__init__("; ".join(self.problems))


@dataclass(frozen=True)
class Solid:
    """One box of a part's shape (a board, a connector stack), in the part's frame."""

    name: str
    size: tuple[float, float, float]
    at: tuple[float, float, float]


@dataclass(frozen=True)
class Port:
    """An opening the part needs in the body: which face, where on it, and how big."""

    name: str
    side: str
    at: tuple[float, float]
    size: tuple[float, float]


@dataclass(frozen=True)
class Shaft:
    """A motor's output shaft: round, ``length`` mm out of ``side`` at ``at`` on that face."""

    diameter: float
    length: float
    side: str
    at: tuple[float, float]


@dataclass(frozen=True)
class LibraryPart:
    """One entry of the library."""

    id: str
    name: str
    aliases: tuple[str, ...]
    kind: str
    box: tuple[float, float, float]
    solids: tuple[Solid, ...]
    hole_diameter: float | None
    holes: tuple[tuple[float, float], ...]
    hole_z: float
    ports: tuple[Port, ...]
    shaft: Shaft | None
    face_holes: tuple[float, tuple[float, ...]] | None
    clearance: float
    wire_exit: str
    warm: bool
    mount: str
    stack_on: tuple[str, ...]
    source: str
    measure: str = ""
    extra: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """The entry as the page shows it."""
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "box": list(self.box),
            "holes": {"diameter": self.hole_diameter, "at": [list(h) for h in self.holes]} if self.holes else None,
            "ports": [{"name": p.name, "side": p.side, "at": list(p.at), "size": list(p.size)} for p in self.ports],
            "shaft": (
                {"diameter": self.shaft.diameter, "length": self.shaft.length, "side": self.shaft.side}
                if self.shaft
                else None
            ),
            "clearance": self.clearance,
            "wireExit": self.wire_exit,
            "warm": self.warm,
            "mount": self.mount,
            "source": self.source,
            "measure": self.measure,
        }


@dataclass(frozen=True)
class Library:
    """Every part of the library, by id."""

    parts: Mapping[str, LibraryPart]

    def get(self, part_id: str) -> LibraryPart | None:
        return self.parts.get(part_id)

    def find(self, words: str) -> LibraryPart | None:
        """The part whose id, name or one alias is ``words`` (case and spaces ignored), or None."""
        wanted = _norm(words)
        for part in self.parts.values():
            if wanted in {_norm(part.id), _norm(part.name), *(_norm(a) for a in part.aliases)}:
                return part
        return None


def _norm(text: str) -> str:
    return re.sub(r"[\s_\-]+", " ", text.strip().lower())


# --- Reading ---------------------------------------------------------------------------------------------------------


class _Checker:
    def __init__(self) -> None:
        self.problems: list[str] = []

    def bad(self, where: str, text: str) -> None:
        self.problems.append(f"{where}: {text}")

    def number(self, where: str, value: object, *, low: float = 0.0, positive: bool = True) -> float | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            self.bad(where, "must be a number")
            return None
        number = float(value)
        if positive and number <= 0:
            self.bad(where, "must be more than 0 mm")
            return None
        if not positive and number < low:
            self.bad(where, f"must be at least {low:g}")
            return None
        if abs(number) > MAX_MM:
            self.bad(where, f"must be at most {MAX_MM:g} mm")
            return None
        return number

    def numbers(self, where: str, value: object, count: int, *, positive: bool = True) -> tuple[float, ...] | None:
        if not isinstance(value, list) or len(value) != count:
            self.bad(where, f"needs {count} numbers" + (" above 0 mm" if positive else ""))
            return None
        found = [self.number(f"{where}[{i}]", v, positive=positive, low=-MAX_MM) for i, v in enumerate(value)]
        return None if any(v is None for v in found) else tuple(float(v) for v in found if v is not None)

    def text(self, where: str, value: object, *, required: bool = True) -> str:
        if isinstance(value, str) and value.strip():
            return value.strip()
        if required:
            self.bad(where, "must be some text")
        return ""


def _read_part(check: _Checker, index: int, raw: object) -> LibraryPart | None:
    where = f"parts[{index}]"
    if not isinstance(raw, dict):
        check.bad(where, "must be an object")
        return None
    part_id = raw.get("id")
    if not isinstance(part_id, str) or not ID_RE.fullmatch(part_id):
        check.bad(f"{where}.id", "must be lower-case letters, digits and _ (at most 40)")
        return None
    where = f'{where} "{part_id}"'
    before = len(check.problems)
    name = check.text(f"{where}.name", raw.get("name"))
    aliases_raw = raw.get("aliases", [])
    if not isinstance(aliases_raw, list) or not all(isinstance(a, str) and a.strip() for a in aliases_raw):
        check.bad(f"{where}.aliases", "must be a list of words")
        aliases_raw = []
    kind = raw.get("kind")
    if kind not in KINDS:
        check.bad(f"{where}.kind", f"must be one of {', '.join(KINDS)}")
    box = check.numbers(f"{where}.box", raw.get("box"), 3)
    solids: list[Solid] = []
    for s_index, solid in enumerate(raw.get("solids") or []):
        s_where = f"{where}.solids[{s_index}]"
        if not isinstance(solid, dict):
            check.bad(s_where, "must be an object")
            continue
        size = check.numbers(f"{s_where}.size", solid.get("size"), 3)
        at = check.numbers(f"{s_where}.at", solid.get("at"), 3, positive=False)
        if size and at and box and any(at[k] < -1e-9 or at[k] + size[k] > box[k] + 1e-9 for k in range(3)):
            check.bad(s_where, "must lie inside the part's box")
        if size and at:
            solids.append(Solid(str(solid.get("name") or f"solid_{s_index}"), size, at))  # type: ignore[arg-type]
    holes_raw = raw.get("holes")
    hole_diameter: float | None = None
    holes: list[tuple[float, float]] = []
    hole_z = 0.0
    if holes_raw is not None:
        if not isinstance(holes_raw, dict):
            check.bad(f"{where}.holes", 'must be {"diameter": d, "at": [[x, y], ...]} or null')
        else:
            hole_diameter = check.number(f"{where}.holes.diameter", holes_raw.get("diameter"))
            if "z" in holes_raw:
                hole_z = check.number(f"{where}.holes.z", holes_raw.get("z"), positive=False) or 0.0
            listed = holes_raw.get("at")
            if not isinstance(listed, list) or not listed:
                check.bad(f"{where}.holes.at", "needs at least one [x, y]")
            else:
                for h_index, point in enumerate(listed):
                    xy = check.numbers(f"{where}.holes.at[{h_index}]", point, 2, positive=False)
                    if xy and box and not (0 < xy[0] < box[0] and 0 < xy[1] < box[1]):
                        check.bad(f"{where}.holes.at[{h_index}]", "must lie inside the part's outline")
                    if xy:
                        holes.append((xy[0], xy[1]))
    ports: list[Port] = []
    ports_raw = raw.get("ports", [])
    if not isinstance(ports_raw, list):
        check.bad(f"{where}.ports", "must be a list")
        ports_raw = []
    for p_index, port in enumerate(ports_raw):
        p_where = f"{where}.ports[{p_index}]"
        if not isinstance(port, dict):
            check.bad(p_where, "must be an object")
            continue
        side = port.get("side")
        if side not in SIDES:
            check.bad(f"{p_where}.side", f"must be one of {', '.join(SIDES)}")
            continue
        at = check.numbers(f"{p_where}.at", port.get("at"), 2, positive=False)
        size = check.numbers(f"{p_where}.size", port.get("size"), 2)
        if at and size:
            ports.append(Port(check.text(f"{p_where}.name", port.get("name")), str(side), (at[0], at[1]), (size[0], size[1])))
    shaft: Shaft | None = None
    if raw.get("shaft") is not None:
        s = raw["shaft"]
        if not isinstance(s, dict) or s.get("side") not in SIDES:
            check.bad(f"{where}.shaft", f'needs "diameter", "length", "at" and a "side" ({", ".join(SIDES)})')
        else:
            d = check.number(f"{where}.shaft.diameter", s.get("diameter"))
            length = check.number(f"{where}.shaft.length", s.get("length"))
            at = check.numbers(f"{where}.shaft.at", s.get("at"), 2, positive=False)
            if d and length and at:
                shaft = Shaft(d, length, str(s["side"]), (at[0], at[1]))
    face_holes: tuple[float, tuple[float, ...]] | None = None
    if raw.get("face_holes") is not None:
        f = raw["face_holes"]
        d = check.number(f"{where}.face_holes.diameter", f.get("diameter") if isinstance(f, dict) else None)
        offsets = f.get("offsets") if isinstance(f, dict) else None
        if not isinstance(offsets, list) or not offsets:
            check.bad(f"{where}.face_holes.offsets", "needs at least one number")
        elif d:
            found = [check.number(f"{where}.face_holes.offsets[{i}]", v, positive=False, low=-MAX_MM) for i, v in enumerate(offsets)]
            if all(v is not None for v in found):
                face_holes = (d, tuple(float(v) for v in found if v is not None))
    clearance = check.number(f"{where}.clearance", raw.get("clearance"), positive=False, low=0.0)
    wire_exit = raw.get("wire_exit")
    if wire_exit not in SIDES:
        check.bad(f"{where}.wire_exit", f"must be one of {', '.join(SIDES)}")
    warm = raw.get("warm")
    if not isinstance(warm, bool):
        check.bad(f"{where}.warm", "must be true or false")
    mount = raw.get("mount")
    if mount not in MOUNTS:
        check.bad(f"{where}.mount", f"must be one of {', '.join(MOUNTS)}")
    stack_on = raw.get("stack_on", [])
    if not isinstance(stack_on, list) or not all(isinstance(s, str) for s in stack_on):
        check.bad(f"{where}.stack_on", "must be a list of part ids")
        stack_on = []
    if mount == "stack" and not stack_on:
        check.bad(f"{where}.stack_on", 'a part with "mount": "stack" must name the parts it stacks on')
    source = check.text(f"{where}.source", raw.get("source"))
    if len(check.problems) > before or box is None or clearance is None:
        return None
    return LibraryPart(
        id=part_id,
        name=name,
        aliases=tuple(a.strip() for a in aliases_raw),
        kind=str(kind),
        box=box,  # type: ignore[arg-type]
        solids=tuple(solids) or (Solid("body", box, (0.0, 0.0, 0.0)),),  # type: ignore[arg-type]
        hole_diameter=hole_diameter,
        holes=tuple(holes),
        hole_z=hole_z,
        ports=tuple(ports),
        shaft=shaft,
        face_holes=face_holes,
        clearance=clearance,
        wire_exit=str(wire_exit),
        warm=bool(warm),
        mount=str(mount),
        stack_on=tuple(stack_on),
        source=source,
        measure=str(raw.get("measure") or ""),
    )


def parse_library(data: object) -> Library:
    """Check parsed JSON and make the ``Library``. Raises ``LibraryError`` with every problem found."""
    check = _Checker()
    if not isinstance(data, dict):
        raise LibraryError(["the library must be one JSON object"])
    if data.get("format") != 1:
        check.bad("format", "must be 1")
    raw_parts = data.get("parts")
    if not isinstance(raw_parts, list) or not raw_parts:
        raise LibraryError([*check.problems, 'parts: needs a list of at least one part'])
    parts: dict[str, LibraryPart] = {}
    for index, raw in enumerate(raw_parts):
        part = _read_part(check, index, raw)
        if part is None:
            continue
        if part.id in parts:
            check.bad(f'parts[{index}] "{part.id}"', "the id is used twice")
            continue
        parts[part.id] = part
    for part in parts.values():
        for other in part.stack_on:
            if other not in parts:
                check.bad(f'"{part.id}".stack_on', f'names "{other}", which is not in the library')
    if check.problems:
        raise LibraryError(check.problems)
    return Library(parts=parts)


def load_library(path: Path = LIBRARY_FILE) -> Library:
    """Read and check the library file. Raises ``LibraryError`` (never another error) when it cannot be used."""
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_LIBRARY_BYTES + 1)
    except OSError as error:
        raise LibraryError([f"{path.name}: cannot be read ({error.strerror or error})"]) from None
    if len(raw) > MAX_LIBRARY_BYTES:
        raise LibraryError([f"{path.name}: is larger than {MAX_LIBRARY_BYTES} bytes"])
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as error:
        raise LibraryError([f"{path.name}: is not valid JSON ({error})"]) from None
    return parse_library(data)


_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "pair": 2}
_SPLIT = re.compile(r",|;|\band\b|\bwith\b|\bplus\b|\bon top\b|\bon\b|\bunder\b|\binside\b|\bnext to\b", re.IGNORECASE)


def match_description(text: str, library: Library) -> tuple[list[tuple[LibraryPart, int]], list[str]]:
    """Map words like "a Pi 4B with a 3.5-inch LCD on top" to library parts with counts.

    Returns the parts found (in the order said, counts added up) and the pieces of text that name no library part,
    so Kiro can ask for those sizes. Matching uses the longest alias found in each piece.
    """
    names: list[tuple[str, LibraryPart]] = []
    for part in library.parts.values():
        for word in (part.id, part.name, *part.aliases):
            names.append((_norm(word), part))
    names.sort(key=lambda item: -len(item[0]))
    found: dict[str, list[Any]] = {}
    unknown: list[str] = []
    for piece in _SPLIT.split(text[:2000]):
        words = _norm(piece)
        if not words or words in ("top", "it", "them", "the"):
            continue
        hit: LibraryPart | None = None
        before = ""
        for alias, part in names:
            match = re.search(rf"(^| ){re.escape(alias)}( |$)", words)
            if match:
                hit, before = part, words[: match.start()].strip()
                break
        if hit is None:
            unknown.append(piece.strip())
            continue
        count = 1  # the count is said before the part's name: "two n20 motors", "2 x n20", "2x esp32"
        first = re.search(r"(?:^| )(\d+)\s*x?$|(?:^| )(a|an|one|two|three|four|five|six|pair)(?: of)?$", before)
        if first:
            count = int(first.group(1)) if first.group(1) else _NUMBERS[first.group(2)]
        entry = found.setdefault(hit.id, [hit, 0])
        entry[1] += max(1, min(count, 10))
    return [(entry[0], int(entry[1])) for entry in found.values()], unknown


def library_or_error(path: Path = LIBRARY_FILE) -> tuple[Library | None, str | None]:
    """The library, or None and the text Mold & Magic shows instead (it starts either way)."""
    try:
        return load_library(path), None
    except LibraryError as error:
        shown = "; ".join(error.problems[:5])
        more = f" (and {len(error.problems) - 5} more)" if len(error.problems) > 5 else ""
        return None, f"The parts library ({path.name}) has a problem, so Parts inside is off: {shown}{more}"
