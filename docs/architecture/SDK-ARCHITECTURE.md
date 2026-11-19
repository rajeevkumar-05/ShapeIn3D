# SDK architecture

This document describes the SDK in `packages/shapein3d-sdk` as implemented. The import rules below are enforced by `tests/test_import_boundaries.py`, which parses the source with `ast`.

## Layers

| Layer | Packages | Role |
|---|---|---|
| 0. Foundations | `core`, `contracts` | Exceptions, configuration, logging; immutable Pydantic contracts (`ContractModel`), including the 3D value contracts and the coordinate convention (right-handed, +Z up, millimetres, radians). Import no other SDK package. |
| 1. Domain services | `ingestion`, `providers`, `checkpoints`, `assets`, `versioning`, `compiler`, `geometry` | Each uses layer 0 only. `ingestion` turns uploaded bytes into media contracts. `providers` defines the detector protocol and its validation. `checkpoints` applies reviews. `assets` and `versioning` hold identity and history contracts and pure functions. `compiler` turns a `GeometryDocument` into a deterministic `ExecutionPlan`. `geometry` holds `Mesh3D`, tessellation, kernels, integrity analysis, simplification, repair and mesh readers. |
| 2. Services that build on layer 1 | `intelligence`, `verification`, `exporters`, `executor`, `instructions` | `intelligence` uses `providers`. `verification` and `exporters` use `geometry`. `executor` joins the compiler to geometry and uses `assets` for geometry references. `instructions` turns rule-based text into a `GeometryDocument` (compiler) with exact unit conversion (geometry). |
| 3. Workflows | `workflows` | `DetectionWorkflow` (providers, intelligence, checkpoints), `GeometryGenerationWorkflow` (compiler, executor, geometry, verification, exporters) and `generate_from_instructions` (instructions and the generation workflow). Nothing imports `workflows`. |

Applications (PartScout, SpaceFit), the API and the command-line packages are outside the SDK and are not imported by it.

## Dependency table

Rows import columns. "x" means allowed. A package may always import itself.

| | core | contracts | providers | intelligence | checkpoints | compiler | geometry | assets | verification | exporters | executor |
|---|---|---|---|---|---|---|---|---|---|---|---|
| core | | | | | | | | | | | |
| contracts | | | | | | | | | | | |
| ingestion | x | x | | | | | | | | | |
| providers | x | x | | | | | | | | | |
| intelligence | x | x | x | | | | | | | | |
| checkpoints | x | x | | | | | | | | | |
| compiler | x | x | | | | | | | | | |
| geometry | x | x | | | | | | | | | |
| assets | x | x | | | | | | | | | |
| versioning | x | x | | | | | | | | | |
| verification | x | x | | | | | x | | | | |
| exporters | x | x | | | | | x | | | | |
| executor | x | x | | | | x | x | x | | | |
| instructions | x | x | | | | x | x | | | | |
| workflows | x | x | x | x | x | x | x | | x | x | x |

`workflows` may also import `instructions`. The compiler never imports geometry or the executor, so planning has no geometry dependency. Verification and exporters never import the compiler or the executor. `instructions` never imports the executor, the providers or intelligence.

## Third-party dependencies

| Dependency | Where | Required |
|---|---|---|
| `pydantic` (>=2,<3) | `contracts` and everything that builds contracts | Yes |
| `idna` (>=3.19,<4) | `contracts` (URL host validation) | Yes |
| `Pillow` (>=13,<14) | `intelligence/images.py` only, imported inside functions | Extra `images` |
| `trimesh` (>=5.2.1,<6), `manifold3d` (>=3.5.5,<4), `numpy` (>=1.26,<3) | `geometry/adapters/_engines.py` only, imported inside functions | Extra `geometry-mesh` |

Importing the SDK never imports an optional dependency; the distribution smoke script checks this in a fresh environment. The choice of Trimesh and Manifold3D is explained in [ADR-001](ADR-001-geometry-technology-selection.md).

