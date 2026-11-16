"""Typed inputs and outputs of the mesh operations a geometry kernel can offer.

These are data contracts only. Nothing here computes a Boolean, simplifies or
repairs anything; a kernel (see ``shapein3d.geometry.kernel``) does that.

Common rules
------------
- **Units.** Every ``Mesh3D`` carries its unit and the SDK never converts. Every
  result has the same unit as the mesh or meshes it came from. A Boolean request
  needs both operands in the same unit, and constructing one with different
  units is an error. A transform's translation is in the mesh's unit.
- **Coordinate convention.** All meshes are in the SDK frame. Nothing here changes
  it.
- **Input.** A request carries structurally valid meshes (``Mesh3D`` guarantees
  that). Deeper conditions, such as a Boolean needing closed operands, belong to
  the kernel, which rejects a mesh it cannot work on with
  ``invalid_geometry_input``. A kernel must not silently repair its input, and the
  SDK does not either: repair is a separate, explicit operation.
- **Output.** A result is a new ``Mesh3D``. It may be empty (for example the
  intersection of disjoint solids). A kernel must not return the input object
  changed in place; meshes are immutable.

Operations
----------
``MeshTransformRequest``: apply a ``Transform3D`` to every vertex. The result has
the same faces and the same vertex count and order. A transform with a negative
determinant mirrors the mesh, so the kernel must also flip every face's winding to
keep the normals pointing outward.

``MeshBooleanRequest``: union, difference (``left`` minus ``right``) or
intersection of two meshes that bound solids. The operands should be closed and
consistently wound; a kernel that cannot work on them says so with
``invalid_geometry_input``.

``MeshSimplificationRequest``: reduce the number of faces. Give exactly one of
``target_face_count`` (an upper goal) or ``max_error`` (the largest allowed
deviation from the input, in the mesh's unit). The result never has more faces
than the input. Simplification is lossy by definition.

``MeshRepairRequest``: apply exactly the listed repair actions, nothing else.
Repair is never implied by another operation. ``MeshRepairResult`` reports which
actions were applied, which can be a subset when an action had nothing to do.
"""

from enum import StrEnum
from typing import Self

from pydantic import Field, field_validator, model_validator

from shapein3d.contracts import ContractModel, Transform3D
from shapein3d.geometry.mesh import Mesh3D


class MeshBooleanOperation(StrEnum):
    """Which Boolean operation to perform on two solids."""

    UNION = "union"
    """Everything in either operand."""

    DIFFERENCE = "difference"
    """Everything in ``left`` that is not in ``right``."""

    INTERSECTION = "intersection"
    """Everything in both operands."""


class MeshRepairAction(StrEnum):
    """One explicit repair that a kernel may be asked to apply."""

    REMOVE_DEGENERATE_FACES = "remove_degenerate_faces"
    """Drop triangles with zero area."""

    REMOVE_DUPLICATE_FACES = "remove_duplicate_faces"
    """Drop faces repeated or reversed relative to an earlier face."""

    MERGE_COINCIDENT_VERTICES = "merge_coincident_vertices"
    """Weld vertices with identical coordinates."""

    FIX_WINDING = "fix_winding"
    """Make neighbouring faces wind consistently."""

    FILL_HOLES = "fill_holes"
    """Close boundary loops with new faces."""


class MeshTransformRequest(ContractModel):
    """Apply ``transform`` to every vertex of ``mesh``."""

    mesh: Mesh3D = Field(description="The mesh to transform.")
    transform: Transform3D = Field(
        description="The affine transform. Its translation is in the mesh's unit. A negative determinant mirrors the mesh."
    )


class MeshBooleanRequest(ContractModel):
    """Combine two meshes with a Boolean operation. Both operands must use the same unit."""

    operation: MeshBooleanOperation = Field(description="Which Boolean operation to perform.")
    left: Mesh3D = Field(description="The first operand. For a difference, the mesh that is cut.")
    right: Mesh3D = Field(description="The second operand. For a difference, the mesh that cuts.")

    @model_validator(mode="after")
    def _require_same_unit(self) -> Self:
        if self.left.unit != self.right.unit:
            raise ValueError(
                f"Boolean operands must use the same unit, got {self.left.unit.value} and {self.right.unit.value}; "
                "units are never converted implicitly"
            )
        return self


class MeshSimplificationRequest(ContractModel):
    """Ask for fewer faces, by a face-count goal or by an error bound. Give exactly one."""

    mesh: Mesh3D = Field(description="The mesh to simplify.")
    target_face_count: int | None = Field(
        default=None,
        strict=True,
        ge=1,
        description="Goal for the number of faces. The result never has more faces than the input.",
    )
    max_error: float | None = Field(
        default=None,
        strict=True,
        gt=0,
        description="Largest allowed deviation from the input surface, in the mesh's unit. Must be positive.",
    )

    @model_validator(mode="after")
    def _require_exactly_one_goal(self) -> Self:
        if (self.target_face_count is None) == (self.max_error is None):
            raise ValueError("give exactly one of target_face_count and max_error")
        return self


class MeshRepairRequest(ContractModel):
    """Apply exactly these repair actions to ``mesh``, and nothing else."""

    mesh: Mesh3D = Field(description="The mesh to repair.")
    actions: tuple[MeshRepairAction, ...] = Field(
        description="The repairs to apply. At least one, with no repeats. Nothing is repaired that is not listed."
    )

    @field_validator("actions")
    @classmethod
    def _require_distinct_actions(cls, actions: tuple[MeshRepairAction, ...]) -> tuple[MeshRepairAction, ...]:
        if not actions:
            raise ValueError("actions must list at least one repair")
        if len(set(actions)) != len(actions):
            raise ValueError("actions must not repeat a repair")
        return actions


class MeshRepairResult(ContractModel):
    """The repaired mesh and which of the requested actions were applied."""

    mesh: Mesh3D = Field(description="The repaired mesh, in the same unit as the input.")
    applied_actions: tuple[MeshRepairAction, ...] = Field(
        description="The requested actions that were applied. A subset of the request's actions; may be empty."
    )

    @field_validator("applied_actions")
    @classmethod
    def _require_distinct_applied(cls, actions: tuple[MeshRepairAction, ...]) -> tuple[MeshRepairAction, ...]:
        if len(set(actions)) != len(actions):
            raise ValueError("applied_actions must not repeat a repair")
        return actions
