"""Tests for AnalysisResult.operations and the provenance rules A10 to A12."""

import ast
import json
import sys
import unittest
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import ValidationError as PydanticValidationError

import shapein3d.contracts.analysis as analysis_module
from shapein3d.contracts import AnalysisResult, ImageRendition, Operation

POLICY = "oriented-png-rgb-white-v1"
SIZE = {"width_px": 620, "height_px": 600}
OTHER_SIZE = {"width_px": 1000, "height_px": 800}


def uid(number: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{number:012d}")


T1, T2, T3 = uid(1), uid(2), uid(3)
M1, M2, M3 = uid(11), uid(12), uid(13)
D1, D2, D3, D4 = uid(21), uid(22), uid(23), uid(24)
O1, O2, O3, O4 = uid(31), uid(32), uid(33), uid(34)
X1, X2 = uid(41), uid(42)
UNKNOWN = uid(999)


def image(media_id: UUID, size: dict[str, int] | None = SIZE) -> dict[str, Any]:
    data: dict[str, Any] = {"kind": "image", "id": str(media_id), "source": {"kind": "upload"}}
    if size is not None:
        data["image_size"] = size
    return data


def video(media_id: UUID) -> dict[str, Any]:
    return {"kind": "video", "id": str(media_id), "source": {"kind": "upload"}}


def document(media_id: UUID) -> dict[str, Any]:
    return {"kind": "document", "id": str(media_id), "source": {"kind": "upload"}}


def target(target_id: UUID) -> dict[str, Any]:
    return {"id": str(target_id), "label": f"target {target_id.int}"}


def detection(detection_id: UUID, target_id: UUID, media_id: UUID) -> dict[str, Any]:
    return {"id": str(detection_id), "target_id": str(target_id), "media": {"input_id": str(media_id)}}


def rendition(media_id: UUID, size: dict[str, int] = SIZE) -> dict[str, Any]:
    return {
        "media_id": str(media_id),
        "sha256": "ab" * 32,
        "size": size,
        "exif_orientation": 1,
        "alpha_composited": False,
        "policy": POLICY,
    }


def detect_op(
    input_id: UUID, outputs: tuple[UUID, ...] = (), op_id: UUID | None = None, size: dict[str, int] = SIZE, **fields: Any
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "kind": "detection",
        "producer": {"name": "shapein3d.intelligence.detect"},
        "provider": "fixture-provider",
        "model": {"name": "fixture-model", "version": "1"},
        "input_ids": [str(input_id)],
        "output_ids": [str(item) for item in outputs],
        "renditions": [rendition(input_id, size)],
        "task_sha256": "cd" * 32,
    }
    if op_id is not None:
        data["id"] = str(op_id)
    data.update(fields)
    return data


def review_op(
    inputs: tuple[UUID, ...], outputs: tuple[UUID, ...], op_id: UUID | None = None, **fields: Any
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "kind": "review",
        "producer": {"name": "shapein3d.checkpoints.apply_reviews"},
        "input_ids": [str(item) for item in inputs],
        "output_ids": [str(item) for item in outputs],
    }
    if op_id is not None:
        data["id"] = str(op_id)
    data.update(fields)
    return data


def review(review_id: UUID, subject: UUID, replacement: UUID | None = None, decision: str = "rejected") -> dict[str, Any]:
    """A review of ``subject``; with ``replacement`` it rejects and replaces it."""
    data: dict[str, Any] = {"id": str(review_id), "subject_id": str(subject), "decision": decision, "reviewer": "user-1"}
    if replacement is not None:
        data["replacement_id"] = str(replacement)
    return data


def replace_op(subject: UUID, replacement: UUID, review_id: UUID, op_id: UUID) -> tuple[dict[str, Any], dict[str, Any]]:
    """A review operation that rejects ``subject`` and replaces it, and its review."""
    return review_op((subject,), (replacement, review_id), op_id), review(review_id, subject, replacement)


def scene(**changes: Any) -> dict[str, Any]:
    """One image, analysed by one detection operation that found one target."""
    data: dict[str, Any] = {
        "schema_version": 1,
        "media_inputs": [image(M1)],
        "targets": [target(T1)],
        "detections": [detection(D1, T1, M1)],
        "operations": [detect_op(M1, (T1, D1), O1)],
    }
    data.update(changes)
    return data


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


def integrity_issues(error: PydanticValidationError) -> list[dict[str, Any]]:
    errors = error.errors()
    assert len(errors) == 1 and errors[0]["type"] == "analysis_result_integrity", errors
    return errors[0]["ctx"]["issues"]


def measurement(measurement_id: UUID, target_id: UUID) -> dict[str, Any]:
    return {
        "id": str(measurement_id),
        "target_id": str(target_id),
        "dimension": "width",
        "value": 10.0,
        "unit": "cm",
        "status": "user_provided",
        "provenance": {"method": "user_input"},
    }


class OperationsTestCase(unittest.TestCase):
    def issues(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**data)
        return integrity_issues(ctx.exception)

    def rules(self, data: dict[str, Any]) -> list[tuple[str, str, int]]:
        return [(item["rule"], item["collection"], item["index"]) for item in self.issues(data)]

    def assert_one_issue(self, data: dict[str, Any], rule: str, index: int, field: str, *fragments: str) -> dict[str, Any]:
        found = self.issues(data)
        self.assertEqual([(item["rule"], item["collection"], item["index"]) for item in found], [(rule, "operations", index)])
        self.assertEqual(found[0]["field"], field)
        for fragment in fragments:
            self.assertIn(fragment, found[0]["detail"])
        return found[0]

    def assert_valid(self, data: dict[str, Any]) -> AnalysisResult:
        return AnalysisResult(**data)


class OperationsFieldTests(OperationsTestCase):
    def test_default_is_an_empty_tuple(self) -> None:
        result = AnalysisResult(schema_version=1)
        self.assertEqual(result.operations, ())
        self.assertIsInstance(result.operations, tuple)

    def test_field_is_appended_after_the_existing_fields(self) -> None:
        self.assertEqual(
            list(AnalysisResult.model_fields),
            ["schema_version", "id", "media_inputs", "targets", "detections", "measurement_set", "producer", "operations", "candidates", "review_requests", "reviews"],
        )

    def test_schema_version_is_still_one(self) -> None:
        self.assertEqual(AnalysisResult(**scene()).schema_version, 1)
        for version in (2, 0, "1", 1.0, True, None):
            with self.subTest(version=version):
                with self.assertRaises(PydanticValidationError):
                    AnalysisResult(**scene(schema_version=version))

    def test_operations_are_validated_and_immutable(self) -> None:
        result = self.assert_valid(scene())
        self.assertEqual(len(result.operations), 1)
        self.assertIsInstance(result.operations[0], Operation)
        with self.assertRaises(PydanticValidationError):
            result.operations = ()  # type: ignore[misc]

    def test_operation_instances_and_lists_are_accepted(self) -> None:
        operation = Operation(**detect_op(M1, (T1, D1), O1))
        result = AnalysisResult(**scene(operations=[operation]))
        self.assertEqual(result.operations, (operation,))

    def test_a_nested_operation_error_is_reported_as_that_contracts_error(self) -> None:
        for operation in (
            detect_op(M1, (T1, D1), O1, input_ids=[str(M1), str(M2)]),
            detect_op(M1, (T1, D1), O1, provider=None),
            review_op((D1,), (), O1),
        ):
            with self.subTest(operation=operation["kind"]):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisResult(**scene(operations=[operation]))
                self.assertNotIn("analysis_result_integrity", error_types(ctx.exception))
                self.assertEqual(ctx.exception.errors()[0]["loc"][0], "operations")

    def test_a_rendition_that_names_another_image_is_rejected_by_the_operation_contract(self) -> None:
        operation = Operation(**detect_op(M1, (T1, D1), O1))
        broken = operation.model_copy(update={"renditions": (ImageRendition(**rendition(M2)),)})
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**scene(operations=[broken]))
        self.assertNotIn("analysis_result_integrity", error_types(ctx.exception))
        self.assertIn("media_id", str(ctx.exception))

    def test_changed_copy_is_checked_again_when_validated(self) -> None:
        result = AnalysisResult(**scene())
        bad = result.model_copy(update={"operations": (Operation(**detect_op(M1, (UNKNOWN,), O2)),)})
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult.model_validate(bad)
        self.assertEqual({item["rule"] for item in integrity_issues(ctx.exception)}, {"A10"})

    def test_serialization_includes_operations_and_round_trips(self) -> None:
        result = AnalysisResult(**scene(operations=[detect_op(M1, (T1, D1), O1, started_at="2024-05-01T12:00:00Z")]))
        dumped = json.loads(result.model_dump_json())
        self.assertEqual(dumped["operations"][0]["kind"], "detection")
        self.assertEqual(dumped["operations"][0]["output_ids"], [str(T1), str(D1)])
        self.assertEqual(AnalysisResult.model_validate_json(result.model_dump_json()), result)
        self.assertEqual(AnalysisResult.model_validate(result.model_dump(mode="json")), result)
        self.assertEqual(AnalysisResult.model_validate(result.model_dump()), result)

    def test_exclude_defaults_omits_an_empty_collection_and_keeps_a_used_one(self) -> None:
        empty = json.loads(AnalysisResult(schema_version=1).model_dump_json(exclude_defaults=True))
        self.assertEqual(empty, {"schema_version": 1, "id": empty["id"]})
        self.assertNotIn("operations", empty)
        used = AnalysisResult(**scene())
        dumped = json.loads(used.model_dump_json(exclude_defaults=True))
        self.assertIn("operations", dumped)
        self.assertEqual(AnalysisResult.model_validate(dumped), used)

    def test_json_schema_describes_the_new_field(self) -> None:
        schema = AnalysisResult.model_json_schema()
        self.assertTrue(schema["properties"]["operations"]["description"])
        self.assertNotIn("operations", schema.get("required", []))
        self.assertEqual(schema["properties"]["schema_version"].get("const", 1), 1)

    def test_a_result_without_operations_is_unaffected_by_the_operation_rules(self) -> None:
        data = scene()
        data["operations"] = []
        result = self.assert_valid(data)
        self.assertEqual(result.operations, ())


