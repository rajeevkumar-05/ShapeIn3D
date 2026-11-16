"""Exact geometric predicates for triangle meshes. Private to ``shapein3d.geometry``.

Every answer here is the *exact* answer for the coordinates as stored. A coordinate is a
binary floating point number, which is a rational number, so each predicate can be decided
without any tolerance. Speed comes from a floating point *filter*: the determinant is first
computed with ordinary floats together with its "permanent" (the same expression with every
term made positive). When ``|det|`` is larger than a fixed fraction of the permanent, the
sign is certain, because the rounding error of the expression is bounded by about
``8e-16 * permanent`` (Shewchuk, *Adaptive Precision Floating-Point Arithmetic and Fast
Robust Geometric Predicates*, 1997). The filter uses ``1e-14``, so it is conservative. When
the filter cannot decide, or the numbers are too large or too small for its error bound to
hold, the determinant is recomputed with ``fractions.Fraction``. The filter therefore changes
speed and never an answer; ``FILTERS_ENABLED`` exists so tests can prove that.

Triangle classes
----------------
``classify`` decides how two closed, non-degenerate triangles meet, ignoring what the two
triangles are *allowed* to share (see ``shared``):

``NONE``
    They have nothing in common beyond the allowed shared vertices or edge.
``TOUCH``
    They meet, but one of them can be moved a tiny distance to remove the contact: they meet
    along a boundary, or at a point or segment where one triangle lies on one side of the other
    triangle's plane, or in coplanar triangles with disjoint interiors. Contact only.
``OVERLAP``
    Coplanar, and the intersection has positive area.
``CROSS``
    Not coplanar, and the triangles pass through each other along a segment of positive
    length. Each triangle has vertices strictly on both sides of the other's plane.

Triangles with exactly zero area have no plane and must not be passed in.
"""

import math
from fractions import Fraction

Point = tuple[float, float, float]
Point2 = tuple[float, float]
Triangle = tuple[Point, Point, Point]

NONE = 0
TOUCH = 1
OVERLAP = 2
CROSS = 3

FILTERS_ENABLED = True
"""Whether the floating point filters are used. Tests turn them off to compare against the exact path."""

_FILTER = 1e-14
_PERMANENT_MIN = 1e-250
_PERMANENT_MAX = 1e250


def _sign(value: float | Fraction) -> int:
    return (value > 0) - (value < 0)


def _filter_ok(det: float, permanent: float) -> bool:
    return (
        FILTERS_ENABLED
        and math.isfinite(det)
        and math.isfinite(permanent)
        and _PERMANENT_MIN < permanent < _PERMANENT_MAX
        and abs(det) > _FILTER * permanent
    )


def side(a: Point, b: Point, c: Point, p: Point) -> int:
    """Sign of ``((b - a) x (c - a)) . (p - a)``: +1 when ``p`` is on the side the normal of ``abc`` points to."""
    if p == a or p == b or p == c:
        return 0  # the point is a corner of the triangle (the usual case for faces that share a vertex)
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    wx, wy, wz = p[0] - a[0], p[1] - a[1], p[2] - a[2]
    det = ux * (vy * wz - vz * wy) + uy * (vz * wx - vx * wz) + uz * (vx * wy - vy * wx)
    permanent = (
        abs(ux) * (abs(vy * wz) + abs(vz * wy))
        + abs(uy) * (abs(vz * wx) + abs(vx * wz))
        + abs(uz) * (abs(vx * wy) + abs(vy * wx))
    )
    if _filter_ok(det, permanent):
        return 1 if det > 0 else -1
    return _exact_side(a, b, c, p)


