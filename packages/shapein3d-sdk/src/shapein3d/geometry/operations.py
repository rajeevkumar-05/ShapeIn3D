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
actions were applied, which can be a subset when an action had nothing to do, and,
when the kernel provides it, an exact index-level record of the changes
(``MeshRepairChanges``). M008-T04 added five actions, the ``tolerance`` and
``max_hole_boundary_edges`` parameters and the ``changes`` field, all optional or with
defaults, so requests and results written before still validate. It also narrowed
``remove_duplicate_faces`` to faces with the same winding; reversed duplicates have their
own action. A parameter given without the action that uses it, and two actions that undo
each other, are rejected rather than ignored.
"""

import math
from enum import StrEnum
from fractions import Fraction
from typing import Self

from pydantic import Field, field_validator, model_validator

from shapein3d.contracts import ContractModel, Transform3D
from shapein3d.geometry.integrity import TolerancePolicy
from shapein3d.geometry.mesh import Mesh3D

MAX_HOLE_BOUNDARY_EDGES = 1000
"""Largest boundary loop that a fill_holes request may ask to fill."""


class MeshBooleanOperation(StrEnum):
    """Which Boolean operation to perform on two solids."""

    UNION = "union"
    """Everything in either operand."""

    DIFFERENCE = "difference"
    """Everything in ``left`` that is not in ``right``."""

    INTERSECTION = "intersection"
    """Everything in both operands."""


class MeshRepairAction(StrEnum):
    """One explicit repair that a kernel may be asked to apply. The values are stable identifiers.

    The first five existed before M008-T03; the last five were added in M008-T04. See
    ``shapein3d.geometry.repair`` for what the SDK's own kernel does for each.
    """

    REMOVE_DEGENERATE_FACES = "remove_degenerate_faces"
    """Drop triangles with exactly zero area."""

    REMOVE_DUPLICATE_FACES = "remove_duplicate_faces"
    """Drop faces that repeat an earlier face with the same winding (any rotation of its indices).

    A face with the same vertices in the opposite order is a *reversed* duplicate and is handled by
    ``REMOVE_REVERSED_DUPLICATE_FACES``, because which of the two windings is intended is an assumption.
    """

    MERGE_COINCIDENT_VERTICES = "merge_coincident_vertices"
    """Weld vertices with identical coordinates."""

    FIX_WINDING = "fix_winding"
    """Make neighbouring faces wind consistently."""

    FILL_HOLES = "fill_holes"
    """Close boundary loops with new faces. Needs ``MeshRepairRequest.max_hole_boundary_edges``."""

    REMOVE_UNREFERENCED_VERTICES = "remove_unreferenced_vertices"
    """Drop vertices that no face uses (isolated vertices)."""

    REMOVE_REVERSED_DUPLICATE_FACES = "remove_reversed_duplicate_faces"
    """Drop faces that repeat an earlier face with the opposite winding. The earliest face is kept."""

    MERGE_NEAR_COINCIDENT_VERTICES = "merge_near_coincident_vertices"
    """Weld vertices within an explicit tolerance. Needs ``MeshRepairRequest.tolerance``."""

    SPLIT_NON_MANIFOLD_VERTICES = "split_non_manifold_vertices"
    """Give each fan of faces at a non-manifold vertex its own copy of the vertex."""

    ORIENT_OUTWARD = "orient_outward"
    """Flip closed components whose normals point the wrong way, judged by signed volume and nesting."""


_EXCLUSIVE_ACTIONS = (
    frozenset({MeshRepairAction.MERGE_COINCIDENT_VERTICES, MeshRepairAction.SPLIT_NON_MANIFOLD_VERTICES}),
    frozenset({MeshRepairAction.MERGE_NEAR_COINCIDENT_VERTICES, MeshRepairAction.SPLIT_NON_MANIFOLD_VERTICES}),
)
"""Pairs that undo each other: splitting creates coincident vertices that a weld would merge again."""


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
    tolerance: TolerancePolicy | None = Field(
        default=None,
        description=(
            "Required by, and only allowed with, merge_near_coincident_vertices: its coincident_vertex_ratio is the "
            "welding distance as a fraction of the largest side of the mesh's bounding box, as in analyze_integrity."
        ),
    )
    max_hole_boundary_edges: int | None = Field(
        default=None,
        strict=True,
        ge=3,
        le=MAX_HOLE_BOUNDARY_EDGES,
        description=(
            "Only allowed with fill_holes: fill boundary loops of at most this many edges. Longer loops are kept as "
            "intended open boundaries. None with fill_holes means 3, triangular holes only."
        ),
    )

    @field_validator("actions")
    @classmethod
    def _require_distinct_actions(cls, actions: tuple[MeshRepairAction, ...]) -> tuple[MeshRepairAction, ...]:
        if not actions:
            raise ValueError("actions must list at least one repair")
        if len(set(actions)) != len(actions):
            raise ValueError("actions must not repeat a repair")
        return actions

    @model_validator(mode="after")
    def _parameters_match_actions(self) -> Self:
        actions = set(self.actions)
        near = MeshRepairAction.MERGE_NEAR_COINCIDENT_VERTICES in actions
        if near and (self.tolerance is None or self.tolerance.coincident_vertex_ratio is None):
            raise ValueError("merge_near_coincident_vertices needs tolerance.coincident_vertex_ratio")
        if not near and self.tolerance is not None:
            raise ValueError("tolerance is only used by merge_near_coincident_vertices, which is not requested")
        if self.max_hole_boundary_edges is not None and MeshRepairAction.FILL_HOLES not in actions:
            raise ValueError("max_hole_boundary_edges is only used by fill_holes, which is not requested")
        for pair in _EXCLUSIVE_ACTIONS:
            if pair <= actions:
                first, second = sorted(pair)
                raise ValueError(f"{first.value} and {second.value} undo each other and cannot be requested together")
        return self


class RepairActionReport(ContractModel):
    """What one applied action changed, in counts. Indices are in ``MeshRepairChanges``."""

    action: MeshRepairAction = Field(description="The action.")
    vertices_merged: int = Field(default=0, strict=True, ge=0, description="Vertices welded into another vertex.")
    vertices_removed: int = Field(default=0, strict=True, ge=0, description="Vertices dropped because no face used them.")
    vertices_added: int = Field(default=0, strict=True, ge=0, description="Vertex copies created (always at an existing position).")
    faces_removed: int = Field(default=0, strict=True, ge=0, description="Faces dropped.")
    faces_added: int = Field(default=0, strict=True, ge=0, description="Faces created.")
    faces_flipped: int = Field(default=0, strict=True, ge=0, description="Faces whose winding was reversed.")
    faces_modified: int = Field(default=0, strict=True, ge=0, description="Faces that now refer to other vertex indices (welds and splits).")


class RepairSkipReason(StrEnum):
    """Why an applied action deliberately left part of the mesh alone. The values are stable identifiers."""

    HOLE_ABOVE_LIMIT = "hole_above_limit"
    """A boundary loop has more edges than ``max_hole_boundary_edges``, so it is treated as an intended open boundary."""

    OPEN_COMPONENT_NOT_ORIENTED = "open_component_not_oriented"
    """An open component has no inside, so its outward direction cannot be established and it was not flipped."""


class RepairSkip(ContractModel):
    """Part of the mesh that an action left alone on purpose, and how much of it."""

    action: MeshRepairAction = Field(description="The action that skipped it.")
    reason: RepairSkipReason = Field(description="Why.")
    count: int = Field(strict=True, ge=1, description="How many loops or components were left alone.")


class MeshRepairChanges(ContractModel):
    """An exact, index-level record of what a repair changed. Optional: a kernel may not provide one.

    Every index refers to the request's mesh (*input*) or the result's mesh (*output*), as named.
    ``run_mesh_repair`` audits the record against both meshes.
    """

    vertex_origin: tuple[int, ...] = Field(
        description="For each output vertex, the input vertex whose coordinates it has. Repeats mark split copies."
    )
    face_origin: tuple[int | None, ...] = Field(
        description="For each output face, the input face it came from, or None for a face the repair added."
    )
    flipped_faces: tuple[int, ...] = Field(
        default=(), description="Output faces whose winding is the reverse of their input face, in increasing order."
    )
    merged_vertices: tuple[tuple[int, int], ...] = Field(
        default=(), description="(input vertex, input vertex it was welded into), in increasing order of the first."
    )
    removed_vertices: tuple[int, ...] = Field(
        default=(), description="Input vertices dropped because no face used them, in increasing order."
    )
    removed_faces: tuple[int, ...] = Field(default=(), description="Input faces dropped, in increasing order.")
    actions: tuple[RepairActionReport, ...] = Field(default=(), description="Counts per applied action, in execution order.")
    skips: tuple[RepairSkip, ...] = Field(default=(), description="What applied actions deliberately left alone.")

    @property
    def added_faces(self) -> tuple[int, ...]:
        """Output faces the repair created."""
        return tuple(i for i, origin in enumerate(self.face_origin) if origin is None)

    @model_validator(mode="after")
    def _indices_are_distinct_and_sorted(self) -> Self:
        for name in ("flipped_faces", "removed_vertices", "removed_faces"):
            values = getattr(self, name)
            if list(values) != sorted(set(values)) or any(v < 0 for v in values):
                raise ValueError(f"{name} must be distinct non-negative indices in increasing order")
        sources = [a for a, _ in self.merged_vertices]
        if sources != sorted(set(sources)) or any(a < 0 or b < 0 or a == b for a, b in self.merged_vertices):
            raise ValueError("merged_vertices must be distinct pairs of different indices, sorted by the first")
        if any(v < 0 for v in self.vertex_origin) or any(f is not None and f < 0 for f in self.face_origin):
            raise ValueError("origins must be non-negative indices")
        kept = [f for f in self.face_origin if f is not None]
        if len(set(kept)) != len(kept) or set(kept) & set(self.removed_faces):
            raise ValueError("an input face can be kept once or removed, not both")
        if any(f >= len(self.face_origin) for f in self.flipped_faces):
            raise ValueError("flipped_faces must be output face indices")
        return self


class MeshRepairResult(ContractModel):
    """The repaired mesh and which of the requested actions were applied."""

    mesh: Mesh3D = Field(description="The repaired mesh, in the same unit as the input.")
    applied_actions: tuple[MeshRepairAction, ...] = Field(
        description="The requested actions that were applied. A subset of the request's actions; may be empty."
    )
    changes: MeshRepairChanges | None = Field(
        default=None,
        description="An exact record of the changes, when the kernel provides one (added in M008-T04; None before).",
    )

    @field_validator("applied_actions")
    @classmethod
    def _require_distinct_applied(cls, actions: tuple[MeshRepairAction, ...]) -> tuple[MeshRepairAction, ...]:
        if len(set(actions)) != len(actions):
            raise ValueError("applied_actions must not repeat a repair")
        return actions

    @model_validator(mode="after")
    def _changes_match_the_mesh(self) -> Self:
        if self.changes is not None:
            if len(self.changes.vertex_origin) != self.mesh.vertex_count or len(self.changes.face_origin) != self.mesh.face_count:
                raise ValueError("changes must have one origin per output vertex and per output face")
            reported = [report.action for report in self.changes.actions]
            if len(set(reported)) != len(reported) or set(reported) != set(self.applied_actions):
                raise ValueError("changes.actions must report each applied action exactly once")
        return self


REPAIR_EXECUTION_ORDER = (
    MeshRepairAction.MERGE_COINCIDENT_VERTICES,
    MeshRepairAction.MERGE_NEAR_COINCIDENT_VERTICES,
    MeshRepairAction.REMOVE_DEGENERATE_FACES,
    MeshRepairAction.REMOVE_DUPLICATE_FACES,
    MeshRepairAction.REMOVE_REVERSED_DUPLICATE_FACES,
    MeshRepairAction.SPLIT_NON_MANIFOLD_VERTICES,
    MeshRepairAction.FIX_WINDING,
    MeshRepairAction.FILL_HOLES,
    MeshRepairAction.ORIENT_OUTWARD,
    MeshRepairAction.REMOVE_UNREFERENCED_VERTICES,
)
"""The fixed order in which the SDK's repair kernel applies actions, whatever order the request lists.

Holes are filled after the winding is made consistent (a loop is filled against its boundary edges)
and before orientation, so that a shell closed by filling is oriented as a whole.
"""
