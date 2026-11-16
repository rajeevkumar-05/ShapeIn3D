"""Integration tests for detect_image: the pipeline from stored bytes to an AnalysisResult."""

import ast
import hashlib
import importlib.util
import inspect
import struct
import sys
import unittest
import zlib
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests is not a package

from fake_providers import ScriptedDetector  # noqa: E402
from shapein3d.contracts import (  # noqa: E402
    AnalysisResult,
    AnalysisTask,
    ConfidencePolicy,
    ConfidenceRule,
    ImageInput,
    ImageRendition,
    OperationKind,
    ReviewReason,
    compute_task_sha256,
)
from shapein3d.intelligence import (  # noqa: E402
    ImageLimits,
    IntelligenceError,
    IntelligenceErrorCode,
    PreparedImage,
    detect_image,
)
import shapein3d.intelligence.detection as detection_module  # noqa: E402
from shapein3d.providers import (  # noqa: E402
    DetectionResponse,
    ProviderBox,
    ProviderCallError,
    ProviderDetection,
    ProviderErrorCode,
    ProviderLabel,
)

HAVE_PILLOW = importlib.util.find_spec("PIL") is not None
requires_pillow = unittest.skipUnless(HAVE_PILLOW, "Pillow (the images extra) is not installed")

MEDIA_ID = "00000000-0000-4000-8000-000000000012"
T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
T1 = T0 + timedelta(seconds=2)
RULE = ConfidenceRule(
    provider="acme",
    model_name="vision-1",
    model_version="2",
    min_detection_confidence=0.5,
    min_identity_confidence=0.5,
    ambiguity_margin=0.1,
)
POLICY = ConfidencePolicy(rules=(RULE,))
TASK = AnalysisTask(instructions="Find the bolts.", label_vocabulary=None, max_detections=10)
Code = ProviderErrorCode


