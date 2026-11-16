"""Tests of geometry integrity analysis and operation readiness (``shapein3d.geometry.integrity``). Pure Python."""

import json
import math
import subprocess
import sys
import unittest

from geometry_samples import cube, icosphere, mesh, tetrahedron, translated
from pydantic import ValidationError
from shapein3d.geometry import (
    IndeterminateReason,
    IntegrityCode,
    IntegrityIssue,
    IntegrityLevel,
    IntegrityLimits,
    IntegrityReport,
    IntegritySeverity,
    Mesh3D,
    MeshIssueCode,
    OperationReadinessReport,
    ReadinessProfile,
    ReadinessRequirement,
    ReadinessStatus,
    RequirementStatus,
    TolerancePolicy,
    analyze_integrity,
    analyze_topology,
    check_operation_readiness,
    non_manifold_vertices,
    validate_mesh,
)
from shapein3d.geometry import integrity as integrity_module
from shapein3d.geometry.integrity import CATALOG, thinness

C = IntegrityCode
R = ReadinessRequirement


def scaled(m: Mesh3D, factor: float) -> Mesh3D:
    return mesh([tuple(c * factor for c in v.to_tuple()) for v in m.vertices], [f.indices for f in m.faces])


def open_cube() -> Mesh3D:
    return mesh(cube().vertices, cube().faces[:-2])


def inside_out(m: Mesh3D) -> Mesh3D:
    return mesh([v.to_tuple() for v in m.vertices], [f.flipped().indices for f in m.faces])


def merged(*meshes: Mesh3D) -> Mesh3D:
    vertices, faces, offset = [], [], 0
    for m in meshes:
        vertices += [v.to_tuple() for v in m.vertices]
        faces += [tuple(i + offset for i in f.indices) for f in m.faces]
        offset += m.vertex_count
    return mesh(vertices, faces)


def pinched() -> Mesh3D:
    t = tetrahedron()
    remap = {0: 0, 1: 4, 2: 5, 3: 6}
    return mesh(
        list(t.vertices) + [(-1, 0, 0), (0, -1, 0), (0, 0, -1)],
        list(t.faces) + [tuple(remap[i] for i in f.flipped().indices) for f in t.faces],
    )


def codes(report: IntegrityReport) -> list[str]:
    return [issue.code.value for issue in report.issues]


class CatalogTests(unittest.TestCase):
    def test_every_code_has_exactly_one_level_and_severity(self) -> None:
        self.assertEqual(set(CATALOG), set(IntegrityCode))
        for code, (level, severity) in CATALOG.items():
            self.assertIsInstance(level, IntegrityLevel, code)
            self.assertIsInstance(severity, IntegritySeverity, code)

    def test_the_documented_table_matches_the_catalog(self) -> None:
        doc = integrity_module.__doc__ or ""
        for code, (level, severity) in CATALOG.items():
            row = next((line for line in doc.splitlines() if line.startswith(f"``{code.value}``")), None)
            self.assertIsNotNone(row, code)
            fields = row.split()  # type: ignore[union-attr]
            self.assertIn(level.value, fields, code)
            self.assertIn(severity.value, fields, code)

    def test_codes_of_validate_mesh_keep_their_spelling(self) -> None:
        for code in (
            MeshIssueCode.EMPTY_MESH,
            MeshIssueCode.UNREFERENCED_VERTEX,
            MeshIssueCode.DEGENERATE_TRIANGLE,
            MeshIssueCode.DUPLICATE_FACE,
            MeshIssueCode.REVERSED_DUPLICATE_FACE,
        ):
            self.assertEqual(IntegrityCode(code.value).value, code.value)

    def test_an_open_boundary_and_several_components_are_information_not_errors(self) -> None:
        for code in (C.OPEN_BOUNDARY, C.MULTIPLE_COMPONENTS, C.EMPTY_MESH, C.UNREFERENCED_VERTEX):
            self.assertIs(CATALOG[code][1], IntegritySeverity.INFO)

    def test_an_issue_must_carry_the_level_and_severity_of_its_code(self) -> None:
        IntegrityIssue(code=C.OPEN_BOUNDARY, level="topological", severity="info", count=3)
        with self.assertRaises(ValidationError):
            IntegrityIssue(code=C.OPEN_BOUNDARY, level="geometric", severity="info", count=3)
        with self.assertRaises(ValidationError):
            IntegrityIssue(code=C.OPEN_BOUNDARY, level="topological", severity="error", count=3)
        with self.assertRaises(ValidationError):
            IntegrityIssue(code=C.OPEN_BOUNDARY, level="topological", severity="info", count=0)


