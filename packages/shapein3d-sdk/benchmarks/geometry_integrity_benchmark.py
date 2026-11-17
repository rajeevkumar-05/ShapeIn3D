"""Benchmark of ShapeIn3D's geometry integrity analyses. Not part of the unit tests.

Run it from the repository root with the interpreter that has the SDK installed::

    .venv\\Scripts\\python.exe packages\\shapein3d-sdk\\benchmarks\\geometry_integrity_benchmark.py
    .venv\\Scripts\\python.exe packages\\shapein3d-sdk\\benchmarks\\geometry_integrity_benchmark.py --sizes 1000,5000 --cases sphere,sheet --repeat 3
    .venv\\Scripts\\python.exe packages\\shapein3d-sdk\\benchmarks\\geometry_integrity_benchmark.py --memory --predicates --json results.json

To measure another version of the SDK, put its ``src`` directory first on ``PYTHONPATH``; the script
prints which ``shapein3d`` it imported. The script uses only public APIs plus the counters that the
private ``_Run`` class keeps (``bbox_checks``, ``pair_tests`` and, in newer versions, ``grid_entries``),
so it runs against older versions too.

Every mesh is generated in pure Python from fixed parameters and fixed random seeds, so the same
command measures the same triangles on every machine. Timings depend on the machine; counts do not.

Options
-------
``--sizes``       Comma separated target face counts (default 1000,5000,10000,20000,50000).
``--cases``       Comma separated case names (default: all). See ``CASES``.
``--repeat``      Timings are the best of this many runs (default 1; counts are identical on every run).
``--memory``      Also measure the peak Python memory of the analysis with ``tracemalloc`` (a separate, slower run).
``--predicates``  Also count calls of the exact predicates (a separate, slower run): ``classify`` (pairs classified),
                  ``side`` and ``orient2d`` (predicate evaluations), ``exact_side_fallback`` (evaluations the float
                  filter could not decide) and ``integer_conversions`` (those that needed big-integer arithmetic).
``--json PATH``   Write the results as JSON.
``--limit-scale`` Multiply every ``IntegrityLimits`` default so large cases can finish (default 1000: effectively unbounded).
"""

import argparse
import json
import math
import platform
import random
import sys
import time
import tracemalloc

import shapein3d
from shapein3d.contracts import Vector3D
from shapein3d.geometry import IntegrityLimits, Mesh3D, TriangleFace, analyze_self_intersections
from shapein3d.geometry import _exact
from shapein3d.geometry import intersections as _intersections

CONVENTION = "shapein3d_rh_z_up_v1"


def build(vertices: list[tuple[float, float, float]], faces: list[tuple[int, int, int]]) -> Mesh3D:
    return Mesh3D(
        vertices=tuple(Vector3D(x=x, y=y, z=z) for x, y, z in vertices),
        faces=tuple(TriangleFace(v0=a, v1=b, v2=c) for a, b, c in faces),
        unit="mm",
        coordinate_convention=CONVENTION,
    )


# -- generators ----------------------------------------------------------------------


def uv_sphere_parts(lat: int, lon: int, radius: float = 1.0, centre=(0.0, 0.0, 0.0)):  # type: ignore[no-untyped-def]
    """A closed, outward wound UV sphere with ``2 * lon * (lat - 1)`` faces."""
    vertices = [(centre[0], centre[1], centre[2] + radius)]
    for i in range(1, lat):
        theta = math.pi * i / lat
        for j in range(lon):
            phi = 2 * math.pi * j / lon
            vertices.append((
                centre[0] + radius * math.sin(theta) * math.cos(phi),
                centre[1] + radius * math.sin(theta) * math.sin(phi),
                centre[2] + radius * math.cos(theta),
            ))
    vertices.append((centre[0], centre[1], centre[2] - radius))
    south = len(vertices) - 1
    ring = lambda i, j: 1 + (i - 1) * lon + (j % lon)  # noqa: E731
    faces = []
    for j in range(lon):
        faces.append((0, ring(1, j), ring(1, j + 1)))
    for i in range(1, lat - 1):
        for j in range(lon):
            a, b, c, d = ring(i, j), ring(i + 1, j), ring(i + 1, j + 1), ring(i, j + 1)
            faces += [(a, b, c), (a, c, d)]
    for j in range(lon):
        faces.append((south, ring(lat - 1, j + 1), ring(lat - 1, j)))
    return vertices, faces


def merge(parts):  # type: ignore[no-untyped-def]
    vertices, faces = [], []
    for v, f in parts:
        offset = len(vertices)
        vertices += v
        faces += [(a + offset, b + offset, c + offset) for a, b, c in f]
    return vertices, faces


def sphere_for(faces_wanted: int):  # type: ignore[no-untyped-def]
    lat = max(3, round(math.sqrt(faces_wanted / 4)))
    return uv_sphere_parts(lat, 2 * lat)


