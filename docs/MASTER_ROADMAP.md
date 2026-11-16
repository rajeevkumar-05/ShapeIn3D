# ShapeIn3D Master Engineering Roadmap

**Version:** v1.0 (proposed)
**Baseline commit:** `4974fca4fcefd1b3fe86d7131cc73a875d88ebc0` on `main` (committed 2026-11-16)
**Prepared:** November 2026, from the local repository at the baseline commit and from external metadata fetched during preparation (see section 8)
**Owner:** Rajeev Kumar

> **This is a proposed roadmap. It does not authorize implementation of any milestone.** Each milestone and task needs the owner's explicit approval before work starts. Items marked *Requires owner approval* or *Requires investigation* must be resolved first. Nothing here changes existing code, contracts, dependencies or package boundaries.

## How to read this document

**Status legend**

| Status | Meaning |
|---|---|
| Completed | Done, tested and merged to `main`. |
| In progress | Work has started. No milestone is in progress at the baseline. |
| Planned | Scope is understood well enough to schedule. Not yet approved. |
| Blocked | Cannot start until a named dependency or decision is resolved. |
| Requires investigation | Scope or technology is not yet understood well enough to plan tasks in detail. |
| Requires owner approval | A decision belongs to the project owner. |

**Evidence tags.** Every factual statement carries one of these where the source is not obvious.

| Tag | Meaning |
|---|---|
| **[REPO]** | Verified in the local repository at the baseline commit while preparing this roadmap. |
| **[RES]** | Researched externally during preparation (PyPI JSON metadata, the Open Cascade license page). Cited in section 8. |
| **[GEN]** | General engineering knowledge that was **not** re-verified in this task. Treat as a hypothesis for a spike to confirm. |
| **[PROP]** | A proposal made in this roadmap. |
| **[OWN]** | A decision that belongs to the owner. |

---

## 1. Executive summary

ShapeIn3D is an architecture-first SDK that is meant to power two applications, PartScout (engineering parts) and SpaceFit (rooms and furniture). Milestone 005A, the Intelligence Architecture, is complete: **[REPO]** the SDK can verify and prepare an image, call a provider-neutral detector, normalize and validate its output, record provenance, collect human reviews atomically, and checkpoint the state. It has 2,437 test methods and strict, tested import boundaries.

Everything after that is still ahead. **[REPO]** The `assets`, `versioning`, `geometry`, `compiler`, `verification` and `exporters` packages each hold only an empty `__init__.py`. The API, CLI, both applications, shared code, infrastructure, examples and `docs/` are placeholder directories. The root `README.md`, root `pyproject.toml`, `LICENSE`, `docker-compose.yml` and `.env.example` are empty files. No CI and no type checker are configured.

The proposed plan has twelve new milestones (006 to 017), of which 011, 012 and 017 are each split into two parts. The main findings that shape the order:

1. **Assets and versioning contracts come first, but only as pure data.** Operation provenance today knows only two operation kinds, `detection` and `review` **[REPO]**. Anything that generates a model or a file (compiler, exporters) has no place to record where it came from. The shape of that record is the main design question of Milestone 006. These contracts reuse patterns that already exist: content hashing, canonical JSON digests, append-only history and compare-and-swap sequence numbers.
2. **Geometry is the riskiest area and needs an early technology spike.** The candidates have different strengths and licences. A mesh library and a solid-CAD kernel are complementary and should sit behind SDK-owned protocols, as optional extras, the way Pillow does today.
3. **The order is not strictly sequential.** Mesh export, a real provider adapter, the backend skeleton, the 3D workspace shell and the continuous-engineering baseline do not wait for the compiler. PartScout's first slice (identify a part from an image, then review) needs no geometry at all, because the detection workflow is already complete.
4. **Several milestones should be split** where the dependencies differ: export (mesh formats versus STEP), intelligence integration (provider adapters versus design interpretation) and production (CI now versus release later). Section 9 explains each change.

**Recommended next step (section 15):** start Milestone 006 (assets and versioning contracts) and, in parallel, run the geometry technology spike and architecture decision record (M007-T00). Pull the engineering baseline (LICENSE, CI, type-checking decision) forward as M017-T01.

---

## 2. Project vision

ShapeIn3D is meant to be a reusable platform so that developers can build several 3D applications without each one re-implementing intelligence, geometry, validation, compilation and export. The SDK stays independent of its consumers: applications depend on the SDK, never the reverse.

Established principles. Every future task must keep them.

1. The SDK never imports an application (`partscout`, `spacefit`, `apps`) **[REPO]**: enforced by a test.
2. Applications own storage. The SDK defines ports such as `MediaReader` and never stores or loads files itself.
3. Provider-neutral interfaces (`ObjectDetector`, `ImagePreparer`).
4. Optional heavy dependencies sit behind extras and are imported lazily (Pillow, `images` extra).
5. Strict, versioned contracts with exact validation. Failures are safe, fixed-text errors.
6. Append-only provenance and history.
7. Deterministic execution where possible.
8. Synchronous SDK interfaces. `async`, `await` and `asyncio` are forbidden in SDK source by a test **[REPO]**. An asynchronous service layer belongs outside the SDK.
9. The SDK never executes AI-generated code.
10. Explicit security boundaries, with limits checked before any untrusted data is parsed.

---

## 3. Current implementation baseline

Verified at the baseline commit **[REPO]**, unless tagged otherwise.

| Item | Value |
|---|---|
| Branch and commit | `main`, `4974fca`; local and `origin/main` identical; working tree clean (checked at the start of this task) |
| Commits on `main` | 30 |
| SDK Python requirement | `>=3.12`; the repository venv runs Python 3.12.10 |
| Runtime dependencies | `pydantic>=2,<3`, `idna>=3.19,<4`; optional `images` extra: `Pillow>=13.0.0,<14.0.0` |
| SDK source (non-test, non-blank) lines | core 141, contracts 5,024, ingestion 521, providers 473, intelligence 1,718, checkpoints 350, workflows 180; six scaffold packages 0 |
| Test files / test methods | 47 files; 2,437 `def test_` methods (matches the 2,437-test full-suite result reported by Task 14) |
| Test methods by area | contracts 1,435; intelligence 438; providers 225; ingestion 126; checkpoints 78; import boundaries 62; workflows 46; core 27 |
| Packaging | Wheel builds with hatchling; fresh installs with and without the `images` extra were reported passing in Task 14 (**not re-run** for this roadmap) |
| CI | **None configured.** There is no `.github`, no other CI definition. |
| Type checker / linter | **None configured.** `py.typed` is shipped, but no mypy, pyright or ruff configuration exists. Only `compileall` with warnings-as-errors is used. |
| Documentation | The SDK README (about 80 KB) is the only substantial document. `docs/` holds `.gitkeep` files only. |
| Empty files | Root `README.md`, `pyproject.toml`, `LICENSE`, `docker-compose.yml`, `.env.example`; `packages/shapein3d-api/pyproject.toml` and `src/api/main.py`; `packages/shapein3d-cli/pyproject.toml`; both application READMEs |

Notes on repository facts that matter for planning:

- **The `LICENSE` file is empty. [REPO]** The project license is undecided, which gates the licensing assessment in section 8 (decision D-01).
- **`ShapeIn3DConfig.storage_dir` exists** ("Directory for files managed by the SDK") **[REPO]**, while the architecture says applications own storage. The semantics need to be reconciled when assets are designed (D-13).
- **`core` already defines `GeometryError` and `ExportError`**, and `contracts` already defines `LengthUnit` (mm, cm, m, in, ft) and `ExportFormat` (STL, OBJ, GLB, STEP) **[REPO]**. Nothing uses the two errors or `ExportFormat` yet.
- **The boundary test lists the six scaffold packages as PROVISIONAL**, allowed to import only `core` and `contracts`, "a ceiling, not a requirement" **[REPO]** (`packages/shapein3d-sdk/tests/test_import_boundaries.py`). Each new package therefore needs a deliberate, reviewed change to that table.
- Git history shows the SDK was built in about four days (2026-11-13 to 2026-11-16): through feature branches and pull requests up to Task 11, then directly on `main` for Tasks 12 to 14 **[REPO]**. Eleven local non-`main` branches remain.

---

## 4. Completed milestone summary: 005A Intelligence Architecture

**Status: Completed and closed.** A closure audit concluded PASS WITH NON-BLOCKING NOTES. This roadmap does not reopen it.

| Task | Delivered **[REPO]** |
|---|---|
| 1 | Import-boundary guard (static `ast` test, 62 test methods) |
| 2 | `AnalysisTask`, `ConfidenceRule`, `ConfidencePolicy`, canonical task hashing |
| 3 | `OperationKind`, `ImageRendition`, `Operation` |
| 4 | `AnalysisResult.operations`, rules A10 to A12, provenance queries |
| 5 | `Candidate`, rule A13 |
| 6 | `ReviewRequest`, `Review`, rule A14, `effective_identity` |
| 7 | `WorkflowCheckpoint`, `CompletedStep`, schema policy |
| 8 | `providers`: types, `ObjectDetector`, `call_detector`, errors, strict response validation |
| 9 | `intelligence.images`: `prepare_image`, `ImageLimits`, `ImagePreparer`, optional Pillow |
| 10 | `MediaReader`, `read_verified_media` |
| 11 | `normalize_detection_response` and the confidence policy |
| 12 | `detect_image()` |
| 13 | `checkpoints.apply_reviews()` |
| 14 | `DetectionWorkflow.start()` and `.resume()`, README, wheel and fresh-install checks |

Non-blocking notes carried forward from the closure audit:

- Workflows import the private helper `_pending_review_requests` from `contracts.checkpoint`. The audit found no correctness or maintenance problem. A future contract change could make it public.
- No type checker is configured (see M017-T01 and D-09).
- No CI results exist, because no CI exists.

