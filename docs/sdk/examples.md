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
| [`text-to-geometry/generate_from_text.py`](../../examples/text-to-geometry/generate_from_text.py) | Generating geometry from rule-based text instructions. Booleans in the text need the extra; everything else runs without it. | base; Booleans need `geometry-mesh` | [Error handling](guides/error-handling.md) |
| [`parametric-model-generation/generate_bracket.py`](../../examples/parametric-model-generation/generate_bracket.py) | A parametric bracket built with Boolean operations. | `geometry-mesh` | README [Mesh geometry engine adapter](../../packages/shapein3d-sdk/README.md#mesh-geometry-engine-adapter) |

"base" means `pip install shapein3d-sdk` with no extra. `geometry-mesh` is the optional local mesh engine (NumPy,
Trimesh, Manifold3D): `pip install "shapein3d-sdk[geometry-mesh]"`. No example uses a network service, an API key or
an account.

The directories `examples/basic-reference-analysis/` and `examples/component-discovery/` are placeholders with no
example yet.
