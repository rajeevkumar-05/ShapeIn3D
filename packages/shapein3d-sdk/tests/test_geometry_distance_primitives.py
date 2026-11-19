"""Exact squared distances between triangles, segments and points (M014-T02, task 1: ``geometry/_distance.py``).

Expected values come from hand-derived rationals and from ``reference_distance2``, which shares no code with the
module under test: it does not classify shapes, does not use Voronoi regions or the contact predicates of
``_exact``, and works directly on the convex hull of each vertex triple.

``reference_distance2`` rests on one fact. The closest pair ``(p, q)`` of two convex hulls lies in the relative
interior of some face ``Fa`` of the first and ``Fb`` of the second (faces of a hull of three points are subsets of
the points). Taking faces of least dimension, ``(p, q)`` is then the unique minimizer of ``|p - q|^2`` over the
affine hulls of ``Fa`` and ``Fb``: if the minimizer were not unique, the set of minimizers would be a line through
``(p, q)`` that leaves ``Fa x Fb`` through a face of lower dimension with the same value. So the distance is the
smallest value among the vertex subsets whose affine least-squares problem has a unique solution with valid
barycentric coordinates. Every accepted value is a distance between two points of the shapes, so none is below the
true distance. The problem is solved exactly with integers by Cramer's rule.
"""

import itertools
import math
import random
import sys
import unittest
from fractions import Fraction
from types import FrameType
from typing import Any
from unittest import mock

from shapein3d.geometry import _distance as dist
from shapein3d.geometry import _exact as ex

IntPoint = tuple[int, int, int]


# -- independent reference -------------------------------------------------------------------------------


def _sub(a: IntPoint, b: IntPoint) -> IntPoint:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: IntPoint, b: IntPoint) -> int:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _det(m: list[list[int]]) -> int:
    if len(m) == 1:
        return m[0][0]
    if len(m) == 2:
        return m[0][0] * m[1][1] - m[0][1] * m[1][0]
    return (
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    )


_SUBSETS = [s for k in (1, 2, 3) for s in itertools.combinations(range(3), k)]


def reference_distance2(a: list[IntPoint], b: list[IntPoint]) -> Fraction:
    """The squared distance between the convex hulls of two integer point triples (see the module documentation)."""
    best: Fraction | None = None
    for sa in _SUBSETS:
        for sb in _SUBSETS:
            ea = [_sub(a[i], a[sa[0]]) for i in sa[1:]]
            eb = [_sub(b[sb[0]], b[j]) for j in sb[1:]]  # negated: p - q = r + sum(s_i ea_i) - sum(t_j eb_j)
            columns = ea + eb
            if len(columns) > 3:
                continue  # four or more parameters in 3D never have a unique minimizer
            r = _sub(a[sa[0]], b[sb[0]])
            if not columns:
                value = Fraction(_dot(r, r))
            else:
                gram = [[_dot(u, v) for v in columns] for u in columns]
                rhs = [-_dot(u, r) for u in columns]
                det = _det(gram)
                if det == 0:
                    continue
                xs = [_det([row[:i] + [rhs[k]] + row[i + 1 :] for k, row in enumerate(gram)]) for i in range(len(columns))]
                if det < 0:
                    det, xs = -det, [-x for x in xs]
                xa, xb = xs[: len(ea)], xs[len(ea) :]
                if any(x < 0 for x in xs) or sum(xa) > det or sum(xb) > det:
                    continue
                v = tuple(det * r[c] + sum(x * col[c] for x, col in zip(xs, columns)) for c in range(3))
                value = Fraction(v[0] * v[0] + v[1] * v[1] + v[2] * v[2], det * det)
            if best is None or value < best:
                best = value
    assert best is not None
    return best


def lattice_points(t: list[IntPoint], n: int) -> list[IntPoint]:
    """``n`` times the points ``(i a + j b + k c) / n`` with ``i + j + k = n``: a rational lattice on the hull."""
    out = []
    for i in range(n + 1):
        for j in range(n + 1 - i):
            k = n - i - j
            out.append(tuple(i * t[0][c] + j * t[1][c] + k * t[2][c] for c in range(3)))
    return out  # type: ignore[return-value]


