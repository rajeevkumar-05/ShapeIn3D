"""Tests for ProviderCallError and for how call_detector reports failures."""

import copy
import pickle
import sys
import unittest
from pathlib import Path
from typing import Any

from pydantic import ValidationError as PydanticValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests is not a package

from fake_providers import ScriptedDetector, detection, make_request, make_response, make_task  # noqa: E402
from shapein3d.core.exceptions import ProviderError, ShapeIn3DError  # noqa: E402
from shapein3d.providers import (  # noqa: E402
    DetectionResponse,
    ProviderCallError,
    ProviderErrorCode,
    call_detector,
)

FAILED_MESSAGE = "The provider call failed."
INVALID_MESSAGE = "The provider returned a response that is not valid."
SECRET = "sk-live-SECRET-API-KEY"
PAYLOAD = '{"raw": "model said something private"}'


def exceptions_reachable_from(error: BaseException) -> list[BaseException]:
    """Every exception linked from ``error`` through __cause__ or __context__."""
    found: list[BaseException] = []
    seen = {id(error)}
    stack: list[BaseException] = [error]
    while stack:
        current = stack.pop()
        for linked in (current.__cause__, current.__context__):
            if linked is not None and id(linked) not in seen:
                seen.add(id(linked))
                found.append(linked)
                stack.append(linked)
    return found


class ProviderErrorCodeTests(unittest.TestCase):
    def test_the_codes_are_exactly_the_two_revision_3_codes(self) -> None:
        self.assertEqual(
            [(member.name, member.value) for member in ProviderErrorCode],
            [("PROVIDER_FAILED", "provider_failed"), ("INVALID_PROVIDER_RESPONSE", "invalid_provider_response")],
        )

    def test_the_codes_are_strings(self) -> None:
        self.assertEqual(ProviderErrorCode.PROVIDER_FAILED, "provider_failed")
        self.assertEqual(ProviderErrorCode("invalid_provider_response"), ProviderErrorCode.INVALID_PROVIDER_RESPONSE)
        with self.assertRaises(ValueError):
            ProviderErrorCode("timeout")


