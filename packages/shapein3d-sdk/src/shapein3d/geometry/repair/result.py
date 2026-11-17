"""``run_mesh_repair``: repair through any kernel, then audit, validate and compare with SDK code.

``apply_mesh_repair`` (in ``shapein3d.geometry.kernel``) is the guarded call: capability, failure
mapping, the unit, and applied actions being a subset of the requested ones. ``run_mesh_repair``
builds on it:

1. It calls the kernel once, through ``apply_mesh_repair``.
2. If the result carries ``MeshRepairChanges``, it audits the record against both meshes: every
   output vertex has exactly the coordinates of its stated input vertex; every kept face is its
   input face with welds applied and the stated winding; removed and welded vertices are gone;
   added faces exist only after ``fill_holes``; the counts add up.
3. It checks the postcondition of every requested action on the output, with ``analyze_integrity``
   and ``analyze_topology`` (``REPAIR_POSTCONDITIONS``), and that no defect class got worse:
   non-manifold edges, non-manifold vertices (unless a weld was requested, which refuses them
   itself) and zero-area faces never increase.
4. With ``check_self_intersection`` it runs the exact self-intersection analysis on both meshes and
   fails if crossing or overlapping pairs increased.
5. It measures both meshes (``measure_mesh``), the bounding-box and volume change and the sampled
   surface deviation (``measure_surface_deviation``), and enforces the policy's thresholds.

A failed check raises ``GeometryKernelError``: ``invalid_kernel_result`` with the fixed hint of the
``RepairCheck``, or ``resource_limit_exceeded`` when a required measurement did not finish. A result
that fails is never returned and nothing is repaired further to make it pass. The input mesh is
never changed. ``MeshRepairOutcome`` holds no timestamps, so equal runs give equal outcomes.

Passing these checks does not mean the repaired mesh is the shape that was intended: it means the
requested actions did what they say, nothing else changed, and the measured changes are reported.
"""

import math
from collections import Counter
from enum import StrEnum
from types import MappingProxyType
from typing import Self

from pydantic import Field, model_validator

from shapein3d.contracts import ContentDigest, ContractModel
from shapein3d.geometry.errors import GeometryKernelError, GeometryKernelErrorCode
from shapein3d.geometry.integrity import IntegrityCode, IntegrityReport, IntegritySeverity, TolerancePolicy, analyze_integrity
from shapein3d.geometry.intersections import IntegrityLimits
from shapein3d.geometry.kernel import KernelInfo, MeshRepairKernel, apply_mesh_repair
from shapein3d.geometry.measure import mesh_volume_sign
from shapein3d.geometry.mesh import Mesh3D
from shapein3d.geometry.operations import MeshRepairAction, MeshRepairChanges, MeshRepairRequest
from shapein3d.geometry.repair.kernel import DEFAULT_MAX_HOLE_BOUNDARY_EDGES
from shapein3d.geometry.simplification.deviation import (
    DEFAULT_MAX_POINT_TRIANGLE_TESTS,
    DEFAULT_SURFACE_SAMPLES,
    SurfaceDeviation,
    measure_surface_deviation,
)
from shapein3d.geometry.simplification.quality import MeshMeasurements, _boundary_edges, measure_mesh, mesh_digest
from shapein3d.geometry.validation import _canonical_cycle

_A = MeshRepairAction
_I = IntegrityCode


class MeshRepairVerificationPolicy(ContractModel):
    """What ``run_mesh_repair`` measures besides its fixed checks, and which thresholds it enforces."""

    measure_surface_deviation: bool = Field(default=True, strict=True, description="Measure the sampled two-sided surface deviation.")
    surface_samples: int = Field(default=DEFAULT_SURFACE_SAMPLES, strict=True, ge=16, le=1_000_000, description="Area samples per direction.")
    sample_seed: int = Field(default=0, strict=True, ge=0, le=2**63 - 1, description="Seed of the deterministic sampling.")
    max_point_triangle_tests: int = Field(
        default=DEFAULT_MAX_POINT_TRIANGLE_TESTS, strict=True, ge=1, description="Work bound of the deviation measurement."
    )
    check_self_intersection: bool = Field(
        default=False, strict=True, description="Run the exact self-intersection analysis on input and output and fail if crossings increased."
    )
    integrity_limits: IntegrityLimits | None = Field(default=None, description="Limits of the integrity analyses. None: IntegrityLimits().")
    max_surface_deviation: float | None = Field(
        default=None, strict=True, gt=0, description="Largest allowed Hausdorff estimate between input and output, in the mesh's unit."
    )
    max_relative_volume_change: float | None = Field(
        default=None, strict=True, ge=0, description="Largest allowed |V_out - V_in| / |V_in|, when both volumes are defined and V_in is not 0."
    )

    @model_validator(mode="after")
    def _thresholds_need_their_measurements(self) -> Self:
        if self.max_surface_deviation is not None and not self.measure_surface_deviation:
            raise ValueError("max_surface_deviation needs measure_surface_deviation=True")
        return self


