"""Tests for normalize_detection_response: coordinates, confidence policy and provenance."""

import ast
import math
import unittest
import uuid
from pathlib import Path
from typing import Any

from pydantic import ValidationError

import shapein3d
import shapein3d.intelligence.normalization as normalization_module
from shapein3d.contracts import (
    AnalysisResult,
    AnalysisTask,
    ConfidencePolicy,
    ConfidenceRule,
    ImageInput,
    ImageRendition,
    OperationKind,
    ProducerInfo,
    ReviewReason,
    compute_task_sha256,
)
from shapein3d.intelligence import NormalizedDetections, normalize_detection_response
from shapein3d.providers import (
    DetectionResponse,
    ProviderBox,
    ProviderCallError,
    ProviderDetection,
    ProviderErrorCode,
    ProviderLabel,
)

R = ReviewReason
WORKFLOW = {"workflow_name": "detection", "workflow_version": 1}
MODEL = ProducerInfo(name="vision-1", version="2")


def make_media(width: int | None = 200, height: int | None = 100) -> ImageInput:
    data: dict[str, Any] = {
        "kind": "image",
        "id": uuid.uuid4(),
        "source": {"kind": "upload"},
        "media_type": "image/png",
    }
    if width is not None and height is not None:
        data["image_size"] = {"width_px": width, "height_px": height}
    return ImageInput(**data)


def make_rendition(media: ImageInput, width: int = 200, height: int = 100) -> ImageRendition:
    return ImageRendition(
        media_id=media.id,
        sha256="ab" * 32,
        size={"width_px": width, "height_px": height},
        exif_orientation=1,
        alpha_composited=False,
        policy="oriented-png-rgb-white-v1",
    )


def box(x0: float = 0.1, y0: float = 0.2, x1: float = 0.5, y1: float = 0.8) -> ProviderBox:
    return ProviderBox(x_min=x0, y_min=y0, x_max=x1, y_max=y1)


def detection(
    labels: tuple[tuple[str, float | None], ...] = (("bolt", 0.9),),
    confidence: float | None = 0.9,
    with_box: bool = True,
) -> ProviderDetection:
    return ProviderDetection(
        box=box() if with_box else None,
        confidence=confidence,
        labels=tuple(ProviderLabel(label=name, confidence=score) for name, score in labels),
    )


def response(*detections: ProviderDetection, provider: str = "acme", model: ProducerInfo = MODEL) -> DetectionResponse:
    return DetectionResponse(provider=provider, model=model, detections=detections)


def rule(
    provider: str = "acme",
    model_name: str = "vision-1",
    model_version: str | None = "2",
    detection: float = 0.5,
    identity: float = 0.5,
    margin: float = 0.1,
) -> ConfidenceRule:
    return ConfidenceRule(
        provider=provider,
        model_name=model_name,
        model_version=model_version,
        min_detection_confidence=detection,
        min_identity_confidence=identity,
        ambiguity_margin=margin,
    )


def make_task(**changes: Any) -> AnalysisTask:
    data: dict[str, Any] = {"instructions": "Find the bolts.", "label_vocabulary": None, "max_detections": 100}
    data.update(changes)
    return AnalysisTask(**data)


TASK = make_task()


class Base(unittest.TestCase):
    def run_it(
        self,
        provider_response: DetectionResponse,
        *rules: ConfidenceRule,
        task: AnalysisTask = TASK,
        media: ImageInput | None = None,
        rendition: ImageRendition | None = None,
    ) -> NormalizedDetections:
        media = media or make_media()
        rendition = rendition or make_rendition(media)
        policy = ConfidencePolicy(rules=rules)
        return normalize_detection_response(provider_response, task, policy, media, rendition, **WORKFLOW)

    def assemble(self, media: ImageInput, result: NormalizedDetections) -> AnalysisResult:
        return AnalysisResult(
            schema_version=1,
            media_inputs=(media,),
            targets=result.targets,
            detections=result.detections,
            candidates=result.candidates,
            review_requests=result.review_requests,
            operations=(result.operation,),
        )

    def assert_rejected(self, call: Any) -> ProviderCallError:
        with self.assertRaises(ProviderCallError) as context:
            call()
        error = context.exception
        self.assertIs(error.code, ProviderErrorCode.INVALID_PROVIDER_RESPONSE)
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)
        return error

    def reasons(self, result: NormalizedDetections) -> list[tuple[str, tuple[ReviewReason, ...]]]:
        detection_ids = {item.id for item in result.detections}
        found = []
        for request in result.review_requests:
            kind = "detection" if set(request.subject_ids) <= detection_ids else "identity"
            found.append((kind, request.reasons))
        return found


