"""``assess_mesh_repair``: a preview of what repair could do to a mesh, without changing it.

The assessment keeps detection and repair apart. It reports the mesh's integrity findings
(``analyze_integrity``, unchanged), which actions address which findings, and, for every
``MeshRepairAction``, what would happen if that action alone were requested: it runs the action
through ``run_mesh_repair`` on the mesh (meshes are immutable, so nothing can change) and records
the outcome. Statuses are therefore exactly what a real request for that one action gives:

``applicable``
    The action would change the mesh and the result passes ``run_mesh_repair``; ``report`` holds the counts.
``not_needed``
    The action would find nothing to do.
``refused``
    The kernel refused it; ``refusal`` and ``error_code`` say why (ambiguous, unsupported, ...).
``failed_verification``
    The kernel produced a result that ``run_mesh_repair`` rejected; ``error_code`` says how.
``needs_parameters``
    The action needs a parameter the assessment was not given (``merge_near_coincident_vertices``
    without a ``tolerance``).

Actions are assessed one at a time, so the counts are for each action alone. Combined actions can
interact: a weld can expose a winding inconsistency, and ``orient_outward`` on an inconsistently
wound surface is refused unless ``fix_winding`` is requested with it. Run ``run_mesh_repair`` with the
combination to know its result. ``conservative_actions`` lists the applicable conservative ones, a
safe starting request; the actions that need authorization are listed separately and are never
included automatically.

Cost: one integrity analysis plus up to ten repair runs, each with its own integrity analyses.
"""

from enum import StrEnum

from pydantic import Field

from shapein3d.contracts import ContractModel
from shapein3d.geometry.errors import GeometryKernelError, GeometryKernelErrorCode
from shapein3d.geometry.integrity import IntegrityCode, IntegrityReport, IntegritySeverity, TolerancePolicy, analyze_integrity
from shapein3d.geometry.intersections import IntegrityLimits
from shapein3d.geometry.kernel import MeshRepairKernel
from shapein3d.geometry.mesh import Mesh3D
from shapein3d.geometry.operations import MeshRepairAction, MeshRepairRequest, RepairActionReport, RepairSkip
from shapein3d.geometry.repair.kernel import DeterministicRepairKernel
from shapein3d.geometry.repair.policy import ACTION_SAFETY, REFUSAL_HINTS, RepairRefusal, RepairSafety
from shapein3d.geometry.repair.result import MeshRepairVerificationPolicy, run_mesh_repair

_A = MeshRepairAction
_I = IntegrityCode

DEFECT_ACTIONS = {
    _I.UNREFERENCED_VERTEX: (_A.REMOVE_UNREFERENCED_VERTICES,),
    _I.OPEN_BOUNDARY: (_A.FILL_HOLES,),
    _I.NON_MANIFOLD_EDGE: (),
    _I.INCONSISTENT_ORIENTATION: (_A.FIX_WINDING,),
    _I.DUPLICATE_FACE: (_A.REMOVE_DUPLICATE_FACES,),
    _I.REVERSED_DUPLICATE_FACE: (_A.REMOVE_REVERSED_DUPLICATE_FACES,),
    _I.NON_MANIFOLD_VERTEX: (_A.SPLIT_NON_MANIFOLD_VERTICES,),
    _I.DEGENERATE_TRIANGLE: (_A.REMOVE_DEGENERATE_FACES,),
    _I.THIN_TRIANGLE: (),
    _I.COINCIDENT_VERTICES: (_A.MERGE_COINCIDENT_VERTICES,),
    _I.NEAR_COINCIDENT_VERTICES: (_A.MERGE_NEAR_COINCIDENT_VERTICES,),
    _I.SELF_INTERSECTION_CROSSING: (),
    _I.SELF_INTERSECTION_OVERLAP: (),
    _I.SELF_INTERSECTION_TOUCHING: (),
    _I.NEGATIVE_VOLUME: (_A.ORIENT_OUTWARD,),
    _I.ZERO_VOLUME: (),
    _I.SELF_INTERSECTION_INDETERMINATE: (),
    _I.PROXIMITY_INDETERMINATE: (),
}
"""The actions that address each integrity finding. An empty tuple: no repair exists for it."""

NOT_DEFECTS = frozenset({_I.EMPTY_MESH, _I.MULTIPLE_COMPONENTS})
"""Findings that describe the mesh and are never repair targets."""


class RepairActionStatus(StrEnum):
    """What requesting one action alone would do. The values are stable identifiers."""

    APPLICABLE = "applicable"
    NOT_NEEDED = "not_needed"
    REFUSED = "refused"
    FAILED_VERIFICATION = "failed_verification"
    NEEDS_PARAMETERS = "needs_parameters"


class RepairActionAssessment(ContractModel):
    """The outcome of requesting one action alone."""

    action: MeshRepairAction = Field(description="The action.")
    safety: RepairSafety = Field(description="Whether it rests on an assumption about the intended geometry.")
    status: RepairActionStatus = Field(description="What requesting it alone would do.")
    error_code: GeometryKernelErrorCode | None = Field(default=None, description="The error, for 'refused' and 'failed_verification'.")
    refusal: RepairRefusal | None = Field(default=None, description="The SDK kernel's reason, for 'refused', when it is one of its refusals.")
    report: RepairActionReport | None = Field(default=None, description="The counts, for 'applicable'.")
    skips: tuple[RepairSkip, ...] = Field(default=(), description="What the action would leave alone on purpose.")


class RepairDefect(ContractModel):
    """One integrity finding and the actions that address it."""

    code: IntegrityCode = Field(description="The finding.")
    severity: IntegritySeverity = Field(description="Its severity, from analyze_integrity.")
    count: int = Field(strict=True, ge=1, description="How many items it affects.")
    actions: tuple[MeshRepairAction, ...] = Field(default=(), description="Actions that address it. Empty: no repair exists.")
    repairable: bool = Field(description="Whether at least one of those actions is applicable to this mesh.")


