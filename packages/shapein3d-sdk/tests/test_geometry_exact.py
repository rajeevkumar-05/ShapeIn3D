"""Tests of the exact predicates behind the self-intersection analysis (``shapein3d.geometry._exact``).

They check the predicates against an independent rational reference (``geometry_reference``), check that
the floating point filters never change an answer, and check scale and symmetry properties.
"""

import itertools
import math
import random
import unittest
from fractions import Fraction
from unittest import mock

import geometry_reference as ref
from shapein3d.geometry import _exact as ex

T = ex.Triangle


def tri(*points):  # type: ignore[no-untyped-def]
    return tuple(tuple(float(c) for c in p) for p in points)


UNIT = tri((0, 0, 0), (1, 0, 0), (0, 1, 0))  # in the z = 0 plane, normal +z


class SideAndOrientTests(unittest.TestCase):
    def test_side_signs(self) -> None:
        a, b, c = UNIT
        self.assertEqual(ex.side(a, b, c, (0.2, 0.2, 1.0)), 1)
        self.assertEqual(ex.side(a, b, c, (0.2, 0.2, -1.0)), -1)
        self.assertEqual(ex.side(a, b, c, (5.0, -7.0, 0.0)), 0)

    def test_a_point_one_ulp_off_the_plane_is_not_on_it(self) -> None:
        a, b, c = tri((0, 0, 0), (1, 0, 0), (0, 1, 0))
        tiny = math.ulp(1.0) * 2 ** -40
        self.assertEqual(ex.side(a, b, c, (0.3, 0.3, tiny)), 1)
        self.assertEqual(ex.side(a, b, c, (0.3, 0.3, -tiny)), -1)
        self.assertEqual(ex.side(a, b, c, (0.3, 0.3, 5e-324)), 1)

    def test_nearly_collinear_points_are_decided_exactly(self) -> None:
        # (0.1, 0.1) is not exactly on the line y = x? it is: both coordinates are the same float.
        self.assertEqual(ex.orient2d((0.0, 0.0), (1.0, 1.0), (0.1, 0.1)), 0)
        self.assertEqual(ex.orient2d((0.0, 0.0), (1.0, 1.0), (0.1, math.nextafter(0.1, 1.0))), 1)
        self.assertEqual(ex.orient2d((0.0, 0.0), (1.0, 1.0), (0.1, math.nextafter(0.1, -1.0))), -1)
        # a classic: the float result of the naive determinant is 0 or the wrong sign here
        a, b = (0.5, 0.5), (12.0, 12.0)
        c = (24.0, 24.0)
        self.assertEqual(ex.orient2d(a, b, c), 0)
        self.assertEqual(ex.orient2d(a, b, (24.0, math.nextafter(24.0, 25.0))), 1)

    def test_orient2d_is_antisymmetric_and_cyclic(self) -> None:
        rng = random.Random(11)
        for _ in range(300):
            p, q, r = (tuple(rng.randint(-4, 4) / 2 for _ in range(2)) for _ in range(3))
            s = ex.orient2d(p, q, r)
            self.assertEqual(s, ex.orient2d(q, r, p))
            self.assertEqual(s, -ex.orient2d(q, p, r))

    def test_the_filter_never_changes_an_answer(self) -> None:
        rng = random.Random(5)
        samples = []
        for scale in (1.0, 1e-120, 1e120, 3e-300):
            for _ in range(250):
                pts = [tuple(rng.randint(-3, 3) * scale * (1 + rng.choice([0, 0, 2.0 ** -52])) for _ in range(3)) for _ in range(4)]
                samples.append(pts)
        with_filter = [ex.side(*pts) for pts in samples]
        with mock.patch.object(ex, "FILTERS_ENABLED", False):
            without_filter = [ex.side(*pts) for pts in samples]
        self.assertEqual(with_filter, without_filter)
        self.assertIn(0, with_filter)  # the sample has exact degeneracies, which is where a filter could fail

    def test_orient2d_filter_never_changes_an_answer(self) -> None:
        rng = random.Random(6)
        samples = [tuple((rng.randint(-3, 3) * 1e-3, rng.randint(-3, 3) * 1e-3) for _ in range(3)) for _ in range(800)]
        with_filter = [ex.orient2d(*s) for s in samples]
        with mock.patch.object(ex, "FILTERS_ENABLED", False):
            self.assertEqual(with_filter, [ex.orient2d(*s) for s in samples])


