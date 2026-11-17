"""Tests of the M008-T02 optimizations: they must give the same answers as M008-T01, with less work.

Correctness first. The optimized triangle classification is compared with a frozen copy of the M008-T01
implementation (``legacy_exact``) and with an independent rational reference (``geometry_reference``), and the
spatial filtering is compared with an exhaustive search over every pair of faces. Then the *work* is checked,
by counts and not by clocks: how many pairs are tested, how often the exact arithmetic is needed, how many
grid entries are stored, and how the budgets behave. Wall-clock timings live in ``benchmarks/`` and are
deliberately not asserted here. Pure Python, seeded, no geometry library.
"""

import argparse
import hashlib
import importlib.util
import math
import random
import tracemalloc
import unittest
from pathlib import Path
from fractions import Fraction
from unittest import mock

import geometry_reference as ref
import legacy_exact
from geometry_samples import cube, icosphere, mesh, translated
from shapein3d.geometry import (
    AnalysisStatus,
    IndeterminateReason,
    IntegrityLimits,
    Mesh3D,
    analyze_self_intersections,
    mesh_signed_volume,
    mesh_volume_sign,
)
from shapein3d.geometry import _exact as ex
from shapein3d.geometry import intersections as intersections_module
from shapein3d.geometry.intersections import _Run


def counts(a):  # type: ignore[no-untyped-def]
    return (a.crossing_count, a.overlapping_count, a.touching_count)


def legacy_brute_force(m: Mesh3D) -> tuple[tuple[int, int, int], set[tuple[int, int]]]:
    """Every pair of live faces, classified by the frozen M008-T01 code. Returns the counts and the flagged pairs."""
    pts = [v.to_tuple() for v in m.vertices]
    live = [i for i, f in enumerate(m.faces) if legacy_exact.projection_axis(tuple(pts[k] for k in f.indices)) is not None]  # type: ignore[arg-type]
    tally = {legacy_exact.CROSS: 0, legacy_exact.OVERLAP: 0, legacy_exact.TOUCH: 0}
    flagged = set()
    for x, i in enumerate(live):
        for j in live[x + 1 :]:
            a, b = m.faces[i].indices, m.faces[j].indices
            shared = [v for v in a if v in b]
            ta = tuple(pts[v] for v in shared + [v for v in a if v not in shared])
            tb = tuple(pts[v] for v in shared + [v for v in b if v not in shared])
            kind = legacy_exact.classify(ta, tb, len(shared))  # type: ignore[arg-type]
            if kind != legacy_exact.NONE:
                tally[kind] += 1
                flagged.add((i, j))
    return (tally[legacy_exact.CROSS], tally[legacy_exact.OVERLAP], tally[legacy_exact.TOUCH]), flagged


def overlapping_box_pairs(m: Mesh3D) -> set[tuple[int, int]]:
    """All pairs of live faces whose closed bounding boxes meet: the pairs a correct broad phase must produce."""
    pts = [v.to_tuple() for v in m.vertices]
    boxes = {}
    for i, f in enumerate(m.faces):
        tri = tuple(pts[k] for k in f.indices)
        if ex.projection_axis(tri) is None:  # type: ignore[arg-type]
            continue
        boxes[i] = (tuple(min(p[k] for p in tri) for k in range(3)), tuple(max(p[k] for p in tri) for k in range(3)))
    keys = sorted(boxes)
    found = set()
    for x, i in enumerate(keys):
        for j in keys[x + 1 :]:
            (lo1, hi1), (lo2, hi2) = boxes[i], boxes[j]
            if all(lo1[k] <= hi2[k] and lo2[k] <= hi1[k] for k in range(3)):
                found.add((i, j))
    return found


def random_mesh(rng: random.Random, faces: int, spread: int, giants: bool = False, planar: float = 0.0) -> Mesh3D:
    def z() -> int:
        return 0 if rng.random() < planar else rng.randint(-spread, spread)

    vertices = [(rng.randint(-spread, spread), rng.randint(-spread, spread), z()) for _ in range(faces + 4)]
    if giants:
        vertices += [(rng.choice([-80, 80]), rng.choice([-80, 80]), rng.randint(-3, 3)) for _ in range(6)]
    return mesh(vertices, [tuple(rng.sample(range(len(vertices)), 3)) for _ in range(faces)])


