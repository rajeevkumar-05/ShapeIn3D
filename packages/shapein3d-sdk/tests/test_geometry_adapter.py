"""Tests of TrimeshManifoldKernel with the real engines.

These need the optional ``geometry-mesh`` extra (NumPy, Trimesh, Manifold3D) and are skipped, with that
reason, when it is not installed. The repository's base environment does not have it; run the suite in an
environment that does, as described in the README, to execute them. ``test_geometry_adapter_dependencies``
covers what must hold without the engines.

Geometry is deterministic and simple: unit cubes, tetrahedra and icospheres built in pure Python, with
volumes known exactly.
"""

import importlib.util
import math
import random
import unittest
from types import SimpleNamespace
from unittest import mock

from pydantic import ValidationError

from geometry_samples import F, V, cube, icosphere, mesh, signed_volume, tetrahedron, translated
from shapein3d.contracts import BoundingBox3D, LengthUnit, Transform3D, Vector3D
from shapein3d.geometry import (
    GeometryKernel,
    GeometryKernelError,
    GeometryKernelErrorCode,
    KernelCapability,
    KernelInfo,
    Mesh3D,
    MeshBooleanKernel,
    MeshBooleanOperation,
    MeshBooleanRequest,
    MeshRepairAction,
    MeshRepairKernel,
    MeshRepairRequest,
    MeshSimplificationKernel,
    MeshSimplificationRequest,
    MeshTransformKernel,
    MeshTransformRequest,
    analyze_topology,
    apply_mesh_boolean,
    apply_mesh_repair,
    apply_mesh_simplification,
    apply_mesh_transform,
    validate_mesh,
)

HAVE_ENGINES = all(importlib.util.find_spec(name) is not None for name in ("numpy", "trimesh", "manifold3d"))
REQUIRES_ENGINES = unittest.skipUnless(HAVE_ENGINES, "requires the optional geometry-mesh extra (numpy, trimesh, manifold3d)")

Code = GeometryKernelErrorCode
X, Y, Z = Vector3D.unit_x(), Vector3D.unit_y(), Vector3D.unit_z()


def scaled_cube(side: float, origin: tuple[float, float, float] = (0, 0, 0), unit: str = "mm") -> Mesh3D:
    base = cube(unit)
    return Mesh3D(
        vertices=tuple(V(origin[0] + v.x * side, origin[1] + v.y * side, origin[2] + v.z * side) for v in base.vertices),
        faces=base.faces,
        unit=unit,
        coordinate_convention=base.coordinate_convention,
    )


def determinant(t: Transform3D) -> float:
    (a, b, c, _), (d, e, f, _), (g, h, i, _), _ = t.matrix
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


def assert_python_values(test: unittest.TestCase, m: Mesh3D) -> None:
    """The mesh holds only SDK contracts and plain Python numbers, never engine or NumPy values."""
    test.assertIs(type(m), Mesh3D)
    for v in m.vertices:
        test.assertIs(type(v), Vector3D)
        for c in v.to_tuple():
            test.assertIs(type(c), float)
    for f in m.faces:
        for i in f.indices:
            test.assertIs(type(i), int)


@REQUIRES_ENGINES
class EngineCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from shapein3d.geometry.adapters import TrimeshManifoldKernel
        from shapein3d.geometry.adapters import _conversions
        from shapein3d.geometry.adapters._engines import load_engines

        cls.Kernel = TrimeshManifoldKernel
        cls.conv = _conversions
        cls.engines = load_engines()
        cls.kernel = TrimeshManifoldKernel()

    def boolean(self, op: str, a: Mesh3D, b: Mesh3D) -> Mesh3D:
        return apply_mesh_boolean(self.kernel, MeshBooleanRequest(operation=op, left=a, right=b))  # type: ignore[arg-type]

    def transform(self, m: Mesh3D, t: Transform3D) -> Mesh3D:
        return apply_mesh_transform(self.kernel, MeshTransformRequest(mesh=m, transform=t))

    def assertClosedSolid(self, m: Mesh3D) -> None:
        topology = analyze_topology(m)
        self.assertTrue(topology.is_watertight, topology)
        self.assertTrue(topology.is_consistently_oriented, topology)
        self.assertGreater(signed_volume(m), 0)
        self.assertEqual(validate_mesh(m).issues, ())
        assert_python_values(self, m)

    def assertBounds(self, m: Mesh3D, low: tuple[float, float, float], high: tuple[float, float, float], tol: float = 1e-9) -> None:
        box = m.bounds
        assert box is not None
        for got, want in zip(box.min_corner.to_tuple() + box.max_corner.to_tuple(), low + high, strict=True):
            self.assertAlmostEqual(got, want, delta=tol)


class KernelDescriptionTests(EngineCase):
    def test_the_kernel_declares_exactly_what_it_implements(self) -> None:
        info = self.kernel.info
        self.assertEqual(info.kernel_id, "trimesh-manifold3d")
        self.assertEqual(info.capabilities, (KernelCapability.MESH_TRANSFORM, KernelCapability.MESH_BOOLEAN))
        self.assertIsInstance(info, KernelInfo)

    def test_the_version_records_the_installed_engines(self) -> None:
        import importlib.metadata as md

        self.assertEqual(
            self.kernel.info.version, f"trimesh {md.version('trimesh')}; manifold3d {md.version('manifold3d')}"
        )

    def test_the_kernel_satisfies_the_protocols_it_declares_and_only_those(self) -> None:
        self.assertIsInstance(self.kernel, GeometryKernel)
        self.assertIsInstance(self.kernel, MeshTransformKernel)
        self.assertIsInstance(self.kernel, MeshBooleanKernel)
        self.assertNotIsInstance(self.kernel, MeshSimplificationKernel)
        self.assertNotIsInstance(self.kernel, MeshRepairKernel)

    def test_simplification_and_repair_are_unsupported_and_never_run(self) -> None:
        for call, request in (
            (apply_mesh_simplification, MeshSimplificationRequest(mesh=cube(), target_face_count=6)),
            (apply_mesh_repair, MeshRepairRequest(mesh=cube(), actions=(MeshRepairAction.FIX_WINDING,))),
        ):
            with self.assertRaises(GeometryKernelError) as caught:
                call(self.kernel, request)  # type: ignore[arg-type]
            self.assertIs(caught.exception.code, Code.UNSUPPORTED_OPERATION)

    def test_declared_capabilities_match_the_reserved_set_rules(self) -> None:
        from shapein3d.geometry import RESERVED_CAPABILITIES

        self.assertFalse(set(self.kernel.info.capabilities) & RESERVED_CAPABILITIES)

    def test_limits_must_be_positive_integers(self) -> None:
        for bad in (0, -1, True, 1.5, "10", None):
            for name in ("max_vertices", "max_faces"):
                with self.subTest(name=name, bad=bad):
                    with self.assertRaises(ValueError):
                        self.Kernel(**{name: bad})  # type: ignore[arg-type]

    def test_independent_kernels_do_not_share_state(self) -> None:
        a, b = self.Kernel(), self.Kernel(max_faces=5)
        self.assertEqual(a.info, b.info)
        apply_mesh_transform(a, MeshTransformRequest(mesh=cube(), transform=Transform3D.identity()))
        with self.assertRaises(GeometryKernelError):
            apply_mesh_transform(b, MeshTransformRequest(mesh=cube(), transform=Transform3D.identity()))


