"""Export one mesh to every supported format, write the files and read them back, with the base installation only.

Usage::

    python export_formats.py               # writes export-out/bracket.{stl,obj,ply,glb} and export-out/bracket-ascii.stl
    python export_formats.py OUTPUT_DIR

The SDK returns bytes and never opens a file; this script decides where they go. Each export is verified by reading
it back before the bytes are returned. The script then reads the STL, OBJ and PLY files again with an explicit unit
(those formats store none), shows that STEP is refused with a stable code, and prints the size and SHA-256 of each
file. Needs only ``pip install shapein3d-sdk``. See docs/sdk/guides/exporting.md.
"""

from __future__ import annotations

import sys
from pathlib import Path

from shapein3d.contracts import ExportFormat, LengthUnit, Transform3D, Vector3D
from shapein3d.exporters import SUPPORTED_FORMATS, ExportOptions, MeshExportError, export_mesh
from shapein3d.geometry import (
    DeterministicTransformKernel,
    MeshFileFormat,
    MeshTransformRequest,
    apply_mesh_transform,
    merge_meshes,
    read_mesh,
    tessellate_box,
)

READ_BACK = {ExportFormat.STL: MeshFileFormat.STL, ExportFormat.OBJ: MeshFileFormat.OBJ, ExportFormat.PLY: MeshFileFormat.PLY}


def main(argv: list[str]) -> int:
    out = Path(argv[0] if argv else "export-out")
    out.mkdir(parents=True, exist_ok=True)

    # An L-shaped bracket made of two boxes (separate components in one mesh; no Boolean union needed for export).
    foot = tessellate_box(40, 20, 4)
    wall = apply_mesh_transform(
        DeterministicTransformKernel(),
        MeshTransformRequest(mesh=tessellate_box(4, 20, 30), transform=Transform3D.from_translation(Vector3D(x=-18, y=0, z=17))),
    )
    bracket = merge_meshes([foot, wall])

    for export_format in SUPPORTED_FORMATS:
        exported = export_mesh(bracket, export_format)
        path = out / f"bracket.{export_format.value.lower()}"
        path.write_bytes(exported.data)
        r = exported.result
        print(f"{path.name:<12} {r.encoding.value:<6} {r.byte_size:>6} bytes  unit {r.unit.value}  verified {r.verified}  sha256 {r.sha256[:12]}")
        if export_format in READ_BACK:
            again = read_mesh(path.read_bytes(), format=READ_BACK[export_format], unit=LengthUnit.MM)
            assert again.face_count == bracket.face_count and again.bounds == bracket.bounds

    ascii_stl = export_mesh(bracket, ExportFormat.STL, options=ExportOptions(ascii=True))
    (out / "bracket-ascii.stl").write_bytes(ascii_stl.data)
    print(f"bracket-ascii.stl {ascii_stl.result.byte_size} bytes")

    try:
        export_mesh(bracket, ExportFormat.STEP)
    except MeshExportError as error:
        print(f"STEP: refused with code {error.code.value}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