class SegmentTriangleTests(unittest.TestCase):
    def test_through_the_interior_edge_and_vertex(self) -> None:
        self.assertTrue(ex.segment_meets_triangle((0.2, 0.2, -1.0), (0.2, 0.2, 1.0), UNIT))
        self.assertTrue(ex.segment_meets_triangle((0.5, 0.0, -1.0), (0.5, 0.0, 1.0), UNIT))  # through an edge
        self.assertTrue(ex.segment_meets_triangle((0.0, 0.0, -1.0), (0.0, 0.0, 1.0), UNIT))  # through a vertex

    def test_ending_on_the_triangle_counts(self) -> None:
        self.assertTrue(ex.segment_meets_triangle((0.2, 0.2, 0.0), (0.2, 0.2, 1.0), UNIT))

    def test_missing_cases(self) -> None:
        self.assertFalse(ex.segment_meets_triangle((0.8, 0.8, -1.0), (0.8, 0.8, 1.0), UNIT))  # beside the triangle
        self.assertFalse(ex.segment_meets_triangle((0.2, 0.2, 0.5), (0.2, 0.2, 1.0), UNIT))  # above it
        self.assertFalse(ex.segment_meets_triangle((0.2, 0.2, 1e-300), (0.2, 0.2, 1.0), UNIT))  # a hair above

    def test_coplanar_segments(self) -> None:
        self.assertTrue(ex.segment_meets_triangle((-1.0, 0.2, 0.0), (0.5, 0.2, 0.0), UNIT))  # enters through an edge
        self.assertTrue(ex.segment_meets_triangle((0.1, 0.1, 0.0), (0.2, 0.2, 0.0), UNIT))  # inside entirely
        self.assertTrue(ex.segment_meets_triangle((-1.0, 1.0, 0.0), (1.0, 1.0, 0.0), UNIT))  # touches the vertex (0, 1)
        self.assertTrue(ex.segment_meets_triangle((-1.0, 1.5, 0.0), (1.5, -1.0, 0.0), UNIT))  # cuts across the corner at the origin side
        self.assertFalse(ex.segment_meets_triangle((2.0, 2.0, 0.0), (3.0, 3.0, 0.0), UNIT))  # apart, in the plane