def soup(m: Mesh3D) -> Mesh3D:
    return mesh([m.vertices[i] for f in m.faces for i in f.indices], [(3 * k, 3 * k + 1, 3 * k + 2) for k in range(m.face_count)])


def flat_grid(n: int) -> Mesh3D:
    vertices = [(x, y, 0) for y in range(n + 1) for x in range(n + 1)]
    faces = []
    for y in range(n):
        for x in range(n):
            a = y * (n + 1) + x
            faces += [(a, a + 1, a + n + 2), (a, a + n + 2, a + n + 1)]
    return mesh(vertices, faces)


class ClassificationEquivalenceTests(unittest.TestCase):
    """The optimized ``classify`` must agree with the M008-T01 ``classify`` on every kind of pair."""

    def pair(self, rng: random.Random, shared: int, planar: float, scale: float = 1.0, fraction: int = 1):  # type: ignore[no-untyped-def]
        def point():  # type: ignore[no-untyped-def]
            z = 0 if rng.random() < planar else rng.randint(-2, 2)
            return (rng.randint(-2, 2) * scale / fraction, rng.randint(-2, 2) * scale / fraction, z * scale / fraction)

        while True:
            common = [point() for _ in range(shared)]
            ta = tuple(common + [point() for _ in range(3 - shared)])
            other = common[::-1] if rng.random() < 0.5 else common
            tb = tuple(other + [point() for _ in range(3 - shared)])
            if not (ref.is_flat(ta) or ref.is_flat(tb)):
                return ta, tb

    def test_every_sharing_pattern_agrees_with_the_milestone_8_code(self) -> None:
        rng = random.Random(8201)
        seen: dict[tuple[int, int], int] = {}
        for shared in (0, 1, 2):
            for planar in (0.0, 0.5, 0.9):
                for _ in range(1200):
                    ta, tb = self.pair(rng, shared, planar)
                    want = legacy_exact.classify(ta, tb, shared)
                    with self.subTest(shared=shared, a=ta, b=tb):
                        self.assertEqual(ex.classify(ta, tb, shared), want)
                        axis = ex.projection_axis(ta)
                        self.assertEqual(ex.classify(ta, tb, shared, axis), want)  # a precomputed axis changes nothing
                    seen[(shared, want)] = seen.get((shared, want), 0) + 1
        for shared in (0, 1):
            for kind in (ex.NONE, ex.TOUCH, ex.OVERLAP):
                self.assertGreater(seen.get((shared, kind), 0), 20, (shared, kind))
        for kind in (ex.NONE, ex.OVERLAP):  # faces sharing an edge either fold neatly or overlap; they cannot merely touch
            self.assertGreater(seen.get((2, kind), 0), 20, (2, kind))
        self.assertEqual(seen.get((2, ex.TOUCH), 0) + seen.get((2, ex.CROSS), 0), 0)
        self.assertGreater(seen.get((0, ex.CROSS), 0), 50)
        self.assertGreater(seen.get((1, ex.CROSS), 0), 20)

    def test_agreement_holds_with_the_filters_off(self) -> None:
        rng = random.Random(8202)
        for shared in (0, 1, 2):
            for _ in range(500):
                ta, tb = self.pair(rng, shared, 0.6)
                want = legacy_exact.classify(ta, tb, shared)
                with mock.patch.object(ex, "FILTERS_ENABLED", False):
                    self.assertEqual(ex.classify(ta, tb, shared), want)

    def test_agreement_across_scales_and_fractions(self) -> None:
        rng = random.Random(8203)
        for scale, fraction in ((2.0**-600, 1), (2.0**500, 1), (1.0, 8), (1e-3, 3), (7.0, 5)):
            for shared in (0, 1, 2):
                for _ in range(150):
                    ta, tb = self.pair(rng, shared, 0.5, scale, fraction)
                    with self.subTest(scale=scale, fraction=fraction, shared=shared):
                        self.assertEqual(ex.classify(ta, tb, shared), legacy_exact.classify(ta, tb, shared))

    def test_agreement_on_generic_non_integer_triangles(self) -> None:
        rng = random.Random(8204)
        for shared in (0, 1, 2):
            for _ in range(800):
                common = [tuple(rng.uniform(-1, 1) for _ in range(3)) for _ in range(shared)]
                ta = tuple(common + [tuple(rng.uniform(-1, 1) for _ in range(3)) for _ in range(3 - shared)])
                tb = tuple(common + [tuple(rng.uniform(-1, 1) for _ in range(3)) for _ in range(3 - shared)])
                self.assertEqual(ex.classify(ta, tb, shared), legacy_exact.classify(ta, tb, shared))

    def test_the_integer_crossing_test_agrees_with_the_removability_oracle(self) -> None:
        rng = random.Random(8205)
        eps = Fraction(1, 10**6)
        crossings = 0
        for _ in range(2500):
            ta, tb = self.pair(rng, 0, 0.0)
            if ex.classify(ta, tb, 0) == ex.CROSS:
                crossings += 1
                self.assertFalse(ref.contact_is_removable(ta, tb, eps))
        self.assertGreater(crossings, 100)

    def test_coincident_points_still_decide_to_zero_without_the_old_shortcut(self) -> None:
        a, b, c = (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
        for corner in (a, b, c):
            self.assertEqual(ex.side(a, b, c, corner), 0)

    def test_the_axis_aligned_shortcut_is_exactly_the_determinant(self) -> None:
        rng = random.Random(8206)
        for _ in range(2000):
            shared_axis = rng.randrange(3)
            level = rng.choice([0.0, 0.1, -3.5, 2.0**-30])
            pts = []
            for _ in range(4):
                p = [rng.choice([rng.randint(-3, 3) / 7, rng.uniform(-2, 2)]) for _ in range(3)]
                p[shared_axis] = level
                pts.append(tuple(p))
            self.assertEqual(ex._exact_side(*pts), ex_reference_side(*pts))
            self.assertEqual(ex.side(*pts), ex_reference_side(*pts))
        for _ in range(2000):
            axis = rng.randrange(2)
            pts2 = []
            for _ in range(3):
                p2 = [rng.choice([rng.randint(-3, 3) / 7, rng.uniform(-2, 2)]) for _ in range(2)]
                p2[axis] = 0.3
                pts2.append(tuple(p2))
            self.assertEqual(ex.orient2d(*pts2), ex_reference_orient(*pts2))


def ex_reference_side(a, b, c, p):  # type: ignore[no-untyped-def]
    """The determinant with fractions, written independently of the module under test."""
    A, B, C, P = (tuple(Fraction(v) for v in q) for q in (a, b, c, p))
    u = [B[k] - A[k] for k in range(3)]
    v = [C[k] - A[k] for k in range(3)]
    w = [P[k] - A[k] for k in range(3)]
    det = u[0] * (v[1] * w[2] - v[2] * w[1]) + u[1] * (v[2] * w[0] - v[0] * w[2]) + u[2] * (v[0] * w[1] - v[1] * w[0])
    return (det > 0) - (det < 0)


def ex_reference_orient(a, b, c):  # type: ignore[no-untyped-def]
    A, B, C = (tuple(Fraction(v) for v in q) for q in (a, b, c))
    det = (B[0] - A[0]) * (C[1] - A[1]) - (B[1] - A[1]) * (C[0] - A[0])
    return (det > 0) - (det < 0)


class SpatialFilteringTests(unittest.TestCase):
    """The grid must test every pair the exhaustive search needs, and each of them once."""

    def recorded_pairs(self, m: Mesh3D, limits: IntegrityLimits | None = None):  # type: ignore[no-untyped-def]
        seen: list[tuple[int, int]] = []
        original = _Run.test

        def record(run, first, second):  # type: ignore[no-untyped-def]
            seen.append((first, second))
            return original(run, first, second)

        with mock.patch.object(_Run, "test", record):
            analysis = analyze_self_intersections(m, limits=limits)
        return analysis, seen

    def check(self, m: Mesh3D) -> None:
        analysis, seen = self.recorded_pairs(m)
        self.assertEqual(analysis.status, AnalysisStatus.COMPLETE)
        self.assertEqual(len(seen), len(set(seen)), "a pair was tested twice")
        self.assertTrue(all(i < j for i, j in seen))
        self.assertEqual(set(seen), overlapping_box_pairs(m), "the broad phase must produce exactly the overlapping pairs")
        self.assertEqual(analysis.candidate_pair_count, len(seen))
        want, flagged = legacy_brute_force(m)
        self.assertEqual(counts(analysis), want)
        self.assertTrue(flagged <= set(seen), "an intersecting pair was never tested")

    def test_random_meshes_of_every_kind(self) -> None:
        rng = random.Random(8300)
        for n in range(36):
            m = random_mesh(rng, rng.randint(10, 60), rng.choice([2, 3, 6, 12]), giants=n % 3 == 0, planar=rng.choice([0.0, 0.5, 0.9]))
            with self.subTest(n=n):
                self.check(m)

    def test_unwelded_soups_duplicates_and_degenerate_faces(self) -> None:
        self.check(soup(cube()))
        self.check(soup(icosphere(1)))
        base = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0), (2, 0, 0), (3, 0, 0)]
        self.check(mesh(base, [(0, 1, 2), (0, 1, 2), (0, 2, 1), (1, 3, 2), (1, 4, 5), (0, 4, 5), (1, 4, 3)]))  # duplicates, reversed, collinear, overlaps

    def test_large_triangles_among_small_ones(self) -> None:
        vertices = [(-100, -100, 0), (100, -100, 0), (0, 100, 0)] + [(x + 0.2, y + 0.2, z) for z in (-1, 1) for x in range(4) for y in range(4)]
        faces = [(0, 1, 2)] + [(3 + k, 19 + k, 3 + (k + 1) % 16) for k in range(16)]
        self.check(mesh(vertices, faces))

    def test_uneven_spatial_distribution(self) -> None:
        near = [icosphere(1)]
        parts = [translated(icosphere(1), 2.5 * k, 0.0, 0.0) for k in range(5)] + [translated(icosphere(1), 1e5 * (k + 1), -3e4 * k, 7e3) for k in range(4)]
        vertices, faces, offset = [], [], 0
        for part in parts + near:
            vertices += [v.to_tuple() for v in part.vertices]
            faces += [tuple(i + offset for i in f.indices) for f in part.faces]
            offset += part.vertex_count
        self.check(mesh(vertices, faces))

    def test_dense_overlapping_boxes_that_never_touch(self) -> None:
        shells = [mesh([tuple(c * (1 + 0.5 * k) for c in v.to_tuple()) for v in icosphere(1).vertices], [f.indices for f in icosphere(1).faces]) for k in range(5)]
        vertices, faces, offset = [], [], 0
        for part in shells:
            vertices += [v.to_tuple() for v in part.vertices]
            faces += [tuple(i + offset for i in f.indices) for f in part.faces]
            offset += part.vertex_count
        m = mesh(vertices, faces)
        analysis, seen = self.recorded_pairs(m)
        self.assertEqual(counts(analysis), (0, 0, 0))
        self.assertTrue(analysis.is_verified_crossing_free)
        self.assertEqual(set(seen), overlapping_box_pairs(m))
        self.assertGreater(len(seen), 5 * 80 * 3)  # the boxes of different shells do overlap: the test is not vacuous

    def test_nearly_coincident_geometry(self) -> None:
        tiny = math.ulp(1.0)
        pts = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, tiny), (1, 0, tiny), (0, 1, tiny), (0.5, 0.5, -tiny), (0.5, 0.5, tiny), (2, 2, 2)]
        self.check(mesh(pts, [(0, 1, 2), (3, 4, 5), (6, 1, 0), (7, 2, 0), (6, 7, 8)]))

    def test_scaling_by_a_power_of_two_changes_nothing(self) -> None:
        rng = random.Random(8301)
        for n in range(8):
            m = random_mesh(rng, 40, 4, giants=n % 2 == 0, planar=0.5)
            want = counts(analyze_self_intersections(m))
            for factor in (2.0**-700, 2.0**700):
                scaled = mesh([tuple(c * factor for c in v.to_tuple()) for v in m.vertices], [f.indices for f in m.faces])
                self.assertEqual(counts(analyze_self_intersections(scaled)), want)

    def test_results_and_orderings_are_deterministic(self) -> None:
        rng = random.Random(8302)
        m = random_mesh(rng, 80, 4, giants=True, planar=0.5)
        outputs = {analyze_self_intersections(m).model_dump_json() for _ in range(3)}
        self.assertEqual(len(outputs), 1)
        analysis = analyze_self_intersections(m)
        for pairs in (analysis.crossing_examples, analysis.overlapping_examples, analysis.touching_examples):
            self.assertEqual(list(pairs), sorted(pairs))
            self.assertLessEqual(len(pairs), 10)


