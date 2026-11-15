"""Tests for CompletedStep, WorkflowCheckpoint and its integrity rules C1 to C4."""

import ast
import copy
import json
import unittest
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import Field
from pydantic import ValidationError as PydanticValidationError

import shapein3d.contracts as contracts
import shapein3d.contracts.checkpoint as checkpoint_module
from shapein3d.contracts import (
    AnalysisResult,
    AnalysisTask,
    CompletedStep,
    ConfidencePolicy,
    ReviewRequest,
    WorkflowCheckpoint,
)

POLICY = "oriented-png-rgb-white-v1"
SIZE = {"width_px": 620, "height_px": 600}
FIXTURE_DIRECTORY = Path(__file__).resolve().parent / "fixtures" / "analysis_result_v1"


def uid(number: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{number:012d}")


T1 = uid(1)
M1, M2 = uid(11), uid(12)
D1 = uid(21)
O1, O2, O3, O6 = uid(31), uid(32), uid(33), uid(36)
C1, C2 = uid(61), uid(62)
Q1, QD, QX = uid(71), uid(72), uid(73)
R1, R2, R3, R4 = uid(81), uid(82), uid(83), uid(84)
UNKNOWN = uid(999)
CHECKPOINT_ID = uid(500)

TASK = {"instructions": "Find the bracket.", "max_detections": 5}


def integrity_issues(error: PydanticValidationError) -> list[dict[str, Any]]:
    errors = error.errors()
    assert len(errors) == 1 and errors[0]["type"] == "workflow_checkpoint_integrity", errors
    return errors[0]["ctx"]["issues"]


# --- analysis builders (the same shapes as the review tests) -------------


def image(media_id: UUID) -> dict[str, Any]:
    return {"kind": "image", "id": str(media_id), "source": {"kind": "upload"}, "image_size": SIZE}


def candidate(candidate_id: UUID, label: str, rank: int, confidence: float) -> dict[str, Any]:
    return {
        "id": str(candidate_id),
        "target_id": str(T1),
        "label": label,
        "rank": rank,
        "evidence_ids": [str(D1)],
        "confidence": confidence,
    }


def request(request_id: UUID, subjects: tuple[UUID, ...], reasons: tuple[str, ...]) -> dict[str, Any]:
    return {
        "id": str(request_id),
        "target_id": str(T1),
        "subject_ids": [str(item) for item in subjects],
        "reasons": list(reasons),
    }


def review(review_id: UUID, subject: UUID, decision: str, request_id: UUID | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(review_id),
        "subject_id": str(subject),
        "decision": decision,
        "reviewer": "user-1",
    }
    if request_id is not None:
        data["request_id"] = str(request_id)
    return data


def detect_op(op_id: UUID, outputs: tuple[UUID, ...]) -> dict[str, Any]:
    return {
        "id": str(op_id),
        "kind": "detection",
        "producer": {"name": "shapein3d.intelligence.detect"},
        "provider": "fixture-provider",
        "model": {"name": "fixture-model", "version": "1"},
        "input_ids": [str(M1)],
        "output_ids": [str(item) for item in outputs],
        "renditions": [
            {
                "media_id": str(M1),
                "sha256": "ab" * 32,
                "size": SIZE,
                "exif_orientation": 1,
                "alpha_composited": False,
                "policy": POLICY,
            }
        ],
        "task_sha256": "cd" * 32,
    }


def review_op(op_id: UUID, reviews: list[dict[str, Any]]) -> dict[str, Any]:
    """A review operation whose inputs are exactly what its reviews cite."""
    inputs: list[str] = []
    for item in reviews:
        for key in ("subject_id", "request_id"):
            value = item.get(key)
            if value is not None and value not in inputs:
                inputs.append(value)
    return {
        "id": str(op_id),
        "kind": "review",
        "producer": {"name": "shapein3d.checkpoints.apply_reviews"},
        "input_ids": inputs,
        "output_ids": [item["id"] for item in reviews],
    }


def add_review_step(data: dict[str, Any], op_id: UUID, reviews: list[dict[str, Any]]) -> dict[str, Any]:
    data["operations"].append(review_op(op_id, reviews))
    data["reviews"].extend(reviews)
    return data


def analysis_data() -> dict[str, Any]:
    """One image. O1 finds T1 in D1, proposes C1 and C2, and asks for review:
    Q1 because C1 and C2 are ambiguous, and QD because D1 has a low score."""
    return {
        "schema_version": 1,
        "media_inputs": [image(M1)],
        "targets": [{"id": str(T1), "label": "bracket"}],
        "detections": [{"id": str(D1), "target_id": str(T1), "media": {"input_id": str(M1)}}],
        "candidates": [candidate(C1, "bracket", 1, 0.6), candidate(C2, "washer", 2, 0.55)],
        "review_requests": [
            request(Q1, (C1, C2), ("ambiguous_candidates",)),
            request(QD, (D1,), ("low_detection_confidence",)),
        ],
        "operations": [detect_op(O1, (T1, D1, C1, C2, Q1, QD))],
        "reviews": [],
    }


def analysis_without_requests() -> dict[str, Any]:
    data = analysis_data()
    data["review_requests"] = []
    data["operations"] = [detect_op(O1, (T1, D1, C1, C2))]
    return data


def analysis_resolved() -> dict[str, Any]:
    """Both requests are answered, by review operations O2 and O3."""
    data = analysis_data()
    add_review_step(data, O2, [review(R1, D1, "confirmed", QD)])
    add_review_step(data, O3, [review(R2, C1, "confirmed", Q1), review(R3, C2, "rejected", Q1)])
    return data


def analysis_partly_resolved() -> dict[str, Any]:
    """QD is answered; Q1 has a review for C1 only."""
    data = analysis_data()
    add_review_step(data, O2, [review(R1, D1, "confirmed", QD), review(R2, C1, "confirmed", Q1)])
    return data


DETECT = {"name": "detect", "operation_ids": [str(O1)]}


def checkpoint_data(
    analysis: dict[str, Any] | None = None,
    status: str = "awaiting_review",
    steps: list[dict[str, Any]] | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema_version": 1,
        "id": str(CHECKPOINT_ID),
        "workflow_name": "detection",
        "workflow_version": 1,
        "sequence": 0,
        "status": status,
        "completed_steps": copy.deepcopy([DETECT] if steps is None else steps),
        "task": copy.deepcopy(TASK),
        "confidence_policy": {},
        "analysis": analysis if analysis is not None else analysis_data(),
    }
    data.update(overrides)
    return data


def awaiting() -> dict[str, Any]:
    return checkpoint_data()


def completed() -> dict[str, Any]:
    steps = [DETECT, {"name": "review", "operation_ids": [str(O2)]}, {"name": "review", "operation_ids": [str(O3)]}]
    return checkpoint_data(analysis_resolved(), "completed", steps)


def without(data: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {key: value for key, value in data.items() if key not in keys}


class CheckpointCase(unittest.TestCase):
    def issues(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        with self.assertRaises(PydanticValidationError) as ctx:
            WorkflowCheckpoint(**data)
        return integrity_issues(ctx.exception)

    def keys(self, data: dict[str, Any]) -> list[tuple[str, str, int, str]]:
        return [(item["rule"], item["collection"], item["index"], item["field"]) for item in self.issues(data)]

    def assert_rejected(self, data: dict[str, Any], *locations: str) -> list[dict[str, Any]]:
        with self.assertRaises(PydanticValidationError) as ctx:
            WorkflowCheckpoint(**data)
        errors = ctx.exception.errors()
        for location in locations:
            self.assertIn(location, [item["loc"][0] if item["loc"] else "" for item in errors], errors)
        return errors


# --- CompletedStep -------------------------------------------------------


class CompletedStepTests(unittest.TestCase):
    def test_a_detect_step_is_valid(self) -> None:
        step = CompletedStep(name="detect", operation_ids=[O1])
        self.assertEqual(step.name, "detect")
        self.assertEqual(step.operation_ids, (O1,))

    def test_a_review_step_is_valid(self) -> None:
        step = CompletedStep(name="review", operation_ids=(O2, O3))
        self.assertEqual(step.name, "review")
        self.assertEqual(step.operation_ids, (O2, O3))

    def test_operation_ids_become_a_tuple_of_uuids_in_order(self) -> None:
        step = CompletedStep(name="review", operation_ids=[str(O3), str(O2)])
        self.assertIsInstance(step.operation_ids, tuple)
        self.assertEqual(step.operation_ids, (O3, O2))
        self.assertTrue(all(isinstance(item, UUID) for item in step.operation_ids))

    def test_the_step_name_vocabulary_is_closed(self) -> None:
        names = CompletedStep.model_json_schema()["properties"]["name"]["enum"]
        self.assertEqual(names, ["detect", "review"])

    def test_unknown_step_names_are_rejected(self) -> None:
        for name in ("detection", "Detect", "REVIEW", " detect", "detect ", "", "apply", None, 1, True, ["detect"]):
            with self.subTest(name=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    CompletedStep(name=name, operation_ids=[O1])
                self.assertEqual([item["loc"] for item in ctx.exception.errors()], [("name",)])

    def test_the_step_name_is_required(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            CompletedStep(operation_ids=[O1])  # type: ignore[call-arg]
        self.assertEqual(ctx.exception.errors()[0]["type"], "missing")

    def test_operation_ids_must_not_be_empty(self) -> None:
        for value in ((), []):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    CompletedStep(name="detect", operation_ids=value)
                self.assertEqual(ctx.exception.errors()[0]["type"], "too_short")

    def test_operation_ids_are_required(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            CompletedStep(name="detect")  # type: ignore[call-arg]
        self.assertEqual(ctx.exception.errors()[0]["type"], "missing")

    def test_duplicate_operation_ids_are_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            CompletedStep(name="review", operation_ids=[O2, O3, O2])
        self.assertEqual(ctx.exception.errors()[0]["loc"], ("operation_ids",))
        self.assertIn("duplicates", ctx.exception.errors()[0]["msg"])

    def test_the_same_uuid_in_a_different_spelling_is_a_duplicate(self) -> None:
        with self.assertRaises(PydanticValidationError):
            CompletedStep(name="detect", operation_ids=[str(O1), str(O1).upper()])
        with self.assertRaises(PydanticValidationError):
            CompletedStep(name="detect", operation_ids=[str(O1), O1.hex])

    def test_invalid_uuids_are_rejected(self) -> None:
        for value in ("not-a-uuid", "", "0000", None, 1.5, True, [], {}):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    CompletedStep(name="detect", operation_ids=[value])
                self.assertEqual(ctx.exception.errors()[0]["loc"][:2], ("operation_ids", 0))

    def test_operation_ids_must_be_a_sequence_of_ids(self) -> None:
        for value in (str(O1), O1, 5, None, 1.5):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    CompletedStep(name="detect", operation_ids=value)

    def test_unexpected_fields_are_rejected(self) -> None:
        for field in ("status", "completed_at", "metadata", "pending"):
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    CompletedStep(name="detect", operation_ids=[O1], **{field: 1})
                self.assertEqual(ctx.exception.errors()[0]["type"], "extra_forbidden")

    def test_the_step_has_exactly_two_fields(self) -> None:
        self.assertEqual(list(CompletedStep.model_fields), ["name", "operation_ids"])

    def test_steps_are_immutable(self) -> None:
        step = CompletedStep(name="detect", operation_ids=[O1])
        with self.assertRaises(PydanticValidationError):
            step.name = "review"  # type: ignore[misc]
        with self.assertRaises(PydanticValidationError):
            step.operation_ids = (O2,)  # type: ignore[misc]
        self.assertFalse(hasattr(step.operation_ids, "append"))
        self.assertEqual(hash(step), hash(CompletedStep(name="detect", operation_ids=[O1])))

    def test_equal_steps_compare_equal_and_order_matters(self) -> None:
        self.assertEqual(
            CompletedStep(name="review", operation_ids=[O2, O3]),
            CompletedStep(name="review", operation_ids=[str(O2), str(O3)]),
        )
        self.assertNotEqual(
            CompletedStep(name="review", operation_ids=[O2, O3]),
            CompletedStep(name="review", operation_ids=[O3, O2]),
        )

    def test_a_step_round_trips_through_json(self) -> None:
        step = CompletedStep(name="review", operation_ids=[O2, O3])
        text = step.model_dump_json()
        self.assertEqual(json.loads(text), {"name": "review", "operation_ids": [str(O2), str(O3)]})
        self.assertEqual(CompletedStep.model_validate_json(text), step)
        self.assertEqual(CompletedStep.model_validate(step.model_dump(mode="json")), step)
        self.assertEqual(CompletedStep.model_validate(step.model_dump()), step)

    def test_json_with_an_unknown_name_or_extra_field_is_rejected(self) -> None:
        for text in (
            json.dumps({"name": "apply", "operation_ids": [str(O1)]}),
            json.dumps({"name": "detect", "operation_ids": [str(O1)], "extra": 1}),
            json.dumps({"name": "detect", "operation_ids": []}),
            json.dumps({"name": "detect", "operation_ids": [str(O1), str(O1)]}),
        ):
            with self.subTest(text=text):
                with self.assertRaises(PydanticValidationError):
                    CompletedStep.model_validate_json(text)

    def test_name_is_always_serialized_with_exclude_defaults(self) -> None:
        step = CompletedStep(name="detect", operation_ids=[O1])
        self.assertEqual(set(step.model_dump(exclude_defaults=True)), {"name", "operation_ids"})


# --- WorkflowCheckpoint: the model ---------------------------------------


class CheckpointModelTests(CheckpointCase):
    def test_a_valid_initial_checkpoint(self) -> None:
        item = WorkflowCheckpoint(**awaiting())
        self.assertEqual(item.schema_version, 1)
        self.assertEqual(item.sequence, 0)
        self.assertEqual(item.workflow_name, "detection")
        self.assertEqual(item.workflow_version, 1)
        self.assertEqual(item.status, "awaiting_review")
        self.assertEqual(item.completed_steps, (CompletedStep(name="detect", operation_ids=[O1]),))
        self.assertIsInstance(item.task, AnalysisTask)
        self.assertIsInstance(item.confidence_policy, ConfidencePolicy)
        self.assertIsInstance(item.analysis, AnalysisResult)
        self.assertEqual(item.id, CHECKPOINT_ID)

    def test_a_valid_awaiting_review_checkpoint(self) -> None:
        item = WorkflowCheckpoint(**checkpoint_data(analysis_partly_resolved(), "awaiting_review", [DETECT, {"name": "review", "operation_ids": [str(O2)]}], sequence=1))
        self.assertEqual(item.status, "awaiting_review")
        self.assertEqual([request.id for request in item.pending_review_requests], [Q1])

    def test_a_valid_completed_checkpoint(self) -> None:
        item = WorkflowCheckpoint(**{**completed(), "sequence": 2})
        self.assertEqual(item.status, "completed")
        self.assertEqual(item.pending_review_requests, ())
        self.assertEqual([step.name for step in item.completed_steps], ["detect", "review", "review"])

    def test_the_id_is_generated_when_omitted(self) -> None:
        first = WorkflowCheckpoint(**without(awaiting(), "id"))
        second = WorkflowCheckpoint(**without(awaiting(), "id"))
        self.assertIsInstance(first.id, UUID)
        self.assertNotEqual(first.id, second.id)

    def test_an_invalid_id_is_rejected(self) -> None:
        for value in ("not-a-uuid", 5, None):
            with self.subTest(value=value):
                self.assert_rejected(awaiting() | {"id": value}, "id")

    def test_every_other_field_is_required(self) -> None:
        for name in ("schema_version", "workflow_name", "workflow_version", "sequence", "status", "completed_steps", "task", "confidence_policy", "analysis"):
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    WorkflowCheckpoint(**without(awaiting(), name))
                self.assertEqual([(item["type"], item["loc"]) for item in ctx.exception.errors()], [("missing", (name,))])

    def test_the_fields_are_exactly_the_revision_3_fields(self) -> None:
        self.assertEqual(
            list(WorkflowCheckpoint.model_fields),
            ["schema_version", "id", "workflow_name", "workflow_version", "sequence", "status", "completed_steps", "task", "confidence_policy", "analysis"],
        )

    # sequence

    def test_sequence_has_no_default_and_zero_is_the_initial_value(self) -> None:
        self.assertTrue(WorkflowCheckpoint.model_fields["sequence"].is_required())
        self.assertEqual(WorkflowCheckpoint(**awaiting() | {"sequence": 0}).sequence, 0)
        self.assertEqual(WorkflowCheckpoint(**awaiting() | {"sequence": 41}).sequence, 41)
        self.assertEqual(WorkflowCheckpoint(**awaiting() | {"sequence": 10**12}).sequence, 10**12)

    def test_a_negative_sequence_is_rejected(self) -> None:
        for value in (-1, -100):
            with self.subTest(value=value):
                self.assertEqual(self.assert_rejected(awaiting() | {"sequence": value}, "sequence")[0]["type"], "greater_than_equal")

    def test_a_float_sequence_is_rejected(self) -> None:
        for value in (1.0, 0.0, 1.5, float("nan"), float("inf")):
            with self.subTest(value=value):
                self.assert_rejected(awaiting() | {"sequence": value}, "sequence")

    def test_a_boolean_sequence_is_rejected(self) -> None:
        for value in (True, False):
            with self.subTest(value=value):
                self.assertEqual(self.assert_rejected(awaiting() | {"sequence": value}, "sequence")[0]["type"], "int_type")

    def test_other_sequence_types_are_rejected(self) -> None:
        for value in ("1", "0", None, [0], b"1"):
            with self.subTest(value=value):
                self.assert_rejected(awaiting() | {"sequence": value}, "sequence")

    def test_a_json_sequence_must_be_an_integer(self) -> None:
        for text in ("1.0", "1.5", '"1"', "true", "null", "-1"):
            with self.subTest(text=text):
                document = json.dumps(awaiting())[:-1] + f', "sequence": {text}}}'
                with self.assertRaises(PydanticValidationError):
                    WorkflowCheckpoint.model_validate_json(document)

    # status

    def test_only_the_two_statuses_are_accepted(self) -> None:
        self.assertEqual(
            WorkflowCheckpoint.model_json_schema()["properties"]["status"]["enum"],
            ["awaiting_review", "completed"],
        )
        for value in ("pending", "running", "failed", "Completed", "AWAITING_REVIEW", " completed", "", None, 1, True):
            with self.subTest(value=value):
                self.assert_rejected(awaiting() | {"status": value}, "status")

    # schema version

    def test_schema_version_1_is_the_only_supported_version(self) -> None:
        self.assertEqual(WorkflowCheckpoint(**awaiting()).schema_version, 1)
        self.assertEqual(WorkflowCheckpoint.model_json_schema()["properties"]["schema_version"]["const"], 1)

    def test_unknown_schema_versions_are_rejected(self) -> None:
        for value in (0, 2, 3, -1, 100, "1", "2", None, 1.5, [1]):
            with self.subTest(value=value):
                self.assert_rejected(awaiting() | {"schema_version": value}, "schema_version")

    def test_true_and_1_0_are_not_schema_version_1(self) -> None:
        for value in (True, 1.0):
            with self.subTest(value=value):
                errors = self.assert_rejected(awaiting() | {"schema_version": value}, "schema_version")
                self.assertEqual(errors[0]["type"], "literal_error")

    def test_a_json_document_with_an_unknown_version_is_rejected(self) -> None:
        for version in ("2", "true", "1.0", '"1"', "null"):
            with self.subTest(version=version):
                text = json.dumps(without(awaiting(), "schema_version"))[:-1] + f', "schema_version": {version}}}'
                with self.assertRaises(PydanticValidationError):
                    WorkflowCheckpoint.model_validate_json(text)

    def test_a_document_without_a_version_is_not_read_as_version_1(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            WorkflowCheckpoint.model_validate_json(json.dumps(without(awaiting(), "schema_version")))
        self.assertEqual(ctx.exception.errors()[0]["type"], "missing")

    # workflow identity

    def test_workflow_name_is_a_nonempty_string(self) -> None:
        for value in ("", "   ", "\t\n", None, 1, True, b"detection", ["detection"]):
            with self.subTest(value=value):
                self.assert_rejected(awaiting() | {"workflow_name": value}, "workflow_name")

    def test_workflow_name_is_stored_without_surrounding_whitespace(self) -> None:
        item = WorkflowCheckpoint(**checkpoint_data(workflow_name="  detection  "))
        self.assertEqual(item.workflow_name, "detection")

    def test_workflow_version_is_a_positive_integer(self) -> None:
        for value in (0, -1, True, False, 1.0, 1.5, "1", None, [1]):
            with self.subTest(value=value):
                self.assert_rejected(awaiting() | {"workflow_version": value}, "workflow_version")

    def test_another_workflow_identity_is_accepted(self) -> None:
        item = WorkflowCheckpoint(**checkpoint_data(steps=[], workflow_name="other", workflow_version=7, analysis=analysis_data()))
        self.assertEqual((item.workflow_name, item.workflow_version), ("other", 7))

    # nested contracts

    def test_nested_contracts_are_validated(self) -> None:
        cases = {
            "task": {"instructions": "x", "max_detections": 0},
            "confidence_policy": {"rules": "not-a-tuple"},
            "analysis": {"schema_version": 2},
        }
        for name, value in cases.items():
            with self.subTest(field=name):
                errors = self.assert_rejected(awaiting() | {name: value}, name)
                self.assertNotIn("workflow_checkpoint_integrity", {item["type"] for item in errors})

    def test_an_invalid_analysis_is_reported_as_an_analysis_error(self) -> None:
        data = awaiting()
        data["analysis"]["targets"] = [{"id": str(T1), "label": "bracket"}, {"id": str(T1), "label": "again"}]
        with self.assertRaises(PydanticValidationError) as ctx:
            WorkflowCheckpoint(**data)
        errors = ctx.exception.errors()
        self.assertEqual([(item["type"], item["loc"]) for item in errors], [("analysis_result_integrity", ("analysis",))])

    def test_checkpoint_rules_wait_for_valid_nested_contracts(self) -> None:
        data = checkpoint_data(status="completed")  # would break C3, but the task is invalid first
        data["task"] = {"instructions": "", "max_detections": 1}
        errors = self.assert_rejected(data, "task")
        self.assertEqual({item["type"] for item in errors}, {"string_too_short"})

    def test_contract_instances_are_accepted_and_validated_again(self) -> None:
        analysis = AnalysisResult(**analysis_data())
        task = AnalysisTask(**TASK)
        item = WorkflowCheckpoint(**awaiting() | {"analysis": analysis, "task": task, "confidence_policy": ConfidencePolicy()})
        self.assertEqual(item.analysis, analysis)
        broken = task.model_copy(update={"max_detections": 0})
        with self.assertRaises(PydanticValidationError):
            WorkflowCheckpoint(**awaiting() | {"task": broken})

    def test_the_embedded_contracts_are_the_existing_types(self) -> None:
        fields = WorkflowCheckpoint.model_fields
        self.assertIs(fields["task"].annotation, AnalysisTask)
        self.assertIs(fields["confidence_policy"].annotation, ConfidencePolicy)
        self.assertIs(fields["analysis"].annotation, AnalysisResult)

    def test_a_confidence_policy_with_rules_is_kept(self) -> None:
        rule = {
            "provider": "fixture-provider",
            "model_name": "fixture-model",
            "model_version": "1",
            "min_detection_confidence": 0.5,
            "min_identity_confidence": 0.6,
            "ambiguity_margin": 0.1,
        }
        item = WorkflowCheckpoint(**awaiting() | {"confidence_policy": {"rules": [rule]}})
        self.assertEqual(item.confidence_policy.rules[0].min_identity_confidence, 0.6)

    # extra fields, immutability

    def test_unexpected_fields_are_rejected(self) -> None:
        for name in ("provider", "api_key", "path", "url", "metadata", "created_at", "connection", "pending_review_requests"):
            with self.subTest(field=name):
                errors = self.assert_rejected(awaiting() | {name: "x"}, name)
                self.assertEqual(errors[0]["type"], "extra_forbidden")

    def test_a_checkpoint_is_immutable(self) -> None:
        item = WorkflowCheckpoint(**awaiting())
        for name, value in (("sequence", 1), ("status", "completed"), ("workflow_name", "x"), ("completed_steps", ()), ("analysis", item.analysis), ("schema_version", 1)):
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError):
                    setattr(item, name, value)
        self.assertIsInstance(item.completed_steps, tuple)

    def test_model_copy_changes_are_validated_when_used_again(self) -> None:
        item = WorkflowCheckpoint(**awaiting())
        copied = item.model_copy(update={"status": "completed"})
        with self.assertRaises(PydanticValidationError):
            WorkflowCheckpoint.model_validate(copied)

    # json

    def test_a_checkpoint_round_trips_through_json(self) -> None:
        for name, data in (("awaiting", awaiting()), ("completed", completed())):
            with self.subTest(case=name):
                item = WorkflowCheckpoint(**data)
                text = item.model_dump_json()
                json.loads(text)
                self.assertEqual(WorkflowCheckpoint.model_validate_json(text), item)
                self.assertEqual(WorkflowCheckpoint.model_validate(item.model_dump(mode="json")), item)
                self.assertEqual(WorkflowCheckpoint.model_validate(item.model_dump()), item)
                self.assertEqual(WorkflowCheckpoint.model_validate_json(item.model_dump_json(indent=2)), item)

    def test_a_round_trip_keeps_the_derived_pending_requests(self) -> None:
        item = WorkflowCheckpoint(**awaiting())
        again = WorkflowCheckpoint.model_validate_json(item.model_dump_json())
        self.assertEqual(again.pending_review_requests, item.pending_review_requests)

    def test_the_serialized_document_holds_exactly_the_stored_fields(self) -> None:
        document = json.loads(WorkflowCheckpoint(**awaiting()).model_dump_json())
        self.assertEqual(
            set(document),
            {"schema_version", "id", "workflow_name", "workflow_version", "sequence", "status", "completed_steps", "task", "confidence_policy", "analysis"},
        )
        self.assertEqual(document["completed_steps"], [{"name": "detect", "operation_ids": [str(O1)]}])


# --- C1: completed operations --------------------------------------------


class CompletedOperationTests(CheckpointCase):
    def test_every_operation_id_resolves(self) -> None:
        item = WorkflowCheckpoint(**completed())
        known = {operation.id for operation in item.analysis.operations}
        for step in item.completed_steps:
            self.assertLessEqual(set(step.operation_ids), known)

    def test_a_missing_operation_id_is_rejected(self) -> None:
        data = checkpoint_data(steps=[{"name": "detect", "operation_ids": [str(UNKNOWN)]}])
        issues = self.issues(data)
        # The detect step names an unknown operation; C4 still counts it as a detect step.
        self.assertEqual([(item["rule"], item["collection"], item["index"], item["field"], item["value"]) for item in issues], [("C1", "completed_steps", 0, "operation_ids[0]", str(UNKNOWN))])
        self.assertEqual(issues[0]["id"], str(CHECKPOINT_ID))
        self.assertIn(str(UNKNOWN), issues[0]["detail"])
        self.assertIn("'detect'", issues[0]["detail"])

    def test_the_position_of_a_missing_id_is_reported(self) -> None:
        data = checkpoint_data(steps=[{"name": "detect", "operation_ids": [str(O1), str(UNKNOWN)]}])
        self.assertEqual(self.keys(data), [("C1", "completed_steps", 0, "operation_ids[1]")])

    def test_one_step_with_several_known_operations(self) -> None:
        analysis = analysis_data()
        add_review_step(analysis, O2, [review(R1, D1, "confirmed", QD)])
        add_review_step(analysis, O3, [review(R2, C1, "confirmed", Q1), review(R3, C2, "rejected", Q1)])
        data = checkpoint_data(analysis, "completed", [DETECT, {"name": "review", "operation_ids": [str(O2), str(O3)]}])
        self.assertEqual(len(WorkflowCheckpoint(**data).completed_steps[1].operation_ids), 2)

    def test_detect_and_review_step_combinations(self) -> None:
        review_steps = [{"name": "review", "operation_ids": [str(O2)]}, {"name": "review", "operation_ids": [str(O3)]}]
        for steps in ([DETECT], [DETECT, review_steps[0]], [DETECT, *review_steps]):
            with self.subTest(steps=len(steps)):
                analysis = analysis_resolved() if len(steps) == 3 else analysis_partly_resolved()
                status = "completed" if len(steps) == 3 else "awaiting_review"
                if len(steps) == 1:
                    analysis, status = analysis_data(), "awaiting_review"
                self.assertEqual(len(WorkflowCheckpoint(**checkpoint_data(analysis, status, steps)).completed_steps), len(steps))

    def test_every_missing_reference_is_reported_in_order(self) -> None:
        other = uid(998)
        steps = [
            {"name": "detect", "operation_ids": [str(O1), str(UNKNOWN)]},
            {"name": "review", "operation_ids": [str(other), str(O2), str(UNKNOWN)]},
        ]
        issues = self.issues(checkpoint_data(analysis_partly_resolved(), steps=steps))
        self.assertEqual(
            [(item["index"], item["field"], item["value"]) for item in issues],
            [(0, "operation_ids[1]", str(UNKNOWN)), (1, "operation_ids[0]", str(other)), (1, "operation_ids[2]", str(UNKNOWN))],
        )

    def test_an_id_of_another_kind_of_record_is_not_an_operation(self) -> None:
        for record_id in (T1, D1, C1, Q1, M1, CHECKPOINT_ID, uid(1000)):
            with self.subTest(record=str(record_id)):
                steps = [DETECT, {"name": "review", "operation_ids": [str(record_id)]}]
                self.assertEqual(self.keys(checkpoint_data(steps=steps)), [("C1", "completed_steps", 1, "operation_ids[0]")])

    def test_an_analysis_without_operations_cannot_have_completed_operations(self) -> None:
        data = checkpoint_data(analysis={"schema_version": 1}, status="completed", steps=[{"name": "review", "operation_ids": [str(O1)]}], workflow_name="other")
        self.assertEqual(self.keys(data), [("C1", "completed_steps", 0, "operation_ids[0]")])

    def test_a_missing_reference_is_never_ignored_for_other_workflows(self) -> None:
        data = checkpoint_data(steps=[{"name": "detect", "operation_ids": [str(UNKNOWN)]}], workflow_name="other")
        self.assertEqual(self.keys(data), [("C1", "completed_steps", 0, "operation_ids[0]")])

    def test_the_error_summary_is_json_serializable(self) -> None:
        data = checkpoint_data(steps=[{"name": "detect", "operation_ids": [str(UNKNOWN)]}])
        with self.assertRaises(PydanticValidationError) as ctx:
            WorkflowCheckpoint(**data)
        error = ctx.exception.errors()[0]
        json.dumps(error["ctx"]["issues"])
        self.assertEqual(error["ctx"]["count"], 1)
        self.assertIn("C1 completed_steps[0]", error["ctx"]["summary"])
        self.assertEqual(set(error["ctx"]["issues"][0]), {"rule", "collection", "index", "id", "field", "value", "detail"})


class OperationKindTests(CheckpointCase):
    """C1: a detect step names detection operations, a review step review operations."""

    def keys5(self, data: dict[str, Any]) -> list[tuple[str, str, int, str, Any]]:
        return [(item["rule"], item["collection"], item["index"], item["field"], item["value"]) for item in self.issues(data)]

    def test_a_detect_step_naming_a_detection_operation_is_accepted(self) -> None:
        item = WorkflowCheckpoint(**awaiting())
        kinds = {operation.id: operation.kind.value for operation in item.analysis.operations}
        self.assertEqual(kinds[item.completed_steps[0].operation_ids[0]], "detection")

    def test_a_review_step_naming_a_review_operation_is_accepted(self) -> None:
        data = checkpoint_data(analysis_partly_resolved(), "awaiting_review", [DETECT, {"name": "review", "operation_ids": [str(O2)]}])
        item = WorkflowCheckpoint(**data)
        kinds = {operation.id: operation.kind.value for operation in item.analysis.operations}
        self.assertEqual(kinds[item.completed_steps[1].operation_ids[0]], "review")

    def test_a_detect_step_naming_a_review_operation_is_rejected(self) -> None:
        data = checkpoint_data(analysis_partly_resolved(), "awaiting_review", [{"name": "detect", "operation_ids": [str(O2)]}])
        found = self.issues(data)
        self.assertEqual([(item["rule"], item["collection"], item["index"], item["field"], item["value"]) for item in found], [("C1", "completed_steps", 0, "operation_ids[0]", str(O2))])
        self.assertEqual(found[0]["id"], str(CHECKPOINT_ID))
        self.assertIn("names a review operation", found[0]["detail"])
        self.assertIn("'detect' step needs detection operations", found[0]["detail"])

    def test_a_review_step_naming_a_detection_operation_is_rejected(self) -> None:
        data = checkpoint_data(steps=[DETECT, {"name": "review", "operation_ids": [str(O1)]}])
        found = self.issues(data)
        self.assertEqual([(item["rule"], item["collection"], item["index"], item["field"], item["value"]) for item in found], [("C1", "completed_steps", 1, "operation_ids[0]", str(O1))])
        self.assertIn("names a detection operation", found[0]["detail"])
        self.assertIn("'review' step needs review operations", found[0]["detail"])

    def test_only_the_operations_of_the_wrong_kind_are_reported(self) -> None:
        data = checkpoint_data(analysis_partly_resolved(), "awaiting_review", [{"name": "detect", "operation_ids": [str(O1), str(O2)]}])
        self.assertEqual(self.keys5(data), [("C1", "completed_steps", 0, "operation_ids[1]", str(O2))])
        data = checkpoint_data(analysis_partly_resolved(), "awaiting_review", [DETECT, {"name": "review", "operation_ids": [str(O2), str(O1)]}])
        self.assertEqual(self.keys5(data), [("C1", "completed_steps", 1, "operation_ids[1]", str(O1))])

    def test_the_kind_rule_applies_to_every_workflow(self) -> None:
        data = checkpoint_data(analysis_partly_resolved(), "awaiting_review", [{"name": "detect", "operation_ids": [str(O2)]}], workflow_name="other", workflow_version=3)
        self.assertEqual(self.keys5(data), [("C1", "completed_steps", 0, "operation_ids[0]", str(O2))])

    def test_an_unknown_reference_gives_one_missing_issue_and_no_kind_issue(self) -> None:
        for name in ("detect", "review"):
            with self.subTest(step=name):
                data = checkpoint_data(
                    analysis_partly_resolved(), "awaiting_review",
                    [DETECT, {"name": name, "operation_ids": [str(UNKNOWN)]}] if name == "review" else [{"name": "detect", "operation_ids": [str(UNKNOWN)]}],
                )
                found = self.issues(data)
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["rule"], "C1")
                self.assertEqual(found[0]["value"], str(UNKNOWN))
                self.assertIn("does not name an operation in analysis.operations", found[0]["detail"])
                self.assertNotIn("needs", found[0]["detail"])

    def test_the_id_of_a_non_operation_record_gives_the_missing_issue_only(self) -> None:
        for record_id in (T1, D1, C1, Q1, M1, R1):
            with self.subTest(record=str(record_id)):
                data = checkpoint_data(analysis_partly_resolved(), "awaiting_review", [DETECT, {"name": "review", "operation_ids": [str(record_id)]}])
                found = self.issues(data)
                self.assertEqual(len(found), 1)
                self.assertIn("does not name an operation", found[0]["detail"])

    def test_missing_and_wrong_kind_issues_are_ordered_by_step_then_position(self) -> None:
        other = uid(998)
        steps = [
            {"name": "detect", "operation_ids": [str(O2), str(UNKNOWN), str(O1)]},
            {"name": "review", "operation_ids": [str(O1), str(O2), str(other)]},
        ]
        data = checkpoint_data(analysis_partly_resolved(), "awaiting_review", steps)
        expected = [
            ("C1", "completed_steps", 0, "operation_ids[0]", str(O2)),
            ("C1", "completed_steps", 0, "operation_ids[1]", str(UNKNOWN)),
            ("C1", "completed_steps", 1, "operation_ids[0]", str(O1)),
            ("C1", "completed_steps", 1, "operation_ids[2]", str(other)),
        ]
        self.assertEqual(self.keys5(data), expected)
        self.assertEqual(self.keys5(data), expected)
        details = [item["detail"] for item in self.issues(data)]
        self.assertEqual([("names a" in text) for text in details], [True, False, True, False])

    def test_the_error_type_and_summary_are_unchanged(self) -> None:
        data = checkpoint_data(analysis_partly_resolved(), "awaiting_review", [{"name": "detect", "operation_ids": [str(O2)]}])
        with self.assertRaises(PydanticValidationError) as ctx:
            WorkflowCheckpoint(**data)
        error = ctx.exception.errors()[0]
        self.assertEqual(error["type"], "workflow_checkpoint_integrity")
        self.assertEqual(error["ctx"]["count"], 1)
        self.assertIn("C1 completed_steps[0]", error["ctx"]["summary"])
        json.dumps(error["ctx"]["issues"])

    def test_several_valid_operations_of_the_right_kind_are_supported(self) -> None:
        analysis = analysis_resolved()
        analysis["operations"].append(detect_op(O6, ()))
        steps = [
            {"name": "detect", "operation_ids": [str(O1), str(O6)]},
            {"name": "review", "operation_ids": [str(O2), str(O3)]},
        ]
        item = WorkflowCheckpoint(**checkpoint_data(analysis, "completed", steps))
        self.assertEqual([len(step.operation_ids) for step in item.completed_steps], [2, 2])

    def test_a_kind_problem_and_a_status_problem_are_reported_together_in_rule_order(self) -> None:
        data = checkpoint_data(analysis_partly_resolved(), "completed", [{"name": "detect", "operation_ids": [str(O2)]}])
        self.assertEqual([(item["rule"], item["field"]) for item in self.issues(data)], [("C1", "operation_ids[0]"), ("C3", "status")])

    def test_the_analysis_is_not_changed(self) -> None:
        analysis = AnalysisResult(**analysis_partly_resolved())
        before = analysis.model_dump_json()
        with self.assertRaises(PydanticValidationError):
            WorkflowCheckpoint(**awaiting() | {"analysis": analysis, "completed_steps": [{"name": "detect", "operation_ids": [str(O2)]}]})
        self.assertEqual(analysis.model_dump_json(), before)


# --- pending review requests ---------------------------------------------


class PendingRequestTests(CheckpointCase):
    def pending(self, analysis: dict[str, Any], status: str = "awaiting_review", steps: list[dict[str, Any]] | None = None) -> tuple[ReviewRequest, ...]:
        steps = steps if steps is not None else [DETECT]
        return WorkflowCheckpoint(**checkpoint_data(analysis, status, steps, workflow_name="other")).pending_review_requests

    def ids(self, requests: tuple[ReviewRequest, ...]) -> list[UUID]:
        return [request.id for request in requests]

    def test_one_pending_request(self) -> None:
        analysis = analysis_data()
        analysis["review_requests"] = [analysis["review_requests"][1]]
        analysis["operations"] = [detect_op(O1, (T1, D1, C1, C2, QD))]
        self.assertEqual(self.ids(self.pending(analysis)), [QD])

    def test_multiple_pending_requests_keep_the_collection_order(self) -> None:
        self.assertEqual(self.ids(self.pending(analysis_data())), [Q1, QD])
        analysis = analysis_data()
        analysis["review_requests"].reverse()
        analysis["operations"] = [detect_op(O1, (T1, D1, C1, C2, QD, Q1))]
        self.assertEqual(self.ids(self.pending(analysis)), [QD, Q1])

    def test_no_requests_means_none_pending(self) -> None:
        self.assertEqual(self.pending(analysis_without_requests(), "completed"), ())
        self.assertEqual(self.pending({"schema_version": 1}, "completed", []), ())

    def test_a_request_whose_every_subject_has_a_citing_review_is_resolved(self) -> None:
        self.assertEqual(self.pending(analysis_resolved(), "completed", [DETECT, {"name": "review", "operation_ids": [str(O2)]}, {"name": "review", "operation_ids": [str(O3)]}]), ())

    def test_a_request_with_only_some_subjects_reviewed_stays_pending(self) -> None:
        pending = self.pending(analysis_partly_resolved(), "awaiting_review", [DETECT, {"name": "review", "operation_ids": [str(O2)]}])
        self.assertEqual(self.ids(pending), [Q1])
        self.assertEqual(pending[0].subject_ids, (C1, C2))

    def test_a_resolved_request_is_dropped_and_the_others_keep_their_order(self) -> None:
        analysis = analysis_data()
        add_review_step(analysis, O2, [review(R1, D1, "confirmed", QD)])
        pending = self.pending(analysis, "awaiting_review", [DETECT, {"name": "review", "operation_ids": [str(O2)]}])
        self.assertEqual(self.ids(pending), [Q1])

    def test_a_review_without_a_request_id_does_not_resolve_a_request(self) -> None:
        analysis = analysis_data()
        add_review_step(analysis, O2, [review(R1, D1, "confirmed"), review(R2, C1, "confirmed"), review(R3, C2, "rejected")])
        pending = self.pending(analysis, "awaiting_review", [DETECT, {"name": "review", "operation_ids": [str(O2)]}])
        self.assertEqual(self.ids(pending), [Q1, QD])

    def test_a_review_citing_another_request_does_not_resolve_this_one(self) -> None:
        analysis = analysis_data()
        analysis["review_requests"].append(request(QX, (D1,), ("missing_location",)))
        analysis["operations"] = [detect_op(O1, (T1, D1, C1, C2, Q1, QD, QX))]
        add_review_step(analysis, O2, [review(R1, D1, "confirmed", QD)])
        pending = self.pending(analysis, "awaiting_review", [DETECT, {"name": "review", "operation_ids": [str(O2)]}])
        self.assertEqual(self.ids(pending), [Q1, QX])

    def test_the_review_decision_does_not_matter_only_the_citation(self) -> None:
        for decision in ("confirmed", "rejected"):
            with self.subTest(decision=decision):
                analysis = analysis_data()
                analysis["review_requests"] = [analysis["review_requests"][1]]
                analysis["operations"] = [detect_op(O1, (T1, D1, C1, C2, QD))]
                add_review_step(analysis, O2, [review(R1, D1, decision, QD)])
                self.assertEqual(self.pending(analysis, "completed", [DETECT, {"name": "review", "operation_ids": [str(O2)]}]), ())

    def test_the_result_is_deterministic(self) -> None:
        item = WorkflowCheckpoint(**awaiting())
        first, second = item.pending_review_requests, item.pending_review_requests
        self.assertEqual(first, second)
        self.assertIsInstance(first, tuple)
        self.assertEqual(self.ids(first), self.ids(WorkflowCheckpoint(**awaiting()).pending_review_requests))

    def test_the_pending_requests_are_the_requests_of_the_analysis(self) -> None:
        item = WorkflowCheckpoint(**awaiting())
        self.assertEqual(list(item.pending_review_requests), list(item.analysis.review_requests))
        for request in item.pending_review_requests:
            self.assertIsInstance(request, ReviewRequest)

    def test_reading_pending_requests_changes_nothing(self) -> None:
        item = WorkflowCheckpoint(**awaiting())
        before_checkpoint = item.model_dump_json()
        before_analysis = item.analysis.model_dump_json()
        before_requests = item.analysis.review_requests
        for _ in range(3):
            item.pending_review_requests
        self.assertEqual(item.model_dump_json(), before_checkpoint)
        self.assertEqual(item.analysis.model_dump_json(), before_analysis)
        self.assertEqual(item.analysis.review_requests, before_requests)

    def test_a_caller_cannot_supply_the_pending_requests(self) -> None:
        requests = [request(Q1, (C1, C2), ("ambiguous_candidates",))]
        for value in (requests, [], (), None):
            with self.subTest(value=value):
                errors = self.assert_rejected(awaiting() | {"pending_review_requests": value}, "pending_review_requests")
                self.assertEqual(errors[0]["type"], "extra_forbidden")

    def test_the_pending_requests_cannot_be_assigned(self) -> None:
        item = WorkflowCheckpoint(**awaiting())
        with self.assertRaises((PydanticValidationError, AttributeError)):
            item.pending_review_requests = ()  # type: ignore[misc]
        self.assertEqual(self.ids(item.pending_review_requests), [Q1, QD])

    def test_the_pending_requests_are_a_property_not_a_field(self) -> None:
        self.assertNotIn("pending_review_requests", WorkflowCheckpoint.model_fields)
        self.assertIsInstance(WorkflowCheckpoint.__dict__["pending_review_requests"], property)
        self.assertIsNone(WorkflowCheckpoint.__dict__["pending_review_requests"].fset)
        self.assertNotIn("pending_review_requests", WorkflowCheckpoint.model_json_schema()["properties"])
        self.assertNotIn("pending_review_requests", WorkflowCheckpoint.model_json_schema(mode="serialization")["properties"])

    def test_a_pending_request_in_a_document_is_not_accepted_as_state(self) -> None:
        document = json.loads(WorkflowCheckpoint(**awaiting()).model_dump_json())
        document["pending_review_requests"] = []
        with self.assertRaises(PydanticValidationError):
            WorkflowCheckpoint.model_validate_json(json.dumps(document))


# --- C2 and C3: status ---------------------------------------------------


class StatusTests(CheckpointCase):
    REVIEW_STEPS = [DETECT, {"name": "review", "operation_ids": [str(O2)]}, {"name": "review", "operation_ids": [str(O3)]}]

    def test_awaiting_review_with_a_pending_request(self) -> None:
        self.assertEqual(WorkflowCheckpoint(**awaiting()).status, "awaiting_review")

    def test_awaiting_review_without_a_pending_request_is_rejected(self) -> None:
        data = checkpoint_data(analysis_without_requests(), "awaiting_review")
        issues = self.issues(data)
        self.assertEqual([(item["rule"], item["collection"], item["index"], item["field"], item["value"]) for item in issues], [("C2", "checkpoint", 0, "status", "awaiting_review")])
        self.assertIn("pending", issues[0]["detail"])

    def test_awaiting_review_with_every_request_resolved_is_rejected(self) -> None:
        data = checkpoint_data(analysis_resolved(), "awaiting_review", self.REVIEW_STEPS)
        self.assertEqual(self.keys(data), [("C2", "checkpoint", 0, "status")])

    def test_completed_with_no_pending_requests(self) -> None:
        self.assertEqual(WorkflowCheckpoint(**checkpoint_data(analysis_without_requests(), "completed")).status, "completed")
        self.assertEqual(WorkflowCheckpoint(**completed()).status, "completed")

    def test_completed_with_pending_requests_is_rejected(self) -> None:
        issues = self.issues(checkpoint_data(analysis_data(), "completed"))
        self.assertEqual([(item["rule"], item["field"]) for item in issues], [("C3", "status")])
        self.assertIn(str(Q1), issues[0]["detail"])
        self.assertIn(str(QD), issues[0]["detail"])
        self.assertIn("2", issues[0]["detail"])

    def test_completed_with_one_partly_answered_request_is_rejected(self) -> None:
        data = checkpoint_data(analysis_partly_resolved(), "completed", [DETECT, {"name": "review", "operation_ids": [str(O2)]}])
        issues = self.issues(data)
        self.assertEqual([item["rule"] for item in issues], ["C3"])
        self.assertIn(str(Q1), issues[0]["detail"])
        self.assertNotIn(str(QD), issues[0]["detail"])

    def test_resolving_the_requests_flips_which_status_is_consistent(self) -> None:
        unresolved = analysis_data()
        resolved = analysis_resolved()
        cases = (
            (unresolved, [DETECT], "awaiting_review", True),
            (unresolved, [DETECT], "completed", False),
            (resolved, self.REVIEW_STEPS, "awaiting_review", False),
            (resolved, self.REVIEW_STEPS, "completed", True),
        )
        for analysis, steps, status, valid in cases:
            with self.subTest(resolved=analysis is resolved, status=status):
                data = checkpoint_data(copy.deepcopy(analysis), status, steps)
                if valid:
                    WorkflowCheckpoint(**data)
                else:
                    with self.assertRaises(PydanticValidationError):
                        WorkflowCheckpoint(**data)

    def test_a_review_without_a_request_id_does_not_make_completed_valid(self) -> None:
        analysis = analysis_data()
        add_review_step(analysis, O2, [review(R1, D1, "confirmed"), review(R2, C1, "confirmed"), review(R3, C2, "rejected")])
        data = checkpoint_data(analysis, "completed", [DETECT, {"name": "review", "operation_ids": [str(O2)]}])
        self.assertEqual(self.keys(data), [("C3", "checkpoint", 0, "status")])

    def test_status_rules_apply_to_every_workflow(self) -> None:
        for name, version in (("detection", 1), ("detection", 2), ("other", 1)):
            with self.subTest(workflow=name, version=version):
                data = checkpoint_data(analysis_data(), "completed", [DETECT], workflow_name=name, workflow_version=version)
                self.assertEqual([item["rule"] for item in self.issues(data)], ["C3"])


# --- C4: detection workflow version 1 ------------------------------------


class DetectionWorkflowTests(CheckpointCase):
    REVIEW_STEPS = [DETECT, {"name": "review", "operation_ids": [str(O2)]}, {"name": "review", "operation_ids": [str(O3)]}]

    def test_exactly_one_media_input_is_accepted(self) -> None:
        self.assertEqual(len(WorkflowCheckpoint(**awaiting()).analysis.media_inputs), 1)

    def test_no_media_input_is_rejected(self) -> None:
        data = checkpoint_data(analysis={"schema_version": 1}, status="completed", steps=[])
        issues = self.issues(data)
        media = [item for item in issues if item["field"] == "analysis.media_inputs"]
        self.assertEqual([(item["rule"], item["collection"], item["index"], item["value"]) for item in media], [("C4", "checkpoint", 0, 0)])
        self.assertIn("exactly one media input", media[0]["detail"])

    def test_multiple_media_inputs_are_rejected(self) -> None:
        analysis = analysis_data()
        analysis["media_inputs"].append(image(M2))
        issues = self.issues(checkpoint_data(analysis))
        self.assertEqual([(item["rule"], item["field"], item["value"]) for item in issues], [("C4", "analysis.media_inputs", 2)])

    def test_exactly_one_detect_step_is_accepted(self) -> None:
        item = WorkflowCheckpoint(**awaiting())
        self.assertEqual([step.name for step in item.completed_steps].count("detect"), 1)

    def test_a_missing_detect_step_is_rejected(self) -> None:
        for steps in ([], [{"name": "review", "operation_ids": [str(O2)]}]):
            with self.subTest(steps=len(steps)):
                issues = self.issues(checkpoint_data(analysis_partly_resolved(), steps=steps))
                self.assertEqual([(item["rule"], item["field"], item["value"]) for item in issues], [("C4", "completed_steps", 0)])
                self.assertIn("exactly one completed 'detect' step", issues[0]["detail"])

    def test_multiple_detect_steps_are_rejected(self) -> None:
        analysis = analysis_data()
        analysis["operations"].append(detect_op(O6, ()))
        steps = [DETECT, {"name": "detect", "operation_ids": [str(O6)]}]
        issues = self.issues(checkpoint_data(analysis, steps=steps))
        self.assertEqual([(item["rule"], item["field"], item["value"]) for item in issues], [("C4", "completed_steps", 2)])

    def test_one_detect_step_followed_by_review_steps_is_accepted(self) -> None:
        item = WorkflowCheckpoint(**checkpoint_data(analysis_resolved(), "completed", self.REVIEW_STEPS))
        self.assertEqual(len(item.completed_steps), 3)
        item = WorkflowCheckpoint(**checkpoint_data(analysis_partly_resolved(), "awaiting_review", self.REVIEW_STEPS[:2]))
        self.assertEqual(len(item.completed_steps), 2)

    def test_both_problems_are_reported_together_in_a_stable_order(self) -> None:
        analysis = analysis_data()
        analysis["media_inputs"].append(image(M2))
        issues = self.issues(checkpoint_data(analysis, steps=[]))
        self.assertEqual([(item["rule"], item["field"]) for item in issues], [("C4", "analysis.media_inputs"), ("C4", "completed_steps")])
        self.assertEqual(self.keys(checkpoint_data(analysis, steps=[])), self.keys(checkpoint_data(analysis, steps=[])))

    def test_rules_are_reported_by_number(self) -> None:
        analysis = analysis_data()
        analysis["media_inputs"].append(image(M2))
        data = checkpoint_data(analysis, "completed", [{"name": "review", "operation_ids": [str(UNKNOWN)]}])
        self.assertEqual([item["rule"] for item in self.issues(data)], ["C1", "C3", "C4", "C4"])

    def test_other_workflow_identities_do_not_get_the_detection_rule(self) -> None:
        cases = (
            ("other", 1),
            ("detection", 2),
            ("detection", 10),
            ("Detection", 1),
            ("detection-extra", 1),
            ("detections", 1),
        )
        for name, version in cases:
            with self.subTest(workflow=name, version=version):
                data = checkpoint_data({"schema_version": 1}, "completed", [], workflow_name=name, workflow_version=version)
                item = WorkflowCheckpoint(**data)
                self.assertEqual(item.analysis.media_inputs, ())
                self.assertEqual(item.completed_steps, ())

    def test_other_workflows_may_have_several_media_inputs_and_detect_steps(self) -> None:
        analysis = analysis_data()
        analysis["media_inputs"].append(image(M2))
        analysis["operations"].append(detect_op(O6, ()))
        steps = [DETECT, {"name": "detect", "operation_ids": [str(O6)]}]
        item = WorkflowCheckpoint(**checkpoint_data(analysis, steps=steps, workflow_name="other"))
        self.assertEqual(len(item.completed_steps), 2)

    def test_the_detection_name_is_matched_after_whitespace_is_removed(self) -> None:
        data = checkpoint_data(analysis={"schema_version": 1}, status="completed", steps=[], workflow_name=" detection ")
        self.assertEqual({item["rule"] for item in self.issues(data)}, {"C4"})

    def test_the_review_only_checkpoint_is_not_a_detection_checkpoint(self) -> None:
        data = checkpoint_data(analysis_resolved(), "completed", self.REVIEW_STEPS[1:])
        issues = self.issues(data)
        self.assertEqual([(item["rule"], item["field"], item["value"]) for item in issues], [("C4", "completed_steps", 0)])


class DetectionStepOrderTests(CheckpointCase):
    """C4: every review step comes after the detect step in completed_steps order."""

    DETECT_STEP = {"name": "detect", "operation_ids": [str(O1)]}
    REVIEW_O2 = {"name": "review", "operation_ids": [str(O2)]}
    REVIEW_O3 = {"name": "review", "operation_ids": [str(O3)]}

    def order_keys(self, data: dict[str, Any]) -> list[tuple[str, str, int, str, Any]]:
        return [(item["rule"], item["collection"], item["index"], item["field"], item["value"]) for item in self.issues(data)]

    def test_detect_followed_by_one_review_step_is_accepted(self) -> None:
        item = WorkflowCheckpoint(**checkpoint_data(analysis_partly_resolved(), "awaiting_review", [self.DETECT_STEP, self.REVIEW_O2]))
        self.assertEqual([step.name for step in item.completed_steps], ["detect", "review"])

    def test_detect_followed_by_several_review_steps_is_accepted(self) -> None:
        item = WorkflowCheckpoint(**checkpoint_data(analysis_resolved(), "completed", [self.DETECT_STEP, self.REVIEW_O2, self.REVIEW_O3]))
        self.assertEqual([step.name for step in item.completed_steps], ["detect", "review", "review"])

    def test_detect_alone_is_accepted(self) -> None:
        self.assertEqual(len(WorkflowCheckpoint(**awaiting()).completed_steps), 1)

    def test_a_review_step_before_the_detect_step_is_rejected(self) -> None:
        data = checkpoint_data(analysis_partly_resolved(), "awaiting_review", [self.REVIEW_O2, self.DETECT_STEP])
        self.assertEqual(self.order_keys(data), [("C4", "completed_steps", 0, "name", "review")])
        detail = self.issues(data)[0]["detail"]
        self.assertIn("completed_steps[0]", detail)
        self.assertIn("completed_steps[1]", detail)

    def test_a_review_step_before_and_after_the_detect_step_is_rejected(self) -> None:
        data = checkpoint_data(analysis_resolved(), "completed", [self.REVIEW_O2, self.DETECT_STEP, self.REVIEW_O3])
        self.assertEqual(self.order_keys(data), [("C4", "completed_steps", 0, "name", "review")])

    def test_every_review_step_before_the_detect_step_is_reported_in_order(self) -> None:
        data = checkpoint_data(analysis_resolved(), "completed", [self.REVIEW_O2, self.REVIEW_O3, self.DETECT_STEP])
        self.assertEqual(
            self.order_keys(data),
            [("C4", "completed_steps", 0, "name", "review"), ("C4", "completed_steps", 1, "name", "review")],
        )
        self.assertEqual(self.order_keys(data), self.order_keys(data))

    def test_a_missing_detect_step_is_rejected_without_an_order_issue(self) -> None:
        for steps in ([], [self.REVIEW_O2], [self.REVIEW_O2, self.REVIEW_O3]):
            with self.subTest(steps=len(steps)):
                data = checkpoint_data(analysis_resolved(), "completed", steps)
                self.assertEqual(self.order_keys(data), [("C4", "checkpoint", 0, "completed_steps", 0)])

    def test_multiple_detect_steps_are_still_rejected(self) -> None:
        analysis = analysis_partly_resolved()
        analysis["operations"].append(detect_op(O6, ()))
        second = {"name": "detect", "operation_ids": [str(O6)]}
        data = checkpoint_data(analysis, "awaiting_review", [self.DETECT_STEP, self.REVIEW_O2, second])
        self.assertEqual(self.order_keys(data), [("C4", "checkpoint", 0, "completed_steps", 2)])

    def test_the_first_detect_step_is_the_reference_when_there_are_several(self) -> None:
        analysis = analysis_partly_resolved()
        analysis["operations"].append(detect_op(O6, ()))
        second = {"name": "detect", "operation_ids": [str(O6)]}
        data = checkpoint_data(analysis, "awaiting_review", [self.REVIEW_O2, self.DETECT_STEP, second])
        self.assertEqual(
            self.order_keys(data),
            [("C4", "checkpoint", 0, "completed_steps", 2), ("C4", "completed_steps", 0, "name", "review")],
        )

    def test_c4_issues_are_ordered_media_then_count_then_order(self) -> None:
        analysis = analysis_partly_resolved()
        analysis["media_inputs"].append(image(M2))
        analysis["operations"].append(detect_op(O6, ()))
        second = {"name": "detect", "operation_ids": [str(O6)]}
        data = checkpoint_data(analysis, "awaiting_review", [self.REVIEW_O2, self.DETECT_STEP, second])
        self.assertEqual(
            [(item["field"], item["collection"], item["index"]) for item in self.issues(data)],
            [("analysis.media_inputs", "checkpoint", 0), ("completed_steps", "checkpoint", 0), ("name", "completed_steps", 0)],
        )

    def test_the_order_issue_has_the_standard_structure(self) -> None:
        data = checkpoint_data(analysis_partly_resolved(), "awaiting_review", [self.REVIEW_O2, self.DETECT_STEP])
        with self.assertRaises(PydanticValidationError) as ctx:
            WorkflowCheckpoint(**data)
        error = ctx.exception.errors()[0]
        self.assertEqual(error["type"], "workflow_checkpoint_integrity")
        self.assertEqual(set(error["ctx"]["issues"][0]), {"rule", "collection", "index", "id", "field", "value", "detail"})
        self.assertEqual(error["ctx"]["issues"][0]["id"], str(CHECKPOINT_ID))
        json.dumps(error["ctx"]["issues"])
        self.assertIn("C4 completed_steps[0]", error["ctx"]["summary"])

    def test_other_workflow_identities_are_not_ordered(self) -> None:
        for name, version in (("other", 1), ("detection", 2), ("Detection", 1), ("detection", 10)):
            with self.subTest(workflow=name, version=version):
                data = checkpoint_data(
                    analysis_resolved(), "completed", [self.REVIEW_O2, self.DETECT_STEP, self.REVIEW_O3],
                    workflow_name=name, workflow_version=version,
                )
                item = WorkflowCheckpoint(**data)
                self.assertEqual([step.name for step in item.completed_steps], ["review", "detect", "review"])

    def test_another_workflow_may_have_review_steps_only(self) -> None:
        data = checkpoint_data(analysis_resolved(), "completed", [self.REVIEW_O2, self.REVIEW_O3], workflow_name="other")
        self.assertEqual(len(WorkflowCheckpoint(**data).completed_steps), 2)


# --- schema version and compatibility ------------------------------------

V1_DOCUMENT = {
    "schema_version": 1,
    "id": "00000000-0000-4000-8000-000000000500",
    "workflow_name": "detection",
    "workflow_version": 1,
    "sequence": 0,
    "status": "completed",
    "completed_steps": [{"name": "detect", "operation_ids": ["00000000-0000-4000-8000-000000000031"]}],
    "task": {"instructions": "Find the bracket.", "label_vocabulary": None, "max_detections": 5},
    "confidence_policy": {"rules": []},
    "analysis": {
        "schema_version": 1,
        "id": "00000000-0000-4000-8000-000000000600",
        "media_inputs": [
            {
                "kind": "image",
                "id": "00000000-0000-4000-8000-000000000011",
                "source": {"kind": "upload"},
                "image_size": {"width_px": 620, "height_px": 600},
            }
        ],
        "operations": [
            {
                "id": "00000000-0000-4000-8000-000000000031",
                "kind": "detection",
                "producer": {"name": "shapein3d.intelligence.detect"},
                "provider": "fixture-provider",
                "model": {"name": "fixture-model", "version": "1"},
                "input_ids": ["00000000-0000-4000-8000-000000000011"],
                "output_ids": [],
                "renditions": [
                    {
                        "media_id": "00000000-0000-4000-8000-000000000011",
                        "sha256": "ab" * 32,
                        "size": {"width_px": 620, "height_px": 600},
                        "exif_orientation": 1,
                        "alpha_composited": False,
                        "policy": "oriented-png-rgb-white-v1",
                    }
                ],
                "task_sha256": "cd" * 32,
            }
        ],
    },
}
"""A hand-written version 1 document, as an application would have stored it.

It is a literal on purpose: it is not produced by the current model, so it
keeps showing that a stored version 1 document stays valid. Never regenerate
it from the model."""


class CompatibilityTests(CheckpointCase):
    def test_the_current_schema_version_is_1(self) -> None:
        self.assertEqual(WorkflowCheckpoint(**awaiting()).schema_version, 1)

    def test_a_stored_version_1_document_stays_valid(self) -> None:
        item = WorkflowCheckpoint.model_validate_json(json.dumps(V1_DOCUMENT))
        self.assertEqual(item.schema_version, 1)
        self.assertEqual(item.sequence, 0)
        self.assertEqual(item.status, "completed")
        self.assertEqual(item.pending_review_requests, ())
        self.assertEqual(item.completed_steps[0].operation_ids, (uid(31),))
        self.assertEqual(WorkflowCheckpoint.model_validate(copy.deepcopy(V1_DOCUMENT)), item)

    def test_the_stored_document_is_the_complete_state(self) -> None:
        item = WorkflowCheckpoint.model_validate_json(json.dumps(V1_DOCUMENT))
        document = json.loads(item.model_dump_json())
        for key in V1_DOCUMENT:
            self.assertIn(key, document)
        self.assertEqual(WorkflowCheckpoint.model_validate_json(item.model_dump_json()), item)

    def test_the_new_model_validates_serialized_and_deserialized_checkpoints(self) -> None:
        for name, data in (("awaiting", awaiting()), ("completed", completed())):
            with self.subTest(case=name):
                first = WorkflowCheckpoint(**data)
                second = WorkflowCheckpoint.model_validate_json(first.model_dump_json())
                third = WorkflowCheckpoint.model_validate_json(second.model_dump_json())
                self.assertEqual(first, second)
                self.assertEqual(second, third)
                self.assertEqual(first.model_dump_json(), third.model_dump_json())

    def test_the_schema_version_is_serialized(self) -> None:
        item = WorkflowCheckpoint(**awaiting())
        self.assertEqual(json.loads(item.model_dump_json())["schema_version"], 1)
        self.assertEqual(item.model_dump()["schema_version"], 1)
        self.assertEqual(item.model_dump(mode="json")["schema_version"], 1)
        self.assertEqual(json.loads(item.analysis.model_dump_json())["schema_version"], 1)

    def test_exclude_defaults_does_not_remove_the_schema_version(self) -> None:
        item = WorkflowCheckpoint(**awaiting())
        for kwargs in ({"exclude_defaults": True}, {"exclude_defaults": True, "exclude_none": True, "exclude_unset": True}):
            with self.subTest(**kwargs):
                document = item.model_dump(mode="json", **kwargs)
                self.assertEqual(document["schema_version"], 1)
                self.assertEqual(document["analysis"]["schema_version"], 1)
                self.assertEqual(json.loads(item.model_dump_json(**kwargs))["schema_version"], 1)

    def test_exclude_defaults_keeps_the_state_that_matters(self) -> None:
        item = WorkflowCheckpoint(**awaiting())
        document = item.model_dump(mode="json", exclude_defaults=True)
        for key in ("schema_version", "workflow_name", "workflow_version", "sequence", "status", "completed_steps", "task", "analysis"):
            self.assertIn(key, document)
        self.assertEqual(document["sequence"], 0)
        self.assertEqual(WorkflowCheckpoint.model_validate_json(item.model_dump_json(exclude_defaults=True)), item)

    def test_the_schema_version_survives_a_reduced_document(self) -> None:
        reduced = WorkflowCheckpoint(**awaiting()).model_dump_json(exclude_defaults=True, exclude_none=True)
        self.assertEqual(WorkflowCheckpoint.model_validate_json(reduced).schema_version, 1)

    def test_a_document_without_the_version_is_rejected(self) -> None:
        document = copy.deepcopy(V1_DOCUMENT)
        del document["schema_version"]
        with self.assertRaises(PydanticValidationError):
            WorkflowCheckpoint.model_validate_json(json.dumps(document))

    def test_invalid_versions_are_rejected_in_stored_documents(self) -> None:
        for version in (0, 2, "1", True, 1.0, None):
            with self.subTest(version=version):
                document = copy.deepcopy(V1_DOCUMENT)
                document["schema_version"] = version
                with self.assertRaises(PydanticValidationError):
                    WorkflowCheckpoint.model_validate_json(json.dumps(document))

    def test_the_embedded_analysis_has_its_own_schema_version(self) -> None:
        document = copy.deepcopy(V1_DOCUMENT)
        document["analysis"]["schema_version"] = 2
        with self.assertRaises(PydanticValidationError) as ctx:
            WorkflowCheckpoint.model_validate_json(json.dumps(document))
        self.assertEqual(ctx.exception.errors()[0]["loc"], ("analysis", "schema_version"))

    def test_derived_pending_requests_are_not_stored_state(self) -> None:
        for data in (awaiting(), completed()):
            item = WorkflowCheckpoint(**data)
            for dump in (item.model_dump(), item.model_dump(mode="json"), json.loads(item.model_dump_json())):
                self.assertNotIn("pending_review_requests", dump)
        self.assertNotIn(b"pending_review_requests", WorkflowCheckpoint(**awaiting()).model_dump_json().encode())

    def test_the_derived_requests_follow_the_stored_analysis_after_a_reload(self) -> None:
        document = json.loads(WorkflowCheckpoint(**awaiting()).model_dump_json())
        document["analysis"]["review_requests"] = []
        document["analysis"]["operations"][0]["output_ids"] = [
            item for item in document["analysis"]["operations"][0]["output_ids"] if item not in (str(Q1), str(QD))
        ]
        with self.assertRaises(PydanticValidationError) as ctx:
            WorkflowCheckpoint.model_validate_json(json.dumps(document))
        self.assertEqual([item["rule"] for item in integrity_issues(ctx.exception)], ["C2"])

    def test_the_serialized_document_holds_no_application_objects(self) -> None:
        text = WorkflowCheckpoint(**completed()).model_dump_json()
        for banned in ("api_key", "password", "token", "credential", "connection", "bytes"):
            self.assertNotIn(banned, text.lower())

    def test_the_stored_v1_document_sets_every_field_of_the_current_model(self) -> None:
        # Guards the literal, not the policy: the stored document must exercise
        # every field the model has today. When a field is added, extend V1_DOCUMENT
        # only if the field is part of what version 1 means; an optional field with
        # a default must leave this literal valid as it is (see the next two tests).
        self.assertEqual(set(V1_DOCUMENT), set(WorkflowCheckpoint.model_fields))

    def test_an_added_optional_field_with_a_default_keeps_a_stored_v1_document_valid(self) -> None:
        class Extended(WorkflowCheckpoint):
            note: str | None = Field(default=None, description="An optional field added later.")

        stored = json.dumps(V1_DOCUMENT)
        base = WorkflowCheckpoint.model_validate_json(stored)
        item = Extended.model_validate_json(stored)
        self.assertIsNone(item.note)
        self.assertEqual(item.schema_version, 1)
        for name in WorkflowCheckpoint.model_fields:
            with self.subTest(field=name):
                self.assertEqual(getattr(item, name), getattr(base, name))
        self.assertEqual(item.pending_review_requests, base.pending_review_requests)
        # The integrity rules still run for the extended model.
        broken = copy.deepcopy(V1_DOCUMENT)
        broken["status"] = "awaiting_review"
        with self.assertRaises(PydanticValidationError) as ctx:
            Extended.model_validate_json(json.dumps(broken))
        self.assertEqual([entry["rule"] for entry in integrity_issues(ctx.exception)], ["C2"])
        # A document that sets the new field round-trips with it.
        written = Extended.model_validate_json(stored).model_copy(update={"note": "later"})
        self.assertEqual(Extended.model_validate_json(written.model_dump_json()).note, "later")

    def test_an_added_required_field_would_make_a_stored_v1_document_invalid(self) -> None:
        # This is why such a change needs schema version 2 and a migration plan.
        class Breaking(WorkflowCheckpoint):
            owner: str = Field(description="A required field added later.")

        with self.assertRaises(PydanticValidationError) as ctx:
            Breaking.model_validate_json(json.dumps(V1_DOCUMENT))
        self.assertEqual([(entry["type"], entry["loc"]) for entry in ctx.exception.errors()], [("missing", ("owner",))])

    def test_the_golden_analysis_result_fixtures_stay_valid_inside_a_checkpoint(self) -> None:
        names = sorted(path.name for path in FIXTURE_DIRECTORY.iterdir())
        self.assertEqual(names, ["empty_default.json", "empty_minimal.json", "populated.json"])
        for name in names:
            with self.subTest(fixture=name):
                text = (FIXTURE_DIRECTORY / name).read_bytes().decode("utf-8")
                analysis = AnalysisResult.model_validate_json(text)
                item = WorkflowCheckpoint(**checkpoint_data(json.loads(text), "completed", [], workflow_name="other"))
                self.assertEqual(item.analysis, analysis)
                self.assertEqual(item.pending_review_requests, ())
                self.assertEqual(WorkflowCheckpoint.model_validate_json(item.model_dump_json()), item)

    def test_the_json_schema_describes_every_field_and_forbids_extras(self) -> None:
        for mode in ("validation", "serialization"):
            with self.subTest(mode=mode):
                schema = WorkflowCheckpoint.model_json_schema(mode=mode)
                json.dumps(schema)
                for name, field in schema["properties"].items():
                    self.assertTrue(field.get("description"), name)
        self.assertIs(WorkflowCheckpoint.model_json_schema()["additionalProperties"], False)
        self.assertEqual(
            set(WorkflowCheckpoint.model_json_schema()["required"]),
            set(WorkflowCheckpoint.model_fields) - {"id"},
        )


# --- boundaries ----------------------------------------------------------


class BoundaryTests(unittest.TestCase):
    def test_the_public_checkpoint_contracts_are_exported(self) -> None:
        self.assertIs(contracts.CompletedStep, CompletedStep)
        self.assertIs(contracts.WorkflowCheckpoint, WorkflowCheckpoint)
        self.assertIn("CompletedStep", contracts.__all__)
        self.assertIn("WorkflowCheckpoint", contracts.__all__)

    def test_the_helper_is_private(self) -> None:
        self.assertNotIn("_pending_review_requests", contracts.__all__)
        self.assertFalse(hasattr(contracts, "_pending_review_requests"))

    def test_the_module_defines_exactly_two_public_names(self) -> None:
        defined = {
            name
            for name, obj in vars(checkpoint_module).items()
            if not name.startswith("_") and getattr(obj, "__module__", None) == checkpoint_module.__name__
        }
        self.assertEqual(defined, {"CompletedStep", "WorkflowCheckpoint"})

    def test_the_module_imports_only_the_standard_library_pydantic_and_contracts(self) -> None:
        tree = ast.parse(Path(checkpoint_module.__file__ or "").read_text(encoding="utf-8"))
        roots: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0)
                roots.add(node.module or "")
        for root in roots:
            with self.subTest(module=root):
                self.assertTrue(
                    root in {"typing", "uuid"} or root.split(".")[0] in {"pydantic", "pydantic_core"} or root.startswith("shapein3d.contracts"),
                    root,
                )

    def test_the_module_adds_no_workflow_logic(self) -> None:
        for name in ("apply_reviews", "start", "resume", "DetectionWorkflow", "MediaReader"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(checkpoint_module, name))
                self.assertFalse(hasattr(contracts, name))


if __name__ == "__main__":
    unittest.main()
