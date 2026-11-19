"""Cross-platform determinism: what is bit-exact everywhere, what is bounded, and what depends on an engine.

The SDK's results fall into three groups (see ``scripts/determinism_report.py``, which computes them):

1. Bit-exact on every platform. Results that use only IEEE 754 basic operations, exact rational
   arithmetic, ``math.fsum``, float ``repr`` and ``struct``: box tessellation, translation and scaling,
   unit conversion, the canonical mesh digest, plan compilation, exporters, readers and measurements, and
   spatial composition of boxes from text (parse, place, execute), the exact interference and clearance
   reports of an assembly, and since M015 (ADR-007) sphere and cylinder tessellation and rotations, whose sines
   and cosines the SDK rounds correctly itself instead of calling the platform's C library.
   ``ExactResultTests`` pins their SHA-256 digests; the same values must come out on Windows and Linux.
2. Bounded (C library). Empty since M015. ``LibmBoundTests`` still checks curved coordinates and rotations
   against a reference computed with ``decimal``, within the error bound derived below; it was the bound
   for ``math.sin`` and ``math.cos`` and remains a second, independent check of the correctly rounded values.
3. Engine-dependent. Manifold3D Boolean results are checked by measurement within a tolerance
   (``EngineToleranceTests``); their bytes are not pinned.

``RepeatabilityTests`` runs the report in fresh interpreters with different hash seeds: on one platform
every group must give identical bytes.
"""

import importlib.util
import json
import math
import os
import subprocess
import sys
import unittest
from decimal import Decimal, localcontext
from pathlib import Path
from types import ModuleType

from shapein3d.contracts import Transform3D, Vector3D
from shapein3d.geometry import (
    DeterministicTransformKernel,
    MeshTransformRequest,
    TessellationSettings,
    measure_mesh,
    tessellate_box,
    tessellate_cylinder,
    tessellate_sphere,
)

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "determinism_report.py"
ENGINES = all(importlib.util.find_spec(name) is not None for name in ("numpy", "trimesh", "manifold3d"))


