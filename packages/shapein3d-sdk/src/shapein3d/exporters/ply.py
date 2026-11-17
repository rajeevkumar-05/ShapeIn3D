"""PLY writer: ``binary_little_endian`` by default, ASCII on request.

Vertices are written as 64-bit floats (``double``), so both encodings are exact. Faces are a list property
``vertex_indices`` with an ``uchar`` count of 3 and ``int`` indices, in the mesh's winding. PLY has no unit:
it is written in a header comment and the reader must be told it.
"""

import struct

from shapein3d.contracts import LengthUnit
from shapein3d.exporters._common import pack, points, unit_text
from shapein3d.geometry import Mesh3D

_HEADER_FIELDS = (
    "property double x",
    "property double y",
    "property double z",
)


def _header(mesh: Mesh3D, unit: LengthUnit, ascii: bool) -> bytes:
    encoding = "ascii" if ascii else "binary_little_endian"
    lines = [
        "ply",
        f"format {encoding} 1.0",
        f"comment ShapeIn3D PLY unit={unit_text(unit)}",
        f"element vertex {len(mesh.vertices)}",
        *_HEADER_FIELDS,
        f"element face {len(mesh.faces)}",
        "property list uchar int vertex_indices",
        "end_header",
    ]
    return ("\n".join(lines) + "\n").encode("ascii")


def binary_size(vertex_count: int, face_count: int, header_size: int) -> int:
    return header_size + 24 * vertex_count + 13 * face_count


def write_ply(mesh: Mesh3D, unit: LengthUnit, *, ascii: bool) -> bytes:
    header = _header(mesh, unit, ascii)
    pts = points(mesh)
    if ascii:
        body = [" ".join(repr(c) for c in p) for p in pts]
        body.extend(f"3 {f.v0} {f.v1} {f.v2}" for f in mesh.faces)
        return header + ("\n".join(body) + "\n" if body else "").encode("ascii")
    chunks = [header]
    chunks.extend(pack("<3d", *p) for p in pts)
    chunks.extend(struct.pack("<B3i", 3, f.v0, f.v1, f.v2) for f in mesh.faces)
    return b"".join(chunks)


def header_size(mesh: Mesh3D, unit: LengthUnit) -> int:
    return len(_header(mesh, unit, False))