class CoordinateTests(Base):
    def test_box_is_scaled_by_the_rendition_size(self) -> None:
        media = make_media()
        result = self.run_it(response(detection()), media=media, rendition=make_rendition(media, 200, 100))
        sdk_box = result.detections[0].box
        assert sdk_box is not None
        self.assertEqual(
            (sdk_box.x_min, sdk_box.y_min, sdk_box.x_max, sdk_box.y_max),
            (0.1 * 200, 0.2 * 100, 0.5 * 200, 0.8 * 100),
        )

    def test_values_are_not_rounded(self) -> None:
        media = make_media(333, 77)
        result = self.run_it(
            response(detection()), media=media, rendition=make_rendition(media, 333, 77)
        )
        sdk_box = result.detections[0].box
        assert sdk_box is not None
        self.assertEqual(sdk_box.x_min, 0.1 * 333)
        self.assertEqual(sdk_box.y_max, 0.8 * 77)

    def test_the_whole_image_box(self) -> None:
        media = make_media(640, 480)
        item = ProviderDetection(
            box=ProviderBox(x_min=0.0, y_min=0.0, x_max=1.0, y_max=1.0),
            confidence=0.9,
            labels=(ProviderLabel(label="bolt", confidence=0.9),),
        )
        result = self.run_it(response(item), media=media, rendition=make_rendition(media, 640, 480))
        sdk_box = result.detections[0].box
        assert sdk_box is not None
        self.assertEqual((sdk_box.x_min, sdk_box.y_min, sdk_box.x_max, sdk_box.y_max), (0.0, 0.0, 640.0, 480.0))

    def test_rendition_size_not_media_size_is_used(self) -> None:
        # Oriented rendition 100x200 for media that reports 100x200 as well.
        media = make_media(100, 200)
        result = self.run_it(response(detection()), media=media, rendition=make_rendition(media, 100, 200))
        sdk_box = result.detections[0].box
        assert sdk_box is not None
        self.assertEqual(sdk_box.x_max, 0.5 * 100)
        self.assertEqual(sdk_box.y_max, 0.8 * 200)

    def test_a_box_larger_than_the_media_size_is_caught_by_the_result(self) -> None:
        media = make_media(200, 100)
        result = self.run_it(response(detection()), media=media, rendition=make_rendition(media, 400, 100))
        with self.assertRaises(ValidationError):
            self.assemble(media, result)

    def test_missing_box_stays_missing(self) -> None:
        result = self.run_it(response(detection(with_box=False)), rule())
        self.assertIsNone(result.detections[0].box)

    def test_out_of_range_and_empty_boxes_reject_the_whole_response(self) -> None:
        good = detection()
        bad_boxes = (
            (1.5, 0.2, 0.5, 0.8),
            (-0.1, 0.2, 0.5, 0.8),
            (0.1, 0.2, 0.5, 1.0000001),
            (0.5, 0.2, 0.5, 0.8),
            (0.6, 0.2, 0.5, 0.8),
            (0.1, 0.8, 0.5, 0.2),
            (0.1, 0.2, 0.5, 0.2),
            (math.nan, 0.2, 0.5, 0.8),
            (0.1, 0.2, math.inf, 0.8),
        )
        for values in bad_boxes:
            with self.subTest(values=values):
                bad = ProviderDetection.model_construct(
                    box=ProviderBox.model_construct(
                        x_min=values[0], y_min=values[1], x_max=values[2], y_max=values[3]
                    ),
                    confidence=0.9,
                    labels=good.labels,
                )
                bad_response = DetectionResponse.model_construct(
                    provider="acme", model=MODEL, detections=(good, bad)
                )
                self.assert_rejected(lambda r=bad_response: self.run_it(r, rule()))

    def test_a_box_that_collapses_after_scaling_is_rejected(self) -> None:
        x0 = 0.1
        x1 = math.nextafter(x0, 1.0)
        width = next((w for w in range(1, 2000) if x0 * w == x1 * w), None)
        self.assertIsNotNone(width, "no width collapses the box; adjust the search")
        assert width is not None
        media = make_media(width, 100)
        item = ProviderDetection(
            box=ProviderBox(x_min=x0, y_min=0.2, x_max=x1, y_max=0.8),
            confidence=0.9,
            labels=(ProviderLabel(label="bolt", confidence=0.9),),
        )
        self.assert_rejected(
            lambda: self.run_it(response(item), media=media, rendition=make_rendition(media, width, 100))
        )


