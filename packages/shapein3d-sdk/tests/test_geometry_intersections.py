"""Tests of self-intersection analysis (``shapein3d.geometry.intersections``). Pure Python, no geometry library."""

import json
import random
import unittest

import geometry_reference as ref
import legacy_exact
from geometry_samples import cube, icosphere, mesh, tetrahedron, translated
from shapein3d.geometry import (
    AnalysisStatus,
    IndeterminateReason,
    IntegrityLimits,
    Mesh3D,
    SelfIntersectionAnalysis,
    analyze_self_intersections,
)


def run(m: Mesh3D, **limits: int) -> SelfIntersectionAnalysis:
    return analyze_self_intersections(m, limits=IntegrityLimits(**limits) if limits else None)


def counts(a: SelfIntersectionAnalysis) -> tuple[int, int, int]:
    return (a.crossing_count, a.overlapping_count, a.touching_count)


def brute_force(m: Mesh3D) -> tuple[int, int, int]:
    """Classify every pair of faces directly, with no grid, using the frozen M008-T01 predicates.

    Same adjacency rule as the analysis. ``legacy_exact`` is a copy of the predicates as they were before
    the M008-T02 optimizations, so the grid and the optimized predicates are both checked against it.
    """
    pts = [v.to_tuple() for v in m.vertices]
    live = [i for i, f in enumerate(m.faces) if legacy_exact.projection_axis(tuple(pts[k] for k in f.indices)) is not None]  # type: ignore[arg-type]
    tally = {legacy_exact.CROSS: 0, legacy_exact.OVERLAP: 0, legacy_exact.TOUCH: 0}
    for x, i in enumerate(live):
        for j in live[x + 1 :]:
            a, b = m.faces[i].indices, m.faces[j].indices
            shared = [v for v in a if v in b]
            ta = tuple(pts[v] for v in shared + [v for v in a if v not in shared])
            tb = tuple(pts[v] for v in shared + [v for v in b if v not in shared])
            kind = legacy_exact.classify(ta, tb, len(shared))  # type: ignore[arg-type]
            if kind != legacy_exact.NONE:
                tally[kind] += 1
    return (tally[legacy_exact.CROSS], tally[legacy_exact.OVERLAP], tally[legacy_exact.TOUCH])


def flat_grid(n: int) -> Mesh3D:
    vertices = [(x, y, 0) for y in range(n + 1) for x in range(n + 1)]
    faces = []
    for y in range(n):
        for x in range(n):
            a = y * (n + 1) + x
            b, c, d = a + 1, a + n + 1, a + n + 2
            faces += [(a, b, d), (a, d, c)]
    return mesh(vertices, faces)


def soup(m: Mesh3D) -> Mesh3D:
    """The same triangles with every corner a separate vertex (nothing shared)."""
    return mesh([m.vertices[i] for f in m.faces for i in f.indices], [(3 * k, 3 * k + 1, 3 * k + 2) for k in range(m.face_count)])


class CleanMeshTests(unittest.TestCase):
    def test_closed_solids_have_no_findings(self) -> None:
        for name, m in (("cube", cube()), ("tetra", tetrahedron()), ("ico", icosphere(2))):
            with self.subTest(name):
                a = run(m)
                self.assertEqual(a.status, AnalysisStatus.COMPLETE)
                self.assertIsNone(a.reason)
                self.assertEqual(counts(a), (0, 0, 0))
                self.assertTrue(a.is_verified_crossing_free)
                self.assertEqual(a.face_count, m.face_count)

    def test_a_flat_triangulated_sheet_is_clean_although_every_vertex_is_shared_by_coplanar_triangles(self) -> None:
        a = run(flat_grid(6))
        self.assertEqual(counts(a), (0, 0, 0))
        self.assertTrue(a.is_verified_crossing_free)

    def test_an_open_surface_is_not_a_self_intersection(self) -> None:
        open_cube = mesh(cube().vertices, cube().faces[:-2])
        self.assertTrue(run(open_cube).is_verified_crossing_free)

    def test_empty_and_tiny_meshes(self) -> None:
        for m in (mesh([]), mesh([(0, 0, 0)]), mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])):
            a = run(m)
            self.assertEqual(a.status, AnalysisStatus.COMPLETE)
            self.assertEqual(counts(a), (0, 0, 0))

    def test_the_mesh_is_not_changed(self) -> None:
        m = icosphere(1)
        before = m.model_dump_json()
        run(m)
        self.assertEqual(m.model_dump_json(), before)