class WorkAccountingTests(unittest.TestCase):
    """Every counted unit of work is limited exactly, and an incomplete analysis is never a clean one."""

    def run_counters(self, m: Mesh3D, **limits: int) -> _Run:
        run = _Run(m, IntegrityLimits(**limits) if limits else IntegrityLimits())
        run.execute()
        return run

    def meshes(self) -> list[Mesh3D]:
        rng = random.Random(8400)
        return [icosphere(2), flat_grid(8), random_mesh(rng, 50, 3, giants=True, planar=0.5), soup(cube())]

    def test_each_budget_is_exact_at_its_boundary(self) -> None:
        for m in self.meshes():
            run = self.run_counters(m)
            with self.subTest(faces=m.face_count):
                for name, used in (("max_pair_tests", run.pair_tests), ("max_bbox_checks", run.bbox_checks), ("max_grid_entries", run.grid_entries)):
                    if used < 2:
                        continue
                    exact = intersections_module._Run(m, IntegrityLimits(**{name: used}))
                    exact_result = exact.execute()
                    self.assertEqual(exact_result.status, AnalysisStatus.COMPLETE, (name, used))
                    short = intersections_module._Run(m, IntegrityLimits(**{name: used - 1})).execute()
                    self.assertEqual(short.status, AnalysisStatus.INDETERMINATE, (name, used))
                    self.assertFalse(short.is_verified_crossing_free)
                    self.assertEqual(short.reason, IndeterminateReason.MEMORY_BUDGET if name == "max_grid_entries" else IndeterminateReason.WORK_BUDGET)

    def test_the_counters_report_what_was_done(self) -> None:
        for m in self.meshes():
            run = self.run_counters(m)
            analysis = run.result(None)
            self.assertEqual(run.pair_tests, analysis.candidate_pair_count)
            self.assertGreaterEqual(run.bbox_checks, run.pair_tests)  # every tested pair was first looked at
            self.assertGreaterEqual(run.grid_entries, 0)

    def test_an_analysis_that_stops_early_only_reports_a_subset_and_never_a_clean_result(self) -> None:
        rng = random.Random(8401)
        crossing = mesh(list(cube().vertices) + list(translated(cube(), 0.5, 0.5, 0.5).vertices), [f.indices for f in cube().faces] + [tuple(i + 8 for i in f.indices) for f in cube().faces])
        for m in (crossing, random_mesh(rng, 60, 3, giants=True, planar=0.3), icosphere(2)):
            full = analyze_self_intersections(m)
            self.assertEqual(full.status, AnalysisStatus.COMPLETE)
            for _ in range(40):
                limits = IntegrityLimits(
                    max_faces=rng.choice([m.face_count, m.face_count + 5, max(1, m.face_count - 1)]),
                    max_pair_tests=rng.randint(1, max(2, full.candidate_pair_count + 2)),
                    max_bbox_checks=rng.randint(1, 400),
                    max_grid_entries=rng.randint(1, 400),
                )
                partial = analyze_self_intersections(m, limits=limits)
                if partial.status == AnalysisStatus.COMPLETE:
                    self.assertEqual(partial.model_dump(), full.model_dump())
                else:
                    self.assertIsNotNone(partial.reason)
                    self.assertFalse(partial.is_verified_crossing_free)
                    for part, whole in zip(counts(partial), counts(full), strict=True):
                        self.assertLessEqual(part, whole)  # lower bounds
                    self.assertLessEqual(partial.candidate_pair_count, full.candidate_pair_count)

    def test_a_single_crowded_cell_is_charged_in_full_before_it_is_searched(self) -> None:
        # Many faces in one cell would cost quadratic time. The budget has to see that cost, not just the
        # pairs that survive the box test.
        rng = random.Random(8402)
        crowd = mesh(
            [(rng.random(), rng.random(), rng.random()) for _ in range(300)],
            [tuple(rng.sample(range(300), 3)) for _ in range(100)],
        )
        small = analyze_self_intersections(crowd, limits=IntegrityLimits(max_bbox_checks=500))
        self.assertEqual((small.status, small.reason), (AnalysisStatus.INDETERMINATE, IndeterminateReason.WORK_BUDGET))
        self.assertEqual(small.candidate_pair_count, 0)  # it stopped before any exact test: the cell was refused up front

    def test_memory_use_is_bounded_by_the_grid_and_not_by_the_candidate_pairs(self) -> None:
        m = icosphere(4)  # 5120 faces, about 40,000 candidate pairs
        tracemalloc.start()
        try:
            analysis = analyze_self_intersections(m)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(analysis.status, AnalysisStatus.COMPLETE)
        self.assertGreater(analysis.candidate_pair_count, 30_000)
        # A list of 40,000 candidate pairs would cost more than 4 MiB by itself; the whole analysis must stay well below.
        self.assertLess(peak, 12 * 2**20, peak)


