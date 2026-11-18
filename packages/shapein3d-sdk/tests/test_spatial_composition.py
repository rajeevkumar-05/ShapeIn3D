"""Spatial composition (M012B-T01): the ``place`` IR node, its execution and the placement instructions.

Expected positions are derived by hand from the documented rules (``PlacementMode``): with the moved object's
bounds ``[s0, s1]``, the reference's ``[r0, r1]`` and the distance ``d`` on one axis, ``after`` gives
``s0 = r1 + d``, ``before`` ``s1 = r0 - d``, ``center`` ``(s0 + s1) / 2 = (r0 + r1) / 2 + d``, ``min``
``s0 = r0 + d`` and ``max`` ``s1 = r1 + d``. The test values are exact in binary, so equalities are exact.
"""

import importlib.util
import json
import math
import random
import re
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from itertools import count
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import ValidationError

from shapein3d.compiler import (
    AxisPlacement,
    BoxNode,
    CompilerLimits,
    CylinderNode,
    GeometryDocument,
    GeometryRefNode,
    OutputSelection,
    PlaceNode,
    PlacementMode,
    RotateNode,
    ScaleNode,
    SphereNode,
    TranslateNode,
    compile_geometry,
)
from shapein3d.contracts import BoundingBox3D, GeometryRef, GeometryRepresentation, LengthUnit, Vector3D
from shapein3d.executor import ExecutionCode, execute_plan, placement_translation
from shapein3d.geometry import Mesh3D, TriangleFace, mesh_digest
from shapein3d.instructions import (
    CATEGORIES,
    InstructionAction,
    InstructionErrorCategory,
    InstructionErrorCode,
    InstructionLimits,
    parse_instructions,
)
from shapein3d.instructions.parser import RELATIONSHIPS, UNSUPPORTED_RELATIONSHIPS
from shapein3d.workflows import GeometryGenerationWorkflow, generate_from_instructions

Code = InstructionErrorCode
Mode = PlacementMode
ENGINES = all(importlib.util.find_spec(m) is not None for m in ("numpy", "trimesh", "manifold3d"))
_IDS = count(1)


def new_id() -> UUID:
    return UUID(int=next(_IDS))


def V(x: float, y: float, z: float) -> Vector3D:
    return Vector3D(x=x, y=y, z=z)


def box_bounds(lo: tuple[float, float, float], hi: tuple[float, float, float]) -> BoundingBox3D:
    return BoundingBox3D(min_corner=V(*lo), max_corner=V(*hi), unit=LengthUnit.MM)


def rule(axis: str, mode: PlacementMode, distance: float = 0.0) -> AxisPlacement:
    return AxisPlacement(axis=axis, mode=mode, distance=distance)  # type: ignore[arg-type]


def place(node_id: str, subject: str, reference: str, *rules: AxisPlacement) -> PlaceNode:
    return PlaceNode(id=node_id, input=subject, reference=reference, axes=rules)


def document(nodes: list[object], outputs: list[tuple[str, str]]) -> GeometryDocument:
    return GeometryDocument.create(nodes=nodes, outputs=[OutputSelection(name=n, node=i) for n, i in outputs])  # type: ignore[arg-type]


def run(nodes: list[object], outputs: list[tuple[str, str]]):  # type: ignore[no-untyped-def]
    return execute_plan(compile_geometry(document(nodes, outputs)).plan_or_raise()).raise_for_errors()


def corners(mesh: Mesh3D) -> tuple[tuple[float, ...], tuple[float, ...]]:
    bounds = mesh.bounds
    assert bounds is not None
    return bounds.min_corner.to_tuple(), bounds.max_corner.to_tuple()


def parsed(text: str, **options: object):  # type: ignore[no-untyped-def]
    result = parse_instructions(text, **options)  # type: ignore[arg-type]
    if not result.ok:
        raise AssertionError([(d.code.value, d.found, d.detail) for d in result.diagnostics])
    return result


def generated(text: str) -> dict[str, tuple[tuple[float, ...], tuple[float, ...]]]:
    """Generate ``text`` and return the bounds of every output, after checking that all are verified."""
    result = generate_from_instructions(text)
    assert result.ok, (result.interpretation.diagnostics, result.generation and result.generation.failure)
    assert result.generation is not None and result.generation.execution is not None
    assert all(o.verification.verified for o in result.generation.outputs)
    return {o.name: corners(o.mesh) for o in result.generation.execution.outputs}


def placements(result) -> list[tuple[str | None, str | None, list[tuple[str, str, float]]]]:  # type: ignore[no-untyped-def]
    return [
        (s.object, s.reference, [(r.axis, r.mode.value, r.distance) for r in s.placement])
        for s in result.statements if s.action is InstructionAction.PLACE
    ]  # fmt: skip


# -- the IR node -------------------------------------------------------------------------------------


