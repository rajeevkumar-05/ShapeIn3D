"""shapein3d.parts: building parts from blocks. Offline; most tests need the geometry-mesh extra."""

import importlib.util
import math
import unittest
from typing import Any
from unittest import mock

from shapein3d.contracts import Vector3D
from shapein3d.geometry import (
    GeometryKernelError,
    GeometryKernelErrorCode,
    Mesh3D,
    PointLocation,
    analyze_self_intersections,
    canonical_mesh_bytes,
    locate_point,
    measure_mesh,
    tessellate_box,
)
from shapein3d.parts import ProblemCode, _build, build_design, load_design
from shapein3d.parts._build import COS_HALF_SIDE, block_meshes, solid_problems
from shapein3d.verification import CheckCode, CheckStatus, check_mesh_integrity

ENGINES = all(importlib.util.find_spec(name) is not None for name in ("numpy", "trimesh", "manifold3d"))
NEEDS_ENGINES = unittest.skipUnless(ENGINES, "needs the geometry-mesh extra (numpy, trimesh, manifold3d)")
P = ProblemCode
TOLERANCE = 0.01


def part(*features: dict[str, object]) -> dict[str, object]:
    return {"name": "test", "parts": [{"name": "body", "features": list(features)}]}


def build(*features: dict[str, object]) -> Mesh3D:
    result = build_design(part(*features))
    assert result.ok, result.problems
    return result.parts["body"]


def bounds(mesh: Mesh3D) -> tuple[float, ...]:
    box = mesh.bounds
    assert box is not None
    return (*box.min_corner.to_tuple(), *box.max_corner.to_tuple())


def volume(mesh: Mesh3D) -> float:
    measured = measure_mesh(mesh).signed_volume
    assert measured is not None
    return measured


def polygon_area(diameter: float) -> float:
    """The area of the 64-sided polygon drawn around a circle of ``diameter``."""
    return 64 * (diameter / 2) ** 2 * math.tan(math.pi / 64)


def genus(mesh: Mesh3D) -> int:
    """The number of through-holes of a closed, connected mesh, from its Euler characteristic."""
    edges = {tuple(sorted(pair)) for face in mesh.faces for pair in ((face.v0, face.v1), (face.v1, face.v2), (face.v2, face.v0))}
    used = {index for face in mesh.faces for index in face.indices}
    return (2 - (len(used) - len(edges) + mesh.face_count)) // 2


def where(mesh: Mesh3D, x: float, y: float, z: float) -> PointLocation:
    return locate_point(mesh, Vector3D(x=x, y=y, z=z))