class WorkRegressionTests(unittest.TestCase):
    """Counts of algorithmic work that must not creep back up. Counts are exact and machine independent."""

    def count_calls(self, m: Mesh3D) -> dict[str, int]:
        counts_ = {"classify": 0, "side": 0, "exact_side": 0, "integers": 0, "orient2d": 0}
        originals = {name: getattr(ex, name) for name in ("classify", "side", "_exact_side", "_integers", "orient2d")}
        keys = {"classify": "classify", "side": "side", "_exact_side": "exact_side", "_integers": "integers", "orient2d": "orient2d"}

        def wrap(name):  # type: ignore[no-untyped-def]
            def inner(*args, **kwargs):  # type: ignore[no-untyped-def]
                counts_[keys[name]] += 1
                return originals[name](*args, **kwargs)

            return inner

        with mock.patch.multiple(ex, **{name: wrap(name) for name in originals}):
            analysis = analyze_self_intersections(m)
        counts_["pairs"] = analysis.candidate_pair_count
        return counts_

    def test_a_curved_closed_mesh_needs_few_predicates_and_almost_no_exact_arithmetic(self) -> None:
        c = self.count_calls(icosphere(3))
        self.assertEqual(c["classify"], c["pairs"])
        self.assertLessEqual(c["side"], 3 * c["pairs"])  # M008-T01 needed about 8.4 per pair
        self.assertLessEqual(c["exact_side"], 0.05 * c["side"])

    def test_an_axis_aligned_flat_mesh_needs_big_integers_only_for_diagonal_collinearity(self) -> None:
        c = self.count_calls(flat_grid(30))
        self.assertEqual(c["classify"], c["pairs"])
        # Four points that share a coordinate are coplanar without any arithmetic, so the plane tests never
        # convert to integers; only the occasional collinear diagonal in the plane does. M008-T01 converted for
        # every plane test and for most of the 25 planar orientation tests per pair.
        self.assertLessEqual(c["integers"], 0.3 * c["pairs"])
        self.assertLessEqual(c["orient2d"], 9 * c["pairs"])

    def test_pairs_that_cannot_touch_are_rejected_after_two_plane_tests(self) -> None:
        # Two triangles that share a vertex and lie strictly on one side of each other's plane.
        ta = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.1), (0.0, 1.0, 0.2))
        tb = ((0.0, 0.0, 0.0), (-1.0, 0.1, 0.5), (0.2, -1.0, 0.7))
        calls = []
        original = ex.side
        with mock.patch.object(ex, "side", lambda *a: calls.append(a) or original(*a)):
            self.assertEqual(ex.classify(ta, tb, 1), ex.NONE)
        self.assertLessEqual(len(calls), 2)

    def test_grid_entries_stay_proportional_to_the_faces(self) -> None:
        for m in (icosphere(3), flat_grid(30)):
            run = _Run(m, IntegrityLimits())
            run.execute()
            self.assertLessEqual(run.grid_entries, 8 * m.face_count)
            self.assertGreaterEqual(run.grid_entries, m.face_count)

    def test_box_comparisons_stay_proportional_to_the_candidates_for_ordinary_meshes(self) -> None:
        for m in (icosphere(3), flat_grid(30)):
            run = _Run(m, IntegrityLimits())
            run.execute()
            self.assertLessEqual(run.bbox_checks, 6 * run.pair_tests)

    def test_a_crossing_pair_is_classified_with_integers_only(self) -> None:
        a = ((0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (0.0, 2.0, 0.0))
        b = ((0.5, 0.5, -1.0), (0.5, 0.5, 1.0), (1.5, 0.5, 0.0))
        self.assertFalse(hasattr(ex, "Fraction"), "the exact predicates must not use rational objects any more")
        self.assertEqual(ex.classify(a, b, 0), ex.CROSS)
        self.assertEqual(ex.classify(b, a, 0), ex.CROSS)


class VolumeHotPathTests(unittest.TestCase):
    def test_the_integer_exact_volume_equals_a_fraction_reference(self) -> None:
        rng = random.Random(8500)
        for _ in range(20):
            n = 0
            # A closed mesh (a perturbed octahedron or cube), so that the volume does not depend on the reference point.
            base = rng.choice([cube(), icosphere(0)])
            vertices = [
                tuple(c + rng.choice([rng.randint(-5, 5) / 8, rng.uniform(-3, 3), rng.uniform(-1, 1) * 2.0**rng.randint(-40, 40)]) for c in v.to_tuple())
                for v in base.vertices
            ]
            m = mesh(vertices, [f.indices for f in base.faces])
            del n
            total = Fraction(0)
            for f in m.faces:
                a, b, c = ([Fraction(x) for x in m.vertices[i].to_tuple()] for i in f.indices)
                total += a[0] * (b[1] * c[2] - b[2] * c[1]) + a[1] * (b[2] * c[0] - b[0] * c[2]) + a[2] * (b[0] * c[1] - b[1] * c[0])
            want = total / 6
            self.assertEqual(mesh_signed_volume(m, exact=True), float(want))
            self.assertEqual(mesh_volume_sign(m), (want > 0) - (want < 0))

    def test_an_empty_or_faceless_mesh_and_a_closed_double_wall_stay_exact(self) -> None:
        self.assertEqual(mesh_signed_volume(mesh([]), exact=True), 0.0)
        self.assertEqual(mesh_signed_volume(mesh([(0, 0, 0), (1, 1, 1)]), exact=True), 0.0)
        wall = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2), (0, 2, 1)])
        self.assertEqual(mesh_volume_sign(wall), 0)