class PlaceNodeTests(unittest.TestCase):
    def test_rules_are_kept_in_axis_order_and_one_per_axis(self) -> None:
        node = place("p", "a", "b", rule("z", Mode.AFTER), rule("x", Mode.CENTER))
        self.assertEqual([r.axis for r in node.axes], ["x", "z"])
        self.assertEqual(node, place("p", "a", "b", rule("x", Mode.CENTER), rule("z", Mode.AFTER)))
        with self.assertRaises(ValidationError):
            place("p", "a", "b", rule("x", Mode.AFTER), rule("x", Mode.CENTER))
        with self.assertRaises(ValidationError):
            PlaceNode(id="p", input="a", reference="b", axes=())
        with self.assertRaises(ValidationError):
            PlaceNode(id="p", input="a", reference="b", axes=(rule("x", Mode.MIN),) * 4)

    def test_rule_values_are_validated(self) -> None:
        for mode in (Mode.AFTER, Mode.BEFORE):
            with self.subTest(mode=mode), self.assertRaises(ValidationError):
                rule("x", mode, -0.5)
        for mode in (Mode.CENTER, Mode.MIN, Mode.MAX):
            self.assertEqual(rule("y", mode, -2.5).distance, -2.5)  # an offset may be negative
        for bad in (math.nan, math.inf, -math.inf, True, "1"):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                AxisPlacement(axis="x", mode=Mode.CENTER, distance=bad)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            AxisPlacement(axis="w", mode=Mode.CENTER)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            AxisPlacement(axis="x", mode="beside")  # type: ignore[arg-type]
        self.assertEqual(math.copysign(1, rule("x", Mode.AFTER, -0.0).distance), 1.0)

    def test_translation_follows_each_rule(self) -> None:
        subject = box_bounds((1.25, -4.0, 10.0), (3.5, 2.0, 16.0))
        reference = box_bounds((-2.0, 0.5, -3.0), (7.75, 8.5, 1.0))
        s0, s1, r0, r1 = {}, {}, {}, {}
        for k, axis in enumerate("xyz"):
            s0[axis], s1[axis] = subject.min_corner.to_tuple()[k], subject.max_corner.to_tuple()[k]
            r0[axis], r1[axis] = reference.min_corner.to_tuple()[k], reference.max_corner.to_tuple()[k]
        expected = {
            Mode.AFTER: lambda a, d: r1[a] + d - s0[a],
            Mode.BEFORE: lambda a, d: r0[a] - d - s1[a],
            Mode.CENTER: lambda a, d: (r0[a] + r1[a]) / 2 + d - (s0[a] + s1[a]) / 2,
            Mode.MIN: lambda a, d: r0[a] + d - s0[a],
            Mode.MAX: lambda a, d: r1[a] + d - s1[a],
        }
        for mode, formula in expected.items():
            for axis in "xyz":
                for distance in (0.0, 0.5, 12.25):
                    with self.subTest(mode=mode, axis=axis, distance=distance):
                        offset = placement_translation(place("p", "a", "b", rule(axis, mode, distance)), subject, reference)
                        moved = {a: getattr(offset, a) for a in "xyz"}
                        self.assertEqual(moved[axis], formula(axis, distance))
                        self.assertEqual([moved[a] for a in "xyz" if a != axis], [0.0, 0.0])

    def test_translation_is_rounded_once(self) -> None:
        subject = box_bounds((0.1, 0.1, 0.1), (0.7, 0.3, 0.2))
        reference = box_bounds((0.2, 0.3, 0.6), (1.1, 0.9, 1.3))
        node = place("p", "a", "b", rule("x", Mode.CENTER, 0.1), rule("y", Mode.AFTER, 0.3), rule("z", Mode.BEFORE, 0.7))
        offset = placement_translation(node, subject, reference)
        F = Fraction
        self.assertEqual(offset.x, float((F(0.2) + F(1.1)) / 2 + F(0.1) - (F(0.1) + F(0.7)) / 2))
        self.assertEqual(offset.y, float(F(0.9) + F(0.3) - F(0.1)))
        self.assertEqual(offset.z, float(F(0.6) - F(0.7) - F(0.2)))

    def test_translation_errors(self) -> None:
        node = place("p", "a", "b", rule("x", Mode.AFTER))
        inches = BoundingBox3D(min_corner=V(0, 0, 0), max_corner=V(1, 1, 1), unit=LengthUnit.IN)
        with self.assertRaises(ValueError):
            placement_translation(node, box_bounds((0, 0, 0), (1, 1, 1)), inches)
        with self.assertRaises(ValueError):
            placement_translation(node, box_bounds((-1.7e308, 0, 0), (-1e308, 1, 1)), box_bounds((0, 0, 0), (1.7e308, 1, 1)))


# -- compilation ------------------------------------------------------------------------------------


