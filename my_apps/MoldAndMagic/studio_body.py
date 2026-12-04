"""Build around my parts: turn a list of library parts into a printable body (a ``design.json`` for the SDK).

A pack's ``parts_inside.json`` says which parts go inside and which body shape to use::

    {"format": 1, "name": "robot_car", "body": "box", "style": "jack_o_lantern",
     "printer": {"bed": [180, 180, 180], "nozzle": 0.4},
     "parts": [{"id": "n20_motor", "count": 2}, {"id": "esp32_devkitc"}]}

``body`` is ``box``, ``cylinder``, ``sphere``, ``car`` or ``auto`` (Box or Cylinder, whichever is smaller).
``printer`` is optional; without it the saved printer (``my_printer.json``) is used. A part not in the library is given
in full as ``{"custom": {...an entry in the library's form...}}``.

Car: a long, low box on two printed drive wheels and a front skid. The two motors sit at the back on raised cradles,
their shafts out through the side walls; the other parts stand in a line down the middle, the one with a port at the
front (its port through the front wall), small parts with a port at the back. Each wheel (42 mm, a D-shaped hub for
the 3 mm shaft, tread grooves) and the skid are their own parts in print pose; ``summary`` gives the turn and move
that show each wheel on its shaft. With the jack-o'-lantern style the face is cut right through the lid.

``plan_body`` places the parts and writes the design as blocks only (it never builds geometry). Box and Cylinder:
a base and a flat lid joined by 4 screws, screw posts at the parts' mounting holes, an opening in the wall for every
port, vents beside warm parts, a wire path between the parts, and the motors' shafts through the side walls.
Sphere: two hollow bands and two solid caps in print pose, side by side, joined by locating pins; the only fit check
is that the parts' combined box fits the hollow.

What the SDK's 9 checks cannot see is checked here by dimensions, and reported under the SDK's rule names:
``no_collision`` ("Room for the real item": the parts fit, every port has an opening, every shaft its hole) and
``joins`` ("Pieces fit together": screws, pins and holes match in size and position with the printer's clearance).
``fits_bed`` ("Fits your printer") is checked here too, so "Check the fit" catches a part too big for the bed before
the SDK runs. A part that stacks on another (a display on a board) claims its host: one stacked part per host.

Command line (run from the repository root)::

    python my_apps/MoldAndMagic/studio_body.py make packs/OB3_robot_car    writes design.json, prints the summary
    python my_apps/MoldAndMagic/studio_body.py check packs/OB3_robot_car   the app's own checks; exit 0 = all pass

The SDK check still runs as usual: ``python -m shapein3d.parts check <folder>``. This module designs printable parts
that fit the components; it does not simulate motion, balance or motor torque.
"""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from studio_parts_library import Library, LibraryError, LibraryPart, load_library, parse_library

SPEC_NAME = "parts_inside.json"
BODIES = ("box", "cylinder", "sphere", "car", "auto")
STYLES = ("jack_o_lantern",)
DEFAULT_PRINTER: dict[str, Any] = {"bed": [220.0, 220.0, 250.0], "nozzle": 0.4}
MAX_COUNT = 10
POST_H = 4.0  # boards on posts sit this high above the floor
WIRE_GAP = 6.0  # the wire path between the rows of parts (and between two motors)
WIRE_H = 6.0
PORT_MARGIN = 1.0  # an opening is this much larger than its port on every side
BOSS_D = 7.0  # the corner screw posts
SCREW_D = 2.5  # M2.5 screws join base and lid
PILOT_D = 2.2
VENT_D = 3.0
VENT_STEP = 6.0
CARVE_DEPTH = 0.6  # the pumpkin face is cut this deep into the lid: surface detail only
SLAB = 1.0  # the sphere's outside steps, in mm of height
MIN_STEP = 0.4  # the least a step of the sphere's outside may come in, in mm
LAYOUT_GAP = 10.0  # between the sphere's pieces in print pose
# The car. The wheel is a printed part, so its sizes are this design's own; the shaft's are the library's.
WHEEL_D = 42.0
WHEEL_W = 8.0  # the tyre's width, which is also the hub's length
WHEEL_RIM = 4.0  # the tyre's wall, from the tread inward
WHEEL_WEB = 2.4  # the disc between rim and hub
WHEEL_HUB_D = 10.0
WHEEL_GAP = 1.0  # between the wheel's inner face and the side wall
WHEEL_CLEAR = 1.0  # between the wheel and the rear corner posts
WHEEL_GROOVES = 24
GROOVE_W = 1.6
GROOVE_DEPTH = 1.0
WHEEL_HOLES = 6  # lightening holes in the web
WHEEL_HOLE_D = 7.0
MIN_ENGAGEMENT = 3.0  # the least length of shaft inside the hub
# The 3 mm D shaft's flat is not in the maker's published text: 2.5 mm across the flat is assumed (measure yours,
# 2.4 to 2.6 mm) and the hole is D_FIT larger on every side. Print one wheel first and try it on the shaft.
D_ACROSS_FLAT = 2.5
D_FIT = 0.1
GROUND_CLEARANCE = 8.0  # from the floor to the underside of the body
SKID_D = 16.0
SKID_SCREW_SPACING = 8.0
FACE_GROW = 0.1  # each square of the face is this much larger, so neighbours overlap instead of sharing a face
LIMITS_TEXT = (
    "Mold & Magic designs printable parts that fit your components. It does not simulate motion, balance or motor "
    "torque: whether a robot drives, rolls or tips over is for you to test."
)
_SIDE_TURN = {
    0: {"-x": "-x", "+x": "+x", "-y": "-y", "+y": "+y"},
    90: {"+x": "+y", "+y": "-x", "-x": "-y", "-y": "+x"},
    180: {"+x": "-x", "-x": "+x", "+y": "-y", "-y": "+y"},
    270: {"+x": "-y", "-y": "-x", "-x": "+y", "+y": "+x"},
}
HORIZONTAL = ("-x", "+x", "-y", "+y")


class SpecError(ValueError):
    """``parts_inside.json`` cannot be used; ``problems`` holds one plain line for each reason."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = tuple(problems)
        super().__init__("; ".join(self.problems))


# --- Settings from the printer ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    """Wall thickness and fit clearance, from the printer's nozzle; the bed for the size check."""

    bed: tuple[float, float, float]
    nozzle: float
    wall: float
    fit: float


def settings_for(printer: Mapping[str, Any] | None) -> Settings:
    """Walls are 4 nozzle widths (at least 2 mm); a fit (pin in hole, screw in clearance hole) gets half a nozzle
    width (at least 0.2 mm) on each side."""
    chosen = printer if isinstance(printer, Mapping) else DEFAULT_PRINTER
    bed_raw = chosen.get("bed", DEFAULT_PRINTER["bed"])
    nozzle_raw = chosen.get("nozzle", DEFAULT_PRINTER["nozzle"])
    try:
        bed = tuple(float(v) for v in bed_raw)
        nozzle = float(nozzle_raw)
    except (TypeError, ValueError):
        bed, nozzle = (220.0, 220.0, 250.0), 0.4
    if len(bed) != 3 or not all(50 <= v <= 1000 for v in bed) or not 0.1 <= nozzle <= 2:
        bed, nozzle = (220.0, 220.0, 250.0), 0.4
    return Settings(
        bed=(bed[0], bed[1], bed[2]),
        nozzle=nozzle,
        wall=round(max(2.0, 4 * nozzle), 2),
        fit=round(max(0.2, nozzle / 2), 2),
    )


# --- The spec --------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Spec:
    name: str
    body: str
    items: tuple[tuple[LibraryPart, int], ...]
    printer: Mapping[str, Any] | None
    style: str | None
    diameter: float | None
    names: Mapping[str, str] = field(default_factory=dict)  # part id -> its name, for the hosts a part stacks on


def parse_spec(data: object, library: Library) -> Spec:
    """Check a parsed ``parts_inside.json``. Raises ``SpecError`` with every problem."""
    problems: list[str] = []
    if not isinstance(data, dict):
        raise SpecError(["parts_inside.json must hold one JSON object"])
    name = data.get("name")
    if not isinstance(name, str) or not name or len(name) > 60 or not all(c.isalnum() or c in "_-" for c in name):
        problems.append('"name" must be letters, digits, _ and - (at most 60)')
        name = "body"
    body = data.get("body", "auto")
    if body not in BODIES:
        problems.append(f'"body" must be one of {", ".join(BODIES)}')
    style = data.get("style")
    if style is not None and style not in STYLES:
        problems.append(f'"style" must be one of {", ".join(STYLES)} or left out')
    diameter = data.get("diameter")
    if diameter is not None and (isinstance(diameter, bool) or not isinstance(diameter, (int, float)) or not 40 <= diameter <= 400):
        problems.append('"diameter" (the sphere\'s size) must be a number from 40 to 400 mm')
        diameter = None
    printer = data.get("printer")
    if printer is not None and not isinstance(printer, dict):
        problems.append('"printer" must be {"bed": [x, y, z], "nozzle": n} or left out')
        printer = None
    raw_items = data.get("parts")
    items: list[tuple[LibraryPart, int]] = []
    if not isinstance(raw_items, list) or not raw_items:
        problems.append('"parts" needs at least one part')
        raw_items = []
    for index, raw in enumerate(raw_items):
        where = f"parts[{index}]"
        if not isinstance(raw, dict):
            problems.append(f"{where} must be an object")
            continue
        count = raw.get("count", 1)
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_COUNT:
            problems.append(f'{where}.count must be a whole number from 1 to {MAX_COUNT}')
            continue
        if "custom" in raw:
            try:
                custom = parse_library({"format": 1, "parts": [raw["custom"]]})
            except LibraryError as error:
                problems += [f"{where}.custom: {p}" for p in error.problems]
                continue
            part = next(iter(custom.parts.values()))
            if library.get(part.id) is not None:
                problems.append(f'{where}.custom: the id "{part.id}" is already a library part; choose another')
                continue
        else:
            found = library.get(str(raw.get("id"))) if isinstance(raw.get("id"), str) else None
            if found is None:
                problems.append(f'{where}: "{raw.get("id")}" is not in the parts library; give its sizes as "custom"')
                continue
            part = found
        items.append((part, count))
    if sum(count for _, count in items) > 30:
        problems.append("at most 30 parts in one body")
    if problems:
        raise SpecError(problems)
    names = {part.id: part.name for part, _ in items}
    for part, _ in items:
        for host_id in part.stack_on:
            found = library.get(host_id)
            names.setdefault(host_id, found.name if found is not None else host_id)
    return Spec(
        name=str(name),
        body=str(body),
        items=tuple(items),
        printer=printer,
        style=str(style) if style else None,
        diameter=float(diameter) if diameter is not None else None,
        names=names,
    )


