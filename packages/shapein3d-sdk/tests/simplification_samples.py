"""Deterministic meshes for the simplification tests. Pure Python, no geometry library.

Every generator is built from fixed parameters (and, where random, a fixed seed), so a test sees the
same triangles on every run and every machine. Windings are counterclockwise seen from outside.
"""

import math
import random

from geometry_samples import cube, icosphere, mesh, translated

from shapein3d.geometry import Mesh3D


def merged(*parts: Mesh3D) -> Mesh3D:
    """The parts as one mesh with separate vertex ranges (several components)."""
    vertices: list[tuple[float, float, float]] = []
    faces: list[tuple[int, int, int]] = []
    for part in parts:
        offset = len(vertices)
        vertices += [v.to_tuple() for v in part.vertices]
        faces += [tuple(i + offset for i in f.indices) for f in part.faces]  # type: ignore[misc]
    return mesh(vertices, faces, parts[0].unit.value)


def grid_sheet(n: int, size: float = 1.0, height=lambda x, y: 0.0, unit: str = "mm") -> Mesh3D:  # type: ignore[no-untyped-def]
    """An open (n x n) grid of squares, each split into two triangles, facing +Z."""
    vertices = []
    for j in range(n + 1):
        for i in range(n + 1):
            x, y = size * i / n, size * j / n
            vertices.append((x, y, height(x, y)))
    faces = []
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            faces += [(a, a + 1, a + n + 2), (a, a + n + 2, a + n + 1)]
    return mesh(vertices, faces, unit)


def subdivided_box(n: int, size: tuple[float, float, float] = (1.0, 1.0, 1.0), unit: str = "mm") -> Mesh3D:
    """A closed box whose six faces are each an (n x n) grid: flat regions meeting at sharp 90-degree edges.

    Shared edge vertices are welded, so the mesh is watertight. It stands in for architectural geometry
    (walls, slabs): large planar areas with sharp creases.
    """
    sx, sy, sz = size
    index: dict[tuple[int, int, int], int] = {}
    vertices: list[tuple[float, float, float]] = []

    def vertex(i: int, j: int, k: int) -> int:
        key = (i, j, k)
        if key not in index:
            index[key] = len(vertices)
            vertices.append((sx * i / n, sy * j / n, sz * k / n))
        return index[key]

    faces: list[tuple[int, int, int]] = []

    def quad(a: int, b: int, c: int, d: int) -> None:  # counterclockwise seen from outside
        faces.extend(((a, b, c), (a, c, d)))

    for u in range(n):
        for v in range(n):
            quad(vertex(u, v, 0), vertex(u, v + 1, 0), vertex(u + 1, v + 1, 0), vertex(u + 1, v, 0))  # bottom, -Z
            quad(vertex(u, v, n), vertex(u + 1, v, n), vertex(u + 1, v + 1, n), vertex(u, v + 1, n))  # top, +Z
            quad(vertex(u, 0, v), vertex(u + 1, 0, v), vertex(u + 1, 0, v + 1), vertex(u, 0, v + 1))  # front, -Y
            quad(vertex(u, n, v), vertex(u, n, v + 1), vertex(u + 1, n, v + 1), vertex(u + 1, n, v))  # back, +Y
            quad(vertex(0, u, v), vertex(0, u, v + 1), vertex(0, u + 1, v + 1), vertex(0, u + 1, v))  # left, -X
            quad(vertex(n, u, v), vertex(n, u + 1, v), vertex(n, u + 1, v + 1), vertex(n, u, v + 1))  # right, +X
    return mesh(vertices, faces, unit)


def uv_sphere(lat: int, lon: int, radius: float = 1.0, unit: str = "mm") -> Mesh3D:
    """A closed latitude-longitude sphere with poles: irregular triangle sizes, denser near the poles."""
    vertices = [(0.0, 0.0, radius)]
    for i in range(1, lat):
        theta = math.pi * i / lat
        for j in range(lon):
            phi = 2 * math.pi * j / lon
            vertices.append((radius * math.sin(theta) * math.cos(phi), radius * math.sin(theta) * math.sin(phi), radius * math.cos(theta)))
    vertices.append((0.0, 0.0, -radius))
    south = len(vertices) - 1

    def ring(i: int, j: int) -> int:
        return 1 + (i - 1) * lon + (j % lon)

    faces = []
    for j in range(lon):
        faces.append((0, ring(1, j), ring(1, j + 1)))
    for i in range(1, lat - 1):
        for j in range(lon):
            a, b, c, d = ring(i, j), ring(i + 1, j), ring(i + 1, j + 1), ring(i, j + 1)
            faces += [(a, b, c), (a, c, d)]
    for j in range(lon):
        faces.append((south, ring(lat - 1, j + 1), ring(lat - 1, j)))
    return mesh(vertices, faces, unit)


