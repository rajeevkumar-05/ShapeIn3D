"""Verification results: stable codes, statuses, fixed text and the report.

A ``CheckResult`` is the outcome of one check. Its ``message`` is derived from the check's code and
status only, so it is fixed text and never contains a measured value; the numbers live in the
structured fields (``count``, ``expected``, ``actual``, ``allowed_deviation``).

Statuses
--------
- ``passed``: the check ran to the end and found nothing wrong.
- ``failed``: the check ran and found a violation.
- ``warning``: the check ran and found something advisory (it does not block "verified").
- ``not_run``: the check could not give an answer (disabled, not applicable, or an analysis limit or
  numeric range was hit). **A check that did not run is never reported as passed.**

What "verified" means
---------------------
``VerificationReport.outcome`` is ``verified`` only when at least one check ran, no check failed and
no check was ``not_run``. It is ``failed`` when any check failed and ``incomplete`` otherwise.
"Verified" is a statement about *computed* properties of one mesh: the SDK measured the mesh itself
(its own topology, volume, area and bounding box) and compared the numbers with the specification
within explicit tolerances. It is derived from nothing else. No review decision, approval, provider
confidence or externally supplied measurement status can make a report verified, and the API has no
parameter through which one could (this follows the rule that no review decision makes a
*measurement* verified, see ``AnalysisResult`` in ``shapein3d.contracts``). A verified report says
nothing about properties that were not specified (a report without a specification verifies the mesh's
integrity only), and a ``warning`` is advisory and does not prevent it.

Failure classes
---------------
Every failed check, and every ``not_run`` caused by a missing capability, carries a ``FailureClass``:
``specification_error`` (the specification contradicts itself), ``execution_error`` (the mesh is
wrong or does not meet the specification) or ``kernel_limit`` (an analysis limit or numeric range of
the SDK was reached, so no conclusion is drawn).
"""

from enum import StrEnum
from types import MappingProxyType

from pydantic import Field, computed_field

from shapein3d.contracts import ContentDigest, ContractModel, LengthUnit
from shapein3d.geometry import Mesh3D, mesh_digest


class CheckCode(StrEnum):
    """Which check a result is about. The values are stable identifiers."""

    VALID_INDICES = "valid_indices"
    NON_EMPTY = "non_empty"
    WATERTIGHT = "watertight"
    EDGE_MANIFOLD = "edge_manifold"
    VERTEX_MANIFOLD = "vertex_manifold"
    CONSISTENT_ORIENTATION = "consistent_orientation"
    NO_DEGENERATE_FACES = "no_degenerate_faces"
    NO_DUPLICATE_FACES = "no_duplicate_faces"
    OUTWARD_ORIENTATION = "outward_orientation"
    NO_SELF_INTERSECTION = "no_self_intersection"
    SINGLE_COMPONENT = "single_component"
    NO_UNREFERENCED_VERTICES = "no_unreferenced_vertices"
    VOLUME_SANITY = "volume_sanity"
    SURFACE_AREA_SANITY = "surface_area_sanity"
    EXTENT_X = "extent_x"
    EXTENT_Y = "extent_y"
    EXTENT_Z = "extent_z"
    VOLUME = "volume"
    SURFACE_AREA = "surface_area"
    VERTEX_COUNT = "vertex_count"
    FACE_COUNT = "face_count"
    SPECIFICATION_CONSISTENCY = "specification_consistency"
    ASSEMBLY_INTERFERENCE = "assembly_interference"
    """A pair of assembly components: ``verify_assembly``, never part of ``verify_mesh``."""
    ASSEMBLY_CLEARANCE = "assembly_clearance"
    """A pair of assembly components against a ``ClearanceRequirement``: ``verify_assembly``, never ``verify_mesh``."""


class CheckStatus(StrEnum):
    """How a check fared."""

    PASSED = "passed"
    FAILED = "failed"
    WARNING = "warning"
    NOT_RUN = "not_run"


class CheckSeverity(StrEnum):
    """How serious a non-passing result of the check is."""

    WARNING = "warning"
    ERROR = "error"


class FailureClass(StrEnum):
    """Whose problem a failure is."""

    SPECIFICATION_ERROR = "specification_error"
    EXECUTION_ERROR = "execution_error"
    KERNEL_LIMIT = "kernel_limit"


