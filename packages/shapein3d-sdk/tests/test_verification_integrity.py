"""Integrity checks: known-bad meshes fail the matching check, nothing unsupported passes."""

import unittest

from shapein3d.contracts import LengthUnit, Vector3D
from shapein3d.geometry import IntegrityLimits, Mesh3D, TriangleFace, tessellate_box
from shapein3d.verification import (
    CheckCode,
    CheckSeverity,
    CheckStatus,
    FailureClass,
    NotRunReason,
    VerificationOutcome,
    check_mesh_integrity,
)


def vec(x: float, y: float, z: float) -> Vector3D:
    return Vector3D(x=x, y=y, z=z)


def mesh_of(points: list[tuple[float, float, float]], faces: list[tuple[int, int, int]]) -> Mesh3D:
    return Mesh3D(
        vertices=tuple(vec(*p) for p in points),
        faces=tuple(TriangleFace(v0=f[0], v1=f[1], v2=f[2]) for f in faces),
        unit=LengthUnit.MM,
        coordinate_convention="shapein3d_rh_z_up_v1",
    )


def face(a: int, b: int, c: int) -> TriangleFace:
    return TriangleFace(v0=a, v1=b, v2=c)


def box() -> Mesh3D:
    return tessellate_box(2, 2, 2)


def without_face(mesh: Mesh3D, index: int) -> Mesh3D:
    faces = tuple(f for i, f in enumerate(mesh.faces) if i != index)
    return Mesh3D(vertices=mesh.vertices, faces=faces, unit=mesh.unit, coordinate_convention=mesh.coordinate_convention)


def with_faces(mesh: Mesh3D, faces: tuple[TriangleFace, ...]) -> Mesh3D:
    return Mesh3D(vertices=mesh.vertices, faces=faces, unit=mesh.unit, coordinate_convention=mesh.coordinate_convention)


def inverted(mesh: Mesh3D) -> Mesh3D:
    return with_faces(mesh, tuple(f.flipped() for f in mesh.faces))


