"""Geometry integrity: what is wrong with a mesh, at which level, and whether it suits an operation.

This module joins the checks of ``validate_mesh`` and ``analyze_topology`` with new geometric
checks, and keeps four different questions apart. None of them is a single "is valid" flag.

A. Structural validity: can the data be represented at all?
    ``Mesh3D`` construction decides it (finite coordinates, valid indices, a unit and a
    convention); a mesh that fails does not exist. A report adds the facts about a structurally
    valid mesh that a consumer wants to see, such as ``empty_mesh`` and ``unreferenced_vertex``.
B. Topological validity: how do the faces connect?
    Boundary edges, non-manifold edges and vertices, inconsistent winding, several components,
    duplicate faces. An *open* surface is a legitimate mesh. It is described with severity
    ``info`` and never counts as an error by itself.
C. Geometric validity: what does the actual spatial geometry look like?
    Zero-area and (optionally) thin triangles, coincident vertices, self-intersections, and a
    closed surface whose volume is negative (inside out) or zero.
D. Operation readiness: does the mesh meet the requirements of one particular operation?
    ``check_operation_readiness`` evaluates a named profile, for example ``mesh_boolean_operand``,
    and answers ``ready``, ``not_ready`` or ``indeterminate``. The same open mesh is ready for a
    transform and not ready for a Boolean.

Reports describe; nothing is repaired, reordered, welded or dropped.

Issues, levels and severities
-----------------------------
Each issue has a code, the level it belongs to and a severity. ``error`` means the surface is
not a coherent, non-self-crossing surface (an edge shared by three faces, faces wound against
each other, duplicate faces, triangles that pass through each other). ``warning`` means a
suspicious or tolerance-based finding, or a condition some operations tolerate and others do
not. ``info`` describes a property that is not a defect.

======================================  ==============  ========  ============================
code                                    level           severity  count is
======================================  ==============  ========  ============================
``empty_mesh``                          structural      info      1
``unreferenced_vertex``                 structural      info      vertices
``open_boundary``                       topological     info      boundary edges
``multiple_components``                 topological     info      components
``non_manifold_edge``                   topological     error     edges (3 or more faces)
``inconsistent_orientation``            topological     error     edges
``duplicate_face``                      topological     error     faces
``reversed_duplicate_face``             topological     error     faces
``non_manifold_vertex``                 topological     warning   vertices (several fans)
``degenerate_triangle``                 geometric       warning   faces with exactly zero area
``thin_triangle``                       geometric       warning   faces (tolerance policy)
``coincident_vertices``                 geometric       warning   vertices at an earlier position
``near_coincident_vertices``            geometric       warning   vertices (tolerance policy)
``self_intersection_crossing``          geometric       error     pairs of faces
``self_intersection_overlap``           geometric       error     pairs of faces
``self_intersection_touching``          geometric       warning   pairs of faces
``negative_volume``                     geometric       warning   1 (closed mesh, inside out)
``zero_volume``                         geometric       warning   1 (closed mesh, no volume)
``self_intersection_indeterminate``     geometric       warning   1 (analysis did not finish)
``proximity_indeterminate``             geometric       warning   1 (analysis did not finish)
======================================  ==============  ========  ============================

``validate_mesh`` and ``analyze_topology`` are reused, not repeated: the codes they define keep
their spelling here.

Tolerance policy
----------------
The defaults introduce **no tolerance**. A ``TolerancePolicy`` with both fields ``None`` makes
every check exact, and the exact checks (zero-area triangles, vertices at identical
coordinates, self-intersection, the sign of the volume) give the same answer whatever the scale
of the mesh. Two optional checks need a tolerance, and each is dimensionless so it does not
depend on units:

``thin_triangle_ratio``
    A triangle is *thin* when ``2 * area / longest_edge**2`` is below this value. The ratio is
    the height over the longest edge: about 0.87 for an equilateral triangle, near 0 for a
    sliver, and unchanged when the triangle is scaled. A small but well shaped triangle is
    therefore never thin, however small its size. Triangles of exactly zero area are reported
    as ``degenerate_triangle`` instead. Accepted range: 1e-12 to 0.5; below 1e-12 the float
    evaluation cannot tell a sliver from a line.
``coincident_vertex_ratio``
    Two vertices are *near coincident* when their distance is at most this fraction of the
    largest side of the mesh's bounding box and not zero. Accepted range: 1e-12 to 0.1. A mesh
    whose coordinates are much larger than its size (far from the origin) cannot resolve
    distances finer than its own float spacing, so a tiny ratio can see nothing there.

Every number is computed from the stored floats in a fixed order, so the same mesh and settings
always give the same report.

Cost and limits
---------------
The structural, topological, volume and exact-coincidence checks are linear in the size of
the mesh. Self-intersection and near-coincidence use a spatial grid and are bounded by
``IntegrityLimits``; when a limit is reached the report holds an ``*_indeterminate`` issue, not
a clean result. See ``shapein3d.geometry.intersections`` for the details.

Operation readiness
-------------------
``check_operation_readiness(mesh, profile)`` evaluates the requirements of a profile:

``mesh_transform``
    No requirements. A transform moves vertices, so an open, non-manifold or empty mesh is
    ready.
``mesh_boolean_operand``
    No zero-area triangle, no duplicate face, closed surface, edge-manifold, consistent
    orientation, positive volume and no crossing or overlapping self-intersection. An empty
    mesh is ready (a Boolean with an empty operand follows set arithmetic).
``mesh_boolean_result``
    What a Boolean result must satisfy: no duplicate face, closed surface, edge-manifold,
    consistent orientation, positive volume (and no crossing, when self-intersection is
    checked). An empty result is ready, because an intersection can legitimately be empty.
``mesh_simplification_input``
    What the SDK's quadric simplification kernel needs: no zero-area triangle, no duplicate face,
    edge-manifold and consistent orientation. An open surface, several components and
    self-intersections are allowed. An empty mesh is ready.

Each requirement is ``satisfied``, ``violated``, ``unverified`` (the analysis behind it did not
finish) or ``not_evaluated`` (it was not requested). The overall status is ``not_ready`` if any
requirement is violated, otherwise ``indeterminate`` if any is unverified, otherwise ``ready``.
Touching self-contact does not make a mesh ``not_ready``; it is reported as a warning.
"""

