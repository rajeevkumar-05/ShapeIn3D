"""shapein3d.parts: check_design and its rules. Offline, no API key; designs that build need the geometry-mesh extra."""

import importlib.util
import math
import unittest
from typing import Any
from unittest import mock

from shapein3d.geometry import (
    ClearanceLimits,
    GeometryKernelError,
    GeometryKernelErrorCode,
    InterferenceLimits,
    merge_meshes,
    minimum_distance,
    tessellate_box,
)
from shapein3d.parts import RULES, BuildResult, CheckReport, Finding, RuleInfo, _check, check_design
from shapein3d.parts._check import STRENGTH_ADVICE
from shapein3d.parts._measure import Solid, pieces, signed_volume
from shapein3d.verification import AssemblySpec, check_mesh_integrity, verify_assembly

ENGINES = all(importlib.util.find_spec(name) is not None for name in ("numpy", "trimesh", "manifold3d"))
NEEDS_ENGINES = unittest.skipUnless(ENGINES, "needs the geometry-mesh extra (numpy, trimesh, manifold3d)")
PRINTER = {"bed": [250, 210, 220], "nozzle": 0.4}
BOX = {"block": "box", "size": [20, 20, 10], "at": [0, 0, 0]}
Design = dict[str, Any]


def design(*features: dict[str, Any], **extra: Any) -> Design:
    return {"name": "test", "parts": [{"name": "body", "features": list(features)}], **extra}


def rules(report: CheckReport) -> set[str]:
    return {finding.rule for finding in report.findings}


def only(report: CheckReport, rule: str) -> list[Finding]:
    return [finding for finding in report.findings if finding.rule == rule]


# -- the everyday objects --------------------------------------------------------------------------------------


def pen_holder(hole: float) -> Design:
    """A 56 mm cylinder, 60 mm tall, with 6 holes 57 mm deep around the centre at radius 18, holding 6 pens of 10 x 140 mm."""
    pens = [
        {
            "name": f"pen_{k + 1}",
            "shape": "cylinder",
            "diameter": 10,
            "height": 140,
            "at": [round(18 * math.cos(math.pi * k / 3), 6), round(18 * math.sin(math.pi * k / 3), 6), 3],
            "source": "catalogue/EV1_pen.json",
        }
        for k in range(6)
    ]
    features = [
        {"block": "cylinder", "diameter": 56, "height": 60, "at": [0, 0, 0]},
        {"block": "hole", "diameter": hole, "depth": 57, "at": [18, 0, 3], "repeat": {"count": 6, "around": [0, 0]}},
    ]
    return {"name": "pen_holder", "components": pens, "parts": [{"name": "body", "features": features}]}


def phone_case(wall: float, pocket_shortfall: float = 0.0) -> Design:
    """A shell around a 158.5 x 73.6 x 7.9 mm phone with a 0.3 mm gap; ``pocket_shortfall`` makes the pocket smaller."""
    length, width, height, gap = 158.5, 73.6, 7.9, 0.3
    size = [length + 2 * (gap + wall) - pocket_shortfall, width + 2 * (gap + wall) - pocket_shortfall, wall + height + gap]
    return {
        "name": "phone_case",
        "printer": {"bed": [256, 256, 256], "nozzle": 0.4},
        "components": [{"name": "phone", "shape": "box", "size": [length, width, height], "at": [0, 0, wall], "source": "catalogue/PH1.json"}],
        "parts": [{"name": "case", "features": [{"block": "shell", "size": size, "wall": wall, "at": [0, 0, 0]}]}],
    }


def box_with_lid(lift: float) -> Design:
    """A box and, beside it, its lid printed upside down: a plate with a lip resting on it (or lifted by ``lift``)."""
    return {
        "name": "box_with_lid",
        "parts": [
            {"name": "box", "features": [{"block": "shell", "size": [60, 40, 30], "wall": 2, "at": [0, 0, 0]}]},
            {
                "name": "lid",
                "features": [
                    {"block": "box", "size": [60, 40, 2], "at": [70, 0, 0]},
                    {"block": "shell", "size": [55.6, 35.6, 4], "wall": 1.2, "at": [70, 0, 2 + lift]},
                ],
            },
        ],
    }


