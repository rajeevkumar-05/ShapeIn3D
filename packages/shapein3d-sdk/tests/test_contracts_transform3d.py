"""Tests for Transform3D: the matrix convention, composition order, inversion and validation."""

import json
import math
import random
import unittest
from fractions import Fraction

from pydantic import ValidationError

from shapein3d.contracts import Transform3D, Vector3D

X, Y, Z = Vector3D.unit_x(), Vector3D.unit_y(), Vector3D.unit_z()
IDENTITY = Transform3D.identity()
HALF_TURN = math.pi


def v(x: float, y: float, z: float) -> Vector3D:
    return Vector3D(x=x, y=y, z=z)


def translation(x: float, y: float, z: float) -> Transform3D:
    return Transform3D.from_translation(v(x, y, z))


def rotation(axis: Vector3D, angle: float) -> Transform3D:
    return Transform3D.from_axis_angle(axis, angle)


def matrix_of(rows: list[list[float]]) -> Transform3D:
    return Transform3D(matrix=tuple(tuple(r) for r in rows))  # type: ignore[arg-type]


def random_vector(rng: random.Random, scale: float = 50.0) -> Vector3D:
    return v(*(rng.uniform(-scale, scale) for _ in range(3)))


def random_transform(rng: random.Random, *, allow_mirror: bool = True) -> Transform3D:
    axis = random_vector(rng)
    while axis.length() < 1e-3:
        axis = random_vector(rng)
    scales = [rng.choice([-1, 1] if allow_mirror else [1]) * rng.uniform(0.2, 5.0) for _ in range(3)]
    return (
        translation(*(rng.uniform(-100, 100) for _ in range(3)))
        @ rotation(axis, rng.uniform(-7.0, 7.0))
        @ Transform3D.from_scale(*scales)
    )


def determinant(t: Transform3D) -> float:
    (a, b, c, _), (d, e, f, _), (g, h, i, _), _ = t.matrix
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


def close(a: Vector3D, b: Vector3D, tol: float = 1e-9) -> bool:
    return a.is_close(b, rel_tol=tol, abs_tol=tol)


class ConventionTests(unittest.TestCase):
    """The documented convention, checked against concrete matrices."""

    def test_translation_is_in_the_last_column(self) -> None:
        t = translation(1, 2, 3)
        self.assertEqual(t.matrix, ((1, 0, 0, 1), (0, 1, 0, 2), (0, 0, 1, 3), (0, 0, 0, 1)))
        self.assertEqual(t.translation, v(1, 2, 3))

    def test_columns_are_the_images_of_the_basis_vectors(self) -> None:
        # m @ (x, y, z, 0) for a basis vector reads one column of the matrix.
        t = matrix_of([[1, 2, 3, 10], [4, 5, 6, 20], [7, 8, 9.5, 30], [0, 0, 0, 1]])
        self.assertEqual(t.transform_direction(X), v(1, 4, 7))
        self.assertEqual(t.transform_direction(Y), v(2, 5, 8))
        self.assertEqual(t.transform_direction(Z), v(3, 6, 9.5))
        self.assertEqual(t.transform_point(Vector3D.zero()), v(10, 20, 30))

    def test_points_are_column_vectors_acted_on_from_the_left(self) -> None:
        t = matrix_of([[1, 2, 3, 10], [4, 5, 6, 20], [7, 8, 9.5, 30], [0, 0, 0, 1]])
        p = v(1, 1, 1)
        self.assertEqual(t.transform_point(p), v(1 + 2 + 3 + 10, 4 + 5 + 6 + 20, 7 + 8 + 9.5 + 30))

    def test_the_last_row_must_be_exactly_0_0_0_1(self) -> None:
        for last in ([0, 0, 0, 2], [0, 0, 1e-300, 1], [1, 0, 0, 1], [0, 0, 0, 0], [0, 0, 0, -1]):
            with self.subTest(last=last):
                with self.assertRaisesRegex(ValidationError, "last row"):
                    matrix_of([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], last])

    def test_the_frame_is_right_handed_with_z_up(self) -> None:
        self.assertEqual(X.cross(Y), Z)
        t = rotation(Z, math.pi / 2)
        self.assertTrue(close(t.transform_direction(X), Y, 1e-15))
        self.assertAlmostEqual(determinant(t), 1.0, delta=1e-15)


