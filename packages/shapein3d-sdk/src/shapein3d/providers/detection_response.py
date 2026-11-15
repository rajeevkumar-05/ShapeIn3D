"""Provider-neutral response types and their validation.

A ``DetectionResponse`` is what an object-detection provider returns, in terms
that belong to no vendor: who answered, and a list of detections, each with an
optional box, an optional score and one or more candidate labels. The
intelligence layer turns it into SDK contracts later. The response therefore
holds no SDK identifiers, target or detection records, operations, review
status or provenance links. It is plain data about what the model said.

Two kinds of score
------------------
The two scores answer different questions and are never combined or compared.

- ``ProviderDetection.confidence`` is the producer's confidence that the
  region it found shows the target. It corresponds to ``Detection.confidence``.
- ``ProviderLabel.confidence`` is the producer's confidence in one proposed
  label for that target. It corresponds to ``Candidate.confidence``.

Both are numbers from 0 to 1 as the producer reported them. They are not
necessarily calibrated probabilities, scores from different producers are not
comparable, and the SDK never rescales, rounds or clamps them. Either may be
absent, and absence is not zero. Booleans, NaN, infinity and values outside the
range are rejected.

Boxes
-----
A ``ProviderBox`` uses normalized coordinates of the image the provider was
given: the origin is the top-left corner of the top-left pixel, x grows to the
right and y grows downward, and 0.0 and 1.0 are the image edges. A box is
axis-aligned, has positive width and height, and lies within the image. The
intelligence layer converts it to the pixel coordinates of a ``BoundingBox``
using the size of the image it sent. A provider that reports a box outside the
image, or in pixels, produces an invalid response; nothing is clamped or
rescaled.

Labels
------
A detection has at least one label, in the provider's order of preference: the
first is its first choice. Labels are compared exactly (case-sensitive), after
Unicode NFC normalization for the duplicate check only. A label is stored as
given, apart from the removal of surrounding whitespace.

Validation
----------
Constructing a ``DetectionResponse`` validates all of it, and one invalid
detail rejects the whole response: there are no partly accepted detections and
nothing is dropped or repaired. ``validate_detection_response`` adds the checks
that need the task: every label belongs to ``AnalysisTask.label_vocabulary``
when one is given, and there are no more detections than
``AnalysisTask.max_detections``. A label is compared with the vocabulary
exactly, with no normalization or case folding.

A response that fails is reported as ``ProviderCallError`` with code
``invalid_provider_response``. The error has neither a cause nor a context and a fixed message, so
it exposes neither the provider's payload nor Pydantic's validation details.
"""

import unicodedata
from typing import Annotated, Self

from pydantic import Field, StringConstraints, ValidationError, field_validator, model_validator

from shapein3d.contracts import AnalysisTask, ProducerInfo
from shapein3d.providers._base import _ProviderModel
from shapein3d.providers.errors import ProviderCallError, ProviderErrorCode

_Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, strict=True)]
"""Text with surrounding whitespace removed, at least one character long."""

_Score = Annotated[float, Field(strict=True, ge=0.0, le=1.0)]
"""A producer-reported score from 0 to 1. Booleans, NaN and infinity are rejected."""

_Coordinate = Annotated[float, Field(strict=True, ge=0.0, le=1.0)]
"""A normalized image coordinate from 0 to 1."""

_SCORE_NOTE = (
    "Producer-reported score from 0 to 1. Not necessarily a calibrated probability, "
    "not comparable across producers, never rescaled by the SDK. None when the "
    "producer reported none; a missing score is not zero."
)


class ProviderBox(_ProviderModel):
    """An axis-aligned box in normalized coordinates of the image the provider was given.

    See the module documentation for the convention. Every value is from 0 to 1,
    and the box has positive width and height.
    """

    x_min: _Coordinate = Field(description="Left edge as a fraction of the image width, 0 to 1. Less than x_max.")
    y_min: _Coordinate = Field(description="Top edge as a fraction of the image height, 0 to 1. Less than y_max.")
    x_max: _Coordinate = Field(description="Right edge as a fraction of the image width, 0 to 1. Greater than x_min.")
    y_max: _Coordinate = Field(description="Bottom edge as a fraction of the image height, 0 to 1. Greater than y_min.")

    @model_validator(mode="after")
    def _require_positive_size(self) -> Self:
        if not self.x_min < self.x_max:
            raise ValueError("x_min must be less than x_max")
        if not self.y_min < self.y_max:
            raise ValueError("y_min must be less than y_max")
        return self