def wall_hook(arm_height: float, strength: bool = True) -> Design:
    """A 30 x 60 x 4 mm plate printed standing, two 4.5 mm screw holes, a 40 mm arm 15 mm wide on the bed."""
    return {
        "name": "wall_hook",
        "parts": [
            {
                "name": "hook",
                "features": [
                    {"block": "box", "size": [30, 4, 60], "at": [0, 0, 0]},
                    {"block": "hole", "axis": "y", "diameter": 4.5, "depth": 4, "at": [0, -2, 25], "repeat": {"count": 2, "step": [0, 0, 25]}},
                    {"block": "arm", "from": [0, 0], "to": [0, 40], "width": 15, "height": arm_height},
                ],
            }
        ],
        "rules": [{"rule": "strength", "force": 50, "stress": 20}] if strength else [],
    }


def screwed_box(lid_z: float = 30, hole_x: float = 25, **join: Any) -> Design:
    """A box with four standoffs and a flat lid screwed onto them, assembled."""
    standoff = {"block": "standoff", "outer": 7, "hole": 2.5, "height": 28, "repeat": {"count": 2, "step": [50, 0, 0]}}
    lid_hole = {"block": "hole", "diameter": 3, "depth": 2, "repeat": {"count": 2, "step": [2 * hole_x, 0, 0]}}
    return {
        "name": "screwed_box",
        "parts": [
            {
                "name": "box",
                "features": [
                    {"block": "shell", "size": [60, 40, 30], "wall": 2, "at": [0, 0, 0]},
                    {**standoff, "at": [-25, -15, 2]},
                    {**standoff, "at": [-25, 15, 2]},
                ],
            },
            {
                "name": "lid",
                "features": [
                    {"block": "box", "size": [60, 40, 2], "at": [0, 0, lid_z]},
                    {**lid_hole, "at": [-hole_x, -15, lid_z]},
                    {**lid_hole, "at": [-hole_x, 15, lid_z]},
                ],
            },
        ],
        "joins": [{"parts": ["box", "lid"], **({"by": "screws", "screws": 4} | join)}],
    }


# -- one design that passes and one that fails for exactly that reason, per rule -------------------------------