# --- Placed parts ----------------------------------------------------------------------------------------------------


def turn(u: float, v: float, yaw: int) -> tuple[float, float]:
    """(u, v) turned ``yaw`` degrees counterclockwise (a multiple of 90)."""
    return {0: (u, v), 90: (-v, u), 180: (-u, -v), 270: (v, -u)}[yaw]


@dataclass
class Placed:
    """One part instance in the body. Frame: the body's, x along it, y across, z up from the bed."""

    name: str
    part: LibraryPart
    yaw: int
    cx: float
    cy: float
    z: float
    where: str
    row: str = ""
    problems: list[str] = field(default_factory=list)

    @property
    def keep(self) -> float:
        return self.part.clearance

    @property
    def size(self) -> tuple[float, float]:
        length, width, _ = self.part.box
        return (length, width) if self.yaw in (0, 180) else (width, length)

    @property
    def keep_box(self) -> tuple[float, float, float, float, float, float]:
        """The part's box grown by its keep-out clearance (not below: it rests there)."""
        sx, sy = self.size
        c = self.keep
        return (self.cx - sx / 2 - c, self.cy - sy / 2 - c, self.z, self.cx + sx / 2 + c, self.cy + sy / 2 + c, self.z + self.part.box[2] + c)

    def point(self, px: float, py: float) -> tuple[float, float]:
        """A point of the part's own frame (origin at its box's min corner) in the body frame."""
        length, width, _ = self.part.box
        u, v = turn(px - length / 2, py - width / 2, self.yaw)
        return (self.cx + u, self.cy + v)

    def side(self, side: str) -> str:
        return _SIDE_TURN[self.yaw][side] if side in HORIZONTAL else side


def footprint(part: LibraryPart, yaw: int) -> tuple[float, float]:
    """The keep-out footprint (x, y) of a part turned ``yaw``."""
    length, width, _ = part.box
    c = part.clearance
    return (length + 2 * c, width + 2 * c) if yaw in (0, 180) else (width + 2 * c, length + 2 * c)


def _sides(part: LibraryPart) -> set[str]:
    return {p.side for p in part.ports if p.side in HORIZONTAL}


def _is_axle_motor(part: LibraryPart) -> bool:
    return part.mount == "bracket" and part.shaft is not None and part.shaft.side in ("-x", "+x")


@dataclass(frozen=True)
class Opening:
    """A cut the body makes for a port or a shaft (for the checks and the tests)."""

    instance: str
    port: str
    kind: str  # "notch", "hole", "window", "slot"
    centre: tuple[float, float, float]
    size: tuple[float, float]  # across, high (or the diameter twice)
    wall: str
    distance: float  # from the port's face to the inside of the wall


@dataclass
class Layout:
    """A rectangular layout of the parts: interior length x width, rows, motor row, heights."""

    length: float
    width: float
    height: float
    placed: list[Placed]
    channels: list[tuple[str, float, float, float, float]]  # name, x0, y0, x1, y1 (body frame)
    findings: list[tuple[str, str]]


def _instances(spec: Spec) -> list[tuple[str, LibraryPart]]:
    out: list[tuple[str, LibraryPart]] = []
    for part, count in spec.items:
        for k in range(count):
            out.append((part.id if count == 1 else f"{part.id}_{k + 1}", part))
    return out


def labels(spec: Spec) -> dict[str, str]:
    """Each instance's name for people: the part's name, numbered when there are several ("N20 micro gear motor 1")."""
    out: dict[str, str] = {}
    for part, count in spec.items:
        for k in range(count):
            out[part.id if count == 1 else f"{part.id}_{k + 1}"] = part.name if count == 1 else f"{part.name} {k + 1}"
    return out


PLAIN_SIDE = {"-x": "back", "+x": "front", "-y": "left", "+y": "right"}


def short_name(name: str) -> str:
    """A part's name without its trailing details in brackets: "3.5-inch Pi LCD (480 x 320)" -> "3.5-inch Pi LCD"."""
    if name.endswith(")") and " (" in name:
        return name[: name.rindex(" (")]
    return name


def _a(text: str) -> str:
    return f"an {text}" if text[:1].lower() in "aeiou" else f"a {text}"


def _hosts_words(part: LibraryPart, spec: Spec) -> tuple[str, str]:
    """What ``part`` stacks on, in words: the family ("Raspberry Pi") and the choices ("Raspberry Pi 4 Model B or
    Pi Zero 2 W"). After the first choice, the others leave out the family's leading words but the last."""
    names = [spec.names.get(i, i) for i in part.stack_on]
    if len(names) == 1:
        return names[0], names[0]
    words = [n.split() for n in names]
    common = 0
    while all(len(w) > common + 1 for w in words) and len({w[common] for w in words}) == 1:
        common += 1
    family = " ".join(words[0][:common]) if common else "another board"
    shown = [names[0]] + [" ".join(w[max(common - 1, 0) :]) for w in words[1:]]
    choices = shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} or {shown[-1]}"
    return family, choices


def stack_parts(spec: Spec, stacked: Sequence[tuple[str, LibraryPart]], placed: list[Placed], findings: list[tuple[str, str]],
                check_size: bool) -> None:
    """Put each stacked part on top of a host it stacks on. Each host holds one stacked part: a part with no free
    host is a finding."""
    names = labels(spec)
    holders: dict[str, str] = {}  # host instance -> the instance on top of it
    for name, part in stacked:
        hosts = [p for p in placed if p.part.id in part.stack_on]
        host = next((p for p in hosts if p.name not in holders), None)
        family, choices = _hosts_words(part, spec)
        short = short_name(part.name)
        if host is None and hosts:
            taken = hosts[0]
            findings.append(("no_collision", f'"{name}" has nothing to sit on: each {family} holds one part on top, and '
                             f'"{holders[taken.name]}" is already on "{taken.name}". Add another {choices}, or take one '
                             f"{short} off the list."))
            continue
        if host is None:
            if family == choices:
                findings.append(("no_collision", f"The {short} sits on top of {_a(family)}: add one."))
            else:
                findings.append(("no_collision", f"The {short} sits on top of {_a(family)}: add {_a(choices)}."))
            continue
        holders[host.name] = name
        if check_size:
            hx_, hy_ = host.size
            sx, sy = footprint(part, host.yaw)
            if sx - 2 * part.clearance > hx_ + 2 * host.keep + 1e-9 or sy - 2 * part.clearance > hy_ + 2 * host.keep + 1e-9:
                findings.append(("no_collision", f'"{name}" is larger than "{host.name}", which it stacks on'))
        top = host.z + host.part.box[2]
        placed.append(Placed(name, part, host.yaw, host.cx, host.cy, top, f"on top of the {names.get(host.name, host.name)}", host.row))


