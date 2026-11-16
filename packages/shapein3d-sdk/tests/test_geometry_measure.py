"""Tests of the SDK's own volume measurement (``shapein3d.geometry.measure``). Pure Python.

Expected values here are derived by hand (a cube of side s has volume s**3, a corner tetrahedron has volume
1/6) and are never taken from the code under test or from a geometry engine.
"""

import math
import random
import unittest
from fractions import Fraction

from geometry_samples import cube, icosphere, mesh, tetrahedron, translated
from shapein3d.geometry import Mesh3D, mesh_signed_volume, mesh_volume_sign
from shapein3d.geometry.measure import common_exponent, scaled_signed_volume


def box(sx: float, sy: float, sz: float, origin=(0.0, 0.0, 0.0)) -> Mesh3D:  # type: ignore[no-untyped-def]
    base = cube()
    return mesh(
        [(origin[0] + v.x * sx, origin[1] + v.y * sy, origin[2] + v.z * sz) for v in base.vertices],
        [f.indices for f in base.faces],
    )


def inside_out(m: Mesh3D) -> Mesh3D:
    return mesh([v.to_tuple() for v in m.vertices], [f.flipped().indices for f in m.faces])


class AnalyticalVolumeTests(unittest.TestCase):
    def test_the_unit_cube_has_volume_one_exactly(self) -> None:
        self.assertEqual(mesh_signed_volume(cube()), 1.0)
        self.assertEqual(mesh_signed_volume(cube(), exact=True), 1.0)

    def test_a_corner_tetrahedron_has_volume_one_sixth(self) -> None:
        self.assertEqual(mesh_signed_volume(tetrahedron(), exact=True), 1 / 6)
        self.assertAlmostEqual(mesh_signed_volume(tetrahedron()), 1 / 6, delta=1e-16)

    def test_boxes_have_the_product_of_their_sides(self) -> None:
        for sides in ((2.0, 3.0, 4.0), (0.5, 0.5, 0.5), (10.0, 0.25, 8.0), (1.5, 2.5, 3.5)):
            expected = Fraction(sides[0]) * Fraction(sides[1]) * Fraction(sides[2])
            with self.subTest(sides=sides):
                self.assertEqual(mesh_signed_volume(box(*sides), exact=True), float(expected))
                self.assertTrue(math.isclose(mesh_signed_volume(box(*sides)), float(expected), rel_tol=1e-14))

    def test_a_translated_cube_has_the_same_volume(self) -> None:
        for offset in ((3.0, -4.0, 5.0), (0.5, 0.5, 0.5), (-100.0, 200.0, 0.25)):
            with self.subTest(offset=offset):
                self.assertEqual(mesh_signed_volume(translated(cube(), *offset), exact=True), 1.0)
                self.assertTrue(math.isclose(mesh_signed_volume(translated(cube(), *offset)), 1.0, rel_tol=1e-14))

    def test_a_cube_far_from_the_origin_is_measured_without_loss(self) -> None:
        far = translated(cube(), 2.0 ** 30, -(2.0 ** 30), 2.0 ** 40)
        self.assertEqual(mesh_signed_volume(far, exact=True), 1.0)
        self.assertTrue(math.isclose(mesh_signed_volume(far), 1.0, rel_tol=1e-9))

    def test_the_volume_of_a_sphere_approximation_converges_on_the_sphere(self) -> None:
        # The inscribed polyhedron has less volume than the sphere and approaches 4/3 pi from below.
        values = [mesh_signed_volume(icosphere(n)) for n in range(4)]
        self.assertEqual(values, sorted(values))
        self.assertLess(values[-1], 4 / 3 * math.pi)
        self.assertGreater(values[-1], 0.97 * 4 / 3 * math.pi)

    def test_an_inside_out_mesh_has_the_negative_volume(self) -> None:
        self.assertEqual(mesh_signed_volume(inside_out(cube()), exact=True), -1.0)
        self.assertEqual(mesh_volume_sign(inside_out(cube())), -1)
        self.assertEqual(mesh_volume_sign(cube()), 1)

    def test_a_mesh_without_faces_has_volume_zero(self) -> None:
        for m in (mesh([]), mesh([(0, 0, 0), (1, 1, 1)])):
            self.assertEqual(mesh_signed_volume(m), 0.0)
            self.assertEqual(mesh_signed_volume(m, exact=True), 0.0)
            self.assertEqual(mesh_volume_sign(m), 0)

    def test_two_separate_solids_add_and_a_hole_subtracts(self) -> None:
        a, b = box(2, 2, 2), box(1, 1, 1, (5.0, 0.0, 0.0))
        both = mesh(list(a.vertices) + list(b.vertices), [f.indices for f in a.faces] + [tuple(i + 8 for i in f.indices) for f in b.faces])
        self.assertEqual(mesh_signed_volume(both, exact=True), 9.0)
        cavity = mesh(
            list(box(3, 3, 3).vertices) + list(box(1, 1, 1, (1.0, 1.0, 1.0)).vertices),
            [f.indices for f in box(3, 3, 3).faces] + [tuple(i + 8 for i in f.flipped().indices) for f in box(1, 1, 1).faces],
        )
        self.assertEqual(mesh_signed_volume(cavity, exact=True), 26.0)


