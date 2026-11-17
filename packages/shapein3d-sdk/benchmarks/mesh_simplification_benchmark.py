"""Benchmark of ShapeIn3D's mesh simplification. Not part of the unit tests.

Run it from the repository root with the interpreter that has the SDK installed::

    .venv\\Scripts\\python.exe packages\\shapein3d-sdk\\benchmarks\\mesh_simplification_benchmark.py
    .venv\\Scripts\\python.exe packages\\shapein3d-sdk\\benchmarks\\mesh_simplification_benchmark.py --sizes 1000,10000 --cases sphere,sheet --memory
    .venv\\Scripts\\python.exe packages\\shapein3d-sdk\\benchmarks\\mesh_simplification_benchmark.py --compare-fast-simplification

Every mesh is generated in pure Python from fixed parameters and fixed seeds, so the same command
simplifies the same triangles on every machine. Timings depend on the machine; counts and quality
numbers do not.

For each case, size and goal it reports the input and output face counts, the reduction, the time
of ``QuadricSimplificationKernel.simplify_mesh``, the time of the input readiness check plus the
output measurements (``validation``), the time of the sampled surface deviation (``assessment``),
and the quality: relative Hausdorff estimate, relative volume change (closed meshes) and whether
topology was preserved.

Options
-------
``--sizes``     Comma separated approximate input face counts (default 1000,5000,20000,50000).
``--cases``     Comma separated case names (default: all). See ``CASES``.
``--goals``     Comma separated goals: ``r<ratio>`` for a reduction ratio or ``e<rel>`` for ``max_error`` as a
                fraction of the bounding-box diagonal (default r0.5,r0.9,r0.95).
``--samples``   Area samples per direction for the deviation (default 4096).
``--memory``    Also measure the peak Python memory of the simplification with ``tracemalloc`` (a separate run).
``--compare-fast-simplification``  Also run the optional ``fast-simplification`` package (if installed) on the
                same input and assess its output with the same SDK measurements. It is not an SDK dependency.
``--json PATH`` Write the results as JSON.
"""

import argparse
import json
import math
import platform
import random
import sys
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import shapein3d  # noqa: E402
from geometry_integrity_benchmark import build, many_components, rough_surface, sheet_parts, sphere  # noqa: E402
from shapein3d.geometry import (  # noqa: E402
    Mesh3D,
    MeshSimplificationRequest,
    QuadricSimplificationKernel,
    ReadinessProfile,
    SimplificationQualityPolicy,
    assess_simplification,
    check_operation_readiness,
)
from shapein3d.geometry.simplification import measure_mesh  # noqa: E402

# -- generators ------------------------------------------------------------------------------


def flat_sheet(faces_wanted: int) -> Mesh3D:
    return build(*sheet_parts(max(1, round(math.sqrt(faces_wanted / 2)))))


def architectural(faces_wanted: int) -> Mesh3D:
    """A closed 4 x 3 x 2.5 box whose six sides are fine grids: large planes meeting at sharp edges."""
    n = max(1, round(math.sqrt(faces_wanted / 12)))
    size = (4.0, 3.0, 2.5)
    index: dict[tuple[int, int, int], int] = {}
    vertices: list[tuple[float, float, float]] = []

    def v(i: int, j: int, k: int) -> int:
        if (i, j, k) not in index:
            index[(i, j, k)] = len(vertices)
            vertices.append((size[0] * i / n, size[1] * j / n, size[2] * k / n))
        return index[(i, j, k)]

    faces: list[tuple[int, int, int]] = []

    def quad(a: int, b: int, c: int, d: int) -> None:
        faces.extend(((a, b, c), (a, c, d)))

    for s in range(n):
        for t in range(n):
            quad(v(s, t, 0), v(s, t + 1, 0), v(s + 1, t + 1, 0), v(s + 1, t, 0))
            quad(v(s, t, n), v(s + 1, t, n), v(s + 1, t + 1, n), v(s, t + 1, n))
            quad(v(s, 0, t), v(s + 1, 0, t), v(s + 1, 0, t + 1), v(s, 0, t + 1))
            quad(v(s, n, t), v(s, n, t + 1), v(s + 1, n, t + 1), v(s + 1, n, t))
            quad(v(0, s, t), v(0, s, t + 1), v(0, s + 1, t + 1), v(0, s + 1, t))
            quad(v(n, s, t), v(n, s + 1, t), v(n, s + 1, t + 1), v(n, s, t + 1))
    return build(vertices, faces)


