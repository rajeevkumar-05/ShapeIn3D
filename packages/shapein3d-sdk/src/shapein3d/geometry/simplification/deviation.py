"""Sampled, two-sided distance between two triangle surfaces. Pure Python, independent of any kernel.

``measure_surface_deviation(reference, candidate)`` estimates how far apart two surfaces are, for
example a mesh and its simplification. It uses only the stored coordinates and the standard
library, so it can check any kernel's output, including the SDK's own.

Method
------
In each direction (``forward``: points on the reference, distances to the candidate surface;
``backward``: points on the candidate, distances to the reference surface) the sample points are:

- ``surface_samples`` points spread over the triangles in proportion to their area: systematic
  sampling along the cumulative area with one seeded random offset, and seeded uniform barycentric
  coordinates inside each chosen triangle;
- the referenced vertices of the sampled mesh, all of them when there are at most
  ``surface_samples``, otherwise a seeded random subset of that size. Vertices are where the
  largest distances of a simplification usually are.

For every sample the distance to the nearest point of the other surface is computed exactly in
floating point (closest point on each triangle, Ericson 2005), using a uniform grid with an
expanding search that stops only when no unseen triangle can be closer, so the nearest triangle is
never missed. The reported values are:

``*_max``
    The largest sampled distance, over area and vertex samples.
``*_mean`` and ``*_rms``
    The mean and root mean square over the area samples only, which are unbiased estimates of the
    mean and RMS distance over the surface.
``hausdorff_estimate``
    ``max(forward_max, backward_max)``: a sampled estimate of the symmetric Hausdorff distance.

What it is and is not
---------------------
Each sampled distance is exact up to float rounding, so every ``*_max`` and the Hausdorff estimate
are **lower bounds** of the true values: a deviation that falls between samples is not seen. The
blind spots are features smaller than the sample spacing (about ``sqrt(area / surface_samples)``),
such as a thin spike that no sample hits. More samples narrow them; nothing removes them. The
result is deterministic: the same meshes, sample count and seed give the same numbers.

Cost and limits
---------------
About ``2 * surface_samples`` queries per direction, each testing the triangles near the query
point; the total number of point-triangle tests is bounded by ``max_point_triangle_tests``. When the
bound is reached the result has status ``indeterminate`` with reason ``work_budget`` and no values.
Memory is linear in the face counts. Coordinates are scaled by a power of two before measuring, so
very large or very small meshes neither overflow nor underflow.
"""

import bisect
import math
import random

from pydantic import Field

from shapein3d.contracts import ContractModel
from shapein3d.geometry.intersections import AnalysisStatus, IndeterminateReason
from shapein3d.geometry.mesh import Mesh3D

Point = tuple[float, float, float]

DEFAULT_SURFACE_SAMPLES = 4096
DEFAULT_MAX_POINT_TRIANGLE_TESTS = 50_000_000
_MAX_GRID_ENTRIES_PER_FACE = 8


class SurfaceDeviation(ContractModel):
    """Sampled distances between two surfaces, in the meshes' unit. See ``measure_surface_deviation``."""

    status: AnalysisStatus = Field(description="'complete', or 'indeterminate' when a limit stopped the measurement.")
    reason: IndeterminateReason | None = Field(default=None, description="Why the measurement stopped. None when complete.")
    surface_samples: int = Field(strict=True, ge=1, description="Area samples requested per direction.")
    seed: int = Field(strict=True, ge=0, description="Seed of the sampling.")
    forward_sample_count: int = Field(strict=True, ge=0, description="Points measured on the reference (area plus vertex samples).")
    backward_sample_count: int = Field(strict=True, ge=0, description="Points measured on the candidate (area plus vertex samples).")
    point_triangle_tests: int = Field(strict=True, ge=0, description="Exact point-triangle distance evaluations made.")
    forward_max: float | None = Field(default=None, ge=0, description="Largest distance from a reference sample to the candidate surface.")
    forward_mean: float | None = Field(default=None, ge=0, description="Mean distance of the reference's area samples.")
    forward_rms: float | None = Field(default=None, ge=0, description="Root mean square distance of the reference's area samples.")
    backward_max: float | None = Field(default=None, ge=0, description="Largest distance from a candidate sample to the reference surface.")
    backward_mean: float | None = Field(default=None, ge=0, description="Mean distance of the candidate's area samples.")
    backward_rms: float | None = Field(default=None, ge=0, description="Root mean square distance of the candidate's area samples.")
    hausdorff_estimate: float | None = Field(
        default=None, ge=0, description="max(forward_max, backward_max): a lower bound of the symmetric Hausdorff distance."
    )
    relative_hausdorff_estimate: float | None = Field(
        default=None, ge=0, description="hausdorff_estimate divided by the diagonal of the reference's bounding box."
    )

    @property
    def is_complete(self) -> bool:
        """Whether the measurement ran to the end."""
        return self.status == AnalysisStatus.COMPLETE


