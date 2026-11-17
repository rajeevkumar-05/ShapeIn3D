"""Tests of mesh simplification (M008-T03): the request contract and ``QuadricSimplificationKernel``.

Pure Python: no geometry library is needed or imported. Every mesh comes from a deterministic
generator (``simplification_samples``), and the properties of each result are checked with the
SDK's own analyses, never with the kernel's own claims. Quality metrics are tested in
``test_geometry_simplification_quality``.
"""

import json
import math
import random
import subprocess
import sys
import unittest
from collections import Counter
from fractions import Fraction
from unittest import mock

from pydantic import ValidationError

from geometry_samples import cube, mesh, tetrahedron, translated
from simplification_samples import (
    cylinder,
    grid_sheet,
    icosphere,
    merged,
    noisy_sphere,
    open_hemisphere,
    scaled,
    subdivided_box,
    thin_plate,
    two_cubes_sharing_a_vertex,
    uv_sphere,
)
from shapein3d.geometry import (
    GeometryKernel,
    GeometryKernelError,
    GeometryKernelErrorCode,
    KernelCapability,
    Mesh3D,
    MeshBooleanKernel,
    MeshRepairKernel,
    MeshSimplificationKernel,
    MeshSimplificationRequest,
    MeshTransformKernel,
    QuadricSimplificationKernel,
    ReadinessProfile,
    ReadinessRequirement,
    ReadinessStatus,
    SimplificationAlgorithm,
    analyze_topology,
    apply_mesh_simplification,
    check_operation_readiness,
    measure_surface_deviation,
    mesh_signed_volume,
    non_manifold_vertices,
    validate_mesh,
)
from shapein3d.geometry.integrity import PROFILE_REQUIREMENTS
from shapein3d.geometry.simplification import feature_edges, kernel as kernel_module, measure_mesh, mesh_digest

Code = GeometryKernelErrorCode
KERNEL = QuadricSimplificationKernel()


def simplify(m: Mesh3D, **settings: object) -> Mesh3D:
    return apply_mesh_simplification(KERNEL, MeshSimplificationRequest(mesh=m, **settings))  # type: ignore[arg-type]


def boundary_edges_by_coordinates(m: Mesh3D) -> Counter:  # type: ignore[type-arg]
    counts: Counter[tuple[int, int]] = Counter()
    for f in m.faces:
        a, b, c = f.indices
        for s, t in ((a, b), (b, c), (c, a)):
            counts[(min(s, t), max(s, t))] += 1
    found: Counter = Counter()  # type: ignore[type-arg]
    for (s, t), n in counts.items():
        if n == 1:
            p, q = m.vertices[s].to_tuple(), m.vertices[t].to_tuple()
            found[(min(p, q), max(p, q))] += 1
    return found


class InvariantChecks(unittest.TestCase):
    """Properties every result of the kernel must have, checked with the SDK's analyses."""

    def assertSimplifiedSafely(self, original: Mesh3D, result: Mesh3D) -> None:
        before, after = measure_mesh(original), measure_mesh(result)
        self.assertLessEqual(result.face_count, original.face_count)
        self.assertEqual(result.unit, original.unit)
        self.assertEqual(result.coordinate_convention, original.coordinate_convention)
        # structure
        self.assertEqual(after.duplicate_face_count, 0)
        self.assertEqual(after.degenerate_face_count, 0)
        self.assertTrue(after.topology.is_edge_manifold, after.topology)
        self.assertTrue(after.topology.is_consistently_oriented, after.topology)
        # topology
        self.assertEqual(after.topology.component_count, before.topology.component_count)
        self.assertEqual(after.euler_characteristic, before.euler_characteristic)
        self.assertEqual(after.boundary_loop_count, before.boundary_loop_count)
        self.assertEqual(after.topology.is_closed, before.topology.is_closed)
        self.assertEqual(after.non_manifold_vertex_count, before.non_manifold_vertex_count)
        # orientation: a closed outward mesh stays outward
        if before.signed_volume is not None:
            self.assertIsNotNone(after.signed_volume)
            self.assertGreater(after.signed_volume, 0)  # type: ignore[arg-type]
        # plain Python values
        for v in result.vertices:
            for c in v.to_tuple():
                self.assertIs(type(c), float)
                self.assertTrue(math.isfinite(c))


