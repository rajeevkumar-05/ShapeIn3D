"""Read PLY (``ascii`` and ``binary_little_endian``) vertices and faces from bytes.

The ``vertex`` element must have ``x``, ``y`` and ``z`` properties; any other vertex property
(normals, colours, ...) is read past and dropped. The ``face`` element is read from its list property
``vertex_indices`` (or ``vertex_index``); polygons are triangulated as a fan from their first vertex.
Other elements (``edge``, ...) are skipped. A list property must have integer types for both its length and its items. A file without a ``face`` element is a mesh with no faces.
``binary_big_endian`` and list properties on vertices are ``unsupported_variant``. PLY has no unit, so
the caller supplies it. A face that repeats a vertex is rejected as ``degenerate_face``.

The header is at most 64 KiB, 16 elements and 32 properties per element. Declared element counts are
checked against the limits, and against the bytes that exist for binary data, before anything is allocated
for them.
"""

import io
import math
import struct
from dataclasses import dataclass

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

_MAX_HEADER_BYTES = 65_536
_MAX_ELEMENTS = 16
_MAX_PROPERTIES = 32

_SCALARS = {
    "char": "b", "int8": "b", "uchar": "B", "uint8": "B", "short": "h", "int16": "h",
    "ushort": "H", "uint16": "H", "int": "i", "int32": "i", "uint": "I", "uint32": "I",
    "float": "f", "float32": "f", "double": "d", "float64": "d",
}  # fmt: skip
_INTEGER_CODES = frozenset("bBhHiI")


@dataclass(frozen=True)
class _Property:
    name: str
    code: str  # struct code of the value (the items, for a list)
    count_code: str | None  # struct code of the list length, None for a scalar


@dataclass(frozen=True)
class _Element:
    name: str
    count: int
    properties: tuple[_Property, ...]

    def has_list(self) -> bool:
        return any(p.count_code for p in self.properties)

    def min_row_bytes(self) -> int:
        return sum(struct.calcsize("<" + (p.count_code or p.code)) for p in self.properties)


def _parse_header(raw: bytes) -> tuple[str, list[_Element], int]:
    if not raw.startswith(b"ply"):
        raise fail(MeshReadErrorCode.MALFORMED_DATA)
    end = raw.find(b"end_header", 0, _MAX_HEADER_BYTES)
    if end < 0:
        raise fail(MeshReadErrorCode.TRUNCATED_DATA if len(raw) <= _MAX_HEADER_BYTES else MeshReadErrorCode.MALFORMED_DATA)
    after = end + len(b"end_header")
    if raw[after : after + 2] == b"\r\n":
        body = after + 2
    elif raw[after : after + 1] == b"\n":
        body = after + 1
    else:
        raise fail(MeshReadErrorCode.MALFORMED_DATA)
    lines = [line.split() for line in raw[:end].decode("latin-1").replace("\r", "\n").split("\n")]
    lines = [line for line in lines if line]
    if not lines or lines[0] != ["ply"]:
        raise fail(MeshReadErrorCode.MALFORMED_DATA)
    fmt: str | None = None
    elements: list[_Element] = []
    pending: tuple[str, int] | None = None
    props: list[_Property] = []

    def close() -> None:
        if pending is not None:
            elements.append(_Element(pending[0], pending[1], tuple(props)))

    for line in lines[1:]:
        key = line[0]
        if key in ("comment", "obj_info"):
            continue
        if key == "format":
            if fmt is not None or len(line) != 3 or line[2] != "1.0":
                raise fail(MeshReadErrorCode.MALFORMED_DATA)
            fmt = line[1]
        elif key == "element":
            if len(line) != 3 or len(elements) >= _MAX_ELEMENTS:
                raise fail(MeshReadErrorCode.MALFORMED_DATA)
            close()
            pending, props = (line[1], parse_int(line[2])), []
            if pending[1] < 0 or any(e.name == line[1] for e in elements):
                raise fail(MeshReadErrorCode.MALFORMED_DATA)
        elif key == "property":
            if pending is None or len(props) >= _MAX_PROPERTIES:
                raise fail(MeshReadErrorCode.MALFORMED_DATA)
            if len(line) == 3 and line[1] in _SCALARS:
                props.append(_Property(line[2], _SCALARS[line[1]], None))
            elif len(line) == 5 and line[1] == "list" and line[2] in _SCALARS and line[3] in _SCALARS:
                if _SCALARS[line[2]] not in _INTEGER_CODES or _SCALARS[line[3]] not in _INTEGER_CODES:
                    raise fail(MeshReadErrorCode.MALFORMED_DATA)
                props.append(_Property(line[4], _SCALARS[line[3]], _SCALARS[line[2]]))
            else:
                raise fail(MeshReadErrorCode.MALFORMED_DATA)
        else:
            raise fail(MeshReadErrorCode.MALFORMED_DATA)
    close()
    if fmt is None:
        raise fail(MeshReadErrorCode.MALFORMED_DATA)
    if fmt not in ("ascii", "binary_little_endian"):
        raise fail(MeshReadErrorCode.UNSUPPORTED_VARIANT if fmt == "binary_big_endian" else MeshReadErrorCode.MALFORMED_DATA)
    return fmt, elements, body