## Data flow of geometry generation

```text
GeometryDocument / mapping / JSON
        |  compile_geometry          (compiler: validation, limits, digest)
        v
ExecutionPlan
        |  execute_plan              (executor: closed operation table, kernels, resolver)
        v
ExecutionResult (Mesh3D + digest + provenance, or diagnostics only)
        |  verify_mesh               (verification: integrity and VerificationSpec)
        v
VerificationReport per output
        |  export_mesh / sink        (exporters: STL, OBJ, PLY, GLB; read-back check)
        v
GenerationResult (bytes, reports, or a structured failure)
```

Every stage returns a structured failure instead of raising for expected problems, and nothing is exported after a failure.

## Local-first operation

The core never needs a paid AI service, an API key, a cloud account or a network connection ([ADR-003](ADR-003-local-first-zero-paid-api.md)). There are two ways to describe geometry, both local:

1. **Deterministic generation (the default).** A `GeometryDocument` written by code or produced by the rule-based parser of `shapein3d.instructions` from text in its fixed vocabulary, then `GeometryGenerationWorkflow`: compile, execute with pure-Python kernels (and an optional local Boolean kernel), verify and export.
2. **Optional AI assistance.** The `providers` boundary lets an application pass in an object-detection adapter it chose. Nothing selects one automatically, geometry workflows take none, and a missing or failing provider cannot affect geometry operations. No local or remote model is bundled or required.

```text
"a 100 x 50 x 30 mm box named base. ..."  --parse_instructions (rule-based, local)-->  GeometryDocument
GeometryDocument (code, JSON or parser)   --GeometryGenerationWorkflow-->  verified meshes and STL, OBJ, PLY, GLB bytes
```

`tests/test_local_first.py` runs these paths in an interpreter whose audit hook blocks every network and subprocess event.

## Spatial composition

Assemblies of named parts use the same pipeline; no separate assembly system exists ([ADR-004](ADR-004-spatial-composition.md)). A placement ("place post on top of base centered") is a `place` node of the IR (`PlaceNode`: input, reference and per-axis `AxisPlacement` rules). The compiler treats the reference as a second input, so ordering, cycle detection, depth limits and the plan digest apply unchanged; it computes no geometry. The executor reads the bounding boxes of the two executed input meshes, computes the translation exactly and applies it through the `mesh_transform` kernel path, recording it in `StepRecord.offset`.

```text
"... place post on top of base centered"  --parse_instructions-->  GeometryDocument with PlaceNode
PlaceNode --compile_geometry--> PlanStep(inputs = post, base) --execute_plan--> bounds of both meshes -> translation -> moved post
```

This is deterministic composition from a fixed vocabulary, not design interpretation (M012B): it relates axis-aligned bounding boxes and does not infer layouts, avoid collisions or find surface contact.

## Assembly interference

Whether placed (or any) components occupy the same space is decided by `shapein3d.geometry.analyze_interference` and, for named components, `shapein3d.verification.verify_assembly` ([ADR-005](ADR-005-assembly-interference-verification.md)). The classification (separate, touching, intersecting, contains, contained, indeterminate) is exact on the stored coordinates, compares triangles of the two meshes as independent meshes, locates vertices with an exact point-in-solid test, and is bounded by deterministic `InterferenceLimits` shared across an assembly. `verification` still imports only `core`, `contracts` and `geometry`. The generation workflow runs it only when given an `AssemblySpec`, after per-output verification and before export:

```text
compile -> execute -> verify_mesh (each output) -> verify_assembly (optional) -> export (blocked on failure by default)
```

## Assembly clearance

The minimum distance between components ([ADR-006](ADR-006-assembly-clearance-verification.md)) is computed in `geometry` and decided in `verification`; no layer gains a dependency, and everything stays pure Python in the base installation:

