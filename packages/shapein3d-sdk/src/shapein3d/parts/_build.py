"""``build_design``: every part of a design as one closed solid mesh, every component as a plain mesh for checking.

Procedure for one part
----------------------
1. Each block, and each copy its ``repeat`` makes, is built in its *block frame* (the centre of its bottom face,
   or of its start face, at the origin) and placed with one ``Transform3D``: the yaw turn, the move to ``at``, then
   the repeat step or turn. Boxes come from ``tessellate_box``; round blocks from ``tessellate_cylinder`` with 64
   sides on a radius of ``r / cos(pi / 64)``, turned half a side so that the flat sides touch the circle on the x
   and y axes too: the polygon is drawn around the circle, a hole is never smaller than asked, and a round block's
   bounding box is exactly its diameter. Tubes, shells, standoffs and slots are joined or cut inside the block.
2. A join whose bottom lies on an upward face of another join of the part (same height, overlapping footprint)
   is extended 0.001 mm downward; its top stays where it was asked.
3. The joins are united. A cut whose start or end lies on a face of that union, facing the same way, with an
   overlapping footprint, is extended 0.01 mm beyond it, so no cut leaves a face of zero thickness.
4. Each cut (each copy) is compared with the union (``analyze_interference``; when that is indeterminate, by
   intersecting the two): a cut that shares no volume with it is a problem.
5. The part is the union of the joins minus the union of the cuts. An empty result, or one that is not closed,
   consistently wound and of positive volume (``analyze_integrity``), is a problem.

Booleans go through ``TrimeshManifoldKernel`` (the ``geometry-mesh`` extra), created only when a part needs one;
transforms through the pure-Python ``DeterministicTransformKernel``. Every step is deterministic: the same design
gives byte-identical meshes.
"""

import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from shapein3d.contracts import Transform3D, Vector3D
from shapein3d.geometry import (
    DeterministicTransformKernel,
    GeometryKernelError,
    GeometryKernelErrorCode,
    IntegrityCode,
    InterferenceKind,
    Mesh3D,
    MeshBooleanOperation,
    MeshBooleanRequest,
    MeshTransformRequest,
    TessellationSettings,
    analyze_integrity,
    analyze_interference,
    apply_mesh_boolean,
    apply_mesh_transform,
    tessellate_box,
    tessellate_cylinder,
)
from shapein3d.geometry.adapters import TrimeshManifoldKernel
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
    Part,
    ShellBlock,
    SlotBlock,
    StandoffBlock,
    TubeBlock,
    cross_check,
    load_design,
)
from shapein3d.parts._problems import DesignError, Problem, ProblemCode

SEGMENTS = 64
"""Sides of every round block's polygon."""
COS_HALF_SIDE = 0.9987954562051724
"""cos(pi / 64), correctly rounded: the polygon's vertices lie on ``r / COS_HALF_SIDE``."""
JOIN_OVERLAP = 0.001
"""How far, in mm, a join resting on another join is extended downward."""
CUT_OVERSHOOT = 0.01
"""How far, in mm, a cut that ends on a surface is extended beyond it."""
PLANE_TOLERANCE = 1e-6
"""Distance, in mm, within which two faces count as lying in one plane."""

_HALF_SIDE = math.pi / SEGMENTS
_SETTINGS = TessellationSettings(cylinder_segments=SEGMENTS)
_TRANSFORMS = DeterministicTransformKernel()
_X, _Y, _UP = Vector3D(x=1.0, y=0.0, z=0.0), Vector3D(x=0.0, y=1.0, z=0.0), Vector3D(x=0.0, y=0.0, z=1.0)
_ORIGIN = Vector3D(x=0.0, y=0.0, z=0.0)
_PARALLEL = 1.0 - 1e-9
_P = ProblemCode
_NOT_CLOSED = {
    IntegrityCode.OPEN_BOUNDARY: "it has open edges",
    IntegrityCode.NON_MANIFOLD_EDGE: "some edges are shared by more than two faces",
    IntegrityCode.INCONSISTENT_ORIENTATION: "its faces are not wound consistently",
    IntegrityCode.DUPLICATE_FACE: "some faces are repeated",
    IntegrityCode.REVERSED_DUPLICATE_FACE: "some faces are repeated back to back",
    IntegrityCode.NEGATIVE_VOLUME: "it is inside out",
    IntegrityCode.ZERO_VOLUME: "it encloses no volume",
}

_Point = tuple[float, float, float]
_Face = tuple[_Point, tuple[_Point, _Point, _Point]]  # unit normal, corners
_Box2 = tuple[float, float, float, float]  # u min, u max, w min, w max