class _AsciiRows:
    def __init__(self, raw: bytes, offset: int) -> None:
        stream = io.BytesIO(raw)
        stream.seek(offset)
        self._lines = iter(stream)

    def row(self) -> list[str]:
        for line in self._lines:
            tokens = line.decode("latin-1").split()
            if tokens:
                return tokens
        raise fail(MeshReadErrorCode.TRUNCATED_DATA)


def _number(token: str, code: str) -> float | int:
    return parse_int(token) if code in _INTEGER_CODES else parse_float(token)


def _check_list_item(value: float | int, code: str) -> None:
    if code in _INTEGER_CODES:
        lo = {"b": -128, "B": 0, "h": -32768, "H": 0, "i": -(2**31), "I": 0}[code]
        hi = {"b": 127, "B": 255, "h": 32767, "H": 65535, "i": 2**31 - 1, "I": 2**32 - 1}[code]
        if not lo <= value <= hi:
            raise fail(MeshReadErrorCode.MALFORMED_DATA)


_Value = float | int | list[float | int]
"""One property value of a row: a number, or the items of a list property."""


def _read_ascii_row(element: _Element, rows: _AsciiRows, limits: MeshReadLimits) -> list[_Value]:
    tokens = rows.row()
    values: list[_Value] = []
    position = 0
    try:
        for prop in element.properties:
            if prop.count_code is None:
                value = _number(tokens[position], prop.code)
                _check_list_item(value, prop.code)
                values.append(value)
                position += 1
            else:
                length = parse_int(tokens[position])
                _check_list_item(length, prop.count_code)
                position += 1
                if length < 0:
                    raise fail(MeshReadErrorCode.MALFORMED_DATA)
                if length > limits.max_polygon_vertices:
                    raise fail(MeshReadErrorCode.POLYGON_TOO_LARGE)
                items = [_number(tokens[position + k], prop.code) for k in range(length)]
                for item in items:
                    _check_list_item(item, prop.code)
                values.append(items)
                position += length
    except IndexError:
        raise fail(MeshReadErrorCode.MALFORMED_DATA) from None
    if position != len(tokens):
        raise fail(MeshReadErrorCode.MALFORMED_DATA)
    return values


def _read_binary_row(element: _Element, raw: bytes, offset: int, limits: MeshReadLimits) -> tuple[list[_Value], int]:
    values: list[_Value] = []
    try:
        for prop in element.properties:
            if prop.count_code is None:
                (value,) = struct.unpack_from("<" + prop.code, raw, offset)
                offset += struct.calcsize("<" + prop.code)
                values.append(value)
            else:
                (length,) = struct.unpack_from("<" + prop.count_code, raw, offset)
                offset += struct.calcsize("<" + prop.count_code)
                if length < 0:
                    raise fail(MeshReadErrorCode.MALFORMED_DATA)
                if length > limits.max_polygon_vertices:
                    raise fail(MeshReadErrorCode.POLYGON_TOO_LARGE)
                items = struct.unpack_from(f"<{length}{prop.code}", raw, offset)
                offset += length * struct.calcsize("<" + prop.code)
                values.append(list(items))
    except struct.error:
        raise fail(MeshReadErrorCode.TRUNCATED_DATA) from None
    return values, offset


