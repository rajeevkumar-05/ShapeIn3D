# SDK examples

Runnable scripts under [`examples/`](../../examples). Each one uses public imports only (checked by
`packages/shapein3d-sdk/tests/test_docs.py`), runs offline, and is executed by the test suite. Run them from a clone
after installing the SDK (`pip install packages/shapein3d-sdk`, or an editable install, see
[Installation](../../packages/shapein3d-sdk/README.md#installation)).

| Example | Shows | Needs | Guide |
|---|---|---|---|
| [`quickstart/quickstart.py`](../../examples/quickstart/quickstart.py) | End to end: create, transform, verify one part, check an assembly with a clearance, export STL. The same code is the README [Quickstart](../../packages/shapein3d-sdk/README.md#quickstart). | base | all |
| [`geometry-basics/create_and_measure.py`](../../examples/geometry-basics/create_and_measure.py) | Every primitive, its counts, bounds, volume, area and digest; a unit conversion. | base | [Geometry](guides/geometry.md) |
| [`transformations/transform_parts.py`](../../examples/transformations/transform_parts.py) | Moving parts into place, composition order, a mirror that keeps the mesh outward. | base | [Transformations](guides/transformations.md) |
| [`spatial-composition/compose_assembly.py`](../../examples/spatial-composition/compose_assembly.py) | Placing parts relative to each other from text and as IR, then exporting them. | base | [Assemblies](guides/assemblies.md) |
| [`assembly-verification/verify_assembly.py`](../../examples/assembly-verification/verify_assembly.py) | Interference between the parts of an assembly: separate, touching, intersecting. | base | [Assemblies](guides/assemblies.md) |
| [`assembly-clearance/verify_clearance.py`](../../examples/assembly-clearance/verify_clearance.py) | Required clearances: satisfied, violated, an override, touching, and an undetermined result. | base | [Verification](guides/verification.md) |
| [`exporting/export_formats.py`](../../examples/exporting/export_formats.py) | STL, OBJ, PLY and GLB export, writing files, reading them back, STEP refused. | base | [Exporting](guides/exporting.md) |
| [`real-world-workflows/electronics_mounting.py`](../../examples/real-world-workflows/electronics_mounting.py) | Workflow A: a board on standoffs under a cover; dimensions, designed contacts, keep-out clearances, a rotated part, export of every part to four formats with independent validation, two deliberate errors detected. | base | [Real-world workflows](REAL_WORLD_WORKFLOWS.md#a-electronics-mounting) |
| [`real-world-workflows/panel_enclosure.py`](../../examples/real-world-workflows/panel_enclosure.py) | Workflow B: a six-panel enclosure checked against its cut list and envelope, seams, internal clearances; STL cut list, merged GLB and PLY, STEP refused; an oversized part detected. | base | [Real-world workflows](REAL_WORLD_WORKFLOWS.md#b-panel-enclosure) |
| [`real-world-workflows/shelf_frame.py`](../../examples/real-world-workflows/shelf_frame.py) | Workflow C: a shelf frame written as placement relationships, run through `GeometryGenerationWorkflow` with specs, an assembly check and file sinks; over-long shelves stop the workflow before any file is written. | base | [Real-world workflows](REAL_WORLD_WORKFLOWS.md#c-shelf-frame) |
| [`text-to-geometry/generate_from_text.py`](../../examples/text-to-geometry/generate_from_text.py) | Generating geometry from rule-based text instructions. Booleans in the text need the extra; everything else runs without it. | base; Booleans need `geometry-mesh` | [Error handling](guides/error-handling.md) |
| [`parametric-model-generation/generate_bracket.py`](../../examples/parametric-model-generation/generate_bracket.py) | A parametric bracket built with Boolean operations. | `geometry-mesh` | README [Mesh geometry engine adapter](../../packages/shapein3d-sdk/README.md#mesh-geometry-engine-adapter) |

The three real-world workflows share the helper module
[`real-world-workflows/_workflow_tools.py`](../../examples/real-world-workflows/_workflow_tools.py) (positioning parts
by their faces, export with independent file validation, SVG drawings); it is not an example by itself.

"base" means `pip install shapein3d-sdk` with no extra. `geometry-mesh` is the optional local mesh engine (NumPy,
Trimesh, Manifold3D): `pip install "shapein3d-sdk[geometry-mesh]"`. No example uses a network service, an API key or
an account.

The directories `examples/basic-reference-analysis/` and `examples/component-discovery/` are placeholders with no
example yet.
