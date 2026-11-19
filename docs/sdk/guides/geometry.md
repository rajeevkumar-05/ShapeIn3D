# Creating and measuring geometry

This guide shows how to create primitive meshes, inspect them, measure them and work with units. Everything here runs
with the base installation (`pip install packages/shapein3d-sdk`), offline, with no optional dependency.

Related: [Transformations](transformations.md) (moving meshes), [Verification](verification.md) (checking them),
[Exporting](exporting.md) (writing files). Every name used here is in the
[API reference](../PUBLIC_API.md#by-category); the long-form description is in the SDK README sections
[Meshes and geometry kernels](../../../packages/shapein3d-sdk/README.md#meshes-and-geometry-kernels) and
[Measurements](../../../packages/shapein3d-sdk/README.md#measurements).

## Conventions

- One coordinate frame, `shapein3d_rh_z_up_v1`: right-handed, +X right, +Y forward, **+Z up**.
- Lengths are millimetres unless you pass another `LengthUnit` (`mm`, `cm`, `m`, `in`, `ft`). A mesh always carries its
  unit, and nothing converts units unless you ask.
- Angles are radians.
- Geometry is a triangle mesh (`Mesh3D`). There are no solids or B-rep models.

## Primitives

Every primitive is a closed, outward-wound triangle mesh centred on the origin. Round shapes have their axis along Z.

```python
from shapein3d.contracts import LengthUnit
from shapein3d.geometry import (
    TessellationSettings,
    tessellate_box,
    tessellate_cone,
    tessellate_cylinder,
    tessellate_sphere,
    tessellate_tube,
)

box = tessellate_box(40, 20, 10)  # size along X, Y and Z, in millimetres
sphere = tessellate_sphere(5)  # radius
cylinder = tessellate_cylinder(5, 20)  # radius, height
cone = tessellate_cone(5, 20)  # base radius, height
tube = tessellate_tube(10, 8, 20)  # outer radius, inner radius, height

assert box.bounds.min_corner.x == -20 and box.bounds.max_corner.z == 5
assert cylinder.bounds.min_corner.z == -10 and cylinder.bounds.max_corner.z == 10
assert box.unit is LengthUnit.MM

# Another unit is explicit; the numbers are in that unit.
plate_in_inches = tessellate_box(4, 2, 0.25, unit=LengthUnit.IN)
assert plate_in_inches.unit is LengthUnit.IN
```

Round shapes are tessellated with `TessellationSettings` (the defaults are 16 rings and 32 sectors for a sphere and 32
segments around a cylinder, cone or tube). A finer mesh is closer to the ideal surface and has more triangles. The
maximum values are the constants `MAX_SPHERE_RINGS`, `MAX_SPHERE_SECTORS` and `MAX_CYLINDER_SEGMENTS`.
`box_size()`, `sphere_size(settings)`, `cylinder_size(settings)`, `cone_size(settings)` and `tube_size(settings)`
return the vertex and face counts a primitive will have, without building it.

```python
from shapein3d.geometry import TessellationSettings, cylinder_size, sphere_size, tessellate_cylinder, tessellate_sphere

fine = TessellationSettings(sphere_rings=32, sphere_sectors=64, cylinder_segments=128)
assert sphere_size(fine) == (tessellate_sphere(5, fine).vertex_count, tessellate_sphere(5, fine).face_count)
assert cylinder_size(fine)[1] == tessellate_cylinder(5, 20, fine).face_count
```

Curved coordinates are computed with the SDK's own correctly rounded sine and cosine, so the same call gives the same
coordinates (and the same `mesh_digest`) on every supported platform ([ADR-007](../../architecture/ADR-007-deterministic-trigonometry.md)).

## The mesh value

`Mesh3D` is immutable: `vertices` (a tuple of `Vector3D`), `faces` (a tuple of `TriangleFace`), `unit` and
`coordinate_convention`. Faces are wound counterclockwise seen from outside. You can build one directly.

```python
from shapein3d.contracts import Vector3D
from shapein3d.geometry import Mesh3D, TriangleFace, analyze_topology, mesh_digest, validate_mesh

# A tetrahedron, wound outward.
tetra = Mesh3D(
    vertices=(
        Vector3D(x=0, y=0, z=0),
        Vector3D(x=10, y=0, z=0),
        Vector3D(x=0, y=10, z=0),
        Vector3D(x=0, y=0, z=10),
    ),
    faces=(TriangleFace(v0=0, v1=2, v2=1), TriangleFace(v0=0, v1=1, v2=3), TriangleFace(v0=0, v1=3, v2=2), TriangleFace(v0=1, v1=2, v2=3)),
    unit="mm",
    coordinate_convention="shapein3d_rh_z_up_v1",
)
assert (tetra.vertex_count, tetra.face_count) == (4, 4)
assert analyze_topology(tetra).is_watertight
assert validate_mesh(tetra).issues == ()  # no unreferenced vertex, degenerate or duplicate face
print("tetrahedron digest:", mesh_digest(tetra).value[:16])
```

Construction checks structure only (finite coordinates, valid indices). `validate_mesh` and `analyze_topology` report
quality and topology without changing anything; [Verification](verification.md) covers the full integrity checks.
`mesh_digest` is a SHA-256 of the canonical encoding (`canonical_mesh_bytes`), so equal meshes have equal digests.
`COORDINATE_CONVENTION` is the convention identifier, `"shapein3d_rh_z_up_v1"`.

## Measuring

`measure_mesh` returns areas and volumes in the mesh's own unit (`unit**2`, `unit**3`).

```python
from shapein3d.geometry import measure_mesh, tessellate_box

m = measure_mesh(tessellate_box(20, 30, 50))
assert m.volume_is_meaningful  # closed, manifold and consistently wound
assert m.signed_volume == 30000.0
assert m.surface_area == 2 * (20 * 30 + 30 * 50 + 20 * 50)
assert (m.extents.x, m.extents.y, m.extents.z) == (20.0, 30.0, 50.0)
assert m.centroid.x == 0 and m.bounding_box.unit.value == "mm"
```

`volume_is_meaningful` is false for an open or inconsistently wound mesh; the volume and centroid mean nothing then.
For a tessellated round shape the numbers are those of the *tessellated* mesh, which lies inside the ideal surface.

## Units

```python
from fractions import Fraction

from shapein3d.contracts import LengthUnit
from shapein3d.geometry import MILLIMETRES_PER_UNIT, convert_length, convert_mesh_unit, measure_mesh, tessellate_box, unit_factor

assert unit_factor(LengthUnit.IN, LengthUnit.MM) == Fraction(127, 5)  # exactly 25.4
assert MILLIMETRES_PER_UNIT[LengthUnit.FT] == Fraction(1524, 5)
assert convert_length(1, LengthUnit.IN, LengthUnit.MM) == 25.4

box_cm = convert_mesh_unit(tessellate_box(20, 30, 50), LengthUnit.CM)
assert box_cm.unit is LengthUnit.CM and measure_mesh(box_cm).extents.x == 2.0
```

Each converted coordinate is rounded once to the nearest float, so a round trip is within a rounding step or two of
the original, not always identical.

## Combining meshes

`merge_meshes` puts meshes of the same unit into one mesh as separate components. It does not weld vertices or
compute a union; a union (a Boolean) needs a kernel with the `mesh_boolean` capability, such as the optional
`TrimeshManifoldKernel` (`geometry-mesh` extra, see the README section
[Mesh geometry engine adapter](../../../packages/shapein3d-sdk/README.md#mesh-geometry-engine-adapter)).

```python
from shapein3d.geometry import merge_meshes, tessellate_box

a = tessellate_box(10, 10, 10)
both = merge_meshes([a, a])
assert both.face_count == 2 * a.face_count and both.vertex_count == 2 * a.vertex_count
```

## Reading mesh files

`read_stl`, `read_obj`, `read_ply` and `read_mesh` turn bytes into a `Mesh3D`. The formats store no unit, so `unit`
is required. See [Exporting](exporting.md#reading-files-back).

## Limitations

- Triangle meshes only: no solids, no STEP, no NURBS.
- Primitives are the five above. Anything else is built from them with transforms and (with the optional engine)
  Booleans, or loaded from STL, OBJ or PLY bytes.
- Mesh repair and simplification exist ([Mesh repair](../../../packages/shapein3d-sdk/README.md#mesh-repair),
  [Mesh simplification](../../../packages/shapein3d-sdk/README.md#mesh-simplification)) but have no guide yet.
