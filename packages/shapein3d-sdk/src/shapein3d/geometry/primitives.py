"""Deterministic tessellation of the primitive solids: box, sphere and cylinder.

Each function returns a closed, edge-manifold, consistently wound ``Mesh3D`` with outward
normals (positive signed volume), in pure Python and with no dependency. The same arguments always
give the same mesh. Tessellation of curved shapes is an approximation, so its resolution is an
explicit contract, ``TessellationSettings``, and is never chosen silently.

Shapes and conventions
----------------------
All shapes are centred on the origin and use the SDK frame (right-handed, +Z up), exactly as the
geometry IR defines them (``shapein3d.compiler.ir``).

``tessellate_box``
    Eight vertices and twelve triangles. The box is exact: its volume is ``size_x * size_y * size_z``.
``tessellate_sphere``
    A latitude and longitude sphere. ``sphere_rings`` is the number of bands between the poles
    (at least 2) and ``sphere_sectors`` the number of divisions around Z (at least 3). It has one vertex
    at each pole and ``sphere_sectors`` vertices on each of the ``sphere_rings - 1`` rings between
    them, so ``2 + sphere_sectors * (sphere_rings - 1)`` vertices and ``2 * sphere_sectors *
    (sphere_rings - 1)`` triangles. All vertices lie on the sphere, so the mesh is inscribed: its volume
    is a little below ``4/3 * pi * radius**3``.
``tessellate_cylinder``
    A circular cylinder along Z with ``cylinder_segments`` divisions around the axis (at least 3). It has
    ``2 * cylinder_segments + 2`` vertices (two rings and the two cap centres) and ``4 * cylinder_segments``
    triangles. It is inscribed: its volume is ``cylinder_segments / (2 * pi) * sin(2 * pi / cylinder_segments)``
    of the exact cylinder's.
``tessellate_cone``
    A right circular cone along Z: a base circle of ``radius`` at ``z = -height/2`` and the apex at
    ``(0, 0, height/2)``, with ``cylinder_segments`` divisions around the axis. It has
    ``cylinder_segments + 2`` vertices (the base ring, the base centre and the apex) and
    ``2 * cylinder_segments`` triangles. It is inscribed, with the same ratio to the exact cone's
    volume as the cylinder.
``tessellate_tube``
    A hollow circular cylinder (a tube) along Z, spanning ``[-height/2, height/2]``, with an outer and an
    inner radius and ``cylinder_segments`` divisions around the axis. It has ``4 * cylinder_segments``
    vertices (two rings on each wall) and ``8 * cylinder_segments`` triangles: the outer wall facing
    out, the inner wall facing the axis, and two flat annular end faces. It is a closed solid with one
    through hole. Both walls are inscribed polygons.

Determinism
-----------
Angles are computed with IEEE basic operations (``2 * math.pi * i / n``), and their sines and cosines are
correctly rounded by ``shapein3d.contracts._trig.sin_cos`` (integer arithmetic, no C library), with ``-0.0``
turned into ``0.0``. Every coordinate is therefore bit-identical on every platform and Python build (M015,
ADR-007).

Resolution is bounded: ``TessellationSettings`` rejects values above ``MAX_SPHERE_RINGS``,
``MAX_SPHERE_SECTORS`` and ``MAX_CYLINDER_SEGMENTS``. ``box_size``, ``sphere_size``, ``cylinder_size``,
``cone_size`` and ``tube_size`` return the vertex and face counts a shape will have, so a caller can check
a limit before building it.
"""

import math
from typing import Annotated

from pydantic import Field

from shapein3d.contracts import ContractModel, LengthUnit, Vector3D
from shapein3d.contracts._trig import sin_cos
from shapein3d.geometry.mesh import COORDINATE_CONVENTION, Mesh3D, TriangleFace

MAX_SPHERE_RINGS = 256
"""The largest ``TessellationSettings.sphere_rings`` accepted."""
MAX_SPHERE_SECTORS = 512
"""The largest ``TessellationSettings.sphere_sectors`` accepted."""
MAX_CYLINDER_SEGMENTS = 1024
"""The largest ``TessellationSettings.cylinder_segments`` accepted (used by cylinders, cones and tubes)."""

_Positive = Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]


class TessellationSettings(ContractModel):
    """The resolution at which curved primitives are approximated by triangles."""

    sphere_rings: int = Field(
        default=16, strict=True, ge=2, le=MAX_SPHERE_RINGS, description="Bands of latitude between the poles of a sphere."
    )
    sphere_sectors: int = Field(
        default=32, strict=True, ge=3, le=MAX_SPHERE_SECTORS, description="Divisions around the Z axis of a sphere."
    )
    cylinder_segments: int = Field(
        default=32, strict=True, ge=3, le=MAX_CYLINDER_SEGMENTS, description="Divisions around the axis of a cylinder."
    )


