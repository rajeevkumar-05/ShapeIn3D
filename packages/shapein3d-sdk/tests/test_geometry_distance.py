"""Exact minimum distance between meshes: hierarchy, best-first search and limits (M014-T02, task 2).

Expected values come from hand-derived rationals and from two references that do not use the hierarchy or the search:

- ``brute_force`` evaluates every face pair with the shape primitive of task 1 and keeps the smallest value. It checks
  the search (hierarchy, bounds, pruning, termination) on its own.
- ``independent`` evaluates every face pair with ``reference_distance2`` of the task 1 tests, which shares no code with
  ``geometry/_distance.py`` (exact least squares over vertex subsets, by Cramer's rule). It checks the whole chain.
"""

import heapq
import math
import random
import unittest
from fractions import Fraction
from unittest import mock

from pydantic import ValidationError
from shapein3d.contracts import LengthUnit, Vector3D
from shapein3d.geometry import (
    AnalysisStatus,
    ClearanceLimits,
    ClearanceSession,
    DistanceAnalysis,
    InterferenceReason,
    Mesh3D,
    TessellationSettings,
    TriangleFace,
    minimum_distance,
    tessellate_box,
    tessellate_sphere,
)
from shapein3d.geometry import _distance
from shapein3d.geometry import distance as distance_module
from test_geometry_distance_primitives import reference_distance2

R = InterferenceReason
COMPLETE, INDETERMINATE = AnalysisStatus.COMPLETE, AnalysisStatus.INDETERMINATE
CONVENTION = "shapein3d_rh_z_up_v1"
Point = tuple[float, float, float]


# -- helpers ---------------------------------------------------------------------------------------------


def mesh(vertices: list[Point], faces: list[tuple[int, int, int]], unit: LengthUnit = LengthUnit.MM) -> Mesh3D:
    return Mesh3D(
        vertices=tuple(Vector3D(x=float(x), y=float(y), z=float(z)) for x, y, z in vertices),
        faces=tuple(TriangleFace(v0=a, v1=b, v2=c) for a, b, c in faces),
        unit=unit,
        coordinate_convention=CONVENTION,
    )