class IdentityTests(unittest.TestCase):
    def test_identity_matrix(self) -> None:
        self.assertEqual(IDENTITY.matrix, ((1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1)))

    def test_identity_leaves_points_and_directions_unchanged(self) -> None:
        rng = random.Random(1)
        for _ in range(40):
            p = random_vector(rng)
            self.assertEqual(IDENTITY.transform_point(p), p)
            self.assertEqual(IDENTITY.transform_direction(p), p)

    def test_identity_is_neutral_for_composition_exactly(self) -> None:
        rng = random.Random(2)
        for _ in range(20):
            t = random_transform(rng)
            self.assertEqual(IDENTITY @ t, t)
            self.assertEqual(t @ IDENTITY, t)

    def test_identity_is_its_own_inverse(self) -> None:
        self.assertEqual(IDENTITY.inverse(), IDENTITY)


class TranslationTests(unittest.TestCase):
    def test_points_move_and_directions_do_not(self) -> None:
        t = translation(10, -20, 30)
        self.assertEqual(t.transform_point(v(1, 2, 3)), v(11, -18, 33))
        self.assertEqual(t.transform_direction(v(1, 2, 3)), v(1, 2, 3))

    def test_translations_add(self) -> None:
        self.assertEqual(translation(1, 2, 3) @ translation(10, 20, 30), translation(11, 22, 33))

    def test_inverse_negates(self) -> None:
        self.assertEqual(translation(1, -2, 3).inverse(), translation(-1, 2, -3))

    def test_requires_a_vector(self) -> None:
        with self.assertRaises(TypeError):
            Transform3D.from_translation((1, 2, 3))  # type: ignore[arg-type]


class ScaleTests(unittest.TestCase):
    def test_scales_points_and_directions(self) -> None:
        t = Transform3D.from_scale(2, 3, 4)
        self.assertEqual(t.transform_point(v(1, 1, 1)), v(2, 3, 4))
        self.assertEqual(t.transform_direction(v(1, -1, 2)), v(2, -3, 8))

    def test_scale_is_explicit_per_axis(self) -> None:
        self.assertEqual(Transform3D.from_scale(2, 2, 2), Transform3D.from_scale(2.0, 2.0, 2.0))
        self.assertEqual(Transform3D.from_scale(2, 3, 4).matrix[1][1], 3.0)

    def test_inverse_scale(self) -> None:
        self.assertEqual(Transform3D.from_scale(2, 4, 8).inverse(), Transform3D.from_scale(0.5, 0.25, 0.125))

    def test_negative_scale_mirrors_and_flips_handedness(self) -> None:
        mirror = Transform3D.from_scale(-1, 1, 1)
        self.assertEqual(mirror.transform_point(v(1, 2, 3)), v(-1, 2, 3))
        a, b = v(1, 0, 0), v(0, 1, 0)
        self.assertEqual(mirror.transform_direction(a.cross(b)), v(0, 0, 1))
        self.assertEqual(mirror.transform_direction(a).cross(mirror.transform_direction(b)), v(0, 0, -1))
        self.assertLess(determinant(mirror), 0)

    def test_zero_or_invalid_scale_is_rejected(self) -> None:
        for args in ((0, 1, 1), (1, 0, 1), (1, 1, 0), (0, 0, 0), (-0.0, 1, 1)):
            with self.subTest(args=args):
                with self.assertRaises(ValidationError):
                    Transform3D.from_scale(*args)
        for bad in (True, "2", None, math.nan, math.inf):
            with self.subTest(bad=bad):
                with self.assertRaises((TypeError, ValueError)):
                    Transform3D.from_scale(bad, 1, 1)  # type: ignore[arg-type]


