"""Exact interference between two triangle meshes, and exact point location in a solid.

``analyze_interference(a, b)`` decides how two meshes relate in space, from their stored coordinates and
with no tolerance. ``locate_point(mesh, point)`` decides whether a point is inside, outside or on the
boundary of a valid solid. Both are pure Python and use the exact predicates of
``shapein3d.geometry._exact``, so no rounding can change an answer. ``InterferenceSession`` runs several
analyses against one shared work budget (``shapein3d.verification.verify_assembly`` uses it).

Kinds (``InterferenceKind``)
----------------------------
``separate``
    The meshes share no point.
``touching``
    The surfaces meet (at points, along segments, or face to face with the solids on opposite sides), but
    no surface passes through the other and neither solid is inside the other.
``intersecting``
    The volumes overlap: a pair of triangles crosses, two coplanar triangles with the same outward normal
    overlap with positive area, or a surface point of one solid lies strictly inside the other while the
    solid is not wholly inside it.
``contains``
    The first mesh ``a`` contains the second mesh ``b``: every vertex of ``b`` is inside ``a`` or on its
    boundary, at least one strictly inside, and the surfaces do not cross or overlap.
``contained``
    The first mesh ``a`` is contained in the second mesh ``b`` (the mirror of ``contains``).
``indeterminate``
    The analysis cannot conclude; ``reason`` says why. An incomplete analysis is never ``separate``,
    ``touching``, ``contains`` or ``contained``. It can be ``intersecting``: a crossing found before a
    limit was reached is a confirmed interference, and the counts are then lower bounds.

Independent meshes
------------------
Every triangle of ``a`` is compared with the triangles of ``b`` as triangles of two separate meshes: equal
vertex indices in the two meshes mean nothing, and no contact is allowed as adjacency (``shared=0`` in
``_exact.classify``). The adjacency rules of ``analyze_self_intersections``, which apply within one mesh,
are not used.

Procedure
---------
1. An empty mesh, different units or more faces than ``max_faces`` give ``indeterminate``.
2. If the closed bounding boxes do not meet, the meshes are ``separate``: they share no point. This is the
   only conclusion drawn for meshes that are not valid solids (apart from ``intersecting``).
3. A uniform grid over the faces of ``b`` gives the candidate pairs; each face of ``a`` looks up the cells
   its bounding box covers and each pair is tested exactly once, in the cell of the low corner of the
   overlap of the two boxes (the rule of ``analyze_self_intersections``). Faces covering more than 64 cells
   are compared with every face of the other mesh. Faces with exactly zero area have no plane and are
   skipped and counted. A pair is ``CROSS`` (crossing), ``OVERLAP`` (coplanar with positive common area:
   overlapping when the outward normals agree, a face contact when they are opposite) or ``TOUCH``.
4. A crossing or overlapping pair makes the result ``intersecting``.
5. Otherwise both meshes must be valid solids (see ``SOLID_REQUIREMENTS``), or the result is
   ``indeterminate`` (``invalid_solid``, ``multiple_components`` or ``solid_unverified``).
6. A touching pair or face contact must not be a *pass-through*: a vertex or edge of one triangle that lies
   in the other triangle's plane and meets it, while the faces of its mesh around that vertex or edge have
   corners strictly on both sides of the plane. Then that surface goes through the other at the contact
   without any crossing pair, and unless step 7 proves an overlap the result is ``unresolved_contact``
   rather than a guess.
7. Every vertex of ``a`` inside the closed box of ``b`` is located in ``b`` with ``locate_point``, and every
   vertex of ``b`` in the box of ``a`` in ``a``; vertices outside the box are outside. A vertex strictly
   inside together with one strictly outside means a surface point of one solid is in the other's
   interior, so the volumes overlap: ``intersecting``. Vertices of ``a`` inside ``b`` (none outside) and no
   vertex of ``b`` inside ``a`` give ``contained``; the reverse ``contains``. A mesh all of whose vertices
   lie on the other's boundary, or a vertex that cannot be located, gives ``unresolved_containment``.
8. Otherwise ``touching`` if any contact was found, else ``separate``.

Point location
--------------
``locate_point`` follows the segment from the point to a point beyond the mesh's largest X. For each
face it decides exactly whether the point lies on the face (``boundary``), whether the segment passes
through the face's interior (counted +1 when it leaves through the outer side, -1 when it enters), or
whether it touches an edge or a vertex or runs in the face's plane over the face, in which case the next
of a fixed list of directions is tried. The sum is the winding number: 1 inside, 0 outside. Any other
value means the mesh is not a valid outward solid, and the point is ``unresolved``, as it is when every
direction is degenerate. Only faces whose bounding boxes meet the segment are examined (a grid over the
faces' Y-Z boxes finds them).

What exact means here
---------------------
The coordinates that are classified are the stored floats. A transform or a tessellation rounds them, so
two surfaces that should touch in exact arithmetic can be a float step apart (``separate``) or overlap
by one (``intersecting``). Nothing is snapped and there is no tolerance. The classification is of triangle
pairs and vertices: rule 6 makes pass-through contacts at edges and vertices indeterminate instead of guessing, and
the tests compare the decisions with independent references, but no formal proof is claimed for every
degenerate polyhedral configuration.

Limits
------
``InterferenceLimits`` bounds the work with counts, never time, so results do not depend on the machine.
The budgets for bounding-box checks, exact pair tests and point tests are shared by all the analyses of
one ``InterferenceSession``; the grid entries are bounded per analysis. Reaching a limit stops the
analysis with ``indeterminate`` and the limit's reason (or ``intersecting`` if a crossing was already
found).
"""

