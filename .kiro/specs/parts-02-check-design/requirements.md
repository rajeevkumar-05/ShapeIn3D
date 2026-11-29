# Requirements: shapein3d.parts, part 2 (design checks)

Check a built design against every printing and fit rule, and say plainly what is wrong. New code only in
`packages/shapein3d-sdk/src/shapein3d/parts/`; existing modules unchanged; only the functions listed in
`.kiro/steering/sdk-building-blocks.md` and the builder of `parts-01-build-design`.

0. **Import rule (owner decision).** `parts` may import `verification` (and the executor if needed);
   `tests/test_import_boundaries.py` allows it for `parts` only.
1. **Result.** `check_design(design) -> CheckReport`: `ok` (True only with no findings), `findings` (each: rule,
   parts or components involved, plain-words message, measured value, required value, unit) and the build result.
   A check that cannot decide is itself a finding ("could not verify ..."), so nothing passes silently.
2. **Rules** (always on, except where a field is needed):
   1. `sound_mesh`: every part is closed and has no self-intersections.
   2. `fits_bed` (with `printer`): each part's bounding box fits the bed, also turned 90 degrees.
   3. `flat_base`: flat bottom faces at the lowest z cover at least 10% of the footprint (bounding box l x w).
   4. `overhang`: faces facing down more steeply than 45 degrees from vertical, more than 0.2 mm above the lowest
      z, over 4 mm2 per region, need support; ceilings of holes up to 10 mm across bridge.
   5. `min_wall`: minimum max(0.8, 2 x nozzle) mm (0.8 without a printer). (a) Each block's own thin size.
      (b) Walls made by cuts, probed from points on each cut's faces (5 x 5 per box face, 20 x 5 around a hole)
      along the outward normal and binary-searched to 0.01 mm; one finding per cut with its thinnest wall and
      where; a hole down the axis of a standoff or tube of the same part is skipped.
   6. `hole_edge`: at least 0.05 mm of material all around every hole and slot.
   7. `no_collision`: no component intersects or is inside a part; touching is fine; an intersecting or
      undecided result is retried with the component 0.001 mm smaller on every side; each piece of a part is
      checked on its own; round components are 64-gons drawn around their circle.
   8. `joins`: the parts touch (within 0.001 mm, same shrink retry), do not overlap, and with `"by": "screws"` at
      least `screws` vertical holes line up (same x, y within 0.05 mm).
   9. `strength`: 6 x force x length / (width x height^2) <= the allowed stress for every arm; a design with arms
      and no strength rule gets the finding "add a strength rule: ...".
3. **Exports.** `check_design`, `RULES` (rules, fields, one-line descriptions, for the `blocks` command).
4. **Tests (offline).** For each rule a design that passes and one that fails for exactly that reason, including
   the pen holder, phone case, box with lid and wall hook. The SDK suite, ruff and `scripts/check_types.py` keep
   passing.
