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
hold, the determinant is recomputed with exact integer arithmetic (a finite float is an integer times a power of two). The filter therefore changes
speed and never an answer; ``FILTERS_ENABLED`` exists so tests can prove that.

Speed without changing an answer
--------------------------------
The M008-T02 optimizations are all of this kind; none can change a result, and the tests compare every
one with a frozen copy of the M008-T01 code and with an independent rational reference.

- The exact fallback uses plain integers (every finite float is an integer times a power of two), not
  ``fractions.Fraction``, which spent most of its time in greatest-common-divisor reductions.
- Four points that share one coordinate lie in an axis-parallel plane, so their determinant is exactly
  zero. This is exactly the case in which the filter cannot decide (a flat, axis-aligned region).
- For faces that share a vertex by index, that vertex is in both planes and is not asked about. If the
  other corners are strictly on one side of the other plane, the faces cannot meet beyond the shared part.
- Coplanar faces that share one vertex are decided by their wedges at it: two convex wedges of less than
  half a turn share a ray exactly when a boundary ray of one lies in the other.
- A crossing is told from a touch by comparing two ranges along the line where the planes meet, with the
  positions as integer fractions that are compared by cross-multiplying.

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


def _sign(value: float) -> int:
    return (value > 0) - (value < 0)


def side(a: Point, b: Point, c: Point, p: Point) -> int:
    """Sign of ``((b - a) x (c - a)) . (p - a)``: +1 when ``p`` is on the side the normal of ``abc`` points to."""
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    wx, wy, wz = p[0] - a[0], p[1] - a[1], p[2] - a[2]
    t1, t2, t3, t4, t5, t6 = vy * wz, vz * wy, vz * wx, vx * wz, vx * wy, vy * wx
    det = ux * (t1 - t2) + uy * (t3 - t4) + uz * (t5 - t6)
    if FILTERS_ENABLED:
        permanent = abs(ux) * (abs(t1) + abs(t2)) + abs(uy) * (abs(t3) + abs(t4)) + abs(uz) * (abs(t5) + abs(t6))
        # The range test is false for NaN and infinity, which sends those to the exact path.
        if _PERMANENT_MIN < permanent < _PERMANENT_MAX:
            bound = _FILTER * permanent
            if det > bound:
                return 1
            if det < -bound:
                return -1
    return _exact_side(a, b, c, p)


