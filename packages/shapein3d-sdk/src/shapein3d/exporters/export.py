"""Export a ``Mesh3D`` to bytes or to an application-supplied sink.

``export_mesh`` returns the bytes and an ``ExportResult``; ``export_mesh_to_sink`` hands the bytes to an
``ExportSink`` and returns the result. The SDK does no filesystem or network access: the application decides
where the bytes go.

Order of work: type and option checks, the mesh checks (``empty_mesh``, ``invalid_mesh``), the
``ExportLimits`` (counts, then the output size: exact for binary formats and bounded for GLB before anything is
built, and for text formats right after serialization), verification and only then the sink. A sink is never
called with bytes that failed a check. Verification re-reads the bytes with the SDK readers (``read_mesh``)
and, for GLB, with the strict parser in ``shapein3d.exporters.glb``, and compares every face corner with the
mesh (after the explicit unit conversion) in face order. Lossless encodings must match exactly; float32
encodings (binary STL and GLB) must match within 1e-6 of the largest absolute coordinate.
"""

import hashlib

from shapein3d.contracts import ExportFormat, LengthUnit
from shapein3d.exporters import glb, obj, ply, stl
from shapein3d.exporters._common import Corners, face_corners, fail
from shapein3d.exporters.errors import MeshExportError, MeshExportErrorCode
from shapein3d.exporters.limits import ExportLimits
from shapein3d.exporters.result import ExportedMesh, ExportEncoding, ExportOptions, ExportResult, ExportSink
from shapein3d.geometry import (
    MeshFileFormat,
    MeshReadError,
    MeshReadLimits,
    Mesh3D,
    MeshIssueCode,
    convert_mesh_unit,
    read_mesh,
    validate_mesh,
)

FLOAT32_RELATIVE_TOLERANCE = 1e-6
"""Allowed difference of a float32 encoding, relative to the largest absolute coordinate."""

SUPPORTED_FORMATS = (ExportFormat.STL, ExportFormat.OBJ, ExportFormat.PLY, ExportFormat.GLB)
"""The formats ``export_mesh`` writes. Any other ``ExportFormat`` (``STEP``) is ``unsupported_format``."""

_INVALID_ISSUES = (
    MeshIssueCode.DEGENERATE_TRIANGLE,
    MeshIssueCode.DUPLICATE_FACE,
    MeshIssueCode.REVERSED_DUPLICATE_FACE,
)
_READ_FORMATS = {
    ExportFormat.STL: MeshFileFormat.STL,
    ExportFormat.OBJ: MeshFileFormat.OBJ,
    ExportFormat.PLY: MeshFileFormat.PLY,
}
_FLOAT32_FORMATS = {(ExportFormat.STL, ExportEncoding.BINARY), (ExportFormat.GLB, ExportEncoding.BINARY)}


def _unit_note(fmt: ExportFormat, source: LengthUnit, unit: LengthUnit) -> str:
    if fmt is ExportFormat.GLB:
        if source == unit:
            return "glTF is metres. The mesh was already in metres, and the unit is recorded in asset.extras.shapein3d."
        return (
            "glTF is metres. The mesh was converted to metres with exact factors, and its original unit is recorded "
            "in asset.extras.shapein3d."
        )
    place = {
        ExportFormat.STL: "the header or solid name",
        ExportFormat.OBJ: "a comment line",
        ExportFormat.PLY: "a header comment",
    }[fmt]
    return f"The format stores no unit. Coordinates are in {unit.value}, stated in {place}; tell the reader the unit."


def _check_inputs(
    mesh: object, fmt: object, options: object, limits: object
) -> tuple[Mesh3D, ExportFormat, ExportOptions, ExportLimits]:
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    if options is None:
        options = ExportOptions()
    if limits is None:
        limits = ExportLimits()
    if not isinstance(options, ExportOptions):
        raise TypeError("options must be ExportOptions or None")
    if not isinstance(limits, ExportLimits):
        raise TypeError("limits must be ExportLimits or None")
    if not isinstance(fmt, str):  # ExportFormat(...) of a non-string raises ValueError too: same code
        raise fail(MeshExportErrorCode.UNSUPPORTED_FORMAT)
    try:
        chosen = ExportFormat(fmt)
    except ValueError:
        raise fail(MeshExportErrorCode.UNSUPPORTED_FORMAT) from None
    if chosen not in SUPPORTED_FORMATS:
        raise fail(MeshExportErrorCode.UNSUPPORTED_FORMAT)
    if chosen is ExportFormat.GLB and options.unit not in (None, LengthUnit.M):
        raise fail(MeshExportErrorCode.INVALID_UNIT)
    return mesh, chosen, options, limits


def _check_mesh(mesh: Mesh3D, options: ExportOptions, limits: ExportLimits) -> None:
    if len(mesh.vertices) > limits.max_vertices:
        raise fail(MeshExportErrorCode.TOO_MANY_VERTICES)
    if len(mesh.faces) > limits.max_faces:
        raise fail(MeshExportErrorCode.TOO_MANY_FACES)
    if not mesh.faces:
        if not options.allow_empty:
            raise fail(MeshExportErrorCode.EMPTY_MESH)
        return
    if not options.allow_invalid:
        report = validate_mesh(mesh)
        if any(report.has(code) for code in _INVALID_ISSUES):
            raise fail(MeshExportErrorCode.INVALID_MESH)


def _within(limit: int, size: int) -> None:
    if size > limit:
        raise fail(MeshExportErrorCode.OUTPUT_TOO_LARGE)