class RotationTests(unittest.TestCase):
    def test_quarter_turns_follow_the_right_hand_rule(self) -> None:
        q = math.pi / 2
        cases = [
            (Z, X, Y), (Z, Y, -X),
            (X, Y, Z), (X, Z, -Y),
            (Y, Z, X), (Y, X, -Z),
        ]
        for axis, vector, expected in cases:
            with self.subTest(axis=axis, vector=vector):
                self.assertTrue(close(rotation(axis, q).transform_direction(vector), expected, 1e-15))

    def test_half_turn_and_full_turn(self) -> None:
        self.assertTrue(close(rotation(Z, math.pi).transform_direction(X), -X, 1e-15))
        self.assertTrue(rotation(Y, 2 * math.pi).is_close(IDENTITY, abs_tol=1e-15))
        self.assertEqual(rotation(X, 0.0), IDENTITY)

    def test_known_matrix_for_a_rotation_about_z(self) -> None:
        angle = 0.3
        c, s = math.cos(angle), math.sin(angle)
        expected = matrix_of([[c, -s, 0, 0], [s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])
        self.assertTrue(rotation(Z, angle).is_close(expected, abs_tol=1e-15))

    def test_known_matrices_for_rotations_about_x_and_y(self) -> None:
        angle = -0.7
        c, s = math.cos(angle), math.sin(angle)
        about_x = matrix_of([[1, 0, 0, 0], [0, c, -s, 0], [0, s, c, 0], [0, 0, 0, 1]])
        about_y = matrix_of([[c, 0, s, 0], [0, 1, 0, 0], [-s, 0, c, 0], [0, 0, 0, 1]])
        self.assertTrue(rotation(X, angle).is_close(about_x, abs_tol=1e-15))
        self.assertTrue(rotation(Y, angle).is_close(about_y, abs_tol=1e-15))

    def test_the_axis_does_not_need_to_be_a_unit_vector(self) -> None:
        for angle in (0.1, 1.0, -2.5):
            self.assertTrue(rotation(v(0, 0, 7), angle).is_close(rotation(Z, angle), abs_tol=1e-15))
            self.assertTrue(
                rotation(v(3, -4, 12), angle).is_close(rotation(v(3, -4, 12).normalized(), angle), abs_tol=1e-15)
            )

    def test_opposite_axis_or_angle_gives_the_inverse_rotation(self) -> None:
        axis = v(1, 2, 3)
        for angle in (0.4, 2.0, -1.1):
            self.assertTrue(rotation(axis, -angle).is_close(rotation(axis, angle).inverse(), abs_tol=1e-15))
            self.assertTrue(rotation(-axis, angle).is_close(rotation(axis, -angle), abs_tol=1e-15))

    def test_rotations_are_orthonormal_with_determinant_one(self) -> None:
        rng = random.Random(3)
        for _ in range(100):
            axis = random_vector(rng)
            if axis.length() < 1e-3:
                continue
            t = rotation(axis, rng.uniform(-10, 10))
            columns = [t.transform_direction(b) for b in (X, Y, Z)]
            for i, a in enumerate(columns):
                self.assertAlmostEqual(a.length(), 1.0, delta=1e-14)
                for b in columns[i + 1:]:
                    self.assertAlmostEqual(a.dot(b), 0.0, delta=1e-14)
            self.assertAlmostEqual(determinant(t), 1.0, delta=1e-14)
            self.assertEqual(t.translation, Vector3D.zero())

    def test_rotation_preserves_lengths_angles_and_the_axis(self) -> None:
        rng = random.Random(4)
        for _ in range(60):
            axis = random_vector(rng)
            if axis.length() < 1e-3:
                continue
            t = rotation(axis, rng.uniform(-10, 10))
            a, b = random_vector(rng), random_vector(rng)
            ra, rb = t.transform_direction(a), t.transform_direction(b)
            self.assertAlmostEqual(ra.length(), a.length(), delta=1e-12 * (1 + a.length()))
            self.assertAlmostEqual(ra.dot(rb), a.dot(b), delta=1e-10 * (1 + abs(a.dot(b))))
            self.assertTrue(close(t.transform_direction(axis), axis, 1e-12))

    def test_rotation_commutes_with_the_cross_product(self) -> None:
        rng = random.Random(5)
        for _ in range(40):
            t = rotation(random_vector(rng) + v(0, 0, 1), rng.uniform(-6, 6))
            a, b = random_vector(rng), random_vector(rng)
            lhs = t.transform_direction(a.cross(b))
            rhs = t.transform_direction(a).cross(t.transform_direction(b))
            self.assertTrue(lhs.is_close(rhs, rel_tol=1e-9, abs_tol=1e-8))

    def test_small_angles_are_accurate(self) -> None:
        angle = 1e-9
        t = rotation(Z, angle)
        self.assertAlmostEqual(t.matrix[1][0], angle, delta=1e-24)
        self.assertEqual(t.matrix[0][0], 1.0)

    def test_the_angle_is_radians_not_degrees(self) -> None:
        # 90 as radians is about 14.3 turns, not a quarter turn.
        self.assertFalse(close(rotation(Z, 90.0).transform_direction(X), Y, 1e-3))
        self.assertTrue(close(rotation(Z, math.radians(90.0)).transform_direction(X), Y, 1e-15))

    def test_invalid_axis_or_angle_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "zero vector"):
            rotation(Vector3D.zero(), 1.0)
        for bad in (math.nan, math.inf, -math.inf):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    rotation(Z, bad)
        for bad in (True, "1.0", None, [1.0]):
            with self.subTest(bad=bad):
                with self.assertRaises(TypeError):
                    rotation(Z, bad)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            rotation((0, 0, 1), 1.0)  # type: ignore[arg-type]


