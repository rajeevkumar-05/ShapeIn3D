"""Measurements, unit conversion, tolerance helpers and mesh merging."""

import math
import unittest
from fractions import Fraction

from geometry_samples import cube, mesh, tetrahedron, translated
from shapein3d.contracts import LengthUnit, Vector3D
from shapein3d.geometry import (
    MILLIMETRES_PER_UNIT,
    Mesh3D,
    TessellationSettings,
    analyze_topology,
    convert_length,
    convert_mesh_unit,
    measure_mesh,
    merge_meshes,
    mesh_signed_volume,
    tessellate_box,
    tessellate_cylinder,
    tessellate_sphere,
    unit_factor,
    values_close,
)

REL = 1e-12


class MeasurementTests(unittest.TestCase):
    def test_box_matches_analytic_values(self) -> None:
        m = measure_mesh(tessellate_box(2.0, 3.0, 5.0, unit=LengthUnit.CM))
        self.assertEqual(m.unit, LengthUnit.CM)
        self.assertEqual((m.vertex_count, m.face_count), (8, 12))
        self.assertTrue(values_close(m.surface_area, 2 * (6 + 10 + 15), relative=REL))
        self.assertTrue(values_close(m.signed_volume, 30.0, relative=REL))
        self.assertEqual(m.absolute_volume, m.signed_volume)
        self.assertTrue(m.volume_is_meaningful)
        self.assertEqual((m.extents.x, m.extents.y, m.extents.z), (2.0, 3.0, 5.0))
        self.assertEqual(m.bounding_box.unit, LengthUnit.CM)
        for axis in "xyz":
            self.assertAlmostEqual(getattr(m.centroid, axis), 0.0, places=12)
            self.assertAlmostEqual(getattr(m.surface_centroid, axis), 0.0, places=12)

    def test_cylinder_matches_the_inscribed_formulas(self) -> None:
        n, r, h = 48, 2.0, 7.0
        m = measure_mesh(tessellate_cylinder(r, h, TessellationSettings(cylinder_segments=n)))
        cap = 0.5 * n * r * r * math.sin(2 * math.pi / n)
        side = n * 2 * r * math.sin(math.pi / n) * h
        self.assertTrue(values_close(m.surface_area, side + 2 * cap, relative=REL))
        self.assertTrue(values_close(m.signed_volume, cap * h, relative=REL))
        self.assertAlmostEqual(m.centroid.z, 0.0, places=12)

    def test_sphere_is_close_to_the_exact_sphere_within_the_tessellation_error(self) -> None:
        r = 3.0
        m = measure_mesh(tessellate_sphere(r, TessellationSettings(sphere_rings=64, sphere_sectors=128)))
        self.assertTrue(values_close(m.signed_volume, 4 / 3 * math.pi * r**3, relative=2e-3))
        self.assertLess(m.signed_volume, 4 / 3 * math.pi * r**3)  # inscribed
        self.assertTrue(values_close(m.surface_area, 4 * math.pi * r * r, relative=2e-3))
        self.assertTrue(values_close(m.extents.x, 2 * r, relative=1e-2))

    def test_volume_is_the_sdk_volume(self) -> None:
        sphere = tessellate_sphere(1.5)
        self.assertEqual(measure_mesh(sphere).signed_volume, mesh_signed_volume(sphere))
        small = tetrahedron()
        self.assertEqual(measure_mesh(small, exact_volume=True).signed_volume, 1 / 6)

    def test_centroid_follows_translation(self) -> None:
        moved = translated(cube(), 10.0, -4.0, 2.5)
        m = measure_mesh(moved)
        self.assertTrue(values_close(m.centroid.x, 10.5, relative=REL))
        self.assertTrue(values_close(m.centroid.y, -3.5, relative=REL))
        self.assertTrue(values_close(m.centroid.z, 3.0, relative=REL))
        t = measure_mesh(tetrahedron())
        for axis in "xyz":
            self.assertAlmostEqual(getattr(t.centroid, axis), 0.25, places=14)

    def test_inside_out_mesh_has_negative_signed_volume(self) -> None:
        flipped = Mesh3D(
            vertices=cube().vertices, faces=tuple(f.flipped() for f in cube().faces), unit="mm",
            coordinate_convention="shapein3d_rh_z_up_v1",
        )
        m = measure_mesh(flipped)
        self.assertTrue(values_close(m.signed_volume, -1.0, relative=REL))
        self.assertTrue(values_close(m.absolute_volume, 1.0, relative=REL))
        self.assertTrue(values_close(m.centroid.x, 0.5, relative=REL))

    def test_empty_mesh(self) -> None:
        m = measure_mesh(mesh([]))
        self.assertEqual((m.surface_area, m.signed_volume, m.absolute_volume), (0.0, 0.0, 0.0))
        self.assertIsNone(m.centroid)
        self.assertIsNone(m.bounding_box)
        self.assertIsNone(m.extents)
        self.assertFalse(m.volume_is_meaningful)

    def test_vertices_without_faces(self) -> None:
        m = measure_mesh(mesh([(0, 0, 0), (1, 2, 3)]))
        self.assertEqual(m.surface_area, 0.0)
        self.assertEqual((m.extents.x, m.extents.y, m.extents.z), (1.0, 2.0, 3.0))
        self.assertIsNone(m.surface_centroid)

    def test_degenerate_triangle_has_zero_area_and_no_centroid(self) -> None:
        m = measure_mesh(mesh([(0, 0, 0), (1, 0, 0), (2, 0, 0)], [(0, 1, 2)]))
        self.assertEqual(m.surface_area, 0.0)
        self.assertIsNone(m.surface_centroid)
        self.assertIsNone(m.centroid)
        self.assertFalse(m.volume_is_meaningful)

    def test_open_mesh_reports_area_but_flags_the_volume(self) -> None:
        open_cube = mesh(cube().vertices, cube().faces[2:])
        m = measure_mesh(open_cube)
        self.assertFalse(m.volume_is_meaningful)
        self.assertIsNone(m.centroid)
        self.assertTrue(values_close(m.surface_area, 5.0, relative=REL))

    def test_non_manifold_mesh_is_not_meaningful(self) -> None:
        fin = mesh(
            [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)],
            [(0, 1, 2), (0, 3, 1), (0, 1, 4)],
        )
        self.assertFalse(analyze_topology(fin).is_edge_manifold)
        self.assertFalse(measure_mesh(fin).volume_is_meaningful)

    def test_extreme_scales_do_not_overflow_while_summing(self) -> None:
        def scaled(k: float) -> Mesh3D:
            return mesh([(x * k, y * k, z * k) for x, y, z in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1))], tetrahedron().faces)

        expected_area = (3 / 2 + math.sqrt(3) / 2)
        big = measure_mesh(scaled(1e150))
        self.assertIsNone(big.signed_volume)  # 1e450 / 6 is not a float
        self.assertIsNone(big.absolute_volume)
        self.assertTrue(values_close(big.surface_area, expected_area * 1e300, relative=1e-12))
        self.assertIsNone(big.centroid)  # no centroid without a volume
        tiny = measure_mesh(scaled(1e-150))
        self.assertTrue(values_close(tiny.surface_area, expected_area * 1e-300, relative=1e-12))
        self.assertEqual(tiny.signed_volume, 0.0)  # 1e-450 / 6 underflows
        self.assertIsNone(measure_mesh(scaled(1e200)).surface_area)

    def test_extents_beyond_float_range_are_none(self) -> None:
        m = measure_mesh(mesh([(-1.7e308, 0, 0), (1.7e308, 0, 0), (0, 1, 0)], [(0, 1, 2)]))
        self.assertIsNone(m.extents)

    def test_input_is_checked_and_model_is_immutable(self) -> None:
        with self.assertRaises(TypeError):
            measure_mesh("mesh")  # type: ignore[arg-type]
        with self.assertRaises(Exception):
            measure_mesh(cube()).surface_area = 1.0  # type: ignore[misc]

    def test_deterministic(self) -> None:
        self.assertEqual(measure_mesh(tessellate_sphere(2.0)), measure_mesh(tessellate_sphere(2.0)))

    def test_large_mesh_performance(self) -> None:
        big = tessellate_sphere(1.0, TessellationSettings(sphere_rings=256, sphere_sectors=512))
        self.assertGreater(big.face_count, 200_000)
        m = measure_mesh(big)
        self.assertTrue(values_close(m.signed_volume, 4 / 3 * math.pi, relative=1e-3))