class ResponseValidationTests(Base):
    def test_zero_detections_is_valid(self) -> None:
        media = make_media()
        result = self.run_it(response(), rule(), media=media)
        self.assertEqual((result.targets, result.detections, result.candidates, result.review_requests), ((), (), (), ()))
        self.assertEqual(result.operation.output_ids, ())
        self.assertEqual(result.operation.input_ids, (media.id,))
        self.assertEqual(self.assemble(media, result).operations, (result.operation,))

    def test_zero_detections_without_a_rule_is_valid(self) -> None:
        media = make_media()
        result = self.run_it(response(), media=media)
        self.assertIsNone(result.operation.confidence_rule)
        self.assemble(media, result)

    def test_invalid_scores_reject_the_whole_response(self) -> None:
        good = detection()
        labels = (ProviderLabel(label="bolt", confidence=0.9),)
        for score in (True, False, math.nan, math.inf, -math.inf, 1.5, -0.1, "0.5"):
            for where in ("detection", "label"):
                with self.subTest(score=score, where=where):
                    if where == "detection":
                        bad = ProviderDetection.model_construct(box=None, confidence=score, labels=labels)
                    else:
                        bad = ProviderDetection.model_construct(
                            box=None,
                            confidence=0.9,
                            labels=(ProviderLabel.model_construct(label="bolt", confidence=score),),
                        )
                    bad_response = DetectionResponse.model_construct(
                        provider="acme", model=MODEL, detections=(good, bad)
                    )
                    self.assert_rejected(lambda r=bad_response: self.run_it(r, rule()))

    def test_error_is_fixed_and_has_no_payload(self) -> None:
        bad = ProviderDetection.model_construct(box=None, confidence=7.0, labels=())
        bad_response = DetectionResponse.model_construct(provider="acme", model=MODEL, detections=(bad,))
        error = self.assert_rejected(lambda: self.run_it(bad_response, rule()))
        self.assertEqual(str(error), "The provider returned a response that is not valid.")
        self.assertNotIn("7.0", str(error))

    def test_empty_labels_and_blank_provider_are_rejected(self) -> None:
        bad = ProviderDetection.model_construct(box=None, confidence=0.5, labels=())
        self.assert_rejected(
            lambda: self.run_it(DetectionResponse.model_construct(provider="acme", model=MODEL, detections=(bad,)))
        )
        blank = DetectionResponse.model_construct(provider="  ", model=MODEL, detections=())
        self.assert_rejected(lambda: self.run_it(blank))

    def test_a_copy_changed_without_validation_is_rejected(self) -> None:
        changed = response(detection()).model_copy(update={"provider": ""})
        self.assert_rejected(lambda: self.run_it(changed))

    def test_a_non_response_is_rejected(self) -> None:
        for value in (None, {}, "x", object()):
            with self.subTest(value=value):
                self.assert_rejected(lambda v=value: self.run_it(v))  # type: ignore[arg-type]

    def test_task_limits_are_enforced(self) -> None:
        task = make_task(label_vocabulary=("nut",), max_detections=1)
        self.assert_rejected(lambda: self.run_it(response(detection()), task=task))
        task = make_task(max_detections=1)
        self.assert_rejected(lambda: self.run_it(response(detection(), detection()), task=task))

    def test_nothing_is_returned_for_the_valid_part(self) -> None:
        bad = ProviderDetection.model_construct(box=None, confidence=2.0, labels=detection().labels)
        mixed = DetectionResponse.model_construct(provider="acme", model=MODEL, detections=(detection(), bad))
        outcome: Any = None
        try:
            outcome = self.run_it(mixed, rule())
        except ProviderCallError:
            pass
        self.assertIsNone(outcome)

    def test_argument_errors(self) -> None:
        media = make_media()
        rendition = make_rendition(media)
        policy = ConfidencePolicy()
        item = response(detection())
        with self.assertRaises(TypeError):
            normalize_detection_response(item, "task", policy, media, rendition, **WORKFLOW)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            normalize_detection_response(item, TASK, policy, object(), rendition, **WORKFLOW)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            normalize_detection_response(item, TASK, policy, make_media(), rendition, **WORKFLOW)
        bad_policy = policy.model_copy(update={"rules": (rule(), rule())})
        with self.assertRaises(ValidationError):
            normalize_detection_response(item, TASK, bad_policy, media, rendition, **WORKFLOW)
        bad_rendition = rendition.model_copy(update={"policy": "other"})
        with self.assertRaises(ValidationError):
            normalize_detection_response(item, TASK, policy, media, bad_rendition, **WORKFLOW)
        with self.assertRaises(TypeError):
            normalize_detection_response(item, TASK, policy, media, rendition)  # type: ignore[call-arg]
        with self.assertRaises(ValueError):
            normalize_detection_response(
                item, TASK, policy, media, rendition, workflow_name="detection", workflow_version=0
            )


