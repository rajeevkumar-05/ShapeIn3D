"""Independent verification of real geometry operations (needs the optional ``geometry-mesh`` extra).

Every expected number in this file is derived analytically, by hand, from the box geometry of the
operands (the volume of an axis-aligned box is the product of its sides, and the overlap of two boxes is
the product of the overlaps of their ranges). The results of the engines are then measured with the SDK's
own code (exact rational volume, exact topology, exact self-intersection analysis), which shares no code
with Trimesh or Manifold3D. Trimesh's volume is used only as an extra opinion.

All box coordinates are multiples of 1/8, which are exact binary floats, so the expected volumes are
exact and the only tolerance needed is for the rounding of the engines' own arithmetic. That tolerance is
``1e-12`` relative: Manifold3D computes in double precision (about 1e-16 per operation) and the largest
mesh here has a few hundred faces, so a few hundred operations cannot reach 1e-12; a wrong result is off by
a face or a corner, which is of order 1e-1 to 1e-3 of the volume.
"""

import importlib.util
import math
import random
import unittest
from types import SimpleNamespace

from geometry_samples import cube, icosphere, mesh, translated
from shapein3d.contracts import Transform3D, Vector3D
from shapein3d.geometry import (
    GeometryKernelError,
    GeometryKernelErrorCode,
    IntegrityLimits,
    IntegritySeverity,
    Mesh3D,
    MeshBooleanRequest,
    MeshTransformRequest,
    ReadinessProfile,
    ReadinessStatus,
    analyze_integrity,
    analyze_topology,
    apply_mesh_boolean,
    apply_mesh_transform,
    check_operation_readiness,
    mesh_signed_volume,
    validate_mesh,
)

HAVE_ENGINES = all(importlib.util.find_spec(name) is not None for name in ("numpy", "trimesh", "manifold3d"))
REQUIRES_ENGINES = unittest.skipUnless(HAVE_ENGINES, "requires the optional geometry-mesh extra (numpy, trimesh, manifold3d)")

Code = GeometryKernelErrorCode
TOLERANCE = 1e-12

Box = tuple[tuple[float, float, float], tuple[float, float, float]]  # (low corner, high corner)


def box_mesh(box: Box) -> Mesh3D:
    (x0, y0, z0), (x1, y1, z1) = box
    base = cube()
    return mesh([(x0 + v.x * (x1 - x0), y0 + v.y * (y1 - y0), z0 + v.z * (z1 - z0)) for v in base.vertices], [f.indices for f in base.faces])


def box_volume(box: Box) -> float:
    return math.prod(hi - lo for lo, hi in zip(*box, strict=True))


def overlap(a: Box, b: Box) -> Box | None:
    low = tuple(max(p, q) for p, q in zip(a[0], b[0], strict=True))
    high = tuple(min(p, q) for p, q in zip(a[1], b[1], strict=True))
    return (low, high) if all(h > lo for lo, h in zip(low, high, strict=True)) else None  # type: ignore[return-value]


def expected_volumes(a: Box, b: Box) -> dict[str, float]:
    inter = overlap(a, b)
    shared = box_volume(inter) if inter else 0.0
    return {
        "union": box_volume(a) + box_volume(b) - shared,
        "difference": box_volume(a) - shared,
        "intersection": shared,
    }


def exact_volume(m: Mesh3D) -> float:
    value = mesh_signed_volume(m, exact=True)
    assert value is not None
    return value


def bounds_tuple(m: Mesh3D) -> Box:
    b = m.bounds
    assert b is not None
    return (b.min_corner.to_tuple(), b.max_corner.to_tuple())


def face_normals_point_outward_of_a_box(test: unittest.TestCase, m: Mesh3D) -> None:
    """For a convex solid (a box) every face normal points away from the centre."""
    low, high = bounds_tuple(m)
    centre = tuple((p + q) / 2 for p, q in zip(low, high, strict=True))
    for face in m.faces:
        a, b, c = (m.vertices[i].to_tuple() for i in face.indices)
        u = tuple(y - x for x, y in zip(a, b, strict=True))
        v = tuple(y - x for x, y in zip(a, c, strict=True))
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        mid = tuple((a[k] + b[k] + c[k]) / 3 - centre[k] for k in range(3))
        test.assertGreater(sum(n[k] * mid[k] for k in range(3)), 0)