# -- helpers ---------------------------------------------------------------------------------------------

Tri = tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]


def tri(*points: tuple[float, float, float]) -> Tri:
    return tuple(tuple(float(c) for c in p) for p in points)  # type: ignore[return-value]


def shapes(ta: Tri, tb: Tri) -> tuple[dist.Shape, dist.Shape, int, int]:
    (pa, pb), unit, bits = dist.scale_pair(list(ta), list(tb))
    return dist.Shape(ta, (pa[0], pa[1], pa[2])), dist.Shape(tb, (pb[0], pb[1], pb[2])), unit, bits


def d2(ta: Tri, tb: Tri) -> Fraction:
    """The squared distance in the original coordinates, through the module under test."""
    a, b, unit, _ = shapes(ta, tb)
    numerator, denominator = dist.shape_distance2(a, b)
    return Fraction(numerator, denominator * unit * unit)


def candidates(ta: Tri, tb: Tri) -> list[Fraction]:
    a, b, unit, _ = shapes(ta, tb)
    return [Fraction(n, d * unit * unit) for n, d in dist.boundary_candidates(a, b)]


BASE = tri((0, 0, 0), (4, 0, 0), (0, 4, 0))  # z = 0


# -- shapes and scaling ----------------------------------------------------------------------------------


class ScalingTests(unittest.TestCase):
    def test_common_unit_is_exact(self) -> None:
        points_a = [(0.1, -2.5, 1e-10), (3.0, 0.0, 0.0)]
        points_b = [(1e20, 0.125, -7.75)]
        (sa, sb), unit, bits = dist.scale_pair(points_a, points_b)
        self.assertEqual(unit & (unit - 1), 0)  # a power of two
        for floats, ints in ((points_a, sa), (points_b, sb)):
            for p, q in zip(floats, ints):
                for value, integer in zip(p, q):
                    self.assertEqual(Fraction(value), Fraction(integer, unit))
        self.assertEqual(bits, max(abs(c).bit_length() for q in sa + sb for c in q))

    def test_integers_need_no_scaling(self) -> None:
        (sa,), unit, bits = dist.scale_pair([(1.0, -2.0, 3.0)])
        self.assertEqual((sa, unit, bits), ([(1, -2, 3)], 1, 2))

    def test_bound_formula(self) -> None:
        self.assertEqual(dist.rational_bits_bound(0), dist.RATIONAL_BITS_FACTOR + dist.RATIONAL_BITS_CONSTANT)
        self.assertEqual(dist.rational_bits_bound(100), 11 * 101 + 13)


class ShapeTests(unittest.TestCase):
    def shape(self, t: Tri) -> dist.Shape:
        a, _, _, _ = shapes(t, t)
        return a

    def test_positive_area_is_a_triangle(self) -> None:
        s = self.shape(BASE)
        self.assertEqual(s.kind, dist.TRIANGLE)
        self.assertEqual(len(s.edges()), 3)
        self.assertIsNotNone(s.axis)

    def test_one_ulp_off_the_line_is_a_triangle(self) -> None:
        s = self.shape(tri((0, 0, 0), (1, 1, 1), (2, 2, math.nextafter(2.0, 3.0))))
        self.assertEqual(s.kind, dist.TRIANGLE)

    def test_three_equal_vertices_are_a_point(self) -> None:
        s = self.shape(tri((1, 2, 3), (1, 2, 3), (1, 2, 3)))
        self.assertEqual((s.kind, s.points, s.edges(), s.axis), (dist.POINT, ((1, 2, 3),), (), None))

    def test_collinear_vertices_are_the_segment_between_the_farthest(self) -> None:
        for t in (
            tri((1, 0, 0), (0, 0, 0), (2, 0, 0)),
            tri((0, 0, 0), (1, 0, 0), (2, 0, 0)),
            tri((2, 0, 0), (2, 0, 0), (0, 0, 0)),
        ):
            s = self.shape(t)
            self.assertEqual(s.kind, dist.SEGMENT)
            self.assertEqual(sorted(s.points), [(0, 0, 0), (2, 0, 0)])
            self.assertEqual(len(s.edges()), 1)


