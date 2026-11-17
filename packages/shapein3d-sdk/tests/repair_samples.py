"""Deterministic defective meshes for the repair tests. Pure Python, no geometry library.

Every fixture is built from a known-good mesh by a stated change, so the test knows what a correct
repair must give back. Windings of the good meshes are counterclockwise seen from outside.
"""

import math
import random

from geometry_samples import cube, mesh, tetrahedron, translated
from simplification_samples import grid_sheet, merged, subdivided_box, two_cubes_sharing_a_vertex

from shapein3d.geometry import Mesh3D


def rebuilt(m: Mesh3D, vertices=None, faces=None) -> Mesh3D:  # type: ignore[no-untyped-def]
    """``m`` with other vertices and/or faces, given as tuples."""
    return mesh(
        [v.to_tuple() for v in m.vertices] if vertices is None else vertices,
        [f.indices for f in m.faces] if faces is None else faces,
        m.unit.value,
    )


def soup(m: Mesh3D) -> Mesh3D:
    """Every face with its own three vertices: the classic unwelded triangle soup."""
    vertices, faces = [], []
    for f in m.faces:
        base = len(vertices)
        vertices += [m.vertices[i].to_tuple() for i in f.indices]
        faces.append((base, base + 1, base + 2))
    return mesh(vertices, faces, m.unit.value)


def inverted(m: Mesh3D) -> Mesh3D:
    """Every face flipped: an inside-out mesh."""
    return rebuilt(m, faces=[f.flipped().indices for f in m.faces])


def with_flipped(m: Mesh3D, positions: set[int]) -> Mesh3D:
    """The faces at ``positions`` flipped."""
    return rebuilt(m, faces=[f.flipped().indices if i in positions else f.indices for i, f in enumerate(m.faces)])


def without(m: Mesh3D, positions: set[int]) -> Mesh3D:
    """The faces at ``positions`` removed; the vertices are kept."""
    return rebuilt(m, faces=[f.indices for i, f in enumerate(m.faces) if i not in positions])


def with_extra_vertices(m: Mesh3D, points: list[tuple[float, float, float]]) -> Mesh3D:
    """Unreferenced (isolated) vertices appended."""
    return rebuilt(m, vertices=[v.to_tuple() for v in m.vertices] + points)


def hollow_cube() -> Mesh3D:
    """A unit cube with a cube-shaped cavity of side 0.5; both shells wound outward (the inner one wrongly)."""
    inner = mesh([tuple(0.25 + 0.5 * c for c in v.to_tuple()) for v in cube().vertices], [f.indices for f in cube().faces])
    return merged(cube(), inner)


def three_level_nest() -> Mesh3D:
    """A shell, a cavity inside it and an island inside the cavity, all wound outward."""
    def scaled_cube(low: float, side: float) -> Mesh3D:
        return mesh([tuple(low + side * c for c in v.to_tuple()) for v in cube().vertices], [f.indices for f in cube().faces])

    return merged(scaled_cube(0.0, 9.0), scaled_cube(2.0, 5.0), scaled_cube(4.0, 1.0))


def touching_nested_cubes() -> Mesh3D:
    """A half-size cube sitting in the corner of a unit cube: the shells touch, so nesting is unclear."""
    inner = mesh([tuple(0.5 * c for c in v.to_tuple()) for v in cube().vertices], [f.indices for f in cube().faces])
    return merged(cube(), inner)


def parallel_sheets(gap: float, n: int = 4) -> Mesh3D:
    """Two identical open sheets a small distance apart: distinct surfaces that a weld must not join."""
    lower = grid_sheet(n)
    upper = mesh([(v.x, v.y, gap) for v in lower.vertices], [f.indices for f in lower.faces])
    return merged(lower, upper)


def thin_plate(thickness: float = 0.01, n: int = 2) -> Mesh3D:
    return subdivided_box(n, size=(1.0, 1.0, thickness))


def jittered_soup(m: Mesh3D, amount: float, seed: int) -> Mesh3D:
    """A triangle soup whose duplicated corners are moved by at most ``amount`` per coordinate."""
    rng = random.Random(seed)
    s = soup(m)
    return rebuilt(s, vertices=[tuple(c + rng.uniform(-amount, amount) for c in v.to_tuple()) for v in s.vertices])


def fin() -> Mesh3D:
    """Three triangles sharing one edge: a non-manifold edge."""
    return mesh([(0, 0, 0), (1, 0, 0), (0.5, 1, 0), (0.5, -1, 0), (0.5, 0, 1)], [(0, 1, 2), (1, 0, 3), (0, 1, 4)])


def two_cubes_sharing_an_edge() -> Mesh3D:
    """Two unit cubes, unwelded, that touch along one edge. Welding them would create a non-manifold edge."""
    return merged(cube(), translated(cube(), 1.0, 1.0, 0.0))


def mobius_strip(segments: int = 12) -> Mesh3D:
    """An open, non-orientable strip with a half twist."""
    vertices = []
    for i in range(segments):
        t = 2 * math.pi * i / segments
        for u in (-0.3, 0.3):
            r = 1 + u * math.cos(t / 2)
            vertices.append((r * math.cos(t), r * math.sin(t), u * math.sin(t / 2)))
    faces = []
    for i in range(segments):
        a, b = 2 * i, 2 * i + 1
        if i + 1 < segments:
            c, d = 2 * (i + 1), 2 * (i + 1) + 1
        else:
            c, d = 1, 0  # the half twist swaps the rails
        faces += [(a, c, d), (a, d, b)]
    return mesh(vertices, faces)


def bowtie_cone() -> Mesh3D:
    """Four triangles from an apex to a planar bowtie: the boundary does not project to a simple polygon."""
    return mesh([(0, 0, 0), (1, 1, 0), (1, 0, 0), (0, 1, 0), (0.5, 0.5, 1)], [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)])


def cube_with_hole_through_a_vertex() -> Mesh3D:
    """A subdivided box missing two faces that meet at one vertex only: one boundary through a vertex twice."""
    box = subdivided_box(2)
    # faces 0 and 1 are the two halves of one bottom square; find another bottom face touching it at one vertex
    first = set(box.faces[0].indices) | set(box.faces[1].indices)
    for i, f in enumerate(box.faces):
        if i > 1 and len(first & set(f.indices)) == 1 and all(box.vertices[v].z == 0 for v in f.indices):
            return without(box, {0, 1, i})
    raise AssertionError("fixture construction failed")


__all__ = [
    "bowtie_cone", "cube", "cube_with_hole_through_a_vertex", "fin", "grid_sheet", "hollow_cube", "inverted", "jittered_soup",
    "merged", "mesh", "mobius_strip", "parallel_sheets", "rebuilt", "soup", "subdivided_box", "tetrahedron", "thin_plate",
    "three_level_nest", "touching_nested_cubes", "translated", "two_cubes_sharing_a_vertex", "two_cubes_sharing_an_edge",
    "with_extra_vertices", "with_flipped", "without",
]
