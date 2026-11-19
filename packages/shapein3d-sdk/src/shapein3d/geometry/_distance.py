"""Exact squared distances between triangles, segments and points. Private to ``shapein3d.geometry``.

M014-T02, task 1 (``.kiro/specs/m014-t02-assembly-clearance/``). Everything here is exact for the *stored* float
coordinates: each float is an integer times a power of two, so the coordinates of a pair of meshes are first scaled
to integers in one common unit (``scale_pair``), and every distance is then a rational with integer numerator and
denominator. No floating-point value takes part in a distance. Contact tests use the exact predicates of
``shapein3d.geometry._exact`` on the stored floats.

Shapes
------
A triangle of positive area is a **triangle**. A triangle of zero area is the point set it really is: a **point**
when its three vertices coincide, otherwise a **segment** between its two farthest vertices (the third vertex lies on
it). No face is ever skipped.

Squared distance of two shapes
------------------------------
1. Contact first: two shapes that share a point have squared distance 0. For two triangles this is
   ``_exact.classify(ta, tb, 0, axis) != NONE`` (two independent meshes share nothing by index); for a segment or a
   point against a triangle ``_exact.segment_meets_triangle``. Segments and points need no separate test: their exact
   distances below are 0 when they meet. The boundary candidates of step 2 are not enough for meeting triangles: an
   edge can pierce the other triangle's interior while every vertex-triangle and edge-edge distance is positive.
2. Disjoint triangles: the minimum of the 3 + 3 vertex-to-triangle and the 9 edge-to-edge squared distances. This is
   sufficient: ``|p - q|^2`` is convex on the compact convex set ``A x B``, so a minimizing pair exists; if both points
   were interior the planes would be parallel and the pair could slide, keeping the value, until one point reaches an
   edge ``e``; and the distance from a segment to a disjoint triangle is attained at an endpoint of the segment or on
   an edge of the triangle.
3. A segment against a disjoint triangle: its 2 endpoints to the triangle and the segment to the 3 edges.

Primitives (integers in, ``(numerator, denominator)`` out, denominator positive, not reduced):

- point to point: ``|p - q|^2``.
- point to segment: the projection parameter decides; interior projection gives ``|ap x ab|^2 / |ab|^2``.
- point to triangle: the Voronoi-region tests of Ericson (2005, 5.1.5) on integer dot products; the face region
  gives ``(n . ap)^2 / |n|^2`` with ``n = ab x ac``.
- segment to segment: for non-parallel segments whose infinite lines have their closest points inside both segments
  (parameters ``S / D`` and ``T / D`` in ``[0, 1]``, ``D = |d1 x d2|^2 > 0``) the line distance
  ``(r . n)^2 / |n|^2``; otherwise the strictly convex quadratic of the two parameters reaches its minimum on the
  boundary of the unit square, which is one of the four endpoint-to-segment distances. Parallel segments always reach
  their minimum at an endpoint.

Bit lengths
-----------
With ``B`` the largest bit length of a scaled coordinate, a coordinate difference has at most ``B + 1`` bits. Every
value formed above has at most ``6(B + 1) + 6`` bits (the face-region numerator ``(n . ap)^2``), comparing two
fractions by cross-multiplication forms products of at most ``10(B + 1) + 10`` bits, and the contact predicates of
``_exact`` form at most ``11(B + 1) + 13``: ``RATIONAL_BITS_FACTOR * (B + 1) + RATIONAL_BITS_CONSTANT``. ``rational_bits_bound(B)`` returns that bound so a caller can refuse a mesh pair *before* any arithmetic; the
tests check the bound against the bit lengths actually produced on extreme inputs.
"""

from math import gcd

from shapein3d.geometry import _exact

IntPoint = tuple[int, int, int]
Ratio = tuple[int, int]
"""An exact non-negative rational ``numerator / denominator`` with ``denominator > 0``."""

ZERO: Ratio = (0, 1)

TRIANGLE = "triangle"
SEGMENT = "segment"
POINT = "point"

RATIONAL_BITS_FACTOR = 11
RATIONAL_BITS_CONSTANT = 13
"""The constants ``k`` and ``c`` of the design: every integer formed while one shape pair is evaluated, by this module
or by the contact predicates of ``_exact`` it calls, is at most ``k * (B + 1) + c`` bits long. Derivation, with
``D = B + 1`` the bits of a coordinate difference (a sum of ``m`` terms adds at most ``ceil(log2 m)`` bits):

- this module: a dot product of two differences has at most ``2D + 2`` bits, a cross-product component ``2D + 1``,
  ``|n|^2`` at most ``4D + 4``, ``n . ap`` at most ``3D + 3`` and its square ``6D + 6``; the region tests of
  ``point_triangle`` and the segment parameters ``s`` and ``t`` at most ``4D + 5``. A comparison of two fractions
  multiplies a numerator (``<= 6D + 6``) by a denominator (``<= 4D + 4``): ``10D + 10`` bits.
- ``_exact`` (its own common unit for the two triangles is never finer than the pair's, so its coordinates have at most
  ``B`` bits): in ``_contact_class`` a normal has ``2D + 1`` bits, the direction of the planes' line ``4D + 3``, a
  plane distance ``3D + 3``, a crossing position's numerator ``8D + 9`` and denominator ``3D + 4``; comparing two
  positions forms ``11D + 13`` bits. The side and orientation determinants stay below ``3D + 3``.

The largest is ``11D + 13``, so ``k = 11`` and ``c = 13``. Not covered, because they are not formed from the
coordinates: the parts of the floats themselves (``float.as_integer_ratio`` and the common unit, here and in
``_exact._integers``), which the binary64 format limits to 1075 bits whatever ``B``."""