class LevelSeparationTests(unittest.TestCase):
    """A. structural, B. topological and C. geometric validity are different questions."""

    def test_a_clean_closed_solid_has_no_findings_at_all(self) -> None:
        for m in (cube(), tetrahedron(), icosphere(2)):
            r = analyze_integrity(m)
            self.assertEqual(r.issues, ())
            self.assertIsNone(r.highest_severity)
            self.assertTrue(r.topology.is_watertight)
            assert r.signed_volume is not None
            self.assertGreater(r.signed_volume, 0)

    def test_a_structurally_valid_open_surface_is_not_classified_invalid(self) -> None:
        r = analyze_integrity(open_cube())
        self.assertEqual(codes(r), ["open_boundary"])
        self.assertIs(r.highest_severity, IntegritySeverity.INFO)
        self.assertEqual(r.with_severity(IntegritySeverity.ERROR), ())
        self.assertEqual(r.with_severity(IntegritySeverity.WARNING), ())
        self.assertIsNone(r.signed_volume)  # the volume of an open surface means nothing
        self.assertEqual(r.get(C.OPEN_BOUNDARY).count, 4)  # type: ignore[union-attr]

    def test_levels_are_kept_apart(self) -> None:
        r = analyze_integrity(merged(cube(), translated(cube(), 0.5, 0.5, 0.5), open_cube()))
        structural = {i.code for i in r.at_level(IntegrityLevel.STRUCTURAL)}
        topological = {i.code for i in r.at_level(IntegrityLevel.TOPOLOGICAL)}
        geometric = {i.code for i in r.at_level(IntegrityLevel.GEOMETRIC)}
        self.assertEqual(structural | topological | geometric, {i.code for i in r.issues})
        self.assertFalse(structural & topological or structural & geometric or topological & geometric)
        self.assertIn(C.OPEN_BOUNDARY, topological)
        self.assertIn(C.MULTIPLE_COMPONENTS, topological)
        self.assertIn(C.SELF_INTERSECTION_CROSSING, geometric)

    def test_the_report_has_no_overall_validity_flag(self) -> None:
        r = analyze_integrity(cube())
        for name in ("is_valid", "valid", "ok", "is_ok"):
            self.assertFalse(hasattr(r, name), name)
        self.assertNotIn("is_valid", IntegrityReport.model_fields)

    def test_issues_come_in_the_fixed_order_of_the_codes(self) -> None:
        r = analyze_integrity(merged(cube(), translated(cube(), 0.5, 0.5, 0.5), open_cube()))
        order = list(IntegrityCode)
        positions = [order.index(i.code) for i in r.issues]
        self.assertEqual(positions, sorted(positions))

    def test_the_mesh_is_not_changed(self) -> None:
        m = merged(cube(), open_cube())
        before = m.model_dump_json()
        analyze_integrity(m, tolerance=TolerancePolicy(thin_triangle_ratio=0.1, coincident_vertex_ratio=0.01))
        check_operation_readiness(m, ReadinessProfile.MESH_BOOLEAN_OPERAND)
        self.assertEqual(m.model_dump_json(), before)


class StructuralFindingTests(unittest.TestCase):
    def test_an_empty_mesh_and_unused_vertices_are_information(self) -> None:
        self.assertEqual(codes(analyze_integrity(mesh([]))), ["empty_mesh"])
        r = analyze_integrity(mesh(list(cube().vertices) + [(9, 9, 9)], [f.indices for f in cube().faces]))
        self.assertEqual(codes(r), ["unreferenced_vertex"])
        self.assertEqual(r.get(C.UNREFERENCED_VERTEX).examples, (8,))  # type: ignore[union-attr]

    def test_large_and_small_coordinate_values_are_analysed_like_ordinary_ones(self) -> None:
        for factor in (1e-150, 1e-30, 1e30, 1e150):
            with self.subTest(factor=factor):
                r = analyze_integrity(scaled(icosphere(1), factor))
                self.assertEqual(r.issues, ())
                self.assertTrue(r.topology.is_watertight)
        self.assertIsNone(analyze_integrity(scaled(cube(), 1e150)).signed_volume)  # 1e450 is not a float
        self.assertEqual(analyze_integrity(scaled(cube(), 1e-150)).issues, ())

    def test_the_extreme_floats_are_accepted(self) -> None:
        big = 1.7976931348623157e308
        r = analyze_integrity(mesh([(big, -big, 5e-324), (-5e-324, 1e-300, big), (0, 0, 0)], [(0, 1, 2)]))
        self.assertIn("open_boundary", codes(r))


