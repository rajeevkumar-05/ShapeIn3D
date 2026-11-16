"""The first real geometry kernel: Trimesh and Manifold3D behind the SDK protocols.

``TrimeshManifoldKernel`` implements two of the protocols in ``shapein3d.geometry.kernel``
and declares exactly those two capabilities:

``mesh_transform`` (``MeshTransformKernel``)
    Applies the request's ``Transform3D`` to every vertex using Trimesh.
``mesh_boolean`` (``MeshBooleanKernel``)
    Union, difference and intersection of two closed meshes using Manifold3D.

It does **not** implement ``mesh_simplification`` or ``mesh_repair``: it declares neither,
so the guarded calls report ``unsupported_operation``. Manifold3D and Trimesh offer
related functions, but nothing here exposes or enables them, and nothing is simplified,
repaired, welded or reordered implicitly.

The engines come from the optional ``geometry-mesh`` extra and are imported when a kernel
is constructed, not when this module is imported. If they are missing,
``TrimeshManifoldKernel()`` raises ``GeometryKernelError`` with ``kernel_unavailable`` and
a hint that names the extra. No engine object appears in any public signature or result.

Units and coordinates
---------------------
Meshes keep their unit and the SDK convention (``shapein3d_rh_z_up_v1``). The engines have
neither, so the numbers are passed through unchanged: no scaling, no axis swap, no
handedness change. A Boolean needs both operands in the same unit (the request enforces
it) and the result has that unit, with volumes in cubic units of it.

Transform
---------
The matrix of the ``Transform3D`` is used as is (column vectors, translation in the last
column), so there is one transform convention in the SDK. Trimesh multiplies in float64,
so a coordinate can differ from ``Transform3D.transform_point`` (which rounds an exact
result once) by a few units in the last place. Faces keep their indices and their order.
A transform with a negative determinant mirrors the mesh, so every face is flipped
(``v1`` and ``v2`` swapped) to keep the normals pointing outward, as the protocol
requires; the kernel does this itself and does not depend on Trimesh's own behaviour.
An empty mesh is returned unchanged. A transform that would overflow a coordinate is
rejected as ``invalid_geometry_input``.

Boolean
-------
Before any engine call each non-empty operand is checked against the SDK's own
``mesh_boolean_operand`` readiness profile (``check_operation_readiness``), and a failure is
``invalid_geometry_input``. The operand must be: free of zero-area triangles and of
repeated or reversed duplicate faces; closed, edge-manifold and consistently wound by
vertex index, so a mesh with unwelded vertices is rejected rather than welded; and of
positive volume, which rejects an inside-out mesh. The volume is computed by the SDK
(``mesh_signed_volume``), not by an engine. Manifold3D must then also accept the operand
as an oriented 2-manifold. Unused vertices are allowed and are dropped from the result.
Nothing is repaired.

With ``check_self_intersection=True`` the operand must also be free of crossing and
overlapping triangles (exact analysis, see ``shapein3d.geometry.intersections``): such an
operand is ``invalid_geometry_input``, and an analysis that reaches its limits is
``resource_limit_exceeded``, never a pass. It is off by default because it costs far more
than the other checks.

Empty operands follow set arithmetic after the other operand has been checked:
``A union empty = A``, ``A difference empty = A``, ``empty difference A = empty``, and any
intersection with an empty mesh is empty.

The result is converted to a ``Mesh3D`` and checked before it is returned, so the
backend returning an object is not taken as success. The checks use the SDK's own
arithmetic, not the engine that produced the result: the ``mesh_boolean_result`` readiness
profile (no duplicate faces; closed, edge-manifold, consistently wound; positive volume,
unless the Boolean is legitimately empty, which a union never is), and the volume and
bounds relations that every Boolean satisfies (for example, an intersection is no larger
than either operand). The volume the SDK measures on the returned mesh must also agree with
the volume the engine reports for it (relative tolerance 1e-6). A violation is
``invalid_kernel_result``. These checks do not prove the result is the right solid.

Manifold3D guarantees a manifold result, but it cannot detect operands that overlap
themselves (a mesh made of two intersecting shells). Unless ``check_self_intersection``
is on, such input is accepted and gives an unspecified result, which the checks above may
or may not catch.

Resource limits
---------------
``max_vertices`` and ``max_faces`` bound the size of every mesh before conversion, and of
the engine's result before it is converted back. A larger mesh is
``resource_limit_exceeded``. ``integrity_limits`` bounds the self-intersection analysis.
``MemoryError`` and ``TimeoutError`` from an engine are mapped by the guarded calls. Engines
run in the calling process and thread, so a crash in native code cannot be contained here;
see the ADR for process isolation.
"""

