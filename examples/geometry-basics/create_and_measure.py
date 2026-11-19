"""Create every primitive, inspect it and measure it, with the base installation only.

Usage::

    python create_and_measure.py

Prints, for a box, a sphere, a cylinder, a cone and a tube (all in millimetres, centred on the origin, +Z up), the
vertex and face counts, the bounding box, the volume and the surface area of the tessellated mesh, and its digest.
Then it converts the box to centimetres and checks the measurement in the new unit. Needs only
``pip install shapein3d-sdk``: no extra, no network, no account. See docs/sdk/guides/geometry.md.
"""

from __future__ import annotations

import sys
from fractions import Fraction

from shapein3d.contracts import LengthUnit
from shapein3d.geometry import (
    Mesh3D,
    TessellationSettings,
    convert_mesh_unit,
    measure_mesh,
    mesh_digest,
    tessellate_box,
    tessellate_cone,
    tessellate_cylinder,
    tessellate_sphere,
    tessellate_tube,
    unit_factor,
)


def describe(name: str, mesh: Mesh3D) -> str:
    m = measure_mesh(mesh)
    assert m.volume_is_meaningful and m.bounding_box is not None and m.signed_volume is not None and m.surface_area is not None
    lo, hi = m.bounding_box.min_corner, m.bounding_box.max_corner
    return (
        f"{name:<9} {mesh.vertex_count:>4} vertices {mesh.face_count:>4} faces"
        f"  bounds ({lo.x:g}, {lo.y:g}, {lo.z:g}) to ({hi.x:g}, {hi.y:g}, {hi.z:g}) {mesh.unit.value}"
        f"  volume {m.signed_volume:.3f}  area {m.surface_area:.3f}  digest {mesh_digest(mesh).value[:12]}"
    )


def main() -> int:
    settings = TessellationSettings(sphere_rings=16, sphere_sectors=32, cylinder_segments=48)
    parts = {
        "box": tessellate_box(40, 20, 10),
        "sphere": tessellate_sphere(10, settings),
        "cylinder": tessellate_cylinder(5, 30, settings),
        "cone": tessellate_cone(8, 12, settings),
        "tube": tessellate_tube(10, 7, 15, settings),
    }
    for name, mesh in parts.items():
        print(describe(name, mesh))

    box_cm = convert_mesh_unit(parts["box"], LengthUnit.CM)
    volume_cm3 = measure_mesh(box_cm).signed_volume
    assert unit_factor(LengthUnit.MM, LengthUnit.CM) == Fraction(1, 10)
    print(f"box in cm: volume {volume_cm3} cm^3 (8000 mm^3 is exactly 8 cm^3)")
    return 0 if volume_cm3 == 8.0 else 1


if __name__ == "__main__":
    sys.exit(main())