class CompositionTests(unittest.TestCase):
    def test_a_matmul_b_applies_b_first(self) -> None:
        move = translation(1, 0, 0)
        turn = rotation(Z, math.pi / 2)
        p = X
        # turn first, then move: (1,0,0) -> (0,1,0) -> (1,1,0)
        self.assertTrue(close((move @ turn).transform_point(p), v(1, 1, 0), 1e-15))
        # move first, then turn: (1,0,0) -> (2,0,0) -> (0,2,0)
        self.assertTrue(close((turn @ move).transform_point(p), v(0, 2, 0), 1e-15))

    def test_then_reads_in_the_order_of_application(self) -> None:
        move = translation(1, 0, 0)
        turn = rotation(Z, math.pi / 2)
        self.assertEqual(turn.then(move), move @ turn)
        self.assertEqual(move.then(turn), turn @ move)
        self.assertTrue(close(turn.then(move).transform_point(X), v(1, 1, 0), 1e-15))

    def test_composition_is_not_commutative(self) -> None:
        move = translation(1, 0, 0)
        turn = rotation(Z, math.pi / 2)
        self.assertFalse((move @ turn).is_close(turn @ move, abs_tol=1e-3))

    def test_scale_rotate_translate_order(self) -> None:
        trs = translation(5, 0, 0) @ rotation(Z, math.pi / 2) @ Transform3D.from_scale(2, 1, 1)
        # scale (1,0,0) -> (2,0,0); rotate -> (0,2,0); translate -> (5,2,0)
        self.assertTrue(close(trs.transform_point(X), v(5, 2, 0), 1e-15))
        same = Transform3D.from_scale(2, 1, 1).then(rotation(Z, math.pi / 2)).then(translation(5, 0, 0))
        self.assertTrue(trs.is_close(same, abs_tol=1e-15))
        # the translation column of a TRS matrix is the translation itself
        self.assertEqual(trs.translation, v(5, 0, 0))

    def test_the_composition_equals_applying_each_transform_in_turn(self) -> None:
        rng = random.Random(6)
        for _ in range(60):
            a, b = random_transform(rng), random_transform(rng)
            p = random_vector(rng)
            self.assertTrue(
                close((a @ b).transform_point(p), a.transform_point(b.transform_point(p)), 1e-9)
            )
            d = random_vector(rng)
            self.assertTrue(
                close((a @ b).transform_direction(d), a.transform_direction(b.transform_direction(d)), 1e-9)
            )

    def test_composition_is_associative(self) -> None:
        rng = random.Random(7)
        for _ in range(40):
            a, b, c = (random_transform(rng) for _ in range(3))
            self.assertTrue(((a @ b) @ c).is_close(a @ (b @ c), rel_tol=1e-12, abs_tol=1e-9))

    def test_integer_matrices_compose_exactly(self) -> None:
        a = matrix_of([[1, 2, 0, 3], [0, 1, 4, 5], [2, 0, 1, 6], [0, 0, 0, 1]])
        b = matrix_of([[0, 1, 1, 7], [1, 0, 2, 8], [1, 1, 0, 9], [0, 0, 0, 1]])
        expected = matrix_of([[2, 1, 5, 26], [5, 4, 2, 49], [1, 3, 2, 29], [0, 0, 0, 1]])
        self.assertEqual(a @ b, expected)

    def test_the_result_is_correctly_rounded(self) -> None:
        # 0.1 * 3 + 0.2 is not exact in floating point; the library rounds the exact value once.
        a = Transform3D.from_scale(3, 1, 1)
        b = translation(0.2, 0, 0) @ Transform3D.from_scale(0.1, 1, 1)
        exact = Fraction(3) * Fraction(0.2)
        self.assertEqual((a @ b).matrix[0][3], float(exact))

    def test_result_is_always_affine_with_an_exact_last_row(self) -> None:
        rng = random.Random(8)
        for _ in range(30):
            t = random_transform(rng) @ random_transform(rng)
            self.assertEqual(t.matrix[3], (0.0, 0.0, 0.0, 1.0))

    def test_operands_must_be_transforms(self) -> None:
        with self.assertRaises(TypeError):
            IDENTITY @ ((1, 0, 0, 0),)  # type: ignore[operator]
        with self.assertRaises(TypeError):
            IDENTITY.then(5)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            IDENTITY.is_close(5)  # type: ignore[arg-type]

    def test_overflow_in_composition_is_an_error(self) -> None:
        big = Transform3D.from_scale(1e200, 1.0, 1.0)
        with self.assertRaises(OverflowError):
            big @ big @ big @ big  # type: ignore[operator]