def layout_parts(spec: Spec, settings: Settings) -> Layout:
    """Place the parts in a rectangle: an axle row of motors at the -x end, then two rows against the -y and +y
    walls with the wire path between them. A part's ports face walls; parts on a stack sit on their host."""
    wall = settings.wall
    findings: list[tuple[str, str]] = []
    instances = _instances(spec)
    motors = [(n, p) for n, p in instances if _is_axle_motor(p)]
    stacked = [(n, p) for n, p in instances if p.mount == "stack"]
    rest = [(n, p) for n, p in instances if (n, p) not in motors and (n, p) not in stacked]

    # The axle row: pairs of motors, shafts out through the -y and +y walls, two cradle walls each.
    motor_rows: list[list[tuple[str, LibraryPart]]] = [motors[i : i + 2] for i in range(0, len(motors), 2)]
    slot_depths = [max(footprint(p, 90)[0] + 4.0 for _, p in row) for row in motor_rows]
    motor_width = max((sum(footprint(p, 90)[1] for _, p in row) + WIRE_GAP for row in motor_rows), default=0.0)
    x_start = sum(slot_depths)

    # Two rows of the other parts. Slots: a row's "start" (-x wall, only without motors), "end" (+x wall),
    # "alone" (both ends) and "middle" (its own wall only).
    rows: dict[str, dict[str, Any]] = {r: {"start": None, "end": None, "alone": None, "middle": []} for r in ("A", "B")}
    row_wall = {"A": "-y", "B": "+y"}

    def length(r: str) -> float:
        row = rows[r]
        items = [x for x in (row["start"], row["end"], row["alone"]) if x is not None] + row["middle"]
        return sum(footprint(p, yaw)[0] for _, p, yaw in items)

    ordered = sorted(rest, key=lambda np: (-len(_sides(np[1])), -np[1].box[0] * np[1].box[1], np[0]))
    for name, part in ordered:
        needed = _sides(part)
        chosen: tuple[str, str, int] | None = None
        by_length = sorted(("A", "B"), key=lambda r: (length(r), r))
        candidates: list[tuple[str, str, set[str]]] = []
        for r in by_length:
            candidates.append((r, "middle", {row_wall[r]}))
        for r in by_length:
            candidates.append((r, "end", {row_wall[r], "+x"}))
            if not motors:
                candidates.append((r, "start", {row_wall[r], "-x"}))
            candidates.append((r, "alone", {row_wall[r], "-x", "+x"} if not motors else {row_wall[r], "+x"}))
        for r, slot, walls in candidates:
            row = rows[r]
            if row["alone"] is not None:
                continue
            if slot == "alone" and (row["start"] or row["end"] or row["middle"]):
                continue
            if slot in ("start", "end") and row[slot] is not None:
                continue
            yaws = [y for y in (0, 90, 180, 270) if all(_SIDE_TURN[y][s] in walls for s in needed)]
            if yaws:
                # Long side along the row, so the rows stay short.
                yaw = min(yaws, key=lambda y: (footprint(part, y)[1], y))
                chosen = (r, slot, yaw)
                break
        if chosen is None:
            r = by_length[0]
            rows[r]["middle"].append((name, part, 0))
            findings.append(("no_collision", f'"{name}" has ports on {len(needed)} sides; the box has no place where every one faces a wall'))
            continue
        r, slot, yaw = chosen
        if slot == "middle":
            rows[r]["middle"].append((name, part, yaw))
        else:
            rows[r][slot] = (name, part, yaw)

    depth = {r: max((footprint(p, y)[1] for _, p, y in _row_items(rows[r])), default=0.0) for r in rows}
    used = [r for r in rows if _row_items(rows[r])]
    rows_width = sum(depth[r] for r in used) + WIRE_GAP
    width = max(rows_width, motor_width, 20.0)
    inner_length = x_start + max((length(r) for r in rows), default=0.0)
    inner_length = max(inner_length, x_start + 20.0)

    # Positions, interior frame (0..length, 0..width), then the body frame (centred).
    placed: list[Placed] = []
    floor = wall
    hx, hy = inner_length / 2, width / 2
    x = 0.0
    for pair, depth_x in zip(motor_rows, slot_depths, strict=True):
        for k, (name, part) in enumerate(pair):
            yaw = 270 if k == 0 else 90  # the shaft (+x of the motor) to -y, then to +y
            fx, fy = footprint(part, yaw)
            cx = x + 2.0 + fx / 2
            cy = fy / 2 if k == 0 else width - fy / 2
            side = "-y" if k == 0 else "+y"
            placed.append(Placed(name, part, yaw, cx - hx, cy - hy, floor, f"in the base, shaft through the {PLAIN_SIDE[side]} wall", "axle"))
        x += depth_x
    for r in ("A", "B"):
        row = rows[r]
        items: list[tuple[str, LibraryPart, int, float]] = []
        cursor = x_start
        if row["alone"] is not None:
            items.append((*row["alone"], cursor))
        else:
            if row["start"] is not None:
                items.append((*row["start"], cursor))
                cursor += footprint(row["start"][1], row["start"][2])[0]
            for entry in row["middle"]:
                items.append((*entry, cursor))
                cursor += footprint(entry[1], entry[2])[0]
            if row["end"] is not None:
                fx = footprint(row["end"][1], row["end"][2])[0]
                items.append((*row["end"], inner_length - fx))
        for name, part, yaw, x0 in items:
            fx, fy = footprint(part, yaw)
            y0 = 0.0 if r == "A" else width - fy
            rest_z = floor + (POST_H if part.mount in ("posts", "top") and part.holes and part.hole_z == 0 else 0.0)
            where = f"in the base, along the {PLAIN_SIDE[row_wall[r]]} wall"
            if part.mount in ("posts", "top") and part.holes:
                where += f", on {len(part.holes)} screw posts"
            placed.append(Placed(name, part, yaw, x0 + fx / 2 - hx, y0 + fy / 2 - hy, rest_z, where, r))
    stack_parts(spec, stacked, placed, findings, check_size=True)

    # Channels for the wires: between the rows, and between the motors of each axle row.
    channels: list[tuple[str, float, float, float, float]] = []
    a_depth = depth["A"] if "A" in used else 0.0
    b_depth = depth["B"] if "B" in used else 0.0
    if width - a_depth - b_depth >= WIRE_GAP - 1e-9:
        channels.append(("wires_between_rows", x_start - hx, a_depth - hy, inner_length - hx, width - b_depth - hy))
    x = 0.0
    for index, (pair, depth_x) in enumerate(zip(motor_rows, slot_depths, strict=True)):
        low = footprint(pair[0][1], 270)[1]
        high = width - (footprint(pair[1][1], 90)[1] if len(pair) > 1 else 0.0)
        channels.append((f"wires_axle_{index + 1}", x - hx, low - hy, x + depth_x - hx, high - hy))
        x += depth_x

    tops = [p.keep_box[5] for p in placed]
    height = max([*tops, floor + WIRE_H, floor + 10.0]) - floor
    return Layout(inner_length, width, round(height, 3), placed, channels, findings)


def _row_items(row: Mapping[str, Any]) -> list[tuple[str, LibraryPart, int]]:
    return [x for x in (row["start"], row["end"], row["alone"]) if x is not None] + list(row["middle"])


def _yaw_facing(part: LibraryPart, side: str) -> int | None:
    """The turn that points every horizontal port of ``part`` at ``side``, or None."""
    needed = _sides(part)
    return next((y for y in (0, 90, 180, 270) if all(_SIDE_TURN[y][s] == side for s in needed)), None)


def _long_along_x(part: LibraryPart) -> int:
    return 0 if part.box[0] >= part.box[1] else 90


def motor_raise(part: LibraryPart, wall: float) -> float:
    """How far a car's motor sits above the floor, so the body clears the ground by ``GROUND_CLEARANCE``."""
    assert part.shaft is not None
    return WHEEL_D / 2 - GROUND_CLEARANCE - wall - part.shaft.at[1]


def layout_car(spec: Spec, settings: Settings) -> Layout:
    """Place the parts for a car: two motors at the back, shafts out through the -y and +y walls, raised so the body
    clears the ground; behind them a space so the wheels clear the rear corner posts; the other parts in a line down
    the middle (the one with a port at the front, its port through the front wall); small parts with a port at the
    back, their port through the rear wall; a wire path along the -y wall and between the motors."""
    wall = settings.wall
    floor = wall
    findings: list[tuple[str, str]] = []
    instances = _instances(spec)
    motors = [(n, p) for n, p in instances if _is_axle_motor(p)]
    stacked = [(n, p) for n, p in instances if p.mount == "stack"]
    rest = [(n, p) for n, p in instances if (n, p) not in motors and (n, p) not in stacked]
    if len(motors) != 2:
        findings.append(("no_collision", f"a car needs exactly two drive motors with a shaft out of one end; the list has {len(motors)}"))
    pair = motors[:2]
    with_ports = sorted((x for x in rest if _sides(x[1])), key=lambda np: (-np[1].box[0] * np[1].box[1], np[0]))
    front = with_ports[0] if with_ports else None
    plain = sorted((x for x in rest if not _sides(x[1])), key=lambda np: (-np[1].box[0] * np[1].box[1], np[0]))
    others = with_ports[1:]

    # The axle row. A motor's centre sits 2 mm + half its footprint in from the start of its slot.
    fx_motor = max((footprint(p, 90)[0] for _, p in pair), default=0.0)
    slot = fx_motor + 4.0
    setback = max(0.0, WHEEL_D / 2 + WHEEL_CLEAR - (2.0 + fx_motor / 2)) if pair else 0.0
    x_start = setback + slot if pair else 0.0
    motor_width = sum(footprint(p, 90)[1] for _, p in pair) + WIRE_GAP

    # Small parts with a port go at the back when the space behind the motors holds them, else beside the front part.
    back: list[tuple[str, LibraryPart, int]] = []
    beside: list[tuple[str, LibraryPart, int]] = []
    for name, part in others:
        yaw = _yaw_facing(part, "-x")
        if yaw is not None and footprint(part, yaw)[0] <= setback - 1.0 and not back:
            back.append((name, part, yaw))
            continue
        yaw = _yaw_facing(part, "+y")
        if yaw is None:
            findings.append(("no_collision", f'"{name}" has ports on {len(_sides(part))} sides; the car has no place where every one faces a wall'))
            yaw = 0
        beside.append((name, part, yaw))
    line: list[tuple[str, LibraryPart, int]] = [(n, p, _long_along_x(p)) for n, p in plain]
    if front is not None:
        yaw = _yaw_facing(front[1], "+x")
        if yaw is None:
            findings.append(("no_collision", f'"{front[0]}" has ports on {len(_sides(front[1]))} sides; only one side can face the front wall'))
            yaw = 0
        line.append((front[0], front[1], yaw))
    widest = max((footprint(p, y)[1] for _, p, y in line), default=0.0)
    width = max(motor_width, widest + 2 * WIRE_GAP, 20.0)
    length = x_start + sum(footprint(p, y)[0] for _, p, y in line)
    length = max(length, x_start + 20.0)
    hx, hy = length / 2, width / 2

    placed: list[Placed] = []
    for k, (name, part) in enumerate(pair):
        yaw = 270 if k == 0 else 90
        fx, fy = footprint(part, yaw)
        cx = setback + 2.0 + fx / 2
        cy = fy / 2 if k == 0 else width - fy / 2
        side = "-y" if k == 0 else "+y"
        z = floor + max(motor_raise(part, wall), 0.0)
        placed.append(Placed(name, part, yaw, cx - hx, cy - hy, z, f"in the base, at the back on a raised cradle, shaft through the {PLAIN_SIDE[side]} wall", "axle"))
    cursor = x_start
    for name, part, yaw in line:
        fx, fy = footprint(part, yaw)
        is_front = front is not None and name == front[0]
        rest_z = floor + (POST_H if part.mount in ("posts", "top") and part.holes and part.hole_z == 0 else 0.0)
        where = "in the base, at the front, its port through the front wall" if is_front else "in the base, down the middle"
        row = "A" if (is_front or part.warm) else "line"
        placed.append(Placed(name, part, yaw, cursor + fx / 2 - hx, 0.0, rest_z, where, row))
        cursor += fx
    for name, part, yaw in back:
        fx, fy = footprint(part, yaw)
        placed.append(Placed(name, part, yaw, fx / 2 - hx, 0.0, floor, "in the base, at the back, its port through the back wall", "back"))
    if beside:
        host = next(p for p in placed if front is not None and p.name == front[0]) if front is not None else None
        x0 = (host.keep_box[0] if host else x_start - hx) + 2.0
        for name, part, yaw in beside:
            fx, fy = footprint(part, yaw)
            placed.append(Placed(name, part, yaw, x0 + fx / 2, hy - fy / 2, floor, "in the base, along the right wall", "B"))
            x0 += fx
    stack_parts(spec, stacked, placed, findings, check_size=False)

    channels: list[tuple[str, float, float, float, float]] = []
    front_x0 = next((p.keep_box[0] for p in placed if front is not None and p.name == front[0]), length - hx)
    if front_x0 > x_start - hx + 1e-9:
        channels.append(("wires_side", x_start - hx, -hy, front_x0, -hy + WIRE_GAP))
    if len(pair) == 2:
        low = footprint(pair[0][1], 270)[1]
        high = width - footprint(pair[1][1], 90)[1]
        channels.append(("wires_axle", setback - hx, low - hy, setback + slot - hx, high - hy))

    tops = [p.keep_box[5] for p in placed]
    height = max([*tops, floor + WIRE_H, floor + 10.0]) - floor
    return Layout(length, width, round(height, 3), placed, channels, findings)


