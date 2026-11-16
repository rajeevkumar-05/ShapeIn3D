"""The detection workflow: detect objects in one image, then record people's reviews.

``DetectionWorkflow`` joins two functions that already exist and adds no logic
of its own to either:

- ``start`` calls ``shapein3d.intelligence.detect_image`` once and wraps the
  ``AnalysisResult`` it returns in a ``WorkflowCheckpoint``.
- ``resume`` calls ``shapein3d.checkpoints.apply_reviews`` and returns the next
  checkpoint.

The workflow is synchronous and holds no state between calls. It stores
nothing: the application keeps the media, the checkpoints and any credentials
its detector needs. The only provider call happens in ``start``. ``resume``
never calls a provider, never prepares an image and never reads media.

The checkpoint
--------------
``start`` returns a checkpoint with these values:

- ``schema_version`` 1, a new ``id``, ``workflow_name`` ``"detection"`` and
  ``workflow_version`` 1;
- ``sequence`` 0;
- the task and confidence policy that were used;
- the ``AnalysisResult`` of the detection, with its single detection operation;
- one ``detect`` step that names that operation;
- ``status`` ``awaiting_review`` when a review request is pending, and
  ``completed`` when none is, which includes a response with no detections.

Nothing is invented: a response without detections gives a checkpoint without
targets, candidates or review requests. Any failure raises and returns no
checkpoint. Errors are those of the functions called: ``IntelligenceError`` for
media and image problems, ``ProviderCallError`` for provider failures and
invalid responses, and ``CheckpointError`` from ``resume``.

The checkpoint holds only validated contracts. The detector, reader, preparer
and clock are never part of it.
"""

from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any

from shapein3d.checkpoints import apply_reviews
from shapein3d.contracts import (
    AnalysisResult,
    AnalysisTask,
    Candidate,
    CompletedStep,
    ConfidencePolicy,
    Detection,
    ImageInput,
    OperationKind,
    Review,
    WorkflowCheckpoint,
)
from shapein3d.contracts.checkpoint import _pending_review_requests
from shapein3d.intelligence import ImageLimits, ImagePreparer, MediaReader, detect_image
from shapein3d.providers import ObjectDetector

_WORKFLOW_NAME = "detection"
_WORKFLOW_VERSION = 1


class DetectionWorkflow:
    """Detect objects in one image and move the saved state forward with reviews.

    The constructor takes the dependencies ``start`` needs, as keywords. They
    are checked for their type only; nothing is called. ``resume`` needs none
    of them, so it is a static method.
    """

    def __init__(
        self,
        *,
        detector: ObjectDetector,
        reader: MediaReader,
        confidence_policy: ConfidencePolicy,
        image_limits: ImageLimits | None = None,
        image_preparer: ImagePreparer | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """Configure the workflow.

        Args:
            detector: The provider adapter. It is called once by each ``start``.
            reader: The application's reader of stored media.
            confidence_policy: The rules that decide which results need review.
            image_limits: Limits for the media bytes and the image. None uses
                the defaults of ``detect_image``.
            image_preparer: An application's preparer, for example one that
                decodes in an isolated worker. None uses ``prepare_image``,
                which needs the ``images`` extra.
            clock: A function returning the current timezone-aware ``datetime``.
                None uses the default of ``detect_image``, the current UTC time.

        Raises:
            TypeError: If an argument has the wrong type.
        """
        if not callable(getattr(detector, "detect", None)):
            raise TypeError("detector must have a callable detect method")
        if not callable(getattr(reader, "read", None)):
            raise TypeError("reader must have a callable read method")
        if not isinstance(confidence_policy, ConfidencePolicy):
            raise TypeError(
                f"confidence_policy must be a ConfidencePolicy, got {type(confidence_policy).__name__}"
            )
        if image_limits is not None and not isinstance(image_limits, ImageLimits):
            raise TypeError(f"image_limits must be an ImageLimits, got {type(image_limits).__name__}")
        if image_preparer is not None and not callable(getattr(image_preparer, "prepare", None)):
            raise TypeError("image_preparer must have a callable prepare method")
        if clock is not None and not callable(clock):
            raise TypeError("clock must be callable")
        self._detector = detector
        self._reader = reader
        self._confidence_policy = confidence_policy
        self._image_limits = image_limits
        self._image_preparer = image_preparer
        self._clock = clock

    def start(self, media: ImageInput, task: AnalysisTask) -> WorkflowCheckpoint:
        """Detect objects in one image and return the first checkpoint.

        Calls ``detect_image`` exactly once, so the provider is called once and
        never retried. See the module documentation for the checkpoint.

        Args:
            media: The image input. Its original bytes are fetched through the
                reader.
            task: What to look for.

        Returns:
            A validated ``WorkflowCheckpoint`` with sequence 0.

        Raises:
            IntelligenceError: From media verification or image preparation.
            ProviderCallError: ``provider_failed`` or ``invalid_provider_response``.
            TypeError: If an argument has the wrong type, as ``detect_image`` reports.
            ValueError: As ``detect_image`` reports, for example for a clock that
                returns a naive time.
            pydantic.ValidationError: If ``task`` is not valid.
        """
        options: dict[str, Any] = {}
        if self._clock is not None:
            options["clock"] = self._clock
        analysis: AnalysisResult = detect_image(
            media,
            task,
            detector=self._detector,
            reader=self._reader,
            confidence_policy=self._confidence_policy,
            image_preparer=self._image_preparer,
            image_limits=self._image_limits,
            **options,
        )
        operation = next(item for item in analysis.operations if item.kind is OperationKind.DETECTION)
        return WorkflowCheckpoint(
            schema_version=1,
            workflow_name=_WORKFLOW_NAME,
            workflow_version=_WORKFLOW_VERSION,
            sequence=0,
            status="awaiting_review" if _pending_review_requests(analysis) else "completed",
            completed_steps=(CompletedStep(name="detect", operation_ids=(operation.id,)),),
            task=task,
            confidence_policy=self._confidence_policy,
            analysis=analysis,
        )

    @staticmethod
    def resume(
        checkpoint: WorkflowCheckpoint,
        reviews: Iterable[Review],
        replacements: Iterable[Candidate | Detection] = (),
    ) -> WorkflowCheckpoint:
        """Apply a batch of reviews to a checkpoint and return the next one.

        Calls ``shapein3d.checkpoints.apply_reviews`` and nothing else, so it
        never calls a provider or reads media. The batch is all or nothing, a
        replay of recorded reviews is skipped, and a batch that changes nothing
        returns ``checkpoint`` itself. See ``apply_reviews`` for the rules and
        errors.

        Args:
            checkpoint: The checkpoint to continue from. Not changed.
            reviews: The reviews to apply, in order.
            replacements: The replacement candidates and detections that the
                reviews name in ``replacement_id``.

        Returns:
            The next checkpoint, or ``checkpoint`` for a batch that changes nothing.

        Raises:
            TypeError: If an argument has the wrong type.
            CheckpointError: With the codes of ``apply_reviews``.
            pydantic.ValidationError: If ``checkpoint`` is not valid.
        """
        return apply_reviews(checkpoint, reviews, replacements=replacements)