# -- hand-derived squared distances ----------------------------------------------------------------------


class HandDerivedTests(unittest.TestCase):
    def check(self, ta: Tri, tb: Tri, expected: Fraction | int) -> None:
        expected = Fraction(expected)
        self.assertEqual(d2(ta, tb), expected)
        self.assertEqual(d2(tb, ta), expected)

    def test_parallel_faces_two_apart(self) -> None:
        self.check(BASE, tri((0, 0, 2), (4, 0, 2), (0, 4, 2)), 4)
        self.check(BASE, tri((1, 1, 2), (2, 1, 2), (1, 2, 2)), 4)  # smaller, over the interior

    def test_perpendicular_faces(self) -> None:
        self.check(BASE, tri((1, 1, 2), (3, 1, 2), (1, 1, 6)), 4)

    def test_vertex_to_an_oblique_face(self) -> None:
        face = tri((3, 0, 0), (0, 3, 0), (0, 0, 3))  # x + y + z = 3: the origin is 3 / sqrt(3) away
        self.check(face, tri((0, 0, 0), (-1, -2, 0), (-2, -1, 0)), 3)
        self.check(face, tri((0, 0, 0), (0, 0, 0), (0, 0, 0)), 3)

    def test_skew_segments_with_a_rational_distance(self) -> None:
        # closest points (1/2, 1/2, 0) and (1, 0, 1): 1/4 + 1/4 + 1 = 3/2
        self.check(tri((0, 0, 0), (1, 1, 0), (0.5, 0.5, 0)), tri((1, 0, 1), (0, 1, 2), (0.5, 0.5, 1.5)), Fraction(3, 2))

    def test_skew_edges_of_triangles(self) -> None:
        ta = tri((0, 0, 0), (2, 2, 0), (1, 1, -2))  # in the plane x = y, at or below z = 0
        tb = tri((2, 0, 1), (0, 2, 1), (1, 1, 3))  # in the plane x + y = 2, at or above z = 1
        self.check(ta, tb, 1)

    def test_coplanar_gap(self) -> None:
        a = tri((0, 0, 0), (2, 0, 0), (0, 2, 0))
        self.check(a, tri((2, 2, 0), (4, 2, 0), (2, 4, 0)), 2)  # (2, 2) to the line x + y = 2

    def test_parallel_edges(self) -> None:
        ta = tri((0, 0, 0), (4, 0, 0), (2, 0, -3))  # y = 0, z <= 0
        tb = tri((1, 3, 4), (3, 3, 4), (2, 3, 9))  # y = 3, z >= 4
        self.check(ta, tb, 25)

    def test_collinear_segments(self) -> None:
        seg = tri((0, 0, 0), (2, 0, 0), (1, 0, 0))
        self.check(seg, tri((5, 0, 0), (7, 0, 0), (6, 0, 0)), 9)
        self.check(seg, tri((1, 0, 0), (3, 0, 0), (2, 0, 0)), 0)  # overlapping
        self.check(seg, tri((2, 0, 0), (3, 0, 0), (2.5, 0, 0)), 0)  # end to end

    def test_parallel_segments(self) -> None:
        seg = tri((0, 0, 0), (2, 0, 0), (1, 0, 0))
        self.check(seg, tri((1, 3, 4), (5, 3, 4), (3, 3, 4)), 25)
        self.check(seg, tri((4, 3, 0), (6, 3, 0), (5, 3, 0)), 13)  # (2, 0, 0) to (4, 3, 0)

    def test_point_and_segment_like_triangles(self) -> None:
        self.check(BASE, tri((1, 1, 5), (1, 1, 5), (1, 1, 5)), 25)
        self.check(BASE, tri((1, 1, 0), (1, 1, 0), (1, 1, 0)), 0)  # a point in the face
        self.check(BASE, tri((0, -1, 1), (2, -1, 1), (1, -1, 1)), 2)  # parallel to the edge y = 0
        self.check(BASE, tri((1, 1, -1), (1, 1, 1), (1, 1, 0)), 0)  # a segment through the face
        self.check(tri((0, 0, 0), (0, 0, 0), (0, 0, 0)), tri((3, 4, 0), (3, 4, 0), (3, 4, 0)), 25)
        self.check(tri((0, 0, 0), (0, 0, 0), (0, 0, 0)), tri((-1, 1, 0), (1, 1, 0), (0, 1, 0)), 1)

    def test_touching_and_overlapping_triangles(self) -> None:
        self.check(BASE, tri((1, 1, 0), (2, 1, 3), (1, 2, 3)), 0)  # a vertex on the face
        self.check(BASE, tri((4, 0, 0), (5, 0, 1), (5, 1, 1)), 0)  # vertex to vertex
        self.check(BASE, tri((1, 1, 0), (5, 1, 0), (1, 5, 0)), 0)  # coplanar overlap

    def test_piercing_edge_with_every_boundary_candidate_positive(self) -> None:
        # The edge (1, 1, -1)-(1, 1, 1) pierces the interior of BASE at (1, 1, 0); the edge x + y = 4 of BASE passes
        # through the interior of the other triangle at (3, 1, 0). No vertex or edge of one reaches an edge of the other.
        piercing = tri((1, 1, -1), (1, 1, 1), (20, 1, 0))
        found = candidates(BASE, piercing)
        self.assertEqual(len(found), 15)
        self.assertTrue(all(value > 0 for value in found), found)
        self.assertEqual(ex.classify(BASE, piercing, 0), ex.CROSS)
        self.check(BASE, piercing, 0)

    def test_results_are_reduced(self) -> None:
        a, b, _, _ = shapes(BASE, tri((3, 4, 1), (3, 4, 1), (3, 4, 1)))  # (3, 4, 1) to the line x + y = 4
        numerator, denominator = dist.shape_distance2(a, b)
        self.assertEqual((numerator, denominator), (11, 2))
        self.assertEqual(math.gcd(numerator, denominator), 1)