def thin_plate(faces_wanted: int) -> Mesh3D:
    """The architectural box flattened to 1 x 1 x 0.01: a thin structure."""
    box = architectural(faces_wanted)
    return build([(v.x / 4.0, v.y / 3.0, v.z * 0.004) for v in box.vertices], [f.indices for f in box.faces])


def irregular(faces_wanted: int) -> Mesh3D:
    """A UV sphere with every vertex moved radially by up to 8 percent (seeded)."""
    base = sphere(faces_wanted)
    rng = random.Random(4242)
    return build([tuple(c * (1.0 + rng.uniform(-0.08, 0.08)) for c in v.to_tuple()) for v in base.vertices], [f.indices for f in base.faces])  # type: ignore[misc]


CASES = {
    "sphere": sphere,
    "sheet": flat_sheet,
    "architectural": architectural,
    "components": many_components,
    "thin": thin_plate,
    "irregular": irregular,
    "rough": rough_surface,
}


# -- measurement ------------------------------------------------------------------------------


def diagonal(mesh: Mesh3D) -> float:
    box = mesh.bounds
    assert box is not None
    return math.dist(box.min_corner.to_tuple(), box.max_corner.to_tuple())


def request_for(mesh: Mesh3D, goal: str, features: bool) -> MeshSimplificationRequest:
    extra = {"feature_angle_degrees": 30.0} if features else {}
    if goal.startswith("r"):
        return MeshSimplificationRequest(mesh=mesh, target_reduction_ratio=float(goal[1:]), **extra)  # type: ignore[arg-type]
    return MeshSimplificationRequest(mesh=mesh, max_error=float(goal[1:]) * diagonal(mesh), **extra)  # type: ignore[arg-type]


def evaluate(request: MeshSimplificationRequest, output: Mesh3D, samples: int) -> dict:  # type: ignore[type-arg]
    started = time.perf_counter()
    check_operation_readiness(request.mesh, ReadinessProfile.MESH_SIMPLIFICATION_INPUT)
    measure_mesh(request.mesh)
    measure_mesh(output)
    validation = time.perf_counter() - started
    started = time.perf_counter()
    report = assess_simplification(request, output, policy=SimplificationQualityPolicy(surface_samples=samples))
    assessment = time.perf_counter() - started - validation  # assess_simplification measures both meshes again
    deviation = report.surface_deviation
    return {
        "output_faces": output.face_count,
        "reduction": round(report.face_reduction_ratio, 4),
        "validation_s": round(validation, 3),
        "assessment_s": round(max(assessment, 0.0), 3),
        "relative_hausdorff": None if deviation is None else deviation.relative_hausdorff_estimate,
        "relative_volume_change": report.relative_volume_change,
        "passed": report.passed,
        "violated": [c.constraint.value for c in report.violated],
        "output_watertight": report.output.topology.is_watertight,
        "output_non_manifold_edges": report.output.topology.non_manifold_edge_count,
        "output_degenerate_faces": report.output.degenerate_face_count,
    }


def peak_memory(kernel: QuadricSimplificationKernel, request: MeshSimplificationRequest) -> float:
    tracemalloc.start()
    kernel.simplify_mesh(request)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return peak / 2**20