import math
from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from shapein3d.contracts import ContractModel, Vector3D
from shapein3d.geometry import _exact
from shapein3d.geometry.integrity import (
    ReadinessProfile,
    ReadinessStatus,
    check_operation_readiness,
    non_manifold_vertices,
)
from shapein3d.geometry.intersections import AnalysisStatus, IntegrityLimits
from shapein3d.geometry.mesh import Mesh3D
from shapein3d.geometry.topology import analyze_topology

_MAX_EXAMPLES = 10
_MAX_CELLS_PER_FACE = 64
_Point = tuple[float, float, float]
_Box = tuple[float, float, float, float, float, float]


class InterferenceKind(StrEnum):
    """How two meshes relate. See the module documentation. The values are stable identifiers."""

    SEPARATE = "separate"
    TOUCHING = "touching"
    INTERSECTING = "intersecting"
    CONTAINS = "contains"
    """The first mesh contains the second."""
    CONTAINED = "contained"
    """The first mesh is contained in the second."""
    INDETERMINATE = "indeterminate"


INTERFERING_KINDS = frozenset({InterferenceKind.INTERSECTING, InterferenceKind.CONTAINS, InterferenceKind.CONTAINED})
"""The kinds in which the two volumes share space."""


class InterferenceReason(StrEnum):
    """Why an analysis is indeterminate. The values are stable identifiers."""

    EMPTY_MESH = "empty_mesh"
    """A mesh has no faces or no vertices."""
    UNIT_MISMATCH = "unit_mismatch"
    """The meshes have different units. Nothing is converted."""
    FACE_LIMIT = "face_limit"
    """A mesh has more faces than ``max_faces``."""
    WORK_BUDGET = "work_budget"
    """The shared ``max_bbox_checks``, ``max_pair_tests`` or ``max_point_tests`` was reached."""
    MEMORY_BUDGET = "memory_budget"
    """The grid would have more than ``max_grid_entries`` entries."""
    NUMERIC_RANGE = "numeric_range"
    """The coordinates are too extreme for the grid or for a ray to be formed."""
    INVALID_SOLID = "invalid_solid"
    """A mesh is not a valid solid (see ``SOLID_REQUIREMENTS``), so containment and touching cannot be decided."""
    MULTIPLE_COMPONENTS = "multiple_components"
    """A mesh has more than one connected component (a cavity or separate pieces), which is not supported."""
    SOLID_UNVERIFIED = "solid_unverified"
    """The self-intersection check of a mesh did not finish, so it is not known to be a valid solid."""
    UNRESOLVED_CONTACT = "unresolved_contact"
    """At a contact a surface may pass through the other at an edge or vertex, without a crossing pair."""
    UNRESOLVED_CONTAINMENT = "unresolved_containment"
    """No vertex decides containment (every vertex is on the other's boundary), or a vertex could not be located."""
    PAIR_LIMIT = "pair_limit"
    """The pair was not analysed because an assembly had more pairs than ``max_pairs``."""


SOLID_REQUIREMENTS = (
    "non-empty",
    "no degenerate or duplicate faces",
    "closed and edge-manifold",
    "vertex-manifold",
    "consistently wound with positive volume (outward)",
    "no self-crossing or self-overlap",
    "one connected component",
)
"""What a mesh must satisfy for containment and touching to be decided. Checked with
``check_operation_readiness(mesh, MESH_BOOLEAN_OPERAND)``, ``non_manifold_vertices`` and ``analyze_topology``."""


class PointLocation(StrEnum):
    """Where a point is relative to a solid."""

    INSIDE = "inside"
    OUTSIDE = "outside"
    BOUNDARY = "boundary"
    UNRESOLVED = "unresolved"
    """Every direction tried was degenerate, the winding number was not 0 or 1, or a limit was reached."""


class InterferenceLimits(ContractModel):
    """Bounds of interference analyses, by counts. The work budgets are shared by one ``InterferenceSession``."""

    max_pairs: int = Field(default=10_000, strict=True, ge=1, description="Most component pairs one assembly verification analyses.")
    max_faces: int = Field(default=100_000, strict=True, ge=1, description="Most faces a mesh may have to be analysed.")
    max_bbox_checks: int = Field(default=30_000_000, strict=True, ge=1, description="Most bounding-box comparisons in total.")
    max_pair_tests: int = Field(default=500_000, strict=True, ge=1, description="Most exact triangle-pair tests in total.")
    max_grid_entries: int = Field(default=2_000_000, strict=True, ge=1, description="Most (face, cell) grid entries of one analysis.")
    max_point_tests: int = Field(default=5_000_000, strict=True, ge=1, description="Most faces examined while locating points, in total.")


