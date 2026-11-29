# Requirements: shapein3d.parts, part 3 (command line: blocks and check)

Run the parts module from the command line: `python -m shapein3d.parts <command>`. New code only in
`packages/shapein3d-sdk/src/shapein3d/parts/`; existing modules unchanged; only the functions listed in
`.kiro/steering/sdk-building-blocks.md`, the builder of `parts-01-build-design` and the checks of
`parts-02-check-design`. Follow `.kiro/steering/sdk-conventions.md`.

0. **Import rule (owner decision).** `parts` may import `exporters` for the STL export;
   `tests/test_import_boundaries.py` allows it for `parts` only.
1. **`blocks`.** Prints every block and every rule with its fields and one-line description, generated from
   `BLOCKS` and `RULES` (so it can never go out of date). `--json` prints the same as JSON.
2. **`check <folder>`.** Reads `<folder>/design.json`, runs `check_design`, and writes:
   1. `report.txt`: first line `PASSES EVERY CHECK` or `FAILS: <n> findings`, then each finding on its own line in
      plain words with measured and required values.
   2. `part.stl` when it passes, `part_NOT_OK.stl` when it was built but fails (all parts merged; exported with the
      existing STL exporter). The other one is removed if present.
   3. `preview.html`: one self-contained page using three.js 0.160.0 from cdn.jsdelivr.net (`STLLoader` and
      `OrbitControls` from its `examples/jsm` addons via an import map). It shows each part in its own colour and
      each component as a see-through green shape, with orbit and zoom, the part's size in mm, and the report's
      first line. It embeds the meshes as data, so it opens by double-click with no server.
   4. Exit code 0 when it passes, 1 when it fails, 2 when the folder or design is missing or invalid (one-line
      message, never a traceback). `--json` prints the report as JSON as well.
3. **Tests (offline).** `blocks` lists every block and rule; `check` on a passing and a failing pack folder (made in
   a temporary directory from the everyday designs of the parts-rules tests) writes the right files and exit codes;
   a missing folder and a broken `design.json` give exit 2 and one line. The SDK suite, ruff and
   `scripts/check_types.py` keep passing.