HORIZONTAL_HOLE = {"block": "hole", "axis": "x", "depth": 40, "at": [-20, 0, 10]}
PASSING: dict[str, list[Design]] = {
    "sound_mesh": [design(BOX)],
    "fits_bed": [
        design({"block": "box", "size": [240, 100, 10], "at": [0, 0, 0]}, printer=PRINTER),
        design({"block": "box", "size": [100, 240, 10], "at": [0, 0, 0]}, printer=PRINTER),  # fits turned 90 degrees
    ],
    "flat_base": [design({"block": "tube", "outer": 30, "inner": 20, "height": 5, "at": [0, 0, 0]})],
    "overhang": [
        design({"block": "box", "size": [40, 20, 20], "at": [0, 0, 0]}, {**HORIZONTAL_HOLE, "diameter": 8}),  # bridges
        design({"block": "box", "size": [30, 30, 10], "at": [0, 0, 0]}, {"block": "hole", "diameter": 8, "depth": 5, "at": [0, 0, 0]}),
        design(BOX, {"block": "box", "size": [2, 1.5, 2], "at": [10.5, 0, 5]}),  # 2.25 mm2 sticks out
    ],
    "min_wall": [
        design(BOX, {"block": "cutout", "size": [10, 10, 10], "at": [4, 0, 2]}),  # leaves a 1 mm wall
        design(
            {"block": "box", "size": [30, 30, 3], "at": [0, 0, 0]},
            {"block": "standoff", "outer": 5, "hole": 2.6, "height": 8, "at": [0, 0, 3]},
            {"block": "hole", "diameter": 2.6, "depth": 11, "at": [0, 0, 0]},  # down the standoff's axis
        ),
    ],
    "hole_edge": [design({"block": "box", "size": [30, 30, 4], "at": [0, 0, 0]}, {"block": "hole", "diameter": 6, "depth": 4, "at": [10, 0, 0]})],
    "no_collision": [
        design(BOX, components=[{"name": "cube", "shape": "box", "size": [5, 5, 5], "at": [0, 0, 10], "source": "test"}]),  # resting on top
        # Beside a corner: the bounding boxes overlap, the surfaces stay 0.26 mm apart.
        design(BOX, components=[{"name": "can", "shape": "cylinder", "diameter": 4, "height": 8, "at": [11.6, 11.6, 0], "source": "test"}]),
    ],
    "joins": [screwed_box(), screwed_box(by="glue", screws=None)],
    "strength": [wall_hook(8)],
}
FAILING: dict[str, list[tuple[Design, str]]] = {
    "sound_mesh": [(design(BOX, {"block": "box", "size": [20, 20, 10], "at": [30, 0, 0]}), "2 separate pieces")],
    "fits_bed": [
        (design({"block": "box", "size": [260, 100, 10], "at": [0, 0, 0]}, printer=PRINTER), "long side is 260.00 mm"),
        (design({"block": "box", "size": [220, 220, 10], "at": [0, 0, 0]}, printer=PRINTER), "short side is 220.00 mm"),
        (design({"block": "box", "size": [20, 20, 230], "at": [0, 0, 0]}, printer=PRINTER), "height is 230.00 mm"),
    ],
    "flat_base": [(design({"block": "tube", "outer": 100, "inner": 97, "height": 5, "at": [0, 0, 0]}), "of flat bottom")],
    "overhang": [
        (design({"block": "box", "size": [40, 20, 20], "at": [0, 0, 0]}, {**HORIZONTAL_HOLE, "diameter": 12}), "needs support"),
        (
            design({"block": "box", "size": [30, 30, 10], "at": [0, 0, 0]}, {"block": "hole", "diameter": 12, "depth": 5, "at": [0, 0, 0]}),
            "needs support",
        ),
    ],
    "min_wall": [
        (design(BOX, {"block": "cutout", "size": [10, 10, 10], "at": [4.6, 0, 2]}), "leaves a wall only 0.40 mm thick"),
        (design({"block": "box", "size": [20, 20, 0.6], "at": [0, 0, 0]}), "smallest size of 0.6 mm"),
        (design(BOX, {"block": "cutout", "size": [10, 10, 10], "at": [4, 0, 2]}, printer={"bed": [250, 210, 220], "nozzle": 0.6}), "1.2 mm minimum"),
    ],
    "hole_edge": [
        (
            design({"block": "box", "size": [30, 30, 4], "at": [0, 0, 0]}, {"block": "hole", "diameter": 6, "depth": 4, "at": [15, 0, 0]}),
            "breaks through the side",
        )
    ],
    "no_collision": [
        (design(BOX, components=[{"name": "cube", "shape": "box", "size": [2, 2, 2], "at": [0, 0, 4], "source": "test"}]), 'component "cube" collides'),
        (design(BOX, components=[{"name": "can", "shape": "cylinder", "diameter": 6, "height": 5, "at": [0, 0, 9.5], "source": "test"}]), "collides"),
    ],
    "joins": [
        (screwed_box(lid_z=31), "do not touch: the gap is 1.000 mm"),
        (screwed_box(lid_z=29), "overlap"),
        (screwed_box(hole_x=24), "only 0 vertical hole(s) line up"),
        (screwed_box(screws=None), "does not say how many"),
    ],
    "strength": [(wall_hook(4), "gives 50.00 MPa"), (wall_hook(8, strength=False), STRENGTH_ADVICE)],
}


