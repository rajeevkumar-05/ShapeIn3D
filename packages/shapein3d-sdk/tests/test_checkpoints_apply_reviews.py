"""Tests for checkpoints.apply_reviews: atomic, idempotent, append-only review batches."""

import ast
import copy
import inspect
import pickle
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import ValidationError

import shapein3d.checkpoints as checkpoints
import shapein3d.checkpoints.errors as errors_module
import shapein3d.checkpoints.reviews as reviews_module
from shapein3d.checkpoints import CheckpointError, CheckpointErrorCode, apply_reviews
from shapein3d.contracts import (
    AnalysisResult,
    Candidate,
    Detection,
    OperationKind,
    Review,
    WorkflowCheckpoint,
    effective_identity,
)

Code = CheckpointErrorCode
POLICY = "oriented-png-rgb-white-v1"
SIZE = {"width_px": 620, "height_px": 600}


def uid(number: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{number:012d}")


T1, T2 = uid(1), uid(2)
M1 = uid(11)
D1, D2, D3 = uid(21), uid(22), uid(23)
O1 = uid(31)
C1, C2, H1, H2 = uid(61), uid(62), uid(63), uid(64)
Q1, QD = uid(71), uid(72)
R1, R2, R3, R4, R5 = uid(81), uid(82), uid(83), uid(84), uid(85)
UNKNOWN = uid(999)
CHECKPOINT_ID = uid(500)
START_SEQUENCE = 3


def detect_analysis() -> dict[str, Any]:
    """One image. O1 finds T1 in D1, proposes C1 and C2, and asks for review:
    Q1 because C1 and C2 are ambiguous, and QD because D1 has a low score.
    T2 is a second target that nothing produced."""
    return {
        "schema_version": 1,
        "media_inputs": [{"kind": "image", "id": str(M1), "source": {"kind": "upload"}, "image_size": SIZE}],
        "targets": [{"id": str(T1), "label": "bracket"}, {"id": str(T2), "label": "washer"}],
        "detections": [{"id": str(D1), "target_id": str(T1), "media": {"input_id": str(M1)}}],
        "candidates": [
            {"id": str(C1), "target_id": str(T1), "label": "bracket", "rank": 1, "evidence_ids": [str(D1)], "confidence": 0.6},
            {"id": str(C2), "target_id": str(T1), "label": "washer", "rank": 2, "evidence_ids": [str(D1)], "confidence": 0.55},
        ],
        "review_requests": [
            {"id": str(Q1), "target_id": str(T1), "subject_ids": [str(C1), str(C2)], "reasons": ["ambiguous_candidates"]},
            {"id": str(QD), "target_id": str(T1), "subject_ids": [str(D1)], "reasons": ["low_detection_confidence"]},
        ],
        "operations": [
            {
                "id": str(O1),
                "kind": "detection",
                "producer": {"name": "shapein3d.intelligence.detect"},
                "provider": "fixture-provider",
                "model": {"name": "fixture-model", "version": "1"},
                "input_ids": [str(M1)],
                "output_ids": [str(item) for item in (T1, D1, C1, C2, Q1, QD)],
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
        ],
    }


def make_checkpoint(**overrides: Any) -> WorkflowCheckpoint:
    data: dict[str, Any] = {
        "schema_version": 1,
        "id": str(CHECKPOINT_ID),
        "workflow_name": "detection",
        "workflow_version": 1,
        "sequence": START_SEQUENCE,
        "status": "awaiting_review",
        "completed_steps": [{"name": "detect", "operation_ids": [str(O1)]}],
        "task": {"instructions": "Find the bracket.", "max_detections": 5},
        "confidence_policy": {},
        "analysis": detect_analysis(),
    }
    data.update(overrides)
    return WorkflowCheckpoint(**data)


def rev(
    review_id: UUID,
    subject: UUID,
    decision: str = "confirmed",
    request: UUID | None = None,
    replacement: UUID | None = None,
    reviewer: str = "user-1",
) -> Review:
    return Review(
        id=review_id,
        subject_id=subject,
        request_id=request,
        decision=decision,
        reviewer=reviewer,
        replacement_id=replacement,
    )


def human(candidate_id: UUID = H1, target: UUID = T1, label: str = "hook", **extra: Any) -> Candidate:
    return Candidate(id=candidate_id, target_id=target, label=label, **extra)


def moved(detection_id: UUID = D2, target: UUID = T1, media: UUID = M1) -> Detection:
    return Detection(id=detection_id, target_id=target, media={"input_id": media})


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.checkpoint = make_checkpoint()
        self.before = self.checkpoint.model_dump_json()

    def assert_unchanged(self, checkpoint: WorkflowCheckpoint | None = None) -> None:
        checkpoint = checkpoint or self.checkpoint
        if checkpoint is self.checkpoint:
            self.assertEqual(checkpoint.model_dump_json(), self.before)

    def rejected(self, code: CheckpointErrorCode, *args: Any, checkpoint: WorkflowCheckpoint | None = None, **kwargs: Any) -> CheckpointError:
        target = checkpoint or self.checkpoint
        snapshot = target.model_dump_json()
        with self.assertRaises(CheckpointError) as context:
            apply_reviews(target, *args, **kwargs)
        error = context.exception
        self.assertIs(error.code, code)
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)
        self.assertEqual(target.model_dump_json(), snapshot)
        return error

    def operation_of(self, result: WorkflowCheckpoint) -> Any:
        return result.analysis.operations[-1]


class SuccessTests(Base):
    def test_one_review_without_replacement(self) -> None:
        result = apply_reviews(self.checkpoint, [rev(R1, D1, "confirmed", QD)])
        self.assertIsNot(result, self.checkpoint)
        self.assertEqual(result.sequence, START_SEQUENCE + 1)
        self.assertEqual(result.analysis.reviews[-1].id, R1)
        self.assertEqual(len(result.analysis.operations), 2)
        operation = self.operation_of(result)
        self.assertEqual(operation.input_ids, (D1, QD))
        self.assertEqual(operation.output_ids, (R1,))
        self.assertEqual([step.name for step in result.completed_steps], ["detect", "review"])
        self.assertEqual(result.completed_steps[-1].operation_ids, (operation.id,))
        self.assertEqual(result.status, "awaiting_review")
        self.assertEqual([request.id for request in result.pending_review_requests], [Q1])
        self.assert_unchanged()

    def test_a_batch_that_resolves_every_request_completes_the_checkpoint(self) -> None:
        batch = [rev(R1, D1, "confirmed", QD), rev(R2, C1, "confirmed", Q1), rev(R3, C2, "rejected", Q1)]
        result = apply_reviews(self.checkpoint, batch)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.pending_review_requests, ())
        self.assertEqual(len(result.analysis.operations), 2)
        operation = self.operation_of(result)
        self.assertEqual(operation.input_ids, (D1, QD, C1, Q1, C2))
        self.assertEqual(operation.output_ids, (R1, R2, R3))
        self.assertEqual(result.sequence, START_SEQUENCE + 1)

    def test_a_batch_that_leaves_other_requests_pending(self) -> None:
        result = apply_reviews(self.checkpoint, [rev(R1, C1, "confirmed", Q1)])
        self.assertEqual(result.status, "awaiting_review")
        self.assertEqual({request.id for request in result.pending_review_requests}, {Q1, QD})

    def test_a_candidate_replacement(self) -> None:
        batch = [rev(R1, C1, "rejected", Q1, replacement=H1), rev(R2, C2, "rejected", Q1)]
        result = apply_reviews(self.checkpoint, batch, replacements=[human()])
        self.assertEqual(result.analysis.candidates[-1].id, H1)
        self.assertEqual(len(result.analysis.candidates), 3)
        operation = self.operation_of(result)
        self.assertEqual(operation.input_ids, (C1, Q1, C2))
        self.assertEqual(operation.output_ids, (R1, R2, H1))
        self.assertEqual(effective_identity(result.analysis, T1).label, "hook")
        self.assertIs(operation.kind, OperationKind.REVIEW)

    def test_a_detection_replacement(self) -> None:
        result = apply_reviews(
            self.checkpoint, [rev(R1, D1, "rejected", QD, replacement=D2)], replacements=[moved()]
        )
        self.assertEqual([item.id for item in result.analysis.detections], [D1, D2])
        self.assertEqual(self.operation_of(result).output_ids, (R1, D2))
        self.assertEqual(len(result.analysis.candidates), 2)

    def test_a_review_without_a_request_is_a_later_change(self) -> None:
        first = apply_reviews(self.checkpoint, [rev(R1, D1, "confirmed", QD), rev(R2, C1, "confirmed", Q1), rev(R3, C2, "rejected", Q1)])
        later = apply_reviews(first, [rev(R4, D1, "rejected")])
        self.assertEqual(later.status, "completed")
        self.assertEqual(later.sequence, START_SEQUENCE + 2)
        self.assertEqual(self.operation_of(later).input_ids, (D1,))

    def test_repeated_rejections_without_a_replacement_are_allowed(self) -> None:
        result = apply_reviews(self.checkpoint, [rev(R1, C2, "rejected"), rev(R2, C2, "rejected")])
        self.assertEqual(self.operation_of(result).input_ids, (C2,))
        self.assertEqual(len(result.analysis.reviews), 2)

    def test_reviews_may_be_any_iterable_and_are_read_once(self) -> None:
        reviews = (item for item in [rev(R1, D1, "confirmed", QD)])
        result = apply_reviews(self.checkpoint, reviews)
        self.assertEqual(len(result.analysis.reviews), 1)
        replaced = apply_reviews(
            self.checkpoint,
            iter([rev(R1, D1, "rejected", QD, replacement=D2)]),
            replacements=(item for item in [moved()]),
        )
        self.assertEqual(len(replaced.analysis.detections), 2)

    def test_the_result_is_a_valid_checkpoint_that_survives_a_round_trip(self) -> None:
        result = apply_reviews(self.checkpoint, [rev(R1, C1, "rejected", Q1, replacement=H1)], replacements=[human()])
        self.assertEqual(WorkflowCheckpoint.model_validate_json(result.model_dump_json()).model_dump(), result.model_dump())
        AnalysisResult.model_validate(result.analysis)

    def test_identity_and_task_are_kept(self) -> None:
        result = apply_reviews(self.checkpoint, [rev(R1, D1, "confirmed", QD)])
        self.assertEqual(result.id, self.checkpoint.id)
        self.assertEqual(result.task, self.checkpoint.task)
        self.assertEqual(result.confidence_policy, self.checkpoint.confidence_policy)
        self.assertEqual(result.analysis.id, self.checkpoint.analysis.id)
        self.assertEqual((result.workflow_name, result.workflow_version), ("detection", 1))


