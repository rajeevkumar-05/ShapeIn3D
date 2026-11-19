# M016: macOS platform verification

Status: **CI configuration and tests implemented on `feat/m016-macos-platform-verification`; macOS evidence pending
the first workflow run.** Not merged. Owner decision: none needed (no API, behaviour or dependency change).

## Problem statement

The SDK is tested on Ubuntu and Windows only (CI.md: "macOS is not tested"). M015 made curved geometry
platform-independent by construction, but that claim, the exact determinism entries, the exporters, the readers and the
packaging have never run on macOS, which uses a different C library, linker and filesystem conventions, and on GitHub
runs on Apple Silicon (arm64), a CPU architecture no CI job uses today.

## Context

- `.github/workflows/sdk-ci.yml`: Lint and type check (Ubuntu); Tests in the base, images and full configurations on
  Ubuntu and Windows; a determinism report in each full job, compared between Ubuntu and Windows; Distribution
  (wheel, fresh installs, smoke checks) on Ubuntu and Windows. Python 3.12 only (`requires-python = ">=3.12"`, 3.12
  classifier, pinned constraints; CI.md, ADR-001).
- The test suite already covers every area of this milestone: primitives (valid, invalid and boundary sizes),
  transforms and axis-angle rotations (`test_contracts_transform3d`, `test_contracts_trig`), assemblies, placement,
  interference and clearance, exporters with read-back for STL, OBJ, PLY and GLB, the determinism report, the
  local-first workload, and the packaging checks. `check_test_environment.py` fails a job on any unexpected skip.
- The only platform branch in SDK scripts is the virtual-environment layout in `verify_distribution.py`
  (`Scripts` on Windows, `bin` elsewhere), which covers macOS.
- PyPI metadata (read 2026-11-19) shows macOS arm64 cp312 wheels for every pinned compiled dependency: numpy 2.5.5,
  manifold3d 3.5.5, pillow 13.0.0, pydantic-core 2.50.4; trimesh and pydantic are pure Python.

## Goals

1. Run the complete suite on macOS in the base and full configurations, with the same skip policy.
2. Produce a determinism report on macOS and require every exact entry, including the curved M015 entries, to equal
   Ubuntu's (and so Windows').
3. Build the wheel and run the distribution verification on macOS.
4. Keep every existing job, check and assertion unchanged; document what is verified, tested and untested.

## Non-goals

- New geometry, export or API features; Python versions other than 3.12 (the project's tested policy); Intel macOS
  (`macos-13`) runners; macOS-specific code paths without a demonstrated defect.

## Requirements

1. The `tests` matrix SHALL add macOS (`macos-latest`) in the `base` and `full` configurations. `images` is not added:
   `full` installs a superset (Pillow too), and `base` covers the absence of every extra.
2. The macOS `full` job SHALL write and upload `determinism-macos-latest.json`; the determinism job SHALL compare it
   with Ubuntu's report as it compares Windows', SHALL run both comparisons even when the first fails, and SHALL fail
   if any exact entry differs.
3. The `distribution` matrix SHALL add macOS.
4. A test SHALL fail if a later edit drops the macOS jobs, the macOS comparison or the pipe-failure guard.
5. Documentation SHALL state the macOS runner and architecture, the configurations run, and the evidence, and SHALL
   not claim macOS support beyond what a recorded workflow run shows.
6. Acceptance: the workflow run of the pull request passes every job, including `Tests (macOS, base)`,
   `Tests (macOS, full)`, `Distribution (macOS)` and `Cross-platform determinism (Ubuntu, Windows and macOS)`; any
   failure is investigated and fixed at its root cause or documented as a platform limitation.