class A1OperationIdTests(OperationsTestCase):
    def test_an_operation_id_equal_to_a_target_id_is_a_duplicate(self) -> None:
        data = scene(targets=[target(T1), target(T2)], operations=[detect_op(M1, (T1, D1), T2)])
        found = [item for item in self.issues(data) if item["rule"] == "A1"]
        self.assertEqual([(item["collection"], item["index"]) for item in found], [("operations", 0)])
        self.assertIn("targets[1]", found[0]["detail"])

    def test_two_operations_with_the_same_id_are_duplicates(self) -> None:
        operation, record = replace_op(D1, D2, X2, O1)
        data = scene(operations=[detect_op(M1, (T1, D1), O1), operation], detections=[detection(D1, T1, M1), detection(D2, T1, M1)], reviews=[record])
        found = [item for item in self.issues(data) if item["rule"] == "A1"]
        self.assertEqual([(item["collection"], item["index"]) for item in found], [("operations", 1)])
        self.assertIn("operations[0]", found[0]["detail"])

    def test_unique_ids_are_accepted(self) -> None:
        self.assert_valid(scene())


class A10LinkTests(OperationsTestCase):
    def test_a_valid_detection_operation_resolves(self) -> None:
        result = self.assert_valid(scene())
        self.assertEqual(result.operations[0].input_ids, (M1,))

    def test_a_detection_operation_without_outputs_is_valid(self) -> None:
        self.assert_valid(scene(targets=[], detections=[], operations=[detect_op(M1, (), O1)]))

    def test_an_operation_with_only_a_target_output_is_valid(self) -> None:
        self.assert_valid(scene(detections=[], operations=[detect_op(M1, (T1,), O1)]))

    def test_unknown_input_is_rejected(self) -> None:
        data = scene(operations=[detect_op(UNKNOWN, (T1, D1), O1)])
        self.assert_one_issue(data, "A10", 0, "input_ids[0]", "does not name a record")

    def test_unknown_output_is_rejected(self) -> None:
        data = scene(operations=[detect_op(M1, (T1, UNKNOWN, D1), O1)])
        issue = self.assert_one_issue(data, "A10", 0, "output_ids[1]", "does not name a record")
        self.assertEqual(issue["value"], str(UNKNOWN))

    def test_an_input_from_a_disallowed_collection_is_rejected(self) -> None:
        data = scene(detections=[], operations=[detect_op(T1, (), O1)])
        found = self.assert_one_issue(data, "A10", 0, "input_ids[0]", "targets[0]", "cannot use as an input", "allowed: media_inputs")
        self.assertEqual(found["id"], str(O1))

    def test_a_detection_input_must_be_an_image(self) -> None:
        for media, kind in ((video(M2), "video"), (document(M2), "document")):
            with self.subTest(kind=kind):
                data = scene(media_inputs=[image(M1), media], operations=[detect_op(M2, (T1, D1), O1)])
                self.assert_one_issue(data, "A10", 0, "input_ids[0]", kind, "reads an image")

    def test_an_output_from_a_disallowed_collection_is_rejected(self) -> None:
        data = scene(media_inputs=[image(M1), image(M2)], operations=[detect_op(M1, (T1, M2, D1), O1)])
        self.assert_one_issue(data, "A10", 0, "output_ids[1]", "media_inputs[1]", "cannot use as an output", "allowed: targets, detections")

    def test_measurement_set_records_are_not_allowed_outputs(self) -> None:
        data = scene(
            measurement_set={"measurements": [measurement(X1, T1)]},
            operations=[detect_op(M1, (T1, D1, X1), O1)],
        )
        self.assert_one_issue(data, "A10", 0, "output_ids[2]", "measurement_set.measurements[0]")

    def test_another_operation_is_not_an_allowed_output(self) -> None:
        data = scene(operations=[detect_op(M1, (T1, D1, O2), O1), detect_op(M1, (), O2)])
        self.assert_one_issue(data, "A10", 0, "output_ids[2]", "operations[1]")

    def test_an_operation_cannot_read_a_detection_as_a_detection_input(self) -> None:
        data = scene(operations=[detect_op(D1, (T1,), O1)])
        self.assert_one_issue(data, "A10", 0, "input_ids[0]", "detections[0]")

    def test_each_problem_in_one_operation_is_reported(self) -> None:
        data = scene(media_inputs=[image(M1), image(M2)], operations=[detect_op(M1, (UNKNOWN, M2, T1, D1), O1)])
        found = self.issues(data)
        self.assertEqual([(item["rule"], item["field"]) for item in found], [("A10", "output_ids[0]"), ("A10", "output_ids[1]")])

    def test_two_operations_may_read_the_same_image(self) -> None:
        self.assert_valid(
            scene(
                targets=[target(T1), target(T2)],
                detections=[detection(D1, T1, M1), detection(D2, T2, M1)],
                operations=[detect_op(M1, (T1, D1), O1), detect_op(M1, (T2, D2), O2)],
            )
        )

    def test_an_id_used_by_several_records_is_reported_by_a1_only(self) -> None:
        data = scene(targets=[target(T1), target(T1)], operations=[detect_op(M1, (T1, D1), O1)])
        self.assertEqual({item["rule"] for item in self.issues(data)}, {"A1"})

    def test_an_id_shared_by_a_disallowed_and_an_allowed_collection_is_reported_by_a1_only(self) -> None:
        # M2 names both an image and a target. Its first location is a media
        # input, which an operation may not write, so reading it as the only
        # record would add a misleading A10 issue.
        data = scene(media_inputs=[image(M1), image(M2)], targets=[target(T1), target(M2)], operations=[detect_op(M1, (T1, M2, D1), O1)])
        self.assertEqual({item["rule"] for item in self.issues(data)}, {"A1"})

    def test_known_image_size_must_equal_the_rendition_size(self) -> None:
        data = scene(operations=[detect_op(M1, (T1, D1), O1, size=OTHER_SIZE)])
        issue = self.assert_one_issue(data, "A10", 0, "renditions[0].size", "1000x800", "620x600", "media_inputs[0]")
        self.assertEqual(issue["value"]["rendition_size"], OTHER_SIZE)
        self.assertEqual(issue["value"]["image_size"], SIZE)
        self.assertEqual(issue["value"]["media_index"], 0)

    def test_equal_sizes_are_accepted(self) -> None:
        self.assert_valid(scene(media_inputs=[image(M1, OTHER_SIZE)], operations=[detect_op(M1, (T1, D1), O1, size=OTHER_SIZE)]))

    def test_an_unknown_image_size_is_accepted(self) -> None:
        for size in (SIZE, OTHER_SIZE):
            with self.subTest(size=size):
                self.assert_valid(scene(media_inputs=[image(M1, None)], operations=[detect_op(M1, (T1, D1), O1, size=size)]))

    def test_the_size_is_not_compared_when_the_input_is_not_valid(self) -> None:
        data = scene(operations=[detect_op(UNKNOWN, (T1, D1), O1, size=OTHER_SIZE)])
        self.assertEqual({item["rule"] for item in self.issues(data)}, {"A10"})
        self.assertEqual([item["field"] for item in self.issues(data)], ["input_ids[0]"])

    def test_the_rendition_comparison_uses_the_oriented_size_the_contract_defines(self) -> None:
        swapped = {"width_px": 600, "height_px": 620}
        self.assertEqual(len(self.issues(scene(operations=[detect_op(M1, (T1, D1), O1, size=swapped)]))), 1)


