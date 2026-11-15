"""Test-only fake provider and builders for the provider tests.

``ScriptedDetector`` satisfies ``shapein3d.providers.ObjectDetector``
structurally: it has a ``detect(request, /)`` method and inherits from nothing
in the SDK. It lives in the tests on purpose and is not part of the SDK package.

Each call to ``detect`` consumes the next step of the script. A step is either
a ``DetectionResponse``, which is returned, or an exception instance or class,
which is raised. The fake is deterministic. It uses no clock, no randomness, no
network, no files and no credentials, it imports no provider library, and it
never logs. Requests are kept in memory so that a test can inspect them; they
are not written anywhere.

When the script is exhausted, another call raises ``ScriptExhaustedError``,
unless ``repeat_last=True``, which repeats the final step forever.

The tests directory is not a package, so test modules that use this file put
their own directory on ``sys.path`` first.
"""

from collections.abc import Iterable
from typing import Any

from shapein3d.contracts import AnalysisTask
from shapein3d.providers import (
    DetectionRequest,
    DetectionResponse,
    ProviderImage,
)

Step = DetectionResponse | BaseException | type[BaseException]


class ScriptExhaustedError(AssertionError):
    """The fake was called more often than its script allows. A test bug."""


class ScriptedDetector:
    """An ``ObjectDetector`` that plays back a fixed script."""

    def __init__(self, steps: Iterable[Step], *, repeat_last: bool = False) -> None:
        self._steps: tuple[Step, ...] = tuple(steps)
        self._repeat_last = repeat_last
        self._requests: list[DetectionRequest] = []

    @property
    def call_count(self) -> int:
        """How many times ``detect`` was called, including calls that raised."""
        return len(self._requests)

    @property
    def requests(self) -> tuple[DetectionRequest, ...]:
        """The requests received, in call order."""
        return tuple(self._requests)

    @property
    def last_request(self) -> DetectionRequest | None:
        return self._requests[-1] if self._requests else None

    @property
    def remaining(self) -> int:
        """How many scripted steps have not been used yet."""
        return max(len(self._steps) - len(self._requests), 0)

    def detect(self, request: DetectionRequest, /) -> DetectionResponse:
        index = len(self._requests)
        self._requests.append(request)
        if index < len(self._steps):
            step = self._steps[index]
        elif self._repeat_last and self._steps:
            step = self._steps[-1]
        else:
            raise ScriptExhaustedError(f"the script has {len(self._steps)} step(s) and call {index + 1} was made")
        if isinstance(step, DetectionResponse):
            return step
        if isinstance(step, BaseException):
            raise step
        raise step()


# --- builders -------------------------------------------------------------

PNG_BYTES = b"\x89PNG\r\n\x1a\nfake-image-bytes"


def make_image(data: bytes = PNG_BYTES, width_px: int = 640, height_px: int = 480) -> ProviderImage:
    return ProviderImage(data=data, width_px=width_px, height_px=height_px)


def make_request(task_text: str = "Find the brackets.", **image_options: Any) -> DetectionRequest:
    return DetectionRequest(image=make_image(**image_options), task_text=task_text)


def make_task(
    label_vocabulary: tuple[str, ...] | None = None, max_detections: int = 5, instructions: str = "Find the brackets."
) -> AnalysisTask:
    return AnalysisTask(instructions=instructions, label_vocabulary=label_vocabulary, max_detections=max_detections)


def detection(*labels: str, confidence: float | None = None, box: dict[str, float] | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {"labels": [{"label": label} for label in labels]}
    if confidence is not None:
        data["confidence"] = confidence
    if box is not None:
        data["box"] = box
    return data


def make_response(
    *detections: dict[str, Any],
    provider: str = "fake-provider",
    model: str = "fake-model",
    version: str | None = "1",
) -> DetectionResponse:
    return DetectionResponse(
        provider=provider,
        model={"name": model, "version": version},
        detections=list(detections),
    )
