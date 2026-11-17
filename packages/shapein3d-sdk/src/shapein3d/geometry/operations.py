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

``MeshSimplificationRequest``: reduce the number of faces. Give exactly one goal:
``target_face_count`` (an upper goal), ``target_reduction_ratio`` (the fraction
of faces to remove, resolved to a face count by ``resolved_target_face_count``) or
``max_error`` (the largest allowed deviation from the input, in the mesh's unit).
The result never has more faces than the input. Simplification is lossy by
definition. The optional controls (``algorithm``, ``preserve_boundary``,
``feature_angle_degrees``, ``preserve_topology``) are requirements, not hints: a
kernel that cannot honour one must reject the request, never ignore it. They were
added in M008-T03 with defaults, so a request written before them still validates.

``MeshRepairRequest``: apply exactly the listed repair actions, nothing else.
Repair is never implied by another operation. ``MeshRepairResult`` reports which
actions were applied, which can be a subset when an action had nothing to do.
"""

import math
from enum import StrEnum
from fractions import Fraction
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


class SimplificationAlgorithm(StrEnum):
    """Which simplification algorithm a request asks for. The values are stable identifiers."""

    QUADRIC_EDGE_COLLAPSE = "quadric_edge_collapse"
    """Edge collapse ordered by the quadric error metric (Garland and Heckbert, 1997)."""


class MeshSimplificationRequest(ContractModel):
    """Ask for fewer faces, by a face-count goal, a reduction ratio or an error bound. Give exactly one.

    Every other field is a requirement the kernel must honour or reject with
    ``unsupported_operation``; none of them is a hint that may be ignored.
    """

    mesh: Mesh3D = Field(description="The mesh to simplify.")
    target_face_count: int | None = Field(
        default=None,
        strict=True,
        ge=1,
        description=(
            "Goal for the number of faces. The result never has more faces than the input. A goal at or above the "
            "input's face count asks for no reduction."
        ),
    )
    target_reduction_ratio: float | None = Field(
        default=None,
        strict=True,
        gt=0,
        lt=1,
        description=(
            "Goal as the fraction of the input's faces to remove, strictly between 0 and 1. It is resolved to a face "
            "count by resolved_target_face_count()."
        ),
    )
    max_error: float | None = Field(
        default=None,
        strict=True,
        gt=0,
        description="Largest allowed deviation from the input surface, in the mesh's unit. Must be positive.",
    )
    algorithm: SimplificationAlgorithm = Field(
        default=SimplificationAlgorithm.QUADRIC_EDGE_COLLAPSE,
        description="The algorithm to use. A kernel that does not implement it rejects the request.",
    )
    preserve_boundary: bool = Field(
        default=False,
        strict=True,
        description=(
            "Keep every boundary vertex at its exact coordinates and every boundary edge. False lets the kernel "
            "simplify the boundary, which it should still follow closely."
        ),
    )
    feature_angle_degrees: float | None = Field(
        default=None,
        strict=True,
        gt=0,
        lt=180,
        description=(
            "Preserve feature edges: interior edges whose two faces' normals differ by more than this angle. Their "
            "vertices keep their exact coordinates and the edges are kept. None: no feature preservation."
        ),
    )
    preserve_topology: bool = Field(
        default=True,
        strict=True,
        description=(
            "Keep the connected components, the Euler characteristic, the boundary loops, edge-manifoldness and "
            "orientation consistency of the input. False permits, but does not require, topological changes."
        ),
    )

    @model_validator(mode="after")
    def _require_exactly_one_goal(self) -> Self:
        goals = (self.target_face_count, self.target_reduction_ratio, self.max_error)
        if sum(goal is not None for goal in goals) != 1:
            raise ValueError("give exactly one of target_face_count, target_reduction_ratio and max_error")
        return self

    def resolved_target_face_count(self) -> int | None:
        """The face-count goal, or None for an error-bound request.

        A ``target_reduction_ratio`` ``r`` on a mesh of ``F`` faces resolves to
        ``F - floor(F * r)``, computed exactly from the stored float, so it never removes more than the
        fraction asked for and is at least 1 for a mesh with faces. A ``target_face_count`` is returned as
        given.
        """
        if self.target_face_count is not None:
            return self.target_face_count
        if self.target_reduction_ratio is not None:
            faces = self.mesh.face_count
            return faces - math.floor(faces * Fraction(self.target_reduction_ratio))
        return None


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