def sheet_parts(n: int, height=lambda x, y: 0.0):  # type: ignore[no-untyped-def]
    vertices = [(float(x), float(y), height(x, y)) for y in range(n + 1) for x in range(n + 1)]
    faces = []
    for y in range(n):
        for x in range(n):
            a = y * (n + 1) + x
            faces += [(a, a + 1, a + n + 2), (a, a + n + 2, a + n + 1)]
    return vertices, faces


def sphere(faces_wanted: int) -> Mesh3D:
    return build(*sphere_for(faces_wanted))


def flat_sheet(faces_wanted: int) -> Mesh3D:
    return build(*sheet_parts(max(1, round(math.sqrt(faces_wanted / 2)))))


def rough_surface(faces_wanted: int) -> Mesh3D:
    """A seeded, irregular height field: smooth waves plus vertex noise, so triangles differ in size and tilt."""
    rng = random.Random(8128)
    n = max(1, round(math.sqrt(faces_wanted / 2)))
    noise = {}
    vertices, faces = sheet_parts(n, lambda x, y: 3.0 * math.sin(x / 7.0) * math.cos(y / 5.0))
    out = []
    for index, (x, y, z) in enumerate(vertices):
        noise[index] = (rng.uniform(-0.3, 0.3), rng.uniform(-0.3, 0.3), rng.uniform(-0.3, 0.3))
        out.append((x + noise[index][0], y + noise[index][1], z + noise[index][2]))
    return build(out, faces)