class IdempotencyTests(Base):
    def test_an_identical_replay_is_a_no_op_that_returns_the_checkpoint(self) -> None:
        first = apply_reviews(self.checkpoint, [rev(R1, D1, "confirmed", QD)])
        again = apply_reviews(first, [rev(R1, D1, "confirmed", QD)])
        self.assertIs(again, first)
        self.assertEqual(again.sequence, first.sequence)
        self.assertEqual(len(again.analysis.operations), 2)

    def test_an_identical_replay_with_a_replacement_is_a_no_op(self) -> None:
        batch = [rev(R1, C1, "rejected", Q1, replacement=H1)]
        first = apply_reviews(self.checkpoint, batch, replacements=[human()])
        again = apply_reviews(first, [rev(R1, C1, "rejected", Q1, replacement=H1)], replacements=[human()])
        self.assertIs(again, first)
        self.assertEqual(len(again.analysis.candidates), 3)

    def test_an_empty_batch_is_a_no_op(self) -> None:
        self.assertIs(apply_reviews(self.checkpoint, []), self.checkpoint)
        self.assertIs(apply_reviews(self.checkpoint, ()), self.checkpoint)

    def test_a_replay_with_a_missing_replacement_is_rejected(self) -> None:
        first = apply_reviews(self.checkpoint, [rev(R1, C1, "rejected", Q1, replacement=H1)], replacements=[human()])
        self.rejected(Code.INVALID_REVIEW_BATCH, [rev(R1, C1, "rejected", Q1, replacement=H1)], checkpoint=first)

    def test_a_replay_with_a_different_replacement_is_a_conflict(self) -> None:
        first = apply_reviews(self.checkpoint, [rev(R1, C1, "rejected", Q1, replacement=H1)], replacements=[human()])
        self.rejected(
            Code.REVIEW_CONFLICT,
            [rev(R1, C1, "rejected", Q1, replacement=H1)],
            replacements=[human(label="other")],
            checkpoint=first,
        )

    def test_a_replacement_replayed_without_its_review_is_unused(self) -> None:
        first = apply_reviews(self.checkpoint, [rev(R1, C1, "rejected", Q1, replacement=H1)], replacements=[human()])
        self.rejected(Code.INVALID_REVIEW_BATCH, [], replacements=[human()], checkpoint=first)

    def test_a_mixed_batch_applies_only_the_new_reviews(self) -> None:
        first = apply_reviews(self.checkpoint, [rev(R1, D1, "confirmed", QD)])
        second = apply_reviews(first, [rev(R1, D1, "confirmed", QD), rev(R2, C1, "confirmed", Q1)])
        self.assertEqual(second.sequence, first.sequence + 1)
        self.assertEqual(len(second.analysis.operations), 3)
        operation = self.operation_of(second)
        self.assertEqual(operation.input_ids, (C1, Q1))
        self.assertEqual(operation.output_ids, (R2,))
        self.assertEqual([review.id for review in second.analysis.reviews], [R1, R2])

    def test_a_mixed_batch_with_replays_of_a_replacement_skips_it(self) -> None:
        first = apply_reviews(self.checkpoint, [rev(R1, C1, "rejected", Q1, replacement=H1)], replacements=[human()])
        second = apply_reviews(
            first,
            [rev(R1, C1, "rejected", Q1, replacement=H1), rev(R2, D1, "confirmed", QD)],
            replacements=[human()],
        )
        self.assertEqual([item.id for item in second.analysis.candidates], [C1, C2, H1])
        self.assertEqual(self.operation_of(second).output_ids, (R2,))

    def test_an_identical_review_twice_in_one_batch_is_applied_once(self) -> None:
        result = apply_reviews(self.checkpoint, [rev(R1, D1, "confirmed", QD), rev(R1, D1, "confirmed", QD)])
        self.assertEqual([review.id for review in result.analysis.reviews], [R1])
        self.assertEqual(self.operation_of(result).output_ids, (R1,))

    def test_repeated_calls_do_not_duplicate_records(self) -> None:
        batch = [rev(R1, C1, "rejected", Q1, replacement=H1)]
        result = apply_reviews(self.checkpoint, batch, replacements=[human()])
        for _ in range(3):
            result = apply_reviews(result, batch, replacements=[human()])
        self.assertEqual((len(result.analysis.reviews), len(result.analysis.candidates), len(result.analysis.operations)), (1, 3, 2))
        self.assertEqual(result.sequence, START_SEQUENCE + 1)

    def test_the_same_id_with_different_content_is_a_conflict(self) -> None:
        first = apply_reviews(self.checkpoint, [rev(R1, D1, "confirmed", QD)])
        for changed in (
            rev(R1, D1, "rejected", QD),
            rev(R1, D1, "confirmed", QD, reviewer="user-2"),
            rev(R1, D1, "confirmed"),
            rev(R1, C1, "confirmed", Q1),
        ):
            with self.subTest(changed=changed.model_dump()):
                self.rejected(Code.REVIEW_CONFLICT, [changed], checkpoint=first)

    def test_the_same_id_twice_in_a_batch_with_different_content_is_a_conflict(self) -> None:
        self.rejected(Code.REVIEW_CONFLICT, [rev(R1, D1, "confirmed", QD), rev(R1, D1, "rejected", QD)])

    def test_another_id_for_an_answered_pair_is_rejected(self) -> None:
        first = apply_reviews(self.checkpoint, [rev(R1, D1, "confirmed", QD)])
        self.rejected(Code.REQUEST_ALREADY_RESOLVED, [rev(R2, D1, "confirmed", QD)], checkpoint=first)
        self.rejected(Code.REQUEST_ALREADY_RESOLVED, [rev(R2, D1, "rejected", QD)], checkpoint=first)

    def test_two_answers_for_one_pair_in_a_batch_are_rejected(self) -> None:
        self.rejected(Code.REQUEST_ALREADY_RESOLVED, [rev(R1, D1, "confirmed", QD), rev(R2, D1, "rejected", QD)])

    def test_an_answered_pair_conflict_is_checked_before_a_replacement_conflict(self) -> None:
        first = apply_reviews(self.checkpoint, [rev(R1, C1, "rejected", Q1)])
        self.rejected(
            Code.REQUEST_ALREADY_RESOLVED,
            [rev(R2, C1, "rejected", Q1, replacement=H1)],
            replacements=[human()],
            checkpoint=first,
        )