class NumericalReliabilityTests(unittest.TestCase):
    def test_powers_of_two_scale_the_volume_exactly(self) -> None:
        sphere = icosphere(2)
        base = mesh_signed_volume(sphere)
        assert base is not None
        for k in (-100, -10, 10, 100, 300):
            factor = 2.0 ** k
            scaled = mesh([tuple(c * factor for c in v.to_tuple()) for v in sphere.vertices], [f.indices for f in sphere.faces])
            with self.subTest(k=k):
                self.assertEqual(mesh_signed_volume(scaled), math.ldexp(base, 3 * k))

    def test_decimal_scales_keep_the_relative_error_small(self) -> None:
        for scale in (1e-100, 1e-6, 1e6, 1e90):
            m = box(2 * scale, 3 * scale, 5 * scale)
            with self.subTest(scale=scale):
                self.assertTrue(math.isclose(mesh_signed_volume(m), 30 * scale**3, rel_tol=1e-14))

    def test_a_mesh_too_small_to_have_a_float_volume_still_has_the_right_sign_and_ratio(self) -> None:
        tiny = box(1e-150, 1e-150, 1e-150)
        self.assertEqual(mesh_signed_volume(tiny), 0.0)  # 1e-450 underflows as a float: documented
        self.assertEqual(mesh_volume_sign(tiny), 1)
        exponent = common_exponent(tiny)
        side = math.ldexp(1e-150, -exponent)
        self.assertTrue(math.isclose(scaled_signed_volume(tiny, exponent), side**3, rel_tol=1e-12))
        both = common_exponent(tiny, box(2e-150, 2e-150, 2e-150))
        ratio = scaled_signed_volume(box(2e-150, 2e-150, 2e-150), both) / scaled_signed_volume(tiny, both)
        self.assertTrue(math.isclose(ratio, 8.0, rel_tol=1e-12))

    def test_a_mesh_too_large_to_have_a_float_volume_gives_none(self) -> None:
        self.assertIsNone(mesh_signed_volume(box(1e150, 1e150, 1e150)))
        self.assertEqual(mesh_volume_sign(box(1e150, 1e150, 1e150)), 1)

    def test_the_sign_of_a_flat_double_wall_is_exactly_zero(self) -> None:
        wall = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2), (0, 2, 1)])
        self.assertEqual(mesh_volume_sign(wall), 0)
        self.assertEqual(mesh_signed_volume(wall, exact=True), 0.0)

    def test_a_very_thin_solid_is_not_mistaken_for_zero(self) -> None:
        for thickness in (1e-3, 1e-12, 2.0 ** -1000):
            with self.subTest(thickness=thickness):
                slab = box(1.0, 1.0, thickness)
                self.assertEqual(mesh_volume_sign(slab), 1)
                self.assertEqual(mesh_volume_sign(inside_out(slab)), -1)

    def test_a_pair_of_faces_one_ulp_apart_is_not_zero_volume(self) -> None:
        eps = math.ulp(1.0)
        slab = box(1.0, 1.0, eps)
        self.assertEqual(mesh_volume_sign(slab), 1)
        self.assertEqual(mesh_signed_volume(slab, exact=True), eps)

    def test_float_and_exact_volumes_agree_on_random_solids(self) -> None:
        rng = random.Random(3)
        for _ in range(40):
            sides = [rng.uniform(0.1, 9) for _ in range(3)]
            origin = tuple(rng.uniform(-50, 50) for _ in range(3))
            m = box(*sides, origin=origin)
            exact = mesh_signed_volume(m, exact=True)
            assert exact is not None
            self.assertTrue(math.isclose(mesh_signed_volume(m), exact, rel_tol=1e-12))
            self.assertEqual(mesh_volume_sign(m), 1)

    def test_the_result_is_deterministic(self) -> None:
        m = icosphere(3)
        self.assertEqual({mesh_signed_volume(m) for _ in range(5)}, {mesh_signed_volume(m)})

    def test_common_exponent_bounds_every_coordinate(self) -> None:
        for m in (cube(), box(1e-30, 5e20, 7.0), mesh([])):
            k = common_exponent(m)
            for v in m.vertices:
                for c in v.to_tuple():
                    self.assertLess(abs(math.ldexp(c, -k)), 1.0 + 1e-15)
        self.assertEqual(common_exponent(mesh([])), 0)


class ArgumentTests(unittest.TestCase):
    def test_wrong_types_raise_type_error(self) -> None:
        for fn in (mesh_signed_volume, mesh_volume_sign):
            with self.assertRaises(TypeError):
                fn("not a mesh")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
