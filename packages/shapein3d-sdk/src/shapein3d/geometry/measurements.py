"""Unit-aware measurements of a mesh: surface area, volume, centroid and extents.

``measure_mesh`` returns a ``MeshMeasurements``. It is pure Python and reuses
``shapein3d.geometry.measure`` for the volume, so the volume is the SDK's one volume
implementation (``exact=True`` selects its rational arithmetic). Every number is in the mesh's
``unit`` (areas in ``unit**2``, volumes in ``unit**3``); nothing is converted.

Meaning and accuracy
--------------------
- ``surface_area`` is the sum of the triangle areas, whatever the topology. It is computed in scaled
  coordinates with ``math.fsum``, as the volume is, so it does not overflow before the final scaling.
  ``None`` if the true area is too large for a float.
- ``signed_volume`` and ``absolute_volume`` are meaningful only when ``volume_is_meaningful`` is true,
  that is, for a closed, edge-manifold, consistently wound mesh. For anything else they are still
  reported (they are what the formula gives) and the flag says not to rely on them.
- ``centroid`` is the centre of mass of the enclosed solid, from the same tetrahedra as the volume. It is
  ``None`` unless ``volume_is_meaningful`` and the volume is not zero. ``surface_centroid`` is the
  area-weighted centre of the triangles, ``None`` when the area is zero.
- ``extents`` are the bounding box side lengths along X, Y and Z and ``bounding_box`` the box itself;
  both are ``None`` for a mesh with no vertices. The box includes unreferenced vertices.
- For a tessellated primitive the values match the analytic ones to about 1e-12 relative error
  (area, volume and centroid) when the mesh is of ordinary size and not thin; the tessellation itself
  is the approximation (see ``shapein3d.geometry.primitives``).
"""

import math

from pydantic import Field

from shapein3d.contracts import BoundingBox3D, ContractModel, LengthUnit, Vector3D
from shapein3d.geometry.measure import common_exponent, mesh_signed_volume
from shapein3d.geometry.mesh import Mesh3D
from shapein3d.geometry.topology import analyze_topology


class MeshMeasurements(ContractModel):
    """What ``measure_mesh`` found. All lengths are in ``unit``, areas in ``unit**2``, volumes in ``unit**3``."""

    unit: LengthUnit = Field(description="The unit of every number below, the mesh's own unit.")
    vertex_count: int = Field(strict=True, ge=0, description="Number of vertices.")
    face_count: int = Field(strict=True, ge=0, description="Number of triangles.")
    surface_area: float | None = Field(
        strict=True, allow_inf_nan=False, ge=0, description="Total triangle area, or None if it is too large for a float."
    )
    signed_volume: float | None = Field(
        strict=True, allow_inf_nan=False, description="Signed enclosed volume (positive when outward wound), None if too large."
    )
    absolute_volume: float | None = Field(
        strict=True, allow_inf_nan=False, ge=0, description="The absolute value of signed_volume."
    )
    volume_is_meaningful: bool = Field(
        strict=True, description="True for a closed, edge-manifold, consistently wound mesh; the volume values mean nothing otherwise."
    )
    centroid: Vector3D | None = Field(description="Centre of mass of the enclosed solid; None when not meaningful or zero volume.")
    surface_centroid: Vector3D | None = Field(description="Area-weighted centre of the triangles; None when the area is zero.")
    bounding_box: BoundingBox3D | None = Field(description="Axis-aligned bounds; None without vertices.")
    extents: Vector3D | None = Field(description="Side lengths of the bounding box along X, Y and Z; None without vertices.")


