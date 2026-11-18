"""Helpers shared by the STL, OBJ and PLY readers. Not public."""

import math
import re
from collections.abc import Iterable

from shapein3d.contracts import LengthUnit, Vector3D
from shapein3d.geometry.formats.errors import MeshReadError, MeshReadErrorCode, MeshReadLimits
from shapein3d.geometry.mesh import COORDINATE_CONVENTION, Mesh3D, TriangleFace

_FLOAT = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_INT = re.compile(r"[+-]?\d{1,15}")
_NON_FINITE = frozenset({"nan", "inf", "infinity"})


def fail(code: MeshReadErrorCode) -> MeshReadError:
    return MeshReadError(code)


def check_unit(unit: object) -> LengthUnit:
    if not isinstance(unit, str):  # LengthUnit(...) of a non-string raises ValueError too: same code
        raise fail(MeshReadErrorCode.INVALID_UNIT)
    try:
        return LengthUnit(unit)
    except ValueError:
        raise fail(MeshReadErrorCode.INVALID_UNIT) from None


def check_limits(limits: MeshReadLimits | None) -> MeshReadLimits:
    if limits is None:
        return MeshReadLimits()
    if not isinstance(limits, MeshReadLimits):
        raise TypeError("limits must be a MeshReadLimits or None")
    return limits


def check_input(data: object, limits: MeshReadLimits) -> bytes:
    """Return the input as bytes after the type, emptiness and size checks (the size check comes first)."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("data must be bytes")
    if len(data) > limits.max_input_bytes:
        raise fail(MeshReadErrorCode.INPUT_TOO_LARGE)
    if len(data) == 0:
        raise fail(MeshReadErrorCode.EMPTY_INPUT)
    return bytes(data)


def parse_float(token: str) -> float:
    if _FLOAT.fullmatch(token):
        value = float(token)
        if not math.isfinite(value):
            raise fail(MeshReadErrorCode.NON_FINITE_COORDINATE)
        return value
    if token.lower().lstrip("+-") in _NON_FINITE:
        raise fail(MeshReadErrorCode.NON_FINITE_COORDINATE)
    raise fail(MeshReadErrorCode.MALFORMED_DATA)


def parse_int(token: str) -> int:
    """A decimal integer of at most 15 digits; anything else is malformed."""
    if not _INT.fullmatch(token):
        raise fail(MeshReadErrorCode.MALFORMED_DATA)
    return int(token)


def finite(value: float) -> float:
    if not math.isfinite(value):
        raise fail(MeshReadErrorCode.NON_FINITE_COORDINATE)
    return value + 0.0  # turns -0.0 into 0.0 so equal coordinates are equal values


def fan(indices: list[int]) -> Iterable[tuple[int, int, int]]:
    """Triangulate a convex or simple polygon as a fan from its first vertex, keeping the winding."""
    for k in range(1, len(indices) - 1):
        yield indices[0], indices[k], indices[k + 1]


def build_mesh(points: list[tuple[float, float, float]], triangles: list[tuple[int, int, int]], unit: LengthUnit) -> Mesh3D:
    """Create the mesh from validated points and triangles (indices already in range and distinct)."""
    try:
        return Mesh3D(
            vertices=tuple(Vector3D(x=x, y=y, z=z) for x, y, z in points),
            faces=tuple(TriangleFace(v0=a, v1=b, v2=c) for a, b, c in triangles),
            unit=unit,
            coordinate_convention=COORDINATE_CONVENTION,
        )
    except ValueError:  # pragma: no cover - every rule is checked before this point
        raise fail(MeshReadErrorCode.MALFORMED_DATA) from None
