"""Quality assessment of a simplification: what changed, measured by the SDK and not by the kernel.

``assess_simplification(request, simplified)`` compares a simplified mesh with the input of its
request. Every number comes from the SDK's own code (``validate_mesh``, ``analyze_topology``,
``non_manifold_vertices``, ``mesh_signed_volume``, ``analyze_self_intersections`` and
``measure_surface_deviation``), so a kernel's output is never trusted on its own word. It reports
measurements, then checks constraints.

Measurements (``SimplificationQualityReport``)
---------------------------------------------
Per mesh (``MeshMeasurements``): vertex counts (all and referenced), face count, topology, Euler
characteristic, boundary loops, zero-area and duplicate faces, vertices where several fans meet,
bounds, surface area and, for a closed, consistently oriented mesh, the signed volume. Between the
meshes: face and vertex reduction ratios, the largest change of a bounding-box coordinate, the
relative volume change, the sampled surface deviation and, when asked, the output's
self-intersection analysis.

Constraints
-----------
Each applicable constraint is reported as ``satisfied``, ``violated`` or ``unverified`` (its
measurement did not finish), using the statuses of ``RequirementStatus``:

``output_structure`` (always)
    The output has no more faces than the input, is not empty when the input has faces, has no
    duplicate face, no more zero-area triangles than the input, stays edge-manifold and
    consistently oriented when the input was, and a closed input of positive volume does not become
    a closed output of zero or negative volume.
``topology_preserved`` (``request.preserve_topology``)
    Same connected components, Euler characteristic, boundary loops and closedness, and no new
    vertex where several fans meet.
``boundary_preserved`` (``request.preserve_boundary``)
    The output's boundary edges, compared by their exact end-point coordinates, are exactly the
    input's.
``features_preserved`` (``request.feature_angle_degrees``)
    Every input feature edge (two faces whose normals differ by more than the angle) is an output
    edge with the same exact end-point coordinates.
``max_error`` (``request.max_error``)
    ``hausdorff_estimate`` is at most ``max_error``.
``target_face_count`` (``policy.require_target_reached``)
    The output has at most the resolved target number of faces.
``max_surface_deviation`` and ``max_relative_surface_deviation`` (policy)
    The Hausdorff estimate, absolute or divided by the input's bounding-box diagonal.
``max_relative_volume_change`` (policy)
    ``|V_out - V_in| / |V_in|`` for a closed, consistently oriented input of non-zero volume.
``no_self_crossing`` (``policy.require_no_self_crossing``)
    The output's exact self-intersection analysis finds no crossing or overlapping pair.

The surface-deviation constraints are checked against a sampled lower bound of the Hausdorff
distance (see ``deviation``): a violation is certain, a pass is strong evidence and not a proof.
"""

import hashlib
import math
from collections import Counter
from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from shapein3d.contracts import BoundingBox3D, ContentDigest, ContractModel
from shapein3d.geometry.integrity import RequirementStatus, non_manifold_vertices
from shapein3d.geometry.intersections import IntegrityLimits, SelfIntersectionAnalysis, analyze_self_intersections
from shapein3d.geometry.measure import mesh_signed_volume, mesh_volume_sign
from shapein3d.geometry.mesh import Mesh3D
from shapein3d.geometry.operations import MeshSimplificationRequest
from shapein3d.geometry.simplification.deviation import (
    DEFAULT_MAX_POINT_TRIANGLE_TESTS,
    DEFAULT_SURFACE_SAMPLES,
    SurfaceDeviation,
    measure_surface_deviation,
)
from shapein3d.geometry.topology import MeshTopology, analyze_topology
from shapein3d.geometry.validation import MeshIssueCode, validate_mesh