class ConversionTests(EngineCase):
    def round_trip(self, m: Mesh3D, unit: str | None = None) -> Mesh3D:
        triangle_mesh = self.conv.to_trimesh(m, self.engines)
        return self.conv.from_trimesh(triangle_mesh, unit or m.unit.value, self.engines)

    def test_vertices_faces_and_order_are_preserved(self) -> None:
        m = tetrahedron()
        tri = self.conv.to_trimesh(m, self.engines)
        self.assertEqual([tuple(row) for row in tri.vertices.tolist()], [v.to_tuple() for v in m.vertices])
        self.assertEqual([tuple(row) for row in tri.faces.tolist()], [f.indices for f in m.faces])

    def test_trimesh_is_built_without_processing(self) -> None:
        # Coincident vertices, an unused vertex, a zero-area face and a duplicate face all survive conversion.
        m = mesh(
            [(0, 0, 0), (0, 0, 0), (1, 0, 0), (2, 0, 0), (9, 9, 9)],
            [(0, 2, 3), (0, 2, 3), (1, 2, 3)],
        )
        tri = self.conv.to_trimesh(m, self.engines)
        self.assertEqual((len(tri.vertices), len(tri.faces)), (5, 3))
        again = self.conv.from_trimesh(tri, "mm", self.engines)
        self.assertEqual(again, m)

    def test_the_winding_is_preserved(self) -> None:
        m = cube()
        self.assertAlmostEqual(self.conv.to_trimesh(m, self.engines).volume, 1.0, places=12)
        flipped = Mesh3D(vertices=m.vertices, faces=tuple(f.flipped() for f in m.faces), unit="mm", coordinate_convention=m.coordinate_convention)
        self.assertAlmostEqual(self.conv.to_trimesh(flipped, self.engines).volume, -1.0, places=12)
        self.assertEqual(self.round_trip(flipped), flipped)

    def test_round_trips_are_exact(self) -> None:
        samples = [tetrahedron(), cube("cm"), icosphere(2, 3.7, "in"), mesh([]), mesh([(1, 2, 3)]), mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)])]
        rng = random.Random(1)
        for _ in range(20):
            n = rng.randint(3, 30)
            pts = [tuple(rng.uniform(-1e3, 1e3) * 10 ** rng.randint(-20, 20) for _ in range(3)) for _ in range(n)]
            faces = [tuple(rng.sample(range(n), 3)) for _ in range(rng.randint(0, 40))]
            samples.append(mesh(pts, faces, rng.choice([u.value for u in LengthUnit])))
        for m in samples:
            with self.subTest(vertices=m.vertex_count, faces=m.face_count):
                back = self.round_trip(m)
                self.assertEqual(back, m)
                self.assertEqual(back.model_dump_json(), m.model_dump_json())
                self.assertEqual(back.bounds, m.bounds)

    def test_extreme_coordinates_survive(self) -> None:
        big, tiny = 1.7976931348623157e308, 5e-324
        m = mesh([(big, -big, tiny), (-tiny, 1e-300, 1e300), (0, 0, 0)], [(0, 1, 2)])
        self.assertEqual(self.round_trip(m), m)

    def test_the_unit_is_taken_from_the_caller_and_the_numbers_are_not_scaled(self) -> None:
        m = tetrahedron("mm")
        for unit in LengthUnit:
            back = self.round_trip(m, unit.value)
            self.assertIs(back.unit, unit)
            self.assertEqual(back.vertices, m.vertices)  # no unit conversion
            self.assertEqual(back.bounds.min_corner, m.bounds.min_corner)  # type: ignore[union-attr]

    def test_the_axes_are_not_swapped_or_flipped(self) -> None:
        m = mesh([(1, 2, 3), (-4, 5, -6), (7, -8, 9)], [(0, 1, 2)])
        tri = self.conv.to_trimesh(m, self.engines)
        self.assertEqual(tri.vertices.tolist(), [[1.0, 2.0, 3.0], [-4.0, 5.0, -6.0], [7.0, -8.0, 9.0]])
        self.assertEqual(tri.bounds.tolist(), [[-4.0, -8.0, -6.0], [7.0, 5.0, 9.0]])

    def test_the_convention_is_always_the_sdk_convention(self) -> None:
        self.assertEqual(self.round_trip(cube()).coordinate_convention, "shapein3d_rh_z_up_v1")

    def test_an_empty_mesh_converts_to_an_empty_trimesh_and_back(self) -> None:
        tri = self.conv.to_trimesh(mesh([]), self.engines)
        self.assertEqual((len(tri.vertices), len(tri.faces)), (0, 0))
        self.assertTrue(self.conv.from_trimesh(tri, "m", self.engines).is_empty)

    def test_engine_objects_are_independent_of_the_sdk_mesh(self) -> None:
        m = tetrahedron()
        before = m.model_dump_json()
        tri = self.conv.to_trimesh(m, self.engines)
        tri.vertices[:] = 99.0  # changing the native object ...
        tri.faces[:] = 0
        self.assertEqual(m.model_dump_json(), before)  # ... does not touch the SDK mesh
        fresh = self.conv.to_trimesh(m, self.engines)
        back = self.conv.from_trimesh(fresh, "mm", self.engines)
        fresh.vertices[:] = -1.0  # and changing it after conversion does not touch the result
        self.assertEqual(back, m)

    def test_two_conversions_do_not_share_memory(self) -> None:
        m = cube()
        a, b = self.conv.to_trimesh(m, self.engines), self.conv.to_trimesh(m, self.engines)
        a.vertices[0, 0] = 5.0
        self.assertEqual(b.vertices[0, 0], 0.0)

    def test_results_hold_python_numbers_only(self) -> None:
        assert_python_values(self, self.round_trip(icosphere(1)))

    def test_invalid_engine_data_is_rejected_not_repaired(self) -> None:
        np = self.engines.numpy
        with self.assertRaises(ValidationError):
            self.conv.arrays_to_mesh(np.array([[0, 0, np.nan]]), np.zeros((0, 3), dtype=int), "mm", np)
        with self.assertRaises(ValidationError):
            self.conv.arrays_to_mesh(np.array([[0.0, 0.0, np.inf]]), np.zeros((0, 3), dtype=int), "mm", np)
        with self.assertRaises(ValidationError):  # index out of range
            self.conv.arrays_to_mesh(np.zeros((3, 3)), np.array([[0, 1, 3]]), "mm", np)
        with self.assertRaises(ValidationError):  # negative index
            self.conv.arrays_to_mesh(np.zeros((3, 3)), np.array([[0, 1, -1]]), "mm", np)
        with self.assertRaises(ValidationError):  # repeated index
            self.conv.arrays_to_mesh(np.zeros((3, 3)), np.array([[0, 1, 1]]), "mm", np)
        with self.assertRaises(ValueError):
            self.conv.arrays_to_mesh(np.zeros((3, 2)), np.zeros((0, 3), dtype=int), "mm", np)
        with self.assertRaises(ValueError):
            self.conv.arrays_to_mesh(np.zeros((3, 3)), np.array([[0, 1]]), "mm", np)
        with self.assertRaises(ValidationError):
            self.conv.arrays_to_mesh(np.zeros((3, 3)), np.zeros((0, 3), dtype=int), "furlongs", np)

    def test_integer_dtypes_of_any_width_are_accepted(self) -> None:
        np = self.engines.numpy
        for dtype in (np.int32, np.int64, np.uint32, np.uint64):
            m = self.conv.arrays_to_mesh(np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=float), np.array([[0, 1, 2]], dtype=dtype), "mm", np)
            assert_python_values(self, m)


