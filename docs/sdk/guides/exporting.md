# Exporting and reading mesh files

This guide shows how to write a mesh to STL, OBJ, PLY or GLB, where the bytes go, how units are handled, and how to
read files back. Everything here runs with the base installation. The SDK opens no file itself: you receive bytes, or
give a sink, and decide where they are stored.

Related: [Geometry](geometry.md), [Error handling](error-handling.md). Reference:
[`export_mesh`](../reference/shapein3d.exporters.md#export_mesh),
[`ExportOptions`](../reference/shapein3d.exporters.md#exportoptions),
[`read_mesh`](../reference/shapein3d.geometry.md#read_mesh). Format details are in the README sections
[Exporting meshes](../../../packages/shapein3d-sdk/README.md#exporting-meshes) and
[Reading mesh files](../../../packages/shapein3d-sdk/README.md#reading-mesh-files).

## Formats

| `ExportFormat` | Encoding | Unit in the file |
|---|---|---|
| `STL` | binary (float32) by default, ASCII with `ExportOptions(ascii=True)` | none; the mesh's unit is noted in the header |
| `OBJ` | ASCII, exact | none; noted in a comment |
| `PLY` | binary little-endian (float64) by default, ASCII with `ascii=True` | none; noted in a comment |
| `GLB` | binary glTF 2.0, float32 | always metres (converted explicitly) |

`STEP` is in `ExportFormat` but is refused with `unsupported_format`: a triangle mesh is not a solid.
`SUPPORTED_FORMATS` lists the formats `export_mesh` accepts.

## Exporting to bytes

`export_mesh(mesh, format)` returns an `ExportedMesh`: `data` (the bytes) and `result` (an `ExportResult` with the
size, SHA-256, units, counts and whether the output was read back and verified). Output is deterministic: the same
mesh and options give the same bytes.

```python
import hashlib
import tempfile
from pathlib import Path

from shapein3d.contracts import ExportFormat
from shapein3d.exporters import SUPPORTED_FORMATS, export_mesh
from shapein3d.geometry import tessellate_cylinder

part = tessellate_cylinder(5, 20)
exported = export_mesh(part, ExportFormat.STL)
assert exported.result.verified  # read back and compared with the mesh before returning
assert exported.result.sha256 == hashlib.sha256(exported.data).hexdigest()
assert export_mesh(part, ExportFormat.STL).data == exported.data  # deterministic
assert ExportFormat.STEP not in SUPPORTED_FORMATS

# Writing the file is your code's job.
with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / "part.stl"
    path.write_bytes(exported.data)
    assert path.stat().st_size == exported.result.byte_size
```

## Options and units

STL, OBJ and PLY are written in the mesh's unit unless `ExportOptions(unit=...)` asks for a conversion. GLB is always
converted to metres, and records the source unit.

```python
from shapein3d.contracts import ExportFormat, LengthUnit
from shapein3d.exporters import ExportEncoding, ExportOptions, export_mesh
from shapein3d.geometry import tessellate_box

box = tessellate_box(10, 20, 30)  # millimetres

ascii_stl = export_mesh(box, ExportFormat.STL, options=ExportOptions(ascii=True))
assert ascii_stl.result.encoding is ExportEncoding.ASCII and ascii_stl.data.startswith(b"solid")

in_metres = export_mesh(box, ExportFormat.OBJ, options=ExportOptions(unit=LengthUnit.M))
assert (in_metres.result.source_unit, in_metres.result.unit) == (LengthUnit.MM, LengthUnit.M)

glb = export_mesh(box, ExportFormat.GLB)
assert glb.data[:4] == b"glTF" and glb.result.unit is LengthUnit.M
```

GLB keeps the SDK's +Z-up axes (`axes_converted` is false in `asset.extras.shapein3d`), so a viewer that assumes glTF's
+Y-up convention shows the model lying on its side.

## Exporting to a sink

`export_mesh_to_sink(mesh, format, sink)` calls `sink.write(data)` once, after every check has passed. A sink is any
object with a `write(data: bytes)` method (the `ExportSink` protocol), for example an open binary file.

```python
import io

from shapein3d.contracts import ExportFormat
from shapein3d.exporters import export_mesh_to_sink
from shapein3d.geometry import tessellate_sphere

buffer = io.BytesIO()
result = export_mesh_to_sink(tessellate_sphere(10), ExportFormat.PLY, buffer)
assert result.byte_size == len(buffer.getvalue()) and result.verified
```

## Several parts

A file holds one mesh. Export the parts of an assembly one by one, or merge them into one mesh of separate
components:

```python
from shapein3d.contracts import ExportFormat, Transform3D, Vector3D
from shapein3d.exporters import export_mesh
from shapein3d.geometry import DeterministicTransformKernel, MeshTransformRequest, apply_mesh_transform, merge_meshes, tessellate_box

base = tessellate_box(40, 40, 4)
block = apply_mesh_transform(DeterministicTransformKernel(), MeshTransformRequest(mesh=tessellate_box(10, 10, 10), transform=Transform3D.from_translation(Vector3D(x=0, y=0, z=7))))
files = {name: export_mesh(mesh, ExportFormat.OBJ).data for name, mesh in {"base": base, "block": block}.items()}
combined = export_mesh(merge_meshes([base, block]), ExportFormat.OBJ)
assert combined.result.face_count == base.face_count + block.face_count
```

## Reading files back

The readers take bytes and a required unit, because STL, OBJ and PLY store none. A reader never repairs: malformed
input raises `MeshReadError` with a stable code.

```python
from shapein3d.contracts import ExportFormat, LengthUnit
from shapein3d.exporters import export_mesh
from shapein3d.geometry import MeshFileFormat, MeshReadLimits, read_mesh, read_stl, tessellate_box

box = tessellate_box(10, 20, 30)
data = export_mesh(box, ExportFormat.STL).data
again = read_stl(data, unit=LengthUnit.MM)
assert again.face_count == box.face_count and again.bounds == box.bounds

same = read_mesh(data, format=MeshFileFormat.STL, unit=LengthUnit.MM, limits=MeshReadLimits(max_faces=1000))
assert same == again
```

GLB is written but not read by `read_mesh`.

## Checks and failures

Before any byte is built, an empty mesh (`empty_mesh`), a mesh with degenerate or duplicate faces (`invalid_mesh`)
and `ExportLimits` bounds (`too_many_vertices`, `too_many_faces`, `output_too_large`) are refused. After building,
the output is read back and compared (`verification_failed` if, for example, two points collapse in float32). A sink
that raises gives `sink_failed`. All of these raise `MeshExportError`; see [Error handling](error-handling.md).

## Limitations

- No STEP or other solid formats, colours, normals, texture coordinates, materials, several meshes per file,
  streaming output or glTF axis conversion.
- Binary STL and GLB store float32 coordinates (relative error about `6e-8`).
- The readers do not read GLB, OBJ materials or free-form geometry.