class ProviderCallErrorTests(unittest.TestCase):
    def test_each_code_has_a_fixed_message(self) -> None:
        cases = {
            ProviderErrorCode.PROVIDER_FAILED: FAILED_MESSAGE,
            ProviderErrorCode.INVALID_PROVIDER_RESPONSE: INVALID_MESSAGE,
        }
        for code, message in cases.items():
            with self.subTest(code=code.value):
                error = ProviderCallError(code)
                self.assertIs(error.code, code)
                self.assertEqual(str(error), message)
                self.assertEqual(error.args, (message,))

    def test_a_code_value_as_text_is_accepted(self) -> None:
        error = ProviderCallError("provider_failed")  # type: ignore[arg-type]
        self.assertIs(error.code, ProviderErrorCode.PROVIDER_FAILED)

    def test_an_unknown_code_is_a_programming_error(self) -> None:
        for value in ("timeout", "", None, 3):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    ProviderCallError(value)  # type: ignore[arg-type]

    def test_a_message_cannot_be_supplied(self) -> None:
        with self.assertRaises(TypeError):
            ProviderCallError(ProviderErrorCode.PROVIDER_FAILED, SECRET)  # type: ignore[call-arg]
        with self.assertRaises(TypeError):
            ProviderCallError(ProviderErrorCode.PROVIDER_FAILED, message=SECRET)  # type: ignore[call-arg]

    def test_it_belongs_to_the_sdk_hierarchy(self) -> None:
        self.assertTrue(issubclass(ProviderCallError, ProviderError))
        self.assertTrue(issubclass(ProviderCallError, ShapeIn3DError))
        self.assertEqual(ProviderCallError.__bases__, (ProviderError,))
        with self.assertRaises(ProviderError):
            raise ProviderCallError(ProviderErrorCode.PROVIDER_FAILED)
        with self.assertRaises(ShapeIn3DError):
            raise ProviderCallError(ProviderErrorCode.INVALID_PROVIDER_RESPONSE)

    def test_it_is_an_exception_but_not_a_base_exception_only_class(self) -> None:
        self.assertTrue(issubclass(ProviderCallError, Exception))

    def test_the_message_never_contains_sensitive_input(self) -> None:
        for code in ProviderErrorCode:
            with self.subTest(code=code.value):
                error = ProviderCallError(code)
                text = f"{error!s} {error!r} {error.args}"
                for banned in ("key", "secret", "payload", "image", "bytes", "token", "pydantic", "validation error"):
                    self.assertNotIn(banned, text.lower())

    def test_it_can_be_pickled_and_copied_with_its_code(self) -> None:
        for code in ProviderErrorCode:
            with self.subTest(code=code.value):
                error = ProviderCallError(code)
                for clone in (pickle.loads(pickle.dumps(error)), copy.copy(error), copy.deepcopy(error)):
                    self.assertIsInstance(clone, ProviderCallError)
                    self.assertIs(clone.code, code)
                    self.assertEqual(str(clone), str(error))

    def test_an_explicit_cause_is_kept(self) -> None:
        original = RuntimeError("boom")
        try:
            try:
                raise original
            except RuntimeError as exc:
                raise ProviderCallError(ProviderErrorCode.PROVIDER_FAILED) from exc
        except ProviderCallError as error:
            self.assertIs(error.__cause__, original)
            self.assertEqual(str(error), FAILED_MESSAGE)

    def test_the_error_is_equal_only_to_itself(self) -> None:
        first = ProviderCallError(ProviderErrorCode.PROVIDER_FAILED)
        self.assertNotEqual(first, ProviderCallError(ProviderErrorCode.PROVIDER_FAILED))


