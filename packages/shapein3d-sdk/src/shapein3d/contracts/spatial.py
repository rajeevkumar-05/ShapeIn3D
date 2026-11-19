"""Spatial value contracts: vectors, affine transforms and 3D bounding boxes.

These are pure data contracts with a small amount of exact, dependency-free
arithmetic. They are the mathematical foundation for later geometry work and
contain no mesh, solid, file format or storage logic.

The SDK coordinate convention
-----------------------------
All 3D contracts use one convention. It is internal to the SDK: file formats
and libraries use others, and adapters convert at the boundary (see
"Adapters" below). Nothing in this module changes when a format differs.

- **Right-handed.** With X pointing right and Y pointing forward, Z points
  up. ``Vector3D(x=1, y=0, z=0).cross(Vector3D(x=0, y=1, z=0))`` is
  ``(0, 0, 1)``.
- **Axes.** +X is right, +Y is forward and +Z is up. Z is the vertical axis,
  so a floor plan lies in the XY plane and heights are Z values.
- **Length unit.** Millimetres (``LengthUnit.MM``) are the SDK's default and
  the unit in which SDK-generated geometry is expressed. Contracts that hold
  coordinates (``BoundingBox3D`` and ``GeometryMetadata``) carry an explicit
  ``unit`` field that has no default, so a missing unit is an error and never
  silently millimetres. ``Vector3D`` and ``Transform3D`` carry no unit: their
  numbers are in the unit of the coordinates they belong to, and translations
  are in that same unit. The contracts never convert between units.
- **Angle unit.** Radians, always. Angles are plain floats and must be
  finite. Degrees are never accepted; convert with ``math.radians``.
- **Rotation direction.** A positive angle about an axis is counterclockwise
  when looking at the origin from the positive end of that axis (the right
  hand rule). A positive rotation about +Z turns +X toward +Y: seen from
  above, with X to the right and Y up the page, it turns counterclockwise.

Relation to 2D image coordinates
--------------------------------
Image coordinates (``Point2D``, ``BoundingBox``; see
``shapein3d.contracts.common``) are a separate 2D system: origin at the
top-left corner of the top-left pixel, x to the right, y **downward**, in
pixels. That convention is unchanged. There is no implicit mapping between
image coordinates and this 3D frame. A mapping from an image to a 3D frame
needs camera or plane information (see ``PlaneHomography``) and is outside
these contracts. Do not reuse 2D contracts for 3D values or the reverse.

Vectors: points and directions
------------------------------
``Vector3D`` is one type for both points (positions) and directions
(displacements). What a value means is decided by how it is used, as in most
geometry libraries: a ``Transform3D`` has a separate ``transform_point`` and
``transform_direction``, and ``BoundingBox3D`` takes its corners as points.
A separate point type was not added because it would double the arithmetic
API without adding any validation: a point and a direction have the same
data, and the one operation that differs, applying a transform, is already
explicit.

Matrix and vector convention
----------------------------
- **Column vectors.** A point ``(x, y, z)`` is the column ``(x, y, z, 1)`` in
  homogeneous coordinates, and a direction is ``(x, y, z, 0)``. A transform
  acts on the **left**: ``p' = M @ p``.
- **Layout.** A ``Transform3D`` stores a 4x4 matrix as row-major nested tuples:
  ``matrix[row][column]``. The rows are::

      [ r00 r01 r02 tx ]
      [ r10 r11 r12 ty ]
      [ r20 r21 r22 tz ]
      [  0   0   0   1 ]

  The upper-left 3x3 block holds rotation and scale. The translation is the
  **last column** ``(tx, ty, tz)``. The last row is always exactly
  ``(0, 0, 0, 1)``, so transforms are affine and never perspective.
- **Local to world.** A transform maps coordinates in a local (child) frame to
  coordinates in the parent (world) frame: ``world = M @ local``. Its
  ``inverse()`` maps world to local. A transform that places a part in a room
  therefore moves part coordinates into room coordinates.
- **Composition.** Matrix multiplication order is the order of the product.
  ``a @ b`` is the transform that applies ``b`` first and then ``a``:
  ``(a @ b)(p) == a(b(p))``. ``b.then(a)`` is the same transform, written in
  the order of application. For example, scale-then-rotate-then-translate is
  ``translation @ rotation @ scale``, or ``scale.then(rotation).then(translation)``.
  Composition is associative and generally not commutative.
- **Directions.** ``transform_direction`` ignores the translation. It uses the
  linear block, which is correct for directions and displacements. It is not
  the correct operation for surface normals under non-uniform scaling, which
  need the inverse transpose; normals are out of scope here.

Rotation
--------
``Transform3D.from_axis_angle(axis, angle)`` is the only rotation constructor:
rotation by ``angle`` radians about a nonzero ``axis``, which is normalized
internally. Quaternion and Euler angle APIs are deliberately not provided,
because axis-angle covers every rotation and avoids choosing among the
twelve Euler axis orders. The matrix is built with the Rodrigues formula from
correctly rounded sine and cosine (``shapein3d.contracts._trig``, the same on every
platform; ADR-007), so it is orthonormal only to about 1e-16, not exactly. A reflection (negative determinant) is a valid transform and
reverses handedness.

Numeric rules
-------------
- Every number is a finite, strict float. NaN, infinity, booleans and numeric
  strings are rejected. Integers are accepted and stored as floats. Negative
  zero is stored as ``0.0``, so equal values always serialize identically.
- Equality is exact. Floating point results of rotations and scales differ
  from the ideal by rounding, so compare computed values with ``is_close``,
  which follows ``math.isclose`` (``rel_tol=1e-9`` and ``abs_tol=0.0`` by
  default; give a nonzero ``abs_tol`` when comparing values that should be
  near zero).
- Composition, inversion, point and direction transformation are computed
  exactly from the stored floats and rounded once to the nearest float. They
  do not depend on the platform. Vector sums, scalar products and
  ``length`` use ordinary float arithmetic (``dot`` and ``cross`` use
  ``math.sumprod``, ``length`` uses ``math.hypot``).
- A result that is too large for a float raises ``OverflowError``. Nothing is
  silently turned into infinity.
- A ``Transform3D`` must be exactly invertible: the determinant of its linear
  block is computed without rounding and must not be zero, so the check
  needs no tolerance. Being exactly invertible does not mean being well
  conditioned: a very small scale can be invertible and still lose precision.
  Judging conditioning is the caller's job.

Bounding boxes
--------------
``BoundingBox3D`` is a closed, axis-aligned box in the SDK frame with an
explicit unit. It may be degenerate (zero size on an axis). Its boundary
belongs to it, so a point on a face is contained, and two boxes that only
touch intersect. ``transformed`` transforms all eight corners exactly and
rounds the new minimum down and the new maximum up, so the result always
contains the transformed box for the stored matrix, and may be one float
step wider than the exact bounds. It is conservative: an axis-aligned box
around a rotated box is larger than the rotated box.

Adapters
--------
Format-specific conversion belongs to adapters, not to contracts. For
example, glTF/GLB is right-handed with +Y up and metres, STEP files carry
their own units, and a library may use any axes and units. An adapter
that reads such data must convert it into this convention (axes, handedness
and units) before it creates SDK contracts, and must convert back when
writing. Do not assume that a file or library follows the SDK convention.
"""

