# Implementation Plan

- [x] 1. Pairwise interference in `shapein3d.geometry.interference`
  - Limits, models, inter-mesh broad phase, exact classification with independent-mesh semantics,
    face-contact orientation, local separation.
  - _Requirements: 1, 3, 4_

- [x] 2. Exact point location and containment
  - `locate_point` with deterministic directions; vertex containment both ways; solid validity.
  - _Requirements: 2_

- [x] 3. Assembly verification in `shapein3d.verification`
  - `AssemblySpec`, `verify_assembly`, report, check code, shared budget, pair limit.
  - _Requirements: 5_

- [x] 4. Workflow integration
  - `assembly`, `assembly_blocks_export`, `GenerationResult.assembly`, failure codes.
  - _Requirements: 6_

- [x] 5. Tests
  - Geometry, containment, reference and property tests, assembly, workflow, offline, determinism.
  - _Requirements: 1–7_

- [x] 6. Documentation and example
  - SDK README, root README, architecture, roadmap, ADR-005, `examples/assembly-verification/`.
  - _Requirements: 8_

- [x] 7. Quality gates
  - Three installation configurations, Ruff, type baseline, compileall, wheel and fresh installs, import
    isolation, determinism, `git diff --check`.
