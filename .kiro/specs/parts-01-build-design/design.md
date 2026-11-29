# Design: shapein3d.parts, part 1

## Modules

| File | Holds |
|---|---|
| `parts/__init__.py` | The format, conventions and the public names: `load_design`, `build_design`, `BLOCKS`, `BlockInfo`, `BlockField`, `BuildResult`, `Design`, `DesignError`, `Problem`, `ProblemCode`. |
| `parts/_problems.py` | `ProblemCode` (stable values), `Problem` (code, path, text), `DesignError`. |
| `parts/_design.py` | The Pydantic models (on `ContractModel`: frozen, extra fields rejected, strict numbers), `load_design`, `cross_check` (repeated names, joins naming unknown parts) and the translation of validation errors into problems with design paths such as `parts[0].features[2].diameter`. |
| `parts/_blocks.py` | `BLOCKS`, derived from the block models, so it cannot drift from what is accepted. |
| `parts/_build.py` | `build_design`, `BuildResult`, and the build procedure. |

## Decisions

- **Direct mesh route, not the IR route.** `test_import_boundaries.py` reserves the executor and verification
  for `workflows` ("Only the generation workflow joins the finished stages"). The IR route would need the
  executor, so `parts` uses the direct route from the building-blocks map (`tessellate_box`,
  `tessellate_cylinder`, `apply_mesh_transform` with `DeterministicTransformKernel`, `apply_mesh_boolean` with
  `TrimeshManifoldKernel`) and the geometry checks (`analyze_interference`, `analyze_integrity`). Its import
  rule is `{"contracts", "geometry"}`. The later check and export work needs verification and exporters, so
  the owner must decide on that rule before then.
- **Round blocks.** `tessellate_cylinder` on radius `r / cos(pi/64)` (the constant is pinned and tested against
  a 60-digit computation), turned half a side (pi/64), so flat sides touch the circle on the x and y axes and the
  bounding box is exactly the diameter.
- **Exact tops.** A block is built in its block frame with its top at `h` exactly; a resting join grows downward.
- **Coplanar rules, from the meshes.** A join rests on another when an upward face of that join's mesh lies in
  the plane of its bottom and overlaps its footprint. A cut is extended at its start (or end) when a face of
  the united joins lies in that plane, faces away from the cut (or along it) and overlaps its footprint. This
  covers shell floors, inner walls and tube ends without special cases, and ignores faces inside the union.
- **Cut touches no join.** `analyze_interference(joins, cut)`: interfering is fine; separate or touching is a
  problem; indeterminate (for example joins in several pieces) is decided by intersecting the two, never
  treated as separate.
- **No angle from atan2.** An arm's rotation is built from its direction (cos = dx / length), so no C-library
  angle function enters the geometry; yaw and repeat turns use `Transform3D.from_axis_angle`.
- **Engine on demand.** The Boolean kernel is created at the first Boolean; a part of one box needs none. A
  missing engine is the problem `engine_unavailable`; an engine failure is `build_failed`.
- **Per-part results.** As the requirements say, a part with problems is left out while the others are
  returned; `BuildResult.ok` is true only with no problem at all.
- **Limits at the trust boundary.** Lengths and coordinates at most 10 m, yaw within 360 degrees, repeat
  count at most 100, 200 features per part, 50 parts, 200 components, design files at most 1 MB; JSON with
  repeated keys, NaN or Infinity is rejected.

## Repository registrations (required for any new SDK package)

- `tests/test_import_boundaries.py`: `"parts": frozenset({"contracts", "geometry"})`.
- `scripts/public_api.py`: `"shapein3d.parts": "generation"` documentation category; then
  `scripts/public_api.py --write` (snapshot `tests/fixtures/public_api.json`, `docs/sdk/PUBLIC_API.md`,
  `docs/sdk/reference/shapein3d.parts.md`).