def moved(m: Mesh3D, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> Mesh3D:
    return m.model_copy(update={"vertices": tuple(Vector3D(x=v.x + x, y=v.y + y, z=v.z + z) for v in m.vertices)})


def scaled(m: Mesh3D, factor: float) -> Mesh3D:
    return m.model_copy(update={"vertices": tuple(Vector3D(x=v.x * factor, y=v.y * factor, z=v.z * factor) for v in m.vertices)})


def box(sx: float, sy: float, sz: float, at: Point = (0.0, 0.0, 0.0)) -> Mesh3D:
    return moved(tessellate_box(sx, sy, sz), *at)


def square(z: float, size: float = 4.0, at: tuple[float, float] = (0.0, 0.0)) -> Mesh3D:
    x, y = at
    return mesh([(x, y, z), (x + size, y, z), (x + size, y + size, z), (x, y + size, z)], [(0, 1, 2), (0, 2, 3)])


def shuffled(m: Mesh3D, rng: random.Random) -> tuple[Mesh3D, list[int]]:
    """The same geometry with vertices and faces permuted and face starts rotated; and new face -> old face."""
    vertex_order = list(range(m.vertex_count))
    rng.shuffle(vertex_order)
    new_index = {old: new for new, old in enumerate(vertex_order)}
    face_order = list(range(m.face_count))
    rng.shuffle(face_order)
    faces = []
    for old in face_order:
        a, b, c = (new_index[i] for i in m.faces[old].indices)
        turn = rng.randrange(3)
        faces.append(((a, b, c), (b, c, a), (c, a, b))[turn])
    vertices = [m.vertices[old] for old in vertex_order]
    out = Mesh3D(
        vertices=tuple(vertices), faces=tuple(TriangleFace(v0=a, v1=b, v2=c) for a, b, c in faces), unit=m.unit, coordinate_convention=CONVENTION
    )
    return out, face_order


def triangle_of(m: Mesh3D, face: int) -> tuple[Point, Point, Point]:
    return tuple((v.x, v.y, v.z) for v in (m.vertices[i] for i in m.faces[face].indices))  # type: ignore[return-value]


def face_key(m: Mesh3D, face: int) -> tuple[Point, ...]:
    return tuple(sorted(triangle_of(m, face)))


def value(pair: tuple[int, int] | None) -> Fraction:
    assert pair is not None
    return Fraction(*pair)


def exact(result: DistanceAnalysis) -> Fraction:
    assert result.status is COMPLETE, result
    return value(result.exact_squared_distance)


def face_pair_d2(a: Mesh3D, i: int, b: Mesh3D, j: int) -> Fraction:
    ta, tb = triangle_of(a, i), triangle_of(b, j)
    (pa, pb), unit, _ = _distance.scale_pair(list(ta), list(tb))
    n, d = _distance.shape_distance2(_distance.Shape(ta, (pa[0], pa[1], pa[2])), _distance.Shape(tb, (pb[0], pb[1], pb[2])))
    return Fraction(n, d * unit * unit)


def brute_force(a: Mesh3D, b: Mesh3D) -> Fraction:
    return min(face_pair_d2(a, i, b, j) for i in range(a.face_count) for j in range(b.face_count))


def independent(a: Mesh3D, b: Mesh3D) -> Fraction:
    """Every face pair through the task 1 reference; integer coordinates in a common unit computed here."""
    values = [Fraction(c) for m in (a, b) for v in m.vertices for c in (v.x, v.y, v.z)]
    unit = max(v.denominator for v in values)

    def ints(m: Mesh3D, face: int) -> list[tuple[int, int, int]]:
        return [tuple(int(Fraction(c) * unit) for c in p) for p in triangle_of(m, face)]  # type: ignore[misc]

    best = min(reference_distance2(ints(a, i), ints(b, j)) for i in range(a.face_count) for j in range(b.face_count))
    return best / (unit * unit)


def random_soup(rng: random.Random, faces: int, offset: Point, step: float) -> Mesh3D:
    """Random triangles, including point-like, segment-like and duplicate faces, on a grid of ``step``."""
    vertices: list[Point] = []
    out: list[tuple[int, int, int]] = []
    for _ in range(faces):
        kind = rng.random()
        base = tuple(offset[k] + step * rng.randint(-4, 4) for k in range(3))
        if kind < 0.1:
            corners = [base, base, base]
        elif kind < 0.2:
            d = tuple(step * rng.randint(-2, 2) for _ in range(3))
            corners = [base, tuple(base[k] + d[k] for k in range(3)), tuple(base[k] + 2 * d[k] for k in range(3))]
        elif kind < 0.3 and out:
            corners = [vertices[i] for i in out[rng.randrange(len(out))]]  # a duplicate face
        else:
            corners = [base] + [tuple(base[k] + step * rng.randint(-3, 3) for k in range(3)) for _ in range(2)]
        start = len(vertices)
        vertices.extend(corners)  # type: ignore[arg-type]
        out.append((start, start + 1, start + 2))
    return mesh(vertices, out)


def random_pair(rng: random.Random) -> tuple[Mesh3D, Mesh3D]:
    step_a = rng.choice((1.0, 0.25, 0.5))
    step_b = rng.choice((1.0, 0.125, 0.5, 2.0))
    a = random_soup(rng, rng.randint(1, 14), (0.0, 0.0, 0.0), step_a)
    gap = rng.choice((0.0, 1.0, 3.0, 6.5, 12.0))
    b = random_soup(rng, rng.randint(1, 14), (gap, rng.choice((0.0, 2.0)), 0.0), step_b)
    return a, b


SPHERE = tessellate_sphere(1.0, TessellationSettings(sphere_rings=8, sphere_sectors=16))  # 224 faces


# -- input validation ------------------------------------------------------------------------------------


class ValidationTests(unittest.TestCase):
    def test_wrong_argument_types(self) -> None:
        with self.assertRaises(TypeError):
            minimum_distance("mesh", box(1, 1, 1))  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            minimum_distance(box(1, 1, 1), None)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            minimum_distance(box(1, 1, 1), box(1, 1, 1), limits={"max_faces": 10})  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            ClearanceSession(limits=5)  # type: ignore[arg-type]

    def test_invalid_limit_configurations(self) -> None:
        for field in ClearanceLimits.model_fields:
            for bad in (0, -1, True, 1.0, "10"):
                with self.subTest(field=field, value=bad), self.assertRaises(ValidationError):
                    ClearanceLimits(**{field: bad})
        with self.assertRaises(ValidationError):
            ClearanceLimits(max_nodes=5)  # type: ignore[call-arg]

    def test_defaults(self) -> None:
        self.assertEqual(
            ClearanceLimits().model_dump(),
            {
                "max_faces": 100_000,
                "max_bvh_nodes": 400_000,
                "max_node_pairs": 2_000_000,
                "max_exact_tests": 200_000,
                "max_queue_entries": 1_000_000,
                "max_rational_bits": 20_000,
            },
        )

    def test_empty_mesh(self) -> None:
        empty = Mesh3D(vertices=(), faces=(), unit=LengthUnit.MM, coordinate_convention=CONVENTION)
        no_faces = mesh([(0, 0, 0)], [])
        for a, b in ((empty, box(1, 1, 1)), (box(1, 1, 1), no_faces)):
            result = minimum_distance(a, b)
            self.assertEqual((result.status, result.reason), (INDETERMINATE, R.EMPTY_MESH))
            self.assertIsNone(result.lower_squared_distance)
            self.assertIsNone(result.upper_squared_distance)

    def test_unit_mismatch_is_not_converted(self) -> None:
        a = tessellate_box(1, 1, 1)
        b = moved(tessellate_box(1, 1, 1, unit=LengthUnit.CM), 3.0)
        result = minimum_distance(a, b)
        self.assertEqual((result.status, result.reason, result.lower_squared_distance), (INDETERMINATE, R.UNIT_MISMATCH, None))
        self.assertEqual(result.node_pairs, 0)

    def test_the_result_model_rejects_inconsistent_values(self) -> None:
        good = minimum_distance(box(1, 1, 1), box(1, 1, 1, (3, 0, 0)))
        data = good.model_dump()
        for change in (
            {"exact_squared_distance": (8, 2), "lower_squared_distance": (8, 2), "upper_squared_distance": (8, 2)},  # not reduced
            {"lower_squared_distance": (-1, 1)},
            {"upper_squared_distance": (4, 0)},
            {"reason": R.WORK_BUDGET},
            {"exact_squared_distance": None},
            {"closest_faces": None},
            {"status": INDETERMINATE},  # without a reason, and with an exact value
            {"status": INDETERMINATE, "reason": R.WORK_BUDGET},  # keeps an exact value
        ):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                DistanceAnalysis(**{**data, **change})
        with self.assertRaises(ValidationError):
            DistanceAnalysis(status=INDETERMINATE, reason=R.WORK_BUDGET, lower_squared_distance=(5, 1), upper_squared_distance=(4, 1), closest_faces=(0, 0))
        self.assertEqual(DistanceAnalysis.model_validate_json(good.model_dump_json()), good)


# -- basic geometry ----------------------------------------------------------------------------------------


class GeometryTests(unittest.TestCase):
    def test_separated_boxes(self) -> None:
        result = minimum_distance(box(1, 1, 1), box(1, 1, 1, (3, 0, 0)))
        self.assertEqual((result.status, result.reason), (COMPLETE, None))
        self.assertEqual(result.lower_squared_distance, (4, 1))
        self.assertEqual(result.upper_squared_distance, (4, 1))
        self.assertEqual(result.exact_squared_distance, (4, 1))
        self.assertEqual(result.approximate_distance, 2.0)
        self.assertTrue(result.is_complete)

    def test_parallel_faces_with_a_known_gap(self) -> None:
        self.assertEqual(exact(minimum_distance(box(2, 2, 2), box(2, 2, 2, (0.5, -0.25, 2.375)))), Fraction(9, 64))
        self.assertEqual(exact(minimum_distance(square(0.0), square(2.0, 1.0, (1.0, 1.0)))), 4)

    def test_perpendicular_surfaces(self) -> None:
        wall = mesh([(2, 1, 1), (2, 3, 1), (2, 3, 3), (2, 1, 3)], [(0, 1, 2), (0, 2, 3)])
        self.assertEqual(exact(minimum_distance(square(0.0), wall)), 1)

    def test_oblique_surfaces(self) -> None:
        face = mesh([(3, 0, 0), (0, 3, 0), (0, 0, 3)], [(0, 1, 2)])  # x + y + z = 3
        result = minimum_distance(face, box(1, 1, 1, (-0.5, -0.5, -0.5)))  # nearest corner: the origin
        self.assertEqual(exact(result), 3)
        self.assertEqual(result.approximate_distance, math.sqrt(3.0))

    def test_corner_to_corner_has_an_irrational_distance(self) -> None:
        result = minimum_distance(box(1, 1, 1), box(1, 1, 1, (1.5, 1.5, 1.5)))
        self.assertEqual(result.exact_squared_distance, (3, 4))
        self.assertEqual(result.approximate_distance, math.sqrt(0.75))

    def test_touching_and_intersecting_components(self) -> None:
        for at in ((1, 0, 0), (1, 1, 1), (1, 0.5, 0), (0.25, 0, 0), (0.5, 0.5, 0.5)):
            with self.subTest(at=at):
                result = minimum_distance(box(1, 1, 1), box(1, 1, 1, at))  # type: ignore[arg-type]
                self.assertEqual(result.exact_squared_distance, (0, 1))
                self.assertEqual(result.approximate_distance, 0.0)

    def test_containment_measures_the_surface_gap(self) -> None:
        self.assertEqual(exact(minimum_distance(box(4, 4, 4), box(1, 1, 1))), Fraction(9, 4))
        self.assertEqual(exact(minimum_distance(box(1, 1, 1), box(4, 4, 4))), Fraction(9, 4))

    def test_tiny_and_huge_scales(self) -> None:
        for factor in (2.0**-500, 1e-150, 1e150):
            a, b = scaled(box(1, 1, 1), factor), scaled(box(1, 1, 1, (3, 0, 0)), factor)
            with self.subTest(factor=factor):
                self.assertEqual(exact(minimum_distance(a, b)), brute_force(a, b))

    def test_meshes_with_different_coordinate_units(self) -> None:
        # Coordinates of a are whole numbers, of b multiples of 1/1024: the hierarchy of a is rescaled for the pair.
        a = box(2, 2, 2)
        b = box(1, 1, 1, (1.5 + 2.0**-10, 0.0, 0.0))
        self.assertEqual(exact(minimum_distance(a, b)), Fraction(2**-10) ** 2)
        self.assertEqual(exact(minimum_distance(b, a)), Fraction(2**-10) ** 2)


class DegenerateTests(unittest.TestCase):
    def test_point_like_faces(self) -> None:
        point = mesh([(1, 1, 5), (1, 1, 5), (1, 1, 5)], [(0, 1, 2)])
        self.assertEqual(exact(minimum_distance(square(0.0), point)), 25)
        inside = mesh([(1, 1, 0), (1, 1, 0), (1, 1, 0)], [(0, 1, 2)])
        self.assertEqual(exact(minimum_distance(square(0.0), inside)), 0)

    def test_segment_like_faces(self) -> None:
        segment = mesh([(0, -1, 1), (2, -1, 1), (1, -1, 1)], [(0, 1, 2)])
        self.assertEqual(exact(minimum_distance(square(0.0), segment)), 2)
        through = mesh([(1, 1, -1), (1, 1, 1), (1, 1, 0)], [(0, 1, 2)])
        self.assertEqual(exact(minimum_distance(square(0.0), through)), 0)

    def test_mixed_triangle_segment_and_point_faces(self) -> None:
        mixed = mesh(
            [(10, 0, 0), (11, 0, 0), (10, 1, 0), (0, 0, 7), (0, 0, 9), (0, 0, 8), (2, 2, 3), (2, 2, 3), (2, 2, 3)],
            [(0, 1, 2), (3, 4, 5), (6, 7, 8)],
        )
        result = minimum_distance(square(0.0), mixed)
        self.assertEqual(exact(result), 9)  # the point (2, 2, 3) above the square
        self.assertEqual(result.closest_faces[1], 2)  # type: ignore[index]

    def test_duplicate_coordinates_and_faces(self) -> None:
        a = mesh([(0, 0, 0), (4, 0, 0), (0, 4, 0), (0, 0, 0), (4, 0, 0), (0, 4, 0)], [(0, 1, 2), (3, 4, 5), (0, 4, 2)])
        b = mesh([(1, 1, 2), (2, 1, 2), (1, 2, 2)], [(0, 1, 2)])
        result = minimum_distance(a, b)
        self.assertEqual(exact(result), 4)
        self.assertEqual(result.closest_faces, (0, 0))  # identical faces: the lowest original index comes first


# -- exactness ---------------------------------------------------------------------------------------------


class ExactnessTests(unittest.TestCase):
    def test_box_lower_bound_equals_the_lattice_minimum(self) -> None:
        rng = random.Random(3)
        for _ in range(400):
            p = [rng.randint(-4, 4) for _ in range(6)]
            q = [rng.randint(-4, 4) for _ in range(6)]
            pb = tuple(min(p[k], p[k + 3]) for k in range(3)) + tuple(max(p[k], p[k + 3]) for k in range(3))
            qb = tuple(min(q[k], q[k + 3]) for k in range(3)) + tuple(max(q[k], q[k + 3]) for k in range(3))
            # integer boxes: the closest points have integer coordinates, so the lattice minimum is the box distance
            expected = min(
                (x - u) ** 2 + (y - v) ** 2 + (z - w) ** 2
                for x in range(pb[0], pb[3] + 1)
                for y in range(pb[1], pb[4] + 1)
                for z in range(pb[2], pb[5] + 1)
                for u in range(qb[0], qb[3] + 1)
                for v in range(qb[1], qb[4] + 1)
                for w in range(qb[2], qb[5] + 1)
            )
            self.assertEqual(distance_module._gap2(pb, qb), expected)  # type: ignore[arg-type]
            self.assertEqual(distance_module._gap2(qb, pb), expected)  # type: ignore[arg-type]

    def test_node_lower_bounds_never_exceed_the_distance_of_their_faces(self) -> None:
        rng = random.Random(8)
        for _ in range(25):
            a, b = random_pair(rng)
            da, db = distance_module._MeshData(a), distance_module._MeshData(b)
            da.build()
            db.build()
            unit = max(da.unit, db.unit)
            sa, sb = (unit // da.unit).bit_length() - 1, (unit // db.unit).bit_length() - 1

            def faces_below(data: distance_module._MeshData, node: int) -> list[int]:
                found, stack = [], [node]
                while stack:
                    n = stack.pop()
                    children = data.children[n]
                    if children is None:
                        found.extend(data.leaves[n])
                    else:
                        stack.extend(children)
                return found

            values = {(i, j): face_pair_d2(a, i, b, j) for i in range(a.face_count) for j in range(b.face_count)}
            for na in range(len(da.boxes)):
                for nb in range(len(db.boxes)):
                    box_a = tuple(v << sa for v in da.boxes[na])
                    box_b = tuple(v << sb for v in db.boxes[nb])
                    lower = Fraction(distance_module._gap2(box_a, box_b), unit * unit)  # type: ignore[arg-type]
                    below = min(values[(i, j)] for i in faces_below(da, na) for j in faces_below(db, nb))
                    self.assertLessEqual(lower, below)

    def test_results_are_reduced_and_threshold_free(self) -> None:
        a, b = SPHERE, moved(SPHERE, 2.5, 0.25)
        default = minimum_distance(a, b)
        generous = minimum_distance(a, b, limits=ClearanceLimits(max_node_pairs=10**9, max_exact_tests=10**9, max_queue_entries=10**9))
        self.assertEqual(default, generous)
        n, d = default.exact_squared_distance  # type: ignore[misc]
        self.assertEqual(math.gcd(n, d), 1)
        self.assertEqual(exact(default), brute_force(a, b))
        self.assertEqual(face_pair_d2(a, default.closest_faces[0], b, default.closest_faces[1]), exact(default))  # type: ignore[index]

    def test_approximate_distance_is_correctly_rounded(self) -> None:
        rng = random.Random(11)
        cases = [(0, 1), (1, 1), (2, 1), (3, 4), (1, 3), (1, 2**2148), (10**600, 7), (2**2046, 1)]
        cases += [(rng.randint(1, 10**40), rng.randint(1, 10**40)) for _ in range(500)]
        for n, d in cases:
            q = Fraction(n, d)
            x = distance_module._approximate_sqrt((q.numerator, q.denominator))
            assert x is not None
            if x == 0.0:
                self.assertEqual(q, 0)
                continue
            # the nearest float: q lies between the squares of the midpoints to the neighbouring floats
            low = (Fraction(x) + Fraction(math.nextafter(x, 0.0))) / 2
            high = (Fraction(x) + Fraction(math.nextafter(x, math.inf))) / 2
            self.assertLessEqual(low * low, q, (n, d))
            self.assertLessEqual(q, high * high, (n, d))
        self.assertIsNone(distance_module._approximate_sqrt((2**2050, 1)))


# -- the hierarchy -----------------------------------------------------------------------------------------


class HierarchyTests(unittest.TestCase):
    def check(self, m: Mesh3D) -> distance_module._MeshData:
        data = distance_module._MeshData(m)
        data.build()
        count = len(data.boxes)
        self.assertLessEqual(count, 2 * m.face_count - 1)
        seen: list[int] = []
        for node in range(count):
            children = data.children[node]
            box = data.boxes[node]
            if children is None:
                self.assertTrue(1 <= len(data.leaves[node]) <= distance_module.LEAF_SIZE)
                seen.extend(data.leaves[node])
                for face in data.leaves[node]:
                    for i in m.faces[face].indices:
                        p = data.points[i]
                        self.assertTrue(all(box[k] <= p[k] <= box[k + 3] for k in range(3)))
            else:
                self.assertEqual(data.leaves[node], ())
                for child in children:
                    self.assertGreater(child, node)  # ids in creation order
                    inner = data.boxes[child]
                    self.assertTrue(all(box[k] <= inner[k] and inner[k + 3] <= box[k + 3] for k in range(3)))
        self.assertEqual(sorted(seen), list(range(m.face_count)))  # every face in exactly one leaf
        return data

    def test_structure_on_varied_meshes(self) -> None:
        rng = random.Random(1)
        meshes = [SPHERE, box(1, 1, 1), square(0.0), mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])]
        meshes += [random_soup(rng, n, (0.0, 0.0, 0.0), 0.5) for n in (1, 2, 5, 17, 40)]
        meshes += [scaled(SPHERE, 1e-300), scaled(SPHERE, 1e300), moved(SPHERE, 2.0**40)]
        for m in meshes:
            with self.subTest(faces=m.face_count):
                self.check(m)

    def test_a_single_face_is_one_leaf(self) -> None:
        data = self.check(mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)]))
        self.assertEqual((len(data.boxes), data.children, data.leaves), (1, [None], [(0,)]))

    def test_leaves_list_faces_in_canonical_order(self) -> None:
        data = self.check(SPHERE)
        keys = [tuple(sorted(data.points[i] for i in SPHERE.faces[f].indices)) for f in range(SPHERE.face_count)]
        for faces in data.leaves:
            self.assertEqual(list(faces), sorted(faces, key=lambda f: (keys[f], f)))

    def test_hierarchy_is_independent_of_input_order(self) -> None:
        rng = random.Random(5)
        base = self.check(SPHERE)
        for _ in range(3):
            other, old_of_new = shuffled(SPHERE, rng)
            data = self.check(other)
            self.assertEqual(data.boxes, base.boxes)
            self.assertEqual(data.children, base.children)
            self.assertEqual([[old_of_new[f] for f in leaf] for leaf in data.leaves], [list(leaf) for leaf in base.leaves])