- `geometry/_distance.py` (private): integer scaling of a mesh pair, exact contact tests (through `_exact`) and exact squared distances between triangles, segments and points, with a bit-length bound that is checked before any arithmetic.
- `geometry/distance.py`: `minimum_distance`, `ClearanceSession`, `ClearanceLimits` and `DistanceAnalysis`. A bounding-volume hierarchy per mesh (canonical face order, built once per session) is searched best first on exact integer box bounds with the total key `(bound, node of a, node of b)`. Every limit is checked before its step, so a stopped search keeps exact bounds `L2 <= d2 <= U2`.
- `verification/clearance.py`: `ClearanceRequirement` and `ClearanceOverride` (exact decimals, explicit unit, conversion with `unit_factor`), `ClearanceMeasurement`, `ClearanceOutcome` and the exact decision rules, in which interference takes precedence.
- `verification/assembly.py`: with `AssemblySpec.clearance`, each pair gets a `ClearanceMeasurement` and an `assembly_clearance` check next to the unchanged interference check, from one `InterferenceSession` and one `ClearanceSession` per call. Without it, results and serializations are those of M014-T01.
- `workflows/generation.py`: the existing assembly stage chooses `assembly_interference_failed`, then `assembly_clearance_failed`, then `assembly_verification_incomplete`, before export.

```text
verify_assembly, for each pair: InterferenceSession.analyze -> ClearanceSession.measure (when the decision needs it)
                                -> decide (exact, R2 from the requirement) -> assembly_interference + assembly_clearance checks
```

## End-to-end workflows outside the SDK

The real-world workflows ([docs/sdk/REAL_WORLD_WORKFLOWS.md](../sdk/REAL_WORLD_WORKFLOWS.md), M019) are applications of the SDK, not part of it: they live in `examples/real-world-workflows/`, import only public names, and add no layer, module or dependency. They use the layers in the order an application would: `geometry` (primitives, transforms), `verification` (part and assembly checks), `exporters` (bytes), then the application's own file writing and an independent read-back with `geometry.formats`; workflow C goes through `compiler`, `executor` and `workflows` instead. Application-side concerns stay in the application: where files go (sinks), which contacts are intended, and which pairs a clearance rule covers.

## Design rules

- Synchronous only; no `async`, no dynamic import, no `eval` or `exec` in the SDK.
- No paid API, credential or network connection is needed by any core operation ([ADR-003](ADR-003-local-first-zero-paid-api.md)).
- No file or network access inside the SDK. Applications supply readers, sinks, resolvers and kernels.
- Fixed-text error messages that never contain caller data.
- Contracts are immutable and reject unknown fields, NaN and infinity.
- Output is deterministic for the same inputs, kernels, settings and platform.

## Determinism across platforms

Results that use only IEEE 754 basic operations, exact rational arithmetic, `math.fsum`, float `repr` and `struct` are designed to be bit-identical on every platform: box tessellation, translation and scaling, unit conversion, the canonical mesh digest, compilation and plan digests, the exporters, the readers, the measurements, placement translations (exact rational arithmetic, rounded once) and assembly interference and clearance reports. Sphere, cylinder, cone and tube tessellation and rotations use sine and cosine correctly rounded by the SDK itself (`contracts/_trig.py`, integer arithmetic, [ADR-007](ADR-007-deterministic-trigonometry.md)), so they are bit-identical too; they no longer depend on the platform's C library. Manifold3D Boolean results are tested by measurement within a tolerance. `tests/test_cross_platform_determinism.py` pins the first group; CI compares all three groups between Ubuntu and Windows ([CI.md](../development/CI.md#cross-platform-determinism)).

## Quality gates

`.github/workflows/sdk-ci.yml` enforces the import rules and the rest of the test suite in three installation configurations on Ubuntu and Windows and two on macOS (M016), Ruff, strict mypy with a shrinking baseline, and wheel verification in fresh environments. See [CI.md](../development/CI.md).

## Known limitations

See the "Known limitations" section of the [SDK README](../../packages/shapein3d-sdk/README.md) and [SDK_ROADMAP.md](../development/SDK_ROADMAP.md).
