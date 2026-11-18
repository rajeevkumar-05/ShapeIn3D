"""Verification: structured, deterministic reports on whether a mesh is sound and meets a specification.

- ``check_mesh_integrity`` reports validity, watertightness, non-manifold edges and vertices,
  degenerate and duplicate faces, orientation, self-intersection and volume and surface sanity
  (``shapein3d.verification.checks``).
- ``verify_mesh(mesh, spec)`` adds dimension and constraint checks against a plain-data
  ``VerificationSpec`` with explicit tolerances and units (``shapein3d.verification.dimensions``).
- ``VerificationReport`` holds ``CheckResult`` values with stable ``CheckCode`` identifiers, a status
  (``passed``, ``failed``, ``warning`` or ``not_run``), fixed-text messages and, for failures, a
  ``FailureClass``. A check that cannot answer is ``not_run`` and never ``passed``.
- ``verify_assembly(components, AssemblySpec(...))`` checks pairs of named components for interference with
  the exact ``shapein3d.geometry.analyze_interference`` and returns an ``AssemblyVerificationReport``
  (``shapein3d.verification.assembly``). With ``AssemblySpec(clearance=ClearanceRequirement(...))`` it also checks
  the exact minimum distance of each pair against a required clearance (``shapein3d.verification.clearance``).

"Verified" is defined in ``shapein3d.verification.report``: computed properties only, no review decision
can make a report verified. The package depends only on ``shapein3d.core``, ``shapein3d.contracts`` and
``shapein3d.geometry``. It does not import the compiler or the executor, changes nothing it inspects
and is synchronous.
"""

from shapein3d.verification.assembly import AssemblyPairResult, AssemblySpec, AssemblyVerificationReport, verify_assembly
from shapein3d.verification.checks import check_mesh_integrity
from shapein3d.verification.clearance import ClearanceMeasurement, ClearanceOutcome, ClearanceOverride, ClearanceRequirement
from shapein3d.verification.dimensions import dimension_checks, verify_mesh
from shapein3d.verification.report import (
    CHECK_LABELS,
    CheckCode,
    CheckResult,
    CheckSeverity,
    CheckStatus,
    FailureClass,
    NotRunReason,
    VerificationOutcome,
    VerificationReport,
)
from shapein3d.verification.spec import ScalarConstraint, Tolerance, VerificationSpec

__all__ = [
    "AssemblyPairResult",
    "AssemblySpec",
    "AssemblyVerificationReport",
    "CHECK_LABELS",
    "CheckCode",
    "CheckResult",
    "CheckSeverity",
    "CheckStatus",
    "ClearanceMeasurement",
    "ClearanceOutcome",
    "ClearanceOverride",
    "ClearanceRequirement",
    "FailureClass",
    "NotRunReason",
    "ScalarConstraint",
    "Tolerance",
    "VerificationOutcome",
    "VerificationReport",
    "VerificationSpec",
    "check_mesh_integrity",
    "dimension_checks",
    "verify_assembly",
    "verify_mesh",
]
