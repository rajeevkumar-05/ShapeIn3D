# Real-world modelling workflows

Three complete engineering workflows built only from the public SDK and the base installation
(`pip install packages/shapein3d-sdk`: no extra, no network, no account). Each one starts from a stated engineering
problem and named design parameters, builds and positions the parts, checks them as parts and as an assembly,
deliberately breaks the design to show how a failure is detected and handled, exports the parts, and validates every
written file independently of the exporter. The scripts are in
[`examples/real-world-workflows/`](../../examples/real-world-workflows), and
`packages/shapein3d-sdk/tests/test_real_world_workflows.py` tests each of them end to end.

| Workflow | Engineering problem | Parts | Main checks | Deliberate error detected | Exports |
|---|---|---|---|---|---|
| [A. Electronics mounting](#a-electronics-mounting) | A circuit board on four standoffs on a base plate, three tall components, a cover | 10 (boxes, tubes, a cylinder; one part rotated) | dimensions, only the designed contacts touch, keep-out clearances | a capacitor too tall for the cover (interference); a cover set too low (clearance) | STL, OBJ, PLY, GLB per part |
| [B. Panel enclosure](#b-panel-enclosure) | A box built from six 3 mm panels around a battery pack and a terminal block | 8 boxes | each panel against its cut list (extents and volume), the outer envelope, seams, 5 mm internal clearance | a 130 mm pack instead of 110 mm collides with the terminal block | STL cut list; merged GLB and PLY; STEP refused |
| [C. Shelf frame](#c-shelf-frame) | A frame on a plinth: four posts, two shelves, a top board, written as placement relationships | 8 boxes | reproducible plan, board dimensions, assembly interference in the workflow, clear height between shelves | shelves 10 mm too long: the workflow stops and writes no file | STL through application sinks |

What these workflows do **not** do: they are geometric fit checks of the stored, tessellated geometry. None of them
is a tolerance stack-up, structural, thermal, electrical, sealing or manufacturability analysis, and nothing here
certifies a design.

## Running them

From the repository root, after installing the SDK:

```bash
python examples/real-world-workflows/electronics_mounting.py   # writes electronics-mounting-out/
python examples/real-world-workflows/panel_enclosure.py        # writes panel-enclosure-out/
python examples/real-world-workflows/shelf_frame.py            # writes shelf-frame-out/
```

Each script takes an optional output directory and exits with status 0 only when the nominal design verifies, its
exported files validate, **and** the deliberate error is detected. A run takes one to three seconds on the machine listed under
[Performance baseline](#performance-baseline).

## Techniques shared by the three workflows

**Positioning by faces.** The SDK's primitives are centred on the origin. Interference and clearance are exact on
the stored float coordinates, with no tolerance ([ADR-005](../architecture/ADR-005-assembly-interference-verification.md)),
so two parts designed to touch must store the *same float* on the shared face: `14.8 + (-0.8)` is not guaranteed to
equal `14.0`. The helpers in [`_workflow_tools.py`](../../examples/real-world-workflows/_workflow_tools.py)
(`box_between`, `tube_standing`, `cylinder_standing`, `seated`) take the topology of an SDK primitive and put its
extreme faces exactly at the coordinates of the drawing; heights are accumulated once and reused. Workflow C gets the
same exactness from the compiler, which computes placements in rational arithmetic and rounds once.

**Designed contacts.** `verify_assembly` reports touching pairs as warnings. The workflows compare the set of
touching pairs with the contacts the design intends (a standoff on the plate, a wall on the floor), so an unexpected
contact fails just like an interference, and a missing one (a part floating a float step above its seat) fails too.

**Clearance rules on chosen pairs.** Interference is checked for every pair. Clearances are rules between specific
parts (components and the cover, contents and walls), so they are checked with `AssemblySpec(pairs=..., clearance=...)`
and per-pair `ClearanceOverride` values, in exact decimal millimetres.

**Independent export validation.** For every file: it exists and is non-empty; its size and SHA-256 equal what the
exporter reported; STL, OBJ and PLY are parsed back with `read_mesh` (face count equal, bounds equal exactly, or within
float32 precision for binary STL); GLB is parsed as a glTF 2.0 container with the standard library (magic, version,
length, JSON chunk, index count, position bounds converted back from metres). A truncated or wrong file is rejected,
which the tests check. The SDK's own read-back (`ExportResult.verified`) is reported too, but a workflow does not
rely on it alone.

**Failures are data.** Every check returns a report; nothing raises for a failed design. The scripts list what
failed (pair, kind, required and measured clearance), do not export a failing design, and use `MeshExportError` and
the files' own checks for export problems.

## A. Electronics mounting

Script: [`electronics_mounting.py`](../../examples/real-world-workflows/electronics_mounting.py).

**Problem.** A 100 x 70 mm control board (FR-4, 1.6 mm) is mounted on four M3 standoffs on a 120 x 90 x 4 mm
aluminium base plate. An electrolytic capacitor (10 mm diameter, 16 mm tall), a 30 x 30 x 20 mm heatsink and a
20 x 10 x 12 mm connector stand on the board; the connector is modelled along X and turned a quarter turn to face the
board edge. A 3 mm cover sits 24 mm above the board. The layout must have no interpenetration, only the mounting
contacts, 2 mm between components, 3 mm from any component to the cover, and the board and plate at their drawing
dimensions (+-0.05 mm).

**Modelling assumptions.** Standoffs are round tubes (outer 6 mm, bore 2.5 mm, the M3 tap drill) rather than
hexagonal; screws and the board's mounting holes are not modelled (a hole needs a mesh Boolean: the optional
`geometry-mesh` extra); the cover's height is set by the enclosure and the cover is not attached here; round parts
are tessellated with 32 segments, so they lie slightly inside the ideal cylinder (`segments` changes this).

| Part | Primitive | Position |
|---|---|---|
| `base_plate` | box | x 0..120, y 0..90, z 0..4 |
| `standoff_1`..`_4` | tube (r 3, bore r 1.25) | under the board's holes, 4 mm in from its edges, z 4..14 |
| `board` | box | centred on the plate, z 14..15.6 |
| `capacitor_c1` | cylinder (r 5) | on the board, z 15.6..31.6 |
| `heatsink_u1` | box | on the board, z 15.6..35.6 |
| `connector_j1` | box, turned 90 degrees about Z | on the board, 4 mm from its right edge |
| `cover` | box | z 39.6..42.6 |

**SDK APIs.** `tessellate_box`, `tessellate_tube`, `tessellate_cylinder` and `TessellationSettings` (through the
helpers), `Transform3D.from_axis_angle`, `apply_mesh_transform` with `DeterministicTransformKernel`, `values_close`,
`verify_mesh` with `VerificationSpec`, `ScalarConstraint` and `Tolerance`, `verify_assembly` with `AssemblySpec`,
`ClearanceRequirement` and `ClearanceOverride`, `export_mesh`, `read_mesh`, `unit_factor`.

**Verification.** The connector's footprint after the turn is 10 x 20 mm (to within `1e-9` mm). Every part passes the
14 integrity checks; board and plate pass their extents. Of the 45 pairs, exactly the 11 designed contacts touch
(plate-standoffs, standoffs-board, board-components) and the other 34 are separate. The six keep-out pairs satisfy
their clearances; the smallest distance is 4 mm (heatsink to cover, 3 mm required), measured exactly
(squared distance 16/1).

**Deliberate errors.** A 25 mm capacitor reaches 1 mm into the cover: `capacitor_c1 / cover` is `intersecting` and
its clearance is violated. A cover set 22 mm above the board does not touch anything, but the heatsink is 2.000 mm
from it where 3 mm is required: a clearance violation without interference. Neither variant is exported.

**Expected output** (the output directory is the argument):

```text
connector after a quarter turn: 10 x 20 mm footprint (expected 10 x 20)
nominal design: 10 parts, 45 pairs: 11 designed contacts touching, others separate; smallest keep-out distance 4.000 mm; outcome verified
exported 40 files to out/parts, every one read back and checked:
  STL: 10 files, 61440 bytes; each read back with read_mesh, face count and bounds match
  OBJ: 10 files, 37787 bytes; each read back with read_mesh, face count and bounds match
  PLY: 10 files, 32632 bytes; each read back with read_mesh, face count and bounds match
  GLB: 10 files, 30064 bytes; each glTF container parsed, face count and bounds match
variant 'capacitor too tall (25 mm can)': FAILED, not exported
  interference capacitor_c1 / cover: intersecting
  clearance capacitor_c1 / cover: violated (required 3 mm; the parts interfere)
variant 'cover set too low (22 mm above the board)': FAILED, not exported
  clearance cover / heatsink_u1: violated (required 3 mm; measured 2.000 mm)
```

![Workflow A, front view](images/real-world-workflows/electronics-mounting-front.svg)

![Workflow A, top view without the cover](images/real-world-workflows/electronics-mounting-top.svg)

![Workflow A variant: the 25 mm capacitor reaches into the cover](images/real-world-workflows/electronics-mounting-tall-capacitor-front.svg)

**Limitations.** No holes, screws or threads; the standoff bore is geometry only; clearance is between tessellated
surfaces; no tolerance stack-up (every part is at its nominal size).

## B. Panel enclosure

Script: [`panel_enclosure.py`](../../examples/real-world-workflows/panel_enclosure.py).

**Problem.** A 160 x 110 x 70 mm enclosure assembled from six 3 mm panels, like a laser-cut acrylic or sheet-metal
box: the walls stand on the floor, the lid rests on the walls, and the left and right walls fit between the front and
back walls. Inside, a 110 x 70 x 40 mm battery pack rests on the floor and a 15 x 40 x 20 mm terminal block is mounted
on the left wall. Requirements: every panel matches its cut-list size (+-0.1 mm) and volume; the outer envelope is
160 x 110 x 70 mm; the panels meet at the 12 seams and nowhere else; the pack and the block keep 5 mm from each other
and from every panel they are not mounted on.

**Modelling assumptions.** Butt joints, no fasteners, tabs, cut-outs, cable glands or vents (cut-outs need a mesh
Boolean); the pack and the block are their bounding boxes.

| Part | Size (X x Y x Z, mm) |
|---|---|
| `floor`, `lid` | 160 x 110 x 3 |
| `wall_front`, `wall_back` | 160 x 3 x 64 |
| `wall_left`, `wall_right` | 3 x 104 x 64 |
| `battery_pack` | 110 x 70 x 40, centred on the floor |
| `terminal_block` | 15 x 40 x 20, on the left wall, 17 mm above the floor |

**SDK APIs.** `tessellate_box` (through `box_between`), `verify_mesh` (extents and volume per panel),
`merge_meshes` and `dimension_checks` (the envelope of the merged panels), `verify_assembly` with `AssemblySpec` and
`ClearanceRequirement`, `CheckCode`, `export_mesh` (including the refused `ExportFormat.STEP`), `read_mesh`.

**Verification.** All six panels pass integrity, extents and volume; their measured volumes add up to
206,976 mm^3 (207.0 cm^3), the cut-list value. The envelope checks pass. Exactly the 12 seams and the 2 seats touch.
The smallest internal clearance is 7 mm (terminal block to pack, 5 mm required).

**Deliberate error.** A 130 mm pack is centred on the floor: it collides with the terminal block (`intersecting`),
and the clearance for that pair is violated. Nothing is exported.

**Expected output:**

```text
panel material: 207.0 cm^3 from the measured panel volumes
nominal enclosure: 6 panels match the cut list, envelope 160 x 110 x 70 mm passed; 12 seams and 2 seats touching, nothing else; smallest internal clearance 7.000 mm; outcome verified
  cut-list/floor.stl: 684 bytes; read back with read_mesh: 12 faces, bounds match (float32)
  cut-list/lid.stl: 684 bytes; read back with read_mesh: 12 faces, bounds match (float32)
  cut-list/wall_front.stl: 684 bytes; read back with read_mesh: 12 faces, bounds match (float32)
  cut-list/wall_back.stl: 684 bytes; read back with read_mesh: 12 faces, bounds match (float32)
  cut-list/wall_left.stl: 684 bytes; read back with read_mesh: 12 faces, bounds match (float32)
  cut-list/wall_right.stl: 684 bytes; read back with read_mesh: 12 faces, bounds match (float32)
  enclosure.glb: 2688 bytes; glTF 2.0 container parsed: 96 triangles, position bounds match (float32, metres)
  enclosure.ply: 2988 bytes; read back with read_mesh: 96 faces, bounds match exactly
STEP export of the floor panel: refused (unsupported_format); the cut list stays STL
variant 'battery pack 130 mm long': FAILED, not exported
  interference battery_pack / terminal_block: intersecting
  clearance battery_pack / terminal_block: violated (required 5 mm; the parts interfere)
```

![Workflow B, front view without the lid and front wall](images/real-world-workflows/panel-enclosure-front.svg)

![Workflow B, top view without the lid](images/real-world-workflows/panel-enclosure-top.svg)

![Workflow B variant: the 130 mm pack overlaps the terminal block](images/real-world-workflows/panel-enclosure-long-pack-top.svg)

**Limitations.** Butt joints only; the merged file is several separate solids in one mesh, not a union; no check
that the panels can be assembled in some order; STL carries no unit, so the cut list is in millimetres by convention
(the header records it).

## C. Shelf frame

Script: [`shelf_frame.py`](../../examples/real-world-workflows/shelf_frame.py).

**Problem.** A frame stands on a 460 x 360 x 40 mm plinth: four 30 x 30 x 800 mm posts at the corners, two
400 x 360 x 18 mm shelves fitted between the left and right posts 250 mm and 520 mm above the plinth, and an 18 mm top
board on the posts. The layout is written as relationships, not coordinates: a `GeometryDocument` of box nodes, one
`TranslateNode` (the plinth stands on the floor) and `PlaceNode`s ("post on top of the plinth, flush with its left and
front sides", "shelf centred on the plinth, 250 mm above it"). The whole design then runs through one
`GeometryGenerationWorkflow`: compile, execute, verify each part, check the assembly, and export to files through
the application's sinks. Requirement: at least 230 mm of clear height above the plinth, between the shelves and below
the top.

**Modelling assumptions.** Solid square posts (a hollow section needs a Boolean); shelf ends meet the posts' inner
faces; no brackets, screws, braces or loads. Placement relates axis-aligned bounding boxes
([ADR-004](../architecture/ADR-004-spatial-composition.md)).

**SDK APIs.** `GeometryDocument`, `BoxNode`, `TranslateNode`, `PlaceNode`, `AxisPlacement`, `PlacementMode`,
`OutputSelection`, `compile_geometry`, `GeometryGenerationWorkflow` (with `specs`, `assembly=AssemblySpec()`,
`export_format` and `sink_factory`), `GenerationResult`, `verify_assembly` with `ClearanceRequirement`, `read_mesh`.

**Verification.** The plan has 13 steps and digest `811e0a04...` for the default parameters, also when the document
is compiled from its JSON form. All 8 parts pass integrity; the shelves and the top board pass their extents
(+-0.5 mm). The assembly check passes with 16 contacts (posts on the plinth, every shelf end against every post, the
top on the posts) and no interference. The clear heights are exactly 250, 252 and 262 mm. Every written STL is read
back and compared with the executed mesh.

**Deliberate error.** Shelves cut 10 mm too long (410 mm for a 400 mm span) intersect all four posts: the workflow
stops at the verify stage with `assembly_interference_failed`, and the sinks are never called, so no file is written.

**Expected output:**

```text
plan: 13 steps, digest 811e0a0432e6dc65 (the same parameters always give this digest)
nominal frame: 8 parts pass integrity checks (3 also their drawing dimensions); assembly verified, 16 contacts, no interference
every shelf end meets all four posts: True
  clear height plinth / shelf_lower: 250 mm (required 230) satisfied
  clear height shelf_lower / shelf_upper: 252 mm (required 230) satisfied
  clear height shelf_upper / top: 262 mm (required 230) satisfied
wrote 8 STL files through the sinks in out/nominal; each read back with read_mesh, face count and bounds match
variant 'shelves 10 mm too long': FAILED at verify (assembly_interference_failed); files written: 0
  interference post_back_left / shelf_lower: intersecting
  ...
```

(eight `intersecting` lines in all, one per shelf and post.)

![Workflow C, front view](images/real-world-workflows/shelf-frame-front.svg)

![Workflow C variant: shelves too long for the posts](images/real-world-workflows/shelf-frame-too-wide-front.svg)

**Limitations.** No joints or loads, so "verified" means the parts fit as drawn, not that the frame is stable or
strong; placement is by bounding boxes.

## Reproducibility

The parameters are fixed and nothing is random. `test_real_world_workflows.py` pins the SHA-256 mesh digest of each
assembled workflow (all parts merged) and the plan digest of workflow C, and regenerates the drawings below and
compares them byte for byte with the committed files. Boxes and translations are exact; the round parts and the
connector's rotation use the SDK's correctly rounded sine and cosine
([ADR-007](../architecture/ADR-007-deterministic-trigonometry.md)), so the digests are expected to be the same on every
platform. They were pinned on Windows. The 20 tests in `test_real_world_workflows.py` run in every CI test job, so the
three mesh digests and the plan digest are checked on Ubuntu x64, Windows x64 and macOS arm64 (Python 3.12): M019's
PR-head run 44617185989 and post-merge run 44618254543 each passed 13 of 13 jobs, and the pins matched on all three
systems. The [performance baseline](#performance-baseline) is still one Windows machine's measurement.

## Visual assets

The SDK has no renderer, and none was added. Each script writes schematic SVG drawings (front and top views) with
the standard library: every part is drawn as the outline (convex hull) of its real projected vertices, labelled in a
legend (a tube's bore is not drawn), and parts involved in a deliberate error are outlined in red. They are diagrams of the actual geometry, not
renderings or screenshots; the committed copies are in [`images/real-world-workflows/`](images/real-world-workflows)
and are tested to equal what the scripts produce. For a 3D preview, open the exported GLB files in any glTF viewer;
note that GLB keeps the SDK's +Z-up axes, so a viewer that assumes +Y up shows the model lying on its back.

## Performance baseline

`packages/shapein3d-sdk/benchmarks/real_world_workflows_benchmark.py` times each stage of the three workflows
(5 runs, minimum and median), plus workflow A with its round parts tessellated with 128 instead of 32 segments. It is
separate from the tests and enforces no threshold. The numbers below come from one machine and are a baseline for
comparing later changes on the same machine, not a claim about speed.

Environment: Windows 11 (10.0.26200), x86-64 (Intel64 Family 6 Model 154), 12 logical CPUs, CPython 3.12.10,
SDK 0.1.0, base installation, on a developer laptop with other applications open. The script was run three times;
the table shows the **minimum of 5 repeats** for each run (run 1 / run 2 / run 3), in milliseconds.

| Workflow (faces) | Stage | Run 1 | Run 2 | Run 3 |
|---|---|---|---|---|
| A, 32 segments (1,212) | primitives | 9.5 | 8.6 | 8.5 |
| | transform | 4.4 | 4.7 | 4.2 |
| | assembly (merge and digest) | 4.0 | 4.4 | 3.4 |
| | verification | 415 | 404 | 383 |
| | export (40 files, validated) | 321 | 974 | 763 |
| A, 128 segments (4,668) | primitives | 52 | 228 | 194 |
| | transform | 41 | 118 | 99 |
| | assembly | 37 | 96 | 80 |
| | verification | 3,899 | 9,249 | 7,383 |
| | export | 839 | 885 | 2,084 |
| B (96) | primitives | 0.6 | 3.1 | 3.1 |
| | transform | 0.6 | 3.7 | 3.4 |
| | assembly | 0.3 | 1.5 | 1.5 |
| | verification | 77 | 420 | 384 |
| | export (8 files, validated) | 22 | 54 | 66 |
| C (96) | transform | 0.6 | 3.3 | 3.2 |
| | assembly | 0.3 | 1.5 | 1.7 |
| | verification (clear heights) | 2.9 | 13.2 | 13.5 |
| | whole `GeometryGenerationWorkflow` run | 72 | 372 | 283 |

The same code on the same machine varied by up to five times between runs (run 1 was on a quieter machine; runs 2 and
3 followed a long test run), so these figures only show orders of magnitude, and a comparison needs repeated runs
under the same conditions. Two observations hold in every run: verification is the most expensive stage, and it grows
faster than the face count (from 1,212 to 4,668 faces, about 3.9 times, verification took 9 to 23 times longer),
because the exact integrity analysis (including self-intersection) and the interference analysis of curved parts do
more work per face as the tessellation gets finer. "Verification" is every check the workflow runs; for C it is only
the clear-height check, because interference runs inside the generation workflow, which is timed as a whole.

## Scope of the verification

What is checked, exactly and without tolerance on the stored coordinates: whether parts interpenetrate, touch or are
separate; the minimum distance between surfaces against a required clearance; each part's integrity (closed,
manifold, outward, free of self-intersection); extents, volumes and counts against explicit tolerances. What is not:
tolerances and fits between real parts, deformation, loads, heat, assembly order, motion, or anything about the
material. A tessellated round part lies inside its ideal surface by up to `r (1 - cos(pi / n))`, so clearances
measured to it are slightly larger than to the ideal part (0.014 mm for the 3 mm standoff at 32 segments).