def png(width: int, height: int) -> bytes:
    """A valid 8-bit RGB PNG, built without Pillow."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + b"\xff\x00\x00" * width
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(row * height))
        + chunk(b"IEND", b"")
    )


ORIGINAL = png(64, 32)


def make_media(data: bytes = ORIGINAL, **overrides: Any) -> ImageInput:
    values: dict[str, Any] = {
        "kind": "image",
        "id": MEDIA_ID,
        "source": {"kind": "upload", "original_filename": "SECRET-NAME.png"},
        "media_type": "image/png",
        "byte_size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    values.update(overrides)
    return ImageInput(**values)


def prepared_for(media: ImageInput, width: int = 64, height: int = 32) -> PreparedImage:
    data = png(width, height)
    return PreparedImage(
        data=data,
        rendition=ImageRendition(
            media_id=media.id,
            sha256=hashlib.sha256(data).hexdigest(),
            size={"width_px": width, "height_px": height},
            exif_orientation=1,
            alpha_composited=False,
            policy="oriented-png-rgb-white-v1",
        ),
    )


class Events:
    """A shared, ordered record of what the pipeline did."""

    def __init__(self) -> None:
        self.items: list[str] = []


class StoredReader:
    def __init__(self, stored: bytes, events: Events | None = None) -> None:
        self.stored = stored
        self.events = events
        self.limits: list[int] = []

    def read(self, media: ImageInput, max_bytes: int, /) -> bytes:
        self.limits.append(max_bytes)
        if self.events:
            self.events.items.append("read")
        return self.stored[: max_bytes + 1]


class RaisingReader:
    def __init__(self, error: BaseException) -> None:
        self.error = error

    def read(self, media: ImageInput, max_bytes: int, /) -> bytes:
        raise self.error


class Preparer:
    """An ImagePreparer that returns a fixed, valid PreparedImage and records its calls."""

    def __init__(self, result: Any = None, events: Events | None = None, error: BaseException | None = None) -> None:
        self.result = result
        self.events = events
        self.error = error
        self.calls: list[tuple[ImageInput, bytes]] = []

    def prepare(self, media: ImageInput, data: bytes, /) -> PreparedImage:
        self.calls.append((media, data))
        if self.events:
            self.events.items.append("prepare")
        if self.error is not None:
            raise self.error
        return self.result if self.result is not None else prepared_for(media)


class Clock:
    """A deterministic clock that returns scripted values and fails when over-read."""

    def __init__(self, *values: Any, events: Events | None = None) -> None:
        self.values = list(values)
        self.events = events
        self.calls = 0

    def __call__(self) -> Any:
        self.calls += 1
        if self.events:
            self.events.items.append("clock")
        if not self.values:
            raise AssertionError("the clock was read more often than scripted")
        return self.values.pop(0)


class RecordingDetector(ScriptedDetector):
    def __init__(self, steps: Any, events: Events | None = None) -> None:
        super().__init__(steps)
        self.events = events

    def detect(self, request: Any, /) -> DetectionResponse:
        if self.events:
            self.events.items.append("detect")
        return super().detect(request)


def found(
    label: str = "bolt",
    confidence: float | None = 0.9,
    identity: float | None = 0.9,
    box: bool = True,
    more: tuple[tuple[str, float | None], ...] = (),
) -> ProviderDetection:
    return ProviderDetection(
        box=ProviderBox(x_min=0.1, y_min=0.2, x_max=0.5, y_max=0.8) if box else None,
        confidence=confidence,
        labels=(ProviderLabel(label=label, confidence=identity),)
        + tuple(ProviderLabel(label=name, confidence=score) for name, score in more),
    )


def answer(*detections: ProviderDetection, provider: str = "acme") -> DetectionResponse:
    return DetectionResponse(
        provider=provider,
        model={"name": "vision-1", "version": "2"},
        detections=detections,
    )


class Base(unittest.TestCase):
    def run_it(
        self,
        detector: Any,
        *,
        media: ImageInput | None = None,
        task: AnalysisTask = TASK,
        policy: ConfidencePolicy = POLICY,
        reader: Any = None,
        preparer: Any = "default",
        clock: Any = None,
        **extra: Any,
    ) -> AnalysisResult:
        media = media or make_media()
        reader = reader if reader is not None else StoredReader(ORIGINAL)
        preparer = Preparer() if preparer == "default" else preparer
        clock = clock if clock is not None else Clock(T0, T1)
        return detect_image(
            media,
            task,
            detector=detector,
            reader=reader,
            confidence_policy=policy,
            image_preparer=preparer,
            clock=clock,
            **extra,
        )


class SuccessTests(Base):
    def test_a_single_detection(self) -> None:
        media = make_media()
        detector = ScriptedDetector([answer(found())])
        result = self.run_it(detector, media=media)
        self.assertIsInstance(result, AnalysisResult)
        self.assertEqual(result.schema_version, 1)
        self.assertEqual(result.media_inputs, (media,))
        self.assertEqual((len(result.targets), len(result.detections), len(result.candidates)), (1, 1, 1))
        self.assertEqual(result.review_requests, ())
        self.assertEqual(len(result.operations), 1)
        box = result.detections[0].box
        assert box is not None
        self.assertEqual((box.x_min, box.y_min, box.x_max, box.y_max), (0.1 * 64, 0.2 * 32, 0.5 * 64, 0.8 * 32))
        self.assertEqual(result.targets[0].label, "bolt")
        self.assertEqual(result.detections[0].target_id, result.targets[0].id)
        self.assertEqual(detector.call_count, 1)

    def test_multiple_detections_with_review(self) -> None:
        detector = ScriptedDetector(
            [
                answer(
                    found("bolt"),
                    found("nut", confidence=0.1),
                    found("washer", box=False, more=(("ring", 0.89),), identity=0.9),
                )
            ]
        )
        result = self.run_it(detector)
        self.assertEqual((len(result.targets), len(result.detections), len(result.candidates)), (3, 3, 4))
        reasons = sorted(reason for request in result.review_requests for reason in request.reasons)
        self.assertEqual(
            reasons,
            sorted([ReviewReason.LOW_DETECTION_CONFIDENCE, ReviewReason.MISSING_LOCATION, ReviewReason.AMBIGUOUS_CANDIDATES]),
        )
        self.assertEqual(AnalysisResult.model_validate(result), result)

    def test_zero_detections_is_valid(self) -> None:
        result = self.run_it(ScriptedDetector([answer()]))
        self.assertEqual((result.targets, result.detections, result.candidates, result.review_requests), ((), (), (), ()))
        self.assertEqual(len(result.operations), 1)
        operation = result.operations[0]
        self.assertEqual(operation.output_ids, ())
        self.assertEqual((operation.started_at, operation.completed_at), (T0, T1))
        AnalysisResult.model_validate(result)

    def test_no_matching_rule_makes_policy_requests(self) -> None:
        result = self.run_it(ScriptedDetector([answer(found())]), policy=ConfidencePolicy())
        self.assertEqual(len(result.review_requests), 2)
        self.assertIsNone(result.operations[0].confidence_rule)
        AnalysisResult.model_validate(result)

    def test_result_passes_rules_a10_to_a14_again(self) -> None:
        result = self.run_it(ScriptedDetector([answer(found("a", more=(("b", 0.2),)), found("c", identity=None))]))
        rebuilt = AnalysisResult.model_validate_json(result.model_dump_json())
        self.assertEqual(rebuilt.model_dump(), result.model_dump())

    def test_each_call_makes_new_ids(self) -> None:
        first = self.run_it(ScriptedDetector([answer(found())]))
        second = self.run_it(ScriptedDetector([answer(found())]))
        self.assertNotEqual(first.id, second.id)
        self.assertNotEqual(first.targets[0].id, second.targets[0].id)
        self.assertNotEqual(first.operations[0].id, second.operations[0].id)


class RequestTests(Base):
    def test_provider_receives_the_prepared_image_and_instructions_only(self) -> None:
        media = make_media()
        prepared = prepared_for(media, 100, 50)
        detector = ScriptedDetector([answer()])
        self.run_it(detector, media=media, preparer=Preparer(prepared))
        request = detector.last_request
        assert request is not None
        self.assertEqual(request.image.data, prepared.data)
        self.assertEqual((request.image.width_px, request.image.height_px), (100, 50))
        self.assertEqual(request.task_text, "Find the bolts.")
        text = repr(request) + str(request.model_dump())
        for secret in (MEDIA_ID, "SECRET-NAME", media.sha256 or ""):
            self.assertNotIn(secret, text)

    def test_box_conversion_uses_the_rendition_size(self) -> None:
        media = make_media()
        result = self.run_it(
            ScriptedDetector([answer(found())]), media=media, preparer=Preparer(prepared_for(media, 200, 100))
        )
        box = result.detections[0].box
        assert box is not None
        self.assertEqual((box.x_max, box.y_max), (0.5 * 200, 0.8 * 100))

    def test_the_preparer_gets_the_media_and_the_verified_bytes(self) -> None:
        media = make_media()
        preparer = Preparer()
        self.run_it(ScriptedDetector([answer()]), media=media, preparer=preparer)
        self.assertEqual(preparer.calls, [(media, ORIGINAL)])

    def test_limits_reach_the_reader_but_not_a_custom_preparer(self) -> None:
        reader = StoredReader(ORIGINAL)
        limits = ImageLimits(max_bytes=len(ORIGINAL) + 5)
        self.run_it(ScriptedDetector([answer()]), reader=reader, image_limits=limits)
        self.assertEqual(reader.limits, [limits.max_bytes])


class ProvenanceTests(Base):
    def test_operation_records_the_call(self) -> None:
        media = make_media()
        prepared = prepared_for(media)
        task = AnalysisTask(instructions="Find bolts.", label_vocabulary=("bolt", "nut"), max_detections=3)
        result = self.run_it(
            ScriptedDetector([answer(found(), found("nut"))]), media=media, task=task, preparer=Preparer(prepared)
        )
        operation = result.operations[0]
        self.assertIs(operation.kind, OperationKind.DETECTION)
        self.assertEqual((operation.producer.name, operation.producer.version), ("shapein3d", "0.1.0"))
        self.assertEqual(operation.provider, "acme")
        self.assertEqual((operation.model.name, operation.model.version), ("vision-1", "2"))  # type: ignore[union-attr]
        self.assertEqual(operation.input_ids, (media.id,))
        self.assertEqual(operation.renditions, (prepared.rendition,))
        self.assertEqual(operation.confidence_rule, RULE)
        self.assertEqual(
            operation.task_sha256,
            compute_task_sha256(
                task, workflow_name="detection", workflow_version=1, rendition_policy="oriented-png-rgb-white-v1"
            ),
        )
        expected = tuple(
            record.id
            for group in (result.targets, result.detections, result.candidates, result.review_requests)
            for record in group
        )
        self.assertEqual(operation.output_ids, expected)

    def test_timestamps_come_from_the_clock(self) -> None:
        clock = Clock(T0, T1)
        result = self.run_it(ScriptedDetector([answer(found())]), clock=clock)
        operation = result.operations[0]
        self.assertEqual((operation.started_at, operation.completed_at), (T0, T1))
        self.assertEqual(clock.calls, 2)

    def test_equal_readings_are_accepted(self) -> None:
        result = self.run_it(ScriptedDetector([answer()]), clock=Clock(T0, T0))
        self.assertEqual(result.operations[0].started_at, result.operations[0].completed_at)

    def test_a_non_utc_aware_clock_is_accepted(self) -> None:
        zone = timezone(timedelta(hours=5, minutes=30))
        start = datetime(2026, 1, 1, 17, 30, tzinfo=zone)
        result = self.run_it(ScriptedDetector([answer()]), clock=Clock(start, start + timedelta(seconds=1)))
        self.assertEqual(result.operations[0].started_at, T0)

    def test_the_default_clock_is_utc_now(self) -> None:
        before = datetime.now(timezone.utc)
        result = detect_image(
            make_media(),
            TASK,
            detector=ScriptedDetector([answer()]),
            reader=StoredReader(ORIGINAL),
            confidence_policy=POLICY,
            image_preparer=Preparer(),
        )
        after = datetime.now(timezone.utc)
        operation = result.operations[0]
        assert operation.started_at is not None and operation.completed_at is not None
        self.assertEqual(operation.started_at.utcoffset(), timedelta(0))
        self.assertTrue(before <= operation.started_at <= operation.completed_at <= after)

    def test_the_clock_is_read_only_around_the_provider_call(self) -> None:
        events = Events()
        self.run_it(
            RecordingDetector([answer(found())], events),
            reader=StoredReader(ORIGINAL, events),
            preparer=Preparer(events=events),
            clock=Clock(T0, T1, events=events),
        )
        self.assertEqual(events.items, ["read", "prepare", "clock", "detect", "clock"])

    def test_inputs_are_not_changed(self) -> None:
        media = make_media()
        task = AnalysisTask(instructions="Find bolts.", label_vocabulary=None, max_detections=4)
        before = (media.model_dump(), task.model_dump(), POLICY.model_dump())
        response = answer(found())
        snapshot = response.model_dump()
        self.run_it(ScriptedDetector([response]), media=media, task=task)
        self.assertEqual((media.model_dump(), task.model_dump(), POLICY.model_dump()), before)
        self.assertEqual(response.model_dump(), snapshot)


class ClockErrorTests(Base):
    def test_naive_start_is_rejected_before_the_provider_is_called(self) -> None:
        detector = ScriptedDetector([answer()])
        with self.assertRaises(ValueError):
            self.run_it(detector, clock=Clock(datetime(2026, 1, 1, 12, 0, 0), T1))
        self.assertEqual(detector.call_count, 0)

    def test_naive_end_is_rejected(self) -> None:
        detector = ScriptedDetector([answer()])
        with self.assertRaises(ValueError):
            self.run_it(detector, clock=Clock(T0, datetime(2026, 1, 1, 12, 0, 2)))
        self.assertEqual(detector.call_count, 1)

    def test_a_backwards_clock_is_rejected(self) -> None:
        with self.assertRaises(ValueError) as context:
            self.run_it(ScriptedDetector([answer(found())]), clock=Clock(T1, T0))
        self.assertIn("backwards", str(context.exception))

    def test_a_value_that_is_not_a_datetime_is_rejected(self) -> None:
        for bad in (None, 1700000000, "2026-01-01T12:00:00Z", T0.date()):
            with self.subTest(value=bad):
                detector = ScriptedDetector([answer()])
                with self.assertRaises(TypeError):
                    self.run_it(detector, clock=Clock(bad, T1))
                self.assertEqual(detector.call_count, 0)

    def test_a_clock_that_is_not_callable_is_rejected(self) -> None:
        reader = StoredReader(ORIGINAL)
        with self.assertRaises(TypeError):
            self.run_it(ScriptedDetector([answer()]), reader=reader, clock=T0)
        self.assertEqual(reader.limits, [])

    def test_a_failing_clock_propagates_unchanged(self) -> None:
        error = RuntimeError("clock broke")

        def broken() -> datetime:
            raise error

        detector = ScriptedDetector([answer()])
        with self.assertRaises(RuntimeError) as context:
            self.run_it(detector, clock=broken)
        self.assertIs(context.exception, error)
        self.assertEqual(detector.call_count, 0)


class ProviderErrorTests(Base):
    def test_a_provider_call_error_propagates_unchanged(self) -> None:
        for code in Code:
            with self.subTest(code=code):
                error = ProviderCallError(code)
                with self.assertRaises(ProviderCallError) as context:
                    self.run_it(ScriptedDetector([error]))
                self.assertIs(context.exception, error)

    def test_an_unexpected_exception_becomes_provider_failed(self) -> None:
        original = RuntimeError("secret provider text")
        detector = ScriptedDetector([original])
        with self.assertRaises(ProviderCallError) as context:
            self.run_it(detector)
        self.assertIs(context.exception.code, Code.PROVIDER_FAILED)
        self.assertIs(context.exception.__cause__, original)
        self.assertNotIn("secret", str(context.exception))
        self.assertEqual(detector.call_count, 1)

    def test_a_failed_call_is_not_retried_and_returns_nothing(self) -> None:
        detector = ScriptedDetector([RuntimeError("x"), answer(found())], repeat_last=True)
        clock = Clock(T0, T1)
        with self.assertRaises(ProviderCallError):
            self.run_it(detector, clock=clock)
        self.assertEqual(detector.call_count, 1)
        self.assertEqual(clock.calls, 1)

    def test_base_exceptions_are_not_caught(self) -> None:
        for error in (KeyboardInterrupt(), SystemExit(3)):
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(type(error)):
                    self.run_it(ScriptedDetector([error]))

    def test_an_invalid_response_is_rejected_without_cause_or_context(self) -> None:
        good = found()
        bad = ProviderDetection.model_construct(box=None, confidence=True, labels=good.labels)
        broken = DetectionResponse.model_construct(
            provider="acme", model=answer().model, detections=(good, bad)
        )
        with self.assertRaises(ProviderCallError) as context:
            self.run_it(ScriptedDetector([broken]))
        self.assertIs(context.exception.code, Code.INVALID_PROVIDER_RESPONSE)
        self.assertIsNone(context.exception.__cause__)
        self.assertIsNone(context.exception.__context__)

    def test_task_limits_are_enforced(self) -> None:
        task = AnalysisTask(instructions="x", label_vocabulary=("nut",), max_detections=1)
        with self.assertRaises(ProviderCallError) as context:
            self.run_it(ScriptedDetector([answer(found())]), task=task)
        self.assertIs(context.exception.code, Code.INVALID_PROVIDER_RESPONSE)
        task = AnalysisTask(instructions="x", label_vocabulary=None, max_detections=1)
        with self.assertRaises(ProviderCallError):
            self.run_it(ScriptedDetector([answer(found(), found())]), task=task)

    def test_a_box_that_cannot_be_converted_rejects_the_whole_response(self) -> None:
        bad = ProviderDetection.model_construct(
            box=ProviderBox.model_construct(x_min=0.2, y_min=0.2, x_max=1.5, y_max=0.8),
            confidence=0.9,
            labels=found().labels,
        )
        broken = DetectionResponse.model_construct(provider="acme", model=answer().model, detections=(found(), bad))
        with self.assertRaises(ProviderCallError) as context:
            self.run_it(ScriptedDetector([broken]))
        self.assertIs(context.exception.code, Code.INVALID_PROVIDER_RESPONSE)


class MediaAndPreparationErrorTests(Base):
    def test_a_verification_failure_stops_before_preparation_and_the_provider(self) -> None:
        detector = ScriptedDetector([answer()])
        preparer = Preparer()
        clock = Clock(T0, T1)
        with self.assertRaises(IntelligenceError) as context:
            self.run_it(detector, reader=StoredReader(ORIGINAL + b"x"), preparer=preparer, clock=clock)
        self.assertIs(context.exception.code, IntelligenceErrorCode.IMAGE_INTEGRITY_MISMATCH)
        self.assertEqual((preparer.calls, detector.call_count, clock.calls), ([], 0, 0))

    def test_unverifiable_media_is_rejected(self) -> None:
        media = make_media(sha256=None)
        detector = ScriptedDetector([answer()])
        with self.assertRaises(IntelligenceError) as context:
            self.run_it(detector, media=media)
        self.assertIs(context.exception.code, IntelligenceErrorCode.IMAGE_UNVERIFIED)
        self.assertEqual(detector.call_count, 0)

    def test_a_reader_failure_propagates(self) -> None:
        error = OSError("storage down")
        detector = ScriptedDetector([answer()])
        with self.assertRaises(OSError) as context:
            self.run_it(detector, reader=RaisingReader(error))
        self.assertIs(context.exception, error)
        self.assertEqual(detector.call_count, 0)

    def test_a_preparation_failure_propagates_and_the_provider_is_not_called(self) -> None:
        error = IntelligenceError(IntelligenceErrorCode.IMAGE_DECODE_FAILED)
        detector = ScriptedDetector([answer()])
        clock = Clock(T0, T1)
        with self.assertRaises(IntelligenceError) as context:
            self.run_it(detector, preparer=Preparer(error=error), clock=clock)
        self.assertIs(context.exception, error)
        self.assertEqual((detector.call_count, clock.calls), (0, 0))

    def test_a_preparer_result_that_is_not_a_prepared_image(self) -> None:
        detector = ScriptedDetector([answer()])
        with self.assertRaises(TypeError):
            self.run_it(detector, preparer=Preparer(result=b"png"))
        self.assertEqual(detector.call_count, 0)

    def test_a_prepared_image_for_other_media_is_rejected_before_the_call(self) -> None:
        other = make_media(id="00000000-0000-4000-8000-0000000000ff")
        detector = ScriptedDetector([answer()])
        with self.assertRaises(ValueError):
            self.run_it(detector, preparer=Preparer(result=prepared_for(other)))
        self.assertEqual(detector.call_count, 0)

    def test_a_prepared_image_changed_after_validation_is_rejected(self) -> None:
        media = make_media()
        good = prepared_for(media)
        broken = good.model_copy(update={"data": b"not a png"})
        detector = ScriptedDetector([answer()])
        with self.assertRaises(ValidationError):
            self.run_it(detector, media=media, preparer=Preparer(result=broken))
        self.assertEqual(detector.call_count, 0)



class CustomPreparerLimitTests(Base):
    """A custom preparer's result is checked before the clock is read or the provider is called."""

    def rejected(self, code: IntelligenceErrorCode, *, media: ImageInput | None = None, **options: Any) -> None:
        detector = ScriptedDetector([answer(found())])
        clock = Clock(T0, T1)
        reader = StoredReader(ORIGINAL)
        with self.assertRaises(IntelligenceError) as context:
            self.run_it(detector, media=media, reader=reader, clock=clock, **options)
        self.assertIs(context.exception.code, code)
        self.assertIsNone(context.exception.__cause__)
        self.assertEqual((detector.call_count, clock.calls), (0, 0))

    def test_a_side_above_the_default_limit_is_rejected(self) -> None:
        media = make_media()
        too_wide = Preparer(prepared_for(media, 12001, 1))
        self.rejected(IntelligenceErrorCode.IMAGE_TOO_LARGE, media=media, preparer=too_wide)
        too_tall = Preparer(prepared_for(media, 1, 12001))
        self.rejected(IntelligenceErrorCode.IMAGE_TOO_LARGE, media=media, preparer=too_tall)

    def test_a_side_above_a_configured_limit_is_rejected(self) -> None:
        self.rejected(IntelligenceErrorCode.IMAGE_TOO_LARGE, image_limits=ImageLimits(max_side=63))
        self.rejected(IntelligenceErrorCode.IMAGE_TOO_LARGE, image_limits=ImageLimits(max_side=31))

    def test_pixels_above_the_limit_are_rejected(self) -> None:
        self.rejected(IntelligenceErrorCode.IMAGE_TOO_LARGE, image_limits=ImageLimits(max_pixels=64 * 32 - 1))

    def test_pixels_above_the_default_limit_are_rejected(self) -> None:
        media = make_media()
        # 8000 x 8000 is 64 million pixels, above the default 40 million, and each side is within the limit.
        self.rejected(IntelligenceErrorCode.IMAGE_TOO_LARGE, media=media, preparer=Preparer(prepared_for(media, 8000, 8000)))

    def test_values_exactly_at_the_limits_are_accepted(self) -> None:
        limits = ImageLimits(max_side=64, max_pixels=64 * 32)
        result = self.run_it(ScriptedDetector([answer()]), image_limits=limits)
        self.assertEqual(len(result.operations), 1)

    def test_a_known_media_size_that_differs_is_rejected(self) -> None:
        media = make_media(image_size={"width_px": 10, "height_px": 10})
        self.rejected(IntelligenceErrorCode.IMAGE_INTEGRITY_MISMATCH, media=media)
        swapped = make_media(image_size={"width_px": 32, "height_px": 64})
        self.rejected(IntelligenceErrorCode.IMAGE_INTEGRITY_MISMATCH, media=swapped)

    def test_a_known_media_size_that_matches_is_accepted(self) -> None:
        media = make_media(image_size={"width_px": 64, "height_px": 32})
        result = self.run_it(ScriptedDetector([answer(found())]), media=media)
        self.assertEqual(result.media_inputs[0].image_size, media.image_size)  # type: ignore[union-attr]

    def test_an_unknown_media_size_is_accepted(self) -> None:
        self.assertIsNone(make_media().image_size)
        self.run_it(ScriptedDetector([answer()]))

    def test_the_size_limit_is_checked_before_the_size_match(self) -> None:
        media = make_media(image_size={"width_px": 10, "height_px": 10})
        self.rejected(IntelligenceErrorCode.IMAGE_TOO_LARGE, media=media, image_limits=ImageLimits(max_side=16))

    def test_a_rendition_for_other_media_is_still_rejected_first(self) -> None:
        other = make_media(id="00000000-0000-4000-8000-0000000000ee")
        detector = ScriptedDetector([answer()])
        clock = Clock(T0, T1)
        with self.assertRaises(ValueError):
            self.run_it(
                detector, preparer=Preparer(prepared_for(other, 12001, 1)), clock=clock
            )
        self.assertEqual((detector.call_count, clock.calls), (0, 0))

    def test_max_bytes_limits_the_upload_and_not_the_rendition(self) -> None:
        media = make_media()
        prepared = prepared_for(media, 300, 300)
        limits = ImageLimits(max_bytes=len(ORIGINAL))
        self.assertGreater(len(prepared.data), limits.max_bytes)
        detector = ScriptedDetector([answer()])
        self.run_it(detector, media=media, preparer=Preparer(prepared), image_limits=limits)
        self.assertEqual(detector.call_count, 1)

    def test_an_upload_above_max_bytes_is_still_rejected_by_the_reader_check(self) -> None:
        detector = ScriptedDetector([answer()])
        preparer = Preparer()
        with self.assertRaises(IntelligenceError) as context:
            self.run_it(detector, preparer=preparer, image_limits=ImageLimits(max_bytes=len(ORIGINAL) - 1))
        self.assertIs(context.exception.code, IntelligenceErrorCode.IMAGE_TOO_LARGE)
        self.assertEqual((preparer.calls, detector.call_count), ([], 0))

    def test_valid_custom_preparers_still_work(self) -> None:
        media = make_media()
        preparer = Preparer(prepared_for(media, 120, 80))
        result = self.run_it(
            ScriptedDetector([answer(found(), found("nut"))]),
            media=media,
            preparer=preparer,
            image_limits=ImageLimits(max_side=200, max_pixels=10_000),
        )
        self.assertEqual(len(result.detections), 2)
        self.assertEqual(result.operations[0].renditions[0].size.width_px, 120)


