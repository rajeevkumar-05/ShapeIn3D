"""Tests for Vector3D: validation, arithmetic, and the mathematical identities it must satisfy."""

import json
import math
import random
import unittest

from pydantic import ValidationError

from shapein3d.contracts import Vector3D


def v(x: float, y: float, z: float) -> Vector3D:
    return Vector3D(x=x, y=y, z=z)


def random_vectors(count: int, seed: int, scale: float = 100.0) -> list[Vector3D]:
    rng = random.Random(seed)
    return [v(*(rng.uniform(-scale, scale) for _ in range(3))) for _ in range(count)]


class ValidationTests(unittest.TestCase):
    def test_accepts_floats_and_ints_and_stores_floats(self) -> None:
        vector = v(1, 2.5, -3)
        self.assertEqual(vector.to_tuple(), (1.0, 2.5, -3.0))
        self.assertTrue(all(type(c) is float for c in vector.to_tuple()))

    def test_rejects_non_finite_values(self) -> None:
        for bad in (math.nan, math.inf, -math.inf):
            for axis in "xyz":
                with self.subTest(bad=bad, axis=axis):
                    with self.assertRaises(ValidationError):
                        Vector3D(**{"x": 0.0, "y": 0.0, "z": 0.0, axis: bad})

    def test_rejects_wrong_types(self) -> None:
        for bad in (True, False, "1.0", "1", None, b"1", [1.0], (1.0,), {"v": 1}, 1 + 2j, object()):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    Vector3D(x=bad, y=0.0, z=0.0)

    def test_rejects_integers_too_large_for_a_float(self) -> None:
        with self.assertRaises(ValidationError):
            Vector3D(x=10**400, y=0, z=0)

    def test_rejects_missing_and_unknown_fields(self) -> None:
        with self.assertRaises(ValidationError):
            Vector3D(x=1.0, y=2.0)  # type: ignore[call-arg]
        with self.assertRaises(ValidationError):
            Vector3D(x=1.0, y=2.0, z=3.0, w=1.0)  # type: ignore[call-arg]

    def test_is_frozen_and_hashable(self) -> None:
        vector = v(1, 2, 3)
        with self.assertRaises(ValidationError):
            vector.x = 5.0  # type: ignore[misc]
        self.assertEqual(hash(vector), hash(v(1, 2, 3)))
        self.assertEqual({vector, v(1, 2, 3)}, {vector})

    def test_negative_zero_is_stored_as_positive_zero(self) -> None:
        vector = v(-0.0, 0.0, -0.0)
        for component in vector.to_tuple():
            self.assertEqual(math.copysign(1.0, component), 1.0)
        self.assertEqual(vector.model_dump_json(), '{"x":0.0,"y":0.0,"z":0.0}')
        self.assertEqual((-Vector3D.zero()).model_dump_json(), '{"x":0.0,"y":0.0,"z":0.0}')

    def test_extreme_finite_values_are_accepted(self) -> None:
        largest = 1.7976931348623157e308
        self.assertEqual(v(largest, -largest, 5e-324).to_tuple(), (largest, -largest, 5e-324))

    def test_strict_json_rejects_string_numbers(self) -> None:
        with self.assertRaises(ValidationError):
            Vector3D.model_validate_json('{"x": "1.0", "y": 0, "z": 0}')
        with self.assertRaises(ValidationError):
            Vector3D.model_validate_json('{"x": NaN, "y": 0, "z": 0}')
        with self.assertRaises(ValidationError):
            Vector3D.model_validate_json('{"x": true, "y": 0, "z": 0}')


class FactoryTests(unittest.TestCase):
    def test_zero_and_unit_vectors(self) -> None:
        self.assertEqual(Vector3D.zero().to_tuple(), (0.0, 0.0, 0.0))
        self.assertEqual(Vector3D.unit_x().to_tuple(), (1.0, 0.0, 0.0))
        self.assertEqual(Vector3D.unit_y().to_tuple(), (0.0, 1.0, 0.0))
        self.assertEqual(Vector3D.unit_z().to_tuple(), (0.0, 0.0, 1.0))


class SerializationTests(unittest.TestCase):
    def test_json_is_deterministic_and_round_trips(self) -> None:
        vector = v(1.5, -2.25, 1e-7)
        text = vector.model_dump_json()
        self.assertEqual(text, '{"x":1.5,"y":-2.25,"z":1e-7}')
        self.assertEqual(Vector3D.model_validate_json(text), vector)
        self.assertEqual(text, vector.model_dump_json())
        self.assertEqual(json.loads(text), {"x": 1.5, "y": -2.25, "z": 1e-07})

    def test_round_trip_is_exact_for_random_vectors(self) -> None:
        for vector in random_vectors(200, seed=1, scale=1e6):
            self.assertEqual(Vector3D.model_validate_json(vector.model_dump_json()), vector)
            self.assertEqual(Vector3D.model_validate(vector.model_dump()), vector)

    def test_field_order_is_x_y_z(self) -> None:
        self.assertEqual(list(Vector3D.model_fields), ["x", "y", "z"])


