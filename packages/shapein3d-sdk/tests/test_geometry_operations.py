"""Tests for the mesh operation request and result contracts."""

import json
import unittest

from pydantic import ValidationError

from geometry_samples import cube, mesh, tetrahedron
from shapein3d.contracts import Transform3D, Vector3D
from shapein3d.geometry import (
    MeshBooleanOperation,
    MeshBooleanRequest,
    MeshRepairAction,
    MeshRepairRequest,
    MeshRepairResult,
    MeshSimplificationRequest,
    MeshTransformRequest,
)

MOVE = Transform3D.from_translation(Vector3D(x=1, y=2, z=3))


class EnumTests(unittest.TestCase):
    def test_boolean_operations(self) -> None:
        self.assertEqual([(m.name, m.value) for m in MeshBooleanOperation], [("UNION", "union"), ("DIFFERENCE", "difference"), ("INTERSECTION", "intersection")])

    def test_repair_actions(self) -> None:
        original = ["remove_degenerate_faces", "remove_duplicate_faces", "merge_coincident_vertices", "fix_winding", "fill_holes"]
        added_in_m008_t04 = [
            "remove_unreferenced_vertices",
            "remove_reversed_duplicate_faces",
            "merge_near_coincident_vertices",
            "split_non_manifold_vertices",
            "orient_outward",
        ]
        self.assertEqual([m.value for m in MeshRepairAction][: len(original)], original)  # stable, in order
        self.assertEqual([m.value for m in MeshRepairAction], original + added_in_m008_t04)

    def test_unknown_values_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            MeshBooleanRequest(operation="xor", left=tetrahedron(), right=tetrahedron())  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            MeshRepairRequest(mesh=tetrahedron(), actions=("fix_everything",))  # type: ignore[arg-type]


class TransformRequestTests(unittest.TestCase):
    def test_valid_request(self) -> None:
        request = MeshTransformRequest(mesh=tetrahedron(), transform=MOVE)
        self.assertEqual(request.mesh, tetrahedron())
        self.assertEqual(request.transform, MOVE)

    def test_both_fields_are_required_and_typed(self) -> None:
        with self.assertRaises(ValidationError):
            MeshTransformRequest(mesh=tetrahedron())  # type: ignore[call-arg]
        with self.assertRaises(ValidationError):
            MeshTransformRequest(mesh=tetrahedron(), transform=((1, 0, 0, 0),))  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            MeshTransformRequest(mesh="mesh", transform=MOVE)  # type: ignore[arg-type]

    def test_round_trip_and_immutability(self) -> None:
        request = MeshTransformRequest(mesh=cube(), transform=MOVE)
        self.assertEqual(MeshTransformRequest.model_validate_json(request.model_dump_json()), request)
        with self.assertRaises(ValidationError):
            request.mesh = tetrahedron()  # type: ignore[misc]
        self.assertEqual(hash(request), hash(MeshTransformRequest(mesh=cube(), transform=MOVE)))


class BooleanRequestTests(unittest.TestCase):
    def test_every_operation_is_accepted(self) -> None:
        for op in MeshBooleanOperation:
            request = MeshBooleanRequest(operation=op, left=tetrahedron(), right=cube())
            self.assertIs(request.operation, op)

    def test_operands_must_use_the_same_unit(self) -> None:
        with self.assertRaisesRegex(ValidationError, "never converted"):
            MeshBooleanRequest(operation="union", left=tetrahedron("mm"), right=tetrahedron("m"))

    def test_operands_with_the_same_non_default_unit_are_fine(self) -> None:
        MeshBooleanRequest(operation="union", left=tetrahedron("in"), right=cube("in"))

    def test_empty_operands_are_valid_requests(self) -> None:
        MeshBooleanRequest(operation="difference", left=mesh([]), right=tetrahedron())

    def test_the_operands_keep_their_order(self) -> None:
        request = MeshBooleanRequest(operation="difference", left=tetrahedron(), right=cube())
        self.assertEqual(request.left.face_count, 4)
        self.assertEqual(request.right.face_count, 12)

    def test_round_trip_and_unit_check_on_json(self) -> None:
        request = MeshBooleanRequest(operation="union", left=tetrahedron(), right=cube())
        self.assertEqual(MeshBooleanRequest.model_validate_json(request.model_dump_json()), request)
        data = json.loads(request.model_dump_json())
        data["right"]["unit"] = "cm"
        with self.assertRaises(ValidationError):
            MeshBooleanRequest.model_validate_json(json.dumps(data))

    def test_a_request_edited_without_validation_is_caught_on_reuse(self) -> None:
        request = MeshBooleanRequest(operation="union", left=tetrahedron(), right=cube())
        edited = request.model_copy(update={"right": cube("m")})
        with self.assertRaises(ValidationError):
            MeshBooleanRequest.model_validate(edited)