DEFAULT_INTERFERENCE_LIMITS = InterferenceLimits()


class InterferenceAnalysis(ContractModel):
    """The result of ``analyze_interference(a, b)``. Face pairs are ``(face of a, face of b)``."""

    kind: InterferenceKind = Field(description="How the meshes relate.")
    status: AnalysisStatus = Field(description="'complete' if the analysis finished; otherwise the counts are lower bounds.")
    reason: InterferenceReason | None = Field(default=None, description="Why the analysis is indeterminate or incomplete. None otherwise.")
    face_count_a: int = Field(strict=True, ge=0, description="Faces of a.")
    face_count_b: int = Field(strict=True, ge=0, description="Faces of b.")
    skipped_degenerate_face_count: int = Field(default=0, strict=True, ge=0, description="Zero-area faces of both meshes, which were not examined.")
    candidate_pair_count: int = Field(default=0, strict=True, ge=0, description="Face pairs whose boxes overlap and that were tested exactly.")
    crossing_count: int = Field(default=0, strict=True, ge=0, description="Face pairs that cross.")
    overlapping_count: int = Field(default=0, strict=True, ge=0, description="Coplanar face pairs with the same outward normal and a positive common area.")
    face_contact_count: int = Field(default=0, strict=True, ge=0, description="Coplanar face pairs with opposite outward normals and a positive common area.")
    touching_count: int = Field(default=0, strict=True, ge=0, description="Face pairs that touch without crossing or overlapping.")
    unseparated_contact_count: int = Field(default=0, strict=True, ge=0, description="Contacts where a surface may pass through the other (rule 6).")
    crossing_examples: tuple[tuple[int, int], ...] = Field(default=(), description="Up to ten crossing pairs, in increasing order.")
    overlapping_examples: tuple[tuple[int, int], ...] = Field(default=(), description="Up to ten overlapping pairs, in increasing order.")
    face_contact_examples: tuple[tuple[int, int], ...] = Field(default=(), description="Up to ten face-contact pairs, in increasing order.")
    touching_examples: tuple[tuple[int, int], ...] = Field(default=(), description="Up to ten touching pairs, in increasing order.")
    a_is_valid_solid: bool | None = Field(default=None, description="Whether a met SOLID_REQUIREMENTS. None if not evaluated.")
    b_is_valid_solid: bool | None = Field(default=None, description="Whether b met SOLID_REQUIREMENTS. None if not evaluated.")
    a_vertices_inside_b: int = Field(default=0, strict=True, ge=0, description="Vertices of a located strictly inside b (until decided).")
    a_vertices_outside_b: int = Field(default=0, strict=True, ge=0, description="Vertices of a strictly outside b (until decided).")
    b_vertices_inside_a: int = Field(default=0, strict=True, ge=0, description="Vertices of b located strictly inside a (until decided).")
    b_vertices_outside_a: int = Field(default=0, strict=True, ge=0, description="Vertices of b strictly outside a (until decided).")

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.status is AnalysisStatus.INDETERMINATE and self.kind not in (InterferenceKind.INDETERMINATE, InterferenceKind.INTERSECTING):
            raise ValueError("an incomplete analysis can only be indeterminate or a confirmed intersection")
        if self.kind is InterferenceKind.INDETERMINATE and (self.reason is None or self.status is not AnalysisStatus.INDETERMINATE):
            raise ValueError("an indeterminate result needs a reason and an indeterminate status")
        if self.status is AnalysisStatus.COMPLETE and self.reason is not None:
            raise ValueError("a complete analysis has no reason")
        return self

    @property
    def is_complete(self) -> bool:
        """Whether the analysis finished."""
        return self.status is AnalysisStatus.COMPLETE

    @property
    def interferes(self) -> bool:
        """Whether the volumes share space (intersecting, contains or contained). False when indeterminate."""
        return self.kind in INTERFERING_KINDS


class _Stop(Exception):
    def __init__(self, reason: InterferenceReason) -> None:
        super().__init__(reason.value)
        self.reason = reason


