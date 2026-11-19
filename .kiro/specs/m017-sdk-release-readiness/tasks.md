# Implementation Plan

Status: **tasks 1-5 implemented and verified locally; task 6 (CI, review) open.** Not merged.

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
- [ ] 6. Quality gates and delivery: full suite in base, images and full; Ruff; type baseline; compileall;
  `git diff --check`; distribution verification; PR; CI on Ubuntu and Windows.
