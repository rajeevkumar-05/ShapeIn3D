# Transforming geometry

This guide shows how to build transforms, compose them in the right order and apply them to meshes. It needs only the
base installation.

Related: [Geometry](geometry.md), [Assemblies](assemblies.md) (placing parts relative to each other). Reference:
[`Transform3D`](../reference/shapein3d.contracts.md#transform3d), [`Vector3D`](../reference/shapein3d.contracts.md#vector3d),
[`apply_mesh_transform`](../reference/shapein3d.geometry.md#apply_mesh_transform). The full convention is in the README
section [3D geometry values](../../../packages/shapein3d-sdk/README.md#3d-geometry-values).

## Vectors and transforms

`Vector3D` is used for both points and directions. `Transform3D` is an affine 4x4 matrix (column vectors, the
translation in the last column) with four constructors: `identity()`, `from_translation(offset)`,
`from_scale(sx, sy, sz)` and `from_axis_angle(axis, angle)`. Angles are radians; a positive angle about +Z turns +X
toward +Y.

```python
import math

from shapein3d.contracts import Transform3D, Vector3D

move = Transform3D.from_translation(Vector3D(x=10, y=0, z=0))
turn = Transform3D.from_axis_angle(Vector3D(x=0, y=0, z=1), math.pi / 2)
grow = Transform3D.from_scale(2, 2, 2)

assert move.transform_point(Vector3D(x=1, y=2, z=3)) == Vector3D(x=11, y=2, z=3)
assert move.transform_direction(Vector3D(x=1, y=0, z=0)) == Vector3D(x=1, y=0, z=0)  # directions ignore translation
assert turn.transform_point(Vector3D(x=1, y=0, z=0)).is_close(Vector3D(x=0, y=1, z=0), abs_tol=1e-12)
assert grow.inverse().transform_point(Vector3D(x=4, y=4, z=4)) == Vector3D(x=2, y=2, z=2)
```

## Composition order

`a.then(b)` applies `a` first, then `b`. `b @ a` is the same transform written as matrix multiplication (the right
operand is applied first). Order matters: rotating and then moving is not moving and then rotating.

```python
import math

from shapein3d.contracts import Transform3D, Vector3D

move = Transform3D.from_translation(Vector3D(x=10, y=0, z=0))
turn = Transform3D.from_axis_angle(Vector3D(x=0, y=0, z=1), math.pi / 2)
origin = Vector3D(x=0, y=0, z=0)

turn_then_move = turn.then(move)
assert turn_then_move == move @ turn
assert turn_then_move.transform_point(origin).is_close(Vector3D(x=10, y=0, z=0), abs_tol=1e-12)

move_then_turn = move.then(turn)  # the moved point is then turned about the origin
assert move_then_turn.transform_point(origin).is_close(Vector3D(x=0, y=10, z=0), abs_tol=1e-12)
```

Use `is_close` (with an `abs_tol` for values near zero) to compare rotated results: `cos(pi / 2)` of the float
`math.pi / 2` is about `6e-17`, not 0. `Transform3D` computes compositions and transformed points exactly and rounds
once, so a result that is representable as a float (as for the integer translations above) is exact.

## Applying a transform to a mesh

Meshes are transformed through a kernel. `DeterministicTransformKernel` is built in and needs no dependency.

```python
import math

from shapein3d.contracts import Transform3D, Vector3D
from shapein3d.geometry import DeterministicTransformKernel, MeshTransformRequest, apply_mesh_transform, measure_mesh, tessellate_box

kernel = DeterministicTransformKernel()
beam = tessellate_box(100, 10, 10)  # along X, centred on the origin

# Stand the beam up (a quarter turn about Y) and lift it so it rests on the XY plane.
stand = Transform3D.from_axis_angle(Vector3D(x=0, y=1, z=0), math.pi / 2)
lift = Transform3D.from_translation(Vector3D(x=0, y=0, z=50))
post = apply_mesh_transform(kernel, MeshTransformRequest(mesh=beam, transform=stand.then(lift)))

bounds = post.bounds
assert math.isclose(bounds.min_corner.z, 0, abs_tol=1e-9) and math.isclose(bounds.max_corner.z, 100, abs_tol=1e-9)
assert math.isclose(measure_mesh(post).signed_volume, 10_000, rel_tol=1e-12)  # a rigid motion keeps the volume
assert post.unit == beam.unit  # the translation is in the mesh's unit
```

The result has the same vertex and face counts and the same unit. A transform with a negative determinant (a
mirror, for example `from_scale(-1, 1, 1)`) also flips every face, so the mesh stays outward-wound:

```python
from shapein3d.contracts import Transform3D
from shapein3d.geometry import DeterministicTransformKernel, MeshTransformRequest, apply_mesh_transform, measure_mesh, tessellate_cone

cone = tessellate_cone(5, 10)
mirrored = apply_mesh_transform(DeterministicTransformKernel(), MeshTransformRequest(mesh=cone, transform=Transform3D.from_scale(-1, 1, 1)))
assert measure_mesh(mirrored).signed_volume > 0
```

## Placing parts relative to each other

For placing one part against another ("on top of", "5 mm to the right of"), the compiler's `PlaceNode` and the text
instructions compute the translation from the parts' bounding boxes; see [Assemblies](assemblies.md#placing-parts).

## Limitations

- Rotations are axis-angle only; there are no quaternion or Euler-angle constructors.
- `transform_direction` is not correct for surface normals under non-uniform scaling.
- `DeterministicTransformKernel` computes each vertex with ordinary float arithmetic (the same operations on every
  platform). A translation is exact when every sum is representable, as with small integer coordinates; rotated
  coordinates are accurate to a few float steps. Two surfaces that touch exactly can therefore end up a float step
  apart or overlapping after a rotation (see [Verification](verification.md#exact-coordinates)).