import math
from fractions import Fraction
from typing import Any

from shapein3d.geometry.adapters import _conversions
from shapein3d.geometry.adapters._engines import Engines, engine_versions, load_engines
from shapein3d.geometry.errors import GeometryKernelError, GeometryKernelErrorCode
from shapein3d.geometry.integrity import ReadinessProfile, ReadinessStatus, check_operation_readiness
from shapein3d.geometry.intersections import IndeterminateReason, IntegrityLimits
from shapein3d.geometry.kernel import KernelCapability, KernelInfo
from shapein3d.geometry.measure import common_exponent, scaled_signed_volume
from shapein3d.geometry.mesh import Mesh3D
from shapein3d.geometry.operations import MeshBooleanOperation, MeshBooleanRequest, MeshTransformRequest

DEFAULT_MAX_VERTICES = 2_000_000
DEFAULT_MAX_FACES = 4_000_000
KERNEL_ID = "trimesh-manifold3d"

_Code = GeometryKernelErrorCode
_RELATIVE_TOLERANCE = 1e-9
_ENGINE_VOLUME_TOLERANCE = 1e-6


def _error(code: GeometryKernelErrorCode) -> GeometryKernelError:
    return GeometryKernelError(code)


def _has_negative_determinant(matrix: tuple[tuple[float, ...], ...]) -> bool:
    (a, b, c, _), (d, e, f, _), (g, h, i, _), _ = ((Fraction(x) for x in row) for row in matrix)
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g) < 0


