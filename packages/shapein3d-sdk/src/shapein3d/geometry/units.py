"""Explicit unit conversion for meshes, and tolerance helpers.

The SDK never converts units implicitly: ``Mesh3D``, ``BoundingBox3D`` and every operation require
operands in one unit and fail otherwise. ``convert_mesh_unit`` is the one place where a caller can
ask for a conversion, and it is always explicit about the target unit.

Factors are exact. ``MILLIMETRES_PER_UNIT`` holds each length unit as an exact ``Fraction`` of a
millimetre (``in`` is exactly 25.4 mm and ``ft`` exactly 304.8 mm, by the international yard and
pound agreement). A coordinate is converted as an exact rational and rounded **once**, to the nearest
float, so ``convert_length`` of a float is as accurate as a float can be and converting there and back
differs from the original by at most a rounding or two (it is not guaranteed to be identical).
"""

import math
from fractions import Fraction
from types import MappingProxyType

from shapein3d.contracts import LengthUnit, Vector3D
from shapein3d.geometry.mesh import Mesh3D, TriangleFace

MILLIMETRES_PER_UNIT = MappingProxyType(
    {
        LengthUnit.MM: Fraction(1),
        LengthUnit.CM: Fraction(10),
        LengthUnit.M: Fraction(1000),
        LengthUnit.IN: Fraction(254, 10),
        LengthUnit.FT: Fraction(3048, 10),
    }
)
"""The exact size of each length unit in millimetres."""


def unit_factor(source: LengthUnit, target: LengthUnit) -> Fraction:
    """The exact number by which a length in ``source`` is multiplied to give the length in ``target``."""
    try:
        return MILLIMETRES_PER_UNIT[LengthUnit(source)] / MILLIMETRES_PER_UNIT[LengthUnit(target)]
    except ValueError:
        raise ValueError("source and target must be length units") from None


def _scale(value: float, factor: Fraction) -> float:
    numerator, denominator = value.as_integer_ratio()
    # Integer true division is correctly rounded, so the only rounding is the final one.
    return (numerator * factor.numerator) / (denominator * factor.denominator)


def convert_length(value: float, source: LengthUnit, target: LengthUnit) -> float:
    """Convert one finite length from ``source`` to ``target``.

    Raises:
        TypeError: If ``value`` is not a float or an int.
        ValueError: If ``value`` is not finite, a unit is invalid or the result is out of range.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("value must be a float or an int")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("value must be finite")
    try:
        return _scale(value, unit_factor(source, target))
    except OverflowError:
        raise ValueError("the converted value is out of range") from None


def convert_mesh_unit(mesh: Mesh3D, target: LengthUnit) -> Mesh3D:
    """Return ``mesh`` expressed in ``target``: every coordinate scaled by the exact factor, faces unchanged.

    Conversion is never done for you; call this when you want it. A mesh already in ``target`` is
    returned as it is. Scaling is uniform and positive, so winding, topology and the sign of the volume
    are preserved. The volume scales with the cube of the factor.

    Raises:
        TypeError: If ``mesh`` is not a ``Mesh3D``.
        ValueError: If ``target`` is not a length unit or a converted coordinate is out of range.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    factor = unit_factor(mesh.unit, target)
    if factor == 1:
        return mesh
    try:
        vertices = tuple(
            Vector3D(x=_scale(v.x, factor), y=_scale(v.y, factor), z=_scale(v.z, factor)) for v in mesh.vertices
        )
    except (OverflowError, ValueError):
        raise ValueError("a converted coordinate is out of range") from None
    faces: tuple[TriangleFace, ...] = mesh.faces
    return Mesh3D(
        vertices=vertices, faces=faces, unit=LengthUnit(target), coordinate_convention=mesh.coordinate_convention
    )


def values_close(a: float, b: float, *, relative: float = 1e-9, absolute: float = 0.0) -> bool:
    """Whether ``a`` and ``b`` agree within ``relative`` of the larger magnitude or within ``absolute``.

    Symmetric. Both tolerances must be finite and not negative, and both values finite;
    anything else is a ``ValueError``, so a NaN never compares as close.
    """
    for name, number in (("a", a), ("b", b), ("relative", relative), ("absolute", absolute)):
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number):
            raise ValueError(f"{name} must be a finite number")
    if relative < 0 or absolute < 0:
        raise ValueError("tolerances must not be negative")
    return abs(a - b) <= max(relative * max(abs(a), abs(b)), absolute)