class PlaceCompilationTests(unittest.TestCase):
    def test_missing_and_repeated_references_are_located(self) -> None:
        result = compile_geometry(document([BoxNode(id="a", size_x=1, size_y=1, size_z=1), place("p", "a", "nowhere", rule("x", Mode.AFTER)),
                                            place("q", "ghost", "a", rule("x", Mode.AFTER))], [("o", "p")]))  # fmt: skip
        self.assertEqual(
            [(d.code.value, d.location, d.related_nodes) for d in result.errors],
            [("missing_dependency", ("nodes", 1, "reference"), ("nowhere",)), ("missing_dependency", ("nodes", 2, "input"), ("ghost",))],
        )
        with self.assertRaises(ValidationError):
            place("p", "a", "a", rule("x", Mode.AFTER))
        raw = {"ir_version": 1, "coordinate_convention": "shapein3d_rh_z_up_v1", "outputs": [{"name": "o", "node": "p"}],
               "nodes": [{"id": "a", "op": "box", "size_x": 1, "size_y": 1, "size_z": 1},
                         {"id": "p", "op": "place", "input": "a", "reference": "a", "axes": [{"axis": "x", "mode": "after"}]}]}  # fmt: skip
        itself = compile_geometry(raw)
        self.assertEqual([(d.code.value, d.location) for d in itself.errors], [("invalid_parameter", ("nodes", 1))])
        self.assertIn("itself", itself.errors[0].detail or "")

    def test_cycles_through_placements_are_reported(self) -> None:
        nodes = [place("a", "b", "c", rule("x", Mode.AFTER)), place("b", "c", "a", rule("y", Mode.AFTER)), BoxNode(id="c", size_x=1, size_y=1, size_z=1),
                 place("d", "d", "c", rule("z", Mode.AFTER))]  # fmt: skip
        result = compile_geometry(document(nodes, [("o", "a"), ("p", "d")]))
        cycles = sorted(d.related_nodes for d in result.errors if d.code.value == "circular_dependency")
        self.assertEqual(cycles, [("a", "b"), ("d",)])

    def test_distances_are_bounded(self) -> None:
        nodes = [BoxNode(id="a", size_x=1, size_y=1, size_z=1), BoxNode(id="b", size_x=1, size_y=1, size_z=1),
                 place("p", "a", "b", rule("x", Mode.AFTER), rule("y", Mode.CENTER, -2e9))]  # fmt: skip
        result = compile_geometry(document(nodes, [("o", "p")]))
        self.assertEqual([(d.code.value, d.location, d.limit) for d in result.errors], [("invalid_parameter", ("nodes", 2, "axes", 1, "distance"), "max_length")])
        self.assertTrue(compile_geometry(document(nodes, [("o", "p")]), limits=CompilerLimits(max_length=1e10)).succeeded)

    def test_the_result_has_the_representation_of_the_moved_object(self) -> None:
        ref = GeometryRefNode(id="scan", geometry=GeometryRef(asset_id=new_id(), revision_id=new_id()), representation=GeometryRepresentation.MESH, unit=LengthUnit.MM)
        plan = compile_geometry(document([ref, BoxNode(id="b", size_x=1, size_y=1, size_z=1), place("p", "scan", "b", rule("z", Mode.AFTER)),
                                          place("q", "b", "scan", rule("z", Mode.BEFORE))], [("o", "p"), ("r", "q")])).plan_or_raise()  # fmt: skip
        self.assertEqual({o.name: o.representation.value for o in plan.outputs}, {"o": "mesh", "r": "solid"})
        self.assertEqual(plan.step_for("p").inputs, (plan.step_for("scan").index, plan.step_for("b").index))  # type: ignore[union-attr]

    def test_rules_identify_the_plan_and_json_round_trips(self) -> None:
        nodes = [BoxNode(id="a", size_x=1, size_y=1, size_z=1), BoxNode(id="b", size_x=2, size_y=2, size_z=2), place("p", "a", "b", rule("z", Mode.AFTER, 1.5))]
        doc = document(nodes, [("o", "p"), ("ref", "b")])
        plan = compile_geometry(doc).plan_or_raise()
        self.assertEqual(compile_geometry(doc.model_dump_json()).plan_or_raise().digest, plan.digest)
        self.assertEqual(compile_geometry(json.loads(doc.model_dump_json())).plan_or_raise().digest, plan.digest)
        other = document(nodes[:2] + [place("p", "a", "b", rule("z", Mode.AFTER, 1.25))], [("o", "p"), ("ref", "b")])
        self.assertNotEqual(compile_geometry(other).plan_or_raise().digest, plan.digest)
        self.assertIn('"op":"place"', doc.model_dump_json())


# -- execution ---------------------------------------------------------------------------------------