def load_report_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("determinism_report", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REPORT = load_report_module()

# Computed on Windows x64 (Python 3.12.10). They must be identical on every platform: a difference is a
# determinism bug to investigate, not a value to update.
PINNED_EXACT = {
    "assembly.base.mesh_digest": "4f9705c3d631b77407989669ecf0903e92b1230a8b760277eda65fd183224f26",
    "assembly.block_1.mesh_digest": "4f2368ca4632d845211cde5f98fa04b47188b950fc8da2cb08976b3d99fc381e",
    "assembly.document": "e94fc4741784e76beb3ad6f1ac5555b2c870bef5ac9c486ed0cf397a674f90bf",
    "assembly.offsets": "-3.3000000000000003 1.0999999999999999 5.8 21.45 0.0 0.0 0.0 9.075 -4.699999999999999",
    "assembly.part.mesh_digest": "2c0e20b73fdaf3bc054b516f6d9cd3d104e3e2878bbef9f392d23be1662aa652",
    "assembly.plan.digest": "03597551d3989eae2f5275b26b052d61f32732894878d0705af670d6a09b510e",
    "box.in_inches.mesh_digest": "2c643a89e682c7f946bf18914bcefd2a3a926aeaf1eb90eeb9bfed29ecfe0593",
    "box.mesh_digest": "588013cb0c5757d51b615c6213058fbcdf4f29d33ff8609712322e12b196f239",
    "curved_plan.digest": "ec14eb26e261aba9fd4e29ba6b45766b5dd76a8d55610d2cc9025fcde26398cc",
    "exact_plan.digest": "f05c3d0b157c501283f0d1799ad4f0004a53fa60e94e2797f1859e3fefccc372",
    "exact_plan.part.glb": "e48096a5a658f426fc29a50fac565a71c66ce807e1cf678dc5f42a280fb923da",
    "exact_plan.part.measurements": "7040.0 19200.0 3.0 -1.125 -4.0",
    "exact_plan.part.mesh_digest": "5ea7072ec1efd3c21da9f726fdfd3aec9d48aa629ce823d18833bbe6c324f01a",
    "exact_plan.part.obj": "4acb90ec05c9d85371abc33ee90defc33552945c98da7f773a29156ad56ee0ac",
    "exact_plan.part.ply": "6e831f16b5c91a7df8eaa162c56f66e55c46d8068fda03396d3db7977fac1f62",
    "exact_plan.part.ply_ascii": "b55108748b30f793ce2510ea8608d12576b80e54fa0302f4409e3091f4f2af57",
    "exact_plan.part.ply_read_back": "5ea7072ec1efd3c21da9f726fdfd3aec9d48aa629ce823d18833bbe6c324f01a",
    "exact_plan.part.stl": "400dd2eaa3da54b76d096fb85ba94a1ea088459d7cdd60e28d631d19fb16ebdf",
    "exact_plan.part.stl_ascii": "7fe1e0358fef9b4dd3d06ec0a1009ccc9db0ffa2880414d348e8e9c936ca13de",
    "exact_plan.part.stl_read_back": "71cdc6a1bd7089d3b3a6d4c4212b377fcb3f70cea6513c1c65cd4f1d715acb3e",
    "interference.kinds": "base/block_1=intersecting base/part=touching base/shelf=separate block_1/part=contains block_1/shelf=separate part/shelf=separate",
    "interference.report": "38fc3ce41a690ee0a6fdca3c0c6564fedc257d6ca15ce4deed0e4b7d80beb38d",
    # M015 (additive): curved tessellation and a rotation, exact since sin and cos are correctly rounded by the SDK.
    "curved_plan.ball.glb": "03348e415783a01bb82ebde90f2f518e333bac9521121fe0c9bad6ae7a56d692",
    "curved_plan.ball.mesh_digest": "b35bd25679cc9a4a98485d33c64aaaffd0d59ff50af214c3acd7c0a0bf971b26",
    "curved_plan.ball.obj": "1eb7b3cc1683a636a7f567078f556f8c044e1fcbb579fa18eb1f643dadecb3ab",
    "curved_plan.ball.ply": "a1f987566fc1991f950bbb9e3c432db045ca21a747b234b828352fe438cd01f4",
    "curved_plan.ball.ply_ascii": "4ee515596a0ad370a71436c713836bd2cbb0ac4a46179be9fd1d1b6f7fd30e01",
    "curved_plan.ball.stl": "28c4de28f6a81af11106b2468b66249f21f55bcdc00b0d16339bd4a6dc05cbd8",
    "curved_plan.ball.stl_ascii": "00c9ab95e869d87eedb541029386fc51a750a932b447cd31953b7bc00cf22be6",
    "curved_plan.rod.measurements": "808.9576504716707 1123.7202548128992",
    "curved_plan.rod.mesh_digest": "bbfb155530bf060ded4ec8351bc87afc3467f5da20bbe2e723e0a6fa75358cde",
    "cylinder.mesh_digest": "ea9f0889f92e0035ea06073a7a8332d6d74b0b2bcdd752c4e7c7dece494441f0",
    "sphere.mesh_digest": "b35bd25679cc9a4a98485d33c64aaaffd0d59ff50af214c3acd7c0a0bf971b26",
    # M014-T02 (additive): the same assembly with a 2.5 mm clearance requirement and a 2.6 mm override for base/shelf.
    "clearance.report": "a6d09e2bd9c58296ba10277b0ee1468438fb93296d209daecd0468280e0fa77a",
    "clearance.summary": (
        "base/block_1=intersecting:2.5:violated:- base/part=touching:2.5:violated:- "
        "base/shelf=separate:2.6:violated:(25, 4)..(25, 4):28/117/7 "
        "block_1/part=contains:2.5:violated:(1, 4)..(1, 4):31/144/7 "
        "block_1/shelf=separate:2.5:satisfied:(125817491199152343153133164125225, 79228162514264337593543950336).."
        "(125817491199152343153133164125225, 79228162514264337593543950336):14/45/7 "
        "part/shelf=separate:2.5:satisfied:(34325, 16)..(34325, 16):20/45/16 outcome=failed"
    ),
}


class ExactResultTests(unittest.TestCase):
    """Group 1: bit-identical bytes on every platform."""

    def test_exact_results_equal_the_pinned_values(self) -> None:
        report = REPORT.build_report()
        self.assertEqual(report["exact"], PINNED_EXACT)

    def test_the_exact_part_has_the_analytic_shape(self) -> None:
        # 60 x 40 x 8 moved by (1.5, -2.25, 4) and scaled by (2, 0.5, -1): a 120 x 20 x 8 box centred on (3, -1.125, -4).
        self.assertEqual(PINNED_EXACT["exact_plan.part.measurements"], "7040.0 19200.0 3.0 -1.125 -4.0")

    def test_binary_ply_reads_back_to_the_identical_mesh(self) -> None:
        # Binary PLY stores doubles, so the read-back mesh has the same canonical digest as the exported one.
        self.assertEqual(PINNED_EXACT["exact_plan.part.ply_read_back"], PINNED_EXACT["exact_plan.part.mesh_digest"])

    def test_the_clearance_report_does_not_depend_on_input_order_or_repetition(self) -> None:
        first = REPORT.clearance_report()
        reversed_ = REPORT.clearance_report(reverse=True)
        again = REPORT.clearance_report()
        self.assertEqual(first.model_dump_json(), reversed_.model_dump_json())
        self.assertEqual(first.model_dump_json(), again.model_dump_json())
        self.assertEqual([(p.first, p.second) for p in first.pairs], sorted((p.first, p.second) for p in first.pairs))
        # the interference part of the clearance report is the M014-T01 report: pairs, kinds and checks are the same
        kinds = " ".join(f"{p.first}/{p.second}={p.kind.value}" for p in first.pairs)
        self.assertEqual(kinds, PINNED_EXACT["interference.kinds"])

    def test_the_clearance_summary_is_exact(self) -> None:
        # base/shelf are 2.5 mm apart (d2 = 25/4): the default 2.5 mm would be satisfied by equality, the override fails.
        self.assertIn("base/shelf=separate:2.6:violated:(25, 4)..(25, 4)", PINNED_EXACT["clearance.summary"])
        self.assertTrue(PINNED_EXACT["clearance.summary"].endswith("outcome=failed"))

    def test_compiling_curved_geometry_is_exact(self) -> None:
        # Compilation never evaluates sin or cos, so a plan with spheres, cylinders and rotations is pinned too.
        self.assertEqual(REPORT._plan(REPORT.curved_document()).digest.value, PINNED_EXACT["curved_plan.digest"])


def _taylor(x: Decimal, cosine: bool) -> Decimal:
    """sin or cos of ``x`` by its Taylor series in decimal arithmetic, independent of the C library."""
    with localcontext() as context:
        context.prec = 60
        term = Decimal(1) if cosine else x
        total, n = term, 0 if cosine else 1
        while True:
            term = -term * x * x / ((n + 1) * (n + 2))
            n += 2
            if total + term == total:
                return total
            total += term


def dsin(x: float) -> Decimal:
    return _taylor(Decimal(x), cosine=False)


def dcos(x: float) -> Decimal:
    return _taylor(Decimal(x), cosine=True)


# Error bounds. CPython's math.sin and math.cos come from the platform C library; glibc (Linux) and the
# Microsoft C runtime (Windows) are both accurate to within 1 ulp. A tessellated coordinate is built from
# at most two library results and two float multiplications, so its error is at most about 3 ulp of the
# radius; 4 ulp leaves room for the binade boundaries. A rotated coordinate is a sum of three products of
# matrix entries (each from sin and cos, within a few ulp) and the coordinates; 8 ulp of the largest
# coordinate covers it. Measured on Windows x64: 0.9 ulp (cylinder), 1.5 ulp (sphere), 1.0 ulp (rotation).
TESSELLATION_ULPS = 4
ROTATION_ULPS = 8


class LibmBoundTests(unittest.TestCase):
    """Group 2: platform-dependent last bits, bounded against a libm-free reference."""

    def assertWithin(self, got: float, reference: Decimal, bound: float, label: str) -> None:  # noqa: N802
        error = abs(Decimal(got) - reference)
        self.assertLessEqual(error, Decimal(bound), f"{label}: {got!r} differs from {reference} by {error}")

    def test_cylinder_vertices(self) -> None:
        for radius, segments in ((7.25, 64), (3.0, 32), (1e-3, 7), (250.0, 1024)):
            with self.subTest(radius=radius, segments=segments):
                mesh = tessellate_cylinder(radius, 2.0, TessellationSettings(cylinder_segments=segments))
                bound = TESSELLATION_ULPS * math.ulp(radius)
                for i in range(segments):
                    angle = 2 * math.pi * i / segments  # the SDK's angle, computed the same way
                    for vertex in (mesh.vertices[i], mesh.vertices[segments + i]):
                        self.assertWithin(vertex.x, Decimal(radius) * dcos(angle), bound, f"x of segment {i}")
                        self.assertWithin(vertex.y, Decimal(radius) * dsin(angle), bound, f"y of segment {i}")
                self.assertEqual((mesh.vertices[-2].z, mesh.vertices[-1].z), (-1.0, 1.0))

    def test_sphere_vertices(self) -> None:
        for radius, rings, sectors in ((7.25, 24, 40), (12.5, 16, 32), (0.5, 5, 3)):
            with self.subTest(radius=radius, rings=rings, sectors=sectors):
                mesh = tessellate_sphere(radius, TessellationSettings(sphere_rings=rings, sphere_sectors=sectors))
                bound = TESSELLATION_ULPS * math.ulp(radius)
                self.assertEqual((mesh.vertices[0].z, mesh.vertices[-1].z), (radius, -radius))
                position = 1
                for ring in range(1, rings):
                    theta = math.pi * ring / rings
                    ring_radius = Decimal(radius) * dsin(theta)
                    for sector in range(sectors):
                        phi = 2 * math.pi * sector / sectors
                        vertex = mesh.vertices[position]
                        position += 1
                        self.assertWithin(vertex.x, ring_radius * dcos(phi), bound, f"x at {ring}, {sector}")
                        self.assertWithin(vertex.y, ring_radius * dsin(phi), bound, f"y at {ring}, {sector}")
                        self.assertWithin(vertex.z, Decimal(radius) * dcos(theta), bound, f"z at {ring}, {sector}")

    def test_rotations(self) -> None:
        box = tessellate_box(4.0, 6.0, 10.0)
        largest = max(abs(c) for v in box.vertices for c in (v.x, v.y, v.z))
        bound = ROTATION_ULPS * math.ulp(largest)
        for axis, angle in (((0.0, 0.0, 1.0), math.pi / 2), ((1.0, 2.0, 3.0), 0.7), ((0.0, 1.0, 0.0), -2.5)):
            with self.subTest(axis=axis, angle=angle):
                transform = Transform3D.from_axis_angle(Vector3D(x=axis[0], y=axis[1], z=axis[2]), angle)
                turned = DeterministicTransformKernel().transform_mesh(MeshTransformRequest(mesh=box, transform=transform))
                with localcontext() as context:
                    context.prec = 60
                    exact_axis = [Decimal(a) for a in axis]
                    norm = sum(a * a for a in exact_axis).sqrt()
                    ux, uy, uz = (a / norm for a in exact_axis)
                    c, s = dcos(angle), dsin(angle)
                    t = 1 - c
                    rows = (
                        (t * ux * ux + c, t * ux * uy - s * uz, t * ux * uz + s * uy),
                        (t * ux * uy + s * uz, t * uy * uy + c, t * uy * uz - s * ux),
                        (t * ux * uz - s * uy, t * uy * uz + s * ux, t * uz * uz + c),
                    )
                    for before, after in zip(box.vertices, turned.vertices, strict=True):
                        point = (Decimal(before.x), Decimal(before.y), Decimal(before.z))
                        for got, row in zip((after.x, after.y, after.z), rows, strict=True):
                            reference = sum((entry * value for entry, value in zip(row, point, strict=True)), Decimal(0))
                            self.assertWithin(got, reference, bound, "rotated coordinate")

    def test_curved_measurements_match_the_inscribed_formulas(self) -> None:
        # Measurements add the coordinates exactly (math.fsum); a last-bit difference in a coordinate moves the
        # volume by far less than this relative tolerance.
        segments, radius, height = 48, 3.0, 40.0
        found = measure_mesh(tessellate_cylinder(radius, height, TessellationSettings(cylinder_segments=segments)))
        polygon = segments / 2 * radius**2 * math.sin(2 * math.pi / segments)
        side = 2 * radius * math.sin(math.pi / segments)
        assert found.signed_volume is not None and found.surface_area is not None
        self.assertTrue(math.isclose(found.signed_volume, polygon * height, rel_tol=1e-12))
        self.assertTrue(math.isclose(found.surface_area, 2 * polygon + segments * side * height, rel_tol=1e-12))


@unittest.skipUnless(ENGINES, "needs the geometry-mesh extra (numpy, trimesh, manifold3d)")
class EngineToleranceTests(unittest.TestCase):
    """Group 3: Manifold3D results, checked by measurement."""

    def test_boolean_difference_matches_the_analytic_solid(self) -> None:
        part = REPORT.boolean_mesh()
        found = measure_mesh(part)
        segments, radius = 32, 3.0
        polygon = segments / 2 * radius**2 * math.sin(2 * math.pi / segments)
        side = 2 * radius * math.sin(math.pi / segments)
        assert found.signed_volume is not None and found.surface_area is not None and found.bounding_box is not None
        self.assertTrue(math.isclose(found.signed_volume, 4000 - 10 * polygon, rel_tol=0, abs_tol=1e-6))
        self.assertTrue(math.isclose(found.surface_area, 1600 - 2 * polygon + segments * side * 10, rel_tol=1e-9))
        low, high = found.bounding_box.min_corner, found.bounding_box.max_corner
        for got, want in ((low.x, -10), (low.y, -10), (low.z, -5), (high.x, 10), (high.y, 10), (high.z, 5)):
            self.assertTrue(math.isclose(got, want, rel_tol=0, abs_tol=1e-9), (got, want))

    def test_boolean_is_repeatable_in_one_process(self) -> None:
        from shapein3d.geometry import mesh_digest

        self.assertEqual(mesh_digest(REPORT.boolean_mesh()), mesh_digest(REPORT.boolean_mesh()))


class RepeatabilityTests(unittest.TestCase):
    """Every group is identical across processes and hash seeds on one platform."""

    def run_report(self, seed: str) -> dict:
        environment = dict(os.environ, PYTHONHASHSEED=seed)
        completed = subprocess.run(
            [sys.executable, str(SCRIPT)], capture_output=True, text=True, env=environment, timeout=600, check=False
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        report: dict = json.loads(completed.stdout)
        return report

    def test_fresh_processes_with_different_hash_seeds_agree(self) -> None:
        first, second = self.run_report("0"), self.run_report("4242")
        in_process = REPORT.build_report()
        for group in ("exact", "libm", "engine"):
            with self.subTest(group=group):
                self.assertEqual(first[group], second[group])
                self.assertEqual(first[group], in_process[group])
        self.assertEqual(bool(first["engine"]), ENGINES)

    def test_compare_fails_only_on_exact_differences(self) -> None:
        report = REPORT.build_report()
        other = json.loads(json.dumps(report))
        # The libm group is empty since M015; a synthetic entry stands in for a C-library-dependent result.
        report["libm"]["probe.mesh_digest"] = "1" * 64
        other["libm"]["probe.mesh_digest"] = "0" * 64
        lines, differences = REPORT.compare(report, other)
        self.assertEqual(differences, [])
        self.assertIn("| libm | `probe.mesh_digest` | DIFFERENT |", lines)
        other["exact"]["box.mesh_digest"] = "0" * 64
        self.assertEqual(REPORT.compare(report, other)[1], ["box.mesh_digest"])


if __name__ == "__main__":
    unittest.main()