class NotRunReason(StrEnum):
    """Why a check did not run. The values are stable identifiers."""

    CHECK_DISABLED = "check_disabled"
    EMPTY_MESH = "empty_mesh"
    NOT_CLOSED_SOLID = "not_closed_solid"
    INCONSISTENT_ORIENTATION = "inconsistent_orientation"
    ANALYSIS_LIMIT = "analysis_limit"
    VALUE_OUT_OF_RANGE = "value_out_of_range"
    INTERFERENCE_INDETERMINATE = "interference_indeterminate"
    """The interference analysis of a pair could not conclude; its ``InterferenceReason`` says why."""
    PAIR_LIMIT = "pair_limit"
    """The pair was not analysed: the assembly has more pairs than ``InterferenceLimits.max_pairs``."""
    CLEARANCE_UNDETERMINED = "clearance_undetermined"
    """Neither a clearance violation nor its absence could be proven (a limit, different units, or an indeterminate
    interference analysis); ``ClearanceMeasurement`` holds the bounds."""


class VerificationOutcome(StrEnum):
    """The overall result of a report. See the module documentation."""

    VERIFIED = "verified"
    FAILED = "failed"
    INCOMPLETE = "incomplete"


CHECK_LABELS = MappingProxyType(
    {
        CheckCode.VALID_INDICES: "Every face refers to existing vertices",
        CheckCode.NON_EMPTY: "The mesh has faces",
        CheckCode.WATERTIGHT: "The surface is closed",
        CheckCode.EDGE_MANIFOLD: "No edge is shared by three or more faces",
        CheckCode.VERTEX_MANIFOLD: "No vertex pinches the surface",
        CheckCode.CONSISTENT_ORIENTATION: "Neighbouring faces are consistently wound",
        CheckCode.NO_DEGENERATE_FACES: "No face has zero area",
        CheckCode.NO_DUPLICATE_FACES: "No face is repeated",
        CheckCode.OUTWARD_ORIENTATION: "The faces point outward",
        CheckCode.NO_SELF_INTERSECTION: "No faces cross or overlap",
        CheckCode.SINGLE_COMPONENT: "The mesh is one connected piece",
        CheckCode.NO_UNREFERENCED_VERTICES: "Every vertex is used by a face",
        CheckCode.VOLUME_SANITY: "The enclosed volume is plausible",
        CheckCode.SURFACE_AREA_SANITY: "The surface area is plausible",
        CheckCode.EXTENT_X: "The X extent meets the specification",
        CheckCode.EXTENT_Y: "The Y extent meets the specification",
        CheckCode.EXTENT_Z: "The Z extent meets the specification",
        CheckCode.VOLUME: "The volume meets the specification",
        CheckCode.SURFACE_AREA: "The surface area meets the specification",
        CheckCode.VERTEX_COUNT: "The vertex count meets the specification",
        CheckCode.FACE_COUNT: "The face count meets the specification",
        CheckCode.SPECIFICATION_CONSISTENCY: "The specification is consistent",
        CheckCode.ASSEMBLY_INTERFERENCE: "The components do not occupy the same space",
        CheckCode.ASSEMBLY_CLEARANCE: "The components keep the required clearance",
    }
)
"""The fixed description of each check, which is the stem of its message."""

_SUFFIX = MappingProxyType(
    {
        CheckStatus.PASSED: "passed",
        CheckStatus.FAILED: "failed",
        CheckStatus.WARNING: "warning",
        CheckStatus.NOT_RUN: "not run",
    }
)

ADVISORY_CHECKS = frozenset({CheckCode.SINGLE_COMPONENT, CheckCode.NO_UNREFERENCED_VERTICES})
"""Checks whose finding is a warning and never a failure."""


