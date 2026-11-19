# Implementation Plan

Status: **tasks 1-4 complete; merged and verified.** PR #24 was merged into `main` on 19 November 2026 as 1a18b60
(final PR head 8396b7b); CI run 44527840359 on the PR head and post-merge run 44530788926 on 1a18b60 each passed all
10 jobs, including the Ubuntu and Windows determinism comparison.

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
- [x] 4. Quality gates and delivery
  - PR #24. SDK CI run 44524730613 on 5fbbcef: all 10 jobs passed. Final review added tests (every quadrant and its float neighbours for
    both signs, the hardest of 200,000 random arguments, full tube rings, int overflow).
  - Final PR head 8396b7b23027d2b907c5ce99c953fd2a50855269: SDK CI run 44527840359 (`pull_request`), success, 10 of
    10 jobs.
  - Delivery: PR #24 merged on 19 November 2026; merge commit 1a18b60e2fe94da72f9eed495c2af01ba5e9e375. Post-merge
    run 44530788926 (`push` on 1a18b60): success, 10 of 10 jobs.
  - Review evidence: GitHub records no submitted review and no inline review comment on PR #24 (reviews and review-comments APIs,
    checked when this record was reconciled). The merge and the CI run are evidence of delivery and of passing checks,
    not of a separate formal review; the final-review tests listed above are in the repository.
  - Full suite in base, images and full; Ruff; type baseline; compileall; `git diff --check`; PR; CI on Ubuntu and
    Windows including the determinism comparison of the new exact entries.