def box_size() -> tuple[int, int]:
    """The vertex and face count of a box."""
    return 8, 12


def sphere_size(settings: TessellationSettings) -> tuple[int, int]:
    """The vertex and face count of a sphere tessellated with ``settings``."""
    inner = settings.sphere_rings - 1
    return 2 + settings.sphere_sectors * inner, 2 * settings.sphere_sectors * inner


def cylinder_size(settings: TessellationSettings) -> tuple[int, int]:
    """The vertex and face count of a cylinder tessellated with ``settings``."""
    return 2 * settings.cylinder_segments + 2, 4 * settings.cylinder_segments


def cone_size(settings: TessellationSettings) -> tuple[int, int]:
    """The vertex and face count of a cone tessellated with ``settings``."""
    return settings.cylinder_segments + 2, 2 * settings.cylinder_segments


def tube_size(settings: TessellationSettings) -> tuple[int, int]:
    """The vertex and face count of a tube tessellated with ``settings``."""
    return 4 * settings.cylinder_segments, 8 * settings.cylinder_segments


def _vertex(x: float, y: float, z: float) -> Vector3D:
    return Vector3D(x=x + 0.0, y=y + 0.0, z=z + 0.0)


def _mesh(vertices: list[Vector3D], faces: list[tuple[int, int, int]], unit: LengthUnit) -> Mesh3D:
    return Mesh3D(
        vertices=tuple(vertices),
        faces=tuple(TriangleFace(v0=a, v1=b, v2=c) for a, b, c in faces),
        unit=LengthUnit(unit),
        coordinate_convention=COORDINATE_CONVENTION,
    )


def tessellate_box(size_x: float, size_y: float, size_z: float, *, unit: LengthUnit = LengthUnit.MM) -> Mesh3D:
    """A closed box spanning ``[-size/2, size/2]`` on each axis, in ``unit``.

    Raises:
        ValueError: If a size is not a positive finite number.
    """
    sizes = _check_positive(size_x=size_x, size_y=size_y, size_z=size_z)
    hx, hy, hz = (size / 2 for size in sizes)
    vertices = [
        _vertex(-hx, -hy, -hz), _vertex(hx, -hy, -hz), _vertex(hx, hy, -hz), _vertex(-hx, hy, -hz),
        _vertex(-hx, -hy, hz), _vertex(hx, -hy, hz), _vertex(hx, hy, hz), _vertex(-hx, hy, hz),
    ]  # fmt: skip
    faces = [
        (0, 3, 2), (0, 2, 1),  # -Z
        (4, 5, 6), (4, 6, 7),  # +Z
        (0, 1, 5), (0, 5, 4),  # -Y
        (3, 7, 6), (3, 6, 2),  # +Y
        (0, 4, 7), (0, 7, 3),  # -X
        (1, 2, 6), (1, 6, 5),  # +X
    ]  # fmt: skip
    return _mesh(vertices, faces, unit)


def tessellate_sphere(
    radius: float, settings: TessellationSettings | None = None, *, unit: LengthUnit = LengthUnit.MM
) -> Mesh3D:
    """A closed sphere of ``radius`` centred on the origin, inscribed, in ``unit``.

    Raises:
        ValueError: If ``radius`` is not a positive finite number.
    """
    (radius,) = _check_positive(radius=radius)
    settings = settings or TessellationSettings()
    rings, sectors = settings.sphere_rings, settings.sphere_sectors
    around = [sin_cos(2 * math.pi * sector / sectors) for sector in range(sectors)]  # (sin phi, cos phi)
    vertices = [_vertex(0.0, 0.0, radius)]
    for ring in range(1, rings):
        sin_theta, cos_theta = sin_cos(math.pi * ring / rings)
        z, r = radius * cos_theta, radius * sin_theta
        for sin_phi, cos_phi in around:
            vertices.append(_vertex(r * cos_phi, r * sin_phi, z))
    vertices.append(_vertex(0.0, 0.0, -radius))
    south = len(vertices) - 1

    def at(ring: int, sector: int) -> int:  # ring 1 .. rings - 1
        return 1 + (ring - 1) * sectors + sector % sectors

    faces: list[tuple[int, int, int]] = []
    for sector in range(sectors):
        faces.append((0, at(1, sector), at(1, sector + 1)))
    for ring in range(1, rings - 1):
        for sector in range(sectors):
            a, b = at(ring, sector), at(ring, sector + 1)
            c, d = at(ring + 1, sector), at(ring + 1, sector + 1)
            faces.append((a, c, d))
            faces.append((a, d, b))
    for sector in range(sectors):
        faces.append((south, at(rings - 1, sector + 1), at(rings - 1, sector)))
    return _mesh(vertices, faces, unit)


