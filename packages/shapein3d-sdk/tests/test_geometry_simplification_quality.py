"""Tests of the independent quality assessment of simplification (M008-T03).

``measure_surface_deviation`` is checked against values derived by hand and against brute force;
``assess_simplification`` and ``run_mesh_simplification`` are checked with the SDK kernel and with
fake kernels that return deliberately wrong results, so every constraint is seen to fail when it
should. Pure Python.
"""

import json
import math
import random
import unittest
from typing import Any

from pydantic import ValidationError

from geometry_samples import cube, mesh, translated
from simplification_samples import grid_sheet, icosphere, merged, noisy_sphere, open_hemisphere, scaled, subdivided_box
from shapein3d.contracts import ContentDigest
from shapein3d.geometry import (
    AnalysisStatus,
    GeometryKernelError,
    GeometryKernelErrorCode,
    IndeterminateReason,
    IntegrityLimits,
    KernelCapability,
    KernelInfo,
    Mesh3D,
    MeshSimplificationRequest,
    MeshSimplificationResult,
    QuadricSimplificationKernel,
    RequirementStatus,
    SimplificationConstraint,
    SimplificationQualityPolicy,
    assess_simplification,
    measure_surface_deviation,
    run_mesh_simplification,
)
from shapein3d.geometry.simplification import (
    SimplificationParameters,
    deviation as deviation_module,
    feature_edges,
    measure_mesh,
    mesh_digest,
    result as result_module,
)

Code = GeometryKernelErrorCode
C = SimplificationConstraint
KERNEL = QuadricSimplificationKernel()
FAST = SimplificationQualityPolicy(surface_samples=512)


class FakeKernel:
    """A simplification kernel that returns whatever it is told to, and counts its calls."""

    def __init__(self, produce: Any) -> None:
        self.produce = produce
        self.calls = 0

    @property
    def info(self) -> KernelInfo:
        return KernelInfo(kernel_id="fake-simplifier", version="0", capabilities=(KernelCapability.MESH_SIMPLIFICATION,))

    def simplify_mesh(self, request: MeshSimplificationRequest, /) -> Mesh3D:
        self.calls += 1
        return self.produce(request)


def moved(m: Mesh3D, dx: float, dy: float, dz: float) -> Mesh3D:
    return translated(m, dx, dy, dz)


# -- point to triangle ---------------------------------------------------------------------------


