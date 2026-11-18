"""The geometry compiler: a typed geometry description in, a validated execution plan out.

- **IR** (``ir``): ``GeometryDocument`` and its nodes describe geometry as data: primitives
  (``BoxNode``, ``SphereNode``, ``CylinderNode``, ``ConeNode``, ``TubeNode``), references to stored geometry
  (``GeometryRefNode``), transforms (``TranslateNode``, ``RotateNode``, ``ScaleNode``), Booleans
  (``BooleanNode``), placement relative to another node's bounds (``PlaceNode`` with ``AxisPlacement``
  rules) and named outputs (``OutputSelection``).
- **Compiler** (``compiler``): ``compile_geometry`` validates a document, its graph, its types and
  its parameters, orders it deterministically and returns a ``CompilationResult``.
- **Plan** (``plan``): ``ExecutionPlan`` is the immutable, ordered, digest-identified result.
- **Diagnostics** (``diagnostics``): ``CompilerDiagnostic`` with stable codes, and
  ``GeometryCompilationError`` for callers who prefer an exception.
- **Limits** (``limits``): ``CompilerLimits`` bounds the size of documents and the work.

The compiler produces a plan; it does not execute it. Nothing here builds a mesh or a solid,
imports a geometry engine, evaluates an expression or reads a file. The package depends only on
``shapein3d.core``, ``shapein3d.contracts`` and the standard library (plus Pydantic).
"""

from shapein3d.compiler.compiler import CompilationResult, compile_geometry
from shapein3d.compiler.diagnostics import (
    CATALOG,
    CompilerDiagnostic,
    DiagnosticCategory,
    DiagnosticCode,
    DiagnosticSeverity,
    GeometryCompilationError,
)
from shapein3d.compiler.ir import (
    COORDINATE_CONVENTION,
    IR_VERSION,
    OPERATIONS,
    SUPPORTED_IR_VERSIONS,
    AxisPlacement,
    BooleanNode,
    BooleanOperation,
    BoxNode,
    ConeNode,
    CylinderNode,
    GeometryDocument,
    GeometryNode,
    GeometryRefNode,
    OutputSelection,
    PlaceNode,
    PlacementMode,
    RotateNode,
    ScaleNode,
    SourceAnnotation,
    SphereNode,
    TranslateNode,
    TubeNode,
)
from shapein3d.compiler.limits import CompilerLimits
from shapein3d.compiler.plan import (
    COMPILER_VERSION,
    PLAN_DIGEST_VERSION,
    ExecutionPlan,
    PlanOutput,
    PlanStep,
    canonical_plan_json,
)

__all__ = [
    "AxisPlacement",
    "BooleanNode",
    "BooleanOperation",
    "BoxNode",
    "CATALOG",
    "COMPILER_VERSION",
    "COORDINATE_CONVENTION",
    "CompilationResult",
    "CompilerDiagnostic",
    "CompilerLimits",
    "ConeNode",
    "CylinderNode",
    "DiagnosticCategory",
    "DiagnosticCode",
    "DiagnosticSeverity",
    "ExecutionPlan",
    "GeometryCompilationError",
    "GeometryDocument",
    "GeometryNode",
    "GeometryRefNode",
    "IR_VERSION",
    "OPERATIONS",
    "OutputSelection",
    "PLAN_DIGEST_VERSION",
    "PlaceNode",
    "PlacementMode",
    "PlanOutput",
    "PlanStep",
    "RotateNode",
    "SUPPORTED_IR_VERSIONS",
    "ScaleNode",
    "SourceAnnotation",
    "SphereNode",
    "TranslateNode",
    "TubeNode",
    "canonical_plan_json",
    "compile_geometry",
]
