"""Tests of graph validation and type checking in ``compile_geometry`` (M009-T01)."""

import json
import unittest

from pydantic import ValidationError

from compiler_samples import V, box, branching, bracket, chain, document, mesh_ref, move
from shapein3d.compiler import (
    BooleanNode,
    CompilerLimits,
    ConeNode,
    DiagnosticCategory,
    DiagnosticCode,
    DiagnosticSeverity,
    OutputSelection,
    RotateNode,
    ScaleNode,
    SphereNode,
    TubeNode,
    compile_geometry,
)
from shapein3d.contracts import GeometryRef

D = DiagnosticCode


def codes(result) -> list[str]:  # type: ignore[no-untyped-def]
    return [d.code.value for d in result.diagnostics]


class GraphShapeTests(unittest.TestCase):
    def test_a_linear_graph(self) -> None:
        plan = compile_geometry(chain(4)).plan_or_raise()
        self.assertEqual([s.node_id for s in plan.steps], ["n0", "n1", "n2", "n3"])
        self.assertEqual([s.inputs for s in plan.steps], [(), (0,), (1,), (2,)])
        self.assertEqual([s.depth for s in plan.steps], [1, 2, 3, 4])

    def test_a_branching_graph_with_two_outputs(self) -> None:
        plan = compile_geometry(branching()).plan_or_raise()
        order = [s.node_id for s in plan.steps]
        for step in plan.steps:
            for i in step.inputs:
                self.assertLess(i, step.index)
        self.assertEqual(order.index("core"), 1)  # 'ball' and 'core' are ready first; ids decide
        self.assertEqual(order[0], "ball")
        self.assertEqual([o.name for o in plan.outputs], ["big", "cut"])
        self.assertEqual(plan.dependencies("cut"), ("ball", "core", "left", "right", "pair"))
        self.assertEqual(plan.dependencies("big"), ("core", "left", "right", "pair"))
        self.assertEqual(plan.step_for("pair").inputs, (plan.step_for("left").index, plan.step_for("right").index))  # type: ignore[union-attr]

    def test_disconnected_nodes_are_reported_and_left_out(self) -> None:
        doc = document([box("a"), box("b"), SphereNode(id="lonely", radius=1), move("c", "b")], [("o", "a")])
        result = compile_geometry(doc)
        plan = result.plan_or_raise()
        self.assertEqual([s.node_id for s in plan.steps], ["a"])
        self.assertEqual(plan.unused_nodes, ("b", "c", "lonely"))
        self.assertEqual([(d.code, d.node_id) for d in result.warnings], [(D.UNUSED_NODE, "b"), (D.UNUSED_NODE, "c"), (D.UNUSED_NODE, "lonely")])
        self.assertEqual(plan.diagnostics, result.warnings)

    def test_an_output_may_select_an_intermediate_node(self) -> None:
        plan = compile_geometry(document([box("a"), move("b", "a")], [("final", "b"), ("raw", "a")])).plan_or_raise()
        self.assertEqual({o.name: o.step for o in plan.outputs}, {"final": 1, "raw": 0})


