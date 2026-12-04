# ShapeIn3D

**AI can draw a 3D model; ShapeIn3D makes parts that fit real things and print first time, and proves it with 9 geometry checks before you print.**

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/rajeevkumar-05/ShapeIn3D)

The 9 checks are `sound_mesh`, `fits_bed`, `flat_base`, `overhang`, `min_wall`, `hole_edge`, `no_collision`, `joins` and `strength` (`python -m shapein3d.parts blocks` lists them). A part is done only when it passes all of them and you approve its preview.

ShapeIn3D is an architecture-first, modular and reusable 3D intelligence platform designed to simplify how applications understand, process, analyze, validate, manipulate and work with 3D data.

Rather than building isolated 3D functionality into individual applications, ShapeIn3D provides a reusable Software Development Kit (SDK) with clearly defined interfaces, modular components and provider-independent architecture. This allows developers to build different 3D-powered applications using a common engineering foundation.

The platform aims to bring together 3D geometry processing, intelligent object detection, image and asset ingestion, provenance tracking, workflow management, validation, verification and export capabilities.

**Local-first: free to create, free to process, free to validate, free to export.** ShapeIn3D's essential functionality needs no paid AI API, API key, cloud account or internet connection. Installing the SDK, creating and transforming geometry, generating it from parameters or from rule-based text instructions, validating, repairing, simplifying and verifying meshes, and reading and writing STL, OBJ, PLY and GLB all run on your machine. AI services are optional integrations that your code chooses explicitly; nothing calls one by default. See [ADR-003](docs/architecture/ADR-003-local-first-zero-paid-api.md).

