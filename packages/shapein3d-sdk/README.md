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
- `shapein3d.contracts` provides validated data contracts for media inputs, targets and detections, reference-based measurements, and the `AnalysisResult` that combines them (described below).

Not yet implemented: contracts for model generation requests, and all ingestion, detection, calibration, measurement and geometry algorithms. The contracts describe and validate data; nothing in the SDK produces that data yet. Every module listed under [Module organization](#module-organization) other than `core` and `contracts` is still empty scaffolding.

## Contracts

All contracts are importable from `shapein3d.contracts` and derive from `ContractModel`, a Pydantic v2 base class:

- Instances are immutable and reject unknown fields, NaN and infinity. Numeric fields are strict, so booleans and numeric strings are rejected.
- A contract instance placed inside another contract is validated again. `model_copy(update=...)` does not validate by itself; the copy is checked when it is used.
- Collections are tuples. Discriminator fields (`kind`, `method`) are required and always serialized.
- Integrity problems that involve several records are reported together in one structured, JSON-serializable error.

| Module | Contracts |
|---|---|
| `units` | Enums: `LengthUnit`, `DimensionKind`, `MeasurementStatus`, `MeasurementMethod`, `ExportFormat`, `ReferenceKind`, `ReferenceSizeStatus`, `MarkerDictionary`, `CalibrationKind`, `MediaKind`, `MediaSourceKind` |
| `common` | `MediaRef`, `ImageSize`, `Point2D`, `ProducerInfo` |
| `media` | `ImageInput`, `VideoInput`, `DocumentInput` (union `MediaInput`); `UploadSource`, `UrlSource` (union `MediaSource`) |
| `targets` | `Target`, `Detection`, `BoundingBox` |
| `measurements` | `Measurement`, `MeasurementInterval`, five provenance classes (union `MeasurementProvenance`) |
| `references` | `RectangleReference`, `MarkerReference` (union `ReferenceDefinition`); presets `A4_PAPER`, `US_LETTER_PAPER`, `ID1_CARD` |
| `observations` | `ReferenceObservation` |
| `calibration` | `PlaneHomography` |
| `measurement_set` | `MeasurementSet` |
| `analysis` | `AnalysisResult` |

Image coordinates have their origin at the top-left corner of the top-left pixel, x to the right and y downward, measured after orientation metadata is applied. Physical coordinates use each reference's own plane frame and unit.

### Media inputs

A media input is an image, a video or a document, selected by its `kind`. It records what ingestion established about the content: its source, and optionally its media type, size in bytes, SHA-256 digest, and image or video metadata. Contracts never hold file bytes, storage paths or provider details.

- `UploadSource` keeps the client's original filename as untrusted display text, exactly as reported. Path separators, control characters, bidirectional formatting characters and line separators are rejected.
- `UrlSource` accepts absolute `http` and `https` URLs and stores them exactly as supplied, without normalization. It rejects credentials, malformed percent escapes, raw characters that RFC 3986 requires to be encoded, and invalid hosts. `retrieved_at` must carry a time zone.
- `media_type` is lowercase `type/subtype` without parameters, and its top-level type must match the input kind (`image/*`, `video/*`, or `application/*` and `text/*` for documents).
- Video frame count, duration and frame rate are not checked against each other, so variable-frame-rate video is supported.

Hostnames are validated with the `idna` package. The host is mapped with UTS #46, the mapping may change only letter case, and the result must be valid under IDNA2008 (RFC 5891 to 5893), which rejects reserved hyphen positions, context rule violations, and symbols and emoji. The ASCII host from `idna` must also equal the host Pydantic's WHATWG URL parser derives, so both parsers agree on which host a stored URL names. IPv4 addresses must be in dotted-decimal form.

### Targets and detections

- A `Target` is a physical object or component, with a label and an optional `parent_id` naming the target it belongs to.
- A `Detection` is one appearance of a target in one image or video frame, with an optional `BoundingBox`, confidence and producer. A target can have any number of detections.
- A `BoundingBox` must have positive width and height. It is not limited to the image: boxes may extend past the frame or have negative coordinates.

### Reference-based measurement

| Contract | Purpose |
|---|---|
| `Measurement`, `MeasurementInterval` | One value for one dimension of one target, with an optional uncertainty interval and a producer-reported confidence. Confidence is not accuracy, and an interval's `coverage` is optional and never assumed. |
| Measurement provenance | One class per method, which fixes the statuses a value may claim: `single_view_estimate` and `planar_reference` are `estimated`, `user_input` is `user_provided`, `physical_measurement` is `user_provided` or `verified`, and `specification` is `nominal`. |
| `RectangleReference`, `MarkerReference` | Physical references of known size: rectangles, and ArUco or AprilTag 36h11 markers. The presets are nominal; their tolerances are not stated. |
| `ReferenceObservation` | The four image corners of one reference in one image or video frame, in the reference's documented corner order. |
| `PlaneHomography` | A fitted 3x3 matrix mapping image coordinates to the reference plane. Only exact nonsingularity is checked. |
| `MeasurementSet` | References, observations, homographies and measurements, with their links validated together (rules R1 to R8). Problems are reported in one `measurement_set_integrity` error. |

### AnalysisResult

`AnalysisResult` holds the media inputs, targets, detections and measurement set of one analysis, with an optional producer. `schema_version` is required and must be `1`.

Its cross-contract rules check that:

- A1: identifiers are unique across all seven collections, including those inside the measurement set.
- A2, A3: every `MediaRef` and every specification `input_id` names a media input.
- A4, A5: a `MediaRef` names an image without a frame index, or a video frame that exists when the frame count is known.
- A6: an observation's image size matches the image or frame size, when that is known.
- A7, A8: every measurement and detection names a target.
- A9: every parent link names another target, and parent links form no cycles.

All problems are reported together in one `analysis_result_integrity` error, sorted by rule, collection and index, with the same issue structure as `measurement_set_integrity`. Nested contracts are validated first: an invalid nested contract, including a `MeasurementSet` that breaks its own rules, is reported as that contract's error before these rules run.

### Boundaries

- Contract validation never fetches URLs, resolves host names or opens connections. Private, loopback and link-local addresses are accepted; protection against server-side request forgery belongs to ingestion, which must check every address it connects to.
- `MediaRef` refers to images and video frames only. Documents are referenced by identifier, for example from specification provenance, but not through `MediaRef`.
- Bounding boxes are not checked against image or frame bounds at the contract layer.
- A plane homography is valid only for points on the reference's plane. Reference and measurement validation does not reconstruct 3D geometry, heights or camera pose.
- A homography does not establish measurement accuracy. Planar-reference measurements are always `estimated`, and contracts never upgrade a measurement's status.
- Numerical conditioning, fit residuals and measurement uncertainty are left to future calibration code.

## Installation

From the repository root, inside the project virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pip install -e .\packages\shapein3d-sdk
```

The SDK requires Python 3.12 or later. Its runtime dependencies are Pydantic v2 (`pydantic>=2,<3`) and idna (`idna>=3.19,<4`), which pip installs automatically. Both are used by the `contracts` layer only; `core` uses the standard library and imports neither.

## Module organization

The public import namespace is `shapein3d`. Source code lives under `src/shapein3d/`.

| Module | Responsibility |
|---|---|
| `core` | Shared foundations: errors, configuration, logging (implemented) |
| `contracts` | Data structures exchanged between modules (implemented) |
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
