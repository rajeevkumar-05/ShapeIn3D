# ShapeIn3D SDK documentation

ShapeIn3D SDK is a local-first, deterministic 3D geometry library for Python 3.12 or later: create and transform
triangle meshes, generate geometry from parameters or rule-based text, verify parts and assemblies exactly, and read
and write mesh files. The core needs no AI service, API key, account or network connection.

## Where to start

1. Install it and run the [Quickstart](../../packages/shapein3d-sdk/README.md#quickstart): create, transform, verify,
   check an assembly and export, with the base installation.
2. Read the guide for what you want to do next.
3. Look up exact signatures in the [API reference](PUBLIC_API.md).

## Guides

| Guide | Covers |
|---|---|
| [Geometry](guides/geometry.md) | Primitives, the `Mesh3D` value, measurement, units, merging |
| [Transformations](guides/transformations.md) | `Vector3D`, `Transform3D`, composition order, transforming meshes |
| [Assemblies](guides/assemblies.md) | Placing parts, interference between parts, assemblies in the generation workflow |
| [Verification](guides/verification.md) | Integrity and dimension checks, report outcomes, minimum distance and clearance |
| [Exporting](guides/exporting.md) | STL, OBJ, PLY and GLB export, units, sinks, reading files back |
| [Error handling](guides/error-handling.md) | Structured results, the exception hierarchy, error codes |

The guides use public imports only, and every code block in them is executed by the test suite
(`packages/shapein3d-sdk/tests/test_docs.py`) with the base installation.

## Real-world workflows

[Real-world modelling workflows](REAL_WORLD_WORKFLOWS.md): three complete engineering examples (an electronics
mounting, a panel enclosure, a shelf frame), each from design parameters to verified, exported and independently
validated files, with a deliberate error detected, drawings, a performance baseline and the limits of what is checked.

## Reference

- [API reference](PUBLIC_API.md): every public name by category and by package, with signatures, docstrings,
  members and related names. It is generated from the source by `packages/shapein3d-sdk/scripts/public_api.py`, and a
  test fails when it is out of date.
- [SDK README](../../packages/shapein3d-sdk/README.md): the full description of each module, its rules, limits and
  limitations.
- [Examples](examples.md): runnable scripts and what each needs.

## Design and development

- Architecture decisions: [ADR-003 local-first](../architecture/ADR-003-local-first-zero-paid-api.md),
  [ADR-004 spatial composition](../architecture/ADR-004-spatial-composition.md),
  [ADR-005 interference](../architecture/ADR-005-assembly-interference-verification.md),
  [ADR-006 clearance](../architecture/ADR-006-assembly-clearance-verification.md),
  [ADR-007 deterministic trigonometry](../architecture/ADR-007-deterministic-trigonometry.md), and the
  [SDK architecture](../architecture/SDK-ARCHITECTURE.md).
- [CI](../development/CI.md), [releasing and API stability](../development/RELEASING.md), and the
  [roadmap](../development/SDK_ROADMAP.md).

## Not covered by a guide yet

Mesh repair, mesh simplification, Booleans with the optional engine, the geometry IR and compiler in depth, and the
media, detection and review contracts are described in the [SDK README](../../packages/shapein3d-sdk/README.md) and the
API reference, without a task guide.