def _build(mesh: Mesh3D, source: LengthUnit, fmt: ExportFormat, options: ExportOptions, limits: ExportLimits) -> tuple[bytes, ExportEncoding]:
    """Serialize ``mesh`` (already in its target unit; metres for GLB). Binary sizes are checked first."""
    vertices, faces, unit = len(mesh.vertices), len(mesh.faces), mesh.unit
    if fmt is ExportFormat.GLB:
        _within(limits.max_output_bytes, glb.estimated_size(vertices, faces))
        return glb.write_glb(mesh, source), ExportEncoding.BINARY
    if fmt is ExportFormat.OBJ:
        return obj.write_obj(mesh, unit), ExportEncoding.ASCII
    if fmt is ExportFormat.STL:
        if options.ascii:
            return stl.write_ascii_stl(mesh, unit), ExportEncoding.ASCII
        _within(limits.max_output_bytes, stl.binary_size(faces))
        return stl.write_binary_stl(mesh, unit), ExportEncoding.BINARY
    if options.ascii:
        return ply.write_ply(mesh, unit, ascii=True), ExportEncoding.ASCII
    _within(limits.max_output_bytes, ply.binary_size(vertices, faces, ply.header_size(mesh, unit)))
    return ply.write_ply(mesh, unit, ascii=False), ExportEncoding.BINARY


def _tolerance(expected: list[Corners], encoding: ExportEncoding, fmt: ExportFormat) -> float:
    if (fmt, encoding) not in _FLOAT32_FORMATS:
        return 0.0
    largest = max((abs(c) for corners in expected for corner in corners for c in corner), default=0.0)
    return FLOAT32_RELATIVE_TOLERANCE * largest


def _verify(data: bytes, mesh: Mesh3D, fmt: ExportFormat, encoding: ExportEncoding) -> None:
    expected = face_corners(mesh)
    try:
        if fmt is ExportFormat.GLB:
            _, actual = glb.parse_glb(data)
        else:
            read_limits = MeshReadLimits(
                max_input_bytes=len(data),
                max_vertices=max(len(mesh.vertices), 3 * len(mesh.faces)),
                max_faces=len(mesh.faces),
            )
            back = read_mesh(data, format=_READ_FORMATS[fmt], unit=mesh.unit, limits=read_limits)
            actual = face_corners(back)
    except (MeshReadError, MeshExportError):
        raise fail(MeshExportErrorCode.VERIFICATION_FAILED) from None
    if len(actual) != len(expected):
        raise fail(MeshExportErrorCode.VERIFICATION_FAILED)
    tolerance = _tolerance(expected, encoding, fmt)
    for want, got in zip(expected, actual, strict=True):  # lengths compared above
        for want_corner, got_corner in zip(want, got, strict=True):  # three corners per face
            if any(abs(a - b) > tolerance for a, b in zip(want_corner, got_corner, strict=True)):  # x, y, z
                raise fail(MeshExportErrorCode.VERIFICATION_FAILED)


def export_mesh(
    mesh: Mesh3D,
    format: ExportFormat,
    *,
    options: ExportOptions | None = None,
    limits: ExportLimits | None = None,
) -> ExportedMesh:
    """Export ``mesh`` as ``format`` and return the bytes with their ``ExportResult``.

    ``format`` is a ``contracts.ExportFormat`` (STL, OBJ, PLY or GLB; STEP is ``unsupported_format``). The unit
    is converted only if ``options.unit`` asks for it (GLB always converts to metres). Output is deterministic.

    Raises:
        TypeError: If an argument has the wrong type.
        MeshExportError: With the ``code`` that names the failed check.
    """
    mesh, fmt, options, limits = _check_inputs(mesh, format, options, limits)
    _check_mesh(mesh, options, limits)
    source = mesh.unit
    target = LengthUnit.M if fmt is ExportFormat.GLB else (options.unit or source)
    try:
        converted = convert_mesh_unit(mesh, target)
    except ValueError:
        raise fail(MeshExportErrorCode.VALUE_OUT_OF_RANGE) from None
    data, encoding = _build(converted, source, fmt, options, limits)
    _within(limits.max_output_bytes, len(data))
    if options.verify:
        _verify(data, converted, fmt, encoding)
    result = ExportResult(
        format=fmt,
        encoding=encoding,
        byte_size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        source_unit=source,
        unit=target,
        unit_note=_unit_note(fmt, source, target),
        vertex_count=3 * len(mesh.faces) if fmt is ExportFormat.STL else len(mesh.vertices),
        face_count=len(mesh.faces),
        verified=options.verify,
    )
    return ExportedMesh(data=data, result=result)


def export_mesh_to_sink(
    mesh: Mesh3D,
    format: ExportFormat,
    sink: ExportSink,
    *,
    options: ExportOptions | None = None,
    limits: ExportLimits | None = None,
) -> ExportResult:
    """Export ``mesh`` and give the bytes to ``sink.write`` once, after every check has passed.

    Any ``Exception`` raised by the sink becomes ``MeshExportError`` with code ``sink_failed``. The original
    exception is not chained, so nothing it says reaches the error.

    Raises:
        TypeError: If ``sink`` has no ``write`` method, or as ``export_mesh``.
        MeshExportError: As ``export_mesh``, or ``sink_failed``.
    """
    if not isinstance(sink, ExportSink):
        raise TypeError("sink must have a write(data) method")
    exported = export_mesh(mesh, format, options=options, limits=limits)
    try:
        sink.write(exported.data)
    except Exception:
        raise fail(MeshExportErrorCode.SINK_FAILED) from None
    return exported.result
