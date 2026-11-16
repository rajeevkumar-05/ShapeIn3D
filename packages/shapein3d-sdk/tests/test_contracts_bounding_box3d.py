"""Tests for BoundingBox3D: validation, queries, boundary behaviour and conservative transformation."""

import itertools
import json
import math
import random
import unittest
from fractions import Fraction

from pydantic import ValidationError

from shapein3d.contracts import BoundingBox, BoundingBox3D, LengthUnit, Transform3D, Vector3D

X, Y, Z = Vector3D.unit_x(), Vector3D.unit_y(), Vector3D.unit_z()


def v(x: float, y: float, z: float) -> Vector3D:
    return Vector3D(x=x, y=y, z=z)


def box(lo: tuple[float, float, float], hi: tuple[float, float, float], unit: str = "mm") -> BoundingBox3D:
    return BoundingBox3D(min_corner=v(*lo), max_corner=v(*hi), unit=unit)


def random_box(rng: random.Random, unit: str = "mm") -> BoundingBox3D:
    lo = [rng.uniform(-50, 50) for _ in range(3)]
    size = [rng.uniform(0, 30) for _ in range(3)]
    return box(tuple(lo), tuple(a + s for a, s in zip(lo, size, strict=True)), unit)  # type: ignore[arg-type]


def random_point_in(rng: random.Random, b: BoundingBox3D) -> Vector3D:
    lo, hi = b.min_corner, b.max_corner
    return v(rng.uniform(lo.x, hi.x), rng.uniform(lo.y, hi.y), rng.uniform(lo.z, hi.z))


def random_transform(rng: random.Random) -> Transform3D:
    axis = v(rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1) + 2.0)
    scales = [rng.choice([-1, 1]) * rng.uniform(0.3, 4.0) for _ in range(3)]
    return (
        Transform3D.from_translation(v(rng.uniform(-40, 40), rng.uniform(-40, 40), rng.uniform(-40, 40)))
        @ Transform3D.from_axis_angle(axis, rng.uniform(-7, 7))
        @ Transform3D.from_scale(*scales)
    )


class ValidationTests(unittest.TestCase):
    def test_a_valid_box(self) -> None:
        b = box((0, 0, 0), (1, 2, 3))
        self.assertEqual(b.min_corner, v(0, 0, 0))
        self.assertEqual(b.max_corner, v(1, 2, 3))
        self.assertIs(b.unit, LengthUnit.MM)

    def test_minimum_may_not_exceed_maximum_on_any_axis(self) -> None:
        for axis in range(3):
            lo, hi = [0.0, 0.0, 0.0], [1.0, 1.0, 1.0]
            lo[axis], hi[axis] = 2.0, 1.0
            with self.subTest(axis="xyz"[axis]):
                with self.assertRaisesRegex(ValidationError, f"min_corner.{'xyz'[axis]}"):
                    box(tuple(lo), tuple(hi))  # type: ignore[arg-type]

    def test_swapped_corners_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            box((1, 1, 1), (0, 0, 0))

    def test_degenerate_boxes_are_valid(self) -> None:
        for lo, hi in (((1, 2, 3), (1, 2, 3)), ((0, 0, 0), (5, 0, 0)), ((0, 0, 0), (5, 4, 0))):
            with self.subTest(lo=lo, hi=hi):
                self.assertEqual(box(lo, hi).volume, 0.0)

    def test_negative_and_mixed_coordinates_are_valid(self) -> None:
        b = box((-5, -4, -3), (-1, 2, 3))
        self.assertEqual(b.size, v(4, 6, 6))

    def test_coordinates_must_be_finite_numbers(self) -> None:
        for bad in (math.nan, math.inf, -math.inf):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    BoundingBox3D(min_corner={"x": bad, "y": 0, "z": 0}, max_corner=v(1, 1, 1), unit="mm")  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            BoundingBox3D(min_corner={"x": True, "y": 0, "z": 0}, max_corner=v(1, 1, 1), unit="mm")  # type: ignore[arg-type]

    def test_corners_must_be_vectors(self) -> None:
        with self.assertRaises(ValidationError):
            BoundingBox3D(min_corner=(0, 0, 0), max_corner=v(1, 1, 1), unit="mm")  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            BoundingBox3D(min_corner=None, max_corner=v(1, 1, 1), unit="mm")  # type: ignore[arg-type]

    def test_the_unit_is_required_and_must_be_known(self) -> None:
        with self.assertRaises(ValidationError):
            BoundingBox3D(min_corner=v(0, 0, 0), max_corner=v(1, 1, 1))  # type: ignore[call-arg]
        for bad in ("yards", "MM", "", None, 1, True):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    BoundingBox3D(min_corner=v(0, 0, 0), max_corner=v(1, 1, 1), unit=bad)  # type: ignore[arg-type]

    def test_every_length_unit_is_accepted(self) -> None:
        for unit in LengthUnit:
            self.assertIs(box((0, 0, 0), (1, 1, 1), unit.value).unit, unit)

    def test_unknown_fields_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            BoundingBox3D(min_corner=v(0, 0, 0), max_corner=v(1, 1, 1), unit="mm", center=v(0, 0, 0))  # type: ignore[call-arg]

    def test_is_frozen_hashable_and_distinct_from_the_2d_box(self) -> None:
        b = box((0, 0, 0), (1, 1, 1))
        with self.assertRaises(ValidationError):
            b.unit = LengthUnit.M  # type: ignore[misc]
        self.assertEqual(hash(b), hash(box((0, 0, 0), (1, 1, 1))))
        self.assertIsNot(BoundingBox3D, BoundingBox)
        self.assertEqual(sorted(BoundingBox.model_fields), ["x_max", "x_min", "y_max", "y_min"])

    def test_an_invalid_box_built_without_validation_is_caught_on_reuse(self) -> None:
        bad = BoundingBox3D.model_construct(min_corner=v(2, 0, 0), max_corner=v(1, 1, 1), unit=LengthUnit.MM)
        with self.assertRaises(ValidationError):
            BoundingBox3D.model_validate(bad)


