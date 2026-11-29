# Requirements: shapein3d.parts, part 1 (design file and build)

Read a design file and build each part as one closed solid mesh, from simple building blocks,
deterministically. New code only in `packages/shapein3d-sdk/src/shapein3d/parts/`; existing modules unchanged;
only the functions listed in `.kiro/steering/sdk-building-blocks.md`.

1. **Design file.** `design.json` is validated with Pydantic models; all lengths in mm. Fields: `name`,
   optional `printer` (`bed`, `nozzle`), `components` (box or cylinder, with `at`, `yaw`, `source`), `parts`
   (`name`, `features`), optional `joins` and `rules` (read and kept, not used by the build).
2. **Position convention.** `at` is the centre of a block's footprint at its bottom face; `yaw` (degrees,
   default 0) turns the block about the vertical axis through `at`; Z up; the bed is z = 0.
3. **Blocks.** Joins: box, cylinder, tube, shell (open top, floor and walls of thickness `wall`), arm,
   standoff. Cuts: hole (axis z, x or y; for x and y, `at` is the centre of the start face), slot (stadium),
   cutout. Any block may `repeat` by `step` or `around` a centre (each copy turned).
4. **Building.** Part = union of joins minus union of cuts, through the mesh engine. Round blocks are 64-gons
   with vertices on r / cos(pi/64). A join resting on another join of the same part starts 0.001 mm lower
   (top unchanged); a cut ending exactly at a surface extends 0.01 mm beyond it. Components are plain
   boxes or cylinders (same 64-gon rule), for checking only. The same design gives byte-identical meshes.
5. **Result.** `build_design(design) -> BuildResult` with `parts`, `components` and `problems` (code, path in
   the design, plain words). Problems: unknown block, missing or non-positive size, a cut that touches no
   join, a part that ends up empty or not closed. A part with problems is not returned as built.
6. **Exports.** `load_design(path or dict)`, `build_design(design)`, `BLOCKS` (blocks, fields, one-line
   descriptions, for the later `blocks` command).
7. **Tests (offline).** Each block alone: closed mesh, expected bounding box within 0.01 mm; repeat by step
   and around; shell pocket size; hole through a box (closed, through, volume); box on box without
   self-intersection; determinism; every problem case. The SDK suite, ruff and `scripts/check_types.py` keep
   passing with no new type errors.
