# Requirements: M019 Real-world modelling workflows and end-to-end integration

## Context

Earlier milestones built and documented the SDK's parts: primitives and transforms, exact interference (M014-T01)
and clearance (M014-T02), verification, export with read-back, the geometry IR with placement (M012B-T01) and the
generation workflow, and the documentation (M018). M019 shows that these parts combine into complete, reproducible
engineering workflows, using public APIs only and without new geometry algorithms.

Branch `feat/m019-real-world-workflows`, created on `feat/m018-api-docs-onboarding` (4cbee9d) and integrated by a merge
commit with `main` at 386fda2, after M016 (PR #25, 2c1174e), M017 (PR #26, f45fa23) and M018 (PR #27, 386fda2) merged. M019 needs
M018's documentation index, examples index and `tests/test_docs.py`.

## Capability assessment (what the workflows may use)

Available in the base installation: box, sphere, cylinder, cone and tube primitives; transforms through
`DeterministicTransformKernel`; `merge_meshes` (separate components, not a union); `verify_mesh`,
`dimension_checks`, `verify_assembly` (exact interference, optional exact clearance with overrides);
`GeometryDocument` with `TranslateNode` and `PlaceNode`, `compile_geometry`, `GeometryGenerationWorkflow` with specs,
an assembly check and sinks; `export_mesh` to STL, OBJ, PLY and GLB; `read_mesh` for STL, OBJ and PLY.

Not available without the optional `geometry-mesh` extra: mesh Booleans, so no holes, pockets, cut-outs or hollow
sections. Not available at all: STEP, solids, a renderer, tolerance analysis. The selected workflows avoid
Booleans and state where a real design would need them.

## Selected workflows

- **A. Electronics mounting** (candidate A, a mechanical mounting assembly): base plate, tube standoffs, board, three
  components (one rotated), cover.
- **B. Panel enclosure** (candidate B, built from flat panels because a hollow box needs a Boolean): six panels, a
  battery pack, a terminal block.
- **C. Shelf frame** (candidate C, a multi-component structural assembly): plinth, four posts, two shelves, top board,
  written as IR placement relationships and run through the generation workflow.

## Requirements

1. Each workflow SHALL be a runnable script that states the engineering problem, uses named parameters with units
   and stated assumptions, validates its input, builds the parts with public APIs, applies transforms where
   meaningful, assembles, verifies, interprets the results, exports, and validates the written files.
2. Verification SHALL include dimensional checks, interference, clearance, assembly checks and transform
   correctness where the workflow has them; results SHALL be the SDK's real results.
3. Each workflow SHALL include at least one deliberately wrong configuration that the checks detect, and SHALL show
   how a developer handles it (report, do not export).
4. Export validation SHALL check that each file exists, is non-empty, matches the exporter's size and SHA-256, and
   parses back (STL, OBJ, PLY with `read_mesh`; GLB as a glTF container) with the expected face count and bounds;
   an export failure SHALL be handled.
5. Integration tests SHALL cover each workflow end to end (parts, transforms, assembly, verification, failure
   detection, export, artifact validation) with pinned digests, run offline and deterministically.
6. A performance baseline SHALL time the stages, record the environment, be separate from the tests and enforce no
   threshold.
7. `docs/sdk/REAL_WORLD_WORKFLOWS.md` SHALL document each workflow (problem, assumptions, parts, APIs, verification,
   expected output, limitations, how to run) and be linked from the root README, the SDK README, the documentation
   index and the examples index.
8. Visual assets SHALL be generated from the real geometry with no new dependency, or the limitation documented.
9. The stray untracked `tests/test_docs.py` at the repository root SHALL be removed only after confirming it is the
   reported artifact; `packages/shapein3d-sdk/tests/test_docs.py` SHALL not be touched by the cleanup.
10. No public API, runtime behaviour, dependency or existing test SHALL change in a breaking or weakening way.
