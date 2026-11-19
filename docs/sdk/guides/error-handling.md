# Handling errors

The SDK reports problems in two ways, and it helps to know which one an API uses:

- **Structured results.** Operations whose failures are expected (compiling, executing, generating, parsing text,
  verifying) return a result object with diagnostics or a failure. They do not raise for those failures, and there
  are no partial results: a failed compilation has no plan, a failed execution has no output meshes, and a failed
  generation exports nothing.
- **Exceptions with a stable code.** Lower-level functions (reading, exporting, kernels) raise an exception whose
  `code` is a string enum. The mesh readers, exporters and kernels use a fixed message for each code, with no value
  from the input in it.

Invalid arguments to contract models (a negative size, a missing unit, a `float` where a decimal string is required)
raise `pydantic.ValidationError` when the value is constructed. That class is Pydantic's, not part of the SDK
hierarchy below.

Reference: [`shapein3d.core`](../reference/shapein3d.core.md) and the
[error category](../PUBLIC_API.md#by-category) of the API index.

## The exception hierarchy

Every SDK exception derives from `shapein3d.core.ShapeIn3DError`:

| Base (`shapein3d.core`) | Raised by | Code enum |
|---|---|---|
| `ValidationError` | `GeometryCompilationError` (`compiler`, from `plan_or_raise()`), `InstructionError` (`instructions`, from `document_or_raise()`) | the result's diagnostics |
| `GeometryError` | `MeshReadError` (`geometry`), `GeometryKernelError` (`geometry`), `PlanExecutionError` (`executor`, from `raise_for_errors()`) | `MeshReadErrorCode`, `GeometryKernelErrorCode`, the result's diagnostics |
| `ExportError` | `MeshExportError` (`exporters`) | `MeshExportErrorCode` |
| `ProviderError` | `ProviderCallError` (`providers`) | `ProviderErrorCode` |
| `ConfigurationError` | invalid `ShapeIn3DConfig` values | - |
| `ShapeIn3DError` directly | `AssetError`, `CheckpointError`, `IngestionError`, `IntelligenceError`, `VersioningError` | `AssetErrorCode`, `CheckpointErrorCode`, `IngestionErrorCode`, `IntelligenceErrorCode`, `VersioningErrorCode` |

Catch the specific class where you can act on its code, and `ShapeIn3DError` at an application boundary.

```python
from shapein3d.contracts import ExportFormat, LengthUnit
from shapein3d.core import ExportError, GeometryError, ShapeIn3DError
from shapein3d.exporters import MeshExportError, MeshExportErrorCode, export_mesh
from shapein3d.geometry import MeshFileFormat, MeshReadError, MeshReadErrorCode, read_mesh, tessellate_box

try:
    export_mesh(tessellate_box(1, 1, 1), ExportFormat.STEP)
except MeshExportError as error:
    assert error.code is MeshExportErrorCode.UNSUPPORTED_FORMAT
    assert isinstance(error, ExportError) and isinstance(error, ShapeIn3DError)
    print("export refused:", error.code.value, "-", error)

try:
    read_mesh(b"solid nothing", format=MeshFileFormat.STL, unit=LengthUnit.MM)
except MeshReadError as error:
    assert isinstance(error, GeometryError)
    assert error.code in (MeshReadErrorCode.MALFORMED_DATA, MeshReadErrorCode.TRUNCATED_DATA)
```

## Structured results

The compiler, executor, workflows and text instructions return results with `ok` (or `succeeded`) and a list of
diagnostics, each with a stable `code` and a fixed `message`:

```python
from shapein3d.compiler import DiagnosticCode, DiagnosticSeverity, compile_geometry
from shapein3d.instructions import InstructionErrorCode, parse_instructions
from shapein3d.contracts import ExportFormat
from shapein3d.verification import ScalarConstraint, Tolerance, VerificationSpec
from shapein3d.workflows import GenerationFailureCode, GenerationStage, GeometryGenerationWorkflow, generate_from_instructions

# The compiler: a document with a negative size.
document = {
    "ir_version": 1,
    "coordinate_convention": "shapein3d_rh_z_up_v1",
    "nodes": [{"op": "box", "id": "b", "size_x": -1, "size_y": 1, "size_z": 1}],
    "outputs": [{"name": "b", "node": "b"}],
}
compiled = compile_geometry(document)
assert not compiled.succeeded and compiled.plan is None
for diagnostic in compiled.errors:
    print("compiler:", diagnostic.code.value, diagnostic.node_id, diagnostic.message)
assert any(d.code is DiagnosticCode.INVALID_PARAMETER for d in compiled.errors)
assert all(d.severity is DiagnosticSeverity.ERROR for d in compiled.errors)  # warnings are in compiled.warnings
print("categories:", sorted({d.category.value for d in compiled.errors}))  # DiagnosticCategory values

# Text instructions: a shape outside the fixed vocabulary is reported, never guessed.
parsed = parse_instructions("create a pyramid named roof")
assert not parsed.ok and parsed.diagnostics[0].code is InstructionErrorCode.UNSUPPORTED_SHAPE

# Text to geometry: one InstructionGenerationResult. A text problem stops before compiling.
generated = generate_from_instructions("create a pyramid named roof")
assert not generated.ok and generated.generation is None  # nothing was compiled or executed
assert generated.interpretation.diagnostics[0].code is InstructionErrorCode.UNSUPPORTED_SHAPE

# A later failure is GenerationResult.failure: the stage (a GenerationStage), a code, and no exports.
spec = VerificationSpec(unit="mm", extent_x=ScalarConstraint(expected=59, tolerance=Tolerance(absolute=0.01, relative=0)))
checked = generate_from_instructions(
    "create a box with length 60 mm, width 40 mm and height 5 mm named panel",
    workflow=GeometryGenerationWorkflow(specs={"panel": spec}, export_format=ExportFormat.STL),
)
failure = checked.generation.failure
assert not checked.ok and failure.stage is GenerationStage.VERIFY
assert failure.code is GenerationFailureCode.VERIFICATION_FAILED and failure.output == "panel"
assert all(output.export is None for output in checked.generation.outputs)  # the report is kept; nothing exported
```

When an exception is more convenient, the results convert: `CompilationResult.plan_or_raise()` raises
`GeometryCompilationError`, `ExecutionResult.raise_for_errors()` raises `PlanExecutionError`, and
`InstructionParseResult.document_or_raise()` raises `InstructionError`, each carrying the diagnostics.

```python
from shapein3d.compiler import GeometryCompilationError, compile_geometry

try:
    compile_geometry({"ir_version": 1, "coordinate_convention": "shapein3d_rh_z_up_v1", "nodes": [], "outputs": []}).plan_or_raise()
except GeometryCompilationError as error:
    print("not compiled:", [d.code.value for d in error.diagnostics])
```

## Verification is not an error

A verification that fails or cannot decide is a normal result (`outcome` `failed` or `incomplete`), not an exception.
Read `outcome`, `failed` and the `not_run` checks; see [Verification](verification.md#what-a-report-means).

## Kernel errors

Calls through a geometry kernel (`apply_mesh_transform`, `apply_mesh_boolean`, ...) raise `GeometryKernelError` with
a `GeometryKernelErrorCode`, for example `kernel_unavailable` when `TrimeshManifoldKernel` is created without the
`geometry-mesh` extra, or `unsupported_operation` when a kernel lacks the capability. In a plan, the executor turns
these into diagnostics instead.

## Guidelines

- Branch on `code` values, not on message text. Codes are stable identifiers; messages may be reworded.
- Do not retry a failure with a code that describes the input (`malformed_data`, `invalid_parameter`): the same input
  fails the same way, because every operation is deterministic.
- Treat `incomplete` and `indeterminate` as "not proven", never as a pass.