def tessellate_cylinder(
    radius: float, height: float, settings: TessellationSettings | None = None, *, unit: LengthUnit = LengthUnit.MM
) -> Mesh3D:
    """A closed cylinder along Z spanning ``[-height/2, height/2]``, inscribed, in ``unit``.

    Raises:
        ValueError: If ``radius`` or ``height`` is not a positive finite number.
    """
    radius, height = _check_positive(radius=radius, height=height)
    settings = settings or TessellationSettings()
    n = settings.cylinder_segments
    half = height / 2
    ring = _ring(radius, n)
    vertices = [_vertex(x, y, -half) for x, y in ring] + [_vertex(x, y, half) for x, y in ring]
    vertices += [_vertex(0.0, 0.0, -half), _vertex(0.0, 0.0, half)]
    bottom_centre, top_centre = 2 * n, 2 * n + 1
    faces: list[tuple[int, int, int]] = []
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, n + j))
        faces.append((i, n + j, n + i))
    for i in range(n):
        j = (i + 1) % n
        faces.append((top_centre, n + i, n + j))
    for i in range(n):
        j = (i + 1) % n
        faces.append((bottom_centre, j, i))
    return _mesh(vertices, faces, unit)


def _ring(radius: float, n: int) -> list[tuple[float, float]]:
    """The ring of every circular primitive (cylinder, cone, tube): equal radii give equal coordinates."""
    out = []
    for i in range(n):
        sine, cosine = sin_cos(2 * math.pi * i / n)
        out.append((radius * cosine, radius * sine))
    return out


def tessellate_cone(
    radius: float, height: float, settings: TessellationSettings | None = None, *, unit: LengthUnit = LengthUnit.MM
) -> Mesh3D:
    """A closed cone along Z: base of ``radius`` at ``-height/2``, apex at ``+height/2``, inscribed, in ``unit``.

    Raises:
        ValueError: If ``radius`` or ``height`` is not a positive finite number.
    """
    radius, height = _check_positive(radius=radius, height=height)
    settings = settings or TessellationSettings()
    n = settings.cylinder_segments
    half = height / 2
    vertices = [_vertex(x, y, -half) for x, y in _ring(radius, n)]
    vertices += [_vertex(0.0, 0.0, -half), _vertex(0.0, 0.0, half)]
    base_centre, apex = n, n + 1
    faces: list[tuple[int, int, int]] = []
    for i in range(n):
        faces.append((i, (i + 1) % n, apex))
    for i in range(n):
        faces.append((base_centre, (i + 1) % n, i))
    return _mesh(vertices, faces, unit)


def tessellate_tube(
    outer_radius: float,
    inner_radius: float,
    height: float,
    settings: TessellationSettings | None = None,
    *,
    unit: LengthUnit = LengthUnit.MM,
) -> Mesh3D:
    """A closed hollow cylinder along Z spanning ``[-height/2, height/2]``, in ``unit``.

    Raises:
        ValueError: If a value is not a positive finite number, or ``inner_radius`` is not less than
            ``outer_radius``.
    """
    outer_radius, inner_radius, height = _check_positive(outer_radius=outer_radius, inner_radius=inner_radius, height=height)
    if not inner_radius < outer_radius:
        raise ValueError("inner_radius must be less than outer_radius")
    settings = settings or TessellationSettings()
    n = settings.cylinder_segments
    half = height / 2
    outer, inner = _ring(outer_radius, n), _ring(inner_radius, n)
    vertices = [_vertex(x, y, -half) for x, y in outer] + [_vertex(x, y, half) for x, y in outer]
    vertices += [_vertex(x, y, -half) for x, y in inner] + [_vertex(x, y, half) for x, y in inner]
    ob, ot, ib, it = 0, n, 2 * n, 3 * n  # first index of: outer bottom, outer top, inner bottom, inner top
    faces: list[tuple[int, int, int]] = []
    for i in range(n):
        j = (i + 1) % n
        faces += [(ob + i, ob + j, ot + j), (ob + i, ot + j, ot + i)]  # outer wall, facing out
        faces += [(ib + i, it + j, ib + j), (ib + i, it + i, it + j)]  # inner wall, facing the axis
        faces += [(ot + i, ot + j, it + j), (ot + i, it + j, it + i)]  # top annulus, facing +Z
        faces += [(ob + i, ib + j, ob + j), (ob + i, ib + i, ib + j)]  # bottom annulus, facing -Z
    return _mesh(vertices, faces, unit)


def _check_positive(**values: float) -> tuple[float, ...]:
    checked: list[float] = []
    for name, value in values.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be a positive finite number")
        checked.append(float(value))
    return tuple(checked)