class ConfidencePolicyTests(Base):
    def test_exact_match_includes_none_versions(self) -> None:
        unversioned = ProducerInfo(name="vision-1", version=None)
        cases = (
            ("acme", MODEL, rule(), True),
            ("acme", MODEL, rule(model_version=None), False),
            ("acme", unversioned, rule(model_version=None), True),
            ("acme", unversioned, rule(), False),
            ("other", MODEL, rule(), False),
            ("acme", ProducerInfo(name="vision-2", version="2"), rule(), False),
            ("acme", ProducerInfo(name="vision-1", version="3"), rule(), False),
            ("ACME", MODEL, rule(), False),
        )
        for provider, model, configured, matches in cases:
            with self.subTest(provider=provider, model=model, rule=configured):
                result = self.run_it(response(detection(), provider=provider, model=model), configured)
                self.assertEqual(result.operation.confidence_rule, configured if matches else None)

    def test_the_matching_rule_among_several_is_recorded(self) -> None:
        wanted = rule(model_version="2", detection=0.3)
        others = (rule(model_version="1"), rule(model_version=None), rule(provider="x"))
        result = self.run_it(response(detection()), *others, wanted)
        self.assertEqual(result.operation.confidence_rule, wanted)

    def test_no_rule_gives_no_confidence_policy_on_both_subjects(self) -> None:
        result = self.run_it(response(detection()))
        self.assertEqual(
            self.reasons(result),
            [("detection", (R.NO_CONFIDENCE_POLICY,)), ("identity", (R.NO_CONFIDENCE_POLICY,))],
        )
        self.assertIsNone(result.operation.confidence_rule)

    def test_a_confident_detection_needs_no_review(self) -> None:
        result = self.run_it(response(detection()), rule())
        self.assertEqual(result.review_requests, ())

    def test_detection_threshold_is_exact(self) -> None:
        threshold = 0.7
        below = math.nextafter(threshold, 0.0)
        above = math.nextafter(threshold, 1.0)
        cases = ((threshold, False), (above, False), (below, True), (0.0, True))
        for score, low in cases:
            with self.subTest(score=score):
                result = self.run_it(response(detection(confidence=score)), rule(detection=threshold))
                expected = [("detection", (R.LOW_DETECTION_CONFIDENCE,))] if low else []
                self.assertEqual(self.reasons(result), expected)

    def test_identity_threshold_is_exact(self) -> None:
        threshold = 0.7
        below = math.nextafter(threshold, 0.0)
        for score, low in ((threshold, False), (below, True)):
            with self.subTest(score=score):
                result = self.run_it(
                    response(detection((("bolt", score),))), rule(identity=threshold)
                )
                expected = [("identity", (R.LOW_IDENTITY_CONFIDENCE,))] if low else []
                self.assertEqual(self.reasons(result), expected)

    def test_scores_are_not_rounded_before_comparison(self) -> None:
        result = self.run_it(
            response(detection(confidence=0.49999999999999994)), rule(detection=0.5)
        )
        self.assertEqual(self.reasons(result), [("detection", (R.LOW_DETECTION_CONFIDENCE,))])
        self.assertEqual(result.detections[0].confidence, 0.49999999999999994)

    def test_missing_detection_confidence_with_and_without_a_rule(self) -> None:
        with_rule = self.run_it(response(detection(confidence=None)), rule())
        self.assertEqual(self.reasons(with_rule), [("detection", (R.MISSING_DETECTION_CONFIDENCE,))])
        without = self.run_it(response(detection(confidence=None)))
        self.assertEqual(
            self.reasons(without)[0], ("detection", (R.MISSING_DETECTION_CONFIDENCE, R.NO_CONFIDENCE_POLICY))
        )
        self.assertIsNone(without.detections[0].confidence)

    def test_missing_location_with_and_without_a_rule(self) -> None:
        with_rule = self.run_it(response(detection(with_box=False)), rule())
        self.assertEqual(self.reasons(with_rule), [("detection", (R.MISSING_LOCATION,))])
        without = self.run_it(response(detection(with_box=False)))
        self.assertEqual(
            self.reasons(without)[0], ("detection", (R.MISSING_LOCATION, R.NO_CONFIDENCE_POLICY))
        )

    def test_missing_and_low_reasons_combine_in_enum_order(self) -> None:
        result = self.run_it(response(detection(confidence=0.1, with_box=False)), rule())
        self.assertEqual(
            self.reasons(result), [("detection", (R.LOW_DETECTION_CONFIDENCE, R.MISSING_LOCATION))]
        )

    def test_missing_identity_confidence_with_and_without_a_rule(self) -> None:
        with_rule = self.run_it(response(detection((("bolt", None),))), rule())
        self.assertEqual(self.reasons(with_rule), [("identity", (R.MISSING_IDENTITY_CONFIDENCE,))])
        without = self.run_it(response(detection((("bolt", None),))))
        self.assertEqual(
            self.reasons(without)[1], ("identity", (R.MISSING_IDENTITY_CONFIDENCE, R.NO_CONFIDENCE_POLICY))
        )
        self.assertIsNone(without.candidates[0].confidence)

    def test_ambiguity_uses_exact_decimal_difference(self) -> None:
        cases = (
            (0.9, 0.8, 0.1, False),
            (0.9, 0.81, 0.1, True),
            (0.9, 0.8, 0.11, True),
            (0.5, 0.4, 0.1, False),
            (0.3, 0.2, 0.1, False),
            (0.9, 0.9, 0.0, False),
            (0.9, 0.9, 0.01, True),
            (0.8, 0.9, 0.0, True),
            (0.8, 0.9, 0.1, True),
        )
        for first, second, margin, ambiguous in cases:
            with self.subTest(first=first, second=second, margin=margin):
                item = detection((("bolt", first), ("screw", second)))
                result = self.run_it(response(item), rule(identity=0.0, margin=margin))
                expected = [("identity", (R.AMBIGUOUS_CANDIDATES,))] if ambiguous else []
                self.assertEqual(self.reasons(result), expected)

    def test_ambiguity_when_either_top_score_is_missing(self) -> None:
        for labels in ((("bolt", None), ("screw", 0.2)), (("bolt", 0.9), ("screw", None)), (("bolt", None), ("screw", None))):
            with self.subTest(labels=labels):
                result = self.run_it(response(detection(labels)), rule())
                kinds = self.reasons(result)
                self.assertEqual(len(kinds), 1)
                self.assertIn(R.AMBIGUOUS_CANDIDATES, kinds[0][1])

    def test_ambiguity_ignores_the_third_candidate_and_needs_two(self) -> None:
        clear = detection((("bolt", 0.9), ("screw", 0.2), ("nut", None)))
        self.assertEqual(self.run_it(response(clear), rule()).review_requests, ())
        single = detection((("bolt", 0.9),))
        self.assertEqual(self.run_it(response(single), rule()).review_requests, ())

    def test_ambiguity_is_skipped_for_a_threshold_only_when_there_is_no_rule(self) -> None:
        item = detection((("bolt", 0.9), ("screw", 0.89)))
        result = self.run_it(response(item))
        self.assertEqual(self.reasons(result)[1], ("identity", (R.NO_CONFIDENCE_POLICY,)))

    def test_identity_reasons_follow_enum_order(self) -> None:
        item = detection((("bolt", 0.2), ("screw", 0.19)))
        result = self.run_it(response(item), rule(identity=0.5, margin=0.1))
        self.assertEqual(
            self.reasons(result), [("identity", (R.LOW_IDENTITY_CONFIDENCE, R.AMBIGUOUS_CANDIDATES))]
        )

    def test_one_identity_request_covers_all_candidates_of_the_target(self) -> None:
        item = detection((("bolt", 0.5), ("screw", 0.5), ("nut", 0.1)))
        result = self.run_it(response(item), rule())
        self.assertEqual(len(result.review_requests), 1)
        request = result.review_requests[0]
        self.assertEqual(set(request.subject_ids), {c.id for c in result.candidates})
        self.assertEqual(request.target_id, result.targets[0].id)

    def test_requests_are_per_detection(self) -> None:
        low = detection(confidence=0.1)
        fine = detection((("nut", 0.9),))
        also_low = detection((("washer", 0.9),), confidence=0.2)
        result = self.run_it(response(low, fine, also_low), rule())
        self.assertEqual(len(result.review_requests), 2)
        subjects = [request.subject_ids for request in result.review_requests]
        self.assertEqual(subjects, [(result.detections[0].id,), (result.detections[2].id,)])

    def test_every_case_validates_in_an_analysis_result(self) -> None:
        items = (
            detection(),
            detection(confidence=None, with_box=False),
            detection((("a", None), ("b", None))),
            detection((("a", 0.2), ("b", 0.19), ("c", 0.0)), confidence=0.1),
        )
        for configured in ((), (rule(),)):
            for item in items:
                with self.subTest(rules=len(configured), item=item):
                    media = make_media()
                    result = self.run_it(response(item, item), *configured, media=media)
                    self.assemble(media, result)