import math
from enum import StrEnum
from types import MappingProxyType
from typing import Self

from pydantic import Field, model_validator

from shapein3d.contracts import ContractModel
from shapein3d.geometry.intersections import (
    DEFAULT_LIMITS,
    AnalysisStatus,
    IndeterminateReason,
    IntegrityLimits,
    SelfIntersectionAnalysis,
    analyze_self_intersections,
)
from shapein3d.geometry.measure import mesh_signed_volume, mesh_volume_sign
from shapein3d.geometry.mesh import Mesh3D
from shapein3d.geometry.topology import MeshTopology, analyze_topology
from shapein3d.geometry.validation import MeshIssueCode, _is_degenerate, validate_mesh

_MAX_EXAMPLES = 10
_MIN_RATIO = 1e-12


class IntegrityLevel(StrEnum):
    """Which kind of validity an issue concerns. The values are stable identifiers."""

    STRUCTURAL = "structural"
    TOPOLOGICAL = "topological"
    GEOMETRIC = "geometric"


class IntegritySeverity(StrEnum):
    """How serious an issue is in general, regardless of operation. Ordered: info < warning < error."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


_SEVERITY_ORDER = {IntegritySeverity.INFO: 0, IntegritySeverity.WARNING: 1, IntegritySeverity.ERROR: 2}


class IntegrityCode(StrEnum):
    """Which finding an issue reports. The values are stable identifiers."""

    EMPTY_MESH = "empty_mesh"
    UNREFERENCED_VERTEX = "unreferenced_vertex"
    OPEN_BOUNDARY = "open_boundary"
    MULTIPLE_COMPONENTS = "multiple_components"
    NON_MANIFOLD_EDGE = "non_manifold_edge"
    INCONSISTENT_ORIENTATION = "inconsistent_orientation"
    DUPLICATE_FACE = "duplicate_face"
    REVERSED_DUPLICATE_FACE = "reversed_duplicate_face"
    NON_MANIFOLD_VERTEX = "non_manifold_vertex"
    DEGENERATE_TRIANGLE = "degenerate_triangle"
    THIN_TRIANGLE = "thin_triangle"
    COINCIDENT_VERTICES = "coincident_vertices"
    NEAR_COINCIDENT_VERTICES = "near_coincident_vertices"
    SELF_INTERSECTION_CROSSING = "self_intersection_crossing"
    SELF_INTERSECTION_OVERLAP = "self_intersection_overlap"
    SELF_INTERSECTION_TOUCHING = "self_intersection_touching"
    NEGATIVE_VOLUME = "negative_volume"
    ZERO_VOLUME = "zero_volume"
    SELF_INTERSECTION_INDETERMINATE = "self_intersection_indeterminate"
    PROXIMITY_INDETERMINATE = "proximity_indeterminate"


_L, _S = IntegrityLevel, IntegritySeverity
_C = IntegrityCode
CATALOG = MappingProxyType(
    {
        _C.EMPTY_MESH: (_L.STRUCTURAL, _S.INFO),
        _C.UNREFERENCED_VERTEX: (_L.STRUCTURAL, _S.INFO),
        _C.OPEN_BOUNDARY: (_L.TOPOLOGICAL, _S.INFO),
        _C.MULTIPLE_COMPONENTS: (_L.TOPOLOGICAL, _S.INFO),
        _C.NON_MANIFOLD_EDGE: (_L.TOPOLOGICAL, _S.ERROR),
        _C.INCONSISTENT_ORIENTATION: (_L.TOPOLOGICAL, _S.ERROR),
        _C.DUPLICATE_FACE: (_L.TOPOLOGICAL, _S.ERROR),
        _C.REVERSED_DUPLICATE_FACE: (_L.TOPOLOGICAL, _S.ERROR),
        _C.NON_MANIFOLD_VERTEX: (_L.TOPOLOGICAL, _S.WARNING),
        _C.DEGENERATE_TRIANGLE: (_L.GEOMETRIC, _S.WARNING),
        _C.THIN_TRIANGLE: (_L.GEOMETRIC, _S.WARNING),
        _C.COINCIDENT_VERTICES: (_L.GEOMETRIC, _S.WARNING),
        _C.NEAR_COINCIDENT_VERTICES: (_L.GEOMETRIC, _S.WARNING),
        _C.SELF_INTERSECTION_CROSSING: (_L.GEOMETRIC, _S.ERROR),
        _C.SELF_INTERSECTION_OVERLAP: (_L.GEOMETRIC, _S.ERROR),
        _C.SELF_INTERSECTION_TOUCHING: (_L.GEOMETRIC, _S.WARNING),
        _C.NEGATIVE_VOLUME: (_L.GEOMETRIC, _S.WARNING),
        _C.ZERO_VOLUME: (_L.GEOMETRIC, _S.WARNING),
        _C.SELF_INTERSECTION_INDETERMINATE: (_L.GEOMETRIC, _S.WARNING),
        _C.PROXIMITY_INDETERMINATE: (_L.GEOMETRIC, _S.WARNING),
    }
)
"""The level and severity of every code. This table is the single source of both."""

_ORDER = {code: position for position, code in enumerate(IntegrityCode)}


class TolerancePolicy(ContractModel):
    """Explicit tolerances for the optional, tolerance-based checks. ``None`` switches a check off.

    The default switches both off, so a default analysis is exact and has no tolerance.
    """

    thin_triangle_ratio: float | None = Field(
        default=None,
        strict=True,
        ge=_MIN_RATIO,
        le=0.5,
        description="Report a triangle as thin when 2 * area / longest_edge**2 is below this. None: do not check.",
    )
    coincident_vertex_ratio: float | None = Field(
        default=None,
        strict=True,
        ge=_MIN_RATIO,
        le=0.1,
        description=(
            "Report vertices closer than this fraction of the largest bounding-box side as near coincident. "
            "None: do not check."
        ),
    )


class IntegrityIssue(ContractModel):
    """One kind of finding, with how many items it affects. The level and severity follow from the code."""

    code: IntegrityCode = Field(description="Which finding this is.")
    level: IntegrityLevel = Field(description="Which kind of validity it concerns.")
    severity: IntegritySeverity = Field(description="How serious it is in general.")
    count: int = Field(strict=True, ge=1, description="How many items are affected. The unit depends on the code.")
    examples: tuple[int, ...] = Field(
        default=(), description="Up to ten face or vertex indices, in increasing order, where the code is about indexed items."
    )
    example_pairs: tuple[tuple[int, int], ...] = Field(
        default=(), description="Up to ten pairs of face indices, for the self-intersection codes."
    )
    reason: IndeterminateReason | None = Field(
        default=None, description="Why an analysis did not finish. Set only on the '*_indeterminate' codes."
    )

    @model_validator(mode="after")
    def _follow_the_catalog(self) -> Self:
        level, severity = CATALOG[self.code]
        if (self.level, self.severity) != (level, severity):
            raise ValueError(f"{self.code.value} has level {level.value} and severity {severity.value}")
        return self


class IntegrityReport(ContractModel):
    """What ``analyze_integrity`` found. It has no overall verdict: read the issues by level and severity."""

    topology: MeshTopology = Field(description="How the faces connect (``analyze_topology``).")
    issues: tuple[IntegrityIssue, ...] = Field(
        default=(), description="The findings, in a fixed order (see ``IntegrityCode``). Empty means nothing was found."
    )
    signed_volume: float | None = Field(
        default=None,
        description=(
            "The signed volume, computed only for a closed, edge-manifold, consistently oriented mesh. "
            "None otherwise, or when it is too large to be a float."
        ),
    )
    self_intersection: SelfIntersectionAnalysis | None = Field(
        default=None, description="The self-intersection analysis, or None if it was not requested."
    )
    tolerance: TolerancePolicy = Field(description="The tolerance policy the analysis used.")

    def has(self, code: IntegrityCode) -> bool:
        """Whether an issue with this code was found."""
        return any(issue.code == code for issue in self.issues)

    def get(self, code: IntegrityCode) -> IntegrityIssue | None:
        """Return the issue with this code, or None."""
        return next((issue for issue in self.issues if issue.code == code), None)

    def at_level(self, level: IntegrityLevel) -> tuple[IntegrityIssue, ...]:
        """The issues of one level."""
        return tuple(issue for issue in self.issues if issue.level == level)

    def with_severity(self, severity: IntegritySeverity) -> tuple[IntegrityIssue, ...]:
        """The issues of exactly this severity."""
        return tuple(issue for issue in self.issues if issue.severity == severity)

    @property
    def highest_severity(self) -> IntegritySeverity | None:
        """The most serious severity found, or None when there are no issues."""
        if not self.issues:
            return None
        return max((issue.severity for issue in self.issues), key=_SEVERITY_ORDER.__getitem__)


def _issue(code: IntegrityCode, count: int, examples: list[int] | tuple[int, ...] = (), **extra: object) -> IntegrityIssue:
    level, severity = CATALOG[code]
    return IntegrityIssue(
        code=code, level=level, severity=severity, count=count, examples=tuple(examples[:_MAX_EXAMPLES]), **extra  # type: ignore[arg-type]
    )


# -- individual analyses -----------------------------------------------------------


def non_manifold_vertices(mesh: Mesh3D) -> list[int]:
    """Indices of vertices whose faces form more than one fan, in increasing order.

    A vertex is manifold when the faces around it form one fan: any two of them are connected
    through faces that share an edge at the vertex. Two cones that touch at their tips share
    such a vertex, and every edge of both is still used by exactly two faces, which is why
    ``analyze_topology`` cannot see it. Linear in the number of faces.
    """
    around: dict[int, list[tuple[int, int, int]]] = {}
    for position, face in enumerate(mesh.faces):
        a, b, c = face.indices
        around.setdefault(a, []).append((position, b, c))
        around.setdefault(b, []).append((position, c, a))
        around.setdefault(c, []).append((position, a, b))
    pinched: list[int] = []
    for vertex in sorted(around):
        faces = around[vertex]
        parent = {entry[0]: entry[0] for entry in faces}

        def find(item: int, parent: dict[int, int] = parent) -> int:  # bind this vertex's forest
            while parent[item] != item:
                parent[item] = parent[parent[item]]
                item = parent[item]
            return item

        first_at_neighbour: dict[int, int] = {}
        for position, p, q in faces:
            for neighbour in (p, q):
                if neighbour in first_at_neighbour:
                    parent[find(position)] = find(first_at_neighbour[neighbour])
                else:
                    first_at_neighbour[neighbour] = position
        if len({find(position) for position in parent}) > 1:
            pinched.append(vertex)
    return pinched


def thinness(a: tuple[float, float, float], b: tuple[float, float, float], c: tuple[float, float, float]) -> float:
    """``2 * area / longest_edge**2`` of a triangle: the height over the longest edge. Scale invariant.

    The edges are divided by their largest component before they are combined, so very small
    and very large triangles neither underflow nor overflow. A triangle whose points coincide
    gives 0.0.
    """
    u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    v = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    w = (c[0] - b[0], c[1] - b[1], c[2] - b[2])
    m = max(abs(x) for x in (*u, *v, *w))
    if m == 0 or not math.isfinite(m):
        return 0.0
    u, v, w = (tuple(x / m for x in e) for e in (u, v, w))  # type: ignore[assignment]
    cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    longest = max(math.hypot(*u), math.hypot(*v), math.hypot(*w))
    return math.hypot(*cross) / (longest * longest)


def _thin_faces(mesh: Mesh3D, ratio: float) -> list[int]:
    found = []
    for position, face in enumerate(mesh.faces):
        a, b, c = (mesh.vertices[i] for i in face.indices)
        if _is_degenerate(a, b, c):
            continue  # exactly zero area: reported as degenerate_triangle
        if thinness(a.to_tuple(), b.to_tuple(), c.to_tuple()) < ratio:
            found.append(position)
    return found


def _coincident_vertices(mesh: Mesh3D) -> list[int]:
    """Vertices that sit exactly where a lower-numbered vertex sits."""
    first: dict[tuple[float, float, float], int] = {}
    later = []
    for index, vertex in enumerate(mesh.vertices):
        key = (vertex.x, vertex.y, vertex.z)  # 0.0 and -0.0 are equal and hash alike
        if key in first:
            later.append(index)
        else:
            first[key] = index
    return later


def _near_coincident_vertices(mesh: Mesh3D, ratio: float, limits: IntegrityLimits) -> tuple[list[int], IndeterminateReason | None]:
    """Vertices with a lower-numbered vertex at a distance in ``(0, ratio * extent]``."""
    if mesh.vertex_count < 2:
        return [], None
    points = [v.to_tuple() for v in mesh.vertices]
    low = tuple(min(p[k] for p in points) for k in range(3))
    extent = max(max(p[k] for p in points) - low[k] for k in range(3))
    reach = ratio * extent
    if not (math.isfinite(reach) and reach > 0):
        return [], (None if extent == 0 else IndeterminateReason.NUMERIC_RANGE)
    grid: dict[tuple[int, int, int], list[int]] = {}
    found: list[int] = []
    checks = 0
    for index, point in enumerate(points):
        try:
            cell = tuple(math.floor((point[k] - low[k]) / reach) for k in range(3))
        except (OverflowError, ValueError):
            return found, IndeterminateReason.NUMERIC_RANGE
        near = False
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for other in grid.get((cell[0] + dx, cell[1] + dy, cell[2] + dz), ()):
                        checks += 1
                        if checks > limits.max_vertex_checks:
                            return found, IndeterminateReason.WORK_BUDGET
                        if 0 < math.dist(point, points[other]) <= reach:
                            near = True
        if near:
            found.append(index)
        grid.setdefault(cell, []).append(index)  # type: ignore[arg-type]
    return found, None


# -- the report --------------------------------------------------------------------


def analyze_integrity(
    mesh: Mesh3D,
    *,
    tolerance: TolerancePolicy | None = None,
    limits: IntegrityLimits | None = None,
    check_self_intersection: bool = True,
) -> IntegrityReport:
    """Report structural, topological and geometric findings about ``mesh``. See the module documentation.

    Args:
        mesh: The mesh. It is not changed.
        tolerance: Optional tolerance checks. The default has none and is exact.
        limits: Limits for the analyses that are not linear. The default is ``IntegrityLimits()``.
        check_self_intersection: Whether to run the self-intersection analysis (the costly part).

    Raises:
        TypeError: If an argument has the wrong type.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    if tolerance is not None and not isinstance(tolerance, TolerancePolicy):
        raise TypeError(f"tolerance must be a TolerancePolicy, not {type(tolerance).__name__}")
    if limits is not None and not isinstance(limits, IntegrityLimits):
        raise TypeError(f"limits must be an IntegrityLimits, not {type(limits).__name__}")
    if not isinstance(check_self_intersection, bool):
        raise TypeError("check_self_intersection must be a bool")
    policy = tolerance or TolerancePolicy()
    limits = limits or DEFAULT_LIMITS

    found: dict[IntegrityCode, IntegrityIssue] = {}

    def add(issue: IntegrityIssue) -> None:
        found[issue.code] = issue

    quality = validate_mesh(mesh)
    for mesh_issue in quality.issues:
        add(_issue(IntegrityCode(mesh_issue.code.value), mesh_issue.count, mesh_issue.examples))

    topology = analyze_topology(mesh)
    if topology.boundary_edge_count:
        add(_issue(IntegrityCode.OPEN_BOUNDARY, topology.boundary_edge_count))
    if topology.component_count > 1:
        add(_issue(IntegrityCode.MULTIPLE_COMPONENTS, topology.component_count))
    if topology.non_manifold_edge_count:
        add(_issue(IntegrityCode.NON_MANIFOLD_EDGE, topology.non_manifold_edge_count))
    if topology.inconsistent_edge_count:
        add(_issue(IntegrityCode.INCONSISTENT_ORIENTATION, topology.inconsistent_edge_count))
    pinched = non_manifold_vertices(mesh)
    if pinched:
        add(_issue(IntegrityCode.NON_MANIFOLD_VERTEX, len(pinched), pinched))

    coincident = _coincident_vertices(mesh)
    if coincident:
        add(_issue(IntegrityCode.COINCIDENT_VERTICES, len(coincident), coincident))
    if policy.thin_triangle_ratio is not None:
        thin = _thin_faces(mesh, policy.thin_triangle_ratio)
        if thin:
            add(_issue(IntegrityCode.THIN_TRIANGLE, len(thin), thin))
    if policy.coincident_vertex_ratio is not None:
        near, reason = _near_coincident_vertices(mesh, policy.coincident_vertex_ratio, limits)
        if near:
            add(_issue(IntegrityCode.NEAR_COINCIDENT_VERTICES, len(near), near))
        if reason is not None:
            add(_issue(IntegrityCode.PROXIMITY_INDETERMINATE, 1, reason=reason))

    volume: float | None = None
    if topology.is_watertight and topology.is_consistently_oriented:
        sign = mesh_volume_sign(mesh)
        volume = mesh_signed_volume(mesh)
        if sign < 0:
            add(_issue(IntegrityCode.NEGATIVE_VOLUME, 1))
        elif sign == 0:
            add(_issue(IntegrityCode.ZERO_VOLUME, 1))

    analysis: SelfIntersectionAnalysis | None = None
    if check_self_intersection:
        analysis = analyze_self_intersections(mesh, limits=limits)
        for code, count, pairs in (
            (IntegrityCode.SELF_INTERSECTION_CROSSING, analysis.crossing_count, analysis.crossing_examples),
            (IntegrityCode.SELF_INTERSECTION_OVERLAP, analysis.overlapping_count, analysis.overlapping_examples),
            (IntegrityCode.SELF_INTERSECTION_TOUCHING, analysis.touching_count, analysis.touching_examples),
        ):
            if count:
                add(_issue(code, count, example_pairs=pairs))
        if analysis.status == AnalysisStatus.INDETERMINATE:
            add(_issue(IntegrityCode.SELF_INTERSECTION_INDETERMINATE, 1, reason=analysis.reason))

    ordered = tuple(sorted(found.values(), key=lambda issue: _ORDER[issue.code]))
    return IntegrityReport(
        topology=topology, issues=ordered, signed_volume=volume, self_intersection=analysis, tolerance=policy
    )


