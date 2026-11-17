"""``QuadricSimplificationKernel``: the SDK's own mesh simplification kernel, in pure Python.

It implements ``MeshSimplificationKernel`` and declares exactly one capability,
``mesh_simplification``. It needs no optional dependency: it uses only the standard library and
the SDK's own geometry code, so it works in the base installation.

Algorithm
---------
``quadric_edge_collapse`` (the only value of ``SimplificationAlgorithm``): Garland and Heckbert's
quadric error metric with area-weighted plane quadrics, constrained so that every collapse keeps
the mesh edge-manifold and consistently wound, keeps its components, Euler characteristic and
boundary loops, flips no normal and creates no sliver. ``shapein3d.geometry.simplification._qem``
documents every rule. The kernel was chosen over native engines after measuring them; the reasons
are in the README section "Mesh simplification".

Input
-----
The mesh must meet the ``mesh_simplification_input`` readiness profile (no zero-area triangle, no
duplicate face, edge-manifold, consistent orientation), otherwise ``invalid_geometry_input``.
Open surfaces, several components, unreferenced vertices and self-intersecting meshes are
accepted. Vertices where several fans of faces meet are never moved. Vertices at the same
coordinates are not welded: a seam of unwelded vertices is a boundary to this kernel. Nothing is
repaired.

Goals
-----
- ``target_face_count`` and ``target_reduction_ratio`` are upper goals. Each collapse removes one
  face (on a boundary edge) or two, so the result has the goal's face count or one fewer when the
  constraints allow it, and more faces when the constraints stop the collapses first (a
  tetrahedron, for example, cannot be simplified at all). A goal at or above the input's face
  count returns the input unchanged.
- ``max_error`` collapses every edge whose collapse error stays within a proxy bound. The
  collapse error is the area-weighted root mean square distance of the new vertex to the planes
  of the original faces it represents. It is a proxy, not a bound: measured on spheres and rough
  surfaces, the sampled Hausdorff distance came out at 1.2 to 2.2 times the proxy. The kernel
  therefore starts with a proxy of ``ERROR_PROXY_START * max_error``, measures the result with
  ``measure_surface_deviation`` (``ERROR_CHECK_SAMPLES`` samples), and accepts it only when the
  sampled Hausdorff estimate is at most ``ERROR_MARGIN * max_error``; otherwise it shrinks the
  proxy and retries, at most ``ERROR_ATTEMPTS`` times, and returns the input unchanged if no
  attempt qualifies. The measurement is sampled, so this is strong evidence, not a guarantee;
  ``run_mesh_simplification`` measures again with its own samples.

Controls
--------
``preserve_boundary``, ``feature_angle_degrees`` and ``preserve_topology`` are all honoured.
Boundary and feature vertices are locked: they keep their exact input coordinates and are never
removed, so every boundary or feature edge survives. Topology is always preserved, so
``preserve_topology=False`` permits nothing more.

Output
------
A new ``Mesh3D`` in the input's unit: the surviving vertices in input order (unmoved vertices
bit for bit, including unreferenced ones) and the surviving faces in input order with their
winding. The same request always gives the same mesh. Self-intersection is not prevented; ask
``run_mesh_simplification`` to check it.

Limits
------
``max_vertices`` and ``max_faces`` bound the input (``resource_limit_exceeded``).
``work_budget_per_face`` bounds the heap operations at that many per input face; the loop is
``O(n log n)`` and normally needs far fewer. Memory is roughly 1 to 2 KiB per input face, all
in Python objects. The kernel runs in the calling thread and has no time limit of its own.
"""

from collections.abc import Callable

from shapein3d.geometry.errors import GeometryKernelError, GeometryKernelErrorCode
from shapein3d.geometry.integrity import ReadinessProfile, ReadinessStatus, check_operation_readiness, non_manifold_vertices
from shapein3d.geometry.kernel import KernelCapability, KernelInfo
from shapein3d.geometry.mesh import Mesh3D, MeshVertex, TriangleFace
from shapein3d.geometry.operations import MeshSimplificationRequest, SimplificationAlgorithm
from shapein3d.geometry.simplification import _qem
from shapein3d.geometry.simplification.deviation import measure_surface_deviation
from shapein3d.geometry.simplification.quality import feature_edges

KERNEL_ID = "shapein3d-quadric"
KERNEL_VERSION = "1"
"""Version of the algorithm's behaviour. It changes whenever the same request could give a different mesh."""

DEFAULT_MAX_VERTICES = 500_000
DEFAULT_MAX_FACES = 1_000_000
DEFAULT_WORK_BUDGET_PER_FACE = 64

SUPPORTED_ALGORITHMS = frozenset({SimplificationAlgorithm.QUADRIC_EDGE_COLLAPSE})

ERROR_PROXY_START = 0.5
"""First collapse error bound, as a fraction of ``max_error`` (the proxy undershoots the measured deviation)."""
ERROR_MARGIN = 0.8
"""A ``max_error`` result is accepted when its measured deviation is at most this fraction of the bound."""
ERROR_ATTEMPTS = 5
"""Most simplify-and-measure attempts for a ``max_error`` request."""
ERROR_CHECK_SAMPLES = 8192
"""Area samples per direction of the kernel's own deviation check."""

_Code = GeometryKernelErrorCode