class RecordTests(Base):
    def test_records_follow_the_response(self) -> None:
        media = make_media()
        item = detection((("bolt", 0.9), ("screw", 0.4)), confidence=0.8)
        result = self.run_it(response(item), rule(), media=media)
        target, found = result.targets[0], result.detections[0]
        self.assertEqual(target.label, "bolt")
        self.assertEqual(found.target_id, target.id)
        self.assertEqual(found.media.input_id, media.id)
        self.assertIsNone(found.media.frame_index)
        self.assertEqual(found.confidence, 0.8)
        self.assertEqual(found.producer, MODEL)
        self.assertEqual(
            [(c.label, c.confidence, c.rank, c.evidence_ids, c.target_id) for c in result.candidates],
            [("bolt", 0.9, 1, (found.id,), target.id), ("screw", 0.4, 2, (found.id,), target.id)],
        )

    def test_ids_are_new_unique_uuid4_and_not_from_the_provider(self) -> None:
        media = make_media()
        first = self.run_it(response(detection(), detection()), media=media)
        second = self.run_it(response(detection(), detection()), media=media)
        ids = [
            record.id
            for result in (first, second)
            for group in (result.targets, result.detections, result.candidates, result.review_requests)
            for record in group
        ]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(item.version == 4 for item in ids))
        self.assertEqual(len({first.operation.id, second.operation.id}), 2)

    def test_the_result_is_immutable(self) -> None:
        result = self.run_it(response(detection()))
        with self.assertRaises(AttributeError):
            result.targets = ()  # type: ignore[misc]
        self.assertIsInstance(result.targets, tuple)
        self.assertIsInstance(result.review_requests, tuple)