---

## 5. Package maturity matrix

Classification rules: *Implemented* means functional code and meaningful tests exist for the package's present scope. *Scaffolded* means the directory exists with no implementation. A directory is never counted as implemented.

### 5.1 SDK packages (`packages/shapein3d-sdk/src/shapein3d`)

| Package | Status | Existing capabilities **[REPO]** | Missing capabilities | Existing tests | Depends on (enforced) | Recommended next work |
|---|---|---|---|---|---|---|
| `core` | **Implemented** (small) | Exception hierarchy including unused `GeometryError` and `ExportError`; immutable validated `ShapeIn3DConfig`; `get_logger()` that never configures the root logger | None identified. `storage_dir` semantics need a decision (D-13). | 3 files, 27 test methods | nothing | None now. Revisit `storage_dir` in M006. |
| `contracts` | **Implemented** | 19 source files. Media inputs, targets, 2D `BoundingBox`, `Point2D`, `PlaneHomography`, references, calibration, measurements with provenance, `MeasurementSet`, `AnalysisResult` (rules A1 to A14), operations, candidates, reviews, `effective_identity`, `WorkflowCheckpoint`, `AnalysisTask`, `ConfidencePolicy`, units and enums | Contracts for assets, revisions, 3D geometry, design specification, execution results, verification reports. `OperationKind` allows only `detection` and `review`. `ExportFormat` is fixed at four values. | 22 files, 1,435 test methods | nothing | Extend deliberately in M006 and M007. Resolve D-02 and D-03 first. |
| `ingestion` | **Partially implemented** | Upload ingestion of images, video and documents into media-input contracts, with size limits and magic-byte type sniffing | URL fetching and SSRF protection, video probing and frame extraction, malware scanning | 5 files, 126 test methods | `core`, `contracts` | Not on the critical path. Revisit with the backend upload API (M013). |
| `providers` | **Implemented** (boundary only) | `ObjectDetector` protocol, `DetectionRequest`/`Response`, `call_detector`, `ProviderCallError`, strict response validation. A scripted fake lives in `tests/`. | **No real provider adapter.** No multi-image or non-detection provider interfaces. | 6 files, 225 test methods | `core`, `contracts` | First real adapter as an optional extra (M012A). |
| `intelligence` | **Implemented** (for single-image detection) | Secure image preparation, `MediaReader`, `read_verified_media`, response normalization with confidence policy, `detect_image()` | Multi-view and reference analysis, video, design interpretation, any geometry link | 7 files, 438 test methods | `core`, `contracts`, `providers` | Design interpretation (M012B). |
| `checkpoints` | **Implemented** (for review application) | `apply_reviews()` (atomic, idempotent, append-only), `CheckpointError` and five codes | Other workflows or schema versions, migration (none planned yet) | 1 file, 78 test methods | `core`, `contracts` | None now. |
| `workflows` | **Partially implemented** | `DetectionWorkflow.start()` and `.resume()` | Any workflow beyond detection (generation, verification, export) | 1 file, 46 test methods | `core`, `contracts`, `providers`, `intelligence`, `checkpoints` | Generation workflow in M012B once the pipeline stages exist. |
| `assets` | **Scaffolded** | Empty `__init__.py` | Everything | none | `core`, `contracts` (provisional) | M006. |
| `versioning` | **Scaffolded** | Empty `__init__.py` | Everything | none | `core`, `contracts` (provisional) | M006. |
| `geometry` | **Scaffolded** | Empty `__init__.py` | Everything. No 3D contract exists anywhere. | none | `core`, `contracts` (provisional) | M007. |
| `compiler` | **Scaffolded** | Empty `__init__.py` | Everything | none | `core`, `contracts` (provisional) | M009, after M007 and M008. |
| `verification` | **Scaffolded** | Empty `__init__.py` | Everything | none | `core`, `contracts` (provisional) | M010. |
| `exporters` | **Scaffolded** | Empty `__init__.py` | Everything | none | `core`, `contracts` (provisional) | M011. |

### 5.2 Other repository areas

| Area | Status | Evidence **[REPO]** | Recommended next work |
|---|---|---|---|
| `packages/shapein3d-api` | **Scaffolded** | `pyproject.toml` and `src/api/main.py` are empty. `dependencies`, `middleware`, `routes`, `tests` hold `.gitkeep` only. | M013 |
| `packages/shapein3d-cli` | **Scaffolded** | Empty `pyproject.toml`; `.gitkeep` only | Not scheduled (D-10) |
| `apps/partscout`, `apps/spacefit` | **Scaffolded** | Empty READMEs; `backend` and `frontend` directories hold `.gitkeep` only | M015, M016 |
| `shared/{constants,schemas,types}` | **Scaffolded** | `.gitkeep` only | Possibly the home of shared workspace code (D-10) |
| `infrastructure/{database,deployment,docker,storage}` | **Scaffolded** | `.gitkeep` only; `docker-compose.yml` is empty | M013, M017 |
| `examples/*`, `scripts/`, top-level `tests/{end-to-end,integration,performance}` | **Scaffolded** | `.gitkeep` only | Introduced alongside the first end-to-end flow |
| `docs/{api,architecture,development,sdk,user-guides}` | **Scaffolded** | `.gitkeep` only. This roadmap is the first document there. | ADRs in `docs/architecture/` (section 16) |
| `.kiro/` | **Partially populated** | `agents`, `hooks`, `steering` empty; one earlier spec folder (`task9-image-preparation-security-fixes`) | Optional: steering files that encode section 12 |
| Root metadata | **Scaffolded** | `README.md`, `pyproject.toml`, `LICENSE`, `.env.example` empty | M017-T01 |
| CI/CD, type checking | **Planned** (absent) | No configuration exists | M017-T01 |

No package needed the *Requires investigation* class for its current status. The investigation items are about future technology, not present state.

---

## 6. Existing architecture

### 6.1 Layering and enforced import boundaries

`packages/shapein3d-sdk/tests/test_import_boundaries.py` parses every SDK file with `ast` and enforces this table **[REPO]**:

| Package | May import (SDK packages) |
|---|---|
| `core`, `contracts` | none |
| `ingestion`, `providers`, `checkpoints` | `core`, `contracts` |
| `intelligence` | `core`, `contracts`, `providers` |
| `workflows` | `core`, `contracts`, `providers`, `intelligence`, `checkpoints` |
| `compiler`, `geometry`, `verification`, `assets`, `versioning`, `exporters` | `core`, `contracts` (**provisional**) |
| root package | none |

Further enforced rules: no application imports, no relative imports, no `async`/`await`/`asyncio`, and `PIL` only inside functions of `intelligence/images.py`.

### 6.2 Patterns that later work should reuse

| Pattern | Where it exists **[REPO]** | Reuse in |
|---|---|---|
| Strict immutable Pydantic contracts with `schema_version` | `contracts` | all new contracts |
| Canonical JSON plus SHA-256 digest | `compute_task_sha256` | asset and revision hashing (M006) |
| Append-only records with one producing operation | `AnalysisResult` rules A10 to A12 | revisions, generated assets |
| Atomic all-or-nothing batch with idempotent replay | `apply_reviews` | revision append, spec edits |
| `sequence` compare-and-swap, application-owned storage | `WorkflowCheckpoint` | versioning, API |
| Application-implemented port protocol | `MediaReader`, `ObjectDetector`, `ImagePreparer` | `AssetStore`, kernel adapters |
| Optional extra with lazy import and a boundary rule | Pillow (`images`) | mesh and CAD kernels |
| Fixed-text, no-cause errors with stable codes | `IntelligenceError`, `ProviderCallError`, `CheckpointError` | all new error types |
| Limits checked before parsing untrusted data | `ImageLimits`, `IngestionLimits` | mesh and CAD import |

### 6.3 What does not exist yet

- No 3D data type of any kind. The only geometric contracts are 2D (`Point2D`, image-space `BoundingBox`, `PlaneHomography`).
- No way to record that an operation produced a file or a model. `OperationKind` is `detection` or `review`, and rule A10 maps each kind to fixed input and output collections **[REPO]**.
- No design-specification contract that connects measured or detected facts to something a compiler can act on.
- The `Measurement` contracts carry `MeasurementStatus` including `verified`, but the architecture states that no review decision makes a measurement verified **[REPO]** (`AnalysisResult` documentation). Verification (M010) must respect that rule and define what "verified" means for generated geometry separately.

---

## 7. Dependency analysis

### 7.1 Proposed package dependencies

Cells show allowed imports. **Enforced** means the rule exists today. **Proposed** means a change to `ALLOWED_IMPORTS` is required, reviewed at the start of the milestone that creates the dependency. **Optional** means a lazy third-party import behind an extra.

| Importing package (rows) / imported package (columns) | `core` | `contracts` | `providers` | `intelligence` | `checkpoints` | `assets` | `versioning` | `geometry` | `compiler` | `verification` | `exporters` |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `core` | | | | | | | | | | | |
| `contracts` | | | | | | | | | | | |
| `ingestion` | enforced | enforced | | | | | | | | | |
| `providers` | enforced | enforced | | | | | | | | | |
| `intelligence` | enforced | enforced | enforced | | | | | | | | |
| `checkpoints` | enforced | enforced | | | | | | | | | |
| `assets` | proposed | proposed | | | | | | | | | |
| `versioning` | proposed | proposed | | | | | | | | | |
| `geometry` | proposed | proposed | | | | | | | | | |
| `compiler` | proposed | proposed | | | | | | proposed | | | |
| `verification` | proposed | proposed | | | | | | proposed | | | |
| `exporters` | proposed | proposed | | | | | | proposed | | | |
| `workflows` | enforced | enforced | enforced | enforced | enforced | proposed | proposed | proposed | proposed | proposed | proposed |

