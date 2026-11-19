# M017: SDK release readiness and developer experience

Status: **implemented on `feat/m017-sdk-release-readiness`; verified locally; PR and CI pending.** Not merged, not
released.

## Problem statement

Audit of `main` at 1a18b60:

- The version was written twice (`pyproject.toml` and `shapein3d/__init__.py`) with nothing keeping them equal.
- The package description ("Reusable AI-powered 3D design SDK") and the SDK README's first sentence ("AI-assisted 3D
  design") contradicted ADR-003: AI is optional, the core is local geometry.
- No project URLs; no authors; the repository `LICENSE` is empty (no licence chosen; LICENCE_PROVENANCE_AUDIT).
- Inventory tests existed for 6 of 19 public packages; there was no stability policy and no list of public names
  (74 of 364 top-level exported names are not mentioned in the README).
- No Quickstart: a new developer had to find a starting point among 25 reference sections.
- The distribution check installed the wheel and ran smoke checks, but never ran user-facing example code from the
  installed package, never compared installed metadata with `__version__`, and never built or inspected the sdist
  (which `python -m build` produces and which carries 320 files including tests and scripts).
- No release process document.

## Goals and non-goals

Goals: one version source; accurate metadata; an enforced public API inventory and a written stability policy; a
copy-paste Quickstart that is tested in every CI test job and against the installed wheel; sdist verification; a
release checklist with the open blockers. Non-goals: new geometry, API changes, choosing a licence, naming authors,
publishing, new CI jobs, Python versions other than 3.12.

## Requirements

1. `pyproject.toml` SHALL take the version from `__version__` (`dynamic = ["version"]`); a test SHALL fail if they can
   diverge or if a 0.x version claims more than alpha status.
2. Metadata SHALL describe the SDK accurately, list the project URLs, keep base dependencies to Pydantic and idna and
   extras to the optional libraries, and SHALL declare no licence while `LICENSE` is empty.
3. A snapshot of every public package's `__all__` SHALL be committed; a test SHALL fail on a removed name and on an
   unrecorded addition; a generated reference page SHALL list every name and stay current.
4. The SDK README SHALL begin with a Quickstart whose code is exactly `examples/quickstart/quickstart.py`, using only
   the base installation, covering a primitive, a transform, verification, an assembly check and export; a test SHALL
   run it and compare its output with the README.
5. `verify_distribution.py` SHALL, in a fresh environment with the built wheel, check that `shapein3d` comes from that
   environment's `site-packages` and that the installed metadata version equals `__version__`, run the Quickstart with
   `python -I` outside the source tree, and build and inspect the sdist and check that a wheel built from it has the
   same files.
6. These checks SHALL run in the existing CI jobs (test jobs and distribution jobs), without new jobs.
7. `docs/development/RELEASING.md` SHALL document the version source, the stability policy, the release checklist and
   the open blockers, and SHALL state that no release has been made.