class ProvenanceTests(Base):
    def test_operation_records_the_call(self) -> None:
        media = make_media()
        rendition = make_rendition(media)
        configured = rule()
        task = make_task(label_vocabulary=("bolt", "nut"), max_detections=5)
        result = self.run_it(
            response(detection(), detection((("nut", 0.9),))), configured, task=task, media=media, rendition=rendition
        )
        operation = result.operation
        self.assertIs(operation.kind, OperationKind.DETECTION)
        self.assertEqual(operation.producer, ProducerInfo(name="shapein3d", version="0.1.0"))
        self.assertEqual(operation.provider, "acme")
        self.assertEqual(operation.model, MODEL)
        self.assertEqual(operation.input_ids, (media.id,))
        self.assertEqual(operation.renditions, (rendition,))
        self.assertEqual(operation.confidence_rule, configured)
        self.assertEqual(
            operation.task_sha256,
            compute_task_sha256(
                task, workflow_name="detection", workflow_version=1, rendition_policy=rendition.policy
            ),
        )
        self.assertIsNone(operation.started_at)
        self.assertIsNone(operation.completed_at)

    def test_output_ids_are_every_record_in_order(self) -> None:
        media = make_media()
        result = self.run_it(response(detection(confidence=0.1), detection((("a", 0.5), ("b", 0.5)))), rule(), media=media)
        expected = tuple(
            record.id
            for group in (result.targets, result.detections, result.candidates, result.review_requests)
            for record in group
        )
        self.assertEqual(result.operation.output_ids, expected)
        self.assertEqual(len(expected), 2 + 2 + 3 + 2)
        self.assemble(media, result)

    def test_the_digest_depends_on_workflow_arguments(self) -> None:
        media = make_media()
        rendition = make_rendition(media)
        policy = ConfidencePolicy()
        item = response(detection())
        first = normalize_detection_response(item, TASK, policy, media, rendition, **WORKFLOW)
        second = normalize_detection_response(
            item, TASK, policy, media, rendition, workflow_name="detection", workflow_version=2
        )
        self.assertNotEqual(first.operation.task_sha256, second.operation.task_sha256)

    def test_actual_provider_and_model_come_from_the_response(self) -> None:
        other = ProducerInfo(name="vision-9", version=None)
        result = self.run_it(response(detection(), provider="beta", model=other), rule(provider="beta", model_name="vision-9", model_version=None))
        self.assertEqual(result.operation.provider, "beta")
        self.assertEqual(result.operation.model, other)
        self.assertEqual(result.detections[0].producer, other)
        self.assertEqual(result.operation.confidence_rule, rule(provider="beta", model_name="vision-9", model_version=None))

    def test_sdk_producer_version_matches_the_package(self) -> None:
        self.assertEqual(normalization_module._SDK_PRODUCER.version, shapein3d.__version__)

    def test_a_policy_is_not_changed(self) -> None:
        policy = ConfidencePolicy(rules=(rule(),))
        before = policy.model_dump()
        media = make_media()
        normalize_detection_response(response(detection()), TASK, policy, media, make_rendition(media), **WORKFLOW)
        self.assertEqual(policy.model_dump(), before)


class SourceTests(unittest.TestCase):
    def test_module_is_synchronous_and_free_of_io(self) -> None:
        path = Path(normalization_module.__file__ or "")
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            self.assertNotIsInstance(node, (ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        self.assertEqual(imported, {"dataclasses", "fractions", "pydantic", "shapein3d"})
        for banned in ("open(", "threading", "subprocess", "environ", "getenv", "logging", "warnings", "asyncio", "time.", "datetime", "random"):
            with self.subTest(banned=banned):
                code_only = "\n".join(
                    line for line in source.splitlines() if not line.lstrip().startswith("#")
                )
                self.assertNotIn(banned, _strip_docstrings(tree, code_only))


def _strip_docstrings(tree: ast.AST, source: str) -> str:
    docstrings = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)):
            text = ast.get_docstring(node, clean=False)
            if text:
                docstrings.append(text)
    for text in docstrings:
        source = source.replace(text, "")
    return source


if __name__ == "__main__":
    unittest.main()