class A10ReviewOperationTests(OperationsTestCase):
    """Review operations: the record links of A10, plus the review rules of Task 6."""

    def review_scene(self, review_operation: dict[str, Any] | None = None, **changes: Any) -> dict[str, Any]:
        """D1 from the detection operation, replaced by D2 through review X1."""
        data = scene(
            detections=[detection(D1, T1, M1), detection(D2, T1, M1)],
            operations=[detect_op(M1, (T1, D1), O1), review_operation or review_op((D1,), (D2, X1), O2)],
            reviews=[review(X1, D1, D2)],
        )
        data.update(changes)
        return data

    def test_a_review_between_detections_is_valid(self) -> None:
        result = self.assert_valid(self.review_scene())
        self.assertEqual(result.operations[1].input_ids, (D1,))
        self.assertEqual(result.operations[1].output_ids, (D2, X1))

    def test_unknown_review_inputs_and_outputs_are_rejected(self) -> None:
        data = self.review_scene(review_op((D1, UNKNOWN), (D2, X1), O2))
        self.assert_one_issue(data, "A10", 1, "input_ids[1]", "does not name a record")
        data = self.review_scene(review_op((D1,), (D2, X1, UNKNOWN), O2))
        self.assert_one_issue(data, "A10", 1, "output_ids[2]", "does not name a record")

    def test_review_links_to_other_collections_are_rejected(self) -> None:
        data = self.review_scene(review_op((D1, T1), (D2, X1), O2))
        self.assert_one_issue(data, "A10", 1, "input_ids[1]", "targets[0]", "review operation cannot use as an input", "allowed: candidates, detections, review_requests")
        data = self.review_scene(review_op((D1, M1), (D2, X1), O2))
        self.assert_one_issue(data, "A10", 1, "input_ids[1]", "media_inputs[0]")

    def test_a_replacement_for_another_target_is_rejected(self) -> None:
        # Task 4 accepted this before the review rules existed. A replacement
        # now has the subject's target.
        data = self.review_scene(targets=[target(T1), target(T2)], detections=[detection(D1, T1, M1), detection(D2, T2, M1)])
        found = self.issues(data)
        self.assertEqual([(item["rule"], item["collection"], item["field"]) for item in found], [("A14", "reviews", "replacement_id")])
        self.assertIn("not to the subject's target", found[0]["detail"])


