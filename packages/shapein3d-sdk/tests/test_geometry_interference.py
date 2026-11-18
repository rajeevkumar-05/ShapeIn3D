"""Exact interference between two meshes and exact point location (M014-T01).

Expected results are derived by hand from the geometry (boxes with exactly representable coordinates), or
from two references that do not share code with the production search:

- ``reference_contacts`` tests every pair of triangles directly (no grid, no box test) and classifies the
  coplanar overlaps by orientation itself. The accelerated search must find exactly the same contacts.
- ``convex_inside`` decides whether a point is strictly inside a convex solid from the signs of the point
  against every face plane. Sampling points with it gives evidence of a volume overlap that the analysis
  must never contradict.
"""

import math
import random
import unittest

from pydantic import ValidationError

from shapein3d.contracts import LengthUnit, Transform3D, Vector3D
from shapein3d.geometry import (
    INTERFERING_KINDS,
    AnalysisStatus,
    DeterministicTransformKernel,
    InterferenceAnalysis,
    InterferenceKind,
    InterferenceLimits,
    InterferenceReason,
    InterferenceSession,
    Mesh3D,
    MeshTransformRequest,
    PointLocation,
    TessellationSettings,
    TriangleFace,
    analyze_interference,
    analyze_self_intersections,
    apply_mesh_transform,
    locate_point,
    merge_meshes,
    tessellate_box,
    tessellate_cylinder,
    tessellate_sphere,
)
from shapein3d.geometry import _exact

K = InterferenceKind
R = InterferenceReason
CONVENTION = "shapein3d_rh_z_up_v1"
KERNEL = DeterministicTransformKernel()


def V(x: float, y: float, z: float) -> Vector3D:
    return Vector3D(x=x, y=y, z=z)


def transformed(mesh: Mesh3D, transform: Transform3D) -> Mesh3D:
    return apply_mesh_transform(KERNEL, MeshTransformRequest(mesh=mesh, transform=transform))


def moved(mesh: Mesh3D, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> Mesh3D:
    return mesh.model_copy(update={"vertices": tuple(V(v.x + x, v.y + y, v.z + z) for v in mesh.vertices)})


def box(sx: float, sy: float, sz: float, at: tuple[float, float, float] = (0.0, 0.0, 0.0), unit: LengthUnit = LengthUnit.MM) -> Mesh3D:
    return moved(tessellate_box(sx, sy, sz, unit=unit), *at)


def mesh(vertices: list[tuple[float, float, float]], faces: list[tuple[int, int, int]]) -> Mesh3D:
    return Mesh3D(
        vertices=tuple(V(*p) for p in vertices), faces=tuple(TriangleFace(v0=a, v1=b, v2=c) for a, b, c in faces),
        unit=LengthUnit.MM, coordinate_convention=CONVENTION,
    )  # fmt: skip


def tetrahedron(points: list[tuple[float, float, float]]) -> Mesh3D:
    """An outward-wound tetrahedron (the winding is chosen from the orientation of the points)."""
    a, b, c, d = points
    faces = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)]
    if _exact.side(a, b, c, d) < 0:
        faces = [(f[0], f[2], f[1]) for f in faces]
    return mesh(points, faces)


def kind(a: Mesh3D, b: Mesh3D, **options: object) -> InterferenceKind:
    return analyze_interference(a, b, **options).kind  # type: ignore[arg-type]


# -- independent references ------------------------------------------------------------------


