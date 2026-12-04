# ADR-003: Local-first and zero paid API dependency architecture

- Status: Accepted. A permanent architectural requirement.
- Date: 2026-11-18
- Scope: the whole SDK in `packages/shapein3d-sdk`, and every future integration.

## Decision

The core of ShapeIn3D must never require an external AI service, a paid API, an API key, a cloud account or a network connection for its fundamental operations. Free to create, process, validate and export.

These must work with no credentials and no network:

- installing the SDK and importing every module;
- creating geometry: primitives, transforms, Booleans with a local kernel, the geometry IR, the compiler and the executor;
- generating geometry from parameters (`GeometryDocument`, `GeometryGenerationWorkflow`) and from rule-based text instructions (`shapein3d.instructions`, `generate_from_instructions`), including spatial composition of assemblies (`PlaceNode`, ADR-004);
- mesh validation, topology and integrity analysis, simplification, repair and verification;
- reading STL, OBJ and PLY, and writing STL, OBJ, PLY and GLB;
- the test suite.

## Why

- **Usable without paying anyone.** A designer or developer must be able to create and validate geometry with nothing but Python and the SDK. A paid API as a precondition would make the product unusable for many users and for offline, air-gapped or regulated environments.
- **Geometry correctness does not depend on a model.** Generation, verification and export are deterministic computations the SDK can check itself. Making them depend on an AI provider would add cost, latency, nondeterminism and a failure mode to operations that do not need one.
- **Reproducibility.** Deterministic local generation gives the same plan, digest and mesh for the same input, which the tests pin. A remote model cannot promise that.
- **Privacy.** Local processing sends no user content anywhere.

## How the architecture meets it

1. **Deterministic procedural generation is the default path.** A `GeometryDocument` is compiled into a validated, digest-identified plan and executed by pure-Python kernels (tessellation of boxes, spheres, cylinders, cones and tubes; transforms). Booleans use a kernel the application supplies; the SDK's optional local one (`TrimeshManifoldKernel`, the `geometry-mesh` extra) runs in-process. Every output is verified before it is exported, and nothing is called watertight or printable unless the integrity checks establish it.
2. **Text-to-geometry is rule-based.** `parse_instructions` interprets a fixed, documented vocabulary of shapes, dimensions, transforms and Booleans, rejects everything else with structured `unsupported` or `invalid` diagnostics, never invents a dimension, and builds a `GeometryDocument` that the existing compiler validates. It is deterministic, linear in the length of the text and never executes it. It is explicitly not natural-language understanding.
3. **Provider interfaces are retained, optional and explicit.** `shapein3d.providers` (the `ObjectDetector` protocol and its contracts) stays, because AI assistance such as object detection in photographs is useful when a user chooses it. A provider is used only when application code constructs one and passes it in: `detect_image` and `DetectionWorkflow` require `detector=` and have no default; nothing selects a provider, reads credentials, or falls back to a cloud call. Geometry workflows take no provider at all.
4. **Vendor adapters are isolated.** An adapter for a cloud service lives in its own subpackage of `shapein3d.providers`, behind its own extra, imports its vendor SDK lazily in one module, and is imported by nothing else in the SDK. Its absence, missing credentials or failure cannot affect geometry operations. (The cloud provider adapter of M012A follows this pattern; it is developed on its own branch.)
5. **Dependencies.** The base installation depends on `pydantic` and `idna` only. The `images` and `geometry-mesh` extras install local libraries (Pillow; NumPy, Trimesh, Manifold3D). No base dependency and no local extra is a cloud AI SDK.

## Local AI

Local AI models (for example for free-form text) may be added later as an optional capability, under these rules: independently installable behind its own extra; no model is bundled or downloaded automatically; no GPU is required by the core; no service is contacted silently; it can be disabled completely; and its absence or failure never breaks deterministic generation. No local model dependency is introduced now: the deterministic path comes first.

## How it is verified

- `tests/test_local_first.py` runs, in a fresh interpreter with credentials and API keys removed from the environment and proxies pointed at a closed port, a workload that imports every SDK module, generates every supported shape from text with transforms, verifies and exports each in STL, OBJ, PLY and GLB with read-back, checks the structured `kernel_unavailable` failure of a Boolean without a kernel, executes every geometry example of the SDK README (integrity, simplification, repair, measurements, readers, compiler, executor, verification, exporters, generation workflow, text instructions) and, when installed, a Boolean with the local engine. A Python audit hook blocks every network, subprocess and browser event during the run (`socket.*` except `gethostname`, which only reads the machine name; `urllib.Request`; `http.client`; `subprocess.*`; `os.system` and friends; `webbrowser.*`), and a control test shows that the hook stops a real connection attempt. The workload passes again with deliberately broken cloud and AI-service credentials.
- The same file checks statically that the base dependencies are exactly `pydantic` and `idna`, that only an explicitly allowed provider extra may install a cloud AI SDK, that no SDK module imports a network or cloud AI library outside an allowed optional adapter module, that no module reads credentials from the environment, and that detectors are always explicit.
- The distribution smoke test generates geometry from text in a fresh installation of the built wheel without extras.
- CI runs all of it on Ubuntu and Windows in the base, images and full configurations, and since M016 on macOS Apple Silicon (arm64) in the base and full configurations.

## Limitations

- The rule-based parser covers its documented vocabulary only. Free-form descriptions, absolute or relative placement ("on top of"), hollow boxes, fillets and features are not supported and are reported as such.
- Booleans need a kernel; the SDK's local one needs the `geometry-mesh` extra (free, local, but a separate installation with native wheels).
- Interpretation of photographs or drawings into geometry is not available locally; AI object detection needs an adapter the user chooses.

## Rules for future integrations

A change that adds an integration must keep every item of the decision list working with no credentials and no network, must not add a cloud SDK to the base dependencies or to a local extra, must not make any default call a remote service, and must keep `tests/test_local_first.py` passing without weakening it. An integration that needs a service is optional, explicit and isolated as described in point 4.
