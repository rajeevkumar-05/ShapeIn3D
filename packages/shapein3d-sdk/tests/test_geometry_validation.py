"""Tests for validate_mesh and validate_against_metadata: defects are reported, nothing is repaired."""

import random
import unittest
from uuid import uuid4

from pydantic import ValidationError

from geometry_samples import V, cube, icosphere, mesh, tetrahedron, translated
from shapein3d.contracts import BoundingBox3D, GeometryMetadata, GeometryRef, GeometryRepresentation
from shapein3d.geometry import (
    Mesh3D,
    MeshIssue,
    MeshIssueCode,
    MeshValidationReport,
    validate_against_metadata,
    validate_mesh,
)

Code = MeshIssueCode
SQUARE = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]


def codes(report: MeshValidationReport) -> list[MeshIssueCode]:
    return [issue.code for issue in report.issues]


class CleanMeshTests(unittest.TestCase):
    def test_closed_meshes_have_no_issues(self) -> None:
        for m in (tetrahedron(), cube(), icosphere(0), icosphere(2)):
            with self.subTest(vertices=m.vertex_count):
                report = validate_mesh(m)
                self.assertTrue(report.ok)
                self.assertEqual(report.issues, ())

    def test_an_open_mesh_is_not_a_defect(self) -> None:
        open_quad = mesh(SQUARE, [(0, 1, 2), (0, 2, 3)])
        self.assertTrue(validate_mesh(open_quad).ok)
        self.assertTrue(validate_mesh(mesh(SQUARE[:3], [(0, 1, 2)])).ok)

    def test_a_non_manifold_mesh_is_not_a_quality_defect(self) -> None:
        book = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)], [(0, 1, 2), (0, 1, 3), (0, 1, 4)])
        self.assertTrue(validate_mesh(book).ok)

    def test_the_mesh_is_not_changed(self) -> None:
        m = mesh(SQUARE + [(9, 9, 9)], [(0, 1, 2), (0, 1, 2), (2, 1, 0), (0, 1, 3)])
        before = m.model_dump_json()
        validate_mesh(m)
        self.assertEqual(m.model_dump_json(), before)


class EmptyAndUnusedTests(unittest.TestCase):
    def test_an_empty_mesh_is_reported_but_valid(self) -> None:
        report = validate_mesh(mesh([]))
        self.assertEqual(codes(report), [Code.EMPTY_MESH])
        self.assertEqual(report.issues[0].count, 1)
        self.assertEqual(report.issues[0].examples, ())
        self.assertFalse(report.ok)

    def test_a_single_vertex_is_an_unreferenced_vertex_and_not_empty(self) -> None:
        report = validate_mesh(mesh([(1, 2, 3)]))
        self.assertEqual(codes(report), [Code.UNREFERENCED_VERTEX])
        self.assertEqual(report.issues[0].examples, (0,))

    def test_unreferenced_vertices_are_listed(self) -> None:
        m = mesh(SQUARE + [(5, 5, 5), (6, 6, 6)], [(0, 1, 2), (0, 2, 3)])
        issue = validate_mesh(m).get(Code.UNREFERENCED_VERTEX)
        assert issue is not None
        self.assertEqual((issue.count, issue.examples), (2, (4, 5)))

    def test_examples_are_capped_but_the_count_is_exact(self) -> None:
        m = mesh([(float(i), 0, 0) for i in range(25)])
        issue = validate_mesh(m).get(Code.UNREFERENCED_VERTEX)
        assert issue is not None
        self.assertEqual(issue.count, 25)
        self.assertEqual(issue.examples, tuple(range(10)))