import math
from typing import Annotated, Self

from pydantic import Field, field_validator, model_validator

from shapein3d.contracts import _affine
from shapein3d.contracts._base import ContractModel
from shapein3d.contracts._exact import determinant_3x3
from shapein3d.contracts._trig import sin_cos
from shapein3d.contracts.units import LengthUnit

_Entry = Annotated[float, Field(strict=True)]
_Row = tuple[_Entry, _Entry, _Entry, _Entry]
Matrix4x4 = tuple[_Row, _Row, _Row, _Row]
"""Row-major 4x4 matrix of finite strict floats: ``matrix[row][col]``.

Private to this module; it is not exported from ``shapein3d.contracts``.
"""


def _number(name: str, value: object) -> float:
    """Return value as a finite float, rejecting booleans and non-numbers."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be an int or float, not {type(value).__name__}")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return result


def _scalar_operand(value: object) -> float | None:
    """Return a scalar operand as a finite float, or None if it is not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return _number("scalar", value)


def _require_finite(*values: float) -> None:
    if not all(math.isfinite(value) for value in values):
        raise OverflowError("result is not finite")


class Vector3D(ContractModel):
    """A 3D vector: a point or a direction in the SDK coordinate frame.

    See the module documentation for the frame (right-handed, +Z up,
    millimetres by default) and for why one type serves as both a point and
    a direction. The vector holds no unit; the unit is that of the
    coordinates it belongs to.

    Arithmetic returns new vectors. ``+``, ``-``, unary ``-``, ``* scalar``,
    ``scalar *`` and ``/ scalar`` are supported. Multiplying two vectors with
    ``*`` is not supported, because it would be ambiguous; use ``dot`` or
    ``cross``. Booleans are not accepted as scalars. A result that is not
    finite raises OverflowError.
    """

    x: float = Field(strict=True, description="Coordinate along X (right), in the unit of the surrounding coordinates.")
    y: float = Field(strict=True, description="Coordinate along Y (forward), in the unit of the surrounding coordinates.")
    z: float = Field(strict=True, description="Coordinate along Z (up), in the unit of the surrounding coordinates.")

    @field_validator("x", "y", "z")
    @classmethod
    def _canonical_zero(cls, value: float) -> float:
        return value + 0.0  # turns -0.0 into 0.0

    @classmethod
    def zero(cls) -> Self:
        """Return the zero vector, the origin as a point."""
        return cls(x=0.0, y=0.0, z=0.0)

    @classmethod
    def unit_x(cls) -> Self:
        """Return the unit vector along +X (right)."""
        return cls(x=1.0, y=0.0, z=0.0)

    @classmethod
    def unit_y(cls) -> Self:
        """Return the unit vector along +Y (forward)."""
        return cls(x=0.0, y=1.0, z=0.0)

    @classmethod
    def unit_z(cls) -> Self:
        """Return the unit vector along +Z (up)."""
        return cls(x=0.0, y=0.0, z=1.0)

    def to_tuple(self) -> tuple[float, float, float]:
        """Return ``(x, y, z)``."""
        return (self.x, self.y, self.z)

    def __add__(self, other: object) -> "Vector3D":
        if not isinstance(other, Vector3D):
            return NotImplemented
        return _vector(self.x + other.x, self.y + other.y, self.z + other.z)

    def __sub__(self, other: object) -> "Vector3D":
        if not isinstance(other, Vector3D):
            return NotImplemented
        return _vector(self.x - other.x, self.y - other.y, self.z - other.z)

    def __neg__(self) -> "Vector3D":
        return _vector(-self.x, -self.y, -self.z)

    def __mul__(self, scalar: object) -> "Vector3D":
        factor = _scalar_operand(scalar)
        if factor is None:
            return NotImplemented
        return _vector(self.x * factor, self.y * factor, self.z * factor)

    __rmul__ = __mul__

    def __truediv__(self, scalar: object) -> "Vector3D":
        divisor = _scalar_operand(scalar)
        if divisor is None:
            return NotImplemented
        if divisor == 0.0:
            raise ZeroDivisionError("cannot divide a Vector3D by zero")
        return _vector(self.x / divisor, self.y / divisor, self.z / divisor)

    def dot(self, other: "Vector3D") -> float:
        """Return the dot product ``self . other``."""
        _require_vector(other)
        result = math.sumprod(self.to_tuple(), other.to_tuple())
        _require_finite(result)
        return result

    def cross(self, other: "Vector3D") -> "Vector3D":
        """Return the cross product ``self x other``.

        The result is perpendicular to both operands and follows the right
        hand rule, so ``unit_x().cross(unit_y())`` is ``unit_z()``. It is the
        zero vector when the operands are parallel or either is zero.
        """
        _require_vector(other)
        a, b = self, other
        return _vector(
            math.sumprod((a.y, a.z), (b.z, -b.y)),
            math.sumprod((a.z, a.x), (b.x, -b.z)),
            math.sumprod((a.x, a.y), (b.y, -b.x)),
        )

    def length(self) -> float:
        """Return the Euclidean length ``sqrt(x*x + y*y + z*z)``.

        Raises:
            OverflowError: If the length is too large for a float.
        """
        result = math.hypot(self.x, self.y, self.z)
        _require_finite(result)
        return result

    def normalized(self) -> "Vector3D":
        """Return the unit vector with the same direction.

        The components are scaled by the largest one first, so very large and
        very small vectors normalize without overflow or underflow.

        Raises:
            ValueError: If the vector is exactly zero, which has no direction.
                No tolerance is applied: a tiny nonzero vector normalizes.
        """
        largest = max(abs(self.x), abs(self.y), abs(self.z))
        if largest == 0.0:
            raise ValueError("cannot normalize the zero vector: it has no direction")
        scaled = _vector(self.x / largest, self.y / largest, self.z / largest)
        return scaled / scaled.length()

    def distance_to(self, other: "Vector3D") -> float:
        """Return the Euclidean distance between this point and ``other``."""
        _require_vector(other)
        return (self - other).length()

    def is_close(self, other: "Vector3D", *, rel_tol: float = 1e-9, abs_tol: float = 0.0) -> bool:
        """Return whether every component is close, as in ``math.isclose``."""
        _require_vector(other)
        return all(
            math.isclose(a, b, rel_tol=rel_tol, abs_tol=abs_tol)
            for a, b in zip(self.to_tuple(), other.to_tuple(), strict=True)
        )