# -- search ------------------------------------------------------------------------------------------------


class SearchTests(unittest.TestCase):
    def test_pops_are_best_first_and_every_pruned_pair_was_beaten(self) -> None:
        popped: list[tuple[int, int, int]] = []
        pruned: list[tuple[int, tuple[int, int]]] = []
        a, b = SPHERE, moved(SPHERE, 2.5, 0.25)
        with mock.patch.object(distance_module._Search, "popped", popped), mock.patch.object(distance_module._Search, "pruned", pruned):
            result = minimum_distance(a, b)
        self.assertEqual(len(popped), result.node_pairs)
        self.assertEqual(popped, sorted(popped))  # children are never closer than their parent: keys only increase
        self.assertGreater(len(pruned), 0)
        for bound, upper in pruned:
            self.assertGreaterEqual(Fraction(bound), Fraction(*upper))
        # the search did much less than every face pair
        self.assertLess(result.exact_tests, a.face_count * b.face_count // 20)

    def test_leaf_traversal_and_expansion_counts(self) -> None:
        one = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])
        result = minimum_distance(one, moved(one, 0, 0, 3))
        self.assertEqual((result.node_pairs, result.exact_tests, result.bvh_nodes, result.queue_peak), (1, 1, 2, 1))
        result = minimum_distance(one, box(1, 1, 1, (0, 0, 3)))  # 12 faces: root and 4 leaves of 3
        self.assertEqual(exact(result), Fraction(25, 4))
        self.assertGreater(result.node_pairs, 1)

    def test_equal_distance_candidates_resolve_deterministically(self) -> None:
        # Every face of the top of a is 1 below the bottom of b: many face pairs reach d2 = 1.
        a, b = box(2, 2, 2), box(2, 2, 2, (0, 0, 3))
        result = minimum_distance(a, b)
        self.assertEqual(exact(result), 1)
        rng = random.Random(9)
        for _ in range(5):
            sa, map_a = shuffled(a, rng)
            sb, map_b = shuffled(b, rng)
            other = minimum_distance(sa, sb)
            self.assertEqual(other.model_dump(exclude={"closest_faces"}), result.model_dump(exclude={"closest_faces"}))
            i, j = other.closest_faces  # type: ignore[misc]
            self.assertEqual((face_key(sa, i), face_key(sb, j)), (face_key(a, result.closest_faces[0]), face_key(b, result.closest_faces[1])))  # type: ignore[index]
            self.assertEqual((map_a[i], map_b[j]), result.closest_faces)

    def test_shuffled_inputs_give_identical_results(self) -> None:
        rng = random.Random(2)
        for _ in range(20):
            a, b = random_pair(rng)
            base = minimum_distance(a, b)
            sa, map_a = shuffled(a, rng)
            sb, map_b = shuffled(b, rng)
            other = minimum_distance(sa, sb)
            self.assertEqual(other.model_dump(exclude={"closest_faces"}), base.model_dump(exclude={"closest_faces"}))
            i, j = other.closest_faces  # type: ignore[misc]
            bi, bj = base.closest_faces  # type: ignore[misc]
            self.assertEqual((face_key(sa, i), face_key(sb, j)), (face_key(a, bi), face_key(b, bj)))

    def test_repeated_calls_and_swapped_arguments(self) -> None:
        a, b = SPHERE, moved(SPHERE, 2.25, -0.5, 0.125)
        first = minimum_distance(a, b)
        self.assertEqual(minimum_distance(a, b), first)
        session = ClearanceSession()
        self.assertEqual(session.measure(a, b), first)
        self.assertEqual(session.measure(a, b), first)  # cached hierarchies change no result
        swapped = minimum_distance(b, a)
        self.assertEqual(swapped.exact_squared_distance, first.exact_squared_distance)
        j, i = swapped.closest_faces  # type: ignore[misc]
        self.assertEqual(face_pair_d2(a, i, b, j), exact(first))

    def test_a_mesh_against_itself(self) -> None:
        self.assertEqual(exact(minimum_distance(SPHERE, SPHERE)), 0)


