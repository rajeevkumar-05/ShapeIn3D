"""The object detector protocol and the one call that guards it.

``ObjectDetector`` is the interface between the SDK and any provider of object
detection. It is a structural ``Protocol``: a class satisfies it by having a
matching ``detect`` method, with no base class to inherit and nothing to
register. Applications supply adapters. This SDK implements no adapter for any
vendor, so it has no credentials, network calls or provider libraries.

The interface is synchronous and has one method. It has no start, stop,
retry, caching or storage methods. An adapter owns its own clients,
credentials, timeouts and settings.

``call_detector`` is the small, safe wrapper around one ``detect`` call. It does
three things and nothing more:

- An ``Exception`` raised by the adapter is wrapped as ``ProviderCallError``
  with code ``provider_failed``, keeping the original as ``__cause__``. A
  ``ProviderCallError`` the adapter raised itself passes through unchanged.
- A ``pydantic.ValidationError`` raised while the adapter builds its response
  means the response was rejected by strict validation. It is reported as
  ``invalid_provider_response`` with neither a cause nor a context. The
  validation error holds the provider's values, so it is not attached to the
  new error in any form. The error is raised only after the ``except`` block
  has ended, so Python does not record the validation error as its context.
- A returned value is checked with ``validate_detection_response``.

It does not retry, back off, log or cache. ``BaseException`` that is not an
``Exception``, such as ``KeyboardInterrupt`` and ``SystemExit``, is never caught.
It does not create SDK records, apply a confidence policy or prepare images;
those belong to the detection pipeline that calls it.
"""

from typing import Protocol, runtime_checkable

from pydantic import ValidationError

from shapein3d.contracts import AnalysisTask
from shapein3d.providers.detection_request import DetectionRequest
from shapein3d.providers.detection_response import DetectionResponse, validate_detection_response
from shapein3d.providers.errors import ProviderCallError, ProviderErrorCode


@runtime_checkable
class ObjectDetector(Protocol):
    """Anything that can find objects in a prepared image.

    ``detect`` takes one ``DetectionRequest``, passed by position, and returns
    one ``DetectionResponse``. It may raise ``ProviderCallError``. Any other
    ``Exception`` it raises is treated as a failed call by ``call_detector``.

    ``isinstance(x, ObjectDetector)`` checks only that ``x`` has a callable
    ``detect``; it cannot check the signature.
    """

    def detect(self, request: DetectionRequest, /) -> DetectionResponse:
        """Detect objects in ``request.image`` as asked by ``request.task_text``."""
        ...


def call_detector(
    detector: ObjectDetector, request: DetectionRequest, task: AnalysisTask
) -> DetectionResponse:
    """Call ``detector`` once and return its validated response.

    See the module documentation for what is wrapped and what is not. The
    response is validated against ``task`` as described for
    ``validate_detection_response``.

    Args:
        detector: The provider adapter.
        request: The request to send.
        task: The analysis task the request was made for.

    Raises:
        ProviderCallError: ``provider_failed`` if the adapter raised an
            ``Exception``; ``invalid_provider_response`` if its response is not
            valid for the task.
        TypeError: If ``detector`` has no callable ``detect``, ``request`` is not
            a ``DetectionRequest`` or ``task`` is not an ``AnalysisTask``. These
            are programming errors, not provider failures.
    """
    detect = getattr(detector, "detect", None)
    if not callable(detect):
        raise TypeError("detector must have a callable detect method")
    if not isinstance(request, DetectionRequest):
        raise TypeError(f"request must be a DetectionRequest, got {type(request).__name__}")
    if not isinstance(task, AnalysisTask):
        raise TypeError(f"task must be an AnalysisTask, got {type(task).__name__}")
    response: object = None
    rejected = False
    try:
        response = detect(request)
    except ProviderCallError:
        raise
    except ValidationError:
        # Only record the outcome here. The error is raised after this block,
        # so the ValidationError is not the new error's __context__ and holds
        # no reference to it. It may contain the provider's values.
        rejected = True
    except Exception as exc:
        raise ProviderCallError(ProviderErrorCode.PROVIDER_FAILED) from exc
    if rejected:
        raise ProviderCallError(ProviderErrorCode.INVALID_PROVIDER_RESPONSE)
    return validate_detection_response(response, task)