def _require_vector(value: object) -> None:
    if not isinstance(value, Vector3D):
        raise TypeError(f"expected a Vector3D, not {type(value).__name__}")


def _vector(x: float, y: float, z: float) -> Vector3D:
    _require_finite(x, y, z)
    return Vector3D(x=x, y=y, z=z)


def _exact_vector(point: Vector3D) -> _affine.Exact3:
    return (_affine.exact(point.x), _affine.exact(point.y), _affine.exact(point.z))


def _vector_from_exact(values: _affine.Exact3) -> Vector3D:
    return Vector3D(x=_affine.to_float(values[0]), y=_affine.to_float(values[1]), z=_affine.to_float(values[2]))


class Transform3D(ContractModel):
    """An affine transform of 3D space, stored as a row-major 4x4 matrix.

    See the module documentation for the full convention. In short: column
    vectors, the transform acts on the left, the translation is the last
    column, the last row is ``(0, 0, 0, 1)``, and ``a @ b`` applies ``b``
    first. The matrix must be exactly invertible, so ``inverse()`` always
    exists. Construct common transforms with ``identity``, ``from_translation``,
    ``from_scale`` and ``from_axis_angle``; any other affine matrix can be
    given directly.
    """

    matrix: Matrix4x4 = Field(
        description=(
            "Row-major 4x4 matrix m[row][col] acting on column vectors: a point "
            "(x, y, z) maps to m @ (x, y, z, 1). The upper-left 3x3 block holds "
            "rotation and scale, the last column holds the translation in the "
            "unit of the transformed coordinates, and the last row is exactly "
            "(0, 0, 0, 1). The linear block must be exactly invertible."
        )
    )

    @field_validator("matrix")
    @classmethod
    def _check_affine_and_invertible(cls, matrix: Matrix4x4) -> Matrix4x4:
        if matrix[3] != (0.0, 0.0, 0.0, 1.0):
            raise ValueError(
                f"the last row of matrix must be exactly (0, 0, 0, 1), got {matrix[3]!r}: "
                "transforms are affine"
            )
        if determinant_3x3([row[:3] for row in matrix[:3]]) == 0:
            raise ValueError(
                "matrix must be invertible: the exact determinant of its upper-left 3x3 block is zero"
            )
        return tuple(tuple(value + 0.0 for value in row) for row in matrix)  # type: ignore[return-value]

    @classmethod
    def identity(cls) -> Self:
        """Return the transform that leaves every point and direction unchanged."""
        return cls(matrix=((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0)))

    @classmethod
    def from_translation(cls, offset: Vector3D) -> Self:
        """Return the transform that moves every point by ``offset``.

        The offset is in the unit of the coordinates the transform is applied
        to. Directions are not changed.
        """
        _require_vector(offset)
        return cls(
            matrix=(
                (1.0, 0.0, 0.0, offset.x),
                (0.0, 1.0, 0.0, offset.y),
                (0.0, 0.0, 1.0, offset.z),
                (0.0, 0.0, 0.0, 1.0),
            )
        )

    @classmethod
    def from_scale(cls, sx: float, sy: float, sz: float) -> Self:
        """Return the transform that scales X, Y and Z about the origin.

        The three factors are explicit, so a uniform scale is
        ``from_scale(s, s, s)``. A negative factor mirrors that axis and
        reverses handedness. A zero factor is rejected, because the result
        would not be invertible.
        """
        x, y, z = _number("sx", sx), _number("sy", sy), _number("sz", sz)
        return cls(matrix=((x, 0.0, 0.0, 0.0), (0.0, y, 0.0, 0.0), (0.0, 0.0, z, 0.0), (0.0, 0.0, 0.0, 1.0)))

    @classmethod
    def from_axis_angle(cls, axis: Vector3D, angle: float) -> Self:
        """Return the rotation by ``angle`` radians about ``axis`` through the origin.

        The axis need not be a unit vector; it is normalized. A positive angle
        turns counterclockwise when looking at the origin from the positive
        end of the axis. The matrix comes from the Rodrigues formula and is
        orthonormal to about 1e-16 rather than exactly, so for example a
        quarter turn leaves entries near 6e-17 where an ideal matrix has zero.

        Raises:
            ValueError: If the axis is the zero vector, or the angle is not finite.
            TypeError: If the angle is not a number, or is a boolean.
        """
        _require_vector(axis)
        radians = _number("angle", angle)
        unit = axis.normalized()
        ax, ay, az = unit.x, unit.y, unit.z
        s, c = sin_cos(radians)  # correctly rounded, independent of the C library (ADR-007)
        t = 2.0 * sin_cos(radians / 2.0)[0] ** 2  # 1 - cos(angle), accurate for small angles
        return cls(
            matrix=(
                (t * ax * ax + c, t * ax * ay - s * az, t * ax * az + s * ay, 0.0),
                (t * ax * ay + s * az, t * ay * ay + c, t * ay * az - s * ax, 0.0),
                (t * ax * az - s * ay, t * ay * az + s * ax, t * az * az + c, 0.0),
                (0.0, 0.0, 0.0, 1.0),
            )
        )

    @property
    def translation(self) -> Vector3D:
        """The translation part: the last column of the matrix, as a vector."""
        return Vector3D(x=self.matrix[0][3], y=self.matrix[1][3], z=self.matrix[2][3])

    def transform_point(self, point: Vector3D) -> Vector3D:
        """Return ``point`` mapped by the transform, treating it as a position.

        Computes ``M @ (x, y, z, 1)`` exactly and rounds once. Rotation, scale
        and translation all apply.

        Raises:
            OverflowError: If a result is too large for a float.
        """
        _require_vector(point)
        return _vector_from_exact(_affine.apply_point(_affine.exact_matrix(self.matrix), _exact_vector(point)))

    def transform_direction(self, direction: Vector3D) -> Vector3D:
        """Return ``direction`` mapped by the transform, treating it as a displacement.

        Computes ``M @ (x, y, z, 0)``: rotation and scale apply, the
        translation does not. Not suitable for surface normals under
        non-uniform scaling (see the module documentation).
        """
        _require_vector(direction)
        return _vector_from_exact(_affine.apply_direction(_affine.exact_matrix(self.matrix), _exact_vector(direction)))

    def __matmul__(self, other: object) -> "Transform3D":
        """Return the composition that applies ``other`` first and then ``self``.

        This is the matrix product ``self.matrix @ other.matrix``, computed
        exactly and rounded once, so ``(a @ b).transform_point(p)`` equals
        ``a.transform_point(b.transform_point(p))`` up to rounding.
        """
        if not isinstance(other, Transform3D):
            return NotImplemented
        product = _affine.multiply(_affine.exact_matrix(self.matrix), _affine.exact_matrix(other.matrix))
        return _transform_from_exact(product)

    def then(self, other: "Transform3D") -> "Transform3D":
        """Return the composition that applies ``self`` first and then ``other``.

        ``a.then(b)`` is ``b @ a``. It reads in the order of application.
        """
        if not isinstance(other, Transform3D):
            raise TypeError(f"expected a Transform3D, not {type(other).__name__}")
        return other @ self

    def inverse(self) -> "Transform3D":
        """Return the transform that undoes this one.

        The inverse is computed exactly from the stored floats and rounded
        once, so ``t @ t.inverse()`` is the identity up to rounding of the
        stored entries (compare with ``is_close`` and an ``abs_tol``).

        Raises:
            ValueError: If the linear block is exactly singular. Construction
                already rejects such a matrix, so this guards instances built
                without validation, such as with ``model_copy(update=...)``.
            OverflowError: If an entry of the inverse is too large for a float.
        """
        return _transform_from_exact(_affine.invert_affine(_affine.exact_matrix(self.matrix)))

    def is_close(self, other: "Transform3D", *, rel_tol: float = 1e-9, abs_tol: float = 0.0) -> bool:
        """Return whether every matrix entry is close, as in ``math.isclose``."""
        if not isinstance(other, Transform3D):
            raise TypeError(f"expected a Transform3D, not {type(other).__name__}")
        return all(
            math.isclose(a, b, rel_tol=rel_tol, abs_tol=abs_tol)
            for row_a, row_b in zip(self.matrix, other.matrix, strict=True)
            for a, b in zip(row_a, row_b, strict=True)
        )


