"""Structured compiler diagnostics and the compiler's error.

Every problem the compiler finds is a ``CompilerDiagnostic`` with a stable ``code``. The code
fixes the ``category``, the ``severity`` and the ``message`` (``CATALOG``), so the same problem is
always reported the same way, and an error can never be downgraded to a warning. A diagnostic
names the node and the field it concerns where that is known, and carries structured context
(related nodes, the limit that was reached, a short detail), never a Python traceback.

Errors stop compilation: a result with any error has no plan. Warnings describe something the
caller should know about a valid document (a node that no output uses, an unpinned reference, a
mirroring transform, a repeated input) and are kept in the plan.
"""

from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from shapein3d.contracts import ContractModel
from shapein3d.core.exceptions import ValidationError


class DiagnosticSeverity(StrEnum):
    """How serious a diagnostic is. The values are stable identifiers."""

    ERROR = "error"
    """The document cannot be compiled."""

    WARNING = "warning"
    """The document compiles; the caller should know about this."""


class DiagnosticCategory(StrEnum):
    """What kind of problem a diagnostic reports. The values are stable identifiers."""

    INVALID_IR = "invalid_ir"
    INVALID_GRAPH = "invalid_graph"
    MISSING_DEPENDENCY = "missing_dependency"
    CIRCULAR_DEPENDENCY = "circular_dependency"
    TYPE_MISMATCH = "type_mismatch"
    INVALID_PARAMETER = "invalid_parameter"
    UNSUPPORTED_OPERATION = "unsupported_operation"
    RESOURCE_LIMIT = "resource_limit"
    COMPILATION_FAILURE = "compilation_failure"
    ADVISORY = "advisory"


class DiagnosticCode(StrEnum):
    """Which problem a diagnostic reports. The values are stable identifiers."""

    INVALID_JSON = "invalid_json"
    INVALID_IR = "invalid_ir"
    UNSUPPORTED_VERSION = "unsupported_version"
    UNSUPPORTED_COORDINATE_CONVENTION = "unsupported_coordinate_convention"
    UNSUPPORTED_OPERATION = "unsupported_operation"
    INVALID_PARAMETER = "invalid_parameter"
    DUPLICATE_NODE_ID = "duplicate_node_id"
    DUPLICATE_OUTPUT_NAME = "duplicate_output_name"
    MISSING_DEPENDENCY = "missing_dependency"
    INVALID_OUTPUT_REFERENCE = "invalid_output_reference"
    CIRCULAR_DEPENDENCY = "circular_dependency"
    TYPE_MISMATCH = "type_mismatch"
    UNIT_MISMATCH = "unit_mismatch"
    RESOURCE_LIMIT_EXCEEDED = "resource_limit_exceeded"
    TOO_MANY_DIAGNOSTICS = "too_many_diagnostics"
    COMPILATION_FAILURE = "compilation_failure"
    UNUSED_NODE = "unused_node"
    UNPINNED_REFERENCE = "unpinned_reference"
    MIRRORING_TRANSFORM = "mirroring_transform"
    REPEATED_INPUT = "repeated_input"