def reference_contacts(a: Mesh3D, b: Mesh3D) -> dict[str, int]:
    """Every pair of triangles, tested directly. Returns counts by contact kind."""
    def triangles(m: Mesh3D) -> list[tuple[tuple[float, float, float], ...]]:
        points = [(v.x, v.y, v.z) for v in m.vertices]
        return [tuple(points[i] for i in f.indices) for f in m.faces]

    counts = {"cross": 0, "overlap": 0, "face": 0, "touch": 0}
    for ta in triangles(a):
        axis = _exact.projection_axis(ta)  # type: ignore[arg-type]
        if axis is None:
            continue
        for tb in triangles(b):
            if _exact.projection_axis(tb) is None:  # type: ignore[arg-type]
                continue
            found = _exact.classify(ta, tb, 0, axis)  # type: ignore[arg-type]
            if found == _exact.CROSS:
                counts["cross"] += 1
            elif found == _exact.OVERLAP:
                orientation_a = _exact.orient2d(*(_exact.project(p, axis) for p in ta))  # type: ignore[misc]
                orientation_b = _exact.orient2d(*(_exact.project(p, axis) for p in tb))  # type: ignore[misc]
                counts["overlap" if orientation_a == orientation_b else "face"] += 1
            elif found == _exact.TOUCH:
                counts["touch"] += 1
    return counts


def convex_inside(m: Mesh3D, p: tuple[float, float, float]) -> bool:
    """Strictly inside a convex, outward-wound solid: strictly behind every face plane."""
    points = [(v.x, v.y, v.z) for v in m.vertices]
    return all(_exact.side(*(points[i] for i in f.indices), p) < 0 for f in m.faces)  # type: ignore[call-arg]


def contacts(analysis: InterferenceAnalysis) -> dict[str, int]:
    return {"cross": analysis.crossing_count, "overlap": analysis.overlapping_count, "face": analysis.face_contact_count, "touch": analysis.touching_count}


# -- classification ----------------------------------------------------------------------------