class RuleTableTests(unittest.TestCase):
    def test_rules_lists_every_rule_in_order_with_its_fields(self) -> None:
        names = [rule.name for rule in RULES]
        expected = ["sound_mesh", "fits_bed", "flat_base", "overhang", "min_wall", "hole_edge", "no_collision", "joins", "strength"]
        self.assertEqual(names, expected)
        self.assertEqual(set(PASSING), set(names))
        self.assertEqual(set(FAILING), set(names))
        for rule in RULES:
            with self.subTest(rule=rule.name):
                self.assertIsInstance(rule, RuleInfo)
                self.assertTrue(rule.description and rule.applies)
        fields = {rule.name: [field.name for field in rule.fields] for rule in RULES}
        self.assertEqual(fields["fits_bed"], ["printer.bed"])
        self.assertEqual(fields["min_wall"], ["printer.nozzle"])
        self.assertEqual(fields["joins"], ["joins[].parts", "joins[].by", "joins[].screws"])
        self.assertEqual(fields["strength"], ["rules[].rule", "rules[].force", "rules[].stress"])

    def test_a_design_that_cannot_be_loaded_is_a_finding(self) -> None:
        report = check_design({"parts": []})
        self.assertFalse(report.ok)
        self.assertEqual(rules(report), {"build"})
        self.assertTrue(all(f.message.startswith("could not verify the design") for f in report.findings))
        self.assertEqual(report.build.parts, {})


@NEEDS_ENGINES
class EachRuleTests(unittest.TestCase):
    """For every rule, designs that pass, and designs that fail for exactly that reason."""

    def test_designs_that_pass(self) -> None:
        for rule, designs in PASSING.items():
            for number, data in enumerate(designs):
                with self.subTest(rule=rule, design=number):
                    report = check_design(data)
                    self.assertTrue(report.ok, [f.message for f in report.findings])
                    self.assertTrue(report.build.ok)

    def test_designs_that_fail_for_exactly_one_rule(self) -> None:
        for rule, cases in FAILING.items():
            for number, (data, words) in enumerate(cases):
                with self.subTest(rule=rule, design=number):
                    report = check_design(data)
                    self.assertFalse(report.ok)
                    self.assertEqual(rules(report), {rule}, [f.message for f in report.findings])
                    self.assertTrue(any(words in f.message for f in report.findings), [f.message for f in report.findings])


@NEEDS_ENGINES
class EverydayObjectTests(unittest.TestCase):
    def test_pen_holder(self) -> None:
        self.assertTrue(check_design(pen_holder(11)).ok)
        report = check_design(pen_holder(9.5))
        self.assertEqual(rules(report), {"no_collision"})
        self.assertEqual(sorted(f.involved for f in report.findings), [(f"pen_{k}", "body") for k in range(1, 7)])

    def test_phone_case(self) -> None:
        self.assertTrue(check_design(phone_case(1.6)).ok)
        (thin,) = check_design(phone_case(0.5)).findings
        self.assertEqual((thin.rule, thin.involved, thin.measured, thin.required, thin.unit), ("min_wall", ("case",), 0.5, 0.8, "mm"))
        (collision,) = check_design(phone_case(1.6, pocket_shortfall=1.0)).findings
        self.assertEqual((collision.rule, collision.involved), ("no_collision", ("phone", "case")))

    def test_box_with_lid(self) -> None:
        self.assertTrue(check_design(box_with_lid(0)).ok)
        report = check_design(box_with_lid(1))
        # The lifted lip is a second piece, and its floating underside is also an overhang.
        self.assertEqual(rules(report), {"sound_mesh", "overhang"})
        (pieces_found,) = only(report, "sound_mesh")
        self.assertEqual((pieces_found.involved, pieces_found.measured, pieces_found.required), (("lid",), 2.0, 1.0))
        self.assertIn('part "lid" is 2 separate pieces', pieces_found.message)

    def test_wall_hook(self) -> None:
        self.assertTrue(check_design(wall_hook(8)).ok)
        (weak,) = check_design(wall_hook(4)).findings
        self.assertEqual((weak.rule, weak.measured, weak.required, weak.unit), ("strength", 50.0, 20.0, "MPa"))  # 6*50*40/(15*4^2)
        (advice,) = check_design(wall_hook(8, strength=False)).findings
        self.assertEqual((advice.rule, advice.message), ("strength", STRENGTH_ADVICE))