UNIT: Box = ((0.0, 0.0, 0.0), (1.0, 1.0, 1.0))


@REQUIRES_ENGINES
class VerificationCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from shapein3d.geometry.adapters import TrimeshManifoldKernel

        cls.kernel = TrimeshManifoldKernel()

    def boolean(self, op: str, a: Mesh3D, b: Mesh3D) -> Mesh3D:
        return apply_mesh_boolean(self.kernel, MeshBooleanRequest(operation=op, left=a, right=b))  # type: ignore[arg-type]

    def assertSound(self, result: Mesh3D, *, components: int | None = None) -> None:
        """The SDK itself, with exact arithmetic, finds the result to be a proper closed solid."""
        topology = analyze_topology(result)
        self.assertTrue(topology.is_watertight)
        self.assertTrue(topology.is_consistently_oriented)
        self.assertGreater(mesh_signed_volume(result, exact=True) or 0.0, 0.0)
        self.assertTrue(validate_mesh(result).ok or all(i.code.value == "unreferenced_vertex" for i in validate_mesh(result).issues))
        readiness = check_operation_readiness(result, ReadinessProfile.MESH_BOOLEAN_OPERAND)
        self.assertEqual(readiness.status, ReadinessStatus.READY, readiness)
        report = analyze_integrity(result)
        self.assertEqual([i for i in report.issues if i.severity is IntegritySeverity.ERROR], [])
        if components is not None:
            self.assertEqual(topology.component_count, components)


class OverlappingCubeTests(VerificationCase):
    """The reference case: two unit cubes, the second shifted by (0.5, 0.5, 0.5)."""

    def setUp(self) -> None:
        self.a = cube()
        self.b = translated(cube(), 0.5, 0.5, 0.5)

    def test_the_operands_are_what_the_arithmetic_says(self) -> None:
        self.assertEqual(exact_volume(self.a), 1.0)
        self.assertEqual(exact_volume(self.b), 1.0)
        self.assertEqual(bounds_tuple(self.b), ((0.5, 0.5, 0.5), (1.5, 1.5, 1.5)))

    def test_a_translated_cube_keeps_its_volume_and_is_exact(self) -> None:
        moved = apply_mesh_transform(
            self.kernel, MeshTransformRequest(mesh=cube(), transform=Transform3D.from_translation(Vector3D(x=0.5, y=0.5, z=0.5)))
        )
        self.assertEqual(moved, self.b)
        self.assertEqual(exact_volume(moved), 1.0)

    def test_union_volume_bounds_and_topology(self) -> None:
        union = self.boolean("union", self.a, self.b)
        # 1 + 1 - 0.5**3 = 1.875
        self.assertAlmostEqual(exact_volume(union), 1.875, delta=TOLERANCE)
        self.assertEqual(bounds_tuple(union), ((0.0, 0.0, 0.0), (1.5, 1.5, 1.5)))
        self.assertSound(union, components=1)

    def test_difference_volume_bounds_and_topology(self) -> None:
        difference = self.boolean("difference", self.a, self.b)
        # 1 - 0.5**3 = 0.875
        self.assertAlmostEqual(exact_volume(difference), 0.875, delta=TOLERANCE)
        self.assertEqual(bounds_tuple(difference), ((0.0, 0.0, 0.0), (1.0, 1.0, 1.0)))
        self.assertSound(difference, components=1)

    def test_intersection_volume_bounds_topology_and_orientation(self) -> None:
        intersection = self.boolean("intersection", self.a, self.b)
        # 0.5**3 = 0.125, and the intersection of two boxes is the box [0.5, 1]**3
        self.assertAlmostEqual(exact_volume(intersection), 0.125, delta=TOLERANCE)
        self.assertEqual(bounds_tuple(intersection), ((0.5, 0.5, 0.5), (1.0, 1.0, 1.0)))
        self.assertSound(intersection, components=1)
        face_normals_point_outward_of_a_box(self, intersection)

    def test_the_inclusion_exclusion_identities_hold(self) -> None:
        union, difference, intersection = (self.boolean(op, self.a, self.b) for op in ("union", "difference", "intersection"))
        v = exact_volume
        self.assertAlmostEqual(v(union) + v(intersection), v(self.a) + v(self.b), delta=TOLERANCE)
        self.assertAlmostEqual(v(difference), v(self.a) - v(intersection), delta=TOLERANCE)
        self.assertAlmostEqual(v(self.boolean("difference", self.b, self.a)), v(self.b) - v(intersection), delta=TOLERANCE)

    def test_trimesh_agrees_as_an_additional_opinion(self) -> None:
        import numpy
        import trimesh

        for op, expected in (("union", 1.875), ("difference", 0.875), ("intersection", 0.125)):
            result = self.boolean(op, self.a, self.b)
            t = trimesh.Trimesh(
                vertices=numpy.array([v.to_tuple() for v in result.vertices]),
                faces=numpy.array([f.indices for f in result.faces]),
                process=False,
            )
            with self.subTest(op=op):
                self.assertAlmostEqual(float(t.volume), expected, delta=TOLERANCE)
                self.assertTrue(t.is_watertight)
                self.assertTrue(t.is_winding_consistent)

    def test_the_operands_are_not_changed(self) -> None:
        before = (self.a.model_dump_json(), self.b.model_dump_json())
        for op in ("union", "difference", "intersection"):
            self.boolean(op, self.a, self.b)
        self.assertEqual((self.a.model_dump_json(), self.b.model_dump_json()), before)

    def test_the_result_is_reproducible(self) -> None:
        for op in ("union", "difference", "intersection"):
            self.assertEqual(len({self.boolean(op, self.a, self.b).model_dump_json() for _ in range(3)}), 1)