class SimplificationQualityPolicy(ContractModel):
    """What to measure and which thresholds a simplification must meet. The default only measures.

    A threshold needs the measurement it is checked against, so a threshold whose measurement is
    switched off is a contradiction and is rejected.
    """

    measure_surface_deviation: bool = Field(
        default=True, strict=True, description="Measure the sampled two-sided surface deviation (see measure_surface_deviation)."
    )
    surface_samples: int = Field(
        default=DEFAULT_SURFACE_SAMPLES, strict=True, ge=16, le=1_000_000, description="Area samples per direction."
    )
    sample_seed: int = Field(default=0, strict=True, ge=0, le=2**63 - 1, description="Seed of the deterministic sampling.")
    max_point_triangle_tests: int = Field(
        default=DEFAULT_MAX_POINT_TRIANGLE_TESTS, strict=True, ge=1, description="Work bound of the deviation measurement."
    )
    check_self_intersection: bool = Field(
        default=False, strict=True, description="Run the exact self-intersection analysis on the output (costly)."
    )
    integrity_limits: IntegrityLimits | None = Field(
        default=None, description="Limits of the self-intersection analysis. None: IntegrityLimits()."
    )
    require_no_self_crossing: bool = Field(
        default=False, strict=True, description="Fail unless the output is verified free of crossing and overlapping triangles."
    )
    require_target_reached: bool = Field(
        default=False, strict=True, description="Fail unless the output has at most the resolved target face count."
    )
    max_surface_deviation: float | None = Field(
        default=None, strict=True, gt=0, description="Largest allowed Hausdorff estimate, in the mesh's unit."
    )
    max_relative_surface_deviation: float | None = Field(
        default=None, strict=True, gt=0, le=1, description="Largest allowed Hausdorff estimate over the input's bounding-box diagonal."
    )
    max_relative_volume_change: float | None = Field(
        default=None, strict=True, ge=0, description="Largest allowed |V_out - V_in| / |V_in|. Needs a closed input."
    )

    @model_validator(mode="after")
    def _thresholds_need_their_measurements(self) -> Self:
        if not self.measure_surface_deviation and (
            self.max_surface_deviation is not None or self.max_relative_surface_deviation is not None
        ):
            raise ValueError("a surface deviation threshold needs measure_surface_deviation=True")
        if self.require_no_self_crossing and not self.check_self_intersection:
            raise ValueError("require_no_self_crossing needs check_self_intersection=True")
        return self


class SimplificationConstraint(StrEnum):
    """A condition a simplification result is checked against. The values are stable identifiers."""

    OUTPUT_STRUCTURE = "output_structure"
    TOPOLOGY_PRESERVED = "topology_preserved"
    BOUNDARY_PRESERVED = "boundary_preserved"
    FEATURES_PRESERVED = "features_preserved"
    MAX_ERROR = "max_error"
    TARGET_FACE_COUNT = "target_face_count"
    MAX_SURFACE_DEVIATION = "max_surface_deviation"
    MAX_RELATIVE_SURFACE_DEVIATION = "max_relative_surface_deviation"
    MAX_RELATIVE_VOLUME_CHANGE = "max_relative_volume_change"
    NO_SELF_CROSSING = "no_self_crossing"


class SimplificationConstraintResult(ContractModel):
    """How one constraint fared, with the measured value and the limit where they are numbers."""

    constraint: SimplificationConstraint = Field(description="Which constraint.")
    status: RequirementStatus = Field(description="'satisfied', 'violated' or 'unverified'.")
    measured: float | None = Field(default=None, description="The measured value, for a numeric constraint.")
    limit: float | None = Field(default=None, description="The limit it was compared with, for a numeric constraint.")


class MeshMeasurements(ContractModel):
    """Facts about one mesh, all computed by the SDK."""

    vertex_count: int = Field(strict=True, ge=0, description="All vertices, including unreferenced ones.")
    referenced_vertex_count: int = Field(strict=True, ge=0, description="Vertices used by at least one face.")
    face_count: int = Field(strict=True, ge=0, description="Faces.")
    topology: MeshTopology = Field(description="How the faces connect.")
    euler_characteristic: int = Field(strict=True, description="Referenced vertices minus edges plus faces.")
    boundary_loop_count: int = Field(strict=True, ge=0, description="Connected chains of boundary edges.")
    degenerate_face_count: int = Field(strict=True, ge=0, description="Faces of exactly zero area.")
    duplicate_face_count: int = Field(strict=True, ge=0, description="Repeated or reversed duplicate faces.")
    non_manifold_vertex_count: int = Field(strict=True, ge=0, description="Vertices where several fans of faces meet.")
    bounds: BoundingBox3D | None = Field(default=None, description="Bounds of the referenced vertices. None without faces.")
    surface_area: float = Field(ge=0, description="Total triangle area, in squared units.")
    signed_volume: float | None = Field(
        default=None, description="Signed volume for a closed, edge-manifold, consistently oriented mesh. None otherwise."
    )


