"""Tests of the geometry IR contracts (M009-T01). Pure data: nothing here compiles or executes."""

import json
import math
import unittest

from pydantic import ValidationError

from compiler_samples import PINNED, V, box, bracket, document, mesh_ref, move
from shapein3d.compiler import (
    COORDINATE_CONVENTION,
    IR_VERSION,
    OPERATIONS,
    SUPPORTED_IR_VERSIONS,
    BooleanNode,
    BooleanOperation,
    BoxNode,
    CylinderNode,
    GeometryDocument,
    GeometryRefNode,
    OutputSelection,
    RotateNode,
    ScaleNode,
    SourceAnnotation,
    SphereNode,
    TranslateNode,
)
from shapein3d.compiler.ir import node_inputs
from shapein3d.contracts import ContractModel, LengthUnit
from shapein3d.geometry import COORDINATE_CONVENTION as MESH_CONVENTION
from shapein3d.geometry import MeshBooleanOperation


class ConstantTests(unittest.TestCase):
    def test_versions_and_convention(self) -> None:
        self.assertEqual(IR_VERSION, 1)
        self.assertEqual(SUPPORTED_IR_VERSIONS, frozenset({1}))
        self.assertEqual(COORDINATE_CONVENTION, "shapein3d_rh_z_up_v1")
        self.assertEqual(COORDINATE_CONVENTION, MESH_CONVENTION)

    def test_operations(self) -> None:
        # cone and tube were added by the local-first milestone, as an additive change to IR version 1.
        # place was added by M012B-T01 (spatial composition), also additively, at the end.
        self.assertEqual(
            OPERATIONS, ("box", "sphere", "cylinder", "cone", "tube", "geometry_ref", "translate", "rotate", "scale", "boolean", "place")
        )

    def test_boolean_operations_match_the_mesh_contract(self) -> None:
        self.assertEqual([o.value for o in BooleanOperation], [o.value for o in MeshBooleanOperation])

    def test_every_contract_follows_the_sdk_conventions(self) -> None:
        for model in (BoxNode, SphereNode, CylinderNode, GeometryRefNode, TranslateNode, RotateNode, ScaleNode, BooleanNode, OutputSelection, GeometryDocument, SourceAnnotation):
            with self.subTest(model=model.__name__):
                self.assertTrue(issubclass(model, ContractModel))
                self.assertIs(model.model_config["frozen"], True)
                self.assertEqual(model.model_config["extra"], "forbid")


class PrimitiveTests(unittest.TestCase):
    def test_valid_primitives(self) -> None:
        self.assertEqual(box().op, "box")
        self.assertEqual(SphereNode(id="s", radius=1).radius, 1.0)
        self.assertEqual(CylinderNode(id="c", radius=2, height=3).height, 3.0)
        self.assertIs(type(SphereNode(id="s", radius=1).radius), float)

    def test_dimensions_must_be_positive_finite_strict_numbers(self) -> None:
        for bad in (0, -1, 0.0, -0.0, float("inf"), float("nan"), True, "1", None):
            with self.subTest(bad=bad):
                for build in (
                    lambda v: BoxNode(id="b", size_x=v, size_y=1, size_z=1),
                    lambda v: SphereNode(id="s", radius=v),
                    lambda v: CylinderNode(id="c", radius=1, height=v),
                ):
                    with self.assertRaises(ValidationError):
                        build(bad)

    def test_unknown_fields_and_wrong_operations_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            BoxNode(id="b", size_x=1, size_y=1, size_z=1, center=V(0, 0, 0))  # type: ignore[call-arg]
        with self.assertRaises(ValidationError):
            BoxNode(id="b", op="sphere", size_x=1, size_y=1, size_z=1)  # type: ignore[arg-type]

    def test_node_ids(self) -> None:
        for good in ("a", "Box_1", "part.v2", "x-y", "a" * 64):
            box(good)
        for bad in ("", "1box", "_box", "has space", "a" * 65, "é", "box/1", 3, None):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                box(bad)  # type: ignore[arg-type]