# -- references --------------------------------------------------------------------------------------------


class ReferenceTests(unittest.TestCase):
    def test_three_hundred_random_pairs_equal_the_brute_force(self) -> None:
        rng = random.Random(2024)
        zero = 0
        for index in range(300):
            a, b = random_pair(rng)
            result = minimum_distance(a, b)
            expected = brute_force(a, b)
            self.assertEqual(exact(result), expected, index)
            i, j = result.closest_faces  # type: ignore[misc]
            self.assertEqual(face_pair_d2(a, i, b, j), expected)
            zero += expected == 0
        self.assertGreater(zero, 20)
        self.assertLess(zero, 280)

    def test_random_pairs_equal_the_independent_reference(self) -> None:
        rng = random.Random(77)
        for index in range(150):
            a, b = random_pair(rng)
            self.assertEqual(exact(minimum_distance(a, b)), independent(a, b), index)


# -- limits ------------------------------------------------------------------------------------------------


def bracket(test: unittest.TestCase, result: DistanceAnalysis, true: Fraction) -> None:
    test.assertIsNotNone(result.lower_squared_distance)
    test.assertLessEqual(value(result.lower_squared_distance), true)
    if result.upper_squared_distance is not None:
        test.assertLessEqual(true, value(result.upper_squared_distance))


