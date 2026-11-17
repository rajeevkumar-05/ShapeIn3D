"""Measurements the SDK computes itself, without a geometry engine.

``mesh_signed_volume`` is the volume enclosed by a mesh, from the divergence theorem: the sum,
over all triangles, of the signed volume of the tetrahedron that joins the triangle to a
reference point, which is one sixth of the triple product ``a . (b x c)`` of its corners
taken relative to that point. It is exact for any closed, consistently wound mesh and does
not depend on Trimesh, Manifold3D or any other library, which is why the kernel adapter uses
it to check what an engine returned.

Sign and meaning
----------------
The sign follows the winding rule of ``Mesh3D``: a closed mesh whose triangles are
counterclockwise seen from outside has a **positive** volume, and an inside-out one has a
negative volume. The value is meaningful only for a closed, consistently oriented mesh. For an
open mesh it is the flux of a field through a surface with a hole, which depends on where the
reference point is, so it is *not* the volume of anything. Use ``analyze_topology`` first.

Numerical behaviour
-------------------
- The default path computes in 64-bit floats. Every coordinate is first multiplied by a power
  of two, which is exact, so that the largest magnitude is below 1. A mesh of size 1e-150 or
  1e150 therefore neither underflows nor overflows while it is summed, and the result is
  scaled back at the end (it can still underflow to 0.0 or overflow to ``None`` there).
- Coordinates are taken relative to the centre of the bounding box, which keeps the terms
  small for a mesh that is far from the origin.
- The terms are added with ``math.fsum``, so summation adds no error. What remains is the
  rounding of each triple product, roughly ``1e-15`` times the sum of the absolute values of
  the terms. For a solid whose volume is a large fraction of its bounding box that is a
  relative error of about ``1e-15``; for a thin shell it can be much larger.
- ``exact=True`` evaluates the same sum with rational arithmetic (``fractions.Fraction``) on
  the stored floats, so only the final conversion to ``float`` rounds. It is slow (use it to
  check small meshes) and does not need the scaling.
"""

import math
from fractions import Fraction

from shapein3d.geometry.mesh import Mesh3D


def common_exponent(*meshes: Mesh3D) -> int:
    """The exponent ``k`` such that dividing every coordinate of these meshes by ``2**k`` leaves them below 1."""
    largest = 0.0
    for mesh in meshes:
        for vertex in mesh.vertices:
            largest = max(largest, abs(vertex.x), abs(vertex.y), abs(vertex.z))
    return math.frexp(largest)[1] if largest > 0 else 0


def scaled_signed_volume(mesh: Mesh3D, exponent: int) -> float:
    """Signed volume of ``mesh`` after every coordinate is multiplied by ``2**-exponent`` (an exact scaling).

    The true volume is this value times ``2**(3 * exponent)``. Two meshes measured with the same
    exponent can be compared without ever forming the (possibly out of range) true volumes.
    """
    if not mesh.faces:
        return 0.0
    points = [
        (math.ldexp(v.x, -exponent), math.ldexp(v.y, -exponent), math.ldexp(v.z, -exponent)) for v in mesh.vertices
    ]
    centre = tuple(
        (min(p[k] for p in points) + max(p[k] for p in points)) / 2.0 for k in range(3)
    )
    relative = [(p[0] - centre[0], p[1] - centre[1], p[2] - centre[2]) for p in points]
    terms = []
    for face in mesh.faces:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = (relative[i] for i in face.indices)
        terms.append(ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx))
    return math.fsum(terms) / 6.0


def _exact_signed_volume(mesh: Mesh3D) -> Fraction:
    """The exact volume of the stored coordinates, as a fraction.

    Every coordinate is an integer times a power of two, so all of them can be written as integers
    in one common unit. The sum of the triple products is then a plain integer sum, and only the
    final division is a fraction.
    """
    ratios = [value.as_integer_ratio() for vertex in mesh.vertices for value in (vertex.x, vertex.y, vertex.z)]
    unit = max((denominator for _, denominator in ratios), default=1)
    scaled = [numerator * (unit // denominator) for numerator, denominator in ratios]
    total = 0
    for face in mesh.faces:
        i, j, k = (3 * index for index in face.indices)
        ax, ay, az = scaled[i], scaled[i + 1], scaled[i + 2]
        bx, by, bz = scaled[j], scaled[j + 1], scaled[j + 2]
        cx, cy, cz = scaled[k], scaled[k + 1], scaled[k + 2]
        total += ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx)
    return Fraction(total, 6 * unit**3)


def mesh_volume_sign(mesh: Mesh3D) -> int:
    """The sign of the signed volume of ``mesh``: ``1``, ``-1`` or ``0``. Always correct for the stored coordinates.

    The float sum is trusted only when it is larger than a bound on its rounding error
    (``1e-14`` times the sum of the absolute sizes of the terms, which is above the worst case
    for the few multiplications in each term). Otherwise the sign is decided with rational
    arithmetic, so a flat double wall has volume exactly ``0`` and a very thin positive solid is
    not mistaken for it.

    Raises:
        TypeError: If ``mesh`` is not a ``Mesh3D``.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    if not mesh.faces:
        return 0
    exponent = common_exponent(mesh)
    points = [
        (math.ldexp(v.x, -exponent), math.ldexp(v.y, -exponent), math.ldexp(v.z, -exponent)) for v in mesh.vertices
    ]
    centre = tuple((min(p[k] for p in points) + max(p[k] for p in points)) / 2.0 for k in range(3))
    relative = [(p[0] - centre[0], p[1] - centre[1], p[2] - centre[2]) for p in points]
    terms = []
    magnitude = []
    for face in mesh.faces:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = (relative[i] for i in face.indices)
        terms.append(ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx))
        magnitude.append((abs(ax) + abs(ay) + abs(az)) * (abs(bx) + abs(by) + abs(bz)) * (abs(cx) + abs(cy) + abs(cz)))
    total, bound = math.fsum(terms), 1e-14 * math.fsum(magnitude)
    if abs(total) > bound:
        return 1 if total > 0 else -1
    exact = _exact_signed_volume(mesh)
    return (exact > 0) - (exact < 0)


def mesh_signed_volume(mesh: Mesh3D, *, exact: bool = False) -> float | None:
    """The signed volume enclosed by ``mesh``, in cubic units of its unit. See the module documentation.

    Returns:
        The volume, ``0.0`` for a mesh without faces, or ``None`` when the true volume is too
        large to be a float.

    Raises:
        TypeError: If ``mesh`` is not a ``Mesh3D``.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    if not mesh.faces:
        return 0.0
    try:
        if exact:
            return float(_exact_signed_volume(mesh))
        exponent = common_exponent(mesh)
        return math.ldexp(scaled_signed_volume(mesh, exponent), 3 * exponent)
    except OverflowError:
        return None