class TrimeshManifoldKernel:
    """A geometry kernel that transforms and combines meshes with Trimesh and Manifold3D.

    See the module documentation for what it supports, how it treats units and invalid
    input, and what it deliberately does not do.

    Args:
        max_vertices: Largest number of vertices accepted in any one mesh.
        max_faces: Largest number of faces accepted in any one mesh.
        check_self_intersection: Also reject Boolean operands whose triangles cross or overlap
            (exact, much slower). Off by default.
        integrity_limits: Limits for that analysis. The default is ``IntegrityLimits()``.

    Raises:
        GeometryKernelError: ``kernel_unavailable`` if the optional dependencies are not
            installed (the hint names the ``geometry-mesh`` extra).
        ValueError: If a limit is not a positive integer.
        TypeError: If ``check_self_intersection`` is not a bool or ``integrity_limits`` is not an
            ``IntegrityLimits``.
    """

    def __init__(
        self,
        *,
        max_vertices: int = DEFAULT_MAX_VERTICES,
        max_faces: int = DEFAULT_MAX_FACES,
        check_self_intersection: bool = False,
        integrity_limits: IntegrityLimits | None = None,
    ) -> None:
        for name, value in (("max_vertices", max_vertices), ("max_faces", max_faces)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if not isinstance(check_self_intersection, bool):
            raise TypeError("check_self_intersection must be a bool")
        if integrity_limits is not None and not isinstance(integrity_limits, IntegrityLimits):
            raise TypeError("integrity_limits must be an IntegrityLimits or None")
        self._max_vertices = max_vertices
        self._max_faces = max_faces
        self._check_self_intersection = check_self_intersection
        self._integrity_limits = integrity_limits
        self._engines: Engines = load_engines()
        versions = engine_versions()
        self._info = KernelInfo(
            kernel_id=KERNEL_ID,
            version=f"trimesh {versions['trimesh']}; manifold3d {versions['manifold3d']}",
            capabilities=(KernelCapability.MESH_TRANSFORM, KernelCapability.MESH_BOOLEAN),
        )

    @property
    def info(self) -> KernelInfo:
        """The kernel's identity: ``trimesh-manifold3d``, the engine versions and its two capabilities."""
        return self._info

    # -- transform -----------------------------------------------------------------

    def transform_mesh(self, request: MeshTransformRequest, /) -> Mesh3D:
        """Apply the transform to every vertex. See the module documentation."""
        mesh = request.mesh
        self._check_limits(mesh)
        if mesh.is_empty:
            return mesh
        np = self._engines.numpy
        triangle_mesh = _conversions.to_trimesh(mesh, self._engines)
        with np.errstate(all="ignore"):
            triangle_mesh.apply_transform(np.array(request.transform.matrix, dtype=np.float64))
            vertices = np.array(triangle_mesh.vertices, dtype=np.float64)
        if not np.isfinite(vertices).all():
            raise _error(_Code.INVALID_GEOMETRY_INPUT)
        # Faces come from the SDK mesh, not from Trimesh: indices and order are preserved, and a
        # mirroring transform flips the winding explicitly.
        _, faces = _conversions.mesh_to_arrays(mesh, np)
        if _has_negative_determinant(request.transform.matrix):
            faces = faces[:, [0, 2, 1]]
        return self._build(vertices, faces, mesh.unit)

    # -- Boolean -------------------------------------------------------------------

    def boolean_mesh(self, request: MeshBooleanRequest, /) -> Mesh3D:
        """Combine two closed meshes. See the module documentation."""
        left, right, operation = request.left, request.right, request.operation
        self._check_limits(left, right)
        left_solid = None if left.is_empty else self._solid(left)
        right_solid = None if right.is_empty else self._solid(right)

        if left_solid is None or right_solid is None:
            return self._with_an_empty_operand(left, right, operation)

        manifold3d = self._engines.manifold3d
        if operation == MeshBooleanOperation.UNION:
            combined = left_solid + right_solid
        elif operation == MeshBooleanOperation.DIFFERENCE:
            combined = left_solid - right_solid
        else:
            combined = left_solid ^ right_solid
        status = combined.status()
        if status != manifold3d.Error.NoError:
            if status == manifold3d.Error.ResultTooLarge:
                raise _error(_Code.RESOURCE_LIMIT_EXCEEDED)
            raise _error(_Code.KERNEL_EXECUTION_FAILED)

        result = self._to_mesh(combined, left)
        self._check_result(result, left, right, operation, combined)
        return result

    # -- helpers -------------------------------------------------------------------

    def _check_limits(self, *meshes: Mesh3D) -> None:
        for mesh in meshes:
            if mesh.vertex_count > self._max_vertices or mesh.face_count > self._max_faces:
                raise _error(_Code.RESOURCE_LIMIT_EXCEEDED)

    def _build(self, vertices: Any, faces: Any, unit: Any) -> Mesh3D:
        try:
            return _conversions.arrays_to_mesh(vertices, faces, unit, self._engines.numpy)
        except ValueError as exc:  # includes pydantic.ValidationError
            raise _error(_Code.INVALID_KERNEL_RESULT) from exc

    def _solid(self, mesh: Mesh3D) -> Any:
        """Check a non-empty operand and return it as a Manifold3D solid."""
        readiness = check_operation_readiness(
            mesh,
            ReadinessProfile.MESH_BOOLEAN_OPERAND,
            check_self_intersection=self._check_self_intersection,
            limits=self._integrity_limits,
        )
        if readiness.status == ReadinessStatus.NOT_READY:
            raise _error(_Code.INVALID_GEOMETRY_INPUT)
        if readiness.status == ReadinessStatus.INDETERMINATE:
            out_of_range = all(r.reason == IndeterminateReason.NUMERIC_RANGE for r in readiness.unverified)
            raise _error(_Code.INVALID_GEOMETRY_INPUT if out_of_range else _Code.RESOURCE_LIMIT_EXCEEDED)
        np, manifold3d = self._engines.numpy, self._engines.manifold3d
        vertices, faces = _conversions.mesh_to_arrays(mesh, np)
        solid = manifold3d.Manifold(
            manifold3d.Mesh64(vert_properties=vertices, tri_verts=faces.astype(np.uint64))
        )
        if solid.status() != manifold3d.Error.NoError or solid.is_empty():
            raise _error(_Code.INVALID_GEOMETRY_INPUT)
        return solid

    def _with_an_empty_operand(self, left: Mesh3D, right: Mesh3D, operation: MeshBooleanOperation) -> Mesh3D:
        empty = left if left.is_empty else Mesh3D(
            vertices=(), unit=left.unit, coordinate_convention=left.coordinate_convention
        )
        if operation == MeshBooleanOperation.INTERSECTION:
            return empty
        if operation == MeshBooleanOperation.DIFFERENCE:
            return left  # empty minus anything is empty; anything minus empty is itself
        return right if left.is_empty else left  # union

    def _to_mesh(self, solid: Any, reference: Mesh3D) -> Mesh3D:
        np = self._engines.numpy
        if solid.is_empty():
            return Mesh3D(vertices=(), unit=reference.unit, coordinate_convention=reference.coordinate_convention)
        out = solid.to_mesh64()
        vertices = np.asarray(out.vert_properties, dtype=np.float64)
        if vertices.ndim != 2 or vertices.shape[1] < 3:
            raise _error(_Code.INVALID_KERNEL_RESULT)
        faces = np.asarray(out.tri_verts, dtype=np.int64)
        if len(vertices) > self._max_vertices or len(faces) > self._max_faces:
            raise _error(_Code.RESOURCE_LIMIT_EXCEEDED)
        return self._build(vertices[:, :3], faces, reference.unit)

    def _check_result(
        self,
        result: Mesh3D,
        left: Mesh3D,
        right: Mesh3D,
        operation: MeshBooleanOperation,
        combined: Any,
    ) -> None:
        """Check what every Boolean result must satisfy. Raises ``invalid_kernel_result`` on a violation.

        The checks use the SDK's own topology, volume and bounds code. The one engine value
        that is read, the volume Manifold3D reports for its own result, is only compared with
        the SDK's measurement of the mesh it returned.
        """
        if result.is_empty:
            if operation == MeshBooleanOperation.UNION:
                raise _error(_Code.INVALID_KERNEL_RESULT)  # the union of two solids is never empty
            return
        readiness = check_operation_readiness(result, ReadinessProfile.MESH_BOOLEAN_RESULT, check_self_intersection=False)
        if readiness.status != ReadinessStatus.READY:
            raise _error(_Code.INVALID_KERNEL_RESULT)
        exponent = common_exponent(left, right, result)
        left_volume = scaled_signed_volume(left, exponent)
        right_volume = scaled_signed_volume(right, exponent)
        volume = scaled_signed_volume(result, exponent)
        scale = max(left_volume, right_volume)
        tolerance = _RELATIVE_TOLERANCE * scale
        if not volume > 0:
            raise _error(_Code.INVALID_KERNEL_RESULT)
        if operation == MeshBooleanOperation.UNION:
            volume_ok = max(left_volume, right_volume) - tolerance <= volume <= left_volume + right_volume + tolerance
        elif operation == MeshBooleanOperation.DIFFERENCE:
            volume_ok = volume <= left_volume + tolerance
        else:
            volume_ok = volume <= min(left_volume, right_volume) + tolerance
        if not volume_ok:
            raise _error(_Code.INVALID_KERNEL_RESULT)
        if not self._bounds_ok(result, left, right, operation):
            raise _error(_Code.INVALID_KERNEL_RESULT)
        if not self._engine_volume_agrees(volume, exponent, combined):
            raise _error(_Code.INVALID_KERNEL_RESULT)

    @staticmethod
    def _engine_volume_agrees(volume: float, exponent: int, combined: Any) -> bool:
        """Whether the engine's own volume for its result matches the SDK's measurement of the returned mesh."""
        try:
            sdk = math.ldexp(volume, 3 * exponent)
            reported = float(combined.volume())
        except OverflowError:
            return True  # the true volume is not representable, so there is nothing to compare
        if not math.isfinite(reported):
            return False
        return abs(sdk - reported) <= _ENGINE_VOLUME_TOLERANCE * max(abs(sdk), abs(reported))

    @staticmethod
    def _bounds_ok(result: Mesh3D, left: Mesh3D, right: Mesh3D, operation: MeshBooleanOperation) -> bool:
        box, a, b = result.bounds, left.bounds, right.bounds
        assert box is not None and a is not None and b is not None
        extent = max(
            abs(v) for corner in (a.min_corner, a.max_corner, b.min_corner, b.max_corner) for v in corner.to_tuple()
        )
        slack = _RELATIVE_TOLERANCE * max(extent, 1.0)
        if operation == MeshBooleanOperation.UNION:
            limit_low = tuple(min(p, q) for p, q in zip(a.min_corner.to_tuple(), b.min_corner.to_tuple(), strict=True))
            limit_high = tuple(max(p, q) for p, q in zip(a.max_corner.to_tuple(), b.max_corner.to_tuple(), strict=True))
        elif operation == MeshBooleanOperation.DIFFERENCE:
            limit_low, limit_high = a.min_corner.to_tuple(), a.max_corner.to_tuple()
        else:
            limit_low = tuple(max(p, q) for p, q in zip(a.min_corner.to_tuple(), b.min_corner.to_tuple(), strict=True))
            limit_high = tuple(min(p, q) for p, q in zip(a.max_corner.to_tuple(), b.max_corner.to_tuple(), strict=True))
        low, high = box.min_corner.to_tuple(), box.max_corner.to_tuple()
        return all(
            lo - slack <= r_lo and r_hi <= hi + slack
            for lo, hi, r_lo, r_hi in zip(limit_low, limit_high, low, high, strict=True)
        )