class A11ProducerTests(OperationsTestCase):
    def test_records_without_an_operation_remain_valid(self) -> None:
        self.assert_valid(scene(operations=[]))
        self.assert_valid(scene(targets=[target(T1), target(T2)], operations=[detect_op(M1, (T1, D1), O1)]))

    def test_one_producer_is_accepted(self) -> None:
        self.assert_valid(scene())

    def test_two_operations_cannot_produce_the_same_target(self) -> None:
        data = scene(
            detections=[detection(D1, T1, M1), detection(D2, T1, M1)],
            operations=[detect_op(M1, (T1, D1), O1), detect_op(M1, (T1, D2), O2)],
        )
        issue = self.assert_one_issue(data, "A11", 1, "output_ids[0]", "already an output of operations[0]", "targets[0]")
        self.assertEqual(issue["value"], str(T1))
        self.assertEqual(issue["id"], str(O2))

    def test_two_operations_cannot_produce_the_same_detection(self) -> None:
        data = scene(
            targets=[target(T1), target(T2)],
            detections=[detection(D1, T1, M1)],
            operations=[detect_op(M1, (T1, D1), O1), detect_op(M1, (T2, D1), O2)],
        )
        found = self.issues(data)
        self.assertEqual([(item["rule"], item["index"], item["field"]) for item in found], [("A11", 1, "output_ids[1]")])
        self.assertIn("detections[0]", found[0]["detail"])

    def test_every_later_producer_is_reported(self) -> None:
        data = scene(
            operations=[
                detect_op(M1, (T1, D1), O1),
                detect_op(M1, (T1,), O2),
                detect_op(M1, (T1,), O3),
            ]
        )
        self.assertEqual(self.rules(data), [("A11", "operations", 1), ("A11", "operations", 2)])

    def test_a_duplicate_producer_is_not_also_reported_as_unresolved(self) -> None:
        data = scene(operations=[detect_op(M1, (T1, D1), O1), detect_op(M1, (T1,), O2)])
        self.assertEqual({item["rule"] for item in self.issues(data)}, {"A11"})

    def test_a_detection_may_name_a_target_from_the_same_operation(self) -> None:
        self.assert_valid(scene())

    def test_a_detection_naming_a_target_from_another_operation_is_rejected(self) -> None:
        data = scene(
            targets=[target(T1), target(T2)],
            detections=[detection(D1, T2, M1)],
            operations=[detect_op(M1, (T1, D1), O1), detect_op(M1, (T2,), O2)],
        )
        issue = self.assert_one_issue(data, "A11", 0, "output_ids[1]", "did not produce", "targets[1]")
        self.assertEqual(issue["value"], str(T2))

    def test_a_detection_naming_a_target_with_no_producer_is_rejected(self) -> None:
        data = scene(targets=[target(T1), target(T2)], detections=[detection(D1, T2, M1)], operations=[detect_op(M1, (D1,), O1)])
        self.assert_one_issue(data, "A11", 0, "output_ids[0]", "did not produce")

    def test_a_missing_target_is_reported_by_a8_only(self) -> None:
        data = scene(detections=[detection(D1, UNKNOWN, M1)], operations=[detect_op(M1, (D1,), O1)])
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**data)
        self.assertEqual({item["rule"] for item in integrity_issues(ctx.exception)}, {"A8"})

    def test_a_target_id_used_twice_is_reported_by_a1_only(self) -> None:
        data = scene(targets=[target(T1), target(T1)])
        self.assertEqual({item["rule"] for item in self.issues(data)}, {"A1"})

    def test_a_review_operation_need_not_produce_the_target_of_its_replacement(self) -> None:
        # The same-operation target rule applies to detection operations only.
        operation, record = replace_op(D1, D2, X1, O2)
        data = scene(
            detections=[detection(D1, T1, M1), detection(D2, T1, M1)],
            operations=[detect_op(M1, (T1, D1), O1), operation],
            reviews=[record],
        )
        self.assert_valid(data)

    def test_a_target_produced_without_a_detection_is_valid(self) -> None:
        self.assert_valid(scene(detections=[], operations=[detect_op(M1, (T1,), O1)]))


