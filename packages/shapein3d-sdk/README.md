# ShapeIn3D SDK

ShapeIn3D SDK is a local-first, deterministic 3D geometry library for Python: parametric and text-based geometry generation, verification, assembly interference and clearance checks, and mesh import and export. AI services are optional integrations, never required. It is meant to be the shared engine behind ShapeIn3D applications such as PartScout and SpaceFit, and to be usable by any other Python application.

The SDK does not depend on any application. Applications depend on the SDK.

**Documentation.** New users: [Installation](#installation), then the [Quickstart](#quickstart). Task guides, the examples index and the generated API reference are listed in the [SDK documentation index](../../docs/sdk/README.md). This README is the complete description of every module, its rules, limits and limitations.

## Status

Early development (version 0.1.0).

**Local-first.** Everything listed below as implemented runs on your machine with no paid AI service, no API key, no cloud account and no network connection: installing and importing the SDK, creating, transforming, validating, repairing, simplifying, verifying, importing and exporting geometry, generating geometry from parameters or from rule-based text instructions, and the test suite. The base installation depends on Pydantic and idna only. The optional extras add local libraries (Pillow; NumPy, Trimesh, Manifold3D); none of them contacts a service. AI object detection through the provider boundary is optional and explicit: nothing selects or calls a provider unless your code passes one in. See [ADR-003](../../docs/architecture/ADR-003-local-first-zero-paid-api.md). `tests/test_local_first.py` runs the core workloads in an interpreter that blocks every network and subprocess event.

Implemented:

- The SDK is an installable Python package.
- `shapein3d.core` provides:
  - An exception hierarchy with `ShapeIn3DError` as the base class.
  - Configuration management through the validated, immutable `ShapeIn3DConfig`.
  - A logging helper, `get_logger()`, that never configures the application's root logger.
- `shapein3d.contracts` provides validated data contracts for media inputs, targets and detections, reference-based measurements, and the `AnalysisResult` that combines them (described below).
- `shapein3d.ingestion` provides upload ingestion: it turns an uploaded binary stream into an `ImageInput`, `VideoInput` or `DocumentInput` (described below).
- `shapein3d.intelligence` provides image preparation: it turns an uploaded JPEG, PNG or WebP image into the PNG rendition a provider is given, and it turns a provider's detection response into targets, detections, candidates, review requests and a detection operation, applying the confidence policy, and `detect_image()` runs these steps and a provider call for one image and returns a validated `AnalysisResult` (described below). Image preparation needs the optional `images` extra.
- `shapein3d.checkpoints` provides `apply_reviews()`: it applies a batch of reviews, with their replacement records, to a `WorkflowCheckpoint`, all or nothing, and returns the next checkpoint (described [below](#checkpoints)).
- `shapein3d.workflows` provides `DetectionWorkflow`: `start()` detects objects in one image and returns the first checkpoint, and `resume()` applies reviews to a checkpoint (described [below](#detection-workflow)).
- `shapein3d.contracts` also provides the foundational 3D value contracts `Vector3D`, `Transform3D`, `BoundingBox3D`, `GeometryRef` and `GeometryMetadata`, with a documented coordinate convention (right-handed, +Z up, millimetres, radians). They are value contracts only, not a geometry engine (described [below](#3d-geometry-values)).
- `shapein3d.geometry` provides the SDK-owned in-memory triangle mesh `Mesh3D`, optional mesh validation and topology analysis, and the protocols, capability model, typed requests and guarded calls that geometry kernels implement. It reads STL, OBJ and PLY from bytes ([Reading mesh files](#reading-mesh-files)); `shapein3d.exporters` writes them (described [below](#meshes-and-geometry-kernels)). The SDK has two kernels: the optional `shapein3d.geometry.adapters.TrimeshManifoldKernel`, described next, and the pure-Python `QuadricSimplificationKernel`.
- `shapein3d.geometry.adapters` provides `TrimeshManifoldKernel`, which transforms meshes with Trimesh and computes mesh unions, differences and intersections with Manifold3D. It needs the optional `geometry-mesh` extra, and importing the SDK never imports those libraries. It does not simplify or repair meshes (described [below](#mesh-geometry-engine-adapter)).
- `shapein3d.geometry` also checks meshes itself, in pure Python: `analyze_integrity` reports structural, topological and geometric findings with levels and severities, `analyze_self_intersections` finds triangles that cross, overlap or touch with exact arithmetic, `check_operation_readiness` says whether a mesh meets the requirements of one operation, and `mesh_signed_volume` measures volume without an engine. Nothing is repaired, and there is no single "is valid" flag (described [below](#geometry-integrity)).
- `shapein3d.geometry` simplifies meshes without any optional dependency: `QuadricSimplificationKernel` reduces the face count by constrained quadric edge collapse while keeping the topology, and optionally the boundary and sharp feature edges, of the input; `run_mesh_simplification` simplifies through any simplification kernel and returns the result only if the SDK's own independent quality assessment (`assess_simplification`, `measure_surface_deviation`) passes (described [below](#mesh-simplification)).
- `shapein3d.geometry` repairs a defined set of mesh defects without any optional dependency: `DeterministicRepairKernel` applies exactly the requested `MeshRepairAction` values (welding, duplicate and degenerate removal, vertex splitting, winding and orientation fixes, bounded hole filling) without moving any coordinate, and refuses what the input cannot justify; `assess_mesh_repair` previews each action without changing anything, and `run_mesh_repair` returns a result only after auditing and validating it with SDK code (described [below](#mesh-repair)).
- `shapein3d.compiler` provides the geometry compiler foundation: `GeometryDocument`, a typed intermediate representation of primitives, geometry references, transforms and Boolean operations, and `compile_geometry`, which validates its graph, types and parameters and returns an immutable, deterministically ordered `ExecutionPlan` with a SHA-256 digest. It plans geometry and does not execute it (described [below](#geometry-compiler)).
- `shapein3d.executor` provides `execute_plan()`: it runs a compiled `ExecutionPlan` step by step and returns output meshes with SHA-256 digests and provenance, or structured diagnostics and no partial result. Boxes, spheres, cylinders and transforms run in pure Python; Booleans need a `mesh_boolean` kernel you supply, such as the optional `TrimeshManifoldKernel` (described [below](#executing-plans)).
- `shapein3d.geometry` also tessellates boxes, spheres and cylinders (`tessellate_box`, `tessellate_sphere`, `tessellate_cylinder`, with an explicit `TessellationSettings`), transforms meshes without any engine (`DeterministicTransformKernel`) and computes a canonical mesh digest (`mesh_digest`) (described [below](#executing-plans)).
- `shapein3d.verification` provides `verify_mesh()` and `check_mesh_integrity()`: integrity and dimension checks against a `VerificationSpec` with explicit tolerances and units, and `not_run` for anything that cannot be decided (described [below](#verification)).
- `shapein3d.exporters` provides `export_mesh()` and `export_mesh_to_sink()` for STL, OBJ, PLY and GLB, with limits, explicit units, deterministic bytes and read-back verification (described [below](#exporting-meshes)).
- `shapein3d.workflows` also provides `GeometryGenerationWorkflow`, which runs compile, execute, verify and export and returns one `GenerationResult` (described [below](#generation-workflow)).
- `shapein3d.assets` and `shapein3d.versioning` provide asset and revision contracts only: asset, revision and content identity, metadata, append-only revision history, `compute_content_digest()`, `read_verified_asset()` and `append_revisions()` (described [below](#assets-and-versioning)). They store nothing.

Not yet implemented:

- Fetching media from URLs, and the protection against server-side request forgery (SSRF) that fetching needs.
- Decoding videos, reading video metadata, and extracting frames. Ingestion does not decode images either; only image preparation does.
- Malware scanning.
- Contracts for model generation requests.
- Storage of assets and revision histories.
- All detection, calibration and image-measurement algorithms.
- Solids and STEP export, and the repair of non-manifold edges or self-intersections.
- A real provider adapter (the vendor needs an owner decision) and the interpretation of a design from an image or from free-form text into a geometry document. Text in the fixed vocabulary of `shapein3d.instructions` is supported.

Modules that produce contract data: upload ingestion (media inputs), image preparation and `detect_image()` (renditions and an `AnalysisResult`), `apply_reviews()` and `DetectionWorkflow` (checkpoints), and the compiler, executor, verification, exporters and `GeometryGenerationWorkflow` (plans, meshes, reports and exports). `providers` defines the provider boundary only; it contains no provider (see [Providers](#providers)). Every module listed under [Module organization](#module-organization) is implemented to the extent stated in its row.

### Known limitations

- No real provider adapter and no design-interpretation workflow; both need owner decisions.
- No STEP export and no solids; geometry is triangle meshes.
- Ingestion does not fetch URLs; applications supply bytes.
- The SDK ships no storage implementation. Applications own storage and supply readers and sinks.
- GLB exports keep the SDK's right-handed +Z-up frame. The file's `asset.extras.shapein3d` records `axes_converted` as false, so a viewer that assumes glTF's Y-up convention shows the model rotated.
- Curved coordinates (spheres, cylinders, cones, tubes) and rotations use sine and cosine that the SDK rounds correctly itself, in integer arithmetic, instead of the platform's `math` library, so they and their mesh digests are bit-identical across platforms (M015, ADR-007; verified in CI on Ubuntu and Windows, and since M016 on macOS arm64). Digests of curved shapes computed with SDK versions before M015 can differ by one ulp in some coordinates on some platforms.
- `GenerationResult.model_dump_json()` fails when an export contains bytes that are not valid UTF-8 (binary STL, binary PLY and GLB). Use `model_dump()` and store the bytes separately.
- Mesh Booleans need the optional `geometry-mesh` extra. Without it they fail with the structured code `kernel_unavailable`.
- The SDK is synchronous and reads no file or network except through application-supplied readers and sinks.
- GitHub Actions tests Python 3.12 on Ubuntu x64, Windows x64 and, since M016, macOS on Apple Silicon arm64 (see [docs/development/CI.md](../../docs/development/CI.md), which records whether the macOS jobs have passed). Intel macOS, Linux and Windows on ARM, and other Python versions are not tested. Strict mypy runs against a baseline of 33 known errors in older modules, and Ruff checks tests with the correctness rules only.

## Quickstart

Install the SDK (Python 3.12 or later) into a virtual environment. It is not published on PyPI yet, so install it from a clone of the repository; run these from the repository root (see [Installation](#installation) for a built wheel and the optional extras):

```bash
python -m venv .venv
.venv/bin/python -m pip install packages/shapein3d-sdk        # Windows: .venv\Scripts\python.exe -m pip install packages\shapein3d-sdk
```

Then run this, which is also the runnable example [`examples/quickstart/quickstart.py`](../../examples/quickstart/quickstart.py). It needs no extra, no network and no account: it creates two primitives, transforms one, verifies a part against dimensions, checks the assembly for interference and a 2.5 mm clearance, and exports STL files.

```python
import math
import sys
from pathlib import Path

from shapein3d.contracts import ExportFormat, Transform3D, Vector3D
from shapein3d.exporters import export_mesh
from shapein3d.geometry import (
    DeterministicTransformKernel,
    MeshTransformRequest,
    apply_mesh_transform,
    measure_mesh,
    tessellate_box,
    tessellate_cylinder,
)
from shapein3d.verification import (
    AssemblySpec,
    ClearanceRequirement,
    ScalarConstraint,
    Tolerance,
    VerificationSpec,
    verify_assembly,
    verify_mesh,
)

# 1. Create primitives (millimetres by default; +Z is up). Both are centred on the origin.
plate = tessellate_box(60, 40, 5)
pin = tessellate_cylinder(4, 20)

# 2. Transform: turn the pin a quarter turn about Z, then lift it so it stands 3 mm above the plate.
#    (plate top at z = 2.5, pin bottom at z = -10 before the move: 2.5 + 3 + 10 = 15.5). A rotation is floating point
#    (cos of the float pi/2 is 6e-17, not 0), so the gap comes out 3 mm to within a few float steps, the same on every
#    platform; boxes and translations are exact.
kernel = DeterministicTransformKernel()
turn = Transform3D.from_axis_angle(Vector3D(x=0, y=0, z=1), math.pi / 2)
lift = Transform3D.from_translation(Vector3D(x=0, y=0, z=15.5))
pin = apply_mesh_transform(kernel, MeshTransformRequest(mesh=pin, transform=turn.then(lift)))

# 3. Verify one part: integrity (closed, manifold, outward, no self-intersection) and its dimensions.
tolerance = Tolerance(absolute=1e-9, relative=0.0)
spec = VerificationSpec(
    unit="mm",
    extent_x=ScalarConstraint(expected=60, tolerance=tolerance),
    extent_y=ScalarConstraint(expected=40, tolerance=tolerance),
    extent_z=ScalarConstraint(expected=5, tolerance=tolerance),
)
report = verify_mesh(plate, spec)
print("plate:", report.outcome.value, f"volume {measure_mesh(plate).signed_volume} mm^3")

# 4. Check the assembly: interference (exact) and a required clearance of 2.5 mm between the surfaces.
assembly = verify_assembly({"plate": plate, "pin": pin}, AssemblySpec(clearance=ClearanceRequirement(minimum="2.5", unit="mm")))
(pair,) = assembly.pairs
print(f"{pair.first}/{pair.second}: {pair.kind.value}, clearance {pair.clearance.outcome.value},",
      f"distance {pair.clearance.distance.approximate_distance:.6f} mm; assembly {assembly.outcome.value}")  # fmt: skip

# 5. Export each part to STL; every export is read back and verified before the bytes are returned.
out = Path(sys.argv[1] if len(sys.argv) > 1 else "quickstart-out")
out.mkdir(parents=True, exist_ok=True)
for name, mesh in (("plate", plate), ("pin", pin)):
    exported = export_mesh(mesh, ExportFormat.STL)
    (out / f"{name}.stl").write_bytes(exported.data)
    print(f"wrote {out / (name + '.stl')}: {len(exported.data)} bytes, verified {exported.result.verified}")

assert report.verified and assembly.verified, "the quickstart assembly should verify"
```

Expected output (the STL sizes are exact; the distance is the exact minimum rounded for display):

```text
plate: verified volume 12000.0 mm^3
pin/plate: separate, clearance satisfied, distance 3.000000 mm; assembly verified
wrote quickstart-out/plate.stl: 684 bytes, verified True
wrote quickstart-out/pin.stl: 6484 bytes, verified True
```

Next: the task guides, each with code the test suite runs: [Geometry](../../docs/sdk/guides/geometry.md), [Transformations](../../docs/sdk/guides/transformations.md), [Assemblies](../../docs/sdk/guides/assemblies.md), [Verification](../../docs/sdk/guides/verification.md) (integrity, dimensions and clearance), [Exporting](../../docs/sdk/guides/exporting.md) and [Error handling](../../docs/sdk/guides/error-handling.md). Runnable scripts are listed in [docs/sdk/examples.md](../../docs/sdk/examples.md); three complete engineering workflows (electronics mounting, panel enclosure, shelf frame), with their checks, deliberate errors and limitations, are in [Real-world modelling workflows](../../docs/sdk/REAL_WORLD_WORKFLOWS.md). In this README: [Generation workflow](#generation-workflow) (compile, execute, verify and export a geometry document), [Text instructions](#text-instructions), [Spatial composition](#spatial-composition), [Assembly interference](#assembly-interference) and [Assembly clearance](#assembly-clearance). Every public name, with its signature and docstring, is in the generated [API reference](../../docs/sdk/PUBLIC_API.md).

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
| `spatial` | `Vector3D`, `Transform3D`, `BoundingBox3D` (described [below](#3d-geometry-values)) |
| `geometry` | `GeometryRef`, `GeometryMetadata` (enum `GeometryRepresentation` is in `units`) |
| `media` | `ImageInput`, `VideoInput`, `DocumentInput` (union `MediaInput`); `UploadSource`, `UrlSource` (union `MediaSource`) |
| `targets` | `Target`, `Detection`, `BoundingBox` |
| `measurements` | `Measurement`, `MeasurementInterval`, five provenance classes (union `MeasurementProvenance`) |
| `references` | `RectangleReference`, `MarkerReference` (union `ReferenceDefinition`); presets `A4_PAPER`, `US_LETTER_PAPER`, `ID1_CARD` |
| `observations` | `ReferenceObservation` |
| `calibration` | `PlaneHomography` |
| `measurement_set` | `MeasurementSet` |
| `analysis` | `AnalysisResult` |
| `checkpoint` | `CompletedStep`, `WorkflowCheckpoint` (described [below](#workflowcheckpoint)) |

Image coordinates have their origin at the top-left corner of the top-left pixel, x to the right and y downward, measured after orientation metadata is applied. Physical coordinates use each reference's own plane frame and unit. 3D values use a separate, documented convention (see [3D geometry values](#3d-geometry-values)).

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

`AnalysisResult` is the complete record of one analysis. It holds what the analysis used, what it found, who or what produced each record, and what people decided. Every field except `schema_version` and `id` can be left out and then holds an empty collection (`producer` is `None`).

| Field | Holds |
|---|---|
| `schema_version` | Structure version. Required; `1` is the only version. |
| `id` | Identifier of the result. Generated when omitted. |
| `media_inputs` | Images, videos and documents the analysis used. |
| `targets` | Physical objects and components the analysis is about. A target can name a parent target. |
| `detections` | Appearances of targets in images or video frames. |
| `measurement_set` | The `MeasurementSet`: reference definitions, observations, calibrations and measurements. |
| `producer` | The software, model or service that produced the result, or `None`. |
| `operations` | `Operation` records: the processing steps that produced records. `kind` is `detection` (a machine step that reads one image and writes targets, detections, candidates and review requests) or `review` (a human step that reads candidates, detections and review requests and writes candidates, detections and reviews). Each lists the identifiers it read (`input_ids`) and produced (`output_ids`). A detection operation also records its provider, model, task digest, the confidence rule that was applied, and the derived image (rendition) the model saw. |
| `candidates` | `Candidate` records: hypotheses about what a target is. Whether a candidate is a machine or a human statement is the kind of the operation that produced it, not a field. |
| `review_requests` | `ReviewRequest` records: questions to a person about the candidates or the detections of one target, with the reasons. |
| `reviews` | `Review` records: one decision, `confirmed` or `rejected`, about one candidate or detection, optionally citing a request and optionally naming a corrected replacement. Nothing is deleted: rejected records, replaced records and earlier reviews stay in the result. |

The collections added with operations (`operations`, `candidates`, `review_requests`, `reviews`) default to empty, so every version 1 document written before they existed is still valid.

#### Integrity rules

The cross-contract rules check that:

- A1: identifiers are unique across `media_inputs`, `targets`, `detections`, the four collections of the measurement set (`reference_definitions`, `observations`, `calibrations`, `measurements`), `operations`, `candidates`, `review_requests` and `reviews`.
- A2, A3: every `MediaRef` and every specification `input_id` names a media input.
- A4, A5: a `MediaRef` names an image without a frame index, or a video frame that exists when the frame count is known.
- A6: an observation's image size matches the image or frame size, when that is known.
- A7, A8: every measurement and detection names a target.
- A9: every parent link names another target, and parent links form no cycles.
- A10: every operation input and output names exactly one record, in a collection that the operation kind may use. A detection operation reads one image and its rendition has that image's size, when the size is known. A review operation's inputs are exactly the subjects of its reviews and the requests they cite, every candidate or detection it produced is the `replacement_id` of exactly one of its reviews, and every `replacement_id` of its reviews is one of its outputs.
- A11: a record is the output of at most one operation. A candidate, a review request and a review are each the output of exactly one. A detection or candidate produced by a detection operation names a target that the same operation produced. Targets, detections and measurements that no operation produced stay valid.
- A12: provenance has no cycle. A record depends on the inputs of the operation that produced it, and a candidate also on its evidence detections.
- A13: a candidate names a target, and each of its evidence identifiers names a detection of that target. A machine candidate (produced by a detection operation) has a `rank` and evidence. Within one target and one operation the ranks run from 1 without gaps, and the rank-1 label equals the target's label. A human candidate (produced by a review operation) has neither `rank` nor `confidence`.
- A14: a review request names a target, and its subjects are all candidates or all detections of that target, with reasons that fit that type. A review's subject is a candidate or a detection. A review that cites a request cites one that lists the subject, and each (request, subject) pair is answered at most once. `confirmed` is allowed only for a record that a detection operation produced, and `replacement_id` only with `rejected`. A replacement is a different record of the same type, for the same target (and, for a detection, on the same media), and a replaced record is not reviewed again. An `ambiguous_candidates` request may confirm at most one candidate, and each target has at most one selected candidate. The latest review of a record is the last one in `reviews`; `reviewed_at` never decides it.

A review never creates or changes a measurement, and no decision makes a measurement verified.

All problems are reported together in one `analysis_result_integrity` error, sorted by rule, collection and index, with the same issue structure as `measurement_set_integrity`. Nested contracts are validated first: an invalid nested contract, including a `MeasurementSet` that breaks its own rules, is reported as that contract's error before these rules run.

#### Provenance and identity queries

These functions read a validated result and never change it:

- `producing_operation(result, record_id)` returns the operation that produced a record, or `None`.
- `record_origin(result, record_id)` returns `RecordOrigin.MACHINE` (a detection operation produced it), `HUMAN` (a review operation produced it) or `UNATTRIBUTED` (no operation produced it, which is not a claim about who made it).
- `trace_sources(result, record_id)` returns the media inputs a record was derived from, in the order of `media_inputs`.
- `effective_identity(result, target_id)` answers "what is this target now?" from its candidates and their reviews, as an `EffectiveIdentity` whose `status` is `human_provided`, `machine_confirmed`, `machine_unconfirmed` or `unresolved`. It never uses `Target.label` and never reads a measurement.

A `WorkflowCheckpoint` (below) embeds an `AnalysisResult`. It does not repeat these rules. It uses the same meaning of "resolved" for a review request that A14 uses: every subject has a review that cites the request.

### WorkflowCheckpoint

A `WorkflowCheckpoint` is the saved state of one workflow run: the task that was asked, the confidence policy that was applied, the `AnalysisResult` built so far, and which steps have completed. An application stores it as JSON, for example while it waits for a person to answer review requests, and loads it later to continue. The contract is data only. The SDK does not store, sign or load checkpoints, and nothing in this release creates a first checkpoint. `apply_reviews()` (see [Checkpoints](#checkpoints)) is the code that advances one after people have answered review requests.

#### Fields

| Field | Meaning |
|---|---|
| `schema_version` | Structure version of the checkpoint. Required; `1` is the only version. |
| `id` | Identifier of the checkpoint. Generated when omitted. |
| `workflow_name` | Name of the workflow, a nonempty string with surrounding whitespace removed. |
| `workflow_version` | Version of the workflow, an integer of at least 1. Booleans are rejected. |
| `sequence` | Position of the checkpoint within its run, an integer of at least 0. Required. A first checkpoint has sequence `0`. Booleans and floats are rejected. |
| `status` | `awaiting_review` or `completed`. No other value is accepted. |
| `completed_steps` | A tuple of `CompletedStep`, in the order the steps completed. Required; it may be empty for a workflow without a shape rule. |
| `task` | The `AnalysisTask` the workflow was asked to perform. |
| `confidence_policy` | The `ConfidencePolicy` that decides when a person is asked to review. |
| `analysis` | The `AnalysisResult` recorded so far. It has its own `schema_version`. |

`task`, `confidence_policy` and `analysis` are the existing contracts and are validated as such. A checkpoint adds no field for provider objects, credentials, media bytes, file paths, private URLs or database connections, and it rejects unknown fields. Do not put secrets in the free text of the task. `sequence` is a plain number: the contract checks that it is valid, but it never sees earlier checkpoints, so it cannot check that a checkpoint follows the one before it.

#### CompletedStep

A `CompletedStep` has a `name`, either `detect` or `review`, and `operation_ids`, a nonempty tuple of operation identifiers without duplicates. Unknown names, invalid UUIDs, an empty list and extra fields are rejected. Every identifier must name an operation in `analysis.operations`, and the operation's kind must fit the step: a `detect` step names only `detection` operations and a `review` step names only `review` operations.

#### Derived pending requests

`pending_review_requests` is a read-only property that returns the review requests of `analysis` that still need answers, in the order of `analysis.review_requests`. A request is pending until every subject in its `subject_ids` has a `Review` whose `request_id` is that request's `id` and whose `subject_id` is that subject. A review without a `request_id` resolves nothing, and a review of one subject does not resolve the other subjects of the same request. The decision does not matter, only the citation.

It is computed each time from `analysis` and is not a field: it is not serialized, it cannot be passed to the constructor (unknown fields are rejected) and it cannot be assigned. Storing it separately would let the stored list and the analysis disagree. Deriving it keeps one source of truth.

#### State consistency

Problems are reported together in one `workflow_checkpoint_integrity` error, in the same structure as `analysis_result_integrity`. The embedded contracts are validated first, and `AnalysisResult` rules A1 to A14 are not repeated.

- C1: every operation identifier of every completed step names an operation of `analysis.operations`, and that operation's kind fits the step name (`detect` with `detection`, `review` with `review`). An identifier that names no operation is reported once, as missing, and its kind is not compared.
- C2: a checkpoint with status `awaiting_review` has at least one pending review request.
- C3: a checkpoint with status `completed` has no pending review request.
- C4: for workflow `detection` version 1, the analysis has exactly one media input, `completed_steps` has exactly one `detect` step, and every `review` step comes after the `detect` step in `completed_steps` order. Any number of `review` steps may follow. Other workflows, including `detection` with another version, are not subject to C4, and their steps may appear in any order.

#### Serialization and schema policy

```python
from shapein3d.contracts import WorkflowCheckpoint

text = checkpoint.model_dump_json()               # store this; storage is yours
restored = WorkflowCheckpoint.model_validate_json(text)
```

- `schema_version` is required and has no default, so it is always serialized, including with `exclude_defaults=True`. A document without it, or with any version other than the integer `1` (including `true` and `1.0`), is rejected. It is never read as version 1.
- A newer SDK must keep validating documents written under every supported older version.
- An additive change that keeps every previously valid document valid, such as a new optional field with a default, may stay in the same schema version.
- A change that makes a previously valid document invalid, or changes what a field means, needs a new schema version and a migration plan. No migration code exists yet.
- The serialized document holds the complete state. `pending_review_requests` is not part of it.

Storage belongs to your application. Checkpoints are not signed or authenticated: validation shows that a document is well formed and consistent, not who wrote it. An application that reads checkpoints from storage an attacker could change should protect them, for example with an HMAC that it verifies before validating. When several writers can update the same run, the application should compare-and-swap on `sequence` in its own store. The SDK provides neither authentication nor concurrency control.

### Boundaries

- Contract validation never fetches URLs, resolves host names or opens connections. Private, loopback and link-local addresses are accepted; protection against server-side request forgery belongs to URL ingestion, which is not implemented yet and must check every address it connects to.
- `MediaRef` refers to images and video frames only. Documents are referenced by identifier, for example from specification provenance, but not through `MediaRef`.
- Bounding boxes are not checked against image or frame bounds at the contract layer.
- A plane homography is valid only for points on the reference's plane. Reference and measurement validation does not reconstruct 3D geometry, heights or camera pose.
- A homography does not establish measurement accuracy. Planar-reference measurements are always `estimated`, and contracts never upgrade a measurement's status.
- Numerical conditioning, fit residuals and measurement uncertainty are left to future calibration code.

## Ingestion

`shapein3d.ingestion` turns an uploaded binary stream into a media input contract. `ingest_upload()` reads the upload, detects its media type from its leading bytes, enforces a size limit, copies the bytes into a writable sink that your application provides, and returns an `ImageInput`, `VideoInput` or `DocumentInput` with an `UploadSource`. It uses only the standard library and the SDK's existing dependencies.

### Supported media types

| Media type | Result | Detected from |
|---|---|---|
| `image/jpeg` | `ImageInput` | `FF D8 FF` |
| `image/png` | `ImageInput` | the 8-byte PNG signature |
| `image/webp` | `ImageInput` | `RIFF` and `WEBP` |
| `video/mp4` | `VideoInput` | `ftyp` with brand `isom`, `iso2`, `mp41`, `mp42` or `avc1` |
| `video/quicktime` | `VideoInput` | `ftyp` with brand `qt  ` |
| `application/pdf` | `DocumentInput` | `%PDF-` |

Anything else is rejected, including SVG, HEIC, AVIF, WebM, M4A, 3GP, HTML and plain text. The list is available as `SUPPORTED_MEDIA_TYPES`, and `detect_media_type(head)` exposes the detection on its own. The type comes only from the bytes: a client's Content-Type header, file extension and reported length are never used.

### Usage

```python
from shapein3d.contracts import MediaKind
from shapein3d.ingestion import IngestionError, IngestionLimits, ingest_upload

limits = IngestionLimits(max_bytes=25 * 1024 * 1024)

# The sink must be empty, writable, binary and positioned where the content
# should start. Your application owns both the stream and the sink.
with open(staging_path, "xb") as sink:
    try:
        media = ingest_upload(
            request_stream,                    # any binary stream; may be non-seekable
            sink,
            limits=limits,
            original_filename=reported_name,   # untrusted; None if not reported
            expected_kind=MediaKind.IMAGE,     # optional
        )
        failed = False
    except IngestionError as error:
        failed = True
        log.info("upload rejected: %s", error.code)

if failed:
    discard(staging_path)                      # your cleanup
else:
    commit(staging_path, media)                # your storage
```

`media.media_type`, `media.byte_size` and `media.sha256` are set from the bytes that were copied. `image_size` and the video fields (`frame_size`, `frame_count`, `duration_seconds`, `frame_rate`) are `None`, because nothing is decoded.

### Limits

`IngestionLimits` is a frozen dataclass. Invalid values raise `ConfigurationError`.

| Field | Meaning |
|---|---|
| `max_bytes` | Required. The largest accepted upload, in bytes. A positive `int`; booleans are rejected. Values below 12 are allowed. |
| `allowed_media_types` | A non-empty `frozenset` of types from `SUPPORTED_MEDIA_TYPES`. Defaults to all of them. |
| `chunk_size` | Bytes requested per read, 64 KiB by default. It controls memory use, not the size limit. |

The limit applies from the first byte read, including the bytes read to detect the type. No read asks for more than the remaining allowance plus one byte, so at most one byte beyond the limit is read before the upload is rejected as `too_large`. Bytes that would exceed the limit are never written, so the sink never receives more than `max_bytes` bytes.

### Stream, sink and results

- **Sink:** you provide an empty, writable, binary sink positioned at the intended write location. The SDK writes from the current position and does not inspect or guarantee what the sink held before; there is no check that it is empty.
- **Ownership:** the SDK never closes, seeks, tells, truncates or rewinds the stream or the sink, and creates no files. Your application owns persistent storage, file lifecycle and retention.
- **Flushing:** the sink is flushed once, after all bytes have been copied successfully.
- **`byte_size` and `sha256`:** they describe only the bytes this call wrote to the sink. The digest is updated for a chunk only after all of that chunk has been written.
- **Non-seekable streams:** supported. The stream only needs `read(size)` returning `bytes`; short reads are fine.
- **Partial writes:** if `write()` accepts fewer bytes than offered, the rest is written again. Each call must return a plain `int` from 1 to the number of bytes still to write.
- **Order of checks:** the file name, a non-empty upload, whether the first bytes fit `max_bytes`, the media type and `expected_kind` are all checked before the first byte is written. A rejected upload of the wrong type therefore leaves the sink untouched. An upload that turns out to be too large further in is rejected as `too_large` after a prefix has been written, which is why failed sinks must be discarded.

### File names and `expected_kind`

- `original_filename` is untrusted display text. A valid name is stored exactly as given; `None` stays `None`; the SDK never invents or derives a name. It is never used to decide the media type. A name the contract rejects, such as one containing a slash, a control character or a bidirectional override, raises `invalid_filename` before anything is read.
- `expected_kind` is `None` (accept any allowed kind) or a `MediaKind`. If the detected kind differs, ingestion fails with `media_kind_mismatch` before anything is written.
- A `limits` that is not an `IngestionLimits`, or an `expected_kind` that is not a `MediaKind`, is a programming error and raises `TypeError`.

### Errors

Every ingestion failure raises `IngestionError`, which derives directly from `ShapeIn3DError`. Branch on its `code`, an `IngestionErrorCode`; the message is fixed text for the code. Messages never contain file names, content, URLs or Pydantic validation input, and the Pydantic errors behind `invalid_filename` and `invalid_media_input` are not kept as the cause or context.

| Code | Meaning |
|---|---|
| `invalid_filename` | The reported file name is not a valid display name. |
| `empty_content` | The stream had no bytes. |
| `too_large` | The content exceeds `max_bytes`. |
| `unsupported_media_type` | The type could not be detected, or is not in `allowed_media_types`. |
| `media_kind_mismatch` | The detected kind differs from `expected_kind`. |
| `invalid_stream` | The stream or sink does not behave as a binary stream: a missing method, a closed object, a read that does not return `bytes` or returns too many, an invalid `write()` result, or `ValueError` or `TypeError` from the stream or sink (for example a text-mode file). |
| `read_failed` | Reading from the stream raised `OSError`. |
| `write_failed` | Writing to or flushing the sink raised `OSError`. |
| `invalid_media_input` | The result failed contract validation. This indicates an SDK bug. |

When ingestion wraps an exception from your stream or sink, the original is kept as `__cause__`. Other exceptions, such as `RuntimeError` or `KeyboardInterrupt`, propagate unchanged.

### Failure cleanup

After any `IngestionError`, the sink's contents are undefined: it can hold a prefix of the upload, never more than `max_bytes`. **Your application must discard them.** The recommended pattern is to write into a temporary location you control and move it into place only after `ingest_upload()` returns. Neither the stream nor the sink is closed, so closing them remains your responsibility.

### Security limits

Ingestion reduces risk but does not make an upload safe.

- **Detection is not validation.** A matching signature identifies a likely media type. It does not prove that the file is complete, well formed or safe to decode: it may be truncated, corrupt, deliberately malformed, or valid in two formats at once. A 3-byte file starting `FF D8 FF` is accepted as `image/jpeg`. An MP4 brand does not prove the file contains a video track.
- **Nothing is decoded.** The SDK does not decode images or videos, validate their structure, or defend against decompression bombs. Do not hand an accepted upload to a decoder without those protections.
- **No malware scanning.**
- **No URL fetching.** `UrlSource` can be described by the contracts, but nothing fetches URLs yet, and SSRF protection does not exist yet.
- **No identity checks.** Duplicate detection, quotas, authentication, retention and storage policy belong to your application. The SHA-256 digest is provided to support them.

## Providers

`shapein3d.providers` is the boundary between the SDK and an external model that finds objects in an image. It defines the data that crosses the boundary, one interface, and the failures that can occur. It contains no provider. Applications supply adapters, and no real adapter is implemented yet: the package has no network code, no credential handling and no dependency on any vendor library. The SDK's own tests use a scripted fake that lives only in the test suite.

The package depends only on `shapein3d.core`, `shapein3d.contracts` and the standard library (plus Pydantic, which the contracts already use). It is synchronous. This boundary is not yet used by anything else in the SDK: nothing converts a response into `AnalysisResult` records, applies a `ConfidencePolicy`, or prepares images.

| Name | Purpose |
|---|---|
| `ObjectDetector` | The protocol an adapter satisfies. |
| `DetectionRequest`, `ProviderImage` | What a provider is given. |
| `DetectionResponse`, `ProviderDetection`, `ProviderLabel`, `ProviderBox` | What a provider returns. |
| `ProviderCallError`, `ProviderErrorCode` | The safe failures. |
| `validate_detection_response`, `call_detector` | Whole-response validation against an `AnalysisTask`, and one guarded call. |

### ObjectDetector

`ObjectDetector` is a structural `typing.Protocol`. A class satisfies it by having this method; it does not inherit from anything:

```python
def detect(self, request: DetectionRequest, /) -> DetectionResponse: ...
```

The request is positional-only. The interface is synchronous and has no start, stop, retry or storage methods. An adapter owns its own client, credentials, timeouts and settings. For example:

```python
from shapein3d.providers import DetectionRequest, DetectionResponse


class MyDetector:
    """An adapter you write. It keeps its own client and credentials."""

    def __init__(self, client) -> None:
        self._client = client

    def detect(self, request: DetectionRequest, /) -> DetectionResponse:
        answer = self._client.find_objects(request.image.data, request.task_text)  # your call
        return DetectionResponse(
            provider="my-adapter",
            model={"name": answer.model_name, "version": answer.model_version},
            detections=[...],  # built from the answer
        )
```

### DetectionRequest and ProviderImage

A request carries exactly two things: `image`, a `ProviderImage`, and `task_text`, the instruction for the model (at least one character, no secrets). A `ProviderImage` has `data` (the encoded bytes of the prepared image, at least one byte), `width_px` and `height_px` (positive integers; booleans and floats are rejected).

The models have no field for the original media identifier, file name, source URL, path, digest, EXIF or other source metadata, API keys or provider settings, and unknown fields are rejected. Both are immutable. `data` accepts `bytes` or `bytearray`; a `bytearray` is copied, so changing it later does not change the stored image. The bytes never appear in `repr` or in serialized output, which also means a `ProviderImage` cannot be rebuilt from its serialized form. Pydantic's `ValidationError` text does not repeat rejected values, but `ValidationError.errors()` includes each rejected input by default. When you inspect or log validation details, call `errors(include_input=False)`. Do not log raw image payloads or unfiltered validation error details. The SDK does not decode the image and sets no size limit. The closed label list and the detection limit of an `AnalysisTask` are not request fields: they are checked against the response, and a caller that wants the model to know them puts them in the task text.

### DetectionResponse

| Field | Meaning |
|---|---|
| `provider` | Name of the provider adapter that answered. Required, nonempty. |
| `model` | The model that actually answered, a `ProducerInfo`: `name` is required and `version` is `None` when the provider reports none. |
| `detections` | A tuple of `ProviderDetection`. Required; an empty tuple is valid and means nothing was found. |

A `ProviderDetection` has an optional `box`, an optional `confidence` and `labels`, a tuple of at least one `ProviderLabel` without duplicates (compared after Unicode NFC normalization, case-sensitive), in the provider's order of preference. A `ProviderLabel` has a `label` and an optional `confidence`.

- **Two scores.** `ProviderDetection.confidence` is the detection confidence: how sure the producer is that the region shows the target. `ProviderLabel.confidence` is the identity confidence: how sure it is of that label. They are kept apart and never combined. Both are numbers from 0 to 1 as reported, not necessarily calibrated, not comparable across producers, and never rescaled. A missing score is `None`, not zero. Booleans, NaN, infinity and values outside 0 to 1 are rejected.
- **Boxes.** A `ProviderBox` uses normalized coordinates of the image the provider was given: origin at the top-left corner, x to the right, y downward, 0.0 and 1.0 at the image edges. Every value must lie in 0 to 1 and the box must have positive width and height. A box in pixels, or one extending past the image, is invalid; nothing is clamped or converted.
- **No SDK records.** A response holds no identifiers, targets, detection or candidate records, operations, review status or provenance. Later code creates those.

### Validation

Building a `DetectionResponse` validates all of it. One invalid detail rejects the whole response: nothing is accepted in part, dropped or repaired.

`validate_detection_response(response, task)` adds the checks that need the `AnalysisTask`: there must be no more detections than `task.max_detections`, and when `task.label_vocabulary` is not `None` every label must equal an entry exactly (no case folding or normalization). It validates the response again from its fields, so an instance changed without validation is rejected. It returns the validated response or raises `ProviderCallError`.

### ProviderCallError

`ProviderCallError` derives from `ProviderError`. Branch on its `code`, a `ProviderErrorCode`:

| Code | Meaning |
|---|---|
| `provider_failed` | The call raised an exception. |
| `invalid_provider_response` | The response is not a valid `DetectionResponse`, or does not fit the task. |

The message is fixed text for the code. It never includes provider output, labels, image data, credentials or Pydantic validation details. A response rejected by validation is raised with neither a cause nor a context, so the Pydantic error that rejected it, which can hold the provider's payload, is not reachable from the `ProviderCallError`. When an unexpected exception is wrapped as `provider_failed`, the original is kept as `__cause__`; it comes from your adapter and can contain sensitive text, so handle it carefully and take care when you log it. An adapter may raise `ProviderCallError` itself.

`call_detector(detector, request, task)` makes one call. An ordinary `Exception` from `detect` becomes `provider_failed`; a `pydantic.ValidationError` raised while the adapter builds its response, or a response that fails `validate_detection_response`, becomes `invalid_provider_response`. `KeyboardInterrupt`, `SystemExit` and other `BaseException` subclasses are never caught. Arguments of the wrong type raise `TypeError`.

### No retries

The SDK never retries a provider call, on any failure. A failed call is reported once, and your application decides whether to try again.

## Image preparation

A provider is never given an uploaded file. `shapein3d.intelligence.prepare_image()` turns the bytes of an uploaded JPEG, PNG or WebP image into a clean RGB PNG, the rendition a provider is given, and returns it with the `ImageRendition` that describes it. It is synchronous and decodes with Pillow, in the calling process.

Pillow is optional: install `shapein3d-sdk[images]` (see [Installation](#installation)). Pillow is imported only when an image is prepared, so `shapein3d`, `shapein3d.intelligence` and every other module import without it.

```python
from shapein3d.intelligence import ImageLimits, IntelligenceError, prepare_image

try:
    prepared = prepare_image(media, data, limits=ImageLimits(max_pixels=20_000_000))
except IntelligenceError as error:
    log.info("image rejected: %s", error.code)
else:
    png_bytes = prepared.data              # the rendition's PNG bytes
    rendition = prepared.rendition         # an ImageRendition describing them
```

`media` is the `ImageInput` that ingestion returned for the upload and `data` is the upload's bytes. `limits` is optional and defaults to `ImageLimits()`.

### ImageLimits

`ImageLimits` is a frozen dataclass of three limits, checked before any pixel is decoded. Values must be positive `int`s (booleans and floats are rejected); invalid values raise `ConfigurationError`. Use stricter limits as your application needs.

| Field | Default | Meaning |
|---|---|---|
| `max_bytes` | 25 MiB | Largest upload accepted, checked before the bytes are even hashed. |
| `max_pixels` | 40,000,000 | Largest width times height. It may not exceed 89,478,485, Pillow 13's default decompression-bomb limit. |
| `max_side` | 12,000 | Largest width or height. |

The SDK checks its own limits on every image, whatever Pillow's globals are. It also reads Pillow's `Image.MAX_IMAGE_PIXELS` at the start of each call and applies it as one more limit, but never changes it; see [Pillow's global settings and warnings](#pillows-global-settings-and-warnings).

### Supported formats

Only JPEG (`image/jpeg`), PNG (`image/png`) and WebP (`image/webp`) are supported. The format is detected from the first bytes and must match the media input's `media_type`; the file name is never used. The SDK never calls Pillow's `Image.open`: it builds exactly one plugin, Pillow's JPEG, PNG or WebP plugin for the detected format, so no other decoder (GIF, TIFF, FlashPix, JPEG 2000, EPS and so on) parses the data, whatever the file contains. Animated and multi-frame images, such as animated PNG, animated WebP and multi-picture JPEG (MPO), are rejected.

### What is checked

In order, before Pillow decodes any pixel:

1. The upload is no larger than `max_bytes`.
2. The media input gives `media_type`, `byte_size` and `sha256`, and the bytes have exactly that length and digest.
3. `media_type` is one of the three supported types.
4. Pillow is a supported release with the decoder for the format and the zlib encoder for the PNG output, and Pillow's `LOAD_TRUNCATED_IMAGES` and `MAX_IMAGE_PIXELS` are safe (see [Errors](#errors)).
5. For WebP, the canvas size in the file header is within the limits. This is checked after the Pillow and settings checks, because they do not depend on the image, and before any Pillow plugin is built on the file, because Pillow's WebP decoder allocates the whole canvas when it is built.
6. The plugin for the detected format reads the header. The image has no more pixels than `MAX_IMAGE_PIXELS` (for WebP, checked on the header's canvas before the plugin is built, and Pillow's size must equal that canvas), has one frame, its format matches `media_type`, and its width and height are positive and within `max_side` and `max_pixels`.
7. A PNG passes the SDK's structure scan and transparency rules (see [PNG input](#png-input)).

Then the pixels are decoded, and data that fails to decode is rejected. For PNG this is reliable; for lossy JPEG and WebP, corruption detection is best-effort, and some damaged payloads decode without error into a damaged rendition. When the media input's `image_size` is known, it must equal the size of the result.

### PNG input

Pillow tolerates some malformed PNG structure, mostly after the image data, so the SDK scans every PNG first. The scan reads only chunk headers, from the signature to the first IEND, in one pass: it never decompresses image data and copies no chunk body, so it needs constant extra memory and time linear in the upload's size, which `max_bytes` bounds. It rejects, as `image_decode_failed`:

- a truncated chunk, a chunk length above 2^31 - 1 or past the end of the data, and data that ends before IEND;
- a chunk type that is not four ASCII letters;
- an IHDR that is not first, appears twice, has a length other than 13 or has a bad checksum, and a bad checksum in PLTE or tRNS;
- an IEND with a non-zero length (anything after an empty IEND is ignored, and the IEND checksum is not checked);
- no IDAT;
- a PLTE that appears twice, comes after tRNS or the image data, has a length that is zero, not a multiple of 3 or more than 256 entries, appears in a greyscale image (colour types 0 and 4) or an invalid colour type, and a palette image (colour type 3) without PLTE or with more entries than its bit depth can index. A truecolour image (colour types 2 and 6) may carry a suggested palette of 1 to 256 entries;
- a tRNS that appears twice, comes after the image data or is longer than 256 bytes.

PNG transparency (tRNS) is accepted only in the forms that Pillow 13.0.0 was verified to apply pixel-correctly: greyscale at bit depth 1 (key 0 or 1) and 8 (key up to 255), 8-bit RGB (each key sample up to 255), and palette images at bit depths 1, 2, 4 and 8 (tRNS after PLTE, no longer than the palette). Every other form, such as greyscale at bit depths 2, 4 and 16, 16-bit RGB, or tRNS in a greyscale-with-alpha or RGBA image, is `image_decode_failed`, because Pillow would ignore or misapply it. The allow-list must be verified again whenever the supported Pillow range changes.

Pillow 13.0.0 clips 16-bit greyscale samples to 255 when it converts them, instead of scaling them, and reduces 16-bit RGB samples to their high byte, so a 16-bit PNG can lose tonal detail in its rendition. This is a known limitation; the SDK applies no color management.

### Rendition policy

Every rendition follows the policy `oriented-png-rgb-white-v1`:

1. The EXIF orientation is applied. All eight values are supported, and 5 to 8 swap the width and the height. A missing, invalid or unreadable orientation counts as 1 (no change). The value used is recorded as `exif_orientation`.
2. An image with transparency (an alpha channel, a transparent palette entry or a transparent color) is converted to RGBA and composited over opaque white, `(255, 255, 255)`. Any other image is converted to RGB. `alpha_composited` is true only when at least one pixel had alpha below 255; an image whose pixels are all opaque, such as an RGBA image with a fully opaque alpha channel or a palette image whose transparent entry no pixel uses, gives `false`. The pixels are the same either way.
3. A new image is built from the raw RGB pixels, so no EXIF (including GPS), XMP, ICC profile, PNG text or comment, palette or other metadata is carried over.
4. It is saved as an 8-bit RGB PNG with only the IHDR, IDAT and IEND chunks.

The image is never resized, and no color management or other correction is applied; a CMYK JPEG, for example, is converted to RGB without its color profile. The same upload always gives the same PNG bytes for the same Pillow and zlib versions.

The result is a `PreparedImage`: `data` holds the PNG bytes and `rendition` holds the `ImageRendition`, with the media input's `id` as `media_id`, the SHA-256 of exactly those bytes (never the upload's digest), the oriented size, the orientation, `alpha_composited` and the policy. Like `ProviderImage`, a `PreparedImage` never shows its bytes in `repr` or serialized output; store the rendition, not the image.

### Errors

Every rejection raises `IntelligenceError`, which derives from `ShapeIn3DError`. Branch on its `code`, an `IntelligenceErrorCode`. The message is fixed text for the code and never contains image bytes, file names, metadata or digests, and the error has neither a cause nor a context, so no Pillow exception travels with it. Arguments of the wrong type, such as `data` that is not `bytes`, raise `TypeError`.

| Code | Meaning |
|---|---|
| `image_support_unavailable` | Pillow is missing, is not a final release in `>=13.0.0,<14.0.0` (pre-releases, development releases and non-canonical version strings are rejected), or lacks what the image needs: the JPEG decoder for JPEG, the zlib decoder for PNG or the WebP module for WebP, and, for every format, the zlib encoder for the PNG output. Capabilities the format does not need are not checked. Install `shapein3d-sdk[images]`. |
| `image_settings_unsafe` | `PIL.ImageFile.LOAD_TRUNCATED_IMAGES` is enabled, which makes Pillow accept truncated files silently, or `PIL.Image.MAX_IMAGE_PIXELS` is neither `None` nor a plain `int` of at least 1 (floats, booleans, `int` subclasses, zero, negative numbers and other types are invalid). Preparation refuses to run; the SDK does not change either setting for you. Both are read once at the start of each call, and another thread can change them while an image is being decoded: the SDK provides no isolation between threads. |
| `image_unverified` | The media input has no `media_type`, `byte_size` or `sha256`. |
| `image_integrity_mismatch` | The bytes do not match the media input's `byte_size`, `sha256` or known `image_size`. |
| `image_too_large` | A byte, side or pixel limit is exceeded, or Pillow reports a decompression bomb. |
| `unsupported_image_format` | `media_type` is not JPEG, PNG or WebP. |
| `image_format_mismatch` | The image is one supported format but `media_type` names another. |
| `image_multi_frame` | The image has more than one frame. |
| `image_decode_failed` | The data is corrupt or truncated (detection is best-effort for lossy JPEG and WebP), it is not JPEG, PNG or WebP, for example a GIF declared as `image/png`, or it is a PNG that the structure scan or the transparency rules reject (see [PNG input](#png-input)). |

#### Pillow's global settings and warnings

The SDK reads `Image.MAX_IMAGE_PIXELS` and `ImageFile.LOAD_TRUNCATED_IMAGES` but never changes them, never changes `warnings.filters`, and installs no warning handler. Any image with more pixels than a valid `MAX_IMAGE_PIXELS` is `image_too_large`, whatever your warning filters are: the SDK builds Pillow's plugin directly instead of calling `Image.open`, so Pillow's `DecompressionBombWarning`, whose effect would depend on the filters, is never emitted. `None` disables only Pillow's threshold; the SDK's limits still apply. An invalid value is `image_settings_unsafe`.

Pillow may still emit other `UserWarning`s while it reads an image, for example about malformed EXIF or TIFF metadata, a malformed multi-picture JPEG, an APNG, or a WebP module that cannot be loaded. They go through your application's warning filters like any other warning; the SDK does not suppress or change them.

### ImagePreparer

`ImagePreparer` is a synchronous structural protocol, `prepare(self, media: ImageInput, data: bytes, /) -> PreparedImage`, with no other methods. An application can supply its own implementation, for example one that runs `prepare_image()` in an isolated worker process and returns the result. The SDK provides no worker, subprocess or queue infrastructure.

### Reading and verifying media

The SDK never reads your storage. Your application stores the upload's bytes when ingestion returns the `ImageInput`, and supplies a `MediaReader` that can fetch them again. `shapein3d.intelligence.MediaReader` is a synchronous structural protocol, `read(self, media: ImageInput, max_bytes: int, /) -> bytes`, with both arguments positional-only. `isinstance(x, MediaReader)` sees only attributes defined statically on the class or instance, not attributes provided through `__getattr__`, and a `Mock` does not satisfy it. `read_verified_media` therefore does not use `isinstance`: it accepts any object whose `read` attribute is callable, including `Mock`, `MagicMock` and readers that provide `read` through `__getattr__`.

`read()` returns the stored bytes, at most `max_bytes + 1` of them. The SDK passes its configured limit (`ImageLimits.max_bytes`) as `max_bytes`, and your reader adds the `+ 1` when it asks storage for the bytes, so that an object longer than the limit is seen as longer without being read in full. The reader receives a revalidated `ImageInput`: equal to the input, but not necessarily the same object, so it must not rely on object identity (use `media.id`). The SDK never opens or closes a stream and provides no storage implementation. A reader that is shared across worker threads must be thread-safe; the SDK keeps no state.

`read_verified_media(media, reader, /, *, limits=None)` calls the reader once and verifies the result, so that nothing is decoded before the bytes are known to be the upload the media input describes. It returns the original bytes unchanged. In order:

1. Arguments of the wrong type raise `TypeError`.
2. A media input without `byte_size` or `sha256` is `image_unverified`. The reader is not called.
3. The reader is called as `reader.read(media, limits.max_bytes)`. Whatever it raises propagates unchanged.
4. A result that is not exactly `bytes` raises `TypeError`.
5. A result longer than `limits.max_bytes` is `image_too_large`, before the bytes are hashed. A result of `max_bytes + 1` bytes is rejected even when `byte_size` and `sha256` describe it.
6. A length other than `byte_size`, or a SHA-256 other than `sha256`, is `image_integrity_mismatch`. The digest is that of the original upload; it is unrelated to the SHA-256 of a rendition.

```python
from shapein3d.intelligence import prepare_image, read_verified_media


class StoredMedia:                      # your application's MediaReader
    def read(self, media, max_bytes, /):
        return storage.read(media.id, limit=max_bytes + 1)


prepared = prepare_image(media, read_verified_media(media, StoredMedia()))
```

`MediaReader` is a protocol that your application implements; the SDK defines no storage and raises nothing from it. `read_verified_media()` raises `IntelligenceError` (`image_unverified`, `image_too_large` or `image_integrity_mismatch`) for media and byte problems, raises `TypeError` for arguments of the wrong type or a result that is not `bytes`, and lets whatever your reader raises propagate unchanged. `prepare_image()` raises its own codes, as documented under [Errors](#errors). No new codes were added, and the messages are the existing fixed texts.

Current implementation decisions. The architecture (Task 005A, Revision 3) does not specify these; they are choices of this implementation:

- The function is named `read_verified_media` and has the signature above.
- The SDK passes `limits.max_bytes`, not `max_bytes + 1`, and the application's reader adds the `+ 1`.
- Every result longer than `limits.max_bytes` is rejected, which includes the `max_bytes + 1` result.
- The existing codes `image_unverified`, `image_too_large` and `image_integrity_mismatch` are reused.
- The reader is validated by looking up a callable `read` attribute, not with `isinstance(reader, MediaReader)`, so test doubles and dynamic readers are accepted.
- Exceptions raised by the reader are not wrapped or translated.
- A result that is not `bytes` is a `TypeError`; it is not read or closed.
- Unverifiable media is rejected before the reader is called.
- The size check happens before hashing here, and `prepare_image` still repeats its own checks.
- `media_type` and `image_size` are not checked by `read_verified_media`; `prepare_image` checks them.

### Normalizing provider output

`shapein3d.intelligence.normalize_detection_response(response, task, policy, media, rendition, /, *, workflow_name, workflow_version)` turns a provider's `DetectionResponse` into SDK records. It is synchronous, provider-neutral and has no clock, storage or network access. It returns a frozen `NormalizedDetections` with the tuples `targets`, `detections`, `candidates` and `review_requests`, and one detection `operation`. Your application adds them to an `AnalysisResult`, which then checks rules A10 to A14.

- **Validation.** The response is validated again with `validate_detection_response`, including the limits of the task. Any problem rejects the whole response with `ProviderCallError(invalid_provider_response)`, with a fixed message and no cause or context. No partial records are returned, and nothing is dropped, clamped, repaired, rounded or rescaled. Zero detections is valid and gives an operation with no outputs.
- **Boxes.** A provider box holds fractions of the oriented rendition. The SDK box is `x_norm * W` and `y_norm * H`, with W and H the rendition's width and height in pixels. A coordinate outside 0 to 1 or a box without positive size is rejected, and so is a box that float arithmetic collapses.
- **Records.** Each provider detection gives one `Target` (labelled with its first label), one `Detection` and one `Candidate` per label with ranks from 1. Record ids are always new `uuid4` values. Provider output never decides an id, a status or a link.
- **Confidence policy.** The rule is the one for exactly the response's provider, model name and model version (`None` matches only `None`; no wildcard, range or fallback). Scores are compared as reported, without rounding. A detection gets one review request with its detection reasons: `missing_detection_confidence`, `low_detection_confidence` (below `min_detection_confidence`), `missing_location` and `no_confidence_policy`. A target gets one review request, with all its candidates as subjects, for its identity reasons: `missing_identity_confidence`, `low_identity_confidence` (the first candidate below `min_identity_confidence`), `ambiguous_candidates` and `no_confidence_policy`. Missing-value reasons and `missing_location` apply even when no rule matches. Threshold and margin tests are skipped then.
- **Operation.** It records the SDK as producer, the provider and model the response reports, the media id, the output ids, the rendition, the task digest from `compute_task_sha256`, and the matching `ConfidenceRule` or `None`. Its timestamps are `None`; recording times is the caller's job.

Current implementation decisions. The architecture (Task 005A, Revision 3) does not specify these; they are choices of this implementation:

- `workflow_name` and `workflow_version` are required, because the task digest needs them and no default exists. The detection workflow in `WorkflowCheckpoint` is `"detection"`, version 1.
- With no matching rule, every detection and every target gets a `no_confidence_policy` request.
- Ambiguity compares the rank 1 and rank 2 scores only. The difference is computed exactly from the decimal form of the scores, so 0.9 minus 0.8 is 0.1 and is not below a margin of 0.1. A second score above the first counts as ambiguous. Two or more candidates are needed, and a missing score in either of the top two is ambiguous.
- Reasons are listed in the order of the `ReviewReason` enum.
- The SDK producer version is written in the module and a test keeps it equal to `shapein3d.__version__`, because `intelligence` may not import the root package.
### Detecting objects in one image

`shapein3d.intelligence.detect_image()` runs the whole single-image pipeline in one synchronous call and returns a validated `AnalysisResult`:

```python
from shapein3d.intelligence import detect_image

result = detect_image(
    media,
    task,
    detector=my_detector,
    reader=StoredMedia(),
    confidence_policy=policy,
)
```

The full signature is `detect_image(media, task, *, detector, reader, confidence_policy, image_preparer=None, image_limits=None, clock=<current UTC time>)`. Everything after `task` is keyword-only.

The steps, in order:

1. `read_verified_media(media, reader, limits=image_limits)` reads the original bytes and checks their size and SHA-256.
2. The image is prepared by `image_preparer.prepare(media, data)` when you give one, otherwise by `prepare_image(media, data, limits=image_limits)`. A custom preparer's result is validated again, must belong to `media`, and is then checked before the clock is read or the provider is called: its width and height must be within `max_side` and its pixel count within `max_pixels` (`image_too_large`), and a known `media.image_size` must equal its size (`image_integrity_mismatch`). `max_bytes` limits the stored upload, which step 1 checks. It is not applied to the rendition's PNG, and `prepare_image` does not apply it there either.
3. A `DetectionRequest` is built from the prepared PNG and `task.instructions`. The provider receives nothing else: no media id, file name, URL or digest. The label vocabulary and `max_detections` are not sent, only checked against the response, so mention them in the instructions if the model should know them.
4. The clock is read, the detector is called once through `call_detector`, and the clock is read again.
5. `normalize_detection_response` creates the records and review requests, with the workflow name `"detection"` and version 1.
6. The operation gets the two clock readings, and the `AnalysisResult` (the input image, the records and the operation) is built and checked against rules A1 to A14.

A response with no detections gives a valid result with the operation only. Nothing is returned unless every step succeeded. The task, media, policy and response are not changed, the provider is called at most once, and a failed call is never retried.

**Clock.** `clock` takes no argument and returns a timezone-aware `datetime`. It is read exactly twice, only around the provider call, so `started_at` and `completed_at` do not include reading or preparing the image. A value that is not a `datetime` raises `TypeError`. A naive value, or a second reading earlier than the first, raises `ValueError`. No time zone is ever assigned. The first reading is checked before the provider is called, so a bad clock costs no provider call. Equal readings are accepted. Anything the clock itself raises propagates unchanged. Tests can pass a function that returns fixed values.

**Errors.** Each error keeps the meaning it has where it is raised:

| Error | When |
|---|---|
| `IntelligenceError` | Media verification or image preparation failed, as documented above. For a custom preparer: `image_too_large` when its rendition breaks `max_side` or `max_pixels`, and `image_integrity_mismatch` when a known `media.image_size` differs from its size. |
| `ProviderCallError(provider_failed)` | The detector raised an `Exception`. The original is `__cause__`. A `ProviderCallError` raised by the detector passes through unchanged. |
| `ProviderCallError(invalid_provider_response)` | The response is not valid, breaks a limit of the task, or has a box that cannot be converted. It has no cause and no context. |
| `TypeError` | An argument has the wrong type, a custom preparer does not return a `PreparedImage`, or the clock returns something that is not a `datetime`. |
| `ValueError` | The clock returns a naive `datetime` or goes backwards, or the prepared image was not made from `media`. |
| `pydantic.ValidationError` | `task` or `confidence_policy` is not valid, or the assembled result breaks an `AnalysisResult` rule. |

`KeyboardInterrupt`, `SystemExit` and other `BaseException` that is not an `Exception` are never caught. Arguments are checked before any media is read.

Current implementation decisions. The architecture (Task 005A, Revision 3) does not specify these; they are choices of this implementation:

- The function is named `detect_image` and has the signature above, with a keyword-only `clock` that defaults to the current UTC time.
- The workflow identity is fixed at `"detection"`, version 1.
- Both clock readings are taken only around the provider call. The first is checked before the call.
- `AnalysisResult.producer` is left as `None`. The SDK appears as the operation's producer.
- `image_limits` configures the byte read and the image checks (the defaults when None). The default preparer applies them itself. For a custom preparer, `detect_image` checks `max_side` and `max_pixels` against the rendition's size and the known media size, but does not pass the limits to the preparer. `max_bytes` is not applied to the rendition.

### Security limits

- **Decoding happens in this process.** The limits, the format allowlist, the integrity checks and a current Pillow reduce the risk of a malicious image, but they do not isolate your process from a vulnerability in a native image decoder. Pillow's security guidance recommends decoding untrusted images in a sandboxed process; that is your application's responsibility, through `ImagePreparer`.
- **Memory.** These are conservative estimates, not measurements. At the default 40,000,000 pixels, one decoded RGB copy is 40,000,000 x 3 bytes (about 114 MiB) and one RGBA copy is 40,000,000 x 4 bytes (about 153 MiB); an image with transparency also needs one alpha band of about 38 MiB (40,000,000 x 1 byte). Preparation holds several such copies at once while it orients, composites and encodes the image, so peak memory is a multiple of these figures. Set `ImageLimits` and your process's memory limits to suit your workload.
- **Pillow's globals belong to your process.** The SDK reads `LOAD_TRUNCATED_IMAGES` and `MAX_IMAGE_PIXELS` once per call and refuses to run when either is unsafe, and it changes no Pillow setting.

## Detection workflow

`shapein3d.workflows.DetectionWorkflow` runs detection for one image and then keeps the saved state moving while people review the result. It joins two functions that are described above and adds no logic of its own: `start()` calls [`detect_image()`](#detecting-objects-in-one-image) once and wraps the result in a `WorkflowCheckpoint`, and `resume()` calls [`apply_reviews()`](#checkpoints). It is synchronous. It keeps no state between calls, and it stores nothing.

### End-to-end example

```python
from shapein3d.contracts import (
    AnalysisTask,
    ConfidencePolicy,
    ConfidenceRule,
    Review,
    WorkflowCheckpoint,
    effective_identity,
)
from shapein3d.intelligence import ImageLimits
from shapein3d.workflows import DetectionWorkflow


# 1. Your application reads its own stored media. The SDK has no storage.
class StoredMedia:
    def read(self, media, max_bytes, /):
        return storage.read(media.id, limit=max_bytes + 1)


# 2. The rules that decide when a person is asked to review.
policy = ConfidencePolicy(
    rules=(
        ConfidenceRule(
            provider="acme",
            model_name="vision-1",
            model_version="2",
            min_detection_confidence=0.5,
            min_identity_confidence=0.5,
            ambiguity_margin=0.1,
        ),
    )
)

# 3. Configure the workflow. my_detector is your adapter (an ObjectDetector).
workflow = DetectionWorkflow(
    detector=my_detector,
    reader=StoredMedia(),
    confidence_policy=policy,
    image_limits=ImageLimits(max_pixels=20_000_000),
)

# 4. Detect objects in one image. This is the only provider call.
task = AnalysisTask(
    instructions="Find the bolts and nuts.",
    label_vocabulary=("bolt", "nut"),
    max_detections=20,
)
checkpoint = workflow.start(media, task)  # media is the ImageInput from ingestion

# 5. Save the checkpoint in your own storage.
database.insert(checkpoint.id, checkpoint.sequence, checkpoint.model_dump_json())

# --- later, perhaps in another process ---

# 6. Load it again and see what a person still has to answer.
loaded = WorkflowCheckpoint.model_validate_json(database.read(checkpoint.id))
for request in loaded.pending_review_requests:
    print(request.id, request.target_id, request.subject_ids, [reason.value for reason in request.reasons])

# 7. Build the person's answers and apply them. This never calls the provider.
request = loaded.pending_review_requests[0]
reviews = [
    Review(subject_id=subject_id, request_id=request.id, decision="confirmed", reviewer="user-17")
    for subject_id in request.subject_ids[:1]
]
updated = DetectionWorkflow.resume(loaded, reviews)

# 8. Save it only if nobody else saved first (compare-and-swap on the sequence).
saved = database.update_if_sequence(updated.id, expected=loaded.sequence, sequence=updated.sequence, text=updated.model_dump_json())

# 9. Ask what each target is now.
for target in updated.analysis.targets:
    identity = effective_identity(updated.analysis, target.id)
    print(target.label, identity.status.value, identity.label)
```

`media` is an `ImageInput` from [ingestion](#ingestion). `storage`, `database` and `my_detector` stand for your application's own objects. The SDK provides none of them. Step 7 confirms the first subject of the first pending request. A real application builds its reviews from what the person decided.

### start()

`DetectionWorkflow(detector=..., reader=..., confidence_policy=..., image_limits=None, image_preparer=None, clock=None)` takes only keywords and checks their types. `image_limits`, `image_preparer` and `clock` are passed to `detect_image()`, and `None` uses its defaults. The workflow holds no credentials: whatever your detector needs, it holds itself.

`start(media, task)` accepts one `ImageInput` and one `AnalysisTask`, calls `detect_image()` exactly once, and returns a `WorkflowCheckpoint` with these values:

- `schema_version` 1, a new `id`, `workflow_name` `"detection"`, `workflow_version` 1 and `sequence` 0.
- The task and confidence policy that were used, and the `AnalysisResult` of the detection with its one detection operation.
- One `detect` step that names that operation.
- `status` `awaiting_review` when a review request is pending, and `completed` when none is. A response with no detections is valid and gives a `completed` checkpoint without targets, candidates or review requests. Nothing is invented.

Any failure raises and returns no checkpoint, and the workflow is not changed. The errors are those of `detect_image()`: `IntelligenceError` for media and image problems, `ProviderCallError` (`provider_failed` or `invalid_provider_response`) for the provider, `TypeError` for arguments of the wrong type, and `ValueError` for a bad clock. A provider call is never retried, and a failed `start()` is repeated only by you calling it again.

### resume()

`DetectionWorkflow.resume(checkpoint, reviews, replacements=())` is a static method that returns `apply_reviews(checkpoint, reviews, replacements=replacements)`. It never calls the detector, never reads media and never prepares an image. All the rules of [`apply_reviews()`](#checkpoints) apply: batches are atomic, replays are skipped, a batch that changes nothing returns the same checkpoint object, history is append-only, and an incompatible checkpoint raises `CheckpointError(checkpoint_incompatible)`.

### Who owns what

- **One image per `start()` call.** There are no multi-image or video workflows.
- **Provider calls happen only in `start()`.** `resume()` never calls a provider.
- **Your application owns storage.** The SDK does not store, load or delete media or checkpoints. A checkpoint holds only validated contracts, never the detector, reader, preparer, clock, credentials or media bytes.
- **Concurrent updates.** Use `sequence` as a compare-and-swap value in your own storage, as in step 8: save only if the stored checkpoint still has the sequence you started from, otherwise load the newer one and apply the reviews again.
- **Checkpoints are not authenticated.** Validation shows that a document is well formed and consistent, not who wrote it. Protect stored checkpoints that an attacker could change, for example with an HMAC that you verify before loading.
- **Pillow is optional.** Importing `shapein3d` and `shapein3d.workflows` never needs it. The default image preparation needs the `images` extra (see [Installation](#installation)). Without Pillow, pass your own `image_preparer`. Its result is still validated: its rendition must belong to the media, fit the image limits and match a known image size.
## Checkpoints

`shapein3d.checkpoints.apply_reviews()` records people's answers to review requests. It takes a `WorkflowCheckpoint`, a batch of `Review` records and, when a review corrects a record, the replacement `Candidate` or `Detection`, and returns the next checkpoint. It is synchronous and has no clock, storage, network or provider access. Your application stores the checkpoint.

```python
from shapein3d.checkpoints import CheckpointError, apply_reviews

try:
    updated = apply_reviews(checkpoint, reviews, replacements=replacements)
except CheckpointError as error:
    log.info("review batch rejected: %s", error.code)
```

The signature is `apply_reviews(checkpoint, reviews, *, replacements=())`. `reviews` and `replacements` can be any iterable of records. A single record, text or a mapping raises `TypeError`, because a Pydantic model would otherwise be read as its fields. The checkpoint must be a `detection` workflow, version 1. Any other workflow name or version raises `CheckpointError(checkpoint_incompatible)`, and the checkpoint is never migrated. A checkpoint that is not valid, for example one changed with `model_copy(update=...)`, raises Pydantic's `ValidationError`.

### Atomic batches

A batch is all or nothing. The next state is built from new immutable tuples, the whole `AnalysisResult` (rules A1 to A14) and `WorkflowCheckpoint` are validated, and only then is the result returned. A failure raises and returns nothing: the checkpoint you passed in is unchanged, no partial record or operation exists, and the sequence is not increased.

### Idempotency and conflicts

- A review whose id is already recorded and whose content is identical is skipped. Content means every field of the review and, when it names a replacement, the replacement record, which must be supplied again and must equal the recorded one. A replay that omits the replacement raises `invalid_review_batch`.
- The same id with other content, or a replacement with the id of a recorded record but other content, raises `review_conflict`.
- A review with a new id that answers a `(request_id, subject_id)` pair already answered, by a recorded review or by another review of the batch, raises `request_already_resolved`. Reviews without a `request_id` answer no request and are not in this conflict.
- A batch in which every review is skipped, including an empty batch, is a no-op. The checkpoint you passed is returned itself, with the same sequence, status and steps, and no operation is created.

### Replacements

Every replacement a review names in `replacement_id` must be supplied, and every supplied replacement must be named by exactly one review. A replacement that is missing, unused, named twice or supplied twice raises `invalid_review_batch`. Its record type, target and media, the rule that only a rejection may have one, and the rule that a person's candidate has no rank and no confidence are checked by `AnalysisResult` (A10, A13 and A14), so a breach also raises `invalid_review_batch`. A batch that would leave a target with two selected candidates raises `identity_conflict`; when it also breaks other rules, `identity_conflict` is reported.

### Append-only history

A changed batch adds exactly one `review` operation, however many reviews it holds. Its inputs are the subject of each applied review and its request, each once, and nothing else. Its outputs are the applied reviews and their replacements. It has no provider, model, task digest, confidence rule, rendition or timestamps, and its producer is `shapein3d.checkpoints.apply_reviews` without a version.

New reviews are appended to `analysis.reviews` in batch order, which decides the latest review of a record. Replacements are appended to `candidates` or `detections`. Every existing record, tuple prefix, the detection operation and the `detect` step stay as they were. `sequence` increases by exactly one, a `review` step naming the new operation is appended to `completed_steps`, and `status` is `completed` when no review request is pending and `awaiting_review` otherwise.

### Errors

| Code | When |
|---|---|
| `checkpoint_incompatible` | The workflow name or version is not `detection` version 1. |
| `review_conflict` | A review or replacement has the id of a recorded record, or of an earlier record in the batch, but other content. |
| `request_already_resolved` | A review with a new id answers a request and subject that are already answered. |
| `identity_conflict` | The batch would leave a target with more than one selected candidate. |
| `invalid_review_batch` | Any other failure: a replacement that is missing, unused or shared, or a break of rules A1 to A14 such as an unknown subject, a request that does not list the subject, or a replacement of the wrong type, target or media. |

`CheckpointError` has a fixed message for each code, no cause and no context, so it never repeats identifiers, reviewer names or labels.

### Concurrent reviewers

The function cannot see other writers. When several people can review the same run, use `sequence` as a compare-and-swap value in your own storage: read the checkpoint, apply the batch, and save the result only if the stored checkpoint still has the sequence you started from. If it has moved on, load the newer checkpoint and apply the batch again. Replaying the same reviews is safe, because reviews already recorded are skipped and a review for an already answered request is reported as `request_already_resolved`.

Current implementation decisions. The architecture (Task 005A, Revision 3) does not specify these; they are choices of this implementation:

- `CheckpointError` and `CheckpointErrorCode` are defined in `shapein3d.checkpoints`, and `invalid_review_batch` is the one code added beyond the four named for conflicts, for every other failure.
- A replay of a review that names a replacement must supply the replacement again, so that the whole content can be compared.
- The review operation has no timestamps, because the function takes no clock.
- The producer name is the one the contract fixtures use, without a version, because `checkpoints` may not import the root package.
- `DetectionWorkflow.resume()` calls this function. See [Detection workflow](#detection-workflow).

## Assets and versioning

`shapein3d.contracts`, `shapein3d.assets` and `shapein3d.versioning` provide contracts and pure functions for identifying assets and recording their revisions. They hold no files and store nothing: there is no persistence, filesystem access, network access or async code. An application that stores assets supplies its own storage and reads bytes through a callback.

### Three identities

- **Asset identity.** `asset_id` is a required UUID. It names the logical asset and never a file name or path.
- **Revision identity.** `AssetRevision.id` is a UUID that names one revision of an asset.
- **Content identity.** `ContentDigest(algorithm="sha256", value=...)` holds 64 lowercase hex characters. `compute_content_digest(data)` in `shapein3d.assets` computes it.

### Contracts

- `AssetKind` has two values, `source` and `generated`.
- `ContentDigest`, `AssetRef` (a reference to another asset) and `AssetMetadata` (`asset_id`, `kind`, `media_type`, `byte_size` of at least 0, and `digest`).
- `AssetRevision` describes one revision: its asset, kind, media type, content size and digest, `sequence`, `parent_revision_id`, `derived_from` (references to other assets, with no duplicates), `operation_id`, `producer`, `change_summary` and `created_at`. A `generated` revision requires `operation_id`. A `source` revision forbids it. `operation_id` is an opaque UUID of the `Operation` that produced the revision; the SDK does not check that the operation exists. `OperationKind` and `AnalysisResult` are unchanged, so every existing schema version 1 document stays valid.
- `AssetHistory` holds the revisions of one asset in order. Revision `i` has `sequence` `i` and names revision `i-1` as its parent. Revision ids and `operation_id` values are unique within a history, and `kind` does not change within a history. `media_type` and content may change.
- `compute_revision_sha256(revision)` returns a canonical digest of a revision. It hashes JSON with a `digest_version` of 1, sorted keys and compact separators, and it sorts `derived_from`. It leaves out `id`, `producer`, `change_summary` and `created_at`, so two revisions with the same content, lineage and sequence have the same digest. A golden vector in the tests pins the form.

### Functions

- `read_verified_asset(metadata, reader, /, *, max_bytes=None)` calls `reader(metadata, byte_size)` and returns the bytes only if their length and SHA-256 digest match the metadata. A mismatch raises `AssetError` with code `asset_integrity_mismatch`. If `byte_size` is above `max_bytes`, it raises `asset_too_large` before the reader is called.
- `append_revisions(history, revisions, *, expected_sequence=None)` returns a new `AssetHistory` with the revisions appended. History is append-only: the function never changes or removes a revision. Errors are raised as `VersioningError` and are checked in this order:
  1. A revision that fails validation raises `invalid_revision_batch`.
  2. A revision with an id already in the history but different content raises `revision_conflict`.
  3. If there are new revisions and `expected_sequence` differs from the history length, the function raises `sequence_conflict` (compare-and-swap).
  4. A revision for another asset raises `invalid_revision_batch`.
  5. A revision whose sequence is already held raises `stale_revision`.
  6. A skipped sequence raises `sequence_conflict`.
  7. Any other `AssetHistory` violation raises `invalid_revision_batch`.

  A replay of revisions that are already present is skipped. If every revision is skipped, the same history object is returned, even when `expected_sequence` is stale.

Error messages have fixed text and carry no cause or context.

### Limitations

- Nothing persists assets or histories, and nothing produces them yet. `ShapeIn3DConfig.storage_dir` is unchanged and no asset function uses it.
- A cycle in `derived_from` across several assets cannot be seen from one history, so it is not checked.
- `operation_id` is not checked against any `Operation`.
- There are no 3D value types and no model, mesh or CAD asset kinds.

## 3D geometry values

`shapein3d.contracts` provides the foundational 3D value contracts: `Vector3D`, `Transform3D`, `BoundingBox3D`, `GeometryRef` and `GeometryMetadata`. They are pure data with a little exact, dependency-free arithmetic. They are **not a geometry engine**: there are no solids, file loaders, Booleans, adapters or exporters, and they add no dependency (no NumPy). The mesh type and kernel protocols that build on them are in [Meshes and geometry kernels](#meshes-and-geometry-kernels). The technology evidence for later work is in `docs/architecture/ADR-001-geometry-technology-selection.md`.

### Coordinate convention

This convention is internal to the SDK. File formats and libraries use others, and adapters convert at the boundary.

| Item | Convention |
|---|---|
| Handedness | Right-handed. `X x Y = Z`. |
| Axes | +X right, +Y forward, **+Z up**. A floor plan lies in the XY plane and heights are Z values. |
| Length unit | Millimetres (`LengthUnit.MM`) are the SDK default. `BoundingBox3D` and `GeometryMetadata` carry an explicit `unit` field with **no default**, so a missing unit is an error and is never silently read as millimetres. |
| Angle unit | Radians, always. Degrees are never accepted. |
| Rotation direction | Right-hand rule: a positive angle about +Z turns +X toward +Y (counterclockwise seen from above). |
| Serialized units | `unit` is the string value of `LengthUnit` (`"mm"`, `"cm"`, `"m"`, `"in"`, `"ft"`). `Vector3D` and `Transform3D` carry no unit: their numbers are in the unit of the coordinates they belong to, and a transform's translation is in that same unit. Units are never converted implicitly. |

**2D image coordinates are a separate system** and are unchanged: origin at the top-left corner of the top-left pixel, x to the right, y downward, in pixels. There is no implicit mapping between image coordinates and the 3D frame; that needs camera or plane information (see `PlaneHomography`).

**Adapters.** Do not assume that a file or library follows this convention. glTF/GLB is right-handed with +Y up and metres. STEP files carry their own units. Libraries use their own axes. An adapter converts axes, handedness and units into this convention before it creates SDK contracts, and converts back when it writes. No adapters exist yet.

### Matrix and vector convention

- **Column vectors, transform on the left.** A point `(x, y, z)` is the homogeneous column `(x, y, z, 1)` and a direction is `(x, y, z, 0)`. `p' = M @ p`.
- **Storage.** `Transform3D.matrix` is a row-major 4x4 tuple of tuples, `matrix[row][col]`. The upper-left 3x3 block holds rotation and scale. The translation is the **last column**. The last row is exactly `(0, 0, 0, 1)`, so transforms are affine, never perspective.
- **Local to world.** A transform maps coordinates in a local frame to the parent (world) frame. `inverse()` maps world to local.
- **Composition order.** `a @ b` applies `b` **first**, then `a`: `(a @ b)(p) == a(b(p))`. `b.then(a)` is the same transform written in order of application. Scale, then rotate, then translate is `translation @ rotation @ scale`.
- **Directions.** `transform_direction` ignores the translation. It is not the right operation for surface normals under non-uniform scaling.
- **Rotation.** `Transform3D.from_axis_angle(axis, angle)` is the only rotation constructor. The axis is normalized. There are no quaternion or Euler APIs. The matrix is orthonormal to about 1e-16, not exactly. A negative scale or other reflection is valid and reverses handedness.

### Numeric rules

- All numbers are finite strict floats. NaN, infinity, booleans and numeric strings are rejected. Integers are accepted and stored as floats. `-0.0` is stored as `0.0`, so equal values serialize identically.
- Equality is exact. Compare computed values with `is_close(other, rel_tol=1e-9, abs_tol=0.0)`, which follows `math.isclose`. Give an `abs_tol` when comparing values that should be near zero, such as rotation entries.
- Composition, inversion and point or direction transformation are computed exactly from the stored floats and rounded once to the nearest float, so they do not depend on the platform. Vector sums and products use ordinary float arithmetic.
- A result too large for a float raises `OverflowError`. Nothing silently becomes infinity.
- `Transform3D` must be exactly invertible. The check uses the exact determinant, so it needs no tolerance and a tiny scale such as `1e-100` is accepted. Being invertible does not mean well conditioned; judging conditioning is the caller's job.
- Zero-vector normalization raises `ValueError`. Division by zero raises `ZeroDivisionError`.

### Vector3D, Transform3D and BoundingBox3D

`Vector3D` is one type for both points and directions, as in most geometry libraries. The distinction is made by use: `Transform3D.transform_point` and `transform_direction` differ explicitly. A separate point type was not added because it would duplicate the arithmetic API without adding any validation.

`BoundingBox3D` is a closed, axis-aligned box with an explicit unit. Its boundary belongs to it: a point on a face is contained, and boxes that only touch intersect. A degenerate box (zero size on an axis) is valid and has volume zero. Operations on two boxes require the same unit and raise `ValueError` otherwise. `transformed(transform)` transforms all eight corners exactly and rounds the new minimum down and the new maximum up, so the result always contains the transformed box. It may be one float step wider than the exact bounds, and for a rotation it is larger than the rotated box.

```python
import math

from shapein3d.contracts import BoundingBox3D, Transform3D, Vector3D

# 1. A vector.
a = Vector3D(x=1, y=2, z=3)
b = Vector3D(x=4, y=-5, z=6)
assert a + b == Vector3D(x=5, y=-3, z=9)
assert a.dot(b) == 12.0
assert Vector3D(x=3, y=4, z=12).length() == 13.0
assert Vector3D.unit_x().cross(Vector3D.unit_y()) == Vector3D.unit_z()  # right-handed

# 2. Create and compose transforms. `move @ turn` applies `turn` first.
turn = Transform3D.from_axis_angle(Vector3D.unit_z(), math.pi / 2)  # radians
move = Transform3D.from_translation(Vector3D(x=1, y=0, z=0))
turn_then_move = move @ turn
assert turn.then(move) == turn_then_move  # the same, in order of application

# 3. Transform a point. +X is turned to +Y, then moved by +1 along X.
p = turn_then_move.transform_point(Vector3D.unit_x())
assert p.is_close(Vector3D(x=1, y=1, z=0), abs_tol=1e-12)
assert turn_then_move.inverse().transform_point(p).is_close(Vector3D.unit_x(), abs_tol=1e-12)
assert turn_then_move.transform_direction(Vector3D.unit_x()).is_close(Vector3D.unit_y(), abs_tol=1e-12)

# 4. A bounding box, with an explicit unit.
box = BoundingBox3D(
    min_corner=Vector3D(x=0, y=0, z=0),
    max_corner=Vector3D(x=400, y=300, z=20),
    unit="mm",
)

# 5. Dimensions and volume (cubic millimetres here).
assert box.size == Vector3D(x=400, y=300, z=20)
assert box.center == Vector3D(x=200, y=150, z=10)
assert box.volume == 2_400_000.0
assert box.contains_point(Vector3D(x=400, y=300, z=20))  # the boundary counts

# A box moved 1 m along X. The translation is in the box's unit, millimetres.
moved = box.transformed(Transform3D.from_translation(Vector3D(x=1000, y=0, z=0)))
assert moved.min_corner == Vector3D(x=1000, y=0, z=0)
assert not moved.intersects(box)
```

### Referencing geometry

`GeometryRef` refers to an asset that holds geometry, using the identifiers M006 already defines. It is not a second identity system. `asset_id` is the logical asset identity (`AssetMetadata.asset_id`) and `revision_id` is an `AssetRevision.id`. It accepts only UUIDs, so a file path, URL or raw bytes is rejected. `revision_id` is optional: a pinned reference names exact content like `AssetRef`, and an unpinned one names the logical asset and leaves the revision to whoever resolves it. Use a pinned reference where results must be reproducible. `to_asset_ref()` and `GeometryRef.from_asset_ref()` convert between the two.

`GeometryMetadata` describes the geometry that an asset holds: `representation` (`mesh` or `solid`), `unit`, `coordinate_convention` (always `shapein3d_rh_z_up_v1`), optional `bounds`, and optional `vertex_count` and `face_count` that are allowed only for meshes. It does not repeat what `AssetMetadata` describes (media type, byte size, content digest). Asset metadata describes the stored asset; geometry metadata describes what the asset's content represents. Nothing checks that the metadata matches the content or that a reference names something that exists; only the application knows what it has stored.

```python
from uuid import uuid4

from shapein3d.contracts import (
    AssetRef,
    BoundingBox3D,
    GeometryMetadata,
    GeometryRef,
    Vector3D,
)

# 6. Reference a geometry asset by the M006 identifiers.
asset_ref = AssetRef(asset_id=uuid4(), revision_id=uuid4())
ref = GeometryRef.from_asset_ref(asset_ref)  # pinned to one revision
assert ref.pinned and ref.to_asset_ref() == asset_ref
assert not GeometryRef(asset_id=asset_ref.asset_id).pinned  # the logical asset only

metadata = GeometryMetadata(
    geometry=ref,
    representation="mesh",
    unit="mm",
    coordinate_convention="shapein3d_rh_z_up_v1",
    bounds=BoundingBox3D(
        min_corner=Vector3D(x=0, y=0, z=0), max_corner=Vector3D(x=10, y=20, z=30), unit="mm"
    ),
    vertex_count=8,
    face_count=12,
)
assert GeometryMetadata.model_validate_json(metadata.model_dump_json()) == metadata
```

## Meshes and geometry kernels

`shapein3d.geometry` defines how the SDK represents a triangle mesh and how a geometry engine (a *kernel*) plugs in. Apart from the integrity analyses and the pure-Python simplification and repair kernels (see [Mesh simplification](#mesh-simplification) and [Mesh repair](#mesh-repair)), the core of the package contains **no kernel and no geometry algorithm**: it cannot compute a mesh Boolean, write STL, OBJ, GLB or STEP, or model solids. It reads STL, OBJ and PLY bytes (see [Reading mesh files](#reading-mesh-files)). It imports no geometry library (no NumPy, Trimesh, Manifold3D or CAD library), and none is a base dependency. The SDK's optional engine kernel is described in [Mesh geometry engine adapter](#mesh-geometry-engine-adapter). The reasons are in `docs/architecture/ADR-001-geometry-technology-selection.md`.

### Mesh3D

`Mesh3D` is an immutable value made of ordinary Python tuples: `vertices` (each a `Vector3D`, also exported as `MeshVertex`), `faces` (each a `TriangleFace`), a required `unit` and a required `coordinate_convention` (`shapein3d_rh_z_up_v1`, the same identifier as `GeometryMetadata`). The unit has no default, so a missing unit is an error and is never read as millimetres, and units are never converted.

- **Indexing.** Zero-based. A `TriangleFace(v0, v1, v2)` holds three distinct, non-negative integer indices into `vertices`. Booleans are rejected.
- **Winding.** The order of the three indices is counterclockwise seen from outside the surface, so the normal `(p1 - p0) x (p2 - p0)` of the right-handed frame points out of a solid, and a closed, outward-wound mesh has positive signed volume. A mirroring transform reverses handedness, so it must also flip every face.
- **Bounds.** There is no stored bounding box that could disagree with the vertices. `Mesh3D.bounds` computes it from the vertices (`None` when there are none). `to_geometry_metadata(geometry_ref)` fills `GeometryMetadata` from the mesh.
- **Empty mesh.** A mesh with no vertices and no faces is valid, because an operation such as an intersection of disjoint solids can produce one. A single vertex is valid too.
- **Hashing and equality** compare every vertex and face, in order, and cost time proportional to the mesh size. Serialization is deterministic: declared field order, stored vertex and face order.

### Structural validation, quality validation and topology

| Level | Where | What it decides |
|---|---|---|
| Structural | `Mesh3D` construction (always) | Finite coordinates, valid indices (all below the vertex count), distinct indices per face, a unit and a convention. A mesh that fails does not exist. |
| Quality | `validate_mesh(mesh)` (optional) | A report of `empty_mesh`, `unreferenced_vertex`, `degenerate_triangle` (exactly zero area, no tolerance), `duplicate_face` and `reversed_duplicate_face`. Repeated, rotated and reversed faces are all duplicates; the reversed ones have their own code. |
| Topology | `analyze_topology(mesh)` (optional) | A description: edge, boundary-edge, non-manifold-edge and inconsistently-wound-edge counts, vertex-connected component count, and the derived `is_closed`, `is_watertight` and `is_consistently_oriented`. |

Open meshes, non-manifold edges and several parts are valid meshes, so none of them is rejected. Nothing is repaired, reordered or dropped. Topology works on vertex indices, so unwelded vertices are different vertices; a vertex where two surfaces pinch together is not detected by `analyze_topology` (`analyze_integrity` reports it as `non_manifold_vertex`; see [Geometry integrity](#geometry-integrity)). `validate_against_metadata(mesh, metadata)` reports where a `GeometryMetadata` does not describe a mesh (`representation_mismatch`, `unit_mismatch`, `bounds_mismatch`, `count_mismatch`).

### Geometry kernels

A kernel has an `info` property (`KernelInfo`: a stable `kernel_id`, an optional version and the `KernelCapability` values it declares) and one method per capability it supports. The protocols are structural and `runtime_checkable`; there is nothing to inherit or register.

| Capability | Protocol | Method | Request type |
|---|---|---|---|
| `mesh_transform` | `MeshTransformKernel` | `transform_mesh` | `MeshTransformRequest` |
| `mesh_boolean` | `MeshBooleanKernel` | `boolean_mesh` | `MeshBooleanRequest` |
| `mesh_simplification` | `MeshSimplificationKernel` | `simplify_mesh` | `MeshSimplificationRequest` |
| `mesh_repair` | `MeshRepairKernel` | `repair_mesh` | `MeshRepairRequest` (returns `MeshRepairResult`) |
| `solid_boolean`, `step_import`, `step_export` | none | none | none |

**Declared, not implemented.** A capability is a kernel's own declaration. The SDK ships three kernels: the optional `TrimeshManifoldKernel`, which declares `mesh_transform` and `mesh_boolean`, `QuadricSimplificationKernel`, which declares `mesh_simplification` only, and `DeterministicRepairKernel`, which declares `mesh_repair` only (see [Mesh repair](#mesh-repair)). The last row is *reserved* (`RESERVED_CAPABILITIES`): the names exist for future work, with no request type or protocol, so declaring one gives a kernel no callable operation.

Units: every result has the unit of its input meshes, a Boolean request requires both operands in the same unit, and a transform's translation is in the mesh's unit. Preconditions that need geometry knowledge, such as a Boolean needing closed operands, belong to the kernel. Repair is never implied: `MeshRepairRequest` lists the exact `MeshRepairAction` values to apply.

**Guarded calls.** Call a kernel through `apply_mesh_transform`, `apply_mesh_boolean`, `apply_mesh_simplification` or `apply_mesh_repair`. Each checks the declared capability, calls the kernel once (no retry), maps failures to `GeometryKernelError`, and checks the result type, unit and documented counts. It does not check that a Boolean is geometrically correct, and it never repairs a result.

| Code | When |
|---|---|
| `unsupported_operation` | The capability is not declared, or is declared without a method. |
| `invalid_geometry_input` | The kernel itself rejected the geometry (a kernel raises this). It passes through unchanged. |
| `kernel_execution_failed` | The kernel raised an unexpected `Exception`. |
| `kernel_unavailable` | The kernel raised `ImportError` (a missing optional library), or its `info` could not be read. |
| `resource_limit_exceeded` | The kernel raised `MemoryError` or `TimeoutError`. |
| `invalid_kernel_result` | The result has the wrong type or unit, breaks a documented count, or the kernel failed to build a valid mesh (`pydantic.ValidationError`). |
| `ambiguous_operation` | The kernel itself refused because the input does not determine how to carry out the operation (added in M008-T04; raised by `DeterministicRepairKernel`). It passes through unchanged. |

Messages are fixed text with no geometry in them. The original exception is kept as `__cause__`, and third-party exceptions are never the public error. `GeometryKernelError` derives from `GeometryError`.

### Writing an adapter

An adapter for a third-party library is a class with an `info` property and the methods for the capabilities it supports. It imports its library inside its constructor or methods, so importing the SDK never imports the library. It converts the request's `Mesh3D` to the library's types, calls the library, converts the result back to a `Mesh3D` in the same unit, and returns it. It raises `GeometryKernelError(invalid_geometry_input)` when it rejects the input and lets library exceptions escape for the guarded call to wrap. Its inputs and outputs are SDK contracts only. The SDK's one adapter is described in [Mesh geometry engine adapter](#mesh-geometry-engine-adapter).

```python
from shapein3d.contracts import Vector3D
from shapein3d.geometry import (
    GeometryKernelError,
    GeometryKernelErrorCode,
    KernelCapability,
    KernelInfo,
    Mesh3D,
    MeshBooleanKernel,
    MeshBooleanRequest,
    MeshRepairAction,
    MeshRepairRequest,
    TriangleFace,
    analyze_topology,
    apply_mesh_boolean,
    apply_mesh_repair,
    validate_mesh,
)


class UnionIsLeftKernel:
    """A toy kernel: it only shows the shape of an adapter and does no real geometry."""

    @property
    def info(self) -> KernelInfo:
        return KernelInfo(kernel_id="toy-kernel", capabilities=(KernelCapability.MESH_BOOLEAN,))

    def boolean_mesh(self, request: MeshBooleanRequest, /) -> Mesh3D:
        return request.left


triangle = Mesh3D(
    vertices=(Vector3D(x=0, y=0, z=0), Vector3D(x=1, y=0, z=0), Vector3D(x=0, y=1, z=0)),
    faces=(TriangleFace(v0=0, v1=1, v2=2),),
    unit="mm",
    coordinate_convention="shapein3d_rh_z_up_v1",
)
assert validate_mesh(triangle).ok  # an open mesh is valid
assert analyze_topology(triangle).boundary_edge_count == 3
assert not analyze_topology(triangle).is_watertight

kernel = UnionIsLeftKernel()
assert isinstance(kernel, MeshBooleanKernel)
request = MeshBooleanRequest(operation="union", left=triangle, right=triangle)
assert apply_mesh_boolean(kernel, request) == triangle

# A capability the kernel does not declare is reported, not guessed.
try:
    apply_mesh_repair(kernel, MeshRepairRequest(mesh=triangle, actions=(MeshRepairAction.FIX_WINDING,)))
except GeometryKernelError as error:
    assert error.code is GeometryKernelErrorCode.UNSUPPORTED_OPERATION
```

## Geometry integrity

`shapein3d.geometry` checks a mesh itself, in pure Python, so the SDK does not have to trust a geometry engine's opinion of its own output. Nothing here needs NumPy, Trimesh, Manifold3D or any other optional library, and nothing repairs, welds, reorders or drops anything. There is deliberately no single `is_valid` flag, because these are four different questions:

| Question | Where it is answered |
|---|---|
| **A. Structural validity.** Can the data be represented? | `Mesh3D` construction (finite coordinates, valid indices, unit, convention). `analyze_integrity` adds facts such as `empty_mesh` and `unreferenced_vertex`. |
| **B. Topological validity.** How do the faces connect? | `analyze_topology` and `analyze_integrity`: boundary edges, non-manifold edges, non-manifold vertices, winding, duplicate faces, components. |
| **C. Geometric validity.** What does the actual geometry look like? | `analyze_integrity`: zero-area and (optionally) thin triangles, coincident vertices, self-intersection, a closed surface that is inside out or has no volume. |
| **D. Operation readiness.** Does the mesh meet what one operation needs? | `check_operation_readiness(mesh, profile)`. |

A valid open surface is not invalid: an open boundary is reported with severity `info`, and the same open mesh is *ready* for a transform and *not ready* for a Boolean.

### Usage

```python
from shapein3d.contracts import Vector3D
from shapein3d.geometry import (
    IntegritySeverity,
    Mesh3D,
    ReadinessProfile,
    ReadinessStatus,
    TriangleFace,
    analyze_integrity,
    check_operation_readiness,
)

# A flat square made of two triangles: a valid open surface.
sheet = Mesh3D(
    vertices=(Vector3D(x=0, y=0, z=0), Vector3D(x=1, y=0, z=0), Vector3D(x=1, y=1, z=0), Vector3D(x=0, y=1, z=0)),
    faces=(TriangleFace(v0=0, v1=1, v2=2), TriangleFace(v0=0, v1=2, v2=3)),
    unit="mm",
    coordinate_convention="shapein3d_rh_z_up_v1",
)

report = analyze_integrity(sheet)
assert [issue.code.value for issue in report.issues] == ["open_boundary"]
assert report.highest_severity is IntegritySeverity.INFO  # a description, not a defect
assert report.signed_volume is None  # the volume of an open surface means nothing

assert check_operation_readiness(sheet, ReadinessProfile.MESH_TRANSFORM).status is ReadinessStatus.READY
boolean = check_operation_readiness(sheet, ReadinessProfile.MESH_BOOLEAN_OPERAND)
assert boolean.status is ReadinessStatus.NOT_READY
assert {r.requirement.value for r in boolean.violated} == {"closed_surface", "positive_volume"}
```

### Findings, levels and severities

Every finding has a stable code, the level it belongs to and a severity. `error` means the surface is not a coherent, non-self-crossing surface, `warning` means a suspicious or tolerance-based finding or one that some operations tolerate, and `info` describes a property that is not a defect. The codes of `validate_mesh` keep their spelling.

| Code | Level | Severity | `count` is |
|---|---|---|---|
| `empty_mesh` | structural | info | 1 |
| `unreferenced_vertex` | structural | info | vertices |
| `open_boundary` | topological | info | boundary edges |
| `multiple_components` | topological | info | components |
| `non_manifold_edge` | topological | error | edges used by three or more faces |
| `inconsistent_orientation` | topological | error | edges traversed the same way by both faces |
| `duplicate_face`, `reversed_duplicate_face` | topological | error | faces |
| `non_manifold_vertex` | topological | warning | vertices whose faces form several fans |
| `degenerate_triangle` | geometric | warning | faces of exactly zero area |
| `thin_triangle` | geometric | warning | faces (tolerance policy) |
| `coincident_vertices` | geometric | warning | vertices at the position of an earlier vertex |
| `near_coincident_vertices` | geometric | warning | vertices (tolerance policy) |
| `self_intersection_crossing`, `self_intersection_overlap` | geometric | error | pairs of faces |
| `self_intersection_touching` | geometric | warning | pairs of faces |
| `negative_volume` | geometric | warning | 1 (a closed mesh that is inside out) |
| `zero_volume` | geometric | warning | 1 (a closed mesh enclosing nothing) |
| `self_intersection_indeterminate`, `proximity_indeterminate` | geometric | warning | 1 (the analysis did not finish; `reason` says why) |

A non-manifold vertex, which `analyze_topology` cannot see (two cones that meet at their tips have only manifold edges), is found by `analyze_integrity` and by `non_manifold_vertices`.

### Self-intersection analysis

`analyze_self_intersections(mesh)` finds pairs of triangles that meet where they should not. It is exact: each pair is decided with rational arithmetic on the stored coordinates, behind a floating point filter whose error bound is conservative, so there is no tolerance and no rounding error to fool it. Contact is classified as:

- `crossing`: the triangles pass through each other (not coplanar, with vertices strictly on both sides of the other's plane, along a segment of positive length);
- `overlapping`: coplanar with an intersection of positive area, or the same face twice;
- `touching`: the triangles meet, but one can be moved a tiny distance to remove the contact (a vertex on a face, an edge on an edge, a coplanar edge-to-edge contact).

The rule for adjacent faces is documented and uses vertex *indices*, because the SDK never welds: faces sharing an edge are fine unless they are coplanar on the same side of it (a fold-back); faces sharing one vertex are fine unless they meet again elsewhere; a duplicate face overlaps; faces sharing nothing report any contact. Two triangles with equal coordinates but different indices are therefore reported as touching, and an unwelded triangle soup reports every contact. Triangles of exactly zero area have no plane, are skipped and are counted (`skipped_degenerate_face_count`).

Candidate pairs come from a uniform grid, so a typical mesh costs close to linear time, not quadratic. The analysis is bounded by `IntegrityLimits` (`max_faces`, `max_pair_tests`, `max_bbox_checks`, `max_grid_entries`, `max_vertex_checks`), which count work, never time, so results do not depend on the machine. When a limit is reached the result is `status="indeterminate"` with a `reason` (`face_limit`, `work_budget`, `memory_budget` or `numeric_range`), its counts are lower bounds, and `is_verified_crossing_free` is false: an analysis that did not finish never reports "no intersections". It is pure Python, and costs about 5 to 10 microseconds per candidate pair for adjacent faces. A closed sphere of 20,000 faces took about 0.9 seconds and a flat sheet of 50,000 faces about 2.8 seconds on the development laptop (see [Performance and benchmarks](#performance-and-benchmarks)). The defaults (100,000 faces, 500,000 pairs) bound a run to well under a minute.

Limitations: it examines one mesh at a time, with no tolerance, so two surfaces that miss each other by one float spacing are not reported (they are separate), and it does not judge whether a touching contact is acceptable for your purpose. Whether the *solid* is acceptable depends on the operation: touching is reported as a warning and does not make a mesh unready for a Boolean.

### Performance and benchmarks

The self-intersection analysis is pure Python, and M008-T02 made it about 3.7 to 5.6 times faster on ordinary meshes (up to 11 times on meshes full of crossing triangles) without changing any result. Candidates come from a uniform grid. A typical face is stored in one to eight cells, a pair is tested in exactly one cell and no list of candidate pairs is kept. Faces that share a vertex or an edge, which are nearly all the candidates in a surface mesh, are dismissed with one or two plane tests; flat regions are decided from two-dimensional wedges; the exact fallback uses plain integers; and a crossing is told from a touch with integer fractions instead of rational objects. Nothing was approximated: the optimized predicates are compared in the tests with a frozen copy of the M008-T01 code and with an independent rational reference, and the grid is compared with an exhaustive search over every pair.

Reproduce the numbers with the benchmark script, which is not part of the unit tests and generates every mesh in pure Python from fixed parameters and fixed seeds (UV spheres, flat sheets, a rough height field, many separate spheres, a very uneven distribution, concentric shells, one huge triangle over a sheet, and two adversarial cases):

```powershell
.\.venv\Scripts\python.exe packages\shapein3d-sdk\benchmarks\geometry_integrity_benchmark.py --sizes 1000,5000,10000,20000,50000 --repeat 3
.\.venv\Scripts\python.exe packages\shapein3d-sdk\benchmarks\geometry_integrity_benchmark.py --sizes 5000,20000 --cases sphere,sheet,nested --memory --predicates
```

For every case it prints the faces, whether the analysis completed, the candidate pairs, the box comparisons, the grid entries, the crossing, overlapping and touching counts and the time; `--memory` adds the peak Python memory of the analysis (`tracemalloc`) and `--predicates` counts the exact predicate calls. To measure another version, put its `src` directory first on `PYTHONPATH`.

Measured on one Windows 11 laptop (Intel64 Family 6 Model 154) with CPython 3.12.10. The M008-T01 code (commit `bd80e39`) and the new code were run alternately in the same session, best of three runs (two for the largest meshes), because the speed of this machine varied by as much as a factor of two or three between runs. Treat the times as indicative, not as promises; the counts are exact.

| Mesh | Faces | Candidate pairs | M008-T01 | Now | Speed-up |
|---|---|---|---|---|---|
| UV sphere | 19,880 | 163,711 | 3.46 s | 0.88 s | 3.9x |
| UV sphere | 49,728 | 421,497 | 7.00 s | 1.78 s | 3.9x |
| Flat sheet | 20,000 | 167,608 | 8.63 s | 1.54 s | 5.6x |
| Flat sheet | 49,928 | 420,604 | 14.87 s | 2.77 s | 5.4x |
| Rough surface | 20,000 | 133,241 | 2.67 s | 0.64 s | 4.2x |
| Separate spheres | 42,840 | 317,275 | 6.83 s | 1.71 s | 4.0x |
| Concentric shells | 19,536 | 385,229 | 7.56 s | 1.70 s | 4.5x |
| Concentric shells | 49,632 | 2,129,034 | 37.03 s | 10.06 s | 3.7x |
| Huge triangle over a sheet | 49,929 | 470,532 | 18.57 s | 3.58 s | 5.2x |
| Random triangles (137,669 crossings) | 1,000 | 366,277 | 67.63 s | 5.93 s | 11.4x |
| Needles from one point | 2,000 | 1,999,000 | 32.62 s | 5.03 s | 6.5x |

Across the 39 sizes and cases measured, the candidate pairs, the box comparisons and the numbers of crossing, overlapping and touching pairs are identical to M008-T01, so the speed-up is entirely cheaper work per pair and not a different answer; the speed-ups ranged from 3.7 to 11.4 times (the 20,000-face huge-triangle case was measured twice because the first baseline was disturbed by machine noise, and the second measurement is the one reported in the statistics). The set of candidate pairs is defined by overlapping bounding boxes, and it was not reduced. Work counts at about 5,000 faces (M008-T01, then now):

| Mesh | `side` evaluations | `orient2d` evaluations | Big-integer conversions | Peak memory of the analysis |
|---|---|---|---|---|
| UV sphere, 4,760 faces | 314,348, then 82,986 | 4,778, then 4,772 | 24,650, then 9,638 | 2.6 MiB, then 2.0 MiB |
| Flat sheet, 5,000 faces | 123,924, then 87,319 | 1,058,944, then 319,876 | 210,603, then 9,604 | 2.8 MiB, then 1.9 MiB |
| Concentric shells, 4,752 faces | 320,130, then 100,822 | 4,752, then 4,752 | 23,244, then 9,328 | 2.3 MiB, then 1.8 MiB |

At 20,000 faces the peak memory of the analysis fell from 12.6 to 8.8 MiB (sphere), from 11.4 to 7.6 MiB (sheet) and from 8.8 to 6.8 MiB (shells), not counting the mesh itself.

What did not help, so it was not kept: sorting each cell and sweeping along one axis (under 5% on the worst case), and cell sizes between half and twice the mean face size (within noise).

Remaining worst cases, which the limits are there for: a cell crowded with faces, for example many concentric shells, still costs time quadratic in the faces of that cell (49,632 faces took 10 s and exceed the default pair limit); a crossing pair costs about 35 microseconds, so a mesh of mostly crossing triangles is the slowest case per pair; and the analysis is pure Python, so a 50,000-face model still takes seconds and a 500,000-face model is out of reach (it exceeds `max_faces`, and the result is `indeterminate`, not "clean"). The defaults (100,000 faces, 500,000 pairs) bound a run to well under a minute. Nothing here scales without limit.

### Numerical tolerance policy

The defaults introduce **no tolerance**. `TolerancePolicy()` has both fields `None`, and the exact checks (zero-area triangles, vertices at identical coordinates, self-intersection, the sign of the volume) give the same answer at any scale. Two optional checks need a tolerance, and each one is dimensionless, so it does not depend on units or on the size of the mesh:

| Field | Meaning | Range |
|---|---|---|
| `thin_triangle_ratio` | A triangle is thin when `2 * area / longest_edge**2` is below it. This is the height over the longest edge: about 0.87 for an equilateral triangle, near 0 for a sliver, and unchanged by scaling. A small but well shaped triangle is therefore never thin. Triangles of exactly zero area are `degenerate_triangle`. | 1e-12 to 0.5 |
| `coincident_vertex_ratio` | Two vertices are near coincident when their distance, not zero, is at most this fraction of the largest side of the bounding box. | 1e-12 to 0.1 |

Below 1e-12 a 64-bit float cannot tell a sliver from a line, so smaller values are rejected. A mesh far from the origin cannot resolve distances smaller than its own float spacing, whatever the ratio.

Measurement does not use a tolerance either. `mesh_signed_volume(mesh)` scales every coordinate by a power of two first, which is exact, so a mesh of size 1e-150 or 1e150 does not underflow or overflow while it is summed (the result can still underflow to 0.0, or become `None` when it is too large for a float). `mesh_volume_sign(mesh)` returns the sign the stored coordinates really have, using rational arithmetic when the float sum is too close to zero to trust, so a flat double wall has volume exactly 0 and a very thin solid is not mistaken for it. `mesh_signed_volume(mesh, exact=True)` is evaluated in rational arithmetic.

### Operation readiness

`check_operation_readiness(mesh, profile)` returns a typed report with one result per requirement, each `satisfied`, `violated`, `unverified` (the analysis did not finish) or `not_evaluated` (not requested), and an overall status: `not_ready` if any requirement is violated, otherwise `indeterminate` if any is unverified, otherwise `ready`.

| Profile | Requirements |
|---|---|
| `mesh_transform` | None. A transform moves vertices, so an open, non-manifold or empty mesh is ready. |
| `mesh_boolean_operand` | No zero-area triangle, no duplicate face, closed surface, edge-manifold, consistent orientation, positive volume, no crossing or overlapping self-intersection. An empty mesh is ready, because a Boolean with an empty operand has an answer by set arithmetic. |
| `mesh_boolean_result` | No duplicate face, closed surface, edge-manifold, consistent orientation, positive volume, and (when checked) no crossing. An empty result is ready, because an intersection can be empty. |
| `mesh_simplification_input` | No zero-area triangle, no duplicate face, edge-manifold, consistent orientation. An open surface, several components and self-intersections are allowed; an empty mesh is ready. `QuadricSimplificationKernel` requires it of its input. |

`TrimeshManifoldKernel` uses these profiles for its operands and its results (see [Mesh geometry engine adapter](#mesh-geometry-engine-adapter)).

### Independent verification

The checks above use only SDK code. The adapter's Boolean results are checked with them rather than with the engine that produced them, and the adapter's own tests verify real operations against analytically derived values, not against a second run of the same engine: the volume of an axis-aligned box is the product of its sides and the overlap of two boxes is the product of the overlaps of their ranges, so the volumes of a union, difference and intersection, their bounding boxes, their orientation, and the identities `V(A ∪ B) + V(A ∩ B) = V(A) + V(B)` and `V(A − B) = V(A) − V(A ∩ B)` are known exactly. The results are then measured with exact rational volume, exact topology and the exact self-intersection analysis above. These tests need the optional extra and are skipped without it.

### Implemented, limited and not implemented

- **Implemented:** everything in the table of findings, the self-intersection analysis, the two tolerance checks, volume measurement, the four readiness profiles and the integration with the adapter and the simplification kernel.
- **Limited:** pure-Python speed (see the figures above); one-mesh self-intersection only (no mesh-to-mesh interference test); touching contact is classified but not judged.
- **Not implemented:** automatic repair (repair is a separate, explicitly requested operation; see [Mesh repair](#mesh-repair)), a check that a result is the *intended* solid, tolerance-based self-intersection ("closer than d"), thin-shell or minimum-wall-thickness analysis, and any protection from a crash inside a native engine (the engines run in the calling process). This is not an industrial-grade geometry validator.

## Mesh geometry engine adapter

`shapein3d.geometry.adapters` provides `TrimeshManifoldKernel`, the SDK's first real geometry kernel. It implements two of the protocols described in [Meshes and geometry kernels](#meshes-and-geometry-kernels): `mesh_transform` with [Trimesh](https://trimesh.org) and `mesh_boolean` with [Manifold3D](https://github.com/elalish/manifold). Its `kernel_id` is `trimesh-manifold3d`. The choice of engines is recorded in `docs/architecture/ADR-001-geometry-technology-selection.md`.

### Installation

The engines are optional and come with the `geometry-mesh` extra:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".\packages\shapein3d-sdk[geometry-mesh]"
```

| Package | Declared range | Tested version | Licence |
|---|---|---|---|
| `trimesh` | `>=5.2.1,<6` | 5.2.1 | MIT |
| `manifold3d` | `>=3.5.5,<4` | 3.5.5 | Apache-2.0 |
| `numpy` | `>=1.26,<3` | 1.26.4 and 2.5.5 | BSD-3-Clause |

The tested versions were exercised on Windows x64 with Python 3.12 only. Without the extra, the SDK installs and imports normally: importing `shapein3d` or `shapein3d.geometry` never imports NumPy, Trimesh or Manifold3D, and neither does importing `shapein3d.geometry.adapters`. They are imported when `TrimeshManifoldKernel()` is constructed. If they are missing, the constructor raises `GeometryKernelError` with code `kernel_unavailable`, and a message that names the `geometry-mesh` extra. No Trimesh, Manifold3D or NumPy object appears in any public signature, request or result.

### Usage

```python
from shapein3d.contracts import Transform3D, Vector3D
from shapein3d.geometry import (
    Mesh3D,
    MeshBooleanRequest,
    MeshTransformRequest,
    TriangleFace,
    analyze_topology,
    apply_mesh_boolean,
    apply_mesh_transform,
)
from shapein3d.geometry.adapters import TrimeshManifoldKernel

CUBE_FACES = ((0, 2, 3), (0, 3, 1), (4, 5, 7), (4, 7, 6), (0, 1, 5), (0, 5, 4),
              (2, 6, 7), (2, 7, 3), (0, 4, 6), (0, 6, 2), (1, 3, 7), (1, 7, 5))
unit_cube = Mesh3D(
    vertices=tuple(Vector3D(x=i & 1, y=(i >> 1) & 1, z=(i >> 2) & 1) for i in range(8)),
    faces=tuple(TriangleFace(v0=a, v1=b, v2=c) for a, b, c in CUBE_FACES),
    unit="mm",
    coordinate_convention="shapein3d_rh_z_up_v1",
)

kernel = TrimeshManifoldKernel()  # raises kernel_unavailable without the extra

moved = apply_mesh_transform(
    kernel,
    MeshTransformRequest(mesh=unit_cube, transform=Transform3D.from_translation(Vector3D(x=0.5, y=0.5, z=0.5))),
)
union = apply_mesh_boolean(kernel, MeshBooleanRequest(operation="union", left=unit_cube, right=moved))
intersection = apply_mesh_boolean(kernel, MeshBooleanRequest(operation="intersection", left=unit_cube, right=moved))

assert analyze_topology(union).is_watertight
assert union.bounds is not None and union.bounds.max_corner == Vector3D(x=1.5, y=1.5, z=1.5)
assert intersection.bounds is not None and intersection.bounds.min_corner == Vector3D(x=0.5, y=0.5, z=0.5)
```

For unit cubes offset by (0.5, 0.5, 0.5) the measured volumes are 1.875 (union), 0.875 (difference, left minus right) and 0.125 (intersection), all in mm³.

### What it implements

| Capability | Status |
|---|---|
| `mesh_transform` | Implemented (Trimesh). The matrix of the `Transform3D` is applied to every vertex. Faces keep their indices and order, except that a transform with a negative determinant (a mirror) flips every face so the normals still point outward. |
| `mesh_boolean` | Implemented (Manifold3D): `union`, `difference` (left minus right) and `intersection`. |
| `mesh_simplification` | Not implemented. The kernel does not declare it, so `apply_mesh_simplification` raises `unsupported_operation`. |
| `mesh_repair` | Not implemented, for the same reason. The kernel never repairs, welds, reorders or fills anything, before or after an engine call. |
| `solid_boolean`, `step_import`, `step_export` | Reserved names with no protocol. Not implemented. |

Both engines offer functions beyond these, and the SDK does not expose or enable them.

### Units, coordinates and precision

- Coordinates are passed to the engines unchanged. There is no unit conversion, no axis swap and no handedness change. The result keeps the unit and the `shapein3d_rh_z_up_v1` convention of the inputs, and a Boolean requires both operands to share a unit.
- Meshes are converted to 64-bit floating point. Manifold3D is used through its double-precision `Mesh64`, so nothing is rounded to 32 bits, and the adapter refuses a Manifold3D build without it (`kernel_unavailable`).
- A transformed coordinate can differ from `Transform3D.transform_point` by a few units in the last place, because Trimesh multiplies in 64-bit floating point.
- A transform whose result would not be finite is rejected as `invalid_geometry_input`. An empty mesh is returned unchanged.

### Boolean operands and results

Before any engine call, each non-empty operand is checked against the `mesh_boolean_operand` readiness profile of [Geometry integrity](#geometry-integrity), computed by the SDK. The kernel raises `invalid_geometry_input` unless the operand has no zero-area triangle and no duplicate or reversed duplicate face, is closed, edge-manifold and consistently wound by vertex index, and has positive volume (measured by `mesh_volume_sign`, not by an engine); Manifold3D must then also accept it as a closed manifold. An open mesh, an inside-out mesh and an unwelded triangle soup are therefore rejected, and nothing is repaired or welded to make them pass. Vertices that no face uses are allowed and are dropped from the result.

With `TrimeshManifoldKernel(check_self_intersection=True)` an operand whose triangles cross or overlap is also rejected as `invalid_geometry_input`, using the exact analysis above, and an analysis that reaches its limits (`integrity_limits`) is `resource_limit_exceeded`, never a pass. It is off by default because it costs much more than the other checks.

An empty operand follows set arithmetic after the other operand has been checked: the union of A and an empty mesh is A, A minus an empty mesh is A, an empty mesh minus A is empty, and any intersection with an empty mesh is empty.

The result is converted back into a `Mesh3D` and checked before it is returned, again with SDK code and not with the engine that produced it: the `mesh_boolean_result` profile (no duplicate face; closed, edge-manifold, consistently wound; positive volume unless the Boolean is legitimately empty, which a union never is), the volume and bounds relations every Boolean satisfies (for example that an intersection is no larger than either operand), and agreement within a relative 1e-6 between the volume the SDK measures on the returned mesh and the volume the engine reports for it. A failure is `invalid_kernel_result`. These checks do not prove that the result is the intended solid.

### Errors and limits

| Code | When |
|---|---|
| `kernel_unavailable` | NumPy, Trimesh or Manifold3D is missing, or Manifold3D has no `Mesh64`. Raised when the kernel is constructed. |
| `invalid_geometry_input` | An operand fails the checks above (including crossing triangles when `check_self_intersection` is on), or a transform gives a non-finite coordinate. |
| `invalid_kernel_result` | The result fails the checks above. |
| `resource_limit_exceeded` | A mesh is larger than `max_vertices` (default 2,000,000) or `max_faces` (default 4,000,000), checked before conversion and again on the engine's result, Manifold3D reports `ResultTooLarge`, or the self-intersection analysis reaches its limits. |
| `kernel_execution_failed` | Manifold3D reports another error status, or an engine raises an unexpected exception. |

`TrimeshManifoldKernel(max_vertices=..., max_faces=..., check_self_intersection=False, integrity_limits=None)` takes positive integers for the limits and raises `ValueError` otherwise, and raises `TypeError` for a `check_self_intersection` that is not a bool or `integrity_limits` that is not an `IntegrityLimits`. Messages are fixed text and contain no geometry.

### Limitations

- The engines run in the calling process and thread. A crash in native code cannot be contained, and there is no time limit. Process isolation is described in the ADR and is not implemented.
- Manifold3D cannot detect an operand that overlaps itself, such as a mesh made of two intersecting shells. Unless `check_self_intersection=True` is set, such input is accepted and gives an unspecified result that the output checks may or may not catch. With it set, the SDK's own exact analysis rejects crossing and overlapping operands, subject to its limits.
- A vertex where two parts of a surface touch is accepted when Manifold3D accepts it. `analyze_topology` does not detect such vertices; `analyze_integrity` reports them as `non_manifold_vertex`.
- Only the Windows x64 and Python 3.12 combination, and the package versions in the table, were run. Other platforms and Python versions are expected to work but are untested.
- Reading and writing mesh files, solids and STEP are not implemented. This kernel does not simplify or repair meshes; the SDK's own `QuadricSimplificationKernel` and `DeterministicRepairKernel` do (see [Mesh simplification](#mesh-simplification) and [Mesh repair](#mesh-repair)).

## Mesh simplification

`shapein3d.geometry` reduces the number of faces of a triangle mesh with its own kernel, `QuadricSimplificationKernel`, and checks the result with its own measurements, so a caller never has to take a kernel's word for the quality of its output. Everything here is pure Python and needs no optional dependency: it works in the base installation, and it imports no NumPy, Trimesh, Manifold3D or other library.

The pieces, all exported from `shapein3d.geometry`:

| Piece | What it does |
|---|---|
| `MeshSimplificationRequest` | What to simplify and how: one goal plus the controls below. |
| `QuadricSimplificationKernel` | The SDK's simplification kernel (`kernel_id` `shapein3d-quadric`). It implements the existing `MeshSimplificationKernel` protocol and declares only `mesh_simplification`, so it is called like any other kernel, through `apply_mesh_simplification`. |
| `assess_simplification(request, simplified, policy=...)` | Measures a simplified mesh against the request's input and checks the applicable constraints. It works on the output of any kernel. |
| `measure_surface_deviation(reference, candidate, ...)` | The sampled, two-sided surface distance used by the assessment. |
| `run_mesh_simplification(kernel, request, policy=...)` | Simplifies through any simplification kernel, assesses the output, and returns a `MeshSimplificationResult` only if every applicable constraint is satisfied. |

`shapein3d.geometry.simplification` also exports `measure_mesh`, `feature_edges`, `mesh_digest`, `MeshMeasurements` and `SimplificationParameters`.

Three of these names are also exported by `shapein3d.geometry` for different objects. `shapein3d.geometry.simplification.mesh_digest` hashes the mesh's JSON serialization, while `shapein3d.geometry.mesh_digest` hashes the canonical binary encoding that the executor's output digests use, so the two give different values for the same mesh. `shapein3d.geometry.simplification.measure_mesh` and its `MeshMeasurements` report counts and topology for simplification and repair assessment, while `shapein3d.geometry.measure_mesh` and its `MeshMeasurements` report area, volume, centroid and bounds (see [Measurements](#measurements)). Import the one you mean from its module.

### Usage

```python
import math

from shapein3d.contracts import Vector3D
from shapein3d.geometry import (
    GeometryKernelError,
    GeometryKernelErrorCode,
    Mesh3D,
    MeshSimplificationRequest,
    QuadricSimplificationKernel,
    SimplificationQualityPolicy,
    TriangleFace,
    run_mesh_simplification,
)

# A wavy open sheet of 20 x 20 squares (800 triangles), in millimetres.
n = 20
sheet = Mesh3D(
    vertices=tuple(
        Vector3D(x=i / n, y=j / n, z=0.05 * math.sin(3 * i / n) * math.cos(2 * j / n))
        for j in range(n + 1)
        for i in range(n + 1)
    ),
    faces=tuple(
        face
        for j in range(n)
        for i in range(n)
        for a in (j * (n + 1) + i,)
        for face in (TriangleFace(v0=a, v1=a + 1, v2=a + n + 2), TriangleFace(v0=a, v1=a + n + 2, v2=a + n + 1))
    ),
    unit="mm",
    coordinate_convention="shapein3d_rh_z_up_v1",
)

kernel = QuadricSimplificationKernel()  # pure Python, no optional dependency
request = MeshSimplificationRequest(mesh=sheet, target_reduction_ratio=0.9, preserve_boundary=True)
result = run_mesh_simplification(kernel, request, policy=SimplificationQualityPolicy(max_relative_surface_deviation=0.01))

assert request.resolved_target_face_count() == 80
assert result.mesh.face_count in (79, 80)
assert result.quality.passed  # every applicable constraint, measured by the SDK
assert result.quality.output.topology.boundary_edge_count == 80  # the boundary is kept exactly
assert result.quality.surface_deviation.relative_hausdorff_estimate < 0.01
assert result.kernel.kernel_id == "shapein3d-quadric"
assert result.input_digest != result.output_digest

# A threshold the result cannot meet is an error; the mesh is not returned.
try:
    run_mesh_simplification(kernel, request, policy=SimplificationQualityPolicy(max_surface_deviation=1e-9))
except GeometryKernelError as error:
    assert error.code is GeometryKernelErrorCode.INVALID_KERNEL_RESULT
else:
    raise AssertionError("expected the threshold to fail")
```

### Request controls

`MeshSimplificationRequest` takes exactly one goal. The other fields are requirements, not hints: a kernel that cannot honour one must reject the request with `unsupported_operation`, and `run_mesh_simplification` checks the ones that can be measured. The fields after `max_error` were added in M008-T03 with defaults, so a request serialized before them still validates and means what it meant.

| Field | Meaning | Exact or approximate |
|---|---|---|
| `target_face_count` | Goal for the number of faces, at least 1. | An upper goal. The kernel stops at the goal or one face below it (a collapse removes one face on a boundary and two elsewhere), or above it when the constraints stop it first. A goal at or above the input's count returns the input unchanged. |
| `target_reduction_ratio` | Fraction of faces to remove, strictly between 0 and 1. | Resolved exactly to `F - floor(F * r)` faces from the stored float (`resolved_target_face_count()`), then treated like `target_face_count`. |
| `max_error` | Largest allowed surface deviation, in the mesh's unit. | Approximate: checked against a sampled estimate of the Hausdorff distance (see below), which is a lower bound of the true value. |
| `algorithm` | `quadric_edge_collapse` (the only value of `SimplificationAlgorithm`, and the default). | |
| `preserve_boundary` | Keep every boundary vertex at its exact coordinates and every boundary edge. Default `False`. | Exact. |
| `feature_angle_degrees` | Keep every interior edge whose two faces' normals differ by more than this angle (strictly between 0 and 180), with its end points at their exact coordinates. Default `None` (no feature preservation). | Exact for the edges this definition selects (`feature_edges`). |
| `preserve_topology` | Keep the connected components, Euler characteristic, boundary loops and closedness. Default `True`. | Exact. `False` permits topological change but does not require it; this kernel always preserves topology. |

Contradictory requests are rejected when they are built (two goals, a ratio of 0 or 1, an angle of 180) or before the kernel runs (`run_mesh_simplification` raises `ValueError` for a `max_error` request with `measure_surface_deviation=False`, and for a volume threshold on a mesh that has no volume).

### Algorithm and why it was chosen

`quadric_edge_collapse` is Garland and Heckbert's quadric error metric (1997): every vertex carries the sum of the squared-distance quadrics of the planes of its faces, weighted by area, edges are collapsed cheapest first, and the surviving vertex moves to the position that minimises the summed quadric. It is the standard choice for general-purpose decimation because it is fast, follows curved surfaces closely, and keeps planar regions planar. The SDK's implementation adds the constraints that make its output safe to pass to the rest of the SDK. Every collapse is checked before it is applied:

- the link condition (Dey et al.), extended to boundaries: no collapse may pinch the surface, join two boundaries through the interior, create a duplicate face or delete the last faces of a component;
- no face may flip its normal, and no face may become thinner than `2 * area / longest_edge**2 = 1e-3` unless it already was, so no zero-area triangle is created;
- locked vertices (the boundary with `preserve_boundary`, feature-edge end points with `feature_angle_degrees`) never move and are never removed; vertices where several fans of faces meet take part in no collapse;
- without `preserve_boundary`, boundary edges carry extra constraint planes, so an open boundary is simplified but followed (a flat sheet stays exactly in its plane, and its corners stay).

Alternatives were measured before this was written, on Windows x64 with Python 3.12 (`fast-simplification` 0.2.0, `pyfqmr` 0.5.0, `manifold3d` 3.5.5):

| Candidate | Finding |
|---|---|
| `fast-simplification` (quadric, MIT, the engine Trimesh's `simplify_quadric_decimation` calls) | A median of 27 times faster than the SDK kernel on the benchmark below. On the benchmark below it produced zero-area triangles on every subdivided box (2 to 6 per run), 3 to 19 non-manifold edges on the noisy spheres of 20,000 and 50,000 faces, moved the boundary of open sheets (relative deviation up to 0.099 against 7.7e-17 for the SDK kernel), and reached only 26 to 32 percent reduction on the thin plates when 90 percent was asked for. It offers no boundary, feature or topology control. |
| `pyfqmr` 0.5.0 (quadric, MIT) | Nearly the same face counts and deviations as `fast-simplification` on the four meshes tried (sphere, sheet, subdivided box, two spheres), plus a `preserve_border` switch that kept the boundary of the open sheets. The same zero-area triangles and non-manifold edge on the subdivided box. |
| Manifold3D `simplify(tolerance)` | Keeps a manifold result, but takes only a tolerance (no face-count goal), needs a closed input, and at tolerance 1e-3 did not reduce a 5,120-face sphere at all. |
| Vertex clustering | Not implemented: it changes topology by construction and has no face-count goal. |

The native engines are much faster, but they produced invalid output on ordinary inputs and cannot honour the controls the request already defines, so an adapter around them would have had to reject most requests or return results that the SDK's own checks reject. The SDK kernel was chosen for correctness of its output, the controls, determinism and a zero dependency footprint, at the price of speed. Because it sits behind the existing `MeshSimplificationKernel` protocol, a native kernel can be added later and checked with the same `run_mesh_simplification`.

### What is guaranteed, measured and best effort

- **Guaranteed** by construction, and checked again by `run_mesh_simplification` with SDK code (`output_structure`, `topology_preserved`, `boundary_preserved`, `features_preserved`): no more faces than the input; no zero-area triangle, duplicate face or non-manifold edge is created; consistent orientation is kept, and a closed outward mesh stays closed with positive volume; components, Euler characteristic (so the genus), boundary loops and closedness are kept; with `preserve_boundary` every boundary edge is kept with its exact coordinates; with `feature_angle_degrees` every feature edge is kept with its exact coordinates; vertices where several fans meet are not moved; unmoved vertices, including unreferenced ones, are copied bit for bit; the output uses the input's unit and convention; the input is never changed.
- **Measured**, and reported in `SimplificationQualityReport`: face and vertex reduction, the target and whether it was reached, bounding-box change, relative volume change, surface deviation, surface area, and on request self-intersection.
- **Best effort**: closeness to the original shape (the quadric metric minimises it, nothing bounds it), reaching the face-count goal (locked vertices and the constraints can stop the collapses early: a subdivided box with locked features reached 78 percent reduction when 90 percent was asked for), and freedom from self-intersection, which is not prevented. A collapse can make two distant parts of the surface cross; set `check_self_intersection=True` and `require_no_self_crossing=True` to reject such a result.

Without `feature_angle_degrees`, sharp edges are not promised: the quadrics keep planes well, so a subdivided box reduced by 95 percent without feature preservation still kept its shape to rounding error in the tests, but nothing locks the edges, and pushed further it becomes a tetrahedron. Thin structures are not protected either, except through feature preservation (which kept the 1 x 1 x 0.01 plates of the benchmark exact).

### Quality assessment and surface deviation

`assess_simplification` reports, for the input and the output (`MeshMeasurements`): vertex counts (all and referenced), face count, `MeshTopology`, Euler characteristic, boundary loops, zero-area faces, duplicate faces, vertices where several fans meet, bounds of the referenced vertices, surface area and, for a closed and consistently oriented mesh, the signed volume (`mesh_signed_volume`). Between the two it reports the face and vertex reduction ratios, the largest change of a bounding-box coordinate (absolute and over the input's diagonal), the relative volume change, the surface deviation and, when asked, the output's exact self-intersection analysis (`analyze_self_intersections`). All of it is SDK code, independent of the kernel.

`measure_surface_deviation` estimates the two-sided distance between the surfaces:

- **Sampling.** In each direction it takes `surface_samples` points spread over the triangles in proportion to their area (systematic sampling along the cumulative area with one seeded offset, then seeded uniform barycentric coordinates), plus the referenced vertices (all of them up to `surface_samples`, otherwise a seeded subset), because the largest distances of a simplification usually sit at vertices. The default is 4,096 area samples per direction.
- **Distance.** Each sample's distance to the nearest point of the other surface is computed exactly in floating point (closest point on a triangle, Ericson 2005). A uniform grid with an expanding search finds the nearest triangle; the search stops only when no unseen cell can be closer, and a test compares it with brute force.
- **Results.** `forward_*` (input samples to the output) and `backward_*` (output samples to the input): the maximum over all samples, and the mean and root mean square over the area samples. `hausdorff_estimate = max(forward_max, backward_max)` and `relative_hausdorff_estimate`, the same divided by the input's bounding-box diagonal.
- **What it is.** Every sampled distance is exact up to rounding, so the maxima and the Hausdorff estimate are a **lower bound** of the true Hausdorff distance. A deviation narrower than the sample spacing (about `sqrt(area / surface_samples)`), such as a thin spike no sample hits, is a blind spot. A pass is strong evidence, not a proof; a violation is certain.
- **Cost.** About two queries per sample and direction, each testing the triangles of nearby cells; the total is bounded by `max_point_triangle_tests` (default 50,000,000). Reaching the bound gives `status="indeterminate"`, `reason="work_budget"` and no values, never a pass. On the benchmark it took 0.1 to 1.6 seconds per assessment. The result is deterministic for the same meshes, samples and seed, and it is computed in coordinates scaled by a power of two, so meshes near the float limits work.

`SimplificationQualityPolicy` chooses what to measure and enforce. Its default only measures.

| Field | Default | Meaning |
|---|---|---|
| `measure_surface_deviation` | `True` | Run `measure_surface_deviation`. Needed by `max_error` and both deviation thresholds. |
| `surface_samples`, `sample_seed`, `max_point_triangle_tests` | 4,096, 0, 50,000,000 | Its sampling and work bound. |
| `check_self_intersection`, `integrity_limits` | `False`, `None` | Run the exact self-intersection analysis on the output, with these limits. |
| `require_no_self_crossing` | `False` | Fail unless the output is verified free of crossing and overlapping triangles. Needs `check_self_intersection`. |
| `require_target_reached` | `False` | Fail unless the output has at most the resolved target faces. |
| `max_surface_deviation`, `max_relative_surface_deviation` | `None` | Fail when the Hausdorff estimate (absolute, or over the input's diagonal) is larger. |
| `max_relative_volume_change` | `None` | Fail when `|V_out - V_in| / |V_in|` is larger. Needs a closed input with non-zero volume. |

The applicable constraints, in report order: `output_structure` (always), `topology_preserved` (with `preserve_topology`), `boundary_preserved`, `features_preserved`, `max_error`, `target_face_count`, `max_surface_deviation`, `max_relative_surface_deviation`, `max_relative_volume_change` and `no_self_crossing`. Each is `satisfied`, `violated` or `unverified` (its measurement did not finish).

### Errors

`run_mesh_simplification` calls the kernel once through `apply_mesh_simplification`, so the guarded call's failure mapping applies, and adds two outcomes of its own. A result that fails is never returned, and nothing is repaired to make it pass.

| Code | When |
|---|---|
| `unsupported_operation` | The kernel does not declare `mesh_simplification`, or it does not implement the requested `algorithm`. |
| `invalid_geometry_input` | The input does not meet the `mesh_simplification_input` readiness profile: it has a zero-area triangle, a duplicate face, a non-manifold edge or inconsistent winding. Open surfaces, several components and self-intersections are accepted. |
| `resource_limit_exceeded` | The input exceeds `max_vertices` (default 500,000) or `max_faces` (default 1,000,000), the collapse loop exceeds its work budget, a `max_error` check could not be completed, or a measurement that a constraint needs reached its limit (fixed hint). |
| `invalid_kernel_result` | The output violates a constraint. The hint names the constraint with a fixed sentence and contains no request data. |
| `kernel_execution_failed` | The kernel raised an unexpected exception. |

### Determinism and provenance

The kernel has no randomness: candidates are ordered by cost, then edge length, then vertex index, and every float is evaluated in a fixed order. The same request gives the same mesh in every process, which the tests check across hash seeds; scaling a mesh by a power of two scales the result exactly. The surface deviation is seeded and reproducible. `MeshSimplificationResult` records the provenance the existing contracts can hold, without storing anything: the kernel's `KernelInfo` (identifier, version and capabilities; `KERNEL_VERSION` changes whenever the same request could give a different mesh), the request's settings (`SimplificationParameters`), the policy, `mesh_digest` of the input and output (SHA-256 of the serialized mesh, an identity of the stored values and not of the shape), and the quality report. It holds no timestamps or timings, so equal runs give equal results.

### `max_error`

The collapse error of the quadric metric is a proxy, not a bound: on spheres and rough surfaces the sampled Hausdorff distance came out at 1.2 to 2.2 times the proxy. For a `max_error` request the kernel therefore collapses with a proxy bound of half of `max_error`, measures the result with `measure_surface_deviation` (8,192 area samples), and accepts it only when the estimate is at most 0.8 times `max_error`; otherwise it shrinks the proxy and tries again, at most 5 attempts, and returns the input unchanged if none qualifies. `run_mesh_simplification` then measures again with its own samples. This costs several simplifications (3.3 seconds for a 20,000-face sphere), and on a surface whose roughness exceeds the bound almost nothing is removed: a sphere with 8 percent vertex noise lost 0.3 percent of its faces at a bound of 0.5 percent of its diagonal.

### Performance and limits

`QuadricSimplificationKernel(max_vertices=500_000, max_faces=1_000_000, work_budget_per_face=64)` takes positive integers and raises `ValueError` otherwise. The collapse loop is `O(n log n)`; `work_budget_per_face` (default 64) bounds its heap operations at that many per input face (`resource_limit_exceeded`), and the benchmark meshes needed 0.6 to 5.5. Memory is about 1.6 to 1.8 KiB per input face in Python objects, measured with `tracemalloc` (85 MiB for 50,000 faces, 187 MiB for 107,000). The kernel runs in the calling thread and has no time limit of its own.

Reproduce the numbers with the benchmark script, which is not part of the unit tests, generates every mesh from fixed parameters and seeds, and can run `fast-simplification` on the same inputs when that package is installed (it is not an SDK dependency):

```powershell
.\.venv\Scripts\python.exe packages\shapein3d-sdk\benchmarks\mesh_simplification_benchmark.py --sizes 1000,5000,20000,50000 --memory
.\.venv\Scripts\python.exe packages\shapein3d-sdk\benchmarks\mesh_simplification_benchmark.py --compare-fast-simplification --goals r0.5,r0.9,r0.95
.\.venv\Scripts\python.exe packages\shapein3d-sdk\benchmarks\mesh_simplification_benchmark.py --sizes 5000,20000 --goals e0.001,e0.005
```

Measured on one Windows 11 laptop (Intel64 Family 6 Model 154) with CPython 3.12.10, one run each, so treat the times as indicative; counts and quality numbers are deterministic. "Validation" is the input readiness check plus measuring both meshes, "assessment" the surface deviation with 4,096 samples. The relative deviation is the Hausdorff estimate over the bounding-box diagonal. The boxes and thin plates were run with `feature_angle_degrees=30`.

| Mesh | Faces | Goal | Output faces | Simplify | Validation | Assessment | Relative deviation | Peak memory | `fast-simplification`: time, relative deviation |
|---|---|---|---|---|---|---|---|---|---|
| UV sphere | 4,760 | 90 % | 476 | 0.21 s | 0.07 s | 0.23 s | 0.0035 | 8.1 MiB | 0.01 s, 0.0045 |
| UV sphere | 49,728 | 50 % | 24,864 | 1.92 s | 1.03 s | 0.78 s | 9.1e-5 | 85.4 MiB | 0.29 s, 1.3e-4 |
| UV sphere | 49,728 | 95 % | 2,486 | 2.72 s | 0.81 s | 0.54 s | 8.4e-4 | 85.3 MiB | 0.07 s, 3.9e-3 |
| Flat sheet (open) | 49,928 | 90 % | 4,992 | 2.33 s | 0.80 s | 0.36 s | 6.7e-18 | 76.6 MiB | 0.09 s, 5.9e-3 (boundary moved) |
| Rough height field (open) | 49,928 | 90 % | 4,992 | 3.02 s | 0.82 s | 0.66 s | 0.0049 | 86.3 MiB | 0.10 s, 0.0079 (1 non-manifold edge) |
| Subdivided box (architectural) | 50,700 | 95 % | 2,536 | 3.45 s | 0.77 s | 0.69 s | 2.6e-14 | 79.1 MiB | 0.07 s, 2.2e-15 (2 zero-area faces) |
| Subdivided box (architectural) | 4,800 | 95 % | 476 | 0.48 s | 0.08 s | 0.38 s | 1.1e-13 | 7.5 MiB | goal not reached by the SDK kernel: locked features |
| Thin plate 1 x 1 x 0.01 | 50,700 | 90 % | 5,070 | 2.76 s | 0.83 s | 0.81 s | 2.5e-15 | 78.9 MiB | 1.00 s, 34,402 faces (32 % reduction) |
| Separate spheres (30 components) | 106,920 | 90 % | 10,692 | 6.12 s | 1.86 s | 1.00 s | 0.0056 | 186.5 MiB | 0.19 s, 0.0049 |
| Noisy sphere (irregular) | 49,728 | 90 % | 4,972 | 3.16 s | 0.89 s | 0.97 s | 0.024 | 84.2 MiB | 0.09 s, 0.022 (18 non-manifold edges) |

Across the 84 runs of the SDK kernel (7 cases, 4 sizes, reductions of 50, 90 and 95 percent) every result passed every applicable constraint. `fast-simplification`, assessed with the same SDK measurements, failed `output_structure` (and sometimes `topology_preserved`) in 19 of its 84 runs. The SDK kernel is slower: a median of 27 times, and 2 to 50 times on inputs above 15,000 faces (the factor of 2 is on thin plates, which `fast-simplification` barely reduced). It removes 11,000 to 21,000 faces per second on this machine. Where both passed, the SDK kernel's deviation was lower in every run on the open sheets and rough height fields, in 11 of 12 on the spheres and in 5 of 6 on the noisy spheres, and higher in all 12 on the separate spheres; on boxes and plates both stayed at rounding error.

### Limitations

- Pure Python: 50,000 faces take a few seconds, and the default limits (1,000,000 faces) admit inputs that take minutes. There is no native accelerator and no time limit.
- Self-intersection is not prevented, only detected on request.
- The surface deviation is sampled, so it is a lower bound of the Hausdorff distance, and `max_error` is enforced against it.
- Feature preservation locks vertices, which can stop the reduction short of its goal. Its angle test uses face normals, so a smooth surface triangulated coarsely can have feature edges everywhere.
- Unwelded vertices are not welded: a seam of duplicate vertices is a boundary to the kernel, and non-manifold or inconsistently wound input is rejected rather than repaired.
- Vertex attributes (normals, texture coordinates, colours) do not exist in `Mesh3D` and are not considered.
- Only the one algorithm exists. The tests and benchmarks ran on Windows x64 with Python 3.12 only.

## Mesh repair

`shapein3d.geometry` repairs a defined set of mesh defects with its own kernel, `DeterministicRepairKernel`, and checks every result with its own code. It is pure Python and needs no optional dependency. It is not a universal mesh repair: some defects have no repair here, and a request the input cannot justify is refused rather than guessed. A repaired mesh that passes every check is structurally valid; that does not make it the shape that was intended.

Detection and repair stay separate. `analyze_integrity` finds defects and changes nothing; finding a defect authorizes no change. A `MeshRepairRequest` lists exactly the `MeshRepairAction` values the caller permits, and nothing else is applied.

| Stage | API |
|---|---|
| Detection | `analyze_integrity` (unchanged, see [Geometry integrity](#geometry-integrity)). |
| Eligibility and preview | `assess_mesh_repair(mesh, ...)`: what each action alone would do. Changes nothing. |
| Policy | `RepairSafety` of each action (`ACTION_SAFETY`): `conservative` or `authorization_required`. |
| Request | `MeshRepairRequest(mesh, actions, tolerance=None, max_hole_boundary_edges=None)`. |
| Execution | `DeterministicRepairKernel` (`kernel_id` `shapein3d-repair`), through the existing `MeshRepairKernel` protocol and `apply_mesh_repair`. |
| Validation, comparison, provenance | `run_mesh_repair(kernel, request, policy=...)` returns a `MeshRepairOutcome` only if every check passes. |

### Usage

```python
from shapein3d.contracts import Vector3D
from shapein3d.geometry import (
    DeterministicRepairKernel,
    GeometryKernelError,
    GeometryKernelErrorCode,
    Mesh3D,
    MeshRepairAction,
    MeshRepairRequest,
    RepairActionStatus,
    TriangleFace,
    assess_mesh_repair,
    run_mesh_repair,
)

# A unit cube stored as an unwelded triangle soup (36 vertices), one face missing, one face flipped.
CUBE_FACES = ((0, 2, 3), (0, 3, 1), (4, 5, 7), (4, 7, 6), (0, 1, 5), (0, 5, 4),
              (2, 6, 7), (2, 7, 3), (0, 4, 6), (0, 6, 2), (1, 3, 7), (1, 7, 5))
corners = [Vector3D(x=i & 1, y=(i >> 1) & 1, z=(i >> 2) & 1) for i in range(8)]
triangles = [(c, b, a) if n == 3 else (a, b, c) for n, (a, b, c) in enumerate(CUBE_FACES) if n != 0]
broken = Mesh3D(
    vertices=tuple(corners[i] for tri in triangles for i in tri),
    faces=tuple(TriangleFace(v0=3 * n, v1=3 * n + 1, v2=3 * n + 2) for n in range(len(triangles))),
    unit="mm",
    coordinate_convention="shapein3d_rh_z_up_v1",
)

# 1. Preview: what each action alone would do. Nothing is changed.
preview = assess_mesh_repair(broken)
assert preview.conservative_actions == (MeshRepairAction.MERGE_COINCIDENT_VERTICES,)
assert preview.get(MeshRepairAction.FILL_HOLES).status is RepairActionStatus.REFUSED  # every soup triangle looks like a hole

# 2. Conservative repair: weld and make the winding consistent. The hole stays open.
kernel = DeterministicRepairKernel()
conservative = run_mesh_repair(
    kernel, MeshRepairRequest(mesh=broken, actions=("merge_coincident_vertices", "fix_winding"))
)
assert conservative.mesh.vertex_count == 8
assert conservative.integrity_after.has("open_boundary")

# 3. Explicitly authorized: also fill holes of up to 3 edges and orient outward.
full = run_mesh_repair(
    kernel,
    MeshRepairRequest(
        mesh=broken,
        actions=("merge_coincident_vertices", "fix_winding", "fill_holes", "orient_outward"),
        max_hole_boundary_edges=3,
    ),
)
assert full.comparison.output.topology.is_watertight
assert full.comparison.output.signed_volume == 1.0
assert full.changes.added_faces == (11,)  # the one face that was added
assert {v.to_tuple() for v in full.mesh.vertices} <= {v.to_tuple() for v in broken.vertices}  # nothing moved
assert "topology_changed" in full.warnings and "self_intersection_not_checked" in full.warnings

# 4. A request the input cannot justify is refused, not guessed.
two_triangles = Mesh3D(
    vertices=(Vector3D(x=0, y=0, z=0), Vector3D(x=1, y=0, z=0), Vector3D(x=0, y=1, z=0), Vector3D(x=1, y=1, z=0)),
    faces=(TriangleFace(v0=0, v1=1, v2=2), TriangleFace(v0=1, v1=2, v2=3)),  # equal areas, opposite windings
    unit="mm",
    coordinate_convention="shapein3d_rh_z_up_v1",
)
try:
    run_mesh_repair(kernel, MeshRepairRequest(mesh=two_triangles, actions=("fix_winding",)))
except GeometryKernelError as error:
    assert error.code is GeometryKernelErrorCode.AMBIGUOUS_OPERATION
else:
    raise AssertionError("expected an ambiguous winding")
```

### Actions

The kernel applies the requested actions in a fixed order (`REPAIR_EXECUTION_ORDER`, the order of this table), whatever order the request lists. No action moves or invents a coordinate: every output vertex has the exact coordinates of an input vertex, and hole filling adds faces between existing boundary vertices only. An action that finds nothing to do is not reported as applied.

| Action | Safety | What it does | Refused when (`RepairRefusal`) |
|---|---|---|---|
| `merge_coincident_vertices` | conservative | Welds vertices with identical coordinates into the lowest-numbered one. | It would create a non-manifold edge or vertex (`weld_creates_non_manifold`), or collapse a face without `remove_degenerate_faces` also requested (`weld_needs_degenerate_removal`). |
| `merge_near_coincident_vertices` | authorization required | Welds vertices at most `tolerance.coincident_vertex_ratio` times the largest bounding-box side apart, the distance `analyze_integrity` uses for `near_coincident_vertices`. | As above, and when a group of vertices is wider than the distance (`weld_chain`), a face of positive area would collapse (`weld_collapses_face`), or a face would flip or lose all its area (`weld_distorts_face`). |
| `remove_degenerate_faces` | authorization required | Drops faces of exactly zero area (exact test), including faces collapsed by a weld. Can open the surface. | |
| `remove_duplicate_faces` | conservative | Drops later faces that repeat an earlier one with the same winding. | |
| `remove_reversed_duplicate_faces` | authorization required | Drops later faces that repeat an earlier one with the opposite winding; the earliest is kept. Which winding was intended is an assumption. | |
| `split_non_manifold_vertices` | authorization required | Where several fans of faces meet at a vertex, keeps it for the fan with the smallest face index and gives each other fan a copy at the same position. The parts become separate components, and the copies are reported as `coincident_vertices`. | |
| `fix_winding` | conservative | In each set of faces connected through edges shared by exactly two faces, flips the faces whose orientation covers the smaller area. | The two orientations cover equal areas (`winding_tie`), unless the set is closed and `orient_outward` is also requested, which then decides. A non-orientable surface such as a Möbius strip is `non_orientable`. |
| `fill_holes` | authorization required | Fills each boundary loop of at most `max_hole_boundary_edges` edges (3 when not given; at most 1,000) by ear clipping in the plane of the loop's Newell normal. Longer loops are kept as intended open boundaries and reported (`hole_above_limit`). | The loop is not one simple cycle (`hole_not_simple`), does not project to a simple polygon (`hole_not_triangulable`), would repeat an existing edge or face (`hole_conflicts`), or would close a surface with no volume (`hole_encloses_no_volume`). |
| `orient_outward` | authorization required | Flips each closed, consistently wound set of faces whose signed volume has the wrong sign. The right sign alternates with nesting: positive for an outer shell, negative for a cavity inside it, positive for an island inside the cavity. Open sets are left alone and reported (`open_component_not_oriented`). | A closed set is not consistently wound (`orientation_needs_consistent_winding`), encloses no volume (`zero_volume`), or its nesting is inconclusive because shells touch or cross (`nesting_unresolved`). |
| `remove_unreferenced_vertices` | conservative | Drops vertices that no face uses (isolated vertices), including those freed by earlier actions. | |

In the SDK, *isolated vertex* and *unreferenced vertex* are the same thing: a vertex no face uses.

**Not repaired by any action:** non-manifold edges (three or more faces on an edge), self-intersections (detection only: `analyze_self_intersections`), thin triangles, zero-volume closed surfaces, T-junctions and gaps between surfaces that do not share vertices. Faces with out-of-range indices cannot reach a repair at all, because `Mesh3D` refuses them at construction.

**Contract changes (compatible).** `MeshRepairAction` gained `remove_unreferenced_vertices`, `remove_reversed_duplicate_faces`, `merge_near_coincident_vertices`, `split_non_manifold_vertices` and `orient_outward`; the five existing values are unchanged. `remove_duplicate_faces` now means same-winding duplicates only, because reversed duplicates need authorization; no kernel implemented it before. `MeshRepairRequest` gained `tolerance` and `max_hole_boundary_edges`, `MeshRepairResult` gained an optional `changes`, and `GeometryKernelErrorCode` gained `ambiguous_operation`. A request or result serialized before still validates. A parameter given without the action that uses it, and `split_non_manifold_vertices` together with a weld (they undo each other), are rejected rather than ignored.

### Policies and safety

`conservative` actions change no coordinate and remove no surface, and are refused when their safety condition fails. `authorization_required` actions rest on an assumption about the intended geometry: that a gap is an error (tolerance welding), what the missing surface looked like (hole filling), that each closed surface bounds a solid (orientation), that touching parts are separate (splitting), which of two windings was meant (reversed duplicates), or that a zero-area face carries nothing (degenerate removal). Both are requested the same way, by listing them; the classification tells the caller which ones need a deliberate decision, and `assess_mesh_repair` never proposes the second kind as part of a safe default.

A request is all or nothing. If any requested action cannot be carried out safely, the kernel raises `GeometryKernelError` with the refusal's code and fixed hint and returns no mesh. A refusal names the first problem found, not every one.

### Preview

`assess_mesh_repair(mesh, kernel=None, tolerance=None, max_hole_boundary_edges=None, check_self_intersection=False, integrity_limits=None)` returns a `MeshRepairAssessment`: the integrity report, the findings that are repair targets with the actions that address them (`RepairDefect`, `DEFECT_ACTIONS`), and, for every action, what requesting it alone would do. Each action is actually run through `run_mesh_repair` on the immutable input, so a status is exactly what a real request for that action gives: `applicable` (with its counts), `not_needed`, `refused` (with the `RepairRefusal` and error code), `failed_verification` or `needs_parameters`. `conservative_actions`, `authorization_required_actions` and `unrepairable_defects` summarise it. Actions interact (a weld can expose a winding inconsistency, and a soup's every triangle looks like a hole until it is welded), so the counts are for each action alone; run the combination to know its result. The preview costs about ten verified repairs: 3.3 seconds for a 4,760-face soup and 35 seconds for a 49,728-face soup on the development laptop.

### Verification and what changed

`run_mesh_repair` calls the kernel once through `apply_mesh_repair` and then checks the result with SDK code only. A failure raises `invalid_kernel_result` with the fixed hint of a `RepairCheck`, or `resource_limit_exceeded` when a required measurement reached its limits. No failed result is returned.

- **Exact record (`MeshRepairChanges`, audited).** For each output vertex the input vertex it came from, for each output face the input face or `None` for an added face, and the flipped faces, welded vertex pairs, removed vertices and removed faces, all as indices, plus counts per action (`RepairActionReport`: vertices merged, removed and added, faces removed, added, flipped and modified) and what an action left alone (`RepairSkip`). The audit checks that every output vertex has exactly its origin's coordinates, every kept face is its input face with the welds applied and the stated winding, every input vertex and face is kept, welded or removed, faces were added only by `fill_holes`, and the counts add up (`changes_inconsistent`). A kernel that provides no record is still checked by everything below.
- **Action postconditions (`REPAIR_POSTCONDITIONS`).** For every requested action: no remaining finding of the kind it removes, no near-coincident vertices at the request's tolerance after a tolerance weld, positive volume after `orient_outward` when the output is closed and consistently wound, and no boundary loop within the limit after `fill_holes` (`action_postcondition`).
- **No defect class gets worse.** Non-manifold edges, non-manifold vertices and zero-area faces never increase (`defect_increased`).
- **Self-intersection, on request.** With `check_self_intersection=True` the exact analysis runs on input and output and the number of crossing or overlapping pairs must not grow (`self_crossing_increased`); a filled hole can cross the rest of the surface, and the kernel does not prevent it.
- **Measured change (`MeshRepairComparison`).** `measure_mesh` of both meshes (counts, topology, Euler characteristic, boundary loops, bounds, area, signed volume), the largest bounding-box change, the relative volume change and the sampled surface deviation (`measure_surface_deviation`, see [Mesh simplification](#mesh-simplification); a lower bound of the Hausdorff distance). `max_surface_deviation` and `max_relative_volume_change` turn them into requirements (`surface_deviation_exceeded`, `volume_change_exceeded`).
- **Warnings (`RepairWarning`).** `topology_changed`, `bounds_changed`, `volume_changed`, `defects_remain`, `parts_left_alone` and `self_intersection_not_checked`. `integrity_after` holds the remaining findings and `remaining_defects` their codes.

`MeshRepairVerificationPolicy` fields: `measure_surface_deviation` (default `True`), `surface_samples` (4,096), `sample_seed` (0), `max_point_triangle_tests`, `check_self_intersection` (`False`), `integrity_limits`, `max_surface_deviation` and `max_relative_volume_change` (both `None`).

What is exact and what is not:

| Kind | Examples |
|---|---|
| Exact structural changes | Every removed, welded, flipped and added element, by index, audited. |
| Measured geometric changes | Bounding box and signed volume (exact on the stored coordinates), counts and topology. |
| Approximate | Surface deviation (sampled lower bound); the winding numbers that decide nesting (floating point, with a margin of 0.1 that makes touching shells inconclusive rather than misjudged). |
| Assumptions the caller authorizes | What a hole looked like (filled flat by ear clipping, no new vertices), which gaps are errors, that closed shells bound solids. |

A tolerance weld keeps every vertex coordinate but moves the corners of the faces around a welded vertex by up to the tolerance; their shapes change, which the comparison measures. Hole filling changes area and volume; on a box whose corner was cut open, the filled mesh had less volume than the original box, and the deviation reported it.

### Errors

| Code | When |
|---|---|
| `ambiguous_operation` | The input does not say what is intended: a winding tie, an inconclusive nesting, a weld that would join, collapse or distort, a hole that cannot be filled without assumptions. |
| `unsupported_operation` | The defect is outside what the kernel can repair (a non-orientable surface), or the kernel does not declare `mesh_repair`. |
| `invalid_geometry_input` | The coordinates are too extreme for the tolerance to be applied (`numeric_range`). |
| `resource_limit_exceeded` | The input exceeds `max_vertices` (default 1,000,000) or `max_faces` (default 2,000,000) (`input_too_large`), a step exceeds `work_budget` (default 20,000,000 steps) (`work_budget`), or a required check reached its limits (`measurement_incomplete`). |
| `invalid_kernel_result` | The result failed a `RepairCheck`: an inconsistent record, an unmet postcondition, a new defect, new self-crossings, or a threshold. |
| `kernel_execution_failed` | The kernel raised an unexpected exception. |

### Optional engines

The existing optional engines were evaluated against the same fixtures and are not used. Trimesh 5.2.1's `fill_holes` needs `networkx`, which the `geometry-mesh` extra does not install; with it, `fill_holes` filled holes of up to four missing faces of a subdivided box and left larger ones open, reporting only `False`, with no size limit and no reason. `merge_vertices` rounds to a decimal grid rather than using a distance, so two points 2e-8 apart on either side of a rounding boundary stayed separate while points 0.098 apart were merged, and rounding a 1 x 1 x 0.01 plate to one decimal collapsed it to zero volume with 32 zero-area faces. `fix_normals(multibody=True)` needs a graph engine as well, and with `networkx` it turned the cavity of a hollow cube outward, giving volume 1.125 instead of 0.875. Manifold3D accepted an inside-out cube and a mesh pinched at a vertex without reporting either, and offers no repair to request. A pure-Python kernel that refuses what it cannot justify was the more reliable choice, and no dependency was added.

### Determinism and provenance

The kernel has no randomness: groups are represented by their lowest index, sets are processed in index order, and every tie is broken by index. The same request gives the same result in every process, which the tests check across hash seeds. `MeshRepairOutcome` records the kernel's `KernelInfo` (`KERNEL_VERSION` changes whenever the same request could give another result), the requested actions and parameters, the applied actions, the audited `MeshRepairChanges`, the policy, `mesh_digest` of input and output, the integrity reports before and after, the comparison and the warnings. It stores nothing and holds no timestamps, so equal runs give equal outcomes.

### Limits and performance

`DeterministicRepairKernel(max_vertices=1_000_000, max_faces=2_000_000, work_budget=20_000_000)` takes positive integers. The work budget counts the steps that are more than linear, together: tolerance-weld distance checks, hole simplicity and ear tests, and winding-number evaluations. The other steps are linear. Measured on the development laptop (CPython 3.12, one run each):

| Input | Faces | Kernel | `run_mesh_repair` with default checks | Peak memory (kernel) |
|---|---|---|---|---|
| Soup of a UV sphere: weld, fix winding, orient | 4,760 | 0.21 s | 0.78 s | 12.7 MiB |
| Same | 49,728 | 2.48 s | 6.29 s | 132.6 MiB |
| Jittered soup: tolerance weld | 49,728 | 2.60 s | 7.28 s | 154.4 MiB |
| Sphere with 20 triangular holes: fill | 49,708 | 1.16 s | 4.47 s | 91.7 MiB |

### Limitations

- Non-manifold edges and self-intersections are detected and reported, never repaired.
- Holes are filled flat between their own vertices: no new vertices, no curvature, no fairing. A large hole gives long thin triangles, and a curved surface is not continued.
- Nesting is judged with floating-point winding numbers of up to three vertices per shell; shells that touch or cross are refused rather than resolved.
- `fix_winding` keeps the orientation that covers more area. That is an assumption about which part is right, made only when the areas differ.
- One refusal is reported per request, and a request is all or nothing.
- Pure Python: tens of thousands of faces take seconds, and the preview runs about ten repairs.
- Only the Windows x64 and Python 3.12 combination was tested.

## Measurements

`measure_mesh(mesh)` returns an immutable `MeshMeasurements` computed in pure Python. Every number is in the mesh's own `unit` (areas in `unit**2`, volumes in `unit**3`); nothing is converted. The volume is the one from `mesh_signed_volume` (`exact_volume=True` uses its rational arithmetic), so the SDK has a single volume implementation.

```python
from shapein3d.geometry import convert_mesh_unit, measure_mesh, merge_meshes, tessellate_box

box = tessellate_box(20.0, 30.0, 50.0)  # millimetres
measurements = measure_mesh(box)
assert measurements.volume_is_meaningful
assert measurements.signed_volume == 30000.0
assert measurements.surface_area == 2 * (600 + 1000 + 1500)
assert (measurements.extents.x, measurements.extents.y, measurements.extents.z) == (20.0, 30.0, 50.0)

in_cm = convert_mesh_unit(box, "cm")  # explicit, exact factors
assert measure_mesh(in_cm).extents.x == 2.0

pair = merge_meshes([box, box])  # separate components, no Boolean union
assert pair.face_count == 2 * box.face_count
```

| Field | Meaning |
|---|---|
| `surface_area` | Sum of triangle areas, whatever the topology. `None` only if it is too large for a float. |
| `signed_volume`, `absolute_volume` | Enclosed volume, positive for outward winding. `None` if too large for a float. |
| `volume_is_meaningful` | True for a closed, edge-manifold, consistently wound mesh. Volume and centroid mean nothing otherwise. |
| `centroid` | Centre of mass of the enclosed solid. `None` unless the volume is meaningful and not zero. |
| `surface_centroid` | Area-weighted centre of the triangles. `None` when the area is zero. |
| `bounding_box`, `extents` | Axis-aligned bounds and the side lengths along X, Y and Z. `None` without vertices. |

Accuracy: for a tessellated primitive the area, volume and centroid match the analytic value of the *tessellated* shape (for example `tessellate_cylinder`) to about `1e-12` relative error; a sphere or cylinder differs from the exact round shape by the tessellation error that `shapein3d.geometry.primitives` documents (an inscribed sphere of 64 by 128 divisions is within `2e-3`). Large meshes cost time proportional to the face count: a mesh of 250,000 faces measures in a few seconds.

### Units and tolerances

Units are never converted unless you ask. `convert_mesh_unit(mesh, target)` scales every coordinate by an exact factor and leaves the faces unchanged; `convert_length(value, source, target)` converts one length and `unit_factor(source, target)` returns the exact `Fraction`. `MILLIMETRES_PER_UNIT` holds the exact sizes (`in` is 25.4 mm and `ft` is 304.8 mm). Each coordinate is rounded once, to the nearest float, so a round trip is within a rounding or two but not guaranteed identical. A result outside the float range raises `ValueError`. `values_close(a, b, relative=1e-9, absolute=0.0)` is a symmetric comparison that rejects NaN and infinity. `merge_meshes` concatenates meshes of one unit with offset indices; it does not weld vertices or compute a union.

## Reading mesh files

`read_stl`, `read_obj`, `read_ply` and `read_mesh(data, format=MeshFileFormat.STL, unit=...)` turn **bytes** into a `Mesh3D`. The SDK opens no file: your application reads the bytes (for example with `read_verified_asset`) and passes them in. These formats carry no unit, so `unit` is a required keyword and nothing is guessed or converted.

```python
from shapein3d.geometry import MeshFileFormat, MeshReadError, MeshReadLimits, read_mesh, read_obj

obj = b"v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1 2 3 4\n"  # a quad
mesh = read_obj(obj, unit="mm", limits=MeshReadLimits(max_faces=1000))
assert (mesh.vertex_count, mesh.face_count) == (4, 2)  # fan triangulation

try:
    read_mesh(b"not a mesh" * 20, format=MeshFileFormat.PLY, unit="mm")
except MeshReadError as error:
    code = error.code  # a stable MeshReadErrorCode value
    assert code.value == "malformed_data"
```

| Format | Supported | Notes |
|---|---|---|
| STL | binary and ASCII | Vertices with exactly equal coordinates are welded. Normals are ignored. A binary file is recognised by its exact length even if its header starts with `solid`. |
| OBJ | `v` and `f` | Polygons are fan-triangulated; negative indices count back from the vertices read so far; `v/vt/vn` references and all other directives are ignored. |
| PLY | `ascii` and `binary_little_endian` | `x`, `y`, `z` vertex properties and the `vertex_indices` (or `vertex_index`) face list. Other properties and elements are skipped. Big-endian is `unsupported_variant`. |

A reader never repairs: a facet or face that repeats a vertex is rejected (`degenerate_face`); a triangle with distinct vertices but zero area, an open surface or a non-manifold edge is read as it is, and `validate_mesh`, `analyze_topology` and `analyze_integrity` report it. Input is untrusted. `MeshReadLimits` (`max_input_bytes` 64 MiB, `max_vertices` 1,000,000, `max_faces` 2,000,000, `max_polygon_vertices` 256 by default) is enforced before the memory it protects is allocated: the byte limit before the input is copied, declared counts before any list is built, and binary section sizes against the bytes that exist. Messages are fixed text and never contain a value from the input.

| `MeshReadErrorCode` | Meaning |
|---|---|
| `invalid_unit` | `unit` is not a supported length unit. |
| `empty_input` | No bytes. |
| `input_too_large` | More bytes than `max_input_bytes`. |
| `truncated_data` | The data ends before the declared content, or a required line is missing. |
| `malformed_data` | The content is not valid for the format. |
| `unsupported_variant` | A valid variant that is not supported (big-endian PLY, list properties on vertices). |
| `too_many_vertices` | More vertices than `max_vertices`. |
| `too_many_faces` | More triangles than `max_faces`. |
| `polygon_too_large` | A polygon with more than `max_polygon_vertices` vertices. |
| `non_finite_coordinate` | A coordinate is NaN, infinite or overflows a float. |
| `invalid_index` | A vertex index is zero, negative where not allowed, or beyond the vertices. |
| `degenerate_face` | A face repeats a vertex. |

Limitations: OBJ line continuation (`\`), free-form geometry and materials are not read; PLY list properties need integer types; STL attribute bytes are ignored. Parsing is pure Python, so a mesh of a million faces takes seconds.

## Geometry compiler

`shapein3d.compiler` turns a structured description of geometry into a validated, deterministic execution plan. The description is a `GeometryDocument` in the geometry intermediate representation (IR): typed nodes for primitives, references to stored geometry, transforms and Boolean operations, connected by node ids, with named outputs. `compile_geometry` checks the document, its graph, its types and its parameters, orders the nodes and returns an immutable `ExecutionPlan` identified by a SHA-256 digest.

The compiler produces a plan; it does not execute it. Nothing here builds a mesh or a solid, tessellates a primitive, renders anything or calls a geometry engine, and the compiler cannot produce a finished 3D model yet. The plan is executed by [`shapein3d.executor`](#executing-plans). The package depends only on `shapein3d.core`, `shapein3d.contracts` and the standard library (plus Pydantic), imports no NumPy, Trimesh, Manifold3D or Pillow, evaluates no expression and reads no file or network resource.

### Usage

```python
from shapein3d.compiler import (
    BooleanNode,
    BoxNode,
    CylinderNode,
    DiagnosticCode,
    GeometryDocument,
    OutputSelection,
    TranslateNode,
    compile_geometry,
)
from shapein3d.contracts import Vector3D

# A 40 x 20 x 10 mm box moved up so it sits on the XY plane, with a vertical bore cut through it.
document = GeometryDocument.create(
    nodes=[
        BoxNode(id="block", size_x=40, size_y=20, size_z=10),  # centred on the origin
        TranslateNode(id="block_on_floor", input="block", offset=Vector3D(x=0, y=0, z=5)),
        CylinderNode(id="bore", radius=4, height=30),  # along Z, centred on the origin
        BooleanNode(id="part", operation="difference", inputs=("block_on_floor", "bore")),
    ],
    outputs=[OutputSelection(name="part", node="part", representation="solid")],
)

result = compile_geometry(document)
assert result.succeeded and result.diagnostics == ()
plan = result.plan_or_raise()

# The steps are in a deterministic order: every input comes before the step that uses it.
assert [step.node_id for step in plan.steps] == ["block", "block_on_floor", "bore", "part"]
assert plan.step_for("part").inputs == (1, 2)
assert plan.dependencies("part") == ("block", "block_on_floor", "bore")
assert plan.unit == "mm" and plan.coordinate_convention == "shapein3d_rh_z_up_v1"

# The same document always gives the same digest, also from its JSON form.
assert compile_geometry(document.model_dump_json()).plan_or_raise().digest == plan.digest

# Problems are reported as structured diagnostics; no plan is produced.
broken = GeometryDocument.create(
    nodes=[TranslateNode(id="moved", input="missing", offset=Vector3D(x=1, y=0, z=0))],
    outputs=[OutputSelection(name="out", node="moved")],
)
failed = compile_geometry(broken)
assert failed.plan is None
(error,) = failed.errors
assert error.code is DiagnosticCode.MISSING_DEPENDENCY
assert (error.node_id, error.location, error.related_nodes) == ("moved", ("nodes", 0, "input"), ("missing",))
```

### The intermediate representation

A `GeometryDocument` has `ir_version` (required, `1`), `coordinate_convention` (required, `shapein3d_rh_z_up_v1`), `unit` (default millimetres, always serialized), `nodes`, `outputs` (at least one) and an optional `name`. `GeometryDocument.create(nodes, outputs, ...)` fills in the two fixed fields. Every contract is an immutable `ContractModel`: unknown fields, NaN, infinity, booleans for numbers and numeric strings are rejected, and the JSON form round-trips exactly. The IR is data only: there is no expression language, no code field and no plug-in mechanism.

The conventions are the SDK's: right-handed, +X right, +Y forward, +Z up; every length in the document's `unit`; angles in radians, positive counterclockwise looking from the positive end of the axis. Nothing is converted between units.

| `op` | Node | Parameters and meaning |
|---|---|---|
| `box` | `BoxNode` | `size_x`, `size_y`, `size_z`: positive extents. Axis-aligned and centred on the origin. |
| `sphere` | `SphereNode` | `radius`: positive. Centred on the origin. |
| `cylinder` | `CylinderNode` | `radius`, `height`: positive. Axis along Z, centred on the origin. |
| `cone` | `ConeNode` | `radius` (of the base), `height`: positive. Axis along Z, base at `-height/2`, apex at `+height/2`. |
| `tube` | `TubeNode` | `outer_radius`, `inner_radius`, `height`: positive, `inner_radius` less than `outer_radius`. A hollow cylinder along Z, centred on the origin. |
| `geometry_ref` | `GeometryRefNode` | `geometry` (a `GeometryRef`), `representation` (`mesh` or `solid`) and `unit` of stored geometry. Declared, not loaded. |
| `translate` | `TranslateNode` | `input`, `offset` (`Vector3D`, in the document's unit). |
| `rotate` | `RotateNode` | `input`, `axis` (`Vector3D`, not zero, need not be unit length), `angle` in radians. About the origin. |
| `scale` | `ScaleNode` | `input`, `factor_x`, `factor_y`, `factor_z`. About the origin. Zero is rejected; a negative factor mirrors and is reported as `mirroring_transform`. |
| `boolean` | `BooleanNode` | `operation` (`union`, `difference` or `intersection`, the values of `MeshBooleanOperation`) and two or more `inputs`, in order. A difference is the first input minus the others. |
| `place` | `PlaceNode` | `input` (moved), `reference` (another node, not moved) and one to three `AxisPlacement` rules (`axis`, `mode` `after`/`before`/`center`/`min`/`max`, `distance`), one per axis. Moves the input so its bounding box stands in that relation to the reference's, measured on the executed meshes. See [Spatial composition](#spatial-composition). |

Every node has an `id` (a letter, then up to 63 letters, digits, `_`, `.` or `-`) and an optional `annotation` (`SourceAnnotation`: `label` and `source`, for people and tools). Nodes that consume geometry name their inputs by id. `OutputSelection` names a result (`name`), the node it selects (`node`) and optionally the `representation` the caller expects. Constructing a document checks each node on its own; whether the document is a valid graph is decided by the compiler.

### Validation

`compile_geometry(source, limits=None)` accepts a `GeometryDocument`, a mapping with the same structure, or its JSON as text or bytes. It returns a `CompilationResult`: `plan`, `diagnostics`, `succeeded`, `errors`, `warnings`, and `plan_or_raise()`, which raises `GeometryCompilationError` (a `shapein3d.core.exceptions.ValidationError` carrying `diagnostics`). Invalid documents are reported in the result, never raised; only a wrong argument type raises `TypeError`.

1. **Reading.** JSON larger than `max_serialized_bytes` is rejected before parsing. The IR version is checked first, so a document for another version gives one `unsupported_version` error and is never reinterpreted. Every IR validation problem becomes a diagnostic with its location, for example `('nodes', 2, 'radius')`.
2. **Graph structure.** Duplicate node ids, duplicate output names, inputs that name no node (`missing_dependency`) and outputs that select no node (`invalid_output_reference`), all reported together. Cycles, including a node that consumes itself, are found with Kahn's algorithm and each is reported once with its members in data-flow order (`circular_dependency`). The algorithms are iterative, so a chain of thousands of nodes cannot overflow the call stack.
3. **Types and parameters.** Primitives produce `solid`; a reference produces its declared representation; a transform produces its input's. A Boolean whose inputs mix `mesh` and `solid` is a `type_mismatch` (nothing is converted implicitly), and so is an output whose expected representation differs. A reference in another unit is a `unit_mismatch`. Dimensions, translations and scale factors beyond the configured magnitudes are `invalid_parameter`, with the limit named.
4. **Selection.** Only nodes that some output depends on become steps. Every other node is reported as `unused_node` and listed in `plan.unused_nodes`; it is still validated.

### Diagnostics

Each `CompilerDiagnostic` has a stable `code`, its `category` and `severity` and a fixed `message`, all fixed by the code (`CATALOG`), so an error can never be reported as a warning. It also carries `node_id`, `location` (the field path), `related_nodes`, `limit` (for resource limits) and a short `detail`. No traceback is ever part of a diagnostic; an unexpected internal failure is `compilation_failure` with only the exception's type name. At most `max_diagnostics` are reported, errors first, followed by one `too_many_diagnostics` warning.

| Code | Category | Severity |
|---|---|---|
| `invalid_json`, `invalid_ir`, `unsupported_version`, `unsupported_coordinate_convention` | `invalid_ir` | error |
| `duplicate_node_id`, `duplicate_output_name`, `invalid_output_reference` | `invalid_graph` | error |
| `missing_dependency` | `missing_dependency` | error |
| `circular_dependency` | `circular_dependency` | error |
| `type_mismatch`, `unit_mismatch` | `type_mismatch` | error |
| `invalid_parameter` | `invalid_parameter` | error |
| `unsupported_operation` | `unsupported_operation` | error |
| `resource_limit_exceeded` | `resource_limit` | error |
| `too_many_diagnostics` | `resource_limit` | warning |
| `compilation_failure` | `compilation_failure` | error |
| `unused_node`, `unpinned_reference`, `mirroring_transform`, `repeated_input` | `advisory` | warning |

### Deterministic compilation and the plan

The order of the steps is Kahn's algorithm with the smallest node id first among the ready nodes. It depends only on the graph and the ids: listing the nodes or outputs in another order, adding unused nodes, or changing annotations or the document's name gives the same plan.

An `ExecutionPlan` holds `compiler_version` (`"1"`), `ir_version`, `coordinate_convention`, `unit`, `steps`, `outputs` (sorted by name), `unused_nodes`, `diagnostics` (warnings only; a plan never holds errors) and `digest`. Each `PlanStep` has its `index`, the IR `node` without its annotation, `inputs` as indices of earlier steps, the resolved `representation` and its dependency `depth`. Each `PlanOutput` names the step that produces it. `plan.step_for(node_id)`, `plan.output(name)` and `plan.dependencies(node_id)` read it. The plan holds no Python function, source code or engine object.

`digest` is the SHA-256 of `canonical_plan_json(plan)`: sorted-key JSON without spaces, of `digest_version`, `compiler_version`, `ir_version`, `coordinate_convention`, `unit`, every step (index, node without annotation, inputs, representation) and every output (name, step, representation). It excludes annotations, the document's name, the warnings, unused nodes and the order of nodes and outputs in the document. Renaming a node, changing a parameter, the unit, the order of a node's inputs or the compiler version changes it. Equivalent graphs with different node ids get different digests: the compiler does not detect semantic equivalence. `ExecutionPlan` recomputes the digest and checks the step order whenever it is built, so a plan whose content and digest disagree cannot be loaded.

### Limits

`CompilerLimits` counts work and size, never time, so results do not depend on the machine. Reaching a limit is a `resource_limit_exceeded` error naming the limit, and nothing is compiled.

| Field | Default | Bounds |
|---|---|---|
| `max_serialized_bytes` | 8,388,608 | Size of a JSON source, in bytes. |
| `max_nodes` | 10,000 | Nodes in a document (also checked before a mapping or JSON source is validated). |
| `max_edges` | 50,000 | Input references over all nodes. |
| `max_outputs` | 256 | Outputs. |
| `max_boolean_inputs` | 256 | Inputs of one Boolean node. |
| `max_depth` | 1,000 | The longest dependency chain, in nodes. |
| `max_length` | 1e9 | Primitive dimensions and translation components, in the document's unit. |
| `min_scale_factor`, `max_scale_factor` | 1e-9, 1e9 | Absolute scale factors. |
| `max_work` | 5,000,000 | Graph steps of one compilation. |
| `max_diagnostics` | 100 | Diagnostics reported. |

### Versioning

`IR_VERSION` is `1`, and `SUPPORTED_IR_VERSIONS` is `{1}`. A document must state its version, because `ir_version` has no default; any other value, including `true` or `1.0`, is `unsupported_version`. `COMPILER_VERSION` is `"1"` and changes whenever the same document could compile to a different plan; a plan from another compiler version is rejected when it is loaded. `PLAN_DIGEST_VERSION` versions the canonical form. The serialized forms are pinned by golden fixtures in `tests/fixtures/compiler_v1`. Nothing is stored: persisting documents and plans is the application's job.

### Why compilation and execution are separate

A plan can be validated, compared, cached by digest, reviewed and stored without running a geometry engine, and the same plan can later be executed by different backends (a mesh engine, a solid modeller) without the description changing. Errors in a description are found before any expensive or engine-specific work starts, and an executor can trust that every step's inputs exist, come earlier and have the declared kind.

### Not supported yet

- Executing plans inside the compiler: it only plans. `shapein3d.executor` runs plans (see [Executing plans](#executing-plans)).
- Other primitives (cones, tori, extrusions, sketches), fillets, chamfers, patterns and arbitrary matrix transforms.
- Expressions, parameters shared between nodes, and loops; every value is a literal.
- Loading or checking referenced geometry: a `geometry_ref` is type-checked from its declaration only.
- Mesh and solid conversion: inputs of different representations cannot be combined.
- Semantic equivalence: graphs that mean the same thing with different ids have different digests.

## Executing plans

`shapein3d.executor` runs an `ExecutionPlan` from [`shapein3d.compiler`](#geometry-compiler). `execute_plan(plan, kernels=..., geometry_resolver=..., settings=..., limits=...)` executes the steps in plan order and returns an `ExecutionResult`. On success it holds one `ExecutionOutput` per plan output (the `Mesh3D`, its representation and the SHA-256 digest of a canonical encoding of the mesh) and `ExecutionProvenance`. On failure it holds `ExecutionDiagnostic` values and nothing else: no mesh of an earlier step is returned. `result.raise_for_errors()` raises `PlanExecutionError` with the diagnostics. The executor reads no file or network, imports no engine and evaluates no expression. The compiler is unchanged and still imports no geometry.

### Usage

```python
from uuid import UUID

from shapein3d.compiler import (
    BooleanNode,
    BoxNode,
    CylinderNode,
    GeometryDocument,
    GeometryRefNode,
    OutputSelection,
    RotateNode,
    TranslateNode,
    compile_geometry,
)
from shapein3d.contracts import GeometryRef, Vector3D
from shapein3d.executor import ExecutionCode, ExecutionSettings, execute_plan
from shapein3d.geometry import TessellationSettings, mesh_digest, mesh_signed_volume, tessellate_box

# A box, tilted and moved onto the floor. Primitives and transforms need no optional dependency.
document = GeometryDocument.create(
    nodes=[
        BoxNode(id="plate", size_x=60, size_y=40, size_z=8),
        RotateNode(id="tilted", input="plate", axis=Vector3D(x=0, y=0, z=1), angle=0.5),
        TranslateNode(id="placed", input="tilted", offset=Vector3D(x=0, y=0, z=4)),
    ],
    outputs=[OutputSelection(name="part", node="placed", representation="solid")],
)
plan = compile_geometry(document).plan_or_raise()
result = execute_plan(plan).raise_for_errors()

part = result.output("part")
assert abs(mesh_signed_volume(part.mesh) - 60 * 40 * 8) < 1e-6
assert part.digest == mesh_digest(part.mesh)
assert result.provenance.plan_digest == plan.digest
assert [step.op for step in result.provenance.steps] == ["box", "rotate", "translate"]
assert [kernel.kernel_id for kernel in result.provenance.kernels] == ["builtin-transform"]

# The same plan, kernels and settings always give the same meshes and digests.
assert execute_plan(plan) == result

# Curved shapes are tessellated at a resolution you choose.
ball = compile_geometry(
    GeometryDocument.create(
        nodes=[CylinderNode(id="pin", radius=2, height=10)], outputs=[OutputSelection(name="pin", node="pin")]
    )
).plan_or_raise()
coarse = execute_plan(ball, settings=ExecutionSettings(tessellation=TessellationSettings(cylinder_segments=8)))
assert coarse.output("pin").mesh.vertex_count == 2 * 8 + 2

# A Boolean needs a kernel with the mesh_boolean capability, such as TrimeshManifoldKernel
# (the geometry-mesh extra). Without one it fails with a structured error, never an approximation.
cut = compile_geometry(
    GeometryDocument.create(
        nodes=[
            BoxNode(id="block", size_x=20, size_y=20, size_z=10),
            CylinderNode(id="bore", radius=3, height=30),
            BooleanNode(id="part", operation="difference", inputs=("block", "bore")),
        ],
        outputs=[OutputSelection(name="part", node="part")],
    )
).plan_or_raise()
failed = execute_plan(cut)
assert not failed.ok and failed.outputs == () and failed.provenance is None
(error,) = failed.diagnostics
assert error.code is ExecutionCode.KERNEL_UNAVAILABLE and (error.step, error.node_id) == (2, "part")

# Stored geometry is supplied by your resolver; the executor reads nothing itself.
asset = GeometryRef(asset_id=UUID(int=1), revision_id=UUID(int=2))


class Resolver:
    def resolve(self, geometry):
        return tessellate_box(10, 10, 10)


stored = compile_geometry(
    GeometryDocument.create(
        nodes=[GeometryRefNode(id="stored", geometry=asset, representation="solid", unit="mm")],
        outputs=[OutputSelection(name="stored", node="stored")],
    )
).plan_or_raise()
assert execute_plan(stored, geometry_resolver=Resolver()).ok
assert execute_plan(stored).diagnostics[0].code is ExecutionCode.GEOMETRY_RESOLVER_MISSING
```

### What runs and which kernel runs it

| Operation | Function | What it does |
|---|---|---|
| `box` | `_box` | Eight vertices and twelve triangles: exact. |
| `sphere` | `_sphere` | Latitude and longitude tessellation, inscribed. |
| `cylinder` | `_cylinder` | Two rings and two cap centres, inscribed. |
| `cone` | `_cone` | One base ring, the base centre and the apex, inscribed. |
| `tube` | `_tube` | Two rings on each wall and two annular end faces, inscribed. A closed solid with one through hole. |
| `geometry_ref` | `_geometry_ref` | Calls your `GeometryResolver`, then checks unit and representation. |
| `translate` | `_transform` | `Transform3D.from_translation`, in the document's unit. |
| `rotate` | `_transform` | `Transform3D.from_axis_angle`, radians. |
| `scale` | `_transform` | `Transform3D.from_scale`; a negative factor mirrors and flips the winding. |
| `boolean` | `_boolean` | Left to right: `((a op b) op c)`; a difference is the first input minus all the others. |
| `place` | `_place` | `placement_translation` (exported by `shapein3d.executor`) from the bounds of both input meshes, computed exactly and rounded once, then `Transform3D.from_translation`. Only the first input moves. |

The table `OPERATION_TABLE` is closed: exactly the operations of `shapein3d.compiler.OPERATIONS`, each mapped to one fixed function. A test asserts the keys are equal. Transforms and placements use the first kernel you supply that declares `mesh_transform` and otherwise the built-in `DeterministicTransformKernel`. Booleans use the first kernel you supply that declares `mesh_boolean`. Nothing else computes a Boolean.

### Tessellation

`TessellationSettings` sets `sphere_rings` (2 to 256, default 16), `sphere_sectors` (3 to 512, default 32) and `cylinder_segments` (3 to 1024, default 32). Spheres and cylinders are inscribed polyhedra, so their volume is a little below the exact shape's; the box is exact. `tessellate_box`, `tessellate_sphere` and `tessellate_cylinder` return closed, edge-manifold, outward-wound meshes (positive volume) in the unit you pass. Sines and cosines are correctly rounded by the SDK (not taken from the platform's `math` library), so coordinates are bit-identical on every platform (ADR-007).

### Checks on every step

After each step the result must not be empty. A step that produces a `solid` must also have no zero-area triangle and be a closed, edge-manifold, consistently wound mesh of positive volume. Before each Boolean fold both operands are checked with `check_operation_readiness` (`check_self_intersection` in `ExecutionSettings` adds the exact crossing analysis and is off by default). A resolved reference must be in the unit the node declares: nothing is converted. A reference declared as a `solid` must be a solid. A failed check is a diagnostic, not a repair.

### Diagnostics

Every diagnostic has a stable `code` and fixed `message` (`CATALOG`), the `step`, `node_id` and `op` where known, `cause` (the geometry-kernel error code of a kernel failure) and `limit` (the limit that was reached). Resolver and kernel messages are never copied into a diagnostic. Kernel failures keep the code of `GeometryKernelErrorCode` of the same name.

| Code | Meaning |
|---|---|
| `unknown_operation` | The plan has an operation not in the table. |
| `kernel_unavailable` | No supplied kernel provides the capability, or a kernel cannot run. |
| `unsupported_operation` | The kernel does not support the operation. |
| `invalid_geometry_input` | The kernel rejected its input. |
| `kernel_execution_failed` | The kernel failed unexpectedly. |
| `invalid_kernel_result` | The kernel returned an invalid result. |
| `ambiguous_operation` | The kernel cannot tell how to carry out the operation. |
| `resource_limit_exceeded` | A limit or a kernel limit was reached. |
| `geometry_resolver_missing` | The plan has a `geometry_ref` and no resolver was supplied. |
| `geometry_resolution_failed` | The resolver raised an exception. |
| `invalid_resolved_geometry` | The resolver returned something that is not a `Mesh3D`. |
| `unit_mismatch` | The resolved mesh is in another unit. |
| `representation_mismatch` | A reference declared a solid and the mesh is not one. |
| `invalid_parameter` | A transform cannot be built from the node. |
| `operand_not_ready` | A Boolean operand is not a valid closed solid. |
| `operand_unverified` | A Boolean operand could not be fully verified. |
| `empty_result` | A step produced no geometry. |
| `degenerate_result` | A step produced zero-area triangles. |
| `not_a_solid` | A solid step produced an open, non-manifold, inconsistently wound or inside-out mesh. |
| `execution_failure` | An unexpected defect; the message is never exposed. |

Kernels, the resolver and tessellation caps are checked before any geometry is built: a missing Boolean kernel, a missing resolver, an unknown operation and a plan or tessellation above a limit are all reported without running a step.

### Limits

`ExecutionLimits` bounds every count; none is a time. Primitive and transform sizes are checked before they are built; the size of a resolved mesh or a Boolean result is checked as soon as it is known. *Work* is the number of vertices and faces a step reads and writes, summed over steps.

| Limit | Default |
|---|---|
| `max_steps` | 10,000 |
| `max_vertices_per_step`, `max_faces_per_step` | 2,000,000, 4,000,000 |
| `max_total_vertices`, `max_total_faces` | 20,000,000, 40,000,000 |
| `max_total_work` | 200,000,000 |
| `max_sphere_rings`, `max_sphere_sectors`, `max_cylinder_segments` | 256, 512, 1024 |

### Determinism and provenance

The same plan, kernels, resolved geometry, settings and limits give an identical `ExecutionResult`, including every output digest. `ExecutionProvenance` records the plan digest, `compiler_version`, `ir_version`, the unit, the settings, the id and version of every kernel that ran and one `StepRecord` per step (operation, input step indices, kernel, mesh size, for a placement the translation it applied (`offset`) and, for a reference, the reference and the digest of the resolved mesh). The mesh digest (`mesh_digest`) is the SHA-256 of a fixed binary encoding of the unit, convention, vertices and faces in stored order; the same surface with another vertex or face order has another digest.

### Not supported yet

- A resolver that reads files: the SDK parses mesh bytes with `read_stl`, `read_obj` and `read_ply` but opens no file; you load and verify the bytes, for example with `read_verified_asset`.
- Exact solids: every step is a triangle mesh, and `solid` means a closed, valid mesh.
- Releasing intermediate meshes early, running steps in parallel, and time limits.
- Self-intersection checks of results (operands can be checked with `check_self_intersection`).

## Verification

`shapein3d.verification` checks a `Mesh3D` and reports the result as plain data. `check_mesh_integrity(mesh)` runs the integrity checks, and `verify_mesh(mesh, spec)` adds dimension checks against a `VerificationSpec`. Both return a `VerificationReport`. The package imports only `core`, `contracts` and `geometry`: it knows nothing about the compiler or the executor, so a mesh from any source can be verified, and an application joins an execution result to `verify_mesh` itself. Nothing is changed, repaired or read from disk, and the same mesh and arguments always give the same serialized report.

### Usage

```python
from shapein3d.contracts import LengthUnit
from shapein3d.geometry import tessellate_box
from shapein3d.verification import (
    CheckCode,
    ScalarConstraint,
    Tolerance,
    VerificationSpec,
    verify_mesh,
)

mesh = tessellate_box(60, 40, 8)
tolerance = Tolerance(absolute=0.01, relative=0.0)
spec = VerificationSpec(
    unit=LengthUnit.MM,
    extent_x=ScalarConstraint(expected=60, tolerance=tolerance),
    extent_y=ScalarConstraint(expected=40, tolerance=tolerance),
    extent_z=ScalarConstraint(expected=8, tolerance=tolerance),
    volume=ScalarConstraint(expected=19200, tolerance=Tolerance(absolute=0.0, relative=1e-9)),
)
report = verify_mesh(mesh, spec)
assert report.verified
assert report.get(CheckCode.EXTENT_X).actual == 60.0
```

### Checks

Every check has a stable code, a status and fixed-text `message` (the code and status only, never a measured value). The integrity checks, in report order:

| Code | Fails when | Advisory |
|---|---|---|
| `valid_indices` | a face refers to a missing vertex | no |
| `non_empty` | the mesh has no faces | no |
| `watertight` | an edge is used by one face | no |
| `edge_manifold` | an edge is used by three or more faces | no |
| `vertex_manifold` | a vertex joins fans of faces that share no edge | no |
| `consistent_orientation` | two neighbouring faces are wound against each other | no |
| `no_degenerate_faces` | a face has zero area | no |
| `no_duplicate_faces` | a face is repeated, also reversed | no |
| `outward_orientation` | the enclosed volume is negative or zero | no |
| `no_self_intersection` | faces cross or overlap (touching faces only warn) | no |
| `single_component` | there is more than one connected piece | yes |
| `no_unreferenced_vertices` | a vertex is used by no face | yes |
| `volume_sanity` | the volume is not positive or exceeds its bounding box | no |
| `surface_area_sanity` | the area is zero or too small to enclose the volume | no |

The dimension checks `extent_x`, `extent_y`, `extent_z`, `volume`, `surface_area`, `vertex_count` and `face_count` exist for each constraint the specification sets. `specification_consistency` is added when the constraints can contradict each other. `assembly_interference` is never part of a mesh report: it is the per-pair check of `verify_assembly` (see [Assembly interference](#assembly-interference)). Neither is `assembly_clearance`, the separate per-pair check `verify_assembly` adds when `AssemblySpec.clearance` sets a `ClearanceRequirement` (exact minimum distance against a required clearance; `not_run` with `clearance_undetermined` when it cannot be proven either way).

### Statuses and "not run"

`passed`, `failed`, `warning` and `not_run`. A check that cannot answer is `not_run` with a `NotRunReason`, and is never reported as passed: the self-intersection check is `not_run` when disabled (`check_self_intersection=False`) or when it reached an `IntegrityLimits` bound without finding a crossing; orientation and volume checks are `not_run` for a mesh that is not a closed, consistently wound solid; a number beyond the float range is `not_run`.

### Tolerances and units

A constraint has no default tolerance. A measured value `a` meets the expected value `e` when `abs(a - e) <= max(absolute, relative * abs(e))`, compared exactly, so the boundary passes. Lengths, areas and volumes are converted exactly from the mesh unit to `spec.unit` before comparing; counts are never scaled. Extents are those of the vertices that faces use.

### What "verified" means

`report.outcome` is `verified` only if some check ran, none failed and none was `not_run`; it is `failed` if any check failed and `incomplete` otherwise. Warnings do not prevent it. It is computed from the measured mesh and the specification only. No review decision, approval or measurement status can make a report verified, and `verify_mesh` has no parameter for one. A report without a specification verifies the integrity of the mesh and nothing about its size.

### Failure classes

Failed checks (and a `not_run` caused by a missing capability) carry a `FailureClass`: `specification_error` (the specification contradicts itself, for example a volume larger than its largest allowed box), `execution_error` (the mesh is wrong or misses the specification) and `kernel_limit` (an analysis limit or numeric range was reached, so nothing is concluded).

### Not supported yet

Joining an execution result to a specification (the generation workflow does this), dimensional constraints between parts (interference between parts is checked by `verify_assembly`; clearance is not), tolerances on volume sign or orientation, and non-uniform scaling.

## Exporting meshes

`shapein3d.exporters` writes a `Mesh3D` as STL, OBJ, PLY or GLB. `export_mesh(mesh, format)` returns the bytes with an `ExportResult`, and `export_mesh_to_sink(mesh, format, sink)` gives the bytes to a sink you supply. The SDK opens no file and no network connection: where the bytes go is your decision. The package imports only `core`, `contracts` and `geometry`.

### Usage

```python
import hashlib

from shapein3d.contracts import ExportFormat, LengthUnit
from shapein3d.exporters import ExportLimits, ExportOptions, MeshExportError, export_mesh, export_mesh_to_sink
from shapein3d.geometry import MeshFileFormat, read_mesh, tessellate_sphere

sphere = tessellate_sphere(10, unit=LengthUnit.MM)

# Bytes and a description of them. Output is deterministic: the same mesh and options give the same bytes.
exported = export_mesh(sphere, ExportFormat.STL)
result = exported.result
assert result.byte_size == len(exported.data)
assert result.sha256 == hashlib.sha256(exported.data).hexdigest()
assert (result.format, result.verified) == (ExportFormat.STL, True)

# Formats without a unit are read back with the unit you state.
again = read_mesh(exported.data, format=MeshFileFormat.STL, unit=LengthUnit.MM)
assert len(again.faces) == len(sphere.faces)

# A sink is any object with write(data). A failing sink gives a fixed error code, never its own message.
class MemorySink:
    def __init__(self) -> None:
        self.parts: list[bytes] = []

    def write(self, data: bytes) -> None:
        self.parts.append(data)

sink = MemorySink()
glb = export_mesh_to_sink(sphere, ExportFormat.GLB, sink)
assert sink.parts[0][:4] == b"glTF" and glb.unit is LengthUnit.M and glb.source_unit is LengthUnit.MM

# Limits are checked before bytes are built or written.
try:
    export_mesh(sphere, ExportFormat.OBJ, limits=ExportLimits(max_faces=10))
except MeshExportError as error:
    assert error.code.value == "too_many_faces"
```

### Formats

| Format | Encoding | Precision | Unit |
|---|---|---|---|
| `STL` | binary by default, ASCII with `ExportOptions(ascii=True)` | binary: float32 (relative error about 6e-8). ASCII: exact | none in the format; written in the header or solid name |
| `OBJ` | ASCII | exact | none in the format; written in a leading comment |
| `PLY` | `binary_little_endian` by default, ASCII with `ExportOptions(ascii=True)` | exact (64-bit floats) | none in the format; written in a header comment |
| `GLB` | binary glTF 2.0 | float32 positions, uint32 indices | metres, always |

`ExportFormat` in `shapein3d.contracts` gained `PLY`. `STEP` is in the enum but is `unsupported_format` here, because a mesh is not a solid.

### Units and axes

STL, OBJ and PLY store no unit, so the numbers are written in the unit of the mesh and the reader must be told it (`read_stl(data, unit=...)`). To change units, pass `ExportOptions(unit=LengthUnit.M)`: coordinates are then converted with the exact factors of `shapein3d.geometry.units`. Nothing converts implicitly. glTF is defined in metres, so GLB is always converted to metres explicitly, and the original unit is recorded in `asset.extras.shapein3d` (`source_unit`, `unit` and `scale_to_metres` as an exact `[numerator, denominator]`). `ExportResult` carries `source_unit`, `unit` and a fixed `unit_note`. GLB accepts only `None` or metres as the `unit` option. No axis conversion is applied: vertices keep the SDK frame (Z up) and the extras say so (`axes_converted` is false), while glTF viewers usually assume Y up.

### Checks

Before bytes are built, the mesh is checked: a mesh without faces is `empty_mesh` (allow it with `allow_empty=True`), and degenerate or duplicate faces are `invalid_mesh` (allow them with `allow_invalid=True`). `ExportLimits` bounds vertices, faces and output bytes (`too_many_vertices`, `too_many_faces`, `output_too_large`); for binary STL, binary PLY and GLB the size is checked before anything is built. A coordinate that float32 cannot hold is `value_out_of_range`. By default the output is read back (with `read_mesh`, or the strict GLB parser of the package) and every face corner is compared with the mesh: exactly for lossless encodings and within 1e-6 of the largest coordinate for float32 ones. A difference is `verification_failed`, for example when two distinct points collapse in float32. The sink is called only after all checks pass, and any exception it raises becomes `sink_failed` without its message.

### Not supported yet

STEP and other solid formats, colours, normals, texture coordinates and materials in the output, several meshes in one file, streaming output, and glTF axis conversion.

## Generation workflow

`shapein3d.workflows.GeometryGenerationWorkflow` joins the geometry stages: `compile_geometry`, `execute_plan`, `verify_mesh` and, when you ask for an export format, `export_mesh`. `run(source)` takes a `GeometryDocument`, a mapping or JSON text and returns one `GenerationResult`. Kernels, the geometry resolver and the sinks are supplied by your application. The workflow is synchronous, keeps no state and reads no file or network.

### Usage

```python
from shapein3d.contracts import ExportFormat, LengthUnit
from shapein3d.verification import ScalarConstraint, Tolerance, VerificationSpec
from shapein3d.workflows import GenerationFailureCode, GenerationStage, GeometryGenerationWorkflow

document = {
    "ir_version": 1,
    "coordinate_convention": "shapein3d_rh_z_up_v1",
    "nodes": [{"id": "plate", "op": "box", "size_x": 60, "size_y": 40, "size_z": 8}],
    "outputs": [{"name": "plate", "node": "plate", "representation": "solid"}],
}


class MemorySink:
    def __init__(self) -> None:
        self.parts: list[bytes] = []

    def write(self, data: bytes) -> None:
        self.parts.append(data)


sinks: dict[str, MemorySink] = {}
volume = ScalarConstraint(expected=60 * 40 * 8, tolerance=Tolerance(absolute=1e-6, relative=0))
workflow = GeometryGenerationWorkflow(
    specs={"plate": VerificationSpec(unit=LengthUnit.MM, volume=volume)},  # by output name
    export_format=ExportFormat.STL,
    sink_factory=lambda name: sinks.setdefault(name, MemorySink()),
)
result = workflow.run(document)
assert result.ok
plate = result.output("plate")
assert plate.verification.verified and plate.export.data == sinks["plate"].parts[0]
assert result.execution.provenance.plan_digest == result.plan.digest
assert workflow.run(document) == result  # deterministic

# A failure is returned, never raised, and nothing is exported after it.
failed = workflow.run({**document, "nodes": []})
assert failed.failure.stage is GenerationStage.COMPILE
assert failed.failure.code is GenerationFailureCode.COMPILATION_FAILED
assert failed.compiler_diagnostics and failed.outputs == ()
```

### Stages and failures

Every output of the plan is verified; an output named in `specs` is also checked against its `VerificationSpec`. Every report must be `verified`: a `failed` report or an `incomplete` one (for example `check_self_intersection=False`) stops the run with `verification_failed` or `verification_incomplete`, and no output is exported. Review decisions are never an input to verification. When `export_format` is set, every output is encoded first and the sinks are called only after all of them succeeded. A failure at any stage gives a `GenerationFailure` (`stage`, `code`, a fixed `message`, the `output` concerned) together with the diagnostics of that stage: `compiler_diagnostics`, or `execution.diagnostics`, or the per-output `VerificationReport`, or the exporter's `export_code`. If a sink fails while writing, earlier sinks have already received their bytes (the SDK cannot undo that) and `outputs` lists exactly those that were written.

| Stage | Codes |
| --- | --- |
| `compile` | `compilation_failed` |
| `execute` | `execution_failed` |
| `verify` | `unknown_spec_output`, `verification_failed`, `verification_incomplete`, `assembly_interference_failed`, `assembly_clearance_failed`, `assembly_verification_incomplete` |
| `export` | `export_failed` |

The two `assembly_` codes exist only when the workflow is given `assembly=AssemblySpec(...)`: after every output is verified, `verify_assembly` checks the outputs, by name, for interference, and the report is `result.assembly`. A `failed` report (interference, or touching under `touching_is_failure`) or an `incomplete` one (an indeterminate or unanalysed pair) stops the run before anything is encoded or written; a plan with a single output has no pair to check and is not blocked; with `assembly_blocks_export=False` the report is kept and the outputs are exported anyway. Pairs listed in the spec must name plan outputs (`unknown_spec_output` otherwise). Without `assembly` the workflow is unchanged. See [Assembly interference](#assembly-interference).

### Not supported yet

No provider adapter exists: the SDK defines the detector interface and does not ship a vendor integration, which needs an owner decision. Interpreting a design from an image is not implemented. Plain-text instructions in a fixed vocabulary can be turned into a geometry document locally (see [Text instructions](#text-instructions)); free-form natural language cannot. `DetectionWorkflow` and `GeometryGenerationWorkflow` are independent and are combined by the application.

## Text instructions

`shapein3d.instructions.parse_instructions(text)` turns plain-text geometry instructions into a validated `GeometryDocument`, and `shapein3d.workflows.generate_from_instructions(text, workflow=...)` runs the result through `GeometryGenerationWorkflow`. The parser is rule-based and deterministic: it recognises the fixed vocabulary below and rejects everything else with a structured diagnostic. It is not natural-language understanding, never guesses a missing dimension, runs entirely in your process, makes no network request, uses no AI model or service, needs no API key and never executes the text.

### Usage

```python
from shapein3d.contracts import ExportFormat, LengthUnit
from shapein3d.instructions import InstructionErrorCategory, InstructionErrorCode, parse_instructions
from shapein3d.workflows import GeometryGenerationWorkflow, generate_from_instructions

result = parse_instructions("Create a rectangular box with length 100 mm, width 50 mm and height 30 mm.")
(statement,) = result.statements
assert (statement.action.value, statement.shape, statement.object) == ("create", "box", "box_1")
assert [(v.name, v.value, v.given) for v in statement.values] == [
    ("length", 100.0, "100 mm"), ("width", 50.0, "50 mm"), ("height", 30.0, "30 mm"),
]
document = result.document_or_raise()  # a GeometryDocument, already validated by compile_geometry
assert document.unit is LengthUnit.MM and document.coordinate_convention == "shapein3d_rh_z_up_v1"

# Several statements: create, transform and name objects, then generate and export locally.
text = (
    "a tube with outer diameter 40 mm, wall thickness 3 mm and height 60 mm named sleeve. "
    "move it up 30 mm. rotate it 90 degrees about the x axis. "
    "a cone with radius 10 mm and height 15 mm. move the cone right 50 mm."
)
generated = generate_from_instructions(text, workflow=GeometryGenerationWorkflow(export_format=ExportFormat.STL))
assert generated.ok
assert [o.name for o in generated.generation.outputs] == ["cone_1", "sleeve"]
assert all(o.verification.verified and o.export.result.verified for o in generated.generation.outputs)

# Problems are reported, never guessed at or raised.
missing = parse_instructions("a box with length 10 mm and width 5 mm")
assert missing.document is None
assert missing.diagnostics[0].code is InstructionErrorCode.MISSING_PARAMETER
assert missing.diagnostics[0].category is InstructionErrorCategory.INVALID
unsupported = parse_instructions("make a gear with 20 teeth")
assert unsupported.diagnostics[0].category is InstructionErrorCategory.UNSUPPORTED
```

### Vocabulary

One statement does one thing. Statements end at `.`, `;`, `!`, `?`, a line break or `then`, and a new statement starts at an action verb after `and` or a comma ("create a cube and move it up 5 mm").

| Shape | Words | Parameters (one from each group) | Generated as |
|---|---|---|---|
| `box` | box, cuboid, block, rectangular box, rectangular prism | length; width; height, or `L x W x H` | `BoxNode`: length along X, width along Y, height along Z |
| `cube` | cube | side (side length, edge, size), or one value: `a 20 mm cube` | `BoxNode` with three equal sides |
| `cylinder` | cylinder | radius or diameter; height (or length) | `CylinderNode` along Z |
| `sphere` | sphere, ball | radius or diameter | `SphereNode` |
| `cone` | cone | radius or diameter (of the base); height | `ConeNode` along Z, apex up |
| `tube` | tube, pipe, hollow cylinder | outer radius or outer diameter; inner radius, inner diameter or wall thickness; height | `TubeNode` along Z |
| `plate` | plate, plane, slab, sheet | length; width; thickness, or `L x W x T` | `BoxNode`: a plane is generated as a thin plate and needs a thickness |

Values follow the parameter (`radius 5 mm`, `radius of 5 mm`, `radius = 5 mm`) or precede an adjective (`100 mm long`, `50 mm wide`, `30 mm high`, `2 mm thick`). Every shape is centred on the origin in the SDK's right-handed, Z-up convention.

| Action | Examples |
|---|---|
| create (`create`, `make`, `add`, `build`, `generate`, `draw`, `model`, `place`, `insert`, or no verb) | `a 100 x 50 x 30 mm box named base`, `add a cylinder of diameter 10 mm and height 40 mm called pin` |
| move (`move`, `translate`, `shift`) | `move it up 10 mm`, `move the pin by x 20 mm, y -5 mm`, `translate base by (0, 0, 15) mm`, `move the cone 5 mm along x`. Relative only. right/left = +X/-X, forward/back = +Y/-Y, up/down = +Z/-Z |
| rotate (`rotate`, `turn`) | `rotate it 90 degrees about the z axis`, `rotate the plate by 0.5 rad around x clockwise`, `turn it 30° about y`. Positive is counterclockwise looking from the positive end of the axis |
| scale (`scale`, `resize`) | `scale it by 2`, `scale it by 150%`, `scale the box by x 2, z 0.5` (an axis not mentioned keeps factor 1) |
| subtract (`subtract`, `cut`, `remove`) | `subtract the pin from the base`: the result keeps the name `base` |
| union (`union`, `combine`, `join`, `unite`, `fuse`) | `combine base and pin`, `join a and b named part` |
| intersect | `intersect the box with the sphere` |
| place (`place`, `put`, `position`) | `place post on top of base centered`, `place the cylinder 10 mm to the right of the box`, `put support above base with a gap of 10 mm`. See [Spatial composition](#spatial-composition). `place a ...`, `place 10 mm ...` and a `place` statement without a relationship still create |
| center (`center`, `centre`) | `center component on base` (resting on top, centred on X and Y), `center the hole in the block` (centred on X, Y and Z) |
| align | `align lid with box along x and y`, `align lid with the top of box`, `align a with the left and back of b` |
| default unit | `units: mm`, `use inches`, `all dimensions in cm`: later values without a unit use it |

Objects are named with `named <name>` or `called <name>` (letters, digits, `_` and `-`, case-insensitive), or get the shape and a number (`box_1`). A later statement refers to an object by name, by `the <shape>` (or just the shape word) when exactly one live object has that shape, or by `it`, the object of the previous statement. The operands of a Boolean other than the one whose name the result keeps are consumed. Every object that is not consumed is an output.

### Units

Lengths need a unit: `mm`, `cm`, `m`, `in`, `ft` and their spellings (`millimetres`, `inches`, ...). `in` right after a number means inches. A value without a unit is `missing_unit` unless the caller passes `default_unit` or the text sets one. The document unit is `default_unit` when given, otherwise the first unit the text uses; other units are converted with the exact factors of `shapein3d.geometry.units` and rounded once. Angles need `degrees` (`deg`, `°`) or `radians` (`rad`) and are stored in radians.

### Diagnostics

Every problem is an `InstructionDiagnostic` with a `code`, a `category`, a fixed `message`, the `statement` index, the character range (`start`, `end`, `found`) and a short `detail`. All problems are reported together; a statement that refers to an object whose creation already failed is skipped without a second error. `document` is `None` whenever there is a diagnostic.

| Category | Codes | Meaning |
|---|---|---|
| `unsupported` | `unsupported_instruction`, `unsupported_shape`, `unsupported_parameter`, `unsupported_relationship` | The text is outside the vocabulary. Rephrase it with the words above, or build a `GeometryDocument` directly. |
| `invalid` | `empty_input`, `missing_parameter`, `conflicting_parameter`, `invalid_dimension`, `missing_unit`, `invalid_unit`, `invalid_name`, `duplicate_name`, `unknown_reference`, `ambiguous_reference`, `consumed_reference`, `no_geometry`, `invalid_specification` | The instruction was understood but cannot be built as asked. `invalid_specification` means `compile_geometry` rejected the document (for example a dimension above `CompilerLimits.max_length`); its diagnostics are in `compiler_diagnostics`. |
| `limit` | `limit_exceeded` | More than `InstructionLimits` allows (20,000 characters, 500 statements, 200 objects by default). |

### Determinism and limits

The same text and options always give the same result, and the plan compiled from it has the same digest on every platform: parsing uses no randomness, no clock and no floating-point function beyond exact unit factors and the degree-to-radian multiplication. Parsing is one linear pass over the text. A Boolean needs a `mesh_boolean` kernel at generation time, as everywhere in the SDK, for example the local `TrimeshManifoldKernel` (the `geometry-mesh` extra); without one it fails with `kernel_unavailable`. Not supported: absolute positions ("move it to ..."), hollow boxes, fillets, holes as features, patterns, and every shape not listed above. Positions relative to other objects are supported with the relationships of [Spatial composition](#spatial-composition) only.

## Spatial composition

Several named objects can be positioned relative to one another by the bounds of their actual geometry: `place post on top of base centered`. Each placement is a `PlaceNode` in the `GeometryDocument` (`op` `place`), so it is compiled, ordered, executed, verified and exported like every other operation, and it runs entirely locally with no engine beyond the built-in transform kernel. This is deterministic composition with a fixed vocabulary, not design interpretation: the SDK does not infer what an assembly should look like, does not choose positions for you, and rejects relationships it does not define.

```python
from shapein3d.compiler import AxisPlacement, BoxNode, CylinderNode, GeometryDocument, OutputSelection, PlaceNode, PlacementMode, compile_geometry
from shapein3d.executor import execute_plan
from shapein3d.instructions import InstructionErrorCode, parse_instructions
from shapein3d.workflows import generate_from_instructions

text = (
    "Create a box with length 100 mm, width 60 mm and height 10 mm named base. "
    "Create a cylinder with radius 5 mm and height 30 mm named post. "
    "Place post on top of base centered. "
    "Create another 10 mm cube named cap. Place cap on post centered. "
    "Create a 20 mm cube named spacer. Place spacer 5 mm to the right of base."
)
assembly = generate_from_instructions(text)
assert assembly.ok and all(o.verification.verified for o in assembly.generation.outputs)
bounds = {o.name: o.mesh.bounds for o in assembly.generation.execution.outputs}
assert bounds["post"].min_corner.z == bounds["base"].max_corner.z == 5.0  # resting on the base's top
assert bounds["cap"].min_corner.z == bounds["post"].max_corner.z == 35.0
assert bounds["spacer"].min_corner.x - bounds["base"].max_corner.x == 5.0  # a 5 mm gap
(placed,) = [s for s in assembly.interpretation.statements if s.object == "post" and s.action.value == "place"]
assert placed.reference == "base" and [(r.axis, r.mode.value) for r in placed.placement] == [("x", "center"), ("y", "center"), ("z", "after")]

# The same placement, written as IR: the translation is computed when the plan executes.
document = GeometryDocument.create(
    nodes=[
        BoxNode(id="base", size_x=100, size_y=60, size_z=10),
        CylinderNode(id="post", radius=5, height=30),
        PlaceNode(id="post.on_base", input="post", reference="base", axes=(
            AxisPlacement(axis="z", mode=PlacementMode.AFTER),
            AxisPlacement(axis="x", mode=PlacementMode.CENTER),
            AxisPlacement(axis="y", mode=PlacementMode.CENTER),
        )),
    ],
    outputs=[OutputSelection(name="base", node="base"), OutputSelection(name="post", node="post.on_base")],
)
executed = execute_plan(compile_geometry(document).plan_or_raise()).raise_for_errors()
record = next(step for step in executed.provenance.steps if step.op == "place")
assert (record.offset.x, record.offset.y, record.offset.z) == (0.0, 0.0, 20.0)  # provenance keeps the translation

# Relationships outside the vocabulary are reported, never approximated.
rejected = parse_instructions("a 20 mm cube named desk. a 5 mm cube named lamp. place lamp next to desk")
assert rejected.diagnostics[0].code is InstructionErrorCode.UNSUPPORTED_RELATIONSHIP
```

### Semantics

Every placement moves one object (the *subject*) relative to another (the *reference*), measured on the axis-aligned bounding boxes of both objects' executed meshes in world space, after every earlier statement or node: existing translations, rotations, scales and Booleans are included. With the subject's bounds `[s0, s1]` and the reference's `[r0, r1]` on an axis and a distance `d`:

| Relationship | Axis | Rule (`PlacementMode`) | Result |
|---|---|---|---|
| `right of`, `to the right of` | X | `after` | `s0 = r1 + d` |
| `left of`, `to the left of` | X | `before` | `s1 = r0 - d` |
| `in front of` | Y (forward) | `after` | `s0 = r1 + d` |
| `behind` | Y | `before` | `s1 = r0 - d` |
| `above` | Z (up) | `after` | `s0 = r1 + d` |
| `below` | Z | `before` | `s1 = r0 - d` |
| `on top of`, `on`, `onto`, `atop` | Z | `after`, touching | `s0 = r1` |
| `under`, `underneath`, `beneath` | Z | `before`, touching | `s1 = r0` |
| `centered`, `centred` | the axes the statement does not otherwise set, or `along x`, `on the x and y axes` | `center` | `(s0 + s1) / 2 = (r0 + r1) / 2` |
| `center S on R` | X, Y (or the axes named) and Z on top | `center`, `after` | centred, resting on top |
| `center S in R`, `center S with R` | X, Y, Z (or the axes named) | `center` | centres coincide |
| `align S with R along <axes>` | the axes named | `center` | centres coincide |
| `align S with the <side> of R` | left/right X, back/front Y, bottom/top Z | `min` or `max` | that side flush |

- Only the subject moves, and only along the axes the statement sets; the others keep their position. The reference does not move and is not consumed.
- The distance is the gap between the facing sides. It is zero by default, never negative (overlap is rejected), and is written before the relationship (`5 mm to the right of base`) or after it (`above base with a gap of 10 mm`, `with a 10 mm gap`), in any length unit; it is converted exactly to the document unit. Touching relationships take no gap.
- One statement places against one reference object and sets each axis at most once. A later statement overrides the axes it sets, so placements chain: `place post on base. place cap on post. place cap 2 mm to the right of post`.
- A placement uses the reference as it is at that statement. Moving the reference later does not move what was placed against it.
- For a document built directly, `PlaceNode` takes one to three `AxisPlacement` rules (`axis`, `mode`, `distance`; for `center`, `min` and `max` the distance is a signed offset). The compiler checks the references, reports cycles (`circular_dependency`), and bounds every distance by `CompilerLimits.max_length`. The executor computes each translation exactly with rational arithmetic and rounds it once, records it as `StepRecord.offset`, and reports a translation that does not fit a float as `invalid_parameter`.

### Bounding boxes, not contact

A placement is a relation between axis-aligned bounding boxes. `on top of` guarantees that the subject's lowest point is at the height of the reference's highest point, not that the two surfaces touch: a cube on a sphere or a cone touches it at one point only, and a small object placed on top of a tube may sit over its hole. The boxes of rotated objects are the axis-aligned boxes of the rotated meshes, which are larger than the objects (a 2 mm cube turned 45 degrees about Z is 2.83 mm wide). Curved shapes are measured on their tessellated mesh, which lies inside the ideal surface by up to `r (1 - cos(pi / n))`. Objects are never moved apart automatically, so two placements can overlap: check the result with [Assembly interference](#assembly-interference). Placement itself simulates no physics, avoids no collisions, analyses no strength or load, and does not judge whether an assembly can be manufactured.

### Not supported

Proximity and containment words (`next to`, `beside`, `near`, `inside`, `around`, `between`, `against`, `over`) give `unsupported_relationship`. Relationships to two objects in one statement, oriented bounding boxes, surface contact, absolute positions and automatic layout are not supported. Free-form design descriptions, images and multi-view reconstruction are separate milestones (M012B, M012B-T02).

## Assembly interference

`shapein3d.geometry.analyze_interference(a, b)` decides exactly how two meshes relate in space, and `shapein3d.verification.verify_assembly(components, spec)` applies it to every pair of named components of an assembly. Both are pure Python, deterministic and local: no optional library, network or service. The classification uses the stored float coordinates exactly (rational arithmetic where the float filter cannot decide) and has no tolerance (ADR-005).

```python
from shapein3d.geometry import InterferenceKind, analyze_interference, tessellate_box, tessellate_sphere
from shapein3d.verification import AssemblySpec, CheckStatus, VerificationOutcome, verify_assembly
from shapein3d.workflows import GenerationFailureCode, GeometryGenerationWorkflow, generate_from_instructions

# Two meshes: a ball inside a box is 'contained' (the first operand is inside the second).
assert analyze_interference(tessellate_sphere(1.0), tessellate_box(3, 3, 3)).kind is InterferenceKind.CONTAINED

# An assembly from text: the post rests on the base, the lid was pushed 2 mm into it.
text = (
    "a 100 x 60 x 10 mm plate named base. a cylinder with radius 5 mm and height 30 mm named post. "
    "place post on top of base centered. a 10 mm cube named lid. place lid 10 mm to the right of post. "
    "place lid on top of base. move lid down 2 mm."
)
generated = generate_from_instructions(text)
components = {o.name: o.mesh for o in generated.generation.execution.outputs}
report = verify_assembly(components)
assert report.outcome is VerificationOutcome.FAILED
by_pair = {(p.first, p.second): p for p in report.pairs}
assert by_pair["base", "post"].kind is InterferenceKind.TOUCHING          # contact is advisory
assert by_pair["base", "post"].check.status is CheckStatus.WARNING
assert by_pair["base", "lid"].kind is InterferenceKind.INTERSECTING       # 2 mm of overlap
assert by_pair["base", "lid"].analysis.overlapping_count + by_pair["base", "lid"].analysis.crossing_count > 0
assert by_pair["lid", "post"].kind is InterferenceKind.SEPARATE

# In the generation workflow the check is opt-in and, by default, blocks export on failure.
blocked = generate_from_instructions(text, workflow=GeometryGenerationWorkflow(assembly=AssemblySpec()))
assert blocked.generation.failure.code is GenerationFailureCode.ASSEMBLY_INTERFERENCE_FAILED
assert blocked.generation.assembly.outcome is VerificationOutcome.FAILED
```

### Kinds

| Kind | Meaning | `verify_assembly` status |
|---|---|---|
| `separate` | The meshes share no point. | `passed` |
| `touching` | The surfaces meet at points, along segments, or face to face with the solids on opposite sides; nothing passes through and nothing is inside the other. | `warning`; `failed` with `touching_is_failure=True` |
| `intersecting` | The volumes overlap: triangles cross, coplanar triangles with the same outward normal overlap (a part flush inside another), or a surface point of one solid is strictly inside the other. | `failed` |
| `contains` | The first mesh contains the second. | `failed` |
| `contained` | The first mesh is contained in the second. | `failed` |
| `indeterminate` | No conclusion; `reason` is an `InterferenceReason`. | `not_run` (`interference_indeterminate`) |

`InterferenceAnalysis` also counts the triangle pairs by contact (`crossing_count`, `overlapping_count`, `face_contact_count`, `touching_count`) with up to ten example face pairs of each, and records whether each mesh is a valid solid and how many vertices were found inside or outside the other. Triangles of the two meshes are always compared as two separate meshes: equal vertex indices mean nothing across meshes.

### How it decides

1. An empty mesh, different units (`unit_mismatch`; nothing is converted) or more faces than `max_faces` give `indeterminate`.
2. Meshes whose closed bounding boxes do not meet are `separate`.
3. A grid finds the triangle pairs whose boxes overlap; each is classified exactly. A crossing or same-normal overlap is `intersecting`, also when a limit stops the search later (the analysis is then `indeterminate` in status but `intersecting` in kind, with lower-bound counts).
4. Otherwise both meshes must be valid solids: no degenerate or duplicate faces, closed, edge- and vertex-manifold, outward and consistently wound, free of self-crossings, one connected component (`SOLID_REQUIREMENTS`). Otherwise `invalid_solid`, `multiple_components` or `solid_unverified`.
5. Containment: each vertex of one mesh inside the other's bounds is located exactly with `locate_point` (a segment to a point beyond the mesh, counting signed crossings; segments through an edge or a vertex are replaced by the next of a fixed list of directions). A vertex strictly inside together with one strictly outside proves an overlap; vertices inside only (and none of the other mesh inside it) give `contains` or `contained`. A mesh all of whose vertices lie on the other's boundary gives `unresolved_containment`.
6. A contact where a surface may pass through the other at an edge or a vertex without any crossing pair gives `unresolved_contact` instead of a guess. Otherwise `touching` or `separate`.

### Limits

`InterferenceLimits` bounds the work by counts, never by time: `max_pairs` (10,000 pairs per assembly; further pairs are `not_run` with `pair_limit` and counted in `unanalysed_pair_count`), `max_faces` (100,000 per mesh), `max_bbox_checks` (30,000,000), `max_pair_tests` (500,000) and `max_point_tests` (5,000,000), shared by all pairs of one `verify_assembly` call, and `max_grid_entries` (2,000,000 per pair). A limit gives `indeterminate` and never `separate`. The validity check of each component runs once per call, under `IntegrityLimits`.

### Assembly reports

By default every unordered pair of distinct components is checked; `AssemblySpec(pairs=(("base", "lid"),))` checks only the listed pairs. Pairs are written `(first, second)` with the smaller name first and sorted, so the order of the input does not matter. Self-pairs, duplicate pairs, unknown names and repeated component names raise `ValueError`. `AssemblyVerificationReport.outcome` is `failed` if any pair failed, `incomplete` if any pair is `not_run` (or there is no pair), and `verified` otherwise; touching warnings do not prevent `verified`. Work, memory, face and numeric limits carry the `kernel_limit` failure class.

### Exact coordinates, and what is not provided

The stored coordinates are what is classified. Transforms and tessellation round coordinates, so two surfaces that touch in exact arithmetic can come out a float step apart (`separate`) or overlapping by one (`intersecting`); a placement by the bounds of exactly representable boxes keeps exact contact. There is no tolerance in this version. The decision rules are of triangle pairs and vertices, and pass-through contacts are reported as indeterminate rather than guessed; the tests compare the decisions with an exhaustive pair search and with sampled volumes, but no formal proof is claimed for every degenerate polyhedral configuration. Not provided here: interference volumes, cavities and multi-shell solids, collision avoidance, physics, load and manufacturability analysis. Minimum clearance (a distance measurement) is the next section.

## Assembly clearance

Interference asks whether two components share space; clearance asks whether their surfaces are at least a required distance apart. `shapein3d.geometry.minimum_distance(a, b)` measures the exact minimum distance between two meshes' surfaces, and `verify_assembly` checks it for every requested pair when `AssemblySpec(clearance=ClearanceRequirement(...))` is given. Each pair then has two separate checks: `assembly_interference` (unchanged) and `assembly_clearance`. Pure Python, deterministic, local, no tolerance (ADR-006).

```python
from decimal import Decimal

from shapein3d.contracts import LengthUnit, Vector3D
from shapein3d.geometry import ClearanceLimits, minimum_distance, tessellate_box
from shapein3d.verification import (
    AssemblySpec,
    CheckStatus,
    ClearanceOutcome,
    ClearanceOverride,
    ClearanceRequirement,
    VerificationOutcome,
    verify_assembly,
)
from shapein3d.workflows import GenerationFailureCode, GeometryGenerationWorkflow, generate_from_instructions


def cube(size, x):  # a cube of `size` mm centred on (x, 0, 0)
    mesh = tessellate_box(size, size, size)
    return mesh.model_copy(update={"vertices": tuple(Vector3D(x=v.x + x, y=v.y, z=v.z) for v in mesh.vertices)})


left, middle, right = cube(20, 0), cube(20, 25), cube(10, 43)  # gaps: left/middle 5 mm, middle/right 3 mm

distance = minimum_distance(middle, right)  # exact, in the meshes' unit squared
assert distance.exact_squared_distance == (9, 1) and distance.approximate_distance == 3.0

# 0.4 cm is exactly 4 mm. middle/right are 3 mm apart: a violation.
requirement = ClearanceRequirement(minimum=Decimal("0.4"), unit=LengthUnit.CM)
report = verify_assembly({"left": left, "middle": middle, "right": right}, AssemblySpec(clearance=requirement))
outcomes = {(p.first, p.second): p.clearance.outcome for p in report.pairs}
assert outcomes[("left", "middle")] is ClearanceOutcome.SATISFIED
assert outcomes[("middle", "right")] is ClearanceOutcome.VIOLATED
assert report.outcome is VerificationOutcome.FAILED and report.failed == ()  # interference passed; clearance failed

# A per-pair override (in the requirement's unit) takes precedence; equality satisfies.
relaxed = ClearanceRequirement(minimum="0.4", unit=LengthUnit.CM, overrides=(ClearanceOverride(pair=("right", "middle"), minimum="0.3"),))
assert verify_assembly({"left": left, "middle": middle, "right": right}, AssemblySpec(clearance=relaxed)).verified

# A measurement that a limit stops is undetermined, never a pass.
tight = ClearanceRequirement(minimum=4, unit=LengthUnit.MM, limits=ClearanceLimits(max_rational_bits=1))
pair = verify_assembly({"left": left, "middle": middle}, AssemblySpec(clearance=tight)).pairs[0]
assert pair.clearance.outcome is ClearanceOutcome.UNDETERMINED and pair.clearance_check.status is CheckStatus.NOT_RUN

# In the generation workflow a clearance violation blocks export with its own code.
text = (
    "a 20 mm cube named alpha. a 20 mm cube named beta. place beta 5 mm to the right of alpha. "
    "a 10 mm cube named gamma. place gamma 3 mm to the right of beta."
)
blocked = generate_from_instructions(text, workflow=GeometryGenerationWorkflow(assembly=AssemblySpec(clearance=requirement)))
assert blocked.generation.failure.code is GenerationFailureCode.ASSEMBLY_CLEARANCE_FAILED
```

### Required values and units

`ClearanceRequirement(minimum, unit, overrides=(), limits=ClearanceLimits())`. `minimum` is a `Decimal`, an `int` or a decimal string (`"0.2"`); a `float`, a `bool`, NaN, an infinity, a negative value, more than 100 digits or an exponent beyond ±100 is rejected (`ValidationError`), because the float `0.2` is not the decimal 0.2. JSON carries the value as a decimal string. `unit` is required (`mm`, `cm`, `m`, `in`, `ft`). The value is converted exactly into the meshes' unit: `R = Fraction(minimum) * unit_factor(unit, mesh_unit)`, so `Decimal("0.2")` cm is exactly 2 mm and 1 in is exactly 127/5 mm. Nothing is rounded.

`ClearanceOverride(pair=(name, name), minimum=...)` sets the minimum of one unordered pair, in the requirement's unit; pairs are stored as `(smaller, larger)` and sorted. A self-pair or a pair listed twice is a `ValidationError`; an override naming an unknown component, or a pair excluded by an explicit `AssemblySpec.pairs`, raises `ValueError` in `verify_assembly` (in the workflow: `unknown_spec_output`, and `ValueError` from the constructor for an excluded pair). There are no rules or inheritance beyond "override, else the default".

### Decision

The search reports exact bounds `L2 <= d2 <= U2` of the squared distance as reduced fractions (`lower_squared_distance`, `upper_squared_distance`; `exact_squared_distance` only when complete). The comparison is with `R2 = R * R`, exact; `approximate_distance` is a correctly rounded float for display and never decides anything.

| Interference | Clearance outcome | `assembly_clearance` status |
|---|---|---|
| `intersecting`, `contains`, `contained` | `violated` for every `R`, including 0 | `failed` (`execution_error`) |
| `touching` | `satisfied` if `R = 0`, else `violated` | `passed` / `failed` |
| `separate` | `violated` if `U2 < R2`; `satisfied` if `L2 >= R2`; else `undetermined` | `passed` / `failed` / `not_run` |
| `indeterminate` | `violated` if `U2 < R2`; else `undetermined` | `failed` / `not_run` |
| different units, or the pair was not analysed | `undetermined` | `not_run` (`clearance_undetermined`, or `pair_limit`) |

`undetermined` carries the reason `clearance_undetermined` and, when a limit or `numeric_range` caused it, the failure class `kernel_limit`. An incomplete search still proves what its bounds prove: `L2 >= R2` satisfies and `U2 < R2` violates without the exact value. `touching_is_failure` applies to the interference check only.

### How the distance is measured

Every coordinate of both meshes is an integer in one common power-of-two unit (exact for floats). Each face is the shape it really is: a triangle, or the segment or point a zero-area face is; nothing is skipped. Two shapes that meet (an exact contact test) are at 0; otherwise the distance is the minimum of the vertex-to-triangle and edge-to-edge distances, as exact fractions. A bounding-volume hierarchy of each mesh (faces in a canonical order, median splits, leaves of at most 4 faces) is searched best first with the exact squared distance between integer boxes as the lower bound; the queue order `(bound, node of a, node of b)` is total and platform-independent, and a pair is pruned only when its bound is at least `U2`. Results, counters and closest faces do not depend on the order of vertices or faces.

### Limits

`ClearanceLimits` bounds the work by counts, never by time: `max_faces` (100,000 per mesh), `max_bvh_nodes` (400,000), `max_node_pairs` (2,000,000) and `max_exact_tests` (200,000), shared by all measurements of one `verify_assembly` call (one `ClearanceSession`, which also builds each component's hierarchy once), `max_queue_entries` (1,000,000 per measurement) and `max_rational_bits` (20,000 bits per integer, checked from the coordinates before any arithmetic). Every limit is checked before the step it bounds, so a stopped search keeps valid bounds. The defaults are provisional; measured on Windows (Python 3.12): two 9,800-face spheres 1 mm apart need 318 node pairs and 180 exact tests (about 0.5 s with the hierarchies), two parallel 7,200-triangle plates 21,215 node pairs and 9 exact tests.

### Reports and the workflow

`AssemblyPairResult.clearance` is a `ClearanceMeasurement` (`required`, `unit`, `overridden`, `required_squared`, `basis`, `distance`, `outcome`) and `clearance_check` its `CheckResult`; `AssemblyVerificationReport.clearance` is the requirement used, and `clearance_failed` and `clearance_not_run` list pairs. `outcome` covers both checks of every pair: `failed` if any failed, `incomplete` if any is `not_run` or there is no pair, else `verified`. In `GeometryGenerationWorkflow(assembly=AssemblySpec(clearance=...))` a failed interference check stops the run with `assembly_interference_failed`, otherwise a failed clearance check with `assembly_clearance_failed`, otherwise an incomplete report with `assembly_verification_incomplete`; nothing is exported. With `assembly_blocks_export=False` the report is kept unchanged and the outputs are exported. A plan with one output has no pair and is not blocked. Without `clearance`, every result and its serialization are exactly those of M014-T01.

### What it is not

The distance is between the stored, tessellated surfaces: a sphere's facets, not the ideal sphere. It is the Euclidean surface distance only: no swept or directional clearance, no motion, collision avoidance, tolerance stack-up or physics. There is no threshold-only fast path yet; the minimum is always measured. Adversarial inputs with many equally distant faces (two finely tessellated parallel plates) cost node pairs in proportion to the tied pairs, bounded by the limits.

## Installation

The SDK is not published on PyPI yet. Install it from a clone of the repository, as a regular package (`pip install packages/shapein3d-sdk`), as an editable development install (below), or from a wheel you build: `python -m pip install build`, then `python -m build --wheel packages/shapein3d-sdk` and `python -m pip install packages/shapein3d-sdk/dist/shapein3d_sdk-<version>-py3-none-any.whl`. The wheel is pure Python and works on every platform with Python 3.12 or later.

From the repository root, inside the project virtual environment (editable, for development):

```powershell
.\.venv\Scripts\python.exe -m pip install -e .\packages\shapein3d-sdk
```

The SDK requires Python 3.12 or later. Its runtime dependencies are Pydantic v2 (`pydantic>=2,<3`) and idna (`idna>=3.19,<4`), which pip installs automatically. Both are used by the `contracts` layer, and so by `ingestion`, which builds contracts; `core` uses the standard library and imports neither. `ingestion` adds no dependencies of its own.

Image preparation needs Pillow, which is optional and is installed with the `images` extra (`Pillow>=13.0.0,<14.0.0`):

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".\packages\shapein3d-sdk[images]"
```

Without the extra, the SDK installs and imports normally: importing `shapein3d` or `shapein3d.intelligence` never imports Pillow. Only the default image preparation is unavailable. `prepare_image()` needs the extra, and so does `detect_image()` when it uses its default preparer, because it calls `prepare_image()`. An application that cannot or does not want to install Pillow can still use `detect_image()` by passing its own `image_preparer`, an object whose `prepare(media, data)` returns a valid `PreparedImage` (see [Image preparation](#image-preparation)). Without the extra and without a custom preparer, `detect_image()` raises `IntelligenceError` with code `image_support_unavailable` before any provider call.

Mesh geometry needs NumPy, Trimesh and Manifold3D, which are optional and are installed with the `geometry-mesh` extra (see [Mesh geometry engine adapter](#mesh-geometry-engine-adapter)). Without it, the SDK installs and imports normally and `TrimeshManifoldKernel()` raises `kernel_unavailable`. Primitives, transforms, compilation, execution without Booleans, verification, export, mesh simplification and mesh repair need no extra.

On Linux and macOS, use the interpreter of your virtual environment, for example `.venv/bin/python -m pip install -e packages/shapein3d-sdk`, and quote the extras, for example `.venv/bin/python -m pip install -e "packages/shapein3d-sdk[geometry-mesh]"`.

### Building and checking the wheel

`scripts/verify_distribution.py` (run from `packages/shapein3d-sdk`, needs `pip install build` and network access) builds the wheel, checks that it contains every subpackage and `py.typed` and no tests or caches, installs it into a fresh virtual environment without extras and runs `scripts/distribution_smoke.py none` (imports every module without loading NumPy, Trimesh, Manifold3D or Pillow, then primitives, transform, compile, execute, verify, and export to STL, OBJ, PLY and GLB with read-back, and confirms that a Boolean fails with `kernel_unavailable`), then installs it into a second fresh environment with the `geometry-mesh` extra and runs the same smoke with a real Boolean, whose volume must equal the analytic value within `1e-6` and whose result must export and read back in every format. In the environment without extras it also runs the [Quickstart](#quickstart) example with `python -I` from outside the source tree, after checking that `shapein3d` is imported from that environment's `site-packages` and that the installed metadata version equals `shapein3d.__version__`. It builds the source distribution too, checks its contents, and requires a wheel built from it to contain exactly the files of the directly built wheel. `tests/test_package_installation.py` runs the smoke, the Quickstart and the archive inspections offline, and runs the whole procedure when `SHAPEIN3D_VERIFY_DISTRIBUTION=1` is set. How versions and releases are handled is in [docs/development/RELEASING.md](../../docs/development/RELEASING.md).

### Running the tests

The tests need `pytest` (`pip install pytest`). From `packages/shapein3d-sdk`: `python -W error::DeprecationWarning -m pytest -q`. Tests that need the `images` or `geometry-mesh` extra skip when it is missing, each with a fixed reason. The example `examples/parametric-model-generation/generate_bracket.py` needs the extra and is exercised by `tests/test_package_installation.py`.

### Development checks

CI (`.github/workflows/sdk-ci.yml`) runs the suite in three configurations (no extra, `images`, and `images` with `geometry-mesh`) on Ubuntu and Windows and in two (no extra, every extra) on macOS, plus Ruff, strict mypy against `mypy-baseline.txt`, a cross-platform determinism comparison and the distribution check. The pinned tool and dependency versions are in `requirements/constraints.txt`. [docs/development/CI.md](../../docs/development/CI.md) lists the local commands for each, the skip reasons each configuration allows, and what the determinism tests guarantee.

## Module organization

The public import namespace is `shapein3d`. Source code lives under `src/shapein3d/`.

| Module | Responsibility |
|---|---|
| `core` | Shared foundations: errors, configuration, logging (implemented) |
| `contracts` | Data structures exchanged between modules (implemented) |
| `ingestion` | Turning uploaded media into media input contracts (upload ingestion implemented; URL fetching, image decoding and video probing are not) |
| `intelligence` | Analysis of inputs and design intent (image preparation, with the optional `images` extra, and media reading and verification, normalization of provider detection output, and single-image detection with `detect_image()` implemented; the resumable detection workflow, review handling and any real provider adapter are not) |
| `providers` | Provider-neutral request and response types, the provider errors and the `ObjectDetector` protocol. Applications supply the concrete adapters; the SDK contains no vendor adapter (see [Providers](#providers)). |
| `compiler` | The geometry compiler: the geometry IR (`GeometryDocument`), graph, type and parameter validation, and deterministic `ExecutionPlan`s (implemented; plans are run by `executor`, see [Geometry compiler](#geometry-compiler)) |
| `executor` | Running compiled plans: `execute_plan()` with a closed operation table, kernels and a geometry resolver supplied by the application, limits, provenance and structured diagnostics (implemented, see [Executing plans](#executing-plans)) |
| `geometry` | Creating and measuring 3D geometry. `Mesh3D`, mesh validation, topology and integrity analysis, the geometry-kernel protocols, mesh simplification (`QuadricSimplificationKernel`) and mesh repair (`DeterministicRepairKernel`) are implemented; Booleans need the optional adapter, and STL, OBJ and PLY bytes are read by `shapein3d.geometry.formats` (see [Meshes and geometry kernels](#meshes-and-geometry-kernels), [Mesh simplification](#mesh-simplification) and [Reading mesh files](#reading-mesh-files)). The 3D value contracts it consumes live in `contracts`. |
| `verification` | Checking meshes: integrity checks and dimension checks against a `VerificationSpec`, with `not_run` for anything that cannot be decided (implemented, see [Verification](#verification)) |
| `checkpoints` | Moving a saved workflow state forward (`apply_reviews()` and its errors implemented) |
| `workflows` | End-to-end pipelines that combine the modules above (`DetectionWorkflow`, `GeometryGenerationWorkflow` and `generate_from_instructions` implemented; see [Detection workflow](#detection-workflow), [Generation workflow](#generation-workflow) and [Text instructions](#text-instructions)) |
| `assets` | Asset metadata, content digests and verified reads (contracts and pure functions implemented; no storage) |
| `versioning` | Append-only revision history with compare-and-swap sequence checks (`append_revisions()` implemented; no storage) |
| `exporters` | Writing a `Mesh3D` to STL, OBJ, PLY and GLB bytes or to your sink, with limits, explicit units and read-back verification (implemented, see [Exporting meshes](#exporting-meshes)) |
