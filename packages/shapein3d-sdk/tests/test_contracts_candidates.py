"""Tests for the Candidate contract and AnalysisResult rule A13."""

import json
import math
import subprocess
import sys
import unittest
from typing import Any
from uuid import UUID

from pydantic import ValidationError as PydanticValidationError

import shapein3d
import shapein3d.contracts as contracts
import shapein3d.contracts.analysis as analysis_module
import shapein3d.contracts.candidates as candidates_module
from shapein3d.contracts import (
    AnalysisResult,
    Candidate,
    ContractModel,
    OperationKind,
    RecordOrigin,
    producing_operation,
    record_origin,
)
from shapein3d.contracts._base import _CONFIDENCE_DESCRIPTION

POLICY = "oriented-png-rgb-white-v1"
SIZE = {"width_px": 620, "height_px": 600}


def uid(number: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{number:012d}")


T1, T2 = uid(1), uid(2)
M1, M2 = uid(11), uid(12)
D1, D2, D3 = uid(21), uid(22), uid(23)
O1, O2, O3 = uid(31), uid(32), uid(33)
C1, C2, C3, C4 = uid(61), uid(62), uid(63), uid(64)
R1, R2, R3, R4 = uid(81), uid(82), uid(83), uid(84)
UNKNOWN = uid(999)


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


def integrity_issues(error: PydanticValidationError) -> list[dict[str, Any]]:
    errors = error.errors()
    assert len(errors) == 1 and errors[0]["type"] == "analysis_result_integrity", errors
    return errors[0]["ctx"]["issues"]


def image(media_id: UUID) -> dict[str, Any]:
    return {"kind": "image", "id": str(media_id), "source": {"kind": "upload"}, "image_size": SIZE}


def target(target_id: UUID, label: str = "bracket") -> dict[str, Any]:
    return {"id": str(target_id), "label": label}


def detection(detection_id: UUID, target_id: UUID, media_id: UUID = M1) -> dict[str, Any]:
    return {"id": str(detection_id), "target_id": str(target_id), "media": {"input_id": str(media_id)}}


def candidate(
    candidate_id: UUID,
    target_id: UUID = T1,
    label: str = "bracket",
    rank: Any = 1,
    evidence: tuple[Any, ...] = (D1,),
    confidence: Any = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(candidate_id),
        "target_id": str(target_id),
        "label": label,
        "rank": rank,
        "evidence_ids": [str(item) for item in evidence],
    }
    if confidence is not None:
        data["confidence"] = confidence
    return data


def detect_op(input_id: UUID, outputs: tuple[UUID, ...], op_id: UUID) -> dict[str, Any]:
    return {
        "id": str(op_id),
        "kind": "detection",
        "producer": {"name": "shapein3d.intelligence.detect"},
        "provider": "fixture-provider",
        "model": {"name": "fixture-model"},
        "input_ids": [str(input_id)],
        "output_ids": [str(item) for item in outputs],
        "renditions": [
            {
                "media_id": str(input_id),
                "sha256": "ab" * 32,
                "size": SIZE,
                "exif_orientation": 1,
                "alpha_composited": False,
                "policy": POLICY,
            }
        ],
        "task_sha256": "cd" * 32,
    }


def review_op(inputs: tuple[UUID, ...], outputs: tuple[UUID, ...], op_id: UUID) -> dict[str, Any]:
    return {
        "id": str(op_id),
        "kind": "review",
        "producer": {"name": "shapein3d.checkpoints.apply_reviews"},
        "input_ids": [str(item) for item in inputs],
        "output_ids": [str(item) for item in outputs],
    }


def review(review_id: UUID, subject: UUID, replacement: UUID | None = None, decision: str = "rejected") -> dict[str, Any]:
    """A review of ``subject``; with ``replacement`` it rejects and replaces it."""
    data: dict[str, Any] = {"id": str(review_id), "subject_id": str(subject), "decision": decision, "reviewer": "user-1"}
    if replacement is not None:
        data["replacement_id"] = str(replacement)
    return data


def scene(**changes: Any) -> dict[str, Any]:
    """One image, one detection operation, one target, one detection, one machine candidate."""
    data: dict[str, Any] = {
        "schema_version": 1,
        "media_inputs": [image(M1)],
        "targets": [target(T1)],
        "detections": [detection(D1, T1)],
        "candidates": [candidate(C1)],
        "operations": [detect_op(M1, (T1, D1, C1), O1)],
    }
    data.update(changes)
    return data


def ranked_scene(ranks: list[Any], labels: list[str] | None = None, confidences: list[Any] | None = None) -> dict[str, Any]:
    """One detection operation that proposes several machine candidates for T1."""
    ids = [uid(70 + number) for number in range(len(ranks))]
    labels = labels or ["bracket"] * len(ranks)
    confidences = confidences or [None] * len(ranks)
    return scene(
        candidates=[candidate(item, T1, label, rank, (D1,), conf) for item, label, rank, conf in zip(ids, labels, ranks, confidences)],
        operations=[detect_op(M1, (T1, D1, *ids), O1)],
    )


def human_scene(**fields: Any) -> dict[str, Any]:
    """A machine candidate C1, and a review operation that rejects it and adds a human candidate C2."""
    human = candidate(C2, T1, "M6 bolt", None, ())
    human.update(fields)
    return scene(
        candidates=[candidate(C1), human],
        operations=[detect_op(M1, (T1, D1, C1), O1), review_op((C1,), (C2, R1), O2)],
        reviews=[review(R1, C1, C2)],
    )


class ResultCase(unittest.TestCase):
    def issues(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**data)
        return integrity_issues(ctx.exception)

    def keys(self, data: dict[str, Any]) -> list[tuple[str, str, int]]:
        return [(item["rule"], item["collection"], item["index"]) for item in self.issues(data)]

    def assert_only(self, data: dict[str, Any], rule: str, collection: str, index: int, field: str, *fragments: str) -> dict[str, Any]:
        found = self.issues(data)
        self.assertEqual([(item["rule"], item["collection"], item["index"]) for item in found], [(rule, collection, index)], found)
        self.assertEqual(found[0]["field"], field)
        for fragment in fragments:
            self.assertIn(fragment, found[0]["detail"])
        return found[0]

    def assert_nested_error(self, data: dict[str, Any], field: str) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**data)
        self.assertNotIn("analysis_result_integrity", error_types(ctx.exception))
        self.assertEqual(ctx.exception.errors()[0]["loc"][0], "candidates")
        self.assertIn(field, [str(part) for part in ctx.exception.errors()[0]["loc"]])