class QuadricSimplificationKernel:
    """Simplify meshes with constrained quadric edge collapse. See the module documentation.

    Args:
        max_vertices: Largest number of vertices accepted in the input.
        max_faces: Largest number of faces accepted in the input.
        work_budget_per_face: Most heap operations per input face before the run is abandoned with
            ``resource_limit_exceeded``.

    Raises:
        ValueError: If a limit is not a positive integer.
    """

    def __init__(
        self,
        *,
        max_vertices: int = DEFAULT_MAX_VERTICES,
        max_faces: int = DEFAULT_MAX_FACES,
        work_budget_per_face: int = DEFAULT_WORK_BUDGET_PER_FACE,
    ) -> None:
        for name, value in (
            ("max_vertices", max_vertices),
            ("max_faces", max_faces),
            ("work_budget_per_face", work_budget_per_face),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        self._max_vertices = max_vertices
        self._max_faces = max_faces
        self._work_budget_per_face = work_budget_per_face
        self._info = KernelInfo(
            kernel_id=KERNEL_ID, version=KERNEL_VERSION, capabilities=(KernelCapability.MESH_SIMPLIFICATION,)
        )

    @property
    def info(self) -> KernelInfo:
        """``shapein3d-quadric``, the algorithm version and the single capability ``mesh_simplification``."""
        return self._info

    def simplify_mesh(self, request: MeshSimplificationRequest, /) -> Mesh3D:
        """Return a simplified copy of ``request.mesh``. See the module documentation.

        Raises:
            GeometryKernelError: ``unsupported_operation`` for an algorithm it does not implement,
                ``resource_limit_exceeded`` for an input above the limits or a run above the work budget,
                ``invalid_geometry_input`` for an input that is not ready, ``invalid_kernel_result`` if
                the output could not be built.
            TypeError: If ``request`` is not a ``MeshSimplificationRequest``.
        """
        if not isinstance(request, MeshSimplificationRequest):
            raise TypeError(f"request must be a MeshSimplificationRequest, not {type(request).__name__}")
        if request.algorithm not in SUPPORTED_ALGORITHMS:
            raise GeometryKernelError(_Code.UNSUPPORTED_OPERATION)
        mesh = request.mesh
        if mesh.vertex_count > self._max_vertices or mesh.face_count > self._max_faces:
            raise GeometryKernelError(_Code.RESOURCE_LIMIT_EXCEEDED)
        readiness = check_operation_readiness(mesh, ReadinessProfile.MESH_SIMPLIFICATION_INPUT)
        if readiness.status != ReadinessStatus.READY:
            raise GeometryKernelError(_Code.INVALID_GEOMETRY_INPUT)
        target = request.resolved_target_face_count()
        if mesh.face_count == 0 or (target is not None and target >= mesh.face_count):
            return mesh

        features: set[int] = set()
        if request.feature_angle_degrees is not None:
            for s, t in feature_edges(mesh, request.feature_angle_degrees):
                features.update((s, t))
        points = [v.to_tuple() for v in mesh.vertices]
        faces = [f.indices for f in mesh.faces]
        frozen = set(non_manifold_vertices(mesh))

        def run(proxy: float | None) -> Mesh3D:
            options = _qem.QemOptions(
                target_faces=target,
                max_error=proxy,
                preserve_boundary=request.preserve_boundary,
                max_steps=self._work_budget_per_face * mesh.face_count + 1024,
            )
            try:
                outcome = _qem.simplify(points, faces, frozen, features, options)
            except _qem.WorkBudgetExceeded:
                raise GeometryKernelError(_Code.RESOURCE_LIMIT_EXCEEDED) from None
            if outcome.collapses == 0:
                return mesh
            try:
                return Mesh3D(
                    vertices=tuple(MeshVertex(x=x, y=y, z=z) for x, y, z in outcome.vertices),
                    faces=tuple(TriangleFace(v0=a, v1=b, v2=c) for a, b, c in outcome.faces),
                    unit=mesh.unit,
                    coordinate_convention=mesh.coordinate_convention,
                )
            except ValueError as exc:  # includes pydantic.ValidationError, e.g. a coordinate that overflowed
                raise GeometryKernelError(_Code.INVALID_KERNEL_RESULT) from exc

        if request.max_error is None:
            return run(None)
        return self._within_error(mesh, request.max_error, run)

    def _within_error(self, mesh: Mesh3D, max_error: float, run: Callable[[float | None], Mesh3D]) -> Mesh3D:
        """Simplify with a shrinking proxy until the measured deviation is within the margin of ``max_error``.

        Returns the input unchanged when no attempt is within the bound, which meets it trivially.
        """
        proxy = ERROR_PROXY_START * max_error
        for _ in range(ERROR_ATTEMPTS):
            candidate = run(proxy)
            if candidate is mesh:
                return mesh
            deviation = measure_surface_deviation(
                mesh,
                candidate,
                surface_samples=ERROR_CHECK_SAMPLES,
            )
            if not deviation.is_complete or deviation.hausdorff_estimate is None:
                raise GeometryKernelError(_Code.RESOURCE_LIMIT_EXCEEDED)
            if deviation.hausdorff_estimate <= ERROR_MARGIN * max_error:
                return candidate
            proxy *= min(0.5, ERROR_MARGIN * max_error / deviation.hausdorff_estimate)
        return mesh
