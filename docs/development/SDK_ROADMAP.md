# SDK Roadmap (authoritative)

Statuses: Not started, In progress, Implemented, Testing, Verified, Blocked.

## Baseline

- Base commit: 934cb56 (branch main), Python 3.12.15 venv with extras `images,geometry-mesh`.
- Command: `cd packages/shapein3d-sdk && python -W error::DeprecationWarning -m pytest -q`
- Result: 3668 passed, 33761 subtests passed, 0 failed, about 77 s.
- Without the geometry-mesh extra, 120 tests skip.

## Module status

| Module | Specification | Implementation | Tests | Integration | Documentation | Evidence |
|---|---|---|---|---|---|---|
| core | Implemented | Implemented | Verified | Verified | Verified | config, exceptions, logging; covered by tests/test_core* |
| contracts | Implemented | Implemented | Verified | Verified | Verified | Pydantic ContractModel types incl. geometry, spatial, assets, provenance |
| ingestion | Implemented | In progress | Verified | Verified | Verified | Upload sniffing and limits. No URL fetch (by design, application supplies bytes) |
| providers | Implemented | In progress | Verified | Verified | Verified | Detector protocol and request/response contracts. No real vendor adapter (M012A needs owner approval) |
| intelligence | Implemented | Implemented | Verified | Verified | Verified | Detection normalization, image handling, media access |
| checkpoints | Implemented | Implemented | Verified | Verified | Verified | Review checkpoints and errors |
| workflows | Implemented | Implemented | Verified | Verified | Verified | DetectionWorkflow and GeometryGenerationWorkflow (compile, execute, verify every output, optional export; structured failures, no export after a failure); imports compiler, executor, geometry, verification, exporters; no provider adapter or design interpretation (need owner decisions); commit 7a38f81 (FEAT-006) |
| assets | Implemented | Implemented | Verified | Verified | Verified | AssetReader, read_verified_asset |
| versioning | Implemented | Implemented | Verified | Verified | Verified | Versioning contracts |
| geometry | Implemented | Implemented | Verified | Verified | Verified | Mesh3D, validation, integrity, kernels, repair, simplification, trimesh/manifold adapter. Primitive tessellation, DeterministicTransformKernel and mesh_digest added in FEAT-002. FEAT-003 (commit 7d8d426) added measure_mesh, convert_mesh_unit, merge_meshes and the STL/OBJ/PLY byte readers with MeshReadLimits. Geometry verification added in FEAT-004 |
| compiler | Implemented | Implemented | Verified | Verified | Verified | compile_geometry produces ExecutionPlan only; plans are executed by the executor package |
| executor | Implemented | Implemented | Verified | Verified | Verified | execute_plan with closed operation table, resolver, limits, provenance; Booleans need a supplied mesh_boolean kernel; commit 37abc9b (FEAT-002) |
| verification | Implemented | Implemented | Verified | Verified | Verified | check_mesh_integrity, verify_mesh, VerificationSpec with explicit tolerances and units, not_run for undecidable checks; imports core, contracts, geometry only; commit fdd7db1 (FEAT-004) |
| exporters | Implemented | Implemented | Verified | Verified | Verified | export_mesh and export_mesh_to_sink for STL, OBJ, PLY and GLB with ExportLimits, explicit units, deterministic bytes and read-back verification; ExportFormat gained PLY; imports core, contracts, geometry only; commit bc0a577 (FEAT-005) |

## Tasks

| ID | Branch | Scope | Status |
|---|---|---|---|
| FEAT-001 | feat/task-sdk-roadmap-baseline | Baseline and this roadmap | Verified |
| FEAT-002 | feat/task-m009-t02-plan-execution (commit 37abc9b) | Plan executor | Verified |
| FEAT-003 | feat/task-m008-geometry-engine-completion (commit 7d8d426) | Geometry engine completion | Verified |
| FEAT-004 | feat/task-m010-verification (commit fdd7db1) | Verification engine (M010) | Verified |
| FEAT-005 | feat/task-m011a-mesh-exporters (commit bc0a577) | Mesh exporters (M011A) | Verified |
| FEAT-006 | feat/task-sdk-geometry-workflow (commit 7a38f81) | Generation workflow | Verified |
| FEAT-007 | not yet created | Packaging and docs | Not started |

## Known limitations and blocked items

- Real provider adapter (M012A): Blocked, needs owner decision on vendor.
- STEP export (M011B): Blocked, needs owner decision.
- Multi-view reconstruction (M012B-T02): Blocked, needs owner decision.
- Ingestion does not fetch URLs.
- The SDK is synchronous and performs no file or network access except through application-supplied readers and sinks.

## Commit log

| Commit | Message |
|---|---|
| 934cb56 | feat(sdk): add deterministic geometry compiler foundation (baseline) |
| (this commit) | docs(sdk): add authoritative SDK roadmap |