class DegenerateTriangleTests(unittest.TestCase):
    def degenerate(self, vertices: list[tuple[float, float, float]]) -> bool:
        return validate_mesh(mesh(vertices, [(0, 1, 2)])).has(Code.DEGENERATE_TRIANGLE)

    def test_collinear_points_are_degenerate(self) -> None:
        self.assertTrue(self.degenerate([(0, 0, 0), (1, 1, 1), (2, 2, 2)]))
        self.assertTrue(self.degenerate([(0, 0, 0), (1, 0, 0), (5, 0, 0)]))
        self.assertTrue(self.degenerate([(0, 0, 0), (0, 3, 0), (0, -2, 0)]))

    def test_coincident_positions_are_degenerate(self) -> None:
        self.assertTrue(self.degenerate([(1, 2, 3), (1, 2, 3), (1, 2, 3)]))
        self.assertTrue(self.degenerate([(1, 2, 3), (1, 2, 3), (4, 5, 6)]))

    def test_exactly_collinear_non_integer_points_are_degenerate(self) -> None:
        self.assertTrue(self.degenerate([(0.1, 0.2, 0.3), (0.2, 0.4, 0.6), (0.4, 0.8, 1.2)]))

    def test_ordinary_and_thin_triangles_are_not_degenerate(self) -> None:
        self.assertFalse(self.degenerate([(0, 0, 0), (1, 0, 0), (0, 1, 0)]))
        self.assertFalse(self.degenerate([(0, 0, 0), (1, 0, 0), (0.5, 1e-9, 0)]))
        self.assertFalse(self.degenerate([(0, 0, 0), (1e6, 0, 0), (5e5, 1e-3, 0)]))

    def test_the_test_is_exact_so_a_nearly_collinear_triangle_is_not_flagged(self) -> None:
        # No tolerance is applied: a sliver with a tiny but nonzero area is left to the application.
        self.assertFalse(self.degenerate([(0, 0, 0), (1, 1, 0), (2, 2 + 1e-12, 0)]))
        self.assertFalse(self.degenerate([(0, 0, 0), (1, 1, 0), (2, 2 + 2**-40, 0)]))
        self.assertTrue(self.degenerate([(0, 0, 0), (1, 1, 0), (2, 2, 0)]))

    def test_tiny_and_huge_triangles_are_judged_correctly(self) -> None:
        # The cross product underflows to zero in plain floats; exact arithmetic still sees the area.
        self.assertFalse(self.degenerate([(0, 0, 0), (1e-200, 0, 0), (0, 1e-200, 0)]))
        self.assertTrue(self.degenerate([(0, 0, 0), (1e-200, 0, 0), (3e-200, 0, 0)]))
        self.assertFalse(self.degenerate([(0, 0, 0), (1e200, 0, 0), (0, 1e200, 0)]))
        self.assertTrue(self.degenerate([(0, 0, 0), (1e200, 1e200, 0), (2e200, 2e200, 0)]))
        self.assertFalse(self.degenerate([(1e300, 0, 0), (-1e300, 0, 0), (0, 1e300, 0)]))

    def test_all_positions_and_orders_are_checked(self) -> None:
        m = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (2, 0, 0)], [(0, 1, 2), (0, 1, 3), (1, 3, 2), (3, 0, 1)])
        issue = validate_mesh(m).get(Code.DEGENERATE_TRIANGLE)
        assert issue is not None
        self.assertEqual((issue.count, issue.examples), (2, (1, 3)))

    def test_a_triangle_with_equal_coordinates_but_distinct_indices_is_degenerate(self) -> None:
        m = mesh([(0, 0, 0), (0, 0, 0), (1, 0, 0)], [(0, 1, 2)])
        self.assertTrue(validate_mesh(m).has(Code.DEGENERATE_TRIANGLE))

    def test_random_integer_triangles_agree_with_an_integer_cross_product(self) -> None:
        rng = random.Random(3)
        flagged = unflagged = 0
        for _ in range(400):
            if rng.random() < 0.5:
                p = tuple(rng.randint(-20, 20) for _ in range(3))
                d = tuple(rng.randint(-3, 3) for _ in range(3))
                pts = [p, *(tuple(p[k] + s * d[k] for k in range(3)) for s in (rng.randint(-4, 4), rng.randint(-4, 4)))]
            else:
                pts = [tuple(rng.randint(-3, 3) for _ in range(3)) for _ in range(3)]
            u = tuple(pts[1][k] - pts[0][k] for k in range(3))
            w = tuple(pts[2][k] - pts[0][k] for k in range(3))
            cross = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
            expected = cross == (0, 0, 0)
            self.assertEqual(self.degenerate(pts), expected, pts)
            flagged += expected
            unflagged += not expected
        self.assertGreater(flagged, 50)
        self.assertGreater(unflagged, 50)


