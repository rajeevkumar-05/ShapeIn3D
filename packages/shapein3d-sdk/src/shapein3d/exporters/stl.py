"""STL writer. Binary by default, ASCII on request.

Binary STL stores 32-bit floats, so coordinates are rounded to float32 (relative error about 6e-8) and
a value beyond float32 range is ``value_out_of_range``. ASCII STL writes the shortest text that reads back
to the same 64-bit float, so it is exact. STL has no shared vertices: each facet carries its three corners,
and ``vertex_count`` of the result is three per facet. The format has no unit: the unit is written into the
80-byte binary header (as text, after ``ShapeIn3D STL unit=``) or the ASCII solid name and the reader must
be told it. Normals are computed from the winding.
"""

import struct

from shapein3d.contracts import LengthUnit
from shapein3d.exporters._common import clean, face_corners, normal, pack, unit_text
from shapein3d.geometry import Mesh3D

HEADER_SIZE = 80
_FACET = "<12fH"


def binary_size(face_count: int) -> int:
    return 84 + 50 * face_count


def write_binary_stl(mesh: Mesh3D, unit: LengthUnit) -> bytes:
    header = f"ShapeIn3D STL unit={unit_text(unit)}".encode("ascii").ljust(HEADER_SIZE, b"\0")
    chunks = [header, struct.pack("<I", len(mesh.faces))]
    for corners in face_corners(mesh):
        flat = [*normal(corners), *(c for corner in corners for c in corner)]
        chunks.append(pack(_FACET, *flat, 0))
    return b"".join(chunks)


def write_ascii_stl(mesh: Mesh3D, unit: LengthUnit) -> bytes:
    name = f"shapein3d unit={unit_text(unit)}"
    lines = [f"solid {name}"]
    for corners in face_corners(mesh):
        lines.append("  facet normal " + " ".join(repr(clean(c)) for c in normal(corners)))
        lines.append("    outer loop")
        for corner in corners:
            lines.append("      vertex " + " ".join(repr(clean(c)) for c in corner))
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append(f"endsolid {name}")
    return ("\n".join(lines) + "\n").encode("ascii")