class SpecialConfigurationTests(VerificationCase):
    def test_disjoint_cubes(self) -> None:
        a, b = cube(), translated(cube(), 5, 0, 0)
        union = self.boolean("union", a, b)
        self.assertEqual(exact_volume(union), 2.0)
        self.assertEqual(analyze_topology(union).component_count, 2)
        self.assertEqual(exact_volume(self.boolean("difference", a, b)), 1.0)
        self.assertTrue(self.boolean("intersection", a, b).is_empty)

    def test_cubes_that_touch_on_a_face(self) -> None:
        a, b = cube(), translated(cube(), 1, 0, 0)
        union = self.boolean("union", a, b)
        self.assertAlmostEqual(exact_volume(union), 2.0, delta=TOLERANCE)
        self.assertEqual(bounds_tuple(union), ((0.0, 0.0, 0.0), (2.0, 1.0, 1.0)))
        self.assertTrue(self.boolean("intersection", a, b).is_empty)  # zero volume: no solid
        self.assertAlmostEqual(exact_volume(self.boolean("difference", a, b)), 1.0, delta=TOLERANCE)

    def test_a_cube_inside_a_cube(self) -> None:
        big = box_mesh(((0.0, 0.0, 0.0), (3.0, 3.0, 3.0)))
        small = box_mesh(((1.0, 1.0, 1.0), (2.0, 2.0, 2.0)))
        self.assertAlmostEqual(exact_volume(self.boolean("union", big, small)), 27.0, delta=27 * TOLERANCE)
        self.assertAlmostEqual(exact_volume(self.boolean("intersection", big, small)), 1.0, delta=TOLERANCE)
        cavity = self.boolean("difference", big, small)
        self.assertAlmostEqual(exact_volume(cavity), 26.0, delta=26 * TOLERANCE)  # 27 - 1
        self.assertEqual(analyze_topology(cavity).component_count, 2)  # an outer shell and a cavity shell
        self.assertTrue(analyze_topology(cavity).is_watertight)
        self.assertEqual(self.boolean("difference", small, big).is_empty, True)

    def test_a_cube_removed_through_the_middle_leaves_a_bar_with_a_hole(self) -> None:
        plate = box_mesh(((0.0, 0.0, 0.0), (4.0, 4.0, 1.0)))
        drill = box_mesh(((1.0, 1.0, -1.0), (2.0, 2.0, 2.0)))
        holed = self.boolean("difference", plate, drill)
        self.assertAlmostEqual(exact_volume(holed), 15.0, delta=15 * TOLERANCE)  # 16 - 1
        self.assertSound(holed, components=1)
        self.assertEqual(bounds_tuple(holed), ((0.0, 0.0, 0.0), (4.0, 4.0, 1.0)))

    def test_spheres_follow_the_same_identities(self) -> None:
        a = icosphere(2)
        b = translated(icosphere(2), 0.3, 0.1, -0.2)
        union, inter = self.boolean("union", a, b), self.boolean("intersection", a, b)
        diff = self.boolean("difference", a, b)
        va, vb = exact_volume(a), exact_volume(b)
        self.assertAlmostEqual(va, vb, delta=1e-12)
        self.assertAlmostEqual(exact_volume(union) + exact_volume(inter), va + vb, delta=1e-9)
        self.assertAlmostEqual(exact_volume(diff), va - exact_volume(inter), delta=1e-9)
        for result in (union, inter, diff):
            self.assertSound(result, components=1)