class DuplicateFaceTests(unittest.TestCase):
    def report(self, faces: list[tuple[int, int, int]]) -> MeshValidationReport:
        """Only the duplicate-face issues; the square's unused corner is not what is being tested."""
        full = validate_mesh(mesh(SQUARE, faces))
        return MeshValidationReport(
            issues=tuple(i for i in full.issues if i.code in (Code.DUPLICATE_FACE, Code.REVERSED_DUPLICATE_FACE))
        )

    def test_an_exact_repeat_is_a_duplicate(self) -> None:
        issue = self.report([(0, 1, 2), (0, 2, 3), (0, 1, 2)]).get(Code.DUPLICATE_FACE)
        assert issue is not None
        self.assertEqual((issue.count, issue.examples), (1, (2,)))

    def test_a_rotation_of_the_indices_is_the_same_face(self) -> None:
        for repeat in ((1, 2, 0), (2, 0, 1)):
            with self.subTest(repeat=repeat):
                report = self.report([(0, 1, 2), repeat])
                self.assertEqual(codes(report), [Code.DUPLICATE_FACE])

    def test_the_reverse_is_reported_as_a_reversed_duplicate(self) -> None:
        for reverse in ((0, 2, 1), (2, 1, 0), (1, 0, 2)):
            with self.subTest(reverse=reverse):
                report = self.report([(0, 1, 2), reverse])
                self.assertEqual(codes(report), [Code.REVERSED_DUPLICATE_FACE])
                self.assertEqual(report.issues[0].examples, (1,))

    def test_both_kinds_are_duplicates_and_are_reported_together(self) -> None:
        report = self.report([(0, 1, 2), (1, 2, 0), (0, 2, 1), (0, 2, 3), (3, 2, 0)])
        self.assertEqual(codes(report), [Code.DUPLICATE_FACE, Code.REVERSED_DUPLICATE_FACE])
        self.assertEqual(report.get(Code.DUPLICATE_FACE).examples, (1,))  # type: ignore[union-attr]
        self.assertEqual(report.get(Code.REVERSED_DUPLICATE_FACE).examples, (2, 4))  # type: ignore[union-attr]

    def test_the_first_face_is_never_flagged_as_the_duplicate(self) -> None:
        issue = self.report([(0, 1, 2), (0, 1, 2), (0, 1, 2)]).get(Code.DUPLICATE_FACE)
        assert issue is not None
        self.assertEqual(issue.examples, (1, 2))

    def test_faces_that_only_share_vertices_are_not_duplicates(self) -> None:
        self.assertTrue(self.report([(0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)]).ok)

    def test_duplicates_are_judged_by_index_and_not_by_position(self) -> None:
        m = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2), (3, 4, 5)])
        self.assertTrue(validate_mesh(m).ok)  # same coordinates, different vertices: the SDK does not weld

    def test_random_meshes_agree_with_a_simple_reference(self) -> None:
        rng = random.Random(4)
        for _ in range(100):
            faces = [tuple(rng.sample(range(4), 3)) for _ in range(rng.randint(0, 12))]
            seen: dict[frozenset[int], tuple[int, int, int]] = {}
            repeated: list[int] = []
            reversed_: list[int] = []
            for i, f in enumerate(faces):
                key = frozenset(f)
                cyc = min((f, (f[1], f[2], f[0]), (f[2], f[0], f[1])))
                if key not in seen:
                    seen[key] = cyc
                elif seen[key] == cyc:
                    repeated.append(i)
                else:
                    reversed_.append(i)
            report = self.report(faces)
            self.assertEqual(report.get(Code.DUPLICATE_FACE).count if report.has(Code.DUPLICATE_FACE) else 0, len(repeated))  # type: ignore[union-attr]
            self.assertEqual(
                report.get(Code.REVERSED_DUPLICATE_FACE).count if report.has(Code.REVERSED_DUPLICATE_FACE) else 0,  # type: ignore[union-attr]
                len(reversed_),
            )


class ReportTests(unittest.TestCase):
    def test_issues_come_in_a_fixed_order(self) -> None:
        m = mesh(SQUARE + [(9, 9, 9), (1, 1, 1), (2, 2, 2), (3, 3, 3)], [(0, 1, 2), (2, 1, 0), (0, 1, 2), (5, 6, 7)])
        self.assertEqual(
            codes(validate_mesh(m)),
            [Code.UNREFERENCED_VERTEX, Code.DEGENERATE_TRIANGLE, Code.DUPLICATE_FACE, Code.REVERSED_DUPLICATE_FACE],
        )

    def test_report_helpers(self) -> None:
        report = validate_mesh(mesh([(0, 0, 0)]))
        self.assertTrue(report.has(Code.UNREFERENCED_VERTEX))
        self.assertFalse(report.has(Code.EMPTY_MESH))
        self.assertIsNone(report.get(Code.EMPTY_MESH))
        self.assertEqual(MeshValidationReport().issues, ())
        self.assertTrue(MeshValidationReport().ok)

    def test_reports_are_immutable_serializable_values(self) -> None:
        report = validate_mesh(mesh(SQUARE[:3], [(0, 1, 2), (0, 1, 2)]))
        with self.assertRaises(ValidationError):
            report.issues = ()  # type: ignore[misc]
        self.assertEqual(MeshValidationReport.model_validate_json(report.model_dump_json()), report)
        self.assertEqual(
            report.model_dump_json(), '{"issues":[{"code":"duplicate_face","count":1,"examples":[1]}]}'
        )

    def test_issue_values_are_validated(self) -> None:
        with self.assertRaises(ValidationError):
            MeshIssue(code=Code.EMPTY_MESH, count=0)
        with self.assertRaises(ValidationError):
            MeshIssue(code="not_a_code", count=1)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            MeshIssue(code=Code.EMPTY_MESH, count=True)  # type: ignore[arg-type]

    def test_the_input_must_be_a_mesh(self) -> None:
        for bad in (None, "mesh", {"vertices": []}, tetrahedron().vertices):
            with self.subTest(bad=bad):
                with self.assertRaises(TypeError):
                    validate_mesh(bad)  # type: ignore[arg-type]

    def test_codes_are_stable_strings(self) -> None:
        self.assertEqual(
            [c.value for c in Code],
            [
                "empty_mesh", "unreferenced_vertex", "degenerate_triangle", "duplicate_face", "reversed_duplicate_face",
                "representation_mismatch", "unit_mismatch", "bounds_mismatch", "count_mismatch",
            ],
        )


