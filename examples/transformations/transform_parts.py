"""Compose transforms and apply them to meshes with the built-in kernel, with the base installation only.

Usage::

    python transform_parts.py

Builds a small table from a box top and four legs: each leg is a cylinder moved under a corner of the top, and the
top is lifted onto the legs. Prints where each part ends up, shows that ``a.then(b)`` and ``b @ a`` are the same
transform and that the order of a rotation and a translation matters, and checks that a mirror keeps the mesh
outward-wound. Needs only ``pip install shapein3d-sdk``. See docs/sdk/guides/transformations.md.
"""

from __future__ import annotations

import math
import sys

from shapein3d.contracts import Transform3D, Vector3D
from shapein3d.geometry import (
    DeterministicTransformKernel,
    Mesh3D,
    MeshTransformRequest,
    apply_mesh_transform,
    measure_mesh,
    tessellate_box,
    tessellate_cylinder,
)

KERNEL = DeterministicTransformKernel()


def apply(mesh: Mesh3D, transform: Transform3D) -> Mesh3D:
    return apply_mesh_transform(KERNEL, MeshTransformRequest(mesh=mesh, transform=transform))


def bounds_text(mesh: Mesh3D) -> str:
    box = mesh.bounds
    assert box is not None
    lo, hi = box.min_corner, box.max_corner
    return f"x {lo.x:g}..{hi.x:g}  y {lo.y:g}..{hi.y:g}  z {lo.z:g}..{hi.z:g} {mesh.unit.value}"


def main() -> int:
    # A 600 x 400 x 20 mm top on four legs of radius 20 mm and height 700 mm; the floor is z = 0.
    leg = tessellate_cylinder(20, 700)  # centred on the origin: z from -350 to 350
    parts = {}
    for name, (x, y) in {"leg_a": (-260, -160), "leg_b": (260, -160), "leg_c": (-260, 160), "leg_d": (260, 160)}.items():
        parts[name] = apply(leg, Transform3D.from_translation(Vector3D(x=x, y=y, z=350)))
    parts["top"] = apply(tessellate_box(600, 400, 20), Transform3D.from_translation(Vector3D(x=0, y=0, z=710)))
    for name, mesh in parts.items():
        print(f"{name:<6} {bounds_text(mesh)}")
    assert parts["top"].bounds is not None and parts["leg_a"].bounds is not None
    assert parts["top"].bounds.min_corner.z == parts["leg_a"].bounds.max_corner.z == 700.0  # exact: integer coordinates

    # Composition: then() is in order of application, @ is matrix order.
    turn = Transform3D.from_axis_angle(Vector3D(x=0, y=0, z=1), math.pi / 2)
    move = Transform3D.from_translation(Vector3D(x=100, y=0, z=0))
    assert turn.then(move) == move @ turn
    corner = Vector3D(x=300, y=200, z=0)
    a, b = turn.then(move).transform_point(corner), move.then(turn).transform_point(corner)
    print(f"turn then move: ({a.x:.6f}, {a.y:.6f})  move then turn: ({b.x:.6f}, {b.y:.6f})")

    # A mirror flips the faces too, so the volume stays positive.
    mirrored = apply(parts["top"], Transform3D.from_scale(-1, 1, 1))
    volume = measure_mesh(mirrored).signed_volume
    print(f"mirrored top: volume {volume} mm^3")
    return 0 if volume == 600 * 400 * 20 else 1


if __name__ == "__main__":
    sys.exit(main())
