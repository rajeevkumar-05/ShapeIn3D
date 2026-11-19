# Requirements: M018 Public API documentation and developer onboarding

## Context

M017 inventoried the public API (409 names in 19 packages, `tests/fixtures/public_api.json`) and generated a one-line
summary per name (`docs/sdk/PUBLIC_API.md`). Its audit found 74 exported names that the SDK README never mentions.
The SDK README is a 2,800-line module reference; there were no task-oriented guides and `docs/sdk/` held only the
generated page. M018 makes the public API discoverable and the first steps short, without changing the API.

Branch: `feat/m018-api-docs-onboarding`, stacked on `feat/m017-sdk-release-readiness` (de3f55d), because M018 extends
M017's generator and snapshot and M017 has no pull request yet. M016 (PR #25) and M017 are not modified.

## Requirements

1. **Reference.** WHEN the reference is generated THEN every inventoried name SHALL have an entry with its import
   path, kind, defining module, signature (functions and classes with a constructor of their own), the docstring as
   written in the source, enum members, public methods and properties, base classes, the public names in its
   signature, and links to the guide of its category and to the guides and examples that import it.
2. **No invention.** The reference SHALL contain only what the source states. A name without a docstring SHALL be
   shown as such; the set of such names SHALL be a reviewed list in a test (it is empty).
3. **Determinism.** Generation SHALL be deterministic and stably ordered, SHALL contain no memory address, and SHALL
   stop with a clear message for a name that cannot be resolved or an anchor collision. `public_api.py --check` SHALL
   fail when any generated page or the snapshot is stale, and the M017 snapshot regression SHALL keep working.
4. **Categories.** Every name SHALL belong to exactly one documented category, each linked to a guide or, where no
   guide exists, to the README section that documents it.
5. **Guides.** Six guides SHALL exist under `docs/sdk/guides/`: geometry, transformations, assemblies, verification
   (including clearance and interference decisions), exporting, error handling. Every Python block SHALL run with
   the base installation and use public imports only.
6. **Examples.** Examples SHALL exist for basic geometry, transformations, assembly, clearance and interference,
   export and an end-to-end flow (reusing the M017 Quickstart). Each SHALL be run by a test, listed in
   `docs/sdk/examples.md` with the extra it needs, and use public imports only.
7. **Documentation checks.** Tests SHALL verify: guide code runs; imports in READMEs, guides and examples are public;
   relative links and `#anchors` resolve (GitHub's heading anchors); the reference has one entry per inventoried
   name; every `shapein3d-sdk[extra]` mentioned exists; the README Quickstart equals the example (M017 test, kept).
8. **Onboarding.** The root and SDK READMEs SHALL lead from installation and the Quickstart to the documentation
   index, guides, examples and reference, and SHALL not claim anything the code does not do.
9. **Scope.** No public name, signature, serialized output, pinned determinism value or runtime behaviour SHALL
   change; no dependency SHALL be added; the 74 names SHALL NOT receive 74 hand-written README paragraphs.
10. **Tracking.** The roadmap and this specification SHALL record the categories, how many of the 74 names are
    explained beyond the reference, the examples executed and the remaining gaps, and SHALL NOT claim complete
    guide coverage.
