# ShapeIn3D SDK

ShapeIn3D SDK is a Python library for AI-assisted 3D design. It is meant to be the shared engine behind ShapeIn3D applications such as PartScout and SpaceFit, and to be usable by any other Python application.

The SDK does not depend on any application. Applications depend on the SDK.

## Status

Early development (version 0.1.0).

Implemented:

- The SDK is an installable Python package.
- `shapein3d.core` provides:
  - An exception hierarchy with `ShapeIn3DError` as the base class.
  - Configuration management through the validated, immutable `ShapeIn3DConfig`.
  - A logging helper, `get_logger()`, that never configures the application's root logger.
- `shapein3d.contracts` provides the contract foundation:
  - `ContractModel`, a Pydantic v2 base class. Contract models are immutable and reject unknown fields, NaN and infinity.
  - Shared enums: `LengthUnit`, `MeasurementStatus`, `MeasurementMethod`, `DimensionKind` and `ExportFormat`.

Not yet implemented: the contract models themselves (references, objects, measurements, analysis results, generation requests). Every other module listed below is still under development and currently empty scaffolding.

## Installation

From the repository root, inside the project virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pip install -e .\packages\shapein3d-sdk
```

The SDK requires Python 3.12 or later. Its only runtime dependency is Pydantic v2 (`pydantic>=2,<3`), which pip installs automatically. Pydantic is used by the `contracts` layer only; `core` uses the standard library and does not import Pydantic.

## Module organization

The public import namespace is `shapein3d`. Source code lives under `src/shapein3d/`.

| Module | Responsibility |
|---|---|
| `core` | Shared foundations: errors, configuration, logging (implemented) |
| `contracts` | Data structures exchanged between modules (foundation implemented) |
| `ingestion` | Loading and normalizing input references |
| `intelligence` | Analysis of inputs and design intent |
| `providers` | Adapters for external services such as AI models |
| `compiler` | Translating analyzed intent into parametric model definitions |
| `geometry` | Creating and measuring 3D geometry |
| `verification` | Checking generated geometry against requirements |
| `checkpoints` | Saving and resuming intermediate pipeline state |
| `workflows` | End-to-end pipelines that combine the modules above |
| `assets` | Managing generated files and artifacts |
| `versioning` | Tracking revisions of models and designs |
| `exporters` | Writing results to standard 3D file formats |