@dataclass(frozen=True)
class BuildResult:
    """What ``build_design`` built and every problem it found.

    A part with a problem is not in ``parts``; a design that cannot be loaded builds nothing.
    """

    parts: Mapping[str, Mesh3D]
    """Each part built without problems, by name, in design order: one closed solid mesh in mm."""
    components: Mapping[str, Mesh3D]
    """Each component, by name, as a plain box or 64-sided cylinder mesh in mm, for checking only."""
    problems: tuple[Problem, ...]
    """Every problem found, in the order found."""

    @property
    def ok(self) -> bool:
        """Whether there is no problem, so every part was built."""
        return not self.problems


def build_design(design: Design | Mapping[str, Any] | str | os.PathLike[str]) -> BuildResult:
    """Build every part of a design as one closed solid mesh, and every component for checking.

    Args:
        design: A ``Design``, or anything ``load_design`` accepts (a mapping, a ``design.json`` path or its folder).

    Returns:
        A ``BuildResult``. Expected failures are problems in it, never exceptions: an invalid design, a cut that
        touches no join, a part that ends up empty or not closed, a missing mesh engine.

    Raises:
        TypeError: If ``design`` is not one of the accepted types.
    """
    if not isinstance(design, Design):
        try:
            design = load_design(design)
        except DesignError as error:
            return BuildResult(parts=MappingProxyType({}), components=MappingProxyType({}), problems=error.problems)
    else:
        checked = cross_check(design)
        if checked:
            return BuildResult(parts=MappingProxyType({}), components=MappingProxyType({}), problems=checked)

    problems: list[Problem] = []
    engine = _Engine()
    parts: dict[str, Mesh3D] = {}
    for index, part in enumerate(design.parts):
        mesh, found = _build_part(part, f"parts[{index}]", engine)
        problems += found
        if mesh is not None and not found:
            parts[part.name] = mesh
    components = {component.name: _component_mesh(component) for component in design.components}
    return BuildResult(parts=MappingProxyType(parts), components=MappingProxyType(components), problems=tuple(problems))


def block_meshes(block: AnyBlock) -> tuple[Mesh3D, ...]:
    """Every copy of one block on its own, placed, without the resting and overshoot adjustments of a part.

    Raises:
        GeometryKernelError: If the block needs a Boolean (tube, shell, standoff, slot) and the engine fails or is
            missing.
    """
    engine = _Engine()
    local = _local(block, 0.0, 0.0, engine)
    return tuple(_place(local, transform) for transform in _copies(block))


# -- one part --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Copy:
    feature: int
    number: int
    count: int
    block: AnyBlock
    transform: Transform3D
    nominal: Mesh3D


def _build_part(part: Part, path: str, engine: "_Engine") -> tuple[Mesh3D | None, list[Problem]]:
    try:
        return _build_part_with(part, path, engine)
    except GeometryKernelError as error:
        if error.code is GeometryKernelErrorCode.KERNEL_UNAVAILABLE:
            text = (
                f'part "{part.name}" needs the mesh engine to join or cut its blocks, and it is not installed: '
                'pip install "shapein3d-sdk[geometry-mesh]"'
            )
            return None, [Problem(code=_P.ENGINE_UNAVAILABLE, path=path, text=text)]
        text = f'the mesh engine could not build part "{part.name}" ({error.code.value})'
        return None, [Problem(code=_P.BUILD_FAILED, path=path, text=text)]