class CandidateModelTests(unittest.TestCase):
    def test_valid_machine_candidate(self) -> None:
        item = Candidate(target_id=T1, label="M6 hex bolt", confidence=0.87, rank=1, evidence_ids=(D1, D2))
        self.assertEqual((item.target_id, item.label, item.confidence, item.rank), (T1, "M6 hex bolt", 0.87, 1))
        self.assertEqual(item.evidence_ids, (D1, D2))
        self.assertIsInstance(item.evidence_ids, tuple)

    def test_valid_human_candidate(self) -> None:
        item = Candidate(target_id=T1, label="M6 hex bolt")
        self.assertIsNone(item.confidence)
        self.assertIsNone(item.rank)
        self.assertEqual(item.evidence_ids, ())

    def test_optional_fields_may_be_absent_independently(self) -> None:
        self.assertIsNone(Candidate(target_id=T1, label="x", rank=2, evidence_ids=(D1,)).confidence)
        self.assertIsNone(Candidate(target_id=T1, label="x", confidence=0.5, evidence_ids=(D1,)).rank)
        self.assertEqual(Candidate(target_id=T1, label="x", confidence=0.5, rank=1).evidence_ids, ())

    def test_id_is_generated_when_omitted(self) -> None:
        first, second = Candidate(target_id=T1, label="x"), Candidate(target_id=T1, label="x")
        self.assertIsInstance(first.id, UUID)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(Candidate(id=C1, target_id=T1, label="x").id, C1)
        self.assertEqual(Candidate(id=str(C1), target_id=T1, label="x").id, C1)

    def test_required_fields(self) -> None:
        for data in ({"label": "x"}, {"target_id": T1}):
            with self.subTest(data=data):
                with self.assertRaises(PydanticValidationError) as ctx:
                    Candidate(**data)
                self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_label_must_not_be_empty_and_is_stripped(self) -> None:
        self.assertEqual(Candidate(target_id=T1, label="  M6 bolt\n").label, "M6 bolt")
        for value in ("", "   ", "\t\n", None, 5, b"bolt", ["bolt"]):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    Candidate(target_id=T1, label=value)

    def test_label_is_not_otherwise_changed(self) -> None:
        text = "Caf\u00e9  M6\tBolt"
        self.assertEqual(Candidate(target_id=T1, label=text).label, text)

    def test_invalid_uuids_are_rejected(self) -> None:
        for field in ("id", "target_id"):
            for value in ("not-a-uuid", "", 5, None, b"x"):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(PydanticValidationError):
                        Candidate(**{"target_id": T1, "label": "x", field: value})

    def test_confidence_range_and_type(self) -> None:
        for value in (0, 0.0, 0.5, 1, 1.0):
            with self.subTest(value=value):
                self.assertEqual(Candidate(target_id=T1, label="x", confidence=value).confidence, float(value))
        for value in (-0.01, 1.01, 2, math.nan, math.inf, -math.inf, True, False, "0.5"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    Candidate(target_id=T1, label="x", confidence=value)

    def test_confidence_is_kept_exactly(self) -> None:
        for value in (0.1, 0.123456789012345, 1e-300, 0.9999999999999999):
            with self.subTest(value=value):
                item = Candidate(target_id=T1, label="x", confidence=value)
                self.assertEqual(item.confidence, value)
                self.assertEqual(Candidate.model_validate_json(item.model_dump_json()).confidence, value)

    def test_rank_must_be_a_strict_integer_of_at_least_one(self) -> None:
        for value in (1, 2, 50, 10**9):
            with self.subTest(value=value):
                self.assertEqual(Candidate(target_id=T1, label="x", rank=value).rank, value)
        for value in (True, False, 1.0, 2.0, 1.5, "1", [1], 0, -1, -100):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    Candidate(target_id=T1, label="x", rank=value)

    def test_json_rank_floats_and_booleans_are_rejected(self) -> None:
        for text in ("1.0", "true", '"1"'):
            with self.subTest(text=text):
                with self.assertRaises(PydanticValidationError):
                    Candidate.model_validate_json('{"target_id": "%s", "label": "x", "rank": %s}' % (T1, text))

    def test_duplicate_evidence_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            Candidate(target_id=T1, label="x", evidence_ids=(D1, D2, D1))
        self.assertIn("duplicates", str(ctx.exception))
        with self.assertRaises(PydanticValidationError):
            Candidate(target_id=T1, label="x", evidence_ids=(D1, str(D1)))

    def test_evidence_members_and_container_are_validated(self) -> None:
        self.assertEqual(Candidate(target_id=T1, label="x", evidence_ids=[str(D1)]).evidence_ids, (D1,))
        for value in ((1,), (None,), ("x",), (b"x",), str(D1), None, 5, (D1, "x")):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    Candidate(target_id=T1, label="x", evidence_ids=value)

    def test_unexpected_fields_are_rejected(self) -> None:
        for name in ("origin", "is_machine", "status", "producer", "operation_id", "reviewed"):
            with self.subTest(name=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    Candidate(target_id=T1, label="x", **{name: "machine"})
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_there_is_no_origin_field(self) -> None:
        self.assertEqual(
            list(Candidate.model_fields),
            ["id", "target_id", "label", "confidence", "rank", "evidence_ids"],
        )

    def test_is_frozen_and_hashable(self) -> None:
        item = Candidate(id=C1, target_id=T1, label="x", rank=1, evidence_ids=(D1,))
        self.assertIsInstance(item, ContractModel)
        for name, value in (("label", "y"), ("rank", 2), ("evidence_ids", ()), ("confidence", 0.1)):
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError):
                    setattr(item, name, value)
        self.assertEqual(hash(item), hash(Candidate(id=C1, target_id=T1, label="x", rank=1, evidence_ids=(D1,))))

    def test_a_changed_copy_is_rejected_when_validated_again(self) -> None:
        item = Candidate(target_id=T1, label="x", rank=1)
        for update in ({"rank": 0}, {"label": ""}, {"confidence": 2.0}, {"evidence_ids": (D1, D1)}):
            with self.subTest(update=update):
                with self.assertRaises(PydanticValidationError):
                    Candidate.model_validate(item.model_copy(update=update))

    def test_json_round_trip(self) -> None:
        for item in (
            Candidate(id=C1, target_id=T1, label="M6 bolt", confidence=0.4, rank=2, evidence_ids=(D1, D2)),
            Candidate(id=C2, target_id=T2, label="x"),
        ):
            with self.subTest(label=item.label):
                restored = Candidate.model_validate_json(item.model_dump_json())
                self.assertEqual(restored, item)
                self.assertEqual(Candidate.model_validate(item.model_dump(mode="json")), item)
                self.assertIsInstance(restored.evidence_ids, tuple)

    def test_serialized_form(self) -> None:
        dumped = json.loads(Candidate(id=C1, target_id=T1, label="x", rank=1, evidence_ids=(D1,)).model_dump_json())
        self.assertEqual(
            dumped,
            {"id": str(C1), "target_id": str(T1), "label": "x", "confidence": None, "rank": 1, "evidence_ids": [str(D1)]},
        )

    def test_json_schema(self) -> None:
        schema = Candidate.model_json_schema()
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(set(schema["required"]), {"target_id", "label"})
        for name, field in schema["properties"].items():
            self.assertTrue(field.get("description"), name)
        self.assertEqual(schema["properties"]["confidence"]["description"], _CONFIDENCE_DESCRIPTION)
        rank = next(item for item in schema["properties"]["rank"]["anyOf"] if item.get("type") == "integer")
        self.assertEqual(rank["minimum"], 1)
        self.assertNotIn("origin", schema["properties"])


class MachineCandidateTests(ResultCase):
    def test_a_candidate_from_a_detection_operation_is_machine_generated(self) -> None:
        result = AnalysisResult(**scene())
        self.assertIs(record_origin(result, C1), RecordOrigin.MACHINE)
        self.assertIs(producing_operation(result, C1), result.operations[0])

    def test_missing_rank_is_rejected(self) -> None:
        self.assert_only(scene(candidates=[candidate(C1, rank=None)]), "A13", "candidates", 0, "rank", "rank is required", "detection operation")

    def test_rank_zero_and_negative_ranks_are_rejected_by_the_contract(self) -> None:
        for rank in (0, -1, -7):
            with self.subTest(rank=rank):
                self.assert_nested_error(scene(candidates=[candidate(C1, rank=rank)]), "rank")

    def test_missing_evidence_is_rejected(self) -> None:
        self.assert_only(scene(candidates=[candidate(C1, evidence=())]), "A13", "candidates", 0, "evidence_ids", "at least one evidence id")

    def test_unknown_evidence_is_rejected(self) -> None:
        issue = self.assert_only(scene(candidates=[candidate(C1, evidence=(UNKNOWN,))]), "A13", "candidates", 0, "evidence_ids[0]", "does not name a record")
        self.assertEqual(issue["value"], str(UNKNOWN))

    def test_evidence_for_another_target_is_rejected(self) -> None:
        data = scene(
            targets=[target(T1), target(T2, "plate")],
            detections=[detection(D1, T1), detection(D2, T2)],
            candidates=[candidate(C1, evidence=(D2,))],
            operations=[detect_op(M1, (T1, T2, D1, D2, C1), O1)],
        )
        self.assert_only(data, "A13", "candidates", 0, "evidence_ids[0]", "belongs to target", str(T2), str(T1))

    def test_evidence_must_be_a_detection(self) -> None:
        for evidence, where in ((T1, "targets[0]"), (M1, "media_inputs[0]"), (C1, "candidates[0]")):
            with self.subTest(evidence=where):
                self.assert_only(scene(candidates=[candidate(C1, evidence=(evidence,))]), "A13", "candidates", 0, "evidence_ids[0]", where, "must be a detection")

    def test_one_good_and_one_bad_evidence_id_reports_only_the_bad_one(self) -> None:
        data = scene(candidates=[candidate(C1, evidence=(D1, UNKNOWN))])
        self.assert_only(data, "A13", "candidates", 0, "evidence_ids[1]")

    def test_noncontiguous_ranks_are_rejected(self) -> None:
        for ranks in ([1, 3], [2, 3], [1, 2, 4], [2], [1, 3, 4]):
            with self.subTest(ranks=ranks):
                issue = self.assert_only(ranked_scene(ranks), "A13", "candidates", 0, "rank", "without gaps")
                self.assertEqual(issue["value"], sorted(ranks))

    def test_contiguous_ranks_are_accepted_in_any_order(self) -> None:
        for ranks in ([1], [1, 2], [2, 1], [3, 1, 2], [1, 2, 3, 4]):
            with self.subTest(ranks=ranks):
                AnalysisResult(**ranked_scene(ranks, ["bracket" if rank == 1 else f"other {rank}" for rank in ranks]))

    def test_duplicate_ranks_in_one_target_and_operation_are_rejected(self) -> None:
        for ranks, index in (([1, 1], 1), ([1, 1, 2], 1), ([1, 2, 2], 2), ([2, 1, 1], 2)):
            with self.subTest(ranks=ranks):
                labels = ["bracket" if rank == 1 else "other" for rank in ranks]
                self.assert_only(ranked_scene(ranks, labels), "A13", "candidates", index, "rank", "already used")

    def test_the_same_ranks_for_different_targets_are_accepted(self) -> None:
        data = scene(
            targets=[target(T1), target(T2, "plate")],
            detections=[detection(D1, T1), detection(D2, T2)],
            candidates=[
                candidate(uid(71), T1, "bracket", 1, (D1,)),
                candidate(uid(72), T1, "washer", 2, (D1,)),
                candidate(uid(73), T2, "plate", 1, (D2,)),
                candidate(uid(74), T2, "disc", 2, (D2,)),
            ],
            operations=[detect_op(M1, (T1, T2, D1, D2, uid(71), uid(72), uid(73), uid(74)), O1)],
        )
        AnalysisResult(**data)

    def test_ranks_are_grouped_by_operation_as_well_as_by_target(self) -> None:
        # C2 repeats rank 1 for T1, but another operation produced it. The rank
        # rule must not compare it with C1. A11 still rejects it, because that
        # operation did not produce the target.
        data = scene(
            candidates=[candidate(C1), candidate(C2)],
            operations=[detect_op(M1, (T1, D1, C1), O1), detect_op(M1, (C2,), O2)],
        )
        self.assertEqual(self.keys(data), [("A11", "operations", 1)])

    def test_the_rank_one_label_must_equal_the_target_label(self) -> None:
        for label in ("plate", "Bracket", "bracket ?"):
            with self.subTest(label=label):
                issue = self.assert_only(scene(candidates=[candidate(C1, label=label)]), "A13", "candidates", 0, "label", "rank-1 label", "targets[0]")
                self.assertEqual(issue["value"], label)

    def test_surrounding_whitespace_does_not_cause_a_label_mismatch(self) -> None:
        AnalysisResult(**scene(candidates=[candidate(C1, label="  bracket ")]))

    def test_lower_ranked_labels_may_differ_from_the_target_label(self) -> None:
        AnalysisResult(**ranked_scene([1, 2, 3], ["bracket", "washer", "M6 bolt"]))

    def test_the_label_rule_applies_to_the_rank_one_candidate_only(self) -> None:
        self.assert_only(ranked_scene([2, 1], ["washer", "plate"]), "A13", "candidates", 1, "label")

    def test_a_missing_confidence_is_accepted(self) -> None:
        result = AnalysisResult(**ranked_scene([1, 2], ["bracket", "washer"], [None, None]))
        self.assertEqual([item.confidence for item in result.candidates], [None, None])

    def test_confidence_does_not_affect_rank_validation(self) -> None:
        for confidences in ([0.2, 0.9], [0.9, 0.2], [0.5, 0.5], [None, 0.9], [0.0, 1.0]):
            with self.subTest(confidences=confidences):
                result = AnalysisResult(**ranked_scene([1, 2], ["bracket", "washer"], confidences))
                self.assertEqual([item.confidence for item in result.candidates], confidences)
        for ranks, confidences in (([1, 3], [0.9, 0.1]), ([1, 1], [0.9, 0.9])):
            with self.subTest(ranks=ranks):
                self.assertTrue(self.issues(ranked_scene(ranks, None, confidences)))

    def test_confidence_is_never_changed(self) -> None:
        result = AnalysisResult(**ranked_scene([1], None, [0.123456789012345]))
        self.assertEqual(result.candidates[0].confidence, 0.123456789012345)

    def test_a_target_that_does_not_exist_is_reported_without_label_noise(self) -> None:
        found = self.keys(scene(candidates=[candidate(C1, target_id=UNKNOWN)]))
        self.assertEqual(found, [("A13", "candidates", 0), ("A13", "candidates", 0)])
        fields = sorted(item["field"] for item in self.issues(scene(candidates=[candidate(C1, target_id=UNKNOWN)])))
        self.assertEqual(fields, ["evidence_ids[0]", "target_id"])


class HumanCandidateTests(ResultCase):
    def test_a_candidate_from_a_review_operation_is_human_provided(self) -> None:
        result = AnalysisResult(**human_scene())
        self.assertIs(record_origin(result, C2), RecordOrigin.HUMAN)
        self.assertIs(record_origin(result, C1), RecordOrigin.MACHINE)
        self.assertIs(producing_operation(result, C2), result.operations[1])

    def test_rank_must_be_absent(self) -> None:
        self.assert_only(human_scene(rank=1), "A13", "candidates", 1, "rank", "rank must be None", "review operation")

    def test_confidence_must_be_absent(self) -> None:
        issue = self.assert_only(human_scene(confidence=0.5), "A13", "candidates", 1, "confidence", "confidence must be None")
        self.assertEqual(issue["value"], 0.5)

    def test_both_rank_and_confidence_are_reported(self) -> None:
        found = self.issues(human_scene(rank=1, confidence=0.5))
        self.assertEqual(sorted(item["field"] for item in found), ["confidence", "rank"])

    def test_empty_evidence_is_accepted(self) -> None:
        self.assertEqual(AnalysisResult(**human_scene()).candidates[1].evidence_ids, ())

    def test_evidence_for_the_same_target_is_accepted(self) -> None:
        self.assertEqual(AnalysisResult(**human_scene(evidence_ids=[str(D1)])).candidates[1].evidence_ids, (D1,))

    def test_unknown_evidence_is_rejected(self) -> None:
        self.assert_only(human_scene(evidence_ids=[str(UNKNOWN)]), "A13", "candidates", 1, "evidence_ids[0]", "does not name a record")

    def test_evidence_for_another_target_is_rejected(self) -> None:
        data = human_scene(evidence_ids=[str(D2)])
        data["targets"] = [target(T1), target(T2, "plate")]
        data["detections"] = [detection(D1, T1), detection(D2, T2)]
        data["operations"][0] = detect_op(M1, (T1, T2, D1, D2, C1), O1)
        self.assert_only(data, "A13", "candidates", 1, "evidence_ids[0]", "belongs to target")

    def test_a_human_candidate_needs_a_producing_operation(self) -> None:
        data = human_scene()
        data["operations"] = [detect_op(M1, (T1, D1, C1), O1)]
        data["reviews"] = []
        self.assert_only(data, "A11", "candidates", 1, "id", "not an output of any operation")

    def test_a_human_candidate_cannot_have_two_producers(self) -> None:
        # O3 repeats the whole review step, so C2 and its review R1 each have two producers.
        data = human_scene()
        data["operations"].append(review_op((C1,), (C2, R1), O3))
        found = self.issues(data)
        self.assertEqual([(item["rule"], item["collection"], item["index"], item["field"]) for item in found], [("A11", "operations", 2, "output_ids[0]"), ("A11", "operations", 2, "output_ids[1]")])
        self.assertEqual([item["value"] for item in found], [str(C2), str(R1)])
        self.assertIn("already an output of operations[1]", found[0]["detail"])

    def test_the_human_candidate_does_not_need_a_target_from_its_own_operation(self) -> None:
        # T1 was produced by the detection operation. The review operation
        # may attach a candidate to it.
        AnalysisResult(**human_scene())

    def test_human_shaped_data_from_a_detection_operation_is_a_machine_candidate(self) -> None:
        data = scene(
            candidates=[candidate(C1), candidate(C2, T1, "M6 bolt", None, ())],
            operations=[detect_op(M1, (T1, D1, C1, C2), O1)],
        )
        found = self.issues(data)
        self.assertEqual([(item["index"], item["field"]) for item in found], [(1, "rank"), (1, "evidence_ids")])
        self.assertTrue(all(item["rule"] == "A13" for item in found))

    def test_machine_shaped_data_from_a_review_operation_is_a_human_candidate_with_errors(self) -> None:
        data = human_scene(rank=1, evidence_ids=[str(D1)], confidence=0.9)
        self.assertEqual(sorted(item["field"] for item in self.issues(data)), ["confidence", "rank"])

    def test_origin_does_not_depend_on_rank_or_confidence(self) -> None:
        # Shape alone never decides the origin: the producing operation does.
        machine = AnalysisResult(**scene(candidates=[candidate(C1, rank=1, evidence=(D1,))]))
        self.assertIs(record_origin(machine, C1), RecordOrigin.MACHINE)
        human = AnalysisResult(**human_scene())
        self.assertIsNone(human.candidates[1].rank)
        self.assertIs(record_origin(human, C2), RecordOrigin.HUMAN)


class CrossRecordTests(ResultCase):
    def test_a_candidate_must_name_an_existing_target(self) -> None:
        data = human_scene(target_id=str(UNKNOWN))
        issue = self.assert_only(data, "A13", "candidates", 1, "target_id", "does not name a target")
        self.assertEqual(issue["value"], str(UNKNOWN))

    def test_an_ambiguous_target_is_reported_by_a1_only(self) -> None:
        data = scene(targets=[target(T1), target(T1)])
        self.assertEqual({item["rule"] for item in self.issues(data)}, {"A1"})

    def test_candidate_ids_share_the_global_id_space(self) -> None:
        data = scene(candidates=[candidate(D1)], operations=[detect_op(M1, (T1, D1), O1)])
        found = self.issues(data)
        self.assertEqual({item["rule"] for item in found}, {"A1"})
        self.assertEqual([(item["collection"], item["index"]) for item in found], [("candidates", 0)])
        self.assertIn("detections[0]", found[0]["detail"])

    def test_two_candidates_with_one_id_are_a_duplicate(self) -> None:
        data = scene(candidates=[candidate(C1), candidate(C1)], operations=[detect_op(M1, (T1, D1, C1), O1)])
        found = self.issues(data)
        self.assertEqual({item["rule"] for item in found}, {"A1"})
        self.assertEqual([(item["collection"], item["index"]) for item in found], [("candidates", 1)])

    def test_an_operation_id_may_not_equal_a_candidate_id(self) -> None:
        data = scene(operations=[detect_op(M1, (T1, D1, C1), C2)], candidates=[candidate(C1), candidate(C2, T1, "x", 2)])
        self.assertIn(("A1", "candidates", 1), self.keys(data))

    def test_a_candidate_with_two_producers_is_reported_once(self) -> None:
        data = scene(operations=[detect_op(M1, (T1, D1, C1), O1), detect_op(M1, (C1,), O2)])
        self.assert_only(data, "A11", "operations", 1, "output_ids[0]", "already an output of operations[0]")

    def test_a_candidate_with_two_producers_is_not_also_checked_as_machine_or_human(self) -> None:
        # With two producers the kind is ambiguous. The shape below would break
        # the machine rules (no rank, no evidence), but only A11 is reported.
        data = scene(
            candidates=[candidate(C1, rank=None, evidence=())],
            operations=[detect_op(M1, (T1, D1, C1), O1), detect_op(M1, (C1,), O2)],
        )
        self.assertEqual(self.keys(data), [("A11", "operations", 1)])

    def test_a_candidate_with_no_producer_is_rejected(self) -> None:
        data = scene(operations=[detect_op(M1, (T1, D1), O1)])
        issue = self.assert_only(data, "A11", "candidates", 0, "id", "not an output of any operation")
        self.assertEqual(issue["id"], str(C1))

    def test_a_candidate_in_a_result_without_operations_has_no_producer(self) -> None:
        data = scene(operations=[])
        self.assertEqual(self.keys(data), [("A11", "candidates", 0)])

    def test_a_machine_candidate_needs_a_target_from_the_same_operation(self) -> None:
        data = scene(
            candidates=[candidate(C1), candidate(C2, T1, "bracket", 1)],
            operations=[detect_op(M1, (T1, D1, C1), O1), detect_op(M1, (C2,), O2)],
        )
        issue = self.assert_only(data, "A11", "operations", 1, "output_ids[0]", "candidate", "did not produce", "targets[0]")
        self.assertEqual(issue["value"], str(T1))

    def test_a_machine_candidate_for_a_target_with_no_producer_is_rejected(self) -> None:
        data = scene(operations=[detect_op(M1, (C1,), O1)])
        self.assert_only(data, "A11", "operations", 0, "output_ids[0]", "candidate", "did not produce", "targets[0]")

    def test_a_machine_candidate_for_an_unknown_target_is_not_also_an_a11_issue(self) -> None:
        data = scene(candidates=[candidate(C1, target_id=UNKNOWN)])
        self.assertEqual({item["rule"] for item in self.issues(data)}, {"A13"})

    def test_detection_and_candidate_target_checks_both_apply(self) -> None:
        data = scene(
            targets=[target(T1), target(T2, "plate")],
            detections=[detection(D1, T2)],
            candidates=[candidate(C1, T2, "plate", 1, (D1,))],
            operations=[detect_op(M1, (T1, D1, C1), O1)],
        )
        found = self.issues(data)
        self.assertEqual([(item["rule"], item["field"]) for item in found], [("A11", "output_ids[1]"), ("A11", "output_ids[2]")])
        self.assertIn("detection", found[0]["detail"])
        self.assertIn("candidate", found[1]["detail"])

    def test_a_valid_result_with_several_targets_and_candidates(self) -> None:
        data = scene(
            targets=[target(T1), target(T2, "plate")],
            detections=[detection(D1, T1), detection(D2, T2)],
            candidates=[candidate(C1), candidate(C2, T2, "plate", 1, (D2,)), candidate(C3, T2, "disc", 2, (D2,))],
            operations=[detect_op(M1, (T1, T2, D1, D2, C1, C2, C3), O1)],
        )
        result = AnalysisResult(**data)
        self.assertEqual(len(result.candidates), 3)


class OperationLinkTests(ResultCase):
    def test_a_detection_operation_may_output_candidates(self) -> None:
        self.assertEqual(AnalysisResult(**scene()).operations[0].output_ids, (T1, D1, C1))

    def test_a_review_operation_may_read_and_write_candidates(self) -> None:
        result = AnalysisResult(**human_scene())
        self.assertEqual((result.operations[1].input_ids, result.operations[1].output_ids), ((C1,), (C2, R1)))

    def test_a_review_operation_may_read_a_candidate_and_a_detection_together(self) -> None:
        data = human_scene()
        data["operations"][1] = review_op((C1, D1), (C2, R1, R2), O2)
        data["reviews"] = [review(R1, C1, C2), review(R2, D1, None, "confirmed")]
        AnalysisResult(**data)

    def test_unknown_candidate_links_are_rejected(self) -> None:
        data = human_scene()
        data["operations"][1] = review_op((C1, UNKNOWN), (C2, R1), O2)
        self.assert_only(data, "A10", "operations", 1, "input_ids[1]", "does not name a record")
        data["operations"][1] = review_op((C1,), (C2, R1, UNKNOWN), O2)
        self.assert_only(data, "A10", "operations", 1, "output_ids[2]", "does not name a record")

    def test_a_detection_operation_cannot_read_a_candidate(self) -> None:
        data = scene(operations=[detect_op(M1, (T1, D1, C1), O1), detect_op(C1, (), O2)])
        self.assert_only(data, "A10", "operations", 1, "input_ids[0]", "candidates[0]", "cannot use as an input", "allowed: media_inputs")

    def test_a_review_operation_cannot_write_a_target_or_read_media(self) -> None:
        data = human_scene()
        data["operations"][1] = review_op((C1,), (C2, R1, T1), O2)
        self.assert_only(data, "A10", "operations", 1, "output_ids[2]", "targets[0]", "cannot use as an output", "allowed: candidates, detections, reviews")
        data["operations"][1] = review_op((C1, M1), (C2, R1), O2)
        self.assert_only(data, "A10", "operations", 1, "input_ids[1]", "media_inputs[0]", "allowed: candidates, detections, review_requests")

    def test_the_allowed_collections_are_documented_in_the_error_message(self) -> None:
        data = scene(media_inputs=[image(M1), image(M2)], detections=[], candidates=[], operations=[detect_op(M1, (M2,), O1)])
        self.assert_only(data, "A10", "operations", 0, "output_ids[0]", "media_inputs[1]", "allowed: targets, detections, candidates")

    def test_the_allowed_collections_match_revision_3(self) -> None:
        inputs, outputs = analysis_module._OPERATION_COLLECTIONS[OperationKind.REVIEW]
        self.assertEqual(set(inputs), {"candidates", "detections", "review_requests"})
        self.assertEqual(set(outputs), {"reviews", "candidates", "detections"})
        inputs, outputs = analysis_module._OPERATION_COLLECTIONS[OperationKind.DETECTION]
        self.assertEqual(inputs, ("media_inputs",))
        self.assertEqual(set(outputs), {"targets", "detections", "candidates", "review_requests"})


class CycleTests(ResultCase):
    def test_an_ordinary_candidate_graph_has_no_cycle(self) -> None:
        AnalysisResult(**human_scene(evidence_ids=[str(D1)]))

    def test_evidence_can_close_a_provenance_cycle(self) -> None:
        # C2 cites D2 as evidence, and D2 was produced by an operation that
        # reads C2: O3 rejects C2 and replaces D1 with D2.
        data = scene(
            detections=[detection(D1, T1), detection(D2, T1)],
            candidates=[candidate(C1), candidate(C2, T1, "M6 bolt", None, (D2,))],
            operations=[
                detect_op(M1, (T1, D1, C1), O1),
                review_op((C1,), (C2, R1), O2),
                review_op((C2, D1), (D2, R2, R3), O3),
            ],
            reviews=[review(R1, C1, C2), review(R2, D1, D2), review(R3, C2)],
        )
        issue = self.assert_only(data, "A12", "operations", 1, "input_ids", "cycle of 2 records", "candidates[1] -> detections[1] -> candidates[1]")
        self.assertEqual(issue["value"], [str(C2), str(D2)])
        self.assertEqual(issue["id"], str(O2))

    def test_a_cycle_through_a_candidate_with_no_producer_is_reported_on_the_cycle_operation(self) -> None:
        # C2 has no producer and cites D2. O2 already reads C2, so the search
        # meets C2 before D2. O3 reads C2 again and replaces D4 with D2, which
        # closes the only cycle, C2 -> D2 -> O3 -> C2. Its first record, C2, has
        # no producer, so the issue sits on the cycle's operation, O3.
        d4 = uid(24)
        data = scene(
            detections=[detection(D1, T1), detection(D2, T1), detection(D3, T1), detection(d4, T1)],
            candidates=[candidate(C1), candidate(C2, T1, "M6 bolt", None, (D2,))],
            operations=[
                detect_op(M1, (T1, D1, d4, C1), O1),
                review_op((C2, D1), (D3, R1, R4), O2),
                review_op((C2, d4), (D2, R2, R3), O3),
            ],
            reviews=[review(R4, C2), review(R1, D1, D3), review(R2, d4, D2), review(R3, C2)],
        )
        self.assertEqual(self.keys(data), [("A11", "candidates", 1), ("A12", "operations", 2)])
        cycle = self.issues(data)[1]
        self.assertEqual(cycle["id"], str(O3))
        self.assertEqual(cycle["value"], [str(C2), str(D2)])

    def test_unresolved_evidence_adds_no_cycle_edge(self) -> None:
        data = human_scene(evidence_ids=[str(UNKNOWN)])
        self.assertEqual({item["rule"] for item in self.issues(data)}, {"A13"})


class CompatibilityTests(unittest.TestCase):
    def test_candidates_default_to_an_empty_tuple(self) -> None:
        result = AnalysisResult(schema_version=1)
        self.assertEqual(result.candidates, ())
        self.assertIsInstance(result.candidates, tuple)

    def test_the_field_is_appended_after_operations(self) -> None:
        self.assertEqual(list(AnalysisResult.model_fields)[-4:-2], ["operations", "candidates"])

    def test_the_schema_version_is_still_one(self) -> None:
        self.assertEqual(AnalysisResult(**scene()).schema_version, 1)
        with self.assertRaises(PydanticValidationError):
            AnalysisResult(**scene(schema_version=2))

    def test_exclude_defaults_omits_empty_candidates(self) -> None:
        dumped = json.loads(AnalysisResult(schema_version=1).model_dump_json(exclude_defaults=True))
        self.assertNotIn("candidates", dumped)
        used = AnalysisResult(**scene())
        again = json.loads(used.model_dump_json(exclude_defaults=True))
        self.assertIn("candidates", again)
        self.assertEqual(AnalysisResult.model_validate(again), used)

    def test_json_round_trip_with_candidates(self) -> None:
        result = AnalysisResult(**human_scene(evidence_ids=[str(D1)]))
        self.assertEqual(AnalysisResult.model_validate_json(result.model_dump_json()), result)
        self.assertEqual(AnalysisResult.model_validate(result.model_dump(mode="json")), result)

    def test_a_changed_copy_is_checked_again(self) -> None:
        result = AnalysisResult(**scene())
        bad = result.model_copy(update={"candidates": (Candidate(id=C1, target_id=T1, label="bracket", rank=None, evidence_ids=(D1,)),)})
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult.model_validate(bad)
        self.assertEqual({item["rule"] for item in integrity_issues(ctx.exception)}, {"A13"})

    def test_candidates_are_immutable_in_a_result(self) -> None:
        result = AnalysisResult(**scene())
        with self.assertRaises(PydanticValidationError):
            result.candidates = ()  # type: ignore[misc]
        self.assertIsInstance(result.candidates[0], Candidate)


class PublicExportTests(unittest.TestCase):
    def test_candidate_is_exported_and_is_the_defining_object(self) -> None:
        self.assertIn("Candidate", contracts.__all__)
        self.assertIs(contracts.Candidate, candidates_module.Candidate)

    def test_all_stays_sorted_and_free_of_duplicates(self) -> None:
        self.assertEqual(contracts.__all__, sorted(contracts.__all__))
        self.assertEqual(len(contracts.__all__), len(set(contracts.__all__)))

    def test_the_root_package_and_private_names_are_unchanged(self) -> None:
        self.assertFalse(hasattr(shapein3d, "Candidate"))
        for name in ("_rank_issues", "_candidate_issues", "_evidence_issues"):
            self.assertFalse(hasattr(contracts, name))
            self.assertNotIn(name, contracts.__all__)

    def test_importing_the_module_loads_no_other_sdk_package_or_image_library(self) -> None:
        script = (
            "import sys\n"
            "import shapein3d.contracts.candidates\n"
            "banned = ('shapein3d.core', 'shapein3d.ingestion', 'shapein3d.intelligence',\n"
            "          'shapein3d.providers', 'shapein3d.checkpoints', 'shapein3d.workflows')\n"
            "heavy = {'PIL', 'numpy', 'cv2', 'fastapi', 'starlette', 'requests', 'httpx', 'aiohttp', 'urllib3'}\n"
            "loaded = sorted(m for m in sys.modules if m.startswith(banned) or m.split('.')[0] in heavy)\n"
            "assert not loaded, loaded\n"
        )
        result = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_module_can_be_imported_first(self) -> None:
        result = subprocess.run(
            [sys.executable, "-B", "-c", "import shapein3d.contracts.candidates\nimport shapein3d.contracts\n"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