@NEEDS_ENGINES
class EachBlockTests(unittest.TestCase):
    """Each block alone gives one closed solid with the bounding box asked for, within 0.01 mm."""

    JOINS = {
        "box": ({"block": "box", "size": [20, 10, 5], "at": [1, 2, 3]}, (-9, -3, 3, 11, 7, 8)),
        "box turned": ({"block": "box", "size": [20, 10, 5], "at": [0, 0, 0], "yaw": 90}, (-5, -10, 0, 5, 10, 5)),
        "cylinder": ({"block": "cylinder", "diameter": 10, "height": 4, "at": [0, 0, 0]}, (-5, -5, 0, 5, 5, 4)),
        "large cylinder": ({"block": "cylinder", "diameter": 100, "height": 2, "at": [0, 0, 1]}, (-50, -50, 1, 50, 50, 3)),
        "tube": ({"block": "tube", "outer": 20, "inner": 16, "height": 30, "at": [0, 0, 0]}, (-10, -10, 0, 10, 10, 30)),
        "shell": ({"block": "shell", "size": [60, 40, 30], "wall": 2, "at": [0, 0, 0]}, (-30, -20, 0, 30, 20, 30)),
        "arm": ({"block": "arm", "from": [0, 0], "to": [30, 40], "width": 6, "height": 4, "z": 1}, (-2.4, -1.8, 1, 32.4, 41.8, 5)),
        "standoff": ({"block": "standoff", "outer": 7, "hole": 3, "height": 8, "at": [5, 5, 0]}, (1.5, 1.5, 0, 8.5, 8.5, 8)),
    }
    CUTS = {
        "hole": ({"block": "hole", "diameter": 5, "depth": 10, "at": [0, 0, 0]}, (-2.5, -2.5, 0, 2.5, 2.5, 10)),
        "hole x": ({"block": "hole", "axis": "x", "diameter": 4, "depth": 20, "at": [-10, 0, 5]}, (-10, -2, 3, 10, 2, 7)),
        "hole y": ({"block": "hole", "axis": "y", "diameter": 4, "depth": 20, "at": [0, -10, 5]}, (-2, -10, 3, 2, 10, 7)),
        "slot": ({"block": "slot", "length": 12, "width": 4, "depth": 10, "at": [0, 0, 0]}, (-6, -2, 0, 6, 2, 10)),
        "slot turned": ({"block": "slot", "length": 12, "width": 4, "depth": 10, "at": [0, 0, 0], "yaw": 90}, (-2, -6, 0, 2, 6, 10)),
        "cutout": ({"block": "cutout", "size": [6, 8, 10], "at": [1, 1, 0]}, (-2, -3, 0, 4, 5, 10)),
    }

    def assert_box(self, mesh: Mesh3D, expected: tuple[float, ...]) -> None:
        for got, want in zip(bounds(mesh), expected, strict=True):
            self.assertAlmostEqual(got, want, delta=TOLERANCE)

    def test_each_join_alone_is_a_closed_solid_of_the_expected_size(self) -> None:
        for name, (feature, expected) in self.JOINS.items():
            with self.subTest(block=name):
                mesh = build(feature)
                report = check_mesh_integrity(mesh)
                self.assertTrue(report.verified, report.failed + report.not_run)
                self.assert_box(mesh, expected)

    def test_each_cut_alone_is_a_closed_solid_of_the_expected_size(self) -> None:
        for name, (feature, expected) in self.CUTS.items():
            with self.subTest(block=name):
                (mesh,) = block_meshes(load_design(part(feature)).parts[0].features[0])
                self.assertEqual(check_mesh_integrity(mesh).outcome.value, "verified")
                self.assert_box(mesh, expected)

    def test_round_blocks_are_drawn_around_the_circle(self) -> None:
        (mesh,) = block_meshes(load_design(part({"block": "cylinder", "diameter": 10, "height": 1, "at": [0, 0, 0]})).parts[0].features[0])
        radii = {round(math.hypot(v.x, v.y), 9) for v in mesh.vertices if (v.x, v.y) != (0.0, 0.0)}
        self.assertEqual(radii, {round(5 / COS_HALF_SIDE, 9)})
        self.assertAlmostEqual(volume(mesh), polygon_area(10), delta=1e-9)
        self.assertGreater(polygon_area(10), math.pi * 25)  # never smaller than the circle