class UnitTests(unittest.TestCase):
    def test_factors_are_exact(self) -> None:
        self.assertEqual(MILLIMETRES_PER_UNIT[LengthUnit.IN], Fraction(127, 5))
        self.assertEqual(unit_factor(LengthUnit.IN, LengthUnit.MM), Fraction(127, 5))
        self.assertEqual(unit_factor(LengthUnit.FT, LengthUnit.IN), 12)
        self.assertEqual(unit_factor(LengthUnit.M, LengthUnit.CM), 100)
        for a in LengthUnit:
            self.assertEqual(unit_factor(a, a), 1)
            for b in LengthUnit:
                self.assertEqual(unit_factor(a, b) * unit_factor(b, a), 1)
        self.assertEqual(set(MILLIMETRES_PER_UNIT), set(LengthUnit))

    def test_convert_length(self) -> None:
        self.assertEqual(convert_length(1, "in", "mm"), 25.4)
        self.assertEqual(convert_length(1.0, LengthUnit.FT, LengthUnit.MM), 304.8)
        self.assertEqual(convert_length(0.0, "m", "mm"), 0.0)
        self.assertEqual(convert_length(-2.5, "cm", "mm"), -25.0)
        with self.assertRaises(ValueError):
            convert_length(math.nan, "mm", "m")
        with self.assertRaises(ValueError):
            convert_length(1e308, "m", "mm")
        with self.assertRaises(ValueError):
            convert_length(1.0, "km", "mm")
        for bad in (True, "1", None):
            with self.assertRaises(TypeError):
                convert_length(bad, "mm", "m")  # type: ignore[arg-type]

    def test_convert_mesh_unit(self) -> None:
        cm = tessellate_box(1.0, 2.0, 3.0, unit=LengthUnit.CM)
        mm = convert_mesh_unit(cm, LengthUnit.MM)
        self.assertEqual(mm.unit, LengthUnit.MM)
        self.assertEqual(mm.faces, cm.faces)
        self.assertEqual(mm.bounds.max_corner, Vector3D(x=5.0, y=10.0, z=15.0))
        self.assertTrue(values_close(mesh_signed_volume(mm), 1000 * mesh_signed_volume(cm), relative=REL))
        self.assertEqual(convert_mesh_unit(cm, LengthUnit.CM), cm)
        self.assertEqual(convert_mesh_unit(tetrahedron("in"), "mm").vertices[1].x, 25.4)

    def test_conversion_is_explicit_only(self) -> None:
        with self.assertRaises(ValueError):
            merge_meshes([cube("mm"), cube("cm")])
        with self.assertRaises(ValueError):
            convert_mesh_unit(cube(), "furlong")
        with self.assertRaises(TypeError):
            convert_mesh_unit("cube", "mm")  # type: ignore[arg-type]

    def test_round_trip_is_within_rounding(self) -> None:
        sphere = tessellate_sphere(1.234, unit=LengthUnit.IN)
        back = convert_mesh_unit(convert_mesh_unit(sphere, LengthUnit.M), LengthUnit.IN)
        for a, b in zip(sphere.vertices, back.vertices, strict=True):
            self.assertTrue(values_close(a.x, b.x, relative=1e-15, absolute=1e-15))

    def test_out_of_range_conversion_is_a_clean_error(self) -> None:
        with self.assertRaises(ValueError):
            convert_mesh_unit(mesh([(1e308, 0, 0)], unit="m"), "mm")

    def test_values_close(self) -> None:
        self.assertTrue(values_close(1.0, 1.0 + 1e-10))
        self.assertFalse(values_close(1.0, 1.001))
        self.assertTrue(values_close(0.0, 1e-12, absolute=1e-9))
        self.assertFalse(values_close(0.0, 1e-12))
        self.assertEqual(values_close(3, 4, relative=0.3), values_close(4, 3, relative=0.3))
        for args in ((math.nan, 1.0), (1.0, math.inf)):
            with self.assertRaises(ValueError):
                values_close(*args)
        with self.assertRaises(ValueError):
            values_close(1.0, 1.0, relative=-1.0)
        with self.assertRaises(ValueError):
            values_close(True, 1.0)  # type: ignore[arg-type]


class MergeTests(unittest.TestCase):
    def test_merge_keeps_components_and_offsets_indices(self) -> None:
        a, b = cube(), translated(cube(), 5, 0, 0)
        merged = merge_meshes([a, b])
        self.assertEqual((merged.vertex_count, merged.face_count), (16, 24))
        self.assertEqual(analyze_topology(merged).component_count, 2)
        self.assertTrue(values_close(mesh_signed_volume(merged), 2.0, relative=REL))
        self.assertEqual(merged.faces[12].indices, tuple(i + 8 for i in a.faces[0].indices))
        self.assertEqual(merged.unit, a.unit)

    def test_merge_edge_cases(self) -> None:
        self.assertEqual(merge_meshes([cube()]), cube())
        self.assertEqual(merge_meshes([mesh([]), cube()]), cube())
        self.assertTrue(merge_meshes([mesh([]), mesh([])]).is_empty)
        with self.assertRaises(ValueError):
            merge_meshes([])
        with self.assertRaises(TypeError):
            merge_meshes("ab")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            merge_meshes([cube(), 1])  # type: ignore[list-item]


if __name__ == "__main__":
    unittest.main()