class PointTriangleDistanceTests(unittest.TestCase):
    A, B, Cc = (0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (0.0, 2.0, 0.0)

    def d(self, p: tuple[float, float, float]) -> float:
        return math.sqrt(deviation_module.point_triangle_distance2(p, self.A, self.B, self.Cc))

    def test_every_voronoi_region(self) -> None:
        cases = {
            (0.5, 0.5, 3.0): 3.0,  # above the face
            (0.5, 0.5, -1.5): 1.5,  # below the face
            (-1.0, -1.0, 0.0): math.sqrt(2.0),  # vertex A
            (3.0, -1.0, 0.0): math.sqrt(2.0),  # vertex B
            (-1.0, 3.0, 0.0): math.sqrt(2.0),  # vertex C
            (1.0, -2.0, 0.0): 2.0,  # edge AB
            (-3.0, 1.0, 0.0): 3.0,  # edge AC
            (2.0, 2.0, 0.0): math.sqrt(2.0),  # edge BC
            (1.0, 1.0, 0.0): 0.0,  # on edge BC
            (0.25, 0.25, 0.0): 0.0,  # inside
        }
        for p, expected in cases.items():
            with self.subTest(p=p):
                self.assertAlmostEqual(self.d(p), expected, places=12)

    def test_a_zero_area_triangle_is_its_edges(self) -> None:
        a, b, c = (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (3.0, 0.0, 0.0)
        self.assertAlmostEqual(math.sqrt(deviation_module.point_triangle_distance2((2.0, 1.0, 0.0), a, b, c)), 1.0)
        self.assertAlmostEqual(math.sqrt(deviation_module.point_triangle_distance2((4.0, 0.0, 0.0), a, b, c)), 1.0)
        self.assertEqual(deviation_module.point_triangle_distance2((5.0, 5.0, 5.0), a, a, a), 75.0)

    def test_against_dense_sampling_of_random_triangles(self) -> None:
        rng = random.Random(77)
        for _ in range(40):
            tri = [tuple(rng.uniform(-1, 1) for _ in range(3)) for _ in range(3)]
            p = tuple(rng.uniform(-2, 2) for _ in range(3))
            exact = math.sqrt(deviation_module.point_triangle_distance2(p, *tri))  # type: ignore[arg-type]
            best = math.inf
            n = 120
            for i in range(n + 1):
                for j in range(n + 1 - i):
                    u, v = i / n, j / n
                    q = tuple(tri[0][k] + u * (tri[1][k] - tri[0][k]) + v * (tri[2][k] - tri[0][k]) for k in range(3))
                    best = min(best, math.dist(p, q))
            self.assertLessEqual(exact, best + 1e-12)  # never larger than any point of the triangle
            self.assertLess(best - exact, 0.05)  # and the sampled minimum approaches it


# -- surface deviation -----------------------------------------------------------------------------


class SurfaceDeviationTests(unittest.TestCase):
    def test_identical_surfaces_are_zero_apart(self) -> None:
        for m in (icosphere(2), grid_sheet(5), cube()):
            d = measure_surface_deviation(m, m, surface_samples=256)
            self.assertTrue(d.is_complete)
            # Area samples are interpolated, so they sit within float rounding of the surface, not on it.
            for value in (d.forward_max, d.backward_max, d.hausdorff_estimate, d.relative_hausdorff_estimate):
                self.assertLess(value, 1e-14)  # type: ignore[operator]

    def test_a_parallel_offset_is_measured_exactly(self) -> None:
        sheet = grid_sheet(8)
        lifted = moved(sheet, 0.0, 0.0, 0.25)
        d = measure_surface_deviation(sheet, lifted, surface_samples=500)
        for value in (d.forward_max, d.forward_mean, d.forward_rms, d.backward_max, d.backward_mean, d.backward_rms, d.hausdorff_estimate):
            self.assertAlmostEqual(value, 0.25, places=12)  # type: ignore[arg-type]
        self.assertEqual(d.forward_sample_count, 500 + 81)
        self.assertAlmostEqual(d.relative_hausdorff_estimate, 0.25 / math.sqrt(2.0), places=12)  # type: ignore[arg-type]

    def test_a_scaled_cube_has_the_derived_one_sided_distances(self) -> None:
        small = cube()
        big = mesh([tuple(0.5 + 1.1 * (c - 0.5) for c in v.to_tuple()) for v in small.vertices], [f.indices for f in small.faces])
        d = measure_surface_deviation(small, big, surface_samples=2000)
        self.assertAlmostEqual(d.forward_max, 0.05, places=12)  # every point of the small cube is 0.05 from a face
        self.assertAlmostEqual(d.backward_max, 0.05 * math.sqrt(3.0), places=12)  # a corner of the big cube
        self.assertAlmostEqual(d.hausdorff_estimate, 0.05 * math.sqrt(3.0), places=12)

    def test_the_grid_search_finds_the_same_nearest_triangle_as_brute_force(self) -> None:
        rng = random.Random(2026)
        for target in (noisy_sphere(2, 0.1, 3), open_hemisphere(2), merged(icosphere(1), moved(grid_sheet(4), 3, 0, 0))):
            points = [v.to_tuple() for v in target.vertices]
            triangles = [tuple(points[i] for i in f.indices) for f in target.faces]
            area = sum(deviation_module._area(*t) for t in triangles)  # type: ignore[arg-type]
            surface = deviation_module._Surface(triangles, area)  # type: ignore[arg-type]
            budget = deviation_module._Budget(10**9)
            for _ in range(300):
                p = tuple(rng.uniform(-4.0, 6.0) for _ in range(3))
                brute = math.sqrt(min(deviation_module.point_triangle_distance2(p, *t) for t in triangles))  # type: ignore[arg-type]
                self.assertEqual(surface.distance(p, budget), brute)  # type: ignore[arg-type]

    def test_the_work_budget_gives_an_indeterminate_result(self) -> None:
        d = measure_surface_deviation(icosphere(3), icosphere(2), max_point_triangle_tests=50)
        self.assertIs(d.status, AnalysisStatus.INDETERMINATE)
        self.assertIs(d.reason, IndeterminateReason.WORK_BUDGET)
        self.assertIsNone(d.hausdorff_estimate)
        self.assertFalse(d.is_complete)

    def test_it_is_deterministic_and_seeded(self) -> None:
        a, b = noisy_sphere(3, 0.05, 1), icosphere(2)
        first = measure_surface_deviation(a, b, surface_samples=300, seed=5)
        self.assertEqual(first, measure_surface_deviation(a, b, surface_samples=300, seed=5))
        other = measure_surface_deviation(a, b, surface_samples=300, seed=6)
        self.assertNotEqual(first.forward_mean, other.forward_mean)
        self.assertAlmostEqual(first.forward_mean, other.forward_mean, delta=0.2 * first.forward_mean)  # type: ignore[arg-type]

    def test_it_is_invariant_under_power_of_two_scaling(self) -> None:
        a, b = noisy_sphere(2, 0.1, 2), icosphere(2)
        reference = measure_surface_deviation(a, b, surface_samples=200)
        for exponent in (-400, 400):
            factor = math.ldexp(1.0, exponent)
            d = measure_surface_deviation(scaled(a, factor), scaled(b, factor), surface_samples=200)
            self.assertEqual(d.hausdorff_estimate, reference.hausdorff_estimate * factor)  # type: ignore[operator]
            self.assertEqual(d.relative_hausdorff_estimate, reference.relative_hausdorff_estimate)

    def test_invalid_arguments(self) -> None:
        with self.assertRaises(TypeError):
            measure_surface_deviation("mesh", cube())  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            measure_surface_deviation(cube("mm"), cube("cm"))
        with self.assertRaises(ValueError):
            measure_surface_deviation(cube(), mesh([]))
        flat = mesh([(0, 0, 0), (1, 0, 0), (2, 0, 0)], [(0, 1, 2)])
        with self.assertRaises(ValueError):
            measure_surface_deviation(cube(), flat)
        for name, bad in (("surface_samples", 0), ("seed", -1), ("max_point_triangle_tests", 0), ("surface_samples", True), ("seed", 1.5)):
            with self.subTest(name=name, bad=bad), self.assertRaises(ValueError):
                measure_surface_deviation(cube(), cube(), **{name: bad})  # type: ignore[arg-type]


# -- the quality policy and measurements ---------------------------------------------------------


class PolicyTests(unittest.TestCase):
    def test_defaults_only_measure(self) -> None:
        policy = SimplificationQualityPolicy()
        self.assertTrue(policy.measure_surface_deviation)
        self.assertFalse(policy.check_self_intersection)
        self.assertFalse(policy.require_no_self_crossing)
        self.assertFalse(policy.require_target_reached)
        self.assertIsNone(policy.max_surface_deviation)
        self.assertIsNone(policy.max_relative_surface_deviation)
        self.assertIsNone(policy.max_relative_volume_change)
        self.assertEqual(policy.surface_samples, deviation_module.DEFAULT_SURFACE_SAMPLES)

    def test_a_threshold_without_its_measurement_is_a_contradiction(self) -> None:
        with self.assertRaisesRegex(ValidationError, "measure_surface_deviation"):
            SimplificationQualityPolicy(measure_surface_deviation=False, max_surface_deviation=0.1)
        with self.assertRaisesRegex(ValidationError, "measure_surface_deviation"):
            SimplificationQualityPolicy(measure_surface_deviation=False, max_relative_surface_deviation=0.1)
        with self.assertRaisesRegex(ValidationError, "check_self_intersection"):
            SimplificationQualityPolicy(require_no_self_crossing=True)

    def test_ranges(self) -> None:
        for field, bad in (
            ("surface_samples", 15), ("surface_samples", 1_000_001), ("sample_seed", -1), ("max_point_triangle_tests", 0),
            ("max_surface_deviation", 0.0), ("max_relative_surface_deviation", 1.5), ("max_relative_volume_change", -0.1),
            ("check_self_intersection", 1), ("surface_samples", 100.0),
        ):
            with self.subTest(field=field, bad=bad), self.assertRaises(ValidationError):
                SimplificationQualityPolicy(**{field: bad})  # type: ignore[arg-type]

    def test_round_trip(self) -> None:
        policy = SimplificationQualityPolicy(
            surface_samples=100, sample_seed=3, check_self_intersection=True, require_no_self_crossing=True,
            integrity_limits=IntegrityLimits(max_faces=10), max_relative_volume_change=0.01,
        )
        self.assertEqual(SimplificationQualityPolicy.model_validate_json(policy.model_dump_json()), policy)


class MeasurementTests(unittest.TestCase):
    def test_measurements_of_known_meshes(self) -> None:
        c = measure_mesh(cube())
        self.assertEqual((c.vertex_count, c.referenced_vertex_count, c.face_count), (8, 8, 12))
        self.assertEqual((c.euler_characteristic, c.boundary_loop_count), (2, 0))
        self.assertEqual(c.signed_volume, 1.0)
        self.assertAlmostEqual(c.surface_area, 6.0)
        s = measure_mesh(merged(grid_sheet(3), moved(grid_sheet(2), 5, 0, 0)))
        self.assertEqual((s.euler_characteristic, s.boundary_loop_count, s.topology.component_count), (2, 2, 2))
        self.assertIsNone(s.signed_volume)
        e = measure_mesh(mesh([(1, 2, 3)]))
        self.assertEqual((e.referenced_vertex_count, e.face_count, e.euler_characteristic), (0, 0, 0))
        self.assertIsNone(e.bounds)

    def test_feature_edges_of_a_cube(self) -> None:
        self.assertEqual(len(feature_edges(cube(), 30.0)), 12)  # the 6 face diagonals are flat
        self.assertEqual(len(feature_edges(cube(), 90.0)), 0)  # exactly 90 degrees is not more than 90
        self.assertEqual(feature_edges(grid_sheet(3), 1.0), [])
        for bad in (0, 180, -1, True, "30"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                feature_edges(cube(), bad)  # type: ignore[arg-type]

    def test_mesh_digest_identifies_stored_values(self) -> None:
        a = cube()
        self.assertEqual(mesh_digest(a), mesh_digest(cube()))
        self.assertIsInstance(mesh_digest(a), ContentDigest)
        self.assertEqual(len(mesh_digest(a).value), 64)
        self.assertNotEqual(mesh_digest(a), mesh_digest(cube("cm")))
        self.assertNotEqual(mesh_digest(a), mesh_digest(moved(a, 0, 0, 1e-12)))
        reordered = mesh([v.to_tuple() for v in a.vertices], [f.indices for f in reversed(a.faces)])
        self.assertNotEqual(mesh_digest(a), mesh_digest(reordered))  # same shape, other order: other identity
        with self.assertRaises(TypeError):
            mesh_digest("mesh")  # type: ignore[arg-type]


class AssessmentTests(unittest.TestCase):
    def test_a_good_simplification_of_a_sphere(self) -> None:
        sphere = icosphere(4)
        request = MeshSimplificationRequest(mesh=sphere, target_reduction_ratio=0.9)
        out = KERNEL.simplify_mesh(request)
        report = assess_simplification(request, out, policy=SimplificationQualityPolicy(check_self_intersection=True))
        self.assertTrue(report.passed)
        self.assertEqual([c.constraint for c in report.constraints], [C.OUTPUT_STRUCTURE, C.TOPOLOGY_PRESERVED])
        self.assertEqual(report.target_face_count, 512)
        self.assertTrue(report.target_reached)
        self.assertAlmostEqual(report.face_reduction_ratio, 1 - out.face_count / 5120)
        self.assertGreater(report.vertex_reduction_ratio, 0.85)
        self.assertLess(report.relative_volume_change, 0.02)  # type: ignore[operator]
        self.assertLess(report.relative_bounds_change, 0.01)  # type: ignore[operator]
        self.assertLess(report.surface_deviation.relative_hausdorff_estimate, 0.01)  # type: ignore[union-attr,operator]
        self.assertTrue(report.self_intersection.is_verified_crossing_free)  # type: ignore[union-attr]
        self.assertEqual(report.output.topology.component_count, 1)
        self.assertTrue(report.output.topology.is_watertight)

    def test_the_constraints_follow_the_request_and_policy(self) -> None:
        sheet = grid_sheet(10)
        request = MeshSimplificationRequest(
            mesh=sheet, target_reduction_ratio=0.8, preserve_boundary=True, feature_angle_degrees=20.0
        )
        out = KERNEL.simplify_mesh(request)
        policy = SimplificationQualityPolicy(
            surface_samples=300, require_target_reached=True, max_surface_deviation=1e-9, max_relative_surface_deviation=1e-9,
            check_self_intersection=True, require_no_self_crossing=True,
        )
        report = assess_simplification(request, out, policy=policy)
        self.assertEqual(
            [c.constraint for c in report.constraints],
            [C.OUTPUT_STRUCTURE, C.TOPOLOGY_PRESERVED, C.BOUNDARY_PRESERVED, C.FEATURES_PRESERVED, C.TARGET_FACE_COUNT,
             C.MAX_SURFACE_DEVIATION, C.MAX_RELATIVE_SURFACE_DEVIATION, C.NO_SELF_CROSSING],
        )
        self.assertTrue(report.passed, report.constraints)  # a flat sheet stays exactly in its plane
        target = report.get(C.TARGET_FACE_COUNT)
        assert target is not None
        self.assertEqual((target.measured, target.limit), (float(out.face_count), 40.0))
        no_topology = MeshSimplificationRequest(mesh=sheet, target_reduction_ratio=0.8, preserve_topology=False)
        self.assertIsNone(assess_simplification(no_topology, out, policy=FAST).get(C.TOPOLOGY_PRESERVED))

    def test_an_unreached_target_is_reported_and_only_fails_when_required(self) -> None:
        request = MeshSimplificationRequest(mesh=cube(), target_face_count=2)
        out = KERNEL.simplify_mesh(request)
        report = assess_simplification(request, out, policy=FAST)
        self.assertIs(report.target_reached, False)
        self.assertTrue(report.passed)
        strict = assess_simplification(request, out, policy=FAST.model_copy(update={"require_target_reached": True}))
        self.assertEqual([c.constraint for c in strict.violated], [C.TARGET_FACE_COUNT])

    def test_contradictions_between_request_and_policy(self) -> None:
        with self.assertRaisesRegex(ValueError, "max_error"):
            assess_simplification(
                MeshSimplificationRequest(mesh=cube(), max_error=0.1), cube(), policy=SimplificationQualityPolicy(measure_surface_deviation=False)
            )
        with self.assertRaisesRegex(ValueError, "closed"):
            assess_simplification(
                MeshSimplificationRequest(mesh=grid_sheet(2), target_face_count=4), grid_sheet(2),
                policy=SimplificationQualityPolicy(max_relative_volume_change=0.1),
            )
        with self.assertRaises(ValueError):
            assess_simplification(MeshSimplificationRequest(mesh=cube(), target_face_count=4), cube("cm"))
        with self.assertRaises(TypeError):
            assess_simplification(MeshSimplificationRequest(mesh=cube(), target_face_count=4), "mesh")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            assess_simplification("request", cube())  # type: ignore[arg-type]

    def test_the_report_is_reproducible(self) -> None:
        request = MeshSimplificationRequest(mesh=noisy_sphere(3, 0.05, 3), target_reduction_ratio=0.7)
        out = KERNEL.simplify_mesh(request)
        first = assess_simplification(request, out)
        self.assertEqual(first, assess_simplification(request, out))
        self.assertEqual(first.model_dump_json(), assess_simplification(request, out).model_dump_json())


# -- run_mesh_simplification: every constraint seen to fail ---------------------------------------------------


class RunTests(unittest.TestCase):
    def assertRejected(self, kernel: Any, request: MeshSimplificationRequest, constraint: SimplificationConstraint, policy: SimplificationQualityPolicy = FAST) -> None:
        with self.assertRaises(GeometryKernelError) as caught:
            run_mesh_simplification(kernel, request, policy=policy)
        self.assertIs(caught.exception.code, Code.INVALID_KERNEL_RESULT)
        self.assertEqual(caught.exception.hint, result_module.VIOLATION_HINTS[constraint])
        self.assertIn(result_module.VIOLATION_HINTS[constraint], str(caught.exception))

    def test_success_returns_the_mesh_with_its_record(self) -> None:
        request = MeshSimplificationRequest(mesh=icosphere(3), target_reduction_ratio=0.8)
        result = run_mesh_simplification(KERNEL, request, policy=FAST)
        self.assertIsInstance(result, MeshSimplificationResult)
        self.assertEqual(result.kernel, KERNEL.info)
        self.assertEqual(result.parameters, SimplificationParameters.from_request(request))
        self.assertEqual(result.parameters.target_reduction_ratio, 0.8)
        self.assertEqual(result.input_digest, mesh_digest(request.mesh))
        self.assertEqual(result.output_digest, mesh_digest(result.mesh))
        self.assertEqual(result.policy, FAST)
        self.assertTrue(result.quality.passed)
        self.assertEqual(MeshSimplificationResult.model_validate_json(result.model_dump_json()), result)
        self.assertNotIn("mesh", json.loads(result.parameters.model_dump_json()))
        self.assertEqual(run_mesh_simplification(KERNEL, request, policy=FAST), result)  # deterministic, no timestamps

    def test_output_structure(self) -> None:
        c = cube()
        flipped = mesh([v.to_tuple() for v in c.vertices], [f.flipped().indices for f in c.faces])
        request = MeshSimplificationRequest(mesh=c, target_face_count=12, preserve_topology=False)
        self.assertRejected(FakeKernel(lambda r: flipped), request, C.OUTPUT_STRUCTURE)  # inside out
        empty = mesh([], unit="mm")
        self.assertRejected(FakeKernel(lambda r: empty), request, C.OUTPUT_STRUCTURE)
        doubled = mesh([v.to_tuple() for v in c.vertices], [f.indices for f in c.faces[:10]] + [c.faces[0].indices])
        self.assertRejected(FakeKernel(lambda r: doubled), request, C.OUTPUT_STRUCTURE)
        degenerate = mesh([v.to_tuple() for v in c.vertices] + [(0.5, 0.0, 0.0)], [f.indices for f in c.faces[:10]] + [(0, 1, 8)])
        self.assertRejected(FakeKernel(lambda r: degenerate), request, C.OUTPUT_STRUCTURE)
        wound = mesh([v.to_tuple() for v in c.vertices], [c.faces[0].flipped().indices] + [f.indices for f in c.faces[1:]])
        self.assertRejected(FakeKernel(lambda r: wound), request, C.OUTPUT_STRUCTURE)

    def test_topology(self) -> None:
        sphere = icosphere(2)
        holed = mesh([v.to_tuple() for v in sphere.vertices], [f.indices for f in sphere.faces[1:]])
        self.assertRejected(FakeKernel(lambda r: holed), MeshSimplificationRequest(mesh=sphere, target_face_count=300), C.TOPOLOGY_PRESERVED)
        two = merged(icosphere(1), moved(icosphere(1), 3, 0, 0))
        one = icosphere(1)
        self.assertRejected(FakeKernel(lambda r: one), MeshSimplificationRequest(mesh=two, target_face_count=20), C.TOPOLOGY_PRESERVED)
        # with preserve_topology=False the same output passes the topology check (it is not evaluated)
        result = run_mesh_simplification(
            FakeKernel(lambda r: one), MeshSimplificationRequest(mesh=two, target_face_count=20, preserve_topology=False),
            policy=SimplificationQualityPolicy(measure_surface_deviation=False),
        )
        self.assertIsNone(result.quality.get(C.TOPOLOGY_PRESERVED))

    def test_boundary(self) -> None:
        sheet = grid_sheet(6)
        shrunk = mesh([(v.x * 0.99, v.y, v.z) for v in sheet.vertices], [f.indices for f in sheet.faces])
        request = MeshSimplificationRequest(mesh=sheet, target_face_count=72, preserve_boundary=True)
        self.assertRejected(FakeKernel(lambda r: shrunk), request, C.BOUNDARY_PRESERVED)
        self.assertEqual(run_mesh_simplification(FakeKernel(lambda r: r.mesh), request, policy=FAST).mesh, sheet)

    def test_features(self) -> None:
        box = subdivided_box(3)
        rounded = KERNEL.simplify_mesh(MeshSimplificationRequest(mesh=box, target_face_count=8))
        request = MeshSimplificationRequest(mesh=box, target_face_count=8, feature_angle_degrees=30.0)
        self.assertRejected(FakeKernel(lambda r: rounded), request, C.FEATURES_PRESERVED)

    def test_max_error(self) -> None:
        sphere = icosphere(3)
        far = moved(sphere, 0.0, 0.0, 0.3)
        self.assertRejected(FakeKernel(lambda r: far), MeshSimplificationRequest(mesh=sphere, max_error=0.1), C.MAX_ERROR)
        with self.assertRaisesRegex(ValueError, "max_error"):
            run_mesh_simplification(KERNEL, MeshSimplificationRequest(mesh=sphere, max_error=0.1), policy=SimplificationQualityPolicy(measure_surface_deviation=False))
        result = run_mesh_simplification(KERNEL, MeshSimplificationRequest(mesh=sphere, max_error=0.01), policy=FAST)
        self.assertLessEqual(result.quality.get(C.MAX_ERROR).measured, 0.01)  # type: ignore[union-attr,operator]

    def test_deviation_thresholds(self) -> None:
        sphere = icosphere(3)
        request = MeshSimplificationRequest(mesh=sphere, target_reduction_ratio=0.95)
        self.assertRejected(KERNEL, request, C.MAX_SURFACE_DEVIATION, SimplificationQualityPolicy(surface_samples=256, max_surface_deviation=1e-4))
        self.assertRejected(KERNEL, request, C.MAX_RELATIVE_SURFACE_DEVIATION, SimplificationQualityPolicy(surface_samples=256, max_relative_surface_deviation=1e-5))
        passed = run_mesh_simplification(KERNEL, request, policy=SimplificationQualityPolicy(surface_samples=256, max_relative_surface_deviation=0.1))
        self.assertIs(passed.quality.get(C.MAX_RELATIVE_SURFACE_DEVIATION).status, RequirementStatus.SATISFIED)  # type: ignore[union-attr]

    def test_volume_threshold(self) -> None:
        sphere = icosphere(3)
        request = MeshSimplificationRequest(mesh=sphere, target_reduction_ratio=0.95)
        self.assertRejected(KERNEL, request, C.MAX_RELATIVE_VOLUME_CHANGE, SimplificationQualityPolicy(surface_samples=256, max_relative_volume_change=1e-6))
        kernel = FakeKernel(lambda r: r.mesh)
        with self.assertRaisesRegex(ValueError, "closed"):
            run_mesh_simplification(kernel, MeshSimplificationRequest(mesh=grid_sheet(3), target_face_count=4), policy=SimplificationQualityPolicy(max_relative_volume_change=0.1))
        self.assertEqual(kernel.calls, 0)  # rejected before the kernel ran

    def test_target_requirement(self) -> None:
        request = MeshSimplificationRequest(mesh=cube(), target_face_count=2)
        self.assertRejected(KERNEL, request, C.TARGET_FACE_COUNT, FAST.model_copy(update={"require_target_reached": True}))

    def test_self_crossing_requirement(self) -> None:
        sphere = icosphere(2)
        crossing = merged(sphere, moved(sphere, 0.5, 0.0, 0.0))
        policy = SimplificationQualityPolicy(measure_surface_deviation=False, check_self_intersection=True, require_no_self_crossing=True)
        request = MeshSimplificationRequest(mesh=crossing, target_face_count=640)
        self.assertRejected(FakeKernel(lambda r: r.mesh), request, C.NO_SELF_CROSSING, policy)
        # an analysis that reaches its limits is not a pass
        limited = policy.model_copy(update={"integrity_limits": IntegrityLimits(max_faces=10)})
        with self.assertRaises(GeometryKernelError) as caught:
            run_mesh_simplification(KERNEL, MeshSimplificationRequest(mesh=icosphere(2), target_face_count=100), policy=limited)
        self.assertIs(caught.exception.code, Code.RESOURCE_LIMIT_EXCEEDED)
        self.assertEqual(caught.exception.hint, result_module.UNVERIFIED_HINT)

    def test_a_deviation_measurement_that_runs_out_of_budget_is_not_a_pass(self) -> None:
        policy = SimplificationQualityPolicy(max_point_triangle_tests=10, max_surface_deviation=1.0)
        with self.assertRaises(GeometryKernelError) as caught:
            run_mesh_simplification(KERNEL, MeshSimplificationRequest(mesh=icosphere(2), target_face_count=100), policy=policy)
        self.assertIs(caught.exception.code, Code.RESOURCE_LIMIT_EXCEEDED)
        # without a threshold the same measurement is only reported
        report = run_mesh_simplification(KERNEL, MeshSimplificationRequest(mesh=icosphere(2), target_face_count=100), policy=SimplificationQualityPolicy(max_point_triangle_tests=10)).quality
        self.assertFalse(report.surface_deviation.is_complete)  # type: ignore[union-attr]

    def test_kernel_failures_keep_their_codes(self) -> None:
        def explode(r: MeshSimplificationRequest) -> Mesh3D:
            raise MemoryError

        with self.assertRaises(GeometryKernelError) as caught:
            run_mesh_simplification(FakeKernel(explode), MeshSimplificationRequest(mesh=cube(), target_face_count=6))
        self.assertIs(caught.exception.code, Code.RESOURCE_LIMIT_EXCEEDED)
        bigger = merged(cube(), moved(cube(), 3, 0, 0))
        with self.assertRaises(GeometryKernelError) as caught:
            run_mesh_simplification(FakeKernel(lambda r: bigger), MeshSimplificationRequest(mesh=cube(), target_face_count=6))
        self.assertIs(caught.exception.code, Code.INVALID_KERNEL_RESULT)
        with self.assertRaises(GeometryKernelError) as caught:
            run_mesh_simplification(FakeKernel(lambda r: cube("cm")), MeshSimplificationRequest(mesh=cube(), target_face_count=6))
        self.assertIs(caught.exception.code, Code.INVALID_KERNEL_RESULT)

    def test_a_kernel_without_the_capability_is_never_called(self) -> None:
        class Silent(FakeKernel):
            @property
            def info(self) -> KernelInfo:
                return KernelInfo(kernel_id="silent")

        kernel = Silent(lambda r: r.mesh)
        with self.assertRaises(GeometryKernelError) as caught:
            run_mesh_simplification(kernel, MeshSimplificationRequest(mesh=cube(), target_face_count=6))
        self.assertIs(caught.exception.code, Code.UNSUPPORTED_OPERATION)
        self.assertEqual(kernel.calls, 0)

    def test_argument_types(self) -> None:
        with self.assertRaises(TypeError):
            run_mesh_simplification(KERNEL, "request")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            run_mesh_simplification(KERNEL, MeshSimplificationRequest(mesh=cube(), target_face_count=6), policy="strict")  # type: ignore[arg-type]

    def test_every_constraint_has_a_fixed_hint_without_request_data(self) -> None:
        self.assertEqual(set(result_module.VIOLATION_HINTS), set(SimplificationConstraint))
        for hint in (*result_module.VIOLATION_HINTS.values(), result_module.UNVERIFIED_HINT):
            self.assertTrue(hint.endswith("."))
            self.assertNotRegex(hint, r"\d")


if __name__ == "__main__":
    unittest.main()
