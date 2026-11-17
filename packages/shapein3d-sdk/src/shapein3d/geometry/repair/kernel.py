"""``DeterministicRepairKernel``: the SDK's own mesh repair kernel, in pure Python.

It implements ``MeshRepairKernel`` and declares exactly one capability, ``mesh_repair``. It needs
no optional dependency.

What it promises
----------------
- **Only the listed actions.** Each requested action is applied in the fixed order of
  ``REPAIR_EXECUTION_ORDER``, whatever order the request lists them in. An action that finds
  nothing to do is not reported as applied.
- **No coordinate is moved or invented.** Every output vertex has the exact coordinates of an
  input vertex, and hole filling adds faces between existing boundary vertices only.
- **All or nothing.** If any requested action cannot be carried out safely the kernel raises
  ``GeometryKernelError`` with the code and fixed hint of a ``RepairRefusal`` and returns nothing:
  ``ambiguous_operation`` when the input does not say what is intended, ``unsupported_operation``
  when the defect is outside what the kernel can repair, ``invalid_geometry_input`` when the
  coordinates are too extreme, ``resource_limit_exceeded`` when a limit is reached.
- **An exact record.** The result carries ``MeshRepairChanges``: the origin of every output vertex
  and face, the welded, removed and flipped elements, counts per action, and what an action left
  alone on purpose (``RepairSkip``).
- **Deterministic.** No randomness; ties are broken by index; the same request gives the same result.

The actions
-----------
``merge_coincident_vertices``, ``merge_near_coincident_vertices``
    Weld each group of vertices into its lowest-numbered member, which keeps its coordinates. A
    tolerance weld joins vertices at most ``coincident_vertex_ratio`` times the largest side of the
    bounding box apart (the same distance ``analyze_integrity`` uses for ``near_coincident_vertices``),
    and refuses when a group is wider than that distance (a chain). Both refuse a weld that would
    create a non-manifold edge or vertex, a weld that would collapse a face of positive area, and a
    weld that would collapse a zero-area face unless ``remove_degenerate_faces`` is also requested.
``remove_degenerate_faces``
    Drop faces of exactly zero area (exact test), including faces collapsed by a weld.
``remove_duplicate_faces``, ``remove_reversed_duplicate_faces``
    Drop later faces that repeat an earlier one with the same winding, or the opposite winding.
``split_non_manifold_vertices``
    At a vertex where several fans of faces meet, keep the vertex for the fan with the smallest
    face index and give each other fan a new copy at the same position.
``fix_winding``
    In each set of faces connected through edges shared by exactly two faces, flip the faces whose
    orientation covers the smaller area. Equal areas are ``winding_tie`` (ambiguous), unless the set
    is closed and ``orient_outward`` is also requested, which then decides; a non-orientable set is
    ``non_orientable`` (unsupported).
``orient_outward``
    Flip each closed, consistently wound set of faces whose signed volume has the wrong sign. The
    right sign alternates with nesting: positive for an outermost shell, negative for a cavity
    inside it, and so on. Nesting is decided by the winding numbers of up to three vertices of one
    shell with respect to another; an inconclusive value (shells that touch or cross) is
    ``nesting_unresolved``. Open sets have no outward direction and are left alone
    (``open_component_not_oriented``).
``fill_holes``
    Fill each boundary loop of at most ``max_hole_boundary_edges`` edges (3 when not given) with
    triangles between its own vertices: ear clipping in the plane of the loop's Newell normal. A loop
    that is not one simple cycle, does not project to a simple polygon, would repeat an existing edge
    or face, or would close a surface without volume is refused. Longer loops are kept as intended
    open boundaries (``hole_above_limit``).
``remove_unreferenced_vertices``
    Drop vertices that no face uses. Runs last, so it also drops vertices freed by earlier actions.

Non-manifold edges and self-intersections are not repaired by any action.

Limits
------
``max_vertices`` and ``max_faces`` bound the input. ``work_budget`` bounds the steps whose cost is
more than linear: tolerance-weld distance checks, hole simplicity and ear tests, and
winding-number evaluations, all counted together. Reaching either is ``resource_limit_exceeded``.
"""

from shapein3d.geometry.errors import GeometryKernelError
from shapein3d.geometry.kernel import KernelCapability, KernelInfo
from shapein3d.geometry.mesh import Mesh3D, TriangleFace
from shapein3d.geometry.operations import (
    REPAIR_EXECUTION_ORDER,
    MeshRepairAction,
    MeshRepairChanges,
    MeshRepairRequest,
    MeshRepairResult,
)
from shapein3d.geometry.repair import _work
from shapein3d.geometry.repair.policy import REFUSAL_CODES, REFUSAL_HINTS, RepairRefusal

KERNEL_ID = "shapein3d-repair"
KERNEL_VERSION = "1"
"""Version of the kernel's behaviour. It changes whenever the same request could give a different result."""

DEFAULT_MAX_VERTICES = 1_000_000
DEFAULT_MAX_FACES = 2_000_000
DEFAULT_WORK_BUDGET = 20_000_000
DEFAULT_MAX_HOLE_BOUNDARY_EDGES = 3

_A = MeshRepairAction