class TransformTests(EngineCase):
    def assertMatchesSdk(self, m: Mesh3D, t: Transform3D, result: Mesh3D, rel: float = 1e-12) -> None:
        self.assertEqual(result.vertex_count, m.vertex_count)
        for got, source in zip(result.vertices, m.vertices, strict=True):
            want = t.transform_point(source)
            for g, w in zip(got.to_tuple(), want.to_tuple(), strict=True):
                self.assertAlmostEqual(g, w, delta=rel * max(1.0, abs(w), *(abs(c) for c in source.to_tuple())))

    def test_identity_returns_the_same_mesh(self) -> None:
        for m in (tetrahedron(), cube("cm"), icosphere(2, 2.5)):
            self.assertEqual(self.transform(m, Transform3D.identity()), m)

    def test_translation(self) -> None:
        t = Transform3D.from_translation(Vector3D(x=10, y=-20, z=0.5))
        result = self.transform(cube(), t)
        self.assertEqual(result, translated(cube(), 10, -20, 0.5))
        self.assertEqual(result.faces, cube().faces)
        self.assertBounds(result, (10, -20, 0.5), (11, -19, 1.5))

    def test_rotation_follows_the_right_hand_rule_and_keeps_the_volume(self) -> None:
        t = Transform3D.from_axis_angle(Z, math.pi / 2)
        m = mesh([(1, 0, 0), (0, 1, 0), (0, 0, 1)], [(0, 1, 2)])
        result = self.transform(m, t)
        for got, want in zip(result.vertices, ((0, 1, 0), (-1, 0, 0), (0, 0, 1)), strict=True):
            self.assertTrue(got.is_close(V(*want), abs_tol=1e-15), (got, want))
        c = self.transform(cube(), Transform3D.from_axis_angle(V(1, 2, 3), 0.7))
        self.assertAlmostEqual(signed_volume(c), 1.0, places=12)
        self.assertEqual(c.faces, cube().faces)

    def test_non_uniform_scaling(self) -> None:
        t = Transform3D.from_scale(2, 3, 4)
        result = self.transform(cube(), t)
        self.assertAlmostEqual(signed_volume(result), 24.0, places=12)
        self.assertBounds(result, (0, 0, 0), (2, 3, 4))
        self.assertEqual(result.faces, cube().faces)

    def test_a_reflection_flips_the_winding_so_the_solid_stays_outward(self) -> None:
        for t in (Transform3D.from_scale(-1, 1, 1), Transform3D.from_scale(1, 1, -2), Transform3D.from_scale(-1, -1, -1)):
            m = tetrahedron()
            result = self.transform(m, t)
            with self.subTest(matrix=t.matrix):
                self.assertLess(determinant(t), 0)
                self.assertEqual(result.faces, tuple(f.flipped() for f in m.faces))
                self.assertGreater(signed_volume(result), 0)
                self.assertAlmostEqual(signed_volume(result), abs(determinant(t)) / 6, places=12)
                self.assertTrue(analyze_topology(result).is_consistently_oriented)
                self.assertMatchesSdk(m, t, result)

    def test_two_reflections_make_a_rotation_and_keep_the_winding(self) -> None:
        t = Transform3D.from_scale(-1, -1, 1)
        self.assertGreater(determinant(t), 0)
        m = tetrahedron()
        result = self.transform(m, t)
        self.assertEqual(result.faces, m.faces)
        self.assertGreater(signed_volume(result), 0)

    def test_faces_and_topology_are_preserved(self) -> None:
        m = icosphere(2)
        t = Transform3D.from_translation(Vector3D(x=1, y=2, z=3)) @ Transform3D.from_axis_angle(V(1, 1, 0), 1.1) @ Transform3D.from_scale(2, 2, 2)
        result = self.transform(m, t)
        self.assertEqual(result.faces, m.faces)
        self.assertEqual(analyze_topology(result), analyze_topology(m))
        self.assertTrue(validate_mesh(result).ok)

    def test_the_composition_order_is_the_sdks(self) -> None:
        move = Transform3D.from_translation(Vector3D(x=1, y=0, z=0))
        turn = Transform3D.from_axis_angle(Z, math.pi / 2)
        m = mesh([(1, 0, 0)])
        first_turn = self.transform(m, move @ turn).vertices[0]  # turn first, then move
        first_move = self.transform(m, turn @ move).vertices[0]
        self.assertTrue(first_turn.is_close(V(1, 1, 0), abs_tol=1e-15))
        self.assertTrue(first_move.is_close(V(0, 2, 0), abs_tol=1e-15))

    def test_negative_large_and_small_coordinates(self) -> None:
        t = Transform3D.from_axis_angle(V(0, 1, 1), 0.3) @ Transform3D.from_scale(1.5, 0.5, 2)
        for scale in (1e-150, 1e-6, 1.0, 1e6, 1e150):
            pts = [(-3 * scale, 4 * scale, -5 * scale), (6 * scale, -7 * scale, 8 * scale), (scale, scale, -scale)]
            m = mesh(pts, [(0, 1, 2)])
            with self.subTest(scale=scale):
                self.assertMatchesSdk(m, t, self.transform(m, t), rel=1e-11)

    def test_bounds_agree_with_the_sdk_box_transform(self) -> None:
        rng = random.Random(2)
        for _ in range(30):
            m = scaled_cube(rng.uniform(0.5, 5), (rng.uniform(-5, 5), rng.uniform(-5, 5), rng.uniform(-5, 5)))
            t = (
                Transform3D.from_translation(V(*(rng.uniform(-9, 9) for _ in range(3))))
                @ Transform3D.from_axis_angle(V(rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(0.5, 2)), rng.uniform(-4, 4))
                @ Transform3D.from_scale(*(rng.choice([-1, 1]) * rng.uniform(0.3, 3) for _ in range(3)))
            )
            result = self.transform(m, t)
            box = m.bounds.transformed(t)  # type: ignore[union-attr]
            got = result.bounds
            assert got is not None
            slack = 1e-9
            for a, b in zip(box.min_corner.to_tuple() + box.max_corner.to_tuple(), got.min_corner.to_tuple() + got.max_corner.to_tuple(), strict=True):
                self.assertAlmostEqual(a, b, delta=slack * max(1.0, abs(a)))
            lows = box.min_corner.to_tuple()
            highs = box.max_corner.to_tuple()
            for vertex in result.vertices:
                for axis, value in enumerate((vertex.x, vertex.y, vertex.z)):
                    margin = slack * max(1.0, abs(lows[axis]), abs(highs[axis]))
                    self.assertGreaterEqual(value, lows[axis] - margin)
                    self.assertLessEqual(value, highs[axis] + margin)

    def test_random_transforms_match_the_sdk_transform_and_the_determinant(self) -> None:
        rng = random.Random(3)
        for _ in range(60):
            m = icosphere(rng.randint(0, 1), rng.uniform(0.5, 4))
            t = (
                Transform3D.from_translation(V(*(rng.uniform(-50, 50) for _ in range(3))))
                @ Transform3D.from_axis_angle(V(rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(0.2, 1)), rng.uniform(-7, 7))
                @ Transform3D.from_scale(*(rng.choice([-1, 1]) * rng.uniform(0.2, 4) for _ in range(3)))
            )
            result = self.transform(m, t)
            self.assertMatchesSdk(m, t, result, rel=1e-11)
            mirrored = determinant(t) < 0
            self.assertEqual(result.faces, tuple(f.flipped() for f in m.faces) if mirrored else m.faces)
            self.assertAlmostEqual(signed_volume(result) / signed_volume(m), abs(determinant(t)), delta=1e-9 * abs(determinant(t)))

    def test_the_unit_and_convention_are_preserved(self) -> None:
        for unit in LengthUnit:
            result = self.transform(tetrahedron(unit.value), Transform3D.from_scale(2, 2, 2))
            self.assertIs(result.unit, unit)
            self.assertEqual(result.coordinate_convention, "shapein3d_rh_z_up_v1")

    def test_empty_and_vertex_only_meshes(self) -> None:
        t = Transform3D.from_translation(Vector3D(x=1, y=2, z=3))
        empty = mesh([])
        self.assertEqual(self.transform(empty, t), empty)
        points = mesh([(0, 0, 0), (1, 1, 1)])
        moved = self.transform(points, t)
        self.assertEqual(moved.vertices, (V(1, 2, 3), V(2, 3, 4)))
        self.assertEqual(moved.faces, ())

    def test_a_transform_that_overflows_is_rejected(self) -> None:
        m = mesh([(1e300, 0, 0), (0, 1e300, 0), (0, 0, 1e300)], [(0, 1, 2)])
        with self.assertRaises(GeometryKernelError) as caught:
            self.transform(m, Transform3D.from_scale(1e300, 1, 1))
        self.assertIs(caught.exception.code, Code.INVALID_GEOMETRY_INPUT)

    def test_the_input_mesh_is_not_modified(self) -> None:
        m = icosphere(1)
        before = m.model_dump_json()
        self.transform(m, Transform3D.from_scale(2, 3, 4))
        self.assertEqual(m.model_dump_json(), before)

    def test_results_are_sdk_values(self) -> None:
        assert_python_values(self, self.transform(icosphere(1), Transform3D.from_axis_angle(X, 0.4)))

    def test_open_and_degenerate_meshes_can_be_transformed(self) -> None:
        # A transform needs no solid: it does not check or repair anything.
        open_quad = mesh([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [(0, 1, 2), (0, 2, 3)])
        result = self.transform(open_quad, Transform3D.from_translation(Vector3D(x=1, y=0, z=0)))
        self.assertEqual(result.faces, open_quad.faces)
        degenerate = mesh([(0, 0, 0), (1, 0, 0), (2, 0, 0)], [(0, 1, 2)])
        self.assertEqual(self.transform(degenerate, Transform3D.identity()), degenerate)


class BooleanTests(EngineCase):
    def test_overlapping_cubes_union(self) -> None:
        a, b = cube(), translated(cube(), 0.5, 0.5, 0.5)
        result = self.boolean("union", a, b)
        self.assertClosedSolid(result)
        self.assertAlmostEqual(signed_volume(result), 1.875, places=12)
        self.assertBounds(result, (0, 0, 0), (1.5, 1.5, 1.5))
        self.assertEqual(analyze_topology(result).component_count, 1)

    def test_overlapping_cubes_intersection(self) -> None:
        a, b = cube(), translated(cube(), 0.5, 0.5, 0.5)
        result = self.boolean("intersection", a, b)
        self.assertClosedSolid(result)
        self.assertAlmostEqual(signed_volume(result), 0.125, places=12)
        self.assertBounds(result, (0.5, 0.5, 0.5), (1, 1, 1))
        self.assertEqual(result.face_count, 12)

    def test_overlapping_cubes_difference(self) -> None:
        a, b = cube(), translated(cube(), 0.5, 0.5, 0.5)
        result = self.boolean("difference", a, b)
        self.assertClosedSolid(result)
        self.assertAlmostEqual(signed_volume(result), 0.875, places=12)
        self.assertBounds(result, (0, 0, 0), (1, 1, 1))

    def test_difference_is_not_commutative(self) -> None:
        a, b = scaled_cube(2), scaled_cube(1, (1, 1, 1))
        ab, ba = self.boolean("difference", a, b), self.boolean("difference", b, a)
        self.assertAlmostEqual(signed_volume(ab), 8 - 1, places=12)
        self.assertTrue(ba.is_empty)  # b lies inside a, so b minus a is nothing
        self.assertEqual(ab.bounds, a.bounds)

    def test_non_overlapping_solids(self) -> None:
        a, b = cube(), translated(cube(), 5, 0, 0)
        union = self.boolean("union", a, b)
        self.assertAlmostEqual(signed_volume(union), 2.0, places=12)
        self.assertEqual(analyze_topology(union).component_count, 2)
        self.assertTrue(analyze_topology(union).is_watertight)
        self.assertTrue(self.boolean("intersection", a, b).is_empty)
        difference = self.boolean("difference", a, b)
        self.assertAlmostEqual(signed_volume(difference), 1.0, places=12)
        self.assertBounds(difference, (0, 0, 0), (1, 1, 1))

    def test_solids_that_only_touch(self) -> None:
        a, b = cube(), translated(cube(), 1, 0, 0)
        union = self.boolean("union", a, b)
        self.assertClosedSolid(union)
        self.assertAlmostEqual(signed_volume(union), 2.0, places=12)
        self.assertEqual(analyze_topology(union).component_count, 1)  # the shared face is dissolved
        self.assertTrue(self.boolean("intersection", a, b).is_empty)
        self.assertAlmostEqual(signed_volume(self.boolean("difference", a, b)), 1.0, places=12)

    def test_identical_solids(self) -> None:
        a = cube()
        union = self.boolean("union", a, a)
        self.assertClosedSolid(union)
        self.assertAlmostEqual(signed_volume(union), 1.0, places=12)
        self.assertBounds(union, (0, 0, 0), (1, 1, 1))
        self.assertAlmostEqual(signed_volume(self.boolean("intersection", a, a)), 1.0, places=12)
        self.assertTrue(self.boolean("difference", a, a).is_empty)

    def test_a_cavity_is_a_valid_result(self) -> None:
        outer, inner = scaled_cube(3), scaled_cube(1, (1, 1, 1))
        result = self.boolean("difference", outer, inner)
        self.assertClosedSolid(result)
        self.assertAlmostEqual(signed_volume(result), 26.0, places=11)
        topology = analyze_topology(result)
        self.assertEqual(topology.component_count, 2)  # outer shell and inner shell
        self.assertBounds(result, (0, 0, 0), (3, 3, 3))
        self.assertEqual(self.boolean("intersection", outer, inner), self.boolean("intersection", inner, outer))
        self.assertAlmostEqual(signed_volume(self.boolean("union", outer, inner)), 27.0, places=11)

    def test_a_cube_and_a_tetrahedron_with_a_different_face_count(self) -> None:
        result = self.boolean("intersection", cube(), tetrahedron())
        self.assertClosedSolid(result)
        self.assertAlmostEqual(signed_volume(result), 1 / 6, places=12)

    def test_curved_solids_obey_inclusion_exclusion(self) -> None:
        a = icosphere(2, 1.0)
        b = translated(icosphere(2, 1.0), 0.8, 0.3, 0.2)
        union, inter = self.boolean("union", a, b), self.boolean("intersection", a, b)
        diff = self.boolean("difference", a, b)
        va, vb = signed_volume(a), signed_volume(b)
        for result in (union, inter, diff):
            self.assertClosedSolid(result)
        self.assertAlmostEqual(signed_volume(union) + signed_volume(inter), va + vb, delta=1e-9 * (va + vb))
        self.assertAlmostEqual(signed_volume(diff), va - signed_volume(inter), delta=1e-9 * va)

    def test_random_placements_satisfy_the_set_identities(self) -> None:
        rng = random.Random(4)
        for _ in range(25):
            a = scaled_cube(rng.uniform(1, 3), (rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1)))
            b = scaled_cube(rng.uniform(1, 3), (rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1)))
            va, vb = signed_volume(a), signed_volume(b)
            union, inter, diff = (self.boolean(op, a, b) for op in ("union", "intersection", "difference"))
            with self.subTest(a=a.bounds, b=b.bounds):
                self.assertAlmostEqual(signed_volume(union) + signed_volume(inter), va + vb, delta=1e-9 * (va + vb))
                self.assertAlmostEqual(signed_volume(diff), va - signed_volume(inter), delta=1e-9 * va)
                self.assertGreaterEqual(signed_volume(union) + 1e-9, max(va, vb))
                self.assertLessEqual(signed_volume(inter), min(va, vb) + 1e-9)
                # exact for axis-aligned boxes: the intersection is a box
                lo = tuple(max(p, q) for p, q in zip(a.bounds.min_corner.to_tuple(), b.bounds.min_corner.to_tuple(), strict=True))  # type: ignore[union-attr]
                hi = tuple(min(p, q) for p, q in zip(a.bounds.max_corner.to_tuple(), b.bounds.max_corner.to_tuple(), strict=True))  # type: ignore[union-attr]
                expected = math.prod(max(0.0, h - l) for l, h in zip(lo, hi, strict=True))
                self.assertAlmostEqual(signed_volume(inter), expected, delta=1e-9)

    def test_units_are_never_scaled(self) -> None:
        a, b = cube("cm"), translated(cube("cm"), 0.5, 0.5, 0.5)
        result = self.boolean("union", a, b)
        self.assertIs(result.unit, LengthUnit.CM)
        self.assertAlmostEqual(signed_volume(result), 1.875, places=12)  # cubic centimetres, same number
        self.assertBounds(result, (0, 0, 0), (1.5, 1.5, 1.5))
        for unit in LengthUnit:
            self.assertIs(self.boolean("intersection", cube(unit.value), translated(cube(unit.value), 0.5, 0, 0)).unit, unit)

    def test_operands_in_different_units_cannot_be_combined(self) -> None:
        with self.assertRaises(ValidationError):
            MeshBooleanRequest(operation="union", left=cube("mm"), right=cube("m"))

    def test_the_convention_is_preserved(self) -> None:
        self.assertEqual(self.boolean("union", cube(), tetrahedron()).coordinate_convention, "shapein3d_rh_z_up_v1")

    def test_the_inputs_are_not_modified(self) -> None:
        a, b = icosphere(1), translated(icosphere(1), 0.5, 0, 0)
        before = (a.model_dump_json(), b.model_dump_json())
        self.boolean("union", a, b)
        self.assertEqual((a.model_dump_json(), b.model_dump_json()), before)

    def test_unused_vertices_are_allowed_and_dropped(self) -> None:
        a = cube()
        with_extra = Mesh3D(vertices=a.vertices + (V(9, 9, 9),), faces=a.faces, unit="mm", coordinate_convention=a.coordinate_convention)
        result = self.boolean("union", with_extra, translated(cube(), 0.5, 0, 0))
        self.assertClosedSolid(result)
        self.assertAlmostEqual(signed_volume(result), 1.5, places=12)
        self.assertBounds(result, (0, 0, 0), (1.5, 1, 1))

    def test_results_are_sdk_values_and_deterministic(self) -> None:
        a, b = icosphere(1), translated(icosphere(1), 0.6, 0.1, 0)
        first = self.boolean("union", a, b)
        assert_python_values(self, first)
        self.assertEqual(self.boolean("union", a, b), first)