class ClassificationTests(unittest.TestCase):
    def test_boxes(self) -> None:
        unit = box(2, 2, 2)  # [-1, 1] on every axis
        cases = {
            "disjoint": (box(2, 2, 2, (5, 0, 0)), K.SEPARATE),
            "one face": (box(2, 2, 2, (2, 0, 0)), K.TOUCHING),
            "part of a face": (box(2, 2, 2, (2, 0.5, 0.25)), K.TOUCHING),
            "an edge": (box(2, 2, 2, (2, 2, 0)), K.TOUCHING),
            "a point": (box(2, 2, 2, (2, 2, 2)), K.TOUCHING),
            "partial overlap": (box(2, 2, 2, (1, 0.5, 0.25)), K.INTERSECTING),
            "coincident": (box(2, 2, 2), K.INTERSECTING),
            "flush inside (same-normal coplanar overlap)": (box(2, 2, 1, (0, 0, -0.5)), K.INTERSECTING),
            "inside": (box(1, 1, 1), K.CONTAINS),
            "around": (box(4, 4, 4), K.CONTAINED),
            "inside touching an inner edge": (box(1, 1, 1, (0.5, 0.5, 0)), K.INTERSECTING),
        }
        for name, (other, expected) in cases.items():
            with self.subTest(case=name):
                result = analyze_interference(unit, other)
                self.assertEqual(result.kind, expected, result)
                self.assertTrue(result.is_complete)
                self.assertEqual(result.interferes, expected in INTERFERING_KINDS)

    def test_counts_distinguish_the_contacts(self) -> None:
        unit = box(2, 2, 2)
        face = analyze_interference(unit, box(2, 2, 2, (2, 0, 0)))
        self.assertGreater(face.face_contact_count, 0)
        self.assertEqual((face.crossing_count, face.overlapping_count), (0, 0))
        crossing = analyze_interference(unit, box(2, 2, 2, (1, 0.5, 0.25)))
        self.assertGreater(crossing.crossing_count, 0)
        self.assertEqual(len(crossing.crossing_examples), min(10, crossing.crossing_count))
        self.assertEqual(list(crossing.crossing_examples), sorted(crossing.crossing_examples))
        flush = analyze_interference(unit, box(2, 2, 1, (0, 0, -0.5)))
        self.assertGreater(flush.overlapping_count, 0)
        self.assertEqual(flush.crossing_count, 0)
        point = analyze_interference(unit, box(2, 2, 2, (2, 2, 2)))
        self.assertEqual((point.touching_count, point.face_contact_count), (point.touching_count, 0))
        self.assertGreater(point.touching_count, 0)

    def test_direction_of_containment(self) -> None:
        small, large = box(1, 1, 1), box(4, 4, 4)
        self.assertEqual(kind(small, large), K.CONTAINED)  # the first is inside the second
        self.assertEqual(kind(large, small), K.CONTAINS)
        inside = analyze_interference(small, large)
        self.assertEqual((inside.a_vertices_inside_b, inside.a_vertices_outside_b), (8, 0))

    def test_curved_solids(self) -> None:
        ball = tessellate_sphere(1.0)
        self.assertEqual(kind(ball, box(3, 3, 3)), K.CONTAINED)
        self.assertEqual(kind(box(3, 3, 3), ball), K.CONTAINS)
        self.assertEqual(kind(ball, moved(tessellate_sphere(1.0), 1.5)), K.INTERSECTING)
        self.assertEqual(kind(ball, moved(tessellate_sphere(1.0), 2.5)), K.SEPARATE)
        # Nested shells whose surfaces never meet: a small ball inside a large one.
        self.assertEqual(kind(tessellate_sphere(0.5), tessellate_sphere(2.0)), K.CONTAINED)
        rod = tessellate_cylinder(0.25, 1.0)
        self.assertEqual(kind(rod, tessellate_sphere(2.0)), K.CONTAINED)
        self.assertEqual(kind(rod, tessellate_cylinder(0.25, 1.0)), K.INTERSECTING)

    def test_rotated_scaled_translated_and_mirrored(self) -> None:
        unit = box(2, 2, 2)
        turned = transformed(box(1, 1, 1), Transform3D.from_axis_angle(V(0, 0, 1), math.pi / 4))
        self.assertEqual(kind(turned, unit), K.CONTAINED)
        self.assertEqual(kind(moved(turned, 0, 0, 1.5), unit), K.TOUCHING)  # rests on the top face
        self.assertEqual(kind(moved(turned, 0, 0, 1.25), unit), K.INTERSECTING)
        scaled = transformed(box(1, 1, 1), Transform3D.from_scale(2, 1, 1))  # [-1, 1] x [-0.5, 0.5] x [-0.5, 0.5]
        self.assertEqual(kind(scaled, moved(unit, 2)), K.TOUCHING)
        self.assertEqual(kind(scaled, moved(unit, 1.5)), K.INTERSECTING)
        mirrored = transformed(box(1, 1, 1, (3, 0, 0)), Transform3D.from_scale(-1, 1, 1))  # winding flipped back outward
        self.assertEqual(kind(mirrored, box(2, 2, 2, (-3, 0, 0))), K.CONTAINED)
        self.assertEqual(kind(transformed(unit, Transform3D.from_translation(V(0, 0, 2))), unit), K.TOUCHING)

    def test_exact_contact_and_one_step_gaps(self) -> None:
        unit = box(2, 2, 2)
        self.assertEqual(kind(unit, box(2, 2, 2, (2, 0, 0))), K.TOUCHING)
        self.assertEqual(kind(unit, box(2, 2, 2, (math.nextafter(2.0, 3.0), 0, 0))), K.SEPARATE)
        self.assertEqual(kind(unit, box(2, 2, 2, (math.nextafter(2.0, 1.0), 0, 0))), K.INTERSECTING)

    def test_extreme_coordinates(self) -> None:
        for scale in (1e-150, 1e-30, 1e30, 1e150):
            with self.subTest(scale=scale):
                a = box(2 * scale, 2 * scale, 2 * scale)
                self.assertEqual(kind(a, box(2 * scale, 2 * scale, 2 * scale, (2 * scale, 0, 0))), K.TOUCHING)
                self.assertEqual(kind(a, box(2 * scale, 2 * scale, 2 * scale, (scale, 0, 0))), K.INTERSECTING)
                self.assertEqual(kind(a, box(scale, scale, scale)), K.CONTAINS)
        far = 2.0**40  # far from the origin, with exact unit steps
        self.assertEqual(kind(box(2, 2, 2, (far, 0, 0)), box(2, 2, 2, (far + 2, 0, 0))), K.TOUCHING)
        self.assertEqual(kind(box(2, 2, 2, (far, 0, 0)), box(2, 2, 2, (far + 1, 0, 0))), K.INTERSECTING)

    def test_independent_vertex_index_spaces(self) -> None:
        a = box(2, 2, 2)
        b = box(2, 2, 2, (2, 0, 0))
        # Reorder b's vertices so that each vertex of b on the shared face has the index of the coinciding
        # vertex of a. A same-mesh analysis would treat those as shared and dismiss the contact.
        points_a = [(v.x, v.y, v.z) for v in a.vertices]
        points_b = [(v.x, v.y, v.z) for v in b.vertices]
        where: dict[int, int] = {}  # old index in b -> new index
        for old, p in enumerate(points_b):
            if p in points_a:
                where[old] = points_a.index(p)
        free = iter(k for k in range(8) if k not in where.values())
        for old in range(8):
            if old not in where:
                where[old] = next(free)
        permuted_points = [points_b[old] for old, _ in sorted(where.items(), key=lambda item: item[1])]
        permuted = mesh(permuted_points, [tuple(where[i] for i in f.indices) for f in b.faces])  # type: ignore[misc]
        shared = [k for k in range(8) if permuted_points[k] == points_a[k]]
        self.assertEqual(len(shared), 4)
        first, second = analyze_interference(a, b), analyze_interference(a, permuted)
        self.assertEqual((first.kind, second.kind), (K.TOUCHING, K.TOUCHING))
        self.assertEqual(contacts(first), contacts(second))
        self.assertEqual(contacts(second), reference_contacts(a, permuted))

    def test_units_and_empty_meshes(self) -> None:
        inches = analyze_interference(box(1, 1, 1), box(1, 1, 1, unit=LengthUnit.IN))
        self.assertEqual((inches.kind, inches.reason, inches.status), (K.INDETERMINATE, R.UNIT_MISMATCH, AnalysisStatus.INDETERMINATE))
        empty = Mesh3D(vertices=(), faces=(), unit=LengthUnit.MM, coordinate_convention=CONVENTION)
        self.assertEqual(analyze_interference(empty, box(1, 1, 1)).reason, R.EMPTY_MESH)
        self.assertEqual(analyze_interference(box(1, 1, 1), empty).reason, R.EMPTY_MESH)
        with self.assertRaises(TypeError):
            analyze_interference(box(1, 1, 1), "box")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            analyze_interference(box(1, 1, 1), box(1, 1, 1), limits={})  # type: ignore[arg-type]

    def test_invalid_solids(self) -> None:
        unit = box(2, 2, 2)
        open_box = unit.model_copy(update={"faces": unit.faces[:-2]})
        self.assertEqual(analyze_interference(open_box, box(1, 1, 1)).reason, R.INVALID_SOLID)
        self.assertEqual(kind(open_box, box(2, 2, 2, (1, 0.5, 0.25))), K.INTERSECTING)  # crossing surfaces are a fact
        self.assertEqual(kind(open_box, box(2, 2, 2, (5, 0, 0))), K.SEPARATE)  # disjoint bounds: no shared point
        inside_out = unit.model_copy(update={"faces": tuple(TriangleFace(v0=f.v0, v1=f.v2, v2=f.v1) for f in unit.faces)})
        self.assertEqual(analyze_interference(inside_out, box(1, 1, 1)).reason, R.INVALID_SOLID)
        a0, a1 = unit.vertices[0], unit.vertices[1]
        midpoint = V((a0.x + a1.x) / 2, (a0.y + a1.y) / 2, (a0.z + a1.z) / 2)
        degenerate = unit.model_copy(update={"vertices": unit.vertices + (midpoint,), "faces": unit.faces + (TriangleFace(v0=0, v1=1, v2=8),)})
        degenerate_result = analyze_interference(degenerate, box(1, 1, 1))
        self.assertEqual((degenerate_result.reason, degenerate_result.skipped_degenerate_face_count), (R.INVALID_SOLID, 1))
        self_crossing = merge_meshes([box(2, 2, 2), box(2, 2, 2, (1, 1, 1))])
        self.assertTrue(analyze_self_intersections(self_crossing).has_crossings_or_overlaps)
        self.assertEqual(analyze_interference(box(0.2, 0.2, 0.2, (-0.6, -0.6, -0.6)), self_crossing).reason, R.INVALID_SOLID)
        two_pieces = merge_meshes([box(1, 1, 1, (-2, 0, 0)), box(1, 1, 1, (2, 0, 0))])
        self.assertEqual(analyze_interference(box(1, 1, 1), two_pieces).reason, R.MULTIPLE_COMPONENTS)
        result = analyze_interference(box(1, 1, 1), two_pieces)
        self.assertEqual((result.a_is_valid_solid, result.b_is_valid_solid), (True, False))

    def test_non_manifold_vertex(self) -> None:
        # Two tetrahedra welded at one vertex: closed and edge-manifold, but the shared vertex pinches.
        points = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (-1, 0, 0), (0, -1, 0), (0, 0, -1)]
        first = tetrahedron([points[0], points[1], points[2], points[3]])
        second = tetrahedron([points[0], points[4], points[5], points[6]])
        faces = [f.indices for f in first.faces] + [tuple({0: 0, 1: 4, 2: 5, 3: 6}[i] for i in f.indices) for f in second.faces]
        pinched = mesh(points, faces)  # type: ignore[arg-type]
        self.assertEqual(analyze_interference(box(0.1, 0.1, 0.1, (0.2, 0.2, 0.2)), pinched).reason, R.INVALID_SOLID)

    def test_tetrahedra(self) -> None:
        base = tetrahedron([(0, 0, 0), (4, 0, 0), (0, 4, 0), (0, 0, 4)])
        self.assertEqual(kind(tetrahedron([(0.5, 0.5, 0.5), (1, 0.5, 0.5), (0.5, 1, 0.5), (0.5, 0.5, 1)]), base), K.CONTAINED)
        self.assertEqual(kind(tetrahedron([(0, 0, 0), (-1, 0, 0), (0, -1, 0), (0, 0, -1)]), base), K.TOUCHING)  # a shared corner
        self.assertEqual(kind(tetrahedron([(4, 0, 0), (5, 0, 0), (4, 1, 0), (4, 0, 1)]), base), K.TOUCHING)
        self.assertEqual(kind(tetrahedron([(1, 1, 1), (5, 1, 1), (1, 5, 1), (1, 1, 5)]), base), K.INTERSECTING)

    def test_results_are_deterministic_and_validated(self) -> None:
        a, b = tessellate_sphere(1.0), moved(tessellate_sphere(1.0), 1.25, 0.25)
        self.assertEqual(analyze_interference(a, b), analyze_interference(a, b))
        with self.assertRaises(ValidationError):
            InterferenceAnalysis(kind=K.SEPARATE, status=AnalysisStatus.INDETERMINATE, reason=R.WORK_BUDGET, face_count_a=1, face_count_b=1)
        with self.assertRaises(ValidationError):
            InterferenceAnalysis(kind=K.INDETERMINATE, status=AnalysisStatus.COMPLETE, face_count_a=1, face_count_b=1)