class _Faces:
    """The triangles of one mesh with their planes' projection axes and bounding boxes."""

    def __init__(self, mesh: Mesh3D) -> None:
        self.mesh = mesh
        self.points: list[_Point] = [(v.x, v.y, v.z) for v in mesh.vertices]
        self.indices = [face.indices for face in mesh.faces]
        count = len(self.indices)
        self.axes: list[int | None] = [None] * count
        self.boxes: list[_Box] = [(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)] * count
        self.live: list[int] = []
        points = self.points
        for index, (a, b, c) in enumerate(self.indices):
            pa, pb, pc = points[a], points[b], points[c]
            self.boxes[index] = (
                min(pa[0], pb[0], pc[0]), min(pa[1], pb[1], pc[1]), min(pa[2], pb[2], pc[2]),
                max(pa[0], pb[0], pc[0]), max(pa[1], pb[1], pc[1]), max(pa[2], pb[2], pc[2]),
            )  # fmt: skip
            axis = _exact.projection_axis((pa, pb, pc))
            if axis is not None:
                self.axes[index] = axis
                self.live.append(index)
        self.skipped = count - len(self.live)
        self.used = sorted({i for face in self.indices for i in face})
        self._vertex_faces: dict[int, list[int]] | None = None
        self._edge_faces: dict[tuple[int, int], list[int]] | None = None

    def vertex_faces(self, vertex: int) -> list[int]:
        if self._vertex_faces is None:
            found: dict[int, list[int]] = {}
            for index, face in enumerate(self.indices):
                for v in face:
                    found.setdefault(v, []).append(index)
            self._vertex_faces = found
        return self._vertex_faces.get(vertex, [])

    def edge_faces(self, u: int, w: int) -> list[int]:
        if self._edge_faces is None:
            found: dict[tuple[int, int], list[int]] = {}
            for index, (a, b, c) in enumerate(self.indices):
                for p, q in ((a, b), (b, c), (c, a)):
                    found.setdefault((p, q) if p < q else (q, p), []).append(index)
            self._edge_faces = found
        return self._edge_faces.get((u, w) if u < w else (w, u), [])

    def triangle(self, index: int) -> _exact.Triangle:
        a, b, c = self.indices[index]
        return (self.points[a], self.points[b], self.points[c])


class _Locator:
    """``locate_point`` for one mesh: a grid over the Y-Z boxes of its faces."""

    OFFSETS = ((0.0, 0.0),) + tuple(((k * 0.7548776662466927) % 1.0 - 0.5, (k * 0.5698402909980532) % 1.0 - 0.5) for k in range(1, 16))
    """Directions, as Y and Z offsets of the far end in units of 1/1000 of the mesh's size. The first is +X."""

    def __init__(self, faces: _Faces) -> None:
        self.faces = faces
        boxes = [faces.boxes[i] for i in faces.live]
        self.low = tuple(min(b[k] for b in boxes) for k in range(3)) if boxes else (0.0, 0.0, 0.0)
        self.high = tuple(max(b[k + 3] for b in boxes) for k in range(3)) if boxes else (0.0, 0.0, 0.0)
        extents = [max(b[4] - b[1], b[5] - b[2]) for b in boxes]
        cell = math.fsum(extents) / len(extents) if extents else 0.0
        self.size = max(self.high[0] - self.low[0], self.high[1] - self.low[1], self.high[2] - self.low[2])
        self.cell = cell if math.isfinite(cell) and cell > 0 else (self.size if math.isfinite(self.size) and self.size > 0 else 1.0)
        self.grid: dict[tuple[int, int], list[int]] = {}
        floor = math.floor
        for index in faces.live:
            b = faces.boxes[index]
            j0, k0 = floor((b[1] - self.low[1]) / self.cell), floor((b[2] - self.low[2]) / self.cell)
            j1, k1 = floor((b[4] - self.low[1]) / self.cell), floor((b[5] - self.low[2]) / self.cell)
            for j in range(j0, j1 + 1):
                for k in range(k0, k1 + 1):
                    self.grid.setdefault((j, k), []).append(index)

    def candidates(self, y0: float, z0: float, y1: float, z1: float) -> list[int]:
        floor, low, cell = math.floor, self.low, self.cell
        j0, k0 = floor((y0 - low[1]) / cell), floor((z0 - low[2]) / cell)
        j1, k1 = floor((y1 - low[1]) / cell), floor((z1 - low[2]) / cell)
        found: set[int] = set()
        for j in range(j0, j1 + 1):
            for k in range(k0, k1 + 1):
                members = self.grid.get((j, k))
                if members:
                    found.update(members)
        return sorted(found)