def refusal_error(reason: RepairRefusal) -> GeometryKernelError:
    """The error the kernel raises for ``reason``: its fixed code and hint."""
    return GeometryKernelError(REFUSAL_CODES[reason], hint=REFUSAL_HINTS[reason])


class DeterministicRepairKernel:
    """Repair meshes with deterministic, coordinate-preserving operations. See the module documentation.

    Args:
        max_vertices: Largest number of vertices accepted in the input.
        max_faces: Largest number of faces accepted in the input.
        work_budget: Most elementary steps of the operations that are more than linear.

    Raises:
        ValueError: If a limit is not a positive integer.
    """

    def __init__(
        self,
        *,
        max_vertices: int = DEFAULT_MAX_VERTICES,
        max_faces: int = DEFAULT_MAX_FACES,
        work_budget: int = DEFAULT_WORK_BUDGET,
    ) -> None:
        for name, value in (("max_vertices", max_vertices), ("max_faces", max_faces), ("work_budget", work_budget)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        self._max_vertices = max_vertices
        self._max_faces = max_faces
        self._work_budget = work_budget
        self._info = KernelInfo(kernel_id=KERNEL_ID, version=KERNEL_VERSION, capabilities=(KernelCapability.MESH_REPAIR,))

    @property
    def info(self) -> KernelInfo:
        """``shapein3d-repair``, the behaviour version and the single capability ``mesh_repair``."""
        return self._info

    def repair_mesh(self, request: MeshRepairRequest, /) -> MeshRepairResult:
        """Apply the requested actions to a copy of ``request.mesh``. See the module documentation.

        Raises:
            GeometryKernelError: With the code and hint of the ``RepairRefusal`` that stopped it.
            TypeError: If ``request`` is not a ``MeshRepairRequest``.
        """
        if not isinstance(request, MeshRepairRequest):
            raise TypeError(f"request must be a MeshRepairRequest, not {type(request).__name__}")
        mesh = request.mesh
        if mesh.vertex_count > self._max_vertices or mesh.face_count > self._max_faces:
            raise refusal_error(RepairRefusal.INPUT_TOO_LARGE)
        requested = frozenset(request.actions)
        work = _work.Work(mesh, requested, _work.Budget(self._work_budget))
        applied: list[MeshRepairAction] = []
        try:
            for action in REPAIR_EXECUTION_ORDER:
                if action in requested and self._run(work, action, request):
                    applied.append(action)
        except _work.Refusal as refusal:
            raise refusal_error(refusal.reason) from None
        return self._result(work, mesh, applied)

    @staticmethod
    def _run(work: _work.Work, action: MeshRepairAction, request: MeshRepairRequest) -> bool:
        if action is _A.MERGE_COINCIDENT_VERTICES:
            return work.merge_coincident()
        if action is _A.MERGE_NEAR_COINCIDENT_VERTICES:
            assert request.tolerance is not None and request.tolerance.coincident_vertex_ratio is not None
            return work.merge_near(request.tolerance.coincident_vertex_ratio)
        if action is _A.REMOVE_DEGENERATE_FACES:
            return work.remove_degenerate()
        if action is _A.REMOVE_DUPLICATE_FACES:
            return work.remove_duplicates(reversed_=False)
        if action is _A.REMOVE_REVERSED_DUPLICATE_FACES:
            return work.remove_duplicates(reversed_=True)
        if action is _A.SPLIT_NON_MANIFOLD_VERTICES:
            return work.split_non_manifold_vertices()
        if action is _A.FIX_WINDING:
            return work.fix_winding()
        if action is _A.ORIENT_OUTWARD:
            return work.orient_outward()
        if action is _A.FILL_HOLES:
            limit = request.max_hole_boundary_edges or DEFAULT_MAX_HOLE_BOUNDARY_EDGES
            return work.fill_holes(limit)
        return work.remove_unreferenced()  # REMOVE_UNREFERENCED_VERTICES

    @staticmethod
    def _result(work: _work.Work, mesh: Mesh3D, applied: list[MeshRepairAction]) -> MeshRepairResult:
        if not applied:
            return MeshRepairResult(
                mesh=mesh,
                applied_actions=(),
                changes=MeshRepairChanges(
                    vertex_origin=tuple(range(mesh.vertex_count)),
                    face_origin=tuple(range(mesh.face_count)),
                    skips=tuple(work.skips),
                ),
            )

        def final(v: int) -> int:
            while v in work.rep:
                v = work.rep[v]
            return v

        output = Mesh3D(
            vertices=tuple(work.source[o] for o in work.vorig),
            faces=tuple(TriangleFace(v0=a, v1=b, v2=c) for a, b, c in work.faces),
            unit=mesh.unit,
            coordinate_convention=mesh.coordinate_convention,
        )
        changes = MeshRepairChanges(
            vertex_origin=tuple(work.vorig),
            face_origin=tuple(work.forig),
            flipped_faces=tuple(i for i, flipped in enumerate(work.flipped) if flipped and work.forig[i] is not None),
            merged_vertices=tuple(sorted((v, final(v)) for v in work.rep)),
            removed_vertices=tuple(sorted(work.removed_vertices)),
            removed_faces=tuple(sorted(work.removed_faces)),
            actions=tuple(work.reports),
            skips=tuple(work.skips),
        )
        return MeshRepairResult(mesh=output, applied_actions=tuple(applied), changes=changes)
