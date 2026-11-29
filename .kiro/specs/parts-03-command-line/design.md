# Design: shapein3d.parts, part 3

## Modules

| File | Holds |
|---|---|
| `parts/__main__.py` | `python -m shapein3d.parts`: calls `main()` only when run as the main module, so importing it (as `test_local_first.py` does with every module) runs nothing. |
| `parts/_cli.py` | `main(argv)`, the argparse commands `blocks` and `check`, the text and JSON of `blocks`, the one-line errors and the file writes. Its docstring gives the commands and exit codes. |
| `parts/_report.py` | `report_lines` and `finding_line` (the lines of `report.txt`), `export_pack` (the STL exports) and `report_json`. |
| `parts/_preview.py` | `preview_html`: the page, with the import map, the styles, the module script and the meshes as data. |

The public API is unchanged: the command line is a command, not new names in `shapein3d.parts.__all__`.

## Decisions

- **Import rule.** `parts` imports `{"contracts", "geometry", "verification", "exporters"}`. The exporters test
  states that only `workflows` and `parts` may import `exporters`, as the verification test does for verification.
- **What "invalid" means (exit 2).** The folder is missing or not a folder, it has no `design.json`, or
  `load_design` raises `DesignError` (unreadable, not JSON, or a value the models reject). A design that loads but
  cannot be built (a cut that touches nothing, no mesh engine) is a `build` finding of `check_design`, so it is a
  failing design: exit 1 with a report. An output that cannot be written or removed also exits with 2.
- **One-line errors.** `error: ` and the reason on stderr, nothing on stdout, even with `--json`. An invalid design
  lists up to 5 problems with their design paths, then "and n more", on that one line. Line breaks in any text are
  folded into spaces, so a path or a message cannot split the line.
- **Report lines.** `<rule>: <message>`, then `(measured <m> <unit>, required at least|at most <r> <unit>)` when the
  finding has values. A finding is a failure, so a measured value above the required one makes the requirement a
  maximum and one below it a minimum; this needs no table of rules that could fall out of date. With no measured
  value (`hole_edge`) the line says "required 0.05 mm". The first line keeps the literal form
  `FAILS: <n> findings`, also for one finding.
- **STL files.** Every built part merged with `merge_meshes` (not a union) and exported as binary STL with
  `export_mesh`, which reads the bytes back and compares them. `part.stl` uses the default (strict) options;
  `part_NOT_OK.stl` allows degenerate faces, so a failing part can still be inspected. An export that fails is a
  finding of rule `export`, so a design passes only if `part.stl` was written. With no part built, neither file is
  written and both are removed, so no STL from an earlier run is left beside a failing report.
- **Order of writes.** Each file goes to `.<name>.<pid>.tmp` in the folder and is moved into place with
  `os.replace`. `report.txt` is removed first and written last, so it exists only when the STL and the page of the
  same run were written.
- **Preview page.** three.js 0.160.0 from `https://cdn.jsdelivr.net/npm/three@0.160.0/` through an import map
  (`three` and `three/addons/`). Each part and component is binary STL in base64 in a
  `<script type="application/json">` element (with `<`, `>` and `&` escaped), decoded with `atob` and parsed with
  `STLLoader.parse`, so the page makes no request for data and works from `file://`. The camera's up is +Z, set
  before `OrbitControls` is created (it orbits about `camera.up`); the hemisphere light is turned to +Z; the
  `GridHelper` is turned onto the bed (z = 0), centred on the origin, in 10 mm squares. Parts use 8 non-green
  colours in design order; components are `#22c55e` at opacity 0.3 without depth writes. The panel shows the
  report's first line, the design's name, the size of the part (or of all parts as placed) and each part's size,
  a part that was not built, and the components. The page renders on demand (on orbit, zoom and resize). Names are
  HTML-escaped; there is no timestamp, so the same design gives the same page.
- **three.js API.** The `STLLoader` and `OrbitControls` code of the `r160` tag (npm 0.160.0), the `webgl_loader_stl`
  example and the `HemisphereLight` and `GridHelper` sources were read before writing the page.
- **Determinism.** Outputs hold no time, path or process value: the same design gives byte-identical files.

## Known limits

- The page needs a connection to cdn.jsdelivr.net for three.js; without one, the panel (report line and sizes) still
  shows and says why the 3D view is missing. The import map has no integrity hashes (browser support is recent).
- Part sizes are bounding boxes of the meshes as placed in the design, in mm, rounded to 0.01 mm in the text.
