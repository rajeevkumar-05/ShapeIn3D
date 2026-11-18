"""Structured execution diagnostics and the executor's error.

Every failure of ``execute_plan`` is an ``ExecutionDiagnostic`` with a stable ``code``. The code fixes
the ``message`` (``CATALOG``), which is fixed text: it never contains geometry, identifiers from the
application's resolver or kernel messages. A diagnostic names the step, node and operation where known,
the ``GeometryKernelErrorCode`` value in ``cause`` when a kernel failed, and the ``ExecutionLimits`` field
in ``limit`` when a limit was reached. Python tracebacks are never part of a diagnostic.

Codes that a kernel failure maps to have the same value as the ``GeometryKernelErrorCode`` they come from.
"""

from enum import StrEnum
from types import MappingProxyType
from typing import Self

from pydantic import Field, model_validator

from shapein3d.contracts import ContractModel
from shapein3d.core.exceptions import GeometryError


class ExecutionCode(StrEnum):
    """Why execution failed. The values are stable identifiers."""

    UNKNOWN_OPERATION = "unknown_operation"
    KERNEL_UNAVAILABLE = "kernel_unavailable"
    UNSUPPORTED_OPERATION = "unsupported_operation"
    INVALID_GEOMETRY_INPUT = "invalid_geometry_input"
    KERNEL_EXECUTION_FAILED = "kernel_execution_failed"
    INVALID_KERNEL_RESULT = "invalid_kernel_result"
    AMBIGUOUS_OPERATION = "ambiguous_operation"
    RESOURCE_LIMIT_EXCEEDED = "resource_limit_exceeded"
    GEOMETRY_RESOLVER_MISSING = "geometry_resolver_missing"
    GEOMETRY_RESOLUTION_FAILED = "geometry_resolution_failed"
    INVALID_RESOLVED_GEOMETRY = "invalid_resolved_geometry"
    UNIT_MISMATCH = "unit_mismatch"
    REPRESENTATION_MISMATCH = "representation_mismatch"
    INVALID_PARAMETER = "invalid_parameter"
    OPERAND_NOT_READY = "operand_not_ready"
    OPERAND_UNVERIFIED = "operand_unverified"
    EMPTY_RESULT = "empty_result"
    DEGENERATE_RESULT = "degenerate_result"
    NOT_A_SOLID = "not_a_solid"
    EXECUTION_FAILURE = "execution_failure"


_C = ExecutionCode
CATALOG = MappingProxyType(
    {
        _C.UNKNOWN_OPERATION: "The plan has an operation this executor does not implement.",
        _C.KERNEL_UNAVAILABLE: "No supplied geometry kernel provides the capability this step needs, or the kernel cannot run.",
        _C.UNSUPPORTED_OPERATION: "The geometry kernel does not support this operation.",
        _C.INVALID_GEOMETRY_INPUT: "The geometry kernel rejected the input geometry.",
        _C.KERNEL_EXECUTION_FAILED: "The geometry kernel failed while running the operation.",
        _C.INVALID_KERNEL_RESULT: "The geometry kernel returned a result that is not valid.",
        _C.AMBIGUOUS_OPERATION: "The geometry kernel cannot tell from the input how to carry out the operation.",
        _C.RESOURCE_LIMIT_EXCEEDED: "The plan exceeds an execution limit or a kernel resource limit.",
        _C.GEOMETRY_RESOLVER_MISSING: "The plan references stored geometry but no geometry resolver was supplied.",
        _C.GEOMETRY_RESOLUTION_FAILED: "The geometry resolver could not provide the referenced geometry.",
        _C.INVALID_RESOLVED_GEOMETRY: "The geometry resolver returned something that is not a mesh.",
        _C.UNIT_MISMATCH: "The resolved geometry is in a different unit from the plan.",
        _C.REPRESENTATION_MISMATCH: "The resolved geometry is not of the representation the plan declares.",
        _C.INVALID_PARAMETER: "A step parameter cannot be turned into geometry.",
        _C.OPERAND_NOT_READY: "A Boolean operand is not a valid closed solid.",
        _C.OPERAND_UNVERIFIED: "A Boolean operand could not be fully verified.",
        _C.EMPTY_RESULT: "A step produced no geometry.",
        _C.DEGENERATE_RESULT: "A step produced a mesh with zero-area triangles.",
        _C.NOT_A_SOLID: "A step that must produce a solid produced a mesh that is not a closed, consistently wound solid.",
        _C.EXECUTION_FAILURE: "The executor failed unexpectedly.",
    }
)
"""The fixed message of every code."""


class ExecutionDiagnostic(ContractModel):
    """One failure of an execution. The message follows from the code."""

    code: ExecutionCode = Field(description="Which failure this is.")
    message: str = Field(description="Fixed, human-readable text for the code.")
    step: int | None = Field(default=None, ge=0, description="Index of the plan step concerned, when there is one.")
    node_id: str | None = Field(default=None, description="The node of that step.")
    op: str | None = Field(default=None, description="The operation of that step.")
    cause: str | None = Field(default=None, description="The GeometryKernelErrorCode value of the kernel failure, if any.")
    limit: str | None = Field(default=None, description="The ExecutionLimits or TessellationSettings field that was exceeded.")

    @model_validator(mode="after")
    def _follow_the_catalog(self) -> Self:
        if self.message != CATALOG[self.code]:
            raise ValueError(f"{self.code.value} has a fixed message")
        return self


def diagnostic(code: ExecutionCode, **context: object) -> ExecutionDiagnostic:
    """Build a diagnostic for ``code`` with the catalog's message."""
    return ExecutionDiagnostic(code=code, message=CATALOG[code], **context)  # type: ignore[arg-type]


class PlanExecutionError(GeometryError):
    """A plan could not be executed. ``diagnostics`` holds the reasons. The message is fixed text."""

    def __init__(self, diagnostics: tuple[ExecutionDiagnostic, ...]) -> None:
        self.diagnostics = tuple(diagnostics)
        super().__init__(f"The plan could not be executed: {len(self.diagnostics)} error(s).")

    def __reduce__(self) -> tuple[object, tuple[tuple[ExecutionDiagnostic, ...]]]:
        return (PlanExecutionError, (self.diagnostics,))
