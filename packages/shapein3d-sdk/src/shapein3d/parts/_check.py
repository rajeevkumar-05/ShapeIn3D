"""``check_design``: build a design and run every rule on it. ``CheckReport.ok`` is True only when nothing was found.

``check_design`` builds the design with ``build_design`` and runs the rules of ``RULES``, in that order, on every
part that was built. A ``Finding`` names its rule, the parts or components involved, what is wrong in plain words
and, where there is a number, the measured and the required value with their unit.

The rules
---------
1. ``sound_mesh``: ``check_mesh_integrity`` on each part (closed, manifold, consistently wound, no
   self-intersection, plausible volume); a failed check or one that did not run is a finding. So is a part in
   more than one piece (faces connected through shared vertices) and a part with a closed hollow inside.
2. ``fits_bed`` (when ``printer`` is given): the part's bounding box fits the bed ``[l, w, h]``. Comparing the
   longer horizontal side with the bed's longer side, and the shorter with the shorter, is the same as also
   trying the part turned 90 degrees on the bed.
3. ``flat_base``: the faces at the part's lowest z (within 1e-6 mm) that face straight down cover at least 10% of
   its footprint, the bounding box's l x w.
4. ``overhang``: faces whose normal points down more steeply than 45 degrees from vertical (z component below
   -sqrt(1/2)), with their centroid more than 0.2 mm above the part's lowest z, grouped into regions through
   shared corners. A region of more than 4 mm2 needs support. Faces on the ceiling of a hole (any axis) or a slot
   at most 10 mm across are left out: they bridge. Cutout ceilings are not left out.
5. ``min_wall``: the minimum is max(0.8, 2 x nozzle) mm, or 0.8 mm without a printer.

   (a) Each join block's own thin size: the smallest size of a box or a cylinder, a shell's wall, an arm's width
   and height, the wall ((outer - inner) / 2) of a tube or a standoff.

   (b) Each cut's walls. Points on the cut's faces (a 5 x 5 grid on each face of a cutout and on each flat side of
   a slot; 20 points around a hole, or a slot's round ends, at 5 heights) step into the material along the face's
   outward normal, 0.1 mm at a time, until the point leaves the part; a binary search then narrows the wall to
   0.01 mm. Stepping stops once the wall is thicker than the minimum, and a point with no material behind it
   (open air, or another cut) is skipped. One finding per cut: its thinnest wall and where. A vertical hole on
   the axis of a standoff or tube of the same part is skipped; its ring is measured in (a).
6. ``hole_edge``: around each hole and slot, at 5 heights, the midpoint of every side of its polygon (and 5
   points along each flat side of a slot) is probed 0.001 mm and 0.05 mm behind the surface. At a height where
   the hole cuts any material, every point must have material at both depths; otherwise the hole breaks through
   the side of the part, or has less than 0.05 mm of material there.
7. ``no_collision``: every component against every piece of every part, with ``verify_assembly``. The component
   is first checked 0.001 mm smaller on every side: sharing volume then is a collision, and separate or touching
   is none (at most rounding). Only when that is undecided is the full-size component checked: separate or
   touching is no collision, containment is a collision, and anything else is undecided. This decides like
   checking the full size first and shrinking only after an intersecting or undecided result (barring a part
   thinner than 0.001 mm), without the slow exact analysis of every contact between touching solids.
8. ``joins``: for every pair of parts in a join, the same procedure decides whether they overlap, with the
   second part scaled about its bounding-box centre so that its box is 0.001 mm smaller on every side. Two parts
   touch when ``minimum_distance`` between them is at most 0.001 mm; all the parts of a join must touch as one
   group. With ``"by": "screws"`` the vertical holes of each part (every copy of a hole with axis z, and every
   standoff) that line up across all the join's parts (same x and y within 0.05 mm) are counted; fewer than
   ``screws`` is a finding.
9. ``strength``: for each arm and each strength rule, 6 x force x length / (width x height^2) (MPa, with force in
   N, sizes in mm and length from ``from`` to ``to``) must not be above ``stress``. A design with arms and no
   strength rule gets a finding asking for one.

No silent pass
--------------
A check that cannot decide is a finding whose message starts with "could not verify", so ``ok`` is False: an
analysis that hit a limit, a point the ray test could not place, a part that was not built. Each build problem is
a finding of rule ``build``; a ``rules`` entry the checker does not know is a finding of rule ``design``.

Limits of the measurements
--------------------------
The wall probes of rules 5 (b) and 6 use ``shapein3d.parts._measure.Solid``, a floating-point ray test, at sample
points: a wall thinner than 0.1 mm between two layers of material, or narrower than the spacing of the samples,
can be missed, and the floor of a blind hole is not probed. A hole that leaves the part through a sloped or curved
face can count as breaking through at the height where it leaves.
"""

import math
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from functools import cache, cached_property, partial
from types import MappingProxyType
from typing import Any

from pydantic import Field

from shapein3d.contracts import ContractModel, Transform3D, Vector3D
from shapein3d.geometry import (
    DeterministicTransformKernel,
    InterferenceKind,
    Mesh3D,
    MeshTransformRequest,
    apply_mesh_transform,
    minimum_distance,
)
from shapein3d.parts._build import COS_HALF_SIDE, CUT_OVERSHOOT, SEGMENTS, BuildResult, _component_mesh, _copies, build_design
from shapein3d.parts._design import (
    AnyBlock,
    AnyComponent,
    ArmBlock,
    BoxBlock,
    BoxComponent,
    CutoutBlock,
    CylinderBlock,
    Design,
    HoleBlock,
    Join,
    Part,
    ShellBlock,
    SlotBlock,
    StandoffBlock,
    TubeBlock,
    load_design,
)
from shapein3d.parts._measure import Face, Point, Solid, box_of, faces, pieces, signed_volume
from shapein3d.parts._problems import DesignError
from shapein3d.verification import CHECK_LABELS, AssemblySpec, check_mesh_integrity, verify_assembly