class FindingTests(unittest.TestCase):
    def test_two_interpenetrating_cubes_cross(self) -> None:
        # Two solids in one mesh: their surfaces pass through each other.
        a, b = cube(), translated(cube(), 0.5, 0.5, 0.5)
        both = mesh(list(a.vertices) + list(b.vertices), list(a.faces) + [tuple(i + 8 for i in f.indices) for f in b.faces])
        result = run(both)
        self.assertEqual(result.status, AnalysisStatus.COMPLETE)
        self.assertGreater(result.crossing_count, 0)
        self.assertTrue(result.has_crossings_or_overlaps)
        self.assertFalse(result.is_verified_crossing_free)
        self.assertEqual(counts(result), brute_force(both))
        for i, j in result.crossing_examples:
            self.assertLess(i, j)
            self.assertLess(i, 12)
            self.assertGreaterEqual(j, 12)

    def test_a_hole_punched_through_a_triangle_is_a_crossing(self) -> None:
        m = mesh(
            [(0, 0, 0), (2, 0, 0), (0, 2, 0), (0.5, 0.5, -1), (0.5, 0.5, 1), (1.5, 0.5, 0)],
            [(0, 1, 2), (3, 4, 5)],
        )
        a = run(m)
        self.assertEqual(counts(a), (1, 0, 0))
        self.assertEqual(a.crossing_examples, ((0, 1),))

    def test_coplanar_overlap(self) -> None:
        m = mesh([(0, 0, 0), (2, 0, 0), (0, 2, 0), (0.5, 0.5, 0), (3, 0.5, 0), (0.5, 3, 0)], [(0, 1, 2), (3, 4, 5)])
        self.assertEqual(counts(run(m)), (0, 1, 0))

    def test_touching_is_reported_but_is_not_a_crossing(self) -> None:
        m = mesh([(0, 0, 0), (2, 0, 0), (0, 2, 0), (0.5, 0.5, 0), (0.5, 0.5, 1), (1, 1, 1)], [(0, 1, 2), (3, 4, 5)])
        a = run(m)
        self.assertEqual(counts(a), (0, 0, 1))
        self.assertTrue(a.is_verified_crossing_free)  # contact without passing through
        self.assertEqual(a.touching_examples, ((0, 1),))

    def test_faces_that_touch_in_a_point_or_an_edge_do_not_cross(self) -> None:
        for third in ((1, -1, 1), (3, 3, 0), (0.5, 0.5, 5)):
            m = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 0, 0), (2, 0, 0), third], [(0, 1, 2), (3, 4, 5)])
            with self.subTest(third=third):
                a = run(m)
                self.assertEqual(a.crossing_count, 0)

    def test_an_unwelded_cube_reports_its_coincident_corners_as_contact(self) -> None:
        # Documented: adjacency is by vertex index, so triangles with separate (equal) vertices touch.
        a = run(soup(cube()))
        self.assertEqual(a.crossing_count, 0)
        self.assertGreater(a.touching_count, 0)
        self.assertEqual(counts(a), brute_force(soup(cube())))

    def test_two_cubes_sharing_a_face_by_position_overlap_in_the_shared_face(self) -> None:
        a, b = cube(), translated(cube(), 1, 0, 0)
        both = mesh(list(a.vertices) + list(b.vertices), list(a.faces) + [tuple(i + 8 for i in f.indices) for f in b.faces])
        result = run(both)
        self.assertEqual(result.crossing_count, 0)
        self.assertGreater(result.overlapping_count, 0)  # the two triangulations of the shared square overlap

    def test_example_lists_are_sorted_and_capped(self) -> None:
        a = run(soup(icosphere(1)))
        self.assertGreater(a.touching_count, 10)
        self.assertEqual(len(a.touching_examples), 10)
        self.assertEqual(list(a.touching_examples), sorted(a.touching_examples))


