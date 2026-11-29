---
inclusion: manual
---

Existing SDK modules are frozen. These conventions apply to new code in shapein3d.parts.

# ShapeIn3D SDK conventions

These rules apply to new code in `shapein3d.parts`.

## Local-first (ADR-003)

- The core never requires a paid AI API, an API key, a cloud account or a network connection. Providers are
  optional, passed explicitly, and live behind their own extra.
- Never `eval`, `exec` or dynamically import anything derived from user input. The instruction parser
  interprets a fixed vocabulary and reports everything else as a structured diagnostic.
- `tests/test_local_first.py` must keep passing in the base installation, with no optional engine.

## Geometry conventions

- One coordinate convention: `shapein3d_rh_z_up_v1`, right-handed, +X right, +Y forward, +Z up.
- Millimetres by default; units are never converted silently (exact factors, rounded once). Angles in radians.
- Spatial composition (ADR-004) relates axis-aligned bounding boxes of executed meshes. Do not describe it
  as surface contact, collision detection, physics or design interpretation.
- Assembly interference (ADR-005) is exact on the stored coordinates and has no tolerance. Triangles of two
  meshes are compared as independent meshes (`shared=0`). An incomplete analysis is `indeterminate` (or a
  confirmed `intersecting`), never `separate`. It does not measure clearance, avoid collisions or simulate
  physics.

## Compatibility and determinism

- IR changes are additive within `IR_VERSION` 1: a document that compiled before must compile to the same
  plan digest (`tests/test_compiler_compatibility.py`).
- Exact results are pinned in `tests/test_cross_platform_determinism.py`. A changed pinned value is a bug
  to investigate, never a value to update to make a test pass.
- Expected failures are returned as structured diagnostics, not raised; there are no partial results.

## Quality gates (run from `packages/shapein3d-sdk`)

```text
python -W error::DeprecationWarning -m pytest -q -p no:cacheprovider
python -m ruff check --config pyproject.toml . ../../examples
python scripts/check_types.py
python -W error -m compileall -q src tests scripts benchmarks ../../examples
python -W error scripts/determinism_report.py
git diff --check
```

Run the suite in the base, `images` and full (`images,geometry-mesh`) configurations when a change can
affect optional dependencies (see `docs/development/CI.md`). Do not remove, skip or weaken tests.