class ClassifyCasesTests(unittest.TestCase):
    def c(self, a, b, shared: int = 0) -> int:  # type: ignore[no-untyped-def]
        return ex.classify(a, b, shared)

    def test_separated_triangles(self) -> None:
        self.assertEqual(self.c(UNIT, tri((0, 0, 1), (1, 0, 1), (0, 1, 1))), ex.NONE)  # parallel planes
        self.assertEqual(self.c(UNIT, tri((5, 5, -1), (6, 5, 1), (5, 6, 1))), ex.NONE)  # straddles the plane, far away

    def test_crossing(self) -> None:
        other = tri((0.25, 0.25, -1), (0.25, 0.25, 1), (2, 2, 0))
        self.assertEqual(self.c(UNIT, other), ex.CROSS)
        self.assertEqual(self.c(other, UNIT), ex.CROSS)

    def test_a_vertex_on_a_face_touches(self) -> None:
        self.assertEqual(self.c(UNIT, tri((0.25, 0.25, 0), (0.25, 0.25, 1), (1, 1, 1))), ex.TOUCH)

    def test_an_edge_on_an_edge_touches(self) -> None:
        self.assertEqual(self.c(UNIT, tri((0.5, 0.5, 0), (2, 2, 0), (1, 1, 1))), ex.TOUCH)  # meets the hypotenuse at one point
        self.assertEqual(self.c(UNIT, tri((0, 0, 0), (1, 0, 0), (0.5, -1, 1))), ex.TOUCH)  # shares a whole edge by position

    def test_a_triangle_that_stands_on_another_touches(self) -> None:
        stand = tri((0.2, 0.2, 0), (0.6, 0.2, 0), (0.4, 0.2, 1))
        self.assertEqual(self.c(UNIT, stand), ex.TOUCH)  # an edge lies in the plane, the rest above

    def test_endpoint_contact_of_two_straddling_triangles_touches(self) -> None:
        # Both straddle each other's plane, but their cut segments meet only at one point of the line.
        a = tri((0, 0, -1), (0, 0, 1), (1, 0, 0))  # in the y = 0 plane
        b = tri((1, -1, 0), (1, 1, 0), (2, 0, 0))  # in the z = 0 plane; meets the line y = z = 0 at x in [1, 2]
        self.assertEqual(self.c(a, b), ex.TOUCH)

    def test_coplanar_overlap_touch_and_disjoint(self) -> None:
        self.assertEqual(self.c(UNIT, tri((0.25, 0.25, 0), (2, 0.25, 0), (0.25, 2, 0))), ex.OVERLAP)
        self.assertEqual(self.c(UNIT, UNIT), ex.OVERLAP)  # the same triangle
        self.assertEqual(self.c(UNIT, tri((1, 0, 0), (2, 0, 0), (1, 1, 0))), ex.TOUCH)  # a shared vertex position only
        self.assertEqual(self.c(UNIT, tri((1, 1, 0), (0, 1, 0), (1, 0, 0))), ex.TOUCH)  # the hypotenuse edge on edge
        self.assertEqual(self.c(UNIT, tri((2, 2, 0), (3, 2, 0), (2, 3, 0))), ex.NONE)
        inner = tri((0.1, 0.1, 0), (0.2, 0.1, 0), (0.1, 0.2, 0))
        self.assertEqual(self.c(UNIT, inner), ex.OVERLAP)  # containment
        self.assertEqual(self.c(inner, UNIT), ex.OVERLAP)

    def test_shared_edge_rules(self) -> None:
        a = tri((0, 0, 0), (1, 0, 0), (0, 1, 0))
        fold_flat = tri((0, 0, 0), (1, 0, 0), (0, -1, 0))  # coplanar, opposite side of the shared edge: a normal flat fan
        fold_back = tri((0, 0, 0), (1, 0, 0), (0.5, 1, 0))  # coplanar, same side: overlaps
        hinge = tri((0, 0, 0), (1, 0, 0), (0, 0, 1))  # a different plane: a normal crease
        self.assertEqual(self.c(a, fold_flat, 2), ex.NONE)
        self.assertEqual(self.c(a, fold_back, 2), ex.OVERLAP)
        self.assertEqual(self.c(a, hinge, 2), ex.NONE)
        self.assertEqual(self.c(a, a, 3), ex.OVERLAP)

    def test_shared_vertex_rules(self) -> None:
        a = tri((0, 0, 0), (1, 0, 0), (0, 1, 0))
        fan = tri((0, 0, 0), (-1, 0, 0), (0, -1, 0))  # a coplanar fan around the vertex
        poke = tri((0, 0, 0), (0.25, 0.25, -1), (0.25, 0.25, 1))  # passes through a's interior elsewhere
        pyramid = tri((0, 0, 0), (0, 0, 1), (1, 1, 1))  # leaves upwards
        self.assertEqual(self.c(a, fan, 1), ex.NONE)
        self.assertEqual(self.c(a, poke, 1), ex.CROSS)
        self.assertEqual(self.c(a, pyramid, 1), ex.NONE)
        other_vertex_on_edge = tri((0, 0, 0), (0.5, 0.0, 0), (0.5, -1, 0))  # coplanar, its vertex lies on a's edge
        self.assertEqual(self.c(a, other_vertex_on_edge, 1), ex.TOUCH)