class _Budget:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.used = 0


class _BudgetExceeded(Exception):
    pass


def _sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Point, b: Point) -> Point:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _segment_distance2(p: Point, a: Point, b: Point) -> float:
    ab = _sub(b, a)
    length2 = _dot(ab, ab)
    ap = _sub(p, a)
    if length2 == 0.0:
        return _dot(ap, ap)
    t = min(1.0, max(0.0, _dot(ap, ab) / length2))
    d = (ap[0] - t * ab[0], ap[1] - t * ab[1], ap[2] - t * ab[2])
    return _dot(d, d)


def point_triangle_distance2(p: Point, a: Point, b: Point, c: Point) -> float:
    """Squared distance from ``p`` to the closest point of the triangle ``abc`` (Ericson 2005, 5.1.5).

    A triangle of zero area is treated as the union of its three edges.
    """
    ab, ac, ap = _sub(b, a), _sub(c, a), _sub(p, a)
    n = _cross(ab, ac)
    if _dot(n, n) == 0.0:
        return min(_segment_distance2(p, a, b), _segment_distance2(p, b, c), _segment_distance2(p, c, a))
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    if d1 <= 0.0 and d2 <= 0.0:
        return _dot(ap, ap)
    bp = _sub(p, b)
    d3, d4 = _dot(ab, bp), _dot(ac, bp)
    if d3 >= 0.0 and d4 <= d3:
        return _dot(bp, bp)
    vc = d1 * d4 - d3 * d2
    if vc <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
        v = d1 / (d1 - d3)
        q = (ap[0] - v * ab[0], ap[1] - v * ab[1], ap[2] - v * ab[2])
        return _dot(q, q)
    cp = _sub(p, c)
    d5, d6 = _dot(ab, cp), _dot(ac, cp)
    if d6 >= 0.0 and d5 <= d6:
        return _dot(cp, cp)
    vb = d5 * d2 - d1 * d6
    if vb <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
        w = d2 / (d2 - d6)
        q = (ap[0] - w * ac[0], ap[1] - w * ac[1], ap[2] - w * ac[2])
        return _dot(q, q)
    va = d3 * d6 - d5 * d4
    if va <= 0.0 and d4 - d3 >= 0.0 and d5 - d6 >= 0.0:
        w = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        bc = _sub(c, b)
        q = (bp[0] - w * bc[0], bp[1] - w * bc[1], bp[2] - w * bc[2])
        return _dot(q, q)
    denominator = va + vb + vc
    v, w = vb / denominator, vc / denominator
    q = (ap[0] - ab[0] * v - ac[0] * w, ap[1] - ab[1] * v - ac[1] * w, ap[2] - ab[2] * v - ac[2] * w)
    return _dot(q, q)