def _build_part_with(part: Part, path: str, engine: "_Engine") -> tuple[Mesh3D | None, list[Problem]]:
    cache: dict[tuple[int, float, float], Mesh3D] = {}

    def local(feature: int, block: AnyBlock, below: float, above: float) -> Mesh3D:
        key = (feature, below, above)
        if key not in cache:
            cache[key] = _local(block, below, above, engine)
        return cache[key]

    joins: list[_Copy] = []
    cuts: list[_Copy] = []
    for feature, block in enumerate(part.features):
        transforms = _copies(block)
        for number, transform in enumerate(transforms):
            copy = _Copy(feature, number, len(transforms), block, transform, _place(local(feature, block, 0.0, 0.0), transform))
            (joins if block.kind == "join" else cuts).append(copy)
    if not joins:
        text = f'part "{part.name}" has no join block (box, cylinder, tube, shell, arm or standoff), so it has no material'
        return None, [Problem(code=_P.EMPTY_PART, path=f"{path}.features", text=text)]

    # 2. Joins resting on other joins start JOIN_OVERLAP lower.
    faces = [_faces(copy.nominal) for copy in joins]
    solids: list[Mesh3D] = []
    for position, copy in enumerate(joins):
        bottom = copy.transform.transform_point(_ORIGIN)
        footprint = _footprint(copy.nominal, (0.0, 0.0, 1.0))
        rests = any(
            _contact(faces[other], bottom, (0.0, 0.0, 1.0), 1.0, footprint) for other in range(len(joins)) if other != position
        )
        solids.append(_place(local(copy.feature, copy.block, JOIN_OVERLAP, 0.0), copy.transform) if rests else copy.nominal)
    body = engine.union(solids)

    # 3. Cuts that end on a surface of the joined body go CUT_OVERSHOOT beyond it.
    problems: list[Problem] = []
    body_faces = _faces(body)
    tools: list[Mesh3D] = []
    for copy in cuts:
        start_local, end_local = _cut_ends(copy.block)
        start, end = copy.transform.transform_point(start_local), copy.transform.transform_point(end_local)
        direction = _unit((end.x - start.x, end.y - start.y, end.z - start.z))
        footprint = _footprint(copy.nominal, direction)
        below = CUT_OVERSHOOT if _contact(body_faces, start, direction, -1.0, footprint) else 0.0
        above = CUT_OVERSHOOT if _contact(body_faces, end, direction, 1.0, footprint) else 0.0
        tool = copy.nominal if below == above == 0.0 else _place(local(copy.feature, copy.block, below, above), copy.transform)
        tools.append(tool)
        # 4. Every cut must share volume with the joins.
        reason = _misses(body, tool, engine)
        if reason is not None:
            which = f" (copy {copy.number + 1} of {copy.count})" if copy.count > 1 else ""
            text = f'the {copy.block.block}{which} {reason} part "{part.name}", so it removes nothing'
            problems.append(Problem(code=_P.CUT_TOUCHES_NOTHING, path=f"{path}.features[{copy.feature}]", text=text))

    # 5. Joins minus cuts, then the result's checks.
    result = engine.combine(MeshBooleanOperation.DIFFERENCE, body, engine.union(tools)) if tools else body
    problems += solid_problems(result, part.name, path)
    return (None if problems else result), problems


def solid_problems(mesh: Mesh3D, name: str, path: str) -> list[Problem]:
    """``empty_part`` if ``mesh`` is empty; ``part_not_closed`` if it is not a closed, consistently wound solid."""
    if mesh.is_empty or mesh.face_count == 0:
        text = f'the cuts remove all the material of part "{name}"'
        return [Problem(code=_P.EMPTY_PART, path=path, text=text)]
    report = analyze_integrity(mesh, check_self_intersection=False)
    found = [words for code, words in _NOT_CLOSED.items() if report.has(code)]
    if found:
        text = f'part "{name}" is not a closed solid: ' + "; ".join(found)
        return [Problem(code=_P.PART_NOT_CLOSED, path=path, text=text)]
    return []


def _misses(body: Mesh3D, tool: Mesh3D, engine: "_Engine") -> str | None:
    """Why ``tool`` shares no volume with ``body`` ('does not reach', 'only touches the surface of'), or None."""
    analysis = analyze_interference(body, tool)
    if analysis.interferes:
        return None
    if analysis.kind is InterferenceKind.TOUCHING:
        return "only touches the surface of"
    if analysis.kind is InterferenceKind.SEPARATE:
        return "does not reach"
    # Indeterminate (for example a body in several pieces): decide by the volume they share.
    shared = engine.combine(MeshBooleanOperation.INTERSECTION, body, tool)
    return "does not reach" if shared.is_empty else None


# -- blocks ----------------------------------------------------------------------------------------------------