class PlaceExecutionTests(unittest.TestCase):
    SUBJECT = [BoxNode(id="s0", size_x=2, size_y=4, size_z=6), TranslateNode(id="s", input="s0", offset=V(10, -20, 30))]
    REFERENCE = [BoxNode(id="r0", size_x=10, size_y=8, size_z=6), TranslateNode(id="r", input="r0", offset=V(1.5, 2.5, -3.5))]

    def test_every_mode_on_every_axis(self) -> None:
        # subject: x [9, 11], y [-22, -18], z [27, 33]; reference: x [-3.5, 6.5], y [-1.5, 6.5], z [-6.5, -0.5]
        s = {"x": (9.0, 11.0), "y": (-22.0, -18.0), "z": (27.0, 33.0)}
        r = {"x": (-3.5, 6.5), "y": (-1.5, 6.5), "z": (-6.5, -0.5)}
        for mode in Mode:
            for k, axis in enumerate("xyz"):
                for distance in (0.0, 2.5):
                    with self.subTest(mode=mode, axis=axis, distance=distance):
                        out = run([*self.SUBJECT, *self.REFERENCE, place("p", "s", "r", rule(axis, mode, distance))], [("placed", "p"), ("ref", "r")])
                        lo, hi = corners(out.output("placed").mesh)
                        size = s[axis][1] - s[axis][0]
                        target = {
                            Mode.AFTER: r[axis][1] + distance, Mode.BEFORE: r[axis][0] - distance - size,
                            Mode.CENTER: (r[axis][0] + r[axis][1]) / 2 + distance - size / 2, Mode.MIN: r[axis][0] + distance,
                            Mode.MAX: r[axis][1] + distance - size,
                        }[mode]  # fmt: skip
                        self.assertEqual((lo[k], hi[k]), (target, target + size))
                        for j, other in enumerate("xyz"):
                            if other != axis:
                                self.assertEqual((lo[j], hi[j]), s[other])  # unconstrained axes do not move
                        self.assertEqual(corners(out.output("ref").mesh), ((-3.5, -1.5, -6.5), (6.5, 6.5, -0.5)))

    def test_the_reference_is_not_changed_and_the_offset_is_recorded(self) -> None:
        out = run([*self.SUBJECT, *self.REFERENCE, place("p", "s", "r", rule("z", Mode.AFTER, 1), rule("x", Mode.CENTER))], [("placed", "p"), ("ref", "r")])
        alone = run(self.REFERENCE, [("ref", "r")])
        self.assertEqual(out.output("ref").digest, alone.output("ref").digest)
        record = next(step for step in out.provenance.steps if step.node_id == "p")
        self.assertEqual((record.op, record.offset, record.kernel_id), ("place", V(-8.5, 0, -26.5), "builtin-transform"))
        self.assertTrue(all(step.offset is None for step in out.provenance.steps if step.op != "place"))

    def test_rotated_objects_are_placed_by_their_world_bounds(self) -> None:
        # A 10 x 2 x 2 bar turned a quarter about Z lies along Y: its X extent is 2, not 10.
        bar = [BoxNode(id="bar0", size_x=10, size_y=2, size_z=2), RotateNode(id="bar", input="bar0", axis=V(0, 0, 1), angle=math.pi / 2)]
        block = [BoxNode(id="block", size_x=4, size_y=4, size_z=4)]
        out = run([*bar, *block, place("p", "bar", "block", rule("x", Mode.AFTER), rule("z", Mode.AFTER))], [("p", "p")])
        lo, hi = corners(out.output("p").mesh)
        self.assertAlmostEqual(lo[0], 2.0, places=12)
        self.assertAlmostEqual(hi[0], 4.0, places=12)
        self.assertAlmostEqual(hi[1] - lo[1], 10.0, places=12)
        self.assertAlmostEqual(lo[2], 2.0, places=12)
        # A box turned 45 degrees about Z has a world X extent of side * sqrt(2).
        turned = [BoxNode(id="t0", size_x=2, size_y=2, size_z=2), RotateNode(id="t", input="t0", axis=V(0, 0, 1), angle=math.pi / 4)]
        out = run([*turned, *block, place("p", "block", "t", rule("x", Mode.AFTER))], [("p", "p")])
        self.assertAlmostEqual(corners(out.output("p").mesh)[0][0], math.sqrt(2), places=12)

    def test_scaled_objects_are_placed_by_their_world_bounds(self) -> None:
        nodes = [BoxNode(id="a0", size_x=2, size_y=2, size_z=2), ScaleNode(id="a", input="a0", factor_x=3, factor_y=0.5, factor_z=4),
                 BoxNode(id="b", size_x=6, size_y=6, size_z=6), place("p", "a", "b", rule("z", Mode.AFTER), rule("x", Mode.BEFORE, 1))]  # fmt: skip
        self.assertEqual(corners(run(nodes, [("p", "p")]).output("p").mesh), ((-10.0, -0.5, 3.0), (-4.0, 0.5, 11.0)))
        mirrored = [BoxNode(id="m0", size_x=2, size_y=2, size_z=2), TranslateNode(id="m1", input="m0", offset=V(0, 0, 5)),
                    ScaleNode(id="m", input="m1", factor_x=1, factor_y=1, factor_z=-1), BoxNode(id="b", size_x=6, size_y=6, size_z=6),
                    place("p", "m", "b", rule("z", Mode.BEFORE))]  # fmt: skip
        self.assertEqual(corners(run(mirrored, [("p", "p")]).output("p").mesh), ((-1.0, -1.0, -5.0), (1.0, 1.0, -3.0)))

    def test_curved_shapes_use_their_tessellated_bounds(self) -> None:
        nodes = [SphereNode(id="ball", radius=5), CylinderNode(id="rod", radius=2, height=4), place("p", "rod", "ball", rule("x", Mode.AFTER), rule("z", Mode.AFTER))]
        out = run(nodes, [("p", "p"), ("ball", "ball")])
        ball_lo, ball_hi = corners(out.output("ball").mesh)
        lo, _ = corners(out.output("p").mesh)
        self.assertEqual((lo[0], lo[2]), (ball_hi[0], ball_hi[2]))
        self.assertLessEqual(ball_hi[0], 5.0)  # the inscribed mesh never reaches beyond the ideal sphere

    def test_a_chain_of_placements(self) -> None:
        nodes = [BoxNode(id="base", size_x=40, size_y=40, size_z=4), CylinderNode(id="post", radius=2, height=20), BoxNode(id="cap", size_x=8, size_y=8, size_z=2),
                 BoxNode(id="side", size_x=5, size_y=5, size_z=5),
                 place("post.p", "post", "base", rule("z", Mode.AFTER)), place("cap.p", "cap", "post.p", rule("z", Mode.AFTER, 0.5)),
                 place("side.p", "side", "cap.p", rule("x", Mode.AFTER, 1), rule("z", Mode.MIN))]  # fmt: skip
        out = run(nodes, [("base", "base"), ("post", "post.p"), ("cap", "cap.p"), ("side", "side.p")])
        self.assertEqual(corners(out.output("post").mesh)[0][2], 2.0)
        self.assertEqual(corners(out.output("cap").mesh), ((-4.0, -4.0, 22.5), (4.0, 4.0, 24.5)))
        self.assertEqual(corners(out.output("side").mesh), ((5.0, -2.5, 22.5), (10.0, 2.5, 27.5)))

    def test_execution_is_deterministic(self) -> None:
        nodes = [*self.SUBJECT, *self.REFERENCE, SphereNode(id="ball", radius=3), place("p", "s", "r", rule("y", Mode.CENTER, 0.25)),
                 place("q", "ball", "p", rule("z", Mode.AFTER, 0.1), rule("x", Mode.MAX))]  # fmt: skip
        first, second = run(nodes, [("p", "p"), ("q", "q")]), run(nodes, [("p", "p"), ("q", "q")])
        self.assertEqual(first, second)
        self.assertEqual([mesh_digest(o.mesh) for o in first.outputs], [o.digest for o in second.outputs])

    def test_a_translation_out_of_range_is_a_structured_failure(self) -> None:
        def triangle(x: float) -> Mesh3D:
            return Mesh3D(vertices=(V(x, 0, 0), V(x, 1, 0), V(x, 0, 1)), faces=(TriangleFace(v0=0, v1=1, v2=2),), unit=LengthUnit.MM,
                          coordinate_convention="shapein3d_rh_z_up_v1")  # fmt: skip

        far, near = triangle(1.7e308), triangle(-1.7e308)
        refs = {}

        class Resolver:
            def resolve(self, geometry: GeometryRef) -> Mesh3D:
                return refs[geometry.asset_id]

        a, b = GeometryRef(asset_id=new_id(), revision_id=new_id()), GeometryRef(asset_id=new_id(), revision_id=new_id())
        refs.update({a.asset_id: far, b.asset_id: near})
        nodes = [GeometryRefNode(id="a", geometry=a, representation=GeometryRepresentation.MESH, unit=LengthUnit.MM),
                 GeometryRefNode(id="b", geometry=b, representation=GeometryRepresentation.MESH, unit=LengthUnit.MM),
                 place("p", "a", "b", rule("x", Mode.BEFORE))]  # fmt: skip
        result = execute_plan(compile_geometry(document(nodes, [("p", "p")])).plan_or_raise(), geometry_resolver=Resolver())
        self.assertFalse(result.ok)
        self.assertEqual([(d.code, d.node_id) for d in result.diagnostics], [(ExecutionCode.INVALID_PARAMETER, "p")])
        self.assertEqual(result.outputs, ())