class LimitTests(unittest.TestCase):
    a = SPHERE
    b = moved(SPHERE, 2.5, 0.25)

    @classmethod
    def setUpClass(cls) -> None:
        cls.full = minimum_distance(cls.a, cls.b)
        cls.true = exact(cls.full)

    def run_with(self, **limits: int) -> DistanceAnalysis:
        return minimum_distance(self.a, self.b, limits=ClearanceLimits(**limits))

    def test_max_faces(self) -> None:
        self.assertEqual(self.run_with(max_faces=self.a.face_count), self.full)
        result = self.run_with(max_faces=self.a.face_count - 1)
        self.assertEqual((result.status, result.reason, result.lower_squared_distance, result.upper_squared_distance), (INDETERMINATE, R.FACE_LIMIT, (0, 1), None))

    def test_max_bvh_nodes_reserves_two_f_minus_one(self) -> None:
        need = 2 * self.a.face_count - 1 + 2 * self.b.face_count - 1
        self.assertEqual(self.run_with(max_bvh_nodes=need), self.full)
        result = self.run_with(max_bvh_nodes=need - 1)
        self.assertEqual((result.status, result.reason, result.lower_squared_distance, result.bvh_nodes), (INDETERMINATE, R.MEMORY_BUDGET, (0, 1), 0))

    def test_max_node_pairs(self) -> None:
        self.assertEqual(self.run_with(max_node_pairs=self.full.node_pairs), self.full)
        result = self.run_with(max_node_pairs=self.full.node_pairs - 1)
        self.assertEqual((result.status, result.reason), (INDETERMINATE, R.WORK_BUDGET))
        self.assertEqual(result.node_pairs, self.full.node_pairs - 1)
        bracket(self, result, self.true)

    def test_max_exact_tests(self) -> None:
        self.assertEqual(self.run_with(max_exact_tests=self.full.exact_tests), self.full)
        result = self.run_with(max_exact_tests=self.full.exact_tests - 1)
        self.assertEqual((result.status, result.reason), (INDETERMINATE, R.WORK_BUDGET))
        self.assertLess(result.exact_tests, self.full.exact_tests)
        bracket(self, result, self.true)

    def test_max_queue_entries(self) -> None:
        self.assertEqual(self.run_with(max_queue_entries=self.full.queue_peak), self.full)
        result = self.run_with(max_queue_entries=self.full.queue_peak - 1)
        self.assertEqual((result.status, result.reason), (INDETERMINATE, R.MEMORY_BUDGET))
        self.assertLessEqual(result.queue_peak, self.full.queue_peak - 1)
        bracket(self, result, self.true)
        tiny = self.run_with(max_queue_entries=1)  # the root pair cannot even be split
        self.assertEqual((tiny.reason, tiny.node_pairs, tiny.upper_squared_distance), (R.MEMORY_BUDGET, 0, None))
        bracket(self, tiny, self.true)
        self.assertGreater(value(tiny.lower_squared_distance), 0)  # the root boxes' bound

    def test_max_rational_bits(self) -> None:
        (_, _), _, bits = _distance.scale_pair([(v.x, v.y, v.z) for v in self.a.vertices], [(v.x, v.y, v.z) for v in self.b.vertices])
        need = _distance.rational_bits_bound(bits)
        self.assertEqual(self.run_with(max_rational_bits=need), self.full)
        result = self.run_with(max_rational_bits=need - 1)
        self.assertEqual(
            (result.status, result.reason, result.lower_squared_distance, result.upper_squared_distance, result.node_pairs, result.bvh_nodes),
            (INDETERMINATE, R.NUMERIC_RANGE, (0, 1), None, 0, 0),
        )

    def test_extreme_coordinates_reach_the_default_bit_limit(self) -> None:
        a = mesh([(5e-324, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])
        b = mesh([(1e300, 0, 0), (1e300, 1, 0), (1e300, 0, 1)], [(0, 1, 2)])
        result = minimum_distance(a, b)
        self.assertEqual((result.status, result.reason), (INDETERMINATE, R.NUMERIC_RANGE))
        self.assertEqual(exact(minimum_distance(a, b, limits=ClearanceLimits(max_rational_bits=10**6))), (Fraction(1e300) - 1) ** 2)

    def test_every_budget_value_gives_valid_bounds(self) -> None:
        for field, total in (("max_node_pairs", self.full.node_pairs), ("max_exact_tests", self.full.exact_tests), ("max_queue_entries", self.full.queue_peak)):
            for limit in sorted({1, 2, 3, total // 4, total // 2, total - 2, total - 1, total}):
                if limit < 1:
                    continue
                with self.subTest(field=field, limit=limit):
                    result = self.run_with(**{field: limit})
                    bracket(self, result, self.true)
                    if result.status is COMPLETE:
                        self.assertEqual(result, self.full)
                    else:
                        self.assertIsNone(result.exact_squared_distance)
                        self.assertIsNone(result.approximate_distance)
                        if result.upper_squared_distance is not None:
                            i, j = result.closest_faces  # type: ignore[misc]
                            self.assertEqual(face_pair_d2(self.a, i, self.b, j), value(result.upper_squared_distance))

    def test_a_partial_upper_bound_can_already_be_exact(self) -> None:
        # Stopped before the proof: U2 may equal d2, but the result does not claim it.
        result = self.run_with(max_node_pairs=self.full.node_pairs - 1)
        self.assertIsNone(result.exact_squared_distance)
        self.assertEqual(result.status, INDETERMINATE)


# -- session -----------------------------------------------------------------------------------------------


class SessionTests(unittest.TestCase):
    def test_counters_are_the_sums_of_the_measurements(self) -> None:
        session = ClearanceSession()
        pairs = [(SPHERE, moved(SPHERE, 2.5)), (box(1, 1, 1), box(1, 1, 1, (3, 0, 0))), (SPHERE, moved(SPHERE, 0, 3))]
        results = [session.measure(a, b) for a, b in pairs]
        self.assertEqual(session.node_pairs, sum(r.node_pairs for r in results))
        self.assertEqual(session.exact_tests, sum(r.exact_tests for r in results))
        # SPHERE's hierarchy is built once; the other four meshes once each
        built = {id(m): r for (a, b), r in zip(pairs, results) for m in (a, b)}
        self.assertEqual(len(built), 5)
        self.assertEqual(session.bvh_nodes, results[0].bvh_nodes + results[1].bvh_nodes + results[2].bvh_nodes // 2)

    def test_shared_budget_is_spent_in_order(self) -> None:
        a, b = SPHERE, moved(SPHERE, 2.5)
        c, d = box(1, 1, 1), box(1, 1, 1, (3, 0, 0))
        first, second = minimum_distance(a, b), minimum_distance(c, d)
        exactly = ClearanceSession(ClearanceLimits(max_exact_tests=first.exact_tests + second.exact_tests))
        self.assertEqual(exactly.measure(a, b), first)
        self.assertEqual(exactly.measure(c, d), second)
        short = ClearanceSession(ClearanceLimits(max_exact_tests=first.exact_tests + second.exact_tests - 1))
        self.assertEqual(short.measure(a, b), first)
        stopped = short.measure(c, d)
        self.assertEqual((stopped.status, stopped.reason), (INDETERMINATE, R.WORK_BUDGET))
        bracket(self, stopped, exact(second))
        again = short.measure(c, d)  # the budget stays spent
        self.assertEqual(again.reason, R.WORK_BUDGET)

    def test_queue_budget_is_per_measurement(self) -> None:
        a, b = SPHERE, moved(SPHERE, 2.5)
        full = minimum_distance(a, b)
        session = ClearanceSession(ClearanceLimits(max_queue_entries=full.queue_peak))
        self.assertEqual(session.measure(a, b), full)
        self.assertEqual(session.measure(a, b), full)

    def test_node_budget_is_shared_and_cached_hierarchies_cost_nothing(self) -> None:
        a, b, c = SPHERE, moved(SPHERE, 2.5), moved(SPHERE, 0, 2.5)
        need = 2 * SPHERE.face_count - 1
        session = ClearanceSession(ClearanceLimits(max_bvh_nodes=2 * need))
        self.assertEqual(session.measure(a, b).status, COMPLETE)
        built = session.bvh_nodes
        self.assertEqual(session.measure(b, a).status, COMPLETE)  # cached: nothing more is built
        self.assertEqual(session.bvh_nodes, built)
        self.assertLess(built, need)  # the nodes built are charged, not the reservation
        self.assertEqual(session.measure(a, c).status, COMPLETE)  # only c is new: built + need <= 2 * need
        self.assertEqual(session.bvh_nodes, built + built // 2)
        # The reservation for new hierarchies is checked against what the session has already charged.
        d, e = moved(SPHERE, 9.0), moved(SPHERE, 0, 9.0)
        enough = ClearanceSession(ClearanceLimits(max_bvh_nodes=built + 2 * need))
        self.assertEqual(enough.measure(a, b).status, COMPLETE)
        self.assertEqual(enough.measure(d, e).status, COMPLETE)
        short = ClearanceSession(ClearanceLimits(max_bvh_nodes=built + 2 * need - 1))
        self.assertEqual(short.measure(a, b).status, COMPLETE)
        result = short.measure(d, e)
        self.assertEqual((result.reason, result.bvh_nodes, short.bvh_nodes), (R.MEMORY_BUDGET, 0, built))

    def test_no_state_leaks_between_sessions(self) -> None:
        a, b = SPHERE, moved(SPHERE, 2.5)
        exhausted = ClearanceSession(ClearanceLimits(max_exact_tests=5))
        self.assertEqual(exhausted.measure(a, b).reason, R.WORK_BUDGET)
        fresh = ClearanceSession(ClearanceLimits(max_exact_tests=10**6))
        self.assertEqual(fresh.measure(a, b), minimum_distance(a, b))
        self.assertEqual(ClearanceSession().measure(a, b), minimum_distance(a, b))

    def test_an_equal_mesh_that_is_a_different_object_is_prepared_separately(self) -> None:
        session = ClearanceSession()
        a = box(1, 1, 1)
        session.measure(a, box(1, 1, 1, (3, 0, 0)))
        before = session.bvh_nodes
        copy = box(1, 1, 1)
        session.measure(copy, box(1, 1, 1, (3, 0, 0)))
        self.assertGreater(session.bvh_nodes, before)


def _benchmark_module():  # type: ignore[no-untyped-def]
    """``benchmarks/clearance_distance_benchmark.py``, whose fixture builders the adversarial tests reuse."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "benchmarks" / "clearance_distance_benchmark.py"
    spec = importlib.util.spec_from_file_location("clearance_distance_benchmark", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AdversarialFixtureTests(unittest.TestCase):
    """Requirement 10.4: the design's adversarial fixtures, through ``minimum_distance`` with the default limits.

    Each must give the exact ``d2 = 1`` or ``indeterminate`` with bounds around 1, and never a satisfied clearance that
    was not proven. Work counters are not compared: the cylinder's coordinates come from ``math.sin``/``math.cos``
    (the platform's C library), and the counters are a measurement, not a contract.
    """

    BENCHMARK = _benchmark_module()

    def check(self, name: str, faces: int) -> None:
        from shapein3d.geometry import InterferenceKind
        from shapein3d.verification.clearance import ClearanceOutcome, decide

        a, b = self.BENCHMARK.fixtures(name)
        self.assertEqual((a.face_count, b.face_count), (faces, faces))
        result = minimum_distance(a, b)
        if result.status is COMPLETE:
            self.assertEqual((result.exact_squared_distance, result.approximate_distance), ((1, 1), 1.0))
            i, j = result.closest_faces  # type: ignore[misc]
            self.assertEqual(face_pair_d2(a, i, b, j), 1)
        else:
            bracket(self, result, Fraction(1))
        # equality satisfies; anything above 1 mm is never satisfied, complete or not
        for r2, forbidden in (((1, 1), ClearanceOutcome.VIOLATED), ((10**30 + 1, 10**30), ClearanceOutcome.SATISFIED)):
            self.assertIsNot(decide(InterferenceKind.SEPARATE, result, r2), forbidden)
        # a search stopped early keeps valid bounds and proves nothing it cannot
        stopped = minimum_distance(a, b, limits=ClearanceLimits(max_node_pairs=50))
        self.assertEqual((stopped.status, stopped.reason), (INDETERMINATE, R.WORK_BUDGET))
        bracket(self, stopped, Fraction(1))
        self.assertIsNot(decide(InterferenceKind.SEPARATE, stopped, (10**30 + 1, 10**30)), ClearanceOutcome.SATISFIED)

    def test_parallel_plates_offset_by_half_a_cell(self) -> None:
        a, b = self.BENCHMARK.fixtures("plates")
        self.assertEqual({v.z for v in a.vertices} | {v.z for v in b.vertices}, {0.0, 1.0})  # exactly 1 mm apart
        self.assertEqual(min(v.x for v in b.vertices) - min(v.x for v in a.vertices), 0.5)  # offset by half a cell
        self.check("plates", 7_200)

    def test_coaxial_cylinders_end_to_end(self) -> None:
        a, b = self.BENCHMARK.fixtures("cylinders")
        self.assertEqual(min(v.z for v in b.vertices) - max(v.z for v in a.vertices), 1.0)  # an exact 1 mm gap
        self.check("cylinders", 1_024)


class HeapOrderTests(unittest.TestCase):
    def test_queue_keys_are_integers_and_node_ids(self) -> None:
        pushed: list[tuple[int, int, int]] = []
        original = heapq.heappush

        def record(heap: list[tuple[int, int, int]], item: tuple[int, int, int]) -> None:
            pushed.append(item)
            original(heap, item)

        with mock.patch.object(distance_module.heapq, "heappush", record):
            minimum_distance(SPHERE, moved(SPHERE, 2.5))
        self.assertTrue(pushed)
        for item in pushed:
            self.assertEqual([type(v) for v in item], [int, int, int])


if __name__ == "__main__":
    unittest.main()