class ArithmeticTests(unittest.TestCase):
    def test_addition_and_subtraction(self) -> None:
        self.assertEqual(v(1, 2, 3) + v(10, 20, 30), v(11, 22, 33))
        self.assertEqual(v(10, 20, 30) - v(1, 2, 3), v(9, 18, 27))
        self.assertEqual(-v(1, -2, 3), v(-1, 2, -3))

    def test_addition_properties(self) -> None:
        vectors = random_vectors(40, seed=2)
        zero = Vector3D.zero()
        for a, b in zip(vectors, reversed(vectors), strict=True):
            self.assertEqual(a + b, b + a)
            self.assertEqual(a + zero, a)
            self.assertEqual(a - a, zero)
            self.assertEqual(a + (-b), a - b)

    def test_scalar_multiplication_and_division(self) -> None:
        self.assertEqual(v(1, -2, 3) * 2, v(2, -4, 6))
        self.assertEqual(2 * v(1, -2, 3), v(2, -4, 6))
        self.assertEqual(0.5 * v(1, -2, 3), v(0.5, -1, 1.5))
        self.assertEqual(v(2, -4, 6) / 2, v(1, -2, 3))
        self.assertEqual(v(1, 2, 3) * 0, Vector3D.zero())

    def test_scalar_properties(self) -> None:
        for a in random_vectors(30, seed=3):
            self.assertEqual(a * 1, a)
            self.assertEqual(a * -1, -a)
            self.assertTrue((a * 4 / 4).is_close(a, rel_tol=1e-14))

    def test_division_by_zero_is_refused(self) -> None:
        for zero in (0, 0.0, -0.0):
            with self.subTest(zero=zero):
                with self.assertRaises(ZeroDivisionError):
                    v(1, 2, 3) / zero

    def test_scalar_operands_must_be_real_finite_numbers(self) -> None:
        a = v(1, 2, 3)
        for bad in (True, False, "2", None, [2], 1j, a):
            with self.subTest(bad=bad):
                with self.assertRaises(TypeError):
                    a * bad  # type: ignore[operator]
                with self.assertRaises(TypeError):
                    bad * a  # type: ignore[operator]
                with self.assertRaises(TypeError):
                    a / bad  # type: ignore[operator]
        for bad in (math.nan, math.inf, -math.inf):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    a * bad
                with self.assertRaises(ValueError):
                    a / bad

    def test_vector_operands_must_be_vectors(self) -> None:
        a = v(1, 2, 3)
        for bad in ((1, 2, 3), [1, 2, 3], 5, None):
            with self.subTest(bad=bad):
                with self.assertRaises(TypeError):
                    a + bad  # type: ignore[operator]
                with self.assertRaises(TypeError):
                    a - bad  # type: ignore[operator]
                with self.assertRaises(TypeError):
                    a.dot(bad)  # type: ignore[arg-type]
                with self.assertRaises(TypeError):
                    a.cross(bad)  # type: ignore[arg-type]
                with self.assertRaises(TypeError):
                    a.distance_to(bad)  # type: ignore[arg-type]
                with self.assertRaises(TypeError):
                    a.is_close(bad)  # type: ignore[arg-type]

    def test_overflow_is_an_error_not_infinity(self) -> None:
        big = 1.7e308
        with self.assertRaises(OverflowError):
            v(big, 0, 0) + v(big, 0, 0)
        with self.assertRaises(OverflowError):
            v(big, 0, 0) * 2
        with self.assertRaises(OverflowError):
            v(big, 0, 0) / 0.5
        with self.assertRaises(OverflowError):
            v(-big, 0, 0) - v(big, 0, 0)
        with self.assertRaises(OverflowError):
            v(big, big, 0).dot(v(big, big, 0))
        with self.assertRaises(OverflowError):
            v(big, 0, 0).cross(v(0, big, 0))

    def test_huge_python_integer_scalar_is_an_error(self) -> None:
        with self.assertRaises(OverflowError):
            v(1, 1, 1) * 10**400