@NEEDS_ENGINES
class RepeatTests(unittest.TestCase):
    def test_repeat_by_step(self) -> None:
        feature = {"block": "cylinder", "diameter": 10, "height": 4, "at": [0, 0, 0], "repeat": {"count": 3, "step": [20, 0, 1]}}
        copies = block_meshes(load_design(part(feature)).parts[0].features[0])
        self.assertEqual([round(bounds(m)[0], 6) for m in copies], [-5, 15, 35])
        self.assertEqual([round(bounds(m)[2], 6) for m in copies], [0, 1, 2])
        mesh = build(feature)
        self.assertAlmostEqual(volume(mesh), 3 * 4 * polygon_area(10), delta=1e-6)
        for got, want in zip(bounds(mesh), (-5, -5, 0, 45, 5, 6), strict=True):
            self.assertAlmostEqual(got, want, delta=TOLERANCE)

    def test_repeat_around_turns_each_copy(self) -> None:
        feature = {"block": "box", "size": [10, 4, 2], "at": [20, 0, 0], "repeat": {"count": 4, "around": [0, 0]}}
        copies = block_meshes(load_design(part(feature)).parts[0].features[0])
        expected = [(15, -2, 25, 2), (-2, 15, 2, 25), (-25, -2, -15, 2), (-2, -25, 2, -15)]
        for mesh, (x0, y0, x1, y1) in zip(copies, expected, strict=True):
            box = bounds(mesh)
            for got, want in zip((box[0], box[1], box[3], box[4]), (x0, y0, x1, y1), strict=True):
                self.assertAlmostEqual(got, want, delta=1e-9)
        self.assertAlmostEqual(volume(build(feature)), 4 * 10 * 4 * 2, delta=1e-6)

    def test_repeat_around_another_centre(self) -> None:
        feature = {"block": "cylinder", "diameter": 2, "height": 1, "at": [15, 10, 0], "repeat": {"count": 3, "around": [10, 10]}}
        centres = [((b[0] + b[3]) / 2, (b[1] + b[4]) / 2) for b in map(bounds, block_meshes(load_design(part(feature)).parts[0].features[0]))]
        angles = [round(math.degrees(math.atan2(y - 10, x - 10))) % 360 for x, y in centres]
        self.assertEqual(angles, [0, 120, 240])


@NEEDS_ENGINES
class ShapeTests(unittest.TestCase):
    def test_a_shell_has_the_inner_pocket_asked_for(self) -> None:
        mesh = build({"block": "shell", "size": [60, 40, 30], "wall": 2, "at": [0, 0, 0]})
        self.assertAlmostEqual(volume(mesh), 60 * 40 * 30 - 56 * 36 * 28, delta=1e-6)
        self.assertEqual(where(mesh, 0, 0, 1), PointLocation.INSIDE)  # the floor, 2 mm thick
        self.assertEqual(where(mesh, 0, 0, 2.05), PointLocation.OUTSIDE)  # the pocket starts at z = 2
        self.assertEqual(where(mesh, 28.05, 0, 15), PointLocation.INSIDE)  # the wall, from x = 28 to 30
        self.assertEqual(where(mesh, 27.95, 0, 15), PointLocation.OUTSIDE)
        self.assertEqual(where(mesh, 0, 0, 30), PointLocation.OUTSIDE)  # open at the top

    def test_a_hole_through_a_box_is_a_through_hole(self) -> None:
        mesh = build({"block": "box", "size": [20, 20, 10], "at": [0, 0, 0]}, {"block": "hole", "diameter": 5, "depth": 10, "at": [0, 0, 0]})
        self.assertEqual(check_mesh_integrity(mesh).outcome.value, "verified")
        self.assertAlmostEqual(volume(mesh), 20 * 20 * 10 - polygon_area(5) * 10, delta=1e-6)
        self.assertEqual(genus(mesh), 1)
        for z in (0.0, 5.0, 10.0):  # no skin left at either end
            self.assertEqual(where(mesh, 0, 0, z), PointLocation.OUTSIDE)
        self.assertEqual(bounds(mesh), (-10, -10, 0, 10, 10, 10))

    def test_horizontal_holes_and_slots_go_through(self) -> None:
        wall = {"block": "box", "size": [20, 20, 10], "at": [0, 0, 0]}
        for cut in (
            {"block": "hole", "axis": "x", "diameter": 4, "depth": 20, "at": [-10, 0, 5]},
            {"block": "hole", "axis": "y", "diameter": 4, "depth": 20, "at": [0, -10, 5]},
            {"block": "slot", "length": 12, "width": 4, "depth": 10, "at": [0, 0, 0], "yaw": 30},
            {"block": "cutout", "size": [6, 6, 10], "at": [0, 0, 0]},
        ):
            with self.subTest(cut=cut["block"]):
                mesh = build(wall, cut)
                self.assertEqual(check_mesh_integrity(mesh).outcome.value, "verified")
                self.assertEqual(genus(mesh), 1)

    def test_a_blind_hole_stops_where_asked(self) -> None:
        mesh = build({"block": "box", "size": [20, 20, 10], "at": [0, 0, 0]}, {"block": "hole", "diameter": 5, "depth": 4, "at": [0, 0, 6]})
        self.assertEqual(genus(mesh), 0)
        self.assertEqual(where(mesh, 0, 0, 5.9), PointLocation.INSIDE)
        self.assertEqual(where(mesh, 0, 0, 6.1), PointLocation.OUTSIDE)
        self.assertAlmostEqual(volume(mesh), 20 * 20 * 10 - polygon_area(5) * 4, delta=1e-6)

    def test_a_box_resting_on_a_box_is_one_solid_without_self_intersection(self) -> None:
        mesh = build({"block": "box", "size": [20, 20, 10], "at": [0, 0, 0]}, {"block": "box", "size": [10, 10, 10], "at": [0, 0, 10]})
        self.assertTrue(analyze_self_intersections(mesh).is_verified_crossing_free)
        report = check_mesh_integrity(mesh)
        self.assertTrue(report.verified, report.failed)
        single = report.get(CheckCode.SINGLE_COMPONENT)
        assert single is not None
        self.assertIs(single.status, CheckStatus.PASSED)
        self.assertEqual(bounds(mesh)[5], 20.0)  # the top stays exactly where it was asked
        self.assertAlmostEqual(volume(mesh), 20 * 20 * 10 + 10 * 10 * 10, delta=1e-6)

    def test_standoffs_on_a_shell_floor_keep_blind_holes(self) -> None:
        mesh = build(
            {"block": "shell", "size": [60, 40, 20], "wall": 2, "at": [0, 0, 0]},
            {"block": "standoff", "outer": 7, "hole": 3, "height": 6, "at": [-20, -10, 2], "repeat": {"count": 2, "step": [40, 0, 0]}},
        )
        self.assertEqual(check_mesh_integrity(mesh).outcome.value, "verified")
        self.assertEqual(where(mesh, -20, -10, 1), PointLocation.INSIDE)  # the floor under the hole is kept
        self.assertEqual(where(mesh, -20, -10, 4), PointLocation.OUTSIDE)  # the screw hole
        self.assertEqual(where(mesh, -23, -10, 4), PointLocation.INSIDE)  # the post's wall