# -- the request contract ----------------------------------------------------------------------


class RequestContractTests(unittest.TestCase):
    def test_a_request_written_before_m008_t03_still_validates_with_the_new_defaults(self) -> None:
        old = json.dumps({"mesh": json.loads(cube().model_dump_json()), "target_face_count": 6})
        request = MeshSimplificationRequest.model_validate_json(old)
        self.assertEqual(request.target_face_count, 6)
        self.assertIsNone(request.target_reduction_ratio)
        self.assertIsNone(request.max_error)
        self.assertIs(request.algorithm, SimplificationAlgorithm.QUADRIC_EDGE_COLLAPSE)
        self.assertIs(request.preserve_boundary, False)
        self.assertIsNone(request.feature_angle_degrees)
        self.assertIs(request.preserve_topology, True)

    def test_exactly_one_of_the_three_goals(self) -> None:
        goals = {"target_face_count": 6, "target_reduction_ratio": 0.5, "max_error": 0.1}
        for chosen in goals:
            MeshSimplificationRequest(mesh=cube(), **{chosen: goals[chosen]})  # type: ignore[arg-type]
        for pair in (("target_face_count", "target_reduction_ratio"), ("target_reduction_ratio", "max_error"), ("target_face_count", "max_error")):
            with self.subTest(pair=pair), self.assertRaisesRegex(ValidationError, "exactly one"):
                MeshSimplificationRequest(mesh=cube(), **{name: goals[name] for name in pair})  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValidationError, "exactly one"):
            MeshSimplificationRequest(mesh=cube(), **goals)  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValidationError, "exactly one"):
            MeshSimplificationRequest(mesh=cube())

    def test_the_reduction_ratio_is_strictly_between_zero_and_one(self) -> None:
        for bad in (0.0, 1.0, -0.1, 1.5, float("nan"), float("inf"), True, "0.5", None):
            with self.subTest(ratio=bad), self.assertRaises(ValidationError):
                MeshSimplificationRequest(mesh=cube(), target_reduction_ratio=bad)  # type: ignore[arg-type]
        for good in (1e-9, 0.5, 0.999999):
            MeshSimplificationRequest(mesh=cube(), target_reduction_ratio=good)

    def test_the_feature_angle_is_strictly_between_0_and_180_degrees(self) -> None:
        for bad in (0.0, 180.0, -5.0, 200.0, float("nan"), True, "30"):
            with self.subTest(angle=bad), self.assertRaises(ValidationError):
                MeshSimplificationRequest(mesh=cube(), target_face_count=6, feature_angle_degrees=bad)  # type: ignore[arg-type]
        MeshSimplificationRequest(mesh=cube(), target_face_count=6, feature_angle_degrees=0.001)
        MeshSimplificationRequest(mesh=cube(), target_face_count=6, feature_angle_degrees=179.9)

    def test_switches_are_strict_booleans_and_the_algorithm_must_exist(self) -> None:
        for name in ("preserve_boundary", "preserve_topology"):
            for bad in (1, 0, "true", None):
                with self.subTest(name=name, bad=bad), self.assertRaises(ValidationError):
                    MeshSimplificationRequest(mesh=cube(), target_face_count=6, **{name: bad})  # type: ignore[arg-type]
        request = MeshSimplificationRequest(mesh=cube(), target_face_count=6, algorithm="quadric_edge_collapse")  # type: ignore[arg-type]
        self.assertIs(request.algorithm, SimplificationAlgorithm.QUADRIC_EDGE_COLLAPSE)
        with self.assertRaises(ValidationError):
            MeshSimplificationRequest(mesh=cube(), target_face_count=6, algorithm="vertex_clustering")  # type: ignore[arg-type]
        self.assertEqual([a.value for a in SimplificationAlgorithm], ["quadric_edge_collapse"])

    def test_the_ratio_resolves_exactly_from_the_stored_float(self) -> None:
        cases = [(12, 0.5, 6), (12, 0.9, 2), (12, 0.1, 11), (12, 0.999, 1), (1, 0.5, 1), (10, 0.3, 8)]
        sources = {
            12: cube(),
            1: mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)]),
            10: merged(*(mesh([(0, 0, i), (1, 0, i), (0, 1, i)], [(0, 1, 2)]) for i in range(10))),
        }
        for faces, ratio, expected in cases:
            source = sources[faces]
            with self.subTest(faces=faces, ratio=ratio):
                request = MeshSimplificationRequest(mesh=source, target_reduction_ratio=ratio)
                self.assertEqual(request.resolved_target_face_count(), expected)
                self.assertEqual(expected, faces - math.floor(faces * Fraction(ratio)))
        # 10 * 0.3 is 2.9999999999999996 in exact arithmetic on the stored float: 2 faces removed, not 3
        self.assertLess(10 * Fraction(0.3), 3)
        self.assertEqual(MeshSimplificationRequest(mesh=mesh([]), target_reduction_ratio=0.5).resolved_target_face_count(), 0)
        self.assertEqual(MeshSimplificationRequest(mesh=cube(), target_face_count=40).resolved_target_face_count(), 40)
        self.assertIsNone(MeshSimplificationRequest(mesh=cube(), max_error=0.1).resolved_target_face_count())

    def test_serialization_is_pinned_and_round_trips(self) -> None:
        request = MeshSimplificationRequest(
            mesh=tetrahedron("cm"), target_reduction_ratio=0.25, preserve_boundary=True, feature_angle_degrees=45.0, preserve_topology=False
        )
        data = json.loads(request.model_dump_json())
        self.assertEqual(
            {k: v for k, v in data.items() if k != "mesh"},
            {
                "target_face_count": None,
                "target_reduction_ratio": 0.25,
                "max_error": None,
                "algorithm": "quadric_edge_collapse",
                "preserve_boundary": True,
                "feature_angle_degrees": 45.0,
                "preserve_topology": False,
            },
        )
        self.assertEqual(list(data), ["mesh", "target_face_count", "target_reduction_ratio", "max_error", "algorithm", "preserve_boundary", "feature_angle_degrees", "preserve_topology"])
        self.assertEqual(MeshSimplificationRequest.model_validate_json(request.model_dump_json()), request)

    def test_unknown_fields_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            MeshSimplificationRequest(mesh=cube(), target_face_count=6, aggressiveness=7)  # type: ignore[call-arg]

    def test_the_simplification_readiness_profile(self) -> None:
        R = ReadinessRequirement
        self.assertEqual(
            PROFILE_REQUIREMENTS[ReadinessProfile.MESH_SIMPLIFICATION_INPUT],
            (R.NO_DEGENERATE_TRIANGLES, R.NO_DUPLICATE_FACES, R.EDGE_MANIFOLD, R.CONSISTENT_ORIENTATION),
        )
        for ready in (cube(), grid_sheet(3), open_hemisphere(1), two_cubes_sharing_a_vertex(), mesh([])):
            self.assertIs(check_operation_readiness(ready, ReadinessProfile.MESH_SIMPLIFICATION_INPUT).status, ReadinessStatus.READY)


