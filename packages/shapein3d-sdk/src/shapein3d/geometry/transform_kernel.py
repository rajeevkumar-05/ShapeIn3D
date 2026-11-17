"""The built-in mesh transform kernel: pure Python, no optional engine.

``DeterministicTransformKernel`` implements ``MeshTransformKernel`` and declares exactly
``mesh_transform``. It applies the request's ``Transform3D`` to every vertex with the SDK's matrix
convention (column vectors, translation in the last column, see ``shapein3d.contracts.spatial``), so an
application needs no Trimesh to translate, rotate or scale a mesh.

Each coordinate is ``m[r][0] * x + m[r][1] * y + m[r][2] * z + m[r][3]`` evaluated left to right in
float64, so the result is deterministic and a pure translation rounds once. Faces keep their indices
and order. A transform with a negative determinant (decided exactly) mirrors the mesh, so every face is
flipped (``v1`` and ``v2`` swapped) to keep the normals pointing outward. An empty mesh is returned
unchanged. A transform that would make a coordinate infinite or NaN is rejected as
``invalid_geometry_input``. Nothing is repaired, welded or reordered.
"""

import math

from shapein3d.contracts._exact import determinant_3x3
from shapein3d.contracts import Vector3D
from shapein3d.geometry.errors import GeometryKernelError, GeometryKernelErrorCode
from shapein3d.geometry.kernel import KernelCapability, KernelInfo
from shapein3d.geometry.mesh import Mesh3D, TriangleFace
from shapein3d.geometry.operations import MeshTransformRequest

KERNEL_ID = "builtin-transform"
KERNEL_VERSION = "1"


class DeterministicTransformKernel:
    """The SDK's dependency-free ``mesh_transform`` kernel. See the module documentation."""

    _INFO = KernelInfo(kernel_id=KERNEL_ID, version=KERNEL_VERSION, capabilities=(KernelCapability.MESH_TRANSFORM,))

    @property
    def info(self) -> KernelInfo:
        """``builtin-transform``, version ``1`` and the one capability ``mesh_transform``."""
        return self._INFO

    def transform_mesh(self, request: MeshTransformRequest, /) -> Mesh3D:
        """Apply the transform to every vertex. See the module documentation."""
        mesh = request.mesh
        if mesh.is_empty:
            return mesh
        m = request.transform.matrix
        (a, b, c, tx), (d, e, f, ty), (g, h, i, tz) = m[0], m[1], m[2]
        vertices = []
        for v in mesh.vertices:
            x, y, z = a * v.x + b * v.y + c * v.z + tx, d * v.x + e * v.y + f * v.z + ty, g * v.x + h * v.y + i * v.z + tz
            if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
                raise GeometryKernelError(GeometryKernelErrorCode.INVALID_GEOMETRY_INPUT)
            vertices.append(Vector3D(x=x + 0.0, y=y + 0.0, z=z + 0.0))
        mirrors = determinant_3x3([row[:3] for row in m[:3]]) < 0
        faces: tuple[TriangleFace, ...] = tuple(face.flipped() for face in mesh.faces) if mirrors else mesh.faces
        return Mesh3D(vertices=tuple(vertices), faces=faces, unit=mesh.unit, coordinate_convention=mesh.coordinate_convention)