`core` and `contracts` import no SDK package. No other cell is allowed. The matrix contains **no cycles**: it is a layered DAG with `core` and `contracts` at the bottom, the domain packages (`providers`, `checkpoints`, `assets`, `versioning`, `geometry`, `ingestion`) above them, `intelligence`, `compiler`, `verification` and `exporters` above those, and `workflows` on top.

### 7.2 Answers to the specific questions

**Should assets and versioning precede geometry?** Only the *contracts* need to precede the compiler and exporters. Geometry's own value types do not depend on assets. See section 15.

**Can geometry be developed independently of the compiler?** Yes. The compiler consumes geometry (compiler → geometry), never the reverse. Geometry needs only `core` and `contracts`.

**How does the compiler consume geometry contracts?** **[PROP]** The compiler is split into a pure part (specification contracts, parser, semantic validation, planner producing an intermediate representation, all data and no kernel) and an executor that maps each validated step to a fixed, whitelisted geometry operation. The executor imports `geometry`. There is no `eval`, no `exec` and no user-supplied code path.

**How does verification validate geometry results?** **[PROP]** `verification` imports `geometry` to inspect shapes, and consumes the design specification and execution result only as contracts. It does not import `compiler`, so it can verify geometry from any source. It produces a `VerificationReport` contract.

**How do exporters consume verified representations?** **[PROP]** `exporters` imports `geometry` and writes files. The "verified" gate is expressed through the `VerificationReport` contract, which `workflows` checks before calling an exporter. `exporters` does not import `verification`.

**How do intelligence outputs connect to geometry?** **[PROP]** Only through contracts. The path is: `AnalysisResult` (targets, measurements with provenance and `MeasurementStatus`) → a new design-specification contract produced in M012B, with uncertainty and human-review gates carried explicitly → the compiler's intermediate representation (M009) → geometry operations (M008) → verification (M010) → export (M011). `intelligence` never imports `geometry` or `compiler`. `workflows` composes the stages.

**How do applications consume the SDK?** Through the public package namespace, `shapein3d.workflows` for orchestration and `shapein3d.contracts` for data, plus ports the application implements. No SDK package knows an application exists. The boundary test enforces this.

### 7.3 Mandatory versus optional dependencies

| Dependency | Kind | Notes |
|---|---|---|
| `pydantic`, `idna` | Mandatory today | |
| Pillow | Optional (`images`), existing | Pattern to copy |
| Numeric library (numpy) | **Requires owner approval (D-07)** | Needed by every mesh library. Whether it is a hard or optional dependency of `geometry` decides the install footprint. |
| Mesh stack (trimesh, manifold3d) | Optional extra, proposed | Section 8 |
| Solid CAD kernel (OCCT via CadQuery or the OCP bindings) | Optional extra, proposed | Section 8 |
| Provider vendor libraries | Optional extras, one per adapter (M012A) | Never in the base install; credentials stay with the application |
| FastAPI and an ASGI server, database drivers | Backend package only (`shapein3d-api`) | Never imported by the SDK |
| React, TypeScript, Three.js, React Three Fiber | Frontend only | Outside Python packaging |

### 7.4 Dependency risks to manage

- Each new package needs a reviewed edit to `ALLOWED_IMPORTS` and, for third-party kernels, a rule modelled on `PIL_ALLOWED_MODULES` (allowed files, imports only inside functions).
- The boundary test currently scans SDK source only, so `async` code in `packages/shapein3d-api` is permitted **[REPO]**: the test's root is the SDK source directory. This is consistent with keeping asynchronous orchestration outside the SDK.

---

## 8. Geometry technology assessment

### 8.1 Method and limits of this assessment

Repository evidence was gathered locally. External facts come from PyPI JSON metadata for each project and from Open Cascade's license page, fetched during preparation **[RES]**. **No library was installed, no benchmark was run, and no code was written.** Capability and performance statements that are not backed by fetched metadata are tagged **[GEN]** and must be confirmed by the spike M007-T00. The repository's own requirement is Python `>=3.12` and its venv runs 3.12.10 **[REPO]**.

### 8.2 Candidates

| Area | CadQuery 2.8.0 over OCP and Open CASCADE (solid CAD) | trimesh 5.2.1 (mesh) | manifold3d 3.5.5 (mesh booleans) |
|---|---|---|---|
| Python compatibility | Requires Python `>=3.11` **[RES]**. The OCP wrapper `cadquery-ocp 8.0.1.1.0` supports `>=3.11,<3.15` **[RES]**. CadQuery requires `cadquery-ocp>=7.9.3.1,<8.0`, so it does not yet use the OCP 8 line **[RES]**. All fit Python 3.12. | Requires `>=3.10` **[RES]** | Requires `>=3.9` **[RES]** |
| Geometry model | Exact boundary-representation solids and shapes [GEN] | Triangle meshes with an emphasis on watertight surfaces **[RES]** (project description) | Manifold triangle meshes that represent solids **[RES]** (project description) |
| Boolean operations | Solid union, cut and intersection [GEN] | Booleans through an external backend; `manifold3d` is listed in trimesh's `easy` extra **[RES]**; behaviour [GEN] | Its main purpose; the project describes guaranteed-manifold results **[RES]** (claim not independently tested) |
| CAD interchange (STEP) | STEP import and export through OCCT [GEN] | STEP **load** through `cascadio`, listed in trimesh's `recommend` extra **[RES]**; no STEP export known [GEN] | None |
| Mesh formats (STL, OBJ, GLB, glTF, PLY) | STL export and tessellation to meshes [GEN]; not a mesh-interchange library | Broad loading and export of mesh formats [GEN] | None; operates on mesh arrays |
| Validation and repair | OCCT shape checking and healing tools [GEN] | Watertightness, volume, bounds and repair helpers [GEN] | Output manifoldness by construction **[RES]** (claim); no general repair role |
| Performance, large models | **Requires investigation** (spike with representative parts and rooms) | **Requires investigation** | **Requires investigation** |
| Dependencies | **Heavy.** CadQuery's own requirements include `cadquery-ocp`, `ezdxf`, `multimethod`, `nlopt`, `runtype`, `casadi`, `trame`, `trame-vtk`, `trame-components`, `trame-vuetify`, `pyparsing`, `scipy`, `numba` **[RES]**. `cadquery-ocp 8.0.1.1.0` requires `vtk==9.6.2` **[RES]**, and its cp314 Windows wheel is about 48 MB **[RES]**. | Hard dependency: `numpy>=1.21` only **[RES]**. Extras (`easy`, `recommend`) add scipy, networkx, shapely, lxml, manifold3d, cascadio and others **[RES]**. | `numpy` only **[RES]**; native extension |
| Native code | OCCT (C++) bundled in wheels; per-platform wheel availability **requires investigation** | Pure Python **[RES]** (project description) | Native extension; wheels per platform **requires investigation** |
| Licence | CadQuery: Apache License 2.0 **[RES]**. OCP wrapper: Apache-2.0 **[RES]**. **OCCT itself: LGPL 2.1 with an additional exception** **[RES]**. The 7.9.0 release notes add a warning about LGPL 2.1 limits for static linking **[RES]**. | MIT **[RES]** | Apache-2.0 (PyPI classifier) **[RES]** |
| Maintenance signals | Latest uploads: `cadquery` 2.8.0 on 2026-06-21, `cadquery-ocp` 8.0.1.1.0 on 2026-10-05 **[RES]**. Wider health (issue backlog, release cadence, bus factor) **requires investigation**. | 5.2.1 uploaded 2026-11-12 **[RES]**; wider health **requires investigation** | 3.5.5 uploaded 2026-11-13 **[RES]**; wider health **requires investigation** |

### 8.3 Other candidates

None of these were researched. They stay *Requires investigation* and become relevant only if the spike finds a gap.

| Candidate | Why it might matter | Status |
|---|---|---|
| `build123d` | A newer Python CAD API over the same OCCT stack | Requires investigation |
| `pythonocc-core` | Direct OCCT bindings with a different packaging story | Requires investigation (licence expected to follow OCCT; not verified) |
| Open3D, PyMeshLab, PyVista and VTK, `fast-simplification` | Mesh processing, simplification and repair | Requires investigation; licences not verified |
| `numpy-stl` and format-specific writers | Minimal STL, OBJ and PLY output without a large stack | Requires investigation |
| A pure-Python GLB writer inside `exporters` | Avoids a dependency for GLB output | Requires investigation; effort versus risk |

### 8.4 Assessment and recommendation **[PROP]**

1. **Use different tools for different responsibilities.** A mesh library fits triangle-mesh analysis, repair, simplification and mesh-format export. A solid CAD kernel fits exact parametric modelling and STEP. The two cover different needs and the roadmap should not force one library to do both.
2. **SDK-owned protocols first.** `geometry` should define small protocols (for example a mesh kernel and a solid kernel) and a lightweight in-memory representation, so that `compiler`, `verification` and `exporters` never import a third-party library directly. Adapters live in `geometry` behind optional extras, imported lazily, with a boundary rule like the Pillow rule.
3. **Keep the base install light.** CadQuery's hard dependencies (numba, casadi, scipy, a web-viewer stack) are large for an SDK whose base install currently needs only Pydantic and idna **[REPO][RES]**. A mesh-only application (for example PartScout's viewer) should not have to install a CAD kernel. A direct OCP binding, CadQuery, or `build123d` is a decision for the spike, not for this roadmap.
4. **Licensing needs a legal-aware owner decision.** Distributing OCCT inside wheels as a separately replaceable shared library is the usual way to meet LGPL 2.1 terms **[GEN]**. Static linking is discouraged by Open Cascade **[RES]**. Because the project `LICENSE` is empty **[REPO]** and the SDK's own licence is undecided, this cannot be closed yet (D-01).
5. **Do not execute generated code.** CadQuery is itself a Python scripting API. The compiler may call its programmatic API only from fixed SDK code that maps validated steps to whitelisted operations. It must never `exec` AI-generated or user-supplied CadQuery scripts.
6. **Parsing STEP, GLB and OBJ files is attack surface.** Treat uploaded 3D files like images: size, count and depth limits checked before parsing, and a documented isolation recommendation for decoding untrusted input.

