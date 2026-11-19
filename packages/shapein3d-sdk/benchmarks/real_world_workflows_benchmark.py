"""Baseline timings of the three real-world workflows (M019). Not part of the tests; no threshold is enforced.

Run it from the repository root with the interpreter that has the SDK installed::

    python packages/shapein3d-sdk/benchmarks/real_world_workflows_benchmark.py
    python packages/shapein3d-sdk/benchmarks/real_world_workflows_benchmark.py --repeats 7 --json results.json

Workloads are the nominal designs of ``examples/real-world-workflows``, plus workflow A with its round parts
tessellated with 128 instead of 32 segments (fixed parameters, so every machine measures the same triangles; the
face counts are printed). Each stage is run ``--repeats`` times and the minimum and median
wall-clock times are reported, with the machine, the Python version and the SDK version. Timings depend on the
machine and its load: they are a baseline for later comparison on the same machine, not a claim about speed.

Stages:

- ``primitives``: creating and positioning every part (``build``), which includes the transforms;
- ``transform``: ``apply_mesh_transform`` of every part of the workflow by one rotation and translation;
- ``assembly``: merging the parts into one mesh (``merge_meshes``) and its digest;
- ``verification``: every check the workflow runs (part integrity and dimensions, interference, clearance);
- ``export``: export to every format the workflow uses, writing the files and validating each one independently;
- ``workflow`` (frame only): compile, execute, verify, assembly check and export in one ``GeometryGenerationWorkflow``.
"""

from __future__ import annotations

import argparse
import importlib
import json
import math
import os
import platform
import statistics
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "examples" / "real-world-workflows"))

import shapein3d  # noqa: E402
from shapein3d.contracts import Transform3D, Vector3D  # noqa: E402
from shapein3d.geometry import DeterministicTransformKernel, MeshTransformRequest, apply_mesh_transform, merge_meshes, mesh_digest  # noqa: E402

mounting = importlib.import_module("electronics_mounting")
enclosure = importlib.import_module("panel_enclosure")
frame = importlib.import_module("shelf_frame")

MOTION = Transform3D.from_axis_angle(Vector3D(x=0, y=0, z=1), math.pi / 6).then(Transform3D.from_translation(Vector3D(x=10, y=20, z=30)))


def timed(stage: Callable[[], object], repeats: int) -> dict[str, float]:
    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        stage()
        samples.append(time.perf_counter() - start)
    return {"min_s": min(samples), "median_s": statistics.median(samples)}


def transform_all(parts: dict) -> None:  # noqa: ANN001
    kernel = DeterministicTransformKernel()
    for mesh in parts.values():
        apply_mesh_transform(kernel, MeshTransformRequest(mesh=mesh, transform=MOTION))


def assemble(parts: dict) -> None:  # noqa: ANN001
    mesh_digest(merge_meshes(list(parts.values())))


def run(repeats: int) -> dict[str, object]:
    results: dict[str, object] = {}
    with tempfile.TemporaryDirectory() as directory:
        out = Path(directory)

        design_a = mounting.MountingDesign()
        parts_a = mounting.build(design_a)
        results["A electronics mounting"] = {
            "parts": len(parts_a),
            "faces": sum(m.face_count for m in parts_a.values()),
            "primitives": timed(lambda: mounting.build(design_a), repeats),
            "transform": timed(lambda: transform_all(parts_a), repeats),
            "assembly": timed(lambda: assemble(parts_a), repeats),
            "verification": timed(lambda: mounting.check(design_a, parts_a), repeats),
            "export": timed(lambda: mounting.export(parts_a, out / "a"), repeats),
        }

        # The same unit with finely tessellated round parts: a larger, still realistic workload.
        fine = mounting.MountingDesign(segments=128)
        parts_fine = mounting.build(fine)
        results["A electronics mounting, 128 segments"] = {
            "parts": len(parts_fine),
            "faces": sum(m.face_count for m in parts_fine.values()),
            "primitives": timed(lambda: mounting.build(fine), repeats),
            "transform": timed(lambda: transform_all(parts_fine), repeats),
            "assembly": timed(lambda: assemble(parts_fine), repeats),
            "verification": timed(lambda: mounting.check(fine, parts_fine), repeats),
            "export": timed(lambda: mounting.export(parts_fine, out / "a128"), repeats),
        }

        design_b = enclosure.EnclosureDesign()
        parts_b = enclosure.build(design_b)
        results["B panel enclosure"] = {
            "parts": len(parts_b),
            "faces": sum(m.face_count for m in parts_b.values()),
            "primitives": timed(lambda: enclosure.build(design_b), repeats),
            "transform": timed(lambda: transform_all(parts_b), repeats),
            "assembly": timed(lambda: assemble(parts_b), repeats),
            "verification": timed(lambda: enclosure.check(design_b, parts_b), repeats),
            "export": timed(lambda: enclosure.export(parts_b, out / "b"), repeats),
        }

        design_c = frame.FrameDesign()
        generated = frame.generate(design_c, out / "c0")
        parts_c = frame.meshes(generated)
        results["C shelf frame"] = {
            "parts": len(parts_c),
            "faces": sum(m.face_count for m in parts_c.values()),
            "transform": timed(lambda: transform_all(parts_c), repeats),
            "assembly": timed(lambda: assemble(parts_c), repeats),
            "verification": timed(lambda: frame.usable_height(design_c, parts_c), repeats),
            "workflow": timed(lambda: frame.generate(design_c, out / "c"), repeats),
        }
    return results


def environment() -> dict[str, object]:
    return {
        "sdk_version": shapein3d.__version__,
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or "unknown",
        "cpu_count": os.cpu_count(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repeats", type=int, default=5, help="Runs per stage (default 5).")
    parser.add_argument("--json", type=Path, help="Also write the results to this JSON file.")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")
    env = environment()
    results = run(args.repeats)
    print("environment: " + ", ".join(f"{k} {v}" for k, v in env.items()))
    print(f"repeats per stage: {args.repeats}; times in milliseconds (min / median)")
    for workflow, stages in results.items():
        assert isinstance(stages, dict)
        print(f"{workflow}: {stages['parts']} parts, {stages['faces']} faces")
        for stage, value in stages.items():
            if isinstance(value, dict):
                print(f"  {stage:<13} {value['min_s'] * 1000:9.1f} / {value['median_s'] * 1000:9.1f}")
    if args.json:
        args.json.write_text(json.dumps({"environment": env, "repeats": args.repeats, "results": results}, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
