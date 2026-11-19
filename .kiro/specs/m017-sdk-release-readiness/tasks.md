# Implementation Plan

Status: **tasks 1-6 complete; merged.** PR #26 was merged into `main` on 19 November 2026 as f45fa23 (final PR head
3374c7b); CI run 44608715193 passed all 13 jobs. Release readiness is not a release: nothing has been published to
PyPI or tagged, and the release blockers in `docs/development/RELEASING.md` (licence, authors, PyPI name) remain open.

- [x] 1. Version and metadata: `pyproject.toml` (dynamic version, description, URLs), `shapein3d/__init__.py`
  docstring, new `tests/test_package_metadata.py`.
- [x] 2. Public API: new `scripts/public_api.py`, `tests/fixtures/public_api.json` (409 names, 19 packages), generated
  `docs/sdk/PUBLIC_API.md`, new `tests/test_public_api.py`.
- [x] 3. Quickstart: new `examples/quickstart/quickstart.py`, SDK README "Quickstart" section (generated from the
  example), new `tests/test_quickstart.py`; README introduction corrected.
- [x] 4. Distribution: `scripts/verify_distribution.py` (installed-location and version check, Quickstart from the
  installed wheel, sdist inspection, wheel-from-sdist equality); `tests/test_package_installation.py` (offline sdist
  inspection tests, stronger full-procedure assertions).
- [x] 5. Documentation: `docs/development/RELEASING.md`, CI.md (Distribution), root README (Getting started,
  Documentation table), roadmap.
- [x] 6. Quality gates and delivery: full suite in base, images and full; Ruff; type baseline; compileall;
  `git diff --check`; distribution verification; PR; CI on Ubuntu and Windows.
  - Before the PR, the branch was integrated with `main` at 2c1174e (M016) by merge commit 474f91d, and the M016
    macOS evidence was recorded (3374c7b). Local (Windows x64, Python 3.12.10, on 474f91d): base 4,063 passed /
    266 skipped, images 4,200 / 129, full 4,328 / 1 (every skip expected); distribution verification 10 passed;
    Ruff clean; no new type errors (33 baseline); compileall clean; `git diff --check` clean.
  - Final PR head 3374c7bb8508b5def2ef661d81708e4836bcc156: SDK CI run 44608715193 (`pull_request`), success, 13 of
    13 jobs (Ubuntu, Windows and macOS tests and distribution, lint and type check, three-platform determinism).
  - Delivery: PR #26 merged; merge commit f45fa237cdf508c6e38bed3a50554e39de3912e0. Post-merge run 44609514811
    (`push`): success, 13 of 13 jobs.
  - Review evidence: GitHub records no submitted review and no inline review comment on PR #26 (reviews and review-comments APIs,
    checked when this record was reconciled). The merge and the CI run are evidence of delivery and of passing checks,
    not of a separate formal review.
