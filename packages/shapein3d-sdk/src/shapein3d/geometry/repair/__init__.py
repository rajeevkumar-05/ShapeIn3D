"""Mesh repair: the SDK's own kernel, a preview, and a checked call around any repair kernel.

- ``DeterministicRepairKernel`` (``kernel``): coordinate-preserving, all-or-nothing repair in pure
  Python. It implements ``MeshRepairKernel`` and needs no optional dependency.
- ``RepairSafety``, ``ACTION_SAFETY``, ``RepairRefusal`` (``policy``): which actions are conservative,
  which need explicit authorization, and why a request was refused.
- ``assess_mesh_repair`` (``assessment``): what each action alone would do, without changing anything.
- ``run_mesh_repair`` and ``MeshRepairOutcome`` (``result``): repair through any kernel, then audit,
  validate and compare with SDK code; a result that fails a check is never returned.

The request and result contracts are ``MeshRepairRequest``, ``MeshRepairResult`` and
``MeshRepairChanges`` in ``shapein3d.geometry``. Detection stays in ``analyze_integrity``; nothing
here repairs a mesh unless an action is explicitly requested.
"""

from shapein3d.geometry.repair.assessment import (
    DEFECT_ACTIONS,
    MeshRepairAssessment,
    RepairActionAssessment,
    RepairActionStatus,
    RepairDefect,
    assess_mesh_repair,
)
from shapein3d.geometry.repair.kernel import DeterministicRepairKernel
from shapein3d.geometry.repair.policy import (
    ACTION_SAFETY,
    CONSERVATIVE_ACTIONS,
    REFUSAL_CODES,
    REFUSAL_HINTS,
    RepairRefusal,
    RepairSafety,
)
from shapein3d.geometry.repair.result import (
    CHECK_HINTS,
    REPAIR_POSTCONDITIONS,
    MeshRepairComparison,
    MeshRepairOutcome,
    MeshRepairVerificationPolicy,
    RepairCheck,
    RepairWarning,
    run_mesh_repair,
)

__all__ = [
    "ACTION_SAFETY",
    "CHECK_HINTS",
    "CONSERVATIVE_ACTIONS",
    "DEFECT_ACTIONS",
    "DeterministicRepairKernel",
    "MeshRepairAssessment",
    "MeshRepairComparison",
    "MeshRepairOutcome",
    "MeshRepairVerificationPolicy",
    "REFUSAL_CODES",
    "REFUSAL_HINTS",
    "REPAIR_POSTCONDITIONS",
    "RepairActionAssessment",
    "RepairActionStatus",
    "RepairCheck",
    "RepairDefect",
    "RepairRefusal",
    "RepairSafety",
    "RepairWarning",
    "assess_mesh_repair",
    "run_mesh_repair",
]
