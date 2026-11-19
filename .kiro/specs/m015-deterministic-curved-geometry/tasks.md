# Implementation Plan

Status: **tasks 1-3 implemented and verified locally; task 4 (CI, review) open.** Not merged.

- [x] 1. Correctly rounded `sin_cos`
  - Files: new `src/shapein3d/contracts/_trig.py`; new `tests/test_contracts_trig.py`.
  - Acceptance: requirements 1, 2 and 5 (independent `decimal` reference, special values, Ziv path, precision cap).
- [x] 2. Use it in curved tessellation and rotations
  - Files: `geometry/primitives.py`, `contracts/spatial.py`.
  - Acceptance: requirement 3; bit-exact coordinates and matrices against reference values; no `math.sin`/`math.cos`
    call (patched to raise in a test).
- [x] 3. Determinism report and documentation
  - Files: `scripts/determinism_report.py`, `tests/test_cross_platform_determinism.py` (11 pinned entries, additive);
    ADR-007; SDK README, root README, SDK-ARCHITECTURE, CI.md, ADR-004 caveat, roadmap.
  - Acceptance: requirement 4; existing pinned values unchanged.
- [ ] 4. Quality gates and delivery
  - Full suite in base, images and full; Ruff; type baseline; compileall; `git diff --check`; PR; CI on Ubuntu and
    Windows including the determinism comparison of the new exact entries.