def _integers(*values: float) -> list[int]:
    """The values as integers in one common unit. Exact: a finite float is an integer times a power of two."""
    ratios = [v.as_integer_ratio() for v in values]
    unit = max([denominator for _, denominator in ratios])
    if unit == 1:
        return [numerator for numerator, _ in ratios]
    return [numerator * (unit // denominator) for numerator, denominator in ratios]


def _exact_side(a: Point, b: Point, c: Point, p: Point) -> int:
    # Four points that share one coordinate lie in an axis-parallel plane, so the determinant is exactly
    # zero. This is the usual reason the float filter cannot decide (flat, axis-aligned regions).
    if (a[2] == b[2] == c[2] == p[2]) or (a[0] == b[0] == c[0] == p[0]) or (a[1] == b[1] == c[1] == p[1]):
        return 0
    ax, ay, az, bx, by, bz, cx, cy, cz, px, py, pz = _integers(*a, *b, *c, *p)
    ux, uy, uz = bx - ax, by - ay, bz - az
    vx, vy, vz = cx - ax, cy - ay, cz - az
    wx, wy, wz = px - ax, py - ay, pz - az
    return _sign(ux * (vy * wz - vz * wy) + uy * (vz * wx - vx * wz) + uz * (vx * wy - vy * wx))


def orient2d(a: Point2, b: Point2, c: Point2) -> int:
    """Sign of ``(b - a) x (c - a)``: +1 when ``a, b, c`` turn counterclockwise."""
    left = (b[0] - a[0]) * (c[1] - a[1])
    right = (b[1] - a[1]) * (c[0] - a[0])
    det = left - right
    if FILTERS_ENABLED:
        permanent = abs(left) + abs(right)
        if _PERMANENT_MIN < permanent < _PERMANENT_MAX:
            bound = _FILTER * permanent
            if det > bound:
                return 1
            if det < -bound:
                return -1
    if (a[0] == b[0] == c[0]) or (a[1] == b[1] == c[1]):
        return 0  # three points on one axis-parallel line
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
    return _segment_meets_triangle_with_sides(p, q, tri, side(a, b, c, p), side(a, b, c, q))


def _segment_meets_triangle_with_sides(p: Point, q: Point, tri: Triangle, sp: int, sq: int) -> bool:
    """``segment_meets_triangle`` when the sides of ``p`` and ``q`` of the triangle's plane are already known."""
    a, b, c = tri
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


def _cross_int(u: tuple[int, int, int], v: tuple[int, int, int]) -> tuple[int, int, int]:
    return (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])


def _minus(u: tuple[int, int, int], v: tuple[int, int, int]) -> tuple[int, int, int]:
    return (u[0] - v[0], u[1] - v[1], u[2] - v[2])


def _cut_range(
    corners: list[tuple[int, int, int]],
    origin: tuple[int, int, int],
    normal: tuple[int, int, int],
    direction: tuple[int, int, int],
) -> tuple[tuple[int, int], tuple[int, int]]:
    """The range, along ``direction``, of the part of a triangle that lies in a plane.

    ``corners`` are the triangle's corners and ``origin`` and ``normal`` describe the plane, all as
    integers in one common unit. The triangle must have corners strictly on both sides of the plane.
    A position along the direction is a fraction ``(numerator, denominator)`` with a positive
    denominator, so two of them compare by cross-multiplying. All arithmetic is on integers.
    """
    nx, ny, nz = normal
    ox, oy, oz = origin
    distance = [nx * (x - ox) + ny * (y - oy) + nz * (z - oz) for x, y, z in corners]
    dx, dy, dz = direction
    found: list[tuple[int, int]] = []
    for k in range(3):
        u, v = corners[k], corners[(k + 1) % 3]
        du, dv = distance[k], distance[(k + 1) % 3]
        if du == 0:
            found.append((dx * u[0] + dy * u[1] + dz * u[2], 1))
        if (du > 0 and dv < 0) or (du < 0 and dv > 0):
            # The edge crosses the plane at (v * du - u * dv) / (du - dv).
            number = dx * (v[0] * du - u[0] * dv) + dy * (v[1] * du - u[1] * dv) + dz * (v[2] * du - u[2] * dv)
            denominator = du - dv
            found.append((number, denominator) if denominator > 0 else (-number, -denominator))
    low = high = found[0]
    for position in found[1:]:
        if position[0] * low[1] < low[0] * position[1]:
            low = position
        if position[0] * high[1] > high[0] * position[1]:
            high = position
    return low, high


def classify(ta: Triangle, tb: Triangle, shared: int, axis: int | None = None) -> int:
    """Classify how two non-degenerate triangles meet. See the module documentation.

    ``shared`` is the number of vertex *indices* the two faces have in common (0, 1, 2 or 3).
    The shared vertices must come first in each triangle, and the one in common for ``shared == 1``
    must be index 0. For ``shared == 2`` the third vertex of each triangle is index 2. Contact
    through exactly the shared vertices or the shared edge is the allowed adjacency and gives ``NONE``.

    ``axis`` is optional: an axis along which ``ta`` has nonzero projected area, as returned by
    ``projection_axis``. A caller that has it already saves the computation.

    A vertex shared by index lies in the plane of the other triangle, so only the vertices that are
    *not* shared decide the early exits. If they all lie strictly on one side of the other
    triangle's plane, the triangles can meet only in what they share, which is allowed.
    """
    if shared >= 3:
        return OVERLAP  # the same three vertices: two coincident faces
    a0, a1, a2 = ta
    b0, b1, b2 = tb
    if shared == 2:
        if side(a0, a1, a2, b2):
            return NONE  # two planes meet in the shared edge's line, and both triangles meet it only in that edge
        return _classify_coplanar(ta, tb, 2, axis)
    if shared == 1:
        sb1, sb2 = side(a0, a1, a2, b1), side(a0, a1, a2, b2)
        if (sb1 > 0 and sb2 > 0) or (sb1 < 0 and sb2 < 0):
            return NONE
        if sb1 == 0 and sb2 == 0:
            return _classify_coplanar(ta, tb, 1, axis)
        sa1, sa2 = side(b0, b1, b2, a1), side(b0, b1, b2, a2)
        if (sa1 > 0 and sa2 > 0) or (sa1 < 0 and sa2 < 0):
            return NONE
        # Beyond the shared vertex they meet iff the opposite edge of one triangle meets the other triangle.
        if not (
            _segment_meets_triangle_with_sides(a1, a2, tb, sa1, sa2)
            or _segment_meets_triangle_with_sides(b1, b2, ta, sb1, sb2)
        ):
            return NONE
        straddle_a = (sa1 > 0 or sa2 > 0) and (sa1 < 0 or sa2 < 0)
        straddle_b = (sb1 > 0 or sb2 > 0) and (sb1 < 0 or sb2 < 0)
        return _contact_class(ta, tb, straddle_a and straddle_b)

    sb0, sb1, sb2 = side(a0, a1, a2, b0), side(a0, a1, a2, b1), side(a0, a1, a2, b2)
    if (sb0 > 0 and sb1 > 0 and sb2 > 0) or (sb0 < 0 and sb1 < 0 and sb2 < 0):
        return NONE
    if not (sb0 or sb1 or sb2):
        return _classify_coplanar(ta, tb, 0, axis)
    sa0, sa1, sa2 = side(b0, b1, b2, a0), side(b0, b1, b2, a1), side(b0, b1, b2, a2)
    if (sa0 > 0 and sa1 > 0 and sa2 > 0) or (sa0 < 0 and sa1 < 0 and sa2 < 0):
        return NONE
    if not (
        _segment_meets_triangle_with_sides(a0, a1, tb, sa0, sa1)
        or _segment_meets_triangle_with_sides(a1, a2, tb, sa1, sa2)
        or _segment_meets_triangle_with_sides(a2, a0, tb, sa2, sa0)
        or _segment_meets_triangle_with_sides(b0, b1, ta, sb0, sb1)
        or _segment_meets_triangle_with_sides(b1, b2, ta, sb1, sb2)
        or _segment_meets_triangle_with_sides(b2, b0, ta, sb2, sb0)
    ):
        return NONE
    straddle_a = (sa0 > 0 or sa1 > 0 or sa2 > 0) and (sa0 < 0 or sa1 < 0 or sa2 < 0)
    straddle_b = (sb0 > 0 or sb1 > 0 or sb2 > 0) and (sb0 < 0 or sb1 < 0 or sb2 < 0)
    return _contact_class(ta, tb, straddle_a and straddle_b)


def _contact_class(ta: Triangle, tb: Triangle, both_straddle: bool) -> int:
    """TOUCH or CROSS for two non-coplanar triangles that are known to meet beyond what they share.

    They cross when each has corners strictly on both sides of the other's plane *and* the two
    segments in which they cut the line where the planes meet overlap along a positive length.
    The comparison is exact: the corners are converted to integers in one common unit.
    """
    if not both_straddle:
        return TOUCH
    values = _integers(*ta[0], *ta[1], *ta[2], *tb[0], *tb[1], *tb[2])
    a = [(values[0], values[1], values[2]), (values[3], values[4], values[5]), (values[6], values[7], values[8])]
    b = [(values[9], values[10], values[11]), (values[12], values[13], values[14]), (values[15], values[16], values[17])]
    normal_a = _cross_int(_minus(a[1], a[0]), _minus(a[2], a[0]))
    normal_b = _cross_int(_minus(b[1], b[0]), _minus(b[2], b[0]))
    direction = _cross_int(normal_a, normal_b)
    low_a, high_a = _cut_range(a, b[0], normal_b, direction)
    low_b, high_b = _cut_range(b, a[0], normal_a, direction)
    low = low_a if low_a[0] * low_b[1] >= low_b[0] * low_a[1] else low_b  # the larger of the two lower ends
    high = high_a if high_a[0] * high_b[1] <= high_b[0] * high_a[1] else high_b  # the smaller of the two upper ends
    return CROSS if low[0] * high[1] < high[0] * low[1] else TOUCH


def _in_wedge(s: Point2, first: Point2, second: Point2, ray: Point2) -> bool:
    """Whether the ray from ``s`` through ``ray`` lies in the closed wedge from ``s`` between ``first`` and ``second``.

    ``first`` to ``second`` must turn counterclockwise about ``s`` by less than half a turn.
    """
    return orient2d(s, first, ray) >= 0 and orient2d(s, ray, second) >= 0


def _classify_coplanar(ta: Triangle, tb: Triangle, shared: int, axis: int | None = None) -> int:
    """``classify`` for two triangles in one plane, decided entirely in two dimensions."""
    if axis is None:
        axis = projection_axis(ta)
        if axis is None:
            return NONE
    if shared == 2:
        p, q = project(ta[0], axis), project(ta[1], axis)
        same_side = orient2d(p, q, project(ta[2], axis)) * orient2d(p, q, project(tb[2], axis)) > 0
        return OVERLAP if same_side else NONE
    if shared == 1:
        # Two triangles with a common corner meet beyond it exactly when their wedges at that corner share a
        # ray: two convex wedges of less than half a turn that overlap beyond the apex have a boundary ray of
        # one inside the other. Each triangle contains an initial piece of every ray of its wedge.
        s = project(ta[0], axis)
        b, c = project(ta[1], axis), project(ta[2], axis)
        e, f = project(tb[1], axis), project(tb[2], axis)
        if orient2d(s, b, c) < 0:
            b, c = c, b
        if orient2d(s, e, f) < 0:
            e, f = f, e
        if not (_in_wedge(s, b, c, e) or _in_wedge(s, b, c, f) or _in_wedge(s, e, f, b) or _in_wedge(s, e, f, c)):
            return NONE
    return _coplanar_class(ta, tb, axis)  # also NONE when the closed triangles are apart