class ProviderLabel(_ProviderModel):
    """One label the provider proposes for a detection, with its identity confidence."""

    label: _Text = Field(
        description=(
            "What the detected object might be, for example 'M6 hex bolt'. "
            "At least one character, stored as given."
        )
    )
    confidence: _Score | None = Field(
        default=None,
        description=(
            "Identity confidence: the producer's confidence in this label for the "
            "detected object. " + _SCORE_NOTE
        ),
    )


class ProviderDetection(_ProviderModel):
    """One object the provider found: where, how sure, and what it might be.

    ``confidence`` is the detection confidence and each label's ``confidence``
    is an identity confidence; see the module documentation. ``box`` is None
    when the provider says the object is present but not where.
    """

    box: ProviderBox | None = Field(
        default=None,
        description=(
            "Where the object is, in normalized image coordinates. None when the "
            "location is not reported."
        ),
    )
    confidence: _Score | None = Field(
        default=None,
        description=(
            "Detection confidence: the producer's confidence that this region shows "
            "the object. " + _SCORE_NOTE
        ),
    )
    labels: tuple[ProviderLabel, ...] = Field(
        min_length=1,
        description=(
            "Proposed labels in the provider's order of preference, at least one "
            "and without duplicates. The first is the provider's first choice."
        ),
    )

    @field_validator("labels")
    @classmethod
    def _reject_duplicate_labels(cls, labels: tuple[ProviderLabel, ...]) -> tuple[ProviderLabel, ...]:
        seen: set[str] = set()
        for item in labels:
            normalized = unicodedata.normalize("NFC", item.label)
            if normalized in seen:
                raise ValueError("labels must not contain duplicates")
            seen.add(normalized)
        return labels


class DetectionResponse(_ProviderModel):
    """Everything a provider returned for one detection request.

    ``provider`` names the adapter and ``model`` the model that actually
    answered, as the provider's response reported it. ``model.version`` is None
    when the provider reports no version, which is an exact value and not a
    wildcard. Both are needed so that a confidence rule can be matched exactly
    later. ``detections`` is required and may be empty: finding nothing is a
    valid answer, but an absent field is not.
    """

    provider: _Text = Field(description="Name of the provider adapter that answered.")
    model: ProducerInfo = Field(
        description=(
            "The model that produced the answer, as the provider reported it. The "
            "version is None when the provider reports none."
        )
    )
    detections: tuple[ProviderDetection, ...] = Field(
        description="The objects found, possibly none. Required; an empty tuple means none were found."
    )


def validate_detection_response(response: object, task: AnalysisTask) -> DetectionResponse:
    """Check a provider's response as a whole and against the analysis task.

    The response is validated again from its fields, so an instance that was
    changed without validation, for example with ``model_copy(update=...)``, is
    rejected. Then:

    - ``len(response.detections)`` must not exceed ``task.max_detections``.
    - When ``task.label_vocabulary`` is not None, every label of every detection
      must equal an entry of it exactly.

    Nothing is changed, dropped or repaired. Either the whole response is
    accepted and returned, or the call fails.

    Args:
        response: The value a provider returned.
        task: The analysis task the request was made for.

    Returns:
        The validated ``DetectionResponse``.

    Raises:
        ProviderCallError: With code ``invalid_provider_response`` if ``response``
            is not a valid ``DetectionResponse`` or breaks a limit of ``task``.
            The error has a fixed message, and neither a cause nor a context.
        TypeError: If ``task`` is not an ``AnalysisTask``.
    """
    if not isinstance(task, AnalysisTask):
        raise TypeError(f"task must be an AnalysisTask, got {type(task).__name__}")
    if not isinstance(response, DetectionResponse):
        raise ProviderCallError(ProviderErrorCode.INVALID_PROVIDER_RESPONSE)
    checked: DetectionResponse | None = None
    try:
        checked = DetectionResponse.model_validate(response)
    except ValidationError:
        # Only record the outcome here. The error is raised after this block:
        # raising inside it would make the ValidationError the new error's
        # __context__, and it holds the provider's values.
        pass
    if checked is None:
        raise ProviderCallError(ProviderErrorCode.INVALID_PROVIDER_RESPONSE)

    if len(checked.detections) > task.max_detections:
        raise ProviderCallError(ProviderErrorCode.INVALID_PROVIDER_RESPONSE)
    if task.label_vocabulary is not None:
        allowed = frozenset(task.label_vocabulary)
        for detection in checked.detections:
            for item in detection.labels:
                if item.label not in allowed:
                    raise ProviderCallError(ProviderErrorCode.INVALID_PROVIDER_RESPONSE)
    return checked