# --- Building the design (blocks only) -------------------------------------------------------------------------------


def _r(value: float) -> float:
    return round(value + 0.0, 4)


def _pt(*values: float) -> list[float]:
    return [_r(v) for v in values]


@dataclass
class Plan:
    """What ``plan_body`` made: the design, the parts' places, and the app's own checks."""

    spec: Spec
    settings: Settings
    body: str
    design: dict[str, Any]
    placed: list[Placed]
    openings: list[Opening]
    posts: list[tuple[str, float, float, float]]  # instance, x, y, post top z
    findings: list[tuple[str, str]]
    notes: list[str]
    hollow: tuple[float, float] | None = None  # sphere: bore diameter, height
    assembled: list[dict[str, Any]] = field(default_factory=list)  # car: how to show each wheel on its shaft

    @property
    def ok(self) -> bool:
        return not self.findings

    @property
    def batches(self) -> int:
        return len(self.design.get("parts", []))


def _component(p: Placed) -> list[dict[str, Any]]:
    """The part as the SDK's check-only item(s): its box grown by its keep-out clearance (sides and top), or, for a
    part held at a height (servo tabs), its own solids."""
    source = f"{p.part.source}; with its {p.part.clearance:g} mm keep-out clearance (Mold & Magic parts library)"
    length, width, height = p.part.box
    if p.part.hole_z > 0:
        out = []
        for solid in p.part.solids:
            sx, sy, sz = solid.size
            mx, my = p.point(solid.at[0] + sx / 2, solid.at[1] + sy / 2)
            out.append({"name": f"{p.name}_{solid.name}", "shape": "box", "size": _pt(sx, sy, sz),
                        "at": _pt(mx, my, p.z + solid.at[2]), "yaw": float(p.yaw), "source": source})
        return out
    c = p.keep
    return [{"name": p.name, "shape": "box", "size": _pt(length + 2 * c, width + 2 * c, height + c),
             "at": _pt(p.cx, p.cy, p.z), "yaw": float(p.yaw), "source": source}]


class _Walls:
    """Where the inside of the wall is, for a box or a cylinder."""

    def __init__(self, kind: str, length: float, width: float, radius: float, wall: float) -> None:
        self.kind, self.hx, self.hy, self.radius, self.wall = kind, length / 2, width / 2, radius, wall

    def inner(self, side: str, along: float) -> float:
        """Distance from the centre line to the inside of the wall on ``side``, at ``along`` on the other axis."""
        if self.kind == "box":
            return self.hx if side in ("-x", "+x") else self.hy
        return math.sqrt(max(self.radius**2 - along**2, 0.0))

    def outer(self, side: str, along: float) -> float:
        if self.kind == "box":
            return self.inner(side, along) + self.wall
        return math.sqrt(max((self.radius + self.wall) ** 2 - along**2, 0.0))


def _port_face(p: Placed, port_side: str, at: tuple[float, float]) -> tuple[float, float, float]:
    """The body point (x, y, z) of a port's centre on its face."""
    length, width, _ = p.part.box
    a, h = at
    if port_side in ("-x", "+x"):
        px, py = (0.0 if port_side == "-x" else length), a
    else:
        px, py = a, (0.0 if port_side == "-y" else width)
    x, y = p.point(px, py)
    return x, y, p.z + h


def _side_cut(walls: _Walls, side: str, centre: tuple[float, float, float], across: float, low: float, top: float) -> dict[str, Any]:
    """A notch through the wall on ``side``, ``across`` wide, from ``low`` up through the top of the wall."""
    x, y, _ = centre
    along = x if side in ("-y", "+y") else y
    face = abs(y) if side in ("-y", "+y") else abs(x)
    start = min(face, walls.inner(side, along)) - 0.01
    end = walls.outer(side, along) + 1.0
    mid = (start + end) / 2 * (1 if side in ("+x", "+y") else -1)
    depth = end - start
    height = top - low
    if side in ("-y", "+y"):
        return {"block": "cutout", "size": _pt(across, depth, height), "at": _pt(x, mid, low)}
    return {"block": "cutout", "size": _pt(depth, across, height), "at": _pt(mid, y, low)}


def _side_hole(walls: _Walls, side: str, x: float, y: float, z: float, diameter: float) -> dict[str, Any]:
    """A round hole straight through the flat wall on ``side`` (box bodies)."""
    if side == "-y":
        return {"block": "hole", "diameter": _r(diameter), "depth": _r(walls.wall + 1.0), "at": _pt(x, -walls.hy - walls.wall - 0.5, z), "axis": "y"}
    if side == "+y":
        return {"block": "hole", "diameter": _r(diameter), "depth": _r(walls.wall + 1.0), "at": _pt(x, walls.hy - 0.5, z), "axis": "y"}
    if side == "-x":
        return {"block": "hole", "diameter": _r(diameter), "depth": _r(walls.wall + 1.0), "at": _pt(-walls.hx - walls.wall - 0.5, y, z), "axis": "x"}
    return {"block": "hole", "diameter": _r(diameter), "depth": _r(walls.wall + 1.0), "at": _pt(walls.hx - 0.5, y, z), "axis": "x"}


def pumpkin_face(cx: float, cy: float, top: float, length: float, width: float) -> list[dict[str, Any]]:
    """A carved jack-o'-lantern face: shallow cuts into the lid's top (stepped triangle eyes and nose, a jagged
    mouth). The face looks toward +x (the front): its "up" is -x, its "right" is -y."""
    scale = min(length / 95.0, width / 75.0, 1.0)
    z = top - CARVE_DEPTH
    cuts: list[dict[str, Any]] = []

    def cut(a: float, b: float, wa: float, hb: float) -> None:
        # a: across the face (body -y), b: up the face (body -x); (a, b) is the centre of the cut.
        cuts.append({"block": "cutout", "size": _pt(hb * scale, wa * scale, CARVE_DEPTH + 1.0),
                     "at": _pt(cx - b * scale, cy - a * scale, z)})

    for side in (-1, 1):  # eyes: stepped triangles pointing up
        for step, w in enumerate((14.0, 9.0, 4.0)):
            cut(side * 16.0, 6.0 + 3.0 * step + 1.5, w, 3.0)
    for step, w in enumerate((8.0, 4.0)):  # nose
        cut(0.0, -4.0 + 3.0 * step + 1.5, w, 3.0)
    cut(0.0, -15.0, 44.0, 4.0)  # mouth, with teeth up and down
    for a in (-15.0, 0.0, 15.0):
        cut(a, -19.0, 6.0, 4.0)
    for a in (-7.5, 7.5):
        cut(a, -11.0, 6.0, 4.0)
    return cuts


def _diamonds_for_triangle(u: float, v: float, h: float, depth: int) -> list[tuple[float, float, float]]:
    """Squares turned 45 degrees (centre u, v and half their diagonal) that fill a triangle pointing up: base centre
    (u, v), height h, base 2h. Each square fills the top of a triangle and leaves two half-size triangles below it."""
    out: list[tuple[float, float, float]] = []

    def fill(mu: float, mv: float, ph: float, left: int) -> None:
        out.append((mu, mv + ph / 2, ph / 2))
        if left > 0:
            fill(mu - ph / 2, mv, ph / 2, left - 1)
            fill(mu + ph / 2, mv, ph / 2, left - 1)

    fill(u, v, h, depth)
    return out


def lantern_face(front: float, base_top: float, lid_t: float, half_width: float) -> tuple[list[dict[str, Any]], float]:
    """A bold jack-o'-lantern face cut right through the lid, so a light inside shines out: two triangle eyes and a
    triangle nose pointing up, and a jagged grin of overlapping squares (their corners make the teeth). Every cut is
    a straight cut through a flat plate, so it prints without support. The face looks toward +x (the front): its "up"
    is -x. Returns the cuts and the x of the top of the face (for the stem)."""
    scale = min(1.0, half_width / 26.0)
    centre = front - 8.0 - 19.0 * scale
    z, height = base_top - 0.5, lid_t + 1.0
    cuts: list[dict[str, Any]] = []

    def square(u: float, v: float, half: float) -> None:
        side = half * scale * math.sqrt(2.0) + FACE_GROW
        cuts.append({"block": "cutout", "size": _pt(side, side, height), "at": _pt(centre - v * scale, -u * scale, z), "yaw": 45.0})

    for su in (-1.0, 1.0):  # eyes
        for u, v, half in _diamonds_for_triangle(su * 12.0, 8.0, 8.0, 2):
            square(u, v, half)
    for u, v, half in _diamonds_for_triangle(0.0, -1.0, 5.0, 2):  # nose
        square(u, v, half)
    for k in range(-3, 4):  # the grin: a curve of overlapping squares
        square(7.0 * k, -14.0 + 3.0 * (k / 3.0) ** 2, 5.0)
    return cuts, centre - 16.0 * scale