def chain_scene(length: int, closed: bool = False) -> dict[str, Any]:
    """Detections d0 to d{length}. Review operation k rejects d{k} and replaces it with d{k+1}.

    When ``closed``, a last operation replaces d{length} with d0, which closes a ring.
    """
    detections = [detection(uid(1000 + number), T1, M1) for number in range(length + 1)]
    steps = [replace_op(uid(1000 + number), uid(1000 + number + 1), uid(9000 + number), uid(5000 + number)) for number in range(length)]
    if closed:
        steps.append(replace_op(uid(1000 + length), uid(1000), uid(9000 + length), uid(5000 + length)))
    return {
        "schema_version": 1,
        "media_inputs": [image(M1)],
        "targets": [target(T1)],
        "detections": detections,
        "operations": [operation for operation, _ in steps],
        "reviews": [record for _, record in steps],
    }


class A12CycleTests(OperationsTestCase):
    def ring(self, size: int, offset: int = 0) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """Detections e0 to e{size-1}, and review operations that replace each e{i} with e{i+1}, in a ring."""
        ids = [uid(100 + offset + number) for number in range(size)]
        detections = [detection(item, T1, M1) for item in ids]
        steps = [
            replace_op(ids[number], ids[(number + 1) % size], uid(300 + offset + number), uid(200 + offset + number))
            for number in range(size)
        ]
        return detections, [operation for operation, _ in steps], [record for _, record in steps]

    def test_an_acyclic_chain_is_accepted(self) -> None:
        self.assert_valid(chain_scene(5))

    def test_a_branching_acyclic_graph_is_accepted(self) -> None:
        # O2 reviews D1 and D3 together; O3 joins the two branches again.
        d5, reviews = uid(25), [uid(51), uid(52), uid(53), uid(54)]
        data = scene(
            detections=[detection(item, T1, M1) for item in (D1, D2, D3, D4, d5)],
            operations=[
                detect_op(M1, (T1, D1, D3), O1),
                review_op((D1, D3), (D2, D4, reviews[0], reviews[1]), O2),
                review_op((D2, D4), (d5, reviews[2], reviews[3]), O3),
            ],
            reviews=[review(reviews[0], D1, D2), review(reviews[1], D3, D4), review(reviews[2], D2), review(reviews[3], D4, d5)],
        )
        self.assert_valid(data)

    def test_a_two_record_cycle_is_one_issue(self) -> None:
        detections, operations, reviews = self.ring(2)
        data = scene(detections=detections, operations=operations, reviews=reviews)
        issue = self.assert_one_issue(data, "A12", 0, "input_ids", "cycle of 2 records", "detections[1] -> detections[0] -> detections[1]")
        self.assertEqual(issue["id"], str(uid(200)))
        self.assertEqual(issue["value"], [str(uid(101)), str(uid(100))])

    def test_a_longer_cycle_is_one_issue(self) -> None:
        detections, operations, reviews = self.ring(3)
        issue = self.assert_one_issue(scene(detections=detections, operations=operations, reviews=reviews), "A12", 0, "input_ids", "cycle of 3 records")
        self.assertEqual(len(issue["value"]), 3)
        self.assertEqual(set(issue["value"]), {str(uid(100)), str(uid(101)), str(uid(102))})

    def test_independent_cycles_are_each_reported_in_a_fixed_order(self) -> None:
        first = self.ring(2, 0)
        second = self.ring(3, 20)
        data = scene(detections=first[0] + second[0], operations=first[1] + second[1], reviews=first[2] + second[2])
        found = self.issues(data)
        self.assertEqual([(item["rule"], item["collection"], item["index"]) for item in found], [("A12", "operations", 0), ("A12", "operations", 2)])
        self.assertEqual([len(item["value"]) for item in found], [2, 3])
        again = self.issues(data)
        self.assertEqual(json.dumps(found), json.dumps(again))

    def test_the_result_does_not_depend_on_the_order_of_independent_cycles_in_the_input(self) -> None:
        first = self.ring(2, 0)
        second = self.ring(3, 20)
        forward = self.issues(scene(detections=first[0] + second[0], operations=first[1] + second[1], reviews=first[2] + second[2]))
        backward = self.issues(scene(detections=first[0] + second[0], operations=second[1] + first[1], reviews=first[2] + second[2]))
        self.assertEqual(sorted(len(item["value"]) for item in forward), sorted(len(item["value"]) for item in backward))
        self.assertEqual([item["rule"] for item in backward], ["A12", "A12"])

    def test_two_producers_in_a_loop_are_a_producer_problem_not_a_cycle(self) -> None:
        detections = [detection(item, T1, M1) for item in (D1, D2, D3)]
        steps = [replace_op(D1, D2, uid(51), O1), replace_op(D2, D3, uid(52), O2), replace_op(D3, D2, uid(53), O3)]
        data = scene(
            detections=detections,
            operations=[operation for operation, _ in steps],
            reviews=[record for _, record in steps],
        )
        # O1 and O3 both write D2. That is one A11 issue, and the second
        # producer adds no link to the graph, so there is no cycle to report.
        self.assertEqual([(item["rule"], item["index"]) for item in self.issues(data)], [("A11", 2)])

    def test_a_cycle_is_reported_from_its_earliest_record_even_if_the_search_enters_elsewhere(self) -> None:
        # One operation replaces e with s and x with m. Another replaces m with
        # e. The cycle is m -> e -> m, but the search starts at s and enters the
        # cycle at e. The issue still names m first, and sits on the operation
        # that produced m.
        s, m, e, x = uid(701), uid(702), uid(703), uid(704)
        r1, r2, r3 = uid(711), uid(712), uid(713)
        data = scene(
            detections=[detection(s, T1, M1), detection(m, T1, M1), detection(e, T1, M1), detection(x, T1, M1)],
            operations=[review_op((e, x), (s, m, r1, r2), O1), review_op((m,), (e, r3), O2)],
            reviews=[review(r1, e, s), review(r2, x, m), review(r3, m, e)],
        )
        issue = self.assert_one_issue(data, "A12", 0, "input_ids", "cycle of 2 records", "detections[1] -> detections[2] -> detections[1]")
        self.assertEqual(issue["value"], [str(m), str(e)])
        self.assertEqual(issue["id"], str(O1))

    def test_a_pure_chain_into_a_cycle_reports_the_cycle_once(self) -> None:
        ids = [uid(300 + number) for number in range(4)]
        detections = [detection(item, T1, M1) for item in ids]
        # d1 <- d0 (chain), then d2 and d3 depend on each other. d0 has no producer.
        # Operation 401 replaces d1 with d2 and also rejects d3.
        r = [uid(410 + number) for number in range(4)]
        operations = [
            review_op((ids[0],), (ids[1], r[0]), uid(400)),
            review_op((ids[1], ids[3]), (ids[2], r[1], r[2]), uid(401)),
            review_op((ids[2],), (ids[3], r[3]), uid(402)),
        ]
        reviews = [review(r[0], ids[0], ids[1]), review(r[1], ids[1], ids[2]), review(r[2], ids[3]), review(r[3], ids[2], ids[3])]
        found = self.issues(scene(detections=detections, operations=operations, reviews=reviews))
        self.assertEqual([item["rule"] for item in found], ["A12"])
        self.assertEqual(len(found[0]["value"]), 2)
        self.assertEqual(set(found[0]["value"]), {str(ids[2]), str(ids[3])})

    def test_a_long_chain_does_not_need_recursion(self) -> None:
        length = 2500
        self.assertGreater(length, sys.getrecursionlimit())
        result = self.assert_valid(chain_scene(length))
        self.assertEqual(len(result.operations), length)

    def test_a_long_ring_is_found_without_recursion(self) -> None:
        length = 2500
        self.assertGreater(length, sys.getrecursionlimit())
        found = self.issues(chain_scene(length, closed=True))
        self.assertEqual([item["rule"] for item in found], ["A12"])
        self.assertEqual(len(found[0]["value"]), length + 1)
        self.assertIn(f"cycle of {length + 1} records", found[0]["detail"])

    def test_cycle_search_is_not_recursive(self) -> None:
        source = Path(analysis_module.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in {"_cycle_issues", "_operation_issues"}:
                calls = {call.func.attr for call in ast.walk(node) if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)}
                self.assertNotIn(node.name, calls)

    def test_unresolved_links_are_not_also_reported_as_cycles(self) -> None:
        # O1 also lists an input that names nothing; it adds no edge to the graph.
        detections = [detection(item, T1, M1) for item in (D3, D1, D2)]
        data = scene(
            detections=detections,
            operations=[review_op((D3, UNKNOWN), (D1, X1), O1), review_op((D1,), (D2, X2), O2)],
            reviews=[review(X1, D3, D1), review(X2, D1, D2)],
        )
        self.assertEqual({item["rule"] for item in self.issues(data)}, {"A10"})

    def test_a9_is_unchanged_for_parent_cycles(self) -> None:
        data = {
            "schema_version": 1,
            "targets": [
                {"id": str(T1), "label": "a", "parent_id": str(T2)},
                {"id": str(T2), "label": "b", "parent_id": str(T1)},
            ],
        }
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**data)
        self.assertEqual([item["rule"] for item in integrity_issues(ctx.exception)], ["A9"])