class TopologicalFindingTests(unittest.TestCase):
    def test_non_manifold_edge_is_an_error(self) -> None:
        book = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)], [(0, 1, 2), (0, 1, 3), (0, 1, 4)])
        r = analyze_integrity(book)
        self.assertEqual(r.get(C.NON_MANIFOLD_EDGE).count, 1)  # type: ignore[union-attr]
        self.assertIs(r.highest_severity, IntegritySeverity.ERROR)

    def test_inconsistent_orientation_is_an_error(self) -> None:
        c = cube()
        r = analyze_integrity(mesh(c.vertices, [c.faces[0].flipped()] + list(c.faces[1:])))
        issue = r.get(C.INCONSISTENT_ORIENTATION)
        assert issue is not None
        self.assertEqual(issue.count, 3)
        self.assertIs(issue.severity, IntegritySeverity.ERROR)
        self.assertIsNone(r.signed_volume)  # not oriented: no volume

    def test_duplicate_and_reversed_duplicate_faces_are_errors(self) -> None:
        c = cube()
        r = analyze_integrity(mesh(c.vertices, list(c.faces) + [c.faces[0], c.faces[1].flipped()]))
        self.assertEqual(r.get(C.DUPLICATE_FACE).examples, (12,))  # type: ignore[union-attr]
        self.assertEqual(r.get(C.REVERSED_DUPLICATE_FACE).examples, (13,))  # type: ignore[union-attr]
        self.assertIs(r.highest_severity, IntegritySeverity.ERROR)

    def test_several_components_are_reported_as_information(self) -> None:
        r = analyze_integrity(merged(cube(), translated(tetrahedron(), 5, 0, 0)))
        self.assertEqual(codes(r), ["multiple_components"])
        self.assertEqual(r.get(C.MULTIPLE_COMPONENTS).count, 2)  # type: ignore[union-attr]

    def test_a_pinched_vertex_is_found_although_every_edge_is_manifold(self) -> None:
        m = pinched()
        self.assertTrue(analyze_topology(m).is_watertight)  # the existing topology cannot see it
        self.assertEqual(non_manifold_vertices(m), [0])
        r = analyze_integrity(m)
        self.assertEqual(codes(r), ["non_manifold_vertex"])
        self.assertIs(r.highest_severity, IntegritySeverity.WARNING)

    def test_non_manifold_vertices_in_open_and_closed_surfaces(self) -> None:
        self.assertEqual(non_manifold_vertices(cube()), [])
        self.assertEqual(non_manifold_vertices(icosphere(2)), [])
        self.assertEqual(non_manifold_vertices(open_cube()), [])  # a boundary vertex has one fan
        bowtie = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)], [(0, 1, 2), (0, 3, 4)])
        self.assertEqual(non_manifold_vertices(bowtie), [0])
        two_apart = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (5, 5, 5), (6, 5, 5), (5, 6, 5)], [(0, 1, 2), (3, 4, 5)])
        self.assertEqual(non_manifold_vertices(two_apart), [])
        self.assertEqual(non_manifold_vertices(mesh([])), [])


class GeometricFindingTests(unittest.TestCase):
    def test_exactly_degenerate_triangles_are_reported_by_the_existing_check(self) -> None:
        m = mesh(list(cube().vertices) + [(0.5, 0, 0)], list(cube().faces) + [(0, 8, 1)])
        r = analyze_integrity(m)
        self.assertEqual(r.get(C.DEGENERATE_TRIANGLE).examples, (12,))  # type: ignore[union-attr]
        self.assertEqual(validate_mesh(m).get(MeshIssueCode.DEGENERATE_TRIANGLE).examples, (12,))  # type: ignore[union-attr]

    def test_exactly_coincident_vertices_are_found_without_any_tolerance(self) -> None:
        m = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 0, 0), (0.0, -0.0, 0)], [(0, 1, 2)])
        r = analyze_integrity(m)
        issue = r.get(C.COINCIDENT_VERTICES)
        assert issue is not None
        self.assertEqual((issue.count, issue.examples), (2, (3, 4)))  # -0.0 is the same position as 0.0
        self.assertEqual(r.tolerance, TolerancePolicy())

    def test_an_unwelded_cube_shows_its_unwelded_state(self) -> None:
        c = cube()
        soup = mesh([c.vertices[i] for f in c.faces for i in f.indices], [(3 * k, 3 * k + 1, 3 * k + 2) for k in range(12)])
        r = analyze_integrity(soup)
        self.assertEqual(r.get(C.COINCIDENT_VERTICES).count, 28)  # type: ignore[union-attr]
        self.assertEqual(r.get(C.OPEN_BOUNDARY).count, 36)  # type: ignore[union-attr]
        self.assertEqual(r.topology.component_count, 12)

    def test_a_closed_inside_out_mesh_has_negative_volume(self) -> None:
        r = analyze_integrity(inside_out(cube()))
        self.assertEqual(codes(r), ["negative_volume"])
        self.assertEqual(r.signed_volume, -1.0)

    def test_a_closed_double_wall_has_zero_volume_exactly(self) -> None:
        wall = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2), (0, 2, 1)])
        r = analyze_integrity(wall)
        self.assertTrue(r.has(C.ZERO_VOLUME))

    def test_self_intersections_are_errors_and_touching_is_a_warning(self) -> None:
        crossing = analyze_integrity(merged(cube(), translated(cube(), 0.5, 0.5, 0.5)))
        issue = crossing.get(C.SELF_INTERSECTION_CROSSING)
        assert issue is not None
        self.assertIs(issue.severity, IntegritySeverity.ERROR)
        self.assertGreater(len(issue.example_pairs), 0)
        touching = analyze_integrity(
            mesh([(0, 0, 0), (2, 0, 0), (0, 2, 0), (0.5, 0.5, 0), (0.5, 0.5, 1), (1, 1, 1)], [(0, 1, 2), (3, 4, 5)])
        )
        self.assertIs(touching.get(C.SELF_INTERSECTION_TOUCHING).severity, IntegritySeverity.WARNING)  # type: ignore[union-attr]
        self.assertFalse(touching.has(C.SELF_INTERSECTION_CROSSING))

    def test_overlapping_coplanar_faces_are_an_error(self) -> None:
        m = mesh([(0, 0, 0), (2, 0, 0), (0, 2, 0), (0.5, 0.5, 0), (3, 0.5, 0), (0.5, 3, 0)], [(0, 1, 2), (3, 4, 5)])
        self.assertIs(analyze_integrity(m).get(C.SELF_INTERSECTION_OVERLAP).severity, IntegritySeverity.ERROR)  # type: ignore[union-attr]

    def test_the_self_intersection_analysis_can_be_switched_off(self) -> None:
        r = analyze_integrity(merged(cube(), translated(cube(), 0.5, 0.5, 0.5)), check_self_intersection=False)
        self.assertIsNone(r.self_intersection)
        self.assertFalse(r.has(C.SELF_INTERSECTION_CROSSING))
        self.assertIsNotNone(analyze_integrity(cube()).self_intersection)

    def test_an_analysis_that_cannot_finish_is_never_reported_as_clean(self) -> None:
        r = analyze_integrity(icosphere(2), limits=IntegrityLimits(max_faces=10))
        issue = r.get(C.SELF_INTERSECTION_INDETERMINATE)
        assert issue is not None
        self.assertIs(issue.reason, IndeterminateReason.FACE_LIMIT)
        self.assertIs(issue.severity, IntegritySeverity.WARNING)
        self.assertIsNotNone(r.self_intersection)
        self.assertFalse(r.self_intersection.is_verified_crossing_free)  # type: ignore[union-attr]