def _d_hole(x: float, y: float, z: float, height: float) -> list[dict[str, Any]]:
    """A D-shaped hole for the 3 mm D shaft, from straight cuts inside the D (the flat toward +y): a round side of
    1.5 mm radius and the flat at D_ACROSS_FLAT from the round side, both D_FIT larger."""
    r = 1.5 + D_FIT
    flat = D_ACROSS_FLAT - 1.5 + D_FIT
    cuts: list[dict[str, Any]] = []
    for half in (0.4, 0.8, math.sqrt(r * r - flat * flat), 1.35, 1.5):
        bottom = -math.sqrt(r * r - half * half)
        top = min(flat, -bottom)
        cuts.append({"block": "cutout", "size": _pt(2 * half, top - bottom, height), "at": _pt(x, y + (top + bottom) / 2, z)})
    return cuts


def wheel_features(x: float, y: float) -> list[dict[str, Any]]:
    """A drive wheel in print pose (flat, its inner face down): tyre with tread grooves across it, web with
    lightening holes, hub with the D-shaped hole."""
    r = WHEEL_D / 2
    feats: list[dict[str, Any]] = [
        {"block": "tube", "outer": WHEEL_D, "inner": _r(WHEEL_D - 2 * WHEEL_RIM), "height": WHEEL_W, "at": _pt(x, y, 0)},
        {"block": "cylinder", "diameter": _r(WHEEL_D - 2 * WHEEL_RIM + 1.0), "height": WHEEL_WEB, "at": _pt(x, y, 0)},
        {"block": "cylinder", "diameter": WHEEL_HUB_D, "height": WHEEL_W, "at": _pt(x, y, 0)},
        {"block": "hole", "diameter": WHEEL_HOLE_D, "depth": _r(WHEEL_WEB + 1.0), "at": _pt(x + 11.0, y, -0.5),
         "repeat": {"count": WHEEL_HOLES, "around": _pt(x, y)}},
        # From GROOVE_DEPTH inside the tread to 1.4 mm outside it: the wall check's sample points on the groove's
        # sides then stay well clear of the tread itself, where the land would read as a thin sliver.
        {"block": "cutout", "size": _pt(GROOVE_DEPTH + 1.4, GROOVE_W, WHEEL_W + 1.0), "at": _pt(x + r + (1.4 - GROOVE_DEPTH) / 2, y, -0.5),
         "repeat": {"count": WHEEL_GROOVES, "around": _pt(x, y)}},
    ]
    return feats + _d_hole(x, y, -0.5, WHEEL_W + 1.0)


def posed_vertices(vertices: Sequence[float], pose: Mapping[str, Any]) -> list[float]:
    """A part's vertices (flat x, y, z list) moved from print pose to where it sits on the car: turned ``turn``
    degrees (90 or -90) about the x axis through ``from``, then moved to ``to``."""
    fx, fy, fz = (float(v) for v in pose["from"])
    tx, ty, tz = (float(v) for v in pose["to"])
    s = 1.0 if pose["turn"] == 90 else -1.0
    out: list[float] = []
    for i in range(0, len(vertices) - 2, 3):
        dx, dy, dz = vertices[i] - fx, vertices[i + 1] - fy, vertices[i + 2] - fz
        out += [round(tx + dx, 4), round(ty - s * dz, 4), round(tz + s * dy, 4)]
    return out