MIN_WALL = 0.8
"""The thinnest wall, in mm, without a printer; with one it is max(MIN_WALL, 2 x nozzle)."""
WALL_STEP = 0.1
"""How far, in mm, a wall probe steps into the material at a time."""
WALL_RESOLUTION = 0.01
"""The width, in mm, to which a wall probe's binary search narrows a wall."""
HOLE_EDGE = 0.05
"""The least material, in mm, all around a hole or slot."""
FLAT_BASE_SHARE = 0.10
"""The share of the footprint (bounding box l x w) that flat bottom faces must cover."""
OVERHANG_HEIGHT = 0.2
"""Faces this far (mm) above a part's lowest z or less are on the bed and never overhang."""
OVERHANG_AREA = 4.0
"""The largest overhanging region, in mm2, that needs no support."""
BRIDGE = 10.0
"""The widest hole or slot, in mm, whose ceiling bridges without support."""
TOUCH = 0.001
"""How close, in mm, two parts must come to touch; also how much a component or part is shrunk on every side."""
SCREW_ALIGNMENT = 0.05
"""How far apart, in mm in x and in y, two vertical holes may be and still line up."""
STRENGTH_ADVICE = (
    "add a strength rule: the load in newtons each arm carries, and the stress the material allows "
    "(PLA about 20 MPa with a margin)"
)
"""The message for a design with arms and no strength rule."""

