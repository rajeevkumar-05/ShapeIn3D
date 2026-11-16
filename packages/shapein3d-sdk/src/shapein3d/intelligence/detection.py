"""Detect objects in one image: the whole pipeline in one synchronous call.

``detect_image`` composes the pieces that already exist and adds nothing of its
own to their rules:

1. ``read_verified_media`` reads the original bytes through the application's
   ``MediaReader`` and checks their size and SHA-256.
2. The image is prepared: by the application's ``ImagePreparer`` when one is
   given, otherwise by ``prepare_image`` in this process. A custom preparer's
   result is revalidated and must belong to ``media``. Its size is checked
   against ``max_side`` and ``max_pixels`` (``image_too_large``) and against a
   known ``media.image_size`` (``image_integrity_mismatch``), before the clock is
   read or the provider is called. ``max_bytes`` limits the stored upload and is
   not applied to the rendition, as ``prepare_image`` does not.
3. A ``DetectionRequest`` is built from the prepared PNG and the task's
   instructions. It holds no media id, file name, URL or digest.
4. The clock is read, the detector is called once through ``call_detector``,
   and the clock is read again.
5. ``normalize_detection_response`` turns the response into records, review
   requests and the detection operation, with workflow ``"detection"``,
   version 1.
6. The operation gets the two clock readings, and an ``AnalysisResult`` that
   holds the input image, the records and the operation is built and checked
   (rules A1 to A14).

Nothing is returned unless every step succeeded. A provider is called at most
once, and never retried. The task, media, policy and response are not changed.

Clock
-----
``clock`` is a function that takes no argument and returns a timezone-aware
``datetime``. It is read exactly twice, only around the provider call, so
``started_at`` and ``completed_at`` do not include reading or preparing the
image. A value that is not a ``datetime`` raises ``TypeError``. A naive value
(no UTC offset), or a second reading earlier than the first, raises
``ValueError``. No time zone is ever assigned. The first reading is checked
before the provider is called, so a bad clock costs no provider call. Anything
the clock itself raises propagates unchanged.

Errors
------
Errors keep the meaning they have in the function that raises them:

- ``IntelligenceError`` from reading and verifying the media or preparing the
  image, as documented there, and ``image_too_large`` or
  ``image_integrity_mismatch`` when a custom preparer's rendition breaks the
  limits or the known image size.
- ``ProviderCallError`` with ``provider_failed`` when the detector raised an
  ``Exception`` (kept as ``__cause__``), and with ``invalid_provider_response``
  when its response is not valid. A ``ProviderCallError`` raised by the
  detector passes through unchanged.
- ``TypeError`` for arguments of the wrong type, ``ValueError`` for a
  prepared image that was not made from ``media``, and Pydantic's
  ``ValidationError`` for an invalid task or policy.

``BaseException`` that is not an ``Exception``, such as ``KeyboardInterrupt``,
is never caught.
"""

from collections.abc import Callable
from datetime import datetime, timezone

from shapein3d.contracts import AnalysisResult, AnalysisTask, ConfidencePolicy, ImageInput, ImageSize
from shapein3d.intelligence.errors import IntelligenceError, IntelligenceErrorCode
from shapein3d.intelligence.images import (
    ImageLimits,
    ImagePreparer,
    PreparedImage,
    _size_problem,
    prepare_image,
)
from shapein3d.intelligence.media_access import MediaReader, read_verified_media
from shapein3d.intelligence.normalization import normalize_detection_response
from shapein3d.providers import (
    DetectionRequest,
    ObjectDetector,
    ProviderImage,
    call_detector,
)

_WORKFLOW_NAME = "detection"
_WORKFLOW_VERSION = 1


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _reading(clock: Callable[[], datetime]) -> datetime:
    value = clock()
    if not isinstance(value, datetime):
        raise TypeError(f"clock must return a datetime, got {type(value).__name__}")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("clock must return a timezone-aware datetime")
    return value


def _check_custom_rendition(media: ImageInput, size: ImageSize, limits: ImageLimits) -> None:
    """Apply to a custom preparer's rendition the checks ``prepare_image`` applies to its own.

    ``max_side`` and ``max_pixels`` are checked against the rendition's size
    (``image_too_large``), and a known ``media.image_size`` must equal it
    (``image_integrity_mismatch``). ``max_bytes`` limits the stored upload, which
    ``read_verified_media`` has already checked; it is not applied to the
    rendition's PNG, as it is not by ``prepare_image``.
    """
    if _size_problem((size.width_px, size.height_px), limits) is not None:
        raise IntelligenceError(IntelligenceErrorCode.IMAGE_TOO_LARGE)
    if media.image_size is not None and media.image_size != size:
        raise IntelligenceError(IntelligenceErrorCode.IMAGE_INTEGRITY_MISMATCH)


