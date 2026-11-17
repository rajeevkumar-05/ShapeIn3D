"""Limits and settings of one plan execution.

Every limit is a count, never a time, so the same plan and limits give the same outcome on every machine.
Limits are checked before the geometry they bound is built wherever its size is known (primitives and
transforms); for a resolved reference or a Boolean result they are checked as soon as its size is known.
Reaching one is ``resource_limit_exceeded`` naming the field in ``ExecutionDiagnostic.limit``, and no
partial result is returned. *Work* is the number of vertices and faces a step reads and writes, summed
over the steps.
"""

from pydantic import Field

from shapein3d.contracts import ContractModel
from shapein3d.geometry import MAX_CYLINDER_SEGMENTS, MAX_SPHERE_RINGS, MAX_SPHERE_SECTORS, TessellationSettings


class ExecutionLimits(ContractModel):
    """Configurable bounds of an execution. The defaults suit plans written by people and tools."""

    max_steps: int = Field(default=10_000, strict=True, ge=1, description="Most steps in a plan.")
    max_vertices_per_step: int = Field(default=2_000_000, strict=True, ge=1, description="Most vertices in one step's mesh.")
    max_faces_per_step: int = Field(default=4_000_000, strict=True, ge=1, description="Most faces in one step's mesh.")
    max_total_vertices: int = Field(default=20_000_000, strict=True, ge=1, description="Most vertices over all step results held at once.")
    max_total_faces: int = Field(default=40_000_000, strict=True, ge=1, description="Most faces over all step results held at once.")
    max_total_work: int = Field(default=200_000_000, strict=True, ge=1, description="Most vertices and faces read and written, over all steps.")
    max_sphere_rings: int = Field(default=MAX_SPHERE_RINGS, strict=True, ge=2, description="Most sphere rings in the tessellation settings.")
    max_sphere_sectors: int = Field(default=MAX_SPHERE_SECTORS, strict=True, ge=3, description="Most sphere sectors in the tessellation settings.")
    max_cylinder_segments: int = Field(default=MAX_CYLINDER_SEGMENTS, strict=True, ge=3, description="Most cylinder segments in the tessellation settings.")


class ExecutionSettings(ContractModel):
    """How a plan is executed: the tessellation resolution and how strictly Boolean operands are checked."""

    tessellation: TessellationSettings = Field(default_factory=TessellationSettings, description="Resolution of curved primitives.")
    check_self_intersection: bool = Field(
        default=False, strict=True, description="Also reject Boolean operands whose triangles cross (exact, much slower)."
    )
