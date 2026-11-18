"""Primitive tessellation, the built-in transform kernel and the mesh digest (M009-T02)."""

import math
import unittest

from pydantic import ValidationError

from geometry_samples import cube
from shapein3d.contracts import LengthUnit, Transform3D, Vector3D
from shapein3d.geometry import (
    MAX_CYLINDER_SEGMENTS,
    MAX_SPHERE_RINGS,
    MAX_SPHERE_SECTORS,
    DeterministicTransformKernel,
    GeometryKernelError,
    GeometryKernelErrorCode,
    KernelCapability,
    MeshTransformKernel,
    MeshTransformRequest,
    ReadinessProfile,
    ReadinessStatus,
    TessellationSettings,
    analyze_topology,
    apply_mesh_transform,
    box_size,
    canonical_mesh_bytes,
    check_operation_readiness,
    cone_size,
    cylinder_size,
    mesh_digest,
    mesh_signed_volume,
    sphere_size,
    tessellate_box,
    tessellate_cone,
    tessellate_cylinder,
    tessellate_sphere,
    tessellate_tube,
    tube_size,
    validate_mesh,
)


def V(x: float, y: float, z: float) -> Vector3D:
    return Vector3D(x=x, y=y, z=z)


class PrimitiveTests(unittest.TestCase):
    def assertSolid(self, mesh) -> None:  # type: ignore[no-untyped-def]
        topology = analyze_topology(mesh)
        self.assertTrue(topology.is_closed and topology.is_edge_manifold and topology.is_consistently_oriented)
        self.assertEqual(topology.component_count, 1)
        self.assertTrue(validate_mesh(mesh).ok)
        report = check_operation_readiness(mesh, ReadinessProfile.MESH_BOOLEAN_OPERAND, check_self_intersection=True)
        self.assertIs(report.status, ReadinessStatus.READY)
        self.assertGreater(mesh_signed_volume(mesh), 0)

    def test_box_is_exact(self) -> None:
        mesh = tessellate_box(2, 3, 4)
        self.assertSolid(mesh)
        self.assertEqual(mesh_signed_volume(mesh), 24.0)
        self.assertEqual((mesh.vertex_count, mesh.face_count), box_size())
        bounds = mesh.bounds
        self.assertEqual((bounds.min_corner, bounds.max_corner), (V(-1, -1.5, -2), V(1, 1.5, 2)))

    def test_sphere_volume_matches_the_inscribed_polyhedron(self) -> None:
        for rings, sectors in ((2, 3), (4, 8), (16, 32), (32, 64)):
            with self.subTest(rings=rings, sectors=sectors):
                settings = TessellationSettings(sphere_rings=rings, sphere_sectors=sectors)
                mesh = tessellate_sphere(2.5, settings)
                self.assertSolid(mesh)
                self.assertEqual((mesh.vertex_count, mesh.face_count), sphere_size(settings))
                exact = 4 / 3 * math.pi * 2.5**3
                volume = mesh_signed_volume(mesh)
                self.assertLess(volume, exact)
        fine = mesh_signed_volume(tessellate_sphere(1.0, TessellationSettings(sphere_rings=64, sphere_sectors=128)))
        self.assertAlmostEqual(fine, 4 / 3 * math.pi, delta=4 / 3 * math.pi * 0.005)

    def test_sphere_vertices_lie_on_the_sphere(self) -> None:
        for v in tessellate_sphere(3.0).vertices:
            self.assertAlmostEqual(math.sqrt(v.x**2 + v.y**2 + v.z**2), 3.0, places=12)

    def test_cylinder_volume_and_shape(self) -> None:
        for n in (3, 8, 32, 256):
            with self.subTest(segments=n):
                settings = TessellationSettings(cylinder_segments=n)
                mesh = tessellate_cylinder(2.0, 5.0, settings)
                self.assertSolid(mesh)
                self.assertEqual((mesh.vertex_count, mesh.face_count), cylinder_size(settings))
                expected = n / 2 * math.sin(2 * math.pi / n) * 4.0 * 5.0
                self.assertAlmostEqual(mesh_signed_volume(mesh), expected, places=9)
        self.assertEqual(
            (tessellate_cylinder(1, 4).bounds.min_corner.z, tessellate_cylinder(1, 4).bounds.max_corner.z), (-2.0, 2.0)
        )

    def test_cone_volume_and_shape(self) -> None:
        for n in (3, 8, 32, 256):
            with self.subTest(segments=n):
                settings = TessellationSettings(cylinder_segments=n)
                mesh = tessellate_cone(2.0, 6.0, settings)
                self.assertSolid(mesh)
                self.assertEqual((mesh.vertex_count, mesh.face_count), cone_size(settings))
                expected = n / 2 * math.sin(2 * math.pi / n) * 4.0 * 6.0 / 3
                self.assertAlmostEqual(mesh_signed_volume(mesh), expected, places=9)
        mesh = tessellate_cone(1, 4)
        self.assertEqual((mesh.bounds.min_corner.z, mesh.bounds.max_corner.z), (-2.0, 2.0))  # base down, apex up
        self.assertEqual([v for v in mesh.vertices if v.z == 2.0], [V(0, 0, 2)])
        self.assertTrue(all(math.hypot(v.x, v.y) <= 1 + 1e-12 for v in mesh.vertices))

    def test_tube_volume_and_shape(self) -> None:
        for n in (3, 8, 32, 256):
            with self.subTest(segments=n):
                settings = TessellationSettings(cylinder_segments=n)
                mesh = tessellate_tube(3.0, 2.0, 5.0, settings)
                self.assertSolid(mesh)
                self.assertEqual((mesh.vertex_count, mesh.face_count), tube_size(settings))
                expected = n / 2 * math.sin(2 * math.pi / n) * (9.0 - 4.0) * 5.0
                self.assertAlmostEqual(mesh_signed_volume(mesh), expected, places=9)
        mesh = tessellate_tube(3, 2, 4)
        self.assertEqual((mesh.bounds.min_corner.z, mesh.bounds.max_corner.z), (-2.0, 2.0))
        radii = sorted({round(math.hypot(v.x, v.y), 9) for v in mesh.vertices})
        self.assertEqual(radii, [2.0, 3.0])  # no vertex on the axis: the hole goes through
        thin = tessellate_tube(1.0, 0.999, 1.0)
        self.assertSolid(thin)

    def test_cone_and_tube_reject_invalid_sizes(self) -> None:
        for bad in (0, -1, math.inf, math.nan, True, "1"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    tessellate_cone(bad, 1)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    tessellate_cone(1, bad)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    tessellate_tube(2, bad, 1)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    tessellate_tube(2, 1, bad)  # type: ignore[arg-type]
        for outer, inner in ((2, 2), (2, 3)):
            with self.subTest(outer=outer, inner=inner), self.assertRaises(ValueError):
                tessellate_tube(outer, inner, 1)

    def test_unit_is_kept_and_default_is_mm(self) -> None:
        self.assertEqual(tessellate_box(1, 1, 1).unit, LengthUnit.MM)
        self.assertEqual(tessellate_sphere(1, unit=LengthUnit.IN).unit, LengthUnit.IN)
        self.assertEqual(tessellate_cylinder(1, 1, unit="cm").unit, LengthUnit.CM)

    def test_deterministic(self) -> None:
        self.assertEqual(tessellate_sphere(1.5), tessellate_sphere(1.5))
        self.assertEqual(mesh_digest(tessellate_cylinder(1, 2)), mesh_digest(tessellate_cylinder(1, 2)))

    def test_no_negative_zero(self) -> None:
        for mesh in (tessellate_box(1, 1, 1), tessellate_sphere(1), tessellate_cylinder(1, 1)):
            for v in mesh.vertices:
                for c in (v.x, v.y, v.z):
                    self.assertFalse(c == 0 and math.copysign(1, c) < 0)

    def test_invalid_sizes_are_rejected(self) -> None:
        for bad in (0, -1, math.inf, math.nan, True, "1"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    tessellate_box(bad, 1, 1)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    tessellate_sphere(bad)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    tessellate_cylinder(1, bad)  # type: ignore[arg-type]

    def test_settings_are_bounded(self) -> None:
        for field, low, high in (
            ("sphere_rings", 1, MAX_SPHERE_RINGS + 1),
            ("sphere_sectors", 2, MAX_SPHERE_SECTORS + 1),
            ("cylinder_segments", 2, MAX_CYLINDER_SEGMENTS + 1),
        ):
            for bad in (low, high, True, 3.0, 0):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValidationError):
                    TessellationSettings(**{field: bad})
        TessellationSettings(sphere_rings=MAX_SPHERE_RINGS, sphere_sectors=MAX_SPHERE_SECTORS, cylinder_segments=MAX_CYLINDER_SEGMENTS)


class TransformKernelTests(unittest.TestCase):
    kernel = DeterministicTransformKernel()

    def apply(self, mesh, transform):  # type: ignore[no-untyped-def]
        return apply_mesh_transform(self.kernel, MeshTransformRequest(mesh=mesh, transform=transform))

    def test_info_and_protocol(self) -> None:
        self.assertIsInstance(self.kernel, MeshTransformKernel)
        self.assertEqual(self.kernel.info.kernel_id, "builtin-transform")
        self.assertEqual(self.kernel.info.capabilities, (KernelCapability.MESH_TRANSFORM,))

    def test_translation_in_the_documents_unit(self) -> None:
        mesh = tessellate_box(2, 2, 2, unit=LengthUnit.CM)
        moved = self.apply(mesh, Transform3D.from_translation(V(1, 2, 3)))
        self.assertEqual(moved.unit, LengthUnit.CM)
        self.assertEqual(moved.bounds.min_corner, V(0, 1, 2))
        self.assertEqual(moved.faces, mesh.faces)
        self.assertEqual(mesh_signed_volume(moved), 8.0)

    def test_rotation_quarter_turn(self) -> None:
        mesh = tessellate_box(2, 4, 6)
        turned = self.apply(mesh, Transform3D.from_axis_angle(V(0, 0, 1), math.pi / 2))
        bounds = turned.bounds
        self.assertAlmostEqual(bounds.max_corner.x, 2.0, places=12)
        self.assertAlmostEqual(bounds.max_corner.y, 1.0, places=12)
        self.assertAlmostEqual(bounds.max_corner.z, 3.0, places=12)
        self.assertAlmostEqual(mesh_signed_volume(turned), 48.0, places=9)

    def test_scale(self) -> None:
        scaled = self.apply(tessellate_box(1, 1, 1), Transform3D.from_scale(2, 3, 4))
        self.assertEqual(mesh_signed_volume(scaled), 24.0)

    def test_mirroring_flips_the_winding_and_keeps_the_volume_positive(self) -> None:
        mesh = cube()
        for factors in ((-1, 1, 1), (1, -1, 1), (-1, -1, -1), (-2, 3, 1)):
            with self.subTest(factors=factors):
                result = self.apply(mesh, Transform3D.from_scale(*factors))
                self.assertGreater(mesh_signed_volume(result), 0)
                self.assertTrue(analyze_topology(result).is_consistently_oriented)
        double = self.apply(mesh, Transform3D.from_scale(-1, -1, 1))  # a rotation: no flip
        self.assertEqual(double.faces, mesh.faces)
        flipped = self.apply(mesh, Transform3D.from_scale(-1, 1, 1))
        self.assertEqual(flipped.faces, tuple(f.flipped() for f in mesh.faces))

    def test_identity_and_empty(self) -> None:
        mesh = tessellate_sphere(1)
        self.assertEqual(self.apply(mesh, Transform3D.identity()), mesh)
        empty = type(mesh)(vertices=(), faces=(), unit=mesh.unit, coordinate_convention=mesh.coordinate_convention)
        self.assertEqual(self.apply(empty, Transform3D.from_scale(2, 2, 2)), empty)

    def test_overflow_is_a_structured_error(self) -> None:
        mesh = tessellate_box(1e300, 1e300, 1e300)
        with self.assertRaises(GeometryKernelError) as caught:
            self.apply(mesh, Transform3D.from_scale(1e300, 1, 1))
        self.assertIs(caught.exception.code, GeometryKernelErrorCode.INVALID_GEOMETRY_INPUT)

    def test_agrees_with_transform_point(self) -> None:
        transform = Transform3D.from_axis_angle(V(1, 2, 3), 0.7) @ Transform3D.from_translation(V(4, 5, 6))
        mesh = tessellate_sphere(2)
        result = self.apply(mesh, transform)
        for before, after in zip(mesh.vertices, result.vertices, strict=True):
            expected = transform.transform_point(before)
            for a, b in zip((after.x, after.y, after.z), (expected.x, expected.y, expected.z), strict=True):
                self.assertAlmostEqual(a, b, places=12)


class MeshDigestTests(unittest.TestCase):
    def test_equal_meshes_have_equal_digests(self) -> None:
        self.assertEqual(mesh_digest(cube()), mesh_digest(cube()))
        self.assertEqual(len(mesh_digest(cube()).value), 64)

    def test_unit_vertices_and_faces_change_the_digest(self) -> None:
        base = mesh_digest(cube())
        self.assertNotEqual(base, mesh_digest(cube(unit="cm")))
        moved = apply_mesh_transform(
            DeterministicTransformKernel(), MeshTransformRequest(mesh=cube(), transform=Transform3D.from_translation(V(0, 0, 1e-9)))
        )
        self.assertNotEqual(base, mesh_digest(moved))
        mirrored = apply_mesh_transform(
            DeterministicTransformKernel(), MeshTransformRequest(mesh=cube(), transform=Transform3D.from_scale(-1, 1, 1))
        )
        self.assertNotEqual(base, mesh_digest(mirrored))

    def test_encoding_is_canonical(self) -> None:
        data = canonical_mesh_bytes(cube())
        self.assertTrue(data.startswith(b"shapein3d-mesh-v1\nmm\nshapein3d_rh_z_up_v1\n"))
        with self.assertRaises(TypeError):
            canonical_mesh_bytes("mesh")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