class RepairCheck(StrEnum):
    """A check of ``run_mesh_repair`` that a result failed. The values are stable identifiers."""

    CHANGES_INCONSISTENT = "changes_inconsistent"
    ACTION_POSTCONDITION = "action_postcondition"
    DEFECT_INCREASED = "defect_increased"
    SELF_CROSSING_INCREASED = "self_crossing_increased"
    SURFACE_DEVIATION_EXCEEDED = "surface_deviation_exceeded"
    VOLUME_CHANGE_EXCEEDED = "volume_change_exceeded"
    MEASUREMENT_INCOMPLETE = "measurement_incomplete"


CHECK_HINTS = MappingProxyType(
    {
        RepairCheck.CHANGES_INCONSISTENT: "The kernel's record of its changes does not match the meshes.",
        RepairCheck.ACTION_POSTCONDITION: "A requested repair did not achieve what it is defined to achieve.",
        RepairCheck.DEFECT_INCREASED: "The repaired mesh has more defects of a kind than the input.",
        RepairCheck.SELF_CROSSING_INCREASED: "The repaired mesh has more crossing or overlapping triangles than the input.",
        RepairCheck.SURFACE_DEVIATION_EXCEEDED: "The measured surface deviation exceeds the allowed maximum.",
        RepairCheck.VOLUME_CHANGE_EXCEEDED: "The volume of the repaired mesh changed more than allowed.",
        RepairCheck.MEASUREMENT_INCOMPLETE: "A required repair check reached its limits before it could be completed.",
    }
)
"""The fixed hint for each failed check. None contains request data."""


class RepairWarning(StrEnum):
    """Something a successful repair changed or left open that the caller should know. Stable identifiers."""

    TOPOLOGY_CHANGED = "topology_changed"
    """Components, Euler characteristic, boundary loops or closedness differ from the input."""

    BOUNDS_CHANGED = "bounds_changed"
    """The bounding box of the referenced vertices differs from the input's."""

    VOLUME_CHANGED = "volume_changed"
    """The signed volume differs from the input's, or became defined or undefined."""

    DEFECTS_REMAIN = "defects_remain"
    """The output still has integrity findings of severity warning or error."""

    PARTS_LEFT_ALONE = "parts_left_alone"
    """An applied action deliberately skipped part of the mesh (see ``changes.skips``)."""

    SELF_INTERSECTION_NOT_CHECKED = "self_intersection_not_checked"
    """Self-intersection was not analysed, so new crossings, for example from filled holes, are not ruled out."""


class MeshRepairComparison(ContractModel):
    """The input and output measured with SDK code, and the measured geometric change."""

    input: MeshMeasurements = Field(description="The mesh that was repaired.")
    output: MeshMeasurements = Field(description="The repaired mesh.")
    max_bounds_change: float | None = Field(default=None, ge=0, description="Largest change of a bounding-box coordinate, in the unit.")
    relative_volume_change: float | None = Field(default=None, ge=0, description="|V_out - V_in| / |V_in| when both are defined and V_in is not 0.")
    surface_deviation: SurfaceDeviation | None = Field(default=None, description="Sampled two-sided surface deviation, if measured.")


class MeshRepairOutcome(ContractModel):
    """A repaired mesh that passed every check, with how it was made, what changed and what remains."""

    mesh: Mesh3D = Field(description="The repaired mesh, in the input's unit and convention.")
    kernel: KernelInfo = Field(description="The kernel that produced it.")
    requested_actions: tuple[MeshRepairAction, ...] = Field(description="The request's actions, as given.")
    tolerance: TolerancePolicy | None = Field(default=None, description="The request's tolerance.")
    max_hole_boundary_edges: int | None = Field(default=None, description="The request's hole limit.")
    applied_actions: tuple[MeshRepairAction, ...] = Field(description="The actions that changed the mesh.")
    changes: MeshRepairChanges | None = Field(default=None, description="The kernel's audited record of its changes, if it gave one.")
    policy: MeshRepairVerificationPolicy = Field(description="The verification policy.")
    input_digest: ContentDigest = Field(description="mesh_digest of the input mesh.")
    output_digest: ContentDigest = Field(description="mesh_digest of the repaired mesh.")
    integrity_before: IntegrityReport = Field(description="analyze_integrity of the input.")
    integrity_after: IntegrityReport = Field(description="analyze_integrity of the output: the remaining findings.")
    comparison: MeshRepairComparison = Field(description="Measured change.")
    warnings: tuple[RepairWarning, ...] = Field(default=(), description="What the caller should know, in the order of RepairWarning.")

    @property
    def remaining_defects(self) -> tuple[IntegrityCode, ...]:
        """Codes of the output's findings of severity warning or error."""
        return tuple(i.code for i in self.integrity_after.issues if i.severity is not IntegritySeverity.INFO)