class RandomBoxTests(VerificationCase):
    """Seeded boxes on a 1/8 grid: overlapping, touching, nested and disjoint pairs all occur."""

    def random_box(self, rng: random.Random) -> Box:
        low = tuple(rng.randint(-8, 8) / 8 for _ in range(3))
        size = tuple(rng.randint(1, 16) / 8 for _ in range(3))
        return (low, tuple(lo + s for lo, s in zip(low, size, strict=True)))  # type: ignore[return-value]

    def test_boolean_results_match_the_box_arithmetic(self) -> None:
        rng = random.Random(20261112)
        kinds = {"overlap": 0, "empty": 0}
        for n in range(60):
            a, b = self.random_box(rng), self.random_box(rng)
            want = expected_volumes(a, b)
            inter = overlap(a, b)
            kinds["overlap" if inter else "empty"] += 1
            ma, mb = box_mesh(a), box_mesh(b)
            for op in ("union", "difference", "intersection"):
                with self.subTest(n=n, op=op, a=a, b=b):
                    result = self.boolean(op, ma, mb)
                    if want[op] == 0.0:
                        self.assertTrue(result.is_empty)
                        continue
                    self.assertAlmostEqual(exact_volume(result), want[op], delta=TOLERANCE * max(1.0, want[op]))
                    self.assertTrue(analyze_topology(result).is_watertight)
                    box = bounds_tuple(result)
                    if op == "union":
                        self.assertEqual(box, (tuple(min(p, q) for p, q in zip(a[0], b[0], strict=True)), tuple(max(p, q) for p, q in zip(a[1], b[1], strict=True))))
                    elif op == "intersection":
                        self.assertEqual(box, inter)
                        face_normals_point_outward_of_a_box(self, result)
                    else:
                        self.assertTrue(all(lo >= alo and hi <= ahi for (lo, hi, alo, ahi) in zip(box[0], box[1], a[0], a[1], strict=True)))
            u, d, i = (exact_volume(self.boolean(op, ma, mb)) if want[op] else 0.0 for op in ("union", "difference", "intersection"))
            self.assertAlmostEqual(u + i, box_volume(a) + box_volume(b), delta=1e-11)
        self.assertGreater(kinds["overlap"], 10)
        self.assertGreater(kinds["empty"], 5)


