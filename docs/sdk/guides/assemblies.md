# Building and checking assemblies

An assembly in the SDK is a set of named meshes, `{"name": Mesh3D, ...}`, in one unit and one coordinate frame. There
is no assembly object with joints or constraints. This guide shows how to place parts, check that they do not
interfere, and hand the result on. Everything here runs with the base installation.

Related: [Transformations](transformations.md), [Verification](verification.md) (single-part checks and clearance),
[Exporting](exporting.md). Reference: [`verify_assembly`](../reference/shapein3d.verification.md#verify_assembly),
[`AssemblySpec`](../reference/shapein3d.verification.md#assemblyspec),
[`analyze_interference`](../reference/shapein3d.geometry.md#analyze_interference). The decision rules are in the README
sections [Spatial composition](../../../packages/shapein3d-sdk/README.md#spatial-composition) and
[Assembly interference](../../../packages/shapein3d-sdk/README.md#assembly-interference), and in
[ADR-004](../../architecture/ADR-004-spatial-composition.md) and [ADR-005](../../architecture/ADR-005-assembly-interference-verification.md).

## Placing parts

Parts can be placed with explicit transforms ([Transformations](transformations.md)) or relative to each other by
their axis-aligned bounding boxes. Relative placement is available in the geometry IR (`PlaceNode`) and in the text
instructions (`place ... on top of ...`). It relates bounding boxes of the executed meshes: "on top of" puts the
lowest point of one part at the height of the highest point of the other. It is not surface contact, collision
detection or physics.

```python
from shapein3d.workflows import generate_from_instructions

text = (
    "Create a box with length 100 mm, width 60 mm and height 10 mm named base. "
    "Create a cylinder with radius 5 mm and height 30 mm named post. "
    "Place post on top of base centered. "
    "Create a 20 mm cube named spacer. Place spacer 5 mm to the right of base."
)
result = generate_from_instructions(text)
assert result.ok
parts = {output.name: output.mesh for output in result.generation.execution.outputs}
assert parts["post"].bounds.min_corner.z == parts["base"].bounds.max_corner.z  # resting on the base's top
assert parts["spacer"].bounds.min_corner.x - parts["base"].bounds.max_corner.x == 5.0
```

The same placement written as IR uses `GeometryDocument`, `PlaceNode` and `AxisPlacement`; see the README section
[Spatial composition](../../../packages/shapein3d-sdk/README.md#spatial-composition) and the example
[`examples/spatial-composition/compose_assembly.py`](../../../examples/spatial-composition/compose_assembly.py).

## Checking interference

`verify_assembly(components, spec)` checks every unordered pair of components with `analyze_interference`, exactly on
the stored coordinates and with no tolerance. Each pair gets one of the kinds `separate`, `touching`, `intersecting`,
`contains`, `contained` or `indeterminate`.

```python
from shapein3d.contracts import Transform3D, Vector3D
from shapein3d.geometry import DeterministicTransformKernel, InterferenceKind, MeshTransformRequest, apply_mesh_transform, tessellate_box
from shapein3d.verification import AssemblySpec, CheckStatus, VerificationOutcome, verify_assembly

kernel = DeterministicTransformKernel()


def moved(mesh, x=0.0, y=0.0, z=0.0):
    return apply_mesh_transform(kernel, MeshTransformRequest(mesh=mesh, transform=Transform3D.from_translation(Vector3D(x=x, y=y, z=z))))


base = tessellate_box(100, 60, 10)  # z from -5 to 5
lid = moved(tessellate_box(20, 20, 4), z=7)  # z from 5 to 9: resting on the base
pin = moved(tessellate_box(4, 4, 20), x=30, z=8)  # z from -2 to 18: pushed into the base

report = verify_assembly({"base": base, "lid": lid, "pin": pin})
kinds = {(pair.first, pair.second): pair.kind for pair in report.pairs}
assert kinds[("base", "lid")] is InterferenceKind.TOUCHING
assert kinds[("base", "pin")] is InterferenceKind.INTERSECTING
assert kinds[("lid", "pin")] is InterferenceKind.SEPARATE
assert report.outcome is VerificationOutcome.FAILED

# Touching is a warning by default, and can be made a failure.
touching = verify_assembly({"base": base, "lid": lid})
assert touching.verified and touching.pairs[0].check.status is CheckStatus.WARNING
assert not verify_assembly({"base": base, "lid": lid}, AssemblySpec(touching_is_failure=True)).verified

# Only some pairs.
only = verify_assembly({"base": base, "lid": lid, "pin": pin}, AssemblySpec(pairs=(("lid", "pin"),)))
assert [(p.first, p.second) for p in only.pairs] == [("lid", "pin")]
```

Pairs are reported as `(first, second)` with the smaller name first, in sorted order. The report's `outcome` is
`verified` only if every requested pair passed (touching warnings allowed), `failed` if any pair failed, and
`incomplete` if any pair could not be decided. An analysis that stops at a limit is `indeterminate`, never
`separate`.

To check one pair without an assembly, call `analyze_interference(a, b)` and read `kind`, `status` and the counts of
crossing, overlapping and touching triangle pairs. `INTERFERING_KINDS` is the set of kinds that fail
(`intersecting`, `contains`, `contained`). For many pairs, an `InterferenceSession` shares one work budget and
prepares each mesh once; `verify_assembly` uses one internally. `locate_point(mesh, point)` says whether a point is
inside, outside or on the boundary of a solid (a `PointLocation`).

```python
from shapein3d.contracts import Vector3D
from shapein3d.geometry import INTERFERING_KINDS, InterferenceKind, InterferenceSession, PointLocation, locate_point, tessellate_box, tessellate_sphere

ball, crate = tessellate_sphere(1.0), tessellate_box(3, 3, 3)
session = InterferenceSession()
analysis = session.analyze(ball, crate)
assert analysis.kind is InterferenceKind.CONTAINED and analysis.kind in INTERFERING_KINDS
assert locate_point(crate, Vector3D(x=0, y=0, z=0)) is PointLocation.INSIDE
assert locate_point(crate, Vector3D(x=1.5, y=0, z=0)) is PointLocation.BOUNDARY
```

## Clearance between parts

A minimum distance between parts is a separate, opt-in check: `AssemblySpec(clearance=ClearanceRequirement(...))`.
See [Verification](verification.md#clearance).

## Assemblies in the generation workflow

`GeometryGenerationWorkflow(assembly=AssemblySpec())` checks the outputs of a plan as an assembly and, by default,
stops before export when the check fails:

```python
from shapein3d.verification import AssemblySpec
from shapein3d.workflows import GenerationFailureCode, GeometryGenerationWorkflow, generate_from_instructions

text = (
    "a 100 x 60 x 10 mm plate named base. a 10 mm cube named lid. "
    "place lid on top of base. move lid down 2 mm."
)
blocked = generate_from_instructions(text, workflow=GeometryGenerationWorkflow(assembly=AssemblySpec()))
assert not blocked.ok
assert blocked.generation.failure.code is GenerationFailureCode.ASSEMBLY_INTERFERENCE_FAILED
```

## Exporting an assembly

Export each part separately, or combine them with `merge_meshes` into one mesh of separate components (not a union)
and export that; see [Exporting](exporting.md#several-parts).

## Limitations

- Placement relates axis-aligned bounding boxes; a part placed "on top of" a sphere touches it at one point.
- Interference is exact on the stored coordinates, with no tolerance. Rounded coordinates (after a rotation or
  tessellation) can turn an exact contact into a tiny gap or overlap.
- Not provided: interference volumes, collision avoidance, motion, physics, load or manufacturability analysis, and
  automatic layout.