class DotProductTests(unittest.TestCase):
    def test_known_values(self) -> None:
        self.assertEqual(v(1, 2, 3).dot(v(4, -5, 6)), 12.0)
        self.assertEqual(Vector3D.unit_x().dot(Vector3D.unit_y()), 0.0)
        self.assertEqual(v(1, 2, 3).dot(v(1, 2, 3)), 14.0)

    def test_properties(self) -> None:
        vectors = random_vectors(40, seed=4)
        for a, b in zip(vectors, reversed(vectors), strict=True):
            self.assertEqual(a.dot(b), b.dot(a))
            self.assertAlmostEqual(a.dot(b * 3), 3 * a.dot(b), delta=1e-9 * (1 + abs(a.dot(b))))
            self.assertAlmostEqual(a.dot(a), a.length() ** 2, delta=1e-9 * a.dot(a))


class CrossProductTests(unittest.TestCase):
    def test_basis_follows_the_right_hand_rule(self) -> None:
        x, y, z = Vector3D.unit_x(), Vector3D.unit_y(), Vector3D.unit_z()
        self.assertEqual(x.cross(y), z)
        self.assertEqual(y.cross(z), x)
        self.assertEqual(z.cross(x), y)
        self.assertEqual(y.cross(x), -z)

    def test_known_value(self) -> None:
        self.assertEqual(v(1, 2, 3).cross(v(4, 5, 6)), v(-3, 6, -3))

    def test_result_is_perpendicular_to_both_operands(self) -> None:
        vectors = random_vectors(60, seed=5)
        for a, b in zip(vectors, reversed(vectors), strict=True):
            c = a.cross(b)
            bound = 1e-12 * a.length() * b.length() * (1 + c.length())
            self.assertAlmostEqual(c.dot(a), 0.0, delta=bound)
            self.assertAlmostEqual(c.dot(b), 0.0, delta=bound)

    def test_anticommutative_and_distributive(self) -> None:
        vectors = random_vectors(30, seed=6)
        for a, b, c in zip(vectors, vectors[1:], vectors[2:], strict=False):
            self.assertEqual(a.cross(b), -b.cross(a))
            left = a.cross(b + c)
            right = a.cross(b) + a.cross(c)
            self.assertTrue(left.is_close(right, rel_tol=1e-9, abs_tol=1e-8))

    def test_magnitude_identity(self) -> None:
        vectors = random_vectors(40, seed=7)
        for a, b in zip(vectors, reversed(vectors), strict=True):
            lhs = a.cross(b).length() ** 2
            rhs = a.dot(a) * b.dot(b) - a.dot(b) ** 2
            self.assertAlmostEqual(lhs, rhs, delta=1e-8 * (1 + abs(rhs)))

    def test_parallel_and_zero_operands_give_zero(self) -> None:
        a = v(1, 2, 3)
        self.assertEqual(a.cross(a), Vector3D.zero())
        self.assertEqual(a.cross(a * 5), Vector3D.zero())
        self.assertEqual(a.cross(-a), Vector3D.zero())
        self.assertEqual(a.cross(Vector3D.zero()), Vector3D.zero())

    def test_triple_product_gives_signed_volume(self) -> None:
        x, y, z = Vector3D.unit_x(), Vector3D.unit_y(), Vector3D.unit_z()
        self.assertEqual(x.cross(y).dot(z), 1.0)
        self.assertEqual(y.cross(x).dot(z), -1.0)


class LengthTests(unittest.TestCase):
    def test_known_values(self) -> None:
        self.assertEqual(v(3, 4, 12).length(), 13.0)
        self.assertEqual(Vector3D.zero().length(), 0.0)
        self.assertEqual(v(-3, 0, 4).length(), 5.0)
        self.assertAlmostEqual(v(1, 1, 1).length(), math.sqrt(3), places=15)

    def test_scaling_property(self) -> None:
        for a in random_vectors(30, seed=8):
            for factor in (-3.0, 0.25, 7.0):
                self.assertAlmostEqual(
                    (a * factor).length(), abs(factor) * a.length(), delta=1e-12 * (1 + a.length())
                )

    def test_large_components_do_not_overflow_in_the_square(self) -> None:
        self.assertEqual(v(1e200, 0, 0).length(), 1e200)

    def test_length_too_large_for_a_float_is_an_error(self) -> None:
        big = 1.7976931348623157e308
        with self.assertRaises(OverflowError):
            v(big, big, big).length()