def _local(block: AnyBlock, below: float, above: float, engine: "_Engine") -> Mesh3D:
    """The block in its block frame, extended ``below`` before its start and ``above`` beyond its end (mm)."""
    cut = MeshBooleanOperation.DIFFERENCE
    over = CUT_OVERSHOOT
    if isinstance(block, BoxBlock):
        length, width, height = block.size
        return _slab(length, width, -below, height)
    if isinstance(block, CylinderBlock):
        return _disc(block.diameter, -below, block.height)
    if isinstance(block, TubeBlock):
        outer, inner = _disc(block.outer, -below, block.height), _disc(block.inner, -below - over, block.height + over)
        return engine.combine(cut, outer, inner)
    if isinstance(block, StandoffBlock):
        outer, hole = _disc(block.outer, -below, block.height), _disc(block.hole, -below - over, block.height + over)
        return engine.combine(cut, outer, hole)
    if isinstance(block, ShellBlock):
        (length, width, height), wall = block.size, block.wall
        outside = _slab(length, width, -below, height)
        pocket = _slab(length - 2 * wall, width - 2 * wall, wall, height + over)
        return engine.combine(cut, outside, pocket)
    if isinstance(block, ArmBlock):
        (x1, y1), (x2, y2) = block.from_, block.to
        return _slab(math.hypot(x2 - x1, y2 - y1), block.width, -below, block.height)
    if isinstance(block, HoleBlock):
        prism = _disc(block.diameter, -below, block.depth + above)
        if block.axis == "x":
            return _place(prism, Transform3D.from_axis_angle(_Y, math.pi / 2))  # +z becomes +x
        if block.axis == "y":
            return _place(prism, Transform3D.from_axis_angle(_X, -math.pi / 2))  # +z becomes +y
        return prism
    if isinstance(block, SlotBlock):
        straight, top = block.length - block.width, block.depth + above
        middle = _slab(straight, block.width, -below, top)
        ends = [_disc(block.width, -below, top, x=side * straight / 2) for side in (-1.0, 1.0)]
        return engine.union([middle, *ends])
    assert isinstance(block, CutoutBlock)
    length, width, height = block.size
    return _slab(length, width, -below, height + above)


def _cut_ends(block: AnyBlock) -> tuple[Vector3D, Vector3D]:
    """A cut's start and end points on its axis, in its block frame."""
    if isinstance(block, HoleBlock):
        depth = block.depth
        end = {"x": (depth, 0.0, 0.0), "y": (0.0, depth, 0.0), "z": (0.0, 0.0, depth)}[block.axis]
        return _ORIGIN, Vector3D(x=end[0], y=end[1], z=end[2])
    if isinstance(block, SlotBlock):
        return _ORIGIN, Vector3D(x=0.0, y=0.0, z=block.depth)
    assert isinstance(block, CutoutBlock)
    return _ORIGIN, Vector3D(x=0.0, y=0.0, z=block.size[2])


def _placement(block: AnyBlock) -> Transform3D:
    """Block frame to design frame, before any repeat."""
    if isinstance(block, ArmBlock):
        (x1, y1), (x2, y2) = block.from_, block.to
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        cos, sin = dx / length, dy / length  # the bar's direction, so no angle (and no C-library atan2) is needed
        return Transform3D(
            matrix=((cos, -sin, 0.0, (x1 + x2) / 2), (sin, cos, 0.0, (y1 + y2) / 2), (0.0, 0.0, 1.0, block.z), (0.0, 0.0, 0.0, 1.0))
        )
    yaw = block.yaw if isinstance(block, (BoxBlock, ShellBlock, SlotBlock, CutoutBlock)) else 0.0
    return _turned_and_moved(block.at, yaw)


def _turned_and_moved(at: tuple[float, float, float], yaw: float) -> Transform3D:
    """Turn ``yaw`` degrees about the vertical axis through the origin, then move the origin to ``at``."""
    move = Transform3D.from_translation(Vector3D(x=at[0], y=at[1], z=at[2]))
    return Transform3D.from_axis_angle(_UP, math.radians(yaw)).then(move) if yaw else move


def _copies(block: AnyBlock) -> list[Transform3D]:
    """The placement of every copy: the block itself, then the copies its repeat makes."""
    base = _placement(block)
    repeat = block.repeat
    if repeat is None:
        return [base]
    out = [base]
    for number in range(1, repeat.count):
        if repeat.step is not None:
            dx, dy, dz = repeat.step
            out.append(base.then(Transform3D.from_translation(Vector3D(x=number * dx, y=number * dy, z=number * dz))))
        else:
            assert repeat.around is not None
            cx, cy = repeat.around
            turn = Transform3D.from_axis_angle(_UP, 2 * math.pi * number / repeat.count)
            around = (
                Transform3D.from_translation(Vector3D(x=-cx, y=-cy, z=0.0))
                .then(turn)
                .then(Transform3D.from_translation(Vector3D(x=cx, y=cy, z=0.0)))
            )
            out.append(base.then(around))
    return out


def _component_mesh(component: AnyComponent) -> Mesh3D:
    if isinstance(component, BoxComponent):
        length, width, height = component.size
        local = _slab(length, width, 0.0, height)
    else:
        local = _disc(component.diameter, 0.0, component.height)
    return _place(local, _turned_and_moved(component.at, component.yaw))


# -- meshes ----------------------------------------------------------------------------------------------------


def _place(mesh: Mesh3D, transform: Transform3D) -> Mesh3D:
    return apply_mesh_transform(_TRANSFORMS, MeshTransformRequest(mesh=mesh, transform=transform))