class ApplicationTests(unittest.TestCase):
    def test_point_application_matches_independent_float_arithmetic(self) -> None:
        rng = random.Random(9)
        for _ in range(60):
            t = random_transform(rng)
            p = random_vector(rng)
            m = t.matrix
            expected = v(
                *(m[r][0] * p.x + m[r][1] * p.y + m[r][2] * p.z + m[r][3] for r in range(3))
            )
            self.assertTrue(close(t.transform_point(p), expected, 1e-12))

    def test_direction_ignores_translation_for_any_transform(self) -> None:
        rng = random.Random(10)
        for _ in range(40):
            t = random_transform(rng)
            d = random_vector(rng)
            zero_translation = Transform3D(
                matrix=tuple((*row[:3], 0.0) for row in t.matrix[:3]) + ((0.0, 0.0, 0.0, 1.0),)  # type: ignore[arg-type]
            )
            self.assertEqual(t.transform_direction(d), zero_translation.transform_point(d))

    def test_a_point_difference_is_a_direction(self) -> None:
        rng = random.Random(11)
        for _ in range(40):
            t = random_transform(rng)
            p, q = random_vector(rng), random_vector(rng)
            lhs = t.transform_point(p) - t.transform_point(q)
            rhs = t.transform_direction(p - q)
            self.assertTrue(lhs.is_close(rhs, rel_tol=1e-9, abs_tol=1e-9))

    def test_operands_must_be_vectors(self) -> None:
        for method in (IDENTITY.transform_point, IDENTITY.transform_direction):
            with self.assertRaises(TypeError):
                method((1, 2, 3))  # type: ignore[arg-type]

    def test_overflow_is_an_error(self) -> None:
        with self.assertRaises(OverflowError):
            Transform3D.from_scale(1e300, 1, 1).transform_point(v(1e300, 0, 0))


