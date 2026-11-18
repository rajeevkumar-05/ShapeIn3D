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
| ingestion | Implemented | Implemented (uploads only) | Verified | Verified | Verified | Upload sniffing and limits. No URL fetch (by design, application supplies bytes) |
| providers | Implemented | Implemented (boundary only) | Verified | Verified | Verified | Detector protocol and request/response contracts. No real vendor adapter (M012A needs owner approval) |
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
| FEAT-007 | feat/task-sdk-distribution-docs (commit 02cd748) | Packaging, documentation, distribution verification | Verified |

## Distribution verification (FEAT-007)

Environment: Linux x86_64, Python 3.12.15, uv 0.13.5. Resolved versions in the fresh environments: pydantic 2.14.3, idna 3.20, numpy 2.5.5, trimesh 5.2.1, manifold3d 3.5.5.

| Check | Command | Result |
|---|---|---|
| Compile | `python -W error -m compileall -q packages/shapein3d-sdk/src` | exit 0 |
| Whitespace | `git diff --check` | exit 0 |
| Wheel build | `cd packages/shapein3d-sdk && python -m build --wheel --outdir <dir>` | `shapein3d_sdk-0.1.0-py3-none-any.whl`, 130 files |
| Wheel contents | `scripts/verify_distribution.py` (`inspect_wheel`) | every `src/shapein3d` subpackage and `py.typed` present; no tests, scripts, benchmarks or `__pycache__`; metadata lists extras `images` and `geometry-mesh` |
| Fresh venv, no extras | `uv venv --python <3.12> venv-noextras`, `uv pip install <wheel>`, then `python -I scripts/distribution_smoke.py none --installed` from a directory outside the source tree | `smoke ok (none): shapein3d 0.1.0, 125 modules imported`. Installed: annotated-types, idna, pydantic, pydantic-core, shapein3d-sdk, typing-extensions, typing-inspection. Boolean fails with `ExecutionCode.KERNEL_UNAVAILABLE` and `TrimeshManifoldKernel()` raises `kernel_unavailable` |
| Fresh venv, geometry-mesh extra | `uv pip install "shapein3d-sdk[geometry-mesh] @ file://<wheel>"`, then `python -I scripts/distribution_smoke.py mesh --installed` | `smoke ok (mesh): shapein3d 0.1.0, 125 modules imported`. Boolean difference runs and gives a volume in the expected range |
| Whole procedure | `python scripts/verify_distribution.py` | `distribution verified`, about 5 s |
| Example | `python examples/parametric-model-generation/generate_bracket.py <dir>` | `bracket: 160 faces, volume 14000.3 mm3`, `verified: True`, `bracket.stl` 8084 bytes (expected volume 13999.0 mm3 within 2 %) |

The smoke script also checks that importing every SDK module does not import numpy, trimesh, manifold3d or Pillow.

### Full suite

Run from `packages/shapein3d-sdk` with `python -W error::DeprecationWarning -m pytest -q`.

| Environment | Result |
|---|---|
| Development venv, extras `images` and `geometry-mesh`, plus pytest and build | 3974 passed, 1 skipped, 38736 subtests passed, 0 failed, 98.6 s. The skip is the opt-in full distribution test (`SHAPEIN3D_VERIFY_DISTRIBUTION=1`); with that variable set `tests/test_package_installation.py` gives 7 passed |
| Fresh no-extras venv (scratch venv, neither `images` nor `geometry-mesh`, plus pytest) | 3711 passed, 263 skipped, 37363 subtests passed, 0 failed, 95.9 s. The skips are tests that need Pillow or the geometry-mesh extra, and the opt-in distribution test |

Progress of the suite across the stacked branches (with extras): baseline 3668 passed; FEAT-006 branch 3967 passed; this branch 3974 passed, 1 skipped (6 always-run tests in `tests/test_package_installation.py`, 1 PLY regression test, and 1 opt-in skip).

## Known limitations and blocked items