# -- operation readiness -----------------------------------------------------------


class ReadinessProfile(StrEnum):
    """The operation a mesh is checked for. The values are stable identifiers."""

    MESH_TRANSFORM = "mesh_transform"
    MESH_BOOLEAN_OPERAND = "mesh_boolean_operand"
    MESH_BOOLEAN_RESULT = "mesh_boolean_result"
    MESH_SIMPLIFICATION_INPUT = "mesh_simplification_input"


class ReadinessRequirement(StrEnum):
    """One requirement of a profile. The values are stable identifiers."""

    NO_DEGENERATE_TRIANGLES = "no_degenerate_triangles"
    NO_DUPLICATE_FACES = "no_duplicate_faces"
    CLOSED_SURFACE = "closed_surface"
    EDGE_MANIFOLD = "edge_manifold"
    CONSISTENT_ORIENTATION = "consistent_orientation"
    POSITIVE_VOLUME = "positive_volume"
    NO_SELF_CROSSING = "no_self_crossing"


class RequirementStatus(StrEnum):
    """How one requirement fared."""

    SATISFIED = "satisfied"
    VIOLATED = "violated"
    UNVERIFIED = "unverified"
    NOT_EVALUATED = "not_evaluated"


class ReadinessStatus(StrEnum):
    """Whether a mesh is ready for an operation."""

    READY = "ready"
    NOT_READY = "not_ready"
    INDETERMINATE = "indeterminate"