The spike M007-T00 turns these hypotheses into a decision: install candidates in a disposable environment (never in the repository), run representative models through each, measure install size, wheel availability on the target operating systems, boolean robustness, memory and time, then record an architecture decision.

---

## 9. Milestone roadmap

### 9.1 Milestones

| ID | Milestone | Status | Depends on | Packages |
|---|---|---|---|---|
| 005A | Intelligence Architecture | **Completed** | none | contracts, providers, intelligence, checkpoints, workflows, ingestion |
| 006 | Assets and Versioning Foundation | Planned; *requires owner approval*; **recommended next** | 005A, D-03 | contracts, assets, versioning |
| 007 | Geometry Engine Foundation | Planned (T00 spike is *requires investigation*); *requires owner approval* | 005A; D-01, D-02, D-04, D-05, D-07 | contracts, geometry |
| 008 | Geometry Operations | Planned after 007 | 007 | geometry |
| 009 | Compiler Engine | Planned after 007 and 008; the specification schema *requires investigation* | 007, 008, 006 (execution provenance) | contracts, compiler |
| 010 | Verification Engine | Planned after 008; constraint checks depend on 009-T01 | 008, 009-T01 | contracts, verification |
| 011A | Mesh Export and Interoperability | Planned after 007 | 007; 006 for asset metadata | exporters |
| 011B | CAD Exchange (STEP) | Requires investigation | 008 and a solid kernel decision | exporters |
| 012A | Real Provider Adapters | Planned; independent of geometry | 005A | providers |
| 012B | Design Interpretation and AI-to-Geometry Orchestration | Requires investigation | 009, 010, 011A, 012A | intelligence, workflows |
| 013 | Backend and API Infrastructure | Requires investigation; skeleton can start after 006 | 006; 005A workflows; later 011 and 012B | `shapein3d-api`, infrastructure |
| 014 | Shared 3D Workspace | Requires investigation; shell can start early | 011A (GLB); 013 for server integration | frontend, `shared/` |
| 015 | PartScout | Requires owner approval; requirements not documented | 012A, 013; 014 for 3D | `apps/partscout` |
| 016 | SpaceFit | Requires owner approval; requirements not documented | 009, 010, 011A, 013, 014; 012B if AI-assisted | `apps/spacefit` |
| 017A | Continuous Engineering Baseline | **Planned; recommend starting now** | none | repository root, CI |
| 017B | Production and Release | Planned | all above | all |

### 9.2 Changes from the initial proposal, and why

| Change | Reason (evidence) |
|---|---|
| **Split 011 into 011A (mesh export) and 011B (STEP).** | Mesh formats depend only on the geometry foundation (007). STEP needs a solid kernel, which may arrive later. Splitting lets the viewer (014) get GLB early. |
| **Split 012 into 012A (adapters) and 012B (design interpretation).** | A real detector adapter depends on nothing after 005A **[REPO]**: `ObjectDetector` and `DetectionWorkflow` are complete. Design interpretation depends on the compiler specification, so it belongs late. |
| **Split 017 and pull 017A forward.** | There is no CI, no type checker and no licence **[REPO]**. Delaying them until release lets defects accumulate unseen. They are small and independent. |
| **Move "format conversions" from 008 to 011.** | Conversion is import or export, which `exporters` owns. 008 keeps geometry-internal operations. |
| **Allow 006 and the geometry spike (007-T00) to run in parallel.** | Geometry value types do not depend on assets (section 7.2). The spike installs nothing in the repository. |
| **Allow the backend skeleton (013) and PartScout's first slice to proceed without geometry.** | Image identification and review need `DetectionWorkflow` only **[REPO]**. |
| **Keep 006 before the compiler and exporters.** | Rule A10 supports only `detection` and `review` operation kinds **[REPO]**. Generated artifacts need a provenance design before anything produces them (D-03). |

---

## 10. Detailed task breakdown

Each task lists its ID, title, objective, packages affected, dependencies, deliverables, acceptance criteria, required tests, security or architectural considerations and definition of done. **Every task additionally meets the common standards in section 12.** Tasks are sized to be one meaningful Kiro prompt or a tightly related group. Tasks in later milestones are intentionally less detailed because their scope requires investigation. They are refined at change control (section 16) before approval.

### Milestone 006: Assets and Versioning Foundation

Purpose: give generated and stored artifacts a durable identity, a content hash and an append-only history, without storing anything in the SDK.

**Prerequisite decisions: D-03** (how generated artifacts connect to provenance), D-13 (`storage_dir`).

#### M006-T01: Asset identity, metadata, content hash and storage port
- **Objective:** Define how the SDK refers to a stored file or model without owning storage.
- **Packages:** `contracts` (data types), `assets` (hashing and validation helpers, port protocol), `core` only if `storage_dir` changes (D-13).
- **Depends on:** 005A; decision D-03.
- **Deliverables:** An asset identifier, a `ContentHash` type with canonical SHA-256 validation, an `AssetRef` and `AssetMetadata` contract (kind, media type, byte size, hash, units where applicable, creator and source references), an application-implemented `AssetReader` port modelled on `MediaReader`, and a verified-read helper that checks size and hash before use, modelled on `read_verified_media`.
- **Acceptance:** Contracts are frozen and strict, serialize deterministically, reject unknown fields, and never contain paths, URLs or bytes. The helper rejects a size or hash mismatch with a fixed-text error and never trusts reader output. Imports respect the boundary table.
- **Tests:** Golden serialization fixtures; hash canonical-form and rejection cases; reader-failure and over-limit cases; no-storage and import-boundary tests; sync-only test.
- **Security / architecture:** Application-owned storage. No filesystem access in the SDK. Fixed-text errors with no values. Update `ALLOWED_IMPORTS` for `assets` deliberately.
- **Definition of done:** Common standards, plus an SDK README section and a recorded decision on `storage_dir`.

#### M006-T02: Revision identity and append-only version history
- **Objective:** Record immutable revisions and their lineage of models and designs, including source-to-generated relationships.
- **Packages:** `contracts`, `versioning`.
- **Depends on:** M006-T01.
- **Deliverables:** A `Revision` contract (identity, parent revisions, change summary, asset references, producer), a `RevisionHistory` contract with a `sequence` for compare-and-swap, and a pure `append_revisions` function with `apply_reviews`-style atomicity, idempotent replay and fixed-text errors. Lineage records which source asset or revision produced which generated asset.
- **Acceptance:** History is append-only. Existing revisions are never edited. A replay of identical content is a no-op that returns the same object. A conflicting replay is rejected. Cycles in lineage are rejected. A failed call leaves the input unchanged.
- **Tests:** Atomicity at each failure stage; idempotency; conflict; cycle detection; prefix-preservation property tests; boundary and sync-only tests.
- **Security / architecture:** No persistence. A published concurrency note: applications compare `sequence`. Reuse, do not duplicate, canonical hashing.
- **Definition of done:** Common standards, plus README documentation.

#### M006-T03: Provenance link for generated artifacts
- **Objective:** Resolve D-03 and implement the chosen way to record that an operation produced a generated asset or revision.
- **Packages:** `contracts`, possibly `checkpoints` documentation.
- **Depends on:** M006-T01, T02; decision D-03.
- **Deliverables:** Either additive new `OperationKind` values and rules in `AnalysisResult` (which must keep every previously valid v1 document valid, per the schema policy **[REPO]**), or a separate generation-record contract that leaves `AnalysisResult` unchanged. Golden v1 fixtures proving old documents still validate.
- **Acceptance:** Existing fixtures validate unchanged. A generated asset has exactly one producing record. Provenance has no cycle. Schema version policy is followed.
- **Tests:** Backward-compatibility fixtures, new-rule tests, A1 to A14 regression.
- **Security / architecture:** Public contract change: needs explicit owner approval and a change-control entry.
- **Definition of done:** Common standards, plus a changelog entry in this roadmap.

### Milestone 007: Geometry Engine Foundation

Purpose: represent 3D shapes and transforms in SDK-owned types and put a kernel abstraction in front of third-party libraries.

**Prerequisite decisions: D-01, D-02, D-04, D-05, D-07.** T00 produces input for D-04.

#### M007-T00: Geometry technology spike and architecture decision record
- **Objective:** Replace the hypotheses in section 8 with measured facts and record a decision.
- **Packages:** none changed. Output is an ADR in `docs/architecture/`.
- **Depends on:** nothing in the repository; D-01 for the licence analysis.
- **Deliverables:** A written ADR comparing candidates on install size, wheel availability on the target platforms, boolean robustness, STEP and mesh round trips, validation and repair support, memory and time on representative models. A recommended extras layout. Spike scripts are discarded or kept outside the SDK source.
- **Acceptance:** Every *Requires investigation* cell in section 8.2 is resolved or explicitly deferred. The ADR names the chosen mesh and solid stacks (or states that only one is needed) and the licence obligations.
- **Tests:** The spike's own reproducible scripts; no SDK tests are added.
- **Security / architecture:** The spike installs nothing into the repository environment or `pyproject.toml`. File parsers are assessed for untrusted-input risk.
- **Definition of done:** The ADR is committed and the owner has accepted D-04.