class AtomicityTests(Base):
    def test_a_valid_review_with_an_invalid_one(self) -> None:
        good = rev(R1, D1, "confirmed", QD)
        unknown_subject = rev(R2, UNKNOWN, "confirmed")
        wrong_request = rev(R3, C1, "confirmed", QD)
        for bad in (unknown_subject, wrong_request):
            with self.subTest(bad=bad.id):
                self.rejected(Code.INVALID_REVIEW_BATCH, [good, bad])

    def test_a_valid_replacement_with_an_invalid_one(self) -> None:
        batch = [rev(R1, C1, "rejected", Q1, replacement=H1), rev(R2, C2, "rejected", Q1, replacement=H2)]
        self.rejected(Code.INVALID_REVIEW_BATCH, batch, replacements=[human(H1), human(H2, target=UNKNOWN)])

    def test_a_missing_replacement(self) -> None:
        self.rejected(Code.INVALID_REVIEW_BATCH, [rev(R1, C1, "rejected", Q1, replacement=H1)])

    def test_an_unused_replacement(self) -> None:
        self.rejected(Code.INVALID_REVIEW_BATCH, [rev(R1, D1, "confirmed", QD)], replacements=[human()])

    def test_a_replacement_named_by_two_reviews(self) -> None:
        batch = [rev(R1, C1, "rejected", Q1, replacement=H1), rev(R2, C2, "rejected", Q1, replacement=H1)]
        self.rejected(Code.INVALID_REVIEW_BATCH, batch, replacements=[human()])

    def test_the_same_replacement_supplied_twice(self) -> None:
        self.rejected(
            Code.INVALID_REVIEW_BATCH,
            [rev(R1, C1, "rejected", Q1, replacement=H1)],
            replacements=[human(), human()],
        )

    def test_a_replacement_of_the_wrong_type(self) -> None:
        self.rejected(
            Code.INVALID_REVIEW_BATCH, [rev(R1, D1, "rejected", QD, replacement=H1)], replacements=[human()]
        )
        self.rejected(
            Code.INVALID_REVIEW_BATCH, [rev(R1, C1, "rejected", Q1, replacement=D2)], replacements=[moved()]
        )

    def test_a_replacement_for_another_target(self) -> None:
        self.rejected(
            Code.INVALID_REVIEW_BATCH,
            [rev(R1, C1, "rejected", Q1, replacement=H1)],
            replacements=[human(target=T2)],
        )
        self.rejected(
            Code.INVALID_REVIEW_BATCH,
            [rev(R1, D1, "rejected", QD, replacement=D2)],
            replacements=[moved(target=T2)],
        )

    def test_a_detection_replacement_on_other_media(self) -> None:
        # The detection workflow has one media input, so another input cannot exist.
        self.rejected(
            Code.INVALID_REVIEW_BATCH,
            [rev(R1, D1, "rejected", QD, replacement=D2)],
            replacements=[moved(media=uid(12))],
        )

    def test_a_replacement_that_is_a_machine_candidate(self) -> None:
        bad = human(rank=1, confidence=0.5, evidence_ids=(D1,))
        self.rejected(Code.INVALID_REVIEW_BATCH, [rev(R1, C1, "rejected", Q1, replacement=H1)], replacements=[bad])

    def test_a_replacement_with_a_confirmed_review(self) -> None:
        self.rejected(Code.INVALID_REVIEW_BATCH, [rev(R1, D1, "confirmed", QD, replacement=D2)], replacements=[moved()])

    def test_a_record_cannot_replace_itself(self) -> None:
        recorded = self.checkpoint.analysis.candidates[0]
        self.rejected(Code.INVALID_REVIEW_BATCH, [rev(R1, C1, "rejected", Q1, replacement=C1)], replacements=[recorded])
        self.rejected(Code.REVIEW_CONFLICT, [rev(R1, C1, "rejected", Q1, replacement=C1)], replacements=[human(C1)])

    def test_a_conflicting_replacement_id(self) -> None:
        conflicting = human(C2, label="not the recorded candidate")
        self.rejected(Code.REVIEW_CONFLICT, [rev(R1, C1, "rejected", Q1, replacement=C2)], replacements=[conflicting])

    def test_a_replacement_that_is_already_recorded_cannot_be_produced_again(self) -> None:
        recorded = self.checkpoint.analysis.candidates[1]
        self.rejected(Code.INVALID_REVIEW_BATCH, [rev(R1, C1, "rejected", Q1, replacement=C2)], replacements=[recorded])

    def test_a_replacement_id_taken_by_another_kind_of_record(self) -> None:
        self.rejected(
            Code.INVALID_REVIEW_BATCH, [rev(R1, C1, "rejected", Q1, replacement=T1)], replacements=[human(T1)]
        )

    def test_a_review_id_taken_by_another_record(self) -> None:
        self.rejected(Code.INVALID_REVIEW_BATCH, [rev(C1, D1, "confirmed", QD)])

    def test_a_replaced_subject_is_not_reviewed_again(self) -> None:
        first = apply_reviews(self.checkpoint, [rev(R1, C1, "rejected", Q1, replacement=H1)], replacements=[human()])
        self.rejected(Code.INVALID_REVIEW_BATCH, [rev(R2, C1, "rejected")], checkpoint=first)

    def test_a_human_candidate_cannot_be_confirmed(self) -> None:
        first = apply_reviews(self.checkpoint, [rev(R1, C1, "rejected", Q1, replacement=H1)], replacements=[human()])
        self.rejected(Code.INVALID_REVIEW_BATCH, [rev(R2, H1, "confirmed")], checkpoint=first)

    def test_a_subject_that_is_a_replacement_of_the_same_batch(self) -> None:
        self.rejected(
            Code.INVALID_REVIEW_BATCH,
            [rev(R1, C1, "rejected", Q1, replacement=H1), rev(R2, H1, "rejected")],
            replacements=[human()],
        )

    def test_two_confirmed_candidates_are_an_identity_conflict(self) -> None:
        self.rejected(Code.IDENTITY_CONFLICT, [rev(R1, C1, "confirmed", Q1), rev(R2, C2, "confirmed", Q1)])
        self.rejected(Code.IDENTITY_CONFLICT, [rev(R1, C1, "confirmed"), rev(R2, C2, "confirmed")])

    def test_a_replacement_beside_a_confirmed_candidate_is_an_identity_conflict(self) -> None:
        first = apply_reviews(self.checkpoint, [rev(R1, C1, "confirmed", Q1)])
        self.rejected(
            Code.IDENTITY_CONFLICT,
            [rev(R2, C2, "rejected", replacement=H1)],
            replacements=[human()],
            checkpoint=first,
        )

    def test_two_replacements_for_one_target_are_an_identity_conflict(self) -> None:
        batch = [rev(R1, C1, "rejected", Q1, replacement=H1), rev(R2, C2, "rejected", Q1, replacement=H2)]
        self.rejected(Code.IDENTITY_CONFLICT, batch, replacements=[human(H1), human(H2, label="nail")])

    def test_a_failed_call_leaves_every_record_as_it_was(self) -> None:
        analysis = self.checkpoint.analysis
        lengths = {name: len(getattr(analysis, name)) for name in ("candidates", "detections", "reviews", "operations", "review_requests")}
        steps = self.checkpoint.completed_steps
        self.rejected(Code.INVALID_REVIEW_BATCH, [rev(R1, D1, "confirmed", QD), rev(R2, UNKNOWN)])
        self.assertEqual({name: len(getattr(analysis, name)) for name in lengths}, lengths)
        self.assertIs(self.checkpoint.completed_steps, steps)
        self.assertEqual(self.checkpoint.sequence, START_SEQUENCE)
        self.assertEqual(self.checkpoint.status, "awaiting_review")

    def test_a_failed_call_after_a_successful_one_does_not_change_the_earlier_result(self) -> None:
        first = apply_reviews(self.checkpoint, [rev(R1, D1, "confirmed", QD)])
        self.rejected(Code.REQUEST_ALREADY_RESOLVED, [rev(R2, C1, "confirmed", Q1), rev(R3, D1, "rejected", QD)], checkpoint=first)
        self.assertEqual(first.sequence, START_SEQUENCE + 1)
        self.assertEqual(len(first.analysis.reviews), 1)

    def test_error_messages_are_fixed_and_hold_no_values(self) -> None:
        error = self.rejected(Code.REVIEW_CONFLICT, [rev(R1, D1, "confirmed", QD), rev(R1, D1, "rejected", QD, reviewer="SECRET-NAME")])
        text = str(error)
        for value in ("SECRET-NAME", str(R1), str(D1), "user-1"):
            self.assertNotIn(value, text)
        self.assertEqual(error.args, (text,))