class TolerancePolicyTests(unittest.TestCase):
    def test_the_default_policy_has_no_tolerance_and_the_default_analysis_is_exact(self) -> None:
        policy = TolerancePolicy()
        self.assertIsNone(policy.thin_triangle_ratio)
        self.assertIsNone(policy.coincident_vertex_ratio)
        sliver = mesh([(0, 0, 0), (1, 0, 0), (0.5, 1e-9, 0)], [(0, 1, 2)])
        self.assertFalse(analyze_integrity(sliver).has(C.THIN_TRIANGLE))
        self.assertFalse(analyze_integrity(sliver).has(C.DEGENERATE_TRIANGLE))  # a sliver of tiny, nonzero area is not degenerate

    def test_ranges_are_enforced(self) -> None:
        for field, low, high in (("thin_triangle_ratio", 1e-12, 0.5), ("coincident_vertex_ratio", 1e-12, 0.1)):
            TolerancePolicy(**{field: low})
            TolerancePolicy(**{field: high})
            for bad in (0.0, -1e-3, low / 10, high * 1.01, 1, True, "0.1", float("nan"), float("inf")):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValidationError):
                    TolerancePolicy(**{field: bad})

    def test_thinness_of_known_triangles(self) -> None:
        self.assertAlmostEqual(thinness((0, 0, 0), (1, 0, 0), (0.5, math.sqrt(3) / 2, 0)), math.sqrt(3) / 2, places=14)
        self.assertAlmostEqual(thinness((0, 0, 0), (1, 0, 0), (0, 1, 0)), 0.5, places=15)
        self.assertAlmostEqual(thinness((0, 0, 0), (2, 0, 0), (1, 1e-6, 0)), 5e-7, places=15)  # 2 * (1e-6) / 2**2
        self.assertEqual(thinness((0, 0, 0), (1, 1, 1), (2, 2, 2)), 0.0)
        self.assertEqual(thinness((1, 1, 1), (1, 1, 1), (1, 1, 1)), 0.0)

    def test_thinness_does_not_depend_on_scale_orientation_or_position(self) -> None:
        a, b, c = (0.0, 0.0, 0.0), (3.0, 0.0, 0.0), (1.0, 0.25, 0.0)
        want = thinness(a, b, c)
        for factor in (1e-300, 1e-100, 1e-6, 1e6, 1e100, 1e300):
            moved = tuple(tuple(x * factor for x in p) for p in (a, b, c))
            self.assertTrue(math.isclose(thinness(*moved), want, rel_tol=1e-12), factor)  # type: ignore[arg-type]
        self.assertTrue(math.isclose(thinness(b, c, a), want, rel_tol=1e-14))
        self.assertTrue(math.isclose(thinness((0, 0, 0), (0, 3, 0), (0, 1, 0.25)), want, rel_tol=1e-14))

    def test_a_small_well_shaped_triangle_is_never_thin_however_small(self) -> None:
        policy = TolerancePolicy(thin_triangle_ratio=0.1)
        for factor in (1e-300, 1e-150, 1e-30, 1.0, 1e30):
            m = mesh([(0, 0, 0), (factor, 0, 0), (0, factor, 0)], [(0, 1, 2)])
            with self.subTest(factor=factor):
                self.assertFalse(analyze_integrity(m, tolerance=policy).has(C.THIN_TRIANGLE))

    def test_a_sliver_is_thin_at_every_scale_and_only_when_the_policy_asks(self) -> None:
        policy = TolerancePolicy(thin_triangle_ratio=1e-6)
        for factor in (1e-100, 1.0, 1e100):
            m = mesh([(0, 0, 0), (factor, 0, 0), (0.5 * factor, 1e-8 * factor, 0)], [(0, 1, 2)])
            with self.subTest(factor=factor):
                self.assertEqual(analyze_integrity(m, tolerance=policy).get(C.THIN_TRIANGLE).examples, (0,))  # type: ignore[union-attr]
                self.assertFalse(analyze_integrity(m).has(C.THIN_TRIANGLE))
                self.assertFalse(analyze_integrity(m, tolerance=TolerancePolicy(thin_triangle_ratio=1e-9)).has(C.THIN_TRIANGLE))

    def test_an_exactly_degenerate_triangle_is_not_also_thin(self) -> None:
        m = mesh([(0, 0, 0), (1, 0, 0), (2, 0, 0)], [(0, 1, 2)])
        r = analyze_integrity(m, tolerance=TolerancePolicy(thin_triangle_ratio=0.1))
        self.assertTrue(r.has(C.DEGENERATE_TRIANGLE))
        self.assertFalse(r.has(C.THIN_TRIANGLE))

    def test_near_coincident_vertices_need_the_policy(self) -> None:
        m = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (1 + 1e-9, 0, 0), (1, 1, 1)], [(0, 1, 2)])
        self.assertFalse(analyze_integrity(m).has(C.NEAR_COINCIDENT_VERTICES))
        r = analyze_integrity(m, tolerance=TolerancePolicy(coincident_vertex_ratio=1e-6))
        self.assertEqual(r.get(C.NEAR_COINCIDENT_VERTICES).examples, (3,))  # type: ignore[union-attr]
        self.assertFalse(analyze_integrity(m, tolerance=TolerancePolicy(coincident_vertex_ratio=1e-11)).has(C.NEAR_COINCIDENT_VERTICES))
        self.assertFalse(r.has(C.COINCIDENT_VERTICES))  # they are close, not identical

    def test_near_coincidence_is_relative_to_the_size_of_the_mesh(self) -> None:
        for factor in (1e-100, 1.0, 1e100):
            m = mesh([(0, 0, 0), (factor, 0, 0), (0, factor, 0), (factor * (1 + 1e-9), 0, 0), (factor, factor, factor)], [(0, 1, 2)])
            with self.subTest(factor=factor):
                r = analyze_integrity(m, tolerance=TolerancePolicy(coincident_vertex_ratio=1e-6))
                self.assertEqual(r.get(C.NEAR_COINCIDENT_VERTICES).examples, (3,))  # type: ignore[union-attr]

    def test_near_coincidence_stops_at_its_budget_and_says_so(self) -> None:
        pts = [(i * 1e-9, 0, 0) for i in range(40)] + [(1, 0, 0)]
        m = mesh(pts, [(0, 1, 2)])
        r = analyze_integrity(m, tolerance=TolerancePolicy(coincident_vertex_ratio=1e-3), limits=IntegrityLimits(max_vertex_checks=20))
        issue = r.get(C.PROXIMITY_INDETERMINATE)
        assert issue is not None
        self.assertIs(issue.reason, IndeterminateReason.WORK_BUDGET)

    def test_near_coincidence_with_unindexable_coordinates_is_indeterminate(self) -> None:
        big = 1.7e308
        m = mesh([(-big, 0, 0), (big, 0, 0), (0, 1, 0)], [(0, 1, 2)])
        r = analyze_integrity(m, tolerance=TolerancePolicy(coincident_vertex_ratio=1e-3))
        self.assertIs(r.get(C.PROXIMITY_INDETERMINATE).reason, IndeterminateReason.NUMERIC_RANGE)  # type: ignore[union-attr]

    def test_results_are_deterministic(self) -> None:
        m = merged(icosphere(2), translated(icosphere(1), 0.3, 0.1, 0.0), open_cube())
        policy = TolerancePolicy(thin_triangle_ratio=0.3, coincident_vertex_ratio=0.05)
        outputs = {analyze_integrity(m, tolerance=policy).model_dump_json() for _ in range(3)}
        self.assertEqual(len(outputs), 1)