#### M007-T01: Geometry value contracts and conventions
- **Objective:** Define strict 3D value types and the coordinate and unit conventions.
- **Packages:** `contracts` or `geometry`, per D-02.
- **Depends on:** D-02, D-05 (not on M006).
- **Deliverables:** 3D vector, rigid and affine transform, axis-aligned 3D bounding box, geometry metadata (units reuse `LengthUnit`), geometry reference, and a documented coordinate system (handedness, up axis, units). Exact comparison rules.
- **Acceptance:** Frozen strict contracts; NaN and infinity rejected; transforms composable and invertible where defined; units explicit everywhere; relationship to the 2D image coordinate convention documented.
- **Tests:** Property-style tests for composition and inversion, serialization fixtures, rejection cases, boundary and sync-only tests.
- **Security / architecture:** No third-party dependency in the base install. No numpy requirement unless D-07 decides otherwise.
- **Definition of done:** Common standards, README section.

#### M007-T02: Kernel protocols and in-memory mesh representation
- **Objective:** Create the abstraction that keeps third-party libraries out of the rest of the SDK.
- **Packages:** `geometry`, `core` (use existing `GeometryError`).
- **Depends on:** M007-T00, M007-T01.
- **Deliverables:** Mesh data representation (vertices, faces, optional normals, units), mesh and solid kernel protocols, a pure-Python reference implementation sufficient for tests, the lazy-import and boundary rule for optional kernels, and `GeometryError` mapping with fixed-text messages.
- **Acceptance:** Importing `shapein3d.geometry` never imports a third-party kernel. A reference kernel passes a shared conformance suite that any adapter must also pass.
- **Tests:** Conformance suite, lazy-import subprocess test, boundary-rule tests, size and count limits tests.
- **Security / architecture:** Limits on vertex and face counts before allocating. Optional extras declared with justified version ranges, as for Pillow.
- **Definition of done:** Common standards, plus fresh-install verification with and without the new extra (wheel build).

#### M007-T03: First optional kernel adapter (mesh)
- **Objective:** Provide a real mesh kernel behind an extra.
- **Packages:** `geometry`; `pyproject.toml` (extra).
- **Depends on:** M007-T02; D-04, D-07.
- **Deliverables:** A mesh adapter implementing the protocol, an extra with a justified version range, conformance results.
- **Acceptance:** The adapter passes the shared conformance suite. Base install and import work without the extra.
- **Tests:** Conformance suite, graceful absence tests, fresh-install checks in two environments.
- **Security / architecture:** Document native-code risk and version policy.
- **Definition of done:** Common standards.

### Milestone 008: Geometry Operations

#### M008-T01: Transforms and analysis
- **Objective:** Deterministic operations that need no boolean engine.
- **Packages:** `geometry`.
- **Depends on:** M007.
- **Deliverables:** Translation, rotation, scaling, composition of transforms, bounding box, centroid, surface area and volume calculations (with documented numerical tolerance and unit handling).
- **Acceptance:** Results are deterministic and independent of the adapter. Known shapes yield analytic results within a documented tolerance. Operations never mutate inputs.
- **Tests:** Analytic cases, unit-conversion cases, determinism tests, edge cases (degenerate, empty, huge).
- **Security / architecture:** Limits on input size. Floating-point policy recorded.
- **Definition of done:** Common standards.

#### M008-T02: Booleans, repair and simplification
- **Objective:** Kernel-dependent mesh operations behind the protocol.
- **Packages:** `geometry`.
- **Depends on:** M008-T01; D-04.
- **Deliverables:** Union, difference and intersection; mesh repair and simplification with explicit reports of what changed; failure modes mapped to `GeometryError`.
- **Acceptance:** Inputs are never modified. A report lists every repair. Failures are fixed-text errors. Behaviour is covered by the conformance suite.
- **Tests:** Boolean identity and containment cases, non-manifold input cases, repair-report tests, regression models.
- **Security / architecture:** Time and size limits to bound work. No silent repair.
- **Definition of done:** Common standards.

#### M008-T03: Solid-kernel adapter (conditional)
- **Objective:** Exact solid modelling, if M007-T00 selects a CAD kernel.
- **Packages:** `geometry`; `pyproject.toml` (extra).
- **Depends on:** M008-T02; D-01, D-04.
- **Deliverables:** Solid adapter, conformance results, licence notices.
- **Acceptance:** As M007-T03, plus licence obligations documented.
- **Tests:** Conformance, graceful absence, fresh-install checks.
- **Security / architecture:** LGPL obligations (D-01). No code-execution API exposed.
- **Definition of done:** Common standards. *Requires investigation* until D-04.

### Milestone 009: Compiler Engine

#### M009-T01: Design specification and intermediate representation contracts
- **Objective:** Define a structured, closed-vocabulary description of a model that is not code.
- **Packages:** `contracts`.
- **Depends on:** M007; M012B research on what intelligence can supply (*requires investigation*).
- **Deliverables:** Specification contracts (dimensions with units, provenance and uncertainty, parts, parameters, constraints), an intermediate representation of ordered steps with a closed operation vocabulary, schema versioning.
- **Acceptance:** Every field is typed. There is no free-form code, expression language or script field. Uncertain or unreviewed inputs are representable and cannot be silently treated as exact.
- **Tests:** Strict-rejection tests (including attempts to smuggle code), golden fixtures, provenance-field tests.
- **Security / architecture:** The compiler never executes AI-generated code. A closed vocabulary is the control.
- **Definition of done:** Common standards.

#### M009-T02: Parser, semantic validation and planner
- **Objective:** Turn a specification into a validated, deterministic plan.
- **Packages:** `compiler`.
- **Depends on:** M009-T01.
- **Deliverables:** Parsing, semantic checks (units, references, parameter ranges, constraint consistency), planning into the IR with a stable ordering, bounded resource estimates.
- **Acceptance:** The same specification always produces the same plan. All errors are reported with stable codes and fixed text.
- **Tests:** Determinism, cycle and reference errors, limit tests, property tests on ordering.
- **Security / architecture:** Pure functions: no kernel, file or network access.
- **Definition of done:** Common standards.

#### M009-T03: Executor, execution result and provenance
- **Objective:** Execute a plan through whitelisted geometry operations.
- **Packages:** `compiler`, `contracts`.
- **Depends on:** M009-T02, M008, M006-T03.
- **Deliverables:** An executor mapping each IR step to a fixed geometry operation, an execution-result contract, provenance linking inputs to generated assets and revisions, and failure handling with no partial result.
- **Acceptance:** Deterministic output for fixed inputs. A failure returns no partial result. Provenance is append-only and acyclic.
- **Tests:** End-to-end spec-to-geometry cases on the reference kernel, failure-injection tests, determinism, boundary tests.
- **Security / architecture:** No `eval`, `exec` or dynamic import. A test asserts the executor's operation table is a closed whitelist.
- **Definition of done:** Common standards.

### Milestone 010: Verification Engine

#### M010-T01: Verification contracts and mesh integrity checks
- **Objective:** Report on the validity of geometry in a structured way.
- **Packages:** `contracts`, `verification`.
- **Depends on:** M008.
- **Deliverables:** `VerificationReport`, check results with severity and stable codes, checks for validity, watertightness, non-manifold edges, degenerate faces and, where the kernel supports it, self-intersection (capabilities are reported, not assumed), plus volume and surface sanity checks.
- **Acceptance:** Unsupported checks are reported as *not run*, never as passed. Reports are deterministic.
- **Tests:** Known-bad models for each check, determinism, no-false-pass tests.
- **Security / architecture:** Bounded work. No mutation of the inspected geometry.
- **Definition of done:** Common standards.

#### M010-T02: Dimension and constraint verification
- **Objective:** Check generated geometry against the design specification.
- **Packages:** `verification`.
- **Depends on:** M010-T01, M009-T01.
- **Deliverables:** Dimension checks within tolerances, constraint checks, classification of failures, and a documented definition of "verified" for generated geometry that respects the rule that no review decision makes a *measurement* verified **[REPO]**.
- **Acceptance:** Tolerances are explicit. Failures are classified (specification error, execution error, kernel limit).
- **Tests:** Pass and fail cases per constraint type, tolerance boundaries, classification tests.
- **Security / architecture:** `verification` does not import `compiler`.
- **Definition of done:** Common standards.

### Milestone 011: Export and Interoperability

#### M011A-T01: Mesh exporters (STL, OBJ, GLB)
- **Objective:** Write mesh files with units and metadata handled explicitly.
- **Packages:** `exporters`; `contracts` only if D-06 changes `ExportFormat`.
- **Depends on:** M007; M006-T01 (asset metadata).
- **Deliverables:** Exporters for the formats in `ExportFormat` that are mesh-based (STL, OBJ, GLB), producing bytes or writing through an application-supplied sink (no SDK-owned storage), unit and metadata preservation rules, and a post-export validation that re-reads the result.
- **Acceptance:** Output parses with an independent reader. Units are explicit or documented as unitless for the format. A round-trip within tolerance passes. PLY and glTF only after D-06.
- **Tests:** Round-trip, golden bytes, unit tests, malformed-input tests, sink-failure tests.
- **Security / architecture:** The SDK performs no filesystem access of its own. Limits on size.
- **Definition of done:** Common standards, README section.

#### M011B-T01: STEP export and import validation (conditional)
- **Objective:** CAD interchange.
- **Packages:** `exporters`, `geometry`.
- **Depends on:** M008-T03.
- **Deliverables:** STEP export and an import-validation path that treats files as untrusted.
- **Acceptance:** Round trip within tolerance for supported shapes. Unsupported features are rejected with fixed-text errors.
- **Tests:** Round-trip, malformed-file tests, limit tests.
- **Security / architecture:** Untrusted CAD parsing is attack surface. Limits before parsing. Isolation guidance documented.
- **Definition of done:** Common standards. *Requires investigation* until D-04.

### Milestone 012: Advanced Intelligence Integration