class IntegrityChecksTests(unittest.TestCase):
    def test_a_good_box_is_verified(self) -> None:
        report = check_mesh_integrity(box())
        self.assertTrue(report.verified, [c for c in report.checks if c.status != CheckStatus.PASSED])
        self.assertEqual(report.outcome, VerificationOutcome.VERIFIED)
        self.assertTrue(all(c.status == CheckStatus.PASSED for c in report.checks))
        self.assertEqual(len(report.checks), len({c.code for c in report.checks}))

    def test_an_open_mesh_fails_watertight_and_cannot_be_verified(self) -> None:
        report = check_mesh_integrity(without_face(box(), 0))
        self.assertEqual(report.get(CheckCode.WATERTIGHT).status, CheckStatus.FAILED)  # type: ignore[union-attr]
        self.assertGreater(report.get(CheckCode.WATERTIGHT).count, 0)  # type: ignore[union-attr]
        self.assertEqual(report.get(CheckCode.OUTWARD_ORIENTATION).status, CheckStatus.NOT_RUN)  # type: ignore[union-attr]
        self.assertEqual(report.get(CheckCode.OUTWARD_ORIENTATION).reason, NotRunReason.NOT_CLOSED_SOLID)  # type: ignore[union-attr]
        self.assertEqual(report.get(CheckCode.VOLUME_SANITY).status, CheckStatus.NOT_RUN)  # type: ignore[union-attr]
        self.assertFalse(report.verified)
        self.assertEqual(report.outcome, VerificationOutcome.FAILED)
        self.assertIn(FailureClass.EXECUTION_ERROR, report.failure_classes)

    def test_an_inverted_mesh_fails_outward_orientation(self) -> None:
        report = check_mesh_integrity(inverted(box()))
        self.assertEqual(report.get(CheckCode.OUTWARD_ORIENTATION).status, CheckStatus.FAILED)  # type: ignore[union-attr]
        self.assertEqual(report.get(CheckCode.VOLUME_SANITY).status, CheckStatus.FAILED)  # type: ignore[union-attr]
        self.assertEqual(report.get(CheckCode.CONSISTENT_ORIENTATION).status, CheckStatus.PASSED)  # type: ignore[union-attr]
        self.assertFalse(report.verified)

    def test_one_flipped_face_fails_consistent_orientation(self) -> None:
        base = box()
        faces = (base.faces[0].flipped(), *base.faces[1:])
        report = check_mesh_integrity(with_faces(base, faces))
        self.assertEqual(report.get(CheckCode.CONSISTENT_ORIENTATION).status, CheckStatus.FAILED)  # type: ignore[union-attr]
        self.assertEqual(report.get(CheckCode.OUTWARD_ORIENTATION).reason, NotRunReason.INCONSISTENT_ORIENTATION)  # type: ignore[union-attr]
        self.assertEqual(report.get(CheckCode.OUTWARD_ORIENTATION).status, CheckStatus.NOT_RUN)  # type: ignore[union-attr]

    def test_three_faces_on_an_edge_fail_edge_manifold(self) -> None:
        base = box()
        a, b, _ = base.faces[0].indices
        extra_vertex = vec(5.0, 5.0, 5.0)
        mesh = Mesh3D(
            vertices=(*base.vertices, extra_vertex),
            faces=(*base.faces, face(a, b, len(base.vertices))),
            unit=base.unit,
            coordinate_convention=base.coordinate_convention,
        )
        report = check_mesh_integrity(mesh)
        self.assertEqual(report.get(CheckCode.EDGE_MANIFOLD).status, CheckStatus.FAILED)  # type: ignore[union-attr]
        self.assertGreaterEqual(report.get(CheckCode.EDGE_MANIFOLD).count, 1)  # type: ignore[union-attr]
        self.assertFalse(report.verified)

    def test_two_tetrahedra_sharing_a_vertex_fail_vertex_manifold(self) -> None:
        points = [
            (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0),
            (2.0, 0.0, 0.0), (1.0, 1.0, 0.0), (1.0, 0.0, 1.0),
        ]  # fmt: skip
        first = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)]
        second = [(1, 5, 4), (1, 4, 6), (4, 5, 6), (1, 6, 5)]  # shares vertex 1 with the first
        report = check_mesh_integrity(mesh_of(points, first + second), check_self_intersection=False)
        self.assertEqual(report.get(CheckCode.EDGE_MANIFOLD).status, CheckStatus.PASSED)  # type: ignore[union-attr]
        self.assertEqual(report.get(CheckCode.VERTEX_MANIFOLD).status, CheckStatus.FAILED)  # type: ignore[union-attr]
        self.assertFalse(report.verified)

    def test_a_second_component_is_a_warning_and_does_not_block_verification(self) -> None:
        base = box()
        far = [Vector3D(x=v.x + 10, y=v.y, z=v.z) for v in base.vertices]
        n = len(base.vertices)
        mesh = Mesh3D(
            vertices=(*base.vertices, *far),
            faces=(*base.faces, *(face(a + n, b + n, c + n) for a, b, c in (f.indices for f in base.faces))),
            unit=base.unit,
            coordinate_convention=base.coordinate_convention,
        )
        report = check_mesh_integrity(mesh)
        result = report.get(CheckCode.SINGLE_COMPONENT)
        assert result is not None
        self.assertEqual(result.status, CheckStatus.WARNING)
        self.assertEqual(result.severity, CheckSeverity.WARNING)
        self.assertTrue(report.verified)

    def test_unreferenced_vertices_warn(self) -> None:
        base = box()
        mesh = Mesh3D(
            vertices=(*base.vertices, vec(9, 9, 9)),
            faces=base.faces,
            unit=base.unit,
            coordinate_convention=base.coordinate_convention,
        )
        report = check_mesh_integrity(mesh)
        self.assertEqual(report.get(CheckCode.NO_UNREFERENCED_VERTICES).status, CheckStatus.WARNING)  # type: ignore[union-attr]
        self.assertEqual(report.get(CheckCode.NO_UNREFERENCED_VERTICES).count, 1)  # type: ignore[union-attr]

    def test_a_degenerate_face_fails(self) -> None:
        base = box()
        v0, v1 = base.vertices[0], base.vertices[1]
        mid = vec((v0.x + v1.x) / 2, (v0.y + v1.y) / 2, (v0.z + v1.z) / 2)  # on the edge, so the face has no area
        mesh = Mesh3D(
            vertices=(*base.vertices, mid),
            faces=(*base.faces, face(0, 1, 8)),
            unit=base.unit,
            coordinate_convention=base.coordinate_convention,
        )
        report = check_mesh_integrity(mesh)
        self.assertEqual(report.get(CheckCode.NO_DEGENERATE_FACES).status, CheckStatus.FAILED)  # type: ignore[union-attr]
        self.assertEqual(report.get(CheckCode.NO_DEGENERATE_FACES).count, 1)  # type: ignore[union-attr]
        self.assertFalse(report.verified)

    def test_a_repeated_face_fails(self) -> None:
        base = box()
        report = check_mesh_integrity(with_faces(base, (*base.faces, base.faces[0])))
        self.assertEqual(report.get(CheckCode.NO_DUPLICATE_FACES).status, CheckStatus.FAILED)  # type: ignore[union-attr]
        self.assertFalse(report.verified)

    def test_crossing_boxes_fail_self_intersection(self) -> None:
        a = tessellate_box(2, 2, 2)
        shifted = [Vector3D(x=v.x + 0.5, y=v.y + 0.5, z=v.z + 0.5) for v in a.vertices]
        n = len(a.vertices)
        mesh = Mesh3D(
            vertices=(*a.vertices, *shifted),
            faces=(*a.faces, *(face(i + n, j + n, k + n) for i, j, k in (f.indices for f in a.faces))),
            unit=a.unit,
            coordinate_convention=a.coordinate_convention,
        )
        report = check_mesh_integrity(mesh)
        result = report.get(CheckCode.NO_SELF_INTERSECTION)
        assert result is not None
        self.assertEqual(result.status, CheckStatus.FAILED)
        self.assertGreater(result.count, 0)
        self.assertFalse(report.verified)

    def test_a_disabled_self_intersection_check_is_not_run_and_blocks_verification(self) -> None:
        report = check_mesh_integrity(box(), check_self_intersection=False)
        result = report.get(CheckCode.NO_SELF_INTERSECTION)
        assert result is not None
        self.assertEqual(result.status, CheckStatus.NOT_RUN)
        self.assertEqual(result.reason, NotRunReason.CHECK_DISABLED)
        self.assertEqual(report.outcome, VerificationOutcome.INCOMPLETE)
        self.assertFalse(report.verified)

    def test_an_exhausted_limit_is_not_run_as_a_kernel_limit_and_never_passed(self) -> None:
        report = check_mesh_integrity(box(), limits=IntegrityLimits(max_faces=1))
        result = report.get(CheckCode.NO_SELF_INTERSECTION)
        assert result is not None
        self.assertEqual(result.status, CheckStatus.NOT_RUN)
        self.assertEqual(result.reason, NotRunReason.ANALYSIS_LIMIT)
        self.assertEqual(result.failure_class, FailureClass.KERNEL_LIMIT)
        self.assertEqual(report.outcome, VerificationOutcome.INCOMPLETE)

    def test_an_empty_mesh_fails_and_nothing_else_passes(self) -> None:
        empty = Mesh3D(vertices=(), faces=(), unit=LengthUnit.MM, coordinate_convention="shapein3d_rh_z_up_v1")
        report = check_mesh_integrity(empty)
        self.assertEqual(report.get(CheckCode.NON_EMPTY).status, CheckStatus.FAILED)  # type: ignore[union-attr]
        for result in report.checks:
            if result.code not in (CheckCode.NON_EMPTY, CheckCode.VALID_INDICES):
                self.assertEqual(result.status, CheckStatus.NOT_RUN, result.code)
                self.assertEqual(result.reason, NotRunReason.EMPTY_MESH)
        self.assertEqual(report.outcome, VerificationOutcome.FAILED)

    def test_a_vertex_only_mesh_has_no_faces_to_verify(self) -> None:
        report = check_mesh_integrity(mesh_of([(0.0, 0.0, 0.0)], []))
        self.assertEqual(report.get(CheckCode.NON_EMPTY).status, CheckStatus.FAILED)  # type: ignore[union-attr]
        self.assertFalse(report.verified)

    def test_a_surface_with_too_little_area_for_its_volume_fails_sanity(self) -> None:
        # a flat double-sided triangle pair closes with zero volume: volume sanity must not pass
        mesh = mesh_of([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)], [(0, 1, 2), (0, 2, 1)])
        report = check_mesh_integrity(mesh)
        self.assertEqual(report.get(CheckCode.VOLUME_SANITY).status, CheckStatus.FAILED)  # type: ignore[union-attr]
        self.assertFalse(report.verified)

    def test_wrong_argument_types_are_rejected(self) -> None:
        with self.assertRaises(TypeError):
            check_mesh_integrity("mesh")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            check_mesh_integrity(box(), limits=5)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            check_mesh_integrity(box(), check_self_intersection=1)  # type: ignore[arg-type]

    def test_messages_are_fixed_text(self) -> None:
        for mesh in (box(), without_face(box(), 0), inverted(box())):
            for result in check_mesh_integrity(mesh).checks:
                with self.subTest(code=result.code, status=result.status):
                    self.assertRegex(result.message, r"^[A-Za-z ]+: (passed|failed|warning|not run)$")

    def test_reports_are_deterministic_and_the_mesh_is_not_changed(self) -> None:
        mesh = without_face(box(), 3)
        before = mesh.model_dump_json()
        first = check_mesh_integrity(mesh).model_dump_json()
        second = check_mesh_integrity(mesh).model_dump_json()
        self.assertEqual(first, second)
        self.assertEqual(mesh.model_dump_json(), before)

    def test_every_not_run_result_names_a_reason_and_no_other_result_does(self) -> None:
        for mesh in (box(), without_face(box(), 0), inverted(box())):
            for result in check_mesh_integrity(mesh, check_self_intersection=False).checks:
                self.assertEqual(result.reason is not None, result.status == CheckStatus.NOT_RUN)


if __name__ == "__main__":
    unittest.main()