# -- the kernel ------------------------------------------------------------------------------


class KernelDescriptionTests(unittest.TestCase):
    def test_it_declares_exactly_mesh_simplification(self) -> None:
        info = KERNEL.info
        self.assertEqual(info.kernel_id, "shapein3d-quadric")
        self.assertEqual(info.version, kernel_module.KERNEL_VERSION)
        self.assertEqual(info.capabilities, (KernelCapability.MESH_SIMPLIFICATION,))

    def test_it_satisfies_only_the_simplification_protocol(self) -> None:
        self.assertIsInstance(KERNEL, GeometryKernel)
        self.assertIsInstance(KERNEL, MeshSimplificationKernel)
        for other in (MeshTransformKernel, MeshBooleanKernel, MeshRepairKernel):
            self.assertNotIsInstance(KERNEL, other)

    def test_limits_must_be_positive_integers(self) -> None:
        for name in ("max_vertices", "max_faces", "work_budget_per_face"):
            for bad in (0, -1, True, 1.5, "10", None):
                with self.subTest(name=name, bad=bad), self.assertRaises(ValueError):
                    QuadricSimplificationKernel(**{name: bad})  # type: ignore[arg-type]

    def test_a_direct_call_needs_a_request(self) -> None:
        with self.assertRaises(TypeError):
            KERNEL.simplify_mesh(cube())  # type: ignore[arg-type]

    def test_it_runs_in_the_base_installation_with_the_engines_blocked(self) -> None:
        script = (
            "import sys, importlib.abc\n"
            "class Block(importlib.abc.MetaPathFinder):\n"
            "    def find_spec(self, name, path, target=None):\n"
            "        if name.split('.')[0] in {'numpy', 'trimesh', 'manifold3d', 'scipy', 'PIL', 'fast_simplification', 'pyfqmr', 'open3d'}:\n"
            "            raise ImportError('blocked: ' + name)\n"
            "sys.meta_path.insert(0, Block())\n"
            "from shapein3d.geometry import QuadricSimplificationKernel, MeshSimplificationRequest, run_mesh_simplification\n"
            "sys.path.insert(0, 'tests')\n"
            "from geometry_samples import icosphere\n"
            "r = run_mesh_simplification(QuadricSimplificationKernel(), MeshSimplificationRequest(mesh=icosphere(2), target_reduction_ratio=0.5))\n"
            "assert r.mesh.face_count <= 160, r.mesh.face_count\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in {'numpy', 'trimesh', 'manifold3d', 'scipy', 'PIL'})\n"
            "assert not loaded, loaded\n"
            "print('ok')\n"
        )
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=300, cwd=root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ok", result.stdout)