class ScaleTests(unittest.TestCase):
    def test_tiny_and_huge_scales(self) -> None:
        for scale in (1e-150, 1e150):
            ta = tri((0, 0, 0), (4 * scale, 0, 0), (0, 4 * scale, 0))
            gap = 2 * scale
            tb = tri((0, 0, gap), (4 * scale, 0, gap), (0, 4 * scale, gap))
            self.assertEqual(d2(ta, tb), Fraction(gap) ** 2)

    def test_offset_two_to_the_forty(self) -> None:
        o = 2.0**40
        ta = tri((o, o, o), (o + 4, o, o), (o, o + 4, o))
        tb = tri((o + 0.5, o + 0.5, o + 2), (o + 1.5, o + 0.5, o + 2), (o + 0.5, o + 1.5, o + 2))
        self.assertEqual(d2(ta, tb), 4)
        tc = tri((o + 2.5, o + 2.5, o), (o + 4.5, o + 2.5, o), (o + 2.5, o + 4.5, o))  # coplanar, 1 / sqrt(2) away
        self.assertEqual(d2(ta, tc), Fraction(1, 2))

    def test_a_point_one_ulp_from_the_face(self) -> None:
        tiny = 2.0**-60
        self.assertEqual(d2(BASE, tri((1, 1, tiny), (1, 1, tiny), (1, 1, tiny))), Fraction(tiny) ** 2)
        self.assertEqual(d2(BASE, tri((1, 1, tiny), (2, 1, 1), (1, 2, 1))), Fraction(tiny) ** 2)


# -- random pairs against the reference ------------------------------------------------------------------

VARIANTS = ((0, 0), (3, 0), (20, 0), (3, 1 << 40), (-10, 0))
"""``(s, offset)``: float coordinates are ``integer / 2**s + offset``, all exactly representable."""