_R = ReadinessRequirement
PROFILE_REQUIREMENTS = MappingProxyType(
    {
        ReadinessProfile.MESH_TRANSFORM: (),
        ReadinessProfile.MESH_BOOLEAN_OPERAND: (
            _R.NO_DEGENERATE_TRIANGLES,
            _R.NO_DUPLICATE_FACES,
            _R.CLOSED_SURFACE,
            _R.EDGE_MANIFOLD,
            _R.CONSISTENT_ORIENTATION,
            _R.POSITIVE_VOLUME,
            _R.NO_SELF_CROSSING,
        ),
        ReadinessProfile.MESH_BOOLEAN_RESULT: (
            _R.NO_DUPLICATE_FACES,
            _R.CLOSED_SURFACE,
            _R.EDGE_MANIFOLD,
            _R.CONSISTENT_ORIENTATION,
            _R.POSITIVE_VOLUME,
            _R.NO_SELF_CROSSING,
        ),
        ReadinessProfile.MESH_SIMPLIFICATION_INPUT: (
            _R.NO_DEGENERATE_TRIANGLES,
            _R.NO_DUPLICATE_FACES,
            _R.EDGE_MANIFOLD,
            _R.CONSISTENT_ORIENTATION,
        ),
    }
)
"""The requirements of each profile, in the order they are reported."""