class InterferenceSession:
    """Analyses that share one work budget and cache per-mesh preparation.

    ``analyze(a, b)`` is ``analyze_interference`` against the session's remaining budget. A mesh's validity
    and point-location grid are computed once per session (meshes are immutable). The counters
    ``bbox_checks``, ``pair_tests`` and ``point_tests`` show the budget used so far.
    """

    def __init__(self, limits: InterferenceLimits | None = None, *, integrity_limits: IntegrityLimits | None = None) -> None:
        if limits is not None and not isinstance(limits, InterferenceLimits):
            raise TypeError(f"limits must be an InterferenceLimits, not {type(limits).__name__}")
        if integrity_limits is not None and not isinstance(integrity_limits, IntegrityLimits):
            raise TypeError(f"integrity_limits must be an IntegrityLimits, not {type(integrity_limits).__name__}")
        self.limits = limits or DEFAULT_INTERFERENCE_LIMITS
        self.integrity_limits = integrity_limits
        self.bbox_checks = 0
        self.pair_tests = 0
        self.point_tests = 0
        self._faces: dict[int, tuple[Mesh3D, _Faces]] = {}
        self._validity: dict[int, InterferenceReason | None] = {}
        self._locators: dict[int, _Locator] = {}

    # -- budget and caches -----------------------------------------------------------------

    def _spend_boxes(self, amount: int) -> None:
        self.bbox_checks += amount
        if self.bbox_checks > self.limits.max_bbox_checks:
            raise _Stop(InterferenceReason.WORK_BUDGET)

    def _spend_pair(self) -> None:
        self.pair_tests += 1
        if self.pair_tests > self.limits.max_pair_tests:
            raise _Stop(InterferenceReason.WORK_BUDGET)

    def _spend_point(self, amount: int) -> None:
        self.point_tests += amount
        if self.point_tests > self.limits.max_point_tests:
            raise _Stop(InterferenceReason.WORK_BUDGET)

    def faces(self, mesh: Mesh3D) -> _Faces:
        cached = self._faces.get(id(mesh))
        if cached is None or cached[0] is not mesh:
            cached = (mesh, _Faces(mesh))
            self._faces[id(mesh)] = cached
        return cached[1]

    def validity(self, mesh: Mesh3D) -> InterferenceReason | None:
        """None if ``mesh`` is a valid solid, otherwise why not."""
        key = id(mesh)
        if key not in self._validity:
            self._validity[key] = _solid_problem(mesh, self.integrity_limits)
        return self._validity[key]

    def locator(self, mesh: Mesh3D) -> _Locator:
        key = id(mesh)
        found = self._locators.get(key)
        if found is None or found.faces.mesh is not mesh:
            found = _Locator(self.faces(mesh))
            self._locators[key] = found
        return found

    # -- point location ---------------------------------------------------------------------

    def locate(self, mesh: Mesh3D, point: _Point) -> PointLocation:
        locator = self.locator(mesh)
        low, high = locator.low, locator.high
        if not all(low[k] <= point[k] <= high[k] for k in range(3)):
            return PointLocation.OUTSIDE
        far_x = high[0] + (locator.size + 1.0)
        if not math.isfinite(far_x) or far_x <= high[0]:
            raise _Stop(InterferenceReason.NUMERIC_RANGE)
        faces = locator.faces
        scale = locator.size / 1000.0 if locator.size > 0 else 1.0
        for dy, dz in _Locator.OFFSETS:
            far = (far_x, point[1] + dy * scale, point[2] + dz * scale)
            if not (math.isfinite(far[1]) and math.isfinite(far[2])):
                continue
            y0, y1 = min(point[1], far[1]), max(point[1], far[1])
            z0, z1 = min(point[2], far[2]), max(point[2], far[2])
            candidates = locator.candidates(y0, z0, y1, z1)
            self._spend_point(len(candidates))
            winding = 0
            degenerate = False
            for index in candidates:
                box = faces.boxes[index]
                if box[3] < point[0] or box[4] < y0 or box[1] > y1 or box[5] < z0 or box[2] > z1:
                    continue
                hit = _ray_hit(faces.triangle(index), point, far)
                if hit is None:
                    degenerate = True
                    break
                if hit == _BOUNDARY:
                    return PointLocation.BOUNDARY
                winding += hit
            if degenerate:
                continue
            if winding == 1:
                return PointLocation.INSIDE
            if winding == 0:
                return PointLocation.OUTSIDE
            return PointLocation.UNRESOLVED
        return PointLocation.UNRESOLVED

    # -- pairwise analysis ------------------------------------------------------------------

    def analyze(self, a: Mesh3D, b: Mesh3D) -> InterferenceAnalysis:
        """``analyze_interference(a, b)`` within this session's budget."""
        if not isinstance(a, Mesh3D) or not isinstance(b, Mesh3D):
            raise TypeError("a and b must be Mesh3D values")
        return _Pair(self, a, b).run()


_BOUNDARY = 2


def _ray_hit(tri: _exact.Triangle, p: _Point, q: _Point) -> int | None:
    """How segment ``pq`` meets ``tri``: +1 leaving, -1 entering, 0 not through it, _BOUNDARY if ``p`` is on it,
    None if degenerate (through an edge or vertex, or in the plane over the triangle). ``q`` is outside the mesh."""
    a, b, c = tri
    sp = _exact.side(a, b, c, p)
    if sp == 0:
        if _exact.segment_meets_triangle(p, p, tri):
            return _BOUNDARY
        if _exact.side(a, b, c, q) == 0 and _exact.segment_meets_triangle(p, q, tri):
            return None
        return 0
    sq = _exact.side(a, b, c, q)
    if sq == 0 or sp == sq:
        return 0  # q lies outside the mesh's bounds, so meeting the plane at q is not meeting the triangle
    o1, o2, o3 = _exact.side(p, q, a, b), _exact.side(p, q, b, c), _exact.side(p, q, c, a)
    if (o1 > 0 and o2 > 0 and o3 > 0) or (o1 < 0 and o2 < 0 and o3 < 0):
        return 1 if sp < 0 else -1
    if (o1 > 0 or o2 > 0 or o3 > 0) and (o1 < 0 or o2 < 0 or o3 < 0):
        return 0
    return None


