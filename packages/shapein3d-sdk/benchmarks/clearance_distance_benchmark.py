"""Benchmark of the exact mesh-to-mesh minimum distance (M014-T02, design section 9). Not part of the unit tests.

Run it from the repository root with the interpreter that has the SDK installed::

    .venv\\Scripts\\python.exe packages\\shapein3d-sdk\\benchmarks\\clearance_distance_benchmark.py
    .venv\\Scripts\\python.exe packages\\shapein3d-sdk\\benchmarks\\clearance_distance_benchmark.py --cases sphere --json results.json

Fixtures (fixed parameters, so the same command measures the same triangles on every machine):

``sphere``
    ``tessellate_sphere(1.0, TessellationSettings(sphere_rings=50, sphere_sectors=100))`` (9,800 faces) and the same
    sphere translated by +3.0 along X, in millimetres.
``plates``
    Adversarial: two 60 x 60 quad grids of 1 mm cells (7,200 triangles each, the facing surfaces only), parallel and
    exactly 1 mm apart, the second offset by half a cell, so many node pairs have a box bound equal to ``d2``.
``cylinders``
    Adversarial: two coaxial ``tessellate_cylinder(5, 10, TessellationSettings(cylinder_segments=256))`` end to end
    with a 1 mm gap: the facing caps are all at ``d2 = 1``.

Each case runs once with the default ``ClearanceLimits`` and, if that stops early, once more with every counted limit
raised to show what completion needs. Timings depend on the machine. Counts are exact for given coordinates, but the
sphere and cylinder coordinates come from the C library's sin and cos, so their counts may differ across platforms
(the plates are exact everywhere). The hierarchy construction is
timed separately with the private ``_MeshData`` (the same code the session runs).
"""

import argparse
import json
import platform
import sys
import time

import shapein3d
from shapein3d.contracts import LengthUnit, Vector3D
from shapein3d.geometry import (
    ClearanceLimits,
    ClearanceSession,
    Mesh3D,
    TessellationSettings,
    TriangleFace,
    tessellate_cylinder,
    tessellate_sphere,
)
from shapein3d.geometry import _distance
from shapein3d.geometry import distance as distance_module

CONVENTION = "shapein3d_rh_z_up_v1"
RAISED = ClearanceLimits(max_bvh_nodes=10**9, max_node_pairs=10**9, max_exact_tests=10**9, max_queue_entries=10**9)


def moved(m: Mesh3D, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> Mesh3D:
    return m.model_copy(update={"vertices": tuple(Vector3D(x=v.x + x, y=v.y + y, z=v.z + z) for v in m.vertices)})


def grid(cells: int, z: float, offset: float) -> Mesh3D:
    vertices = [Vector3D(x=i + offset, y=j + offset, z=z) for j in range(cells + 1) for i in range(cells + 1)]
    faces = []
    for j in range(cells):
        for i in range(cells):
            a = j * (cells + 1) + i
            b, c, d = a + 1, a + cells + 2, a + cells + 1
            faces += [TriangleFace(v0=a, v1=b, v2=c), TriangleFace(v0=a, v1=c, v2=d)]
    return Mesh3D(vertices=tuple(vertices), faces=tuple(faces), unit=LengthUnit.MM, coordinate_convention=CONVENTION)


def fixtures(name: str) -> tuple[Mesh3D, Mesh3D]:
    if name == "sphere":
        a = tessellate_sphere(1.0, TessellationSettings(sphere_rings=50, sphere_sectors=100))
        return a, moved(a, 3.0)
    if name == "plates":
        return grid(60, 0.0, 0.0), grid(60, 1.0, 0.5)
    if name == "cylinders":
        a = tessellate_cylinder(5, 10, TessellationSettings(cylinder_segments=256))
        return a, moved(a, z=11.0)
    raise ValueError(name)


CASES = ("sphere", "plates", "cylinders")


def measure(name: str) -> dict[str, object]:
    a, b = fixtures(name)
    start = time.perf_counter()
    for m in (a, b):
        distance_module._MeshData(m).build()
    build_seconds = time.perf_counter() - start
    (_, _), _, bits = _distance.scale_pair([(v.x, v.y, v.z) for v in a.vertices], [(v.x, v.y, v.z) for v in b.vertices])
    row: dict[str, object] = {
        "case": name,
        "faces": [a.face_count, b.face_count],
        "coordinate_bits": bits,
        "rational_bits_bound": _distance.rational_bits_bound(bits),
        "bvh_build_seconds": round(build_seconds, 3),
    }
    for label, limits in (("default", None), ("raised", RAISED)):
        start = time.perf_counter()
        result = ClearanceSession(limits).measure(a, b)
        elapsed = time.perf_counter() - start
        exact = result.exact_squared_distance
        row[label] = {
            "status": result.status.value,
            "reason": result.reason.value if result.reason else None,
            "lower_squared_distance": result.lower_squared_distance,
            "upper_squared_distance": result.upper_squared_distance,
            "exact_squared_distance": exact,
            "exact_bits": None if exact is None else [exact[0].bit_length(), exact[1].bit_length()],
            "approximate_distance": result.approximate_distance,
            "closest_faces": result.closest_faces,
            "bvh_nodes": result.bvh_nodes,
            "node_pairs": result.node_pairs,
            "exact_tests": result.exact_tests,
            "queue_peak": result.queue_peak,
            "seconds": round(elapsed, 3),
        }
        if result.is_complete:
            break
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", default=",".join(CASES))
    parser.add_argument("--json", default=None)
    args = parser.parse_args()
    print(f"shapein3d {shapein3d.__file__}; Python {platform.python_version()} on {platform.system()}", file=sys.stderr)
    rows = [measure(name) for name in args.cases.split(",")]
    text = json.dumps(rows, indent=2)
    print(text)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")


if __name__ == "__main__":
    main()