class RequirementResult(ContractModel):
    """The outcome of one requirement."""

    requirement: ReadinessRequirement = Field(description="Which requirement.")
    status: RequirementStatus = Field(description="How it fared.")
    count: int = Field(default=0, strict=True, ge=0, description="How many items violate it (edges, faces or pairs). 0 if none or unknown.")
    reason: IndeterminateReason | None = Field(
        default=None, description="Why it is unverified. Set only when the status is 'unverified'."
    )


class OperationReadinessReport(ContractModel):
    """Whether a mesh meets the requirements of one operation."""

    profile: ReadinessProfile = Field(description="The operation checked.")
    status: ReadinessStatus = Field(description="'not_ready' if any requirement is violated, else 'indeterminate' if any is unverified, else 'ready'.")
    requirements: tuple[RequirementResult, ...] = Field(default=(), description="One result per requirement of the profile.")

    def get(self, requirement: ReadinessRequirement) -> RequirementResult | None:
        """Return the result for one requirement, or None if the profile does not have it."""
        return next((r for r in self.requirements if r.requirement == requirement), None)

    @property
    def violated(self) -> tuple[RequirementResult, ...]:
        """The requirements that are violated."""
        return tuple(r for r in self.requirements if r.status == RequirementStatus.VIOLATED)

    @property
    def unverified(self) -> tuple[RequirementResult, ...]:
        """The requirements whose analysis did not finish."""
        return tuple(r for r in self.requirements if r.status == RequirementStatus.UNVERIFIED)