def _random_triangle(rng: random.Random, kind: str, other: list[IntPoint] | None) -> list[IntPoint]:
    def point(span: int = 6) -> IntPoint:
        return (rng.randint(-span, span), rng.randint(-span, span), rng.randint(-span, span))

    if kind == "point":
        p = point()
        return [p, p, p]
    if kind == "segment":
        p, q = point(3), point(3)
        middle = (p[0] + q[0], p[1] + q[1], p[2] + q[2])  # 2 p, 2 q and p + q are collinear
        vertices = [(2 * p[0], 2 * p[1], 2 * p[2]), (2 * q[0], 2 * q[1], 2 * q[2]), middle]
        rng.shuffle(vertices)
        return vertices
    if kind == "coplanar":
        return [(x, y, 0) for x, y, _ in (point(), point(), point())]
    if kind == "parallel" and other is not None:
        shift = point(3)
        moved = [(v[0] + shift[0], v[1] + shift[1], v[2] + shift[2]) for v in other]
        if rng.random() < 0.5:
            moved[2] = point()  # keeps one edge parallel
        return moved
    if kind == "touching" and other is not None:
        i, j = rng.sample(range(3), 2)
        anchor = other[i] if rng.random() < 0.5 else (
            (other[i][0] + other[j][0]) // 2, (other[i][1] + other[j][1]) // 2, (other[i][2] + other[j][2]) // 2
        )
        return [anchor, point(), point()]
    if kind == "crossing":
        x, y = rng.randint(-2, 2), rng.randint(-2, 2)
        return [(x, y, -rng.randint(1, 4)), (x + rng.randint(-3, 3), y + rng.randint(-3, 3), rng.randint(1, 4)), point()]
    return [point(), point(), point()]


KINDS = ("generic", "generic", "coplanar", "parallel", "touching", "crossing", "point", "segment")


def random_pairs(seed: int, count: int) -> list[tuple[list[IntPoint], list[IntPoint], int, int]]:
    rng = random.Random(seed)
    out = []
    for _ in range(count):
        kind_a = rng.choice(("generic", "coplanar", "point", "segment", "crossing"))
        a = _random_triangle(rng, kind_a, None)
        kind_b = rng.choice(KINDS)
        if kind_a == "coplanar" and kind_b == "generic":
            kind_b = "coplanar"
        b = _random_triangle(rng, kind_b, a)
        s, offset = rng.choice(VARIANTS)
        out.append((a, b, s, offset))
    return out


def to_floats(points: list[IntPoint], s: int, offset: int) -> Tri:
    out = []
    for p in points:
        q = []
        for c in p:
            exact = Fraction(c, 2**s) + offset if s >= 0 else Fraction(c * 2 ** (-s)) + offset
            value = float(exact)
            assert Fraction(value) == exact, (c, s, offset)
            q.append(value)
        out.append((q[0], q[1], q[2]))
    return (out[0], out[1], out[2])


def true_d2(a: list[IntPoint], b: list[IntPoint], s: int) -> Fraction:
    return reference_distance2(a, b) / Fraction(4) ** s