class MetadataConsistencyTests(unittest.TestCase):
    REF = GeometryRef(asset_id=uuid4(), revision_id=uuid4())

    def metadata(self, m: Mesh3D, **overrides: object) -> GeometryMetadata:
        fields = m.to_geometry_metadata(self.REF).model_dump()
        fields.update(overrides)
        return GeometryMetadata.model_validate(fields)

    def test_metadata_made_from_the_mesh_is_consistent(self) -> None:
        for m in (tetrahedron(), cube("m"), mesh([]), mesh([(1, 2, 3)])):
            with self.subTest(vertices=m.vertex_count):
                self.assertTrue(validate_against_metadata(m, m.to_geometry_metadata(self.REF)).ok)

    def test_a_different_unit_is_reported_and_not_converted(self) -> None:
        m = tetrahedron()
        report = validate_against_metadata(m, self.metadata(m, unit="m", bounds=None))
        self.assertEqual(codes(report), [Code.UNIT_MISMATCH])

    def test_inconsistent_bounds_are_reported(self) -> None:
        m = tetrahedron()
        shifted = translated(m, 1, 0, 0).bounds
        report = validate_against_metadata(m, self.metadata(m, bounds=shifted.model_dump()))  # type: ignore[union-attr]
        self.assertEqual(codes(report), [Code.BOUNDS_MISMATCH])
        slightly_larger = BoundingBox3D(min_corner=V(0, 0, 0), max_corner=V(1, 1, 1.0000001), unit="mm")
        self.assertEqual(codes(validate_against_metadata(m, self.metadata(m, bounds=slightly_larger.model_dump()))), [Code.BOUNDS_MISMATCH])

    def test_bounds_for_an_empty_mesh_are_inconsistent(self) -> None:
        empty = mesh([])
        some = BoundingBox3D(min_corner=V(0, 0, 0), max_corner=V(1, 1, 1), unit="mm")
        metadata = GeometryMetadata(
            geometry=self.REF, representation="mesh", unit="mm", coordinate_convention="shapein3d_rh_z_up_v1", bounds=some
        )
        self.assertEqual(codes(validate_against_metadata(empty, metadata)), [Code.BOUNDS_MISMATCH])

    def test_wrong_counts_are_reported_once(self) -> None:
        m = tetrahedron()
        report = validate_against_metadata(m, self.metadata(m, vertex_count=5, face_count=7))
        self.assertEqual(codes(report), [Code.COUNT_MISMATCH])
        self.assertEqual(report.issues[0].count, 2)
        self.assertEqual(codes(validate_against_metadata(m, self.metadata(m, face_count=3))), [Code.COUNT_MISMATCH])

    def test_the_wrong_representation_is_reported(self) -> None:
        m = tetrahedron()
        solid = GeometryMetadata(
            geometry=self.REF, representation=GeometryRepresentation.SOLID, unit="mm", coordinate_convention="shapein3d_rh_z_up_v1"
        )
        self.assertEqual(codes(validate_against_metadata(m, solid)), [Code.REPRESENTATION_MISMATCH])

    def test_fields_that_metadata_leaves_out_are_not_compared(self) -> None:
        m = tetrahedron()
        sparse = GeometryMetadata(
            geometry=self.REF, representation="mesh", unit="mm", coordinate_convention="shapein3d_rh_z_up_v1"
        )
        self.assertTrue(validate_against_metadata(m, sparse).ok)

    def test_several_disagreements_are_all_reported(self) -> None:
        m = tetrahedron()
        report = validate_against_metadata(m, self.metadata(m, unit="cm", bounds=None, vertex_count=5, face_count=9))
        self.assertEqual(codes(report), [Code.UNIT_MISMATCH, Code.COUNT_MISMATCH])

    def test_argument_types_are_checked(self) -> None:
        with self.assertRaises(TypeError):
            validate_against_metadata(tetrahedron().vertices, self.metadata(tetrahedron()))  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            validate_against_metadata(tetrahedron(), {"unit": "mm"})  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
