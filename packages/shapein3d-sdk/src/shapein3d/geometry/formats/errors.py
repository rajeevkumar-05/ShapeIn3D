"""Errors and limits shared by the mesh readers.

The readers parse bytes that may come from anyone, so every failure is a ``MeshReadError`` with a
stable ``code`` and a **fixed message chosen by the code**. A message never contains a value from the
input (no coordinate, token, name, offset or count). Branch on ``code``, not on the text.

``MeshReadLimits`` bounds the work a reader does. Every limit is checked **before** the memory it
protects is allocated: the byte limit before the input is copied or decoded, a declared vertex or face count
before any list is created for it, and a binary section's size against the bytes that are really there.
"""

from enum import StrEnum
from types import MappingProxyType

from pydantic import Field

from shapein3d.contracts import ContractModel
from shapein3d.core.exceptions import GeometryError

MAX_LIMIT = 100_000_000
"""The largest value any count limit can be set to."""


class MeshReadErrorCode(StrEnum):
    """Why a mesh could not be read. The values are stable identifiers."""

    INVALID_UNIT = "invalid_unit"
    EMPTY_INPUT = "empty_input"
    INPUT_TOO_LARGE = "input_too_large"
    TRUNCATED_DATA = "truncated_data"
    MALFORMED_DATA = "malformed_data"
    UNSUPPORTED_VARIANT = "unsupported_variant"
    TOO_MANY_VERTICES = "too_many_vertices"
    TOO_MANY_FACES = "too_many_faces"
    POLYGON_TOO_LARGE = "polygon_too_large"
    NON_FINITE_COORDINATE = "non_finite_coordinate"
    INVALID_INDEX = "invalid_index"
    DEGENERATE_FACE = "degenerate_face"


_MESSAGES = MappingProxyType(
    {
        MeshReadErrorCode.INVALID_UNIT: "The unit is not a supported length unit.",
        MeshReadErrorCode.EMPTY_INPUT: "The mesh file is empty.",
        MeshReadErrorCode.INPUT_TOO_LARGE: "The mesh file is larger than the read limit.",
        MeshReadErrorCode.TRUNCATED_DATA: "The mesh file ends before its content is complete.",
        MeshReadErrorCode.MALFORMED_DATA: "The mesh file is not valid for its format.",
        MeshReadErrorCode.UNSUPPORTED_VARIANT: "The mesh file uses a variant of the format that is not supported.",
        MeshReadErrorCode.TOO_MANY_VERTICES: "The mesh file has more vertices than the read limit.",
        MeshReadErrorCode.TOO_MANY_FACES: "The mesh file has more faces than the read limit.",
        MeshReadErrorCode.POLYGON_TOO_LARGE: "The mesh file has a polygon with more vertices than the read limit.",
        MeshReadErrorCode.NON_FINITE_COORDINATE: "The mesh file has a coordinate that is not a finite number.",
        MeshReadErrorCode.INVALID_INDEX: "The mesh file has a vertex index that is not valid.",
        MeshReadErrorCode.DEGENERATE_FACE: "The mesh file has a face that repeats a vertex.",
    }
)
"""Fixed message for each code. None of them contains a value from the input."""


class MeshReadError(GeometryError):
    """A mesh file could not be read for the reason given by ``code``. The message is fixed by the code."""

    def __init__(self, code: MeshReadErrorCode) -> None:
        self.code = MeshReadErrorCode(code)
        super().__init__(_MESSAGES[self.code])

    def __reduce__(self) -> tuple[object, tuple[MeshReadErrorCode]]:
        return (MeshReadError, (self.code,))


class MeshReadLimits(ContractModel):
    """Upper bounds for reading one mesh file. The defaults suit meshes of up to about a million faces."""

    max_input_bytes: int = Field(
        default=64 * 1024 * 1024, strict=True, ge=1, le=1 << 30, description="Largest input, in bytes."
    )
    max_vertices: int = Field(
        default=1_000_000, strict=True, ge=0, le=MAX_LIMIT, description="Most vertices a mesh may have (after STL welding)."
    )
    max_faces: int = Field(
        default=2_000_000, strict=True, ge=0, le=MAX_LIMIT, description="Most triangles a mesh may have (after triangulation)."
    )
    max_polygon_vertices: int = Field(
        default=256, strict=True, ge=3, le=65_536, description="Most vertices of one OBJ or PLY polygon."
    )