_C, _K, _S = DiagnosticCode, DiagnosticCategory, DiagnosticSeverity
CATALOG = MappingProxyType(
    {
        _C.INVALID_JSON: (_K.INVALID_IR, _S.ERROR, "The source is not a valid JSON object."),
        _C.INVALID_IR: (_K.INVALID_IR, _S.ERROR, "The document does not match the geometry IR."),
        _C.UNSUPPORTED_VERSION: (_K.INVALID_IR, _S.ERROR, "The IR version is missing or not supported by this compiler."),
        _C.UNSUPPORTED_COORDINATE_CONVENTION: (
            _K.INVALID_IR, _S.ERROR, "The coordinate convention is not 'shapein3d_rh_z_up_v1'.",
        ),
        _C.UNSUPPORTED_OPERATION: (_K.UNSUPPORTED_OPERATION, _S.ERROR, "The node's operation is not supported."),
        _C.INVALID_PARAMETER: (_K.INVALID_PARAMETER, _S.ERROR, "A node parameter is missing, has the wrong type or is out of range."),
        _C.DUPLICATE_NODE_ID: (_K.INVALID_GRAPH, _S.ERROR, "Two or more nodes have the same identifier."),
        _C.DUPLICATE_OUTPUT_NAME: (_K.INVALID_GRAPH, _S.ERROR, "Two or more outputs have the same name."),
        _C.MISSING_DEPENDENCY: (_K.MISSING_DEPENDENCY, _S.ERROR, "A node refers to an input node that does not exist."),
        _C.INVALID_OUTPUT_REFERENCE: (_K.INVALID_GRAPH, _S.ERROR, "An output selects a node that does not exist."),
        _C.CIRCULAR_DEPENDENCY: (_K.CIRCULAR_DEPENDENCY, _S.ERROR, "Nodes depend on each other in a cycle."),
        _C.TYPE_MISMATCH: (_K.TYPE_MISMATCH, _S.ERROR, "A node receives geometry of a kind it cannot combine or produce."),
        _C.UNIT_MISMATCH: (_K.TYPE_MISMATCH, _S.ERROR, "A geometry reference is in a different unit from the document."),
        _C.RESOURCE_LIMIT_EXCEEDED: (_K.RESOURCE_LIMIT, _S.ERROR, "The document exceeds a compiler limit."),
        _C.TOO_MANY_DIAGNOSTICS: (_K.RESOURCE_LIMIT, _S.WARNING, "More problems were found than are reported."),
        _C.COMPILATION_FAILURE: (_K.COMPILATION_FAILURE, _S.ERROR, "The compiler failed unexpectedly."),
        _C.UNUSED_NODE: (_K.ADVISORY, _S.WARNING, "No output depends on this node, so it is not in the plan."),
        _C.UNPINNED_REFERENCE: (_K.ADVISORY, _S.WARNING, "A geometry reference names no revision, so its content can change."),
        _C.MIRRORING_TRANSFORM: (_K.ADVISORY, _S.WARNING, "A transform mirrors its input, which reverses handedness."),
        _C.REPEATED_INPUT: (_K.ADVISORY, _S.WARNING, "A node lists the same input more than once."),
    }
)
"""The category, severity and message of every code. This table is the single source of all three."""

_Detail = Annotated[str, StringConstraints(max_length=300)]


class CompilerDiagnostic(ContractModel):
    """One problem found by the compiler. The category, severity and message follow from the code."""

    code: DiagnosticCode = Field(description="Which problem this is.")
    category: DiagnosticCategory = Field(description="What kind of problem it is.")
    severity: DiagnosticSeverity = Field(description="'error' stops compilation; 'warning' does not.")
    message: str = Field(description="Fixed, human-readable text for the code.")
    node_id: str | None = Field(default=None, description="The node concerned, when there is one.")
    location: tuple[str | int, ...] = Field(
        default=(), description="Path of the offending field in the document, for example ('nodes', 2, 'radius')."
    )
    related_nodes: tuple[str, ...] = Field(
        default=(), description="Other nodes involved: the members of a cycle, the inputs of a mismatched node."
    )
    limit: str | None = Field(default=None, description="The CompilerLimits field that was exceeded, for resource limits.")
    detail: _Detail | None = Field(default=None, description="A short explanation of what exactly is wrong, when one helps.")

    @model_validator(mode="after")
    def _follow_the_catalog(self) -> Self:
        category, severity, message = CATALOG[self.code]
        if (self.category, self.severity, self.message) != (category, severity, message):
            raise ValueError(f"{self.code.value} has category {category.value}, severity {severity.value} and a fixed message")
        return self


def diagnostic(code: DiagnosticCode, **context: object) -> CompilerDiagnostic:
    """Build a diagnostic for ``code`` with the catalog's category, severity and message."""
    category, severity, message = CATALOG[code]
    detail = context.pop("detail", None)
    if isinstance(detail, str) and len(detail) > 300:
        detail = detail[:297] + "..."
    return CompilerDiagnostic(code=code, category=category, severity=severity, message=message, detail=detail, **context)  # type: ignore[arg-type]


class GeometryCompilationError(ValidationError):
    """A geometry document could not be compiled. ``diagnostics`` holds every problem found.

    It derives from ``shapein3d.core.exceptions.ValidationError``. The message is fixed text with
    the number of errors; read ``diagnostics`` for what they are.
    """

    def __init__(self, diagnostics: tuple[CompilerDiagnostic, ...]) -> None:
        self.diagnostics = tuple(diagnostics)
        errors = sum(1 for d in self.diagnostics if d.severity is DiagnosticSeverity.ERROR)
        super().__init__(f"The geometry document could not be compiled: {errors} error(s).")

    def __reduce__(self) -> tuple[object, tuple[tuple[CompilerDiagnostic, ...]]]:
        return (GeometryCompilationError, (self.diagnostics,))
