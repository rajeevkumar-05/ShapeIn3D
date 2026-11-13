# ShapeIn3D SDK

ShapeIn3D SDK is a Python library for AI-assisted 3D design. It is meant to be the shared engine behind ShapeIn3D applications such as PartScout and SpaceFit, and to be usable by any other Python application.

The SDK does not depend on any application. Applications depend on the SDK.

## Status

Early development (version 0.1.0). The package installs and imports, but no features are implemented yet. The modules below describe the planned organization.

## Installation

From the repository root, inside the project virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pip install -e .\packages\shapein3d-sdk
```

The SDK requires Python 3.12 or later and currently has no runtime dependencies.

## Module organization

The public import namespace is `shapein3d`. Source code lives under `src/shapein3d/`.

| Module | Planned responsibility |
|---|---|
| `core` | Shared foundations: errors, configuration, common utilities |
| `contracts` | Data structures exchanged between modules |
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
