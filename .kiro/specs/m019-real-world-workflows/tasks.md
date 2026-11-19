# Implementation Plan

Status: **tasks 1-7 implemented and verified locally; task 8 (PR, CI, review) open.** Not merged. Integrated with `main` at
386fda2 (M016, M017 and M018 merged).

- [x] 1. Repository state: `main` at 1a18b60; M016 PR #25 open; M017 (de3f55d) and M018 (4cbee9d) pushed, no PR.
  Branch created from `origin/feat/m018-api-docs-onboarding`.
- [x] 2. Stray file: `tests/test_docs.py` at the repository root existed, was untracked (`git status` `??`, not
  in `git ls-files`), and contained the text of the error-handling guide (starts `# Handling errors`; SHA-256
  18BF29CD...9532). It was removed with `Remove-Item -LiteralPath` on that one path. The real
  `packages/shapein3d-sdk/tests/test_docs.py` (tracked, 11,952 bytes) was untouched by the cleanup; M019 later edits it
  deliberately (helper modules are not examples; the engine check keys on actual use).
- [x] 3. Workflows: `examples/real-world-workflows/` (`_workflow_tools.py`, `electronics_mounting.py`,
  `panel_enclosure.py`, `shelf_frame.py`).
- [x] 4. Tests: `tests/test_real_world_workflows.py` (20 tests); `tests/test_docs.py` adjusted as above.
- [x] 5. Benchmark: `benchmarks/real_world_workflows_benchmark.py`.
- [x] 6. Documentation: `docs/sdk/REAL_WORLD_WORKFLOWS.md`, drawings in `docs/sdk/images/real-world-workflows/`, links
  from the root README, SDK README, `docs/sdk/README.md` and `docs/sdk/examples.md`; SDK-ARCHITECTURE.md (workflows
  outside the SDK), CI.md, roadmap; regenerated API reference ("used in" links).
- [x] 7. Validation (below).
- [ ] 8. Pull request (after M017 and M018, or including them), CI, review.

## Results

**Workflows and operations.** A: boxes, tubes and a cylinder; a rotation about Z and translations through
`DeterministicTransformKernel`. B: boxes; `merge_meshes`. C: `BoxNode`, `TranslateNode`, `PlaceNode`, compiled and
executed by `GeometryGenerationWorkflow`. No Boolean, repair or simplification is used.

**Verification demonstrated.** Integrity of every part; drawing extents (A, B, C) and volumes (B) with explicit
tolerances; the envelope with `dimension_checks` (B); transform correctness (A, the turned connector's footprint);
interference over all pairs, compared with the designed contacts (A: 45 pairs, 11 contacts; B: 28 pairs, 14
contacts; C: 28 pairs, 16 contacts); exact clearance with overrides (A), on chosen pairs (B) and for clear heights
(C); the workflow's assembly stage blocking export (C).

**Deliberate errors detected.** A: 25 mm capacitor intersects the cover; cover 22 mm above the board violates the
3 mm clearance (2.000 mm measured) without interference. B: 130 mm pack intersects the terminal block. C: 410 mm
shelves intersect all four posts; `assembly_interference_failed`, no file written.

**Export formats tested.** STL (binary), OBJ, PLY (binary), GLB; each file validated from disk (existence,
non-empty, size and SHA-256, `read_mesh` read-back or glTF container parse, face count and bounds). STEP refused
with `unsupported_format` (B). Tests show the validation rejects truncated, mismatched and missing files.

**Local validation (Windows, Python 3.12.10).** Full suite: base 4,096 passed, 265 skipped; `images` 4,233
passed, 128 skipped; full (`images,geometry-mesh`) 4,361 passed, 0 skipped; every skip expected by
`check_test_environment.py`. The shell had `SHAPEIN3D_VERIFY_DISTRIBUTION=1` set, so the distribution procedure
(otherwise one expected skip) ran and passed in all three configurations. New workflow tests: 20 passed in each
configuration. `public_api.py --check` current; Ruff clean; mypy no new errors (33 baseline entries); `mypy --strict`
on the four new example files: no issues (examples are outside the configured mypy files); compileall clean;
the three scripts exit 0; `git diff --check` clean.

**Performance baseline.** Three runs on one machine; see `docs/sdk/REAL_WORLD_WORKFLOWS.md`. Run-to-run variation
was up to five times, so the figures are orders of magnitude only.

**Remaining limitations.** No holes, cut-outs or hollow sections (they need the optional Boolean engine); geometric
fit only, no tolerance stack-up, loads, heat or manufacturability; digests pinned on Windows and expected but not yet
shown to match on Ubuntu (CI); drawings are outlines from projected vertices, not renderings; GLB previews are Z-up.