class InputValidationTests(unittest.TestCase):
    def assertCode(self, code: GeometryKernelErrorCode, m: Mesh3D, kernel: QuadricSimplificationKernel = KERNEL, **settings: object) -> None:
        settings = settings or {"target_reduction_ratio": 0.5}
        with self.assertRaises(GeometryKernelError) as caught:
            apply_mesh_simplification(kernel, MeshSimplificationRequest(mesh=m, **settings))  # type: ignore[arg-type]
        self.assertIs(caught.exception.code, code)

    def test_zero_area_triangles_are_rejected_not_removed(self) -> None:
        sheet = grid_sheet(3)
        degenerate = mesh([v.to_tuple() for v in sheet.vertices] + [(0.5, 0.0, 0.0)], [f.indices for f in sheet.faces] + [(0, 1, 16)])
        self.assertTrue(validate_mesh(degenerate).has("degenerate_triangle"))  # type: ignore[arg-type]
        self.assertCode(Code.INVALID_GEOMETRY_INPUT, degenerate)

    def test_duplicate_faces_are_rejected(self) -> None:
        c = cube()
        self.assertCode(Code.INVALID_GEOMETRY_INPUT, mesh([v.to_tuple() for v in c.vertices], [f.indices for f in c.faces] + [c.faces[0].indices]))

    def test_non_manifold_edges_are_rejected(self) -> None:
        fin = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)], [(0, 1, 2), (1, 0, 3), (0, 1, 4)])
        self.assertFalse(analyze_topology(fin).is_edge_manifold)
        self.assertCode(Code.INVALID_GEOMETRY_INPUT, fin)

    def test_inconsistent_orientation_is_rejected(self) -> None:
        c = cube()
        flipped = mesh([v.to_tuple() for v in c.vertices], [c.faces[0].flipped().indices] + [f.indices for f in c.faces[1:]])
        self.assertCode(Code.INVALID_GEOMETRY_INPUT, flipped)

    def test_resource_limits(self) -> None:
        self.assertCode(Code.RESOURCE_LIMIT_EXCEEDED, icosphere(2), QuadricSimplificationKernel(max_faces=319))
        self.assertCode(Code.RESOURCE_LIMIT_EXCEEDED, icosphere(2), QuadricSimplificationKernel(max_vertices=161))
        apply_mesh_simplification(QuadricSimplificationKernel(max_faces=320, max_vertices=162), MeshSimplificationRequest(mesh=icosphere(2), target_reduction_ratio=0.5))

    def test_the_work_budget_stops_a_run_with_resource_limit_exceeded(self) -> None:
        self.assertCode(Code.RESOURCE_LIMIT_EXCEEDED, grid_sheet(40), QuadricSimplificationKernel(work_budget_per_face=1), target_reduction_ratio=0.9)

    def test_coordinates_near_the_float_limit_are_handled(self) -> None:
        # The span exceeds the largest float, but the kernel works relative to the centre, scaled by a
        # power of two, so it never forms the span. The result is valid or a typed error, never a crash.
        for factor in (1.5e308, 1e-300):
            with self.subTest(factor=factor):
                m = scaled(icosphere(2), factor)
                out = simplify(m, target_reduction_ratio=0.5)
                self.assertIn(out.face_count, (159, 160))
                self.assertTrue(all(math.isfinite(c) for v in out.vertices for c in v.to_tuple()))
                deviation = measure_surface_deviation(m, out)
                self.assertLess(deviation.relative_hausdorff_estimate, 0.05)  # type: ignore[operator]

    def test_an_algorithm_the_kernel_does_not_implement_is_unsupported(self) -> None:
        with mock.patch.object(kernel_module, "SUPPORTED_ALGORITHMS", frozenset()):
            self.assertCode(Code.UNSUPPORTED_OPERATION, cube(), target_face_count=6)

    def test_the_input_is_never_changed(self) -> None:
        for m in (icosphere(2), grid_sheet(6), subdivided_box(3)):
            before = m.model_dump_json()
            digest = mesh_digest(m)
            simplify(m, target_reduction_ratio=0.7, feature_angle_degrees=30.0)
            self.assertEqual(m.model_dump_json(), before)
            self.assertEqual(mesh_digest(m), digest)


