"""Read STL, binary and ASCII, from bytes.

STL has no unit and no shared vertices, so the caller supplies the ``unit`` and the reader welds
vertices that have exactly equal coordinates (no tolerance, no merging of near points). Facet normals
are ignored: the winding of the vertices is what the mesh keeps. Nothing is repaired; a facet that
repeats a vertex after welding is rejected as ``degenerate_face``.

Detection: an input whose length is exactly ``84 + 50 * n`` for the facet count ``n`` in its header
is binary, even if it starts with ``solid`` (some binary files do). Otherwise an input that starts
with ``solid`` is ASCII. A binary file that starts with ``solid`` and has the wrong length is
therefore reported by the ASCII parser as ``malformed_data``. For any other binary input, a header
that promises more facets than the data holds is ``truncated_data`` and one that promises fewer is
``malformed_data``.
"""

import io
import struct

from shapein3d.contracts import LengthUnit
from shapein3d.geometry.formats._common import (
    build_mesh,
    check_input,
    check_limits,
    check_unit,
    fail,
    finite,
    parse_float,
)
from shapein3d.geometry.formats.errors import MeshReadErrorCode, MeshReadLimits
from shapein3d.geometry.mesh import Mesh3D

_HEADER = 80
_FACET = struct.Struct("<12fH")  # normal, three vertices, attribute byte count


class _Welder:
    """Assign one index to each distinct coordinate triple, enforcing the vertex limit as it grows."""

    def __init__(self, limits: MeshReadLimits) -> None:
        self.limits = limits
        self.index: dict[tuple[float, float, float], int] = {}
        self.points: list[tuple[float, float, float]] = []

    def add(self, point: tuple[float, float, float]) -> int:
        found = self.index.get(point)
        if found is None:
            if len(self.points) >= self.limits.max_vertices:
                raise fail(MeshReadErrorCode.TOO_MANY_VERTICES)
            found = self.index[point] = len(self.points)
            self.points.append(point)
        return found


def _add_facet(
    welder: _Welder, triangles: list[tuple[int, int, int]], corners: list[tuple[float, float, float]]
) -> None:
    a, b, c = (welder.add(p) for p in corners)
    if len({a, b, c}) != 3:
        raise fail(MeshReadErrorCode.DEGENERATE_FACE)
    triangles.append((a, b, c))


def _read_binary(data: bytes, count: int, unit: LengthUnit, limits: MeshReadLimits) -> Mesh3D:
    welder = _Welder(limits)
    triangles: list[tuple[int, int, int]] = []
    for values in _FACET.iter_unpack(memoryview(data)[84 : 84 + 50 * count]):
        corners = [
            (finite(values[3 + 3 * k]), finite(values[4 + 3 * k]), finite(values[5 + 3 * k])) for k in range(3)
        ]
        _add_facet(welder, triangles, corners)
    return build_mesh(welder.points, triangles, unit)


def _read_ascii(data: bytes, unit: LengthUnit, limits: MeshReadLimits) -> Mesh3D:
    welder = _Welder(limits)
    triangles: list[tuple[int, int, int]] = []
    corners: list[tuple[float, float, float]] = []
    in_solid = False
    in_facet = False
    in_loop = False
    seen_solid = False
    for raw in io.BytesIO(data):
        tokens = raw.decode("latin-1").split()
        if not tokens:
            continue
        word = tokens[0].lower()
        if word == "solid" and not in_solid:
            in_solid = seen_solid = True
        elif not in_solid:
            raise fail(MeshReadErrorCode.MALFORMED_DATA)
        elif word == "facet" and not in_facet:
            if len(triangles) >= limits.max_faces:
                raise fail(MeshReadErrorCode.TOO_MANY_FACES)
            in_facet = True
            corners = []
        elif word == "outer" and in_facet and not in_loop and len(tokens) == 2 and tokens[1].lower() == "loop":
            in_loop = True
        elif word == "vertex" and in_loop and len(corners) < 3 and len(tokens) == 4:
            corners.append((finite(parse_float(tokens[1])), finite(parse_float(tokens[2])), finite(parse_float(tokens[3]))))
        elif word == "endloop" and in_loop and len(corners) == 3:
            in_loop = False
        elif word == "endfacet" and in_facet and not in_loop and len(corners) == 3:
            _add_facet(welder, triangles, corners)
            in_facet = False
        elif word == "endsolid" and not in_facet:
            in_solid = False
        else:
            raise fail(MeshReadErrorCode.MALFORMED_DATA)
    if not seen_solid or in_solid or in_facet:
        raise fail(MeshReadErrorCode.TRUNCATED_DATA)
    return build_mesh(welder.points, triangles, unit)


def read_stl(data: bytes, *, unit: LengthUnit, limits: MeshReadLimits | None = None) -> Mesh3D:
    """Read a binary or ASCII STL file into a ``Mesh3D`` in ``unit`` (STL itself has no unit).

    Args:
        data: The file content.
        unit: The length unit of the coordinates, stated by the caller. Required.
        limits: Read limits; the defaults when ``None``.

    Raises:
        TypeError: If ``data`` is not bytes or ``limits`` is not a ``MeshReadLimits``.
        MeshReadError: With a stable code if the input is empty, too large, truncated, malformed,
            exceeds a limit, has a non-finite coordinate or a degenerate facet, or ``unit`` is invalid.
    """
    limits = check_limits(limits)
    unit = check_unit(unit)
    raw = check_input(data, limits)
    if len(raw) >= 84:
        (count,) = struct.unpack_from("<I", raw, _HEADER)
        if 84 + 50 * count == len(raw):
            if count > limits.max_faces:
                raise fail(MeshReadErrorCode.TOO_MANY_FACES)
            return _read_binary(raw, count, unit, limits)
        if not raw.lstrip()[:5].lower() == b"solid":
            if count > limits.max_faces:
                raise fail(MeshReadErrorCode.TOO_MANY_FACES)
            raise fail(
                MeshReadErrorCode.TRUNCATED_DATA if 84 + 50 * count > len(raw) else MeshReadErrorCode.MALFORMED_DATA
            )
    elif not raw.lstrip()[:5].lower() == b"solid":
        raise fail(MeshReadErrorCode.TRUNCATED_DATA if len(raw) < 84 else MeshReadErrorCode.MALFORMED_DATA)
    return _read_ascii(raw, unit, limits)
