"""Conversion between ``Mesh3D`` and the engines' array and Trimesh representations.

These helpers are private to the adapters. They are the only place where SDK data
crosses into engine types, and no engine object leaves the adapters.

Rules
-----
- **No change of geometry.** Conversion copies vertices and faces exactly. It does not
  weld, remove, reorder, flip or repair anything, and Trimesh is always built with
  ``process=False`` and ``validate=False`` so that it does not either.
- **No unit conversion and no axis change.** Engines have no unit and no convention.
  A mesh in millimetres stays numerically the same, and the caller supplies the unit
  when converting back. The coordinate convention is the SDK's
  (``shapein3d_rh_z_up_v1``); Trimesh and Manifold3D do not interpret the axes, so no
  swap or flip is applied or needed.
- **Precision.** Coordinates are float64 in both directions, the same as ``Mesh3D``, so a
  round trip reproduces every coordinate exactly. Manifold3D is used through its
  double-precision ``Mesh64``, never through the float32 ``Mesh``.
- **Independence.** The arrays are fresh copies, never views of SDK data, and the
  ``Mesh3D`` built from an engine is made of new Python floats and ints. Changing an
  engine object afterwards cannot change a mesh, and the reverse.
- **Empty meshes.** A mesh with no vertices converts to an empty Trimesh and back to an
  empty ``Mesh3D``.
"""

from typing import Any

from shapein3d.contracts import Vector3D
from shapein3d.geometry.mesh import COORDINATE_CONVENTION, Mesh3D, TriangleFace


def mesh_to_arrays(mesh: Mesh3D, np: Any) -> tuple[Any, Any]:
    """Return ``(vertices, faces)`` as new arrays: float64 of shape (n, 3), int64 of shape (m, 3)."""
    vertices = np.array([(v.x, v.y, v.z) for v in mesh.vertices], dtype=np.float64).reshape(-1, 3)
    faces = np.array([f.indices for f in mesh.faces], dtype=np.int64).reshape(-1, 3)
    return vertices, faces


def to_trimesh(mesh: Mesh3D, engines: Any) -> Any:
    """Return a Trimesh with the mesh's vertices and faces, unchanged and unprocessed."""
    vertices, faces = mesh_to_arrays(mesh, engines.numpy)
    return engines.trimesh.Trimesh(vertices=vertices, faces=faces, process=False, validate=False)


def arrays_to_mesh(vertices: Any, faces: Any, unit: Any, np: Any) -> Mesh3D:
    """Build a validated ``Mesh3D`` from vertex and face arrays, in the given unit.

    Raises:
        pydantic.ValidationError: If a coordinate is not finite or a face is invalid.
        ValueError: If the arrays do not have the shapes (n, 3) and (m, 3).
    """
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces)
    if vertices.ndim != 2 or vertices.shape[1] != 3:
        raise ValueError("vertices must have shape (n, 3)")
    if faces.size == 0:
        faces = faces.reshape(0, 3)
    if faces.ndim != 2 or faces.shape[1] != 3:
        raise ValueError("faces must have shape (m, 3)")
    return Mesh3D(
        vertices=tuple(Vector3D(x=x, y=y, z=z) for x, y, z in vertices.tolist()),
        faces=tuple(TriangleFace(v0=a, v1=b, v2=c) for a, b, c in faces.tolist()),
        unit=unit,
        coordinate_convention=COORDINATE_CONVENTION,
    )


def from_trimesh(tri: Any, unit: Any, engines: Any) -> Mesh3D:
    """Build a ``Mesh3D`` from a Trimesh in the given unit.

    Trimesh has no unit, so ``unit`` is required and is applied as given.
    """
    return arrays_to_mesh(tri.vertices, tri.faces, unit, engines.numpy)
