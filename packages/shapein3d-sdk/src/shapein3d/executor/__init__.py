"""Plan execution: turn a compiled ``ExecutionPlan`` into meshes.

``execute_plan`` runs the steps of a plan from ``shapein3d.compiler`` in order through a closed table of
operations (``OPERATION_TABLE``), using geometry kernels the application supplies, the SDK's own
dependency-free tessellation and transform kernel, and a ``GeometryResolver`` for stored geometry. It
returns an ``ExecutionResult``: output meshes with SHA-256 digests and provenance, or structured
``ExecutionDiagnostic`` values and no partial result. See ``shapein3d.executor.execute`` for the procedure.
``placement_translation`` is the arithmetic of a ``place`` step, usable on any two bounding boxes.

The package depends on ``shapein3d.core``, ``shapein3d.contracts``, ``shapein3d.compiler`` and
``shapein3d.geometry``. It reads no file or network, imports no engine, and is synchronous.
"""

from shapein3d.executor.diagnostics import CATALOG, ExecutionCode, ExecutionDiagnostic, PlanExecutionError
from shapein3d.executor.execute import execute_plan
from shapein3d.executor.limits import ExecutionLimits, ExecutionSettings
from shapein3d.executor.operations import OPERATION_TABLE, REQUIRED_CAPABILITY
from shapein3d.executor.placement import placement_translation
from shapein3d.executor.resolver import GeometryResolver
from shapein3d.executor.result import (
    EXECUTOR_VERSION,
    ExecutionOutput,
    ExecutionProvenance,
    ExecutionResult,
    StepRecord,
)

__all__ = [
    "CATALOG",
    "EXECUTOR_VERSION",
    "ExecutionCode",
    "ExecutionDiagnostic",
    "ExecutionLimits",
    "ExecutionOutput",
    "ExecutionProvenance",
    "ExecutionResult",
    "ExecutionSettings",
    "GeometryResolver",
    "OPERATION_TABLE",
    "PlanExecutionError",
    "REQUIRED_CAPABILITY",
    "StepRecord",
    "execute_plan",
    "placement_translation",
]