- Real provider adapter (M012A): Blocked, needs owner decision on vendor.
- Design interpretation workflow (M012B), including multi-view reconstruction (M012B-T02): Blocked, needs owner decision.
- STEP export (M011B): Blocked, needs owner decision.
- Ingestion does not fetch URLs.
- The SDK ships no storage implementation; applications own storage. The API, command-line packages and the two applications are outside the SDK scope.
- GLB exports keep the Z-up frame (`axes_converted` is false in the file's extras).
- `GenerationResult.model_dump_json()` fails when an export holds bytes that are not valid UTF-8 (binary STL, GLB). Use `model_dump()`.
- Sphere and cylinder coordinates can differ in the last bits across platform math libraries, so their mesh digests are only guaranteed stable on one platform.
- The `geometry-mesh` and `images` extras were verified on Windows x64 (ADR-001) and Linux x86_64 (this document), Python 3.12 only.
- CI, Ruff and strict mypy were added by M013 (below). Their GitHub Actions results are not recorded yet, and mypy runs against a baseline of 33 errors in older modules.
- The SDK is synchronous and performs no file or network access except through application-supplied readers and sinks.

## M013: Cross-platform CI and quality gates

Branch `feat/m013-cross-platform-ci-quality-gates`, based on `main` at b06a886 (PRs #11 to #17 merged). Status: **Testing**. Verified locally on Windows x64; the GitHub Actions run on Ubuntu and Windows has not been observed yet.

| Area | Implementation | Status |
|---|---|---|
| Workflow | `.github/workflows/sdk-ci.yml`: lint and type check; tests on Ubuntu and Windows in the base, images and full configurations; cross-platform determinism comparison; distribution on Ubuntu and Windows. See [CI.md](CI.md) | Local replay passed on Windows; GitHub run pending |
| Configuration check | `scripts/check_test_environment.py`: the installed optional modules match the configuration, and every skip has a documented reason the configuration allows | Verified locally |
| Lint | Ruff 0.17.5, rules E4, E7, E9, F, W, B, UP; tests with E4, E7, E9, F, W | Passes; 53 bugbear and pyupgrade findings in tests not yet enforced |
| Type check | mypy 2.4.1, strict, Pydantic plugin, `src` and `scripts`; `scripts/check_types.py` with `mypy-baseline.txt` | Passes; 103 of the 136 errors on b06a886 fixed with type-only or behaviour-preserving changes, 33 baselined in older modules |
| Determinism | `scripts/determinism_report.py` and `tests/test_cross_platform_determinism.py`: exact results pinned, libm results within an ulp bound of a `decimal` reference, engine results by measurement | Verified on Windows; Linux pending |
| Distribution | Smoke script now checks the exact Boolean volume and STL, OBJ, PLY and GLB read-back in both modes | Verified locally |
| Dependency pins | `requirements/constraints.txt`, `requirements/test.txt`, `requirements/lint.txt` | Used by the local replay |

Source changes outside the new files are type-only or behaviour-preserving: `assert isinstance` narrowing in `executor/operations.py`, a precise value type in the PLY reader, explicit `isinstance(..., str)` checks before enum conversion in `exporters/export.py` and `geometry/formats/_common.py` (same error code as before), `Final` on `COORDINATE_CONVENTION` (value unchanged), `zip(strict=True)` where lengths are already equal, a bound loop variable in `geometry/integrity.py`, `datetime.UTC` and a PEP 695 type parameter. Unused imports and three ambiguous names were removed from tests.

Local verification (Windows x64, Python 3.12.10, fresh venvs installed with the constraints): see [CI.md](CI.md) for the commands and the M013 pull request for the results.

## Commit log

Stacked branches, each created from the tip of the previous one. Listed with `git log --oneline <previous>..<branch>`.

| Branch | Commit | Message |
|---|---|---|
| main | 934cb56 | feat(sdk): add deterministic geometry compiler foundation (baseline) |
| feat/task-sdk-roadmap-baseline | 41e75d3 | docs(sdk): add authoritative SDK roadmap |
| feat/task-m009-t02-plan-execution | 37abc9b | feat(executor): execute compiled geometry plans |
| feat/task-m009-t02-plan-execution | 41d404b | docs: record FEAT-002 status in the SDK roadmap |
| feat/task-m008-geometry-engine-completion | 7d8d426 | feat(geometry): add measurements, unit conversion and mesh readers |
| feat/task-m008-geometry-engine-completion | c1b5835 | docs: record FEAT-003 status in the SDK roadmap |
| feat/task-m010-verification | fdd7db1 | feat(verification): add mesh integrity and dimension verification |
| feat/task-m010-verification | 4943330 | docs: record FEAT-004 status in the SDK roadmap |
| feat/task-m011a-mesh-exporters | bc0a577 | feat(exporters): add STL, OBJ, PLY and GLB mesh exporters |
| feat/task-m011a-mesh-exporters | c025400 | docs: record FEAT-005 status in the SDK roadmap |
| feat/task-sdk-geometry-workflow | 7a38f81 | feat(workflows): add geometry generation workflow |
| feat/task-sdk-geometry-workflow | a1eb78e | docs: record FEAT-006 status in the SDK roadmap |
| feat/task-sdk-distribution-docs | 02cd748 | docs(sdk): finalize distribution checks and documentation |