@NEEDS_ENGINES
class AdjustmentTests(unittest.TestCase):
    """Which blocks are built 0.001 mm lower (joins resting on joins) or 0.01 mm longer (cuts ending on a surface)."""

    BOX = {"block": "box", "size": [20, 20, 10], "at": [0, 0, 0]}

    def adjusted(self, *features: dict[str, object]) -> set[tuple[str, float, float]]:
        calls: list[tuple[str, float, float]] = []
        original = _build._local

        def spy(block: Any, below: float, above: float, engine: Any) -> Mesh3D:
            calls.append((block.block, below, above))
            return original(block, below, above, engine)

        with mock.patch.object(_build, "_local", spy):
            result = build_design(part(*features))
        self.assertTrue(result.ok, result.problems)
        return {call for call in calls if call[1:] != (0.0, 0.0)}

    def test_a_join_resting_on_a_join_starts_lower(self) -> None:
        upper = {"block": "cylinder", "diameter": 6, "height": 5, "at": [0, 0, 10]}
        self.assertEqual(self.adjusted(self.BOX, upper), {("cylinder", _build.JOIN_OVERLAP, 0.0)})

    def test_a_join_resting_on_a_shell_floor_starts_lower(self) -> None:
        shell = {"block": "shell", "size": [40, 40, 20], "wall": 2, "at": [0, 0, 0]}
        self.assertEqual(self.adjusted(shell, {"block": "box", "size": [4, 4, 4], "at": [0, 0, 2]}), {("box", _build.JOIN_OVERLAP, 0.0)})

    def test_joins_side_by_side_or_overlapping_are_not_moved(self) -> None:
        self.assertEqual(self.adjusted(self.BOX, {"block": "box", "size": [5, 5, 10], "at": [12.5, 0, 0]}), set())
        self.assertEqual(self.adjusted(self.BOX, {"block": "box", "size": [5, 5, 10], "at": [0, 0, 5]}), set())
        self.assertEqual(self.adjusted(self.BOX, {"block": "box", "size": [5, 5, 5], "at": [30, 0, 10]}), set())  # no overlap

    def test_cuts_ending_on_a_surface_go_beyond_it(self) -> None:
        over = _build.CUT_OVERSHOOT
        cases = [
            ({"block": "hole", "diameter": 5, "depth": 10, "at": [0, 0, 0]}, {("hole", over, over)}),
            ({"block": "hole", "diameter": 5, "depth": 4, "at": [0, 0, 6]}, {("hole", 0.0, over)}),
            ({"block": "hole", "diameter": 5, "depth": 4, "at": [0, 0, 0]}, {("hole", over, 0.0)}),
            ({"block": "hole", "diameter": 5, "depth": 4, "at": [0, 0, 3]}, set()),
            ({"block": "hole", "axis": "x", "diameter": 4, "depth": 20, "at": [-10, 0, 5]}, {("hole", over, over)}),
            ({"block": "hole", "axis": "y", "diameter": 4, "depth": 8, "at": [0, 2, 5]}, {("hole", 0.0, over)}),
            ({"block": "slot", "length": 12, "width": 4, "depth": 10, "at": [0, 0, 0], "yaw": 30}, {("slot", over, over)}),
            ({"block": "cutout", "size": [30, 4, 3], "at": [0, 0, 7]}, {("cutout", 0.0, over)}),
        ]
        for cut, expected in cases:
            with self.subTest(cut=cut):
                self.assertEqual(self.adjusted(self.BOX, cut), expected)

    def test_a_cut_ending_on_a_raised_join_goes_beyond_its_top(self) -> None:
        raised = {"block": "box", "size": [10, 10, 5], "at": [0, 0, 10]}
        self.assertEqual(
            self.adjusted(self.BOX, raised, {"block": "hole", "diameter": 3, "depth": 15, "at": [0, 0, 0]}),
            {("box", _build.JOIN_OVERLAP, 0.0), ("hole", _build.CUT_OVERSHOOT, _build.CUT_OVERSHOOT)},
        )