_OVERHANG_NZ = -math.sqrt(0.5)
_FLAT = 1e-9
_ON = 1e-6
_FIRST_PROBE = 0.001
_EDGE_PROBE = HOLE_EDGE - 0.0001
_GRID = 5
_LEVELS = 5
_AROUND = tuple(j * SEGMENTS // 20 for j in range(20))
"""The 20 polygon sides sampled around a hole for wall thicknesses."""
_EVERY_SIDE = tuple(range(SEGMENTS))
_X, _Y, _UP = Vector3D(x=1.0, y=0.0, z=0.0), Vector3D(x=0.0, y=1.0, z=0.0), Vector3D(x=0.0, y=0.0, z=1.0)
_AXIS_TURNS = {"x": (_Y, math.pi / 2), "y": (_X, -math.pi / 2)}  # as the builder turns a horizontal hole
_TRANSFORMS = DeterministicTransformKernel()
_INTERFERING = frozenset({InterferenceKind.INTERSECTING, InterferenceKind.CONTAINS, InterferenceKind.CONTAINED})
_CONTAINMENT = frozenset({InterferenceKind.CONTAINS, InterferenceKind.CONTAINED})
_APART = frozenset({InterferenceKind.SEPARATE, InterferenceKind.TOUCHING})
_KNOWN_RULES = ("strength",)

_Matrix = tuple[tuple[float, float, float, float], ...]
_Sample = tuple[Point, Point]  # a point on a cut's face and the face's outward normal


class Finding(ContractModel):
    """One thing ``check_design`` found: a rule broken, or a check that could not decide."""

    rule: str = Field(description="The rule, one of RULES; 'build' for a build problem, 'design' for an unknown rules entry.")
    involved: tuple[str, ...] = Field(description="The parts and components involved, by name; empty for the design as a whole.")
    message: str = Field(description="What is wrong, in plain words, with where and the values involved.")
    measured: float | None = Field(default=None, strict=True, description="The measured value, in 'unit'; None when there is no number.")
    required: float | None = Field(default=None, strict=True, description="The value the rule requires (a minimum or a maximum), in 'unit'.")
    unit: str | None = Field(default=None, description="The unit of measured and required: 'mm', 'mm2', 'MPa' or 'pieces'/'holes'.")


@dataclass(frozen=True)
class CheckReport:
    """What ``check_design`` found, and the build it checked."""

    findings: tuple[Finding, ...]
    """Every finding, build problems first, then by rule in the order of RULES."""
    build: BuildResult
    """The result of building the design (its parts, components and problems)."""

    @property
    def ok(self) -> bool:
        """True only when there is no finding: every rule passed and every check could decide."""
        return not self.findings


def check_design(design: Design | Mapping[str, Any] | str | os.PathLike[str]) -> CheckReport:
    """Build a design and run every rule of ``RULES`` on it.

    A design that cannot be loaded or built, and a check that cannot decide, give findings; nothing raises for an
    expected failure.

    Args:
        design: A ``Design``, or anything ``load_design`` accepts (a mapping, a ``design.json`` path or its folder).

    Returns:
        The ``CheckReport``, whose ``ok`` is True only when there is no finding.

    Raises:
        TypeError: If ``design`` is not one of the accepted types.
    """
    if not isinstance(design, Design):
        try:
            design = load_design(design)
        except DesignError as error:
            build = BuildResult(parts=MappingProxyType({}), components=MappingProxyType({}), problems=error.problems)
            return CheckReport(findings=tuple(_Checker(None, build).findings), build=build)
    build = build_design(design)
    return CheckReport(findings=tuple(_Checker(design, build).run()), build=build)


# -- geometry of blocks --------------------------------------------------------------------------------------


@cache
def _sides() -> tuple[tuple[float, float], ...]:
    """The outward normal (x, y) of every side of a round block's polygon: side s faces 2 pi s / 64."""
    out: list[tuple[float, float]] = []
    for side in range(SEGMENTS):
        normal = Transform3D.from_axis_angle(_UP, 2 * math.pi * side / SEGMENTS).transform_direction(_X)
        out.append((normal.x, normal.y))
    return tuple(out)


def _frames(block: AnyBlock) -> list[_Matrix]:
    """The block frame of every copy, as a matrix; for a horizontal hole, the frame in which it runs along +z."""
    transforms = _copies(block)
    if isinstance(block, HoleBlock) and block.axis != "z":
        axis, angle = _AXIS_TURNS[block.axis]
        turn = Transform3D.from_axis_angle(axis, angle)
        transforms = [turn.then(transform) for transform in transforms]
    return [transform.matrix for transform in transforms]


def _apply(m: _Matrix, p: Point) -> Point:
    return (
        m[0][0] * p[0] + m[0][1] * p[1] + m[0][2] * p[2] + m[0][3],
        m[1][0] * p[0] + m[1][1] * p[1] + m[1][2] * p[2] + m[1][3],
        m[2][0] * p[0] + m[2][1] * p[1] + m[2][2] * p[2] + m[2][3],
    )


def _turn(m: _Matrix, d: Point) -> Point:
    return (
        m[0][0] * d[0] + m[0][1] * d[1] + m[0][2] * d[2],
        m[1][0] * d[0] + m[1][1] * d[1] + m[1][2] * d[2],
        m[2][0] * d[0] + m[2][1] * d[1] + m[2][2] * d[2],
    )


def _local(m: _Matrix, p: Point) -> Point:
    """``p`` in the frame ``m`` places (a turn and a move, so its columns are the frame's axes)."""
    dx, dy, dz = p[0] - m[0][3], p[1] - m[1][3], p[2] - m[2][3]
    return (
        m[0][0] * dx + m[1][0] * dy + m[2][0] * dz,
        m[0][1] * dx + m[1][1] * dy + m[2][1] * dz,
        m[0][2] * dx + m[1][2] * dy + m[2][2] * dz,
    )


def _along(p: Point, n: Point, t: float) -> Point:
    return (p[0] + t * n[0], p[1] + t * n[1], p[2] + t * n[2])


def _round_samples(radius: float, depth: float, sides: Sequence[int]) -> list[list[_Sample]]:
    """Points on the wall of a hole's polygon (frame: axis along +z from 0 to depth), by height."""
    normals = _sides()
    levels: list[list[_Sample]] = []
    for level in range(_LEVELS):
        z = (level + 0.5) * depth / _LEVELS
        levels.append([((radius * normals[s][0], radius * normals[s][1], z), (normals[s][0], normals[s][1], 0.0)) for s in sides])
    return levels


def _slot_samples(block: SlotBlock, sides: Sequence[int]) -> list[list[_Sample]]:
    """Points on a slot's flat sides and round ends (block frame), by height."""
    normals = _sides()
    half, radius = (block.length - block.width) / 2, block.width / 2
    levels: list[list[_Sample]] = []
    for level in range(_LEVELS):
        z = (level + 0.5) * block.depth / _LEVELS
        samples: list[_Sample] = []
        for i in range(_GRID):
            x = -half + (i + 0.5) * 2 * half / _GRID
            samples += [((x, radius, z), (0.0, 1.0, 0.0)), ((x, -radius, z), (0.0, -1.0, 0.0))]
        for s in sides:
            nx, ny = normals[s]
            if abs(nx) < 1e-9:
                continue  # this side lies along a flat side
            centre = half if nx > 0 else -half
            samples.append(((centre + radius * nx, radius * ny, z), (nx, ny, 0.0)))
        levels.append(samples)
    return levels


def _cutout_samples(block: CutoutBlock) -> list[_Sample]:
    """A 5 x 5 grid on each face of a cutout (block frame), with the faces' outward normals."""
    length, width, height = block.size
    out: list[_Sample] = []

    def grid(size_a: float, size_b: float) -> list[tuple[float, float]]:
        return [((i + 0.5) / _GRID * size_a, (k + 0.5) / _GRID * size_b) for i in range(_GRID) for k in range(_GRID)]

    for a, b in grid(width, height):
        y, z = a - width / 2, b
        out += [((length / 2, y, z), (1.0, 0.0, 0.0)), ((-length / 2, y, z), (-1.0, 0.0, 0.0))]
    for a, b in grid(length, height):
        x, z = a - length / 2, b
        out += [((x, width / 2, z), (0.0, 1.0, 0.0)), ((x, -width / 2, z), (0.0, -1.0, 0.0))]
    for a, b in grid(length, width):
        x, y = a - length / 2, b - width / 2
        out += [((x, y, height), (0.0, 0.0, 1.0)), ((x, y, 0.0), (0.0, 0.0, -1.0))]
    return out


def _placed(frame: _Matrix, samples: Sequence[_Sample]) -> list[_Sample]:
    return [(_apply(frame, p), _turn(frame, n)) for p, n in samples]


def _thin_size(block: AnyBlock) -> tuple[str, float] | None:
    """What is thin about a join block and how thin it is, in mm; None for a cut."""
    if isinstance(block, BoxBlock):
        return "smallest size", min(block.size)
    if isinstance(block, CylinderBlock):
        return "smallest size", min(block.diameter, block.height)
    if isinstance(block, ShellBlock):
        return "wall", block.wall
    if isinstance(block, ArmBlock):
        return ("width", block.width) if block.width <= block.height else ("height", block.height)
    if isinstance(block, TubeBlock):
        return "wall", (block.outer - block.inner) / 2
    if isinstance(block, StandoffBlock):
        return "wall", (block.outer - block.hole) / 2
    return None


def _shrunk_component(component: AnyComponent) -> Mesh3D | None:
    """The component TOUCH mm smaller on every side, or None if it is too small to shrink."""
    x, y, z = component.at
    at = (x, y, z + TOUCH)
    if isinstance(component, BoxComponent):
        size = tuple(value - 2 * TOUCH for value in component.size)
        if min(size) <= 0:
            return None
        return _component_mesh(component.model_copy(update={"size": size, "at": at}))
    diameter, height = component.diameter - 2 * TOUCH, component.height - 2 * TOUCH
    if min(diameter, height) <= 0:
        return None
    return _component_mesh(component.model_copy(update={"diameter": diameter, "height": height, "at": at}))


def _shrunk_mesh(mesh: Mesh3D) -> Mesh3D:
    """``mesh`` scaled about its bounding-box centre so that the box is TOUCH mm smaller on every side."""
    low, high = box_of(mesh)
    centre = Vector3D(x=(low[0] + high[0]) / 2, y=(low[1] + high[1]) / 2, z=(low[2] + high[2]) / 2)
    factors = [(high[k] - low[k] - 2 * TOUCH) / (high[k] - low[k]) if high[k] - low[k] > 2 * TOUCH else 1.0 for k in range(3)]
    transform = (
        Transform3D.from_translation(Vector3D(x=-centre.x, y=-centre.y, z=-centre.z))
        .then(Transform3D.from_scale(*factors))
        .then(Transform3D.from_translation(centre))
    )
    return apply_mesh_transform(_TRANSFORMS, MeshTransformRequest(mesh=mesh, transform=transform))


def _clashes(first: Mapping[str, Mesh3D], second: Mapping[str, Mesh3D], shrunk: Mapping[str, Mesh3D | None]) -> dict[tuple[str, str], bool | None]:
    """For every (first, second) pair: True if they share volume beyond rounding, False if not, None if undecided.

    ``shrunk[name]`` is ``second[name]`` TOUCH mm smaller on every side (None if it cannot be shrunk). See rule 7 of
    the module documentation for the order of the checks.
    """
    pairs = [(a, b) for a in first for b in second]
    out: dict[tuple[str, str], bool | None] = {}
    smaller = {name: mesh for name, mesh in shrunk.items() if mesh is not None}
    retry = [(a, b) for a, b in pairs if b not in smaller]
    candidates = [(a, b) for a, b in pairs if b in smaller]
    if candidates:
        report = verify_assembly({**first, **smaller}, AssemblySpec(pairs=tuple(candidates)))
        for a, b in candidates:
            result = report.pair(a, b)
            kind = result.kind if result is not None else InterferenceKind.INDETERMINATE
            if kind in _INTERFERING:
                out[(a, b)] = True
            elif kind in _APART:
                out[(a, b)] = False
            else:
                retry.append((a, b))
    if retry:
        report = verify_assembly({**first, **second}, AssemblySpec(pairs=tuple(retry)))
        for a, b in retry:
            result = report.pair(a, b)
            kind = result.kind if result is not None else InterferenceKind.INDETERMINATE
            out[(a, b)] = False if kind in _APART else True if kind in _CONTAINMENT else None
    return out


def _mm(value: float) -> str:
    return f"{value:.2f} mm"


def _at(p: Point) -> str:
    return f"({p[0]:.2f}, {p[1]:.2f}, {p[2]:.2f})"


def _names(names: Sequence[str]) -> str:
    quoted = [f'"{name}"' for name in names]
    return quoted[0] if len(quoted) == 1 else ", ".join(quoted[:-1]) + " and " + quoted[-1]


def _number(value: object) -> float | None:
    """A finite positive JSON number as a float, else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) and number > 0 else None


# -- one built part ------------------------------------------------------------------------------------------


class _Built:
    """A part that was built, with its measurements computed once."""

    def __init__(self, index: int, part: Part, mesh: Mesh3D) -> None:
        self.index, self.part, self.mesh, self.name = index, part, mesh, part.name
        self.low, self.high = box_of(mesh)

    @cached_property
    def faces(self) -> list[Face]:
        return faces(self.mesh)

    @cached_property
    def split(self) -> tuple[tuple[Mesh3D, ...], int]:
        """The solid pieces, and the number of closed hollows (pieces wound inward)."""
        found = pieces(self.mesh)
        if len(found) == 1:
            return found, 0
        solids = tuple(piece for piece in found if signed_volume(piece) > 0)
        return solids, len(found) - len(solids)

    @cached_property
    def solid(self) -> Solid:
        return Solid(self.mesh)

    def feature(self, number: int) -> str:
        return f"parts[{self.index}].features[{number}]"


# -- the checks ----------------------------------------------------------------------------------------------


class _Checker:
    def __init__(self, design: Design | None, build: BuildResult) -> None:
        self.design, self.build = design, build
        self.findings: list[Finding] = []
        self._build_findings()

    def add(
        self, rule: str, involved: Sequence[str], message: str, measured: float | None = None, required: float | None = None, unit: str | None = None
    ) -> None:
        self.findings.append(Finding(rule=rule, involved=tuple(involved), message=message, measured=measured, required=required, unit=unit))

    def run(self) -> list[Finding]:
        assert self.design is not None
        design = self.design
        self.built = [_Built(i, part, self.build.parts[part.name]) for i, part in enumerate(design.parts) if part.name in self.build.parts]
        nozzle = design.printer.nozzle if design.printer is not None else None
        self.min_wall = max(MIN_WALL, 2 * nozzle) if nozzle is not None else MIN_WALL
        self._unknown_rules()
        for part in self.built:
            self._sound_mesh(part)
        for part in self.built:
            self._fits_bed(part)
        for part in self.built:
            self._flat_base(part)
        for part in self.built:
            self._overhang(part)
        for part in self.built:
            self._min_wall(part)
        for part in self.built:
            self._hole_edge(part)
        self._no_collision()
        for index, join in enumerate(design.joins):
            self._join(index, join)
        self._strength()
        return self.findings

    # -- build and design ---------------------------------------------------------------------------------

    def _build_findings(self) -> None:
        names = [part.name for part in self.design.parts] if self.design is not None else []
        for problem in self.build.problems:
            where = problem.path or "the design"
            index = _part_index(problem.path)
            if index is not None and index < len(names):
                text = f'could not verify part "{names[index]}": it was not built ({problem.code.value} at {where}): {problem.text}'
                self.add("build", (names[index],), text)
            else:
                self.add("build", (), f"could not verify the design: it was not built ({problem.code.value} at {where}): {problem.text}")

    def _unknown_rules(self) -> None:
        assert self.design is not None
        for index, rule in enumerate(self.design.rules):
            if rule.rule not in _KNOWN_RULES:
                known = ", ".join(_KNOWN_RULES)
                text = f'rules[{index}] asks for a rule named "{rule.rule}", which the checker does not have; a design may list: {known}'
                self.add("design", (), text)

    # -- 1. sound_mesh --------------------------------------------------------------------------------------

    def _sound_mesh(self, part: _Built) -> None:
        report = check_mesh_integrity(part.mesh)
        for result in report.failed:
            self.add("sound_mesh", (part.name,), f'part "{part.name}" is not a sound solid: the check "{CHECK_LABELS[result.code]}" failed')
        for result in report.not_run:
            reason = result.reason.value if result.reason is not None else "not run"
            text = f'could not verify that part "{part.name}" is a sound solid: the check "{CHECK_LABELS[result.code]}" did not run ({reason})'
            self.add("sound_mesh", (part.name,), text)
        solids, hollows = part.split
        if len(solids) > 1:
            text = (
                f'part "{part.name}" is {len(solids)} separate pieces; a part must be one solid piece '
                "(make the pieces touch or overlap, or make each piece its own part)"
            )
            self.add("sound_mesh", (part.name,), text, float(len(solids)), 1.0, "pieces")
        if hollows:
            text = f'part "{part.name}" has {hollows} closed hollow(s) inside it: a cut that does not reach its surface'
            self.add("sound_mesh", (part.name,), text)

    # -- 2. fits_bed ----------------------------------------------------------------------------------------

    def _fits_bed(self, part: _Built) -> None:
        assert self.design is not None
        if self.design.printer is None:
            return
        length, width, height = self.design.printer.bed
        dx, dy, dz = (part.high[k] - part.low[k] for k in range(3))
        sizes = ((max(dx, dy), max(length, width), "long side"), (min(dx, dy), min(length, width), "short side"), (dz, height, "height"))
        for measured, allowed, what in sizes:
            if measured > allowed:
                text = (
                    f'part "{part.name}" is {dx:.2f} x {dy:.2f} x {dz:.2f} mm and does not fit the {length:g} x {width:g} x {height:g} mm '
                    f"bed, even turned 90 degrees: its {what} is {_mm(measured)}, the bed's is {allowed:g} mm"
                )
                self.add("fits_bed", (part.name,), text, round(measured, 3), allowed, "mm")
                return

    # -- 3. flat_base ---------------------------------------------------------------------------------------

    def _flat_base(self, part: _Built) -> None:
        bottom = part.low[2]
        area = math.fsum(
            face.area for face in part.faces if face.normal[2] < -1.0 + _FLAT and all(abs(c[2] - bottom) <= _ON for c in face.corners)
        )
        dx, dy = part.high[0] - part.low[0], part.high[1] - part.low[1]
        needed = FLAT_BASE_SHARE * dx * dy
        if area < needed:
            text = (
                f'part "{part.name}" stands on {area:.2f} mm2 of flat bottom at its lowest z ({bottom:g} mm), less than '
                f"{FLAT_BASE_SHARE:.0%} of its {dx:.2f} x {dy:.2f} mm footprint ({needed:.2f} mm2); give it a flat base or turn it"
            )
            self.add("flat_base", (part.name,), text, round(area, 2), round(needed, 2), "mm2")

    # -- 4. overhang ----------------------------------------------------------------------------------------

    def _overhang(self, part: _Built) -> None:
        floor = part.low[2] + OVERHANG_HEIGHT
        bridges = self._bridges(part)
        down = [
            face
            for face in part.faces
            if face.normal[2] < _OVERHANG_NZ - _FLAT and face.centroid[2] > floor and not any(bridged(face.centroid) for bridged in bridges)
        ]
        if not down:
            return
        # Regions: faces connected through shared corners.
        parent = list(range(len(down)))

        def root(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        owner: dict[Point, int] = {}
        for index, face in enumerate(down):
            for corner in face.corners:
                other = owner.setdefault(corner, index)
                a, b = root(other), root(index)
                if a != b:
                    parent[max(a, b)] = min(a, b)
        regions: dict[int, list[Face]] = {}
        for index, face in enumerate(down):
            regions.setdefault(root(index), []).append(face)
        for region in regions.values():
            area = math.fsum(face.area for face in region)
            if area <= OVERHANG_AREA:
                continue
            x, y, z = (math.fsum(face.area * face.centroid[k] for face in region) / area for k in range(3))
            lowest = min(c[2] for face in region for c in face.corners)
            text = (
                f'part "{part.name}" has {area:.2f} mm2 of surface facing down more steeply than 45 degrees around {_at((x, y, z))}, '
                f"{lowest - part.low[2]:.2f} mm above its lowest z; it needs support (at most {OVERHANG_AREA:g} mm2 per region is allowed)"
            )
            self.add("overhang", (part.name,), text, round(area, 2), OVERHANG_AREA, "mm2")

    def _bridges(self, part: _Built) -> list[Callable[[Point], bool]]:
        """Tests of whether a point lies on the ceiling of a hole or slot of the part narrow enough to bridge."""
        tests: list[Callable[[Point], bool]] = []
        for block in part.part.features:
            if isinstance(block, HoleBlock) and block.diameter <= BRIDGE:
                tests += [partial(_on_round_wall, frame, block.diameter / 2, block.depth) for frame in _frames(block)]
            elif isinstance(block, SlotBlock) and block.width <= BRIDGE:
                tests += [partial(_on_slot_ceiling, frame, block) for frame in _frames(block)]
        return tests

    # -- 5. min_wall ----------------------------------------------------------------------------------------

    def _min_wall(self, part: _Built) -> None:
        minimum = self.min_wall
        for number, block in enumerate(part.part.features):
            thin = _thin_size(block)
            if thin is not None and round(thin[1], 6) < minimum:
                what, size = thin[0], round(thin[1], 6)
                text = (
                    f'the {block.block} ({part.feature(number)}) of part "{part.name}" has a {what} of {size:g} mm, '
                    f"thinner than the {minimum:g} mm minimum"
                )
                self.add("min_wall", (part.name,), text, size, minimum, "mm")
        axes = self._ring_axes(part)
        for number, block in enumerate(part.part.features):
            if isinstance(block, HoleBlock):
                local = [s for level in _round_samples(block.diameter / 2, block.depth, _AROUND) for s in level]
            elif isinstance(block, SlotBlock):
                local = [s for level in _slot_samples(block, _AROUND) for s in level]
            elif isinstance(block, CutoutBlock):
                local = _cutout_samples(block)
            else:
                continue
            thinnest: tuple[float, Point, int] | None = None
            undecided = probed = 0
            frames = _frames(block)
            for copy, frame in enumerate(frames):
                if isinstance(block, HoleBlock) and _on_axis(frame, block, axes):
                    continue
                for p, n in _placed(frame, local):
                    probed += 1
                    wall = _wall(part.solid, p, n, minimum)
                    if wall is None:
                        undecided += 1
                    elif 0 <= wall < minimum and (thinnest is None or wall < thinnest[0]):
                        thinnest = (wall, p, copy)
            name = f"the {block.block} ({part.feature(number)})"
            if thinnest is not None:
                wall, p, copy = thinnest
                which = f" (copy {copy + 1} of {len(frames)})" if len(frames) > 1 else ""
                text = (
                    f'{name}{which} of part "{part.name}" leaves a wall only {wall:.2f} mm thick at {_at(p)}, '
                    f"thinner than the {minimum:g} mm minimum"
                )
                self.add("min_wall", (part.name,), text, wall, minimum, "mm")
            if undecided:
                text = f'could not verify the walls around {name} of part "{part.name}": {undecided} of {probed} points could not be placed'
                self.add("min_wall", (part.name,), text)

    def _ring_axes(self, part: _Built) -> list[tuple[float, float, float]]:
        """(x, y, outer diameter) of every copy of the part's standoffs and tubes."""
        axes: list[tuple[float, float, float]] = []
        for block in part.part.features:
            if isinstance(block, (StandoffBlock, TubeBlock)):
                axes += [(m[0][3], m[1][3], block.outer) for m in _frames(block)]
        return axes

    # -- 6. hole_edge ---------------------------------------------------------------------------------------

    def _hole_edge(self, part: _Built) -> None:
        for number, block in enumerate(part.part.features):
            if isinstance(block, HoleBlock):
                levels = _round_samples(block.diameter / 2, block.depth, _EVERY_SIDE)
            elif isinstance(block, SlotBlock):
                levels = _slot_samples(block, _EVERY_SIDE)
            else:
                continue
            frames = _frames(block)
            broken: tuple[Point, int] | None = None
            undecided = 0
            for copy, frame in enumerate(frames):
                for level in levels:
                    state = _edge_level(part.solid, _placed(frame, level))
                    if state is None:
                        undecided += 1
                    elif not isinstance(state, bool):
                        broken = (state, copy)
                        break
                if broken is not None:
                    break
            name = f"the {block.block} ({part.feature(number)})"
            if broken is not None:
                p, copy = broken
                which = f" (copy {copy + 1} of {len(frames)})" if len(frames) > 1 else ""
                text = (
                    f'{name}{which} of part "{part.name}" has less than {HOLE_EDGE:g} mm of material around it near {_at(p)}: '
                    "it breaks through the side of the part"
                )
                self.add("hole_edge", (part.name,), text, None, HOLE_EDGE, "mm")
            elif undecided:
                text = f'could not verify the material around {name} of part "{part.name}": {undecided} height(s) could not be decided'
                self.add("hole_edge", (part.name,), text)

    # -- 7. no_collision ------------------------------------------------------------------------------------

    def _no_collision(self) -> None:
        assert self.design is not None
        components = self.design.components
        if not components or not self.built:
            return
        first: dict[str, Mesh3D] = {}
        owner: dict[str, str] = {}
        for part in self.built:
            for k, piece in enumerate(part.split[0]):
                key = f"part {part.name} {k}"
                first[key], owner[key] = piece, part.name
        second = {f"component {c.name}": self.build.components[c.name] for c in components}
        shrunk = {f"component {c.name}": _shrunk_component(c) for c in components}
        verdicts = _clashes(first, second, shrunk)
        for component in components:
            for part in self.built:
                keys = [(a, f"component {component.name}") for a in first if owner[a] == part.name]
                found = [verdicts[key] for key in keys]
                involved = (component.name, part.name)
                if any(found):
                    text = (
                        f'component "{component.name}" collides with part "{part.name}": it is inside it or they share volume '
                        f"(more than {TOUCH:g} mm); give it room"
                    )
                    self.add("no_collision", involved, text)
                elif None in found:
                    text = f'could not verify that component "{component.name}" stays clear of part "{part.name}": the analysis was undecided'
                    self.add("no_collision", involved, text)

    # -- 8. joins -------------------------------------------------------------------------------------------

    def _join(self, index: int, join: Join) -> None:
        path = f"joins[{index}]"
        by_name = {part.name: part for part in self.built}
        missing = [name for name in join.parts if name not in by_name]
        if missing:
            text = f"could not verify {path}: {_names(missing)} {'was' if len(missing) == 1 else 'were'} not built"
            self.add("joins", join.parts, text)
            return
        names = list(dict.fromkeys(join.parts))
        if len(names) < 2:
            self.add("joins", join.parts, f'{path} names only part "{names[0]}"; a join needs at least two different parts')
            return
        touching: set[tuple[str, str]] = set()
        gaps: dict[tuple[str, str], float] = {}
        undecided = False
        for i, a in enumerate(names):
            for b in names[i + 1 :]:
                verdict = self._contact(by_name[a], by_name[b])
                if verdict == "overlap":
                    text = f'parts "{a}" and "{b}" of {path} overlap (by more than {TOUCH:g} mm); joined parts must only touch'
                    self.add("joins", (a, b), text)
                    touching.add((a, b))  # in contact; the overlap is the finding
                elif verdict == "touch":
                    touching.add((a, b))
                elif verdict is None:
                    undecided = True
                    self.add("joins", (a, b), f'could not verify that parts "{a}" and "{b}" of {path} touch without overlapping')
                elif isinstance(verdict, float):
                    gaps[(a, b)] = verdict
        group = {names[0]}
        grown = True
        while grown:
            grown = False
            for a, b in touching:
                if (a in group) != (b in group):
                    group |= {a, b}
                    grown = True
        apart = [name for name in names if name not in group]
        if apart and not undecided:
            if len(names) == 2:
                gap = gaps.get((names[0], names[1]))
                shown = f": the gap is {gap:.3f} mm" if gap is not None else ""
                text = f'parts "{names[0]}" and "{names[1]}" of {path} do not touch{shown}; they must touch (within {TOUCH:g} mm)'
                self.add("joins", tuple(names), text, round(gap, 3) if gap is not None else None, TOUCH, "mm")
            else:
                text = f"the parts of {path} do not all touch: {_names(apart)} {'is' if len(apart) == 1 else 'are'} apart from \"{names[0]}\""
                self.add("joins", tuple(names), text)
        if join.by == "screws":
            self._screws(path, join, [by_name[name] for name in names])

    def _contact(self, a: _Built, b: _Built) -> str | float | None:
        """'overlap', 'touch', the gap in mm, or None if undecided."""
        first = {f"part {a.name} {k}": piece for k, piece in enumerate(a.split[0])}
        second = {f"part {b.name} {k}": piece for k, piece in enumerate(b.split[0])}
        shrunk: dict[str, Mesh3D | None] = {key: _shrunk_mesh(piece) for key, piece in second.items()}
        verdicts = _clashes(first, second, shrunk)
        if any(verdicts.values()):
            return "overlap"
        if None in verdicts.values():
            return None
        nearest: Fraction | None = None
        complete = True
        for piece_a in first.values():
            for piece_b in second.values():
                distance = minimum_distance(piece_a, piece_b)
                if distance.is_complete and distance.exact_squared_distance is not None:
                    value = Fraction(*distance.exact_squared_distance)
                    nearest = value if nearest is None else min(nearest, value)
                else:
                    complete = False
        if nearest is not None and nearest <= Fraction(TOUCH) ** 2:
            return "touch"
        if not complete or nearest is None:
            return None
        return math.sqrt(nearest)

    def _screws(self, path: str, join: Join, parts: list[_Built]) -> None:
        names = tuple(part.name for part in parts)
        if join.screws is None:
            self.add("joins", names, f'{path} is by screws but does not say how many: add "screws": n')
            return
        holes = [_vertical_holes(part.part) for part in parts]
        lined_up = 0
        used: list[set[int]] = [set() for _ in parts]
        for x, y in holes[0]:
            matches: list[int] = []
            for other in range(1, len(parts)):
                match = next(
                    (
                        k
                        for k, (u, v) in enumerate(holes[other])
                        if k not in used[other] and abs(u - x) <= SCREW_ALIGNMENT and abs(v - y) <= SCREW_ALIGNMENT
                    ),
                    None,
                )
                if match is None:
                    break
                matches.append(match)
            if len(matches) == len(parts) - 1:
                lined_up += 1
                for other, match in enumerate(matches, start=1):
                    used[other].add(match)
        if lined_up < join.screws:
            text = (
                f"only {lined_up} vertical hole(s) line up across {_names(names)} for {path}, which needs {join.screws} screws "
                f"(holes line up when x and y agree within {SCREW_ALIGNMENT:g} mm)"
            )
            self.add("joins", names, text, float(lined_up), float(join.screws), "holes")

    # -- 9. strength ----------------------------------------------------------------------------------------

    def _strength(self) -> None:
        assert self.design is not None
        arms = [(part, number, block) for part in self.design.parts for number, block in enumerate(part.features) if isinstance(block, ArmBlock)]
        rules: list[tuple[int, float, float]] = []
        for index, rule in enumerate(self.design.rules):
            if rule.rule != "strength":
                continue
            extra = rule.model_extra or {}
            force, stress = _number(extra.get("force")), _number(extra.get("stress"))
            unknown = sorted(set(extra) - {"force", "stress"})
            if force is None or stress is None:
                text = f'rules[{index}]: a strength rule needs "force" (N) and "stress" (MPa), each a positive number'
                self.add("strength", (), text)
                continue
            if unknown:
                self.add("strength", (), f"rules[{index}]: the strength rule has field(s) the checker does not use: {', '.join(unknown)}")
            rules.append((index, force, stress))
        if not arms:
            return
        if not any(rule.rule == "strength" for rule in self.design.rules):
            self.add("strength", tuple(dict.fromkeys(part.name for part, _, _ in arms)), STRENGTH_ADVICE)
            return
        indices = {part.name: i for i, part in enumerate(self.design.parts)}
        for part, number, block in arms:
            (x1, y1), (x2, y2) = block.from_, block.to
            length = math.hypot(x2 - x1, y2 - y1)
            for index, force, allowed in rules:
                stress = 6 * force * length / (block.width * block.height**2)
                if stress > allowed:
                    text = (
                        f'the arm (parts[{indices[part.name]}].features[{number}]) of part "{part.name}" is too weak for rules[{index}]: '
                        f"{force:g} N at the end of {length:.2f} mm gives {stress:.2f} MPa, more than the {allowed:g} MPa allowed; "
                        "make it taller (height counts squared), wider or shorter"
                    )
                    self.add("strength", (part.name,), text, round(stress, 2), allowed, "MPa")


# -- helpers of the checks -----------------------------------------------------------------------------------


def _part_index(path: str) -> int | None:
    if not path.startswith("parts["):
        return None
    digits = path[len("parts[") :].partition("]")[0]
    return int(digits) if digits.isdigit() else None


def _on_round_wall(frame: _Matrix, radius: float, depth: float, point: Point) -> bool:
    """Whether ``point`` lies on the polygon wall or an end of a hole whose frame (axis along +z from 0 to depth) is
    ``frame``."""
    p = _local(frame, point)
    distance = math.hypot(p[0], p[1])
    outer = radius / COS_HALF_SIDE + _ON
    on_wall = radius - _ON <= distance <= outer and -CUT_OVERSHOOT - _ON <= p[2] <= depth + CUT_OVERSHOOT + _ON
    on_end = distance <= outer and (abs(p[2]) <= _ON or abs(p[2] - depth) <= _ON)
    return on_wall or on_end


def _on_slot_ceiling(frame: _Matrix, block: SlotBlock, point: Point) -> bool:
    """Whether ``point`` lies on the top face of a slot whose block frame is ``frame``."""
    p = _local(frame, point)
    if abs(p[2] - block.depth) > _ON:
        return False
    half, outer = (block.length - block.width) / 2, block.width / 2 / COS_HALF_SIDE + _ON
    if abs(p[0]) <= half:
        return abs(p[1]) <= outer
    return math.hypot(abs(p[0]) - half, p[1]) <= outer


def _on_axis(frame: _Matrix, block: HoleBlock, axes: list[tuple[float, float, float]]) -> bool:
    """Whether a vertical hole copy runs down the axis of a standoff or tube (narrower than its outer diameter)."""
    if block.axis != "z":
        return False
    x, y = frame[0][3], frame[1][3]
    return any(abs(x - u) <= TOUCH and abs(y - v) <= TOUCH and block.diameter < outer for u, v, outer in axes)


def _vertical_holes(part: Part) -> list[tuple[float, float]]:
    """(x, y) of every copy of the part's vertical holes and standoffs, in design order."""
    found: list[tuple[float, float]] = []
    for block in part.features:
        if (isinstance(block, HoleBlock) and block.axis == "z") or isinstance(block, StandoffBlock):
            found += [(m[0][3], m[1][3]) for m in _frames(block)]
    return found


def _wall(solid: Solid, p: Point, n: Point, minimum: float) -> float | None:
    """The wall behind ``p`` along ``n``, in mm to 0.01, if thinner than ``minimum`` + 0.01; ``minimum`` + 0.01 if it is
    at least that thick; -1.0 if there is no material just behind ``p``; None if a probe was undecided."""
    first = solid.inside(_along(p, n, _FIRST_PROBE))
    if first is None:
        return None
    if not first:
        return -1.0
    limit = minimum + WALL_RESOLUTION
    low, step = _FIRST_PROBE, 1
    while True:
        depth = min(step * WALL_STEP, limit)
        inside = solid.inside(_along(p, n, depth))
        if inside is None:
            return None
        if not inside:
            break
        if depth >= limit:
            return limit
        low, step = depth, step + 1
    high = depth
    while high - low > WALL_RESOLUTION:
        middle = (low + high) / 2
        inside = solid.inside(_along(p, n, middle))
        if inside is None:
            return None
        low, high = (middle, high) if inside else (low, middle)
    return round((low + high) / 2, 2)


def _edge_level(solid: Solid, samples: list[_Sample]) -> bool | Point | None:
    """At one height of a hole: True if material surrounds it, False if it cuts no material there, the first point
    without enough material if it breaks through, None if a probe was undecided."""
    found: list[tuple[Point, bool, bool]] = []
    for p, n in samples:
        near = solid.inside(_along(p, n, _FIRST_PROBE))
        if near is None:
            return None
        deep = solid.inside(_along(p, n, _EDGE_PROBE)) if near else False
        if deep is None:
            return None
        found.append((p, near, bool(deep)))
    if not any(near for _, near, _ in found):
        return False
    for p, near, deep in found:
        if not (near and deep):
            return p
    return True