class _Surface:
    """The triangles of one mesh in a uniform grid, for nearest-distance queries."""

    def __init__(self, triangles: list[tuple[Point, Point, Point]], area: float) -> None:
        self.triangles = triangles
        low = [min(min(t[0][k], t[1][k], t[2][k]) for t in triangles) for k in range(3)]
        high = [max(max(t[0][k], t[1][k], t[2][k]) for t in triangles) for k in range(3)]
        extent = max(high[k] - low[k] for k in range(3))
        size = math.sqrt(area / len(triangles)) if area > 0 else 0.0
        size = max(size, extent * 1e-6, 1e-300)
        limit = _MAX_GRID_ENTRIES_PER_FACE * len(triangles) + 1024
        while True:
            boxes = []
            total = 0
            for a, b, c in triangles:
                lo = tuple(math.floor((min(a[k], b[k], c[k]) - low[k]) / size) for k in range(3))
                hi = tuple(math.floor((max(a[k], b[k], c[k]) - low[k]) / size) for k in range(3))
                boxes.append((lo, hi))
                total += (hi[0] - lo[0] + 1) * (hi[1] - lo[1] + 1) * (hi[2] - lo[2] + 1)
            if total <= limit:
                break
            size *= 2.0
        self.size = size
        self.origin = low
        cells: dict[tuple[int, int, int], list[int]] = {}
        for index, (lo, hi) in enumerate(boxes):
            for x in range(lo[0], hi[0] + 1):
                for y in range(lo[1], hi[1] + 1):
                    for z in range(lo[2], hi[2] + 1):
                        cells.setdefault((x, y, z), []).append(index)
        self.cells = cells
        self.cell_low = tuple(min(key[k] for key in cells) for k in range(3))
        self.cell_high = tuple(max(key[k] for key in cells) for k in range(3))
        self.boxes = [
            (min(a[0], b[0], c[0]), min(a[1], b[1], c[1]), min(a[2], b[2], c[2]),
             max(a[0], b[0], c[0]), max(a[1], b[1], c[1]), max(a[2], b[2], c[2]))
            for a, b, c in triangles
        ]
        self.visited = [-1] * len(triangles)
        self.query = 0

    def _margin(self, p: Point, centre: tuple[int, ...], radius: int) -> float:
        """Distance from ``p`` to the nearest cell outside the searched block that can hold a triangle.

        A side of the block that reaches past the occupied cells has nothing beyond it. A small slack
        covers the rounding of the cell coordinates, so the bound never claims more than it knows.
        """
        size, origin, lo, hi = self.size, self.origin, self.cell_low, self.cell_high
        margin = math.inf
        for k in range(3):
            if centre[k] - radius > lo[k]:
                margin = min(margin, p[k] - (origin[k] + (centre[k] - radius) * size))
            if centre[k] + radius < hi[k]:
                margin = min(margin, origin[k] + (centre[k] + radius + 1) * size - p[k])
        return margin - 1e-9 * size

    def distance(self, p: Point, budget: _Budget) -> float:
        """Distance from ``p`` to the nearest point of the surface."""
        self.query += 1
        query = self.query
        size, origin = self.size, self.origin
        centre = tuple(math.floor((p[k] - origin[k]) / size) for k in range(3))
        lo, hi = self.cell_low, self.cell_high
        radius = max(max(lo[k] - centre[k], centre[k] - hi[k], 0) for k in range(3))
        best = math.inf
        triangles, cells, visited, boxes = self.triangles, self.cells, self.visited, self.boxes
        px, py, pz = p
        while True:
            x0, x1 = max(centre[0] - radius, lo[0]), min(centre[0] + radius, hi[0])
            y0, y1 = max(centre[1] - radius, lo[1]), min(centre[1] + radius, hi[1])
            z0, z1 = max(centre[2] - radius, lo[2]), min(centre[2] + radius, hi[2])
            for x in range(x0, x1 + 1):
                x_edge = abs(x - centre[0]) == radius
                for y in range(y0, y1 + 1):
                    if x_edge or abs(y - centre[1]) == radius:
                        zs: range | tuple[int, ...] = range(z0, z1 + 1)
                    else:
                        zs = tuple(z for z in {centre[2] - radius, centre[2] + radius} if z0 <= z <= z1)
                    for z in zs:
                        for index in cells.get((x, y, z), ()):
                            if visited[index] == query:
                                continue
                            visited[index] = query
                            budget.used += 1
                            if budget.used > budget.limit:
                                raise _BudgetExceeded
                            box = boxes[index]
                            dx = box[0] - px if px < box[0] else (px - box[3] if px > box[3] else 0.0)
                            dy = box[1] - py if py < box[1] else (py - box[4] if py > box[4] else 0.0)
                            dz = box[2] - pz if pz < box[2] else (pz - box[5] if pz > box[5] else 0.0)
                            if dx * dx + dy * dy + dz * dz > best:
                                continue  # the whole triangle is farther than the best so far
                            a, b, c = triangles[index]
                            d2 = point_triangle_distance2(p, a, b, c)
                            if d2 < best:
                                best = d2
            if all(centre[k] - radius <= lo[k] and centre[k] + radius >= hi[k] for k in range(3)):
                return math.sqrt(best)
            margin = self._margin(p, centre, radius)
            if margin > 0 and best <= margin * margin:
                return math.sqrt(best)
            radius += 1