class TransformTests(unittest.TestCase):
    def test_translate(self) -> None:
        node = move("m", "b", 1, 2, 3)
        self.assertEqual(node.offset.to_tuple(), (1.0, 2.0, 3.0))
        self.assertEqual(node_inputs(node), ("b",))
        with self.assertRaises(ValidationError):
            TranslateNode(id="m", input="b", offset=(1, 2, 3))  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            TranslateNode(id="m", input="b", offset={"x": float("inf"), "y": 0, "z": 0})  # type: ignore[arg-type]

    def test_rotate_needs_a_nonzero_axis_and_a_finite_angle(self) -> None:
        node = RotateNode(id="r", input="b", axis=V(0, 0, 2), angle=math.pi / 2)
        self.assertEqual(node.axis.to_tuple(), (0.0, 0.0, 2.0))  # kept as given; normalising is the executor's job
        with self.assertRaisesRegex(ValidationError, "zero vector"):
            RotateNode(id="r", input="b", axis=V(0, 0, 0), angle=1)
        for bad in (float("inf"), float("nan"), True, "1"):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                RotateNode(id="r", input="b", axis=V(1, 0, 0), angle=bad)  # type: ignore[arg-type]
        self.assertEqual(math.copysign(1.0, RotateNode(id="r", input="b", axis=V(1, 0, 0), angle=-0.0).angle), 1.0)

    def test_scale_rules_for_zero_and_negative_factors(self) -> None:
        with self.assertRaisesRegex(ValidationError, "must not be zero"):
            ScaleNode(id="s", input="b", factor_x=0, factor_y=1, factor_z=1)
        self.assertFalse(ScaleNode(id="s", input="b", factor_x=2, factor_y=2, factor_z=2).mirrors)
        self.assertTrue(ScaleNode(id="s", input="b", factor_x=-1, factor_y=1, factor_z=1).mirrors)
        self.assertFalse(ScaleNode(id="s", input="b", factor_x=-1, factor_y=-1, factor_z=1).mirrors)
        self.assertTrue(ScaleNode(id="s", input="b", factor_x=-1, factor_y=-1, factor_z=-1).mirrors)


class BooleanAndReferenceTests(unittest.TestCase):
    def test_boolean_needs_at_least_two_inputs(self) -> None:
        node = BooleanNode(id="u", operation="union", inputs=("a", "b", "c"))
        self.assertEqual(node_inputs(node), ("a", "b", "c"))
        for bad in ((), ("a",)):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                BooleanNode(id="u", operation="union", inputs=bad)
        with self.assertRaises(ValidationError):
            BooleanNode(id="u", operation="xor", inputs=("a", "b"))  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            BooleanNode(id="u", operation="union", inputs=("a", "not an id"))

    def test_geometry_reference(self) -> None:
        node = mesh_ref()
        self.assertEqual(node.geometry, PINNED)
        self.assertEqual(node_inputs(node), ())
        with self.assertRaises(ValidationError):
            GeometryRefNode(id="g", geometry=PINNED, representation="mesh")  # type: ignore[call-arg]  # unit is required
        with self.assertRaises(ValidationError):
            GeometryRefNode(id="g", geometry="C:/models/part.stl", representation="mesh", unit="mm")  # type: ignore[arg-type]


class DocumentTests(unittest.TestCase):
    def test_version_and_convention_are_required_and_fixed(self) -> None:
        nodes, outputs = [box()], [OutputSelection(name="o", node="box")]
        GeometryDocument(ir_version=1, coordinate_convention="shapein3d_rh_z_up_v1", nodes=nodes, outputs=outputs)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            GeometryDocument(coordinate_convention="shapein3d_rh_z_up_v1", nodes=nodes, outputs=outputs)  # type: ignore[call-arg,arg-type]
        with self.assertRaises(ValidationError):
            GeometryDocument(ir_version=2, coordinate_convention="shapein3d_rh_z_up_v1", nodes=nodes, outputs=outputs)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            GeometryDocument(ir_version=1, coordinate_convention="y_up", nodes=nodes, outputs=outputs)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            GeometryDocument(ir_version=True, coordinate_convention="shapein3d_rh_z_up_v1", nodes=nodes, outputs=outputs)  # type: ignore[arg-type]

    def test_the_unit_defaults_to_millimetres_and_is_always_serialized(self) -> None:
        doc = document([box()], [("o", "box")])
        self.assertIs(doc.unit, LengthUnit.MM)
        self.assertEqual(json.loads(doc.model_dump_json())["unit"], "mm")
        self.assertIs(document([box()], [("o", "box")], unit="cm").unit, LengthUnit.CM)

    def test_at_least_one_output(self) -> None:
        with self.assertRaises(ValidationError):
            document([box()], [])

    def test_nodes_are_told_apart_by_op(self) -> None:
        doc = GeometryDocument.model_validate(json.loads(bracket().model_dump_json()))
        self.assertEqual([type(n).__name__ for n in doc.nodes], ["BoxNode", "TranslateNode", "CylinderNode", "RotateNode", "BooleanNode"])

    def test_serialization_round_trips_exactly(self) -> None:
        doc = bracket()
        self.assertEqual(GeometryDocument.model_validate_json(doc.model_dump_json()), doc)
        self.assertEqual(GeometryDocument.model_validate_json(doc.model_dump_json()).model_dump_json(), doc.model_dump_json())

    def test_documents_are_immutable(self) -> None:
        doc = bracket()
        with self.assertRaises(ValidationError):
            doc.unit = LengthUnit.CM  # type: ignore[misc]
        with self.assertRaises(ValidationError):
            doc.nodes[0].size_x = 5.0  # type: ignore[union-attr,misc]
        self.assertIsInstance(doc.nodes, tuple)
        self.assertEqual(hash(doc), hash(bracket()))

    def test_annotations_are_bounded_text(self) -> None:
        SourceAnnotation(label="x" * 200)
        with self.assertRaises(ValidationError):
            SourceAnnotation(label="x" * 201)
        with self.assertRaises(ValidationError):
            SourceAnnotation(label=3)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
