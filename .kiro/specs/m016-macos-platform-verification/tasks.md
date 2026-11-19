# Implementation Plan

Status: **tasks 1-4 complete; merged and verified.** PR #25 was squash-merged into `main` on 19 November 2026 as
2c1174e; CI run 44537218242 on the PR head 53d0ba2 passed all 13 jobs, including every macOS job.

- [x] 1. macOS in the CI matrix
  - Files: `.github/workflows/sdk-ci.yml` (tests: macOS base and full; distribution: macOS; determinism: compare macOS
    with Ubuntu; both comparisons always run, and either difference fails the job).
  - Checked locally: the workflow parses (PyYAML in a throwaway environment) and expands to 8 test jobs and 3
    distribution jobs.
- [x] 2. Regression test
  - Files: new `tests/test_ci_workflow.py` (4 tests); each guarded part was removed in a mutation check and failed it.
- [x] 3. Documentation
  - Files: CI.md, root README, SDK README, SDK-ARCHITECTURE, roadmap (M015 recorded as merged; M016 section), this
    specification.
- [x] 4. macOS evidence
  - The pull request's workflow run: every job passes, including `Tests (macOS, base)`, `Tests (macOS, full)`,
    `Distribution (macOS)` and `Cross-platform determinism (Ubuntu, Windows and macOS)`. Record the run, the macOS
    image and the test counts in the roadmap and CI.md; investigate any failure.
  - Result: SDK CI run 44537218242 (`pull_request` on 53d0ba2771159ddc7f89c0eefc7d0e8ada6d0638): success, 13 of 13
    jobs. `Tests (macOS, base)`, `Tests (macOS, full)` and `Distribution (macOS)` ran on `macos-latest` (Apple
    Silicon arm64) and passed; `Cross-platform determinism (Ubuntu, Windows and macOS)` passed; so did the six
    Ubuntu and Windows test jobs, both of their distribution jobs and lint and type check. No failure needed
    investigating. Recorded in the roadmap and in RELEASING.md ("Platform evidence (verified)").
  - Delivery: PR #25 squash-merged; merge commit 2c1174ec1a3d17460d6b2e048fc66cc0791a9c5c. Post-merge run
    44602605932 (`push`): success, 13 of 13 jobs.
  - Not covered (unchanged limitations): Python 3.12 only; Apple Silicon only, no Intel macOS; the separate
    `images` configuration is not run on macOS.
  - Review evidence: GitHub records no submitted review and no inline review comment on PR #25 (reviews and review-comments APIs,
    checked when this record was reconciled). The merge and the CI run are evidence of delivery and of passing checks,
    not of a separate formal review.