class AdjacencyRuleTests(unittest.TestCase):
    def test_a_fold_back_of_two_faces_sharing_an_edge_overlaps(self) -> None:
        m = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0.5, 1, 0)], [(0, 1, 2), (0, 1, 3)])
        self.assertEqual(counts(run(m)), (0, 1, 0))

    def test_a_crease_and_a_flat_continuation_are_fine(self) -> None:
        crease = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)], [(0, 1, 2), (1, 0, 3)])
        flat = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0)], [(0, 1, 2), (1, 0, 3)])
        self.assertEqual(counts(run(crease)), (0, 0, 0))
        self.assertEqual(counts(run(flat)), (0, 0, 0))

    def test_a_duplicate_face_overlaps_and_so_does_a_reversed_one(self) -> None:
        base = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
        self.assertEqual(counts(run(mesh(base, [(0, 1, 2), (0, 1, 2)]))), (0, 1, 0))
        self.assertEqual(counts(run(mesh(base, [(0, 1, 2), (0, 2, 1)]))), (0, 1, 0))

    def test_faces_sharing_one_vertex_are_clean_unless_they_meet_again(self) -> None:
        fan = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)], [(0, 1, 2), (0, 3, 4)])
        poke = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0.25, 0.25, -1), (0.25, 0.25, 1)], [(0, 1, 2), (0, 3, 4)])
        self.assertEqual(counts(run(fan)), (0, 0, 0))
        self.assertEqual(counts(run(poke)), (1, 0, 0))

    def test_a_pinched_vertex_alone_is_not_a_self_intersection(self) -> None:
        # Two tetrahedra that share exactly one vertex.
        t = tetrahedron()
        remap = {0: 0, 1: 4, 2: 5, 3: 6}
        faces = list(t.faces) + [tuple(remap[i] for i in f.flipped().indices) for f in t.faces]
        pinched = mesh(list(t.vertices) + [(-1, 0, 0), (0, -1, 0), (0, 0, -1)], faces)
        a = run(pinched)
        self.assertEqual(counts(a), (0, 0, 0))
        self.assertEqual(a.touching_count, 0)

    def test_degenerate_faces_are_skipped_and_counted(self) -> None:
        m = mesh([(0, 0, 0), (1, 0, 0), (2, 0, 0), (0, 1, 0)], [(0, 1, 2), (0, 1, 3), (0, 2, 1)])
        a = run(m)
        self.assertEqual(a.skipped_degenerate_face_count, 2)  # (0,1,2) and (0,2,1) are collinear
        self.assertEqual(counts(a), (0, 0, 0))
        self.assertEqual(a.status, AnalysisStatus.COMPLETE)


class SpatialIndexTests(unittest.TestCase):
    """The grid must find exactly what an all-pairs search finds."""

    def random_mesh(self, rng: random.Random, faces: int, spread: int, with_giants: bool) -> Mesh3D:
        vertices = [(rng.randint(-spread, spread), rng.randint(-spread, spread), rng.randint(-spread, spread)) for _ in range(faces + 4)]
        if with_giants:
            vertices += [(rng.choice([-60, 60]), rng.choice([-60, 60]), rng.randint(-3, 3)) for _ in range(6)]
        triples = []
        while len(triples) < faces:
            t = tuple(rng.sample(range(len(vertices)), 3))
            triples.append(t)
        return mesh(vertices, triples)

    def test_grid_equals_brute_force_on_random_meshes(self) -> None:
        rng = random.Random(1234)
        for n in range(30):
            m = self.random_mesh(rng, faces=rng.randint(8, 40), spread=rng.choice([2, 3, 5]), with_giants=n % 3 == 0)
            with self.subTest(n=n):
                self.assertEqual(counts(run(m)), brute_force(m))

    def test_giant_triangles_are_compared_with_every_face(self) -> None:
        vertices = [(-100, -100, 0), (100, -100, 0), (0, 100, 0)] + [(x + 0.2, y + 0.2, -1) for x in range(0, 4) for y in range(0, 4)]
        vertices += [(x + 0.2, y + 0.2, 1) for x in range(0, 4) for y in range(0, 4)]
        vertices += [(x + 0.7, y + 0.2, 1) for x in range(0, 4) for y in range(0, 4)]
        faces = [(0, 1, 2)] + [(3 + k, 19 + k, 35 + k) for k in range(16)]  # 16 thin triangles that pierce the big one
        m = mesh(vertices, faces)
        a = run(m)
        self.assertEqual(a.crossing_count, 16)
        self.assertEqual(counts(a), brute_force(m))

    def test_independent_existence_check_for_unshared_pairs(self) -> None:
        rng = random.Random(77)
        m = self.random_mesh(rng, faces=25, spread=2, with_giants=False)
        pts = [v.to_tuple() for v in m.vertices]
        expected = 0
        for i in range(m.face_count):
            for j in range(i + 1, m.face_count):
                a, b = m.faces[i].indices, m.faces[j].indices
                if set(a) & set(b):
                    continue
                ta, tb = tuple(pts[k] for k in a), tuple(pts[k] for k in b)
                if not (ref.is_flat(ta) or ref.is_flat(tb)) and ref.meet(ta, tb):
                    expected += 1
        a = run(m)
        self.assertGreaterEqual(sum(counts(a)), expected)  # shared-index pairs may add more, never fewer
        self.assertEqual(counts(a), brute_force(m))

    def test_results_are_the_same_on_every_run(self) -> None:
        rng = random.Random(5)
        m = self.random_mesh(rng, faces=60, spread=3, with_giants=True)
        runs = {run(m).model_dump_json() for _ in range(3)}
        self.assertEqual(len(runs), 1)

    def test_scaling_by_powers_of_two_keeps_every_count(self) -> None:
        rng = random.Random(21)
        for n in range(6):
            m = self.random_mesh(rng, faces=30, spread=3, with_giants=n % 2 == 0)
            want = counts(run(m))
            for factor in (2.0 ** -800, 2.0 ** 800, 2.0 ** -3):
                scaled = mesh([tuple(c * factor for c in v.to_tuple()) for v in m.vertices], [f.indices for f in m.faces])
                self.assertEqual(counts(run(scaled)), want, factor)

    def test_a_tiny_and_a_huge_mesh_are_analysed_like_the_unit_one(self) -> None:
        for scale in (1e-150, 1e-6, 1.0, 1e6, 1e150):
            clean = mesh([tuple(c * scale for c in v.to_tuple()) for v in icosphere(1).vertices], [f.indices for f in icosphere(1).faces])
            with self.subTest(scale=scale, mesh="sphere"):
                self.assertTrue(run(clean).is_verified_crossing_free)
            two = mesh(
                [(0, 0, 0), (2 * scale, 0, 0), (0, 2 * scale, 0), (0.5 * scale, 0.5 * scale, -scale), (0.5 * scale, 0.5 * scale, scale), (1.5 * scale, 0.5 * scale, 0)],
                [(0, 1, 2), (3, 4, 5)],
            )
            with self.subTest(scale=scale, mesh="crossing"):
                self.assertEqual(counts(run(two)), (1, 0, 0))