class SerializationTests(unittest.TestCase):
    def test_json_is_deterministic_and_round_trips(self) -> None:
        b = box((-1, 0, 2.5), (1, 2, 3.5), "cm")
        text = b.model_dump_json()
        self.assertEqual(
            text,
            '{"min_corner":{"x":-1.0,"y":0.0,"z":2.5},"max_corner":{"x":1.0,"y":2.0,"z":3.5},"unit":"cm"}',
        )
        self.assertEqual(BoundingBox3D.model_validate_json(text), b)
        self.assertEqual(json.loads(text)["unit"], "cm")

    def test_round_trip_for_random_boxes(self) -> None:
        rng = random.Random(1)
        for _ in range(100):
            b = random_box(rng, rng.choice([u.value for u in LengthUnit]))
            self.assertEqual(BoundingBox3D.model_validate_json(b.model_dump_json()), b)
            self.assertEqual(BoundingBox3D.model_validate(b.model_dump()), b)

    def test_json_with_swapped_corners_is_rejected(self) -> None:
        text = '{"min_corner":{"x":1,"y":0,"z":0},"max_corner":{"x":0,"y":1,"z":1},"unit":"mm"}'
        with self.assertRaises(ValidationError):
            BoundingBox3D.model_validate_json(text)

    def test_derived_values_are_not_serialized(self) -> None:
        self.assertEqual(sorted(json.loads(box((0, 0, 0), (1, 1, 1)).model_dump_json())), ["max_corner", "min_corner", "unit"])


