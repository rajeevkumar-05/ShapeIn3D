# SDK Roadmap (authoritative)

Statuses: Not started, In progress, Implemented, Testing, Verified, Blocked.

## Current status (20 November 2026, `main` at c9a9dcf)

PRs #20 to #30 are merged. PRs #29 and #30 were documentation-only reconciliations, not implementation milestones
(see [below](#documentation-reconciliation-pr-29)). M014-T02 to M019 are delivered:

| Milestone | PR | Merge commit | Verified CI run (PR head) | Post-merge run | Platforms in CI | Status |
|---|---|---|---|---|---|---|
| M014-T02 assembly clearance | #23 | 377efc2 | 44511619807 on c3d9b57, 10/10 | 44512994622, 10/10 | Ubuntu, Windows | Merged |
| M015 deterministic curved geometry | #24 | 1a18b60 | 44527840359 on 8396b7b, 10/10 | 44530788926, 10/10 | Ubuntu, Windows | Merged |
| M016 macOS platform verification | #25 | 2c1174e (squash) | 44537218242 on 53d0ba2, 13/13 | 44602605932, 13/13 | Ubuntu, Windows, macOS arm64 | Merged |
| M017 release readiness | #26 | f45fa23 | 44608715193 on 3374c7b, 13/13 | 44609514811, 13/13 | Ubuntu, Windows, macOS arm64 | Merged |
| M018 API documentation and onboarding | #27 | 386fda2 | 44612460138 on b223914, 13/13 | 44613396966, 13/13 | Ubuntu, Windows, macOS arm64 | Merged |
| M019 real-world modelling workflows | #28 | caaddaf | 44617185989 on 588a23f, 13/13 | 44618254543, 13/13 | Ubuntu, Windows, macOS arm64 | Merged |

From M016 on, every run includes macOS tests (base, full), macOS distribution and the Ubuntu, Windows and macOS
determinism comparison. GitHub records no submitted review or inline review comment on PRs #23 to #28; the merges and
runs are evidence of delivery and passing checks, not of a separate formal review (review decisions for #23 are in
ADR-006 "Review disposition").

### Documentation reconciliation (PR #29)

[PR #29](https://github.com/rajeevkumar-05/ShapeIn3D/pull/29) ("docs: reconcile M014-M019 milestone delivery status
and CI evidence") brought the M014-T02 to M019 task files and this roadmap in line with the GitHub history above.
It changed Markdown only. Final PR head a1ff910a2bdc0d7aa75342343e4eaae76804b43d; merged on 20 November 2026 (India
time) as merge commit 346909cb21f031af689bf9e7e51717003a994d3e. SDK CI run 44622967379 (`pull_request` on a1ff910)
and post-merge run 44623193783 (`push` on 346909c) each passed 13 of 13 jobs: lint and type check; tests on Ubuntu
and Windows (base, images, full) and macOS (base, full); distribution on Ubuntu, Windows and macOS; and the Ubuntu,
Windows and macOS determinism comparison. GitHub records no submitted review on PR #29.

### Documentation reconciliation (PR #30)

[PR #30](https://github.com/rajeevkumar-05/ShapeIn3D/pull/30) ("docs: record PR29 merge and final CI verification")
recorded PR #29 in this section. Documentation only: one Markdown file, 13 additions and 2 deletions. Final PR head
1fa0bcee9f9d552a8d29c9c36db1347bc9738aa5; merge commit c9a9dcf10b1b786dc2f73de741da5532b442c5c4. SDK CI run
44677572519 (`pull_request` on 1fa0bce) and post-merge run 44678121836 (`push` on c9a9dcf) each passed 13 of 13 jobs,
with tests, distribution and determinism on Ubuntu, Windows and macOS. GitHub records no submitted review on PR #30.

Implemented is not released. Still open, and not to be marked done without evidence: a public PyPI release and a
release tag; the authors and the PyPI name (owner decisions,
[RELEASING.md](RELEASING.md)); free-form design interpretation and multi-view reconstruction (M012B, M012B-T02,
blocked on owner decisions); STEP export (M011B, blocked); the optional provider adapter (M012A, unpushed, no live
evidence). See [Known limitations and blocked items](#known-limitations-and-blocked-items). The licence release
blocker is closed: the project is licensed under Apache-2.0 (`LICENSE` and `NOTICE`, commit f2cceee).

## Baseline

Recorded by the Kiro Web session that wrote FEAT-001 to FEAT-007, in its Linux environment. The independent re-run on Windows is in [Integration verification](#integration-verification-prs-11-to-17).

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
| providers | Implemented | Implemented (boundary only) | Verified | Verified | Verified | Detector protocol and request/response contracts. No vendor adapter on `main`; the optional cloud provider adapter (M012A) is on its own branch. A provider is always optional and explicit (ADR-003) |
| intelligence | Implemented | Implemented | Verified | Verified | Verified | Detection normalization, image handling, media access |
| checkpoints | Implemented | Implemented | Verified | Verified | Verified | Review checkpoints and errors |
| workflows | Implemented | Implemented | Verified | Verified | Verified | DetectionWorkflow and GeometryGenerationWorkflow (compile, execute, verify every output, optional export; structured failures, no export after a failure); imports compiler, executor, geometry, verification, exporters; no provider adapter or design interpretation (need owner decisions); commit 7a38f81 (FEAT-006) |
| assets | Implemented | Implemented | Verified | Verified | Verified | AssetReader, read_verified_asset |
| versioning | Implemented | Implemented | Verified | Verified | Verified | Versioning contracts |
| geometry | Implemented | Implemented | Verified | Verified | Verified | Mesh3D, validation, integrity, kernels, repair, simplification, trimesh/manifold adapter. Primitive tessellation, DeterministicTransformKernel and mesh_digest added in FEAT-002. FEAT-003 (commit 7d8d426) added measure_mesh, convert_mesh_unit, merge_meshes and the STL/OBJ/PLY byte readers with MeshReadLimits. Geometry verification added in FEAT-004 |
| compiler | Implemented | Implemented | Verified | Verified | Verified | compile_geometry produces ExecutionPlan only; plans are executed by the executor package. `PlaceNode` (M012B-T01, merged in PR #21) adds the additive `place` operation |
| executor | Implemented | Implemented | Verified | Verified | Verified | execute_plan with closed operation table, resolver, limits, provenance; Booleans need a supplied mesh_boolean kernel; commit 37abc9b (FEAT-002). `place` resolves placements from executed bounds and records `StepRecord.offset` (M012B-T01, merged in PR #21) |
| verification | Implemented | Implemented | Verified | Verified | Verified | check_mesh_integrity, verify_mesh, VerificationSpec with explicit tolerances and units, not_run for undecidable checks; imports core, contracts, geometry only; commit fdd7db1 (FEAT-004). `verify_assembly` (M014-T01, merged) checks components for interference with `geometry.analyze_interference`; with `AssemblySpec.clearance` also clearance (M014-T02, merged) |
| exporters | Implemented | Implemented | Verified | Verified | Verified | export_mesh and export_mesh_to_sink for STL, OBJ, PLY and GLB with ExportLimits, explicit units, deterministic bytes and read-back verification; ExportFormat gained PLY; imports core, contracts, geometry only; commit bc0a577 (FEAT-005) |
| instructions | Implemented | Implemented | Verified | Verified | Verified | Rule-based, local text-to-geometry: `parse_instructions` (fixed vocabulary, structured unsupported/invalid diagnostics, no AI, no network) and `workflows.generate_from_instructions`; imports core, contracts, compiler, geometry; LF-001, merged in PR #20 (fb2ada8). Placement statements (place, center, align) added by M012B-T01 (Testing, below) |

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
| FEAT-008 | docs/task-integration-verification | Integration of PRs #11 to #17 and independent verification | Verified (merged on GitHub; `main` at b06a886) |
| M013 | feat/m013-cross-platform-ci-quality-gates | Cross-platform CI and quality gates | Merged (PR #18, merge commit e3940f1) |
| M012A | M012A feature branch (local commit 70a8db5, not pushed) | Optional cloud provider detection adapter | Implemented and tested offline with stubbed clients; not pushed, no PR; no live cloud call. Optional and isolated as ADR-003 requires |
| LF-001 | feat/local-first-geometry | Local-first, zero paid API architecture; cone and tube primitives; rule-based text-to-geometry | Merged (PR #20, merge commit fb2ada8; all 10 CI jobs passed on 37b2b21 and on fb2ada8) |
| M012B-T01 | feat/m012b-spatial-composition | Deterministic spatial composition: `PlaceNode`, placement statements, assemblies through the existing workflow. A foundational subtask of M012B, not design interpretation | Merged (PR #21, merge commit 7d0e1b3; all 10 CI jobs passed on 3c337a5 and in post-merge run 44355762836) |
| M014-T01 | feat/m014-t01-assembly-interference | Exact assembly interference verification: `analyze_interference`, `locate_point`, `verify_assembly`, opt-in workflow step that blocks export | Merged (PR #22, merge commit 1049ce2; all 10 CI jobs passed on e6f0fde in run 44381527229 and on 1049ce2 in post-merge run 44386972870) |
| M014-T02 | feat/m014-t02-assembly-clearance | Assembly clearance verification: exact minimum distance between components against a required clearance | Merged (PR #23, merge commit 377efc2; all 10 CI jobs passed on c3d9b57 in run 44511619807 and on 377efc2 in post-merge run 44512994622) |
| M015 | feat/m015-deterministic-curved-geometry | Platform-independent curved geometry: correctly rounded sine and cosine (`contracts/_trig.py`) for every curved primitive and rotation; curved digests pinned in the exact determinism group | Merged (PR #24, merge commit 1a18b60; all 10 CI jobs passed on 8396b7b in run 44527840359 and on 1a18b60 in post-merge run 44530788926) |
| M016 | feat/m016-macos-platform-verification | macOS platform verification: macOS (Apple Silicon) test, determinism and distribution jobs in CI | Merged (PR #25, squash commit 2c1174e; all 13 CI jobs, including macOS, passed on 53d0ba2 in run 44537218242) |
| M017 | feat/m017-sdk-release-readiness | SDK release readiness and developer experience: single version source, metadata, public API inventory and policy, tested Quickstart, installed-package and sdist verification, release process | Merged (PR #26, merge commit f45fa23; all 13 CI jobs passed on 3374c7b in run 44608715193) |
| M018 | feat/m018-api-docs-onboarding | Public API documentation and developer onboarding: generated per-package API reference, six task guides with executed code, three new examples, documentation checks, onboarding links | Merged (PR #27, merge commit 386fda2; all 13 CI jobs passed on b223914 in run 44612460138) |
| M019 | feat/m019-real-world-workflows | Real-world modelling workflows: electronics mounting, panel enclosure and shelf frame, end to end with deliberate errors, independent export validation, integration tests, drawings and a performance baseline | Merged (PR #28, merge commit caaddaf; all 13 CI jobs, on Ubuntu, Windows and macOS, passed on 588a23f in run 44617185989) |

## Distribution verification (FEAT-007)

The results in this section were recorded by the Kiro Web session. They were not re-run in its Linux environment. The Windows re-run is in the next section.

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

## Integration verification (PRs #11 to #17)

PRs #11 to #17 form a linear stack: each branch contains the previous one, and #11 is based on `main` at 934cb56. The stack was first merged locally, in order, with `git merge --no-ff`, on a scratch branch that was not pushed, and verified there. The merged tree is identical to the tree of the #17 head, 41e02cc (tree ba93a9d).

The seven PRs were then merged on GitHub, in order, with merge commits. The tree of `main` after the last merge is the same tree ba93a9d, so the results below apply to `main` at b06a886 unchanged.

| PR | Branch | Merge commit on `main` |
|---|---|---|
| #11 | feat/task-sdk-roadmap-baseline | 1c261d27c98ca73c12ec997fb218aeb5f65720f6 |
| #12 | feat/task-m009-t02-plan-execution | d3fdfc1c14d8b60f3fbde13751c04b087d81ba93 |
| #13 | feat/task-m008-geometry-engine-completion | 59ff285f7621895deef8684bd85df205f49b49c2 |
| #14 | feat/task-m010-verification | e24bcf6dad69b6a3304f18efc2ee28ed69a01d64 |
| #15 | feat/task-m011a-mesh-exporters | 77580d58c0c6b895303faa13f8bce3856246d479 |
| #16 | feat/task-sdk-geometry-workflow | b0e6e566da05f5b3dbdc76394d3e775f75e354f8 |
| #17 | feat/task-sdk-distribution-docs | b06a8863aeb9dc6d4818810528722742e2b7cf3a |

Each merge commit's second parent is the PR head listed in the [commit log](#commit-log).

Environment: Windows x64, Python 3.12.10, fresh `venv` environments installed with pip. Resolved versions: pydantic 2.14.3, idna 3.20, Pillow 13.0.0, numpy 2.5.5, trimesh 5.2.1, manifold3d 3.5.5, pytest 9.2.0, build 1.6.1.

### Full suite

Run from `packages/shapein3d-sdk` with `python -W error::DeprecationWarning -m pytest -q -p no:cacheprovider`, against an editable install of the merged tree.

| Extras installed | Result |
|---|---|
| `images`, `geometry-mesh` | 3974 passed, 1 skipped, 38736 subtests passed, 0 failed. The skip is the opt-in distribution test |
| `images` | 3849 passed, 126 skipped (125 need `geometry-mesh`, 1 opt-in), 38381 subtests passed, 0 failed |
| none | 3712 passed, 263 skipped, 37363 subtests passed, 0 failed |
| `images`, with `SHAPEIN3D_VERIFY_DISTRIBUTION=1`, `tests/test_package_installation.py` only | 7 passed |

The with-extras count matches the Kiro Web record. The no-extras count is one higher than the 3711 recorded above. That number was probably taken before the PLY regression test was added, but this was not confirmed.

### Distribution and installed wheel

| Check | Result |
|---|---|
| `python -W error -m compileall -q` on `src`, `tests`, `scripts`, `benchmarks` and `examples` | exit 0 |
| `git diff --check 934cb56 <merged tree>` | exit 0 |
| `python scripts/verify_distribution.py` | `wheel contents ok`, `smoke ok (none)` and `smoke ok (mesh)` with 125 modules imported, `distribution verified`, exit 0. Wheel `shapein3d_sdk-0.1.0-py3-none-any.whl`, 444,906 bytes, 130 entries |
| Fresh venv, `pip install <wheel>` | Installs only annotated-types, idna, pydantic, pydantic-core, shapein3d-sdk, typing-extensions and typing-inspection |
| Fresh venv, `pip install "<wheel>[geometry-mesh]"` | Adds numpy, trimesh and manifold3d |
| Separate check script, run outside the source tree in both venvs with `-W error` | `shapein3d` is imported from `site-packages`, and importing every subpackage loads none of numpy, trimesh, manifold3d or PIL. Without the extra, a Boolean returns no outputs and `ExecutionCode.KERNEL_UNAVAILABLE`, and `TrimeshManifoldKernel()` raises `kernel_unavailable`. With the extra, a 20 x 20 x 10 block minus a 32-segment cylinder of radius 3 has volume 3719.069936297 mm3, equal to the analytic `4000 - 10 * 16 * 9 * sin(pi/16)` within 1e-6. Its STL, OBJ, PLY and GLB exports all pass read-back verification. STEP raises `MeshExportError` (not supported) |

### Examples

| Example | Result |
|---|---|
| `examples/parametric-model-generation/generate_bracket.py <dir>`, with `geometry-mesh` | `bracket: 160 faces, volume 14000.3 mm3`, `verified: True`, `bracket.stl` 8084 bytes, exit 0 |
| The same, without `geometry-mesh` | Prints that the extra is missing, exit 2, as documented |
| Every Python block in the README from "3D geometry values" to "Generation workflow" (14 blocks), each run in a separate interpreter with `-W error` against the installed wheel with `geometry-mesh` | 14 passed |

### Integration fixes

None were needed. The seven PRs merged without conflicts, and no code or test was changed. This branch changes documentation only: this section, and a README note on the names that `shapein3d.geometry` and `shapein3d.geometry.simplification` both export.

### Limitations checked

| Limitation | What was checked |
|---|---|
| GLB keeps the SDK's +Z-up frame | `exporters/glb.py` writes the vertices unchanged and records `axes_converted: false`. The golden GLB digest in `tests/test_exporters_formats.py` pins these bytes, so converting to Y-up would change the output for existing users and needs an explicit compatibility decision |
| Cross-platform determinism | The pinned byte digests use meshes with exact coordinates (a tetrahedron) and the compiler digest pins plan JSON, so no test pins sphere or cylinder coordinates. Results are verified to repeat on one platform. Bit-identical curved meshes across platforms are not verified |
| `GenerationResult.model_dump_json()` | Raises `PydanticSerializationError` for binary STL, binary PLY and GLB exports, and works for OBJ. `model_dump()` returns the bytes as `bytes` |
| Partial delivery when a sink fails | With two outputs and a second sink that raises, the result fails with `export_failed` and `sink_failed`, the first sink keeps its bytes, and only the first output carries an export. Delivery to several sinks is not atomic |

## Known limitations and blocked items

- Real provider adapter (M012A): the owner has chosen the vendor. Implemented on its own branch (local commit 70a8db5), not pushed or reviewed. It is an optional extra and is never required: the core must work without any provider (ADR-003).
- Design interpretation workflow (M012B), including multi-view reconstruction (M012B-T02): Blocked, needs owner decision. Text in the fixed vocabulary of `shapein3d.instructions` is supported locally (LF-001), and so is positioning parts relative to one another in that vocabulary (M012B-T01, a foundational subtask); free-form text, images, multi-view reconstruction and provider-backed design intelligence are not.
- STEP export (M011B): Blocked, needs owner decision.
- Assembly clearance (M014-T02): merged (PR #23, 377efc2). Distances are of the stored, tessellated surfaces; no swept or motion clearance; no threshold-only fast path.
- Ingestion does not fetch URLs.
- The SDK ships no storage implementation; applications own storage. The API, command-line packages and the two applications are outside the SDK scope.
- GLB exports keep the Z-up frame (`axes_converted` is false in the file's extras).
- `GenerationResult.model_dump_json()` fails when an export holds bytes that are not valid UTF-8 (binary STL, binary PLY, GLB). Use `model_dump()`.
- Curved coordinates and rotations used the platform's `math.sin`/`math.cos` up to M014-T02, and CI showed 8 of 11 curved determinism entries differing between Ubuntu and Windows (run 44512994622). M015 (merged, 1a18b60) replaced them with correctly rounded integer arithmetic; Ubuntu and Windows now agree on every curved entry, and macOS agrees too (M016 run 44537218242 and every later run, which compare all three).
- When one of several export sinks fails, the earlier sinks have already received their bytes. The result reports which outputs were written; delivery is not atomic.
- `shapein3d.geometry` and `shapein3d.geometry.simplification` both export `mesh_digest`, `measure_mesh` and `MeshMeasurements`, and these are different objects with different results (see the README section "Mesh simplification").
- The `geometry-mesh` and `images` extras were verified on Windows x64 (ADR-001) and Linux x86_64 (this document), and run in CI on Ubuntu x64, Windows x64 and macOS arm64 (the macOS `full` job, from M016), Python 3.12 only.
- CI, Ruff and strict mypy were added by M013 (below). GitHub Actions results are recorded per milestone from PR #20 on (the table above); mypy runs against a baseline of 33 errors in older modules.
- The SDK is synchronous and performs no file or network access except through application-supplied readers and sinks.
- Not released: no PyPI package or tag (release blockers in [RELEASING.md](RELEASING.md)). The licence is chosen: Apache-2.0, and the wheel and sdist include `LICENSE` and `NOTICE`.

## M013: Cross-platform CI and quality gates

Branch `feat/m013-cross-platform-ci-quality-gates`, based on `main` at b06a886 (PRs #11 to #17 merged). Status: **Merged** (PR #18, merge commit e3940f1e3fa6be9977246aef2a993256addcd3e0). When this section and the PR
description were written, only local verification on Windows x64 existed and the GitHub Actions run was pending. GitHub
now shows run 44258432965 (`pull_request` on the PR head e2d847b, 10 of 10 jobs, finished shortly before the merge) and
post-merge run 44259162229 (`push` on e3940f1, 10 of 10). M013 introduced CI on Ubuntu and Windows; M016 added macOS
Apple Silicon. The current workflow passed all 13 jobs on `main` in run 44678121836 (lint and type check, tests and
distribution on the three systems, three-platform determinism).

| Area | Implementation | Status |
|---|---|---|
| Workflow | `.github/workflows/sdk-ci.yml`: lint and type check; tests on Ubuntu and Windows in the base, images and full configurations; cross-platform determinism comparison; distribution on Ubuntu and Windows. See [CI.md](CI.md) | Local replay passed on Windows; GitHub runs 44258432965 and 44259162229 passed (10 of 10); extended to macOS by M016 |
| Configuration check | `scripts/check_test_environment.py`: the installed optional modules match the configuration, and every skip has a documented reason the configuration allows | Verified locally |
| Lint | Ruff 0.17.5, rules E4, E7, E9, F, W, B, UP; tests with E4, E7, E9, F, W | Passes; 53 bugbear and pyupgrade findings in tests not yet enforced |
| Type check | mypy 2.4.1, strict, Pydantic plugin, `src` and `scripts`; `scripts/check_types.py` with `mypy-baseline.txt` | Passes; 103 of the 136 errors on b06a886 fixed with type-only or behaviour-preserving changes, 33 baselined in older modules |
| Determinism | `scripts/determinism_report.py` and `tests/test_cross_platform_determinism.py`: exact results pinned, libm results within an ulp bound of a `decimal` reference, engine results by measurement | Verified on Windows, then in CI on Ubuntu and Windows; since M016 also on macOS arm64 (current: run 44678121836, 13 of 13) |
| Distribution | Smoke script now checks the exact Boolean volume and STL, OBJ, PLY and GLB read-back in both modes | Verified locally |
| Dependency pins | `requirements/constraints.txt`, `requirements/test.txt`, `requirements/lint.txt` | Used by the local replay |

Source changes outside the new files are type-only or behaviour-preserving: `assert isinstance` narrowing in `executor/operations.py`, a precise value type in the PLY reader, explicit `isinstance(..., str)` checks before enum conversion in `exporters/export.py` and `geometry/formats/_common.py` (same error code as before), `Final` on `COORDINATE_CONVENTION` (value unchanged), `zip(strict=True)` where lengths are already equal, a bound loop variable in `geometry/integrity.py`, `datetime.UTC` and a PEP 695 type parameter. Unused imports and three ambiguous names were removed from tests.

Local verification (Windows x64, Python 3.12.10, fresh venvs installed with the constraints): see [CI.md](CI.md) for the commands and the M013 pull request for the results.

## LF-001: Local-first and zero paid API dependency

Branch `feat/local-first-geometry`, based on `main` at e3940f1. Decision: [ADR-003](../architecture/ADR-003-local-first-zero-paid-api.md). Status: **Merged** (PR #20, merge commit fb2ada8; GitHub Actions run 44312738990 on 37b2b21 and run 44320806847 on fb2ada8 passed all 10 jobs).

| Area | Implementation | Status |
|---|---|---|
| Principle | ADR-003: the core needs no paid AI API, key, account or network; providers are optional, explicit and isolated; deterministic generation is the default; local AI optional and not introduced | Documented |
| Primitives | `ConeNode` and `TubeNode` (additive in IR version 1; existing digests unchanged), `tessellate_cone`, `tessellate_tube`, executor handlers | Tested: closed, verified solids with analytic volumes |
| Text to geometry | `shapein3d.instructions.parse_instructions`: fixed vocabulary (box, cube, cylinder, sphere, cone, tube, plate; move, rotate, scale, subtract, union, intersect; units), structured `unsupported`/`invalid`/`limit` diagnostics, exact unit conversion, compiled before it is returned; `workflows.generate_from_instructions` | Tested, including determinism, a pinned plan digest, fuzzing and linear-time inputs |
| Offline proof | `tests/test_local_first.py`: core workloads (all modules, every shape from text with transforms and all export formats, README geometry examples, the local Boolean engine when installed) under an audit hook that blocks network and subprocess events, without credentials and with broken cloud credentials; static dependency and import checks | Tested |
| Distribution | The wheel smoke check generates geometry from text in a fresh base install | Tested locally |
| Example | `examples/text-to-geometry/generate_from_text.py` | Runs with no extra; Booleans with `geometry-mesh` |

Limitations: the parser understands its vocabulary only (not natural language); no absolute or relative placement (relative placement was added later by M012B-T01), hollow boxes, fillets or features; Booleans need a kernel (the local one needs the `geometry-mesh` extra); no local AI model.

## M012B-T01: Deterministic spatial composition

Branch `feat/m012b-spatial-composition`, based on `main` at fb2ada8 (PR #20 merged). Decision: [ADR-004](../architecture/ADR-004-spatial-composition.md). Kiro specification: `.kiro/specs/m012b-t01-spatial-composition/` (requirements, design, tasks). Status: **Merged** (PR #21, merge commit 7d0e1b3; CI run 44350829289 on 3c337a5 and post-merge run 44355762836 passed all 10 jobs).

This is a foundational subtask of M012B. It does not deliver general natural-language design interpretation, image-to-geometry interpretation, multi-view reconstruction (M012B-T02) or provider-backed design intelligence, which stay blocked on their own requirements and owner decisions.

| Area | Implementation | Status |
|---|---|---|
| IR | `PlaceNode` (`input`, `reference`, one to three `AxisPlacement` rules: `after`, `before`, `center`, `min`, `max`), additive `place` operation; existing documents keep their digests | Tested |
| Compiler | Reference as a second input: ordering, cycles, depth, missing references located at `reference`; distances bounded by `max_length` | Tested |
| Executor | `_place`: exact translation from the bounds of both executed meshes, rounded once, applied with the transform kernel; `StepRecord.offset` | Tested, including rotated, scaled, curved and chained placements |
| Text | place / put / position with right of, left of, in front of, behind, above, below, on top of, under (and synonyms), gaps in any unit, centered; center ... on / in; align ... along / with the side of; `unsupported_relationship`; `another`; existing texts unchanged | Tested, including diagnostics, determinism and fuzzing |
| Offline proof | `tests/test_local_first.py` composes four assemblies under the network and subprocess guard with no engine | Tested |
| Determinism | An exact assembly case in `scripts/determinism_report.py`, pinned in `tests/test_cross_platform_determinism.py` | Verified in CI on Ubuntu, Windows and (since M016) macOS arm64; current: run 44678121836, 13 of 13 |
| Example | `examples/spatial-composition/compose_assembly.py` | Runs with no extra |

Limitations: bounding-box relations only (no oriented boxes, surface contact, collision detection or avoidance, physics, load or manufacturability analysis); one reference object per statement; no absolute positioning or automatic layout; curved shapes are measured on their tessellated meshes. Interference between placed parts is now checked by M014-T01 (below).

## M014-T01: Assembly interference verification

Branch `feat/m014-t01-assembly-interference`, based on `main` at 7d0e1b3 (PR #21 merged). Decision: [ADR-005](../architecture/ADR-005-assembly-interference-verification.md). Kiro specification: `.kiro/specs/m014-t01-assembly-interference/`. Status: **Merged** (PR #22, merge commit 1049ce2 of the PR head e6f0fde).

Verification record:

- Local, Windows x64, Python 3.12, on e6f0fde: base 3872 passed and 266 skipped, images 4009 passed and 129 skipped, full 4137 passed and 1 skipped (every skip expected); Ruff, strict mypy (33 baseline entries, none new), compileall, the replayed wheel distribution job (7 passed), and base-only and optional-dependency import isolation in fresh environments.
- GitHub Actions on the PR head e6f0fde: run 44381527229, all 10 jobs succeeded (lint and type check; tests on Ubuntu and Windows in the base, images and full configurations; distribution on Ubuntu and Windows; cross-platform determinism).
- GitHub Actions on the merge commit 1049ce2: post-merge run 44386972870, all 10 jobs succeeded.

| Area | Implementation | Status |
|---|---|---|
| Pairwise | `geometry.analyze_interference`: separate, touching, intersecting, contains, contained or indeterminate; exact `classify(..., shared=0)` on every candidate pair of an inter-mesh grid; face contact versus same-normal overlap; pass-through contacts indeterminate | Tested, with an exhaustive pair reference and sampled volumes |
| Containment | `geometry.locate_point`: exact signed segment crossings, deterministic re-tries, winding 0 or 1; vertices of each mesh located in the other; valid single-component solids required | Tested, including degenerate rays and invalid winding |
| Limits | `InterferenceLimits` (pairs, faces, bounding-box checks, exact tests, grid entries, point tests), budgets shared per assembly, never a false `separate` | Tested |
| Assembly | `verification.verify_assembly` and `AssemblySpec`: all pairs or listed pairs, name order, `assembly_interference` check (touching warns, or fails with `touching_is_failure`) | Tested |
| Workflow | `GeometryGenerationWorkflow(assembly=..., assembly_blocks_export=...)`, `GenerationResult.assembly`, `assembly_interference_failed`, `assembly_verification_incomplete`; unchanged without `assembly` | Tested |
| Offline and determinism | Offline workload under the network and subprocess guard; an exact interference case pinned in the determinism report | Verified in CI on Ubuntu, Windows and (since M016) macOS arm64; current: run 44678121836, 13 of 13 |
| Example | `examples/assembly-verification/verify_assembly.py` | Runs with no extra |

Limitations: exact on stored (possibly rounded) coordinates with no tolerance; valid single-shell solids only for containment and touching; no formal proof for every degenerate configuration (tested against references); quadratic worst case bounded by limits; no clearance (candidate M014-T02), interference volume, collision avoidance, physics or manufacturability.

## M014-T02: Assembly clearance verification

Branch `feat/m014-t02-assembly-clearance`, based on `main` at 1049ce2 (PR #22 merged). Decision: [ADR-006](../architecture/ADR-006-assembly-clearance-verification.md) (accepted, implemented). Kiro specification: `.kiro/specs/m014-t02-assembly-clearance/` (revision 3; tasks 1-8 complete). Pull request: [#23](https://github.com/rajeevkumar-05/ShapeIn3D/pull/23). Status: **Merged** (PR #23, merge commit 377efc2; CI run 44511619807 on the final PR head c3d9b57 and post-merge run 44512994622, each 10 of 10 jobs passed). GitHub records no submitted review on PR #23; the review decisions are in ADR-006 "Review disposition".

| Area | Implementation | Status |
|---|---|---|
| Distance primitives (task 1) | `geometry/_distance.py`: integer scaling of a mesh pair, triangle/segment/point shapes, exact contact first, 6 vertex-triangle and 9 edge-edge candidates, exact squared distances; bit bound `11 (B + 1) + 13` | Tested: 32 tests, 10,000 seeded pairs against an independent reference, traced bit lengths |
| Search (task 2) | `geometry.minimum_distance`, `ClearanceSession`, `ClearanceLimits`, `DistanceAnalysis`: canonical BVH, exact integer box bounds, `(bound, node, node)` queue, every limit checked before its step, `L2 <= d2 <= U2` | Tested: 51 tests, 300 pairs against brute force, 150 against the task 1 reference, every limit at its boundary |
| Requirements (task 3) | `verification.ClearanceRequirement`, `ClearanceOverride`, `ClearanceOutcome`, `ClearanceMeasurement`, `decide`; exact decimals in an explicit unit (D5) | Tested |
| Assembly (task 4) | `AssemblySpec.clearance`, per-pair `clearance` and `assembly_clearance` check, report outcome over both checks; wrap serializers keep M014-T01 output byte-identical and the serialization schemas intact; M014-T01 JSON validates as before (owner-accepted pre-existing exception: dumps holding a `CheckResult` include computed fields and do not validate back unchanged) | Tested against 10 assembly fixtures, `GenerationResult` digests and both schema modes from 1049ce2 |
| Workflow (task 5) | `assembly_clearance_failed` between `assembly_interference_failed` and `assembly_verification_incomplete`; export blocked by default, report-only kept | Tested |
| Determinism and offline (task 6) | `clearance.report` (a6d09e2b...a77a) and `clearance.summary` pinned; `interference.report` unchanged; clearance workload in the offline test | Verified on Windows (base and full identical) and in CI run 44436866327 (Ubuntu and Windows, cross-platform comparison passed) |
| Documentation and example (task 7) | SDK README "Assembly clearance" (tested example), root README, SDK-ARCHITECTURE, ADR-006 accepted, `examples/assembly-clearance/verify_clearance.py` | Example runs with no extra; tested |
| Quality gates (task 8) | Full suite in three configurations, Ruff, type baseline, compileall, wheel installs | Local results in the PR description; GitHub Actions run 44436866327 on a9388b9: all 10 jobs passed (tests on Ubuntu and Windows in three configurations, distribution on both, lint and type check, cross-platform determinism); final PR head c3d9b57: run 44511619807, 10 of 10; merged as 377efc2 (post-merge run 44512994622, 10 of 10) |

Benchmarks (Windows x64 only, Python 3.12, default limits, all complete; not compared across platforms because the sphere and cylinder use the C library's sin and cos; cross-platform determinism is verified by the CI determinism tests on exact box geometry, and the plate and cylinder fixtures also run as automated tests on Ubuntu and Windows): spheres 9,800 x 9,800 faces 1 mm apart: 318 node pairs, 180 exact tests; plates 7,200 x 7,200: 21,215 node pairs, 9 exact tests; cylinders 1,024 x 1,024: 4,508 node pairs, 16 exact tests.

Limitations: distances of stored (tessellated, possibly rounded) coordinates; no tolerance (equality satisfies); Euclidean surface distance only, no swept, directional or motion clearance; no threshold-only fast path; quadratic worst case for many equally distant faces, bounded by limits; provisional default limits. Deferred review observations (unused vertices in the bit preflight, hand-built `ClearanceMeasurement` consistency, `Decimal`-only annotations, containment pairs spending the shared budget) are recorded in ADR-006 "Review disposition".


## M015: Platform-independent curved geometry

Branch `feat/m015-deterministic-curved-geometry`, based on `main` at 377efc2 (PR #23 merged). Decision: [ADR-007](../architecture/ADR-007-deterministic-trigonometry.md). Kiro specification: `.kiro/specs/m015-deterministic-curved-geometry/`. Pull request: [#24](https://github.com/rajeevkumar-05/ShapeIn3D/pull/24). Status: **Merged** (merge commit 1a18b60; CI run 44527840359 on the final PR head 8396b7b and post-merge run 44530788926, each 10 of 10 jobs passed). From M016 on, macOS is compared as well, and agrees on every curved entry.

Why this milestone: the SDK's determinism report in CI (post-merge run 44512994622 of PR #23) showed Ubuntu and Windows agreeing on all 24 exact entries and disagreeing on 8 of the 11 curved ones, because `math.sin` and `math.cos` come from the platform's C library. Every curved primitive and rotation, and everything built from them (exports, measurements, placement bounds, interference, clearance), was therefore reproducible on one platform only. M012A (an optional provider adapter) unlocks nothing else and needs live cloud-service evidence; M012B and M011B are blocked on owner decisions; applications would be built on the caveat. Removing it is a core correctness fix that unblocks pinned curved digests, reproducible plans across machines and cross-platform comparison of curved benchmarks.

| Area | Implementation | Status |
|---|---|---|
| Trigonometry | `contracts/_trig.py`: `sin_cos(x)` correctly rounded in integers (Machin pi, reduction by pi/2, fixed-point Taylor series, Ziv's rounding test, precision cap) | Tested against an independent `decimal` reference (Gauss-Legendre pi) on tessellation, random, rotation, near-pi/2, huge and tiny arguments |
| Geometry | `tessellate_sphere`, `tessellate_cylinder`, `tessellate_cone`, `tessellate_tube` and `Transform3D.from_axis_angle` use it; angles and float expressions unchanged | Bit-exact coordinates and matrices against reference values; no `math.sin`/`math.cos` call |
| Determinism | 11 curved entries moved from `libm` to the pinned `exact` group; existing pins unchanged; `libm` kept, empty | Verified locally and in CI runs 44524730613, 44527840359 and 44530788926 (Ubuntu and Windows identical); macOS identical from M016 (run 44537218242) |

Dependencies and sequencing: depends on nothing unmerged. It precedes any milestone that pins or compares curved results across machines (asset versioning of curved parts, cross-platform benchmark comparison, applications).

Limitations: a coordinate can differ by one ulp from pre-M015 results where a platform's C library was not correctly rounded; `math.atan2` remains in two measurements that are not geometry (repair winding numbers, simplification quality angles); the M014-T02 benchmark counts were not re-measured.

## M016: macOS platform verification

Branch `feat/m016-macos-platform-verification`, based on `main` at 1a18b60 (M015 merged). Kiro specification: `.kiro/specs/m016-macos-platform-verification/`. Status: **Merged** (PR #25, squash-merged as 2c1174e on 19 November 2026; GitHub Actions run 44537218242 on the PR head 53d0ba2: 13 of 13 jobs passed). No architectural decision, API, behaviour or dependency change.

| Area | Implementation | Status |
|---|---|---|
| Tests | `Tests (macOS, base)` and `Tests (macOS, full)` on `macos-latest` (Apple Silicon arm64), Python 3.12, the complete suite with the same skip policy | Passed (run 44537218242) |
| Determinism | The macOS full job writes a determinism report; the comparison job checks Windows and macOS against Ubuntu, runs both comparisons and fails on any exact difference | Passed: `Cross-platform determinism (Ubuntu, Windows and macOS)` (run 44537218242) |
| Distribution | `Distribution (macOS)`: wheel build, fresh installs without extras and with geometry-mesh, smoke checks | Passed (run 44537218242) |
| Regression test | `tests/test_ci_workflow.py`: the macOS jobs, the macOS comparison and the failure handling cannot be dropped silently | Passed locally and in every test job of run 44537218242 |

Evidence recorded before the first run: the workflow parses and expands to 8 test and 3 distribution jobs (13 jobs in total, from 10); PyPI lists macOS arm64 cp312 wheels for every pinned compiled dependency (numpy 2.5.5, manifold3d 3.5.5, pillow 13.0.0, pydantic-core 2.50.4); the SDK's only platform branch (`verify_distribution.py`, `Scripts` versus `bin`) covers macOS.

CI evidence: run 44537218242 (event `pull_request`, head 53d0ba2) completed with 13 of 13 jobs successful: lint and type check; tests on Ubuntu and Windows in the base, images and full configurations; `Tests (macOS, base)` and `Tests (macOS, full)`; `Distribution (Ubuntu)`, `Distribution (Windows)` and `Distribution (macOS)`; and `Cross-platform determinism (Ubuntu, Windows and macOS)`. The squash commit 2c1174e has the same tree as 53d0ba2.

Limitations: Python 3.12 only (the project's tested policy); Apple Silicon (arm64) only, Intel macOS not tested; the `images` configuration is not run on macOS (a subset of `full`); macOS runner minutes are billed at a higher rate.

## M017: SDK release readiness and developer experience

Branch `feat/m017-sdk-release-readiness`, based on `main` at 1a18b60 and integrated with `main` at 2c1174e (M016 squash-merged) by a merge commit. Kiro specification: `.kiro/specs/m017-sdk-release-readiness/`. Status: **Merged** (PR #26, merge commit f45fa23 on 19 November 2026; GitHub Actions run 44608715193 on the PR head 3374c7b: 13 of 13 jobs passed). Not released. M016 (PR #25, macOS CI) was merged first; the branch contained it through the integration merge 474f91d.

| Area | Implementation | Status |
|---|---|---|
| Version | One source (`__version__`); `pyproject.toml` reads it (`dynamic = ["version"]`); installed metadata compared with it in a fresh environment | Tested |
| Metadata | Accurate description (local-first, AI optional), project URLs; licence `Apache-2.0`, checked against `LICENSE` (before commit f2cceee: no licence claimed while `LICENSE` was empty) | Tested (`test_package_metadata.py`) |
| Public API | Snapshot of every public package's `__all__` (409 names, 19 packages), generated [docs/sdk/PUBLIC_API.md](../sdk/PUBLIC_API.md), stability policy | Tested (`test_public_api.py`) |
| Quickstart | SDK README section and `examples/quickstart/quickstart.py` (primitives, transform, verification, assembly clearance, STL export), base installation only | Tested in every test job and against the installed wheel |
| Distribution | `verify_distribution.py`: installed-location and version check, Quickstart from the installed wheel, sdist contents, wheel-from-sdist equality | Verified locally; runs in the existing distribution jobs |
| Releases | [RELEASING.md](RELEASING.md): version, stability policy, checklist, blockers | Documented |

Release blockers (owner): authors, PyPI name. The licence is no longer a blocker: Apache-2.0 since commit f2cceee. macOS evidence is no longer a blocker: M016 passed in run 44537218242.

## M018: Public API documentation and developer onboarding

Branch `feat/m018-api-docs-onboarding`, created on M017's commit de3f55d because it extends M017's `scripts/public_api.py`
and snapshot, and integrated by a merge commit with `main` at f45fa23 (M016 and M017 merged). Kiro specification: `.kiro/specs/m018-api-docs-onboarding/`.
Status: **Merged** (PR #27, merge commit 386fda2 on 19 November 2026; GitHub Actions run 44612460138 on the PR head
b223914: 13 of 13 jobs passed). Documentation only: no public name, signature or
runtime behaviour changed (four constants gained attribute docstrings, which are string statements).

| Area | Implementation | Status |
|---|---|---|
| API reference | `public_api.py` generates the index by category and package and one page per package (`docs/sdk/reference/`): import, kind, defining module, signature, docstring, enum members, methods, bases, related names, guides and examples that use it | Tested (`test_public_api.py`, `test_docs.py`) |
| Guides | `docs/sdk/guides/`: geometry, transformations, assemblies, verification, exporting, error handling; every code block is executed | Tested (`test_docs.py`) |
| Examples | `geometry-basics`, `transformations`, `exporting` added; [docs/sdk/examples.md](../sdk/examples.md) lists all nine with the extra each needs | Tested (`test_docs.py` and the existing example tests) |
| Documentation checks | Public imports only, relative links and anchors, one reference entry per name, reviewed list of names without a docstring (empty), extras that exist | Tested (`test_docs.py`) |
| Onboarding | Root and SDK READMEs link the documentation index, guides, examples and reference; [docs/sdk/README.md](../sdk/README.md) | Tested links |

Coverage of the 74 names that M017 found missing from the SDK README (75 package entries; `COORDINATE_CONVENTION` is exported by two
packages): every one has a generated reference entry with its signature and docstring; 42 are also explained in a
guide; 32 are reference-only. All 409 inventoried names have a reference entry and a source docstring (verified by
`test_docs.py`); that is not a claim that every name has a guide. The remaining gaps are listed in the M018 specification.

## M019: Real-world modelling workflows

Branch `feat/m019-real-world-workflows`, created on M018's commit 4cbee9d and integrated by a merge commit with `main` at
386fda2 (M016, M017 and M018 merged). Kiro specification: `.kiro/specs/m019-real-world-workflows/`. Pull request:
[#28](https://github.com/rajeevkumar-05/ShapeIn3D/pull/28). Status: **Merged** (merge commit caaddaf on 19 November
2026; CI run 44617185989 on the final PR head 588a23f and post-merge run 44618254543, each 13 of 13 jobs passed on
Ubuntu, Windows and macOS, including the three-platform determinism comparison). Examples, tests, a benchmark and
documentation only; no SDK source change.

| Workflow | Geometry operations | Verification demonstrated | Deliberate error detected | Export formats validated |
|---|---|---|---|---|
| A. Electronics mounting | boxes, tubes, a cylinder; rotation about Z and translation | integrity, drawing extents, transform footprint, interference (45 pairs, 11 designed contacts), keep-out clearances with overrides | capacitor too tall (interference); cover too low (clearance only) | STL, OBJ, PLY, GLB (40 files) |
| B. Panel enclosure | boxes; merge into one mesh | cut-list extents and volume, envelope (`dimension_checks`), 12 seams and 2 seats, 5 mm internal clearance | 130 mm pack collides with the terminal block | STL cut list, GLB and PLY; STEP refused |
| C. Shelf frame | IR: `BoxNode`, `TranslateNode`, `PlaceNode`; compile and execute | plan digest, board extents, assembly check inside `GeometryGenerationWorkflow`, clear heights | over-long shelves: `assembly_interference_failed`, no file written | STL through sinks |

Every written file is checked from disk (size, SHA-256, `read_mesh` read-back or a glTF container parse with face count
and bounds). `tests/test_real_world_workflows.py` (20 tests) covers the three workflows end to end with pinned mesh and
plan digests and regenerated drawings. Results and the performance baseline are in
[docs/sdk/REAL_WORLD_WORKFLOWS.md](../sdk/REAL_WORLD_WORKFLOWS.md); the validation record is in the M019 specification.

Limitations: no Booleans in the base workflows (no holes, cut-outs or hollow sections); geometric fit only (no
tolerance stack-up, loads or manufacturability); the pinned digests are verified on Ubuntu x64, Windows x64 and macOS
arm64 with Python 3.12 only (the 20 workflow tests run in every CI test job); drawings are outlines, not renderings.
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
| feat/task-sdk-distribution-docs | 41ae098 | docs: record FEAT-007 commit in the SDK roadmap |
| feat/task-sdk-distribution-docs | 1250b4c | fix: bound binary PLY property-less elements, document STL solid detection, drop env paths from roadmap |
| feat/task-sdk-distribution-docs | cd3e245 | docs: update final test count in the SDK roadmap |
| feat/task-sdk-distribution-docs | 41e02cc | docs: correct test count breakdown in the SDK roadmap |
