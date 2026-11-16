"""Exact arithmetic for affine transforms, used by the spatial contracts.

Every input float is converted to ``fractions.Fraction``, which represents it
exactly. Products, sums, determinants and inverses are then computed without
any rounding, and each result is rounded to a float once, at the end, to the
nearest representable value. This makes composition, inversion and point
transformation correctly rounded and independent of the platform or of the
order in which terms are added. ``round_down`` and ``round_up`` round in a
chosen direction so that bounds can be conservative.

A 4x4 affine matrix is a row-major nested sequence ``m[row][col]`` whose last
row is ``(0, 0, 0, 1)``; only the upper three rows are used here. A vector is
a column vector, so a point ``p`` maps to ``m @ (px, py, pz, 1)``.

All values must be finite; non-finite values raise ValueError. A result too
large for a float raises OverflowError.
"""

import math
from collections.abc import Sequence
from fractions import Fraction

MatrixLike = Sequence[Sequence[float]]
Exact3 = tuple[Fraction, Fraction, Fraction]
ExactMatrix = list[list[Fraction]]
"""Four rows of four Fractions."""


def exact(value: float) -> Fraction:
    """Return value as an exact Fraction, rejecting NaN and infinity."""
    if not math.isfinite(value):
        raise ValueError(f"value must be finite, got {value!r}")
    return Fraction(value)


def exact_matrix(matrix: MatrixLike) -> ExactMatrix:
    """Return a 4x4 float matrix as a list of rows of exact Fractions."""
    if len(matrix) != 4 or any(len(row) != 4 for row in matrix):
        raise ValueError("expected a 4x4 matrix")
    return [[exact(value) for value in row] for row in matrix]


def to_float(value: Fraction) -> float:
    """Round an exact value to the nearest float.

    Raises:
        OverflowError: If the value is too large for a float.
    """
    try:
        return float(value)
    except OverflowError:
        raise OverflowError("result is too large to represent as a finite float") from None


def round_down(value: Fraction) -> float:
    """Return the largest float that is not greater than value."""
    result = to_float(value)
    if Fraction(result) > value:
        result = math.nextafter(result, -math.inf)
    return result


def round_up(value: Fraction) -> float:
    """Return the smallest float that is not less than value."""
    result = to_float(value)
    if Fraction(result) < value:
        result = math.nextafter(result, math.inf)
    return result


def multiply(left: ExactMatrix, right: ExactMatrix) -> ExactMatrix:
    """Return the exact matrix product ``left @ right`` of two 4x4 matrices."""
    return [
        [sum((left[i][k] * right[k][j] for k in range(4)), Fraction(0)) for j in range(4)]
        for i in range(4)
    ]


def linear_determinant(matrix: ExactMatrix) -> Fraction:
    """Return the exact determinant of the upper-left 3x3 block."""
    (a, b, c), (d, e, f), (g, h, i) = (row[:3] for row in matrix[:3])
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


def invert_affine(matrix: ExactMatrix) -> ExactMatrix:
    """Return the exact inverse of an affine matrix.

    For ``[[A, t], [0, 1]]`` the inverse is ``[[A^-1, -A^-1 t], [0, 1]]``.

    Raises:
        ValueError: If the upper-left 3x3 block is exactly singular.
    """
    det = linear_determinant(matrix)
    if det == 0:
        raise ValueError("matrix is singular: the determinant of its linear part is exactly zero")
    (a, b, c), (d, e, f), (g, h, i) = (row[:3] for row in matrix[:3])
    inverse = [
        [(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
        [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
        [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det],
    ]
    t = [matrix[0][3], matrix[1][3], matrix[2][3]]
    rows: ExactMatrix = []
    for r in range(3):
        translation = -sum((inverse[r][k] * t[k] for k in range(3)), Fraction(0))
        rows.append([*inverse[r], translation])
    rows.append([Fraction(0), Fraction(0), Fraction(0), Fraction(1)])
    return rows


def apply_point(matrix: ExactMatrix, point: Exact3) -> Exact3:
    """Return ``matrix @ (x, y, z, 1)`` without the homogeneous coordinate."""
    x, y, z = point
    return (
        matrix[0][0] * x + matrix[0][1] * y + matrix[0][2] * z + matrix[0][3],
        matrix[1][0] * x + matrix[1][1] * y + matrix[1][2] * z + matrix[1][3],
        matrix[2][0] * x + matrix[2][1] * y + matrix[2][2] * z + matrix[2][3],
    )


def apply_direction(matrix: ExactMatrix, vector: Exact3) -> Exact3:
    """Return ``matrix @ (x, y, z, 0)`` without the homogeneous coordinate."""
    x, y, z = vector
    return (
        matrix[0][0] * x + matrix[0][1] * y + matrix[0][2] * z,
        matrix[1][0] * x + matrix[1][1] * y + matrix[1][2] * z,
        matrix[2][0] * x + matrix[2][1] * y + matrix[2][2] * z,
    )