class CallDetectorFailureTests(unittest.TestCase):
    """How call_detector reports what an adapter does wrong."""

    def setUp(self) -> None:
        self.request = make_request()
        self.task = make_task()

    def call(self, *steps: Any) -> Any:
        detector = ScriptedDetector(steps)
        return call_detector(detector, self.request, self.task)

    # provider_failed

    def test_an_ordinary_exception_becomes_provider_failed_with_its_cause(self) -> None:
        for exception in (
            RuntimeError(f"upstream rejected key {SECRET}"),
            ValueError("bad"),
            OSError("connection reset"),
            TimeoutError("slow"),
            KeyError("k"),
            Exception("plain"),
        ):
            with self.subTest(exception=type(exception).__name__):
                with self.assertRaises(ProviderCallError) as ctx:
                    self.call(exception)
                error = ctx.exception
                self.assertIs(error.code, ProviderErrorCode.PROVIDER_FAILED)
                self.assertEqual(str(error), FAILED_MESSAGE)
                self.assertIs(error.__cause__, exception)

    def test_the_public_message_hides_what_the_adapter_said(self) -> None:
        with self.assertRaises(ProviderCallError) as ctx:
            self.call(RuntimeError(f"401 for key {SECRET}; body {PAYLOAD}"))
        error = ctx.exception
        for text in (str(error), repr(error), str(error.args)):
            self.assertNotIn(SECRET, text)
            self.assertNotIn("private", text)

    def test_an_exception_class_in_the_script_is_raised_and_wrapped(self) -> None:
        with self.assertRaises(ProviderCallError) as ctx:
            self.call(ConnectionError)
        self.assertIsInstance(ctx.exception.__cause__, ConnectionError)

    def test_a_provider_call_error_from_the_adapter_passes_through_unchanged(self) -> None:
        for code in ProviderErrorCode:
            with self.subTest(code=code.value):
                raised = ProviderCallError(code)
                with self.assertRaises(ProviderCallError) as ctx:
                    self.call(raised)
                self.assertIs(ctx.exception, raised)
                self.assertIs(ctx.exception.code, code)
                self.assertIsNone(ctx.exception.__cause__)

    def test_a_subclass_of_provider_error_that_is_not_a_call_error_is_wrapped(self) -> None:
        with self.assertRaises(ProviderCallError) as ctx:
            self.call(ProviderError("vendor said no"))
        self.assertIs(ctx.exception.code, ProviderErrorCode.PROVIDER_FAILED)
        self.assertIsInstance(ctx.exception.__cause__, ProviderError)

    # invalid_provider_response

    def test_a_validation_error_from_building_the_response_is_an_invalid_response(self) -> None:
        def build() -> DetectionResponse:
            return DetectionResponse(provider="p", model={"name": "m"}, detections=[{"labels": [{"label": SECRET}], "confidence": 7}])

        class Adapter:
            def detect(self, request: Any, /) -> DetectionResponse:
                return build()

        with self.assertRaises(ProviderCallError) as ctx:
            call_detector(Adapter(), self.request, self.task)
        error = ctx.exception
        self.assertIs(error.code, ProviderErrorCode.INVALID_PROVIDER_RESPONSE)
        self.assertEqual(str(error), INVALID_MESSAGE)
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)
        self.assertNotIn(SECRET, repr(error))

    def test_a_response_that_breaks_the_task_is_an_invalid_response(self) -> None:
        task = make_task(label_vocabulary=("bracket",), max_detections=1)
        for response in (
            make_response(detection(SECRET)),
            make_response(detection("bracket"), detection("bracket")),
        ):
            with self.subTest(detections=len(response.detections)):
                with self.assertRaises(ProviderCallError) as ctx:
                    call_detector(ScriptedDetector([response]), self.request, task)
                self.assertIs(ctx.exception.code, ProviderErrorCode.INVALID_PROVIDER_RESPONSE)
                self.assertEqual(str(ctx.exception), INVALID_MESSAGE)
                self.assertIsNone(ctx.exception.__cause__)
                self.assertIsNone(ctx.exception.__context__)
                self.assertNotIn(SECRET, repr(ctx.exception))

    def test_a_value_that_is_not_a_response_is_an_invalid_response(self) -> None:
        class Adapter:
            def __init__(self, value: Any) -> None:
                self.value = value

            def detect(self, request: Any, /) -> Any:
                return self.value

        for value in (None, {"provider": "p", "model": {"name": "m"}, "detections": []}, "text", 5, [], object()):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(ProviderCallError) as ctx:
                    call_detector(Adapter(value), self.request, self.task)
                self.assertIs(ctx.exception.code, ProviderErrorCode.INVALID_PROVIDER_RESPONSE)

    def test_a_response_changed_without_validation_is_an_invalid_response(self) -> None:
        broken = make_response(detection("a")).model_copy(update={"provider": " "})
        with self.assertRaises(ProviderCallError) as ctx:
            self.call(broken)
        self.assertIs(ctx.exception.code, ProviderErrorCode.INVALID_PROVIDER_RESPONSE)

    def test_no_pydantic_detail_or_payload_is_exposed(self) -> None:
        with self.assertRaises(PydanticValidationError):
            make_response({"labels": [{"label": SECRET}], "confidence": 5})
        with self.assertRaises(ProviderCallError) as ctx:
            self.call(PydanticValidationError.from_exception_data("DetectionResponse", []))
        error = ctx.exception
        self.assertIs(error.code, ProviderErrorCode.INVALID_PROVIDER_RESPONSE)
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)
        self.assertEqual(str(error), INVALID_MESSAGE)

    def test_the_payload_of_a_rejected_response_is_not_reachable_from_the_error(self) -> None:
        # The adapter's ValidationError holds the provider's value. Walk every
        # exception reachable through __cause__ and __context__, and check that
        # no ValidationError and no payload text is among them.
        captured: list[PydanticValidationError] = []

        class Adapter:
            def detect(self, request: Any, /) -> Any:
                try:
                    return DetectionResponse(
                        provider="p",
                        model={"name": "m"},
                        detections=[{"labels": [{"label": "x", "confidence": SECRET}]}],
                    )
                except PydanticValidationError as exc:
                    captured.append(exc)
                    raise

        with self.assertRaises(ProviderCallError) as ctx:
            call_detector(Adapter(), self.request, self.task)
        self.assertIn(SECRET, str(captured[0].errors()))  # the leak source really holds the value
        reachable = exceptions_reachable_from(ctx.exception)
        self.assertEqual(reachable, [])
        self.assertFalse(any(isinstance(item, PydanticValidationError) for item in reachable))
        for item in [ctx.exception, *reachable]:
            self.assertNotIn(SECRET, str(item))
            self.assertNotIn(SECRET, repr(item))

    def test_an_ordinary_failure_keeps_the_adapter_exception_reachable(self) -> None:
        original = RuntimeError(f"upstream said {SECRET}")

        class Adapter:
            def detect(self, request: Any, /) -> Any:
                raise original

        with self.assertRaises(ProviderCallError) as ctx:
            call_detector(Adapter(), self.request, self.task)
        self.assertIs(ctx.exception.__cause__, original)
        self.assertIn(original, exceptions_reachable_from(ctx.exception))
        self.assertNotIn(SECRET, str(ctx.exception))

    # BaseException

    def test_base_exceptions_that_are_not_exceptions_are_not_caught(self) -> None:
        class StopEverything(BaseException):
            pass

        for exception in (KeyboardInterrupt(), SystemExit(3), GeneratorExit(), StopEverything()):
            with self.subTest(exception=type(exception).__name__):
                with self.assertRaises(type(exception)) as ctx:
                    self.call(exception)
                self.assertIs(ctx.exception, exception)

    # No retries

    def test_a_failed_call_is_not_retried(self) -> None:
        good = make_response(detection("a"))
        detector = ScriptedDetector([RuntimeError("first fails"), good, good])
        with self.assertRaises(ProviderCallError):
            call_detector(detector, self.request, self.task)
        self.assertEqual(detector.call_count, 1)
        self.assertEqual(detector.remaining, 2)

    def test_an_invalid_response_is_not_retried(self) -> None:
        good = make_response(detection("a"))
        detector = ScriptedDetector([make_response(detection("a"), detection("b")), good])
        with self.assertRaises(ProviderCallError):
            call_detector(detector, self.request, make_task(max_detections=1))
        self.assertEqual(detector.call_count, 1)

    def test_a_provider_call_error_is_not_retried(self) -> None:
        detector = ScriptedDetector([ProviderCallError(ProviderErrorCode.PROVIDER_FAILED), make_response()])
        with self.assertRaises(ProviderCallError):
            call_detector(detector, self.request, self.task)
        self.assertEqual(detector.call_count, 1)

    def test_a_successful_call_is_made_once(self) -> None:
        detector = ScriptedDetector([make_response(detection("a"))])
        call_detector(detector, self.request, self.task)
        self.assertEqual(detector.call_count, 1)

    def test_the_wrapper_has_no_retry_or_delay_parameters(self) -> None:
        import inspect

        self.assertEqual(list(inspect.signature(call_detector).parameters), ["detector", "request", "task"])

    # Programming errors

    def test_programming_errors_are_not_provider_failures(self) -> None:
        detector = ScriptedDetector([make_response()])
        with self.assertRaises(TypeError):
            call_detector(object(), self.request, self.task)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            call_detector(detector, {"task_text": "x"}, self.task)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            call_detector(detector, self.request, "task")  # type: ignore[arg-type]
        self.assertEqual(detector.call_count, 0)

    def test_a_non_callable_detect_attribute_is_a_programming_error(self) -> None:
        class Broken:
            detect = "not callable"

        with self.assertRaises(TypeError):
            call_detector(Broken(), self.request, self.task)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