class DerivedValueTests(unittest.TestCase):
    def test_size_center_and_volume(self) -> None:
        b = box((-1, 2, 10), (3, 6, 12))
        self.assertEqual(b.size, v(4, 4, 2))
        self.assertEqual(b.center, v(1, 4, 11))
        self.assertEqual(b.volume, 32.0)

    def test_dimensions_are_in_the_box_unit_and_volume_is_cubic(self) -> None:
        b = box((0, 0, 0), (10, 20, 30), "cm")
        self.assertEqual(b.volume, 6000.0)

    def test_properties_for_random_boxes(self) -> None:
        rng = random.Random(2)
        for _ in range(100):
            b = random_box(rng)
            size, center = b.size, b.center
            self.assertTrue(math.isclose(b.volume, size.x * size.y * size.z, rel_tol=1e-12, abs_tol=1e-12))
            self.assertTrue(b.contains_point(center))
            self.assertTrue((b.min_corner + size).is_close(b.max_corner, rel_tol=1e-12, abs_tol=1e-9))
            self.assertTrue((center - b.min_corner).is_close(b.max_corner - center, rel_tol=1e-9, abs_tol=1e-9))

    def test_center_cannot_overflow(self) -> None:
        big = 1.7e308
        b = box((-big, -big, -big), (big, big, big))
        self.assertEqual(b.center, Vector3D.zero())
        with self.assertRaises(OverflowError):
            b.size
        with self.assertRaises(OverflowError):
            b.volume

    def test_center_is_correctly_rounded(self) -> None:
        b = box((0.1, 0, 0), (0.2, 0, 0))
        self.assertEqual(b.center.x, float((Fraction(0.1) + Fraction(0.2)) / 2))

    def test_corners_are_in_a_fixed_order(self) -> None:
        b = box((0, 0, 0), (1, 2, 3))
        corners = b.corners()
        self.assertEqual(len(corners), 8)
        self.assertEqual(len(set(corners)), 8)
        self.assertEqual(corners[0], b.min_corner)
        self.assertEqual(corners[-1], b.max_corner)
        self.assertEqual(
            [c.to_tuple() for c in corners],
            [(x, y, z) for x in (0.0, 1.0) for y in (0.0, 2.0) for z in (0.0, 3.0)],
        )

    def test_a_degenerate_box_has_repeated_corners(self) -> None:
        self.assertEqual(len(set(box((1, 1, 1), (1, 1, 1)).corners())), 1)


class ContainmentTests(unittest.TestCase):
    def test_interior_and_exterior_points(self) -> None:
        b = box((0, 0, 0), (10, 10, 10))
        self.assertTrue(b.contains_point(v(5, 5, 5)))
        self.assertFalse(b.contains_point(v(11, 5, 5)))
        self.assertFalse(b.contains_point(v(5, -1, 5)))
        self.assertFalse(b.contains_point(v(5, 5, 100)))

    def test_the_boundary_belongs_to_the_box(self) -> None:
        b = box((0, 0, 0), (10, 10, 10))
        for corner in b.corners():
            self.assertTrue(b.contains_point(corner), corner)
        self.assertTrue(b.contains_point(v(0, 5, 5)))
        self.assertTrue(b.contains_point(v(10, 5, 5)))
        self.assertTrue(b.contains_point(v(5, 0, 5)))
        self.assertTrue(b.contains_point(v(5, 10, 5)))
        self.assertTrue(b.contains_point(v(5, 5, 0)))
        self.assertTrue(b.contains_point(v(5, 5, 10)))
        self.assertTrue(b.contains_point(v(0, 0, 5)))  # on an edge

    def test_one_float_step_outside_is_outside(self) -> None:
        b = box((0, 0, 0), (10, 10, 10))
        for axis in range(3):
            for value, limit in ((math.nextafter(10.0, math.inf), 10.0), (math.nextafter(0.0, -math.inf), 0.0)):
                point = [5.0, 5.0, 5.0]
                point[axis] = value
                with self.subTest(axis=axis, value=value):
                    self.assertFalse(b.contains_point(v(*point)))
                    point[axis] = limit
                    self.assertTrue(b.contains_point(v(*point)))

    def test_a_degenerate_box_contains_exactly_its_own_points(self) -> None:
        point_box = box((1, 2, 3), (1, 2, 3))
        self.assertTrue(point_box.contains_point(v(1, 2, 3)))
        self.assertFalse(point_box.contains_point(v(1, 2, 3.0000001)))
        plane = box((0, 0, 5), (10, 10, 5))
        self.assertTrue(plane.contains_point(v(3, 4, 5)))
        self.assertFalse(plane.contains_point(v(3, 4, 5.1)))

    def test_the_argument_must_be_a_vector(self) -> None:
        with self.assertRaises(TypeError):
            box((0, 0, 0), (1, 1, 1)).contains_point((0, 0, 0))  # type: ignore[arg-type]

    def test_every_sampled_point_of_a_box_is_contained(self) -> None:
        rng = random.Random(3)
        for _ in range(100):
            b = random_box(rng)
            self.assertTrue(b.contains_point(random_point_in(rng, b)))