# -- point location ------------------------------------------------------------------------------


class PointLocationTests(unittest.TestCase):
    def test_box(self) -> None:
        unit = box(2, 2, 2)
        cases = {
            (0, 0, 0): PointLocation.INSIDE, (0.5, -0.25, 0.75): PointLocation.INSIDE,
            (5, 0, 0): PointLocation.OUTSIDE, (-1.5, 0, 0): PointLocation.OUTSIDE, (0, 0, 1.0000001): PointLocation.OUTSIDE,
            (1, 0, 0): PointLocation.BOUNDARY, (1, 1, 0): PointLocation.BOUNDARY, (1, 1, 1): PointLocation.BOUNDARY,
            (-1, 0.3, 0.2): PointLocation.BOUNDARY, (0, 0, -1): PointLocation.BOUNDARY,
        }  # fmt: skip
        for point, expected in cases.items():
            with self.subTest(point=point):
                self.assertEqual(locate_point(unit, V(*point)), expected)

    def test_degenerate_rays(self) -> None:
        unit = box(2, 2, 2)
        # The first direction is +X. These points send it exactly through an edge (y = 1 or z = 1 on the
        # far face), through a vertex, or along a face's plane; the next directions resolve them.
        for point in ((0, 1 - 2**-52, 0), (0, 0, 1 - 2**-52), (-0.5, 0.9999999999999999, 0.9999999999999999), (0, 0, 0), (-0.75, -1 + 2**-52, 0)):
            with self.subTest(point=point):
                self.assertEqual(locate_point(unit, V(*point)), PointLocation.INSIDE)
        # The +X ray from these points runs along the top face's plane, outside and inside the box.
        self.assertEqual(locate_point(unit, V(-5, 0, 1)), PointLocation.OUTSIDE)
        self.assertEqual(locate_point(unit, V(0, 0, 1)), PointLocation.BOUNDARY)
        diamond = transformed(box(2, 2, 2), Transform3D.from_axis_angle(V(0, 0, 1), math.pi / 4))
        self.assertEqual(locate_point(diamond, V(0, 0, 0)), PointLocation.INSIDE)  # +X ray through a vertical edge
        self.assertEqual(locate_point(diamond, V(-1, 0, 0)), PointLocation.INSIDE)

    def test_tessellated_sphere_and_invalid_winding(self) -> None:
        ball = tessellate_sphere(1.0)
        rng = random.Random(14)
        for _ in range(200):
            p = (rng.uniform(-1.2, 1.2), rng.uniform(-1.2, 1.2), rng.uniform(-1.2, 1.2))
            where = locate_point(ball, V(*p))
            self.assertIn(where, (PointLocation.INSIDE, PointLocation.OUTSIDE))
            self.assertEqual(where is PointLocation.INSIDE, convex_inside(ball, p), p)
        unit = box(2, 2, 2)
        inside_out = unit.model_copy(update={"faces": tuple(TriangleFace(v0=f.v0, v1=f.v2, v2=f.v1) for f in unit.faces)})
        self.assertEqual(locate_point(inside_out, V(0, 0, 0)), PointLocation.UNRESOLVED)  # winding number -1
        self.assertEqual(locate_point(Mesh3D(vertices=(), faces=(), unit=LengthUnit.MM, coordinate_convention=CONVENTION), V(0, 0, 0)), PointLocation.OUTSIDE)

    def test_nested_shells_and_limits(self) -> None:
        shells = merge_meshes([box(4, 4, 4), box(2, 2, 2)])  # two outward shells: winding 2 at the centre
        self.assertEqual(locate_point(shells, V(0, 0, 0)), PointLocation.UNRESOLVED)
        self.assertEqual(locate_point(shells, V(1.5, 0, 0)), PointLocation.INSIDE)
        self.assertEqual(locate_point(box(2, 2, 2), V(0, 0, 0), limits=InterferenceLimits(max_point_tests=1)), PointLocation.UNRESOLVED)
        with self.assertRaises(TypeError):
            locate_point(box(1, 1, 1), (0, 0, 0))  # type: ignore[arg-type]