class SimplificationQualityReport(ContractModel):
    """Measurements of a simplification and the constraints it was checked against."""

    input: MeshMeasurements = Field(description="The mesh that was simplified.")
    output: MeshMeasurements = Field(description="The simplified mesh.")
    target_face_count: int | None = Field(default=None, description="The resolved face-count goal. None for an error bound.")
    target_reached: bool | None = Field(default=None, description="Whether the output has at most target_face_count faces.")
    face_reduction_ratio: float = Field(ge=0, le=1, description="1 - output faces / input faces. 0 for an input without faces.")
    vertex_reduction_ratio: float = Field(description="1 - output referenced vertices / input referenced vertices.")
    max_bounds_change: float | None = Field(default=None, ge=0, description="Largest change of a bounding-box coordinate, in the unit.")
    relative_bounds_change: float | None = Field(default=None, ge=0, description="max_bounds_change over the input's bounding-box diagonal.")
    relative_volume_change: float | None = Field(default=None, ge=0, description="|V_out - V_in| / |V_in| when both volumes are defined.")
    surface_deviation: SurfaceDeviation | None = Field(default=None, description="The sampled surface deviation, if measured.")
    self_intersection: SelfIntersectionAnalysis | None = Field(default=None, description="The output's self-intersection analysis, if run.")
    constraints: tuple[SimplificationConstraintResult, ...] = Field(default=(), description="The applicable constraints, in a fixed order.")

    def get(self, constraint: SimplificationConstraint) -> SimplificationConstraintResult | None:
        """The result of one constraint, or None if it did not apply."""
        return next((c for c in self.constraints if c.constraint == constraint), None)

    @property
    def violated(self) -> tuple[SimplificationConstraintResult, ...]:
        """The constraints that failed."""
        return tuple(c for c in self.constraints if c.status == RequirementStatus.VIOLATED)

    @property
    def unverified(self) -> tuple[SimplificationConstraintResult, ...]:
        """The constraints whose measurement did not finish."""
        return tuple(c for c in self.constraints if c.status == RequirementStatus.UNVERIFIED)

    @property
    def passed(self) -> bool:
        """Whether every applicable constraint is satisfied."""
        return all(c.status == RequirementStatus.SATISFIED for c in self.constraints)