class InverseTests(unittest.TestCase):
    def test_inverse_undoes_the_transform(self) -> None:
        rng = random.Random(12)
        for _ in range(100):
            t = random_transform(rng)
            inverse = t.inverse()
            p = random_vector(rng)
            self.assertTrue(close(inverse.transform_point(t.transform_point(p)), p, 1e-9))
            self.assertTrue(close(t.transform_point(inverse.transform_point(p)), p, 1e-9))
            d = random_vector(rng)
            self.assertTrue(close(inverse.transform_direction(t.transform_direction(d)), d, 1e-9))

    def test_products_with_the_inverse_are_the_identity(self) -> None:
        rng = random.Random(13)
        for _ in range(60):
            t = random_transform(rng)
            self.assertTrue((t @ t.inverse()).is_close(IDENTITY, abs_tol=1e-12))
            self.assertTrue((t.inverse() @ t).is_close(IDENTITY, abs_tol=1e-12))

    def test_the_inverse_of_the_inverse_is_the_original(self) -> None:
        rng = random.Random(14)
        for _ in range(40):
            t = random_transform(rng)
            self.assertTrue(t.inverse().inverse().is_close(t, rel_tol=1e-12, abs_tol=1e-12))

    def test_inverse_of_a_composition_reverses_the_order(self) -> None:
        rng = random.Random(15)
        for _ in range(40):
            a, b = random_transform(rng), random_transform(rng)
            self.assertTrue((a @ b).inverse().is_close(b.inverse() @ a.inverse(), rel_tol=1e-10, abs_tol=1e-10))

    def test_inverse_of_a_rotation_is_its_transpose(self) -> None:
        rng = random.Random(16)
        for _ in range(30):
            axis = random_vector(rng) + v(0, 0, 5)
            r = rotation(axis, rng.uniform(-4, 4))
            transposed = matrix_of(
                [[r.matrix[j][i] for j in range(3)] + [0.0] for i in range(3)] + [[0.0, 0.0, 0.0, 1.0]]
            )
            self.assertTrue(r.inverse().is_close(transposed, abs_tol=1e-14))

    def test_inverse_is_correctly_rounded_from_the_exact_value(self) -> None:
        t = Transform3D.from_scale(3, 1, 1)
        self.assertEqual(t.inverse().matrix[0][0], float(Fraction(1, 3)))

    def test_the_inverse_of_a_mirror_is_the_mirror(self) -> None:
        mirror = Transform3D.from_scale(-1, 1, 1)
        self.assertEqual(mirror.inverse(), mirror)

    def test_exactly_singular_matrices_are_rejected_at_construction(self) -> None:
        singular = [
            [[0, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],  # zero row
            [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 0], [0, 0, 0, 1]],  # zero row
            [[1, 0, 0, 0], [0, 0, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],  # zero column
            [[1, 2, 3, 0], [2, 4, 6, 0], [0, 0, 1, 0], [0, 0, 0, 1]],  # parallel rows
            [[1, 0, 1, 5], [0, 1, 1, 5], [1, 1, 2, 5], [0, 0, 0, 1]],  # third row is the sum of the others
            [[0.5, 0.25, 0, 0], [1.0, 0.5, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],  # exactly dependent rows
        ]
        for rows in singular:
            with self.subTest(rows=rows):
                with self.assertRaisesRegex(ValidationError, "invertible"):
                    matrix_of(rows)

    def test_singularity_check_is_exact_not_a_float_estimate(self) -> None:
        # The floats nearest 0.1 ... 0.9 are not an exact arithmetic progression, so this matrix is
        # exactly invertible even though its determinant is about 1e-17 against entries near 1.
        t = matrix_of([[0.1, 0.2, 0.3, 0], [0.4, 0.5, 0.6, 0], [0.7, 0.8, 0.9, 0], [0, 0, 0, 1]])
        rows = [[Fraction(x) for x in r[:3]] for r in t.matrix[:3]]
        (a, b, c), (d, e, f), (g, h, i) = rows
        exact_det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
        self.assertNotEqual(exact_det, 0)
        self.assertLess(abs(float(exact_det)), 1e-15)

    def test_scaling_a_singular_matrix_does_not_make_it_valid(self) -> None:
        for factor in (1e-150, 3.0, 1e150, -2.0):
            rows = [[1 * factor, 2 * factor, 3 * factor, 0], [2 * factor, 4 * factor, 6 * factor, 0], [0, 0, factor, 0], [0, 0, 0, 1]]
            with self.subTest(factor=factor):
                with self.assertRaisesRegex(ValidationError, "invertible"):
                    matrix_of(rows)

    def test_tiny_scales_are_invertible_because_no_tolerance_is_applied(self) -> None:
        t = Transform3D.from_scale(1e-100, 1e-100, 1e-100)
        self.assertEqual(t.inverse().matrix[0][0], 1e100)
        self.assertEqual(Transform3D.from_scale(1e-200, 1, 1).inverse().matrix[0][0], 1e200)

    def test_inverse_that_cannot_be_represented_is_an_error(self) -> None:
        with self.assertRaises(OverflowError):
            Transform3D.from_scale(5e-324, 1, 1).inverse()

    def test_inverse_rechecks_instances_built_without_validation(self) -> None:
        singular = Transform3D.model_construct(
            matrix=((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))
        )
        with self.assertRaisesRegex(ValueError, "singular"):
            singular.inverse()
        copied = translation(1, 2, 3).model_copy(
            update={"matrix": ((0.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))}
        )
        with self.assertRaisesRegex(ValueError, "singular"):
            copied.inverse()
        with self.assertRaises(ValidationError):
            Transform3D.model_validate(copied)  # revalidation catches it


class ValidationTests(unittest.TestCase):
    GOOD = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]

    def with_entry(self, row: int, col: int, value: object) -> list[list[object]]:
        rows: list[list[object]] = [list(r) for r in self.GOOD]
        rows[row][col] = value
        return rows

    def test_rejects_non_finite_entries(self) -> None:
        for bad in (math.nan, math.inf, -math.inf):
            for row, col in ((0, 0), (1, 2), (2, 3)):
                with self.subTest(bad=bad, row=row, col=col):
                    with self.assertRaises(ValidationError):
                        Transform3D(matrix=self.with_entry(row, col, bad))  # type: ignore[arg-type]

    def test_rejects_wrong_entry_types(self) -> None:
        for bad in (True, "1.0", None, [1.0], b"1"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    Transform3D(matrix=self.with_entry(0, 3, bad))  # type: ignore[arg-type]

    def test_rejects_wrong_shapes(self) -> None:
        shapes = {
            "3x4": self.GOOD[:3],
            "4x3": [r[:3] for r in self.GOOD],
            "5x5": [[*r, 0.0] for r in self.GOOD] + [[0.0] * 5],
            "empty": [],
            "flat": [x for r in self.GOOD for x in r],
        }
        for name, matrix in shapes.items():
            with self.subTest(shape=name):
                with self.assertRaises(ValidationError):
                    Transform3D(matrix=matrix)  # type: ignore[arg-type]

    def test_rejects_missing_unknown_and_extra_fields(self) -> None:
        with self.assertRaises(ValidationError):
            Transform3D()  # type: ignore[call-arg]
        with self.assertRaises(ValidationError):
            Transform3D(matrix=self.GOOD, scale=2.0)  # type: ignore[call-arg, arg-type]

    def test_accepts_integers_and_lists_and_stores_floats(self) -> None:
        t = Transform3D(matrix=[[1, 0, 0, 5], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])  # type: ignore[arg-type]
        self.assertTrue(all(type(x) is float for row in t.matrix for x in row))
        self.assertIsInstance(t.matrix, tuple)
        self.assertTrue(all(isinstance(row, tuple) for row in t.matrix))

    def test_negative_zero_is_stored_as_positive_zero(self) -> None:
        t = Transform3D(matrix=self.with_entry(0, 1, -0.0))  # type: ignore[arg-type]
        self.assertEqual(math.copysign(1.0, t.matrix[0][1]), 1.0)
        self.assertEqual(t, IDENTITY)
        self.assertEqual(t.model_dump_json(), IDENTITY.model_dump_json())

    def test_is_frozen_and_hashable(self) -> None:
        with self.assertRaises(ValidationError):
            IDENTITY.matrix = IDENTITY.matrix  # type: ignore[misc]
        self.assertEqual(hash(IDENTITY), hash(Transform3D.identity()))
        self.assertEqual(len({IDENTITY, Transform3D.identity(), translation(1, 0, 0)}), 2)

    def test_strict_json_rejects_strings_and_non_finite_numbers(self) -> None:
        good = json.dumps({"matrix": self.GOOD})
        self.assertEqual(Transform3D.model_validate_json(good), IDENTITY)
        for bad in ('"1.0"', "NaN", "Infinity", "true"):
            text = good.replace("1.0", bad, 1)
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    Transform3D.model_validate_json(text)


class SerializationTests(unittest.TestCase):
    def test_json_is_deterministic_and_row_major(self) -> None:
        t = matrix_of([[0, -1, 0, 10], [1, 0, 0, 20], [0, 0, 1, 30], [0, 0, 0, 1]])
        text = t.model_dump_json()
        self.assertEqual(text, '{"matrix":[[0.0,-1.0,0.0,10.0],[1.0,0.0,0.0,20.0],[0.0,0.0,1.0,30.0],[0.0,0.0,0.0,1.0]]}')
        self.assertEqual(text, t.model_dump_json())
        self.assertEqual(json.loads(text)["matrix"][0], [0.0, -1.0, 0.0, 10.0])

    def test_round_trip_is_exact(self) -> None:
        rng = random.Random(17)
        for _ in range(100):
            t = random_transform(rng)
            self.assertEqual(Transform3D.model_validate_json(t.model_dump_json()), t)
            self.assertEqual(Transform3D.model_validate(t.model_dump()), t)
            self.assertEqual(Transform3D.model_validate(t.model_dump(mode="json")), t)

    def test_json_schema_describes_a_4x4_matrix(self) -> None:
        schema = Transform3D.model_json_schema()
        self.assertFalse(schema["additionalProperties"])
        matrix = schema["properties"]["matrix"]
        self.assertEqual((matrix["minItems"], matrix["maxItems"]), (4, 4))
        self.assertTrue(matrix["description"])


class ToleranceTests(unittest.TestCase):
    def test_equality_is_exact_and_is_close_is_tolerant(self) -> None:
        a = rotation(Z, math.pi / 2)
        b = matrix_of([[0, -1, 0, 0], [1, 0, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])
        self.assertNotEqual(a, b)
        self.assertFalse(a.is_close(b))  # rel_tol alone cannot compare 6e-17 with 0
        self.assertTrue(a.is_close(b, abs_tol=1e-15))
        self.assertFalse(a.is_close(b, abs_tol=1e-17))

    def test_negative_tolerance_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            IDENTITY.is_close(IDENTITY, abs_tol=-1.0)


class UnvalidatedInstanceTests(unittest.TestCase):
    def test_non_finite_matrices_are_refused_by_every_operation(self) -> None:
        rows = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, math.nan], [0.0, 0.0, 0.0, 1.0]]
        broken = Transform3D.model_construct(matrix=tuple(tuple(r) for r in rows))
        for operation in (
            lambda: broken.transform_point(X),
            lambda: broken.transform_direction(X),
            lambda: broken.inverse(),
            lambda: broken @ IDENTITY,
            lambda: IDENTITY @ broken,
        ):
            with self.assertRaises(ValueError):
                operation()

    def test_a_non_affine_last_row_is_caught_on_revalidation(self) -> None:
        rows = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 1.0, 1.0))
        with self.assertRaises(ValidationError):
            Transform3D.model_validate(Transform3D.model_construct(matrix=rows))


if __name__ == "__main__":
    unittest.main()