class CombinedReportingTests(OperationsTestCase):
    def test_rules_are_reported_together_sorted_by_rule_collection_and_index(self) -> None:
        data = scene(
            targets=[target(T1), target(T2)],
            detections=[detection(D1, T2, M1)],
            operations=[detect_op(M1, (T1, UNKNOWN, D1), O1), detect_op(M1, (T1,), O2)],
            measurement_set={"measurements": [measurement(X1, UNKNOWN)]},
        )
        found = self.issues(data)
        self.assertEqual(
            [(item["rule"], item["collection"], item["index"]) for item in found],
            [
                ("A7", "measurement_set.measurements", 0),
                ("A10", "operations", 0),
                ("A11", "operations", 0),
                ("A11", "operations", 1),
            ],
        )

    def test_single_structured_error_and_deterministic_output(self) -> None:
        data = scene(operations=[detect_op(M1, (T1, UNKNOWN, D1), O1)])
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**data)
        self.assertEqual(error_types(ctx.exception), {"analysis_result_integrity"})
        details = ctx.exception.errors()[0]
        self.assertEqual(details["ctx"]["count"], 1)
        self.assertIn("A10 operations[0]", details["msg"])
        for item in details["ctx"]["issues"]:
            self.assertEqual(set(item), {"rule", "collection", "index", "id", "field", "value", "detail"})
            json.dumps(item)
        again = self.issues(data)
        self.assertEqual(json.dumps(again), json.dumps(details["ctx"]["issues"]))

    def test_existing_rules_are_still_reported_for_results_with_operations(self) -> None:
        data = scene(detections=[detection(D1, T1, UNKNOWN)])
        self.assertEqual({item["rule"] for item in self.issues(data)}, {"A2"})


if __name__ == "__main__":
    unittest.main()
