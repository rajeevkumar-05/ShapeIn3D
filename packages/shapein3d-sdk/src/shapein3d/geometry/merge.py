"""Combine meshes into one."""

from collections.abc import Sequence

from shapein3d.contracts import Vector3D
from shapein3d.geometry.mesh import Mesh3D, TriangleFace


def merge_meshes(meshes: Sequence[Mesh3D]) -> Mesh3D:
    """Concatenate the vertices and faces of ``meshes`` into one mesh, in order.

    The parts stay separate components: vertices are not welded, faces are not changed apart from
    their index offsets, and nothing is repaired, so a Boolean union is *not* what this computes. Every
    mesh must have the same unit; units are never converted (use ``convert_mesh_unit`` first).

    Raises:
        TypeError: If ``meshes`` is not a sequence of ``Mesh3D``.
        ValueError: If ``meshes`` is empty or the units differ.
    """
    if isinstance(meshes, (str, bytes)) or not isinstance(meshes, Sequence):
        raise TypeError("meshes must be a sequence of Mesh3D")
    if not meshes:
        raise ValueError("at least one mesh is required")
    for item in meshes:
        if not isinstance(item, Mesh3D):
            raise TypeError(f"meshes must contain Mesh3D values, not {type(item).__name__}")
    unit = meshes[0].unit
    if any(item.unit != unit for item in meshes):
        raise ValueError("all meshes must have the same unit")
    vertices: list[Vector3D] = []
    faces: list[TriangleFace] = []
    for item in meshes:
        offset = len(vertices)
        vertices.extend(item.vertices)
        faces.extend(TriangleFace(v0=f.v0 + offset, v1=f.v1 + offset, v2=f.v2 + offset) for f in item.faces)
    return Mesh3D(
        vertices=tuple(vertices),
        faces=tuple(faces),
        unit=unit,
        coordinate_convention=meshes[0].coordinate_convention,
    )