class BooleanEmptyOperandTests(EngineCase):
    def test_empty_operands_follow_set_arithmetic(self) -> None:
        empty, a = mesh([]), cube()
        self.assertEqual(self.boolean("union", a, empty), a)
        self.assertEqual(self.boolean("union", empty, a), a)
        self.assertEqual(self.boolean("difference", a, empty), a)
        self.assertTrue(self.boolean("difference", empty, a).is_empty)
        self.assertTrue(self.boolean("intersection", a, empty).is_empty)
        self.assertTrue(self.boolean("intersection", empty, a).is_empty)
        for op in ("union", "difference", "intersection"):
            self.assertTrue(self.boolean(op, empty, empty).is_empty)

    def test_the_empty_result_keeps_the_unit(self) -> None:
        result = self.boolean("intersection", cube("in"), mesh([], unit="in"))
        self.assertIs(result.unit, LengthUnit.IN)

    def test_a_non_empty_operand_is_still_checked_next_to_an_empty_one(self) -> None:
        open_cube = Mesh3D(vertices=cube().vertices, faces=cube().faces[:-1], unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")
        for op in ("union", "difference", "intersection"):
            with self.assertRaises(GeometryKernelError) as caught:
                self.boolean(op, open_cube, mesh([]))
            self.assertIs(caught.exception.code, Code.INVALID_GEOMETRY_INPUT)


class BooleanInvalidInputTests(EngineCase):
    def assertInvalidInput(self, bad: Mesh3D) -> None:
        for op in ("union", "difference", "intersection"):
            for left, right in ((bad, cube()), (cube(), bad)):
                with self.subTest(op=op, bad_is_left=left is bad):
                    with self.assertRaises(GeometryKernelError) as caught:
                        self.boolean(op, left, right)
                    self.assertIs(caught.exception.code, Code.INVALID_GEOMETRY_INPUT)

    def test_an_open_mesh_is_rejected(self) -> None:
        c = cube()
        self.assertInvalidInput(Mesh3D(vertices=c.vertices, faces=c.faces[:-1], unit="mm", coordinate_convention=c.coordinate_convention))
        self.assertInvalidInput(mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)]))

    def test_an_inside_out_mesh_is_rejected(self) -> None:
        c = cube()
        self.assertInvalidInput(Mesh3D(vertices=c.vertices, faces=tuple(f.flipped() for f in c.faces), unit="mm", coordinate_convention=c.coordinate_convention))

    def test_a_mesh_with_one_flipped_face_is_rejected(self) -> None:
        c = cube()
        faces = (c.faces[0].flipped(),) + c.faces[1:]
        self.assertInvalidInput(Mesh3D(vertices=c.vertices, faces=faces, unit="mm", coordinate_convention=c.coordinate_convention))

    def test_degenerate_triangles_are_rejected(self) -> None:
        c = cube()
        verts = c.vertices + (V(0.5, 0, 0), V(0.25, 0, 0))
        # a zero-area triangle on an existing edge line, glued to the cube
        self.assertInvalidInput(Mesh3D(vertices=verts, faces=c.faces + (F(0, 8, 9),), unit="mm", coordinate_convention=c.coordinate_convention))
        flat = mesh([(0, 0, 0), (1, 0, 0), (2, 0, 0)], [(0, 1, 2)])
        self.assertInvalidInput(flat)

    def test_duplicate_and_reversed_duplicate_faces_are_rejected(self) -> None:
        c = cube()
        self.assertInvalidInput(Mesh3D(vertices=c.vertices, faces=c.faces + (c.faces[0],), unit="mm", coordinate_convention=c.coordinate_convention))
        self.assertInvalidInput(Mesh3D(vertices=c.vertices, faces=c.faces + (c.faces[0].flipped(),), unit="mm", coordinate_convention=c.coordinate_convention))

    def test_an_unwelded_triangle_soup_is_rejected_and_not_welded(self) -> None:
        c = cube()
        soup_vertices = tuple(c.vertices[i] for f in c.faces for i in f.indices)
        soup = Mesh3D(
            vertices=soup_vertices,
            faces=tuple(F(3 * k, 3 * k + 1, 3 * k + 2) for k in range(c.face_count)),
            unit="mm",
            coordinate_convention=c.coordinate_convention,
        )
        self.assertInvalidInput(soup)

    def test_a_vertex_pinched_operand_is_accepted_with_exact_results(self) -> None:
        # Two tetrahedra that share only one vertex: every edge is manifold, the vertex is not.
        a = tetrahedron()
        remap = {0: 0, 1: 4, 2: 5, 3: 6}  # b's vertex 0 is a's vertex 0; its others are new
        b_faces = [
            F(remap[f.v0], remap[f.v1], remap[f.v2]).flipped()  # b is the point reflection of a, so flip for outward winding
            for f in a.faces
        ]
        pinched = Mesh3D(
            vertices=a.vertices + (V(-1, 0, 0), V(0, -1, 0), V(0, 0, -1)),
            faces=a.faces + tuple(b_faces),
            unit="mm",
            coordinate_convention=a.coordinate_convention,
        )
        self.assertGreater(signed_volume(pinched), 0)
        self.assertTrue(analyze_topology(pinched).is_watertight)  # edge counts cannot see the pinch
        # Manifold3D is edge-based and accepts a pinched vertex. Measured results are exact for this case and the
        # kernel's output checks still apply, so the operand is accepted rather than rejected.
        for op, expected in (('union', 1 + 1 / 6), ('difference', 1 / 6), ('intersection', 1 / 6)):
            with self.subTest(op=op):
                self.assertAlmostEqual(signed_volume(self.boolean(op, pinched, cube())), expected, places=12)

    def test_an_edge_shared_by_three_faces_is_rejected(self) -> None:
        book = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)], [(0, 1, 2), (0, 1, 3), (0, 1, 4)])
        self.assertInvalidInput(book)

    def test_a_mesh_of_zero_volume_is_rejected(self) -> None:
        flat_closed = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2), (0, 2, 1)])  # two coincident faces
        self.assertInvalidInput(flat_closed)

    def test_nothing_is_repaired_the_error_does_not_leak_geometry(self) -> None:
        c = cube()
        bad = Mesh3D(vertices=c.vertices, faces=c.faces[:-1], unit="mm", coordinate_convention=c.coordinate_convention)
        before = bad.model_dump_json()
        with self.assertRaises(GeometryKernelError) as caught:
            self.boolean("union", bad, cube())
        self.assertEqual(bad.model_dump_json(), before)
        self.assertNotIn("0.0", str(caught.exception))
        self.assertEqual(str(caught.exception), str(GeometryKernelError(Code.INVALID_GEOMETRY_INPUT)))


