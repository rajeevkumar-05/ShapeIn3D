"""Helpers shared by the exporters. Not public."""

import math
import struct

from shapein3d.contracts import LengthUnit
from shapein3d.exporters.errors import MeshExportError, MeshExportErrorCode
from shapein3d.geometry import Mesh3D

Corners = tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]


def fail(code: MeshExportErrorCode) -> MeshExportError:
    return MeshExportError(code)


def clean(value: float) -> float:
    """``-0.0`` becomes ``0.0`` so equal geometry gives equal bytes."""
    return value + 0.0


def points(mesh: Mesh3D) -> list[tuple[float, float, float]]:
    return [(clean(v.x), clean(v.y), clean(v.z)) for v in mesh.vertices]


def face_corners(mesh: Mesh3D) -> list[Corners]:
    """The coordinates of every face, in face order."""
    pts = points(mesh)
    return [(pts[f.v0], pts[f.v1], pts[f.v2]) for f in mesh.faces]


def normal(corners: Corners) -> tuple[float, float, float]:
    """The unit normal of a triangle (counterclockwise winding), or zeros when it has no area."""
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = corners
    ux, uy, uz = bx - ax, by - ay, bz - az
    vx, vy, vz = cx - ax, cy - ay, cz - az
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length == 0.0 or not math.isfinite(length):
        return (0.0, 0.0, 0.0)
    return (clean(nx / length), clean(ny / length), clean(nz / length))


def pack(format_string: str, *values: float | int) -> bytes:
    """``struct.pack`` that reports a value the format cannot hold as ``value_out_of_range``."""
    try:
        return struct.pack(format_string, *values)
    except (OverflowError, struct.error):
        raise fail(MeshExportErrorCode.VALUE_OUT_OF_RANGE) from None


def unit_text(unit: LengthUnit) -> str:
    return LengthUnit(unit).value