def _solid_problem(mesh: Mesh3D, limits: IntegrityLimits | None) -> InterferenceReason | None:
    readiness = check_operation_readiness(mesh, ReadinessProfile.MESH_BOOLEAN_OPERAND, check_self_intersection=True, limits=limits)
    if readiness.status is ReadinessStatus.NOT_READY:
        return InterferenceReason.INVALID_SOLID
    if non_manifold_vertices(mesh):
        return InterferenceReason.INVALID_SOLID
    if readiness.status is ReadinessStatus.INDETERMINATE:
        return InterferenceReason.SOLID_UNVERIFIED
    if analyze_topology(mesh).component_count != 1:
        return InterferenceReason.MULTIPLE_COMPONENTS
    return None


def _boxes_meet(p: _Box, q: _Box) -> bool:
    return not (p[0] > q[3] or q[0] > p[3] or p[1] > q[4] or q[1] > p[4] or p[2] > q[5] or q[2] > p[5])


def _mesh_box(faces: _Faces) -> _Box:
    points = [faces.points[i] for i in faces.used]
    return (
        min(p[0] for p in points), min(p[1] for p in points), min(p[2] for p in points),
        max(p[0] for p in points), max(p[1] for p in points), max(p[2] for p in points),
    )  # fmt: skip


class _Pair:
    """One analysis of a against b."""

    def __init__(self, session: InterferenceSession, a: Mesh3D, b: Mesh3D) -> None:
        self.session = session
        self.a, self.b = a, b
        self.tally = {"cross": 0, "overlap": 0, "face": 0, "touch": 0}
        self.examples: dict[str, list[tuple[int, int]]] = {key: [] for key in self.tally}
        self.unseparated = 0
        self.pair_tests = 0
        self.skipped = 0
        self.valid: tuple[bool | None, bool | None] = (None, None)
        self.vertices = [0, 0, 0, 0]  # a inside b, a outside b, b inside a, b outside a

    def result(self, kind: InterferenceKind, reason: InterferenceReason | None = None) -> InterferenceAnalysis:
        complete = reason is None
        return InterferenceAnalysis(
            kind=kind,
            status=AnalysisStatus.COMPLETE if complete else AnalysisStatus.INDETERMINATE,
            reason=reason,
            face_count_a=self.a.face_count,
            face_count_b=self.b.face_count,
            skipped_degenerate_face_count=self.skipped,
            candidate_pair_count=self.pair_tests,
            crossing_count=self.tally["cross"],
            overlapping_count=self.tally["overlap"],
            face_contact_count=self.tally["face"],
            touching_count=self.tally["touch"],
            unseparated_contact_count=self.unseparated,
            crossing_examples=tuple(self.examples["cross"]),
            overlapping_examples=tuple(self.examples["overlap"]),
            face_contact_examples=tuple(self.examples["face"]),
            touching_examples=tuple(self.examples["touch"]),
            a_is_valid_solid=self.valid[0],
            b_is_valid_solid=self.valid[1],
            a_vertices_inside_b=self.vertices[0],
            a_vertices_outside_b=self.vertices[1],
            b_vertices_inside_a=self.vertices[2],
            b_vertices_outside_a=self.vertices[3],
        )

    def indeterminate(self, reason: InterferenceReason) -> InterferenceAnalysis:
        if self.tally["cross"] or self.tally["overlap"]:
            return self.result(InterferenceKind.INTERSECTING, reason)  # confirmed before the limit
        return self.result(InterferenceKind.INDETERMINATE, reason)

    def run(self) -> InterferenceAnalysis:
        a, b, limits = self.a, self.b, self.session.limits
        if a.is_empty or b.is_empty or not a.faces or not b.faces:
            return self.indeterminate(InterferenceReason.EMPTY_MESH)
        if a.unit != b.unit:
            return self.indeterminate(InterferenceReason.UNIT_MISMATCH)
        if a.face_count > limits.max_faces or b.face_count > limits.max_faces:
            return self.indeterminate(InterferenceReason.FACE_LIMIT)
        fa, fb = self.session.faces(a), self.session.faces(b)
        self.skipped = fa.skipped + fb.skipped
        box_a, box_b = _mesh_box(fa), _mesh_box(fb)
        if not _boxes_meet(box_a, box_b):
            return self.result(InterferenceKind.SEPARATE)
        try:
            self.search(fa, fb)
        except _Stop as stop:
            return self.indeterminate(stop.reason)
        if self.tally["cross"] or self.tally["overlap"]:
            return self.result(InterferenceKind.INTERSECTING)
        problem_a, problem_b = self.session.validity(a), self.session.validity(b)
        self.valid = (problem_a is None, problem_b is None)
        if problem_a is not None or problem_b is not None:
            return self.indeterminate(problem_a or problem_b)  # type: ignore[arg-type]
        try:
            a_in = self.containment(fa, b, box_b, 0)
            b_in = self.containment(fb, a, box_a, 2)
        except _Stop as stop:
            return self.indeterminate(stop.reason)
        if a_in == "both" or b_in == "both" or (a_in == "inside" and b_in == "inside"):
            return self.result(InterferenceKind.INTERSECTING)  # proven by the vertices, whatever the contacts
        if self.unseparated:
            return self.indeterminate(InterferenceReason.UNRESOLVED_CONTACT)
        if a_in is None or b_in is None:
            return self.indeterminate(InterferenceReason.UNRESOLVED_CONTAINMENT)
        if a_in == "inside":
            return self.result(InterferenceKind.CONTAINED)
        if b_in == "inside":
            return self.result(InterferenceKind.CONTAINS)
        touching = self.tally["touch"] or self.tally["face"]
        return self.result(InterferenceKind.TOUCHING if touching else InterferenceKind.SEPARATE)

    # -- surface contacts --------------------------------------------------------------------

    def search(self, fa: _Faces, fb: _Faces) -> None:
        if not fa.live or not fb.live:
            return
        session, limits = self.session, self.session.limits
        boxes_a, boxes_b = fa.boxes, fb.boxes
        extents = [max(bx[3] - bx[0], bx[4] - bx[1], bx[5] - bx[2]) for bx in (*(boxes_a[i] for i in fa.live), *(boxes_b[i] for i in fb.live))]
        cell = math.fsum(extents) / len(extents)
        origin = tuple(min(min(boxes_a[i][k] for i in fa.live), min(boxes_b[i][k] for i in fb.live)) for k in range(3))
        if not (math.isfinite(cell) and cell > 0):
            raise _Stop(InterferenceReason.NUMERIC_RANGE)
        floor = math.floor

        def cells(box: _Box) -> tuple[int, int, int, int, int, int]:
            return (
                floor((box[0] - origin[0]) / cell), floor((box[1] - origin[1]) / cell), floor((box[2] - origin[2]) / cell),
                floor((box[3] - origin[0]) / cell), floor((box[4] - origin[1]) / cell), floor((box[5] - origin[2]) / cell),
            )  # fmt: skip

        try:
            cells_a = {i: cells(boxes_a[i]) for i in fa.live}
            cells_b = {j: cells(boxes_b[j]) for j in fb.live}
        except (OverflowError, ValueError):
            raise _Stop(InterferenceReason.NUMERIC_RANGE) from None

        def span(c: tuple[int, int, int, int, int, int]) -> int:
            return (c[3] - c[0] + 1) * (c[4] - c[1] + 1) * (c[5] - c[2] + 1)

        grid: dict[tuple[int, int, int], list[int]] = {}
        large_b: list[int] = []
        entries = 0
        for j in fb.live:
            c = cells_b[j]
            size = span(c)
            if size > _MAX_CELLS_PER_FACE:
                large_b.append(j)
                continue
            entries += size
            if entries > limits.max_grid_entries:
                raise _Stop(InterferenceReason.MEMORY_BUDGET)
            for x in range(c[0], c[3] + 1):
                for y in range(c[1], c[4] + 1):
                    for z in range(c[2], c[5] + 1):
                        grid.setdefault((x, y, z), []).append(j)
        large_set = set(large_b)

        for i in fa.live:
            box, c = boxes_a[i], cells_a[i]
            if span(c) > _MAX_CELLS_PER_FACE:
                # A large face of a is compared with every face of b.
                session._spend_boxes(len(fb.live))
                for j in fb.live:
                    if _boxes_meet(box, boxes_b[j]):
                        self.test(fa, fb, i, j)
                continue
            for x in range(c[0], c[3] + 1):
                for y in range(c[1], c[4] + 1):
                    for z in range(c[2], c[5] + 1):
                        members = grid.get((x, y, z))
                        if not members:
                            continue
                        session._spend_boxes(len(members))
                        for j in members:
                            other = boxes_b[j]
                            if not _boxes_meet(box, other):
                                continue
                            cb = cells_b[j]
                            # Tested only in the cell that holds the low corner of the overlap of the two boxes.
                            if max(c[0], cb[0]) != x or max(c[1], cb[1]) != y or max(c[2], cb[2]) != z:
                                continue
                            self.test(fa, fb, i, j)
            if large_set:
                session._spend_boxes(len(large_b))
                for j in large_b:
                    if _boxes_meet(box, boxes_b[j]):
                        self.test(fa, fb, i, j)

    def test(self, fa: _Faces, fb: _Faces, i: int, j: int) -> None:
        self.session._spend_pair()
        self.pair_tests += 1
        ta, tb = fa.triangle(i), fb.triangle(j)
        axis = fa.axes[i]
        kind = _exact.classify(ta, tb, 0, axis)  # independent meshes: nothing is shared
        if kind == _exact.NONE:
            return
        if kind == _exact.CROSS:
            key = "cross"
        elif kind == _exact.OVERLAP:
            assert axis is not None
            pa = [_exact.project(p, axis) for p in ta]
            pb = [_exact.project(p, axis) for p in tb]
            same = _exact.orient2d(pa[0], pa[1], pa[2]) * _exact.orient2d(pb[0], pb[1], pb[2])  # same sign: same outward normal
            key = "overlap" if same > 0 else "face"
        else:
            key = "touch"
        if key in ("touch", "face") and (_passes_through(ta, fb, j) or _passes_through(tb, fa, i)):
            self.unseparated += 1
        self.tally[key] += 1
        found = self.examples[key]
        if len(found) < _MAX_EXAMPLES or (i, j) < found[-1]:
            found.append((i, j))
            found.sort()
            del found[_MAX_EXAMPLES:]

    # -- containment -------------------------------------------------------------------------

    def containment(self, faces: _Faces, other: Mesh3D, other_box: _Box, slot: int) -> str | None:
        """'inside', 'outside' or 'both' for the vertices of ``faces`` in ``other``; None if not decided."""
        inside = outside = 0
        for index in faces.used:
            point = faces.points[index]
            if not (other_box[0] <= point[0] <= other_box[3] and other_box[1] <= point[1] <= other_box[4] and other_box[2] <= point[2] <= other_box[5]):
                where = PointLocation.OUTSIDE
            else:
                where = self.session.locate(other, point)
            if where is PointLocation.UNRESOLVED:
                return None
            if where is PointLocation.INSIDE:
                inside += 1
            elif where is PointLocation.OUTSIDE:
                outside += 1
            self.vertices[slot], self.vertices[slot + 1] = inside, outside
            if inside and outside:
                return "both"
        if inside:
            return "inside"
        if outside:
            return "outside"
        return None  # every vertex is on the other's boundary


