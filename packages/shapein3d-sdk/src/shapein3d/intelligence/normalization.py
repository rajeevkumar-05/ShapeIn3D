"""Turn a provider's detection response into SDK records and review requests.

``normalize_detection_response`` is synchronous and provider-neutral. It takes
a ``DetectionResponse`` (see ``shapein3d.providers``), the ``AnalysisTask`` it
answers, a ``ConfidencePolicy``, the ``ImageInput`` and the ``ImageRendition``
that was sent, and returns the records of one detection operation. It reads no
clock, storage or network, and it does not assemble an ``AnalysisResult``;
the caller does, and ``AnalysisResult`` then checks rules A10 to A14.

Validation
----------
The response is validated again from its fields with
``validate_detection_response``, so a changed or hand-built instance cannot
pass. Any problem rejects the whole response with
``ProviderCallError(invalid_provider_response)``: nothing is returned for the
valid part, nothing is dropped, and nothing is clamped, repaired, rounded or
rescaled. Zero detections is a valid response and gives an operation with no
output records.

Boxes
-----
A provider box holds fractions of the oriented rendition. The SDK box is
``x = x_norm * W`` and ``y = y_norm * H``, where W and H are
``rendition.size.width_px`` and ``height_px``. The product is not rounded. If
float arithmetic leaves a box without positive size, the response is rejected.

Identifiers and links
---------------------
Every record id is generated here with ``uuid4``. Nothing in the provider's
output decides an id, a status, a link between records or a review outcome.

Confidence policy
-----------------
The rule is the one with exactly the response's ``provider``, ``model.name`` and
``model.version`` (None matches only None). There is no wildcard, range or
fallback. Scores are compared as reported, without rounding.

Detection review reasons, for each detection:

- ``missing_detection_confidence`` when the confidence is None.
- ``low_detection_confidence`` when there is a rule and the confidence is below
  ``min_detection_confidence``.
- ``missing_location`` when the box is None.
- ``no_confidence_policy`` when no rule matches.

Identity review reasons, for the candidates of each target (rank 1 is the
provider's first label):

- ``missing_identity_confidence`` when the first candidate has no confidence.
- ``low_identity_confidence`` when there is a rule and the first candidate's
  confidence is below ``min_identity_confidence``.
- ``ambiguous_candidates`` when there are two or more candidates and either of
  the top two has no confidence, or, with a rule, the first minus the second is
  below ``ambiguity_margin``. A second candidate that scores higher than the
  first gives a negative difference and counts as ambiguous. The difference is
  computed exactly from the decimal form of the reported scores, so that
  0.9 minus 0.8 is 0.1 and not 0.09999999999999998.
- ``no_confidence_policy`` when no rule matches.

One review request is made for each detection that has a detection reason, with
that detection as its subject. One request is made for each target that has an
identity reason, with all of its candidates as subjects. Missing-value reasons
and ``missing_location`` apply even when no rule matches; threshold reasons are
skipped then. When no rule matches, every detection and every target gets a
request with ``no_confidence_policy``.
"""

import dataclasses
from fractions import Fraction

from pydantic import ValidationError

from shapein3d.contracts import (
    AnalysisTask,
    BoundingBox,
    Candidate,
    ConfidencePolicy,
    ConfidenceRule,
    Detection,
    ImageInput,
    ImageRendition,
    MediaRef,
    Operation,
    OperationKind,
    ProducerInfo,
    ReviewReason,
    ReviewRequest,
    Target,
    compute_task_sha256,
)
from shapein3d.providers import (
    DetectionResponse,
    ProviderBox,
    ProviderCallError,
    ProviderDetection,
    ProviderErrorCode,
    validate_detection_response,
)

_SDK_PRODUCER = ProducerInfo(name="shapein3d", version="0.1.0")
"""The SDK component recorded as the producer of the operation.

Kept in step with ``shapein3d.__version__`` by a test. This package may not
import the root package, so the value is written here.
"""


@dataclasses.dataclass(frozen=True, slots=True)
class NormalizedDetections:
    """The records of one detection operation, ready to add to an AnalysisResult.

    All fields are tuples. ``operation.output_ids`` lists the targets,
    detections, candidates and review requests, in that order.
    """

    targets: tuple[Target, ...]
    detections: tuple[Detection, ...]
    candidates: tuple[Candidate, ...]
    review_requests: tuple[ReviewRequest, ...]
    operation: Operation


def _reject() -> ProviderCallError:
    return ProviderCallError(ProviderErrorCode.INVALID_PROVIDER_RESPONSE)


def _convert_box(box: ProviderBox, rendition: ImageRendition) -> BoundingBox | None:
    width = rendition.size.width_px
    height = rendition.size.height_px
    converted: BoundingBox | None = None
    try:
        converted = BoundingBox(
            x_min=box.x_min * width,
            y_min=box.y_min * height,
            x_max=box.x_max * width,
            y_max=box.y_max * height,
        )
    except ValidationError:
        # Raised after this block so that the error has no context.
        pass
    return converted


def _exact(value: float) -> Fraction:
    # Exact value of the shortest decimal form, so 0.9 - 0.8 is 0.1.
    return Fraction(repr(value))