class SimplificationRequestTests(unittest.TestCase):
    def test_exactly_one_goal(self) -> None:
        MeshSimplificationRequest(mesh=cube(), target_face_count=6)
        MeshSimplificationRequest(mesh=cube(), max_error=0.01)
        with self.assertRaisesRegex(ValidationError, "exactly one"):
            MeshSimplificationRequest(mesh=cube())
        with self.assertRaisesRegex(ValidationError, "exactly one"):
            MeshSimplificationRequest(mesh=cube(), target_face_count=6, max_error=0.01)

    def test_goal_values_are_validated(self) -> None:
        for bad in (0, -1, True, 1.5, "3"):
            with self.subTest(target=bad):
                with self.assertRaises(ValidationError):
                    MeshSimplificationRequest(mesh=cube(), target_face_count=bad)  # type: ignore[arg-type]
        for bad in (0, 0.0, -1.0, float("nan"), float("inf"), True, "0.1"):
            with self.subTest(error=bad):
                with self.assertRaises(ValidationError):
                    MeshSimplificationRequest(mesh=cube(), max_error=bad)  # type: ignore[arg-type]

    def test_round_trip(self) -> None:
        request = MeshSimplificationRequest(mesh=cube("cm"), max_error=0.25)
        self.assertEqual(MeshSimplificationRequest.model_validate_json(request.model_dump_json()), request)


class RepairRequestTests(unittest.TestCase):
    def test_valid_actions(self) -> None:
        request = MeshRepairRequest(mesh=cube(), actions=(MeshRepairAction.FIX_WINDING, MeshRepairAction.FILL_HOLES))
        self.assertEqual(request.actions, (MeshRepairAction.FIX_WINDING, MeshRepairAction.FILL_HOLES))

    def test_at_least_one_action_is_required_so_nothing_is_repaired_by_default(self) -> None:
        with self.assertRaisesRegex(ValidationError, "at least one"):
            MeshRepairRequest(mesh=cube(), actions=())
        with self.assertRaises(ValidationError):
            MeshRepairRequest(mesh=cube())  # type: ignore[call-arg]

    def test_repeated_actions_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValidationError, "repeat"):
            MeshRepairRequest(mesh=cube(), actions=("fix_winding", "fix_winding"))  # type: ignore[arg-type]

    def test_actions_are_a_tuple_that_keeps_its_order(self) -> None:
        request = MeshRepairRequest(mesh=cube(), actions=["fill_holes", "fix_winding"])  # type: ignore[arg-type]
        self.assertIsInstance(request.actions, tuple)
        self.assertEqual([a.value for a in request.actions], ["fill_holes", "fix_winding"])

    def test_result(self) -> None:
        result = MeshRepairResult(mesh=cube(), applied_actions=(MeshRepairAction.FIX_WINDING,))
        self.assertEqual(MeshRepairResult.model_validate_json(result.model_dump_json()), result)
        MeshRepairResult(mesh=cube(), applied_actions=())
        with self.assertRaises(ValidationError):
            MeshRepairResult(mesh=cube(), applied_actions=("fix_winding", "fix_winding"))  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            MeshRepairResult(mesh=cube())  # type: ignore[call-arg]


class SchemaTests(unittest.TestCase):
    def test_every_field_is_described_and_unknown_fields_rejected(self) -> None:
        for model in (MeshTransformRequest, MeshBooleanRequest, MeshSimplificationRequest, MeshRepairRequest, MeshRepairResult):
            schema = model.model_json_schema()
            self.assertFalse(schema["additionalProperties"], model.__name__)
            for name, field in schema["properties"].items():
                self.assertTrue(field.get("description"), f"{model.__name__}.{name}")
        with self.assertRaises(ValidationError):
            MeshTransformRequest(mesh=tetrahedron(), transform=MOVE, strict=True)  # type: ignore[call-arg]


if __name__ == "__main__":
    unittest.main()