class ReportModelTests(unittest.TestCase):
    def test_the_report_serializes_with_fixed_field_order_and_round_trips(self) -> None:
        r = analyze_integrity(merged(cube(), translated(cube(), 0.5, 0.5, 0.5)))
        data = json.loads(r.model_dump_json())
        self.assertEqual(list(data), ["topology", "issues", "signed_volume", "self_intersection", "tolerance"])
        self.assertEqual(list(data["issues"][0]), ["code", "level", "severity", "count", "examples", "example_pairs", "reason"])
        self.assertEqual(IntegrityReport.model_validate_json(r.model_dump_json()), r)

    def test_a_report_is_immutable_and_contains_only_sdk_types(self) -> None:
        r = analyze_integrity(cube())
        with self.assertRaises(ValidationError):
            r.signed_volume = 2.0  # type: ignore[misc]
        json.dumps(r.model_dump(mode="json"))  # plain data

    def test_argument_types(self) -> None:
        with self.assertRaises(TypeError):
            analyze_integrity("mesh")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            analyze_integrity(cube(), tolerance={"thin_triangle_ratio": 0.1})  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            analyze_integrity(cube(), limits=10)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            analyze_integrity(cube(), check_self_intersection=1)  # type: ignore[arg-type]


class ReadinessTests(unittest.TestCase):
    def check(self, m: Mesh3D, profile: ReadinessProfile, **kw) -> OperationReadinessReport:  # type: ignore[no-untyped-def]
        return check_operation_readiness(m, profile, **kw)

    def test_the_same_open_mesh_is_ready_for_a_transform_and_not_ready_for_a_boolean(self) -> None:
        m = open_cube()
        self.assertEqual(self.check(m, ReadinessProfile.MESH_TRANSFORM).status, ReadinessStatus.READY)
        boolean = self.check(m, ReadinessProfile.MESH_BOOLEAN_OPERAND)
        self.assertEqual(boolean.status, ReadinessStatus.NOT_READY)
        self.assertEqual({r.requirement for r in boolean.violated}, {R.CLOSED_SURFACE, R.POSITIVE_VOLUME})
        self.assertEqual(boolean.get(R.CLOSED_SURFACE).count, 4)  # type: ignore[union-attr]

    def test_a_transform_has_no_requirements_so_any_mesh_is_ready(self) -> None:
        for m in (mesh([]), open_cube(), pinched(), inside_out(cube()), merged(cube(), translated(cube(), 0.5, 0.5, 0.5))):
            r = self.check(m, ReadinessProfile.MESH_TRANSFORM)
            self.assertEqual((r.status, r.requirements), (ReadinessStatus.READY, ()))

    def test_closed_solids_are_ready_for_a_boolean(self) -> None:
        for m in (cube(), tetrahedron(), icosphere(2), pinched()):
            for profile in (ReadinessProfile.MESH_BOOLEAN_OPERAND, ReadinessProfile.MESH_BOOLEAN_RESULT):
                with self.subTest(profile=profile.value):
                    r = self.check(m, profile)
                    self.assertEqual(r.status, ReadinessStatus.READY)
                    self.assertTrue(all(x.status is RequirementStatus.SATISFIED for x in r.requirements))

    def test_an_empty_mesh_is_ready_because_boolean_arithmetic_has_an_answer_for_it(self) -> None:
        for profile in (ReadinessProfile.MESH_BOOLEAN_OPERAND, ReadinessProfile.MESH_BOOLEAN_RESULT):
            self.assertEqual(self.check(mesh([]), profile).status, ReadinessStatus.READY)

    def test_each_requirement_is_violated_by_its_own_defect(self) -> None:
        c = cube()
        cases = {
            R.NO_DEGENERATE_TRIANGLES: mesh(list(c.vertices) + [(0.5, 0, 0)], list(c.faces) + [(0, 8, 1)]),
            R.NO_DUPLICATE_FACES: mesh(c.vertices, list(c.faces) + [c.faces[0]]),
            R.CLOSED_SURFACE: open_cube(),
            R.EDGE_MANIFOLD: mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)], [(0, 1, 2), (0, 1, 3), (0, 1, 4)]),
            R.CONSISTENT_ORIENTATION: mesh(c.vertices, [c.faces[0].flipped()] + list(c.faces[1:])),
            R.POSITIVE_VOLUME: inside_out(cube()),
            R.NO_SELF_CROSSING: merged(cube(), translated(cube(), 0.5, 0.5, 0.5)),
        }
        for requirement, m in cases.items():
            with self.subTest(requirement=requirement.value):
                r = self.check(m, ReadinessProfile.MESH_BOOLEAN_OPERAND)
                self.assertEqual(r.status, ReadinessStatus.NOT_READY)
                self.assertIs(r.get(requirement).status, RequirementStatus.VIOLATED)  # type: ignore[union-attr]
                if requirement is not R.POSITIVE_VOLUME:  # a volume has no count of violating items
                    self.assertGreater(r.get(requirement).count, 0)  # type: ignore[union-attr]

    def test_the_result_profile_has_fewer_requirements_than_the_operand_profile(self) -> None:
        names = {r.requirement for r in self.check(cube(), ReadinessProfile.MESH_BOOLEAN_RESULT).requirements}
        self.assertEqual(names, {R.NO_DUPLICATE_FACES, R.CLOSED_SURFACE, R.EDGE_MANIFOLD, R.CONSISTENT_ORIENTATION, R.POSITIVE_VOLUME, R.NO_SELF_CROSSING})
        operand = {r.requirement for r in self.check(cube(), ReadinessProfile.MESH_BOOLEAN_OPERAND).requirements}
        self.assertEqual(operand - names, {R.NO_DEGENERATE_TRIANGLES})

    def test_touching_contact_does_not_make_a_mesh_not_ready(self) -> None:
        # Two closed solids that touch along a face position: the SDK reports the contact, but does not call it a crossing.
        m = merged(cube(), translated(cube(), 1, 0, 0))
        r = self.check(m, ReadinessProfile.MESH_BOOLEAN_OPERAND)
        self.assertEqual(r.get(R.NO_SELF_CROSSING).status, RequirementStatus.VIOLATED)  # the coplanar faces overlap: this is overlap, not touch
        apart = merged(cube(), translated(cube(), 1.0, 1.0, 1.0))  # share only the corner point (1, 1, 1)
        self.assertEqual(self.check(apart, ReadinessProfile.MESH_BOOLEAN_OPERAND).status, ReadinessStatus.READY)
        self.assertTrue(analyze_integrity(apart).has(C.SELF_INTERSECTION_TOUCHING))

    def test_an_analysis_that_cannot_finish_leaves_the_requirement_unverified(self) -> None:
        r = self.check(icosphere(2), ReadinessProfile.MESH_BOOLEAN_OPERAND, limits=IntegrityLimits(max_faces=10))
        self.assertEqual(r.status, ReadinessStatus.INDETERMINATE)
        result = r.get(R.NO_SELF_CROSSING)
        assert result is not None
        self.assertIs(result.status, RequirementStatus.UNVERIFIED)
        self.assertIs(result.reason, IndeterminateReason.FACE_LIMIT)
        self.assertEqual(r.unverified, (result,))
        self.assertEqual(r.violated, ())

    def test_a_violation_wins_over_an_unverified_requirement(self) -> None:
        r = self.check(inside_out(icosphere(2)), ReadinessProfile.MESH_BOOLEAN_OPERAND, limits=IntegrityLimits(max_faces=10))
        self.assertEqual(r.status, ReadinessStatus.NOT_READY)
        self.assertEqual(len(r.unverified), 1)

    def test_a_crossing_found_before_the_limit_is_still_a_violation(self) -> None:
        m = merged(cube(), translated(cube(), 0.5, 0.5, 0.5))
        stopped_with_a_crossing = 0
        for budget in range(1, 40):
            limits = IntegrityLimits(max_pair_tests=budget)
            analysis = analyze_integrity(m, limits=limits).self_intersection
            assert analysis is not None
            if analysis.is_complete or not analysis.has_crossings_or_overlaps:
                continue
            stopped_with_a_crossing += 1
            r = self.check(m, ReadinessProfile.MESH_BOOLEAN_OPERAND, limits=limits)
            self.assertIs(r.get(R.NO_SELF_CROSSING).status, RequirementStatus.VIOLATED)  # type: ignore[union-attr]
            self.assertEqual(r.status, ReadinessStatus.NOT_READY)
        self.assertGreater(stopped_with_a_crossing, 0)

    def test_the_self_intersection_requirement_can_be_left_out_and_is_then_reported_as_such(self) -> None:
        m = merged(cube(), translated(cube(), 0.5, 0.5, 0.5))
        r = self.check(m, ReadinessProfile.MESH_BOOLEAN_OPERAND, check_self_intersection=False)
        self.assertEqual(r.status, ReadinessStatus.READY)
        self.assertIs(r.get(R.NO_SELF_CROSSING).status, RequirementStatus.NOT_EVALUATED)  # type: ignore[union-attr]

    def test_every_profile_lists_its_requirements_in_the_documented_order(self) -> None:
        for profile, requirements in integrity_module.PROFILE_REQUIREMENTS.items():
            r = self.check(cube(), profile)
            self.assertEqual(tuple(x.requirement for x in r.requirements), tuple(requirements))
            self.assertIs(r.profile, profile)

    def test_the_profile_may_be_given_by_value_and_must_exist(self) -> None:
        self.assertIs(self.check(cube(), "mesh_transform").profile, ReadinessProfile.MESH_TRANSFORM)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            self.check(cube(), "weld_everything")  # type: ignore[arg-type]

    def test_argument_types(self) -> None:
        with self.assertRaises(TypeError):
            check_operation_readiness("mesh", ReadinessProfile.MESH_TRANSFORM)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            self.check(cube(), ReadinessProfile.MESH_BOOLEAN_OPERAND, limits=3)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            self.check(cube(), ReadinessProfile.MESH_BOOLEAN_OPERAND, check_self_intersection="yes")  # type: ignore[arg-type]

    def test_the_report_round_trips(self) -> None:
        r = self.check(open_cube(), ReadinessProfile.MESH_BOOLEAN_OPERAND)
        self.assertEqual(OperationReadinessReport.model_validate_json(r.model_dump_json()), r)


