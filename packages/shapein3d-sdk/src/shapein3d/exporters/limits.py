"""Limits for one export. They are checked before any bytes are built or handed to a sink."""

from pydantic import Field

from shapein3d.contracts import ContractModel

MAX_LIMIT = 100_000_000
"""The largest value any count limit can be set to (the same ceiling the readers use)."""


class ExportLimits(ContractModel):
    """Upper bounds for exporting one mesh. The defaults match ``MeshReadLimits``, so a default export reads back."""

    max_vertices: int = Field(default=1_000_000, strict=True, ge=0, le=MAX_LIMIT, description="Most vertices a mesh may have.")
    max_faces: int = Field(default=2_000_000, strict=True, ge=0, le=MAX_LIMIT, description="Most faces a mesh may have.")
    max_output_bytes: int = Field(
        default=64 * 1024 * 1024, strict=True, ge=1, le=1 << 30, description="Largest output, in bytes."
    )
