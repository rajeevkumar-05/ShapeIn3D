"""Tests for the ObjectDetector protocol and the successful path of call_detector."""

import inspect
import sys
import typing
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests is not a package

from fake_providers import ScriptedDetector, detection, make_request, make_response, make_task  # noqa: E402
from shapein3d.providers import (  # noqa: E402
    DetectionRequest,
    DetectionResponse,
    ObjectDetector,
    call_detector,
)


class PlainDetector:
    """An ordinary class: no base class, no registration."""

    def __init__(self, response: DetectionResponse) -> None:
        self.response = response
        self.seen: list[DetectionRequest] = []

    def detect(self, request: DetectionRequest, /) -> DetectionResponse:
        self.seen.append(request)
        return self.response


@dataclass
class DataclassDetector:
    response: DetectionResponse
    calls: list[Any] = field(default_factory=list)

    def detect(self, request: DetectionRequest, /) -> DetectionResponse:
        self.calls.append(request)
        return self.response


class StaticDetector:
    @staticmethod
    def detect(request: DetectionRequest, /) -> DetectionResponse:
        return make_response()


class NoDetect:
    def run(self, request: DetectionRequest, /) -> DetectionResponse:
        return make_response()


class ProtocolShapeTests(unittest.TestCase):
    def test_it_is_a_protocol(self) -> None:
        self.assertIn(Protocol, ObjectDetector.__mro__)
        self.assertTrue(getattr(ObjectDetector, "_is_protocol", False))
        self.assertTrue(getattr(ObjectDetector, "_is_runtime_protocol", False))

    def test_it_cannot_be_instantiated(self) -> None:
        with self.assertRaises(TypeError):
            ObjectDetector()  # type: ignore[misc]

    def test_it_has_exactly_one_public_method(self) -> None:
        public = {name for name in vars(ObjectDetector) if not name.startswith("_")}
        self.assertEqual(public, {"detect"})

    def test_detect_takes_the_request_by_position_only(self) -> None:
        parameters = inspect.signature(ObjectDetector.detect).parameters
        self.assertEqual(list(parameters), ["self", "request"])
        self.assertIs(parameters["request"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertIs(parameters["request"].default, inspect.Parameter.empty)

    def test_detect_is_declared_with_the_right_types(self) -> None:
        hints = typing.get_type_hints(ObjectDetector.detect)
        self.assertIs(hints["request"], DetectionRequest)
        self.assertIs(hints["return"], DetectionResponse)

    def test_detect_is_synchronous(self) -> None:
        self.assertFalse(inspect.iscoroutinefunction(ObjectDetector.detect))
        self.assertFalse(inspect.isasyncgenfunction(ObjectDetector.detect))
        self.assertFalse(inspect.isgeneratorfunction(ObjectDetector.detect))

    def test_there_are_no_lifecycle_retry_or_storage_methods(self) -> None:
        members = {name for name in dir(ObjectDetector) if not name.startswith("_")}
        for banned in ("start", "stop", "close", "open", "retry", "save", "load", "store", "connect", "shutdown", "detect_async"):
            self.assertNotIn(banned, members)


class StructuralComplianceTests(unittest.TestCase):
    def test_an_ordinary_class_satisfies_the_protocol(self) -> None:
        detector = PlainDetector(make_response())
        self.assertIsInstance(detector, ObjectDetector)
        self.assertEqual(PlainDetector.__bases__, (object,))

    def test_other_shapes_of_class_satisfy_it(self) -> None:
        for candidate in (DataclassDetector(make_response()), StaticDetector(), ScriptedDetector([])):
            with self.subTest(candidate=type(candidate).__name__):
                self.assertIsInstance(candidate, ObjectDetector)

    def test_a_class_without_detect_does_not(self) -> None:
        for candidate in (NoDetect(), object(), 5, "detect", None, {}):
            with self.subTest(candidate=type(candidate).__name__):
                self.assertNotIsInstance(candidate, ObjectDetector)

    def test_the_class_object_is_checked_the_same_way(self) -> None:
        self.assertTrue(issubclass(PlainDetector, ObjectDetector))
        self.assertFalse(issubclass(NoDetect, ObjectDetector))

    def test_no_inheritance_is_needed_or_added(self) -> None:
        for cls in (PlainDetector, DataclassDetector, StaticDetector, ScriptedDetector):
            with self.subTest(cls=cls.__name__):
                self.assertNotIn(ObjectDetector, cls.__mro__)

    def test_the_request_is_passed_by_position(self) -> None:
        detector = PlainDetector(make_response())
        request = make_request()
        self.assertIs(detector.detect(request), detector.response)
        with self.assertRaises(TypeError):
            detector.detect(request=request)  # type: ignore[call-arg]
        with self.assertRaises(TypeError):
            ScriptedDetector([make_response()]).detect(request=request)  # type: ignore[call-arg]

    def test_detect_returns_a_detection_response(self) -> None:
        response = make_response(detection("a"))
        for detector in (PlainDetector(response), DataclassDetector(response), ScriptedDetector([response])):
            with self.subTest(detector=type(detector).__name__):
                self.assertIsInstance(detector.detect(make_request()), DetectionResponse)

    def test_a_signature_check_agrees_with_the_protocol(self) -> None:
        for cls in (PlainDetector, DataclassDetector, ScriptedDetector):
            with self.subTest(cls=cls.__name__):
                parameters = inspect.signature(cls.detect).parameters
                self.assertEqual(list(parameters), ["self", "request"])
                self.assertIs(parameters["request"].kind, inspect.Parameter.POSITIONAL_ONLY)


class CallDetectorSuccessTests(unittest.TestCase):
    def test_a_valid_response_is_returned(self) -> None:
        response = make_response(detection("bracket", confidence=0.9), detection("hinge"))
        detector = PlainDetector(response)
        request = make_request()
        result = call_detector(detector, request, make_task())
        self.assertEqual(result, response)
        self.assertIsInstance(result, DetectionResponse)

    def test_the_adapter_receives_the_same_request_once(self) -> None:
        detector = PlainDetector(make_response())
        request = make_request()
        call_detector(detector, request, make_task())
        self.assertEqual(len(detector.seen), 1)
        self.assertIs(detector.seen[0], request)

    def test_zero_detections_are_returned_as_they_are(self) -> None:
        result = call_detector(PlainDetector(make_response()), make_request(), make_task())
        self.assertEqual(result.detections, ())

    def test_the_task_limits_apply(self) -> None:
        task = make_task(label_vocabulary=("bracket",), max_detections=1)
        result = call_detector(PlainDetector(make_response(detection("bracket"))), make_request(), task)
        self.assertEqual(result.detections[0].labels[0].label, "bracket")

    def test_the_wrapper_adds_no_records(self) -> None:
        result = call_detector(PlainDetector(make_response(detection("a"))), make_request(), make_task())
        self.assertEqual(set(type(result).model_fields), {"provider", "model", "detections"})

    def test_the_wrapper_is_synchronous(self) -> None:
        self.assertFalse(inspect.iscoroutinefunction(call_detector))


if __name__ == "__main__":
    unittest.main()