class ScaleIndependenceTests(unittest.TestCase):
    def test_the_findings_do_not_change_when_the_mesh_is_scaled(self) -> None:
        base = merged(icosphere(1), translated(icosphere(1), 0.4, 0.0, 0.0), open_cube())
        want = [(i.code, i.count) for i in analyze_integrity(base).issues]
        for factor in (2.0 ** -500, 2.0 ** -20, 2.0 ** 20, 2.0 ** 500):
            with self.subTest(factor=factor):
                got = [(i.code, i.count) for i in analyze_integrity(scaled(base, factor)).issues]
                self.assertEqual(got, want)

    def test_readiness_does_not_change_when_the_mesh_is_scaled(self) -> None:
        for factor in (1e-150, 1e-6, 1.0, 1e6, 1e150):
            with self.subTest(factor=factor):
                self.assertEqual(check_operation_readiness(scaled(icosphere(2), factor), ReadinessProfile.MESH_BOOLEAN_OPERAND).status, ReadinessStatus.READY)
                self.assertEqual(check_operation_readiness(scaled(open_cube(), factor), ReadinessProfile.MESH_BOOLEAN_OPERAND).status, ReadinessStatus.NOT_READY)
                self.assertEqual(check_operation_readiness(scaled(inside_out(cube()), factor), ReadinessProfile.MESH_BOOLEAN_OPERAND).status, ReadinessStatus.NOT_READY)