class IntersectionTests(unittest.TestCase):
    def test_overlapping_nested_and_disjoint(self) -> None:
        a = box((0, 0, 0), (10, 10, 10))
        self.assertTrue(a.intersects(box((5, 5, 5), (15, 15, 15))))
        self.assertTrue(a.intersects(box((2, 2, 2), (3, 3, 3))))  # nested
        self.assertTrue(box((2, 2, 2), (3, 3, 3)).intersects(a))
        self.assertTrue(a.intersects(a))
        self.assertFalse(a.intersects(box((11, 0, 0), (12, 10, 10))))
        self.assertFalse(a.intersects(box((0, 11, 0), (10, 12, 10))))
        self.assertFalse(a.intersects(box((0, 0, 11), (10, 10, 12))))

    def test_boxes_that_only_touch_intersect(self) -> None:
        a = box((0, 0, 0), (10, 10, 10))
        self.assertTrue(a.intersects(box((10, 0, 0), (20, 10, 10))))  # shared face
        self.assertTrue(a.intersects(box((10, 10, 0), (20, 20, 10))))  # shared edge
        self.assertTrue(a.intersects(box((10, 10, 10), (20, 20, 20))))  # shared corner

    def test_a_gap_of_one_float_step_does_not_intersect(self) -> None:
        a = box((0, 0, 0), (10, 10, 10))
        gap = math.nextafter(10.0, math.inf)
        self.assertFalse(a.intersects(box((gap, 0, 0), (20, 10, 10))))

    def test_separation_on_a_single_axis_is_enough(self) -> None:
        a = box((0, 0, 0), (10, 10, 10))
        for axis in range(3):
            lo, hi = [0.0, 0.0, 0.0], [10.0, 10.0, 10.0]
            lo[axis], hi[axis] = 20.0, 30.0
            self.assertFalse(a.intersects(box(tuple(lo), tuple(hi))))  # type: ignore[arg-type]

    def test_degenerate_boxes(self) -> None:
        a = box((0, 0, 0), (10, 10, 10))
        self.assertTrue(a.intersects(box((5, 5, 5), (5, 5, 5))))
        self.assertTrue(a.intersects(box((10, 10, 10), (10, 10, 10))))
        self.assertFalse(a.intersects(box((11, 5, 5), (11, 5, 5))))

    def test_symmetry_and_agreement_with_a_shared_point(self) -> None:
        rng = random.Random(4)
        for _ in range(300):
            a, b = random_box(rng), random_box(rng)
            self.assertEqual(a.intersects(b), b.intersects(a))
            if a.intersects(b):
                # The overlap region has a corner that both boxes contain.
                lo = v(max(a.min_corner.x, b.min_corner.x), max(a.min_corner.y, b.min_corner.y), max(a.min_corner.z, b.min_corner.z))
                self.assertTrue(a.contains_point(lo) and b.contains_point(lo))
            else:
                self.assertFalse(any(a.contains_point(p) for p in b.corners()))
                self.assertFalse(any(b.contains_point(p) for p in a.corners()))

    def test_different_units_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "different units"):
            box((0, 0, 0), (1, 1, 1), "mm").intersects(box((0, 0, 0), (1, 1, 1), "m"))

    def test_the_argument_must_be_a_box(self) -> None:
        with self.assertRaises(TypeError):
            box((0, 0, 0), (1, 1, 1)).intersects(v(0, 0, 0))  # type: ignore[arg-type]


class UnionTests(unittest.TestCase):
    def test_known_union(self) -> None:
        a = box((0, 0, 0), (1, 1, 1))
        b = box((2, -1, 0.5), (3, 0.5, 4))
        self.assertEqual(a.union(b), box((0, -1, 0), (3, 1, 4)))

    def test_union_properties(self) -> None:
        rng = random.Random(5)
        for _ in range(100):
            a, b = random_box(rng), random_box(rng)
            u = a.union(b)
            self.assertEqual(u, b.union(a))
            self.assertEqual(a.union(a), a)
            self.assertEqual(u.union(a), u)
            self.assertEqual(u.unit, a.unit)
            for corner in (*a.corners(), *b.corners()):
                self.assertTrue(u.contains_point(corner))
            # smallest: every face of the union touches a corner of one of the inputs
            self.assertEqual(u.min_corner.x, min(a.min_corner.x, b.min_corner.x))
            self.assertEqual(u.max_corner.z, max(a.max_corner.z, b.max_corner.z))

    def test_union_is_associative(self) -> None:
        rng = random.Random(6)
        for _ in range(40):
            a, b, c = random_box(rng), random_box(rng), random_box(rng)
            self.assertEqual(a.union(b).union(c), a.union(b.union(c)))

    def test_union_of_a_degenerate_box(self) -> None:
        a = box((0, 0, 0), (1, 1, 1))
        self.assertEqual(a.union(box((5, 5, 5), (5, 5, 5))), box((0, 0, 0), (5, 5, 5)))

    def test_different_units_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "never converted"):
            box((0, 0, 0), (1, 1, 1), "mm").union(box((0, 0, 0), (1, 1, 1), "cm"))
        with self.assertRaises(TypeError):
            box((0, 0, 0), (1, 1, 1)).union("box")  # type: ignore[arg-type]