class WithoutPillowTests(Base):
    """With Pillow unavailable, only the default preparer fails."""

    def test_the_default_preparer_needs_the_extra(self) -> None:
        detector = ScriptedDetector([answer()])
        clock = Clock(T0, T1)
        with mock.patch("shapein3d.intelligence.images._import_pillow", return_value=None):
            with self.assertRaises(IntelligenceError) as context:
                self.run_it(detector, preparer=None, clock=clock)
        self.assertIs(context.exception.code, IntelligenceErrorCode.IMAGE_SUPPORT_UNAVAILABLE)
        self.assertEqual((detector.call_count, clock.calls), (0, 0))

    def test_a_custom_preparer_works_without_it(self) -> None:
        with mock.patch("shapein3d.intelligence.images._import_pillow", return_value=None):
            result = self.run_it(ScriptedDetector([answer(found())]))
        self.assertEqual(len(result.detections), 1)


@requires_pillow
class DefaultPathLimitTests(Base):
    def test_default_preparation_is_unchanged_by_the_custom_checks(self) -> None:
        media = make_media(image_size={"width_px": 64, "height_px": 32})
        detector = ScriptedDetector([answer(found())])
        result = self.run_it(detector, media=media, preparer=None, image_limits=ImageLimits(max_side=64, max_pixels=2048))
        self.assertEqual(detector.call_count, 1)
        self.assertEqual(result.operations[0].renditions[0].size.height_px, 32)

    def test_default_preparation_reports_a_size_mismatch_itself(self) -> None:
        media = make_media(image_size={"width_px": 10, "height_px": 10})
        detector = ScriptedDetector([answer()])
        with self.assertRaises(IntelligenceError) as context:
            self.run_it(detector, media=media, preparer=None)
        self.assertIs(context.exception.code, IntelligenceErrorCode.IMAGE_INTEGRITY_MISMATCH)
        self.assertEqual(detector.call_count, 0)