class NormalizationTests(unittest.TestCase):
    def test_known_values(self) -> None:
        self.assertEqual(v(0, 0, 5).normalized(), Vector3D.unit_z())
        self.assertEqual(v(-2, 0, 0).normalized(), -Vector3D.unit_x())
        self.assertTrue(v(1, 1, 0).normalized().is_close(v(math.sqrt(0.5), math.sqrt(0.5), 0), rel_tol=1e-15))

    def test_result_is_a_unit_vector_in_the_same_direction(self) -> None:
        for a in random_vectors(60, seed=9):
            unit = a.normalized()
            self.assertAlmostEqual(unit.length(), 1.0, delta=4e-16)
            self.assertGreater(unit.dot(a), 0.0)
            self.assertTrue(unit.cross(a).length() <= 1e-12 * a.length())
            self.assertTrue((unit * a.length()).is_close(a, rel_tol=1e-12, abs_tol=1e-12))

    def test_zero_vector_is_rejected_explicitly(self) -> None:
        with self.assertRaisesRegex(ValueError, "zero vector"):
            Vector3D.zero().normalized()

    def test_tiny_nonzero_vectors_normalize_without_a_tolerance(self) -> None:
        for tiny in (5e-324, 1e-310, 1e-200):
            with self.subTest(tiny=tiny):
                unit = v(tiny, 0, 0).normalized()
                self.assertEqual(unit, Vector3D.unit_x())
        unit = v(1e-300, 1e-300, 1e-300).normalized()
        self.assertAlmostEqual(unit.length(), 1.0, delta=4e-16)

    def test_huge_vectors_normalize_without_overflow(self) -> None:
        big = 1.7976931348623157e308
        unit = v(big, big, big).normalized()
        self.assertAlmostEqual(unit.x, 1 / math.sqrt(3), places=15)
        self.assertAlmostEqual(unit.length(), 1.0, delta=4e-16)

    def test_normalizing_twice_changes_nothing_materially(self) -> None:
        for a in random_vectors(30, seed=10):
            once = a.normalized()
            self.assertTrue(once.normalized().is_close(once, rel_tol=1e-14))


class DistanceTests(unittest.TestCase):
    def test_known_values(self) -> None:
        self.assertEqual(v(1, 2, 3).distance_to(v(4, 6, 3)), 5.0)
        self.assertEqual(v(1, 2, 3).distance_to(v(1, 2, 3)), 0.0)

    def test_metric_properties(self) -> None:
        vectors = random_vectors(30, seed=11)
        for a, b, c in zip(vectors, vectors[1:], vectors[2:], strict=False):
            self.assertEqual(a.distance_to(b), b.distance_to(a))
            self.assertGreaterEqual(a.distance_to(b), 0.0)
            self.assertLessEqual(a.distance_to(c), a.distance_to(b) + b.distance_to(c) + 1e-9)

    def test_distance_equals_length_of_the_difference(self) -> None:
        for a, b in zip(random_vectors(20, seed=12), random_vectors(20, seed=13), strict=True):
            self.assertEqual(a.distance_to(b), (a - b).length())


class IsCloseTests(unittest.TestCase):
    def test_relative_and_absolute_tolerance(self) -> None:
        self.assertTrue(v(1, 1, 1).is_close(v(1 + 1e-12, 1, 1)))
        self.assertFalse(v(1, 1, 1).is_close(v(1 + 1e-6, 1, 1)))
        self.assertFalse(v(0, 0, 0).is_close(v(1e-12, 0, 0)))
        self.assertTrue(v(0, 0, 0).is_close(v(1e-12, 0, 0), abs_tol=1e-9))
        self.assertTrue(v(1, 2, 3).is_close(v(1, 2, 3), rel_tol=0.0))

    def test_negative_tolerances_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            v(1, 1, 1).is_close(v(1, 1, 1), rel_tol=-1.0)
        with self.assertRaises(ValueError):
            v(1, 1, 1).is_close(v(1, 1, 1), abs_tol=-1.0)


class UnvalidatedInstanceTests(unittest.TestCase):
    """model_construct skips validation; operations must still never return non-finite values."""

    def test_non_finite_components_never_spread(self) -> None:
        broken = Vector3D.model_construct(x=math.nan, y=0.0, z=0.0)
        for operation in (
            lambda: broken + Vector3D.zero(),
            lambda: broken * 2,
            lambda: broken.length(),
            lambda: broken.dot(Vector3D.unit_x()),
            lambda: broken.cross(Vector3D.unit_x()),
        ):
            with self.assertRaises(OverflowError):
                operation()

    def test_revalidation_catches_a_broken_vector(self) -> None:
        broken = Vector3D.model_construct(x=math.inf, y=0.0, z=0.0)
        with self.assertRaises(ValidationError):
            Vector3D.model_validate(broken)


if __name__ == "__main__":
    unittest.main()