def read_ply(data: bytes, *, unit: LengthUnit, limits: MeshReadLimits | None = None) -> Mesh3D:
    """Read an ASCII or little-endian binary PLY file into a ``Mesh3D`` in ``unit``.

    Raises:
        TypeError: If ``data`` is not bytes or ``limits`` is not a ``MeshReadLimits``.
        MeshReadError: With a stable code if the input is empty, too large, truncated, malformed,
            unsupported, exceeds a limit, has a non-finite coordinate, an invalid index or a degenerate
            face, or ``unit`` is invalid.
    """
    limits = check_limits(limits)
    unit = check_unit(unit)
    raw = check_input(data, limits)
    fmt, elements, offset = _parse_header(raw)
    binary = fmt == "binary_little_endian"
    rows = None if binary else _AsciiRows(raw, offset)
    points: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, int, int]] = []
    seen_vertex = False
    for element in elements:
        is_vertex, is_face = element.name == "vertex", element.name == "face"
        if is_vertex:
            seen_vertex = True
            names = [p.name for p in element.properties]
            if element.has_list() or any(n not in names for n in ("x", "y", "z")):
                raise fail(MeshReadErrorCode.UNSUPPORTED_VARIANT if element.has_list() else MeshReadErrorCode.MALFORMED_DATA)
            if element.count > limits.max_vertices:
                raise fail(MeshReadErrorCode.TOO_MANY_VERTICES)
            slots = [names.index(axis) for axis in ("x", "y", "z")]
        elif is_face:
            list_names = [p.name for p in element.properties if p.count_code]
            chosen = next((n for n in ("vertex_indices", "vertex_index") if n in list_names), None)
            if chosen is None:
                raise fail(MeshReadErrorCode.MALFORMED_DATA)
            slot = [p.name for p in element.properties].index(chosen)
            if element.count > limits.max_faces:
                raise fail(MeshReadErrorCode.TOO_MANY_FACES)
        if binary and element.count * element.min_row_bytes() > len(raw) - offset:
            raise fail(MeshReadErrorCode.TRUNCATED_DATA)
        if binary and element.min_row_bytes() == 0 and not is_vertex and not is_face:
            continue  # rows without properties occupy no bytes, so there is nothing to read or loop over
        if binary and is_vertex:
            layout = struct.Struct("<" + "".join(p.code for p in element.properties))
            block = memoryview(raw)[offset : offset + layout.size * element.count]
            for row in layout.iter_unpack(block):
                points.append(tuple(_finite(float(row[s])) for s in slots))  # type: ignore[arg-type]
            offset += layout.size * element.count
            continue
        for _ in range(element.count):
            if binary:
                values, offset = _read_binary_row(element, raw, offset, limits)
            else:
                assert rows is not None
                values = _read_ascii_row(element, rows, limits)
            if is_vertex:
                points.append(_point(values, slots))
            elif is_face:
                listed = values[slot]
                if not isinstance(listed, list):  # pragma: no cover - the header check makes this slot a list
                    raise fail(MeshReadErrorCode.MALFORMED_DATA)
                indices = [int(i) for i in listed]
                if len(indices) < 3:
                    raise fail(MeshReadErrorCode.MALFORMED_DATA)
                if len(triangles) + len(indices) - 2 > limits.max_faces:
                    raise fail(MeshReadErrorCode.TOO_MANY_FACES)
                if any(i < 0 for i in indices):
                    raise fail(MeshReadErrorCode.INVALID_INDEX)
                if len(set(indices)) != len(indices):
                    raise fail(MeshReadErrorCode.DEGENERATE_FACE)
                triangles.extend(fan(indices))
    if not seen_vertex:
        raise fail(MeshReadErrorCode.MALFORMED_DATA)
    for triangle in triangles:
        if max(triangle) >= len(points):
            raise fail(MeshReadErrorCode.INVALID_INDEX)
    return build_mesh(points, triangles, unit)


def _point(values: list[_Value], slots: list[int]) -> tuple[float, float, float]:
    x, y, z = (values[s] for s in slots)
    if isinstance(x, list) or isinstance(y, list) or isinstance(z, list):  # pragma: no cover - header check: no lists
        raise fail(MeshReadErrorCode.UNSUPPORTED_VARIANT)
    return _finite(float(x)), _finite(float(y)), _finite(float(z))


def _finite(value: float) -> float:
    if not math.isfinite(value):
        raise fail(MeshReadErrorCode.NON_FINITE_COORDINATE)
    return value + 0.0