class LimitTests(unittest.TestCase):
    def test_more_faces_than_the_limit_is_indeterminate_and_never_clean(self) -> None:
        a = run(cube(), max_faces=11)
        self.assertEqual(a.status, AnalysisStatus.INDETERMINATE)
        self.assertEqual(a.reason, IndeterminateReason.FACE_LIMIT)
        self.assertFalse(a.is_complete)
        self.assertFalse(a.is_verified_crossing_free)
        self.assertEqual(a.candidate_pair_count, 0)
        self.assertEqual(run(cube(), max_faces=12).status, AnalysisStatus.COMPLETE)

    def test_the_pair_budget_stops_the_work(self) -> None:
        a = run(icosphere(2), max_pair_tests=50)
        self.assertEqual((a.status, a.reason), (AnalysisStatus.INDETERMINATE, IndeterminateReason.WORK_BUDGET))
        self.assertEqual(a.candidate_pair_count, 51)  # the test that exceeds the budget is counted, then it stops
        self.assertFalse(a.is_verified_crossing_free)
        full = run(icosphere(2))
        self.assertGreater(full.candidate_pair_count, 50)

    def test_the_bounding_box_budget_stops_the_work(self) -> None:
        a = run(icosphere(2), max_bbox_checks=100)
        self.assertEqual((a.status, a.reason), (AnalysisStatus.INDETERMINATE, IndeterminateReason.WORK_BUDGET))

    def test_the_grid_budget_bounds_memory(self) -> None:
        a = run(icosphere(2), max_grid_entries=10)
        self.assertEqual((a.status, a.reason), (AnalysisStatus.INDETERMINATE, IndeterminateReason.MEMORY_BUDGET))

    def test_coordinates_beyond_what_the_grid_can_index_are_indeterminate(self) -> None:
        big = 1.7e308
        m = mesh([(-big, -big, 0), (big, -big, 0), (0, big, 0), (0, 0, -1), (1, 0, 1), (0, 1, 1)], [(0, 1, 2), (3, 4, 5)])
        a = run(m)
        self.assertEqual((a.status, a.reason), (AnalysisStatus.INDETERMINATE, IndeterminateReason.NUMERIC_RANGE))

    def test_defaults_and_validation(self) -> None:
        limits = IntegrityLimits()
        self.assertEqual(
            (limits.max_faces, limits.max_pair_tests, limits.max_bbox_checks, limits.max_grid_entries, limits.max_vertex_checks),
            (100_000, 500_000, 30_000_000, 2_000_000, 10_000_000),
        )
        for field in ("max_faces", "max_pair_tests", "max_bbox_checks", "max_grid_entries", "max_vertex_checks"):
            for bad in (0, -1, 1.5, True, "3"):
                with self.subTest(field=field, bad=bad), self.assertRaises(Exception):
                    IntegrityLimits(**{field: bad})

    def test_argument_types(self) -> None:
        with self.assertRaises(TypeError):
            analyze_self_intersections("not a mesh")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            analyze_self_intersections(cube(), limits={"max_faces": 3})  # type: ignore[arg-type]


class ModelTests(unittest.TestCase):
    def test_the_analysis_serializes_and_round_trips(self) -> None:
        a = run(soup(tetrahedron()))
        data = json.loads(a.model_dump_json())
        self.assertEqual(
            list(data),
            ["status", "reason", "face_count", "skipped_degenerate_face_count", "candidate_pair_count", "crossing_count",
             "overlapping_count", "touching_count", "crossing_examples", "overlapping_examples", "touching_examples"],
        )
        self.assertEqual(SelfIntersectionAnalysis.model_validate_json(a.model_dump_json()), a)


if __name__ == "__main__":
    unittest.main()