def _detection_reasons(
    provider_detection: ProviderDetection,
    box: BoundingBox | None,
    rule: ConfidenceRule | None,
) -> tuple[ReviewReason, ...]:
    reasons: list[ReviewReason] = []
    confidence = provider_detection.confidence
    if confidence is None:
        reasons.append(ReviewReason.MISSING_DETECTION_CONFIDENCE)
    elif rule is not None and confidence < rule.min_detection_confidence:
        reasons.append(ReviewReason.LOW_DETECTION_CONFIDENCE)
    if box is None:
        reasons.append(ReviewReason.MISSING_LOCATION)
    if rule is None:
        reasons.append(ReviewReason.NO_CONFIDENCE_POLICY)
    return tuple(reasons)


def _identity_reasons(
    provider_detection: ProviderDetection,
    rule: ConfidenceRule | None,
) -> tuple[ReviewReason, ...]:
    reasons: list[ReviewReason] = []
    scores = [item.confidence for item in provider_detection.labels]
    first = scores[0]
    if first is None:
        reasons.append(ReviewReason.MISSING_IDENTITY_CONFIDENCE)
    elif rule is not None and first < rule.min_identity_confidence:
        reasons.append(ReviewReason.LOW_IDENTITY_CONFIDENCE)
    if len(scores) >= 2:
        second = scores[1]
        if first is None or second is None:
            reasons.append(ReviewReason.AMBIGUOUS_CANDIDATES)
        elif rule is not None and _exact(first) - _exact(second) < _exact(rule.ambiguity_margin):
            reasons.append(ReviewReason.AMBIGUOUS_CANDIDATES)
    if rule is None:
        reasons.append(ReviewReason.NO_CONFIDENCE_POLICY)
    return tuple(reasons)


def normalize_detection_response(
    response: DetectionResponse,
    task: AnalysisTask,
    policy: ConfidencePolicy,
    media: ImageInput,
    rendition: ImageRendition,
    /,
    *,
    workflow_name: str,
    workflow_version: int,
) -> NormalizedDetections:
    """Convert a provider response into SDK records, review requests and an operation.

    Args:
        response: What the provider returned. Validated again here.
        task: The task the request was made for.
        policy: The application's confidence rules.
        media: The image that was analysed.
        rendition: The rendition that was sent to the provider. Box
            coordinates are converted with its size.
        workflow_name: Name of the workflow, recorded in the task digest.
        workflow_version: Version of the workflow, at least 1, recorded in the
            task digest.

    Returns:
        The records and the detection operation. Timestamps are None; the
        caller records times.

    Raises:
        ProviderCallError: With code ``invalid_provider_response`` if the
            response is invalid, breaks a limit of ``task``, has a coordinate
            outside the image, or has a box that has no positive size after
            conversion. The error has a fixed message, no cause and no context.
        TypeError: If ``task`` is not an ``AnalysisTask`` or ``media`` is not an
            ``ImageInput``.
        ValueError: If ``rendition`` was made from a different media input.
        pydantic.ValidationError: If ``policy`` or ``rendition`` is not valid.
    """
    checked = validate_detection_response(response, task)
    if not isinstance(media, ImageInput):
        raise TypeError(f"media must be an ImageInput, got {type(media).__name__}")
    checked_rendition = ImageRendition.model_validate(rendition)
    checked_policy = ConfidencePolicy.model_validate(policy)
    if checked_rendition.media_id != media.id:
        raise ValueError("rendition was not made from this media input")

    rule = checked_policy.match(checked.provider, checked.model.name, checked.model.version)

    boxes: list[BoundingBox | None] = []
    for item in checked.detections:
        if item.box is None:
            boxes.append(None)
            continue
        converted = _convert_box(item.box, checked_rendition)
        if converted is None:
            raise _reject()
        boxes.append(converted)

    targets: list[Target] = []
    detections: list[Detection] = []
    candidates: list[Candidate] = []
    requests: list[ReviewRequest] = []
    for item, box in zip(checked.detections, boxes, strict=True):
        target = Target(label=item.labels[0].label)
        detection = Detection(
            target_id=target.id,
            media=MediaRef(input_id=media.id),
            box=box,
            confidence=item.confidence,
            producer=checked.model,
        )
        mine = tuple(
            Candidate(
                target_id=target.id,
                label=entry.label,
                confidence=entry.confidence,
                rank=index,
                evidence_ids=(detection.id,),
            )
            for index, entry in enumerate(item.labels, start=1)
        )
        targets.append(target)
        detections.append(detection)
        candidates.extend(mine)

        detection_reasons = _detection_reasons(item, box, rule)
        if detection_reasons:
            requests.append(
                ReviewRequest(
                    target_id=target.id,
                    subject_ids=(detection.id,),
                    reasons=detection_reasons,
                )
            )
        identity_reasons = _identity_reasons(item, rule)
        if identity_reasons:
            requests.append(
                ReviewRequest(
                    target_id=target.id,
                    subject_ids=tuple(candidate.id for candidate in mine),
                    reasons=identity_reasons,
                )
            )

    output_ids = tuple(
        record.id for group in (targets, detections, candidates, requests) for record in group
    )
    operation = Operation(
        kind=OperationKind.DETECTION,
        producer=_SDK_PRODUCER,
        provider=checked.provider,
        model=checked.model,
        input_ids=(media.id,),
        output_ids=output_ids,
        renditions=(checked_rendition,),
        task_sha256=compute_task_sha256(
            task,
            workflow_name=workflow_name,
            workflow_version=workflow_version,
            rendition_policy=checked_rendition.policy,
        ),
        confidence_rule=rule,
    )
    return NormalizedDetections(
        targets=tuple(targets),
        detections=tuple(detections),
        candidates=tuple(candidates),
        review_requests=tuple(requests),
        operation=operation,
    )