def rational_bits_bound(coordinate_bits: int) -> int:
    """The largest bit length any value of this module can have, for scaled coordinates of ``coordinate_bits`` bits."""
    return RATIONAL_BITS_FACTOR * (coordinate_bits + 1) + RATIONAL_BITS_CONSTANT


# -- scaling -----------------------------------------------------------------------------------------


def scale_pair(*point_lists: list[tuple[float, float, float]]) -> tuple[list[list[IntPoint]], int, int]:
    """The points of one or more meshes as integers in one common power-of-two unit: ``(lists, unit, bits)``.

    A finite float is an integer times a power of two, so this is exact: ``value = integer / unit`` for every
    coordinate, with one ``unit`` (a power of two) for all the lists. ``bits`` is the largest bit length of a scaled
    coordinate (``B`` of ``rational_bits_bound``). A squared distance ``n / d`` between scaled points is
    ``n / (d * unit**2)`` in the original coordinates. The common unit makes distances between the meshes exact
    rationals with small denominators.
    """
    unit = 1
    for points in point_lists:
        for point in points:
            for value in point:
                denominator = value.as_integer_ratio()[1]
                if denominator > unit:
                    unit = denominator
    scaled: list[list[IntPoint]] = []
    bits = 0
    for points in point_lists:
        out: list[IntPoint] = []
        for point in points:
            coordinates = []
            for value in point:
                numerator, denominator = value.as_integer_ratio()
                integer = numerator * (unit // denominator)
                bits = max(bits, abs(integer).bit_length())
                coordinates.append(integer)
            out.append((coordinates[0], coordinates[1], coordinates[2]))
        scaled.append(out)
    return scaled, unit, bits


# -- integer vector helpers ------------------------------------------------------------------------------


def _sub(a: IntPoint, b: IntPoint) -> IntPoint:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: IntPoint, b: IntPoint) -> int:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: IntPoint, b: IntPoint) -> IntPoint:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def less(x: Ratio, y: Ratio) -> bool:
    """``x < y`` exactly (denominators are positive)."""
    return x[0] * y[1] < y[0] * x[1]


def minimum(values: list[Ratio]) -> Ratio:
    """The smallest of ``values``, the first one on ties."""
    best = values[0]
    for value in values[1:]:
        if less(value, best):
            best = value
    return best