class ReferenceTests(unittest.TestCase):
    def test_reference_on_the_hand_derived_cases(self) -> None:
        base = [(0, 0, 0), (4, 0, 0), (0, 4, 0)]
        self.assertEqual(reference_distance2(base, [(1, 1, -1), (1, 1, 1), (20, 1, 0)]), 0)
        self.assertEqual(reference_distance2(base, [(0, 0, 2), (4, 0, 2), (0, 4, 2)]), 4)
        self.assertEqual(reference_distance2([(0, 0, 0), (2, 2, 0), (1, 1, 0)], [(2, 0, 2), (0, 2, 4), (1, 1, 3)]), 6)

    def test_ten_thousand_seeded_pairs_equal_the_reference(self) -> None:
        pairs = random_pairs(20140, 10_000)
        zero = 0
        for index, (a, b, s, offset) in enumerate(pairs):
            ta, tb = to_floats(a, s, offset), to_floats(b, s, offset)
            got = d2(ta, tb)
            expected = true_d2(a, b, s)
            if got != expected:
                self.fail(f"pair {index}: {a} {b} s={s} offset={offset}: {got} != {expected}")
            zero += got == 0
        # the sample must exercise contact and separation alike
        self.assertGreater(zero, 1000)
        self.assertGreater(len(pairs) - zero, 4000)

    def test_no_lattice_point_is_closer(self) -> None:
        n = 4
        for a, b, _, _ in random_pairs(7, 400):
            result = d2(to_floats(a, 0, 0), to_floats(b, 0, 0))
            closest = min(
                Fraction(_dot(_sub(p, q), _sub(p, q)), n * n) for p in lattice_points(a, n) for q in lattice_points(b, n)
            )
            self.assertLessEqual(result, closest, (a, b))

    def test_the_sample_covers_every_shape_pair_kind(self) -> None:
        seen = set()
        classes = set()
        hidden_contacts = 0  # meeting triangles whose 15 boundary candidates are all positive
        for a, b, _, _ in random_pairs(20140, 2000):
            ta, tb = to_floats(a, 0, 0), to_floats(b, 0, 0)
            sa, sb, _, _ = shapes(ta, tb)
            seen.add((sa.kind, sb.kind))
            if sa.kind == sb.kind == dist.TRIANGLE:
                found = ex.classify(ta, tb, 0, sa.axis)
                classes.add(found)
                if found != ex.NONE and min(candidates(ta, tb)) > 0:
                    hidden_contacts += 1
        kinds = (dist.TRIANGLE, dist.SEGMENT, dist.POINT)
        self.assertEqual(seen, {(x, y) for x in kinds for y in kinds})
        self.assertEqual(classes, {ex.NONE, ex.TOUCH, ex.OVERLAP, ex.CROSS})
        self.assertGreater(hidden_contacts, 0)


class DeterminismTests(unittest.TestCase):
    def test_repeated_runs_and_symmetry(self) -> None:
        pairs = [(to_floats(a, s, o), to_floats(b, s, o)) for a, b, s, o in random_pairs(99, 500)]

        def run() -> list[tuple[int, int]]:
            out = []
            for ta, tb in pairs:
                a, b, _, _ = shapes(ta, tb)
                out.append(dist.shape_distance2(a, b))
            return out

        first = run()
        self.assertEqual(run(), first)
        for (ta, tb), value in zip(pairs, first):
            a, b, _, _ = shapes(tb, ta)
            self.assertEqual(dist.shape_distance2(a, b), value)
            rotated = (tb[1], tb[2], tb[0])
            reversed_ = (ta[2], ta[1], ta[0])
            a, b, _, _ = shapes(reversed_, rotated)
            self.assertEqual(dist.shape_distance2(a, b), value)

    def test_without_the_float_filters(self) -> None:
        pairs = random_pairs(5, 300)
        with mock.patch.object(ex, "FILTERS_ENABLED", False):
            unfiltered = [d2(to_floats(a, s, o), to_floats(b, s, o)) for a, b, s, o in pairs]
        self.assertEqual(unfiltered, [d2(to_floats(a, s, o), to_floats(b, s, o)) for a, b, s, o in pairs])


# -- bit-length bound ------------------------------------------------------------------------------------


