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
- `shapein3d.contracts` provides validated data contracts for reference-based measurement (described below).

Not yet implemented: media input contracts, analysis results, detected objects, model generation requests, and all detection, calibration and geometry algorithms. Every other module listed below is still empty scaffolding.

## Contracts

All contracts derive from `ContractModel`, a Pydantic v2 base class:

- Instances are immutable and reject unknown fields, NaN and infinity. Numeric fields are strict, so booleans and numeric strings are rejected.
- A contract instance placed inside another contract is validated again. `model_copy(update=...)` does not validate by itself; the copy is checked when it is used.
- Collections are tuples. Discriminator fields (`method`, `kind`) are required and always serialized.

| Contract | Purpose |
|---|---|
| `Measurement`, `MeasurementInterval` | One value for one dimension of one target, with an optional uncertainty interval and a producer-reported confidence. Confidence is not accuracy, and an interval's `coverage` is optional and never assumed. |
| Measurement provenance | One class per method, which fixes the statuses a value may claim: `single_view_estimate` and `planar_reference` are `estimated`, `user_input` is `user_provided`, `physical_measurement` is `user_provided` or `verified`, and `specification` is `nominal`. |
| `RectangleReference`, `MarkerReference` | Physical references of known size: rectangles, and ArUco or AprilTag 36h11 markers. Presets `A4_PAPER`, `US_LETTER_PAPER` and `ID1_CARD` are nominal; their tolerances are not stated. |
| `ReferenceObservation` | The four image corners of one reference in one image or video frame, in the reference's documented corner order. |
| `PlaneHomography` | A fitted 3x3 matrix mapping image coordinates to the reference plane. Only exact nonsingularity is checked. |
| `MeasurementSet` | References, observations, homographies and measurements, with their links validated together. |

Image coordinates have their origin at the top-left corner of the top-left pixel, x to the right and y downward, measured after orientation metadata is applied. Physical coordinates use each reference's own plane frame and unit.

`MeasurementSet` checks that identifiers are unique across the set, that every link between its entities resolves, that each homography keeps all four observed corners on one side of the plane's horizon line and in the reference's corner order, and that one image is not reported with two sizes. All problems are reported together in a single `measurement_set_integrity` error. It does not check measurement targets or media inputs, which are not part of the set.

Limitations:

- A plane homography is valid only for points on the reference's plane. It does not reconstruct 3D geometry, heights or camera pose.
- A homography does not establish measurement accuracy. Planar-reference measurements are always `estimated`, and contracts never upgrade a measurement's status.
- Checking numerical conditioning and fit residuals, and computing measurement uncertainty, are left to future calibration code.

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
| `contracts` | Data structures exchanged between modules (reference-based measurement contracts implemented) |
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