class MeshRepairAssessment(ContractModel):
    """A preview of repair, computed without changing the mesh. See the module documentation."""

    integrity: IntegrityReport = Field(description="analyze_integrity of the mesh.")
    defects: tuple[RepairDefect, ...] = Field(default=(), description="The findings that are repair targets, in the order of IntegrityCode.")
    actions: tuple[RepairActionAssessment, ...] = Field(description="Every action, in the order of MeshRepairAction.")

    def get(self, action: MeshRepairAction) -> RepairActionAssessment:
        """The assessment of one action."""
        return next(a for a in self.actions if a.action == action)

    @property
    def conservative_actions(self) -> tuple[MeshRepairAction, ...]:
        """Applicable actions that are conservative: a safe starting request."""
        return tuple(a.action for a in self.actions if a.status is RepairActionStatus.APPLICABLE and a.safety is RepairSafety.CONSERVATIVE)

    @property
    def authorization_required_actions(self) -> tuple[MeshRepairAction, ...]:
        """Applicable actions that rest on an assumption and need the caller's explicit authorization."""
        return tuple(
            a.action for a in self.actions if a.status is RepairActionStatus.APPLICABLE and a.safety is RepairSafety.AUTHORIZATION_REQUIRED
        )

    @property
    def unrepairable_defects(self) -> tuple[IntegrityCode, ...]:
        """Findings that no applicable action addresses."""
        return tuple(d.code for d in self.defects if not d.repairable)


_REFUSAL_BY_HINT = {hint: reason for reason, hint in REFUSAL_HINTS.items()}


def assess_mesh_repair(
    mesh: Mesh3D,
    *,
    kernel: MeshRepairKernel | None = None,
    tolerance: TolerancePolicy | None = None,
    max_hole_boundary_edges: int | None = None,
    check_self_intersection: bool = False,
    integrity_limits: IntegrityLimits | None = None,
) -> MeshRepairAssessment:
    """Preview repair of ``mesh``. Nothing is changed. See the module documentation.

    Args:
        mesh: The mesh to assess.
        kernel: The repair kernel to preview. Default: ``DeterministicRepairKernel()``.
        tolerance: Used for ``near_coincident_vertices`` detection and ``merge_near_coincident_vertices``.
        max_hole_boundary_edges: Used for ``fill_holes`` (3 when None, as in a request).
        check_self_intersection: Also analyse self-intersection, in the findings and in every trial.
        integrity_limits: Limits of the integrity analyses.

    Raises:
        TypeError: If an argument has the wrong type.
        ValueError: If ``max_hole_boundary_edges`` is out of range.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    kernel = DeterministicRepairKernel() if kernel is None else kernel
    integrity = analyze_integrity(mesh, tolerance=tolerance, limits=integrity_limits, check_self_intersection=check_self_intersection)
    policy = MeshRepairVerificationPolicy(
        measure_surface_deviation=False, check_self_intersection=check_self_intersection, integrity_limits=integrity_limits
    )
    near_tolerance = tolerance if tolerance is not None and tolerance.coincident_vertex_ratio is not None else None
    assessments = []
    for action in MeshRepairAction:
        safety = ACTION_SAFETY[action]
        if action is _A.MERGE_NEAR_COINCIDENT_VERTICES and near_tolerance is None:
            assessments.append(RepairActionAssessment(action=action, safety=safety, status=RepairActionStatus.NEEDS_PARAMETERS))
            continue
        request = MeshRepairRequest(
            mesh=mesh,
            actions=(action,),
            tolerance=near_tolerance if action is _A.MERGE_NEAR_COINCIDENT_VERTICES else None,
            max_hole_boundary_edges=max_hole_boundary_edges if action is _A.FILL_HOLES else None,
        )
        try:
            outcome = run_mesh_repair(kernel, request, policy=policy)
        except GeometryKernelError as error:
            if error.code in (GeometryKernelErrorCode.INVALID_KERNEL_RESULT,) or (
                error.code is GeometryKernelErrorCode.RESOURCE_LIMIT_EXCEEDED and error.hint not in _REFUSAL_BY_HINT
            ):
                status = RepairActionStatus.FAILED_VERIFICATION
            else:
                status = RepairActionStatus.REFUSED
            assessments.append(
                RepairActionAssessment(
                    action=action, safety=safety, status=status, error_code=error.code, refusal=_REFUSAL_BY_HINT.get(error.hint or "")
                )
            )
            continue
        skips = outcome.changes.skips if outcome.changes is not None else ()
        if action in outcome.applied_actions:
            report = None
            if outcome.changes is not None:
                report = next((r for r in outcome.changes.actions if r.action == action), None)
            assessments.append(
                RepairActionAssessment(action=action, safety=safety, status=RepairActionStatus.APPLICABLE, report=report, skips=skips)
            )
        else:
            assessments.append(RepairActionAssessment(action=action, safety=safety, status=RepairActionStatus.NOT_NEEDED, skips=skips))
    applicable = {a.action for a in assessments if a.status is RepairActionStatus.APPLICABLE}
    defects = tuple(
        RepairDefect(
            code=issue.code,
            severity=issue.severity,
            count=issue.count,
            actions=DEFECT_ACTIONS[issue.code],
            repairable=bool(set(DEFECT_ACTIONS[issue.code]) & applicable),
        )
        for issue in integrity.issues
        if issue.code not in NOT_DEFECTS
    )
    return MeshRepairAssessment(integrity=integrity, defects=defects, actions=tuple(assessments))
