# Implementation Plan

- [x] 1. Baseline before changes (Windows, Python 3.13.1, `images,geometry-mesh` installed): 4,434 passed, 1 skipped,
  44,158 subtests; `scripts/check_types.py` ok with 33 baseline entries; ruff clean.
- [x] 2. Import rule: `parts` may import `exporters` (`tests/test_import_boundaries.py`, parts only; the exporters test
  now states that only `workflows` and `parts` import it).
- [x] 3. `parts/_report.py`: report lines, measured and required values, STL exports, the `export` finding, JSON.
- [x] 4. `parts/_preview.py`: the three.js 0.160.0 page with the meshes embedded.
- [x] 5. `parts/_cli.py` and `parts/__main__.py`: `blocks` and `check`, exit codes, one-line errors, file writes.
- [x] 6. `parts/__init__.py`: the command line in the package documentation (the public API is unchanged).
- [x] 7. Tests: `tests/test_parts_cli.py` (`blocks` text and JSON, `python -m`; `check` on passing and failing packs
  from the everyday designs, a two-part design, no part built, a failed export, `--json`, determinism; missing
  folder, broken and invalid `design.json`, unwritable output, never a traceback).
- [x] 8. Preview rendered in a headless browser (pen holder and screwed box with a gap) to see the colours, the
  see-through components, the Z-up view, the grid and the panel.
- [x] 9. After the change: full configuration 4,457 passed, 1 skipped, 44,216 subtests; base configuration 4,147
  passed, 311 skipped (all expected reasons, `check_test_environment.py base --junit`); ruff, `check_types.py` (33
  baseline entries), `compileall`, `determinism_report.py`, `public_api.py --check` and `git diff --check` clean.