def _box_or_cylinder(spec: Spec, settings: Settings, kind: str, car: bool = False) -> Plan:
    wall, fit = settings.wall, settings.fit
    lay = layout_car(spec, settings) if car else layout_parts(spec, settings)
    findings = list(lay.findings)
    notes: list[str] = []
    hx, hy = lay.length / 2, lay.width / 2
    radius = math.hypot(hx, hy) + 0.5
    walls = _Walls(kind, lay.length, lay.width, radius, wall)
    base_h = wall + lay.height
    lid_t = max(wall, 2.0)
    boss_r = BOSS_D / 2
    if kind == "box":
        bosses = [(sx * (hx + boss_r), sy * (hy + boss_r)) for sx in (-1, 1) for sy in (-1, 1)]
        shell: list[dict[str, Any]] = [
            {"block": "shell", "size": _pt(lay.length + 2 * wall, lay.width + 2 * wall, base_h), "wall": wall, "at": _pt(0, 0, 0)}
        ]
        lid_plate: list[dict[str, Any]] = [{"block": "box", "size": _pt(lay.length + 2 * wall, lay.width + 2 * wall, lid_t), "at": _pt(0, 0, base_h)}]
    else:
        outer_d = 2 * (radius + wall)
        rc = radius + boss_r
        bosses = [(rc * math.cos(math.radians(a)), rc * math.sin(math.radians(a))) for a in (45, 135, 225, 315)]
        shell = [
            {"block": "cylinder", "diameter": _r(outer_d), "height": _r(wall), "at": _pt(0, 0, 0)},
            {"block": "tube", "outer": _r(outer_d), "inner": _r(2 * radius), "height": _r(base_h - wall), "at": _pt(0, 0, wall)},
        ]
        lid_plate = [{"block": "cylinder", "diameter": _r(outer_d), "height": _r(lid_t), "at": _pt(0, 0, base_h)}]
    base: list[dict[str, Any]] = list(shell)
    base += [{"block": "standoff", "outer": BOSS_D, "hole": PILOT_D, "height": _r(base_h), "at": _pt(x, y, 0)} for x, y in bosses]
    lid: list[dict[str, Any]] = list(lid_plate)
    lid += [{"block": "cylinder", "diameter": BOSS_D, "height": _r(lid_t), "at": _pt(x, y, base_h)} for x, y in bosses]
    lid_hole_d = SCREW_D + 2 * fit
    lid += [{"block": "hole", "diameter": _r(lid_hole_d), "depth": _r(lid_t), "at": _pt(x, y, base_h)} for x, y in bosses]

    openings: list[Opening] = []
    posts: list[tuple[str, float, float, float]] = []
    cuts: list[dict[str, Any]] = []
    holes_at: dict[str, list[tuple[float, float]]] = {s: [] for s in HORIZONTAL}  # wall -> (centre along, half width)

    for p in lay.placed:
        part = p.part
        # Screw posts at the mounting holes.
        if part.holes and part.mount in ("posts", "top") and part.hole_diameter:
            top = p.z + part.hole_z
            pilot = max(part.hole_diameter - 0.5, 1.0)
            length, width, _ = part.box
            for hx_, hy_ in part.holes:
                edge = min(hx_, hy_, length - hx_, width - hy_)
                outer = min(part.hole_diameter + 2.4, 2 * (edge + part.clearance))
                outer = max(outer, pilot + 1.6)
                x, y = p.point(hx_, hy_)
                base.append({"block": "standoff", "outer": _r(outer), "hole": _r(pilot), "height": _r(top - wall), "at": _pt(x, y, wall)})
                posts.append((p.name, x, y, top))
        # Openings for the ports.
        for port in part.ports:
            if port.side == "top":
                x, y = p.point(*port.at)
                across, deep = port.size if p.yaw in (0, 180) else (port.size[1], port.size[0])
                lid.append({"block": "cutout", "size": _pt(across + 2 * PORT_MARGIN, deep + 2 * PORT_MARGIN, lid_t + 1.0), "at": _pt(x, y, base_h - 0.5)})
                openings.append(Opening(p.name, port.name, "window", (x, y, base_h), (across + 2 * PORT_MARGIN, deep + 2 * PORT_MARGIN), "lid", base_h - (p.z + part.box[2])))
                continue
            if port.side == "bottom":
                continue
            side = p.side(port.side)
            centre = _port_face(p, port.side, port.at)
            across = port.size[0] + 2 * PORT_MARGIN
            low = max(centre[2] - port.size[1] / 2 - PORT_MARGIN, 1.0)
            cuts.append(_side_cut(walls, side, centre, across, low, base_h + 1.0))
            along = centre[0] if side in ("-y", "+y") else centre[1]
            face = abs(centre[1]) if side in ("-y", "+y") else abs(centre[0])
            distance = walls.inner(side, along) - face
            holes_at[side].append((along, across / 2))
            openings.append(Opening(p.name, port.name, "notch", centre, (across, port.size[1] + 2 * PORT_MARGIN), side, round(distance, 3)))
            if distance > part.clearance + 0.5:
                notes.append(f'the {port.name} port of "{p.name}" is {distance:.1f} mm in from the {PLAIN_SIDE[side]} wall; a short cable reaches it')
        # Motor shafts and their face screws through the side wall.
        if _is_axle_motor(part) and part.shaft is not None:
            shaft = part.shaft
            side = p.side(shaft.side)
            centre = _port_face(p, shaft.side, shaft.at)
            d = shaft.diameter + 2 * fit
            if kind == "box":
                cuts.append(_side_hole(walls, side, centre[0], centre[1], centre[2], d))
                kind_cut = "hole"
            else:
                cuts.append(_side_cut(walls, side, centre, d, centre[2] - d / 2, base_h + 1.0))
                kind_cut = "slot"
            holes_at[side].append((centre[0], d / 2))
            openings.append(Opening(p.name, "shaft", kind_cut, centre, (d, d), side, round(walls.inner(side, centre[0]) - abs(centre[1]), 3)))
            if part.face_holes and kind == "box":
                fd, offsets = part.face_holes
                for off in offsets:
                    cuts.append(_side_hole(walls, side, centre[0] + off, centre[1], centre[2], fd + 2 * fit))
                    holes_at[side].append((centre[0] + off, (fd + 2 * fit) / 2))
            # Two cradle walls hold the motor on the floor (a car's motor also sits on a block that raises it).
            fx, fy = footprint(part, p.yaw)
            lift = p.z - wall
            if lift > 1e-9:
                base.append({"block": "box", "size": _pt(fx - 2 * part.clearance, fy - 2 * part.clearance, lift), "at": _pt(p.cx, p.cy, wall)})
            for sx in (-1, 1):
                cx = p.cx + sx * (fx / 2 + 1.0)
                span = fy - 6.0
                cy = p.cy + (1.0 if side == "-y" else -1.0)
                base.append({"block": "box", "size": _pt(2.0, span, lift + min(6.0, part.box[2] * 0.6)), "at": _pt(cx, cy, wall)})

    # Vents beside warm parts: a row of round holes in the wall next to them (lid slots in a cylinder).
    for p in lay.placed:
        if not p.part.warm or p.row not in ("A", "B"):
            continue
        side = "-y" if p.row == "A" else "+y"
        x0, _, _, x1, _, _ = p.keep_box
        if kind == "box":
            z = min(max(p.z + p.part.box[2] / 2, wall + VENT_D), base_h - VENT_D)
            x = x0 + VENT_D
            while x <= x1 - VENT_D + 1e-9:
                clear = all(abs(x - along) >= half + VENT_D / 2 + 1.5 for along, half in holes_at[side])
                if clear and abs(x) <= walls.hx - VENT_D:
                    cuts.append(_side_hole(walls, side, x, 0.0, z, VENT_D))
                x += VENT_STEP
        else:
            for k in range(3):
                y = p.cy + (k - 1) * VENT_STEP
                lid.append({"block": "slot", "length": _r(min(p.size[0] * 0.6, 30.0)), "width": VENT_D, "depth": _r(lid_t), "at": _pt(p.cx, y, base_h)})
        notes.append(f'"{p.name}" runs warm: vents next to it')
    base += cuts

    if spec.style == "jack_o_lantern" and car:
        face_cuts, face_top = lantern_face(hx + wall, base_h, lid_t, hy + wall - 6.0)
        lid += face_cuts
        lid.append({"block": "cylinder", "diameter": 8.0, "height": 6.0, "at": _pt(face_top - 10.0, 0.0, base_h + lid_t)})
        notes.append("the face is cut right through the lid, so a light inside shines out")
    elif spec.style == "jack_o_lantern":
        span_x = lay.length + 2 * wall if kind == "box" else 2 * radius / math.sqrt(2)
        span_y = lay.width + 2 * wall if kind == "box" else 2 * radius / math.sqrt(2)
        lid += pumpkin_face(0.0, 0.0, base_h + lid_t, span_x, span_y)
        stem_b = min(30.0 * min(span_x / 95.0, 1.0), span_x / 2 - 8.0)
        lid.append({"block": "cylinder", "diameter": 8.0, "height": 6.0, "at": _pt(-stem_b, 0.0, base_h + lid_t)})
        notes.append("the carved face is 0.6 mm deep: surface detail only")

    components: list[dict[str, Any]] = []
    for p in lay.placed:
        components += _component(p)
    for name, x0, y0, x1, y1 in lay.channels:
        components.append({"name": name, "shape": "box", "size": _pt(x1 - x0, y1 - y0, WIRE_H), "at": _pt((x0 + x1) / 2, (y0 + y1) / 2, wall),
                           "source": f"the wire path between the parts, {WIRE_GAP:g} mm wide and {WIRE_H:g} mm high (Mold & Magic)"})
    parts: list[dict[str, Any]] = [{"name": "base", "features": base}, {"name": "lid", "features": lid}]
    joins: list[dict[str, Any]] = [{"parts": ["base", "lid"], "by": "screws", "screws": len(bosses)}]
    assembled: list[dict[str, Any]] = []
    if car:
        # The skid under the front: as tall as the ground clearance, held by two screws down through the floor.
        skid_x = hx - SKID_D / 2 - 8.0
        screws_at = [(skid_x, -SKID_SCREW_SPACING / 2), (skid_x, SKID_SCREW_SPACING / 2)]
        base += [{"block": "hole", "diameter": _r(SCREW_D + 2 * fit), "depth": _r(wall + 1.0), "at": _pt(x, y, -0.5)} for x, y in screws_at]
        skid: list[dict[str, Any]] = [{"block": "cylinder", "diameter": SKID_D, "height": GROUND_CLEARANCE, "at": _pt(skid_x, 0, -GROUND_CLEARANCE)}]
        skid += [{"block": "hole", "diameter": PILOT_D, "depth": 6.5, "at": _pt(x, y, -6.0)} for x, y in screws_at]
        parts.append({"name": "skid", "features": skid})
        joins.append({"parts": ["base", "skid"], "by": "screws", "screws": len(screws_at)})
        # The wheels, flat beside the body as they print; ``assembled`` turns each onto its shaft.
        r = WHEEL_D / 2
        for p in lay.placed:
            axle = p.part.shaft
            if axle is None or not _is_axle_motor(p.part):
                continue
            side = p.side(axle.side)
            sign = -1.0 if side == "-y" else 1.0
            sxw, _, szw = _port_face(p, axle.side, axle.at)
            name = "wheel_left" if side == "-y" else "wheel_right"
            wx, wy = -hx / 2, sign * (hy + wall + 10.0 + r)
            parts.append({"name": name, "features": wheel_features(wx, wy)})
            assembled.append({"part": name, "turn": 90 if sign < 0 else -90, "from": _pt(wx, wy, 0.0),
                              "to": _pt(sxw, sign * (hy + wall + WHEEL_GAP), szw)})
            engagement = axle.length - p.part.clearance - wall - WHEEL_GAP
            if engagement < MIN_ENGAGEMENT - 1e-9:
                findings.append(("joins", f'the shaft of "{p.name}" reaches only {engagement:.1f} mm into its wheel\'s hub; it needs {MIN_ENGAGEMENT:g} mm'))
            if sxw - r < -hx + WHEEL_CLEAR - 1e-6:
                findings.append(("no_collision", f'the wheel on "{p.name}" would rub on the rear corner posts'))
            if abs((szw - r) + GROUND_CLEARANCE) > 1e-6:
                findings.append(("no_collision", f'the wheel on "{p.name}" does not stand level with the skid; the motor is too low'))
        notes.append(f"stands on three points: two {WHEEL_D:g} mm wheels and a skid, {GROUND_CLEARANCE:g} mm off the ground")
        notes.append(f"the wheels' D-shaped hole assumes {D_ACROSS_FLAT:g} mm across the shaft's flat: print one wheel first and try it")
    design = {
        "name": spec.name,
        "printer": {"bed": list(settings.bed), "nozzle": settings.nozzle},
        "components": components,
        "parts": parts,
        "joins": joins,
    }
    plan = Plan(spec, settings, "car" if car else kind, design, lay.placed, openings, posts, findings, notes, assembled=assembled)
    plan.findings += check_box_joins(plan, bosses, lid_hole_d)
    plan.findings += check_room(plan)
    plan.findings += check_bed(plan)
    return plan


# --- Sphere: bands and caps in print pose ----------------------------------------------------------------------------


@dataclass(frozen=True)
class SphereShape:
    radius: float
    z45: float  # height of the 45 degree plane above the equator
    bore: float  # radius of the hollow
    pin_rho: float
    pin_d: float
    pin_h: float
    hole_d: float
    cap_hole_depth: float
    equator_hole_depth: float


def sphere_shape(diameter: float, settings: Settings) -> SphereShape:
    radius = diameter / 2
    z45 = radius * math.sqrt(0.5)
    ring_outer = z45  # the band's top ring reaches the 45 degree circle (radius = z45)
    bore = round(ring_outer - max(10.0, radius * 0.2), 3)
    pin_d = 2.4
    return SphereShape(
        radius=radius, z45=z45, bore=bore, pin_rho=round(bore + 3.0, 3), pin_d=pin_d, pin_h=2.5,
        hole_d=pin_d + 2 * settings.fit, cap_hole_depth=3.0, equator_hole_depth=4.0,
    )


