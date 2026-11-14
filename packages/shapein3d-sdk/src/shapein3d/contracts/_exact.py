"""Exact geometric predicates used by contract validation.

Every input float is converted to ``fractions.Fraction``, which represents
it exactly, so the results below are computed without rounding error. This
lets contracts reject exactly degenerate geometry without choosing a
numerical tolerance. Judging nearly degenerate geometry is the job of the
calibration implementation, not of contracts.

Points are plain ``(x, y)`` pairs and matrices are row-major 3x3 nested
sequences, so this module does not depend on any contract model. All
values must be finite; non-finite values raise ValueError.
"""

import math
from collections.abc import Sequence
from fractions import Fraction

Point = tuple[float, float]
MatrixLike = Sequence[Sequence[float]]
"""Any row-major nested sequence of numbers. The helpers check the 3x3 shape.

The name ``Matrix3x3`` is reserved for the strict homography contract type.
"""


def _exact(value: float) -> Fraction:
    """Return value as an exact Fraction, rejecting NaN and infinity."""
    if not math.isfinite(value):
        raise ValueError(f"value must be finite, got {value!r}")
    return Fraction(value)


def _sign(value: Fraction) -> int:
    return (value > 0) - (value < 0)


def orientation(a: Point, b: Point, c: Point) -> int:
    """Return the turn direction of the path a -> b -> c.

    The result is the sign of the cross product (b - a) x (c - a): 1 for a
    counterclockwise turn in a y-up frame, -1 for a clockwise turn, and 0
    when the three points are exactly collinear or not distinct.

    In a y-down image frame the same sign means the opposite visual
    direction: 1 appears clockwise on screen.
    """
    ax, ay = _exact(a[0]), _exact(a[1])
    bx, by = _exact(b[0]), _exact(b[1])
    cx, cy = _exact(c[0]), _exact(c[1])
    return _sign((bx - ax) * (cy - ay) - (by - ay) * (cx - ax))


def quadrilateral_turn_direction(corners: Sequence[Point]) -> int | None:
    """Return the common turn direction of a strictly convex quadrilateral.

    Returns 1 or -1, the orientation shared by all four consecutive corner
    triples, when the corners form a strictly convex quadrilateral in the
    given order. Returns None otherwise: when two corners coincide, three
    corners are collinear, the quadrilateral is concave, or the order makes
    it self-intersecting (a "bow-tie").

    For four corners, equal nonzero turns at every corner are sufficient
    for strict convexity: each exterior angle is between 0 and 180 degrees,
    so the total turning is exactly 360 degrees. That argument does not hold
    for five or more corners, which is why this function accepts exactly
    four.

    Raises:
        ValueError: If corners does not contain exactly four points, or a
            coordinate is not finite.
    """
    if len(corners) != 4:
        raise ValueError(f"expected exactly 4 corners, got {len(corners)}")
    turns = {
        orientation(corners[i], corners[(i + 1) % 4], corners[(i + 2) % 4])
        for i in range(4)
    }
    if len(turns) != 1 or 0 in turns:
        return None
    return turns.pop()


def _exact_matrix(matrix: MatrixLike) -> list[list[Fraction]]:
    if len(matrix) != 3 or any(len(row) != 3 for row in matrix):
        raise ValueError("expected a 3x3 matrix")
    return [[_exact(value) for value in row] for row in matrix]


def determinant_3x3(matrix: MatrixLike) -> Fraction:
    """Return the exact determinant of a row-major 3x3 matrix.

    The result is exactly zero only for an exactly singular matrix, and
    multiplying the matrix by any nonzero factor never makes it zero, so
    checking for zero needs no tolerance.

    The matrix must be a nested sequence of numbers. Contract callers pass
    values that Pydantic has already validated.

    Raises:
        ValueError: If matrix is not 3x3 or a value is not finite.
        TypeError: If a row is not a sequence or a value is not a number.
    """
    (a, b, c), (d, e, f), (g, h, i) = _exact_matrix(matrix)
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


def homogeneous_w_sign(matrix: MatrixLike, point: Point) -> int:
    """Return the sign of w when a 3x3 matrix maps a point.

    For (u, v, w) = matrix @ (x, y, 1), this returns the sign of
    w = m20 * x + m21 * y + m22: 1, -1, or 0 when the point maps to
    infinity.

    The matrix must be a nested sequence of numbers and the point a pair of
    numbers. Contract callers pass values that Pydantic has already
    validated.

    Raises:
        ValueError: If matrix is not 3x3 or a value is not finite.
        TypeError: If a row is not a sequence or a value is not a number.
    """
    row = _exact_matrix(matrix)[2]
    x, y = _exact(point[0]), _exact(point[1])
    return _sign(row[0] * x + row[1] * y + row[2])
