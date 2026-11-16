"""Shared sample meshes and helpers for the geometry tests. Pure Python, no geometry library."""

import math

from shapein3d.contracts import Vector3D
from shapein3d.geometry import Mesh3D, TriangleFace

CONVENTION = "shapein3d_rh_z_up_v1"


def V(x: float, y: float, z: float) -> Vector3D:
    return Vector3D(x=x, y=y, z=z)


def F(a: int, b: int, c: int) -> TriangleFace:
    return TriangleFace(v0=a, v1=b, v2=c)


def mesh(vertices, faces=(), unit: str = "mm") -> Mesh3D:  # type: ignore[no-untyped-def]
    return Mesh3D(
        vertices=tuple(V(*v) if not isinstance(v, Vector3D) else v for v in vertices),
        faces=tuple(F(*f) if not isinstance(f, TriangleFace) else f for f in faces),
        unit=unit,
        coordinate_convention=CONVENTION,
    )


TETRA_VERTICES = ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1))
TETRA_FACES = ((0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3))  # counterclockwise seen from outside


def tetrahedron(unit: str = "mm") -> Mesh3D:
    """A closed tetrahedron with outward (counterclockwise) winding and volume 1/6."""
    return mesh(TETRA_VERTICES, TETRA_FACES, unit)


def translated(m: Mesh3D, dx: float, dy: float, dz: float) -> Mesh3D:
    return Mesh3D(
        vertices=tuple(V(v.x + dx, v.y + dy, v.z + dz) for v in m.vertices),
        faces=m.faces,
        unit=m.unit,
        coordinate_convention=m.coordinate_convention,
    )


def cube(unit: str = "mm") -> Mesh3D:
    """A closed unit cube of 12 triangles with outward winding (built by checking each normal)."""
    vertices = [(x, y, z) for z in (0, 1) for y in (0, 1) for x in (0, 1)]  # index = x + 2y + 4z
    quads = [(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5)]
    faces = []
    for a, b, c, d in quads:
        for tri in ((a, b, c), (a, c, d)):
            p = [vertices[i] for i in tri]
            n = cross(sub(p[1], p[0]), sub(p[2], p[0]))
            centre = tuple(sum(vertices[i][k] for i in (a, b, c, d)) / 4 - 0.5 for k in range(3))
            faces.append(tri if dot(n, centre) > 0 else (tri[0], tri[2], tri[1]))
    return mesh(vertices, faces, unit)


def sub(a, b):  # type: ignore[no-untyped-def]
    return tuple(x - y for x, y in zip(a, b, strict=True))


def dot(a, b):  # type: ignore[no-untyped-def]
    return sum(x * y for x, y in zip(a, b, strict=True))


def cross(a, b):  # type: ignore[no-untyped-def]
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def signed_volume(m: Mesh3D) -> float:
    """Signed volume of a closed mesh. Positive means the winding is outward."""
    total = 0.0
    for f in m.faces:
        a, b, c = (m.vertices[i].to_tuple() for i in f.indices)
        total += dot(a, cross(b, c)) / 6.0
    return total


def face_normal(m: Mesh3D, index: int) -> tuple[float, float, float]:
    a, b, c = (m.vertices[i].to_tuple() for i in m.faces[index].indices)
    return cross(sub(b, a), sub(c, a))


def icosphere(subdivisions: int = 0, radius: float = 1.0, unit: str = "mm") -> Mesh3D:
    """A closed, consistently wound, outward-facing sphere approximation made without any library."""
    t = (1 + math.sqrt(5)) / 2
    raw = [(-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0), (0, -1, t), (0, 1, t), (0, -1, -t), (0, 1, -t), (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1)]
    verts = [tuple(c / math.sqrt(dot(p, p)) for c in p) for p in raw]
    faces = [
        (0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8),
        (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1),
    ]
    for _ in range(subdivisions):
        cache: dict[tuple[int, int], int] = {}

        def midpoint(i: int, j: int) -> int:
            key = (min(i, j), max(i, j))
            if key not in cache:
                m = tuple((verts[i][k] + verts[j][k]) / 2 for k in range(3))
                norm = math.sqrt(dot(m, m))
                verts.append(tuple(c / norm for c in m))
                cache[key] = len(verts) - 1
            return cache[key]

        new_faces = []
        for a, b, c in faces:
            ab, bc, ca = midpoint(a, b), midpoint(b, c), midpoint(c, a)
            new_faces += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        faces = new_faces
    return mesh([tuple(c * radius for c in v) for v in verts], faces, unit)