def _area(a: Point, b: Point, c: Point) -> float:
    n = _cross(_sub(b, a), _sub(c, a))
    return math.sqrt(_dot(n, n)) / 2.0


def _samples(
    points: list[Point], faces: list[tuple[int, int, int]], count: int, rng: random.Random
) -> tuple[list[Point], list[Point]]:
    """Area samples and vertex samples of one surface. See the module documentation."""
    areas = [_area(points[a], points[b], points[c]) for a, b, c in faces]
    cumulative = []
    running = 0.0
    for value in areas:
        running += value
        cumulative.append(running)
    total = running
    area_points: list[Point] = []
    if total > 0:
        step = total / count
        offset = rng.random() * step
        for i in range(count):
            position = min(offset + i * step, total)
            index = min(bisect.bisect_left(cumulative, position), len(faces) - 1)
            while areas[index] == 0.0 and index + 1 < len(faces):
                index += 1
            a, b, c = (points[j] for j in faces[index])
            s, t = math.sqrt(rng.random()), rng.random()
            u, v, w = 1.0 - s, s * (1.0 - t), s * t
            area_points.append(
                (u * a[0] + v * b[0] + w * c[0], u * a[1] + v * b[1] + w * c[1], u * a[2] + v * b[2] + w * c[2])
            )
    used = sorted({i for f in faces for i in f})
    if len(used) > count:
        used = sorted(rng.sample(used, count))
    return area_points, [points[i] for i in used]


