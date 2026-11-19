# Implementation Plan

Status: **tasks 1-3 implemented; task 4 waits for the first workflow run with the macOS jobs.** Not merged.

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
- [ ] 4. macOS evidence
  - The pull request's workflow run: every job passes, including `Tests (macOS, base)`, `Tests (macOS, full)`,
    `Distribution (macOS)` and `Cross-platform determinism (Ubuntu, Windows and macOS)`. Record the run, the macOS
    image and the test counts in the roadmap and CI.md; investigate any failure.