def _slab(length: float, width: float, bottom: float, top: float) -> Mesh3D:
    """A box over [-length/2, length/2] x [-width/2, width/2] x [bottom, top]. ``top`` is exact when bottom <= 0."""
    height = top - bottom
    return _place(tessellate_box(length, width, height), Transform3D.from_translation(Vector3D(x=0.0, y=0.0, z=top - height / 2)))


def _disc(diameter: float, bottom: float, top: float, *, x: float = 0.0, y: float = 0.0) -> Mesh3D:
    """A vertical 64-sided prism drawn around the circle of ``diameter`` centred on (x, y), from bottom to top."""
    height = top - bottom
    prism = tessellate_cylinder(diameter / 2 / COS_HALF_SIDE, height, _SETTINGS)
    half_side = Transform3D.from_axis_angle(_UP, _HALF_SIDE)  # flat sides, not corners, on the x and y axes
    return _place(prism, half_side.then(Transform3D.from_translation(Vector3D(x=x, y=y, z=top - height / 2))))


class _Engine:
    """The Boolean kernel, created on first use, so designs that need no Boolean need no optional engine."""

    def __init__(self) -> None:
        self._kernel: TrimeshManifoldKernel | None = None

    def combine(self, operation: MeshBooleanOperation, left: Mesh3D, right: Mesh3D) -> Mesh3D:
        if self._kernel is None:
            self._kernel = TrimeshManifoldKernel()
        return apply_mesh_boolean(self._kernel, MeshBooleanRequest(operation=operation, left=left, right=right))

    def union(self, meshes: Sequence[Mesh3D]) -> Mesh3D:
        """The union of one or more meshes, combined in pairs (a balanced tree, in a fixed order)."""
        level = list(meshes)
        while len(level) > 1:
            paired = [self.combine(MeshBooleanOperation.UNION, level[i], level[i + 1]) for i in range(0, len(level) - 1, 2)]
            level = paired + ([level[-1]] if len(level) % 2 else [])
        return level[0]


# -- faces in a plane ------------------------------------------------------------------------------------------


def _unit(vector: _Point) -> _Point:
    length = math.sqrt(vector[0] ** 2 + vector[1] ** 2 + vector[2] ** 2)
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def _faces(mesh: Mesh3D) -> list[_Face]:
    """Every face with a non-zero area: its unit normal and its corners."""
    points = [(v.x, v.y, v.z) for v in mesh.vertices]
    out: list[_Face] = []
    for face in mesh.faces:
        a, b, c = points[face.v0], points[face.v1], points[face.v2]
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        normal = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
        if normal != (0.0, 0.0, 0.0):
            out.append((_unit(normal), (a, b, c)))
    return out


def _axes(direction: _Point) -> tuple[_Point, _Point]:
    """Two directions in the plane across ``direction``: x and y for a vertical one, else across and up."""
    if abs(direction[2]) > 0.5:
        return (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
    across = _unit((-direction[1], direction[0], 0.0))
    return across, (0.0, 0.0, 1.0)


def _project(points: Sequence[_Point], direction: _Point) -> _Box2:
    (ux, uy, uz), (wx, wy, wz) = _axes(direction)
    us = [x * ux + y * uy + z * uz for x, y, z in points]
    ws = [x * wx + y * wy + z * wz for x, y, z in points]
    return min(us), max(us), min(ws), max(ws)


def _footprint(mesh: Mesh3D, direction: _Point) -> _Box2:
    """The extent of ``mesh`` in the plane across ``direction``."""
    return _project([(v.x, v.y, v.z) for v in mesh.vertices], direction)


def _contact(faces: list[_Face], point: Vector3D, direction: _Point, facing: float, footprint: _Box2) -> bool:
    """Whether a face lies in the plane through ``point`` across ``direction``, with its normal along
    ``facing * direction``, and overlaps ``footprint`` (the extents in that plane) by more than the tolerance."""
    dx, dy, dz = direction
    px, py, pz = point.x, point.y, point.z
    umin, umax, wmin, wmax = footprint
    tol = PLANE_TOLERANCE
    for (nx, ny, nz), corners in faces:
        if (nx * dx + ny * dy + nz * dz) * facing < _PARALLEL:
            continue
        if any(abs((x - px) * dx + (y - py) * dy + (z - pz) * dz) > tol for x, y, z in corners):
            continue
        fumin, fumax, fwmin, fwmax = _project(corners, direction)
        if fumin < umax - tol and fumax > umin + tol and fwmin < wmax - tol and fwmax > wmin + tol:
            return True
    return False