class GoalTests(InvariantChecks):
    def test_a_face_count_goal_is_met_exactly_or_with_one_face_less(self) -> None:
        for m in (icosphere(3), uv_sphere(12, 16), grid_sheet(12), open_hemisphere(3), noisy_sphere(3, 0.05, 2)):
            for target in (m.face_count // 2, m.face_count // 5, m.face_count // 10):
                with self.subTest(faces=m.face_count, target=target):
                    out = simplify(m, target_face_count=target)
                    self.assertIn(out.face_count, (target - 1, target))
                    self.assertSimplifiedSafely(m, out)

    def test_a_ratio_goal_uses_the_resolved_count(self) -> None:
        m = icosphere(3)
        out = simplify(m, target_reduction_ratio=0.75)
        self.assertIn(out.face_count, (319, 320))
        self.assertSimplifiedSafely(m, out)

    def test_a_goal_at_or_above_the_face_count_returns_the_input_unchanged(self) -> None:
        m = icosphere(1)
        # equal, not identical: the request holds a validated copy of the mesh
        self.assertEqual(simplify(m, target_face_count=m.face_count), m)
        self.assertEqual(simplify(m, target_face_count=10 * m.face_count), m)
        empty = mesh([])
        self.assertEqual(simplify(empty, target_reduction_ratio=0.5), empty)
        lonely = mesh([(0, 0, 0)])
        self.assertEqual(simplify(lonely, max_error=1.0), lonely)
        request = MeshSimplificationRequest(mesh=m, target_face_count=m.face_count)
        self.assertIs(KERNEL.simplify_mesh(request), request.mesh)

    def test_constraints_can_stop_short_of_the_goal(self) -> None:
        t = tetrahedron()
        self.assertEqual(simplify(t, target_face_count=1), t)  # a tetrahedron is the smallest closed surface
        out = simplify(cube(), target_face_count=1)
        self.assertEqual(out.face_count, 4)
        self.assertSimplifiedSafely(cube(), out)
        triangle = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])
        self.assertEqual(simplify(triangle, target_face_count=1).face_count, 1)
        square = grid_sheet(1)
        out = simplify(square, target_face_count=1)
        self.assertEqual(out.face_count, 1)  # a disk can shrink to one triangle, never to nothing
        self.assertSimplifiedSafely(square, out)
        two_cubes = merged(cube(), translated(cube(), 5, 0, 0))
        self.assertEqual(simplify(two_cubes, target_face_count=1).face_count, 8)  # two tetrahedra: components kept

    def test_an_error_bound_is_met_as_measured_independently(self) -> None:
        cases = [(icosphere(4), 0.004, True), (icosphere(4), 0.02, True), (noisy_sphere(3, 0.03, 11), 0.02, True), (open_hemisphere(3), 0.02, True), (open_hemisphere(3), 0.004, False)]
        for m, bound, reduces in cases:
            with self.subTest(faces=m.face_count, bound=bound):
                out = simplify(m, max_error=bound)
                if reduces:
                    self.assertLess(out.face_count, m.face_count)
                if out != m:
                    self.assertSimplifiedSafely(m, out)
                    deviation = measure_surface_deviation(m, out, surface_samples=20000, seed=12345)
                    self.assertTrue(deviation.is_complete)
                    self.assertLessEqual(deviation.hausdorff_estimate, bound)  # type: ignore[operator]

    def test_an_error_bound_that_cannot_be_met_returns_the_input(self) -> None:
        # At this resolution the boundary of the hemisphere cannot be simplified within 0.004:
        # every attempt measures above the bound, so the kernel keeps the input rather than exceed it.
        m = open_hemisphere(3)
        self.assertEqual(simplify(m, max_error=0.004), m)

    def test_a_larger_error_bound_never_keeps_more_faces(self) -> None:
        m = icosphere(4)
        counts = [simplify(m, max_error=bound).face_count for bound in (0.001, 0.003, 0.01, 0.03)]
        self.assertEqual(counts, sorted(counts, reverse=True))
        self.assertGreater(counts[0], counts[-1])

    def test_an_error_bound_below_any_collapse_returns_the_input(self) -> None:
        m = icosphere(2)
        self.assertEqual(simplify(m, max_error=1e-12), m)

    def test_unreferenced_vertices_are_kept_bit_for_bit(self) -> None:
        base = icosphere(2)
        extra = (0.123456789, -9.87654321, 3.14159)
        m = mesh([extra] + [v.to_tuple() for v in base.vertices], [tuple(i + 1 for i in f.indices) for f in base.faces])
        out = simplify(m, target_reduction_ratio=0.8)
        self.assertEqual(out.vertices[0].to_tuple(), extra)
        self.assertNotIn(0, {i for f in out.faces for i in f.indices})