def mesh_digest(mesh: Mesh3D) -> ContentDigest:
    """SHA-256 of the mesh's JSON serialization: an identity of the stored values, not of the shape.

    Equal meshes (same vertices, faces, order, unit and convention) have equal digests; a mesh with
    the same shape but other vertex order has another digest.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    return ContentDigest(algorithm="sha256", value=hashlib.sha256(mesh.model_dump_json().encode("utf-8")).hexdigest())


# -- measurements ----------------------------------------------------------------------------


def _boundary_edges(mesh: Mesh3D) -> list[tuple[int, int]]:
    counts: Counter[tuple[int, int]] = Counter()
    for face in mesh.faces:
        a, b, c = face.indices
        for s, t in ((a, b), (b, c), (c, a)):
            counts[(s, t) if s < t else (t, s)] += 1
    return sorted(edge for edge, n in counts.items() if n == 1)


def _boundary_loops(edges: list[tuple[int, int]]) -> int:
    parent: dict[int, int] = {}

    def find(item: int) -> int:
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    for s, t in edges:
        parent.setdefault(s, s)
        parent.setdefault(t, t)
        parent[find(s)] = find(t)
    return len({find(v) for v in parent})


def _referenced(mesh: Mesh3D) -> list[int]:
    return sorted({i for face in mesh.faces for i in face.indices})


def _area(mesh: Mesh3D) -> float:
    total = []
    for face in mesh.faces:
        a, b, c = (mesh.vertices[i] for i in face.indices)
        u = (b.x - a.x, b.y - a.y, b.z - a.z)
        v = (c.x - a.x, c.y - a.y, c.z - a.z)
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        total.append(math.hypot(*n) / 2.0)
    value = math.fsum(total)
    return value if math.isfinite(value) else 0.0


def measure_mesh(mesh: Mesh3D) -> MeshMeasurements:
    """The facts ``assess_simplification`` reports about one mesh. Linear in its size."""
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    topology = analyze_topology(mesh)
    quality = validate_mesh(mesh)
    referenced = _referenced(mesh)
    degenerate = quality.get(MeshIssueCode.DEGENERATE_TRIANGLE)
    duplicates = sum(
        issue.count for issue in quality.issues if issue.code in (MeshIssueCode.DUPLICATE_FACE, MeshIssueCode.REVERSED_DUPLICATE_FACE)
    )
    bounds = None
    if referenced:
        sub = Mesh3D(
            vertices=tuple(mesh.vertices[i] for i in referenced), unit=mesh.unit, coordinate_convention=mesh.coordinate_convention
        )
        bounds = sub.bounds
    volume = None
    if topology.is_watertight and topology.is_consistently_oriented:
        volume = mesh_signed_volume(mesh)
    return MeshMeasurements(
        vertex_count=mesh.vertex_count,
        referenced_vertex_count=len(referenced),
        face_count=mesh.face_count,
        topology=topology,
        euler_characteristic=len(referenced) - topology.edge_count + topology.face_count,
        boundary_loop_count=_boundary_loops(_boundary_edges(mesh)),
        degenerate_face_count=degenerate.count if degenerate else 0,
        duplicate_face_count=duplicates,
        non_manifold_vertex_count=len(non_manifold_vertices(mesh)),
        bounds=bounds,
        surface_area=_area(mesh),
        signed_volume=volume,
    )


def _coordinate_edge(mesh: Mesh3D, s: int, t: int) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    a, b = mesh.vertices[s].to_tuple(), mesh.vertices[t].to_tuple()
    return (a, b) if a <= b else (b, a)


def feature_edges(mesh: Mesh3D, angle_degrees: float) -> list[tuple[int, int]]:
    """Interior edges whose two faces' normals differ by more than ``angle_degrees``, as sorted index pairs.

    The definition used by ``feature_angle_degrees``. Edges of zero-area faces and edges with other
    than two faces are not feature edges.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    if isinstance(angle_degrees, bool) or not isinstance(angle_degrees, (int, float)) or not 0 < angle_degrees < 180:
        raise ValueError("angle_degrees must be a number strictly between 0 and 180")
    normals = []
    for face in mesh.faces:
        a, b, c = (mesh.vertices[i] for i in face.indices)
        u = (b.x - a.x, b.y - a.y, b.z - a.z)
        v = (c.x - a.x, c.y - a.y, c.z - a.z)
        normals.append((u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]))
    owners: dict[tuple[int, int], list[int]] = {}
    for position, face in enumerate(mesh.faces):
        i, j, k = face.indices
        for s, t in ((i, j), (j, k), (k, i)):
            owners.setdefault((s, t) if s < t else (t, s), []).append(position)
    found = []
    for edge, faces in sorted(owners.items()):
        if len(faces) != 2:
            continue
        n1, n2 = normals[faces[0]], normals[faces[1]]
        if math.hypot(*n1) == 0 or math.hypot(*n2) == 0:
            continue
        # atan2 of |n1 x n2| and n1 . n2 is accurate at every angle, and exactly 90 for perpendicular normals.
        cross = (n1[1] * n2[2] - n1[2] * n2[1], n1[2] * n2[0] - n1[0] * n2[2], n1[0] * n2[1] - n1[1] * n2[0])
        angle = math.degrees(math.atan2(math.hypot(*cross), n1[0] * n2[0] + n1[1] * n2[1] + n1[2] * n2[2]))
        if angle > angle_degrees:
            found.append(edge)
    return found


# -- assessment ------------------------------------------------------------------------------


def check_policy_compatibility(request: MeshSimplificationRequest, policy: SimplificationQualityPolicy) -> None:
    """Reject a request and policy that contradict each other, before any work is done.

    Raises:
        TypeError: If an argument has the wrong type.
        ValueError: If ``max_error`` is requested without the surface deviation measurement, or a volume
            threshold is given for an input that is not closed and consistently oriented with non-zero volume.
    """
    if not isinstance(request, MeshSimplificationRequest):
        raise TypeError(f"request must be a MeshSimplificationRequest, not {type(request).__name__}")
    if not isinstance(policy, SimplificationQualityPolicy):
        raise TypeError(f"policy must be a SimplificationQualityPolicy, not {type(policy).__name__}")
    if request.max_error is not None and not policy.measure_surface_deviation:
        raise ValueError("a max_error request is checked by measurement, so it needs measure_surface_deviation=True")
    if policy.max_relative_volume_change is not None:
        topology = analyze_topology(request.mesh)
        if not (topology.is_watertight and topology.is_consistently_oriented and mesh_volume_sign(request.mesh) != 0):
            raise ValueError("max_relative_volume_change needs a closed, consistently oriented input with non-zero volume")