@requires_pillow
class DefaultPreparerTests(Base):
    def test_prepare_image_is_used_without_a_preparer(self) -> None:
        media = make_media()
        detector = ScriptedDetector([answer(found())])
        result = self.run_it(detector, media=media, preparer=None)
        request = detector.last_request
        assert request is not None
        self.assertTrue(request.image.data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual((request.image.width_px, request.image.height_px), (64, 32))
        rendition = result.operations[0].renditions[0]
        self.assertEqual(rendition.media_id, media.id)
        self.assertEqual(rendition.sha256, hashlib.sha256(request.image.data).hexdigest())

    def test_limits_apply_to_the_default_preparer(self) -> None:
        detector = ScriptedDetector([answer()])
        with self.assertRaises(IntelligenceError) as context:
            self.run_it(detector, preparer=None, image_limits=ImageLimits(max_side=16))
        self.assertIs(context.exception.code, IntelligenceErrorCode.IMAGE_TOO_LARGE)
        self.assertEqual(detector.call_count, 0)

    def test_undecodable_bytes_fail_before_the_provider(self) -> None:
        data = b"\x89PNG\r\n\x1a\n" + b"junk" * 8
        media = make_media(data)
        detector = ScriptedDetector([answer()])
        with self.assertRaises(IntelligenceError):
            self.run_it(detector, media=media, reader=StoredReader(data), preparer=None)
        self.assertEqual(detector.call_count, 0)


class ArgumentTests(Base):
    def test_wrong_arguments_fail_before_anything_is_read(self) -> None:
        reader = StoredReader(ORIGINAL)
        detector = ScriptedDetector([answer()])
        invalid_task = TASK.model_copy(update={"max_detections": 0})
        invalid_policy = POLICY.model_copy(update={"rules": (RULE, RULE)})
        cases: list[tuple[type[Exception], Callable[[], Any]]] = [
            (TypeError, lambda: self.run_it(detector, media="media", reader=reader)),  # type: ignore[arg-type]
            (TypeError, lambda: self.run_it(detector, task="task", reader=reader)),  # type: ignore[arg-type]
            (TypeError, lambda: self.run_it(object(), reader=reader)),
            (TypeError, lambda: self.run_it(detector, reader=reader, preparer=object())),
            (ValidationError, lambda: self.run_it(detector, task=invalid_task, reader=reader)),
            (ValidationError, lambda: self.run_it(detector, policy=invalid_policy, reader=reader)),
        ]
        for error, call in cases:
            with self.subTest(error=error.__name__):
                with self.assertRaises(error):
                    call()
        self.assertEqual((reader.limits, detector.call_count), ([], 0))

    def test_keyword_only_arguments_are_required(self) -> None:
        with self.assertRaises(TypeError):
            detect_image(make_media(), TASK, ScriptedDetector([answer()]), StoredReader(ORIGINAL), POLICY)  # type: ignore[misc]
        with self.assertRaises(TypeError):
            detect_image(make_media(), TASK, detector=ScriptedDetector([answer()]), reader=StoredReader(ORIGINAL))  # type: ignore[call-arg]


class ApiAndSourceTests(unittest.TestCase):
    def test_signature(self) -> None:
        parameters = inspect.signature(detect_image).parameters
        self.assertEqual(
            list(parameters),
            ["media", "task", "detector", "reader", "confidence_policy", "image_preparer", "image_limits", "clock"],
        )
        for name in ("media", "task"):
            self.assertIs(parameters[name].kind, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        for name in list(parameters)[2:]:
            self.assertIs(parameters[name].kind, inspect.Parameter.KEYWORD_ONLY)
        for name in ("detector", "reader", "confidence_policy"):
            self.assertIs(parameters[name].default, inspect.Parameter.empty)
        self.assertIsNone(parameters["image_preparer"].default)
        self.assertIsNone(parameters["image_limits"].default)
        self.assertIs(parameters["clock"].default, detection_module._utc_now)
        self.assertFalse(inspect.iscoroutinefunction(detect_image))

    def test_the_default_clock_returns_aware_utc(self) -> None:
        value = detection_module._utc_now()
        self.assertEqual(value.utcoffset(), timedelta(0))

    def test_workflow_identity_is_fixed(self) -> None:
        self.assertEqual((detection_module._WORKFLOW_NAME, detection_module._WORKFLOW_VERSION), ("detection", 1))

    def test_module_is_synchronous_and_free_of_io(self) -> None:
        source = Path(detection_module.__file__ or "").read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            self.assertNotIsInstance(node, (ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        self.assertEqual(imported, {"collections", "datetime", "shapein3d"})
        handlers = [node for node in ast.walk(tree) if isinstance(node, ast.ExceptHandler)]
        self.assertEqual(handlers, [])
        # Docstring prose may name these words, so check names used as code only.
        names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
        attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        for banned in ("open", "environ", "getenv", "sleep", "Thread", "subprocess", "asyncio", "logging", "warnings"):
            self.assertNotIn(banned, names | attributes)


if __name__ == "__main__":
    unittest.main()
