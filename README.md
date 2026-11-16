# ShapeIn3D – An Architecture-First 3D Intelligence Platform

ShapeIn3D is an architecture-first, modular and reusable 3D intelligence platform designed to simplify how applications understand, process, analyze, validate, manipulate and work with 3D data.

Rather than building isolated 3D functionality into individual applications, ShapeIn3D provides a reusable Software Development Kit (SDK) with clearly defined interfaces, modular components and provider-independent architecture. This allows developers to build different 3D-powered applications using a common engineering foundation.

The platform aims to bring together 3D geometry processing, intelligent object detection, image and asset ingestion, provenance tracking, workflow management, validation, verification and export capabilities.

> **Project status: early development (SDK version 0.1.0).** The intelligence foundation of the SDK is implemented and tested: image-based object detection with human review, provenance and resumable checkpoints. The 3D geometry, compiler, verification, export, asset and versioning modules, and both applications, are **planned and not yet implemented**. See [Current implementation status](#current-implementation-status).

## Contents

- [Vision](#vision)
- [Current implementation status](#current-implementation-status)
- [Core architecture](#core-architecture)
- [Planned applications](#planned-applications)
- [Key design principles](#key-design-principles)
- [Repository structure](#repository-structure)
- [Getting started](#getting-started)
- [Documentation](#documentation)
- [Development and contributing](#development-and-contributing)
- [License](#license)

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

### Partially implemented

- **Ingestion.** Upload ingestion is implemented: images, videos and documents are accepted, their type is detected from the bytes, size limits are enforced and a SHA-256 digest is recorded. It does **not** yet fetch media from URLs, decode video or scan for malware. Image preparation is implemented separately, in `intelligence`.
- **Workflows.** `DetectionWorkflow` supports `start()` and `resume()` for one image per run. No other workflow exists.

### Planned (scaffolded)

- **Assets and versioning.**
- **Geometry processing.**
- **Compiler.**
- **Verification.**
- **Exporters.**
- **PartScout application.**
- **SpaceFit application.**

The packages for assets, versioning, geometry, compiler, verification and exporters exist as empty placeholders. The two applications are placeholders, not products. The same is true of the API and command-line packages. The detailed plan is in [docs/MASTER_ROADMAP.md](docs/MASTER_ROADMAP.md), which is itself a proposal and does not authorize any work by itself.

## Core architecture

The SDK is organized into independent, reusable modules. The import rules between them are enforced by an automated test, so the layers cannot drift into each other.

| Module | Intended responsibility | Status |
|---|---|---|
| **Core and Contracts** (`core`, `contracts`) | Common data structures, interfaces and validation rules | Implemented |
| **Ingestion** (`ingestion`) | Input media and asset preparation | Partially implemented |
| **Intelligence** (`intelligence`) | AI-powered detection and analysis | Implemented for single-image detection |
| **Providers** (`providers`) | Interchangeable AI and processing providers | Boundary implemented; no real adapters |
| **Geometry** (`geometry`) | 3D geometry representation and processing | Planned (scaffolded) |
| **Workflows and Checkpoints** (`workflows`, `checkpoints`) | Structured, resumable processing workflows | Checkpoints implemented; workflows partially implemented |
| **Assets and Versioning** (`assets`, `versioning`) | Asset management and version tracking | Planned (scaffolded) |
| **Compiler and Verification** (`compiler`, `verification`) | Validation and transformation of 3D representations | Planned (scaffolded) |
| **Exporters** (`exporters`) | Exporting processed results into supported formats | Planned (scaffolded) |

Dependencies point in one direction. `core` and `contracts` import no other SDK module. `ingestion`, `providers` and `checkpoints` use only those two. `intelligence` also uses `providers`. `workflows` composes `providers`, `intelligence` and `checkpoints`. No SDK module imports an application.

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
│   │   │                     checkpoints, workflows (implemented or partial);
│   │   │                     assets, versioning, geometry, compiler,
│   │   │                     verification, exporters (empty placeholders)
│   │   ├── tests/            Automated tests for the SDK
│   │   ├── pyproject.toml
│   │   └── README.md         SDK documentation
│   ├── shapein3d-api/        Placeholder (empty files)
│   └── shapein3d-cli/        Placeholder (empty files)
├── apps/
│   ├── partscout/            Placeholder
│   └── spacefit/             Placeholder
├── docs/
│   └── MASTER_ROADMAP.md     Proposed engineering roadmap (v1.0)
├── examples/                 Placeholders
├── infrastructure/           Placeholders
├── scripts/                  Placeholder
├── shared/                   Placeholders
├── tests/                    Placeholders for end-to-end, integration and performance tests
└── .kiro/                    Kiro workspace configuration and one earlier specification
```

The other folders under `docs/` (`api`, `architecture`, `development`, `sdk`, `user-guides`) are placeholders. The root `pyproject.toml` and `docker-compose.yml` are currently empty.

## Getting started

Only the SDK can be installed and used today. It requires **Python 3.12 or later**. These commands are the ones documented in the [SDK README](packages/shapein3d-sdk/README.md#installation), run from the repository root in PowerShell.

Create a virtual environment named `.venv` with Python 3.12 or later (for example with `python -m venv .venv`), then install the SDK in editable mode:

```powershell
.\.venv\Scripts\python.exe -m pip install -e .\packages\shapein3d-sdk
```

Image preparation needs Pillow, which is an optional dependency installed with the `images` extra:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".\packages\shapein3d-sdk[images]"
```

Without the extra, the SDK installs and imports normally. The default image preparation, and `detect_image()` when it uses it, are the only features that need Pillow. An application can supply its own image preparer instead.

To run the SDK tests:

```powershell
cd packages\shapein3d-sdk
..\..\.venv\Scripts\python.exe -B -W error::DeprecationWarning -m unittest discover -s tests
```

Examples of using the detection workflow, the checkpoint API and the provider boundary are in the SDK README: [Detection workflow](packages/shapein3d-sdk/README.md#detection-workflow), [Checkpoints](packages/shapein3d-sdk/README.md#checkpoints) and [Providers](packages/shapein3d-sdk/README.md#providers).

## Documentation

| Document | Contents |
|---|---|
| [packages/shapein3d-sdk/README.md](packages/shapein3d-sdk/README.md) | Full SDK documentation: contracts, ingestion, providers, image preparation, the detection workflow, checkpoints, installation and module organization |
| [docs/MASTER_ROADMAP.md](docs/MASTER_ROADMAP.md) | Repository assessment, package maturity, dependency analysis, geometry technology assessment, proposed milestones and tasks, engineering standards and open decisions |

## Development and contributing

The project does not yet have a contributor guide. The engineering process it follows is described in section 12 of [docs/MASTER_ROADMAP.md](docs/MASTER_ROADMAP.md#12-common-engineering-standards):

- Every change comes with focused and regression tests, and the full test suite must pass before a commit.
- The SDK's import boundaries, its synchronous-only rule and its checks for untrusted input are part of the tests and must keep passing.
- Existing tests are never weakened to make a change pass.
- Changes to the roadmap follow the change-control process in the [same document](docs/MASTER_ROADMAP.md#16-roadmap-change-control-process).

There is currently no continuous integration and no configured type checker or linter. Checks are run locally.

## License

No license has been chosen yet. The `LICENSE` file in this repository is currently empty, so no permission to use, copy or distribute the code is granted until the owner adds one.