def _integers(*values: float) -> list[int]:
    """The values as integers in one common unit. Exact: a finite float is an integer times a power of two."""
    ratios = [v.as_integer_ratio() for v in values]
    unit = max(denominator for _, denominator in ratios)
    return [numerator * (unit // denominator) for numerator, denominator in ratios]


def _exact_side(a: Point, b: Point, c: Point, p: Point) -> int:
    ax, ay, az, bx, by, bz, cx, cy, cz, px, py, pz = _integers(*a, *b, *c, *p)
    ux, uy, uz = bx - ax, by - ay, bz - az
    vx, vy, vz = cx - ax, cy - ay, cz - az
    wx, wy, wz = px - ax, py - ay, pz - az
    return _sign(ux * (vy * wz - vz * wy) + uy * (vz * wx - vx * wz) + uz * (vx * wy - vy * wx))


def orient2d(a: Point2, b: Point2, c: Point2) -> int:
    """Sign of ``(b - a) x (c - a)``: +1 when ``a, b, c`` turn counterclockwise."""
    left = (b[0] - a[0]) * (c[1] - a[1])
    right = (b[1] - a[1]) * (c[0] - a[0])
    if _filter_ok(left - right, abs(left) + abs(right)):
        return 1 if left - right > 0 else -1
    ax, ay, bx, by, cx, cy = _integers(a[0], a[1], b[0], b[1], c[0], c[1])
    return _sign((bx - ax) * (cy - ay) - (by - ay) * (cx - ax))


def project(p: Point, axis: int) -> Point2:
    """Drop coordinate ``axis``. The other two keep their cyclic order, so a normal along +axis keeps its turn."""
    if axis == 0:
        return (p[1], p[2])
    if axis == 1:
        return (p[2], p[0])
    return (p[0], p[1])


def projection_axis(tri: Triangle) -> int | None:
    """An axis along which the triangle has nonzero projected area, or None if its area is exactly zero."""
    a, b, c = tri
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    normal = (abs(uy * vz - uz * vy), abs(uz * vx - ux * vz), abs(ux * vy - uy * vx))
    for axis in sorted(range(3), key=lambda k: (-normal[k] if math.isfinite(normal[k]) else 0.0, k)):
        if orient2d(project(a, axis), project(b, axis), project(c, axis)) != 0:
            return axis
    return None


def _on_segment_2d(p: Point2, q: Point2, r: Point2) -> bool:
    """For ``r`` known to be collinear with ``p`` and ``q``: whether it lies between them."""
    return min(p[0], q[0]) <= r[0] <= max(p[0], q[0]) and min(p[1], q[1]) <= r[1] <= max(p[1], q[1])


def _segments_meet_2d(p1: Point2, p2: Point2, q1: Point2, q2: Point2) -> bool:
    o1, o2 = orient2d(p1, p2, q1), orient2d(p1, p2, q2)
    o3, o4 = orient2d(q1, q2, p1), orient2d(q1, q2, p2)
    if o1 * o2 < 0 and o3 * o4 < 0:
        return True
    return (
        (o1 == 0 and _on_segment_2d(p1, p2, q1))
        or (o2 == 0 and _on_segment_2d(p1, p2, q2))
        or (o3 == 0 and _on_segment_2d(q1, q2, p1))
        or (o4 == 0 and _on_segment_2d(q1, q2, p2))
    )


def _in_triangle_2d(p: Point2, tri: tuple[Point2, Point2, Point2]) -> bool:
    orientation = orient2d(*tri)
    signs = [orient2d(tri[k], tri[(k + 1) % 3], p) * orientation for k in range(3)]
    return all(s >= 0 for s in signs)


def _segment_meets_triangle_2d(p: Point2, q: Point2, tri: tuple[Point2, Point2, Point2]) -> bool:
    if _in_triangle_2d(p, tri) or _in_triangle_2d(q, tri):
        return True
    return any(_segments_meet_2d(p, q, tri[k], tri[(k + 1) % 3]) for k in range(3))


def segment_meets_triangle(p: Point, q: Point, tri: Triangle) -> bool:
    """Whether the closed segment ``pq`` and the closed triangle share a point. Exact."""
    a, b, c = tri
    sp, sq = side(a, b, c, p), side(a, b, c, q)
    if (sp > 0 and sq > 0) or (sp < 0 and sq < 0):
        return False
    if sp == 0 and sq == 0:  # the segment lies in the plane of the triangle
        axis = projection_axis(tri)
        if axis is None:
            return False
        flat = (project(a, axis), project(b, axis), project(c, axis))
        return _segment_meets_triangle_2d(project(p, axis), project(q, axis), flat)
    s1, s2, s3 = side(p, q, a, b), side(p, q, b, c), side(p, q, c, a)
    return not ((s1 > 0 or s2 > 0 or s3 > 0) and (s1 < 0 or s2 < 0 or s3 < 0))


def _coplanar_class(ta: Triangle, tb: Triangle, axis: int) -> int:
    """TOUCH or OVERLAP for two coplanar triangles known to share a point. NONE if they do not."""
    flat_a = tuple(project(p, axis) for p in ta)
    flat_b = tuple(project(p, axis) for p in tb)
    orient_a, orient_b = orient2d(*flat_a), orient2d(*flat_b)  # type: ignore[arg-type]
    weak = False
    for tri, orientation, other in ((flat_a, orient_a, flat_b), (flat_b, orient_b, flat_a)):
        for k in range(3):
            p, q = tri[k], tri[(k + 1) % 3]
            signs = [orient2d(p, q, r) * orientation for r in other]
            if all(s < 0 for s in signs):
                return NONE  # one edge line strictly separates them: the closed triangles are disjoint
            if all(s <= 0 for s in signs):
                weak = True  # an edge line separates the interiors, so they cannot overlap
    return TOUCH if weak else OVERLAP


def _fraction_point(p: Point) -> tuple[Fraction, Fraction, Fraction]:
    return (Fraction(p[0]), Fraction(p[1]), Fraction(p[2]))


def _cross(u: tuple[Fraction, ...], v: tuple[Fraction, ...]) -> tuple[Fraction, Fraction, Fraction]:
    return (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])


def _normal(tri: Triangle) -> tuple[Fraction, Fraction, Fraction]:
    a, b, c = (_fraction_point(p) for p in tri)
    return _cross(tuple(y - x for x, y in zip(a, b, strict=True)), tuple(y - x for x, y in zip(a, c, strict=True)))


def _interval_on_line(tri: Triangle, plane: Triangle, direction: tuple[Fraction, Fraction, Fraction]) -> tuple[Fraction, Fraction]:
    """The parameter range, along ``direction``, of the part of ``tri`` that lies in the plane of ``plane``."""
    normal = _normal(plane)
    origin = _fraction_point(plane[0])
    corners = [_fraction_point(p) for p in tri]
    distance = [sum((n * (x - o) for n, x, o in zip(normal, corner, origin, strict=True)), Fraction(0)) for corner in corners]
    parameters: list[Fraction] = []
    for k in range(3):
        du, dv = distance[k], distance[(k + 1) % 3]
        if du == 0:
            parameters.append(sum((d * x for d, x in zip(direction, corners[k], strict=True)), Fraction(0)))
        if du * dv < 0:
            t = du / (du - dv)
            point = [u + (v - u) * t for u, v in zip(corners[k], corners[(k + 1) % 3], strict=True)]
            parameters.append(sum((d * x for d, x in zip(direction, point, strict=True)), Fraction(0)))
    return (min(parameters), max(parameters))


def classify(ta: Triangle, tb: Triangle, shared: int) -> int:
    """Classify how two non-degenerate triangles meet. See the module documentation.

    ``shared`` is the number of vertex *indices* the two faces have in common (0, 1, 2 or 3).
    The shared vertices must come first in each triangle, in the same order in both, and the
    one in common for ``shared == 1`` must be index 0. Contact through exactly the shared
    vertices or the shared edge is the allowed adjacency and gives ``NONE``.
    """
    if shared >= 3:
        return OVERLAP  # the same three vertices: two coincident faces
    sides_b = tuple(side(ta[0], ta[1], ta[2], p) for p in tb)
    if all(s > 0 for s in sides_b) or all(s < 0 for s in sides_b):
        return NONE
    if not any(sides_b):
        return _classify_coplanar(ta, tb, shared)

    if shared == 2:
        return NONE  # two planes meet in the shared edge's line, and both triangles meet it only in that edge
    sides_a = tuple(side(tb[0], tb[1], tb[2], p) for p in ta)
    if all(s > 0 for s in sides_a) or all(s < 0 for s in sides_a):
        return NONE

    if shared == 1:
        # Beyond the shared vertex they meet iff the opposite edge of one triangle meets the other triangle.
        if not (segment_meets_triangle(ta[1], ta[2], tb) or segment_meets_triangle(tb[1], tb[2], ta)):
            return NONE
    else:
        edges_a = [(ta[k], ta[(k + 1) % 3]) for k in range(3)]
        edges_b = [(tb[k], tb[(k + 1) % 3]) for k in range(3)]
        if not (
            any(segment_meets_triangle(p, q, tb) for p, q in edges_a)
            or any(segment_meets_triangle(p, q, ta) for p, q in edges_b)
        ):
            return NONE

    straddle_a = any(s > 0 for s in sides_a) and any(s < 0 for s in sides_a)
    straddle_b = any(s > 0 for s in sides_b) and any(s < 0 for s in sides_b)
    if not (straddle_a and straddle_b):
        return TOUCH
    direction = _cross(_normal(ta), _normal(tb))
    low_a, high_a = _interval_on_line(ta, tb, direction)
    low_b, high_b = _interval_on_line(tb, ta, direction)
    return CROSS if max(low_a, low_b) < min(high_a, high_b) else TOUCH


def _classify_coplanar(ta: Triangle, tb: Triangle, shared: int) -> int:
    """``classify`` for two triangles in one plane, decided entirely in two dimensions."""
    axis = projection_axis(ta)
    if axis is None:
        return NONE
    if shared == 2:
        p, q = project(ta[0], axis), project(ta[1], axis)
        same_side = orient2d(p, q, project(ta[2], axis)) * orient2d(p, q, project(tb[2], axis)) > 0
        return OVERLAP if same_side else NONE
    if shared == 1:
        # Beyond the shared vertex they meet iff the opposite edge of one triangle meets the other triangle.
        flat_a = tuple(project(p, axis) for p in ta)
        flat_b = tuple(project(p, axis) for p in tb)
        if not (
            _segment_meets_triangle_2d(flat_a[1], flat_a[2], flat_b)  # type: ignore[arg-type]
            or _segment_meets_triangle_2d(flat_b[1], flat_b[2], flat_a)  # type: ignore[arg-type]
        ):
            return NONE
    return _coplanar_class(ta, tb, axis)  # also NONE when the closed triangles are apart