def _area_and_surface_centroid(mesh: Mesh3D, exponent: int) -> tuple[float | None, Vector3D | None]:
    if not mesh.faces:
        return 0.0, None
    pts = [(math.ldexp(v.x, -exponent), math.ldexp(v.y, -exponent), math.ldexp(v.z, -exponent)) for v in mesh.vertices]
    areas: list[float] = []
    weighted: tuple[list[float], list[float], list[float]] = ([], [], [])
    for face in mesh.faces:
        a, b, c = (pts[i] for i in face.indices)
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        area = 0.5 * math.sqrt((uy * vz - uz * vy) ** 2 + (uz * vx - ux * vz) ** 2 + (ux * vy - uy * vx) ** 2)
        areas.append(area)
        for k in range(3):
            weighted[k].append(area * (a[k] + b[k] + c[k]) / 3.0)
    total = math.fsum(areas)
    try:
        area_value: float | None = math.ldexp(total, 2 * exponent)
    except OverflowError:
        return None, None
    if total == 0.0:
        return area_value, None
    centre = [math.ldexp(math.fsum(weighted[k]) / total, exponent) for k in range(3)]
    return area_value, Vector3D(x=centre[0], y=centre[1], z=centre[2])


def _volume_centroid(mesh: Mesh3D, exponent: int) -> Vector3D | None:
    pts = [(math.ldexp(v.x, -exponent), math.ldexp(v.y, -exponent), math.ldexp(v.z, -exponent)) for v in mesh.vertices]
    origin = tuple((min(p[k] for p in pts) + max(p[k] for p in pts)) / 2.0 for k in range(3))
    rel = [(p[0] - origin[0], p[1] - origin[1], p[2] - origin[2]) for p in pts]
    volumes: list[float] = []
    moments: tuple[list[float], list[float], list[float]] = ([], [], [])
    for face in mesh.faces:
        a, b, c = (rel[i] for i in face.indices)
        triple = a[0] * (b[1] * c[2] - b[2] * c[1]) + a[1] * (b[2] * c[0] - b[0] * c[2]) + a[2] * (b[0] * c[1] - b[1] * c[0])
        volumes.append(triple)
        for k in range(3):
            moments[k].append(triple * (a[k] + b[k] + c[k]))
    total = math.fsum(volumes)
    if total == 0.0:
        return None
    # centroid of each tetrahedron (with the origin) is (a + b + c) / 4 and its weight is triple / 6.
    coords = [math.ldexp(math.fsum(moments[k]) / (4.0 * total) + origin[k], exponent) for k in range(3)]
    return Vector3D(x=coords[0], y=coords[1], z=coords[2])


def measure_mesh(mesh: Mesh3D, *, exact_volume: bool = False) -> MeshMeasurements:
    """Measure ``mesh``. See the module documentation for what each field means.

    Args:
        mesh: The mesh. It is not changed.
        exact_volume: Compute the volume with rational arithmetic (slow, for small meshes).

    Raises:
        TypeError: If ``mesh`` is not a ``Mesh3D``.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    topology = analyze_topology(mesh)
    meaningful = topology.is_watertight and topology.is_consistently_oriented
    exponent = common_exponent(mesh)
    area, surface_centroid = _area_and_surface_centroid(mesh, exponent)
    volume = mesh_signed_volume(mesh, exact=exact_volume)
    centroid = None
    if meaningful and volume not in (None, 0.0):
        centroid = _volume_centroid(mesh, exponent)
    box = mesh.bounds
    extents = None
    if box is not None:
        sides = (
            box.max_corner.x - box.min_corner.x,
            box.max_corner.y - box.min_corner.y,
            box.max_corner.z - box.min_corner.z,
        )
        if all(math.isfinite(side) for side in sides):  # a span beyond the float range has no extent
            extents = Vector3D(x=sides[0], y=sides[1], z=sides[2])
    return MeshMeasurements(
        unit=mesh.unit,
        vertex_count=mesh.vertex_count,
        face_count=mesh.face_count,
        surface_area=area,
        signed_volume=volume,
        absolute_volume=None if volume is None else abs(volume),
        volume_is_meaningful=meaningful,
        centroid=centroid,
        surface_centroid=surface_centroid,
        bounding_box=box,
        extents=extents,
    )