def check_operation_readiness(
    mesh: Mesh3D,
    profile: ReadinessProfile,
    *,
    check_self_intersection: bool = True,
    limits: IntegrityLimits | None = None,
) -> OperationReadinessReport:
    """Check whether ``mesh`` meets the requirements of ``profile``. See the module documentation.

    Args:
        mesh: The mesh. It is not changed.
        profile: The operation to check for.
        check_self_intersection: Whether to evaluate ``no_self_crossing`` (the costly requirement). If false, it
            is reported as ``not_evaluated`` and does not affect the status.
        limits: Limits for the self-intersection analysis.

    Raises:
        TypeError: If an argument has the wrong type.
        ValueError: If ``profile`` is not a ``ReadinessProfile``.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    profile = ReadinessProfile(profile)
    if limits is not None and not isinstance(limits, IntegrityLimits):
        raise TypeError(f"limits must be an IntegrityLimits, not {type(limits).__name__}")
    if not isinstance(check_self_intersection, bool):
        raise TypeError("check_self_intersection must be a bool")
    wanted = PROFILE_REQUIREMENTS[profile]
    if mesh.is_empty or not wanted:  # an empty mesh has nothing to violate
        return OperationReadinessReport(
            profile=profile,
            status=ReadinessStatus.READY,
            requirements=tuple(RequirementResult(requirement=r, status=RequirementStatus.SATISFIED) for r in wanted),
        )

    results: list[RequirementResult] = []
    quality = validate_mesh(mesh)
    topology = analyze_topology(mesh)
    closed_and_wound = topology.is_closed and topology.is_edge_manifold and topology.is_consistently_oriented

    def verdict(requirement: ReadinessRequirement, count: int) -> RequirementResult:
        status = RequirementStatus.VIOLATED if count else RequirementStatus.SATISFIED
        return RequirementResult(requirement=requirement, status=status, count=count)

    for requirement in wanted:
        if requirement == _R.NO_DEGENERATE_TRIANGLES:
            issue = quality.get(MeshIssueCode.DEGENERATE_TRIANGLE)
            results.append(verdict(requirement, issue.count if issue else 0))
        elif requirement == _R.NO_DUPLICATE_FACES:
            count = sum(i.count for i in quality.issues if i.code in (MeshIssueCode.DUPLICATE_FACE, MeshIssueCode.REVERSED_DUPLICATE_FACE))
            results.append(verdict(requirement, count))
        elif requirement == _R.CLOSED_SURFACE:
            results.append(verdict(requirement, topology.boundary_edge_count if topology.is_closed else max(topology.boundary_edge_count, 1)))
        elif requirement == _R.EDGE_MANIFOLD:
            results.append(verdict(requirement, topology.non_manifold_edge_count))
        elif requirement == _R.CONSISTENT_ORIENTATION:
            results.append(verdict(requirement, topology.inconsistent_edge_count))
        elif requirement == _R.POSITIVE_VOLUME:
            positive = closed_and_wound and mesh_volume_sign(mesh) > 0
            results.append(RequirementResult(requirement=requirement, status=RequirementStatus.SATISFIED if positive else RequirementStatus.VIOLATED))
        else:  # NO_SELF_CROSSING
            if not check_self_intersection:
                results.append(RequirementResult(requirement=requirement, status=RequirementStatus.NOT_EVALUATED))
                continue
            analysis = analyze_self_intersections(mesh, limits=limits)
            bad = analysis.crossing_count + analysis.overlapping_count
            if bad:
                results.append(RequirementResult(requirement=requirement, status=RequirementStatus.VIOLATED, count=bad))
            elif not analysis.is_complete:
                results.append(RequirementResult(requirement=requirement, status=RequirementStatus.UNVERIFIED, reason=analysis.reason))
            else:
                results.append(RequirementResult(requirement=requirement, status=RequirementStatus.SATISFIED))

    if any(r.status == RequirementStatus.VIOLATED for r in results):
        status = ReadinessStatus.NOT_READY
    elif any(r.status == RequirementStatus.UNVERIFIED for r in results):
        status = ReadinessStatus.INDETERMINATE
    else:
        status = ReadinessStatus.READY
    return OperationReadinessReport(profile=profile, status=status, requirements=tuple(results))