class HistoryAndProvenanceTests(Base):
    def apply_chain(self) -> list[WorkflowCheckpoint]:
        first = apply_reviews(self.checkpoint, [rev(R1, D1, "rejected", QD, replacement=D2)], replacements=[moved()])
        second = apply_reviews(first, [rev(R2, C1, "rejected", Q1, replacement=H1), rev(R3, C2, "rejected", Q1)], replacements=[human()])
        third = apply_reviews(second, [rev(R4, H1, "rejected", replacement=H2)], replacements=[human(H2, label="nail")])
        return [self.checkpoint, first, second, third]

    def test_every_existing_tuple_is_an_unchanged_prefix(self) -> None:
        chain = self.apply_chain()
        for older, newer in zip(chain, chain[1:]):
            for name in ("media_inputs", "targets", "detections", "candidates", "review_requests", "operations", "reviews"):
                with self.subTest(name=name, sequence=newer.sequence):
                    before = getattr(older.analysis, name)
                    after = getattr(newer.analysis, name)
                    self.assertEqual(after[: len(before)], before)
            self.assertEqual(newer.completed_steps[: len(older.completed_steps)], older.completed_steps)

    def test_the_detection_operation_and_step_are_untouched(self) -> None:
        final = self.apply_chain()[-1]
        self.assertEqual(final.analysis.operations[0], self.checkpoint.analysis.operations[0])
        self.assertEqual(final.completed_steps[0], self.checkpoint.completed_steps[0])
        self.assertEqual([step.name for step in final.completed_steps], ["detect", "review", "review", "review"])
        self.assertEqual(final.sequence, START_SEQUENCE + 3)
        self.assertEqual(len(final.analysis.operations), 4)

    def test_each_changed_batch_adds_one_operation_with_exact_links(self) -> None:
        chain = self.apply_chain()
        expected = [
            ((D1, QD), (R1, D2)),
            ((C1, Q1, C2), (R2, R3, H1)),
            ((H1,), (R4, H2)),
        ]
        for newer, (inputs, outputs) in zip(chain[1:], expected):
            operation = newer.analysis.operations[-1]
            with self.subTest(sequence=newer.sequence):
                self.assertEqual(operation.input_ids, inputs)
                self.assertEqual(operation.output_ids, outputs)

    def test_the_review_operation_has_no_machine_fields(self) -> None:
        operation = self.operation_of(apply_reviews(self.checkpoint, [rev(R1, D1, "confirmed", QD)]))
        self.assertIs(operation.kind, OperationKind.REVIEW)
        self.assertEqual(operation.producer.name, "shapein3d.checkpoints.apply_reviews")
        self.assertIsNone(operation.producer.version)
        for name in ("provider", "model", "task_sha256", "confidence_rule", "started_at", "completed_at"):
            self.assertIsNone(getattr(operation, name), name)
        self.assertEqual(operation.renditions, ())
        self.assertNotIn(str(operation.id), self.checkpoint.analysis.model_dump_json())

    def test_the_input_ids_are_exactly_the_subjects_and_requests(self) -> None:
        batch = [rev(R1, C1, "confirmed", Q1), rev(R2, D1, "confirmed", QD), rev(R3, C2, "rejected")]
        operation = self.operation_of(apply_reviews(self.checkpoint, batch))
        expected: list[UUID] = []
        for item in batch:
            for value in (item.subject_id, item.request_id):
                if value is not None and value not in expected:
                    expected.append(value)
        self.assertEqual(operation.input_ids, tuple(expected))
        self.assertEqual(set(operation.input_ids), {C1, Q1, D1, QD, C2})

    def test_the_result_passes_the_analysis_rules_again(self) -> None:
        for checkpoint in self.apply_chain():
            with self.subTest(sequence=checkpoint.sequence):
                again = AnalysisResult.model_validate_json(checkpoint.analysis.model_dump_json())
                self.assertEqual(again.model_dump(), checkpoint.analysis.model_dump())
                WorkflowCheckpoint.model_validate_json(checkpoint.model_dump_json())

    def test_each_record_has_one_producing_operation(self) -> None:
        final = self.apply_chain()[-1]
        produced: list[UUID] = []
        for operation in final.analysis.operations:
            produced.extend(operation.output_ids)
        self.assertEqual(len(produced), len(set(produced)))
        for record in (*final.analysis.candidates, *final.analysis.reviews, *final.analysis.review_requests):
            self.assertEqual(produced.count(record.id), 1, record.id)

    def test_the_latest_review_follows_collection_order(self) -> None:
        # R5 is applied after R2, so it is the latest review of C2 whatever its time.
        first = apply_reviews(self.checkpoint, [rev(R1, C2, "rejected")])
        second = apply_reviews(first, [rev(R2, C2, "rejected")])
        self.assertEqual([item.id for item in second.analysis.reviews], [R1, R2])

    def test_the_inputs_are_not_changed(self) -> None:
        reviews = [rev(R1, C1, "rejected", Q1, replacement=H1)]
        replacements = [human()]
        copies = (copy.deepcopy(reviews), copy.deepcopy(replacements))
        apply_reviews(self.checkpoint, reviews, replacements=replacements)
        self.assertEqual(reviews, copies[0])
        self.assertEqual(replacements, copies[1])
        self.assertEqual(len(reviews), 1)
        self.assertEqual(len(replacements), 1)
        self.assert_unchanged()


