"""OBJ writer (text).

One ``v`` line per vertex with the shortest text that reads back to the same 64-bit float (exact), and
one ``f`` line per triangle with one-based indices in the mesh's winding. Unused vertices are kept, so
indices are the mesh's own plus one. OBJ has no unit: it is written in a leading comment line and the
reader must be told it. No normals, texture coordinates, groups or materials are written.
"""

from shapein3d.contracts import LengthUnit
from shapein3d.exporters._common import points, unit_text
from shapein3d.geometry import Mesh3D


def write_obj(mesh: Mesh3D, unit: LengthUnit) -> bytes:
    lines = [f"# ShapeIn3D OBJ unit={unit_text(unit)}"]
    lines.extend("v " + " ".join(repr(c) for c in p) for p in points(mesh))
    lines.extend(f"f {f.v0 + 1} {f.v1 + 1} {f.v2 + 1}" for f in mesh.faces)
    return ("\n".join(lines) + "\n").encode("ascii")