@NEEDS_ENGINES
class DeterminismTests(unittest.TestCase):
    def test_the_same_design_gives_byte_identical_meshes(self) -> None:
        data = {
            "name": "pen_holder",
            "components": [{"name": "pen", "shape": "cylinder", "diameter": 10, "height": 140, "at": [18, 0, 3], "source": "catalogue/EV1_pen.json"}],
            "parts": [
                {
                    "name": "body",
                    "features": [
                        {"block": "shell", "size": [60, 40, 50], "wall": 2, "at": [0, 0, 0], "yaw": 15},
                        {"block": "tube", "outer": 14, "inner": 11, "height": 48, "at": [18, 0, 2]},
                        {"block": "arm", "from": [-28, -18], "to": [28, 18], "width": 3, "height": 2, "z": 2},
                        {"block": "hole", "diameter": 3, "depth": 2, "at": [-20, 0, 0], "repeat": {"count": 3, "step": [10, 0, 0]}},
                        {"block": "slot", "length": 10, "width": 3, "depth": 2, "at": [0, 12, 0], "yaw": 45},
                    ],
                }
            ],
        }
        first, second = build_design(data), build_design(data)
        self.assertTrue(first.ok, first.problems)
        for name in ("body",):
            self.assertEqual(canonical_mesh_bytes(first.parts[name]), canonical_mesh_bytes(second.parts[name]))
        self.assertEqual(canonical_mesh_bytes(first.components["pen"]), canonical_mesh_bytes(second.components["pen"]))
        self.assertEqual(check_mesh_integrity(first.parts["body"]).outcome.value, "verified")


