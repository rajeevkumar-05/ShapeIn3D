# Implementation Plan

- [x] 1. IR placement operation
  - Add `PlacementMode`, `AxisPlacement` and `PlaceNode` (with `translation`) to `compiler/ir.py`; append
    `place` to `OPERATIONS`; extend `node_inputs`; export from `shapein3d.compiler`.
  - _Requirements: 1.1, 1.4, 1.7, 2.1_

- [x] 2. Compiler support
  - Location of a missing `reference`, magnitude check of distances, representation of a place node.
  - _Requirements: 1.1, 1.7_

- [x] 3. Executor support
  - `_place` handler through the `mesh_transform` kernel path; `REQUIRED_CAPABILITY`; `StepRecord.offset`.
  - _Requirements: 1.2, 1.3, 1.5, 1.6_

- [x] 4. Parser placement statements
  - `place`/`put`/`position`, `center`/`centre`, `align`; gaps and units; diagnostics including
    `unsupported_relationship`; `InterpretedStatement.reference` and `.placement`; `another`.
  - Keep every existing text's meaning.
  - _Requirements: 2.2–2.6, 3.1–3.8_

- [x] 5. Tests
  - `tests/test_spatial_composition.py`; offline workload; determinism report and pinned values.
  - _Requirements: 1–5_

- [x] 6. Documentation and example
  - SDK README section "Spatial composition", root README, SDK-ARCHITECTURE, SDK_ROADMAP, ADR-004,
    `examples/spatial-composition/compose_assembly.py`.
  - _Requirements: 2.7, 6.1–6.3_

- [x] 7. Quality gates
  - Focused and full suites (base, images, full), Ruff, type baseline, compileall, distribution check,
    determinism report, `git diff --check`.
