import math
import unittest
from fractions import Fraction

from shapein3d.contracts._exact import (
    determinant_3x3,
    homogeneous_w_sign,
    orientation,
    quadrilateral_turn_direction,
)

IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))

# Unit square, counterclockwise in a y-up frame.
SQUARE_CCW = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))


class OrientationTests(unittest.TestCase):
    def test_counterclockwise_clockwise_and_collinear(self) -> None:
        self.assertEqual(orientation((0, 0), (1, 0), (1, 1)), 1)
        self.assertEqual(orientation((0, 0), (1, 1), (1, 0)), -1)
        self.assertEqual(orientation((0, 0), (1, 1), (2, 2)), 0)

    def test_coincident_points_are_degenerate(self) -> None:
        self.assertEqual(orientation((1, 2), (1, 2), (3, 4)), 0)

    def test_no_tolerance_is_applied(self) -> None:
        # The smallest positive float still produces a nonzero turn.
        tiny = math.ulp(0.0)
        self.assertEqual(orientation((0, 0), (1, 0), (2, tiny)), 1)
        self.assertEqual(orientation((0, 0), (1, 0), (2, -tiny)), -1)

    def test_exact_result_differs_from_naive_float_arithmetic(self) -> None:
        a, b, c = (0.5 + 2**-53, 0.5), (12.0, 12.0), (24.0, 24.0)
        # Plain float arithmetic rounds away the 2**-53 offset and reports
        # the points as collinear.
        naive = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        self.assertEqual(naive, 0.0)
        # Exact arithmetic on the same floats finds a clockwise turn.
        self.assertEqual(orientation(a, b, c), -1)

    def test_large_coordinates(self) -> None:
        offset = 1e15
        self.assertEqual(
            orientation((offset, offset), (offset + 2, offset + 2), (offset + 4, offset + 4)),
            0,
        )
        self.assertEqual(
            orientation((offset, offset), (offset + 2, offset + 2), (offset + 4, offset + 6)),
            1,
        )

    def test_non_finite_values_raise(self) -> None:
        for bad in (math.nan, math.inf, -math.inf):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    orientation((0, 0), (1, bad), (2, 2))


class QuadrilateralTests(unittest.TestCase):
    def test_strictly_convex_in_both_directions(self) -> None:
        self.assertEqual(quadrilateral_turn_direction(SQUARE_CCW), 1)
        self.assertEqual(quadrilateral_turn_direction(SQUARE_CCW[::-1]), -1)

    def test_every_starting_corner_gives_the_same_direction(self) -> None:
        for start in range(4):
            rotated = SQUARE_CCW[start:] + SQUARE_CCW[:start]
            with self.subTest(start=start):
                self.assertEqual(quadrilateral_turn_direction(rotated), 1)

    def test_perspective_trapezoid_is_convex(self) -> None:
        trapezoid = ((100.0, 400.0), (500.0, 400.0), (420.0, 120.0), (180.0, 120.0))
        self.assertIsNotNone(quadrilateral_turn_direction(trapezoid))

    def test_bow_tie_is_rejected(self) -> None:
        bow_tie = ((0.0, 0.0), (1.0, 1.0), (1.0, 0.0), (0.0, 1.0))
        self.assertIsNone(quadrilateral_turn_direction(bow_tie))

    def test_duplicate_corner_is_rejected(self) -> None:
        duplicate = ((0.0, 0.0), (1.0, 0.0), (1.0, 0.0), (0.0, 1.0))
        self.assertIsNone(quadrilateral_turn_direction(duplicate))

    def test_three_collinear_corners_are_rejected(self) -> None:
        on_edge = ((0.0, 0.0), (1.0, 0.0), (2.0, 0.0), (0.0, 1.0))
        self.assertIsNone(quadrilateral_turn_direction(on_edge))

    def test_concave_quadrilateral_is_rejected(self) -> None:
        dart = ((0.0, 0.0), (2.0, 1.0), (0.0, 2.0), (0.5, 1.0))
        self.assertIsNone(quadrilateral_turn_direction(dart))

    def test_nearly_collinear_but_convex_is_accepted(self) -> None:
        # Exact predicates reject only exact degeneracy.
        sliver = ((0.0, 0.0), (1.0, 0.0), (2.0, 1e-12), (1.0, 1e-9))
        self.assertIsNotNone(quadrilateral_turn_direction(sliver))

    def test_front_facing_reference_in_image_coordinates_is_negative(self) -> None:
        # SDK corner order (counterclockwise in the reference's y-up plane
        # frame) seen front-on in y-down image coordinates: bottom-left,
        # bottom-right, top-right, top-left.
        width, height = 200.0, 100.0
        front_on = ((0.0, height), (width, height), (width, 0.0), (0.0, 0.0))
        self.assertEqual(quadrilateral_turn_direction(front_on), -1)

    def test_wrong_corner_count_raises(self) -> None:
        for corners in (SQUARE_CCW[:3], SQUARE_CCW + ((0.5, 0.5),)):
            with self.subTest(count=len(corners)):
                with self.assertRaises(ValueError):
                    quadrilateral_turn_direction(corners)