def _sphere(spec: Spec, settings: Settings) -> Plan:
    diameter = spec.diameter or 100.0
    s = sphere_shape(diameter, settings)
    angles = [90.0 + 120.0 * k for k in range(3)]
    pins = [(s.pin_rho * math.cos(math.radians(a)), s.pin_rho * math.sin(math.radians(a))) for a in angles]

    def band(ox: float) -> list[dict[str, Any]]:
        feats: list[dict[str, Any]] = []
        # Steps every SLAB mm, merged near the equator until the radius drops by at least MIN_STEP: no sliver steps.
        z0, z = 0.0, 0.0
        last_r = s.radius
        while z0 < s.z45 - 1e-9:
            z = min(z + SLAB, s.z45)
            r = math.sqrt(s.radius**2 - z**2)
            if last_r - r < MIN_STEP and z < s.z45 - 1e-9:
                continue
            feats.append({"block": "tube", "outer": _r(2 * r), "inner": _r(2 * s.bore), "height": _r(z - z0), "at": _pt(ox, 0, z0)})
            z0, last_r = z, r
        feats += [{"block": "cylinder", "diameter": s.pin_d, "height": s.pin_h, "at": _pt(ox + x, y, s.z45)} for x, y in pins]
        feats += [{"block": "hole", "diameter": _r(s.hole_d), "depth": s.equator_hole_depth, "at": _pt(ox + x, y, 0)} for x, y in pins]
        return feats

    def cap(ox: float, stem: bool) -> list[dict[str, Any]]:
        feats: list[dict[str, Any]] = []
        k = 0
        top = 0.0
        while True:
            z1 = s.z45 + (k + 1) * SLAB
            if z1 >= s.radius:
                break
            r = math.sqrt(s.radius**2 - z1**2)
            if r < 4.0:
                break
            feats.append({"block": "cylinder", "diameter": _r(2 * r), "height": SLAB, "at": _pt(ox, 0, k * SLAB)})
            top = (k + 1) * SLAB
            k += 1
        feats += [{"block": "hole", "diameter": _r(s.hole_d), "depth": s.cap_hole_depth, "at": _pt(ox + x, y, 0)} for x, y in pins]
        if stem:
            feats.append({"block": "cylinder", "diameter": 8.0, "height": 10.0, "at": _pt(ox, 0, top)})
        return feats

    # Side by side along x with 10 mm gaps, the row centred on x = 0 (small coordinates keep the STL exact).
    cap_w = 2 * s.z45
    row = 2 * diameter + 2 * cap_w + 3 * s.pin_d + 6 * LAYOUT_GAP
    left = -row / 2
    x_band1 = left + diameter / 2
    x_band2 = x_band1 + diameter + LAYOUT_GAP
    x_cap1 = x_band2 + diameter / 2 + LAYOUT_GAP + cap_w / 2
    x_cap2 = x_cap1 + cap_w + LAYOUT_GAP
    x_dowel = x_cap2 + cap_w / 2 + LAYOUT_GAP + s.pin_d / 2
    dowel_h = 2 * s.equator_hole_depth - 0.4
    parts = [
        {"name": "band_top", "features": band(x_band1)},
        {"name": "band_bottom", "features": band(x_band2)},
        {"name": "cap_top", "features": cap(x_cap1, True)},  # the pumpkin's stem
        {"name": "cap_bottom", "features": cap(x_cap2, False)},
    ]
    for k in range(3):
        parts.append({"name": f"dowel_{k + 1}", "features": [
            {"block": "cylinder", "diameter": s.pin_d, "height": _r(dowel_h), "at": _pt(x_dowel + k * (s.pin_d + LAYOUT_GAP), 0, 0)}
        ]})
    design = {"name": spec.name, "printer": {"bed": list(settings.bed), "nozzle": settings.nozzle}, "parts": parts}
    plan = Plan(spec, settings, "sphere", design, [], [], [], [], [
        "laid out as printed: each band equator face down, each cap flat face down, one part per print job",
        f"the hollow inside is {2 * s.bore:.1f} mm across and {2 * s.z45:.1f} mm tall",
    ], hollow=(2 * s.bore, 2 * s.z45))
    plan.findings += check_sphere_joins(plan, s, dowel_h)
    plan.findings += check_sphere_room(plan, s)
    plan.findings += check_bed(plan)
    return plan


def _fits_cylinder(box: tuple[float, float, float], diameter: float, height: float) -> bool:
    a, b, c = box
    return any(math.hypot(u, v) <= diameter + 1e-9 and w <= height + 1e-9 for u, v, w in ((a, b, c), (a, c, b), (b, c, a)))


def check_sphere_room(plan: Plan, s: SphereShape) -> list[tuple[str, str]]:
    """The listed parts, side by side with their clearance, must fit the hollow; else the part that does not."""
    diameter, height = 2 * s.bore, 2 * s.z45
    total: tuple[float, float, float] | None = None
    for name, part in _instances(plan.spec):
        c = part.clearance
        size = (part.box[0] + 2 * c, part.box[1] + 2 * c, part.box[2] + 2 * c)
        if not _fits_cylinder(size, diameter, height):
            return [("no_collision", f'"{name}" ({size[0]:g} x {size[1]:g} x {size[2]:g} mm with its clearance) does not fit '
                     f"inside the sphere's hollow ({diameter:.1f} mm across, {height:.1f} mm tall); choose a bigger ball or Box")]
        if total is None:
            total = size
            continue
        # The combined box: the new part beside the others along one axis, turned the way that keeps it smallest.
        trials: list[tuple[float, float, float]] = []
        for p in {(size[i], size[j], size[k]) for i, j, k in ((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0))}:
            for axis in range(3):
                dims = [max(total[n], p[n]) for n in range(3)]
                dims[axis] = total[axis] + p[axis]
                trials.append((dims[0], dims[1], dims[2]))
        fitting = [t for t in trials if _fits_cylinder(t, diameter, height)]
        if not fitting:
            best = min(trials, key=lambda t: t[0] * t[1] * t[2])
            return [("no_collision", f'"{name}" does not fit inside the sphere\'s hollow ({diameter:.1f} mm across, {height:.1f} mm tall) '
                     f"with the parts before it: together they need at least {best[0]:.1f} x {best[1]:.1f} x {best[2]:.1f} mm")]
        total = min(fitting, key=lambda t: (t[0] * t[1] * t[2], t))
    return []


# --- Checks by dimensions --------------------------------------------------------------------------------------------


def _same_places(a: Sequence[tuple[float, float]], b: Sequence[tuple[float, float]], tolerance: float = 0.05) -> bool:
    left = sorted((round(x, 3), round(y, 3)) for x, y in a)
    right = sorted((round(x, 3), round(y, 3)) for x, y in b)
    return len(left) == len(right) and all(abs(p[0] - q[0]) <= tolerance and abs(p[1] - q[1]) <= tolerance for p, q in zip(left, right, strict=True))


def check_box_joins(plan: Plan, bosses: Sequence[tuple[float, float]], lid_hole_d: float) -> list[tuple[str, str]]:
    """Base and lid: the lid's screw holes sit over the posts, clear the screw by the fit, and the pilot bites."""
    found: list[tuple[str, str]] = []
    parts = {p["name"]: p["features"] for p in plan.design["parts"]}
    posts = [(f["at"][0], f["at"][1]) for f in parts["base"] if f["block"] == "standoff" and f["outer"] == BOSS_D]
    holes = [(f["at"][0], f["at"][1]) for f in parts["lid"] if f["block"] == "hole"]
    if not _same_places(posts, holes):
        found.append(("joins", "the lid's screw holes do not sit over the base's corner posts"))
    if lid_hole_d + 1e-9 < SCREW_D + 2 * plan.settings.fit:
        found.append(("joins", f"the lid's screw holes ({lid_hole_d:g} mm) are too tight for M2.5 screws with {plan.settings.fit:g} mm clearance"))
    if not PILOT_D < SCREW_D:
        found.append(("joins", "the corner posts' pilot holes are not smaller than the screws"))
    return found


def check_sphere_joins(plan: Plan, s: SphereShape, dowel_h: float) -> list[tuple[str, str]]:
    """Bands and caps: pins and holes on the same circle and angles, holes larger by the fit on each side, pins no
    longer than the holes are deep."""
    found: list[tuple[str, str]] = []
    parts = {p["name"]: p["features"] for p in plan.design["parts"]}
    fit = plan.settings.fit

    def holes(name: str, z: float) -> list[tuple[float, float, float, float]]:
        ox = parts[name][0]["at"][0]  # the first block is centred on the part's axis
        return [(f["at"][0] - ox, f["at"][1], f["diameter"], f["depth"]) for f in parts[name] if f["block"] == "hole" and abs(f["at"][2] - z) < 1e-6]

    def pins(name: str) -> list[tuple[float, float, float, float]]:
        ox = parts[name][0]["at"][0]
        return [(f["at"][0] - ox, f["at"][1], f["diameter"], f["height"]) for f in parts[name] if f["block"] == "cylinder" and abs(f["at"][2] - s.z45) < 1e-3]

    for band, cap in (("band_top", "cap_top"), ("band_bottom", "cap_bottom")):
        band_pins = pins(band)
        cap_holes = holes(cap, 0.0)
        if not _same_places([(x, y) for x, y, _, _ in band_pins], [(x, y) for x, y, _, _ in cap_holes]):
            found.append(("joins", f'the pins of "{band}" do not line up with the holes of "{cap}"'))
        for (_, _, pd, ph), (_, _, hd, depth) in zip(band_pins, cap_holes, strict=False):
            if abs((hd - pd) - 2 * fit) > 0.01:
                found.append(("joins", f'the holes of "{cap}" ({hd:g} mm) do not fit the {pd:g} mm pins of "{band}" with {fit:g} mm clearance'))
            if ph > depth:
                found.append(("joins", f'the pins of "{band}" ({ph:g} mm) are longer than the holes of "{cap}" are deep ({depth:g} mm)'))
    top = holes("band_top", 0.0)
    bottom = holes("band_bottom", 0.0)
    # Turned over, the bottom band's equator holes are mirrored in y.
    if not _same_places([(x, y) for x, y, _, _ in top], [(x, -y) for x, y, _, _ in bottom]) and not _same_places(
        [(x, y) for x, y, _, _ in top], [(x, y) for x, y, _, _ in bottom]
    ):
        found.append(("joins", "the equator holes of the two bands do not line up"))
    for _, _, hd, depth in top:
        if abs((hd - s.pin_d) - 2 * fit) > 0.01:
            found.append(("joins", f"the equator holes ({hd:g} mm) do not fit the {s.pin_d:g} mm dowels with {fit:g} mm clearance"))
        if dowel_h > 2 * depth:
            found.append(("joins", "the dowels are longer than the two equator holes are deep together"))
        break
    return found