class TopologyTests(InvariantChecks):
    def test_invariants_on_every_sample(self) -> None:
        samples = {
            "cube": cube(),
            "sphere": icosphere(3),
            "uv_sphere": uv_sphere(16, 24),
            "plane": grid_sheet(15),
            "curved_open": open_hemisphere(3),
            "architectural": subdivided_box(6, size=(4.0, 3.0, 2.5)),
            "cylinder": cylinder(24, 6),
            "thin": thin_plate(8),
            "irregular": noisy_sphere(3, 0.08, 5),
            "components": merged(icosphere(2), translated(subdivided_box(3), 4, 0, 0), translated(grid_sheet(5), -4, 0, 0)),
            "pinched": two_cubes_sharing_a_vertex(),
        }
        for name, m in samples.items():
            for ratio in (0.3, 0.7, 0.95):
                for boundary in (False, True):
                    with self.subTest(sample=name, ratio=ratio, preserve_boundary=boundary):
                        self.assertSimplifiedSafely(m, simplify(m, target_reduction_ratio=ratio, preserve_boundary=boundary))

    def test_seeded_random_cases(self) -> None:
        rng = random.Random(20261117)
        for case in range(16):
            subdivisions = rng.choice((2, 3))
            m = noisy_sphere(subdivisions, rng.uniform(0.0, 0.15), rng.randrange(1_000_000))
            if rng.random() < 0.5:
                m = merged(m, translated(open_hemisphere(2), 3.0, 0.0, 0.0))
            settings: dict[str, object] = {"target_reduction_ratio": rng.uniform(0.05, 0.97)}
            if rng.random() < 0.5:
                settings["feature_angle_degrees"] = rng.uniform(10.0, 90.0)
            if rng.random() < 0.5:
                settings["preserve_boundary"] = True
            with self.subTest(case=case, settings=settings):
                self.assertSimplifiedSafely(m, simplify(m, **settings))

    def test_disconnected_components_are_all_kept(self) -> None:
        parts = [translated(icosphere(2), 3.0 * i, 0, 0) for i in range(5)]
        m = merged(*parts)
        out = simplify(m, target_face_count=40)
        self.assertEqual(analyze_topology(out).component_count, 5)
        self.assertSimplifiedSafely(m, out)

    def test_a_pinched_vertex_is_neither_moved_nor_removed(self) -> None:
        m = two_cubes_sharing_a_vertex()
        (pinch,) = non_manifold_vertices(m)
        out = simplify(m, target_reduction_ratio=0.9)
        (after,) = non_manifold_vertices(out)
        self.assertEqual(out.vertices[after].to_tuple(), m.vertices[pinch].to_tuple())

    def test_the_genus_is_kept(self) -> None:
        # a square torus: a 3x3 frame of boxes is a closed surface of genus 1 (Euler characteristic 0)
        n = 6
        vertices, faces = [], []
        index = {}

        def v(i: int, j: int, k: int) -> int:
            if (i, j, k) not in index:
                index[(i, j, k)] = len(vertices)
                vertices.append((float(i), float(j), float(k)))
            return index[(i, j, k)]

        solid = {(i, j) for i in range(n) for j in range(n) if not (2 <= i < n - 2 and 2 <= j < n - 2)}
        for i, j in solid:
            for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                if (i + di, j + dj) in solid:
                    continue
                if di == 1:
                    q = (v(i + 1, j, 0), v(i + 1, j + 1, 0), v(i + 1, j + 1, 1), v(i + 1, j, 1))
                elif di == -1:
                    q = (v(i, j, 0), v(i, j, 1), v(i, j + 1, 1), v(i, j + 1, 0))
                elif dj == 1:
                    q = (v(i, j + 1, 0), v(i, j + 1, 1), v(i + 1, j + 1, 1), v(i + 1, j + 1, 0))
                else:
                    q = (v(i, j, 0), v(i + 1, j, 0), v(i + 1, j, 1), v(i, j, 1))
                faces += [(q[0], q[1], q[2]), (q[0], q[2], q[3])]
            top = (v(i, j, 1), v(i + 1, j, 1), v(i + 1, j + 1, 1), v(i, j + 1, 1))
            bottom = (v(i, j, 0), v(i, j + 1, 0), v(i + 1, j + 1, 0), v(i + 1, j, 0))
            for q in (top, bottom):
                faces += [(q[0], q[1], q[2]), (q[0], q[2], q[3])]
        torus = mesh(vertices, faces)
        self.assertEqual(measure_mesh(torus).euler_characteristic, 0)
        self.assertGreater(mesh_signed_volume(torus), 0)  # type: ignore[arg-type]
        out = simplify(torus, target_face_count=8)
        self.assertEqual(measure_mesh(out).euler_characteristic, 0)
        self.assertSimplifiedSafely(torus, out)


