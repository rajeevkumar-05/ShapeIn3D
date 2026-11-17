"""Errors for the mesh exporters.

Every failure is a ``MeshExportError`` with a stable ``code`` and a **fixed message chosen by the code**.
A message never contains a value from the mesh, the sink or an underlying exception. Branch on ``code``,
not on the text.
"""

from enum import StrEnum
from types import MappingProxyType

from shapein3d.core.exceptions import ExportError


class MeshExportErrorCode(StrEnum):
    """Why a mesh could not be exported. The values are stable identifiers."""

    UNSUPPORTED_FORMAT = "unsupported_format"
    INVALID_UNIT = "invalid_unit"
    EMPTY_MESH = "empty_mesh"
    INVALID_MESH = "invalid_mesh"
    TOO_MANY_VERTICES = "too_many_vertices"
    TOO_MANY_FACES = "too_many_faces"
    OUTPUT_TOO_LARGE = "output_too_large"
    VALUE_OUT_OF_RANGE = "value_out_of_range"
    VERIFICATION_FAILED = "verification_failed"
    SINK_FAILED = "sink_failed"


_MESSAGES = MappingProxyType(
    {
        MeshExportErrorCode.UNSUPPORTED_FORMAT: "The export format is not supported for meshes.",
        MeshExportErrorCode.INVALID_UNIT: "The unit is not valid for this export.",
        MeshExportErrorCode.EMPTY_MESH: "The mesh has no faces and empty exports are not allowed.",
        MeshExportErrorCode.INVALID_MESH: "The mesh has degenerate or duplicate faces and invalid exports are not allowed.",
        MeshExportErrorCode.TOO_MANY_VERTICES: "The mesh has more vertices than the export limit.",
        MeshExportErrorCode.TOO_MANY_FACES: "The mesh has more faces than the export limit.",
        MeshExportErrorCode.OUTPUT_TOO_LARGE: "The exported file would be larger than the export limit.",
        MeshExportErrorCode.VALUE_OUT_OF_RANGE: "A coordinate cannot be represented in the output format.",
        MeshExportErrorCode.VERIFICATION_FAILED: "The exported bytes do not read back as the same geometry.",
        MeshExportErrorCode.SINK_FAILED: "The sink failed to accept the exported bytes.",
    }
)
"""Fixed message for each code. None of them contains a value from the input."""


class MeshExportError(ExportError):
    """A mesh could not be exported for the reason given by ``code``. The message is fixed by the code."""

    def __init__(self, code: MeshExportErrorCode) -> None:
        self.code = MeshExportErrorCode(code)
        super().__init__(_MESSAGES[self.code])

    def __reduce__(self) -> tuple[object, tuple[MeshExportErrorCode]]:
        return (MeshExportError, (self.code,))