@NEEDS_ENGINES
class BuildProblemTests(unittest.TestCase):
    BOX = {"block": "box", "size": [20, 20, 10], "at": [0, 0, 0]}

    def codes(self, *features: dict[str, object]) -> list[tuple[ProblemCode, str]]:
        result = build_design(part(*features))
        self.assertNotIn("body", result.parts)
        return [(p.code, p.path) for p in result.problems]

    def test_a_cut_that_touches_no_join(self) -> None:
        far = {"block": "hole", "diameter": 3, "depth": 3, "at": [50, 0, 0]}
        self.assertEqual(self.codes(self.BOX, far), [(P.CUT_TOUCHES_NOTHING, "parts[0].features[1]")])
        on_top = {"block": "cutout", "size": [4, 4, 4], "at": [0, 0, 10]}
        self.assertEqual(self.codes(self.BOX, on_top), [(P.CUT_TOUCHES_NOTHING, "parts[0].features[1]")])

    def test_only_the_copies_that_miss_are_reported(self) -> None:
        holes = {"block": "hole", "diameter": 3, "depth": 10, "at": [-5, 0, 0], "repeat": {"count": 3, "step": [15, 0, 0]}}
        result = build_design(part(self.BOX, holes))
        (problem,) = result.problems
        self.assertEqual(problem.code, P.CUT_TOUCHES_NOTHING)
        self.assertIn("copy 3 of 3", problem.text)

    def test_a_part_that_ends_up_empty(self) -> None:
        everything = {"block": "cutout", "size": [30, 30, 20], "at": [0, 0, -5]}
        self.assertEqual(self.codes(self.BOX, everything), [(P.EMPTY_PART, "parts[0]")])

    def test_a_part_that_is_not_closed(self) -> None:
        box = tessellate_box(1, 1, 1)
        open_box = box.model_copy(update={"faces": box.faces[2:]})
        (problem,) = solid_problems(Mesh3D.model_validate(open_box.model_dump()), "body", "parts[0]")
        self.assertEqual((problem.code, problem.path), (P.PART_NOT_CLOSED, "parts[0]"))
        self.assertIn("open edges", problem.text)
        self.assertEqual(solid_problems(box, "body", "parts[0]"), [])

    def test_only_the_part_with_a_problem_is_left_out(self) -> None:
        data = {
            "name": "test",
            "parts": [
                {"name": "good", "features": [self.BOX]},
                {"name": "bad", "features": [self.BOX, {"block": "hole", "diameter": 3, "depth": 3, "at": [50, 0, 0]}]},
            ],
        }
        result = build_design(data)
        self.assertEqual(list(result.parts), ["good"])
        self.assertEqual([p.path for p in result.problems], ["parts[1].features[1]"])

    def test_a_missing_engine_is_a_problem(self) -> None:
        unavailable = GeometryKernelError(GeometryKernelErrorCode.KERNEL_UNAVAILABLE)
        with mock.patch("shapein3d.parts._build.TrimeshManifoldKernel", side_effect=unavailable):
            result = build_design(part(self.BOX, {"block": "hole", "diameter": 3, "depth": 10, "at": [0, 0, 0]}))
            single = build_design(part(self.BOX))
        self.assertEqual([p.code for p in result.problems], [P.ENGINE_UNAVAILABLE])
        self.assertIn("geometry-mesh", result.problems[0].text)
        self.assertTrue(single.ok)  # one box needs no Boolean

    def test_an_engine_failure_is_a_problem(self) -> None:
        failure = GeometryKernelError(GeometryKernelErrorCode.KERNEL_EXECUTION_FAILED)
        with mock.patch("shapein3d.parts._build.apply_mesh_boolean", side_effect=failure):
            result = build_design(part(self.BOX, {"block": "hole", "diameter": 3, "depth": 10, "at": [0, 0, 0]}))
        self.assertEqual([(p.code, p.path) for p in result.problems], [(P.BUILD_FAILED, "parts[0]")])


if __name__ == "__main__":
    unittest.main()
