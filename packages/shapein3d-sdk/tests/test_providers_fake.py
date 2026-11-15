"""Tests for the scripted fake provider in fake_providers.py.

The fake is a test tool, so these tests also show how the other provider tests
use it: successful responses, zero detections, configured exceptions, call
counts and captured requests.
"""

import ast
import io
import logging
import socket
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests is not a package

import fake_providers  # noqa: E402
from fake_providers import (  # noqa: E402
    ScriptedDetector,
    ScriptExhaustedError,
    detection,
    make_request,
    make_response,
    make_task,
)
from shapein3d.providers import (  # noqa: E402
    DetectionResponse,
    ObjectDetector,
    ProviderCallError,
    ProviderErrorCode,
    call_detector,
)

FAKE_SOURCE = Path(fake_providers.__file__ or "")


class ScriptedDetectorTests(unittest.TestCase):
    def test_it_satisfies_the_protocol_structurally(self) -> None:
        detector = ScriptedDetector([make_response()])
        self.assertIsInstance(detector, ObjectDetector)
        self.assertNotIn(ObjectDetector, type(detector).__mro__)
        self.assertEqual(type(detector).__bases__, (object,))

    def test_a_successful_response_is_returned_deterministically(self) -> None:
        response = make_response(detection("bracket", confidence=0.8), detection("hinge"))
        request = make_request()
        for _ in range(3):
            self.assertIs(ScriptedDetector([response]).detect(request), response)

    def test_zero_detections(self) -> None:
        detector = ScriptedDetector([make_response()])
        result = detector.detect(make_request())
        self.assertIsInstance(result, DetectionResponse)
        self.assertEqual(result.detections, ())

    def test_a_configured_exception_instance_is_raised(self) -> None:
        failure = TimeoutError("scripted timeout")
        detector = ScriptedDetector([failure])
        with self.assertRaises(TimeoutError) as ctx:
            detector.detect(make_request())
        self.assertIs(ctx.exception, failure)

    def test_a_configured_exception_class_is_raised(self) -> None:
        with self.assertRaises(ConnectionError):
            ScriptedDetector([ConnectionError]).detect(make_request())

    def test_a_configured_provider_call_error_is_raised(self) -> None:
        raised = ProviderCallError(ProviderErrorCode.INVALID_PROVIDER_RESPONSE)
        with self.assertRaises(ProviderCallError) as ctx:
            ScriptedDetector([raised]).detect(make_request())
        self.assertIs(ctx.exception, raised)

    def test_calls_are_counted_including_failures(self) -> None:
        detector = ScriptedDetector([make_response(), RuntimeError("x"), make_response()])
        self.assertEqual(detector.call_count, 0)
        detector.detect(make_request())
        self.assertEqual(detector.call_count, 1)
        with self.assertRaises(RuntimeError):
            detector.detect(make_request())
        self.assertEqual(detector.call_count, 2)
        detector.detect(make_request())
        self.assertEqual(detector.call_count, 3)

    def test_requests_are_captured_in_order(self) -> None:
        detector = ScriptedDetector([make_response(), make_response(), make_response()])
        requests = [make_request(task_text=f"task {index}") for index in range(3)]
        for request in requests:
            detector.detect(request)
        self.assertEqual(detector.requests, tuple(requests))
        self.assertIs(detector.requests[1], requests[1])
        self.assertIs(detector.last_request, requests[2])
        self.assertIsInstance(detector.requests, tuple)

    def test_a_request_is_captured_even_when_the_call_fails(self) -> None:
        detector = ScriptedDetector([RuntimeError("x")])
        request = make_request()
        with self.assertRaises(RuntimeError):
            detector.detect(request)
        self.assertEqual(detector.requests, (request,))

    def test_nothing_is_captured_before_a_call(self) -> None:
        detector = ScriptedDetector([make_response()])
        self.assertEqual(detector.requests, ())
        self.assertIsNone(detector.last_request)

    def test_the_captured_list_cannot_change_the_fake(self) -> None:
        detector = ScriptedDetector([make_response()])
        detector.detect(make_request())
        self.assertFalse(hasattr(detector.requests, "append"))
        self.assertEqual(detector.call_count, 1)

    def test_multiple_responses_are_played_in_order(self) -> None:
        first = make_response(detection("a"))
        second = make_response(detection("b"), detection("c"))
        third = make_response()
        detector = ScriptedDetector([first, second, third])
        request = make_request()
        self.assertEqual(
            [detector.detect(request) for _ in range(3)],
            [first, second, third],
        )
        self.assertEqual(detector.remaining, 0)

    def test_a_script_can_mix_responses_and_failures(self) -> None:
        good = make_response(detection("a"))
        detector = ScriptedDetector([good, OSError("lost"), good])
        request = make_request()
        self.assertIs(detector.detect(request), good)
        with self.assertRaises(OSError):
            detector.detect(request)
        self.assertIs(detector.detect(request), good)

    def test_an_exhausted_script_fails_loudly(self) -> None:
        detector = ScriptedDetector([make_response()])
        detector.detect(make_request())
        with self.assertRaises(ScriptExhaustedError):
            detector.detect(make_request())
        self.assertEqual(detector.call_count, 2)

    def test_an_empty_script_fails_on_the_first_call(self) -> None:
        with self.assertRaises(ScriptExhaustedError):
            ScriptedDetector([]).detect(make_request())

    def test_the_last_step_can_repeat(self) -> None:
        response = make_response(detection("a"))
        detector = ScriptedDetector([response], repeat_last=True)
        for _ in range(4):
            self.assertIs(detector.detect(make_request()), response)
        self.assertEqual(detector.call_count, 4)

    def test_repeating_with_an_empty_script_still_fails(self) -> None:
        with self.assertRaises(ScriptExhaustedError):
            ScriptedDetector([], repeat_last=True).detect(make_request())

    def test_the_script_is_copied_when_the_fake_is_made(self) -> None:
        steps: list[Any] = [make_response()]
        detector = ScriptedDetector(steps)
        steps.append(RuntimeError("late"))
        detector.detect(make_request())
        with self.assertRaises(ScriptExhaustedError):
            detector.detect(make_request())

    def test_remaining_counts_unused_steps(self) -> None:
        detector = ScriptedDetector([make_response(), make_response(), make_response()])
        self.assertEqual(detector.remaining, 3)
        detector.detect(make_request())
        self.assertEqual(detector.remaining, 2)

    def test_the_request_is_positional_only(self) -> None:
        with self.assertRaises(TypeError):
            ScriptedDetector([make_response()]).detect(request=make_request())  # type: ignore[call-arg]

    def test_two_fakes_do_not_share_state(self) -> None:
        first = ScriptedDetector([make_response()])
        second = ScriptedDetector([make_response()])
        first.detect(make_request())
        self.assertEqual((first.call_count, second.call_count), (1, 0))

    # Use with the SDK

    def test_it_works_through_call_detector(self) -> None:
        response = make_response(detection("a"))
        detector = ScriptedDetector([response])
        request = make_request()
        self.assertEqual(call_detector(detector, request, make_task()), response)
        self.assertEqual(detector.call_count, 1)
        self.assertIs(detector.last_request, request)

    def test_failures_become_provider_call_errors_through_call_detector(self) -> None:
        with self.assertRaises(ProviderCallError) as ctx:
            call_detector(ScriptedDetector([RuntimeError("x")]), make_request(), make_task())
        self.assertIs(ctx.exception.code, ProviderErrorCode.PROVIDER_FAILED)

    # No side effects

    def test_it_uses_no_network(self) -> None:
        def refuse(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("network access attempted")

        with (
            mock.patch.object(socket, "socket", refuse),
            mock.patch.object(socket, "create_connection", refuse),
            mock.patch.object(socket, "getaddrinfo", refuse),
        ):
            detector = ScriptedDetector([make_response(detection("a")), RuntimeError("x")])
            detector.detect(make_request())
            with self.assertRaises(RuntimeError):
                detector.detect(make_request())

    def test_it_does_not_log_or_print_the_request(self) -> None:
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        root = logging.getLogger()
        root.addHandler(handler)
        previous = root.level
        root.setLevel(logging.DEBUG)
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                detector = ScriptedDetector([make_response(detection("a")), RuntimeError("x")])
                detector.detect(make_request(task_text="PRIVATE-TASK-TEXT"))
                with self.assertRaises(RuntimeError):
                    detector.detect(make_request(task_text="PRIVATE-TASK-TEXT"))
        finally:
            root.removeHandler(handler)
            root.setLevel(previous)
        self.assertEqual(stream.getvalue(), "")
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")

    def test_the_fake_module_imports_nothing_that_could_reach_a_network_or_a_vendor(self) -> None:
        tree = ast.parse(FAKE_SOURCE.read_text(encoding="utf-8"))
        roots: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                roots.add(node.module.split(".")[0])
        self.assertEqual(roots, {"collections", "typing", "shapein3d"})

    def test_the_fake_reads_no_environment_and_opens_no_files(self) -> None:
        source = FAKE_SOURCE.read_text(encoding="utf-8")
        for banned in ("os.environ", "getenv", "open(", "api_key", "API_KEY", "import time", "import random", "import datetime"):
            self.assertNotIn(banned, source)

    def test_the_fake_is_in_the_tests_and_not_in_the_sdk_package(self) -> None:
        import shapein3d

        self.assertEqual(FAKE_SOURCE.parent.name, "tests")
        sdk_root = Path(shapein3d.__file__ or "").resolve().parent
        self.assertNotIn(sdk_root, FAKE_SOURCE.resolve().parents)


if __name__ == "__main__":
    unittest.main()