class CheckResult(ContractModel):
    """The outcome of one check."""

    code: CheckCode = Field(description="Which check.")
    status: CheckStatus = Field(description="How it fared. 'not_run' is never a pass.")
    severity: CheckSeverity = Field(description="How serious a non-passing result of this check is.")
    count: int = Field(default=0, strict=True, ge=0, description="How many items violate it (edges, faces, vertices or pairs).")
    reason: NotRunReason | None = Field(default=None, description="Why the check did not run. Set only when it is 'not_run'.")
    failure_class: FailureClass | None = Field(
        default=None, description="Whose problem it is. Set for failures and for a 'not_run' caused by a missing capability."
    )
    expected: float | None = Field(default=None, strict=True, description="The specified value, in 'unit', for a dimension check.")
    actual: float | None = Field(default=None, strict=True, description="The measured value, converted to 'unit', for a dimension check.")
    allowed_deviation: float | None = Field(
        default=None, strict=True, ge=0, description="The largest deviation the tolerance allows, in 'unit'."
    )
    unit: LengthUnit | None = Field(
        default=None, description="The length unit of expected, actual and allowed_deviation (their square or cube for areas and volumes)."
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def message(self) -> str:
        """Fixed text derived from the code and the status only."""
        return f"{CHECK_LABELS[self.code]}: {_SUFFIX[self.status]}"


class VerificationReport(ContractModel):
    """The results of verifying one mesh, in a fixed order."""

    mesh_digest: ContentDigest = Field(description="The SHA-256 digest of the verified mesh (``shapein3d.geometry.mesh_digest``).")
    unit: LengthUnit = Field(description="The unit of the verified mesh.")
    vertex_count: int = Field(strict=True, ge=0, description="Vertices of the verified mesh.")
    face_count: int = Field(strict=True, ge=0, description="Faces of the verified mesh.")
    checks: tuple[CheckResult, ...] = Field(description="One result per check that applies, in a fixed order.")

    def get(self, code: CheckCode) -> CheckResult | None:
        """Return the result for ``code``, or None if that check is not part of the report."""
        return next((c for c in self.checks if c.code == code), None)

    def with_status(self, status: CheckStatus) -> tuple[CheckResult, ...]:
        """The results that have ``status``."""
        return tuple(c for c in self.checks if c.status == status)

    @property
    def failed(self) -> tuple[CheckResult, ...]:
        """The failed checks."""
        return self.with_status(CheckStatus.FAILED)

    @property
    def not_run(self) -> tuple[CheckResult, ...]:
        """The checks that did not run."""
        return self.with_status(CheckStatus.NOT_RUN)

    @property
    def failure_classes(self) -> tuple[FailureClass, ...]:
        """The distinct classes of the failed checks, in the order of ``FailureClass``."""
        found = {c.failure_class for c in self.failed if c.failure_class is not None}
        return tuple(f for f in FailureClass if f in found)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def outcome(self) -> VerificationOutcome:
        """'verified' only if something ran, nothing failed and nothing was not run. See the module documentation."""
        if any(c.status == CheckStatus.FAILED for c in self.checks):
            return VerificationOutcome.FAILED
        if not self.checks or any(c.status == CheckStatus.NOT_RUN for c in self.checks):
            return VerificationOutcome.INCOMPLETE
        return VerificationOutcome.VERIFIED

    @property
    def verified(self) -> bool:
        """Whether ``outcome`` is 'verified'."""
        return self.outcome == VerificationOutcome.VERIFIED


def make_report(mesh: Mesh3D, checks: tuple[CheckResult, ...]) -> VerificationReport:
    """Wrap ``checks`` about ``mesh`` in a report."""
    return VerificationReport(
        mesh_digest=mesh_digest(mesh),
        unit=mesh.unit,
        vertex_count=mesh.vertex_count,
        face_count=mesh.face_count,
        checks=checks,
    )


def check_result(
    code: CheckCode,
    status: CheckStatus,
    *,
    count: int = 0,
    reason: NotRunReason | None = None,
    failure_class: FailureClass | None = None,
    expected: float | None = None,
    actual: float | None = None,
    allowed_deviation: float | None = None,
    unit: LengthUnit | None = None,
) -> CheckResult:
    """Build a ``CheckResult`` with the severity that belongs to ``code``."""
    severity = CheckSeverity.WARNING if code in ADVISORY_CHECKS else CheckSeverity.ERROR
    return CheckResult(
        code=code,
        status=status,
        severity=severity,
        count=count,
        reason=reason,
        failure_class=failure_class,
        expected=expected,
        actual=actual,
        allowed_deviation=allowed_deviation,
        unit=unit,
    )