> **Project status: early development (SDK version 0.1.0).** The SDK is implemented and tested for three workflows: image-based object detection with human review, provenance and resumable checkpoints; parametric geometry generation (geometry document, compiler, plan executor, mesh verification and STL, OBJ, PLY and GLB export); and local generation from plain-text instructions in a fixed, documented vocabulary. Asset and versioning contracts exist as data and pure functions, with no storage. Two working apps are built on it, Mold & Magic and BenchKeeper (see [The two apps](#the-two-apps)). The PartScout and SpaceFit applications, the API and the command-line packages are **planned and not yet implemented**. See [Current implementation status](#current-implementation-status).

## Contents

- [Quick start](#quick-start)
- [Chat with Kiro](#chat-with-kiro)
- [Try it in your browser](#try-it-in-your-browser)
- [First run without Kiro](#first-run-without-kiro)
- [The two apps](#the-two-apps)
- [BenchKeeper (App 2)](#benchkeeper-app-2)
- [How we used Kiro](#how-we-used-kiro)
- [Vision](#vision)
- [Current implementation status](#current-implementation-status)
- [Core architecture](#core-architecture)
- [Planned applications](#planned-applications)
- [Key design principles](#key-design-principles)
- [Repository structure](#repository-structure)
- [Getting started](#getting-started)
- [Objects](#objects)
- [Documentation](#documentation)
- [Development and contributing](#development-and-contributing)
- [License](#license)
- [What's next](#whats-next)

## Quick start

You need Python 3.12 or later and Git. Run every command from the repository folder.

1. Clone the repository: `git clone https://github.com/rajeevkumar-05/ShapeIn3D.git`, then `cd ShapeIn3D`.
2. Run setup: on Windows, `.\setup.bat` (or double-click [setup.bat](setup.bat)); on macOS and Linux, `./setup.sh` (or `sh setup.sh`). It creates `.venv`, installs the SDK and checks that the design engine works.
3. Start Mold & Magic: on Windows, `.venv\Scripts\python.exe my_apps\MoldAndMagic\main.py`; on macOS and Linux, `.venv/bin/python my_apps/MoldAndMagic/main.py`. It opens `http://127.0.0.1:8731/` in your browser. Opened in Kiro, this folder starts Mold & Magic by itself.
4. Start BenchKeeper in a second terminal: on Windows, `.venv\Scripts\python.exe my_apps\BenchKeeper\main.py`; on macOS and Linux, `.venv/bin/python my_apps/BenchKeeper/main.py`. It opens `http://127.0.0.1:8750/`.
5. In Mold & Magic, open an example, or click **Make something new** and answer Kiro's questions (this needs Kiro, see [Chat with Kiro](#chat-with-kiro)). Approve the part and open it in your slicer.

Add `--no-browser` to either start command to skip opening the browser, and run the same command with `--stop` to stop the app. Tested on Windows 10, Windows 11 and macOS. The code is in [my_apps/MoldAndMagic/](my_apps/MoldAndMagic/) and [my_apps/BenchKeeper/](my_apps/BenchKeeper/).

Both apps run in any editor or terminal; only the chat and the design interview need Kiro.

## Chat with Kiro

- Mold & Magic's chat panel talks to Kiro through the Kiro CLI. Sign in once with `kiro-cli login` in a terminal. If the Kiro CLI is missing, install it with `irm 'https://cli.kiro.dev/install.ps1' | iex` in Windows PowerShell or `curl -fsSL https://cli.kiro.dev/install | bash` on macOS and Linux, then restart Mold & Magic.
- Every message spends Kiro credits. The small text under each reply shows how many.
- From the chat panel, Mold & Magic lets Kiro save files in `packs/` and `catalogue/` (never the check's own files or the history), run `python -m shapein3d.parts check` on one object and `python -m shapein3d.parts blocks`, use the fetch and Context7 MCP servers, and read the web with Kiro's own web fetch and web search. Anything else is refused and shown, and can be done in Kiro's own window.
- Rules saved in Kiro's own settings (for example the `autoApprove` list in `.kiro/settings/mcp.json`, or allow rules made with "Always allow") let Kiro act without asking Mold & Magic. The chat panel says so in one line when it finds any. The rules stay yours to change in Kiro.
- Without chat (no Kiro CLI, not signed in, or chat not started yet) the three buttons copy their message, and you paste it into Kiro's own chat.

## Try it in your browser

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/rajeevkumar-05/ShapeIn3D)

The badge opens the repository in GitHub Codespaces, a Linux machine in your browser. Its setup is in [.devcontainer/devcontainer.json](.devcontainer/devcontainer.json): Python 3.12 with Node.js 22; `./setup.sh` runs once when the codespace is created, and both apps start with `--no-browser` every time it starts (Mold & Magic on port 8731, BenchKeeper on port 8750, whose console output goes to `.venv/_logs/benchkeeper_console.log`).

The two ports stay private, so only you, signed in to GitHub, can open them. Inside a codespace each app also accepts its own forwarded address, `https://<codespace name>-<port>.<forwarding domain>`, and nothing else new: it still listens only on 127.0.0.1, still checks its token on every change, and outside a codespace it accepts exactly the local addresses it always did.

### Test it in Codespaces

1. Click the badge above, then **Create codespace**.
2. Wait for setup to finish. It took about **[fill in] minutes** on our test run; the terminal shows `Setup is done.` when it is ready.
3. The **Mold & Magic** tab opens by itself. If your browser blocked it, open the **Ports** tab and click the globe icon on port 8731.
4. For BenchKeeper, open the **Ports** tab and click the globe icon on port 8750 (labelled BenchKeeper).
5. Everything works there except Kiro chat: the examples, the 3D view, the 9 checks, Download STL, BenchKeeper's shelf, reprints and Make a tool. Without Kiro, the chat panel says the Kiro CLI is missing or not signed in, and its buttons copy their message instead. To use chat, install the Kiro CLI in the codespace terminal with `curl -fsSL https://cli.kiro.dev/install | bash`, sign in with `kiro-cli login`, then restart the apps (stop the codespace and start it again).
6. When you are done, delete the codespace (on https://github.com/codespaces, **...** then **Delete**) so it stops using your Codespaces hours.

## First run without Kiro

These work with no Kiro at all, right after setup:

- Mold & Magic: the examples, the 3D view, the 9 checks with their report, and Download STL.
- BenchKeeper: the examples, the parts shelf with its stock, reprints with the print log, and Make a tool.

These need Kiro: designing a new object (**Make something new**) and **Ask for a change** on an existing one. Without Kiro, their buttons copy the message so you can paste it into Kiro's own chat.

To add Kiro, install the Kiro CLI once (`irm 'https://cli.kiro.dev/install.ps1' | iex` in Windows PowerShell, `curl -fsSL https://cli.kiro.dev/install | bash` on macOS and Linux), sign in once with `kiro-cli login`, then restart the app. Both apps find the Kiro CLI by themselves.

## The two apps

### Mold & Magic

Mold & Magic turns what you want (words, sizes, photos) into a checked, printable part. Kiro interviews you, proposes the pieces for you to agree, and writes the design; the SDK builds it, runs the 9 checks and shows the part in 3D. You approve the preview and download the STL. It listens on `http://127.0.0.1:8731/` and the code is in [my_apps/MoldAndMagic/](my_apps/MoldAndMagic/).

_Screenshot: Mold & Magic (to be added)._

## BenchKeeper (App 2)

BenchKeeper is for a small workshop that 3D prints its own tools and spare parts. It keeps the tools you made, a parts shelf with stock, a print log and the cost of each print, and it blocks printing of any part that fails its check or is safety-critical. It listens on `http://127.0.0.1:8750/` and sends nothing off your computer. The steps and the privacy statement are in [my_apps/BenchKeeper/README.md](my_apps/BenchKeeper/README.md).

_Screenshot: BenchKeeper (to be added)._

The two apps share no code: each has its own server, gate and Kiro CLI bridge, and neither imports the other.

## How we used Kiro

| Kiro feature | How we used it | Why it mattered |
|---|---|---|
| Specs (`.kiro/specs/`) | One spec per piece of work, each with requirements, design and tasks: `app-01-studio`, `app-02-workshop`, `m012b-t01-spatial-composition`, `m014-t01-assembly-interference`, `m014-t02-assembly-clearance`, `m015-deterministic-curved-geometry`, `m016-macos-platform-verification`, `m017-sdk-release-readiness`, `m018-api-docs-onboarding`, `m019-real-world-workflows`, `parts-01-build-design`, `parts-02-check-design`, `parts-03-command-line`, and the bugfix spec `task9-image-preparation-security-fixes`. | Each change was agreed as numbered requirements first, and the tests name the requirements they cover. |
| Steering (`.kiro/steering/`) | `product.md`, `structure.md`, `tech.md`, `testing.md`, `geometry-rules.md`, `sdk-building-blocks.md`, `sdk-conventions.md`, `design-interview.md`, `app-builder-interview.md`, `judge-check.md`. | Kiro follows the same rules in every session: never invent a size, use only the SDK's building blocks, a part is done only when the check passes and the person approves it. |
| Agent hooks (`.kiro/hooks/`) | `start-studio.json` starts Mold & Magic when a session starts. `auto-check-design.json` checks a pack when its `design.json` is saved, fixes the findings and asks for approval. `auto-integrate-object-pack.json` checks a new pack's folder name, lists it in this README and keeps `tests/test_packs.py` re-checking every pack. `catalogue-entry-guard.json` and `catalogue-entry-guard-created.json` run `tests/test_catalogue.py` when a catalogue entry is edited or created. `geometry-grammar-guard.json` and `interference-guard.json` run the protecting tests when the instruction parser, the compiler IR or the exact-geometry code is saved. `lint-on-save.json` runs ruff on saved `shapein3d.parts` files. `tests-after-task.json` runs the parts and catalogue tests after each spec task. | Checks run at the moment a file changes, so a failing design or catalogue entry is caught before anyone builds on it. |
| MCP (`.kiro/settings/mcp.json`) | Context7 for library documentation (`query-docs` auto-approved), Fetch (`mcp-server-fetch`) for official spec pages with real sizes, and thingfinder for existing printable designs (configured, disabled by default). | Sizes come from a source, and library code follows current documentation. |
| Property-based tests (Hypothesis) | Mold & Magic: `test_studio_approve_properties.py` checks what Approve inserts, that it writes both files or neither, and that approving twice changes nothing. BenchKeeper: one `test_workshop_prop<n>_*.py` file per numbered property of the `app-02-workshop` spec, for example `prop02_cost_formulas` (every cost step follows its formula or says what is missing), `prop11_gate` (a change needs POST, the app's Host and Origin and the token) and `prop19_safety` (the safety flag is cleared only with the typed name, in both files). | Each property is checked over many generated inputs, not a few hand-picked ones. |
| Kiro CLI through ACP | Both apps start the Kiro CLI and talk to it over the Agent Client Protocol: it is the design engine behind Mold & Magic's chat panel and BenchKeeper's chat. Each app decides which files and tools Kiro may use, and shows anything it refuses. | The person designs in the app's own page, with Kiro doing the interview and the design and the SDK doing the checks. |

## Vision

ShapeIn3D aims to establish a reusable intelligence and geometry-processing foundation that developers can integrate into different applications instead of repeatedly developing complex 3D processing systems from scratch.

In simple terms, ShapeIn3D aims to become a reusable foundation for building intelligent applications that can understand, analyze, process and work with the three-dimensional world.

## Current implementation status

This section describes what exists in the repository today. Planned architecture is not presented as finished functionality.

| Status | Meaning |
|---|---|
| **Implemented** | Working code with automated tests exists for the scope described. |
| **Partially implemented** | Some of the intended capability exists. The gaps are listed. |
| **Planned (scaffolded)** | The directory or package exists, but it contains no implementation. |

### Implemented

- **Core and contracts.** Validated, immutable data contracts for media inputs, targets, detections, reference-based measurements, analysis tasks and confidence policies, plus shared exceptions, configuration and logging.
- **Provenance tracking.** Operations, candidates, review requests and reviews are linked in an `AnalysisResult` that validates its own provenance (no cycles, one producer per record). The current identity of a target can be queried from its candidates and reviews.
- **Provider-neutral interfaces and provider boundary.** An `ObjectDetector` protocol, strictly validated request and response types, and safe provider errors. **No real provider adapter exists yet**; the tests use a scripted fake.
- **Single-image detection pipeline.** `detect_image()` verifies stored media, prepares the image (with the optional Pillow dependency), calls a detector once, normalizes and validates its response, applies a confidence policy and returns a validated `AnalysisResult`. The image preparation and media-verification code live in the `intelligence` package.
- **Checkpoint and review functionality.** `apply_reviews()` applies batches of human reviews, with replacement records, atomically and idempotently, and keeps the history append-only.
- **Geometry.** An SDK-owned triangle mesh (`Mesh3D`), tessellation of boxes, spheres, cylinders, cones and tubes, a pure-Python transform kernel, mesh digests and measurements, STL, OBJ and PLY readers, integrity and self-intersection analysis, quadric simplification and deterministic repair. Mesh Booleans use the optional `geometry-mesh` extra (Trimesh and Manifold3D) and fail with a structured error without it.
- **Compiler.** `compile_geometry()` validates a `GeometryDocument` (primitives, transforms, Booleans, geometry references) and returns a deterministic `ExecutionPlan` with a SHA-256 digest. It never executes anything and never runs generated code.
- **Executor.** `execute_plan()` runs a plan with a closed operation table, limits, provenance and structured diagnostics, and returns no partial result on failure.
- **Verification.** `verify_mesh()` checks integrity and dimensions against a `VerificationSpec` with explicit tolerances and units. A check that cannot be decided is reported as `not_run`, never as passed.
- **Exporters.** `export_mesh()` and `export_mesh_to_sink()` write STL, OBJ, PLY and GLB bytes with limits, explicit units, deterministic output and read-back verification.
- **Generation workflow.** `GeometryGenerationWorkflow` joins compile, execute, verify and export and returns one structured `GenerationResult`.
- **Local text-to-geometry.** `parse_instructions()` turns plain-text instructions such as "Create a box with length 100 mm, width 50 mm and height 30 mm. Add a cylinder of diameter 10 mm and height 40 mm called pin. Subtract the pin from the box." into a validated geometry document, and `generate_from_instructions()` generates, verifies and exports it. The parser is rule-based and deterministic: it supports boxes, cubes, cylinders, spheres, cones, tubes and plates, moves, rotations, scaling, Booleans and units, and reports anything else as unsupported. It is not natural-language understanding and uses no AI model or service.
- **Spatial composition (M012B-T01).** Named parts can be positioned relative to one another by the bounds of their actual, executed geometry: "Place post on top of base centered", "Place right_part 5 mm to the right of left_part", "Center component on base", "Align lid with the top of box". Each placement is a `PlaceNode` in the geometry IR, so assemblies are compiled, executed, verified and exported like everything else, locally and deterministically. Placement is a bounding-box relation: it does not detect collisions, find surface contact or judge physical feasibility.
- **Assembly interference (M014-T01).** `verify_assembly()` checks every pair of named components and says, exactly from the stored coordinates and with no tolerance, whether they are separate, touching, intersecting, or one inside the other; a pair it cannot decide is reported as indeterminate, never as clear. The generation workflow can run it before export (`assembly=AssemblySpec()`) and then exports nothing on interference. It does not avoid collisions or simulate physics.
- **Assembly clearance (M014-T02, awaiting review).** With `AssemblySpec(clearance=ClearanceRequirement(minimum="0.5", unit="mm"))` every pair also gets the exact minimum distance between its surfaces (`minimum_distance()`, a deterministic exact search) and a separate clearance check: satisfied, violated, or undetermined when a limit stops the search (never a pass). Required values are exact decimals in an explicit unit, with per-pair overrides. The workflow blocks export on a violation with `assembly_clearance_failed`. It measures the stored, tessellated surfaces; it is not swept or motion clearance.
- **Offline verification.** The test suite proves the core workloads run with no credentials and with every network and subprocess call blocked.

### Two ways to work

1. **Deterministic local generation (the default).** Parameter-driven geometry documents, rule-based text instructions and procedural primitives, processed entirely by the SDK's local code. No account, key or connection.
2. **Optional AI assistance.** The provider interface lets an application plug in an object-detection service it chooses, explicitly. No provider is bundled, selected or called automatically, and no local AI model is bundled or downloaded.

### Partially implemented

- **Ingestion.** Upload ingestion is implemented: images, videos and documents are accepted, their type is detected from the bytes, size limits are enforced and a SHA-256 digest is recorded. It does **not** yet fetch media from URLs, decode video or scan for malware. Image preparation is implemented separately, in `intelligence`.
- **Workflows.** `DetectionWorkflow` (one image per run, `start()` and `resume()`) and `GeometryGenerationWorkflow` are implemented. They are independent; the application combines them. `generate_from_instructions()` covers text in its fixed vocabulary, including spatial composition; there is no workflow that interprets a design from an image or from free-form text (M012B, planned, needs an owner decision).
- **Assets and versioning.** Contracts for asset, revision and content identity, an append-only revision history and verified reads are implemented. Nothing stores assets or histories yet.
- **Geometry limits.** Geometry is triangle meshes only. There are no solids or STEP files (planned, needs an owner decision). Mesh Booleans need the optional `geometry-mesh` extra. Curved primitives are tessellated; their coordinates, and rotations, are bit-identical on every platform because the SDK rounds sine and cosine correctly itself (M015, ADR-007, awaiting review). GLB exports keep the SDK's +Z-up frame and are not converted to the glTF Y-up convention.
- **Providers.** The provider interface and its validation exist. No real vendor adapter is shipped.

### Planned (scaffolded)

- **PartScout application.**
- **SpaceFit application.**
- **API and command-line packages.**

The two applications, the API package and the command-line package are placeholders, not products. They are outside the scope of the SDK.

## Core architecture

The SDK is organized into independent, reusable modules. The import rules between them are enforced by an automated test, so the layers cannot drift into each other.

| Module | Intended responsibility | Status |
|---|---|---|
| **Core and Contracts** (`core`, `contracts`) | Common data structures, interfaces and validation rules | Implemented |
| **Ingestion** (`ingestion`) | Input media and asset preparation | Partially implemented |
| **Intelligence** (`intelligence`) | AI-powered detection and analysis | Implemented for single-image detection |
| **Providers** (`providers`) | Interchangeable AI and processing providers | Boundary implemented; no real adapters |
| **Geometry** (`geometry`) | 3D mesh representation and processing | Implemented (Booleans need the optional extra) |
| **Workflows and Checkpoints** (`workflows`, `checkpoints`) | Structured, resumable processing workflows | Implemented (detection and geometry generation) |
| **Assets and Versioning** (`assets`, `versioning`) | Asset management and version tracking | Contracts implemented; no storage |
| **Compiler, Executor and Verification** (`compiler`, `executor`, `verification`) | Planning, running and checking 3D designs | Implemented |
| **Exporters** (`exporters`) | Exporting processed results into supported formats | Implemented (STL, OBJ, PLY, GLB) |

Dependencies point in one direction. `core` and `contracts` import no other SDK module. `ingestion`, `providers`, `checkpoints`, `assets`, `versioning`, `compiler` and `geometry` use only those two. `intelligence` also uses `providers`. `verification` and `exporters` also use `geometry`. `executor` uses `compiler`, `geometry` and `assets`. `workflows` composes all of the above. No SDK module imports an application. The full table is in [docs/architecture/SDK-ARCHITECTURE.md](docs/architecture/SDK-ARCHITECTURE.md).

## Planned applications

ShapeIn3D is designed to power multiple applications through its shared SDK. Neither application has been started: their directories hold placeholder files only.

### PartScout – Engineering Parts Intelligence

An application focused on engineering-part discovery, identification, comparison and 3D/CAD integration. It aims to help users identify components, review detection results and work with engineering models.

**Status: Planned.**

### SpaceFit – Intelligent Space Planning

An application focused on room modelling, furniture placement, spatial constraints and interior-space utilization, with support for 3D visualization and model export.

**Status: Planned.**

## Key design principles

- Modular and reusable SDK architecture.
- Separation between SDK functionality and application-specific logic.
- Provider-independent interfaces.
- Structured validation and error handling.
- Traceable analysis results and provenance.
- Resumable workflows and checkpoint-based processing.
- Extensible architecture for future AI and 3D technologies.

These principles are already visible in the implemented SDK: applications own storage and provide it through small interfaces, heavy dependencies such as Pillow are optional, the SDK interfaces are synchronous, and the SDK never executes AI-generated code.

## Repository structure

```text
ShapeIn3D/
├── packages/
│   ├── shapein3d-sdk/        The SDK (implemented as described above)
│   │   ├── src/shapein3d/    core, contracts, ingestion, providers, intelligence,
│   │   │                     checkpoints, workflows, assets, versioning, geometry,
│   │   │                     compiler, executor, verification, exporters
│   │   ├── tests/            Automated tests for the SDK
│   │   ├── scripts/          Distribution checks (verify_distribution.py, distribution_smoke.py)
│   │   ├── benchmarks/       Geometry benchmarks
│   │   ├── pyproject.toml
│   │   └── README.md         SDK documentation
│   ├── shapein3d-api/        Placeholder (empty files)
│   └── shapein3d-cli/        Placeholder (empty files)
├── apps/
│   ├── partscout/            Placeholder
│   └── spacefit/             Placeholder
├── docs/                     architecture/ (ADR-001, ADR-003 to ADR-007, SDK-ARCHITECTURE), development/ (SDK_ROADMAP, CI,
│                             RELEASING), sdk/ (documentation index, task guides, examples index and the generated API
│                             reference), licence provenance audit; api and user-guides are placeholders
├── examples/                 Runnable scripts, listed in docs/sdk/examples.md (quickstart, geometry-basics,
│                             transformations, spatial-composition, assembly-verification, assembly-clearance,
│                             exporting, real-world-workflows, text-to-geometry, parametric-model-generation); basic-reference-analysis and
│                             component-discovery are placeholders
├── infrastructure/           Placeholders
├── scripts/                  Placeholder
├── shared/                   Placeholders
├── my_apps/                  The two apps: MoldAndMagic/ and BenchKeeper/
├── packs/                    One checked object per folder (see Objects)
├── catalogue/                Checked component sizes, each with its source
├── tests/                    Offline checks of the packs and the catalogue
├── .devcontainer/            The GitHub Codespaces setup
└── .kiro/                    Kiro workspace configuration: specs, steering, hooks and MCP (see How we used Kiro)
```

The folders `docs/api` and `docs/user-guides` are placeholders; the SDK documentation is in `docs/sdk`. The root `pyproject.toml` and `docker-compose.yml` are currently empty.

## Getting started

Only the SDK can be installed and used today. It requires **Python 3.12 or later** and is not published on PyPI yet. **New to the SDK? Start with the [Quickstart](packages/shapein3d-sdk/README.md#quickstart)**: install, create and transform primitives, check an assembly, and export STL, in one runnable script ([examples/quickstart](examples/quickstart/quickstart.py)). Run the commands below from the repository root. Create a virtual environment named `.venv` with Python 3.12 or later (for example with `python -m venv .venv`), then install the SDK (editable mode, for development, is shown; `pip install packages/shapein3d-sdk` installs it as a regular package).

Linux and macOS:

```bash
.venv/bin/python -m pip install -e packages/shapein3d-sdk
```

Windows (PowerShell):

```powershell
.\.venv\Scripts\python.exe -m pip install -e .\packages\shapein3d-sdk
```

Optional extras (Linux and macOS shown; on Windows use the interpreter path above and quote the same extra names):

```bash
.venv/bin/python -m pip install -e "packages/shapein3d-sdk[images]"         # image preparation (Pillow)
.venv/bin/python -m pip install -e "packages/shapein3d-sdk[geometry-mesh]"  # mesh Booleans (Trimesh, Manifold3D)
```

Without the extras the SDK installs and imports normally. Image preparation needs `images`, and mesh Booleans need `geometry-mesh`. Everything else, including primitives, transforms, compilation, execution without Booleans, verification and export, works without them. An application can supply its own image preparer or Boolean kernel instead.

To run the SDK tests (they need `pytest`, which is not an SDK dependency: `pip install pytest`). Tests that need an extra skip when it is missing.

```bash
cd packages/shapein3d-sdk
../../.venv/bin/python -W error::DeprecationWarning -m pytest -q
```

The tests are written with `unittest`, so the standard runner also works: `python -B -W error::DeprecationWarning -m unittest discover -s tests` (on Windows: `..\..\.venv\Scripts\python.exe`). To reproduce a CI configuration exactly, with the pinned versions, see [docs/development/CI.md](docs/development/CI.md).

To build the wheel and check it in fresh environments with and without the extra (needs `pip install build` and network access):

```bash
cd packages/shapein3d-sdk
../../.venv/bin/python scripts/verify_distribution.py
```

To generate an example part (needs the `geometry-mesh` extra):

```bash
.venv/bin/python examples/parametric-model-generation/generate_bracket.py
```

To generate geometry from plain-text instructions (no extra needed; Booleans use the `geometry-mesh` extra when installed):

```bash
.venv/bin/python examples/text-to-geometry/generate_from_text.py "a 20 mm cube. move it up 10 mm. a cone with radius 5 mm and height 8 mm" -o out
```

To compose an assembly of parts positioned relative to one another (no extra needed):

```bash
.venv/bin/python examples/spatial-composition/compose_assembly.py "a 100 x 60 x 10 mm plate named base. a cylinder with radius 5 mm and height 30 mm named post. place post on top of base centered." -o out
```

To check an assembly's parts for touching and interference (no extra needed):

```bash
.venv/bin/python examples/assembly-verification/verify_assembly.py
```

To check the clearance between an assembly's parts against a required distance (no extra needed):

```bash
.venv/bin/python examples/assembly-clearance/verify_clearance.py --minimum 2.5
```

After the Quickstart, the [SDK documentation index](docs/sdk/README.md) leads to task guides for [geometry](docs/sdk/guides/geometry.md), [transformations](docs/sdk/guides/transformations.md), [assemblies](docs/sdk/guides/assemblies.md), [verification and clearance](docs/sdk/guides/verification.md), [exporting](docs/sdk/guides/exporting.md) and [error handling](docs/sdk/guides/error-handling.md), each with code that the test suite runs; [Real-world modelling workflows](docs/sdk/REAL_WORLD_WORKFLOWS.md) shows three complete engineering examples (an electronics mounting, a panel enclosure and a shelf frame), from design parameters to verified and independently validated export files, including deliberate errors that the checks catch; [docs/sdk/examples.md](docs/sdk/examples.md) lists every example script and the extra it needs; and the [API reference](docs/sdk/PUBLIC_API.md) gives the signature and documentation of every public name.

Examples of using the detection workflow, the generation workflow, the checkpoint API and the provider boundary are in the SDK README: [Detection workflow](packages/shapein3d-sdk/README.md#detection-workflow), [Generation workflow](packages/shapein3d-sdk/README.md#generation-workflow), [Checkpoints](packages/shapein3d-sdk/README.md#checkpoints) and [Providers](packages/shapein3d-sdk/README.md#providers).

## Objects

One folder per object in `packs/`, each checked with `python -m shapein3d.parts check <folder>`; `tests/test_packs.py` re-checks every pack offline.

- [OB1_galaxy_a36_case](packs/OB1_galaxy_a36_case/): a protective TPU case for the Samsung Galaxy A36 5G that covers its back and sides, with openings for the camera, buttons, USB-C port, speakers and microphones.
- [OB2_galaxy_a36_test_frame](packs/OB2_galaxy_a36_test_frame/): a test frame for the Galaxy A36 case, printed first to check the fit: the full case with most of the back left out.

## Documentation

| Document | Contents |
|---|---|
| [packages/shapein3d-sdk/README.md](packages/shapein3d-sdk/README.md) | Full SDK documentation: contracts, ingestion, providers, image preparation, the detection and generation workflows, geometry, compiler, executor, verification, exporters, checkpoints, installation, module organization and known limitations |
| [docs/architecture/SDK-ARCHITECTURE.md](docs/architecture/SDK-ARCHITECTURE.md) | Module layers and the dependency table |
| [docs/architecture/ADR-001-geometry-technology-selection.md](docs/architecture/ADR-001-geometry-technology-selection.md) | Why Trimesh and Manifold3D were chosen |
| [docs/development/SDK_ROADMAP.md](docs/development/SDK_ROADMAP.md) | Module status, evidence, test counts and commits |
| [docs/sdk/README.md](docs/sdk/README.md) | SDK documentation index: where to start, the task guides (geometry, transformations, assemblies, verification, exporting, error handling) and what has no guide yet |
| [docs/sdk/PUBLIC_API.md](docs/sdk/PUBLIC_API.md) | Every public name of the SDK, by category and by package, with per-package pages of signatures, docstrings and members (generated from the source, checked in CI) |
| [docs/sdk/examples.md](docs/sdk/examples.md) | Every example script, what it shows and the extra it needs |
| [docs/sdk/REAL_WORLD_WORKFLOWS.md](docs/sdk/REAL_WORLD_WORKFLOWS.md) | Three end-to-end engineering workflows: problem, assumptions, parts, APIs, verification, deliberate errors, expected output, drawings, performance baseline and limitations |
| [docs/development/RELEASING.md](docs/development/RELEASING.md) | Version source, API stability policy, release checklist and the open release blockers |
| [docs/development/CI.md](docs/development/CI.md) | Continuous integration: jobs, installation configurations, local commands, expected skips, lint, type checking, determinism and required checks |
| [examples/parametric-model-generation](examples/parametric-model-generation/generate_bracket.py) | Runnable example: a parametric bracket compiled, executed, verified and exported to STL |
| [examples/text-to-geometry](examples/text-to-geometry/generate_from_text.py) | Runnable example: plain-text instructions to verified STL, OBJ, PLY or GLB files, with no extra installed and no network |
| [docs/architecture/ADR-003-local-first-zero-paid-api.md](docs/architecture/ADR-003-local-first-zero-paid-api.md) | Why the core needs no paid API, credentials or network, and how that is verified |
| [examples/spatial-composition](examples/spatial-composition/compose_assembly.py) | Runnable example: an assembly of named parts placed relative to one another, each verified and exported, plus a combined file |
| [docs/architecture/ADR-004-spatial-composition.md](docs/architecture/ADR-004-spatial-composition.md) | Why placement is an IR operation resolved from executed bounds, and what it does not guarantee |
| [examples/assembly-verification](examples/assembly-verification/verify_assembly.py) | Runnable example: an assembly composed from text and checked pair by pair for touching and interference |
| [docs/architecture/ADR-005-assembly-interference-verification.md](docs/architecture/ADR-005-assembly-interference-verification.md) | Why interference is exact and tolerance-free, how containment is decided, and what is deferred (clearance) |
| [docs/architecture/ADR-007-deterministic-trigonometry.md](docs/architecture/ADR-007-deterministic-trigonometry.md) | Why curved geometry and rotations use correctly rounded sine and cosine instead of the C library, and what that guarantees |
| [examples/assembly-clearance](examples/assembly-clearance/verify_clearance.py) | Runnable example: exact minimum distances between assembly parts checked against a required clearance, with an override and an undetermined result |
| [docs/architecture/ADR-006-assembly-clearance-verification.md](docs/architecture/ADR-006-assembly-clearance-verification.md) | How clearance is measured exactly (integer search with exact bounds), the decision rules, exact decimal requirements and limits |

## Development and contributing

The project does not yet have a contributor guide. The current development practice is:

- Changes come with focused tests, and the full SDK test suite (see [Getting started](#getting-started)) is run before a commit.
- The SDK's import boundaries, its synchronous-only rule and its checks for untrusted input are enforced by the tests and must keep passing.
- Existing tests are not weakened to make a change pass.
- Ruff and mypy pass (`python -m ruff check --config pyproject.toml . ../../examples` and `python scripts/check_types.py`, from `packages/shapein3d-sdk`).

GitHub Actions runs the same checks on every pull request to `main`: lint and strict type checking, the complete test suite on Ubuntu and Windows with no extra, with `images`, and with `images` and `geometry-mesh`, and on macOS (Apple Silicon, M016) with no extra and with every extra, a cross-platform determinism comparison of all three systems, and wheel verification in fresh environments. [docs/development/CI.md](docs/development/CI.md) describes each job, the local commands, the expected skips and the checks to require before merging.

## License

ShapeIn3D is licensed under the Apache License, Version 2.0 (`Apache-2.0`). The full text is in [LICENSE](LICENSE) and the copyright notice is in [NOTICE](NOTICE). Third-party dependencies are covered by their own licenses.

## What's next

- More parts in the library, each with checked sizes in `catalogue/` and a pack that passes the 9 checks.
- Any ACP-compatible agent as an option for the design engine, alongside the Kiro CLI.