def _passes_through(t: _exact.Triangle, other: _Faces, face: int) -> bool:
    """Whether the surface of ``other`` may pass through triangle ``t`` at its contact with face ``face``.

    True when a vertex or an edge of ``face`` lies in ``t``'s plane, meets ``t``, and the faces of ``other``
    around that vertex or edge have corners strictly on both sides of the plane: the surface then goes from
    one side of ``t`` to the other at the contact, which no crossing pair reports.
    """
    a, b, c = t
    points = other.points
    corners = other.indices[face]
    sides = [_exact.side(a, b, c, points[v]) for v in corners]

    def straddles(faces: list[int]) -> bool:
        seen = {_exact.side(a, b, c, points[v]) for f in faces for v in other.indices[f]}
        return 1 in seen and -1 in seen

    for k, v in enumerate(corners):
        if sides[k] == 0 and _exact.segment_meets_triangle(points[v], points[v], t) and straddles(other.vertex_faces(v)):
            return True
    for k in range(3):
        u, w = corners[k], corners[(k + 1) % 3]
        if sides[k] == 0 and sides[(k + 1) % 3] == 0 and _exact.segment_meets_triangle(points[u], points[w], t):
            if straddles(other.edge_faces(u, w)):
                return True
    return False


def analyze_interference(
    a: Mesh3D, b: Mesh3D, *, limits: InterferenceLimits | None = None, integrity_limits: IntegrityLimits | None = None
) -> InterferenceAnalysis:
    """How mesh ``a`` relates to mesh ``b``. See the module documentation.

    Args:
        a, b: The meshes, in the same unit. Neither is changed. ``contains`` means ``a`` contains ``b``.
        limits: Bounds of the analysis. Default ``InterferenceLimits()``.
        integrity_limits: Limits of the self-intersection check that decides whether each mesh is a valid solid.

    Returns:
        An ``InterferenceAnalysis``. Expected problems (units, invalid solids, limits) are reported in it.

    Raises:
        TypeError: If an argument has the wrong type.
    """
    return InterferenceSession(limits, integrity_limits=integrity_limits).analyze(a, b)


def locate_point(mesh: Mesh3D, point: Vector3D, *, limits: InterferenceLimits | None = None) -> PointLocation:
    """Whether ``point`` (in the mesh's unit) is inside, outside or on the boundary of the solid ``mesh``. Exact.

    The mesh must be a closed, consistently outward-wound solid for the answer to mean anything; this function
    does not check it (``analyze_interference`` does). A winding number other than 0 or 1 gives ``unresolved``.

    Raises:
        TypeError: If an argument has the wrong type.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    if not isinstance(point, Vector3D):
        raise TypeError(f"point must be a Vector3D, not {type(point).__name__}")
    if mesh.is_empty or not mesh.faces:
        return PointLocation.OUTSIDE
    session = InterferenceSession(limits)
    try:
        return session.locate(mesh, (point.x, point.y, point.z))
    except _Stop:
        return PointLocation.UNRESOLVED