class CompatibilityTests(Base):
    def test_an_unknown_workflow_name_is_incompatible(self) -> None:
        other = self.checkpoint.model_copy(update={"workflow_name": "measurement"})
        self.rejected(Code.CHECKPOINT_INCOMPATIBLE, [rev(R1, D1, "confirmed", QD)], checkpoint=other)

    def test_an_unsupported_workflow_version_is_incompatible(self) -> None:
        for version in (2, 7):
            with self.subTest(version=version):
                other = self.checkpoint.model_copy(update={"workflow_version": version})
                self.rejected(Code.CHECKPOINT_INCOMPATIBLE, [rev(R1, D1, "confirmed", QD)], checkpoint=other)

    def test_an_incompatible_checkpoint_is_not_changed_even_by_an_empty_batch(self) -> None:
        other = self.checkpoint.model_copy(update={"workflow_name": "measurement"})
        self.rejected(Code.CHECKPOINT_INCOMPATIBLE, [], checkpoint=other)

    def test_an_invalid_checkpoint_is_rejected_by_validation(self) -> None:
        broken = self.checkpoint.model_copy(update={"status": "completed"})
        with self.assertRaises(ValidationError):
            apply_reviews(broken, [rev(R1, D1, "confirmed", QD)])

    def test_the_schema_is_not_changed(self) -> None:
        result = apply_reviews(self.checkpoint, [rev(R1, D1, "confirmed", QD)])
        self.assertEqual(result.schema_version, 1)
        self.assertEqual(result.analysis.schema_version, 1)
        self.assertEqual(list(type(result).model_fields), list(WorkflowCheckpoint.model_fields))

    def test_arguments_of_the_wrong_type(self) -> None:
        good = [rev(R1, D1, "confirmed", QD)]
        cases: list[tuple[str, Any]] = [
            ("checkpoint", lambda: apply_reviews("checkpoint", good)),  # type: ignore[arg-type]
            ("checkpoint dict", lambda: apply_reviews(self.checkpoint.model_dump(), good)),  # type: ignore[arg-type]
            ("single review", lambda: apply_reviews(self.checkpoint, good[0])),  # type: ignore[arg-type]
            ("string", lambda: apply_reviews(self.checkpoint, "R1")),  # type: ignore[arg-type]
            ("mapping", lambda: apply_reviews(self.checkpoint, {R1: good[0]})),  # type: ignore[arg-type]
            ("none", lambda: apply_reviews(self.checkpoint, None)),  # type: ignore[arg-type]
            ("int", lambda: apply_reviews(self.checkpoint, 5)),  # type: ignore[arg-type]
            ("not a review", lambda: apply_reviews(self.checkpoint, [{"id": R1}])),  # type: ignore[list-item]
            ("a candidate as a review", lambda: apply_reviews(self.checkpoint, [human()])),  # type: ignore[list-item]
            ("single replacement", lambda: apply_reviews(self.checkpoint, good, replacements=human())),  # type: ignore[arg-type]
            ("replacement dict", lambda: apply_reviews(self.checkpoint, good, replacements=[{"id": H1}])),  # type: ignore[list-item]
            ("replacement review", lambda: apply_reviews(self.checkpoint, good, replacements=[good[0]])),  # type: ignore[list-item]
            ("replacements none", lambda: apply_reviews(self.checkpoint, good, replacements=None)),  # type: ignore[arg-type]
        ]
        for name, call in cases:
            with self.subTest(case=name):
                with self.assertRaises(TypeError):
                    call()
        self.assert_unchanged()

    def test_empty_text_bytes_and_mappings_are_not_an_empty_batch(self) -> None:
        for value in ("", b"", bytearray(), {}, {R1: None}):
            with self.subTest(value=value):
                with self.assertRaises(TypeError):
                    apply_reviews(self.checkpoint, value)  # type: ignore[arg-type]
                with self.assertRaises(TypeError):
                    apply_reviews(self.checkpoint, [], replacements=value)  # type: ignore[arg-type]

    def test_replacements_are_keyword_only(self) -> None:
        with self.assertRaises(TypeError):
            apply_reviews(self.checkpoint, [rev(R1, D1, "confirmed", QD)], [])  # type: ignore[misc]


