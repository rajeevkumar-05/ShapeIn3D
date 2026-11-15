"""Tests for review requests, reviews, rule A14 and effective identity."""

import copy
import json
import subprocess
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import ValidationError as PydanticValidationError

import shapein3d
import shapein3d.contracts as contracts
import shapein3d.contracts.provenance as provenance_module
import shapein3d.contracts.reviews as reviews_module
import shapein3d.contracts.units as units_module
from shapein3d.contracts import (
    AnalysisResult,
    Candidate,
    ContractModel,
    EffectiveIdentity,
    IdentityStatus,
    RecordOrigin,
    Review,
    ReviewDecision,
    ReviewReason,
    ReviewRequest,
    effective_identity,
    producing_operation,
    record_origin,
    trace_sources,
)

POLICY = "oriented-png-rgb-white-v1"
SIZE = {"width_px": 620, "height_px": 600}
START = datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc)


def uid(number: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{number:012d}")


T1, T2 = uid(1), uid(2)
M1, M2 = uid(11), uid(12)
D1, D2, D9, DL = uid(21), uid(22), uid(29), uid(28)
O1, O2, O3, O4, O5 = uid(31), uid(32), uid(33), uid(34), uid(35)
C1, C2, H, H2 = uid(61), uid(62), uid(65), uid(66)
Q1, QD = uid(71), uid(72)
R1, R2, R3, R4, R5 = uid(81), uid(82), uid(83), uid(84), uid(85)
X1 = uid(91)
UNKNOWN = uid(999)

DETECTION_REASONS = {"low_detection_confidence", "missing_detection_confidence", "missing_location"}
CANDIDATE_REASONS = {"low_identity_confidence", "missing_identity_confidence", "ambiguous_candidates"}


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


def integrity_issues(error: PydanticValidationError) -> list[dict[str, Any]]:
    errors = error.errors()
    assert len(errors) == 1 and errors[0]["type"] == "analysis_result_integrity", errors
    return errors[0]["ctx"]["issues"]


def image(media_id: UUID) -> dict[str, Any]:
    return {"kind": "image", "id": str(media_id), "source": {"kind": "upload"}, "image_size": SIZE}


def target(target_id: UUID, label: str) -> dict[str, Any]:
    return {"id": str(target_id), "label": label}


def detection(detection_id: UUID, target_id: UUID, media_id: UUID = M1) -> dict[str, Any]:
    return {"id": str(detection_id), "target_id": str(target_id), "media": {"input_id": str(media_id)}}


def candidate(
    candidate_id: UUID, target_id: UUID, label: str, rank: int | None = None, evidence: tuple[UUID, ...] = (), confidence: float | None = None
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


def human(candidate_id: UUID, label: str = "M6 bolt", target_id: UUID = T1, evidence: tuple[UUID, ...] = ()) -> dict[str, Any]:
    return candidate(candidate_id, target_id, label, None, evidence)


def request(request_id: UUID, target_id: UUID, subjects: tuple[UUID, ...], reasons: tuple[str, ...]) -> dict[str, Any]:
    return {
        "id": str(request_id),
        "target_id": str(target_id),
        "subject_ids": [str(item) for item in subjects],
        "reasons": list(reasons),
    }


def review(
    review_id: UUID,
    subject: UUID,
    decision: str = "rejected",
    request_id: UUID | None = None,
    replacement: UUID | None = None,
    reviewed_at: Any = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {"id": str(review_id), "subject_id": str(subject), "decision": decision, "reviewer": "user-1"}
    if request_id is not None:
        data["request_id"] = str(request_id)
    if replacement is not None:
        data["replacement_id"] = str(replacement)
    if reviewed_at is not None:
        data["reviewed_at"] = reviewed_at
    return data


def detect_op(input_id: UUID, outputs: tuple[UUID, ...], op_id: UUID) -> dict[str, Any]:
    return {
        "id": str(op_id),
        "kind": "detection",
        "producer": {"name": "shapein3d.intelligence.detect"},
        "provider": "fixture-provider",
        "model": {"name": "fixture-model", "version": "1"},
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


def review_step(op_id: UUID, reviews: list[dict[str, Any]], replacements: tuple[UUID, ...] = ()) -> dict[str, Any]:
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
        "output_ids": [str(item) for item in replacements] + [item["id"] for item in reviews],
    }


def base() -> dict[str, Any]:
    """One image. O1 finds T1 ("bracket") in D1 and proposes C1 (rank 1) and C2
    (rank 2). It also asks for review: Q1 because C1 and C2 are ambiguous, and
    QD because D1 has a low score."""
    return {
        "schema_version": 1,
        "media_inputs": [image(M1)],
        "targets": [target(T1, "bracket")],
        "detections": [detection(D1, T1)],
        "candidates": [
            candidate(C1, T1, "bracket", 1, (D1,), 0.6),
            candidate(C2, T1, "washer", 2, (D1,), 0.55),
        ],
        "review_requests": [
            request(Q1, T1, (C1, C2), ("ambiguous_candidates",)),
            request(QD, T1, (D1,), ("low_detection_confidence",)),
        ],
        "operations": [detect_op(M1, (T1, D1, C1, C2, Q1, QD), O1)],
        "reviews": [],
    }


def step(
    data: dict[str, Any],
    op_id: UUID,
    reviews: list[dict[str, Any]],
    replacements: tuple[UUID, ...] = (),
    candidates: tuple[dict[str, Any], ...] = (),
    detections: tuple[dict[str, Any], ...] = (),
) -> dict[str, Any]:
    """Append one review operation, its reviews and the records it adds."""
    data["operations"].append(review_step(op_id, reviews, replacements))
    data["reviews"].extend(reviews)
    data["candidates"].extend(candidates)
    data["detections"].extend(detections)
    return data


def replaced_by_human(data: dict[str, Any] | None = None, subject: UUID = C1, new: UUID = H, op_id: UUID = O2, review_id: UUID = R1) -> dict[str, Any]:
    """A review operation that rejects ``subject`` and replaces it with a human candidate."""
    return step(data if data is not None else base(), op_id, [review(review_id, subject, replacement=new)], (new,), (human(new),))


class ResultCase(unittest.TestCase):
    def issues(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**data)
        return integrity_issues(ctx.exception)

    def keys(self, data: dict[str, Any]) -> list[tuple[str, str, int, str]]:
        return [(item["rule"], item["collection"], item["index"], item["field"]) for item in self.issues(data)]

    def assert_only(self, data: dict[str, Any], rule: str, collection: str, index: int, field: str, *fragments: str) -> dict[str, Any]:
        found = self.issues(data)
        self.assertEqual([(item["rule"], item["collection"], item["index"], item["field"]) for item in found], [(rule, collection, index, field)], found)
        for fragment in fragments:
            self.assertIn(fragment, found[0]["detail"])
        return found[0]

    def valid(self, data: dict[str, Any]) -> AnalysisResult:
        return AnalysisResult(**data)


# --- enums ---------------------------------------------------------------


class EnumTests(unittest.TestCase):
    EXPECTED = {
        ReviewReason: [
            ("LOW_DETECTION_CONFIDENCE", "low_detection_confidence"),
            ("MISSING_DETECTION_CONFIDENCE", "missing_detection_confidence"),
            ("MISSING_LOCATION", "missing_location"),
            ("LOW_IDENTITY_CONFIDENCE", "low_identity_confidence"),
            ("MISSING_IDENTITY_CONFIDENCE", "missing_identity_confidence"),
            ("AMBIGUOUS_CANDIDATES", "ambiguous_candidates"),
            ("NO_CONFIDENCE_POLICY", "no_confidence_policy"),
        ],
        ReviewDecision: [("CONFIRMED", "confirmed"), ("REJECTED", "rejected")],
        IdentityStatus: [
            ("HUMAN_PROVIDED", "human_provided"),
            ("MACHINE_CONFIRMED", "machine_confirmed"),
            ("MACHINE_UNCONFIRMED", "machine_unconfirmed"),
            ("UNRESOLVED", "unresolved"),
        ],
    }

    def test_exact_members_in_order(self) -> None:
        for enum_type, expected in self.EXPECTED.items():
            with self.subTest(enum=enum_type.__name__):
                self.assertEqual([(member.name, member.value) for member in enum_type], expected)

    def test_enums_are_str_enums_defined_in_units(self) -> None:
        for enum_type in self.EXPECTED:
            with self.subTest(enum=enum_type.__name__):
                self.assertTrue(issubclass(enum_type, StrEnum))
                self.assertEqual(enum_type.__module__, "shapein3d.contracts.units")
                self.assertIs(getattr(units_module, enum_type.__name__), enum_type)

    def test_members_are_their_string_values(self) -> None:
        for enum_type, expected in self.EXPECTED.items():
            for _, value in expected:
                with self.subTest(value=value):
                    self.assertEqual(enum_type(value), value)
                    self.assertEqual(str(enum_type(value)), value)

    def test_unknown_values_are_rejected(self) -> None:
        for enum_type, value in (
            (ReviewReason, "low_confidence"),
            (ReviewReason, "Missing_Location"),
            (ReviewDecision, "approved"),
            (ReviewDecision, "Confirmed"),
            (ReviewDecision, "verified"),
            (IdentityStatus, "verified"),
            (IdentityStatus, "human"),
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    enum_type(value)

    def test_values_serialize_as_strings_and_parse_back(self) -> None:
        item = Review(subject_id=D1, decision=ReviewDecision.CONFIRMED, reviewer="u")
        self.assertEqual(json.loads(item.model_dump_json())["decision"], "confirmed")
        self.assertIs(Review.model_validate_json(item.model_dump_json()).decision, ReviewDecision.CONFIRMED)
        reasons = ReviewRequest(target_id=T1, subject_ids=(D1,), reasons=("missing_location", ReviewReason.NO_CONFIDENCE_POLICY))
        self.assertEqual(json.loads(reasons.model_dump_json())["reasons"], ["missing_location", "no_confidence_policy"])
        self.assertEqual(reasons.reasons, (ReviewReason.MISSING_LOCATION, ReviewReason.NO_CONFIDENCE_POLICY))


# --- ReviewRequest ------------------------------------------------------


class ReviewRequestModelTests(unittest.TestCase):
    def test_valid_request(self) -> None:
        item = ReviewRequest(target_id=T1, subject_ids=(C1, C2), reasons=("ambiguous_candidates", "low_identity_confidence"))
        self.assertEqual(item.subject_ids, (C1, C2))
        self.assertEqual(item.reasons, (ReviewReason.AMBIGUOUS_CANDIDATES, ReviewReason.LOW_IDENTITY_CONFIDENCE))
        self.assertIsInstance(item.id, UUID)
        self.assertIsInstance(item.subject_ids, tuple)
        self.assertIsInstance(item.reasons, tuple)

    def test_required_fields(self) -> None:
        for name in ("target_id", "subject_ids", "reasons"):
            data = {"target_id": T1, "subject_ids": (D1,), "reasons": ("missing_location",)}
            del data[name]
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ReviewRequest(**data)
                self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_empty_subjects_and_reasons_are_rejected(self) -> None:
        for field in ("subject_ids", "reasons"):
            data: dict[str, Any] = {"target_id": T1, "subject_ids": (D1,), "reasons": ("missing_location",)}
            data[field] = ()
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ReviewRequest(**data)
                self.assertEqual(error_types(ctx.exception), {"too_short"})

    def test_duplicate_subjects_are_rejected(self) -> None:
        for subjects in ((D1, D1), (D1, D2, D1), (D1, str(D1))):
            with self.subTest(subjects=subjects):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ReviewRequest(target_id=T1, subject_ids=subjects, reasons=("missing_location",))
                self.assertIn("subject_ids must not contain duplicates", str(ctx.exception))

    def test_duplicate_reasons_are_rejected(self) -> None:
        for reasons in (("missing_location", "missing_location"), ("missing_location", ReviewReason.MISSING_LOCATION)):
            with self.subTest(reasons=reasons):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ReviewRequest(target_id=T1, subject_ids=(D1,), reasons=reasons)
                self.assertIn("reasons must not contain duplicates", str(ctx.exception))

    def test_uuids_and_reasons_are_strict(self) -> None:
        for data in (
            {"target_id": "not-a-uuid"},
            {"target_id": 5},
            {"subject_ids": ("x",)},
            {"subject_ids": (None,)},
            {"subject_ids": str(D1)},
            {"reasons": ("bad_reason",)},
            {"reasons": "missing_location"},
            {"reasons": (5,)},
            {"id": "x"},
        ):
            values: dict[str, Any] = {"target_id": T1, "subject_ids": (D1,), "reasons": ("missing_location",)}
            values.update(data)
            with self.subTest(data=data):
                with self.assertRaises(PydanticValidationError):
                    ReviewRequest(**values)

    def test_unexpected_fields_are_rejected(self) -> None:
        for name in ("subject_type", "reviewer", "kind", "status", "priority"):
            with self.subTest(name=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ReviewRequest(target_id=T1, subject_ids=(D1,), reasons=("missing_location",), **{name: "x"})
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_fields_are_exactly_the_approved_ones(self) -> None:
        self.assertEqual(list(ReviewRequest.model_fields), ["id", "target_id", "subject_ids", "reasons"])

    def test_is_frozen_and_hashable(self) -> None:
        item = ReviewRequest(id=Q1, target_id=T1, subject_ids=(D1,), reasons=("missing_location",))
        self.assertIsInstance(item, ContractModel)
        for name, value in (("subject_ids", ()), ("reasons", ()), ("target_id", T2)):
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError):
                    setattr(item, name, value)
        self.assertEqual(hash(item), hash(ReviewRequest(id=Q1, target_id=T1, subject_ids=(D1,), reasons=("missing_location",))))

    def test_json_round_trip(self) -> None:
        item = ReviewRequest(id=Q1, target_id=T1, subject_ids=(C1, C2), reasons=("ambiguous_candidates", "no_confidence_policy"))
        self.assertEqual(ReviewRequest.model_validate_json(item.model_dump_json()), item)
        self.assertEqual(ReviewRequest.model_validate(item.model_dump(mode="json")), item)
        self.assertEqual(
            json.loads(item.model_dump_json()),
            {"id": str(Q1), "target_id": str(T1), "subject_ids": [str(C1), str(C2)], "reasons": ["ambiguous_candidates", "no_confidence_policy"]},
        )


# --- Review -------------------------------------------------------------


class ReviewModelTests(unittest.TestCase):
    def test_confirmed_and_rejected_reviews(self) -> None:
        confirmed = Review(subject_id=C1, decision="confirmed", reviewer="user-1")
        rejected = Review(subject_id=C1, decision=ReviewDecision.REJECTED, reviewer="user-1", replacement_id=H)
        self.assertIs(confirmed.decision, ReviewDecision.CONFIRMED)
        self.assertIs(rejected.decision, ReviewDecision.REJECTED)
        self.assertEqual(rejected.replacement_id, H)

    def test_optional_fields_default_to_none(self) -> None:
        item = Review(subject_id=C1, decision="rejected", reviewer="user-1")
        self.assertIsNone(item.request_id)
        self.assertIsNone(item.replacement_id)
        self.assertIsNone(item.reviewed_at)
        self.assertIsInstance(item.id, UUID)
        self.assertEqual(Review(subject_id=C1, decision="rejected", reviewer="u", request_id=Q1).request_id, Q1)

    def test_required_fields(self) -> None:
        for name in ("subject_id", "decision", "reviewer"):
            data: dict[str, Any] = {"subject_id": C1, "decision": "confirmed", "reviewer": "u"}
            del data[name]
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    Review(**data)
                self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_reviewer_is_non_empty_text(self) -> None:
        self.assertEqual(Review(subject_id=C1, decision="confirmed", reviewer="  user-1 ").reviewer, "user-1")
        for value in ("", "   ", None, 5, b"user"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    Review(subject_id=C1, decision="confirmed", reviewer=value)

    def test_identifiers_and_decision_are_strict(self) -> None:
        for data in (
            {"subject_id": "x"},
            {"subject_id": None},
            {"request_id": "x"},
            {"replacement_id": 5},
            {"decision": "approved"},
            {"decision": True},
            {"decision": None},
            {"id": "x"},
        ):
            values: dict[str, Any] = {"subject_id": C1, "decision": "confirmed", "reviewer": "u"}
            values.update(data)
            with self.subTest(data=data):
                with self.assertRaises(PydanticValidationError):
                    Review(**values)

    def test_aware_timestamps_are_kept(self) -> None:
        zone = timezone(timedelta(hours=5, minutes=30))
        for value, expected in (
            (START, START),
            (datetime(2024, 5, 1, 17, 30, tzinfo=zone), datetime(2024, 5, 1, 17, 30, tzinfo=zone)),
            ("2024-05-01T12:00:00Z", START),
        ):
            with self.subTest(value=value):
                item = Review(subject_id=C1, decision="confirmed", reviewer="u", reviewed_at=value)
                self.assertEqual(item.reviewed_at, expected)
        kept = Review(subject_id=C1, decision="confirmed", reviewer="u", reviewed_at=datetime(2024, 5, 1, 17, 30, tzinfo=zone))
        self.assertEqual(kept.reviewed_at.utcoffset() if kept.reviewed_at else None, timedelta(hours=5, minutes=30))

    def test_naive_timestamps_are_rejected(self) -> None:
        for value in (datetime(2024, 5, 1, 12, 0), "2024-05-01T12:00:00", "2024-05-01"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    Review(subject_id=C1, decision="confirmed", reviewer="u", reviewed_at=value)

    def test_numbers_booleans_and_other_values_are_not_timestamps(self) -> None:
        for value in (1714564800, 1714564800.0, "1714564800", True, False, 0, date(2024, 5, 1), "", "now"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    Review(subject_id=C1, decision="confirmed", reviewer="u", reviewed_at=value)

    def test_unexpected_fields_are_rejected(self) -> None:
        for name in ("status", "verified", "origin", "password", "comment"):
            with self.subTest(name=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    Review(subject_id=C1, decision="confirmed", reviewer="u", **{name: "x"})
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_fields_are_exactly_the_approved_ones(self) -> None:
        self.assertEqual(
            list(Review.model_fields),
            ["id", "subject_id", "request_id", "decision", "reviewer", "replacement_id", "reviewed_at"],
        )

    def test_a_confirmed_review_with_a_replacement_is_accepted_by_the_model_alone(self) -> None:
        # The rule needs no other record, but it is a relationship rule of A14,
        # so the standalone model accepts it and AnalysisResult reports it.
        self.assertEqual(Review(subject_id=C1, decision="confirmed", reviewer="u", replacement_id=H).replacement_id, H)

    def test_is_frozen_and_hashable(self) -> None:
        item = Review(id=R1, subject_id=C1, decision="confirmed", reviewer="u")
        self.assertIsInstance(item, ContractModel)
        for name, value in (("decision", "rejected"), ("reviewer", "v"), ("replacement_id", H)):
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError):
                    setattr(item, name, value)
        self.assertEqual(hash(item), hash(Review(id=R1, subject_id=C1, decision="confirmed", reviewer="u")))

    def test_json_round_trip(self) -> None:
        item = Review(id=R1, subject_id=C1, request_id=Q1, decision="rejected", reviewer="u", replacement_id=H, reviewed_at=START)
        self.assertEqual(Review.model_validate_json(item.model_dump_json()), item)
        self.assertEqual(Review.model_validate(item.model_dump(mode="json")), item)
        dumped = json.loads(item.model_dump_json())
        self.assertEqual(dumped["reviewed_at"], "2024-05-01T12:00:00Z")
        self.assertEqual(dumped["decision"], "rejected")


# --- A10 ----------------------------------------------------------------


class A10ReviewOperationTests(ResultCase):
    def test_a_detection_operation_outputs_review_requests(self) -> None:
        result = self.valid(base())
        self.assertEqual(result.operations[0].output_ids[-2:], (Q1, QD))
        self.assertEqual(len(result.review_requests), 2)

    def test_a_review_operation_consumes_a_candidate_a_detection_and_a_request(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed", Q1), review(R2, D1, "confirmed", QD)])
        result = self.valid(data)
        self.assertEqual(result.operations[1].input_ids, (C1, Q1, D1, QD))
        self.assertEqual(result.operations[1].output_ids, (R1, R2))

    def test_a_valid_replacement_candidate(self) -> None:
        result = self.valid(replaced_by_human())
        self.assertEqual(result.operations[1].output_ids, (H, R1))

    def test_a_valid_replacement_detection(self) -> None:
        data = step(base(), O2, [review(R1, D1, replacement=D9)], (D9,), detections=(detection(D9, T1),))
        self.assertEqual(self.valid(data).detections[1].id, D9)

    def test_input_order_does_not_matter(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed", Q1)])
        data["operations"][1]["input_ids"] = [str(Q1), str(C1)]
        self.valid(data)

    def test_a_missing_subject_input_is_rejected(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed", Q1)])
        data["operations"][1]["input_ids"] = [str(Q1)]
        issue = self.assert_only(data, "A10", "operations", 1, "input_ids", "cites", "as its subject", "not an input")
        self.assertEqual(issue["value"], str(C1))

    def test_a_missing_request_input_is_rejected(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed", Q1)])
        data["operations"][1]["input_ids"] = [str(C1)]
        issue = self.assert_only(data, "A10", "operations", 1, "input_ids", "as its request", "not an input")
        self.assertEqual(issue["value"], str(Q1))

    def test_an_extra_input_is_rejected(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed")])
        data["operations"][1]["input_ids"] = [str(C1), str(D1)]
        issue = self.assert_only(data, "A10", "operations", 1, "input_ids[1]", "detections[0]", "is not the subject or the request")
        self.assertEqual(issue["value"], str(D1))

    def test_an_unused_request_input_is_extra(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed")])
        data["operations"][1]["input_ids"] = [str(C1), str(Q1)]
        self.assert_only(data, "A10", "operations", 1, "input_ids[1]", "review_requests[0]")

    def test_a_review_operation_without_reviews_has_only_extra_inputs(self) -> None:
        data = base()
        data["operations"].append(
            {"id": str(O2), "kind": "review", "producer": {"name": "x"}, "input_ids": [str(D1)], "output_ids": [str(D9)]}
        )
        data["detections"].append(detection(D9, T1))
        self.assertEqual(
            self.keys(data),
            [("A10", "operations", 1, "input_ids[0]"), ("A10", "operations", 1, "output_ids[0]")],
        )

    def test_a_replacement_that_is_not_an_output_is_rejected(self) -> None:
        data = replaced_by_human()
        data["operations"][1]["output_ids"] = [str(R1)]
        found = self.keys(data)
        self.assertIn(("A10", "operations", 1, "output_ids[0]"), found)
        issue = next(item for item in self.issues(data) if item["rule"] == "A10")
        self.assertIn("which is not an output of this operation", issue["detail"])
        self.assertEqual(issue["value"], str(H))
        # H then has no producer either.
        self.assertIn(("A11", "candidates", 2, "id"), found)

    def test_an_output_candidate_that_no_review_names_is_rejected(self) -> None:
        data = step(base(), O2, [review(R1, C1)], (H,), (human(H),))
        issue = self.assert_only(data, "A10", "operations", 1, "output_ids[0]", "candidates[2]", "is not the replacement_id of any review")
        self.assertEqual(issue["value"], str(H))

    def test_a_replacement_named_by_two_reviews_is_rejected(self) -> None:
        data = step(base(), O2, [review(R1, C1, replacement=H), review(R2, C2, replacement=H)], (H,), (human(H),))
        self.assert_only(data, "A10", "operations", 1, "output_ids[0]", "replacement_id of 2 reviews", "exactly one is required")

    def test_a_replacement_from_another_operation_is_rejected(self) -> None:
        data = replaced_by_human()
        step(data, O3, [review(R2, C2, replacement=H)])
        issue = self.assert_only(data, "A10", "operations", 2, "output_ids[0]", "which is not an output of this operation")
        self.assertEqual(issue["value"], str(H))

    def test_unknown_and_disallowed_links_are_rejected(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed")])
        data["operations"][1]["input_ids"] = [str(C1), str(UNKNOWN)]
        self.assert_only(data, "A10", "operations", 1, "input_ids[1]", "does not name a record")
        data = step(base(), O2, [review(R1, C1, "confirmed")])
        data["operations"][1]["input_ids"] = [str(C1), str(T1)]
        self.assert_only(data, "A10", "operations", 1, "input_ids[1]", "targets[0]", "allowed: candidates, detections, review_requests")
        data = step(base(), O2, [review(R1, C1, "confirmed")])
        data["operations"][1]["output_ids"] = [str(R1), str(Q1)]
        self.assertIn(("A10", "operations", 1, "output_ids[1]"), self.keys(data))

    def test_a_review_operation_cannot_output_a_review_request(self) -> None:
        data = base()
        data["review_requests"].append(request(X1, T1, (D1,), ("missing_location",)))
        step(data, O2, [review(R1, D1, "confirmed")])
        data["operations"][1]["output_ids"].append(str(X1))
        found = self.keys(data)
        self.assertIn(("A10", "operations", 1, "output_ids[1]"), found)
        self.assertIn(("A11", "review_requests", 2, "id"), found)

    def test_a_detection_operation_cannot_output_a_review(self) -> None:
        data = base()
        data["reviews"].append(review(R1, D1, "confirmed"))
        data["operations"][0]["output_ids"].append(str(R1))
        found = self.keys(data)
        self.assertIn(("A10", "operations", 0, "output_ids[6]"), found)
        self.assertIn(("A11", "reviews", 0, "id"), found)

    def test_existing_detection_operation_rules_are_unchanged(self) -> None:
        data = base()
        data["operations"][0]["output_ids"].append(str(UNKNOWN))
        self.assert_only(data, "A10", "operations", 0, "output_ids[6]", "does not name a record")


# --- A11 ----------------------------------------------------------------


class A11ProducerTests(ResultCase):
    def test_a_review_request_needs_a_producer(self) -> None:
        data = base()
        data["review_requests"].append(request(X1, T1, (D1,), ("missing_location",)))
        self.assert_only(data, "A11", "review_requests", 2, "id", "review request", "not an output of any operation")

    def test_a_review_needs_a_producer(self) -> None:
        data = base()
        data["reviews"].append(review(R1, C1, "confirmed"))
        self.assert_only(data, "A11", "reviews", 0, "id", "review", "not an output of any operation")

    def test_reviews_and_requests_are_checked_in_a_result_without_operations_or_candidates(self) -> None:
        data = {
            "schema_version": 1,
            "media_inputs": [image(M1)],
            "targets": [target(T1, "bracket")],
            "detections": [detection(DL, T1)],
            "review_requests": [request(X1, T1, (DL,), ("missing_location",))],
            "reviews": [review(R1, DL, "rejected")],
        }
        self.assertEqual(
            self.keys(data),
            [("A11", "review_requests", 0, "id"), ("A11", "reviews", 0, "id")],
        )

    def test_a_review_request_cannot_have_two_producers(self) -> None:
        data = base()
        data["media_inputs"].append(image(M2))
        data["operations"].append(detect_op(M2, (Q1,), O2))
        self.assert_only(data, "A11", "operations", 1, "output_ids[0]", "already an output of operations[0]")

    def test_a_review_cannot_have_two_producers(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed")])
        data["operations"].append(review_step(O3, [review(R1, C1, "confirmed")]))
        self.assert_only(data, "A11", "operations", 2, "output_ids[0]", "already an output of operations[1]")

    def test_producer_kinds_classify_the_records(self) -> None:
        result = self.valid(replaced_by_human())
        self.assertIs(record_origin(result, Q1), RecordOrigin.MACHINE)
        self.assertIs(record_origin(result, C1), RecordOrigin.MACHINE)
        self.assertIs(record_origin(result, R1), RecordOrigin.HUMAN)
        self.assertIs(record_origin(result, H), RecordOrigin.HUMAN)

    def test_legacy_records_without_producers_remain_valid(self) -> None:
        data = base()
        data["targets"].append(target(T2, "plate"))
        data["detections"].append(detection(DL, T2))
        self.valid(data)
        self.valid({"schema_version": 1, "media_inputs": [image(M1)], "targets": [target(T1, "x")], "detections": [detection(D1, T1)]})


# --- A14: review requests ----------------------------------------------


class A14RequestTests(ResultCase):
    def with_request(self, item: dict[str, Any], extra: tuple[UUID, ...] = ()) -> dict[str, Any]:
        data = base()
        data["review_requests"].append(item)
        data["operations"][0]["output_ids"] += [str(X1), *[str(x) for x in extra]]
        return data

    def test_valid_requests_for_each_subject_type(self) -> None:
        self.valid(base())

    def test_no_confidence_policy_fits_both_types(self) -> None:
        self.valid(self.with_request(request(X1, T1, (D1,), ("no_confidence_policy",))))
        self.valid(self.with_request(request(X1, T1, (C1,), ("no_confidence_policy",))))

    def test_every_reason_fits_its_own_type(self) -> None:
        for reason in DETECTION_REASONS:
            with self.subTest(reason=reason):
                self.valid(self.with_request(request(X1, T1, (D1,), (reason,))))
        for reason in CANDIDATE_REASONS:
            with self.subTest(reason=reason):
                self.valid(self.with_request(request(X1, T1, (C1,), (reason,))))

    def test_a_reason_for_the_other_type_is_rejected(self) -> None:
        for subject, reason in ((D1, "ambiguous_candidates"), (D1, "low_identity_confidence"), (C1, "missing_location"), (C1, "low_detection_confidence")):
            with self.subTest(subject=subject, reason=reason):
                issue = self.assert_only(self.with_request(request(X1, T1, (subject,), (reason,))), "A14", "review_requests", 2, "reasons[0]", "does not apply to")
                self.assertEqual(issue["value"], reason)

    def test_each_wrong_reason_is_reported(self) -> None:
        data = self.with_request(request(X1, T1, (D1,), ("missing_location", "ambiguous_candidates", "missing_identity_confidence")))
        self.assertEqual([item[3] for item in self.keys(data)], ["reasons[1]", "reasons[2]"])

    def test_mixed_subject_types_are_rejected(self) -> None:
        data = self.with_request(request(X1, T1, (C1, D1), ("no_confidence_policy",)))
        self.assert_only(data, "A14", "review_requests", 2, "subject_ids", "mix candidates and detections")

    def test_subjects_of_another_target_are_rejected(self) -> None:
        data = base()
        data["targets"].append(target(T2, "plate"))
        data["detections"].append(detection(D2, T2))
        data["operations"][0]["output_ids"] += [str(T2), str(D2)]
        data["review_requests"].append(request(X1, T1, (D1, D2), ("missing_location",)))
        data["operations"][0]["output_ids"].append(str(X1))
        issue = self.assert_only(data, "A14", "review_requests", 2, "subject_ids[1]", "belongs to target", str(T2))
        self.assertEqual(issue["value"], str(D2))

    def test_an_unknown_subject_is_rejected(self) -> None:
        self.assert_only(self.with_request(request(X1, T1, (D1, UNKNOWN), ("missing_location",))), "A14", "review_requests", 2, "subject_ids[1]", "does not name a record")

    def test_a_subject_that_is_not_a_candidate_or_detection_is_rejected(self) -> None:
        self.assert_only(self.with_request(request(X1, T1, (T1,), ("missing_location",))), "A14", "review_requests", 2, "subject_ids[0]", "targets[0]")

    def test_an_unknown_target_is_rejected_once(self) -> None:
        self.assert_only(self.with_request(request(X1, UNKNOWN, (D1,), ("missing_location",))), "A14", "review_requests", 2, "target_id", "does not name a target")

    def test_an_ambiguous_request_id_is_reported_by_a1_only(self) -> None:
        data = base()
        data["review_requests"].append(request(Q1, T1, (D1,), ("missing_location",)))
        self.assertEqual({item[0] for item in self.keys(data)}, {"A1"})


# --- A14: reviews -------------------------------------------------------


class A14DecisionTests(ResultCase):
    def test_a_valid_candidate_review_and_detection_review(self) -> None:
        self.valid(step(base(), O2, [review(R1, C1, "confirmed", Q1)]))
        self.valid(step(base(), O2, [review(R1, D1, "confirmed", QD)]))
        self.valid(step(base(), O2, [review(R1, D1, "rejected", QD)]))

    def test_the_subject_must_be_listed_by_the_cited_request(self) -> None:
        data = step(base(), O2, [review(R1, D1, "confirmed", Q1)])
        self.assert_only(data, "A14", "reviews", 0, "request_id", "review_requests[0] does not list subject")

    def test_the_request_must_be_a_review_request(self) -> None:
        data = step(base(), O2, [review(R1, D1, "confirmed", C2)])
        found = self.keys(data)
        self.assertIn(("A14", "reviews", 0, "request_id"), found)
        detail = next(item["detail"] for item in self.issues(data) if item["rule"] == "A14")
        self.assertIn("it must name a review request", detail)

    def test_an_unknown_request_is_rejected(self) -> None:
        data = step(base(), O2, [review(R1, D1, "confirmed", UNKNOWN)])
        self.assertIn(("A14", "reviews", 0, "request_id"), self.keys(data))

    def test_an_unknown_subject_is_rejected(self) -> None:
        data = step(base(), O2, [review(R1, UNKNOWN, "rejected")])
        found = self.keys(data)
        self.assertIn(("A14", "reviews", 0, "subject_id"), found)
        self.assertIn(("A10", "operations", 1, "input_ids[0]"), found)

    def test_the_subject_must_be_a_candidate_or_a_detection(self) -> None:
        data = step(base(), O2, [review(R1, Q1, "rejected")])
        self.assertIn(("A14", "reviews", 0, "subject_id"), self.keys(data))

    def test_confirming_a_machine_candidate_or_detection_is_accepted(self) -> None:
        self.valid(step(base(), O2, [review(R1, C1, "confirmed")]))
        self.valid(step(base(), O2, [review(R1, D1, "confirmed")]))

    def test_confirming_a_human_candidate_is_rejected(self) -> None:
        data = replaced_by_human()
        step(data, O3, [review(R2, H, "confirmed")])
        issue = self.assert_only(data, "A14", "reviews", 1, "decision", "cannot be confirmed", "review operation produced it")
        self.assertEqual(issue["value"], "confirmed")

    def test_confirming_an_unattributed_detection_is_rejected(self) -> None:
        data = base()
        data["detections"].append(detection(DL, T1))
        step(data, O2, [review(R1, DL, "confirmed")])
        self.assert_only(data, "A14", "reviews", 0, "decision", "no operation produced it")

    def test_rejecting_an_unattributed_detection_is_accepted(self) -> None:
        data = base()
        data["detections"].append(detection(DL, T1))
        self.valid(step(data, O2, [review(R1, DL, "rejected")]))

    def test_rejecting_a_human_candidate_is_accepted_and_keeps_it(self) -> None:
        data = replaced_by_human()
        result = self.valid(step(data, O3, [review(R2, H, "rejected")]))
        self.assertIn(H, [item.id for item in result.candidates])
        self.assertIn(C1, [item.id for item in result.candidates])

    def test_a_replacement_with_a_confirmed_decision_is_rejected(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed", replacement=H)], (H,), (human(H),))
        found = self.keys(data)
        self.assertIn(("A14", "reviews", 0, "replacement_id"), found)
        detail = next(item["detail"] for item in self.issues(data) if item["field"] == "replacement_id")
        self.assertIn("allowed only with a rejected decision", detail)

    def test_a_replacement_of_another_type_is_rejected(self) -> None:
        data = step(base(), O2, [review(R1, C1, replacement=D9)], (D9,), detections=(detection(D9, T1),))
        self.assert_only(data, "A14", "reviews", 0, "replacement_id", "not of the same record type")

    def test_a_replacement_for_another_target_is_rejected(self) -> None:
        data = base()
        data["targets"].append(target(T2, "plate"))
        data["operations"][0]["output_ids"].append(str(T2))
        step(data, O2, [review(R1, C1, replacement=H)], (H,), (human(H, target_id=T2),))
        self.assert_only(data, "A14", "reviews", 0, "replacement_id", "belongs to target", str(T2))

    def test_a_detection_replacement_on_other_media_is_rejected(self) -> None:
        data = base()
        data["media_inputs"].append(image(M2))
        step(data, O2, [review(R1, D1, replacement=D9)], (D9,), detections=(detection(D9, T1, M2),))
        self.assert_only(data, "A14", "reviews", 0, "replacement_id", "not on the subject's media")

    def test_a_detection_replacement_on_another_frame_is_rejected(self) -> None:
        data = base()
        data["media_inputs"].append({"kind": "video", "id": str(M2), "source": {"kind": "upload"}})
        data["detections"] = [
            {"id": str(D1), "target_id": str(T1), "media": {"input_id": str(M2), "frame_index": 3}}
        ]
        step(data, O2, [review(R1, D1, replacement=D9)], (D9,), detections=({"id": str(D9), "target_id": str(T1), "media": {"input_id": str(M2), "frame_index": 4}},))
        self.assert_only(data, "A14", "reviews", 0, "replacement_id", "frame 4", "frame 3")

    def test_a_record_cannot_replace_itself(self) -> None:
        data = step(base(), O2, [review(R1, C1, replacement=C1)])
        found = self.keys(data)
        self.assertIn(("A14", "reviews", 0, "replacement_id"), found)
        self.assertTrue(any("cannot replace itself" in item["detail"] for item in self.issues(data)))

    def test_a_replacement_keeps_the_original_record(self) -> None:
        result = self.valid(replaced_by_human())
        self.assertEqual([item.id for item in result.candidates], [C1, C2, H])
        self.assertEqual(result.reviews[0].replacement_id, H)


class A14HistoryTests(ResultCase):
    def test_a_replaced_subject_must_not_be_reviewed_later(self) -> None:
        data = replaced_by_human()
        step(data, O3, [review(R2, C1, "rejected")])
        issue = self.assert_only(data, "A14", "reviews", 1, "subject_id", "already replaced by reviews[0]")
        self.assertEqual(issue["value"], str(C1))

    def test_a_second_replacement_of_the_same_subject_is_rejected(self) -> None:
        data = replaced_by_human()
        step(data, O3, [review(R2, C1, replacement=H2)], (H2,), (human(H2, "M8 bolt"),))
        self.assertIn(("A14", "reviews", 1, "subject_id"), self.keys(data))

    def test_earlier_reviews_without_a_replacement_remain_valid(self) -> None:
        data = step(base(), O2, [review(R1, C1, "rejected")])
        replaced_by_human(data, op_id=O3, review_id=R2)
        self.valid(data)

    def test_a_confirmation_before_a_replacement_remains_valid(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed", Q1)])
        replaced_by_human(data, op_id=O3, review_id=R2)
        self.valid(data)

    def test_repeated_rejection_without_a_replacement_is_valid(self) -> None:
        data = step(base(), O2, [review(R1, C1, "rejected")])
        step(data, O3, [review(R2, C1, "rejected")])
        step(data, O4, [review(R3, C1, "rejected")])
        self.assertEqual(len(self.valid(data).reviews), 3)

    def test_a_request_and_subject_pair_is_answered_at_most_once(self) -> None:
        data = step(base(), O2, [review(R1, C1, "rejected", Q1)])
        step(data, O3, [review(R2, C1, "rejected", Q1)])
        self.assert_only(data, "A14", "reviews", 1, "request_id", "already answered by reviews[0]")

    def test_a_later_review_without_the_request_is_allowed(self) -> None:
        data = step(base(), O2, [review(R1, C1, "rejected", Q1)])
        step(data, O3, [review(R2, C1, "rejected")])
        self.valid(data)

    def test_an_ambiguity_request_confirms_at_most_one_candidate(self) -> None:
        # C1 is confirmed and later rejected, so only C2 is selected; the
        # ambiguity rule still forbids a second confirmation in Q1.
        data = step(base(), O2, [review(R1, C1, "confirmed", Q1)])
        step(data, O3, [review(R2, C1, "rejected")])
        step(data, O4, [review(R3, C2, "confirmed", Q1)])
        issue = self.assert_only(data, "A14", "reviews", 2, "decision", "already confirmed one")
        self.assertIn("reviews[0]", issue["detail"])

    def test_confirming_both_candidates_of_an_ambiguity_request_breaks_two_rules(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed", Q1), review(R2, C2, "confirmed", Q1)])
        self.assertEqual(
            self.keys(data),
            [("A14", "candidates", 1, "target_id"), ("A14", "reviews", 1, "decision")],
        )

    def test_rejecting_all_candidates_of_an_ambiguity_request_is_allowed(self) -> None:
        self.valid(step(base(), O2, [review(R1, C1, "rejected", Q1), review(R2, C2, "rejected", Q1)]))

    def test_the_one_confirmation_rule_applies_only_to_ambiguity_requests(self) -> None:
        # The same sequence as the ambiguity test above, but the request asks
        # only about low confidence, so confirming C1 and later C2 is allowed.
        data = base()
        data["review_requests"][0]["reasons"] = ["low_identity_confidence"]
        step(data, O2, [review(R1, C1, "confirmed", Q1)])
        step(data, O3, [review(R2, C1, "rejected")])
        step(data, O4, [review(R3, C2, "confirmed", Q1)])
        self.assertEqual(effective_identity(self.valid(data), T1).candidate_id, C2)


class A14SelectionTests(ResultCase):
    def test_one_selected_candidate_is_accepted(self) -> None:
        self.valid(step(base(), O2, [review(R1, C1, "confirmed")]))
        self.valid(replaced_by_human())

    def test_two_confirmed_machine_candidates_for_one_target_are_rejected(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed"), review(R2, C2, "confirmed")])
        issue = self.assert_only(data, "A14", "candidates", 1, "target_id", "already has a selected candidate, candidates[0]")
        self.assertEqual(issue["value"], str(T1))

    def test_two_human_candidates_for_one_target_are_rejected(self) -> None:
        data = replaced_by_human()
        replaced_by_human(data, subject=C2, new=H2, op_id=O3, review_id=R2)
        data["candidates"][-1]["label"] = "M8 bolt"
        self.assert_only(data, "A14", "candidates", 3, "target_id", "already has a selected candidate, candidates[2]")

    def test_a_human_and_a_confirmed_machine_candidate_conflict(self) -> None:
        data = replaced_by_human()
        step(data, O3, [review(R2, C2, "confirmed")])
        self.assert_only(data, "A14", "candidates", 2, "target_id", "candidates[1]")

    def test_a_rejected_human_candidate_is_not_selected(self) -> None:
        data = replaced_by_human()
        step(data, O3, [review(R2, H, "rejected")])
        step(data, O4, [review(R3, C2, "confirmed")])
        self.valid(data)

    def test_the_latest_review_follows_collection_order_not_timestamps(self) -> None:
        # R1 confirms C1 and is stamped later; R2 rejects C1 and is stamped
        # earlier, but comes later in the collection. R2 is the latest review,
        # so C1 is not selected and confirming C2 is allowed.
        data = step(base(), O2, [review(R1, C1, "confirmed", reviewed_at="2030-01-01T00:00:00Z")])
        step(data, O3, [review(R2, C1, "rejected", reviewed_at="2020-01-01T00:00:00Z")])
        step(data, O4, [review(R3, C2, "confirmed")])
        result = self.valid(data)
        self.assertEqual(effective_identity(result, T1).candidate_id, C2)

    def test_reversed_collection_order_changes_the_latest_review(self) -> None:
        # The same three reviews, but the rejection of C1 comes first. Now the
        # confirmation of C1 is its latest review, so C1 and C2 are both selected.
        data = step(base(), O2, [review(R2, C1, "rejected", reviewed_at="2020-01-01T00:00:00Z")])
        step(data, O3, [review(R1, C1, "confirmed", reviewed_at="2030-01-01T00:00:00Z")])
        step(data, O4, [review(R3, C2, "confirmed")])
        self.assert_only(data, "A14", "candidates", 1, "target_id", "already has a selected candidate")

    def test_selection_is_per_target(self) -> None:
        data = base()
        data["targets"].append(target(T2, "plate"))
        data["detections"].append(detection(D2, T2))
        data["candidates"].append(candidate(X1, T2, "plate", 1, (D2,)))
        data["operations"][0]["output_ids"] += [str(T2), str(D2), str(X1)]
        step(data, O2, [review(R1, C1, "confirmed"), review(R2, X1, "confirmed")])
        self.valid(data)


# --- effective identity --------------------------------------------------


class EffectiveIdentityModelTests(unittest.TestCase):
    def test_fields(self) -> None:
        self.assertEqual(
            list(EffectiveIdentity.model_fields),
            ["target_id", "status", "candidate_id", "label", "alternatives", "pending_request_ids"],
        )

    def test_unresolved_has_no_candidate_or_label(self) -> None:
        item = EffectiveIdentity(target_id=T1, status="unresolved")
        self.assertEqual((item.candidate_id, item.label, item.alternatives, item.pending_request_ids), (None, None, (), ()))
        for data in ({"candidate_id": C1}, {"label": "x"}):
            with self.subTest(data=data):
                with self.assertRaises(PydanticValidationError):
                    EffectiveIdentity(target_id=T1, status="unresolved", **data)

    def test_a_resolved_status_needs_a_candidate_and_a_label(self) -> None:
        for status in ("human_provided", "machine_confirmed", "machine_unconfirmed"):
            for data in ({}, {"candidate_id": C1}, {"label": "x"}):
                with self.subTest(status=status, data=data):
                    with self.assertRaises(PydanticValidationError):
                        EffectiveIdentity(target_id=T1, status=status, **data)

    def test_alternatives_are_consistent(self) -> None:
        alternative = Candidate(id=C2, target_id=T1, label="washer", rank=2, evidence_ids=(D1,))
        EffectiveIdentity(target_id=T1, status="machine_unconfirmed", candidate_id=C1, label="bracket", alternatives=(alternative,))
        for alternatives in (
            (alternative, alternative),
            (Candidate(id=C1, target_id=T1, label="bracket", rank=1),),
            (Candidate(id=C2, target_id=T2, label="x", rank=1),),
        ):
            with self.subTest(alternatives=alternatives):
                with self.assertRaises(PydanticValidationError):
                    EffectiveIdentity(target_id=T1, status="machine_unconfirmed", candidate_id=C1, label="bracket", alternatives=alternatives)
        with self.assertRaises(PydanticValidationError):
            EffectiveIdentity(target_id=T1, status="unresolved", pending_request_ids=(Q1, Q1))

    def test_is_frozen_and_round_trips(self) -> None:
        item = EffectiveIdentity(
            target_id=T1,
            status="machine_unconfirmed",
            candidate_id=C1,
            label="bracket",
            alternatives=(Candidate(id=C2, target_id=T1, label="washer", rank=2, evidence_ids=(D1,)),),
            pending_request_ids=(Q1,),
        )
        self.assertIsInstance(item, ContractModel)
        with self.assertRaises(PydanticValidationError):
            item.status = IdentityStatus.UNRESOLVED  # type: ignore[misc]
        self.assertEqual(EffectiveIdentity.model_validate_json(item.model_dump_json()), item)
        self.assertIsInstance(item.alternatives, tuple)
        self.assertIsInstance(item.pending_request_ids, tuple)


class EffectiveIdentityTests(ResultCase):
    def identity(self, data: dict[str, Any], target_id: UUID = T1) -> EffectiveIdentity:
        return effective_identity(self.valid(data), target_id)

    def assert_identity(self, found: EffectiveIdentity, status: IdentityStatus, candidate_id: UUID | None, alternatives: tuple[UUID, ...]) -> None:
        self.assertIs(found.status, status)
        self.assertEqual(found.candidate_id, candidate_id)
        self.assertEqual(tuple(item.id for item in found.alternatives), alternatives)

    def test_no_reviews_is_machine_unconfirmed_with_the_rank_one_candidate(self) -> None:
        found = self.identity(base())
        self.assert_identity(found, IdentityStatus.MACHINE_UNCONFIRMED, C1, (C2,))
        self.assertEqual(found.label, "bracket")
        self.assertEqual(found.pending_request_ids, (Q1, QD))

    def test_a_confirmed_candidate_is_machine_confirmed(self) -> None:
        found = self.identity(step(base(), O2, [review(R1, C1, "confirmed", Q1)]))
        self.assert_identity(found, IdentityStatus.MACHINE_CONFIRMED, C1, (C2,))

    def test_confirming_the_rank_two_candidate_chooses_it(self) -> None:
        found = self.identity(step(base(), O2, [review(R1, C2, "confirmed", Q1)]))
        self.assert_identity(found, IdentityStatus.MACHINE_CONFIRMED, C2, (C1,))
        self.assertEqual(found.label, "washer")

    def test_rank_one_rejected_leaves_rank_two(self) -> None:
        found = self.identity(step(base(), O2, [review(R1, C1, "rejected", Q1)]))
        self.assert_identity(found, IdentityStatus.MACHINE_UNCONFIRMED, C2, ())

    def test_all_machine_candidates_rejected_is_unresolved(self) -> None:
        data = step(base(), O2, [review(R1, C1, "rejected", Q1), review(R2, C2, "rejected", Q1)])
        found = self.identity(data)
        self.assert_identity(found, IdentityStatus.UNRESOLVED, None, ())
        self.assertIsNone(found.label)

    def test_unresolved_never_falls_back_to_the_target_label(self) -> None:
        data = step(base(), O2, [review(R1, C1, "rejected"), review(R2, C2, "rejected")])
        result = self.valid(data)
        found = effective_identity(result, T1)
        self.assertIsNone(found.label)
        self.assertEqual(result.targets[0].label, "bracket")

    def test_a_human_replacement_is_human_provided(self) -> None:
        found = self.identity(replaced_by_human())
        self.assert_identity(found, IdentityStatus.HUMAN_PROVIDED, H, (C2,))
        self.assertEqual(found.label, "M6 bolt")

    def test_a_human_candidate_rejected_without_replacement(self) -> None:
        data = replaced_by_human()
        step(data, O3, [review(R2, H, "rejected")])
        self.assert_identity(self.identity(data), IdentityStatus.MACHINE_UNCONFIRMED, C2, ())
        step(data, O4, [review(R3, C2, "rejected")])
        self.assert_identity(self.identity(data), IdentityStatus.UNRESOLVED, None, ())

    def test_a_human_candidate_rejected_with_another_human_replacement(self) -> None:
        data = replaced_by_human()
        step(data, O3, [review(R2, H, replacement=H2)], (H2,), (human(H2, "M8 bolt"),))
        found = self.identity(data)
        self.assert_identity(found, IdentityStatus.HUMAN_PROVIDED, H2, (C2,))
        self.assertEqual(found.label, "M8 bolt")
        self.assertEqual([item.id for item in self.valid(data).candidates], [C1, C2, H, H2])

    def test_confirmed_then_rejected_with_a_human_replacement(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed", Q1)])
        replaced_by_human(data, op_id=O3, review_id=R2)
        self.assert_identity(self.identity(data), IdentityStatus.HUMAN_PROVIDED, H, (C2,))

    def test_an_unresolved_identity_can_be_supplied_by_rejecting_again_with_a_replacement(self) -> None:
        data = step(base(), O2, [review(R1, C1, "rejected"), review(R2, C2, "rejected")])
        self.assertIs(self.identity(data).status, IdentityStatus.UNRESOLVED)
        replaced_by_human(data, op_id=O3, review_id=R3)
        self.assert_identity(self.identity(data), IdentityStatus.HUMAN_PROVIDED, H, ())

    def test_human_provided_takes_precedence_over_a_confirmed_machine_candidate(self) -> None:
        # Invalid data (A14 forbids two selections), built without validation,
        # to pin the precedence order of effective_identity itself.
        valid = self.valid(replaced_by_human())
        extra = Review(id=R5, subject_id=C2, decision="confirmed", reviewer="u")
        broken = valid.model_copy(update={"reviews": valid.reviews + (extra,)})
        self.assertIs(effective_identity(broken, T1).status, IdentityStatus.HUMAN_PROVIDED)

    def test_alternatives_are_in_rank_order_and_never_rejected(self) -> None:
        data = base()
        data["candidates"].append(candidate(X1, T1, "rivet", 3, (D1,)))
        data["operations"][0]["output_ids"].append(str(X1))
        found = self.identity(data)
        self.assert_identity(found, IdentityStatus.MACHINE_UNCONFIRMED, C1, (C2, X1))
        found = self.identity(step(copy.deepcopy(data), O2, [review(R1, C2, "rejected")]))
        self.assert_identity(found, IdentityStatus.MACHINE_UNCONFIRMED, C1, (X1,))
        found = self.identity(step(copy.deepcopy(data), O2, [review(R1, X1, "confirmed")]))
        self.assert_identity(found, IdentityStatus.MACHINE_CONFIRMED, X1, (C1, C2))

    def test_equal_ranks_from_different_operations_keep_collection_order(self) -> None:
        # A valid result cannot hold this: all machine candidates of a target
        # come from the one detection operation that produced the target, and
        # their ranks are unique (A13). The data is built without validation to
        # pin how effective_identity orders equal ranks.
        from shapein3d.contracts import Operation

        valid = self.valid(base())
        other = Candidate(id=X1, target_id=T1, label="bracket", rank=1, evidence_ids=(D1,))
        second = Operation(**detect_op(M1, (X1,), O5))
        after = valid.model_copy(update={"candidates": valid.candidates + (other,), "operations": valid.operations + (second,)})
        self.assert_identity(effective_identity(after, T1), IdentityStatus.MACHINE_UNCONFIRMED, C1, (X1, C2))
        before = valid.model_copy(update={"candidates": (other,) + valid.candidates, "operations": valid.operations + (second,)})
        self.assert_identity(effective_identity(before, T1), IdentityStatus.MACHINE_UNCONFIRMED, X1, (C1, C2))

    def test_a_candidate_without_a_producer_is_ignored(self) -> None:
        valid = self.valid(base())
        orphan = Candidate(id=X1, target_id=T1, label="bracket", rank=1, evidence_ids=(D1,))
        broken = valid.model_copy(update={"candidates": (orphan,) + valid.candidates})
        found = effective_identity(broken, T1)
        self.assertEqual(found.candidate_id, C1)
        self.assertNotIn(X1, [item.id for item in found.alternatives])

    def test_pending_requests_are_resolved_only_by_reviews_citing_them(self) -> None:
        data = step(base(), O2, [review(R1, C1, "rejected", Q1)])
        self.assertEqual(self.identity(data).pending_request_ids, (Q1, QD))
        step(data, O3, [review(R2, C2, "rejected")])  # no request: resolves nothing
        self.assertEqual(self.identity(data).pending_request_ids, (Q1, QD))
        step(data, O4, [review(R3, D1, "confirmed", QD)])
        self.assertEqual(self.identity(data).pending_request_ids, (Q1,))

    def test_a_request_is_resolved_when_every_subject_cites_it(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed", Q1), review(R2, C2, "rejected", Q1), review(R3, D1, "confirmed", QD)])
        self.assertEqual(self.identity(data).pending_request_ids, ())

    def test_pending_requests_belong_to_the_target(self) -> None:
        data = base()
        data["targets"].append(target(T2, "plate"))
        data["detections"].append(detection(D2, T2))
        data["review_requests"].append(request(X1, T2, (D2,), ("missing_location",)))
        data["operations"][0]["output_ids"] += [str(T2), str(D2), str(X1)]
        result = self.valid(data)
        self.assertEqual(effective_identity(result, T1).pending_request_ids, (Q1, QD))
        self.assertEqual(effective_identity(result, T2).pending_request_ids, (X1,))
        self.assertIs(effective_identity(result, T2).status, IdentityStatus.UNRESOLVED)

    def test_an_unknown_target_is_unresolved(self) -> None:
        found = effective_identity(self.valid(base()), UNKNOWN)
        self.assert_identity(found, IdentityStatus.UNRESOLVED, None, ())
        self.assertEqual(found.pending_request_ids, ())

    def test_a_legacy_result_is_unresolved(self) -> None:
        legacy = self.valid({"schema_version": 1, "targets": [target(T1, "bracket")]})
        self.assertIs(effective_identity(legacy, T1).status, IdentityStatus.UNRESOLVED)

    def test_the_output_is_deterministic(self) -> None:
        result = self.valid(replaced_by_human())
        runs = {effective_identity(result, T1).model_dump_json() for _ in range(5)}
        self.assertEqual(len(runs), 1)

    def test_arguments_are_checked(self) -> None:
        result = self.valid(base())
        with self.assertRaises(TypeError):
            effective_identity(base(), T1)  # type: ignore[arg-type]
        with self.assertRaises(TypeError) as ctx:
            effective_identity(result, str(T1))  # type: ignore[arg-type]
        self.assertIn("target_id", str(ctx.exception))

    def test_the_result_is_not_changed(self) -> None:
        result = self.valid(replaced_by_human())
        before = result.model_dump_json()
        candidates = result.candidates
        effective_identity(result, T1)
        effective_identity(result, UNKNOWN)
        self.assertEqual(result.model_dump_json(), before)
        self.assertIs(result.candidates, candidates)

    def test_identity_and_reviews_never_touch_measurements(self) -> None:
        data = replaced_by_human()
        data["measurement_set"] = {
            "measurements": [
                {
                    "target_id": str(T1),
                    "dimension": "height",
                    "value": 30.0,
                    "unit": "cm",
                    "status": "estimated",
                    "provenance": {"method": "single_view_estimate", "media": {"input_id": str(M1)}},
                }
            ]
        }
        result = self.valid(data)
        before = result.measurement_set.model_dump_json()
        found = effective_identity(result, T1)
        self.assertIs(found.status, IdentityStatus.HUMAN_PROVIDED)
        self.assertEqual(result.measurement_set.model_dump_json(), before)
        self.assertEqual(len(result.measurement_set.measurements), 1)
        self.assertEqual(result.measurement_set.measurements[0].status.value, "estimated")
        self.assertEqual(result.targets[0].label, "bracket")


# --- provenance of the new records -----------------------------------------


class ReviewProvenanceTests(ResultCase):
    def test_producers_origins_and_sources_of_reviews_and_requests(self) -> None:
        result = self.valid(replaced_by_human())
        self.assertIs(producing_operation(result, Q1), result.operations[0])
        self.assertIs(producing_operation(result, R1), result.operations[1])
        self.assertIs(record_origin(result, QD), RecordOrigin.MACHINE)
        self.assertIs(record_origin(result, R1), RecordOrigin.HUMAN)
        self.assertIs(record_origin(result, H), RecordOrigin.HUMAN)
        for record_id in (Q1, QD, R1, H, C1):
            with self.subTest(record_id=record_id):
                self.assertEqual(trace_sources(result, record_id), (M1,))

    def test_a_review_traces_through_its_subject_and_request(self) -> None:
        data = base()
        data["media_inputs"].append(image(M2))
        data["targets"].append(target(T2, "plate"))
        data["detections"].append(detection(D2, T2, M2))
        data["operations"].append(detect_op(M2, (T2, D2), O5))
        step(data, O2, [review(R1, D2, "confirmed"), review(R2, C1, "confirmed", Q1)])
        result = self.valid(data)
        self.assertEqual(trace_sources(result, R1), (M1, M2))  # the operation reads D2 and C1 and Q1

    def test_a_long_chain_of_replacements_is_validated_without_recursion(self) -> None:
        length = 2500
        self.assertGreater(length, sys.getrecursionlimit())
        data = base()
        previous = D1
        for number in range(length):
            new = uid(10_000 + number)
            step(data, uid(20_000 + number), [review(uid(30_000 + number), previous, replacement=new)], (new,), detections=(detection(new, T1),))
            previous = new
        result = self.valid(data)
        self.assertEqual(trace_sources(result, previous), (M1,))
        self.assertIs(record_origin(result, previous), RecordOrigin.HUMAN)


# --- compatibility and exports ---------------------------------------------


class CompatibilityTests(unittest.TestCase):
    def test_new_collections_default_to_empty_tuples(self) -> None:
        result = AnalysisResult(schema_version=1)
        self.assertEqual((result.review_requests, result.reviews), ((), ()))
        self.assertIsInstance(result.review_requests, tuple)
        self.assertIsInstance(result.reviews, tuple)

    def test_the_fields_are_appended_in_a_stable_order(self) -> None:
        self.assertEqual(list(AnalysisResult.model_fields)[-4:], ["operations", "candidates", "review_requests", "reviews"])

    def test_the_schema_version_is_still_one(self) -> None:
        self.assertEqual(AnalysisResult(**base()).schema_version, 1)

    def test_json_round_trip_with_reviews(self) -> None:
        result = AnalysisResult(**step(replaced_by_human(), O3, [review(R2, C2, "rejected", Q1, reviewed_at=START)]))
        self.assertEqual(AnalysisResult.model_validate_json(result.model_dump_json()), result)
        self.assertEqual(AnalysisResult.model_validate(result.model_dump(mode="json")), result)

    def test_exclude_defaults_omits_empty_review_collections(self) -> None:
        dumped = json.loads(AnalysisResult(schema_version=1).model_dump_json(exclude_defaults=True))
        self.assertNotIn("review_requests", dumped)
        self.assertNotIn("reviews", dumped)

    def test_a_changed_copy_is_checked_again(self) -> None:
        result = AnalysisResult(**replaced_by_human())
        bad = result.model_copy(update={"reviews": result.reviews + (Review(subject_id=C1, decision="rejected", reviewer="u"),)})
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult.model_validate(bad)
        self.assertTrue({item["rule"] for item in integrity_issues(ctx.exception)} >= {"A11", "A14"})

    def test_ids_of_new_records_share_the_global_id_space(self) -> None:
        data = step(base(), O2, [review(R1, C1, "confirmed")])
        data["reviews"][0]["id"] = str(Q1)
        data["operations"][1]["output_ids"] = [str(Q1)]
        self.assertIn("A1", {item["rule"] for item in self._issues(data)})

    def _issues(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**data)
        return integrity_issues(ctx.exception)


class PublicExportTests(unittest.TestCase):
    NEW = {"Review", "ReviewRequest", "ReviewReason", "ReviewDecision", "IdentityStatus", "EffectiveIdentity", "effective_identity"}

    def test_the_new_names_are_exported_from_their_defining_modules(self) -> None:
        expected = {
            "Review": reviews_module.Review,
            "ReviewRequest": reviews_module.ReviewRequest,
            "ReviewReason": units_module.ReviewReason,
            "ReviewDecision": units_module.ReviewDecision,
            "IdentityStatus": units_module.IdentityStatus,
            "EffectiveIdentity": provenance_module.EffectiveIdentity,
            "effective_identity": provenance_module.effective_identity,
        }
        for name, obj in expected.items():
            with self.subTest(name=name):
                self.assertIn(name, contracts.__all__)
                self.assertIs(getattr(contracts, name), obj)

    def test_all_is_sorted_and_unique_and_the_root_is_unchanged(self) -> None:
        self.assertEqual(contracts.__all__, sorted(contracts.__all__))
        self.assertEqual(len(contracts.__all__), len(set(contracts.__all__)))
        for name in self.NEW:
            self.assertFalse(hasattr(shapein3d, name))

    def test_private_helpers_are_not_exposed(self) -> None:
        for name in ("_review_issues", "_selection_issues", "_REASONS_BY_SUBJECT", "_REVIEW_SUBJECT_COLLECTIONS", "_require_arguments"):
            self.assertFalse(hasattr(contracts, name))
            self.assertNotIn(name, contracts.__all__)

    def test_the_reviews_module_loads_no_other_sdk_package_or_heavy_library(self) -> None:
        script = (
            "import sys\n"
            "import shapein3d.contracts.reviews\n"
            "import shapein3d.contracts.provenance\n"
            "banned = ('shapein3d.core', 'shapein3d.ingestion', 'shapein3d.intelligence',\n"
            "          'shapein3d.providers', 'shapein3d.checkpoints', 'shapein3d.workflows')\n"
            "heavy = {'PIL', 'numpy', 'cv2', 'fastapi', 'starlette', 'requests', 'httpx', 'aiohttp', 'urllib3'}\n"
            "loaded = sorted(m for m in sys.modules if m.startswith(banned) or m.split('.')[0] in heavy)\n"
            "assert not loaded, loaded\n"
        )
        result = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_each_new_module_can_be_imported_first(self) -> None:
        for module in ("shapein3d.contracts.reviews", "shapein3d.contracts.provenance", "shapein3d.contracts.analysis"):
            with self.subTest(module=module):
                result = subprocess.run(
                    [sys.executable, "-B", "-c", f"import {module}\nimport shapein3d.contracts\n"],
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
