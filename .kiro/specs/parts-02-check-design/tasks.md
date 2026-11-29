# Implementation Plan

- [x] 1. Baseline before changes (Windows, Python 3.13.1, `images,geometry-mesh` installed): 4,411 passed, 1 skipped,
  44,086 subtests; `scripts/check_types.py` ok with 33 baseline entries; ruff clean.
- [x] 2. Import rule: `parts` may import `verification` (`tests/test_import_boundaries.py`, parts only).
- [x] 3. `parts/_rules.py`: `RULES`, `RuleInfo`, `RuleField`.
- [x] 4. `parts/_measure.py`: faces, pieces, signed volume, `Solid.inside`.
- [x] 5. `parts/_check.py`: `check_design`, `CheckReport`, `Finding` and the nine rules.
- [x] 6. `parts/__init__.py`: documentation and public names; regenerated API snapshot and reference.
- [x] 7. Tests: `tests/test_parts_check.py` (a passing and a failing design per rule, the pen holder, phone case, box
  with lid and wall hook, the "could not verify" cases, the mesh helpers).
- [x] 8. Owner decision before the export work: `parts` may import `exporters`. Applied in
  `tests/test_import_boundaries.py` as `{"contracts", "geometry", "verification", "exporters"}` (see
  `parts-03-command-line`).