class ScaleTests(VerificationCase):
    def test_booleans_keep_their_proportions_across_scales(self) -> None:
        for scale in (1e-9, 1e-4, 1.0, 1e4, 1e9):
            a = box_mesh(((0.0, 0.0, 0.0), (scale, scale, scale)))
            b = box_mesh(((scale / 2, scale / 2, scale / 2), (1.5 * scale, 1.5 * scale, 1.5 * scale)))
            with self.subTest(scale=scale):
                for op, ratio in (("union", 1.875), ("difference", 0.875), ("intersection", 0.125)):
                    result = self.boolean(op, a, b)
                    self.assertTrue(math.isclose(exact_volume(result), ratio * scale**3, rel_tol=1e-9), op)
                    self.assertEqual(
                        check_operation_readiness(result, ReadinessProfile.MESH_BOOLEAN_OPERAND).status, ReadinessStatus.READY
                    )

    def test_a_far_away_pair_is_still_exact_enough(self) -> None:
        offset = 2.0**20
        a = translated(cube(), offset, offset, offset)
        b = translated(cube(), offset + 0.5, offset + 0.5, offset + 0.5)
        self.assertAlmostEqual(exact_volume(self.boolean("intersection", a, b)), 0.125, delta=1e-9)

    def test_a_transform_keeps_the_volume_of_a_rotated_solid(self) -> None:
        rotated = apply_mesh_transform(
            self.kernel, MeshTransformRequest(mesh=icosphere(2), transform=Transform3D.from_axis_angle(Vector3D(x=1, y=2, z=3), 0.7))
        )
        self.assertAlmostEqual(exact_volume(rotated), exact_volume(icosphere(2)), delta=1e-12)
        mirrored = apply_mesh_transform(self.kernel, MeshTransformRequest(mesh=icosphere(2), transform=Transform3D.from_scale(-1, 1, 1)))
        self.assertAlmostEqual(exact_volume(mirrored), exact_volume(icosphere(2)), delta=1e-12)
        self.assertEqual(
            check_operation_readiness(mirrored, ReadinessProfile.MESH_BOOLEAN_OPERAND).status, ReadinessStatus.READY
        )


class KernelOptionTests(VerificationCase):
    def two_crossing_cubes(self) -> Mesh3D:
        a, b = cube(), translated(cube(), 0.5, 0.5, 0.5)
        return mesh(
            [v.to_tuple() for v in a.vertices] + [v.to_tuple() for v in b.vertices],
            [f.indices for f in a.faces] + [tuple(i + 8 for i in f.indices) for f in b.faces],
        )

    def test_the_self_intersection_check_is_off_by_default(self) -> None:
        self.assertFalse(self.kernel._check_self_intersection)  # type: ignore[attr-defined]

    def test_an_operand_that_crosses_itself_is_rejected_when_the_check_is_on(self) -> None:
        from shapein3d.geometry.adapters import TrimeshManifoldKernel

        checked = TrimeshManifoldKernel(check_self_intersection=True)
        request = MeshBooleanRequest(operation="union", left=self.two_crossing_cubes(), right=translated(cube(), 5, 0, 0))
        with self.assertRaises(GeometryKernelError) as caught:
            apply_mesh_boolean(checked, request)
        self.assertIs(caught.exception.code, Code.INVALID_GEOMETRY_INPUT)
        request = MeshBooleanRequest(operation="union", left=translated(cube(), 5, 0, 0), right=self.two_crossing_cubes())
        with self.assertRaises(GeometryKernelError) as caught:
            apply_mesh_boolean(checked, request)
        self.assertIs(caught.exception.code, Code.INVALID_GEOMETRY_INPUT)

    def test_clean_operands_pass_the_self_intersection_check(self) -> None:
        from shapein3d.geometry.adapters import TrimeshManifoldKernel

        checked = TrimeshManifoldKernel(check_self_intersection=True)
        result = apply_mesh_boolean(checked, MeshBooleanRequest(operation="union", left=cube(), right=translated(cube(), 0.5, 0.5, 0.5)))
        self.assertAlmostEqual(exact_volume(result), 1.875, delta=TOLERANCE)

    def test_an_analysis_that_reaches_its_limits_is_a_resource_error_not_a_pass(self) -> None:
        from shapein3d.geometry.adapters import TrimeshManifoldKernel

        for limits in (IntegrityLimits(max_faces=5), IntegrityLimits(max_pair_tests=1), IntegrityLimits(max_grid_entries=2)):
            kernel = TrimeshManifoldKernel(check_self_intersection=True, integrity_limits=limits)
            with self.subTest(limits=limits), self.assertRaises(GeometryKernelError) as caught:
                apply_mesh_boolean(kernel, MeshBooleanRequest(operation="union", left=cube(), right=translated(cube(), 0.5, 0.5, 0.5)))
            self.assertIs(caught.exception.code, Code.RESOURCE_LIMIT_EXCEEDED)

    def test_the_limits_do_not_matter_when_the_check_is_off(self) -> None:
        from shapein3d.geometry.adapters import TrimeshManifoldKernel

        kernel = TrimeshManifoldKernel(integrity_limits=IntegrityLimits(max_faces=1))
        result = apply_mesh_boolean(kernel, MeshBooleanRequest(operation="union", left=cube(), right=translated(cube(), 0.5, 0.5, 0.5)))
        self.assertFalse(result.is_empty)

    def test_constructor_arguments_are_validated(self) -> None:
        from shapein3d.geometry.adapters import TrimeshManifoldKernel

        for bad in (1, "yes", None):
            with self.subTest(check=bad), self.assertRaises(TypeError):
                TrimeshManifoldKernel(check_self_intersection=bad)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            TrimeshManifoldKernel(integrity_limits={"max_faces": 3})  # type: ignore[arg-type]

    def test_a_result_larger_than_the_limits_is_a_resource_error(self) -> None:
        from shapein3d.geometry.adapters import TrimeshManifoldKernel

        small = TrimeshManifoldKernel(max_faces=12)  # each cube has 12 faces, so the operands pass; the union has more
        a, b = cube(), translated(cube(), 0.5, 0.5, 0.5)
        with self.assertRaises(GeometryKernelError) as caught:
            apply_mesh_boolean(small, MeshBooleanRequest(operation="union", left=a, right=b))
        self.assertIs(caught.exception.code, Code.RESOURCE_LIMIT_EXCEEDED)
        self.assertEqual(apply_mesh_boolean(small, MeshBooleanRequest(operation="intersection", left=a, right=b)).face_count, 12)

    def test_an_operand_with_an_exactly_zero_area_triangle_is_rejected(self) -> None:
        c = cube()
        flat = mesh(list(c.vertices) + [(0.5, 0, 0)], list(c.faces) + [(0, 8, 1)])
        for left, right in ((flat, c), (c, flat)):
            with self.assertRaises(GeometryKernelError) as caught:
                self.boolean("union", left, right)
            self.assertIs(caught.exception.code, Code.INVALID_GEOMETRY_INPUT)