# -- limits ----------------------------------------------------------------------------------------


class LimitTests(unittest.TestCase):
    def test_each_limit_gives_indeterminate_never_separate(self) -> None:
        touching = (box(2, 2, 2), box(2, 2, 2, (2, 0, 0)))
        contained = (tessellate_sphere(1.0), box(3, 3, 3))
        for limits, pair, reason in (
            (InterferenceLimits(max_faces=11), touching, R.FACE_LIMIT),
            (InterferenceLimits(max_pair_tests=3), touching, R.WORK_BUDGET),
            (InterferenceLimits(max_bbox_checks=3), touching, R.WORK_BUDGET),
            (InterferenceLimits(max_grid_entries=3), touching, R.MEMORY_BUDGET),
            (InterferenceLimits(max_point_tests=5), contained, R.WORK_BUDGET),
        ):
            with self.subTest(limits=limits):
                result = analyze_interference(*pair, limits=limits)
                self.assertEqual((result.kind, result.reason, result.status), (K.INDETERMINATE, reason, AnalysisStatus.INDETERMINATE))

    def test_a_crossing_found_before_a_limit_is_confirmed(self) -> None:
        a, b = tessellate_sphere(1.0), moved(tessellate_sphere(1.0), 1.25)
        full = analyze_interference(a, b)
        partial = analyze_interference(a, b, limits=InterferenceLimits(max_pair_tests=full.candidate_pair_count - 1))
        self.assertEqual((partial.kind, partial.status, partial.reason), (K.INTERSECTING, AnalysisStatus.INDETERMINATE, R.WORK_BUDGET))
        self.assertGreater(partial.crossing_count, 0)
        self.assertLessEqual(partial.crossing_count, full.crossing_count)

    def test_budgets_are_shared_by_a_session(self) -> None:
        a, b = box(2, 2, 2), box(2, 2, 2, (2, 0, 0))
        single = analyze_interference(a, b).candidate_pair_count
        session = InterferenceSession(InterferenceLimits(max_pair_tests=single + single // 2))
        self.assertEqual(session.analyze(a, b).kind, K.TOUCHING)
        self.assertEqual(session.pair_tests, single)
        second = session.analyze(a, b)
        self.assertEqual((second.kind, second.reason), (K.INDETERMINATE, R.WORK_BUDGET))

    def test_work_on_ten_thousand_faces_is_bounded_and_repeatable(self) -> None:
        fine = TessellationSettings(sphere_rings=50, sphere_sectors=100)  # 9,800 faces
        a = tessellate_sphere(1.0, fine)
        cases = ((moved(tessellate_sphere(1.0, fine), 1.5), K.INTERSECTING), (tessellate_sphere(0.5, fine), K.CONTAINS),
                 (moved(tessellate_sphere(1.0, fine), 3.0), K.SEPARATE))  # fmt: skip
        for b, expected in cases:
            with self.subTest(expected=expected):
                first, second = InterferenceSession(), InterferenceSession()
                self.assertEqual(first.analyze(a, b).kind, expected)
                self.assertEqual(second.analyze(a, b).kind, expected)
                self.assertEqual((first.bbox_checks, first.pair_tests, first.point_tests), (second.bbox_checks, second.pair_tests, second.point_tests))
                self.assertLess(first.pair_tests, 20_000)  # the grid keeps the exact tests far below 9,800 squared
                self.assertLess(first.bbox_checks, 1_000_000)
                self.assertLess(first.point_tests, 200_000)


# -- references ------------------------------------------------------------------------------------


def random_convex(rng: random.Random) -> Mesh3D:
    """A box or tetrahedron on a coarse grid (many exact contacts), sometimes turned a quarter about Z."""
    if rng.random() < 0.6:
        size = [rng.choice((1, 2, 3)) for _ in range(3)]
        at = [rng.choice((-1.5, -1, -0.5, 0, 0.5, 1, 1.5)) for _ in range(3)]
        result = box(*size, at=tuple(at))  # type: ignore[arg-type]
        if rng.random() < 0.3:
            result = transformed(result, Transform3D.from_axis_angle(V(0, 0, 1), math.pi / 2))
        return result
    while True:
        points = [tuple(float(rng.randint(-2, 2)) for _ in range(3)) for _ in range(4)]
        if _exact.side(*points) != 0:  # type: ignore[arg-type]
            return tetrahedron(points)  # type: ignore[arg-type]


class ReferenceTests(unittest.TestCase):
    def test_the_search_finds_every_contact_of_the_exhaustive_reference(self) -> None:
        rng = random.Random(20261118)
        for trial in range(300):
            a, b = random_convex(rng), random_convex(rng)
            with self.subTest(trial=trial):
                result = analyze_interference(a, b)
                self.assertTrue(result.is_complete or result.kind is K.INDETERMINATE)
                expected = reference_contacts(a, b)
                bounds_a, bounds_b = a.bounds, b.bounds
                assert bounds_a is not None and bounds_b is not None
                if bounds_a.intersects(bounds_b):
                    self.assertEqual(contacts(result), expected)
                else:
                    self.assertEqual(expected, {"cross": 0, "overlap": 0, "face": 0, "touch": 0})

    def test_decisions_agree_with_sampled_volumes(self) -> None:
        rng = random.Random(7)
        seen: set[InterferenceKind] = set()
        for trial in range(250):
            a, b = random_convex(rng), random_convex(rng)
            result = analyze_interference(a, b)
            seen.add(result.kind)
            bounds_a, bounds_b = a.bounds, b.bounds
            assert bounds_a is not None and bounds_b is not None
            low = [max(getattr(bounds_a.min_corner, k), getattr(bounds_b.min_corner, k)) for k in "xyz"]
            high = [min(getattr(bounds_a.max_corner, k), getattr(bounds_b.max_corner, k)) for k in "xyz"]
            common = False
            if all(lo <= hi for lo, hi in zip(low, high, strict=True)):
                for _ in range(200):
                    p = tuple(rng.uniform(lo, hi) for lo, hi in zip(low, high, strict=True))
                    if convex_inside(a, p) and convex_inside(b, p):  # type: ignore[arg-type]
                        common = True
                        break
            with self.subTest(trial=trial, kind=result.kind):
                if common:
                    self.assertIn(result.kind, (*INTERFERING_KINDS, K.INDETERMINATE))
                if result.kind in (K.SEPARATE, K.TOUCHING):
                    self.assertFalse(common)
                if result.kind is K.CONTAINED:
                    self.assertTrue(all(locate_point(b, v) is not PointLocation.OUTSIDE for v in a.vertices))
                if result.kind is K.CONTAINS:
                    self.assertTrue(all(locate_point(a, v) is not PointLocation.OUTSIDE for v in b.vertices))
        self.assertTrue({K.SEPARATE, K.TOUCHING, K.INTERSECTING} <= seen, seen)

    def test_self_intersection_analysis_is_unchanged(self) -> None:
        # The new module adds no state to the self-intersection analysis: same results before and after.
        crossing = merge_meshes([box(2, 2, 2), box(2, 2, 2, (1, 1, 1))])
        before = analyze_self_intersections(crossing)
        analyze_interference(box(2, 2, 2), box(2, 2, 2, (1, 1, 1)))
        self.assertEqual(analyze_self_intersections(crossing), before)
        self.assertEqual(analyze_self_intersections(box(2, 2, 2)).candidate_pair_count, analyze_self_intersections(box(2, 2, 2)).candidate_pair_count)


if __name__ == "__main__":
    unittest.main()