class StructuralErrorTests(unittest.TestCase):
    def test_duplicate_node_ids(self) -> None:
        result = compile_geometry(document([box("a"), box("a", 1, 1, 1), move("m", "a")], [("o", "m")]))
        self.assertFalse(result.succeeded)
        (error,) = result.errors
        self.assertIs(error.code, D.DUPLICATE_NODE_ID)
        self.assertEqual((error.node_id, error.location), ("a", ("nodes", 1, "id")))
        self.assertIs(error.category, DiagnosticCategory.INVALID_GRAPH)

    def test_duplicate_output_names(self) -> None:
        result = compile_geometry(document([box("a"), box("b")], [("o", "a"), ("o", "b")]))
        self.assertEqual(codes(result), ["duplicate_output_name"])

    def test_missing_dependencies_are_all_reported_with_their_locations(self) -> None:
        doc = document([box("a"), move("m", "ghost"), BooleanNode(id="u", operation="union", inputs=("a", "phantom", "m"))], [("o", "u")])
        result = compile_geometry(doc)
        missing = [(d.node_id, d.location, d.related_nodes) for d in result.errors]
        self.assertEqual(missing, [("m", ("nodes", 1, "input"), ("ghost",)), ("u", ("nodes", 2, "inputs", 1), ("phantom",))])
        self.assertTrue(all(d.category is DiagnosticCategory.MISSING_DEPENDENCY for d in result.errors))

    def test_invalid_output_reference(self) -> None:
        result = compile_geometry(document([box("a")], [("o", "nowhere")]))
        (error,) = result.errors
        self.assertIs(error.code, D.INVALID_OUTPUT_REFERENCE)
        self.assertEqual((error.location, error.related_nodes), (("outputs", 0, "node"), ("nowhere",)))

    def test_cycles_are_reported_with_their_members_in_order(self) -> None:
        doc = document(
            [move("a", "c"), move("b", "a"), move("c", "b"), move("self", "self"), box("ok"), move("tail", "a")],
            [("o", "ok"), ("p", "tail")],
        )
        result = compile_geometry(doc)
        cycles = [(d.code, d.related_nodes) for d in result.errors]
        self.assertEqual(cycles, [(D.CIRCULAR_DEPENDENCY, ("a", "b", "c")), (D.CIRCULAR_DEPENDENCY, ("self",))])
        self.assertIsNone(result.plan)

    def test_a_cycle_through_a_boolean(self) -> None:
        doc = document([box("a"), BooleanNode(id="u", operation="union", inputs=("a", "m")), move("m", "u")], [("o", "u")])
        (error,) = compile_geometry(doc).errors
        self.assertEqual(error.related_nodes, ("m", "u"))

    def test_a_cycle_among_unused_nodes_is_still_an_error(self) -> None:
        doc = document([box("a"), move("x", "y"), move("y", "x")], [("o", "a")])
        self.assertEqual(codes(compile_geometry(doc)), ["circular_dependency"])

    def test_unsupported_operations_and_bad_parameters_from_json(self) -> None:
        source = {
            "ir_version": 1,
            "coordinate_convention": "shapein3d_rh_z_up_v1",
            "nodes": [
                {"id": "a", "op": "box", "size_x": 1, "size_y": -1, "size_z": 1},
                {"id": "b", "op": "loft", "profiles": []},
                {"id": "c", "op": "sphere"},
                {"radius": 1, "op": "sphere"},
                {"id": "d"},
                {"id": "e", "op": "rotate", "input": "a", "axis": {"x": 0, "y": 0, "z": 0}, "angle": 1},
            ],
            "outputs": [{"name": "o", "node": "a"}],
        }
        result = compile_geometry(json.dumps(source))
        found = [(d.code.value, d.node_id, d.location) for d in result.diagnostics]
        self.assertEqual(
            found,
            [
                ("invalid_parameter", "a", ("nodes", 0, "size_y")),
                ("unsupported_operation", "b", ("nodes", 1, "op")),
                ("invalid_parameter", "c", ("nodes", 2, "radius")),
                ("invalid_parameter", None, ("nodes", 3, "id")),
                ("invalid_ir", "d", ("nodes", 4, "op")),
                ("invalid_parameter", "e", ("nodes", 5, "axis")),
            ],
        )
        self.assertIn("zero vector", result.diagnostics[-1].detail)  # type: ignore[operator]
        self.assertTrue(all(d.severity is DiagnosticSeverity.ERROR for d in result.diagnostics))

    def test_parameters_beyond_the_configured_magnitudes(self) -> None:
        doc = document(
            [box("a", 2e9, 1, 1), move("m", "a", x=-5e9), ScaleNode(id="s", input="m", factor_x=1e-12, factor_y=1, factor_z=1e12)],
            [("o", "s")],
        )
        result = compile_geometry(doc)
        found = [(d.code.value, d.location[-1], d.limit) for d in result.errors]
        self.assertEqual(
            found,
            [("invalid_parameter", "size_x", "max_length"), ("invalid_parameter", "offset.x", "max_length"),
             ("invalid_parameter", "factor_x", "min_scale_factor"), ("invalid_parameter", "factor_z", "max_scale_factor")],
        )
        self.assertTrue(compile_geometry(doc, limits=CompilerLimits(max_length=1e10, min_scale_factor=1e-13, max_scale_factor=1e13)).succeeded)

    def test_cone_and_tube_lengths_are_bounded(self) -> None:
        doc = document(
            [ConeNode(id="c", radius=2e9, height=1), ConeNode(id="d", radius=1, height=2e9),
             TubeNode(id="t", outer_radius=2e9, inner_radius=1, height=1), TubeNode(id="u", outer_radius=2, inner_radius=1, height=2e9)],
            [("c", "c"), ("d", "d"), ("t", "t"), ("u", "u")],
        )  # fmt: skip
        found = [(d.node_id, d.code.value, d.location[-1], d.limit) for d in compile_geometry(doc).errors]
        self.assertEqual(found, [
            ("c", "invalid_parameter", "radius", "max_length"), ("d", "invalid_parameter", "height", "max_length"),
            ("t", "invalid_parameter", "outer_radius", "max_length"), ("u", "invalid_parameter", "height", "max_length"),
        ])  # fmt: skip
        self.assertTrue(compile_geometry(doc, limits=CompilerLimits(max_length=1e10)).succeeded)

    def test_a_tube_hole_must_be_narrower_than_the_tube(self) -> None:
        for inner in (2.0, 3.0):
            with self.subTest(inner=inner), self.assertRaises(ValidationError) as caught:
                TubeNode(id="t", outer_radius=2.0, inner_radius=inner, height=1.0)
            self.assertIn("inner_radius must be less than outer_radius", str(caught.exception))
        self.assertEqual(TubeNode(id="t", outer_radius=2.0, inner_radius=1.999, height=1.0).inner_radius, 1.999)