def _transform_from_exact(matrix: _affine.ExactMatrix) -> Transform3D:
    return Transform3D(matrix=tuple(tuple(_affine.to_float(value) for value in row) for row in matrix))  # type: ignore[arg-type]


class BoundingBox3D(ContractModel):
    """A closed, axis-aligned box in the SDK frame, with an explicit unit.

    ``min_corner`` is at or below ``max_corner`` on every axis. Equal values
    are allowed, so a box can be a rectangle, a line or a single point; such
    a box has volume zero. The box is closed: its faces belong to it. Not to be
    confused with ``BoundingBox``, the 2D image rectangle in pixels.

    Operations that take two boxes require the same ``unit`` and raise
    ValueError otherwise; units are never converted. Points passed to
    ``contains_point`` are assumed to be in the box's unit.
    """

    min_corner: Vector3D = Field(description="Corner with the smallest X, Y and Z, in 'unit'.")
    max_corner: Vector3D = Field(description="Corner with the largest X, Y and Z, in 'unit'. Not below min_corner on any axis.")
    unit: LengthUnit = Field(description="Unit of both corners. Required: there is no default.")

    @model_validator(mode="after")
    def _require_ordered_corners(self) -> Self:
        for axis in ("x", "y", "z"):
            low, high = getattr(self.min_corner, axis), getattr(self.max_corner, axis)
            if low > high:
                raise ValueError(f"min_corner.{axis} ({low}) must not be greater than max_corner.{axis} ({high})")
        return self

    @property
    def size(self) -> Vector3D:
        """The extents ``max_corner - min_corner``, in 'unit'.

        Raises:
            OverflowError: If an extent is too large for a float.
        """
        return _vector_from_exact(tuple(_affine.exact(b) - _affine.exact(a) for a, b in zip(self.min_corner.to_tuple(), self.max_corner.to_tuple(), strict=True)))  # type: ignore[arg-type]

    @property
    def center(self) -> Vector3D:
        """The midpoint of the box, computed exactly so it cannot overflow."""
        return _vector_from_exact(tuple((_affine.exact(a) + _affine.exact(b)) / 2 for a, b in zip(self.min_corner.to_tuple(), self.max_corner.to_tuple(), strict=True)))  # type: ignore[arg-type]

    @property
    def volume(self) -> float:
        """The volume in cubic 'unit' (the product of the extents; zero if degenerate).

        Raises:
            OverflowError: If the volume is too large for a float.
        """
        x, y, z = (_affine.exact(b) - _affine.exact(a) for a, b in zip(self.min_corner.to_tuple(), self.max_corner.to_tuple(), strict=True))
        return _affine.to_float(x * y * z)

    def corners(self) -> tuple[Vector3D, ...]:
        """Return the eight corners as points.

        The order is fixed: X varies slowest and Z fastest, each from the
        minimum to the maximum, so the first corner is ``min_corner`` and the
        last is ``max_corner``.
        """
        lo, hi = self.min_corner, self.max_corner
        return tuple(Vector3D(x=x, y=y, z=z) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z))

    def contains_point(self, point: Vector3D) -> bool:
        """Return whether ``point`` is inside the box. The boundary counts as inside."""
        _require_vector(point)
        lo, hi = self.min_corner, self.max_corner
        return lo.x <= point.x <= hi.x and lo.y <= point.y <= hi.y and lo.z <= point.z <= hi.z

    def intersects(self, other: "BoundingBox3D") -> bool:
        """Return whether the two closed boxes share at least one point.

        Boxes that only touch, on a face, an edge or a corner, intersect.

        Raises:
            ValueError: If the boxes have different units.
        """
        self._require_same_unit(other)
        a_lo, a_hi, b_lo, b_hi = self.min_corner, self.max_corner, other.min_corner, other.max_corner
        return (
            a_lo.x <= b_hi.x and b_lo.x <= a_hi.x
            and a_lo.y <= b_hi.y and b_lo.y <= a_hi.y
            and a_lo.z <= b_hi.z and b_lo.z <= a_hi.z
        )

    def union(self, other: "BoundingBox3D") -> "BoundingBox3D":
        """Return the smallest box that contains both boxes.

        Raises:
            ValueError: If the boxes have different units.
        """
        self._require_same_unit(other)
        a, b = self, other
        return BoundingBox3D(
            min_corner=Vector3D(
                x=min(a.min_corner.x, b.min_corner.x),
                y=min(a.min_corner.y, b.min_corner.y),
                z=min(a.min_corner.z, b.min_corner.z),
            ),
            max_corner=Vector3D(
                x=max(a.max_corner.x, b.max_corner.x),
                y=max(a.max_corner.y, b.max_corner.y),
                z=max(a.max_corner.z, b.max_corner.z),
            ),
            unit=self.unit,
        )

    def transformed(self, transform: Transform3D) -> "BoundingBox3D":
        """Return an axis-aligned box that contains this box after ``transform``.

        All eight corners are transformed exactly, and the new bounds are the
        per-axis minimum and maximum, with the minimum rounded down and the
        maximum rounded up to a float, so the result never excludes a point of
        the transformed box. It may be one float step wider than the exact
        bounds, and for a rotation it is larger than the rotated box. The
        transform's translation is taken to be in this box's unit; the unit is
        unchanged.

        Raises:
            OverflowError: If a bound is too large for a float.
        """
        if not isinstance(transform, Transform3D):
            raise TypeError(f"expected a Transform3D, not {type(transform).__name__}")
        matrix = _affine.exact_matrix(transform.matrix)
        mapped = [_affine.apply_point(matrix, _exact_vector(corner)) for corner in self.corners()]
        lows = [min(corner[axis] for corner in mapped) for axis in range(3)]
        highs = [max(corner[axis] for corner in mapped) for axis in range(3)]
        return BoundingBox3D(
            min_corner=Vector3D(x=_affine.round_down(lows[0]), y=_affine.round_down(lows[1]), z=_affine.round_down(lows[2])),
            max_corner=Vector3D(x=_affine.round_up(highs[0]), y=_affine.round_up(highs[1]), z=_affine.round_up(highs[2])),
            unit=self.unit,
        )

    def _require_same_unit(self, other: object) -> None:
        if not isinstance(other, BoundingBox3D):
            raise TypeError(f"expected a BoundingBox3D, not {type(other).__name__}")
        if other.unit != self.unit:
            raise ValueError(
                f"bounding boxes have different units ({self.unit.value} and {other.unit.value}); "
                "units are never converted implicitly"
            )