# -- text instructions ---------------------------------------------------------------------------------

TWO = "a 10 mm cube named p. a 4 x 2 x 6 mm box named q. "
"""``p`` spans [-5, 5] on every axis; ``q`` spans [-2, 2] x [-1, 1] x [-3, 3]."""


class PlacementTextTests(unittest.TestCase):
    def test_every_relationship(self) -> None:
        cases = {
            "to the right of": ("x", "after", (5.0, 9.0)), "right of": ("x", "after", (5.0, 9.0)),
            "to the left of": ("x", "before", (-9.0, -5.0)), "left of": ("x", "before", (-9.0, -5.0)),
            "in front of": ("y", "after", (5.0, 7.0)), "behind": ("y", "before", (-7.0, -5.0)),
            "above": ("z", "after", (5.0, 11.0)), "below": ("z", "before", (-11.0, -5.0)),
            "on top of": ("z", "after", (5.0, 11.0)), "on": ("z", "after", (5.0, 11.0)), "onto": ("z", "after", (5.0, 11.0)),
            "atop": ("z", "after", (5.0, 11.0)), "under": ("z", "before", (-11.0, -5.0)), "underneath": ("z", "before", (-11.0, -5.0)),
            "beneath": ("z", "before", (-11.0, -5.0)),
        }  # fmt: skip
        for phrase, (axis, mode, span) in cases.items():
            for verb in ("place", "put", "position"):
                with self.subTest(phrase=phrase, verb=verb):
                    text = TWO + f"{verb} q {phrase} p"
                    self.assertEqual(placements(parsed(text)), [("q", "p", [(axis, mode, 0.0)])])
                    bounds = generated(text)
                    k = "xyz".index(axis)
                    self.assertEqual((bounds["q"][0][k], bounds["q"][1][k]), span)

    def test_the_specified_examples(self) -> None:
        a = generated("Create a box with length 100 mm, width 60 mm and height 10 mm named base. Create a cylinder with radius 5 mm "
                      "and height 30 mm named post. Place post on top of base centered.")  # fmt: skip
        self.assertEqual(a["post"], ((-5.0, -5.0, 5.0), (5.0, 5.0, 35.0)))
        self.assertEqual(a["base"], ((-50.0, -30.0, -5.0), (50.0, 30.0, 5.0)))
        b = generated("Create a box with length 100 mm, width 50 mm and height 20 mm named base. Create a cylinder with radius 5 mm "
                      "and height 30 mm named support. Place support above base with a gap of 10 mm.")  # fmt: skip
        self.assertEqual(b["support"][0][2] - b["base"][1][2], 10.0)
        c = generated("Create a 20 mm cube named left_part. Create another 10 mm cube named right_part. Place right_part 5 mm to the right of left_part.")
        self.assertEqual(c["right_part"][0][0] - c["left_part"][1][0], 5.0)
        self.assertEqual(c["right_part"], ((15.0, -5.0, -5.0), (25.0, 5.0, 5.0)))
        d = generated("Create a 100 x 60 x 10 mm plate named base. Create a 10 mm cube named component. Center component on base.")
        self.assertEqual(d["component"], ((-5.0, -5.0, 5.0), (5.0, 5.0, 15.0)))
        # "base" is not a shape word: the parser does not guess that a base is a box.
        guessed = parse_instructions("Create a 100 x 60 x 10 mm base named base.")
        self.assertEqual([d.code for d in guessed.diagnostics], [Code.UNSUPPORTED_SHAPE])

    def test_distances_units_and_gaps(self) -> None:
        cases = {
            "place q 1 cm to the right of p": [("x", "after", 10.0)],
            "place q above p with a gap of 0.5 in": [("z", "after", 12.7)],
            "place q behind p with a 3 mm gap": [("y", "before", 3.0)],
            "place q below p with gap = 2.5 mm": [("z", "before", 2.5)],
            "place q 0 mm left of p": [("x", "before", 0.0)],
            "place q 2 mm above p and 1 mm in front of p": [("y", "after", 1.0), ("z", "after", 2.0)],
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                result = parsed(TWO + text)
                self.assertEqual(placements(result)[0][2], expected)
                self.assertEqual(result.unit, LengthUnit.MM)
        values = parsed(TWO + "place q 1 cm to the right of p").statements[-1].values
        self.assertEqual([(v.name, v.value, v.unit, v.given) for v in values], [("gap_x", 10.0, LengthUnit.MM, "1 cm")])
        self.assertEqual(placements(parsed("units: cm. a 1 cube named p. a 2 cube named q. place q above p with a gap of 5 mm"))[0][2], [("z", "after", 0.5)])
        bounds = generated(TWO + "place q 2.5 mm above p")
        self.assertEqual(bounds["q"][0][2], 7.5)

    def test_centering(self) -> None:
        cases = {
            "place q on top of p centered": [("x", "center", 0.0), ("y", "center", 0.0), ("z", "after", 0.0)],
            "place q to the right of p centred": [("x", "after", 0.0), ("y", "center", 0.0), ("z", "center", 0.0)],
            "place q on top of p centered along x": [("x", "center", 0.0), ("z", "after", 0.0)],
            "place q centered on the x and y axes on top of p": [("x", "center", 0.0), ("y", "center", 0.0), ("z", "after", 0.0)],
            "center q on p": [("x", "center", 0.0), ("y", "center", 0.0), ("z", "after", 0.0)],
            "centre q on p along y": [("y", "center", 0.0), ("z", "after", 0.0)],
            "center q in p": [("x", "center", 0.0), ("y", "center", 0.0), ("z", "center", 0.0)],
            "center q with p along z": [("z", "center", 0.0)],
            "align q with p along x and y": [("x", "center", 0.0), ("y", "center", 0.0)],
            "align q with p on the z axis": [("z", "center", 0.0)],
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(placements(parsed(TWO + "move q by (7, 8, 9) mm. " + text))[0][2], expected)
        bounds = generated(TWO + "move q by (7, 8, 9) mm. place q to the right of p centered")
        self.assertEqual(bounds["q"], ((5.0, -1.0, -3.0), (9.0, 1.0, 3.0)))
        bounds = generated(TWO + "move q by (7, 8, 9) mm. align q with p along x")
        self.assertEqual(bounds["q"], ((-2.0, 7.0, 6.0), (2.0, 9.0, 12.0)))

    def test_side_alignment(self) -> None:
        cases = {
            "align q with the left of p": [("x", "min", 0.0)],
            "align q with the top side of p": [("z", "max", 0.0)],
            "align q with the left and the back of p": [("x", "min", 0.0), ("y", "min", 0.0)],
            "align q to the right, front and bottom faces of p": [("x", "max", 0.0), ("y", "max", 0.0), ("z", "min", 0.0)],
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(placements(parsed(TWO + text))[0][2], expected)
        bounds = generated(TWO + "align q with the right, front and bottom of p")
        self.assertEqual(bounds["q"], ((1.0, 3.0, -5.0), (5.0, 5.0, 1.0)))

    def test_references_by_shape_pronoun_and_snapshot(self) -> None:
        result = parsed("a 10 mm cube. a sphere of radius 2 mm. place the sphere on top of the cube. move it up 1 mm")
        self.assertEqual(placements(result), [("sphere_1", "cube_1", [("z", "after", 0.0)])])
        self.assertEqual(result.statements[-1].object, "sphere_1")
        # The placement uses the reference as it is then; moving the reference afterwards moves only it.
        bounds = generated(TWO + "place q on top of p. move p up 100 mm")
        self.assertEqual((bounds["q"][0][2], bounds["p"][0][2]), (5.0, 95.0))

    def test_transformed_objects_and_chains(self) -> None:
        bounds = generated("a 10 x 2 x 2 mm box named bar. a 4 mm cube named blk. rotate bar 90 degrees about z. "
                           "place bar to the right of blk. place bar on top of blk")  # fmt: skip
        self.assertAlmostEqual(bounds["bar"][0][0], 2.0, places=12)
        self.assertAlmostEqual(bounds["bar"][1][0], 4.0, places=12)
        self.assertAlmostEqual(bounds["bar"][0][2], 2.0, places=12)
        bounds = generated("a 20 mm cube named p. a 10 mm cube named q. a 4 mm cube named c. scale q by z 0.5. "
                           "place q on p. place c on q. place q 3 mm to the right of p. place c 1 mm right of q")  # fmt: skip
        self.assertEqual(bounds["q"], ((13.0, -5.0, 10.0), (23.0, 5.0, 15.0)))
        self.assertEqual(bounds["c"], ((24.0, -2.0, 15.0), (28.0, 2.0, 19.0)))

    def test_parsing_is_deterministic(self) -> None:
        text = TWO + "place q 1.5 mm to the right of p centered. align p with the top of q. center q in p along y"
        first, second = parse_instructions(text), parse_instructions(text)
        self.assertEqual(first, second)
        assert first.document is not None and second.document is not None
        self.assertEqual(first.document.model_dump_json(), second.document.model_dump_json())
        self.assertEqual(compile_geometry(first.document).plan_or_raise().digest, compile_geometry(second.document).plan_or_raise().digest)
        failed = TWO + "place q next to p. place q on top of c"
        self.assertEqual(parse_instructions(failed).diagnostics, parse_instructions(failed).diagnostics)


class PlacementDiagnosticTests(unittest.TestCase):
    def rejected(self, text: str, code: InstructionErrorCode, **options: object):  # type: ignore[no-untyped-def]
        result = parse_instructions(text, **options)  # type: ignore[arg-type]
        self.assertIsNone(result.document, text)
        self.assertEqual([d.code for d in result.diagnostics], [code], [(d.code.value, d.detail) for d in result.diagnostics])
        return result.diagnostics[0]

    def test_references(self) -> None:
        self.rejected(TWO + "place c on top of p", Code.UNKNOWN_REFERENCE)
        self.rejected(TWO + "place q on top of nowhere", Code.UNKNOWN_REFERENCE)
        self.rejected("a 1 mm cube. a 2 mm cube. a sphere of radius 3 mm named s. place s on the cube", Code.AMBIGUOUS_REFERENCE)
        self.rejected("place it on top of it", Code.UNKNOWN_REFERENCE)
        self.rejected(TWO + "subtract q from p. place q on p", Code.CONSUMED_REFERENCE)
        self.assertIn("two", self.rejected(TWO + "a 1 mm cube named c. place q on top of p and to the right of c", Code.CONFLICTING_PARAMETER).detail)
        self.assertIn("itself", self.rejected(TWO + "place q on top of q", Code.CONFLICTING_PARAMETER).detail)
        self.rejected(TWO + "center p in p", Code.CONFLICTING_PARAMETER)

    def test_conflicting_constraints(self) -> None:
        for text in (
            "place q above p and below p", "place q on top of p and above p", "place q 2 mm on top of p",
            "place q on top of p with a gap of 2 mm", "place q 5 mm above p with a gap of 5 mm",
            "place q above p with a gap of 1 mm with a gap of 2 mm", "place q above p and right of p with a gap of 1 mm",
            "place q on top of p centered along z", "place q above p centered centered", "place q 1 mm 2 mm above p",
            "place q above p, right of p, in front of p centered", "center q on p along z", "align q with the left and right of p",
            "align q with p along x and x",
        ):
            with self.subTest(text=text):
                self.rejected(TWO + text, Code.CONFLICTING_PARAMETER)

    def test_invalid_values(self) -> None:
        self.assertIn("negative", self.rejected(TWO + "place q -2 mm above p", Code.INVALID_DIMENSION).detail)
        self.rejected(TWO + "place q above p with a gap of -1 mm", Code.INVALID_DIMENSION)
        self.rejected(TWO + "place q " + "9" * 400 + " mm above p", Code.INVALID_DIMENSION)
        self.rejected(TWO + "place q 2 above p", Code.MISSING_UNIT, default_unit=None)
        self.rejected(TWO + "place q 2 degrees above p", Code.INVALID_UNIT)
        too_far = parse_instructions(TWO + "place q 2000 km above p".replace("km", "m") + "00000")
        self.assertFalse(too_far.ok)
        beyond = parse_instructions(TWO + "place q 2000000 m above p")
        self.assertEqual([d.code for d in beyond.diagnostics], [Code.INVALID_SPECIFICATION])
        self.assertEqual([(d.code.value, d.limit) for d in beyond.compiler_diagnostics], [("invalid_parameter", "max_length")])

    def test_unsupported_and_incomplete(self) -> None:
        for word in ("next to", "beside", "inside", "between", "near", "around", "against", "over", "in", "to"):
            with self.subTest(word=word):
                diagnostic = self.rejected(TWO + f"place q {word} p", Code.UNSUPPORTED_RELATIONSHIP)
                self.assertIs(diagnostic.category, InstructionErrorCategory.UNSUPPORTED)
        self.rejected(TWO + "center q next to p", Code.UNSUPPORTED_RELATIONSHIP)
        self.rejected(TWO + "align q with p sideways", Code.UNSUPPORTED_RELATIONSHIP)
        self.rejected(TWO + "place q on top of p (please)", Code.UNSUPPORTED_INSTRUCTION)
        for text in ("put q", "place q centered", "place q 5 mm", "place q on top of", "align q with p", "align q", "center q p", "center", "align q with the left of"):
            with self.subTest(text=text):
                self.rejected(TWO + text, Code.MISSING_PARAMETER)
        self.rejected(TWO + "place a 5 mm cube on top of p", Code.UNSUPPORTED_INSTRUCTION)
        self.rejected(TWO + "put a 5 mm cube on p", Code.UNSUPPORTED_INSTRUCTION)
        self.rejected(TWO + "place q to the top of p", Code.UNSUPPORTED_RELATIONSHIP)
        self.rejected(TWO + "place the box inside p", Code.UNSUPPORTED_RELATIONSHIP)  # "the box" is q
        self.rejected(TWO + "place it near p", Code.UNSUPPORTED_RELATIONSHIP)
        self.rejected(TWO + "place q above p with a lot of room", Code.UNSUPPORTED_INSTRUCTION)

    def test_a_failed_object_does_not_cascade(self) -> None:
        result = parse_instructions("a torus named ring. a 5 mm cube named c. place ring on top of c. place c on ring")
        self.assertEqual([d.code for d in result.diagnostics], [Code.UNSUPPORTED_SHAPE])
        # "block" is a shape word, so it is not a valid name; later uses of it must not fall back to "the box".
        result = parse_instructions("a 10 x 10 x 2 mm box named base. a 2 mm cube named block. place block on base. move block up 1 mm")
        self.assertEqual([d.code for d in result.diagnostics], [Code.INVALID_NAME])
        self.assertEqual([s.action for s in result.statements], [InstructionAction.CREATE])

    def test_limits(self) -> None:
        self.rejected(TWO + "place q on p. " * 5, Code.LIMIT_EXCEEDED, limits=InstructionLimits(max_statements=4))
        self.assertTrue(parse_instructions(TWO + "place q on p. place p on q. " * 20).ok)

    def test_the_new_code_is_unsupported(self) -> None:
        self.assertIs(CATEGORIES[Code.UNSUPPORTED_RELATIONSHIP], InstructionErrorCategory.UNSUPPORTED)


class CompatibilityTests(unittest.TestCase):
    def test_place_still_creates(self) -> None:
        for text, shape in (("place a 10 mm cube", "cube"), ("place cube with side 5 mm", "cube"), ("place one sphere of radius 2 mm", "sphere"),
                            ("place cube with side 5 mm named top", "cube"), ("place 10 x 10 x 2 mm plate", "plate")):  # fmt: skip
            with self.subTest(text=text):
                (statement,) = parsed(text).statements
                self.assertEqual((statement.action, statement.shape), (InstructionAction.CREATE, shape))

    def test_names_stay_valid(self) -> None:
        for name in ("top", "front", "bottom", "another", "center", "align", "gap", "position", "put", "side_a", "above_1"):
            with self.subTest(name=name):
                result = parsed(f"a 5 mm cube named {name}. move {name} up 1 mm")
                self.assertEqual(result.statements[-1].object, name)
        self.assertEqual(placements(parsed("a 5 mm cube named top. a 2 mm cube named bottom. place bottom under top")), [("bottom", "top", [("z", "before", 0.0)])])

    def test_a_trailing_axis_word_is_not_a_separator(self) -> None:
        self.assertEqual(parsed("a 20 mm cube. rotate it 90 degrees about x.").statements[-1].axis, "x")
        self.assertEqual(parsed("a 100x.5x2 mm box").document.nodes[0].size_y, 0.5)  # type: ignore[union-attr]


class WorkflowTests(unittest.TestCase):
    def test_every_component_is_verified_and_exported(self) -> None:
        from shapein3d.contracts import ExportFormat

        text = "a 60 x 40 x 5 mm plate named base. a cylinder with radius 4 mm and height 20 mm named post. a sphere of radius 6 mm named knob. " \
               "place post on base centered. place knob on post centered. align post with the left of base"  # fmt: skip
        result = generate_from_instructions(text, workflow=GeometryGenerationWorkflow(export_format=ExportFormat.STL))
        self.assertTrue(result.ok, result.generation and result.generation.failure)
        assert result.generation is not None
        self.assertEqual([o.name for o in result.generation.outputs], ["base", "knob", "post"])
        for output in result.generation.outputs:
            self.assertTrue(output.verification.verified)
            self.assertTrue(output.export is not None and output.export.result.verified)

    def test_a_placed_tool_in_a_boolean(self) -> None:
        text = "a 20 x 20 x 10 mm box named body. a cylinder with radius 3 mm and height 30 mm named bore. move bore right 40 mm. " \
               "center bore in body. subtract bore from body"  # fmt: skip
        result = parse_instructions(text)
        self.assertTrue(result.ok)
        if ENGINES:
            from shapein3d.geometry.adapters import TrimeshManifoldKernel

            generated_run = generate_from_instructions(text, workflow=GeometryGenerationWorkflow(kernels=[TrimeshManifoldKernel()]))
            self.assertTrue(generated_run.ok, generated_run.generation and generated_run.generation.failure)
        else:
            generated_run = generate_from_instructions(text)
            assert generated_run.generation is not None and generated_run.generation.execution is not None
            self.assertEqual([d.code for d in generated_run.generation.execution.diagnostics], [ExecutionCode.KERNEL_UNAVAILABLE])


class ExampleTests(unittest.TestCase):
    EXAMPLE = Path(__file__).resolve().parents[3] / "examples" / "spatial-composition" / "compose_assembly.py"

    def run_example(self, *arguments: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        with tempfile.TemporaryDirectory() as directory:
            completed = subprocess.run(
                [sys.executable, "-W", "error", str(self.EXAMPLE), *arguments, "-o", directory],
                capture_output=True, text=True, timeout=300, check=False,
            )  # fmt: skip
            return completed, sorted(p.name for p in Path(directory).iterdir())

    def test_the_built_in_assembly(self) -> None:
        completed, files = self.run_example()
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertEqual(files, ["assembly.stl", "drawer.stl", "knob.stl", "leg.stl", "shelf.stl"])
        self.assertEqual(completed.stdout.count("verified: True"), 4)
        self.assertIn("leg: x -60..-52, y -30..-22, z -82..-2 mm", completed.stdout)
        self.assertIn("drawer relative to shelf: x center, y center, z after; moved by (0, 0, 9.5) mm", completed.stdout)

    def test_a_rejected_relationship(self) -> None:
        completed, files = self.run_example("a 10 mm cube named a1. a 2 mm cube named b1. place b1 between a1", "--format", "obj")
        self.assertEqual((completed.returncode, files), (1, []))
        self.assertIn("unsupported_relationship", completed.stdout)


class ReadmeTests(unittest.TestCase):
    """The README section "Spatial composition": its example runs and its table lists the vocabulary."""

    @staticmethod
    def section() -> str:
        text = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8").replace("\r\n", "\n")
        start = text.index("\n## Spatial composition\n")
        return text[start : text.index("\n## ", start + 1)]

    def test_the_example_runs(self) -> None:
        (block,) = re.findall(r"```python\n(.*?)```", self.section(), flags=re.DOTALL)
        namespace: dict[str, Any] = {"__name__": "readme_spatial_example"}
        exec(compile(block, "README spatial composition block", "exec"), namespace)
        self.assertTrue(namespace["assembly"].ok)

    def test_the_table_lists_every_relationship(self) -> None:
        table = self.section().split("### Semantics")[1].split("\n### ")[0]
        documented = set(re.findall(r"`([a-z ]+)`", table))
        for words, _ in RELATIONSHIPS:
            self.assertIn(" ".join(words), documented)
        for word in ("next to", "beside", "near", "inside", "around", "between", "against", "over"):
            self.assertIn(word.split()[0], UNSUPPORTED_RELATIONSHIPS)


class RobustnessTests(unittest.TestCase):
    WORDS = (
        "place put position center centre align p q it the on top of above below under left right in front behind to "
        "with gap and along x y z axes centered of side bottom next inside between 0 1 2.5 -3 mm cm , ."
    ).split()

    def test_random_placement_salad_never_raises(self) -> None:
        rng = random.Random(20261212)
        for _ in range(3000):
            text = TWO + " ".join(rng.choice(self.WORDS) for _ in range(rng.randint(1, 14)))
            result = parse_instructions(text)
            self.assertEqual(result.ok, result.document is not None and not result.diagnostics, text)
