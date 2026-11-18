"""A content digest of a mesh, over a canonical byte encoding.

``mesh_digest(mesh)`` is the SHA-256 of ``canonical_mesh_bytes(mesh)``. The encoding is:

1. the ASCII header ``shapein3d-mesh-v1``, a newline, the unit value, a newline and the coordinate
   convention, a newline,
2. the vertex count and the face count, each an unsigned 64-bit little-endian integer,
3. every vertex in stored order as three IEEE 754 binary64 little-endian numbers (``-0.0`` is written as
   ``0.0``),
4. every face in stored order as three unsigned 64-bit little-endian indices.

Two meshes have the same digest exactly when they have the same unit, convention, vertices and faces in
the same order. Meshes that describe the same surface with another vertex or face order differ. The
digest reads the whole mesh, so it costs time proportional to its size.
"""

import hashlib
import struct

from shapein3d.contracts import ContentDigest
from shapein3d.geometry.mesh import Mesh3D

MESH_ENCODING_VERSION = 1
"""Version of the canonical mesh encoding."""


def canonical_mesh_bytes(mesh: Mesh3D) -> bytes:
    """The canonical encoding of ``mesh``. See the module documentation.

    Raises:
        TypeError: If ``mesh`` is not a ``Mesh3D``.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    header = f"shapein3d-mesh-v{MESH_ENCODING_VERSION}\n{mesh.unit.value}\n{mesh.coordinate_convention}\n".encode("ascii")
    counts = struct.pack("<QQ", mesh.vertex_count, mesh.face_count)
    coordinates = [c + 0.0 for v in mesh.vertices for c in (v.x, v.y, v.z)]
    indices = [i for f in mesh.faces for i in f.indices]
    return b"".join(
        (header, counts, struct.pack(f"<{len(coordinates)}d", *coordinates), struct.pack(f"<{len(indices)}Q", *indices))
    )


def mesh_digest(mesh: Mesh3D) -> ContentDigest:
    """The SHA-256 ``ContentDigest`` of ``canonical_mesh_bytes(mesh)``."""
    return ContentDigest(algorithm="sha256", value=hashlib.sha256(canonical_mesh_bytes(mesh)).hexdigest())
