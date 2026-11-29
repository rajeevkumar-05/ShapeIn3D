# Implementation Plan

- [x] 1. Baseline before changes (Windows, Python 3.13.1, `images,geometry-mesh` installed): 4,364 passed,
  1 skipped, 43,975 subtests; `scripts/check_types.py` ok with 33 baseline entries; ruff clean.
- [x] 2. `parts/_problems.py`: `ProblemCode`, `Problem`, `DesignError`.
- [x] 3. `parts/_design.py`: models, `load_design`, `cross_check`, validation errors as problems.
- [x] 4. `parts/_blocks.py`: `BLOCKS` derived from the models.
- [x] 5. `parts/_build.py`: block frames, placements and repeats, resting and overshoot rules, cut check,
  union and difference, empty and closed checks, components.
- [x] 6. `parts/__init__.py`: documentation and public names.
- [x] 7. Registrations: import rule, documentation category, regenerated API snapshot and reference.
- [x] 8. Tests: `tests/test_parts_design.py` (no engine) and `tests/test_parts_build.py` (engine; skipped
  without the `geometry-mesh` extra).
- [x] 9. Owner decision before the check and export work: `parts` may import `verification` (and the executor if
  needed). Applied in `tests/test_import_boundaries.py` as `{"contracts", "geometry", "verification"}`; the checks
  need no executor. `exporters` is not decided yet (see `parts-02-check-design`).