if __name__ == "__main__":
    unittest.main()


BENCHMARK = Path(__file__).resolve().parent.parent / "benchmarks" / "geometry_integrity_benchmark.py"


def load_benchmark():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("geometry_integrity_benchmark_under_test", BENCHMARK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BenchmarkScriptTests(unittest.TestCase):
    """The benchmark is not a unit test, but its meshes and counters must stay reproducible."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.bench = load_benchmark()

    def size_for(self, name: str) -> int:
        return 120 if name in self.bench.ADVERSARIAL_CAP else 400

    def test_every_generator_is_deterministic(self) -> None:
        for name, make in self.bench.CASES.items():
            size = self.size_for(name)
            digests = {hashlib.sha256(make(size).model_dump_json().encode()).hexdigest() for _ in range(2)}
            with self.subTest(case=name):
                self.assertEqual(len(digests), 1)
                self.assertGreater(make(size).face_count, 0)

    def test_every_case_completes_and_its_counts_repeat(self) -> None:
        args = argparse.Namespace(repeat=1, memory=False, predicates=False, limit_scale=1000)
        for name in self.bench.CASES:
            size = self.size_for(name)
            first = self.bench.measure(name, size, args)
            second = self.bench.measure(name, size, args)
            with self.subTest(case=name):
                self.assertEqual(first["status"], "complete")
                keys = ("faces", "candidate_pairs", "bbox_checks", "grid_entries", "crossing", "overlapping", "touching")
                self.assertEqual({k: first[k] for k in keys}, {k: second[k] for k in keys})

    def test_the_counters_of_the_run_are_the_ones_the_benchmark_reads(self) -> None:
        run = _Run(self.bench.CASES["sphere"](300), IntegrityLimits())
        run.execute()
        for name in ("bbox_checks", "pair_tests", "grid_entries"):
            self.assertGreater(getattr(run, name), 0)

    def test_the_readme_points_to_the_benchmark_and_its_commands(self) -> None:
        text = (BENCHMARK.parent.parent / "README.md").read_text(encoding="utf-8")
        self.assertIn("benchmarks\\geometry_integrity_benchmark.py", text)
        self.assertTrue(BENCHMARK.is_file())
        for flag in ("--sizes", "--repeat", "--memory", "--predicates"):
            self.assertIn(flag, text)