@NEEDS_ENGINES
class MeasurementTests(unittest.TestCase):
    def test_a_cut_wall_is_measured_to_a_hundredth_and_located(self) -> None:
        report = check_design(design(BOX, {"block": "cutout", "size": [10, 10, 10], "at": [4.57, 0, 2]}))
        (wall,) = report.findings
        assert wall.measured is not None
        self.assertAlmostEqual(wall.measured, 0.43, delta=0.01)
        self.assertIn("at (9.57,", wall.message)
        self.assertEqual(check_design(design(BOX, {"block": "cutout", "size": [10, 10, 10], "at": [4.57, 0, 2]})).findings, report.findings)

    def test_one_finding_per_cut_names_its_thinnest_copy(self) -> None:
        holes = {"block": "hole", "diameter": 4, "depth": 10, "at": [-5.6, 0, 0], "repeat": {"count": 3, "step": [6.6, 0, 0]}}
        (wall,) = check_design(design(BOX, holes)).findings
        self.assertEqual(wall.rule, "min_wall")
        self.assertIn("copy 3 of 3", wall.message)  # 0.4 mm from the side; the other walls are 2.4 and 2.6 mm
        assert wall.measured is not None
        self.assertAlmostEqual(wall.measured, 0.4, delta=0.01)

    def test_a_ring_below_the_minimum_is_reported_once(self) -> None:
        data = design(
            {"block": "box", "size": [30, 30, 3], "at": [0, 0, 0]},
            {"block": "standoff", "outer": 4, "hole": 2.6, "height": 8, "at": [0, 0, 3]},
            {"block": "hole", "diameter": 2.6, "depth": 11, "at": [0, 0, 0]},
        )
        (ring,) = check_design(data).findings
        self.assertEqual((ring.rule, ring.measured), ("min_wall", 0.7))
        self.assertIn("standoff", ring.message)

    def test_an_unknown_rule_and_an_incomplete_strength_rule_are_findings(self) -> None:
        report = check_design(design(BOX, rules=[{"rule": "colour", "value": 3}, {"rule": "strength", "force": 50}]))
        self.assertEqual([f.rule for f in report.findings], ["design", "strength"])
        self.assertIn('"colour"', report.findings[0].message)
        self.assertIn('needs "force" (N) and "stress" (MPa)', report.findings[1].message)

    def test_a_build_problem_is_a_finding(self) -> None:
        report = check_design(design(BOX, {"block": "hole", "diameter": 3, "depth": 3, "at": [50, 0, 0]}))
        (problem,) = report.findings
        self.assertEqual((problem.rule, problem.involved), ("build", ("body",)))
        self.assertTrue(problem.message.startswith('could not verify part "body": it was not built (cut_touches_nothing'))

    def test_a_join_naming_one_part_twice_is_a_finding(self) -> None:
        data = design(BOX, joins=[{"parts": ["body", "body"], "by": "glue"}])
        (finding,) = check_design(data).findings
        self.assertEqual(finding.rule, "joins")
        self.assertIn("at least two different parts", finding.message)