#### M012A-T01: First provider adapter as an optional extra
- **Objective:** Prove the provider boundary with a real vendor behind an extra.
- **Packages:** `providers` (or a separate adapter distribution; D-10).
- **Depends on:** 005A.
- **Deliverables:** One adapter implementing `ObjectDetector`, an extra, credential handling that stays with the application, conformance and contract tests using recorded fixtures (no live network in the default suite).
- **Acceptance:** The base install is unaffected. Responses pass strict validation. Failures map to `provider_failed` or `invalid_provider_response`.
- **Tests:** Recorded-response tests, failure-mapping tests, credentials-never-logged test, boundary tests.
- **Security / architecture:** The SDK stores no credentials. Network code lives only in the adapter. *Requires owner approval* (vendor choice).
- **Definition of done:** Common standards, plus fresh-install checks with and without the extra.

#### M012B-T01: Design interpretation contracts and workflow
- **Objective:** Convert reviewed analysis results into the design specification with uncertainty.
- **Packages:** `intelligence`, `workflows`, `contracts`.
- **Depends on:** M009-T01, M010, M011A, M012A.
- **Deliverables:** A mapping from `AnalysisResult` and measurements to the specification, human-review gates through checkpoints, and a generation workflow composing detection, interpretation, compile, verify and export.
- **Acceptance:** Uncertain or unreviewed measurements stay marked so. A single image is never treated as enough for exact reconstruction **(R-01)**. Provider replacement does not change contracts.
- **Tests:** Workflow integration tests with fakes, review-gate tests, resume and idempotency tests.
- **Security / architecture:** No code execution. Provider output is never trusted beyond the validated contracts. *Requires investigation.*
- **Definition of done:** Common standards.

#### M012B-T02: Multi-view and reference analysis (investigation first)
- **Objective:** Find out whether more than one view, or a physical reference object, is needed for dimensions that are good enough to compile. Support it only if the investigation justifies it.
- **Packages:** `providers`, `intelligence`, `contracts` (only if new contracts are justified).
- **Depends on:** M012B-T01. *Requires investigation; requires owner approval.*
- **Deliverables:** A written investigation of what the existing reference-measurement contracts (`PlaneHomography`, `ReferenceObservation`, `MeasurementSet`) already support and what multi-view would add. If approved, a follow-up task definition.
- **Acceptance:** The investigation states which accuracy claims are and are not supportable, with evidence. No code is added before approval.
- **Tests:** None for the investigation. Any follow-up task defines its own tests, which must include a regression run of the single-image workflow.
- **Security / architecture:** The existing single-image scope and strict validation must not regress.
- **Definition of done:** The investigation document is committed and the owner has decided whether to proceed.

### Milestone 013: Backend and API Infrastructure

All tasks here *require investigation*. The service layer is separate from the synchronous SDK: asynchronous code lives in `packages/shapein3d-api`, never in the SDK.

#### M013-T01: API skeleton, versioning and error model
- **Objective:** A minimal service exposing the detection workflow.
- **Packages:** `shapein3d-api`, `infrastructure`.
- **Depends on:** M006; 005A.
- **Deliverables:** A service skeleton (FastAPI is the proposed candidate, to confirm), API versioning, a safe error model that maps SDK error codes, and endpoints to start and resume a detection workflow.
- **Acceptance:** SDK calls are run so that blocking SDK code does not block the event loop. Error responses expose codes only.
- **Tests:** API tests with fakes, error-mapping tests, no SDK `async` leakage test.
- **Security / architecture:** Input size limits at the edge. The SDK remains synchronous.
- **Definition of done:** Common standards, plus a documented run procedure.

#### M013-T02: Persistence and storage adapters
- **Objective:** Application-owned persistence for checkpoints, assets and media.
- **Packages:** `shapein3d-api`, `infrastructure`.
- **Depends on:** M013-T01, M006.
- **Deliverables:** Database and object-store adapters implementing the SDK ports, compare-and-swap on `sequence`, migrations plan.
- **Acceptance:** Concurrent reviewers cannot overwrite each other. Stored checkpoints are integrity-protected (the SDK does not authenticate checkpoints **[REPO]**).
- **Tests:** Concurrency tests, adapter conformance tests.
- **Security / architecture:** An HMAC or equivalent over stored checkpoints. Secrets only in environment configuration.
- **Definition of done:** Common standards.

#### M013-T03: Jobs, progress, authentication, authorization and observability
- **Objective:** Production service concerns.
- **Packages:** `shapein3d-api`.
- **Depends on:** M013-T02; D-08, D-11.
- **Deliverables:** Job orchestration and progress reporting, authentication and authorization, rate limiting, logging and observability.
- **Acceptance:** Provisional: long-running calls do not block requests, progress is observable, unauthenticated or unauthorized calls are rejected, and limits protect the service. Final criteria depend on D-08 and D-11.
- **Tests:** Provisional: job lifecycle and failure tests, authentication and authorization tests, rate-limit tests, log-redaction tests.
- **Security / architecture:** The SDK stays synchronous: blocking SDK calls run outside the event loop. Secrets never appear in logs. *Requires investigation; requires owner approval.*
- **Definition of done:** Common standards, plus an operations note on configuration and monitoring.

### Milestone 014: Shared 3D Workspace

All tasks here *require investigation* (D-10). The workspace is shared so both applications can reuse it.

#### M014-T01: Workspace shell and viewport
- **Objective:** Load and display exported models.
- **Packages:** frontend (location per D-10), `shared/`.
- **Depends on:** M011A.
- **Deliverables:** A React and TypeScript workspace (Three.js through React Three Fiber is the proposed candidate, to confirm), GLB loading, camera controls, a model hierarchy panel.
- **Acceptance:** Provisional: a GLB produced by M011A loads, can be orbited and framed, and its hierarchy is listed. Large models degrade gracefully.
- **Tests:** Provisional: component tests, a smoke test that loads a golden GLB, and a visual check recorded with the task.
- **Security / architecture:** Treat loaded files as untrusted. The workspace does not import application code. *Requires investigation* (D-10).
- **Definition of done:** Common standards adapted to the frontend toolchain (build, type-check and lint results reported honestly), plus usage notes.

#### M014-T02: Selection, transforms and measurements
- **Objective:** Interactive editing support.
- **Packages:** frontend, `shared/`.
- **Depends on:** M014-T01.
- **Deliverables:** Selection, transform controls, measurements, materials.
- **Acceptance:** Provisional: selection and transforms behave consistently with the SDK's coordinate and unit conventions (D-05). A displayed measurement states its units and whether it is estimated or verified.
- **Tests:** Provisional: interaction tests and unit-consistency tests against SDK fixtures.
- **Security / architecture:** Edits are proposals sent through the API. The workspace never writes SDK records directly. *Requires investigation.*
- **Definition of done:** Common standards adapted to the frontend toolchain.

#### M014-T03: Import/export interface, undo and redo
- **Objective:** Complete the workspace.
- **Packages:** frontend, `shared/`.
- **Depends on:** M014-T02, M013.
- **Deliverables:** Import and export through the API, an undo and redo history.
- **Acceptance:** Provisional: undo and redo restore exact earlier states, and exports are those the API produced and verified.
- **Tests:** Provisional: history property tests, import and export integration tests against the API with fakes.
- **Security / architecture:** Uploaded files are untrusted and validated server-side before they are shown. *Requires investigation.*
- **Definition of done:** Common standards adapted to the frontend toolchain.

### Milestones 015 and 016: Applications

*Requires owner approval; application requirements are not documented anywhere in the repository.* **[REPO]**: the application READMEs are empty. Before any task is approved, each application needs a requirements document. The tasks below only show the intended dependencies.

#### M015-T01: PartScout identification slice
- **Objective:** Identify a part from an image, review the result and save it.
- **Packages:** `apps/partscout`.
- **Depends on:** M012A, M013-T01, M013-T02. **Does not need geometry.**
- **Deliverables:** To be defined with requirements: component discovery, search, specifications and comparisons.
- **Acceptance:** Provisional: a user can submit an image, see the detection result, answer review requests, and find the saved result again. The application imports only public SDK APIs.
- **Tests:** Provisional: application tests against the SDK with a fake detector, an end-to-end test in the top-level `tests/end-to-end` directory.
- **Security / architecture:** Application-specific data stays in the application. Uploads follow the SDK's ingestion limits.
- **Definition of done:** Common standards, plus a requirements document approved by the owner.

#### M015-T02: PartScout 3D view and CAD integration
- **Objective:** Show a part in 3D and link CAD data.
- **Packages:** `apps/partscout`, frontend workspace.
- **Depends on:** M015-T01, M014, M011.
- **Deliverables:** To be defined with requirements: 3D visualization, CAD links, compatibility information.
- **Acceptance:** Provisional: a part is displayed from an exported model and shows the units and provenance of its dimensions.
- **Tests:** Provisional: application tests and a workspace integration test.
- **Security / architecture:** Third-party CAD files are untrusted input. *Requires investigation.*
- **Definition of done:** Common standards.

#### M016-T01: SpaceFit room and furniture model
- **Objective:** Room dimensions, geometry and furniture placement.
- **Packages:** `apps/spacefit`.
- **Depends on:** M009 to M011A, M013, M014.
- **Deliverables:** To be defined with requirements: room geometry, furniture models, placement and constraints, space utilization, export.
- **Acceptance:** Provisional: a room and furniture can be defined with explicit units, placed under constraints that are checked, and exported. Measured inputs keep their provenance and uncertainty.
- **Tests:** Provisional: constraint and placement tests, an export round trip, an end-to-end test.
- **Security / architecture:** Application logic stays in the application. Any reusable capability moves into the SDK only through a roadmap change. *Requires investigation; requires owner approval.*
- **Definition of done:** Common standards, plus an approved requirements document.