def fast_simplification_mesh(request: MeshSimplificationRequest) -> Mesh3D | None:
    try:
        import fast_simplification  # type: ignore[import-not-found]
        import numpy
    except ImportError:
        return None
    vertices = numpy.array([v.to_tuple() for v in request.mesh.vertices], dtype=numpy.float64)
    faces = numpy.array([f.indices for f in request.mesh.faces], dtype=numpy.int64)
    target = request.resolved_target_face_count()
    if target is None:
        return None
    points, triangles = fast_simplification.simplify(vertices, faces, target_reduction=1 - target / len(faces))
    return build([tuple(p) for p in points.tolist()], [tuple(t) for t in triangles.tolist()])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sizes", default="1000,5000,20000,50000")
    parser.add_argument("--cases", default=",".join(CASES))
    parser.add_argument("--goals", default="r0.5,r0.9,r0.95")
    parser.add_argument("--samples", type=int, default=4096)
    parser.add_argument("--memory", action="store_true")
    parser.add_argument("--compare-fast-simplification", action="store_true")
    parser.add_argument("--json")
    args = parser.parse_args()

    print(f"shapein3d from {Path(shapein3d.__file__).parent}")
    print(f"Python {platform.python_version()} on {platform.platform()} ({platform.processor()})")
    kernel = QuadricSimplificationKernel()
    rows = []
    header = (
        f"{'case':<14}{'faces':>8} {'goal':<7}{'out':>8}{'reduc':>7}{'simplify':>10}{'valid':>8}{'assess':>8}"
        f"{'rel.haus':>10}{'rel.vol':>9}{'mem MiB':>9}  ok"
    )
    print(header)
    for name in args.cases.split(","):
        for size in (int(s) for s in args.sizes.split(",")):
            mesh = CASES[name](size)
            features = name in ("architectural", "thin")
            for goal in args.goals.split(","):
                request = request_for(mesh, goal, features)
                started = time.perf_counter()
                output = kernel.simplify_mesh(request)
                elapsed = time.perf_counter() - started
                row = {"engine": "shapein3d-quadric", "case": name, "input_faces": mesh.face_count, "goal": goal, "features": features, "simplify_s": round(elapsed, 3)}
                row.update(evaluate(request, output, args.samples))
                row["peak_memory_mib"] = round(peak_memory(kernel, request), 1) if args.memory else None
                rows.append(row)
                print(_line(row))
                if args.compare_fast_simplification and goal.startswith("r"):
                    plain = request_for(mesh, goal, False)
                    started = time.perf_counter()
                    other = fast_simplification_mesh(plain)
                    if other is None:
                        print("  fast-simplification is not installed")
                        continue
                    other_row = {"engine": "fast-simplification", "case": name, "input_faces": mesh.face_count, "goal": goal, "features": False, "simplify_s": round(time.perf_counter() - started, 3), "peak_memory_mib": None}
                    other_row.update(evaluate(plain, other, args.samples))
                    rows.append(other_row)
                    print(_line({**other_row, "case": "  fast-simp"}))
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=2), encoding="utf-8")


def _line(row: dict) -> str:  # type: ignore[type-arg]
    def fmt(value: object, digits: int) -> str:
        return "-" if value is None else f"{value:.{digits}g}" if isinstance(value, float) else str(value)

    return (
        f"{row['case']:<14}{row['input_faces']:>8} {row['goal']:<7}{row['output_faces']:>8}{row['reduction']:>7.3f}"
        f"{row['simplify_s']:>9.2f}s{row['validation_s']:>7.2f}s{row['assessment_s']:>7.2f}s"
        f"{fmt(row['relative_hausdorff'], 3):>10}{fmt(row['relative_volume_change'], 3):>9}{fmt(row['peak_memory_mib'], 4):>9}  "
        f"{'yes' if row['passed'] else 'NO ' + ','.join(row['violated'])}"
        + ("" if row["output_non_manifold_edges"] == 0 and row["output_degenerate_faces"] == 0 else f" (non-manifold edges {row['output_non_manifold_edges']}, zero-area {row['output_degenerate_faces']})")
    )


if __name__ == "__main__":
    main()