class TypeCheckingTests(unittest.TestCase):
    def test_compatible_connections(self) -> None:
        plan = compile_geometry(bracket()).plan_or_raise()
        self.assertTrue(all(s.representation == "solid" for s in plan.steps))
        refs = document([mesh_ref("a"), mesh_ref("b"), BooleanNode(id="u", operation="union", inputs=("a", "b")), RotateNode(id="r", input="u", axis=V(0, 0, 1), angle=1)],
                        [OutputSelection(name="o", node="r", representation="mesh")])
        self.assertEqual([s.representation.value for s in compile_geometry(refs).plan_or_raise().steps], ["mesh", "mesh", "mesh", "mesh"])

    def test_mixing_mesh_and_solid_is_a_type_mismatch(self) -> None:
        doc = document([box("a"), mesh_ref("m"), BooleanNode(id="u", operation="union", inputs=("a", "m")), move("t", "u")], [("o", "t")])
        result = compile_geometry(doc)
        (error,) = result.errors
        self.assertIs(error.code, D.TYPE_MISMATCH)
        self.assertEqual((error.node_id, error.related_nodes), ("u", ("a", "m")))
        self.assertIs(error.category, DiagnosticCategory.TYPE_MISMATCH)

    def test_an_output_must_have_the_expected_representation(self) -> None:
        result = compile_geometry(document([box("a")], [OutputSelection(name="o", node="a", representation="mesh")]))
        (error,) = result.errors
        self.assertEqual((error.code, error.location), (D.TYPE_MISMATCH, ("outputs", 0, "representation")))

    def test_a_reference_in_another_unit_is_an_error_never_a_conversion(self) -> None:
        result = compile_geometry(document([mesh_ref("m", unit="cm")], [("o", "m")]))
        (error,) = result.errors
        self.assertIs(error.code, D.UNIT_MISMATCH)
        self.assertTrue(compile_geometry(document([mesh_ref("m", unit="cm")], [("o", "m")], unit="cm")).succeeded)

    def test_advisories(self) -> None:
        doc = document(
            [box("a"), mesh_ref("r", pinned=False), ScaleNode(id="mirror", input="a", factor_x=-1, factor_y=1, factor_z=1),
             BooleanNode(id="u", operation="union", inputs=("mirror", "a", "mirror"))],
            [("o", "u"), ("ref", "r")],
        )
        result = compile_geometry(doc)
        self.assertTrue(result.succeeded)
        self.assertEqual({d.code for d in result.warnings}, {D.UNPINNED_REFERENCE, D.MIRRORING_TRANSFORM, D.REPEATED_INPUT})
        self.assertTrue(all(d.category is DiagnosticCategory.ADVISORY for d in result.warnings))

    def test_a_coordinate_convention_mismatch_is_reported(self) -> None:
        data = json.loads(document([box("a")], [("o", "a")]).model_dump_json())
        data["coordinate_convention"] = "gltf_y_up"
        (error,) = compile_geometry(data).errors
        self.assertIs(error.code, D.UNSUPPORTED_COORDINATE_CONVENTION)

    def test_a_reference_is_a_reference_not_a_path(self) -> None:
        data = json.loads(document([mesh_ref("m")], [("o", "m")]).model_dump_json())
        data["nodes"][0]["geometry"] = "C:/models/part.stl"
        (error,) = compile_geometry(data).errors
        self.assertEqual((error.code, error.location), (D.INVALID_PARAMETER, ("nodes", 0, "geometry")))
        GeometryRef.model_validate(json.loads(document([mesh_ref("m")], [("o", "m")]).model_dump_json())["nodes"][0]["geometry"])


if __name__ == "__main__":
    unittest.main()
