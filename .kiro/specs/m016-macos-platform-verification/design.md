# M016 Design: macOS in CI

## Matrix

| Job | Before | After (M016) |
|---|---|---|
| Lint and type check | Ubuntu | Ubuntu (platform-independent checks; unchanged) |
| Tests | Ubuntu, Windows x base, images, full (6) | + macOS x base, full (8) |
| Cross-platform determinism | Ubuntu vs Windows | Ubuntu vs Windows, Ubuntu vs macOS (one job, renamed) |
| Distribution | Ubuntu, Windows | + macOS (3) |

Total jobs: 10 before, 13 after. macOS minutes are billed at a higher rate, so the macOS rows are the two that add
coverage: `base` (no optional dependency; the pure-Python core, M015 trigonometry, exporters, readers, verification,
assemblies, local-first audit) and `full` (Pillow, NumPy, Trimesh, Manifold3D, the determinism report). `images` only
adds Pillow, which `full` also installs.

`macos-latest` is an Apple Silicon (arm64) runner. Python stays at 3.12 through the shared `PYTHON_VERSION`.

## Determinism comparison

The comparison runs `determinism_report.py --compare` twice, Ubuntu against Windows and Ubuntu against macOS. Both
always run, so a Windows difference cannot hide the macOS result; the step records a failing comparison and exits
non-zero at the end. GitHub runs `shell: bash` as `bash -eo pipefail`, so `tee` into the step summary never masked a
failure; the explicit `set -o pipefail` only keeps that true if the shell default changes. If both comparisons pass,
every exact entry is identical on all three systems. The exit-code contract of `--compare` is unchanged.

## Check names

The determinism check is renamed `Cross-platform determinism (Ubuntu, Windows and macOS)`. CI.md records that no branch
protection rule has been configured; the recommended required checks are updated to the new names.

## Regression test

`tests/test_ci_workflow.py` reads the workflow as text (no YAML library is a test dependency) and asserts the macOS
matrix entries, the full test command and skip check, the macOS comparison with `pipefail`, the macOS distribution job,
the absence of `continue-on-error` and the single Python version. A mutation check during development removed each of
these parts in turn; each removal failed the test.

## Failure handling

If a macOS job fails: reproduce from the job log, identify the root cause, fix narrowly with a regression test, or
document it as a platform limitation in CI.md and the roadmap. Determinism assertions are never relaxed.