class ErrorTests(unittest.TestCase):
    def test_the_codes(self) -> None:
        self.assertEqual(
            [(member.name, member.value) for member in CheckpointErrorCode],
            [
                ("CHECKPOINT_INCOMPATIBLE", "checkpoint_incompatible"),
                ("REVIEW_CONFLICT", "review_conflict"),
                ("REQUEST_ALREADY_RESOLVED", "request_already_resolved"),
                ("IDENTITY_CONFLICT", "identity_conflict"),
                ("INVALID_REVIEW_BATCH", "invalid_review_batch"),
            ],
        )

    def test_every_code_has_a_distinct_fixed_message(self) -> None:
        messages = set()
        for code in CheckpointErrorCode:
            error = CheckpointError(code)
            self.assertIs(error.code, code)
            self.assertEqual(error.args, (str(error),))
            messages.add(str(error))
        self.assertEqual(len(messages), len(CheckpointErrorCode))

    def test_a_code_value_is_accepted_and_others_are_rejected(self) -> None:
        self.assertIs(CheckpointError("review_conflict").code, CheckpointErrorCode.REVIEW_CONFLICT)  # type: ignore[arg-type]
        for value in ("provider_failed", "", None, 3):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    CheckpointError(value)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            CheckpointError(CheckpointErrorCode.REVIEW_CONFLICT, "custom")  # type: ignore[call-arg]

    def test_it_belongs_to_the_sdk_hierarchy_and_pickles(self) -> None:
        from shapein3d.core.exceptions import ShapeIn3DError

        self.assertEqual(CheckpointError.__bases__, (ShapeIn3DError,))
        for code in CheckpointErrorCode:
            clone = pickle.loads(pickle.dumps(CheckpointError(code)))
            self.assertIs(clone.code, code)