def reduced(x: Ratio) -> Ratio:
    """``x`` in lowest terms."""
    divisor = gcd(x[0], x[1])
    return (x[0] // divisor, x[1] // divisor)


# -- primitives ------------------------------------------------------------------------------------------


def point_point(p: IntPoint, q: IntPoint) -> Ratio:
    d = _sub(p, q)
    return (_dot(d, d), 1)


def point_segment(p: IntPoint, a: IntPoint, b: IntPoint) -> Ratio:
    """Squared distance from ``p`` to the segment ``ab`` (``a != b``)."""
    ab, ap = _sub(b, a), _sub(p, a)
    t = _dot(ap, ab)
    if t <= 0:
        return (_dot(ap, ap), 1)
    length2 = _dot(ab, ab)
    if t >= length2:
        bp = _sub(p, b)
        return (_dot(bp, bp), 1)
    c = _cross(ap, ab)
    return (_dot(c, c), length2)


def point_triangle(p: IntPoint, a: IntPoint, b: IntPoint, c: IntPoint) -> Ratio:
    """Squared distance from ``p`` to the triangle ``abc`` of positive area (Ericson 2005, 5.1.5, exact)."""
    ab, ac, ap = _sub(b, a), _sub(c, a), _sub(p, a)
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    if d1 <= 0 and d2 <= 0:
        return (_dot(ap, ap), 1)
    bp = _sub(p, b)
    d3, d4 = _dot(ab, bp), _dot(ac, bp)
    if d3 >= 0 and d4 <= d3:
        return (_dot(bp, bp), 1)
    vc = d1 * d4 - d3 * d2
    if vc <= 0 and d1 >= 0 and d3 <= 0:
        return point_segment(p, a, b)
    cp = _sub(p, c)
    d5, d6 = _dot(ab, cp), _dot(ac, cp)
    if d6 >= 0 and d5 <= d6:
        return (_dot(cp, cp), 1)
    vb = d5 * d2 - d1 * d6
    if vb <= 0 and d2 >= 0 and d6 <= 0:
        return point_segment(p, a, c)
    va = d3 * d6 - d5 * d4
    if va <= 0 and d4 - d3 >= 0 and d5 - d6 >= 0:
        return point_segment(p, b, c)
    n = _cross(ab, ac)
    h = _dot(n, ap)
    return (h * h, _dot(n, n))


def segment_segment(p1: IntPoint, q1: IntPoint, p2: IntPoint, q2: IntPoint) -> Ratio:
    """Squared distance between the segments ``p1q1`` and ``p2q2`` (both of positive length)."""
    d1, d2, r = _sub(q1, p1), _sub(q2, p2), _sub(p1, p2)
    n = _cross(d1, d2)
    denominator = _dot(n, n)  # = |d1|^2 |d2|^2 - (d1 . d2)^2
    if denominator:
        a, e, b = _dot(d1, d1), _dot(d2, d2), _dot(d1, d2)
        c, f = _dot(d1, r), _dot(d2, r)
        s, t = b * f - c * e, a * f - b * c  # the closest points of the lines are at s / D and t / D
        if 0 <= s <= denominator and 0 <= t <= denominator:
            h = _dot(r, n)
            return (h * h, denominator)
    return minimum(
        [point_segment(p1, p2, q2), point_segment(q1, p2, q2), point_segment(p2, p1, q1), point_segment(q2, p1, q1)]
    )


# -- shapes ----------------------------------------------------------------------------------------------


class Shape:
    """One face as the point set it is: a triangle, a segment or a point. Holds stored floats and scaled integers."""

    __slots__ = ("axis", "kind", "points", "floats")

    def __init__(self, floats: _exact.Triangle, points: tuple[IntPoint, IntPoint, IntPoint]) -> None:
        a, b, c = points
        if _dot(n := _cross(_sub(b, a), _sub(c, a)), n) != 0:
            self.kind = TRIANGLE
            self.points: tuple[IntPoint, ...] = points
            self.floats: tuple[tuple[float, float, float], ...] = floats
            self.axis = _exact.projection_axis(floats)
            return
        self.axis = None
        if a == b == c:
            self.kind = POINT
            self.points, self.floats = (a,), (floats[0],)
            return
        # Collinear: the segment between the two farthest vertices holds the third (ties: vertex order).
        pairs = ((0, 1), (0, 2), (1, 2))
        lengths = [point_point(points[i], points[j])[0] for i, j in pairs]
        i, j = pairs[lengths.index(max(lengths))]
        self.kind = SEGMENT
        self.points, self.floats = (points[i], points[j]), (floats[i], floats[j])

    def scaled(self, shift: int) -> "Shape":
        """The same shape in a unit ``2**shift`` times finer: every integer coordinate times ``2**shift``.

        Kind, projection axis and stored floats do not depend on the unit, so they are shared, not recomputed.
        """
        out = Shape.__new__(Shape)
        out.kind, out.axis, out.floats = self.kind, self.axis, self.floats
        out.points = tuple((x << shift, y << shift, z << shift) for x, y, z in self.points)
        return out

    def edges(self) -> tuple[tuple[IntPoint, IntPoint], ...]:
        p = self.points
        if self.kind == TRIANGLE:
            return ((p[0], p[1]), (p[1], p[2]), (p[2], p[0]))
        if self.kind == SEGMENT:
            return ((p[0], p[1]),)
        return ()


def _to_shape(point: IntPoint, shape: Shape) -> Ratio:
    """Squared distance from a point to a shape."""
    if shape.kind == TRIANGLE:
        return point_triangle(point, *shape.points)
    if shape.kind == SEGMENT:
        return point_segment(point, *shape.points)
    return point_point(point, shape.points[0])


def _meets(a: Shape, b: Shape) -> bool:
    """Exact contact test for pairs that involve a triangle. Other pairs are decided by their distances."""
    if a.kind == TRIANGLE and b.kind == TRIANGLE:
        return _exact.classify(a.floats, b.floats, 0, a.axis) != _exact.NONE  # type: ignore[arg-type]
    if a.kind == TRIANGLE or b.kind == TRIANGLE:
        tri, other = (a, b) if a.kind == TRIANGLE else (b, a)
        p = other.floats[0]
        q = other.floats[1] if other.kind == SEGMENT else p
        return _exact.segment_meets_triangle(p, q, tri.floats)  # type: ignore[arg-type]
    return False


def boundary_candidates(a: Shape, b: Shape) -> list[Ratio]:
    """The vertex-to-shape and edge-to-edge squared distances (15 for two triangles). Valid only for disjoint shapes."""
    found = [_to_shape(p, b) for p in a.points] + [_to_shape(q, a) for q in b.points]
    for p1, q1 in a.edges():
        for p2, q2 in b.edges():
            found.append(segment_segment(p1, q1, p2, q2))
    return found


def shape_distance2(a: Shape, b: Shape) -> Ratio:
    """The exact squared distance between two shapes, reduced. Contact is decided first (see the module documentation)."""
    if _meets(a, b):
        return ZERO
    return reduced(minimum(boundary_candidates(a, b)))