class AgainstTheReferenceTests(unittest.TestCase):
    """Seeded random triangles on a small integer grid, where exact coincidences are frequent."""

    def sample(self, rng: random.Random, plane_bias: bool):  # type: ignore[no-untyped-def]
        def point():  # type: ignore[no-untyped-def]
            z = 0 if plane_bias and rng.random() < 0.8 else rng.randint(-2, 2)
            return (rng.randint(-2, 2), rng.randint(-2, 2), z)

        while True:
            t1 = tuple(tuple(float(c) for c in point()) for _ in range(3))
            t2 = tuple(tuple(float(c) for c in point()) for _ in range(3))
            if not ref.is_flat(t1) and not ref.is_flat(t2):
                return t1, t2

    def test_existence_agrees_with_the_reference(self) -> None:
        rng = random.Random(2024)
        counts = {ex.NONE: 0, ex.TOUCH: 0, ex.OVERLAP: 0, ex.CROSS: 0}
        for n in range(4000):
            a, b = self.sample(rng, plane_bias=n % 2 == 0)
            got = ex.classify(a, b, 0)
            counts[got] += 1
            with self.subTest(a=a, b=b):
                self.assertEqual(got != ex.NONE, ref.meet(a, b))
        for kind, count in counts.items():
            self.assertGreater(count, 20, kind)  # every class is exercised

    def test_overlap_means_positive_coplanar_area_and_nothing_else_does(self) -> None:
        rng = random.Random(77)
        seen = 0
        for _ in range(3000):
            a, b = self.sample(rng, plane_bias=True)
            if ref.distances(b, a) != [0, 0, 0]:
                continue  # keep only coplanar pairs
            seen += 1
            area = ref.coplanar_overlap_area2(a, b)
            kind = ex.classify(a, b, 0)
            with self.subTest(a=a, b=b):
                self.assertEqual(kind == ex.OVERLAP, area > 0)
                self.assertEqual(kind == ex.TOUCH, area == 0 and ref.meet(a, b))
        self.assertGreater(seen, 200)

    def test_crossing_and_touching_match_the_removability_of_the_contact(self) -> None:
        rng = random.Random(31)
        eps = Fraction(1, 10**6)
        crossings = touches = 0
        for _ in range(4000):
            a, b = self.sample(rng, plane_bias=False)
            if ref.distances(b, a) == [0, 0, 0]:
                continue
            kind = ex.classify(a, b, 0)
            if kind == ex.CROSS:
                crossings += 1
                with self.subTest(kind="cross", a=a, b=b):
                    self.assertFalse(ref.contact_is_removable(a, b, eps))
            elif kind == ex.TOUCH:
                touches += 1
                with self.subTest(kind="touch", a=a, b=b):
                    self.assertTrue(ref.contact_is_removable(a, b, eps))
        self.assertGreater(crossings, 50)
        self.assertGreater(touches, 50)

    def test_the_answer_does_not_depend_on_filters_order_or_winding(self) -> None:
        rng = random.Random(8)
        for _ in range(600):
            a, b = self.sample(rng, plane_bias=rng.random() < 0.5)
            want = ex.classify(a, b, 0)
            with mock.patch.object(ex, "FILTERS_ENABLED", False):
                self.assertEqual(ex.classify(a, b, 0), want)
            self.assertEqual(ex.classify(b, a, 0), want)
            for pa, pb in itertools.product(itertools.permutations(a), itertools.permutations(b)):
                if rng.random() < 0.12:
                    self.assertEqual(ex.classify(tuple(pa), tuple(pb), 0), want)  # type: ignore[arg-type]

    def test_exact_scaling_by_powers_of_two_and_translation_keep_the_answer(self) -> None:
        rng = random.Random(9)
        for _ in range(500):
            a, b = self.sample(rng, plane_bias=rng.random() < 0.5)
            want = ex.classify(a, b, 0)
            for factor in (2.0 ** -900, 2.0 ** 700, 2.0 ** -30):
                scaled_a = tuple(tuple(c * factor for c in p) for p in a)
                scaled_b = tuple(tuple(c * factor for c in p) for p in b)
                self.assertEqual(ex.classify(scaled_a, scaled_b, 0), want, factor)  # type: ignore[arg-type]
            # translation by a multiple of a power of two keeps small integer grids exactly representable
            shift = 2.0 ** 20
            moved_a = tuple(tuple(c + shift for c in p) for p in a)
            moved_b = tuple(tuple(c + shift for c in p) for p in b)
            self.assertEqual(ex.classify(moved_a, moved_b, 0), want)  # type: ignore[arg-type]


class ProjectionAxisTests(unittest.TestCase):
    def test_the_axis_has_nonzero_projected_area(self) -> None:
        self.assertEqual(ex.projection_axis(UNIT), 2)
        self.assertEqual(ex.projection_axis(tri((0, 0, 0), (0, 1, 0), (0, 0, 1))), 0)
        self.assertEqual(ex.projection_axis(tri((0, 0, 0), (1, 0, 0), (0, 0, 1))), 1)

    def test_a_degenerate_triangle_has_no_axis(self) -> None:
        self.assertIsNone(ex.projection_axis(tri((0, 0, 0), (1, 1, 1), (2, 2, 2))))
        self.assertIsNone(ex.projection_axis(tri((0, 0, 0), (0, 0, 0), (1, 0, 0))))

    def test_an_extremely_thin_triangle_is_not_degenerate(self) -> None:
        sliver = tri((0, 0, 0), (1, 0, 0), (0.5, 5e-324, 0))
        self.assertEqual(ex.projection_axis(sliver), 2)


if __name__ == "__main__":
    unittest.main()