def measure_surface_deviation(
    reference: Mesh3D,
    candidate: Mesh3D,
    *,
    surface_samples: int = DEFAULT_SURFACE_SAMPLES,
    seed: int = 0,
    max_point_triangle_tests: int = DEFAULT_MAX_POINT_TRIANGLE_TESTS,
) -> SurfaceDeviation:
    """Estimate the two-sided distance between two surfaces. See the module documentation.

    Args:
        reference: The original surface. It is not changed.
        candidate: The surface compared with it, in the same unit. It is not changed.
        surface_samples: Area samples per direction (at least 1).
        seed: Seed of the deterministic sampling (at least 0).
        max_point_triangle_tests: Work bound; reaching it gives an ``indeterminate`` result.

    Raises:
        TypeError: If a mesh is not a ``Mesh3D``.
        ValueError: If the units differ, an argument is out of range, or a mesh has no face of positive area.
    """
    for name, mesh in (("reference", reference), ("candidate", candidate)):
        if not isinstance(mesh, Mesh3D):
            raise TypeError(f"{name} must be a Mesh3D, not {type(mesh).__name__}")
    if reference.unit != candidate.unit:
        raise ValueError("the meshes must use the same unit; units are never converted implicitly")
    for name, value, minimum in (
        ("surface_samples", surface_samples, 1),
        ("seed", seed, 0),
        ("max_point_triangle_tests", max_point_triangle_tests, 1),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise ValueError(f"{name} must be an integer of at least {minimum}")

    meshes = (reference, candidate)
    used = [v for mesh in meshes for f in mesh.faces for v in (mesh.vertices[i] for i in f.indices)]
    if not reference.faces or not candidate.faces:
        raise ValueError("both meshes need at least one face")
    low = [min(getattr(v, axis) for v in used) for axis in "xyz"]
    high = [max(getattr(v, axis) for v in used) for axis in "xyz"]
    centre = [low[k] / 2.0 + high[k] / 2.0 for k in range(3)]
    half = max(max(abs(low[k] - centre[k]), abs(high[k] - centre[k])) for k in range(3))
    common = dict(surface_samples=surface_samples, seed=seed)

    exponent = math.frexp(half)[1] if half > 0 else 0

    def normalised(mesh: Mesh3D) -> tuple[list[Point], list[tuple[int, int, int]]]:
        pts = [
            (math.ldexp(v.x - centre[0], -exponent), math.ldexp(v.y - centre[1], -exponent), math.ldexp(v.z - centre[2], -exponent))
            for v in mesh.vertices
        ]
        return pts, [f.indices for f in mesh.faces]

    ref_points, ref_faces = normalised(reference)
    cand_points, cand_faces = normalised(candidate)
    ref_area = math.fsum(_area(ref_points[a], ref_points[b], ref_points[c]) for a, b, c in ref_faces)
    cand_area = math.fsum(_area(cand_points[a], cand_points[b], cand_points[c]) for a, b, c in cand_faces)
    if ref_area == 0.0 or cand_area == 0.0:
        raise ValueError("both meshes need at least one face of positive area")

    rng_forward = random.Random(f"shapein3d-deviation-forward-{seed}")
    rng_backward = random.Random(f"shapein3d-deviation-backward-{seed}")
    forward_area, forward_vertices = _samples(ref_points, ref_faces, surface_samples, rng_forward)
    backward_area, backward_vertices = _samples(cand_points, cand_faces, surface_samples, rng_backward)
    budget = _Budget(max_point_triangle_tests)
    counts = dict(
        forward_sample_count=len(forward_area) + len(forward_vertices),
        backward_sample_count=len(backward_area) + len(backward_vertices),
    )
    try:
        to_candidate = _Surface([(cand_points[a], cand_points[b], cand_points[c]) for a, b, c in cand_faces], cand_area)
        to_reference = _Surface([(ref_points[a], ref_points[b], ref_points[c]) for a, b, c in ref_faces], ref_area)
        forward_a = [to_candidate.distance(p, budget) for p in forward_area]
        forward_v = [to_candidate.distance(p, budget) for p in forward_vertices]
        backward_a = [to_reference.distance(p, budget) for p in backward_area]
        backward_v = [to_reference.distance(p, budget) for p in backward_vertices]
    except _BudgetExceeded:
        return SurfaceDeviation(
            status=AnalysisStatus.INDETERMINATE, reason=IndeterminateReason.WORK_BUDGET,
            point_triangle_tests=budget.limit, **counts, **common,
        )

    def scale(value: float) -> float:
        return math.ldexp(value, exponent)

    def summary(area_d: list[float], vertex_d: list[float]) -> tuple[float, float, float]:
        largest = max(area_d + vertex_d)
        mean = math.fsum(area_d) / len(area_d)
        rms = math.sqrt(math.fsum(d * d for d in area_d) / len(area_d))
        return scale(largest), scale(mean), scale(rms)

    try:
        f_max, f_mean, f_rms = summary(forward_a, forward_v)
        b_max, b_mean, b_rms = summary(backward_a, backward_v)
    except OverflowError:
        return SurfaceDeviation(
            status=AnalysisStatus.INDETERMINATE, reason=IndeterminateReason.NUMERIC_RANGE,
            point_triangle_tests=budget.used, **counts, **common,
        )
    hausdorff = max(f_max, b_max)
    # The ratio is formed in the scaled coordinates, so it exists even when the diagonal itself overflows.
    used_ref = [ref_points[i] for i in sorted({i for f in ref_faces for i in f})]
    diagonal = math.hypot(*(max(p[k] for p in used_ref) - min(p[k] for p in used_ref) for k in range(3)))
    largest = max(max(area_d + vertex_d) for area_d, vertex_d in ((forward_a, forward_v), (backward_a, backward_v)))
    relative = largest / diagonal if diagonal > 0 else None
    return SurfaceDeviation(
        status=AnalysisStatus.COMPLETE,
        point_triangle_tests=budget.used,
        forward_max=f_max, forward_mean=f_mean, forward_rms=f_rms,
        backward_max=b_max, backward_mean=b_mean, backward_rms=b_rms,
        hausdorff_estimate=hausdorff, relative_hausdorff_estimate=relative,
        **counts, **common,  # type: ignore[arg-type]
    )