class PackageTests(unittest.TestCase):
    def test_public_api(self) -> None:
        self.assertEqual(checkpoints.__all__, ["CheckpointError", "CheckpointErrorCode", "apply_reviews"])
        self.assertIs(checkpoints.apply_reviews, reviews_module.apply_reviews)
        self.assertIs(checkpoints.CheckpointError, errors_module.CheckpointError)
        namespace: dict[str, Any] = {}
        exec("from shapein3d.checkpoints import *", namespace)
        namespace.pop("__builtins__")
        self.assertEqual(set(namespace), set(checkpoints.__all__))

    def test_signature(self) -> None:
        parameters = inspect.signature(apply_reviews).parameters
        self.assertEqual(list(parameters), ["checkpoint", "reviews", "replacements"])
        self.assertIs(parameters["checkpoint"].kind, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        self.assertIs(parameters["reviews"].kind, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        self.assertIs(parameters["replacements"].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertEqual(parameters["replacements"].default, ())
        self.assertFalse(inspect.iscoroutinefunction(apply_reviews))

    def test_the_package_holds_only_its_modules(self) -> None:
        directory = Path(checkpoints.__file__ or "").resolve().parent
        self.assertEqual({path.stem for path in directory.glob("*.py")}, {"__init__", "errors", "reviews"})

    def test_sources_are_synchronous_and_import_only_allowed_packages(self) -> None:
        directory = Path(checkpoints.__file__ or "").resolve().parent
        for path in directory.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            imported: set[str] = set()
            for node in ast.walk(tree):
                self.assertNotIsInstance(node, (ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith), path.name)
                if isinstance(node, ast.Import):
                    imported.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    self.assertEqual(node.level, 0, path.name)
                    imported.add(node.module or "")
            sdk = {name.split(".")[1] for name in imported if name.startswith("shapein3d.")}
            self.assertLessEqual(sdk, {"core", "contracts", "checkpoints"}, path.name)
            top = {name.split(".")[0] for name in imported}
            self.assertLessEqual(top, {"collections", "enum", "types", "typing", "uuid", "pydantic", "shapein3d"}, path.name)

    def test_no_provider_clock_storage_or_environment_names_are_used(self) -> None:
        directory = Path(checkpoints.__file__ or "").resolve().parent
        for path in directory.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
            attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
            for banned in ("open", "environ", "getenv", "sleep", "datetime", "time", "Thread", "subprocess", "asyncio", "logging", "warnings", "detect", "call_detector"):
                self.assertNotIn(banned, names | attributes, path.name)

    def test_importing_the_package_loads_no_other_sdk_layer(self) -> None:
        script = (
            "import sys\n"
            "import shapein3d.checkpoints\n"
            "banned = ('shapein3d.providers', 'shapein3d.intelligence', 'shapein3d.ingestion',\n"
            "          'shapein3d.workflows', 'shapein3d.compiler', 'shapein3d.geometry')\n"
            "loaded = sorted(m for m in sys.modules if m.startswith(banned) or m.split('.')[0] in {'PIL', 'asyncio'})\n"
            "assert not loaded, loaded\n"
        )
        run = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_the_exports_of_other_packages_are_unchanged(self) -> None:
        import shapein3d.contracts as contracts
        import shapein3d.intelligence as intelligence
        import shapein3d.providers as providers

        for name in checkpoints.__all__:
            for module in (contracts, intelligence, providers):
                self.assertNotIn(name, module.__all__)


if __name__ == "__main__":
    unittest.main()
