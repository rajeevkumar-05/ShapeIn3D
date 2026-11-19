# Design: M019 Real-world modelling workflows

## Layout

```text
examples/real-world-workflows/
  _workflow_tools.py        helpers shared by the three scripts (not an example)
  electronics_mounting.py   workflow A
  panel_enclosure.py        workflow B
  shelf_frame.py            workflow C
packages/shapein3d-sdk/tests/test_real_world_workflows.py
packages/shapein3d-sdk/benchmarks/real_world_workflows_benchmark.py
docs/sdk/REAL_WORLD_WORKFLOWS.md
docs/sdk/images/real-world-workflows/*.svg   drawings written by the scripts, tested to be current
```

Each script has the same shape: a frozen dataclass of design parameters with `validate()`; `build(design)` returning
named meshes; `check(design, parts)` returning the reports and derived findings; `describe()` for human-readable
failures; `export()`; and `main()`, which runs the nominal design, exports it, then runs the wrong variants. The
tests and the benchmark call these functions directly, so they test and time the code users read.

## Exact contacts

Interference and clearance are exact on stored floats (ADR-005). A centred primitive moved by a translation computes
each face as a float sum, so two parts designed to touch can differ by one rounding. The helpers take an SDK
primitive's topology and set its extreme faces to the drawing's coordinates (`box_between`, `tube_standing`,
`cylinder_standing`, and `seated` after a rotation about Z and a horizontal translation). This uses public
constructors (`Mesh3D`, `Vector3D`) and adds no algorithm. Workflow C relies on the compiler's exact placement instead.

## Checks

- Parts: `verify_mesh` (integrity and drawing extents; volume for panels); `dimension_checks` on merged panels for
  the envelope.
- Assembly: `verify_assembly` over all pairs; the set of touching pairs is compared with the designed contacts.
- Clearance: `verify_assembly(pairs=..., clearance=ClearanceRequirement(...))` on the pairs a rule covers, with
  `ClearanceOverride` per pair and exact `Decimal` minima.
- Transforms: the rotated connector's footprint, compared with `values_close`.
- C: the generation workflow's own assembly stage (blocks export) and a clear-height clearance check.

## Export validation

`validate_file` reads the file from disk: non-empty, size and SHA-256 equal to the `ExportResult`, `read_mesh`
read-back (face count, bounds exactly, or within `1e-6` of the largest coordinate for float32 STL), and for GLB a
standard-library parse of the container (magic, version, length, JSON chunk, index count, position bounds converted
from metres with `unit_factor`). Tests show it rejects truncated, mismatched and missing files.

## Drawings

`write_svg` projects each part's vertices onto the front (XZ) or top (XY) plane and draws their convex hull, with two
decimals, so the output is byte-stable. The parts are convex, so the hull is their exact outline (a tube's bore is not
shown). No dependency is added.

## Benchmark

Stages per workflow (build, a transform of every part, merge and digest, the checks, export) timed with
`time.perf_counter`, minimum and median of N runs, environment recorded, optional JSON. Workflow A is also measured
with 128-segment round parts as a larger workload.

## Alternatives rejected

- Booleans for holes and hollow sections: need the optional extra; the base workflows would not run everywhere, and
  the checks do not depend on the holes.
- A renderer (matplotlib, pyrender) for screenshots: a heavy dependency for decorative output.
- Pinning timings in tests: unstable on CI machines.