class ResourceLimitTests(EngineCase):
    def test_large_meshes_are_rejected_before_conversion(self) -> None:
        small = self.Kernel(max_vertices=7)
        with self.assertRaises(GeometryKernelError) as caught:
            apply_mesh_boolean(small, MeshBooleanRequest(operation="union", left=cube(), right=cube()))
        self.assertIs(caught.exception.code, Code.RESOURCE_LIMIT_EXCEEDED)
        with self.assertRaises(GeometryKernelError) as caught:
            apply_mesh_transform(small, MeshTransformRequest(mesh=cube(), transform=Transform3D.identity()))
        self.assertIs(caught.exception.code, Code.RESOURCE_LIMIT_EXCEEDED)

    def test_the_limits_are_inclusive(self) -> None:
        exact = self.Kernel(max_vertices=8, max_faces=12)
        apply_mesh_transform(exact, MeshTransformRequest(mesh=cube(), transform=Transform3D.identity()))
        apply_mesh_boolean(exact, MeshBooleanRequest(operation="intersection", left=cube(), right=cube()))
        with self.assertRaises(GeometryKernelError):
            apply_mesh_transform(self.Kernel(max_faces=11), MeshTransformRequest(mesh=cube(), transform=Transform3D.identity()))

    def test_the_default_limits_allow_ordinary_meshes(self) -> None:
        apply_mesh_transform(self.kernel, MeshTransformRequest(mesh=icosphere(3), transform=Transform3D.identity()))