def detect_image(
    media: ImageInput,
    task: AnalysisTask,
    *,
    detector: ObjectDetector,
    reader: MediaReader,
    confidence_policy: ConfidencePolicy,
    image_preparer: ImagePreparer | None = None,
    image_limits: ImageLimits | None = None,
    clock: Callable[[], datetime] = _utc_now,
) -> AnalysisResult:
    """Detect objects in one image and return a validated ``AnalysisResult``.

    The result holds ``media``, one target, detection and set of candidates per
    object the provider found, the review requests the confidence policy
    asks for, and one detection operation with its provenance and the two clock
    readings. A response with no detections gives a valid result with the
    operation only. See the module documentation for the steps, the clock and
    the errors.

    Args:
        media: The image input. Its original bytes are fetched through ``reader``.
        task: What to look for. ``task.instructions`` is the text sent to the
            provider. The closed label vocabulary and the detection limit are
            not sent; they are checked against the response, so mention them in
            the instructions if the model should know them.
        detector: The provider adapter. It is called once.
        reader: The application's reader of stored media.
        confidence_policy: The rules that decide which results need review.
        image_preparer: An application's preparer, for example one that
            decodes in an isolated worker. None uses ``prepare_image``.
        image_limits: Limits for ``read_verified_media`` (``max_bytes``) and
            for the image: ``prepare_image`` applies them, and for a custom
            ``image_preparer`` this function checks ``max_side`` and
            ``max_pixels`` against the rendition's size. A custom preparer is
            not told the limits and may apply its own as well. None uses the
            defaults.
        clock: A function returning the current timezone-aware ``datetime``.
            The default returns the current UTC time.

    Returns:
        The validated ``AnalysisResult``.

    Raises:
        IntelligenceError: From media verification or image preparation.
        ProviderCallError: ``provider_failed`` or ``invalid_provider_response``.
        TypeError: If an argument has the wrong type, a custom preparer does not
            return a ``PreparedImage``, or ``clock`` returns a value that is not
            a ``datetime``.
        ValueError: If the clock returns a naive ``datetime`` or goes backwards,
            or the prepared image was not made from ``media``.
        pydantic.ValidationError: If ``task`` or ``confidence_policy`` is not valid.
    """
    if not isinstance(media, ImageInput):
        raise TypeError(f"media must be an ImageInput, got {type(media).__name__}")
    if not isinstance(task, AnalysisTask):
        raise TypeError(f"task must be an AnalysisTask, got {type(task).__name__}")
    if not callable(getattr(detector, "detect", None)):
        raise TypeError("detector must have a callable detect method")
    if image_preparer is not None and not callable(getattr(image_preparer, "prepare", None)):
        raise TypeError("image_preparer must have a callable prepare method")
    if not callable(clock):
        raise TypeError("clock must be callable")
    checked_task = AnalysisTask.model_validate(task)
    checked_policy = ConfidencePolicy.model_validate(confidence_policy)

    data = read_verified_media(media, reader, limits=image_limits)
    if image_preparer is None:
        prepared = prepare_image(media, data, limits=image_limits)
    else:
        prepared = image_preparer.prepare(media, data)
        if not isinstance(prepared, PreparedImage):
            raise TypeError(f"image_preparer must return a PreparedImage, got {type(prepared).__name__}")
        prepared = PreparedImage.model_validate(prepared)
    rendition = prepared.rendition
    if rendition.media_id != media.id:
        raise ValueError("the prepared image was not made from this media input")
    if image_preparer is not None:
        # prepare_image has applied these checks itself. A custom preparer is
        # the application's code, so the SDK checks its result before the
        # image is sent to a provider.
        _check_custom_rendition(media, rendition.size, image_limits or ImageLimits())

    request = DetectionRequest(
        image=ProviderImage(
            data=prepared.data,
            width_px=rendition.size.width_px,
            height_px=rendition.size.height_px,
        ),
        task_text=checked_task.instructions,
    )

    started_at = _reading(clock)
    response = call_detector(detector, request, checked_task)
    completed_at = _reading(clock)
    if completed_at < started_at:
        raise ValueError("clock went backwards between the start and the end of the provider call")

    normalized = normalize_detection_response(
        response,
        checked_task,
        checked_policy,
        media,
        rendition,
        workflow_name=_WORKFLOW_NAME,
        workflow_version=_WORKFLOW_VERSION,
    )
    operation = normalized.operation.model_copy(
        update={"started_at": started_at, "completed_at": completed_at}
    )
    return AnalysisResult(
        schema_version=1,
        media_inputs=(media,),
        targets=normalized.targets,
        detections=normalized.detections,
        candidates=normalized.candidates,
        review_requests=normalized.review_requests,
        operations=(operation,),
    )
