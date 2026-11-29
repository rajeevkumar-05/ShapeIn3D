# Versioning, API stability and releases

Status: **no release has been made.** The SDK (`shapein3d-sdk`, version 0.1.0) is not published on PyPI and has no
tagged release. This document is the process for when one is made (M017). It does not authorize a release.

## Version

- The version has one source: `__version__` in `packages/shapein3d-sdk/src/shapein3d/__init__.py`. `pyproject.toml`
  declares `dynamic = ["version"]` and Hatch reads it from there (`[tool.hatch.version]`), so the wheel, the sdist
  and `shapein3d.__version__` cannot disagree. `tests/test_package_metadata.py` checks this, and the distribution
  check compares the installed metadata version with `shapein3d.__version__` in a fresh environment.
- Versions follow [PEP 440](https://peps.python.org/pep-0440/) and, in spirit, semantic versioning: `MAJOR.MINOR.PATCH`,
  with `aN`, `bN`, `rcN` or `.devN` for pre-releases.
- While the major version is 0 the SDK is **alpha** (classifier `Development Status :: 3 - Alpha`): APIs can still
  change, but only as described below. `tests/test_package_metadata.py` fails if a 0.x version claims a stable status.

## Public API and stability

- The public API is the `__all__` of every public package (a package under `shapein3d` with no name part starting
  with `_`). Everything else, including every `_`-prefixed module and name, is internal.
  [docs/sdk/PUBLIC_API.md](../sdk/PUBLIC_API.md) lists every public name by category and by package, and
  `docs/sdk/reference/` has one page per package with each name's import, signature, docstring, members and
  related names. Both are generated from the source.
- `packages/shapein3d-sdk/tests/fixtures/public_api.json` is the reviewed snapshot. `tests/test_public_api.py` fails
  when a public name disappears, and when a name appears without the snapshot being updated. After a deliberate
  addition, run `python scripts/public_api.py --write` (from `packages/shapein3d-sdk`) and commit the snapshot and
  the regenerated pages. A docstring change also regenerates the pages, and `--check` fails until they are
  committed. `tests/test_docs.py` checks that the guides run, that documentation imports only public names, that
  links resolve, and that every public name has a description in the source.
- Within 0.x: adding names, optional parameters with defaults and optional model fields (serialized output unchanged
  when unset, as M014-T02 did) is a MINOR change. Removing or renaming a public name, changing a signature
  incompatibly, or changing a pinned determinism value or serialized output is a breaking change: it needs an explicit
  owner decision, a MINOR version bump while in 0.x, and a note in the release notes. From 1.0, breaking changes need
  a MAJOR bump.
- Stable identifiers (enum values such as `CheckCode`, `InterferenceReason`, failure codes) are part of the API.

## Release checklist

1. Resolve the release blockers below.
2. On a branch from `main`: set `__version__`, run `python scripts/public_api.py --write` (the reference page records
   the version), and write the release notes (new names from the snapshot diff, behaviour changes, limitations).
3. The pull request's CI must pass every job, including the distribution jobs, which build the wheel and the sdist,
   install the wheel into fresh environments outside the source tree, run the smoke checks and the
   [Quickstart](../../packages/shapein3d-sdk/README.md#quickstart) against the installed package, and check that a
   wheel built from the sdist has exactly the same files.
4. After the merge, tag the merge commit `vX.Y.Z` and build the wheel and sdist from the tag
   (`python -m build packages/shapein3d-sdk`).
5. Publishing to PyPI is a separate, explicit owner action (trusted publishing or a scoped token); nothing in this
   repository uploads a package.

## Release blockers (open)

- **Authors and maintainers** are not declared in `pyproject.toml`; only the owner can name them.
- **Package name on PyPI** (`shapein3d-sdk`) has not been checked for availability or reserved.

## Release blockers (closed)

- **Licence.** The project is licensed under the Apache License 2.0 (commit `f2cceee`). The repository's `LICENSE`
  holds the licence text and `NOTICE` the copyright notice; `packages/shapein3d-sdk` holds copies of both, so the
  wheel and the sdist include them. `pyproject.toml` declares `license = "Apache-2.0"`, and
  `tests/test_package_metadata.py` checks it against `LICENSE`.

## Platform evidence (verified)

- **macOS (M016).** PR #25 was squash-merged into `main` as `2c1174e` on 19 November 2026. GitHub Actions run
  44537218242 on the PR head `53d0ba2` passed all 13 jobs, including `Tests (macOS, base)`, `Tests (macOS, full)`,
  `Distribution (macOS)` and `Cross-platform determinism (Ubuntu, Windows and macOS)`, as well as every Ubuntu and
  Windows test and distribution job and lint and type check.
- **Covered:** Python 3.12 on Ubuntu x64, Windows x64 and macOS on Apple Silicon (arm64, `macos-latest`).
- **Not covered:** other Python versions, Intel macOS, and Linux or Windows on ARM. The separate `images`
  configuration is not run on macOS (`full` installs Pillow too).
