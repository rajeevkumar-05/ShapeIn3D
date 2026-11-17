"""Read Wavefront OBJ geometry from bytes.

Only geometry is read: ``v`` vertices (the first three numbers; a fourth ``w`` or vertex colours are
ignored) and ``f`` faces. Texture and normal references in ``i/t/n`` are ignored, as are all other
directives (``vt``, ``vn``, ``o``, ``g``, ``s``, ``usemtl``, ``mtllib``, lines, points, comments).
Polygons are triangulated as a fan from their first vertex, which is correct for convex polygons and
keeps the winding. Negative indices count back from the vertices read so far; positive indices are
one-based. ``0`` is invalid. A face that repeats a vertex is rejected as ``degenerate_face``.
OBJ has no unit, so the caller supplies it. Line continuation with a backslash is not supported.
"""

import io

from shapein3d.contracts import LengthUnit
from shapein3d.geometry.formats._common import (
    build_mesh,
    check_input,
    check_limits,
    check_unit,
    fail,
    fan,
    parse_float,
    parse_int,
)
from shapein3d.geometry.formats.errors import MeshReadErrorCode, MeshReadLimits
from shapein3d.geometry.mesh import Mesh3D


def read_obj(data: bytes, *, unit: LengthUnit, limits: MeshReadLimits | None = None) -> Mesh3D:
    """Read the geometry of an OBJ file into a ``Mesh3D`` in ``unit``.

    Raises:
        TypeError: If ``data`` is not bytes or ``limits`` is not a ``MeshReadLimits``.
        MeshReadError: With a stable code if the input is empty, too large, malformed, exceeds a
            limit, has a non-finite coordinate, an invalid index or a degenerate face, or ``unit`` is invalid.
    """
    limits = check_limits(limits)
    unit = check_unit(unit)
    raw = check_input(data, limits)
    points: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, int, int]] = []
    for line in io.BytesIO(raw):
        tokens = line.decode("latin-1").split()
        if not tokens:
            continue
        word = tokens[0]
        if word == "v":
            if len(tokens) < 4:
                raise fail(MeshReadErrorCode.MALFORMED_DATA)
            if len(points) >= limits.max_vertices:
                raise fail(MeshReadErrorCode.TOO_MANY_VERTICES)
            points.append((parse_float(tokens[1]) + 0.0, parse_float(tokens[2]) + 0.0, parse_float(tokens[3]) + 0.0))
        elif word == "f":
            corners = tokens[1:]
            if len(corners) < 3:
                raise fail(MeshReadErrorCode.MALFORMED_DATA)
            if len(corners) > limits.max_polygon_vertices:
                raise fail(MeshReadErrorCode.POLYGON_TOO_LARGE)
            if len(triangles) + len(corners) - 2 > limits.max_faces:
                raise fail(MeshReadErrorCode.TOO_MANY_FACES)
            indices = []
            for corner in corners:
                number = parse_int(corner.split("/", 1)[0])
                if number == 0:
                    raise fail(MeshReadErrorCode.INVALID_INDEX)
                index = number - 1 if number > 0 else len(points) + number
                if index < 0:
                    raise fail(MeshReadErrorCode.INVALID_INDEX)
                indices.append(index)
            if len(set(indices)) != len(indices):
                raise fail(MeshReadErrorCode.DEGENERATE_FACE)
            triangles.extend(fan(indices))
    for triangle in triangles:
        if max(triangle) >= len(points):
            raise fail(MeshReadErrorCode.INVALID_INDEX)
    return build_mesh(points, triangles, unit)