def _fail(check: RepairCheck) -> GeometryKernelError:
    code = GeometryKernelErrorCode.RESOURCE_LIMIT_EXCEEDED if check is RepairCheck.MEASUREMENT_INCOMPLETE else GeometryKernelErrorCode.INVALID_KERNEL_RESULT
    return GeometryKernelError(code, hint=CHECK_HINTS[check])


# -- audit of MeshRepairChanges -------------------------------------------------------------


def _audit(source: Mesh3D, output: Mesh3D, changes: MeshRepairChanges, applied: tuple[MeshRepairAction, ...]) -> None:
    """Raise CHANGES_INCONSISTENT unless the record describes exactly how ``output`` came from ``source``."""

    def bad() -> GeometryKernelError:
        return _fail(RepairCheck.CHANGES_INCONSISTENT)

    n_in, f_in = source.vertex_count, source.face_count
    if any(v >= n_in for v in changes.vertex_origin) or any(f is not None and f >= f_in for f in changes.face_origin):
        raise bad()
    if any(v >= n_in for v in changes.removed_vertices) or any(f >= f_in for f in changes.removed_faces):
        raise bad()
    rep = dict(changes.merged_vertices)
    if any(b >= n_in or a >= n_in for a, b in rep.items()) or any(b in rep for b in rep.values()):
        raise bad()  # welds name final representatives only
    origins = set(changes.vertex_origin)
    if origins & set(rep) or origins & set(changes.removed_vertices) or set(rep) & set(changes.removed_vertices):
        raise bad()
    if origins | set(rep) | set(changes.removed_vertices) != set(range(n_in)):
        raise bad()  # every input vertex is kept, welded or removed
    for i, origin in enumerate(changes.vertex_origin):
        if output.vertices[i].to_tuple() != source.vertices[origin].to_tuple():
            raise bad()  # a coordinate moved
    kept = [f for f in changes.face_origin if f is not None]
    if set(kept) | set(changes.removed_faces) != set(range(f_in)):
        raise bad()  # every input face is kept or removed
    flipped = set(changes.flipped_faces)
    for i, face_origin in enumerate(changes.face_origin):
        if face_origin is None:
            if i in flipped:
                raise bad()
            continue
        mapped = tuple(changes.vertex_origin[v] for v in output.faces[i].indices)
        expected = tuple(rep.get(v, v) for v in source.faces[face_origin].indices)
        if i in flipped:
            expected = (expected[0], expected[2], expected[1])
        if len(set(expected)) < 3 or _canonical_cycle(mapped) != _canonical_cycle(expected):  # type: ignore[arg-type]
            raise bad()
    added = len(changes.face_origin) - len(kept)
    if added and _A.FILL_HOLES not in applied:
        raise bad()
    totals = Counter()  # type: ignore[var-annotated]
    for report in changes.actions:
        for name in ("vertices_merged", "vertices_removed", "vertices_added", "faces_removed", "faces_added"):
            totals[name] += getattr(report, name)
    if (
        totals["faces_removed"] != len(changes.removed_faces)
        or totals["faces_added"] != added
        or totals["vertices_merged"] != len(rep)
        or totals["vertices_removed"] != len(changes.removed_vertices)
        or totals["vertices_added"] != output.vertex_count - len(origins)
    ):
        raise bad()


# -- postconditions --------------------------------------------------------------------------


def _boundary_loop_sizes(mesh: Mesh3D) -> list[int]:
    edges = _boundary_edges(mesh)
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
    return list(Counter(find(s) for s, _ in edges).values())