### Milestone 017: Production and Release

#### M017-T01 (017A): Continuous engineering baseline
- **Objective:** Make the existing quality checks automatic and decide the missing project basics.
- **Packages:** repository root; no SDK behaviour change.
- **Depends on:** nothing. **Recommended to start now**, in parallel with M006. Requires D-01 and D-09.
- **Deliverables:** A project licence in `LICENSE`, a root README, CI running unit tests with `-W error::DeprecationWarning`, compile checks, the import-boundary and sync-only tests and `git diff --check`-style hygiene on the SDK, a wheel build with fresh-install checks in a matrix with and without extras, and a decision on type checking (adopt a checker and configure it, or record why not).
- **Acceptance:** CI passes on `main`. The build matrix covers the supported Python versions. No existing test is weakened.
- **Tests:** CI itself is the test. A deliberately failing boundary violation is demonstrated once on a throwaway branch or locally.
- **Security / architecture:** No secrets in CI configuration. Pin or constrain tool versions.
- **Definition of done:** Common standards. This task is the first to make "CI passed" a verifiable statement.

#### M017-T02 (017B): API stability and security review
- **Objective:** Freeze public APIs and review risks.
- **Packages:** all SDK packages (documentation and fixes only).
- **Depends on:** M009 to M013.
- **Deliverables:** Public API list and a semantic-versioning policy, a security review of every parser and port, a performance and large-model review with recorded benchmarks.
- **Acceptance:** Every public symbol is classified stable or provisional. Each untrusted-input parser has documented limits and a test for them. Benchmarks exist for the agreed model sizes.
- **Tests:** An API-surface test that fails on an unreviewed public change, limit tests for each parser, performance tests in the top-level `tests/performance` directory.
- **Security / architecture:** Findings are fixed as separate named fix tasks. *Requires investigation.*
- **Definition of done:** Common standards, plus a signed-off review document in `docs/`.

#### M017-T03 (017B): Release, deployment and onboarding
- **Objective:** A repeatable release.
- **Packages:** repository root, `infrastructure/`, `docs/`.
- **Depends on:** M017-T02, M017-T01.
- **Deliverables:** Release versioning, installation and upgrade documentation, deployment configuration, developer onboarding guide.
- **Acceptance:** A release is built, installed in clean environments (with and without each extra) and exercised by a documented smoke test. Upgrade notes cover every contract schema change.
- **Tests:** The release smoke test in CI, installation matrix tests.
- **Security / architecture:** Dependency and licence review before release. No secrets in published artifacts. *Requires investigation.*
- **Definition of done:** Common standards, plus a tagged release recorded in the changelog.

---

## 11. Milestone dependency graph

Solid arrows are hard dependencies. Dashed arrows are soft dependencies (data or metadata needed only for part of the milestone, or a decision that should precede it). Milestones in the same horizontal layer without an arrow between them can run in parallel.

```mermaid
flowchart TD
    M005A["005A Intelligence Architecture<br/>COMPLETED"]
    M017A["017A Engineering baseline<br/>CI, licence, typing decision"]
    M006["006 Assets and Versioning<br/>contracts"]
    M007["007 Geometry Foundation<br/>T00 spike first"]
    M008["008 Geometry Operations"]
    M009["009 Compiler Engine"]
    M010["010 Verification Engine"]
    M011A["011A Mesh export"]
    M011B["011B STEP exchange<br/>conditional"]
    M012A["012A Provider adapters"]
    M012B["012B Design interpretation<br/>and orchestration"]
    M013["013 Backend and API"]
    M014["014 Shared 3D workspace"]
    M015["015 PartScout"]
    M016["016 SpaceFit"]
    M017B["017B Production and release"]

    M005A --> M017A
    M005A --> M006
    M005A --> M007
    M005A --> M012A
    M007 --> M008
    M007 --> M011A
    M008 --> M009
    M008 --> M010
    M008 --> M011B
    M009 --> M010
    M006 -.-> M009
    M006 -.-> M011A
    M006 --> M013
    M009 --> M012B
    M010 --> M012B
    M011A --> M012B
    M012A --> M012B
    M011A --> M014
    M012A --> M015
    M013 --> M015
    M014 -.-> M015
    M009 --> M016
    M010 --> M016
    M011A --> M016
    M012B -.-> M016
    M013 --> M016
    M014 --> M016
    M011B -.-> M016
    M013 -.-> M014
    M015 --> M017B
    M016 --> M017B
    M012B --> M017B
    M017A -.-> M017B
```

**Critical path of the SDK:** 005A → 007 → 008 → 009 → 010 → 016. For AI-assisted generation, 012B joins this chain after 010 and before 016 (dashed edge: SpaceFit can start without it if rooms are entered by hand). `M006` is on the critical path only through the soft dependencies into 009 and 013. Because the geometry spike (M007-T00) starts without waiting for 006, starting it early shortens the critical path.

**Parallel work after 005A:** 006, 007-T00 and 007-T01, 012A and 017A do not depend on one another.

**Tasks to finish before application integration:**

| Application | Needs |
|---|---|
| PartScout, first slice (identification, review, search) | 012A-T01, 013-T01 and 013-T02. **No geometry.** |
| PartScout, 3D and CAD | Plus 014, and 011A (and 011B for STEP) |
| SpaceFit | 007 to 011A, 013, 014; plus 012B if AI-assisted |

Package-level dependency graph, a layered DAG (dotted lines are optional extras):

```mermaid
flowchart BT
    core["core"]
    contracts["contracts"]
    ingestion["ingestion"]
    providers["providers"]
    checkpoints["checkpoints"]
    assets["assets"]
    versioning["versioning"]
    geometry["geometry"]
    intelligence["intelligence"]
    compiler["compiler"]
    verification["verification"]
    exporters["exporters"]
    workflows["workflows"]
    meshlib(["mesh extra<br/>optional"])
    cadlib(["CAD extra<br/>optional"])
    pillow(["images extra<br/>optional"])

    contracts --> core
    ingestion --> contracts
    providers --> contracts
    checkpoints --> contracts
    assets --> contracts
    versioning --> contracts
    geometry --> contracts
    intelligence --> providers
    compiler --> geometry
    verification --> geometry
    exporters --> geometry
    workflows --> intelligence
    workflows --> checkpoints
    workflows --> compiler
    workflows --> verification
    workflows --> exporters
    workflows --> assets
    workflows --> versioning
    intelligence -.-> pillow
    geometry -.-> meshlib
    geometry -.-> cadlib
```

Every package also imports `core` and `contracts` where the matrix in section 7.1 allows it. Those edges are omitted for readability, apart from `contracts → core`. **`contracts` and `core` do not import any other SDK package.**

---

## 12. Common engineering standards

Every future implementation task must complete all of the following. These standards come from the process used for Task 005A.

1. **Implementation** that follows the existing conventions.
2. **Focused tests** for the new behaviour.
3. **Regression tests** over the areas the change could affect.
4. **Integration tests** where components meet.
5. **Edge-case tests**: empty, maximum, malformed and hostile input.
6. **Error-handling tests**: stable codes, fixed-text messages, no leaked values.
7. **Practical verification**: run the real path, not only unit tests (for example the README example).
8. **Build or compile verification**: `compileall` with warnings as errors, the wheel build, and fresh-install checks with and without any new extra.
9. **Security and architecture checks**: import boundaries, sync-only, untrusted-input limits, no code execution.
10. **Documentation updates**, including the SDK README and, for a changed decision, this roadmap.
11. **Git diff review** before staging.
12. **Pre-commit verification**: the full suite with `-W error::DeprecationWarning` and `git diff --check`.

**Mandatory rule: no commit or push before all required implementation and verification checks pass.**

If a test fails: investigate the root cause, fix the genuine defect, rerun the affected tests, then rerun the relevant regression tests. Never weaken or delete a test to make it pass. If a verification cannot run, report the limitation honestly instead of claiming success.

**Git workflow.**

- Work directly on `main`. No feature branches or pull requests for ordinary tasks.
- Before work: confirm the branch is `main`, the working tree is clean and local is synchronized with `origin`.
- Stage only the intended files by name. Never use `git add .` or `-A`.
- Fetch `origin` again before pushing and confirm `main` has not advanced unexpectedly.
- Push normally. Never force-push or rewrite history.
- After pushing, verify local and remote `main` point to the same commit and the working tree is clean.
- A task never reports a step as done unless it was actually run.

**Definition of done for a task:** all twelve items above, plus the task's own acceptance criteria, committed and pushed under the rules above.

**Task prompt template** (to keep Kiro prompts short and complete):