class ErrorTranslationTests(EngineCase):
    """Backend failures become SDK errors with the original kept as the cause. The engines are replaced by stand-ins."""

    def kernel_with(self, **engine_overrides: object) -> object:
        kernel = self.Kernel()
        kernel._engines = kernel._engines._replace(**engine_overrides)  # type: ignore[attr-defined]
        return kernel

    def real_manifold(self) -> object:
        return self.engines.manifold3d

    def failing_manifold(self, exc: BaseException) -> SimpleNamespace:
        real = self.real_manifold()

        def boom(*_a: object, **_k: object) -> object:
            raise exc

        return SimpleNamespace(Mesh64=real.Mesh64, Error=real.Error, Manifold=boom)  # type: ignore[attr-defined]

    def test_backend_exceptions_are_translated_and_chained(self) -> None:
        cases = (
            (RuntimeError("engine crashed"), Code.KERNEL_EXECUTION_FAILED),
            (ValueError("bad"), Code.KERNEL_EXECUTION_FAILED),
            (MemoryError(), Code.RESOURCE_LIMIT_EXCEEDED),
            (TimeoutError(), Code.RESOURCE_LIMIT_EXCEEDED),
            (ImportError("native library gone"), Code.KERNEL_UNAVAILABLE),
        )
        for exc, code in cases:
            kernel = self.kernel_with(manifold3d=self.failing_manifold(exc))
            with self.subTest(exc=type(exc).__name__):
                with self.assertRaises(GeometryKernelError) as caught:
                    apply_mesh_boolean(kernel, MeshBooleanRequest(operation="union", left=cube(), right=cube()))  # type: ignore[arg-type]
                self.assertIs(caught.exception.code, code)
                self.assertIs(caught.exception.__cause__, exc)
                self.assertNotIsInstance(caught.exception, type(exc))

    def test_a_trimesh_failure_during_a_transform_is_translated(self) -> None:
        exc = RuntimeError("trimesh broke")
        with mock.patch.object(self.engines.trimesh.Trimesh, "apply_transform", side_effect=exc):
            with self.assertRaises(GeometryKernelError) as caught:
                self.transform(cube(), Transform3D.identity())
        self.assertIs(caught.exception.code, Code.KERNEL_EXECUTION_FAILED)
        self.assertIs(caught.exception.__cause__, exc)

    def test_keyboard_interrupts_are_not_swallowed(self) -> None:
        with mock.patch.object(self.engines.trimesh.Trimesh, "apply_transform", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.transform(cube(), Transform3D.identity())
        kernel = self.kernel_with(manifold3d=self.failing_manifold(SystemExit(3)))
        with self.assertRaises(SystemExit):
            apply_mesh_boolean(kernel, MeshBooleanRequest(operation="union", left=cube(), right=cube()))  # type: ignore[arg-type]

    def test_the_backend_is_called_once_with_no_retry(self) -> None:
        calls: list[int] = []
        real = self.real_manifold()

        def counting(*_a: object, **_k: object) -> object:
            calls.append(1)
            raise RuntimeError("fail")

        kernel = self.kernel_with(manifold3d=SimpleNamespace(Mesh64=real.Mesh64, Error=real.Error, Manifold=counting))  # type: ignore[attr-defined]
        with self.assertRaises(GeometryKernelError):
            apply_mesh_boolean(kernel, MeshBooleanRequest(operation="union", left=cube(), right=cube()))  # type: ignore[arg-type]
        self.assertEqual(len(calls), 1)  # the left operand's construction failed; nothing was retried

    def test_error_messages_do_not_contain_the_backend_text(self) -> None:
        secret = "C:\\secret\\path\\engine.dll"
        kernel = self.kernel_with(manifold3d=self.failing_manifold(RuntimeError(secret)))
        with self.assertRaises(GeometryKernelError) as caught:
            apply_mesh_boolean(kernel, MeshBooleanRequest(operation="union", left=cube(), right=cube()))  # type: ignore[arg-type]
        self.assertNotIn("secret", str(caught.exception))
        self.assertNotIn("secret", repr(caught.exception))


class InvalidResultTests(EngineCase):
    """A backend that returns something wrong is caught, so success is never assumed from a returned object."""

    class Proxy:
        """Delegates to a real Manifold but lets a test replace the combined result."""

        def __init__(self, inner: object, replace: object = None) -> None:
            self.inner, self.replace = inner, replace

        def status(self) -> object:
            return self.inner.status()  # type: ignore[attr-defined]

        def volume(self) -> float:
            return self.inner.volume()  # type: ignore[attr-defined]

        def is_empty(self) -> bool:
            return self.inner.is_empty()  # type: ignore[attr-defined]

        def _combine(self, other: "InvalidResultTests.Proxy", name: str) -> "InvalidResultTests.Proxy":
            real = getattr(self.inner, name)(other.inner)
            return InvalidResultTests.Proxy(self.replace if self.replace is not None else real)

        def __add__(self, other: "InvalidResultTests.Proxy") -> "InvalidResultTests.Proxy":
            return self._combine(other, "__add__")

        def __sub__(self, other: "InvalidResultTests.Proxy") -> "InvalidResultTests.Proxy":
            return self._combine(other, "__sub__")

        def __xor__(self, other: "InvalidResultTests.Proxy") -> "InvalidResultTests.Proxy":
            return self._combine(other, "__xor__")

        def to_mesh64(self) -> object:
            return self.inner.to_mesh64()  # type: ignore[attr-defined]

    def kernel_returning(self, replacement: object) -> object:
        real = self.engines.manifold3d
        factory = lambda mesh64: self.Proxy(real.Manifold(mesh64), replacement)  # noqa: E731
        kernel = self.Kernel()
        kernel._engines = kernel._engines._replace(  # type: ignore[attr-defined]
            manifold3d=SimpleNamespace(Mesh64=real.Mesh64, Error=real.Error, Manifold=factory)
        )
        return kernel

    def do_boolean(self, kernel: object, op: str = "union", a: Mesh3D | None = None, b: Mesh3D | None = None) -> Mesh3D:
        return apply_mesh_boolean(kernel, MeshBooleanRequest(operation=op, left=a or cube(), right=b or translated(cube(), 0.5, 0.5, 0.5)))  # type: ignore[arg-type]

    def expect_invalid(self, kernel: object, **kwargs: object) -> None:
        with self.assertRaises(GeometryKernelError) as caught:
            self.do_boolean(kernel, **kwargs)  # type: ignore[arg-type]
        self.assertIs(caught.exception.code, Code.INVALID_KERNEL_RESULT)

    def solid(self, m: Mesh3D) -> object:
        np, real = self.engines.numpy, self.engines.manifold3d
        vertices, faces = self.conv.mesh_to_arrays(m, np)
        return real.Manifold(real.Mesh64(vert_properties=vertices, tri_verts=faces.astype(np.uint64)))

    def test_the_genuine_proxy_path_still_succeeds(self) -> None:
        result = self.do_boolean(self.kernel_returning(None))
        self.assertAlmostEqual(signed_volume(result), 1.875, places=12)

    def test_an_open_result_is_rejected(self) -> None:
        # The stand-in "result" is a real manifold built from a cube, but its mesh output is replaced by an open one.
        open_cube = Mesh3D(vertices=cube().vertices, faces=cube().faces[:-1], unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")
        np = self.engines.numpy
        vertices, faces = self.conv.mesh_to_arrays(open_cube, np)
        replacement = SimpleNamespace(
            status=lambda: self.engines.manifold3d.Error.NoError,
            volume=lambda: 1.0,
            is_empty=lambda: False,
            to_mesh64=lambda: SimpleNamespace(vert_properties=vertices, tri_verts=faces),
        )
        self.expect_invalid(self.kernel_returning(replacement))

    def test_a_result_with_the_wrong_volume_is_rejected(self) -> None:
        # A union that is smaller than one of its operands cannot be right, even if it is a valid closed mesh.
        small = self.solid(scaled_cube(0.5))
        self.expect_invalid(self.kernel_returning(small))

    def test_an_intersection_larger_than_an_operand_is_rejected(self) -> None:
        big = self.solid(scaled_cube(3))
        self.expect_invalid(self.kernel_returning(big), op="intersection")

    def test_a_result_outside_the_expected_bounds_is_rejected(self) -> None:
        far = self.solid(scaled_cube(1, (50, 50, 50)))
        self.expect_invalid(self.kernel_returning(far), op="difference")

    def test_an_inside_out_result_is_rejected(self) -> None:
        np, real = self.engines.numpy, self.engines.manifold3d
        vertices, faces = self.conv.mesh_to_arrays(cube(), np)
        replacement = SimpleNamespace(
            status=lambda: real.Error.NoError,
            volume=lambda: -1.0,
            is_empty=lambda: False,
            to_mesh64=lambda: SimpleNamespace(vert_properties=vertices, tri_verts=faces[:, ::-1].copy()),
        )
        self.expect_invalid(self.kernel_returning(replacement))

    def test_an_empty_union_is_rejected_but_an_empty_intersection_is_fine(self) -> None:
        real = self.engines.manifold3d
        empty = SimpleNamespace(status=lambda: real.Error.NoError, volume=lambda: 0.0, is_empty=lambda: True)
        self.expect_invalid(self.kernel_returning(empty), op="union")
        self.assertTrue(self.do_boolean(self.kernel_returning(empty), op="intersection").is_empty)

    def test_garbage_vertex_data_is_rejected(self) -> None:
        np, real = self.engines.numpy, self.engines.manifold3d
        replacement = SimpleNamespace(
            status=lambda: real.Error.NoError,
            volume=lambda: 1.0,
            is_empty=lambda: False,
            to_mesh64=lambda: SimpleNamespace(vert_properties=np.array([[np.nan, 0, 0], [1, 0, 0], [0, 1, 0]]), tri_verts=np.array([[0, 1, 2]])),
        )
        self.expect_invalid(self.kernel_returning(replacement))

    def test_a_backend_error_status_is_translated(self) -> None:
        real = self.engines.manifold3d
        for status, code in ((real.Error.ResultTooLarge, Code.RESOURCE_LIMIT_EXCEEDED), (real.Error.NotManifold, Code.KERNEL_EXECUTION_FAILED)):
            replacement = SimpleNamespace(status=lambda s=status: s, volume=lambda: 0.0, is_empty=lambda: True)
            with self.subTest(status=str(status)):
                with self.assertRaises(GeometryKernelError) as caught:
                    self.do_boolean(self.kernel_returning(replacement))
                self.assertIs(caught.exception.code, code)


class GuardedCallTests(EngineCase):
    def test_the_guarded_calls_return_sdk_owned_results(self) -> None:
        moved = apply_mesh_transform(self.kernel, MeshTransformRequest(mesh=cube(), transform=Transform3D.from_translation(Vector3D(x=1, y=0, z=0))))
        combined = apply_mesh_boolean(self.kernel, MeshBooleanRequest(operation=MeshBooleanOperation.UNION, left=cube(), right=moved))
        for result in (moved, combined):
            assert_python_values(self, result)
            self.assertTrue(validate_mesh(result).ok)
        self.assertAlmostEqual(signed_volume(combined), 2.0, places=12)

    def test_an_end_to_end_pipeline(self) -> None:
        # Build a frame: a cube with a smaller cube removed, then rotate it and measure it.
        outer = scaled_cube(10)
        drill = Transform3D.from_translation(V(3, 3, -5)) @ Transform3D.from_scale(4, 4, 20)
        hole = apply_mesh_transform(self.kernel, MeshTransformRequest(mesh=cube(), transform=drill))
        drilled = apply_mesh_boolean(self.kernel, MeshBooleanRequest(operation="difference", left=outer, right=hole))
        self.assertClosedSolid(drilled)
        self.assertAlmostEqual(signed_volume(drilled), 1000 - 4 * 4 * 10, places=9)
        turned = apply_mesh_transform(self.kernel, MeshTransformRequest(mesh=drilled, transform=Transform3D.from_axis_angle(Z, math.pi / 3)))
        self.assertAlmostEqual(signed_volume(turned), signed_volume(drilled), delta=1e-9 * signed_volume(drilled))
        self.assertEqual(analyze_topology(turned), analyze_topology(drilled))


if __name__ == "__main__":
    unittest.main()