class DeterminantTests(unittest.TestCase):
    def test_identity(self) -> None:
        self.assertEqual(determinant_3x3(IDENTITY), 1)

    def test_result_is_exact(self) -> None:
        self.assertIsInstance(determinant_3x3(IDENTITY), Fraction)

    def test_nonzero_singular_matrix_is_exactly_zero(self) -> None:
        singular = ((1.0, 2.0, 3.0), (2.0, 4.0, 6.0), (0.0, 0.0, 1.0))
        self.assertEqual(determinant_3x3(singular), 0)

    def test_zero_matrix(self) -> None:
        zero = ((0.0, 0.0, 0.0),) * 3
        self.assertEqual(determinant_3x3(zero), 0)

    def test_tiny_scale_is_not_treated_as_singular(self) -> None:
        # det(k * I) = k**3 is far below any float tolerance but not zero.
        k = 1e-12
        scaled = tuple(tuple(k * value for value in row) for row in IDENTITY)
        determinant = determinant_3x3(scaled)
        self.assertNotEqual(determinant, 0)
        self.assertEqual(determinant, Fraction(k) ** 3)

    def test_scaling_never_creates_or_removes_singularity(self) -> None:
        homography = ((2.0, 0.5, -3.0), (0.25, 1.5, 7.0), (0.001, 0.002, 1.0))
        for k in (1e-9, 1.0, 1e9, -3.0):
            scaled = tuple(tuple(k * value for value in row) for row in homography)
            with self.subTest(k=k):
                self.assertNotEqual(determinant_3x3(scaled), 0)

    def test_wrong_shape_raises(self) -> None:
        for matrix in (IDENTITY[:2], ((1.0, 0.0), (0.0, 1.0), (0.0, 0.0))):
            with self.subTest(matrix=matrix):
                with self.assertRaises(ValueError):
                    determinant_3x3(matrix)

    def test_non_finite_values_raise(self) -> None:
        bad = ((math.nan, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        with self.assertRaises(ValueError):
            determinant_3x3(bad)


class HomogeneousWSignTests(unittest.TestCase):
    def test_identity_maps_with_positive_w(self) -> None:
        self.assertEqual(homogeneous_w_sign(IDENTITY, (12.5, -3.0)), 1)

    def test_negative_w(self) -> None:
        flipped = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0))
        self.assertEqual(homogeneous_w_sign(flipped, (2.0, 3.0)), -1)

    def test_point_on_vanishing_line_gives_zero(self) -> None:
        # w = x - 2 is zero at x = 2: the point maps to infinity.
        matrix = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, -2.0))
        self.assertEqual(homogeneous_w_sign(matrix, (2.0, 5.0)), 0)
        self.assertEqual(homogeneous_w_sign(matrix, (3.0, 5.0)), 1)
        self.assertEqual(homogeneous_w_sign(matrix, (1.0, 5.0)), -1)

    def test_wrong_shape_raises(self) -> None:
        with self.assertRaises(ValueError):
            homogeneous_w_sign(IDENTITY[:2], (0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