class DisagreeingEngineTests(VerificationCase):
    """The kernel must notice when the engine's own numbers contradict the mesh it returned."""

    class Proxy:
        def __init__(self, inner: object, reported_volume: float | None) -> None:
            self.inner, self.reported = inner, reported_volume

        def status(self) -> object:
            return self.inner.status()  # type: ignore[attr-defined]

        def volume(self) -> float:
            return self.inner.volume() if self.reported is None else self.reported  # type: ignore[attr-defined]

        def is_empty(self) -> bool:
            return self.inner.is_empty()  # type: ignore[attr-defined]

        def to_mesh64(self) -> object:
            return self.inner.to_mesh64()  # type: ignore[attr-defined]

        def _combine(self, other: "DisagreeingEngineTests.Proxy", name: str) -> "DisagreeingEngineTests.Proxy":
            return DisagreeingEngineTests.Proxy(getattr(self.inner, name)(other.inner), self.reported)

        def __add__(self, other):  # type: ignore[no-untyped-def]
            return self._combine(other, "__add__")

        def __sub__(self, other):  # type: ignore[no-untyped-def]
            return self._combine(other, "__sub__")

        def __xor__(self, other):  # type: ignore[no-untyped-def]
            return self._combine(other, "__xor__")

    def kernel_reporting(self, volume: float | None) -> object:
        from shapein3d.geometry.adapters import TrimeshManifoldKernel

        kernel = TrimeshManifoldKernel()
        real = kernel._engines.manifold3d  # type: ignore[attr-defined]
        factory = lambda mesh64: self.Proxy(real.Manifold(mesh64), volume)  # noqa: E731
        kernel._engines = kernel._engines._replace(  # type: ignore[attr-defined]
            manifold3d=SimpleNamespace(Mesh64=real.Mesh64, Error=real.Error, Manifold=factory)
        )
        return kernel

    def run_union(self, kernel: object) -> Mesh3D:
        return apply_mesh_boolean(kernel, MeshBooleanRequest(operation="union", left=cube(), right=translated(cube(), 0.5, 0.5, 0.5)))  # type: ignore[arg-type]

    def test_an_honest_engine_passes(self) -> None:
        self.assertAlmostEqual(exact_volume(self.run_union(self.kernel_reporting(None))), 1.875, delta=TOLERANCE)

    def test_an_engine_that_reports_a_different_volume_than_its_mesh_has_is_rejected(self) -> None:
        for lie in (1.9, 1.5, 3.0, 0.0):
            with self.subTest(reported=lie), self.assertRaises(GeometryKernelError) as caught:
                self.run_union(self.kernel_reporting(lie))
            self.assertIs(caught.exception.code, Code.INVALID_KERNEL_RESULT)

    def test_a_volume_within_the_documented_tolerance_is_accepted(self) -> None:
        self.assertFalse(self.run_union(self.kernel_reporting(1.875 * (1 + 5e-7))).is_empty)
        with self.assertRaises(GeometryKernelError):
            self.run_union(self.kernel_reporting(1.875 * (1 + 5e-6)))

    def kernel_returning_mesh(self, result: Mesh3D) -> object:
        """A kernel whose engine claims `result` as its answer, with a volume that matches it (so only topology is in question)."""
        import numpy

        from shapein3d.geometry.adapters import TrimeshManifoldKernel

        kernel = TrimeshManifoldKernel()
        real = kernel._engines.manifold3d  # type: ignore[attr-defined]
        answer = SimpleNamespace(
            status=lambda: real.Error.NoError,
            volume=lambda: exact_volume(result),
            is_empty=lambda: False,
            to_mesh64=lambda: SimpleNamespace(
                vert_properties=numpy.array([v.to_tuple() for v in result.vertices], dtype=float),
                tri_verts=numpy.array([f.indices for f in result.faces], dtype=numpy.uint64),
            ),
        )

        class Fixed(self.Proxy):
            def _combine(self, other, name):  # type: ignore[no-untyped-def]
                return answer

        factory = lambda mesh64: Fixed(real.Manifold(mesh64), None)  # noqa: E731
        kernel._engines = kernel._engines._replace(  # type: ignore[attr-defined]
            manifold3d=SimpleNamespace(Mesh64=real.Mesh64, Error=real.Error, Manifold=factory)
        )
        return kernel

    def test_a_result_with_the_wrong_topology_is_rejected_whatever_its_volume(self) -> None:
        c = cube()
        big = box_mesh(((0.0, 0.0, 0.0), (2.0, 2.0, 2.0)))
        duplicated = mesh(big.vertices, list(big.faces) + [big.faces[0]])  # an edge now has three faces
        two_walls = mesh(list(big.vertices) + [(5, 5, 5), (6, 5, 5), (5, 6, 5)], list(big.faces) + [(8, 9, 10), (8, 10, 9)])
        wound_against = mesh(big.vertices, [big.faces[0].flipped()] + list(big.faces[1:]))
        for name, result in (("duplicate face", duplicated), ("wall of no volume attached", two_walls), ("one face wound wrongly", wound_against)):
            with self.subTest(result=name), self.assertRaises(GeometryKernelError) as caught:
                apply_mesh_boolean(
                    self.kernel_returning_mesh(result),  # type: ignore[arg-type]
                    MeshBooleanRequest(operation="union", left=c, right=translated(c, 0.5, 0.5, 0.5)),
                )
            self.assertIs(caught.exception.code, Code.INVALID_KERNEL_RESULT)

    def test_a_genuinely_valid_answer_passes_through_the_same_stand_in(self) -> None:
        # Control: the stand-in is not what makes the cases above fail. A closed solid with the right volume is accepted.
        a, b = cube(), translated(cube(), 0.5, 0.5, 0.5)
        honest = self.kernel.boolean_mesh(MeshBooleanRequest(operation="union", left=a, right=b))  # type: ignore[attr-defined]
        result = apply_mesh_boolean(self.kernel_returning_mesh(honest), MeshBooleanRequest(operation="union", left=a, right=b))  # type: ignore[arg-type]
        self.assertEqual(result, honest)

    def test_a_non_finite_reported_volume_is_rejected(self) -> None:
        with self.assertRaises(GeometryKernelError) as caught:
            self.run_union(self.kernel_reporting(float("nan")))
        self.assertIs(caught.exception.code, Code.INVALID_KERNEL_RESULT)


if __name__ == "__main__":
    unittest.main()
