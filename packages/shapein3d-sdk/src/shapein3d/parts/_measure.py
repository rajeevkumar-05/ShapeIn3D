"""Measurements on built meshes for the checks: separate pieces, faces with their normals and areas, and whether a
point is inside a solid.

``Solid.inside`` is a floating-point ray test, used only to probe wall thicknesses to 0.01 mm. It counts the
crossings of a ray from the point along a slightly tilted +x direction (odd: inside). A ray that passes within
1e-9 of an edge or a vertex, or runs in a face's plane, is retried along the next of three fixed directions; when
all three are degenerate the answer is ``None`` (undecided), never a guess. A point on the surface is not inside.
A grid over the Y-Z boxes of the faces limits each ray to the faces it can meet. Everything is plain float
arithmetic in a fixed order, so the same mesh and point always give the same answer.
"""

import math
from dataclasses import dataclass

from shapein3d.contracts import Vector3D
from shapein3d.geometry import Mesh3D, TriangleFace

Point = tuple[float, float, float]

_EDGE = 1e-9
"""Barycentric margin within which a ray counts as passing through an edge or a vertex (degenerate)."""
_SURFACE = 1e-9
"""Distance in mm within which a point counts as lying on a face."""
_TILTS = ((0.0137, 0.0091), (-0.0113, 0.0157), (0.0071, -0.0129))
"""The rays' y and z slopes: each ray runs along (1, dy, dz)."""
_CELLS = 64
"""Grid cells along the larger of the mesh's y and z extents."""


@dataclass(frozen=True)
class Face:
    """One face of a mesh with a non-zero area."""

    normal: Point
    """The unit outward normal."""
    area: float
    """The area in mm2."""
    centroid: Point
    corners: tuple[Point, Point, Point]


def faces(mesh: Mesh3D) -> list[Face]:
    """Every face of ``mesh`` with a non-zero area, in mesh order."""
    points = [(v.x, v.y, v.z) for v in mesh.vertices]
    out: list[Face] = []
    for face in mesh.faces:
        a, b, c = points[face.v0], points[face.v1], points[face.v2]
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        length = math.sqrt(nx * nx + ny * ny + nz * nz)
        if length == 0.0:
            continue
        centroid = ((a[0] + b[0] + c[0]) / 3, (a[1] + b[1] + c[1]) / 3, (a[2] + b[2] + c[2]) / 3)
        out.append(Face((nx / length, ny / length, nz / length), length / 2, centroid, (a, b, c)))
    return out


def pieces(mesh: Mesh3D) -> tuple[Mesh3D, ...]:
    """The separate pieces of ``mesh`` (faces connected through shared vertices), in the order of their first face.

    A mesh of one piece is returned unchanged; otherwise each piece is a new mesh with only its own vertices, in
    their original order.
    """
    parent = list(range(mesh.vertex_count))

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for face in mesh.faces:
        first = root(face.v0)
        for other in (face.v1, face.v2):
            top = root(other)
            if top != first:
                parent[max(top, first)] = min(top, first)
                first = min(top, first)
    groups: dict[int, list[TriangleFace]] = {}
    for face in mesh.faces:
        groups.setdefault(root(face.v0), []).append(face)
    if len(groups) <= 1:
        return (mesh,)
    out: list[Mesh3D] = []
    for group in groups.values():
        used = sorted({index for face in group for index in face.indices})
        new = {old: position for position, old in enumerate(used)}
        out.append(
            Mesh3D(
                vertices=tuple(mesh.vertices[index] for index in used),
                faces=tuple(TriangleFace(v0=new[f.v0], v1=new[f.v1], v2=new[f.v2]) for f in group),
                unit=mesh.unit,
                coordinate_convention=mesh.coordinate_convention,
            )
        )
    return tuple(out)


def signed_volume(mesh: Mesh3D) -> float:
    """The signed volume in mm3: positive for an outward-wound piece, negative for a closed hollow inside a solid."""
    points = [(v.x, v.y, v.z) for v in mesh.vertices]
    total = 0.0
    for face in mesh.faces:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = points[face.v0], points[face.v1], points[face.v2]
        total += ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx)
    return total / 6


def box_of(mesh: Mesh3D) -> tuple[Point, Point]:
    """The lowest and highest corner of the mesh's bounding box. The mesh must have vertices."""
    bounds = mesh.bounds
    assert bounds is not None
    low, high = bounds.min_corner, bounds.max_corner
    return (low.x, low.y, low.z), (high.x, high.y, high.z)


def vector(point: Point) -> Vector3D:
    return Vector3D(x=point[0], y=point[1], z=point[2])