@NEEDS_ENGINES
class NoSilentPassTests(unittest.TestCase):
    """A check that cannot decide is a 'could not verify' finding, never a pass."""

    def test_an_undecided_collision_check(self) -> None:
        def limited(components: Any, spec: AssemblySpec) -> Any:
            return verify_assembly(components, spec.model_copy(update={"limits": InterferenceLimits(max_bbox_checks=1)}))

        data = PASSING["no_collision"][1]  # the bounding boxes overlap, so the analysis has work to do
        with mock.patch.object(_check, "verify_assembly", limited):
            (finding,) = check_design(data).findings
        self.assertEqual(finding.rule, "no_collision")
        self.assertTrue(finding.message.startswith('could not verify that component "can"'))

    def test_an_undecided_wall_or_hole_edge_probe(self) -> None:
        data = design(BOX, {"block": "hole", "diameter": 4, "depth": 10, "at": [0, 0, 0]})
        with mock.patch.object(Solid, "inside", return_value=None):
            report = check_design(data)
        self.assertEqual(rules(report), {"min_wall", "hole_edge"})
        self.assertTrue(all(f.message.startswith("could not verify") for f in report.findings))

    def test_a_solid_check_that_did_not_run(self) -> None:
        def without_crossings(mesh: Any) -> Any:
            return check_mesh_integrity(mesh, check_self_intersection=False)

        with mock.patch.object(_check, "check_mesh_integrity", without_crossings):
            (finding,) = check_design(design(BOX)).findings
        self.assertEqual(finding.rule, "sound_mesh")
        self.assertIn("could not verify", finding.message)
        self.assertIn("check_disabled", finding.message)

    def test_an_undecided_distance_between_joined_parts(self) -> None:
        def limited(a: Any, b: Any) -> Any:
            return minimum_distance(a, b, limits=ClearanceLimits(max_exact_tests=1))

        with mock.patch.object(_check, "minimum_distance", limited):
            report = check_design(screwed_box(lid_z=31))
        self.assertEqual(rules(report), {"joins"})
        self.assertTrue(all(f.message.startswith("could not verify") for f in report.findings))

    def test_a_missing_engine_leaves_the_part_unchecked(self) -> None:
        unavailable = GeometryKernelError(GeometryKernelErrorCode.KERNEL_UNAVAILABLE)
        with mock.patch("shapein3d.parts._build.TrimeshManifoldKernel", side_effect=unavailable):
            report = check_design(design(BOX, {"block": "hole", "diameter": 3, "depth": 10, "at": [0, 0, 0]}))
        (finding,) = report.findings
        self.assertEqual(finding.rule, "build")
        self.assertIn("engine_unavailable", finding.message)

    def test_a_self_intersecting_part_is_not_sound(self) -> None:
        crossed = merge_meshes([tessellate_box(10, 4, 10), tessellate_box(4, 10, 10)])  # a cross, both on one base
        built = BuildResult(parts={"body": crossed}, components={}, problems=())
        with mock.patch.object(_check, "build_design", return_value=built):
            report = check_design(design(BOX))
        self.assertEqual(rules(report), {"sound_mesh"})
        self.assertTrue(any('"No faces cross or overlap" failed' in f.message for f in report.findings))


class MeasureHelperTests(unittest.TestCase):
    """The mesh helpers need no engine."""

    def test_pieces_and_signed_volume(self) -> None:
        box = tessellate_box(2, 3, 4)
        self.assertEqual(pieces(box), (box,))
        self.assertAlmostEqual(signed_volume(box), 24.0, delta=1e-9)
        two = merge_meshes([box, tessellate_box(1, 1, 1)])
        found = pieces(two)
        self.assertEqual([piece.face_count for piece in found], [12, 12])
        self.assertEqual([piece.vertex_count for piece in found], [8, 8])
        self.assertAlmostEqual(signed_volume(found[1]), 1.0, delta=1e-9)

    def test_solid_inside(self) -> None:
        solid = Solid(tessellate_box(2, 2, 2))
        self.assertIs(solid.inside((0.0, 0.0, 0.0)), True)
        self.assertIs(solid.inside((0.999, 0.5, -0.5)), True)
        self.assertIs(solid.inside((1.001, 0.0, 0.0)), False)
        self.assertIs(solid.inside((1.0, 0.25, 0.25)), False)  # on the surface
        self.assertIs(solid.inside((5.0, 5.0, 5.0)), False)


if __name__ == "__main__":
    unittest.main()