def many_components(faces_wanted: int) -> Mesh3D:
    """Many separate small spheres on a lattice."""
    each = sphere_for(200)
    count = max(1, faces_wanted // len(each[1]))
    side = math.ceil(count ** (1 / 3))
    parts = []
    for k in range(count):
        centre = (3.0 * (k % side), 3.0 * ((k // side) % side), 3.0 * (k // (side * side)))
        parts.append(uv_sphere_parts(10, 20, 1.0, centre))
    return build(*merge(parts))


def distributed(faces_wanted: int) -> Mesh3D:
    """Uneven spatial distribution: half the spheres packed tightly, the rest scattered very far apart."""
    rng = random.Random(4096)
    template = uv_sphere_parts(10, 20)
    count = max(2, faces_wanted // len(template[1]))
    parts = []
    for k in range(count):
        if k < count // 2:
            centre = (2.5 * (k % 8), 2.5 * ((k // 8) % 8), 2.5 * (k // 64))
        else:
            centre = (1000.0 * rng.uniform(1, 50), 1000.0 * rng.uniform(1, 50), 1000.0 * rng.uniform(1, 50))
        parts.append(uv_sphere_parts(10, 20, 1.0, centre))
    return build(*merge(parts))


def nested_spheres(faces_wanted: int) -> Mesh3D:
    """Concentric spheres: bounding boxes overlap heavily, yet no surfaces meet."""
    template = uv_sphere_parts(12, 24)
    count = max(2, faces_wanted // len(template[1]))
    return build(*merge([uv_sphere_parts(12, 24, 1.0 + 0.5 * k) for k in range(count)]))


def big_triangle_and_small(faces_wanted: int) -> Mesh3D:
    """One enormous triangle whose bounding box covers the whole sheet but whose surface is far above it."""
    vertices, faces = sheet_parts(max(1, round(math.sqrt(faces_wanted / 2))))
    n = len(vertices)
    vertices += [(-5000.0, -5000.0, 0.0), (5000.0, -5000.0, 0.0), (0.0, 5000.0, 5000.0)]
    faces.append((n, n + 1, n + 2))
    return build(vertices, faces)


def random_triangles(faces_wanted: int) -> Mesh3D:
    """Adversarial: seeded random triangles in the unit cube. Huge bounding boxes, countless real crossings."""
    rng = random.Random(77)
    vertices = [(rng.random(), rng.random(), rng.random()) for _ in range(3 * faces_wanted)]
    return build(vertices, [(3 * k, 3 * k + 1, 3 * k + 2) for k in range(faces_wanted)])


def needles(faces_wanted: int) -> Mesh3D:
    """Adversarial: thin triangles radiating from one point. Their bounding boxes all overlap near the centre."""
    rng = random.Random(5)
    vertices = [(0.0, 0.0, 0.0)]
    faces = []
    for _ in range(faces_wanted):
        direction = [rng.gauss(0, 1) for _ in range(3)]
        norm = math.sqrt(sum(c * c for c in direction))
        end = [100.0 * c / norm for c in direction]
        tip = [e + rng.uniform(-0.01, 0.01) for e in end]
        vertices += [tuple(end), tuple(tip)]  # type: ignore[arg-type]
        faces.append((0, len(vertices) - 2, len(vertices) - 1))
    return build(vertices, faces)


CASES = {
    "sphere": sphere,
    "sheet": flat_sheet,
    "rough": rough_surface,
    "components": many_components,
    "distributed": distributed,
    "nested": nested_spheres,
    "giant": big_triangle_and_small,
    "random": random_triangles,
    "needles": needles,
}
ADVERSARIAL_CAP = {"random": 1000, "needles": 2000}  # their work grows quadratically, so they are capped


# -- measurement ----------------------------------------------------------------------


def run_once(mesh: Mesh3D, limits: IntegrityLimits):  # type: ignore[no-untyped-def]
    run = _intersections._Run(mesh, limits)
    started = time.perf_counter()
    analysis = run.execute()
    return analysis, run, time.perf_counter() - started


def counted_predicates(mesh: Mesh3D, limits: IntegrityLimits) -> dict[str, int]:
    counts = {"classify": 0, "side": 0, "exact_side_fallback": 0, "integer_conversions": 0, "orient2d": 0}
    originals = {name: getattr(_exact, name) for name in ("classify", "side", "_exact_side", "_integers", "orient2d")}

    def wrap(name: str, key: str):  # type: ignore[no-untyped-def]
        def inner(*args, **kwargs):  # type: ignore[no-untyped-def]
            counts[key] += 1
            return originals[name](*args, **kwargs)

        return inner

    for name, key in (
        ("classify", "classify"),
        ("side", "side"),
        ("_exact_side", "exact_side_fallback"),
        ("_integers", "integer_conversions"),
        ("orient2d", "orient2d"),
    ):
        setattr(_exact, name, wrap(name, key))
    try:
        analyze_self_intersections(mesh, limits=limits)
    finally:
        for name, function in originals.items():
            setattr(_exact, name, function)
    return counts


def measure(name: str, size: int, args: argparse.Namespace) -> dict:  # type: ignore[type-arg]
    mesh = CASES[name](size)
    scale = args.limit_scale
    limits = IntegrityLimits(
        max_faces=100_000 * scale, max_pair_tests=500_000 * scale, max_bbox_checks=30_000_000 * scale,
        max_grid_entries=2_000_000 * scale, max_vertex_checks=10_000_000 * scale,
    )
    best = None
    for _ in range(args.repeat):
        analysis, run, seconds = run_once(mesh, limits)
        best = seconds if best is None else min(best, seconds)
    row = {
        "case": name,
        "faces": mesh.face_count,
        "status": analysis.status.value,
        "reason": analysis.reason.value if analysis.reason else None,
        "candidate_pairs": analysis.candidate_pair_count,
        "bbox_checks": run.bbox_checks,
        "grid_entries": getattr(run, "grid_entries", None),
        "crossing": analysis.crossing_count,
        "overlapping": analysis.overlapping_count,
        "touching": analysis.touching_count,
        "seconds": round(best, 3),
    }
    if args.memory:
        tracemalloc.start()
        analyze_self_intersections(mesh, limits=limits)
        row["peak_mib"] = round(tracemalloc.get_traced_memory()[1] / 2**20, 1)
        tracemalloc.stop()
    if args.predicates:
        row.update(counted_predicates(mesh, limits))
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sizes", default="1000,5000,10000,20000,50000")
    parser.add_argument("--cases", default=",".join(CASES))
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--memory", action="store_true")
    parser.add_argument("--predicates", action="store_true")
    parser.add_argument("--json")
    parser.add_argument("--limit-scale", type=int, default=1000)
    args = parser.parse_args()

    print(f"python {platform.python_version()} on {platform.platform()} ({platform.processor() or 'unknown cpu'})")
    print(f"shapein3d imported from {shapein3d.__file__}")
    rows = []
    for name in args.cases.split(","):
        for size in (int(s) for s in args.sizes.split(",")):
            if size > ADVERSARIAL_CAP.get(name, size):
                continue
            row = measure(name, size, args)
            rows.append(row)
            extra = "".join(f" {k}={row[k]}" for k in ("peak_mib", "classify", "side", "exact_side_fallback", "integer_conversions", "orient2d") if k in row)
            print(
                f"{row['case']:<12}{row['faces']:>8} faces  {row['status']:<13}{str(row['reason'] or ''):<14}"
                f"pairs={row['candidate_pairs']:<9}bbox={row['bbox_checks']:<10}grid={row['grid_entries']!s:<9}"
                f"X={row['crossing']} O={row['overlapping']} T={row['touching']}  {row['seconds']:>8.3f}s{extra}",
                flush=True,
            )
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump({"python": platform.python_version(), "platform": platform.platform(), "rows": rows}, handle, indent=1)


if __name__ == "__main__":
    sys.exit(main())