def cylinder(segments: int, rings: int, radius: float = 1.0, height: float = 2.0, unit: str = "mm") -> Mesh3D:
    """A closed cylinder with fan caps: a curved side meeting two flat caps at sharp rims."""
    vertices = []
    for r in range(rings + 1):
        z = height * r / rings
        for s in range(segments):
            a = 2 * math.pi * s / segments
            vertices.append((radius * math.cos(a), radius * math.sin(a), z))
    bottom, top = len(vertices), len(vertices) + 1
    vertices += [(0.0, 0.0, 0.0), (0.0, 0.0, height)]
    faces = []
    for r in range(rings):
        for s in range(segments):
            a, b = r * segments + s, r * segments + (s + 1) % segments
            c, d = a + segments, b + segments
            faces += [(a, b, d), (a, d, c)]
    for s in range(segments):
        faces.append((bottom, (s + 1) % segments, s))
        faces.append((top, rings * segments + s, rings * segments + (s + 1) % segments))
    return mesh(vertices, faces, unit)


def open_hemisphere(subdivisions: int = 3) -> Mesh3D:
    """The upper half (z >= 0) of an icosphere: a curved open surface with one boundary loop."""
    sphere = icosphere(subdivisions)
    keep = [f for f in sphere.faces if all(sphere.vertices[i].z >= -1e-12 for i in f.indices)]
    used = sorted({i for f in keep for i in f.indices})
    remap = {old: new for new, old in enumerate(used)}
    return mesh([sphere.vertices[i].to_tuple() for i in used], [tuple(remap[i] for i in f.indices) for f in keep])


def thin_plate(n: int, thickness: float = 0.01) -> Mesh3D:
    """A closed 1 x 1 x ``thickness`` box with finely subdivided top and bottom: a thin structure."""
    return subdivided_box(n, size=(1.0, 1.0, thickness))


def noisy_sphere(subdivisions: int, amplitude: float, seed: int) -> Mesh3D:
    """An icosphere with every vertex moved radially by a seeded random fraction: irregular geometry."""
    rng = random.Random(seed)
    sphere = icosphere(subdivisions)
    vertices = []
    for v in sphere.vertices:
        s = 1.0 + rng.uniform(-amplitude, amplitude)
        vertices.append((v.x * s, v.y * s, v.z * s))
    return mesh(vertices, [f.indices for f in sphere.faces])


def scaled(m: Mesh3D, factor: float) -> Mesh3D:
    return mesh([(v.x * factor, v.y * factor, v.z * factor) for v in m.vertices], [f.indices for f in m.faces], m.unit.value)


def two_cubes_sharing_a_vertex() -> Mesh3D:
    """Two unit cubes touching at one corner: watertight, edge-manifold, one non-manifold (pinched) vertex."""
    first = subdivided_box(2)
    second = translated(subdivided_box(2), 1.0, 1.0, 1.0)
    parts = merged(first, second)
    # weld the shared corner (1, 1, 1) of the first with (1, 1, 1) of the second
    corner = next(i for i, v in enumerate(first.vertices) if v.to_tuple() == (1.0, 1.0, 1.0))
    other = first.vertex_count + next(i for i, v in enumerate(second.vertices) if v.to_tuple() == (1.0, 1.0, 1.0))
    faces = [tuple(corner if i == other else i for i in f.indices) for f in parts.faces]
    return mesh([v.to_tuple() for v in parts.vertices], faces)


__all__ = [
    "cube",
    "cylinder",
    "grid_sheet",
    "icosphere",
    "merged",
    "noisy_sphere",
    "open_hemisphere",
    "scaled",
    "subdivided_box",
    "thin_plate",
    "two_cubes_sharing_a_vertex",
    "uv_sphere",
]