class BitBoundTests(unittest.TestCase):
    """``rational_bits_bound(B)`` bounds every integer formed in a shape-pair evaluation, checked by tracing.

    A trace function records every integer held by a local variable or returned in the frames of ``_distance`` and
    ``_exact``. Products that are only compared and never stored are covered by recording, for every comparison of
    two fractions, the bit length of the actual products (``less``) and, for the crossing ranges of ``_exact``, the
    sum of the bit lengths of numerator and denominator (an upper bound of their product's). The parts of the floats
    themselves (``as_integer_ratio`` and the common unit inside ``_exact._integers``, at most 1075 bits by the binary64
    format whatever ``B``) are not values formed from the coordinates and are not recorded; the scaled coordinates
    ``_integers`` returns are.
    """

    FILES = {dist.__file__, ex.__file__}

    def measure(self, ta: Tri, tb: Tri) -> tuple[int, int]:
        largest = 0

        def record(value: Any) -> None:
            nonlocal largest
            if isinstance(value, bool):
                return
            if isinstance(value, int):
                largest = max(largest, abs(value).bit_length())
            elif isinstance(value, (tuple, list)):
                for item in value:
                    record(item)

        def local(frame: FrameType, event: str, arg: Any) -> Any:
            nonlocal largest
            if frame.f_code.co_name != "_integers":  # its locals are the parts of floats; its result is recorded
                for value in frame.f_locals.values():
                    record(value)
            if event == "return":
                record(arg)
                if frame.f_code.co_name == "_cut_range":
                    for numerator, denominator in arg:
                        largest = max(largest, abs(numerator).bit_length() + denominator.bit_length())
            return local

        def tracer(frame: FrameType, event: str, arg: Any) -> Any:
            return local if frame.f_code.co_filename in self.FILES else None

        original_less = dist.less

        def less(x: tuple[int, int], y: tuple[int, int]) -> bool:
            record(x[0] * y[1])
            record(y[0] * x[1])
            return original_less(x, y)

        a, b, _, bits = shapes(ta, tb)
        previous = sys.gettrace()
        with mock.patch.object(dist, "less", less), mock.patch.object(ex, "FILTERS_ENABLED", False):
            sys.settrace(tracer)
            try:
                dist.shape_distance2(a, b)
            finally:
                sys.settrace(previous)
        return largest, bits

    def extreme_pairs(self) -> list[tuple[Tri, Tri]]:
        rng = random.Random(4)
        out: list[tuple[Tri, Tri]] = []
        for magnitude in (1e-300, 1e150, 1e300):
            m = magnitude

            def p() -> tuple[float, float, float]:
                return (rng.uniform(-m, m), rng.uniform(-m, m), rng.uniform(-m, m))

            fine = 5e-324  # forces the finest unit, 2**-1074: the largest possible scaled integers
            for _ in range(12):
                out.append((tri(p(), p(), (fine, fine, fine)), tri(p(), p(), p())))
            # crossing pairs reach the crossing-range comparison of ``_exact``
            out.append((tri((-m, -m, 0), (m, -m / 3, 0), (-m / 2, m, fine)), tri((0, 0, -m), (m / 7, m / 5, m), (-m, m / 2, m / 3))))
            out.append((tri((-m, -m, fine), (m, -m, -m / 9), (0, m, 0)), tri((-m / 5, 0, -m), (m / 3, m / 7, m), (m, -m, m / 2))))
            # parallel and segment branches
            out.append((tri((-m, 0, 0), (m, 0, fine), (0, 0, 0)), tri((-m, m, m), (m, m, m), (0.0, m, m))))
        return out

    def test_bound_covers_every_value_on_extreme_inputs(self) -> None:
        tightest = 0.0
        for ta, tb in self.extreme_pairs():
            largest, bits = self.measure(ta, tb)
            self.assertLessEqual(largest, dist.rational_bits_bound(bits), (ta, tb))
            tightest = max(tightest, largest / dist.rational_bits_bound(bits))
        # the extreme inputs reach close to the bound, so the check is not vacuous
        self.assertGreater(tightest, 0.95)

    def test_bound_covers_every_value_on_random_inputs(self) -> None:
        for a, b, s, offset in random_pairs(3, 300):
            largest, bits = self.measure(to_floats(a, s, offset), to_floats(b, s, offset))
            self.assertLessEqual(largest, dist.rational_bits_bound(bits))

    def test_extreme_coordinates_still_give_exact_results(self) -> None:
        for ta, tb in self.extreme_pairs()[:6]:
            expected = reference_distance2(*[list(x) for x in dist.scale_pair(list(ta), list(tb))[0]])
            unit = dist.scale_pair(list(ta), list(tb))[1]
            self.assertEqual(d2(ta, tb), expected / (unit * unit))


if __name__ == "__main__":
    unittest.main()