REPAIR_POSTCONDITIONS = MappingProxyType(
    {
        _A.REMOVE_UNREFERENCED_VERTICES: "no unreferenced_vertex finding",
        _A.REMOVE_DUPLICATE_FACES: "no duplicate_face finding",
        _A.REMOVE_REVERSED_DUPLICATE_FACES: "no reversed_duplicate_face finding",
        _A.REMOVE_DEGENERATE_FACES: "no degenerate_triangle finding",
        _A.MERGE_COINCIDENT_VERTICES: "no coincident_vertices finding",
        _A.MERGE_NEAR_COINCIDENT_VERTICES: "no near_coincident_vertices finding at the request's tolerance",
        _A.SPLIT_NON_MANIFOLD_VERTICES: "no non_manifold_vertex finding",
        _A.FIX_WINDING: "no inconsistent_orientation finding",
        _A.ORIENT_OUTWARD: "a closed, consistently oriented output has positive volume",
        _A.FILL_HOLES: "no boundary loop of at most max_hole_boundary_edges edges remains",
    }
)
"""What every requested action guarantees about the output, checked by ``run_mesh_repair``."""

_ABSENT = {
    _A.REMOVE_UNREFERENCED_VERTICES: _I.UNREFERENCED_VERTEX,
    _A.REMOVE_DUPLICATE_FACES: _I.DUPLICATE_FACE,
    _A.REMOVE_REVERSED_DUPLICATE_FACES: _I.REVERSED_DUPLICATE_FACE,
    _A.REMOVE_DEGENERATE_FACES: _I.DEGENERATE_TRIANGLE,
    _A.MERGE_COINCIDENT_VERTICES: _I.COINCIDENT_VERTICES,
    _A.MERGE_NEAR_COINCIDENT_VERTICES: _I.NEAR_COINCIDENT_VERTICES,
    _A.SPLIT_NON_MANIFOLD_VERTICES: _I.NON_MANIFOLD_VERTEX,
    _A.FIX_WINDING: _I.INCONSISTENT_ORIENTATION,
}


def _check_postconditions(request: MeshRepairRequest, output: Mesh3D, after: IntegrityReport) -> None:
    requested = set(request.actions)
    for action, code in _ABSENT.items():
        if action in requested and after.has(code):
            raise _fail(RepairCheck.ACTION_POSTCONDITION)
    if _A.MERGE_NEAR_COINCIDENT_VERTICES in requested and after.has(_I.PROXIMITY_INDETERMINATE):
        raise _fail(RepairCheck.MEASUREMENT_INCOMPLETE)
    topology = after.topology
    if _A.ORIENT_OUTWARD in requested and topology.is_watertight and topology.is_consistently_oriented:
        if mesh_volume_sign(output) <= 0:
            raise _fail(RepairCheck.ACTION_POSTCONDITION)
    if _A.FILL_HOLES in requested:
        limit = request.max_hole_boundary_edges or DEFAULT_MAX_HOLE_BOUNDARY_EDGES
        if any(size <= limit for size in _boundary_loop_sizes(output)):
            raise _fail(RepairCheck.ACTION_POSTCONDITION)


def _count(report: IntegrityReport, code: IntegrityCode) -> int:
    issue = report.get(code)
    return issue.count if issue else 0


def _check_not_worse(request: MeshRepairRequest, before: IntegrityReport, after: IntegrityReport) -> None:
    for code in (_I.NON_MANIFOLD_EDGE, _I.NON_MANIFOLD_VERTEX, _I.DEGENERATE_TRIANGLE):
        if _count(after, code) > _count(before, code):
            raise _fail(RepairCheck.DEFECT_INCREASED)


# -- the run -----------------------------------------------------------------------------------