def check_room(plan: Plan) -> list[tuple[str, str]]:
    """The parts' keep-out boxes stay inside the body and apart; every port has its opening and every shaft its
    hole, on its axis and larger than the shaft by the fit."""
    found: list[tuple[str, str]] = []
    boxes = [(p, p.keep_box) for p in plan.placed if not p.where.startswith("on top of")]
    for i, (a, ka) in enumerate(boxes):
        for b, kb in boxes[i + 1 :]:
            if all(ka[k] < kb[k + 3] - 1e-6 and kb[k] < ka[k + 3] - 1e-6 for k in range(3)):
                found.append(("no_collision", f'"{a.name}" and "{b.name}" overlap once their clearance is counted'))
    for p in plan.placed:
        for port in p.part.ports:
            if port.side == "bottom":
                continue
            if not any(o.instance == p.name and o.port == port.name for o in plan.openings):
                found.append(("no_collision", f'the {port.name} port of "{p.name}" has no opening'))
        if _is_axle_motor(p.part) and p.part.shaft is not None:
            shaft = next((o for o in plan.openings if o.instance == p.name and o.port == "shaft"), None)
            if shaft is None:
                found.append(("no_collision", f'the shaft of "{p.name}" has no hole'))
            elif shaft.size[0] + 1e-9 < p.part.shaft.diameter + 2 * plan.settings.fit:
                found.append(("no_collision", f'the shaft hole of "{p.name}" is too small for its {p.part.shaft.diameter:g} mm shaft'))
    return found


_ROUND = 1 / math.cos(math.pi / 64)  # the SDK draws round blocks as 64-sided polygons outside the circle


def _join_box(feature: Mapping[str, Any]) -> tuple[float, float, float, float, float, float] | None:
    """The bounding box of one join block of this module's designs (box, shell, cylinder, tube, standoff), with its
    repeats; None for a cut."""
    block = feature["block"]
    yaw = math.radians(float(feature.get("yaw", 0.0)))
    if block in ("box", "shell"):
        sx, sy, sz = (float(v) for v in feature["size"])
        half = (abs(math.cos(yaw)) * sx / 2 + abs(math.sin(yaw)) * sy / 2, abs(math.sin(yaw)) * sx / 2 + abs(math.cos(yaw)) * sy / 2)
    elif block in ("cylinder", "tube", "standoff"):
        r = float(feature["diameter" if block == "cylinder" else "outer"]) / 2 * _ROUND
        sz, half = float(feature["height"]), (r, r)
    else:
        return None
    x, y, z = (float(v) for v in feature["at"])
    places = [(x, y, z)]
    repeat = feature.get("repeat")
    if isinstance(repeat, Mapping):
        count = int(repeat["count"])
        if "step" in repeat:
            dx, dy, dz = (float(v) for v in repeat["step"])
            places = [(x + k * dx, y + k * dy, z + k * dz) for k in range(count)]
        else:
            cx, cy = (float(v) for v in repeat["around"])
            reach = math.hypot(x - cx, y - cy) + math.hypot(*half)  # every copy lies within this circle
            return (cx - reach, cy - reach, z, cx + reach, cy + reach, z + sz)
    return (min(p[0] for p in places) - half[0], min(p[1] for p in places) - half[1], min(p[2] for p in places),
            max(p[0] for p in places) + half[0], max(p[1] for p in places) + half[1], max(p[2] for p in places) + sz)


def part_size(features: Sequence[Mapping[str, Any]]) -> tuple[float, float, float]:
    """A printed part's length, width and height in print pose: the bounding box of its join blocks."""
    boxes = [b for b in (_join_box(f) for f in features) if b is not None]
    if not boxes:
        return (0.0, 0.0, 0.0)
    return tuple(max(b[k + 3] for b in boxes) - min(b[k] for b in boxes) for k in range(3))  # type: ignore[return-value]


def check_bed(plan: Plan) -> list[tuple[str, str]]:
    """Every printed part fits the printer's bed, also turned 90 degrees on it (the SDK's ``fits_bed``, "Fits your
    printer", by dimensions)."""
    found: list[tuple[str, str]] = []
    length, width, height = plan.settings.bed
    for part in plan.design.get("parts", []):
        dx, dy, dz = part_size(part["features"])
        sizes = ((max(dx, dy), max(length, width)), (min(dx, dy), min(length, width)), (dz, height))
        if any(measured > allowed + 1e-9 for measured, allowed in sizes):
            found.append(("fits_bed", f'"{part["name"]}" is {dx:.1f} x {dy:.1f} x {dz:.1f} mm and does not fit your printer\'s '
                          f"{length:g} x {width:g} x {height:g} mm bed, even turned 90 degrees"))
    return found


# --- Entry points ----------------------------------------------------------------------------------------------------


def plan_body(spec: Spec, printer: Mapping[str, Any] | None = None) -> Plan:
    """Place the parts and make the design. The spec's own printer wins over ``printer`` (the saved one)."""
    settings = settings_for(spec.printer if spec.printer is not None else printer)
    if spec.body == "sphere":
        return _sphere(spec, settings)
    if spec.body in ("box", "cylinder"):
        return _box_or_cylinder(spec, settings, spec.body)
    if spec.body == "car":
        return _box_or_cylinder(spec, settings, "box", car=True)
    box, cylinder = _box_or_cylinder(spec, settings, "box"), _box_or_cylinder(spec, settings, "cylinder")
    box_area = _footprint_area(box)
    chosen = box if box_area <= _footprint_area(cylinder) or not cylinder.ok else cylinder
    chosen.notes.insert(0, f"Kiro chose {chosen.body.capitalize()}: it holds the parts with the smaller footprint")
    return chosen


def _footprint_area(plan: Plan) -> float:
    first = plan.design["parts"][0]["features"][0]
    if first["block"] == "shell":
        return float(first["size"][0] * first["size"][1])
    return float(first["diameter"] ** 2)


def summary(plan: Plan) -> dict[str, Any]:
    """The "Parts inside" summary the page shows next to the checks."""
    rows: list[dict[str, Any]] = []
    involved = {name for _, text in plan.findings for name in _quoted(text)}
    names = labels(plan.spec)
    for p in plan.placed:
        rows.append({"part": p.name, "name": p.part.name, "label": names.get(p.name, p.part.name), "where": p.where,
                     "fits": p.name not in involved})
    if plan.body == "sphere":
        for name, part in _instances(plan.spec):
            rows.append({"part": name, "name": part.name, "label": names.get(name, part.name), "where": "inside the hollow (not placed)",
                         "fits": name not in involved})
    parts = [p["name"] for p in plan.design.get("parts", [])]
    return {
        "body": plan.body,
        "rows": rows,
        "findings": [{"rule": rule, "text": text} for rule, text in plan.findings],
        "notes": list(plan.notes),
        "batches": plan.batches,
        "batchesText": f"Prints in {plan.batches} batches: {', '.join(parts)}" if plan.batches != 1 else "Prints in 1 batch",
        "wall": plan.settings.wall,
        "fit": plan.settings.fit,
        "ok": plan.ok,
        "limits": LIMITS_TEXT,
        "assembled": [dict(pose) for pose in plan.assembled],
    }


def _quoted(text: str) -> list[str]:
    parts = text.split('"')
    return [parts[i] for i in range(1, len(parts), 2)]


def read_spec(folder: Path, library: Library) -> Spec:
    path = folder / SPEC_NAME
    try:
        data = json.loads(path.read_bytes().decode("utf-8-sig"))
    except OSError as error:
        raise SpecError([f"{SPEC_NAME} cannot be read ({error.strerror or error})"]) from None
    except (UnicodeDecodeError, ValueError) as error:
        raise SpecError([f"{SPEC_NAME} is not valid JSON ({error})"]) from None
    return parse_spec(data, library)


def design_text(design: Mapping[str, Any]) -> str:
    """The design as the file holds it: one block per line, so a person can read and diff it."""
    lines = ["{", f'  "name": {json.dumps(design["name"])},', f'  "printer": {json.dumps(design["printer"])},']
    if "components" in design:
        lines.append('  "components": [')
        lines.append(",\n".join(f"    {json.dumps(c)}" for c in design["components"]))
        lines.append("  ],")
    lines.append('  "parts": [')
    shown = []
    for part in design["parts"]:
        feats = ",\n".join(f"        {json.dumps(f)}" for f in part["features"])
        shown.append(f'    {{\n      "name": {json.dumps(part["name"])},\n      "features": [\n{feats}\n      ]\n    }}')
    lines.append(",\n".join(shown))
    lines.append("  ]" + ("," if design.get("joins") else ""))
    if design.get("joins"):
        lines.append(f'  "joins": {json.dumps(design["joins"])}')
    lines.append("}")
    return "\n".join(lines) + "\n"


def _saved_printer(root: Path) -> Mapping[str, Any] | None:
    try:
        data = json.loads((root / "my_printer.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2 or args[0] not in ("make", "check"):
        print("Use: python my_apps/MoldAndMagic/studio_body.py make|check packs/OB<n>_<name>", file=sys.stderr)
        return 2
    folder = Path(args[1])
    try:
        library = load_library()
        spec = read_spec(folder, library)
    except (LibraryError, SpecError) as error:
        print(f"Cannot plan the body: {error}", file=sys.stderr)
        return 2
    plan = plan_body(spec, _saved_printer(Path(__file__).resolve().parents[2]))
    if args[0] == "make":
        (folder / "design.json").write_text(design_text(plan.design), encoding="utf-8")
    else:
        try:
            on_disk = json.loads((folder / "design.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            on_disk = None
        if on_disk != json.loads(json.dumps(plan.design)):
            print("design.json differs from what parts_inside.json makes; run make again")
            return 1
    info = summary(plan)
    print(f"{plan.body}: {info['batchesText']}")
    for row in info["rows"]:
        print(f"  {'fits' if row['fits'] else 'DOES NOT FIT'}  {row['part']}: {row['where']}")
    for rule, text in plan.findings:
        print(f"{rule}: {text}")
    for note in plan.notes:
        print(f"note: {note}")
    return 0 if plan.ok else 1


if __name__ == "__main__":
    sys.exit(main())