class Solid:
    """Whether points are strictly inside one closed mesh. See the module documentation."""

    def __init__(self, mesh: Mesh3D) -> None:
        points = [(v.x, v.y, v.z) for v in mesh.vertices]
        self._triangles = [(points[f.v0], points[f.v1], points[f.v2]) for f in mesh.faces]
        self._low, self._high = box_of(mesh)
        size = max(self._high[1] - self._low[1], self._high[2] - self._low[2])
        self._cell = size / _CELLS if size > 0 else 1.0
        self._max_x = [max(a[0], b[0], c[0]) for a, b, c in self._triangles]
        self._grid: dict[tuple[int, int], list[int]] = {}
        for index, (a, b, c) in enumerate(self._triangles):
            j0, j1 = self._cell_range(min(a[1], b[1], c[1]), max(a[1], b[1], c[1]), 1)
            k0, k1 = self._cell_range(min(a[2], b[2], c[2]), max(a[2], b[2], c[2]), 2)
            for j in range(j0, j1 + 1):
                for k in range(k0, k1 + 1):
                    self._grid.setdefault((j, k), []).append(index)

    def _cell_range(self, low: float, high: float, axis: int) -> tuple[int, int]:
        origin, cell = self._low[axis], self._cell
        return math.floor((low - origin) / cell), math.floor((high - origin) / cell)

    def inside(self, point: Point) -> bool | None:
        """True if ``point`` is strictly inside, False if it is outside or on the surface, None if undecided."""
        low, high = self._low, self._high
        if not all(low[axis] <= point[axis] <= high[axis] for axis in range(3)):
            return False
        for tilt in _TILTS:
            crossings = self._cast(point, tilt)
            if crossings is not None:
                return crossings % 2 == 1 if crossings >= 0 else False
        return None

    def _cast(self, point: Point, tilt: tuple[float, float]) -> int | None:
        """The number of faces the ray crosses; -1 if the point is on a face; None if the ray is degenerate."""
        px, py, pz = point
        dy, dz = tilt
        reach = self._high[0] - px + 1.0
        y0, y1 = sorted((py, py + dy * reach))
        z0, z1 = sorted((pz, pz + dz * reach))
        j0, j1 = self._cell_range(y0, y1, 1)
        k0, k1 = self._cell_range(z0, z1, 2)
        candidates: set[int] = set()
        for j in range(j0, j1 + 1):
            for k in range(k0, k1 + 1):
                candidates.update(self._grid.get((j, k), ()))
        crossings = 0
        for index in sorted(candidates):
            if self._max_x[index] < px:
                continue
            hit = _hit(self._triangles[index], point, (1.0, dy, dz))
            if hit is None:
                return None
            if hit < 0:
                return -1
            crossings += hit
        return crossings


def _hit(triangle: tuple[Point, Point, Point], origin: Point, direction: Point) -> int | None:
    """1 if the ray crosses the triangle's interior ahead of ``origin``, 0 if it misses, -1 if ``origin`` lies on the
    triangle, None if the ray passes through an edge or a vertex or runs in the triangle's plane."""
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = triangle
    ox, oy, oz = origin
    dx, dy, dz = direction
    e1x, e1y, e1z = bx - ax, by - ay, bz - az
    e2x, e2y, e2z = cx - ax, cy - ay, cz - az
    hx, hy, hz = dy * e2z - dz * e2y, dz * e2x - dx * e2z, dx * e2y - dy * e2x
    det = e1x * hx + e1y * hy + e1z * hz
    sx, sy, sz = ox - ax, oy - ay, oz - az
    nx, ny, nz = e1y * e2z - e1z * e2y, e1z * e2x - e1x * e2z, e1x * e2y - e1y * e2x
    norm = math.sqrt(nx * nx + ny * ny + nz * nz)
    if norm == 0.0:
        return 0  # a face with no area has no interior to cross
    if abs(det) <= 1e-12 * norm:
        # The ray runs parallel to the plane: degenerate only if it runs in the plane.
        return None if abs(sx * nx + sy * ny + sz * nz) <= _SURFACE * norm else 0
    u = (sx * hx + sy * hy + sz * hz) / det
    qx, qy, qz = sy * e1z - sz * e1y, sz * e1x - sx * e1z, sx * e1y - sy * e1x
    v = (dx * qx + dy * qy + dz * qz) / det
    if u < -_EDGE or v < -_EDGE or u + v > 1.0 + _EDGE:
        return 0
    t = (e2x * qx + e2y * qy + e2z * qz) / det
    distance = t * math.sqrt(dx * dx + dy * dy + dz * dz)
    if abs(distance) <= _SURFACE:
        return -1
    if distance < 0:
        return 0
    if u <= _EDGE or v <= _EDGE or u + v >= 1.0 - _EDGE:
        return None
    return 1