class TransformedTests(unittest.TestCase):
    def test_translation_is_exact_for_representable_values(self) -> None:
        b = box((0, 0, 0), (1, 2, 3), "cm")
        moved = b.transformed(Transform3D.from_translation(v(10, -20, 0.5)))
        self.assertEqual(moved, box((10, -20, 0.5), (11, -18, 3.5), "cm"))
        self.assertEqual(moved.size, b.size)

    def test_identity_returns_an_equal_box(self) -> None:
        rng = random.Random(7)
        for _ in range(30):
            b = random_box(rng)
            self.assertEqual(b.transformed(Transform3D.identity()), b)

    def test_quarter_turn_about_z_swaps_the_horizontal_extents(self) -> None:
        b = box((0, 0, 0), (4, 2, 1))
        turned = b.transformed(Transform3D.from_axis_angle(Z, math.pi / 2))
        self.assertTrue(turned.min_corner.is_close(v(-2, 0, 0), abs_tol=1e-15))
        self.assertTrue(turned.max_corner.is_close(v(0, 4, 1), abs_tol=1e-15))
        self.assertTrue(turned.size.is_close(v(2, 4, 1), abs_tol=1e-14))
        self.assertAlmostEqual(turned.volume, b.volume, delta=1e-13)

    def test_a_rotation_by_45_degrees_grows_the_horizontal_box(self) -> None:
        b = box((-1, -1, 0), (1, 1, 2))
        turned = b.transformed(Transform3D.from_axis_angle(Z, math.pi / 4))
        self.assertTrue(turned.size.is_close(v(2 * math.sqrt(2), 2 * math.sqrt(2), 2), rel_tol=1e-14))
        self.assertGreater(turned.volume, b.volume)
        self.assertTrue(turned.center.is_close(v(0, 0, 1), abs_tol=1e-15))

    def test_non_uniform_scaling_scales_each_axis(self) -> None:
        b = box((1, 2, 3), (2, 4, 6))
        scaled = b.transformed(Transform3D.from_scale(2, 3, 0.5))
        self.assertEqual(scaled, box((2, 6, 1.5), (4, 12, 3)))
        self.assertEqual(scaled.volume, b.volume * 2 * 3 * 0.5)

    def test_negative_scale_mirrors_and_keeps_the_box_valid(self) -> None:
        b = box((1, 2, 3), (2, 4, 6))
        mirrored = b.transformed(Transform3D.from_scale(-1, 1, -2))
        self.assertEqual(mirrored, box((-2, 2, -12), (-1, 4, -6)))

    def test_scale_then_translate_follows_the_composition_order(self) -> None:
        b = box((1, 1, 1), (2, 2, 2))
        trs = Transform3D.from_translation(v(10, 0, 0)) @ Transform3D.from_scale(2, 2, 2)
        self.assertEqual(b.transformed(trs), box((12, 2, 2), (14, 4, 4)))
        reversed_order = Transform3D.from_scale(2, 2, 2) @ Transform3D.from_translation(v(10, 0, 0))
        self.assertEqual(b.transformed(reversed_order), box((22, 2, 2), (24, 4, 4)))

    def test_the_unit_is_preserved(self) -> None:
        for unit in LengthUnit:
            self.assertIs(box((0, 0, 0), (1, 1, 1), unit.value).transformed(Transform3D.identity()).unit, unit)

    def test_a_degenerate_box_stays_valid(self) -> None:
        point = box((1, 2, 3), (1, 2, 3))
        moved = point.transformed(Transform3D.from_translation(v(1, 1, 1)))
        self.assertEqual(moved, box((2, 3, 4), (2, 3, 4)))
        spun = point.transformed(Transform3D.from_axis_angle(Z, 1.0))
        # Rounding outward leaves at most a float step of size on each axis.
        self.assertLess(spun.volume, 1e-40)
        self.assertTrue(spun.contains_point(Transform3D.from_axis_angle(Z, 1.0).transform_point(v(1, 2, 3))))

    def test_the_result_contains_every_transformed_point_of_the_box(self) -> None:
        # The defining property: the result is conservative.
        rng = random.Random(8)
        for _ in range(200):
            b = random_box(rng)
            t = random_transform(rng)
            result = b.transformed(t)
            for corner in b.corners():
                self.assertTrue(result.contains_point(t.transform_point(corner)), (b, t, corner))
            for _ in range(10):
                p = random_point_in(rng, b)
                self.assertTrue(result.contains_point(t.transform_point(p)), (b, t, p))

    def test_the_result_is_tight_to_within_one_float_step_of_the_exact_bounds(self) -> None:
        rng = random.Random(9)
        for _ in range(100):
            b = random_box(rng)
            t = random_transform(rng)
            result = b.transformed(t)
            mapped = [t.transform_point(c) for c in b.corners()]
            for axis in "xyz":
                low = min(getattr(m, axis) for m in mapped)
                high = max(getattr(m, axis) for m in mapped)
                self.assertLessEqual(getattr(result.min_corner, axis), low)
                self.assertGreaterEqual(getattr(result.max_corner, axis), high)
                self.assertGreaterEqual(getattr(result.min_corner, axis), low - 2 * math.ulp(low) - 1e-300)
                self.assertLessEqual(getattr(result.max_corner, axis), high + 2 * math.ulp(high) + 1e-300)

    def test_rounding_goes_outward(self) -> None:
        # 0.1 + 0.2 is not representable; the minimum is rounded down and the maximum up.
        t = Transform3D.from_translation(v(0.2, 0, 0))
        b = box((0.1, 0, 0), (0.1, 0, 0))
        result = b.transformed(t)
        exact = Fraction(0.1) + Fraction(0.2)
        self.assertLessEqual(Fraction(result.min_corner.x), exact)
        self.assertGreaterEqual(Fraction(result.max_corner.x), exact)
        self.assertLess(result.min_corner.x, result.max_corner.x)

    def test_transforming_and_inverting_never_loses_the_box(self) -> None:
        rng = random.Random(10)
        for _ in range(60):
            b = random_box(rng)
            t = random_transform(rng)
            round_trip = b.transformed(t).transformed(t.inverse())
            # The inverse matrix is rounded, so containment holds up to rounding.
            self.assertTrue(round_trip.union(b).size.is_close(round_trip.size, rel_tol=1e-9, abs_tol=1e-9))

    def test_composition_of_transforms_matches_sequential_transformation(self) -> None:
        # One composed transform is never larger than transforming twice (each step adds slack).
        rng = random.Random(11)
        for _ in range(60):
            b = random_box(rng)
            first, second = random_transform(rng), random_transform(rng)
            once = b.transformed(second @ first)
            twice = b.transformed(first).transformed(second)
            self.assertLessEqual(once.volume, twice.volume * (1 + 1e-9) + 1e-9)

    def test_overflow_is_an_error(self) -> None:
        with self.assertRaises(OverflowError):
            box((0, 0, 0), (1e300, 1, 1)).transformed(Transform3D.from_scale(1e300, 1, 1))

    def test_the_argument_must_be_a_transform(self) -> None:
        with self.assertRaises(TypeError):
            box((0, 0, 0), (1, 1, 1)).transformed(((1, 0, 0, 0),))  # type: ignore[arg-type]

    def test_all_eight_corners_matter(self) -> None:
        # A shear-like matrix where the extremes come from different corners.
        t = Transform3D(matrix=((1, 1, 1, 0), (0, 1, -1, 0), (0, 0, 1, 0), (0, 0, 0, 1)))  # type: ignore[arg-type]
        b = box((0, 0, 0), (1, 1, 1))
        result = b.transformed(t)
        images = [t.transform_point(c) for c in b.corners()]
        self.assertEqual(result.min_corner, v(*(min(getattr(i, a) for i in images) for a in "xyz")))
        self.assertEqual(result.max_corner, v(*(max(getattr(i, a) for i in images) for a in "xyz")))
        for i, j in itertools.combinations(range(8), 2):
            self.assertNotEqual(b.corners()[i], b.corners()[j])


if __name__ == "__main__":
    unittest.main()