def _numeric(constraint: SimplificationConstraint, measured: float | None, limit: float, complete: bool = True) -> SimplificationConstraintResult:
    if measured is None or not complete:
        status = RequirementStatus.UNVERIFIED
    else:
        status = RequirementStatus.SATISFIED if measured <= limit else RequirementStatus.VIOLATED
    return SimplificationConstraintResult(constraint=constraint, status=status, measured=measured, limit=limit)


def _flag(constraint: SimplificationConstraint, ok: bool) -> SimplificationConstraintResult:
    return SimplificationConstraintResult(
        constraint=constraint, status=RequirementStatus.SATISFIED if ok else RequirementStatus.VIOLATED
    )


def assess_simplification(
    request: MeshSimplificationRequest,
    simplified: Mesh3D,
    *,
    policy: SimplificationQualityPolicy | None = None,
) -> SimplificationQualityReport:
    """Measure ``simplified`` against ``request.mesh`` and check the constraints. See the module documentation.

    Nothing is changed. The report is deterministic for the same meshes, request and policy.

    Raises:
        TypeError: If an argument has the wrong type.
        ValueError: If the request and policy contradict each other (``check_policy_compatibility``), or the
            meshes have different units or conventions.
    """
    policy = SimplificationQualityPolicy() if policy is None else policy
    check_policy_compatibility(request, policy)
    if not isinstance(simplified, Mesh3D):
        raise TypeError(f"simplified must be a Mesh3D, not {type(simplified).__name__}")
    original = request.mesh
    if simplified.unit != original.unit or simplified.coordinate_convention != original.coordinate_convention:
        raise ValueError("the simplified mesh must have the input's unit and coordinate convention")

    before, after = measure_mesh(original), measure_mesh(simplified)
    target = request.resolved_target_face_count()
    reached = None if target is None else simplified.face_count <= target
    face_ratio = 0.0 if original.face_count == 0 else max(0.0, 1.0 - simplified.face_count / original.face_count)
    face_ratio = min(face_ratio, 1.0)
    vertex_ratio = 0.0 if before.referenced_vertex_count == 0 else 1.0 - after.referenced_vertex_count / before.referenced_vertex_count

    bounds_change = relative_bounds = None
    if before.bounds is not None and after.bounds is not None:
        pairs = zip(
            before.bounds.min_corner.to_tuple() + before.bounds.max_corner.to_tuple(),
            after.bounds.min_corner.to_tuple() + after.bounds.max_corner.to_tuple(),
            strict=True,
        )
        change = max(abs(p - q) for p, q in pairs)
        if math.isfinite(change):
            bounds_change = change
            diagonal = math.hypot(*(before.bounds.max_corner.to_tuple()[k] - before.bounds.min_corner.to_tuple()[k] for k in range(3)))
            relative_bounds = change / diagonal if diagonal > 0 and math.isfinite(diagonal) else None

    volume_change = None
    if before.signed_volume is not None and after.signed_volume is not None and before.signed_volume != 0:
        value = abs(after.signed_volume - before.signed_volume) / abs(before.signed_volume)
        volume_change = value if math.isfinite(value) else None

    deviation = None
    if policy.measure_surface_deviation and before.surface_area > 0 and after.surface_area > 0:
        deviation = measure_surface_deviation(
            original,
            simplified,
            surface_samples=policy.surface_samples,
            seed=policy.sample_seed,
            max_point_triangle_tests=policy.max_point_triangle_tests,
        )
    intersection = None
    if policy.check_self_intersection:
        intersection = analyze_self_intersections(simplified, limits=policy.integrity_limits)

    constraints: list[SimplificationConstraintResult] = []
    in_t, out_t = before.topology, after.topology
    structure_ok = (
        simplified.face_count <= original.face_count
        and (original.face_count == 0 or simplified.face_count > 0)
        and after.duplicate_face_count == 0
        and after.degenerate_face_count <= before.degenerate_face_count
        and (not in_t.is_edge_manifold or out_t.is_edge_manifold)
        and (not in_t.is_consistently_oriented or out_t.is_consistently_oriented)
    )
    if structure_ok and before.signed_volume is not None and before.signed_volume > 0 and after.signed_volume is not None:
        structure_ok = mesh_volume_sign(simplified) > 0
    constraints.append(_flag(SimplificationConstraint.OUTPUT_STRUCTURE, structure_ok))

    if request.preserve_topology:
        constraints.append(
            _flag(
                SimplificationConstraint.TOPOLOGY_PRESERVED,
                out_t.component_count == in_t.component_count
                and after.euler_characteristic == before.euler_characteristic
                and after.boundary_loop_count == before.boundary_loop_count
                and out_t.is_closed == in_t.is_closed
                and after.non_manifold_vertex_count <= before.non_manifold_vertex_count,
            )
        )
    if request.preserve_boundary:
        expected = Counter(_coordinate_edge(original, s, t) for s, t in _boundary_edges(original))
        actual = Counter(_coordinate_edge(simplified, s, t) for s, t in _boundary_edges(simplified))
        constraints.append(_flag(SimplificationConstraint.BOUNDARY_PRESERVED, expected == actual))
    if request.feature_angle_degrees is not None:
        wanted = {_coordinate_edge(original, s, t) for s, t in feature_edges(original, request.feature_angle_degrees)}
        present = set()
        for face in simplified.faces:
            a, b, c = face.indices
            for s, t in ((a, b), (b, c), (c, a)):
                present.add(_coordinate_edge(simplified, s, t))
        constraints.append(_flag(SimplificationConstraint.FEATURES_PRESERVED, wanted <= present))

    hausdorff = None if deviation is None else deviation.hausdorff_estimate
    complete = deviation is not None and deviation.is_complete
    if request.max_error is not None:
        if original.face_count and not simplified.face_count:
            constraints.append(_flag(SimplificationConstraint.MAX_ERROR, False))
        else:
            constraints.append(_numeric(SimplificationConstraint.MAX_ERROR, hausdorff, request.max_error, complete))
    if policy.require_target_reached and target is not None:
        constraints.append(
            SimplificationConstraintResult(
                constraint=SimplificationConstraint.TARGET_FACE_COUNT,
                status=RequirementStatus.SATISFIED if reached else RequirementStatus.VIOLATED,
                measured=float(simplified.face_count),
                limit=float(target),
            )
        )
    if policy.max_surface_deviation is not None:
        constraints.append(_numeric(SimplificationConstraint.MAX_SURFACE_DEVIATION, hausdorff, policy.max_surface_deviation, complete))
    if policy.max_relative_surface_deviation is not None:
        relative = None if deviation is None else deviation.relative_hausdorff_estimate
        constraints.append(
            _numeric(SimplificationConstraint.MAX_RELATIVE_SURFACE_DEVIATION, relative, policy.max_relative_surface_deviation, complete)
        )
    if policy.max_relative_volume_change is not None:
        if after.signed_volume is None:
            constraints.append(_flag(SimplificationConstraint.MAX_RELATIVE_VOLUME_CHANGE, False))
        else:
            constraints.append(
                _numeric(SimplificationConstraint.MAX_RELATIVE_VOLUME_CHANGE, volume_change, policy.max_relative_volume_change)
            )
    if policy.require_no_self_crossing:
        assert intersection is not None
        if intersection.has_crossings_or_overlaps:
            status = RequirementStatus.VIOLATED
        elif not intersection.is_complete:
            status = RequirementStatus.UNVERIFIED
        else:
            status = RequirementStatus.SATISFIED
        constraints.append(SimplificationConstraintResult(constraint=SimplificationConstraint.NO_SELF_CROSSING, status=status))

    return SimplificationQualityReport(
        input=before,
        output=after,
        target_face_count=target,
        target_reached=reached,
        face_reduction_ratio=face_ratio,
        vertex_reduction_ratio=vertex_ratio,
        max_bounds_change=bounds_change,
        relative_bounds_change=relative_bounds,
        relative_volume_change=volume_change,
        surface_deviation=deviation,
        self_intersection=intersection,
        constraints=tuple(constraints),
    )
