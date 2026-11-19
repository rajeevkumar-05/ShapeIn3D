# Verifying parts and clearances

This guide shows how to check a single part (integrity and dimensions) and how to check the clearance between parts.
Everything here runs with the base installation, offline.

Related: [Assemblies](assemblies.md) (interference between parts), [Error handling](error-handling.md). Reference:
[`verify_mesh`](../reference/shapein3d.verification.md#verify_mesh),
[`VerificationSpec`](../reference/shapein3d.verification.md#verificationspec),
[`ClearanceRequirement`](../reference/shapein3d.verification.md#clearancerequirement),
[`minimum_distance`](../reference/shapein3d.geometry.md#minimum_distance). The complete list of checks is in the README
sections [Verification](../../../packages/shapein3d-sdk/README.md#verification) and
[Assembly clearance](../../../packages/shapein3d-sdk/README.md#assembly-clearance), and the decision rules in
[ADR-006](../../architecture/ADR-006-assembly-clearance-verification.md).

## What a report means

Every verification returns plain data with one `outcome`:

| Outcome | Meaning |
|---|---|
| `verified` | At least one check ran, none failed and none was `not_run`. Warnings are allowed. |
| `failed` | At least one check failed. |
| `incomplete` | Nothing failed, but something could not be decided (`not_run`), so nothing is claimed. |

A check that cannot be decided (a disabled analysis, a limit, a mesh that is not a solid) is `not_run` with a
reason. It is never reported as passed.

## Integrity of one part

`check_mesh_integrity(mesh)` checks that a mesh is a closed, manifold, outward, consistently wound solid with no
degenerate or duplicate faces and no self-intersection.

```python
from shapein3d.geometry import Mesh3D, tessellate_box
from shapein3d.verification import CheckCode, CheckStatus, VerificationOutcome, check_mesh_integrity

box = tessellate_box(10, 10, 10)
assert check_mesh_integrity(box).verified

# Remove one triangle: the mesh is no longer closed.
open_box = Mesh3D(vertices=box.vertices, faces=box.faces[1:], unit=box.unit, coordinate_convention=box.coordinate_convention)
report = check_mesh_integrity(open_box)
assert report.outcome is VerificationOutcome.FAILED
assert report.get(CheckCode.WATERTIGHT).status is CheckStatus.FAILED
print("failed checks:", [check.code.value for check in report.failed])

# Switching off the self-intersection analysis leaves that check undecided, so nothing is verified.
assert check_mesh_integrity(box, check_self_intersection=False).outcome is VerificationOutcome.INCOMPLETE
```

Each check is a `CheckResult` with a `code` (`CheckCode`), a `status` (`CheckStatus`), a `severity` (`CheckSeverity`:
`error`, or `warning` for advisory checks such as `single_component`) and, when it is `not_run`, a `reason`.
`CHECK_LABELS` maps every code to a short human-readable label for display.

### Detailed findings

The report says *whether* a mesh passes. For *where* it fails, the geometry analyses return the underlying findings
without changing the mesh:

```python
from shapein3d.geometry import (
    AnalysisStatus,
    IntegrityCode,
    IntegrityLevel,
    Mesh3D,
    MeshIssueCode,
    analyze_integrity,
    tessellate_box,
    validate_mesh,
)
from shapein3d.verification import CHECK_LABELS, CheckCode

box = tessellate_box(10, 10, 10)
open_box = Mesh3D(vertices=box.vertices, faces=box.faces[1:], unit=box.unit, coordinate_convention=box.coordinate_convention)

integrity = analyze_integrity(open_box)  # an IntegrityReport of IntegrityIssue values
issue = integrity.get(IntegrityCode.OPEN_BOUNDARY)
assert issue is not None and issue.level is IntegrityLevel.TOPOLOGICAL and issue.count > 0
assert integrity.self_intersection.status is AnalysisStatus.COMPLETE  # a SelfIntersectionAnalysis

# validate_mesh reports quality issues only (a MeshValidationReport of MeshIssue values).
assert validate_mesh(open_box).issues == ()
doubled = Mesh3D(vertices=box.vertices, faces=box.faces + box.faces[:1], unit=box.unit, coordinate_convention=box.coordinate_convention)
assert validate_mesh(doubled).issues[0].code is MeshIssueCode.DUPLICATE_FACE

print(CHECK_LABELS[CheckCode.WATERTIGHT])
```

`IntegrityIssue.level` is `structural`, `topological` or `geometric`, and `severity` is an `IntegritySeverity`. The
README section [Geometry integrity](../../../packages/shapein3d-sdk/README.md#geometry-integrity) lists every
`IntegrityCode`.

## Dimensions

`verify_mesh(mesh, spec)` adds dimension checks. Every constraint needs an explicit tolerance; a value `a` meets the
expected `e` when `abs(a - e) <= max(absolute, relative * abs(e))`. Lengths, areas and volumes are converted exactly
from the mesh's unit to `spec.unit` before the comparison.

```python
from shapein3d.contracts import LengthUnit
from shapein3d.geometry import tessellate_box
from shapein3d.verification import CheckCode, ScalarConstraint, Tolerance, VerificationSpec, verify_mesh

part = tessellate_box(60, 40, 8)  # millimetres
within_a_micron = Tolerance(absolute=0.001, relative=0.0)
spec = VerificationSpec(
    unit=LengthUnit.CM,  # the specification may use another unit
    extent_x=ScalarConstraint(expected=6, tolerance=within_a_micron),
    extent_y=ScalarConstraint(expected=4, tolerance=within_a_micron),
    volume=ScalarConstraint(expected=19.2, tolerance=Tolerance(absolute=0.0, relative=1e-9)),  # cm^3
    face_count=ScalarConstraint(expected=12, tolerance=Tolerance(absolute=0, relative=0)),
)
report = verify_mesh(part, spec)
assert report.verified
assert report.get(CheckCode.EXTENT_X).actual == 6.0

too_long = VerificationSpec(unit=LengthUnit.MM, extent_x=ScalarConstraint(expected=59, tolerance=within_a_micron))
assert not verify_mesh(part, too_long).verified
```

`dimension_checks(mesh, spec)` returns only the dimension `CheckResult` values, without the integrity checks, for
example to show them next to a report you already have.

## Clearance

Clearance asks whether the surfaces of two parts are at least a required distance apart. `minimum_distance(a, b)`
measures the exact minimum distance between two meshes. Squared distances are exact fractions
`(numerator, denominator)`; `approximate_distance` is a float for display only.

```python
from shapein3d.contracts import Transform3D, Vector3D
from shapein3d.geometry import AnalysisStatus, DeterministicTransformKernel, MeshTransformRequest, apply_mesh_transform, minimum_distance, tessellate_box

kernel = DeterministicTransformKernel()
left = tessellate_box(20, 20, 20)  # x from -10 to 10
right = apply_mesh_transform(kernel, MeshTransformRequest(mesh=tessellate_box(10, 10, 10), transform=Transform3D.from_translation(Vector3D(x=18, y=0, z=0))))  # x from 13 to 23

distance = minimum_distance(left, right)  # a DistanceAnalysis
assert distance.status is AnalysisStatus.COMPLETE and distance.reason is None
assert distance.exact_squared_distance == (9, 1)  # exactly 3 mm
assert distance.approximate_distance == 3.0
```

When a `ClearanceLimits` bound stops the search, `status` is `indeterminate`, `reason` is an `IndeterminateReason`
(`face_limit`, `work_budget`, `memory_budget` or `numeric_range`), and only the bounds `lower_squared_distance` and
`upper_squared_distance` are set.

In an assembly, give `verify_assembly` a `ClearanceRequirement`. The minimum is a decimal (a `Decimal`, an `int` or
a string such as `"2.5"`; a `float` is rejected because `0.2` as a float is not 0.2) with an explicit unit. Each pair
then has an `assembly_clearance` check in addition to `assembly_interference`.

```python
from shapein3d.contracts import LengthUnit, Transform3D, Vector3D
from shapein3d.geometry import DeterministicTransformKernel, MeshTransformRequest, apply_mesh_transform, tessellate_box
from shapein3d.verification import AssemblySpec, ClearanceOutcome, ClearanceOverride, ClearanceRequirement, verify_assembly

kernel = DeterministicTransformKernel()
left = tessellate_box(20, 20, 20)
right = apply_mesh_transform(kernel, MeshTransformRequest(mesh=tessellate_box(10, 10, 10), transform=Transform3D.from_translation(Vector3D(x=18, y=0, z=0))))
parts = {"left": left, "right": right}

needs_4mm = ClearanceRequirement(minimum="0.4", unit=LengthUnit.CM)  # exactly 4 mm
report = verify_assembly(parts, AssemblySpec(clearance=needs_4mm))
(pair,) = report.pairs
assert pair.clearance.outcome is ClearanceOutcome.VIOLATED and not report.verified

# A per-pair override, in the requirement's unit. Equality satisfies.
relaxed = ClearanceRequirement(minimum="0.4", unit=LengthUnit.CM, overrides=(ClearanceOverride(pair=("left", "right"), minimum="0.3"),))
assert verify_assembly(parts, AssemblySpec(clearance=relaxed)).verified
```

A measurement stopped by a `ClearanceLimits` bound is `undetermined` (the check is `not_run`), never satisfied. The
example [`examples/assembly-clearance/verify_clearance.py`](../../../examples/assembly-clearance/verify_clearance.py)
shows every outcome.

## Exact coordinates

Integrity, interference and clearance decisions are exact on the stored float coordinates and have no tolerance
([ADR-005](../../architecture/ADR-005-assembly-interference-verification.md)). Rotations and tessellation round
coordinates, so surfaces that touch in exact arithmetic can be computed a float step apart or overlapping. Place
parts with exactly representable translations when an exact contact matters.

## Limitations

- Clearance is the Euclidean distance between the stored (tessellated) surfaces: no swept or directional clearance,
  motion, tolerance stack-up or physics.
- Dimension checks cover the bounding-box extents, volume, surface area and counts; there are no constraints between
  features of different parts.
- A report says what was measured. No review or approval can make a report verified.
