"""The result of an export and the sink protocol."""

from enum import StrEnum
from typing import Protocol, runtime_checkable

from pydantic import Field

from shapein3d.contracts import ContractModel, ExportFormat, LengthUnit


class ExportEncoding(StrEnum):
    """How the numbers of the file are encoded."""

    BINARY = "binary"
    ASCII = "ascii"


class ExportOptions(ContractModel):
    """Choices for one export. Every default is the safe one."""

    ascii: bool = Field(
        default=False, strict=True, description="Write STL and PLY as text. OBJ is always text and GLB always binary."
    )
    unit: LengthUnit | None = Field(
        default=None,
        description=(
            "Explicit target unit. Coordinates are converted with the exact factors of shapein3d.geometry.units. "
            "None keeps the unit of the mesh. GLB is always metres, so it accepts only None or 'm'."
        ),
    )
    allow_empty: bool = Field(default=False, strict=True, description="Allow a mesh without faces.")
    allow_invalid: bool = Field(
        default=False, strict=True, description="Allow degenerate and duplicate faces (the export is still verified)."
    )
    verify: bool = Field(
        default=True, strict=True, description="Read the output back and compare its geometry before returning it."
    )


class ExportResult(ContractModel):
    """What was exported. It describes the bytes and never contains them."""

    format: ExportFormat = Field(description="The format written.")
    encoding: ExportEncoding = Field(description="Binary or ASCII.")
    byte_size: int = Field(strict=True, ge=0, description="Length of the output in bytes.")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="Lowercase hexadecimal SHA-256 of the output bytes.")
    source_unit: LengthUnit = Field(description="The unit of the mesh that was exported.")
    unit: LengthUnit = Field(description="The unit of the numbers in the output (metres for GLB).")
    unit_note: str = Field(description="How the unit is stored. A fixed text per format.")
    vertex_count: int = Field(strict=True, ge=0, description="Vertices written (three per facet for STL).")
    face_count: int = Field(strict=True, ge=0, description="Triangles written.")
    verified: bool = Field(description="Whether the output was read back and compared with the mesh.")


class ExportedMesh(ContractModel):
    """The output bytes together with their ``ExportResult``."""

    data: bytes = Field(repr=False, description="The file content.")
    result: ExportResult = Field(description="Description of ``data``.")


@runtime_checkable
class ExportSink(Protocol):
    """Where an application wants the bytes. The SDK opens no file; it calls ``write`` once with the whole output."""

    def write(self, data: bytes) -> None:
        """Accept the complete output. Raise any exception to report failure."""
