"""Test-only writers that produce STL, OBJ and PLY bytes from a Mesh3D. Pure Python."""

import struct

from shapein3d.geometry import Mesh3D


def stl_binary(m: Mesh3D, header: bytes = b"binary stl") -> bytes:
    out = bytearray(header.ljust(80, b" ") + struct.pack("<I", m.face_count))
    for f in m.faces:
        p = [m.vertices[i] for i in f.indices]
        out += struct.pack("<12fH", 0, 0, 0, *[c for v in p for c in (v.x, v.y, v.z)], 0)
    return bytes(out)


def stl_ascii(m: Mesh3D, name: str = "part") -> bytes:
    lines = [f"solid {name}"]
    for f in m.faces:
        lines += ["facet normal 0 0 0", "  outer loop"]
        lines += [f"    vertex {m.vertices[i].x!r} {m.vertices[i].y!r} {m.vertices[i].z!r}" for i in f.indices]
        lines += ["  endloop", "endfacet"]
    lines.append(f"endsolid {name}")
    return ("\n".join(lines) + "\n").encode()


def obj_text(m: Mesh3D) -> bytes:
    lines = ["# test"] + [f"v {v.x!r} {v.y!r} {v.z!r}" for v in m.vertices]
    lines += [f"f {f.v0 + 1} {f.v1 + 1} {f.v2 + 1}" for f in m.faces]
    return ("\n".join(lines) + "\n").encode()


def ply_ascii(m: Mesh3D) -> bytes:
    head = [
        "ply", "format ascii 1.0", f"element vertex {m.vertex_count}",
        "property float x", "property float y", "property float z",
        f"element face {m.face_count}", "property list uchar int vertex_indices", "end_header",
    ]  # fmt: skip
    body = [f"{v.x!r} {v.y!r} {v.z!r}" for v in m.vertices] + [f"3 {f.v0} {f.v1} {f.v2}" for f in m.faces]
    return ("\n".join(head + body) + "\n").encode()


def ply_binary(m: Mesh3D) -> bytes:
    head = (
        "ply\nformat binary_little_endian 1.0\n"
        f"element vertex {m.vertex_count}\nproperty double x\nproperty double y\nproperty double z\n"
        f"element face {m.face_count}\nproperty list uchar uint vertex_indices\nend_header\n"
    ).encode()
    body = b"".join(struct.pack("<3d", v.x, v.y, v.z) for v in m.vertices)
    body += b"".join(struct.pack("<B3I", 3, *f.indices) for f in m.faces)
    return head + body