1. Context and constraints (cite this roadmap's task ID).
2. Pre-flight Git checks.
3. Scope and explicit non-goals.
4. Contract and API specification.
5. Required tests.
6. Verification commands.
7. Commit message and push rules.
8. Final report contents.

**Current verification limits.** There is no CI, no type checker and no linter. Until M017-T01 delivers CI, "verified" means verified locally, and reports must say so.

---

## 13. Major technical risks

| ID | Risk | Impact | Mitigation |
|---|---|---|---|
| R-01 | A single image rarely carries enough information for accurate 3D reconstruction or true dimensions | Wrong geometry presented as exact | Treat measurements as uncertain, carry provenance and `MeasurementStatus` into the specification, require human review gates, never claim exactness (M012B) |
| R-02 | Native geometry wheels may be missing for a target platform or Python version | Unusable install | Spike measures wheel availability (M007-T00). Keep kernels optional. |
| R-03 | LGPL terms for Open CASCADE and the undecided project licence | Distribution constraints | D-01 before adopting a CAD kernel; legal review |
| R-04 | Mesh boolean robustness on real-world meshes | Failed or invalid output | Spike on real models; verification (M010) checks every result; explicit repair reports |
| R-05 | Heavy hard dependencies (CadQuery pulls numba, casadi, scipy and a web-viewer stack) | Large installs, supply-chain exposure | Optional extras; evaluate direct OCP bindings; keep base install light |
| R-06 | Contract churn breaks stored documents | Data loss or migration cost | Follow the schema policy: additive changes stay in v1; golden fixtures; migration plan before any v2 |
| R-07 | No CI | Regressions go unnoticed; "passed" claims are unverifiable | M017-T01 |
| R-08 | `py.typed` is shipped with no type checker | Advertised types may be wrong | D-09 decision |
| R-09 | Boundary-test table is provisional for six packages | Unreviewed coupling | Change `ALLOWED_IMPORTS` deliberately at the start of each milestone |
| R-10 | Memory and time on large models | Unbounded work | Limits before parsing and allocating; benchmark in the spike; performance tests directory exists but is empty |
| R-11 | Untrusted STEP, GLB or OBJ files are a parser attack surface | Memory exhaustion or native-parser vulnerabilities | Limits before parsing; isolation guidance; sandbox recommendation (as for Pillow) |
| R-12 | AI-generated design interpretation could smuggle executable content | Remote code execution | Closed operation vocabulary; no `eval` or `exec`; contract tests for rejection |
| R-13 | Application scope creep pulls application logic into the SDK | Loss of SDK independence | The boundary test; requirements documents per application before work |
| R-14 | Single maintainer and limited implementation budget | Delivery risk | Keep tasks meaningful rather than tiny; parallelize only when dependencies allow |
| R-15 | Provider variability (vendor changes, rate limits, outages) | Unreliable results | Provider-neutral boundary, strict validation, no SDK retries (applications decide) |
| R-16 | The `LICENSE` file is empty | Cannot release | D-01 |

---

## 14. Open architectural decisions

All of these need the owner. The "Needed by" column shows the first task that cannot proceed without the decision.

| ID | Decision | Options | Needed by |
|---|---|---|---|
| D-01 | Project licence, and the stance on LGPL components (OCCT) | Permissive, copyleft, proprietary | M007-T00; M017-T01 |
| D-02 | Where pure 3D value types live | In `contracts` (no-import base, usable by every package) **[PROP, preferred]**, or in `geometry` (then `compiler`, `verification` and `exporters` all import `geometry`) | M007-T01 |
| D-03 | Provenance for generated artifacts | Add `OperationKind` values and rules to `AnalysisResult` (additive within schema v1), or a separate generation-record contract | M006-T03 |
| D-04 | Geometry stack | Mesh stack only, or mesh plus solid CAD; which CAD binding (CadQuery, `build123d`, direct OCP, `pythonocc-core`) | M007-T02 onward |
| D-05 | Coordinate system, handedness, up axis and default unit | To be decided and documented | M007-T01 |
| D-06 | Export format set. `ExportFormat` is STL, OBJ, GLB, STEP; PLY and glTF are not in it | Extend the enum (public contract change) or keep four | M011A-T01 |
| D-07 | numpy policy: hard dependency of `geometry`, or optional | Affects every mesh type | M007-T02 |
| D-08 | Asynchronous job model for the backend | Background workers, queue, thread pool around synchronous SDK calls | M013-T03 |
| D-09 | Type checking and CI platform | Adopt a checker (which, which strictness) or record "compile checks only"; CI provider | M017-T01 |
| D-10 | Repository layout for frontend and shared code; whether provider adapters live in the SDK or in separate distributions; whether `shapein3d-cli` is in scope | | M012A, M014 |
| D-11 | Authentication and authorization model | | M013-T03 |
| D-12 | Boundaries of AI design interpretation (what the specification may express) | | M009-T01 |
| D-13 | Semantics of `ShapeIn3DConfig.storage_dir` given application-owned storage | Keep and document as a hint, deprecate, or remove | M006-T01 |
| D-14 | Supported operating systems, architectures and Python versions for native extras | | M007-T00 |

---

## 15. Immediate next milestone recommendation

**Recommendation: begin Milestone 006 (Assets and Versioning Foundation), with M007-T00 (the geometry technology spike) and M017-T01 (the engineering baseline) running alongside it.** All three need owner approval.

### Should assets and versioning precede geometry?

**Partly.** Their *contracts* must precede the compiler (009) and exporters (011) because those produce artifacts with nowhere to record provenance today. The *geometry value types* do not depend on assets and can start earlier.

Evidence:

- **[REPO]** `OperationKind` has only `detection` and `review`, and A10 maps each kind to fixed collections. A compiler or exporter result has no provenance home yet. D-03 therefore gates M009-T03 and M011A-T01.
- **[REPO]** The needed building blocks already exist and are tested: SHA-256 and canonical JSON digests (`compute_task_sha256`, media `sha256`), append-only atomic batches with idempotent replay (`apply_reviews`), `sequence` compare-and-swap, and application-implemented ports (`MediaReader`). Milestone 006 mostly recombines them, so risk is low.
- **[REPO]** `LengthUnit` and `ExportFormat` already exist in `contracts`, so geometry and export contracts have a small seed.
- **[REPO]** Neither `assets` nor `versioning` needs geometry, and geometry's value types need neither of them.

### Can some geometry design proceed independently?

Yes. M007-T01 (value contracts and coordinate conventions) and M007-T00 (the spike) need nothing from M006, apart from decisions D-02 and D-05, and the spike needs D-01 for its licence analysis. The spike is also the highest-uncertainty, longest-lead item: native wheels, licensing and performance are unknown **[REPO][RES]**. Starting it early reduces schedule risk. M007-T02 and later should wait for the spike's ADR.

### Why not geometry first, or the compiler first?

- Geometry first would put the technology decision ahead of the data design it must later plug into, and would postpone the cheap, low-risk 006 work that unblocks the compiler's provenance.
- The compiler cannot start: it needs the geometry vocabulary (007), the operations (008) and the provenance design (006-T03).

### Suggested first Kiro prompts (each needs owner approval)

| Order | Task | Why now |
|---|---|---|
| 1 | M017-T01 engineering baseline (needs D-01, D-09) | CI and a licence make every later "verified" claim real |
| 2 | M006-T01 and M006-T02 (assets and versioning contracts; needs D-13) | Low-risk, reuses existing patterns |
| 3 | M007-T00 geometry spike and ADR (needs D-01) | Resolves the largest uncertainty |
| 4 | M006-T03 provenance link (needs D-03) | Unblocks compiler and exporters |
| 5 | M007-T01 geometry value contracts (needs D-02, D-05) | Can run beside 3 and 4 |

---

## 16. Roadmap change-control process

This is Roadmap **v1.0**. It is a proposal until the owner approves each milestone.

1. **Owner approval.** The owner marks a milestone or task *approved* in the changelog below before any implementation prompt is written. Nothing here authorizes work by itself.
2. **What counts as a roadmap change.** Adding, removing, splitting, merging or reordering milestones or tasks; changing a dependency; resolving or reopening a decision in section 14; changing a status.
3. **How to propose a change.** Edit this document in a documentation-only commit directly on `main`, update the affected sections, add a changelog row with the reason and evidence, and run the checks in section 12 that apply to documentation (diff review, path and link verification, `git diff --check`).
4. **Decisions are recorded.** Each resolved decision in section 14 gets an architecture decision record in `docs/architecture/` (a numbered Markdown file that states context, decision and consequences), and its row here is updated to point to it.
5. **Re-baselining.** After each milestone closes, update section 3 (baseline) and section 5 (maturity) from the repository, not from memory, and record the commit hash.
6. **Evidence tags.** A change that depends on external information carries a **[RES]** tag with the source and date. A statement that was not verified stays **[GEN]**.
7. **Public contract changes** (for example D-03, D-06) need an explicit changelog entry, a backward-compatibility fixture plan and owner approval before implementation.
8. **Closed milestones stay closed.** Defects found later are fixed as separate, named fix tasks and do not reopen the milestone.

**Changelog**

| Version | Date | Change | Approved by |
|---|---|---|---|
| v1.0 | 2026-11 | Initial proposed roadmap created from the repository baseline `4974fca` | Pending |

---

## Appendix A: Sources

Repository facts come from the local repository at the baseline commit: `packages/shapein3d-sdk/src/shapein3d/*`, `packages/shapein3d-sdk/tests/*` (notably `test_import_boundaries.py`), `packages/shapein3d-sdk/pyproject.toml`, `packages/shapein3d-sdk/README.md`, the placeholder directories listed in section 5, and `git log`.

External facts **[RES]**, fetched during preparation:

- PyPI JSON metadata: <https://pypi.org/pypi/cadquery/json> (2.8.0: Python `>=3.11`, Apache 2.0, requirements listed in section 8.2).
- PyPI JSON metadata: <https://pypi.org/pypi/cadquery-ocp/json> (8.0.1.1.0: Python `>=3.11,<3.15`, Apache-2.0, requires `vtk==9.6.2`).
- PyPI JSON metadata: <https://pypi.org/pypi/trimesh/json> (5.2.1: Python `>=3.10`, MIT, hard dependency `numpy>=1.21`, extras `easy` and `recommend`).
- PyPI JSON metadata: <https://pypi.org/pypi/manifold3d/json> (3.5.5: Python `>=3.9`, Apache License classifier, dependency `numpy`).
- Open CASCADE licence: <https://github.com/Open-Cascade-SAS/OCCT/wiki/license> (LGPL 2.1 with an additional exception) and the OCCT 7.9.0 release announcement <https://github.com/Open-Cascade-SAS/OCCT/discussions/381> (notes a warning about LGPL 2.1 limits for static linking).

Content from these sources was summarized in the author's own words. Statements about library capabilities that are tagged **[GEN]** were not taken from these sources and were not verified.