if __name__ == "__main__":
    unittest.main()


class OptionalDependencyBoundaryTests(unittest.TestCase):
    """The integrity analysis is pure Python: it must work, and import nothing optional, in the base install."""

    def test_the_analyses_run_without_loading_any_geometry_or_imaging_library(self) -> None:
        script = (
            "import sys\n"
            "from shapein3d.geometry import *\n"
            "from shapein3d.contracts import Vector3D\n"
            "v = [Vector3D(x=x, y=y, z=z) for z in (0, 1) for y in (0, 1) for x in (0, 1)]\n"
            "q = [(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5)]\n"
            "f = []\n"
            "for a, b, c, d in q:\n"
            "    f += [TriangleFace(v0=a, v1=b, v2=c), TriangleFace(v0=a, v1=c, v2=d)]\n"
            "m = Mesh3D(vertices=tuple(v), faces=tuple(f), unit='mm', coordinate_convention='shapein3d_rh_z_up_v1')\n"
            "r = analyze_integrity(m, tolerance=TolerancePolicy(thin_triangle_ratio=0.1, coincident_vertex_ratio=0.01))\n"
            "check_operation_readiness(m, ReadinessProfile.MESH_BOOLEAN_OPERAND)\n"
            "analyze_self_intersections(m)\n"
            "mesh_signed_volume(m)\n"
            "banned = {'numpy', 'scipy', 'trimesh', 'manifold3d', 'PIL', 'networkx', 'OCP', 'cadquery'}\n"
            "loaded = sorted(n for n in sys.modules if n.split('.')[0] in banned)\n"
            "assert not loaded, loaded\n"
            "print('ok', len(r.issues))\n"
        )
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith("ok"), result.stdout)

    def test_no_new_module_imports_an_engine_or_reads_files_or_networks(self) -> None:
        import ast
        from pathlib import Path

        package = Path(integrity_module.__file__).resolve().parent
        for name in ("integrity.py", "intersections.py", "measure.py", "_exact.py"):
            tree = ast.parse((package / name).read_text(encoding="utf-8"))
            imported = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported |= {a.name.split(".")[0] for a in node.names}
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module.split(".")[0])
            with self.subTest(module=name):
                self.assertTrue(imported <= {"math", "enum", "fractions", "types", "typing", "pydantic", "shapein3d"}, imported)
                for forbidden in ("open", "eval", "exec", "compile", "__import__"):
                    called = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
                    self.assertNotIn(forbidden, called)