def run_mesh_repair(
    kernel: MeshRepairKernel,
    request: MeshRepairRequest,
    *,
    policy: MeshRepairVerificationPolicy | None = None,
) -> MeshRepairOutcome:
    """Repair ``request.mesh`` with ``kernel`` and return the result only if it passes. See the module documentation.

    Raises:
        GeometryKernelError: From the kernel (see ``apply_mesh_repair``), or ``invalid_kernel_result`` /
            ``resource_limit_exceeded`` with the hint of the failed ``RepairCheck``.
        TypeError: If an argument has the wrong type.
    """
    if not isinstance(request, MeshRepairRequest):
        raise TypeError(f"request must be a MeshRepairRequest, not {type(request).__name__}")
    policy = MeshRepairVerificationPolicy() if policy is None else policy
    if not isinstance(policy, MeshRepairVerificationPolicy):
        raise TypeError(f"policy must be a MeshRepairVerificationPolicy, not {type(policy).__name__}")
    source = request.mesh
    result = apply_mesh_repair(kernel, request)
    output = result.mesh
    if result.changes is not None:
        _audit(source, output, result.changes, result.applied_actions)

    limits = policy.integrity_limits
    before = analyze_integrity(source, tolerance=request.tolerance, limits=limits, check_self_intersection=policy.check_self_intersection)
    after = analyze_integrity(output, tolerance=request.tolerance, limits=limits, check_self_intersection=policy.check_self_intersection)
    _check_postconditions(request, output, after)
    _check_not_worse(request, before, after)
    if policy.check_self_intersection:
        assert before.self_intersection is not None and after.self_intersection is not None
        bad_after = after.self_intersection.crossing_count + after.self_intersection.overlapping_count
        bad_before = before.self_intersection.crossing_count + before.self_intersection.overlapping_count
        if bad_after > bad_before:
            raise _fail(RepairCheck.SELF_CROSSING_INCREASED)
        if not (before.self_intersection.is_complete and after.self_intersection.is_complete):
            raise _fail(RepairCheck.MEASUREMENT_INCOMPLETE)

    comparison = _compare(source, output, policy)
    deviation = comparison.surface_deviation
    if policy.max_surface_deviation is not None and deviation is not None:
        if not deviation.is_complete or deviation.hausdorff_estimate is None:
            raise _fail(RepairCheck.MEASUREMENT_INCOMPLETE)
        if deviation.hausdorff_estimate > policy.max_surface_deviation:
            raise _fail(RepairCheck.SURFACE_DEVIATION_EXCEEDED)
    if policy.max_relative_volume_change is not None and comparison.relative_volume_change is not None:
        if comparison.relative_volume_change > policy.max_relative_volume_change:
            raise _fail(RepairCheck.VOLUME_CHANGE_EXCEEDED)

    return MeshRepairOutcome(
        mesh=output,
        kernel=kernel.info,
        requested_actions=request.actions,
        tolerance=request.tolerance,
        max_hole_boundary_edges=request.max_hole_boundary_edges,
        applied_actions=result.applied_actions,
        changes=result.changes,
        policy=policy,
        input_digest=mesh_digest(source),
        output_digest=mesh_digest(output),
        integrity_before=before,
        integrity_after=after,
        comparison=comparison,
        warnings=_warnings(comparison, after, result.changes, policy),
    )


def _compare(source: Mesh3D, output: Mesh3D, policy: MeshRepairVerificationPolicy) -> MeshRepairComparison:
    before, after = measure_mesh(source), measure_mesh(output)
    bounds_change = None
    if before.bounds is not None and after.bounds is not None:
        pairs = zip(
            before.bounds.min_corner.to_tuple() + before.bounds.max_corner.to_tuple(),
            after.bounds.min_corner.to_tuple() + after.bounds.max_corner.to_tuple(),
            strict=True,
        )
        change = max(abs(p - q) for p, q in pairs)
        bounds_change = change if math.isfinite(change) else None
    volume_change = None
    if before.signed_volume is not None and after.signed_volume is not None and before.signed_volume != 0:
        value = abs(after.signed_volume - before.signed_volume) / abs(before.signed_volume)
        volume_change = value if math.isfinite(value) else None
    deviation = None
    if policy.measure_surface_deviation and before.surface_area > 0 and after.surface_area > 0:
        deviation = measure_surface_deviation(
            source, output, surface_samples=policy.surface_samples, seed=policy.sample_seed,
            max_point_triangle_tests=policy.max_point_triangle_tests,
        )
    return MeshRepairComparison(
        input=before, output=after, max_bounds_change=bounds_change, relative_volume_change=volume_change, surface_deviation=deviation
    )


def _warnings(
    comparison: MeshRepairComparison, after: IntegrityReport, changes: MeshRepairChanges | None, policy: MeshRepairVerificationPolicy
) -> tuple[RepairWarning, ...]:
    a, b = comparison.input, comparison.output
    found = []
    if (
        a.topology.component_count != b.topology.component_count
        or a.euler_characteristic != b.euler_characteristic
        or a.boundary_loop_count != b.boundary_loop_count
        or a.topology.is_closed != b.topology.is_closed
    ):
        found.append(RepairWarning.TOPOLOGY_CHANGED)
    if a.bounds != b.bounds:
        found.append(RepairWarning.BOUNDS_CHANGED)
    if a.signed_volume != b.signed_volume:
        found.append(RepairWarning.VOLUME_CHANGED)
    if any(issue.severity is not IntegritySeverity.INFO for issue in after.issues):
        found.append(RepairWarning.DEFECTS_REMAIN)
    if changes is not None and changes.skips:
        found.append(RepairWarning.PARTS_LEFT_ALONE)
    if not policy.check_self_intersection:
        found.append(RepairWarning.SELF_INTERSECTION_NOT_CHECKED)
    return tuple(found)