class BoundaryAndFeatureTests(InvariantChecks):
    def test_a_preserved_boundary_keeps_every_boundary_edge_and_vertex_exactly(self) -> None:
        for m in (grid_sheet(16), open_hemisphere(3), grid_sheet(10, height=lambda x, y: 0.2 * math.sin(4 * x) * math.cos(3 * y))):
            out = simplify(m, target_reduction_ratio=0.85, preserve_boundary=True)
            self.assertLess(out.face_count, m.face_count)
            self.assertEqual(boundary_edges_by_coordinates(out), boundary_edges_by_coordinates(m))
            self.assertSimplifiedSafely(m, out)

    def test_an_unpreserved_boundary_is_simplified_but_followed(self) -> None:
        m = grid_sheet(20)
        out = simplify(m, target_reduction_ratio=0.9)
        before, after = measure_mesh(m), measure_mesh(out)
        self.assertLess(after.topology.boundary_edge_count, before.topology.boundary_edge_count)
        self.assertEqual(after.boundary_loop_count, 1)
        self.assertEqual({v.z for v in out.vertices}, {0.0})  # a flat sheet stays exactly flat
        self.assertEqual(out.bounds, m.bounds)  # corners have two constraint planes, so they stay
        self.assertAlmostEqual(after.surface_area, before.surface_area, places=12)

    def test_feature_edges_of_an_architectural_box_are_kept_exactly(self) -> None:
        box = subdivided_box(6, size=(4.0, 3.0, 2.5))
        sharp = feature_edges(box, 30.0)
        self.assertEqual(len(sharp), 12 * 6)  # 12 box edges, 6 segments each
        out = simplify(box, target_reduction_ratio=0.95, feature_angle_degrees=30.0)
        self.assertLess(out.face_count, box.face_count // 2)
        present = set()
        for f in out.faces:
            a, b, c = f.indices
            for s, t in ((a, b), (b, c), (c, a)):
                p, q = out.vertices[s].to_tuple(), out.vertices[t].to_tuple()
                present.add((min(p, q), max(p, q)))
        for s, t in sharp:
            p, q = box.vertices[s].to_tuple(), box.vertices[t].to_tuple()
            self.assertIn((min(p, q), max(p, q)), present)
        self.assertEqual(out.bounds, box.bounds)
        self.assertEqual(mesh_signed_volume(out, exact=True), 4.0 * 3.0 * 2.5)
        self.assertSimplifiedSafely(box, out)

    def test_cylinder_rims_are_kept_with_a_feature_angle(self) -> None:
        c = cylinder(32, 8)
        rims = {c.vertices[i].to_tuple() for edge in feature_edges(c, 60.0) for i in edge}
        self.assertEqual(len(rims), 64)
        out = simplify(c, target_reduction_ratio=0.8, feature_angle_degrees=60.0)
        kept = {v.to_tuple() for v in out.vertices}
        self.assertLessEqual(rims, kept)
        self.assertLess(out.face_count, c.face_count)
        self.assertSimplifiedSafely(c, out)

    def test_without_a_feature_angle_sharp_edges_are_not_promised(self) -> None:
        # The quadric metric keeps the planes of a box on its own, but nothing is locked.
        box = subdivided_box(4)
        out = simplify(box, target_face_count=4)
        self.assertSimplifiedSafely(box, out)
        self.assertLess(mesh_signed_volume(out), 1.0)  # type: ignore[operator]

    def test_a_thin_structure_keeps_its_thickness_with_feature_preservation(self) -> None:
        plate = thin_plate(10, thickness=0.01)
        out = simplify(plate, target_reduction_ratio=0.9, feature_angle_degrees=30.0)
        self.assertEqual(out.bounds, plate.bounds)
        self.assertEqual(mesh_signed_volume(out, exact=True), mesh_signed_volume(plate, exact=True))
        self.assertSimplifiedSafely(plate, out)


class DeterminismTests(unittest.TestCase):
    def test_identical_requests_give_identical_meshes(self) -> None:
        for m, settings in (
            (noisy_sphere(3, 0.05, 99), {"target_reduction_ratio": 0.8}),
            (grid_sheet(12), {"target_face_count": 50, "preserve_boundary": True}),
            (icosphere(3), {"max_error": 0.01}),
            (subdivided_box(4), {"target_reduction_ratio": 0.9, "feature_angle_degrees": 30.0}),
        ):
            first = simplify(m, **settings)
            second = QuadricSimplificationKernel().simplify_mesh(MeshSimplificationRequest(mesh=m, **settings))  # type: ignore[arg-type]
            self.assertEqual(first, second)
            self.assertEqual(mesh_digest(first), mesh_digest(second))

    def test_the_result_does_not_depend_on_the_hash_seed(self) -> None:
        script = (
            "import sys\nsys.path.insert(0, 'tests')\n"
            "from simplification_samples import noisy_sphere\n"
            "from shapein3d.geometry import QuadricSimplificationKernel, MeshSimplificationRequest\n"
            "from shapein3d.geometry.simplification import mesh_digest\n"
            "out = QuadricSimplificationKernel().simplify_mesh(MeshSimplificationRequest(mesh=noisy_sphere(3, 0.05, 4), target_reduction_ratio=0.8, feature_angle_degrees=25.0))\n"
            "print(mesh_digest(out).value)\n"
        )
        from pathlib import Path
        import os

        root = Path(__file__).resolve().parent.parent
        digests = set()
        for seed in ("0", "1", "12345"):
            env = dict(os.environ, PYTHONHASHSEED=seed)
            result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=300, cwd=root, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            digests.add(result.stdout.strip())
        self.assertEqual(len(digests), 1)

    def test_scaling_by_a_power_of_two_scales_the_result_exactly(self) -> None:
        m = noisy_sphere(2, 0.05, 8)
        reference = simplify(m, target_reduction_ratio=0.7)
        for exponent in (-300, -20, 20, 300):
            factor = math.ldexp(1.0, exponent)
            out = simplify(scaled(m, factor), target_reduction_ratio=0.7)
            self.assertEqual(out.faces, reference.faces)
            self.assertEqual([v.to_tuple() for v in out.vertices], [tuple(c * factor for c in v.to_tuple()) for v in reference.vertices])

    def test_a_mesh_far_from_the_origin(self) -> None:
        m = translated(icosphere(3), 1e6, -2e6, 5e5)
        out = simplify(m, target_reduction_ratio=0.8)
        self.assertIn(out.face_count, (255, 256))
        deviation = measure_surface_deviation(m, out)
        self.assertLess(deviation.hausdorff_estimate, 0.05)  # type: ignore[operator]


if __name__ == "__main__":
    unittest.main()
