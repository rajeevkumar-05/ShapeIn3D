"""Apply a batch of reviews to a workflow checkpoint.

``apply_reviews`` takes a ``WorkflowCheckpoint``, a batch of ``Review`` records
and the replacement ``Candidate`` and ``Detection`` records those reviews name,
and returns the next checkpoint. It is synchronous and pure: it reads no clock,
storage or network, calls no provider and changes none of its arguments.
Storing the checkpoint belongs to the application.

Atomic batches
--------------
A batch is all or nothing. The next state is built from new immutable tuples,
the complete ``AnalysisResult`` (rules A1 to A14) and ``WorkflowCheckpoint``
are validated, and only then is the result returned. Any failure raises and
returns nothing, so there is never a partly applied batch, and the checkpoint
passed in is the same after every failed call.

Identity and idempotency
------------------------
A review that is already in the checkpoint, with the same identifier and the
same content, is skipped. Content means every field of the review and, when it
names a replacement, the replacement record, which must be supplied again and
must equal the recorded one. The same identifier with other content raises
``review_conflict``. A review with a new identifier that answers a
(``request_id``, ``subject_id``) pair that a recorded review or an earlier
review of the batch has answered raises ``request_already_resolved``. A review
without a ``request_id`` answers no request, so it is never in that conflict.

A batch in which every review is skipped is a no-op: the checkpoint that was
passed in is returned as it is, with the same sequence, status and steps, and no
operation is created. A batch with no reviews at all is also a no-op.

Replacements
------------
``replacements`` holds the ``Candidate`` and ``Detection`` records that
reviews name in ``replacement_id``. A replacement for a review that is applied
becomes an output of the new review operation and is appended to the matching
tuple. Every named replacement must be supplied, every supplied replacement
must be named by exactly one review, and a replacement must not already be in
the checkpoint unless it belongs to a skipped review and is identical. Its type,
target and media, the rule that only a rejection may have one, and whether it is
a human candidate (no rank, no confidence) are checked by ``AnalysisResult``
(rules A10, A13 and A14), which this function does not repeat.

The new operation
-----------------
A changed batch adds exactly one ``review`` operation. Its inputs are the
subject of each applied review and its request, if any, each once and in order
of first appearance, and nothing else. Its outputs are the applied reviews
followed by their replacements. It has no provider, model, task digest,
confidence rule or rendition, and no timestamps. Its producer is
``shapein3d.checkpoints.apply_reviews``, the name the contract fixtures use,
with no version, because this package may not import the root package.

The checkpoint that results
---------------------------
Everything already recorded stays as it was: each tuple of the old analysis is
an unchanged prefix of the new one, and the original detection operation and
step are untouched. ``sequence`` goes up by exactly one. A ``review`` step that
names the new operation is appended to ``completed_steps``, which the
detection workflow allows any number of times. ``status`` is ``completed`` when
no review request is pending and ``awaiting_review`` otherwise. The checkpoint
keeps its ``id``, task and confidence policy.

Errors
------
- ``TypeError`` for arguments of the wrong type, including a single ``Review``
  or ``Candidate`` where a collection is expected.
- ``CheckpointError`` with a ``CheckpointErrorCode``: ``checkpoint_incompatible``
  for a workflow other than ``detection`` version 1, ``review_conflict``,
  ``request_already_resolved``, ``identity_conflict`` for a batch that would leave
  a target with two selected candidates, and ``invalid_review_batch`` for any
  other failure, including a replacement that is missing, unused, shared or
  already recorded and any break of rules A1 to A14. When the proposed state
  breaks several rules and one of them is the selected-candidate rule,
  ``identity_conflict`` is reported. The messages are fixed and the errors have
  no cause and no context.
- ``pydantic.ValidationError`` when the checkpoint passed in is not valid, for
  example one changed with ``model_copy(update=...)``. It is checked first.

Concurrent writers
------------------
The function cannot see other writers. Applications that save checkpoints
should compare ``sequence`` when they store the result, and reject the write if
the stored checkpoint has moved on, then apply the reviews again to the newer
checkpoint.
"""

from collections.abc import Iterable, Mapping
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ValidationError

from shapein3d.checkpoints.errors import CheckpointError, CheckpointErrorCode
from shapein3d.contracts import (
    AnalysisResult,
    Candidate,
    CompletedStep,
    Detection,
    Operation,
    OperationKind,
    ProducerInfo,
    Review,
    WorkflowCheckpoint,
)
from shapein3d.contracts.checkpoint import _pending_review_requests

_WORKFLOW_NAME = "detection"
_WORKFLOW_VERSION = 1
_PRODUCER = ProducerInfo(name="shapein3d.checkpoints.apply_reviews", version=None)
"""The component recorded as the producer of the review operation."""

_Replacement = Candidate | Detection


def _items(value: object, name: str, types: tuple[type, ...], what: str) -> tuple[Any, ...]:
    """Return the items of a collection argument, each checked to be one of ``types``.

    A Pydantic model is itself iterable, so a single record would otherwise be
    read as its fields. Text, bytes and mappings are rejected for the same reason.
    """
    if isinstance(value, (str, bytes, bytearray, Mapping, BaseModel)) or not isinstance(value, Iterable):
        raise TypeError(f"{name} must be an iterable of {what}, got {type(value).__name__}")
    items = tuple(value)
    for item in items:
        if not isinstance(item, types):
            raise TypeError(f"{name} must contain only {what}, got {type(item).__name__}")
    return items


def _same(first: BaseModel, second: BaseModel) -> bool:
    """Whether two records are of one type and have equal content."""
    return type(first) is type(second) and first.model_dump() == second.model_dump()


def _failure_code(error: ValidationError) -> CheckpointErrorCode:
    """The error code for a failed validation of the proposed state.

    A rule A14 issue on ``candidates.target_id`` is the report that a target has
    more than one selected candidate. Everything else is an invalid batch.
    """
    for item in error.errors(include_input=False):
        issues = (item.get("ctx") or {}).get("issues")
        if not isinstance(issues, list):
            continue
        for issue in issues:
            if (
                isinstance(issue, dict)
                and issue.get("rule") == "A14"
                and issue.get("collection") == "candidates"
                and issue.get("field") == "target_id"
            ):
                return CheckpointErrorCode.IDENTITY_CONFLICT
    return CheckpointErrorCode.INVALID_REVIEW_BATCH


def apply_reviews(
    checkpoint: WorkflowCheckpoint,
    reviews: Iterable[Review],
    *,
    replacements: Iterable[Candidate | Detection] = (),
) -> WorkflowCheckpoint:
    """Apply a batch of reviews to a checkpoint, all or nothing.

    See the module documentation for the rules. A batch that changes nothing
    returns ``checkpoint`` itself.

    Args:
        checkpoint: The checkpoint to continue from. Not changed.
        reviews: The reviews to apply, in order. The order is the collection
            order of the new reviews, which decides which review of a record is
            the latest.
        replacements: The replacement candidates and detections that the
            reviews name in ``replacement_id``.

    Returns:
        ``checkpoint`` when every review was already recorded, otherwise a new,
        validated ``WorkflowCheckpoint`` with the next sequence number.

    Raises:
        TypeError: If an argument has the wrong type.
        CheckpointError: With code ``checkpoint_incompatible``,
            ``review_conflict``, ``request_already_resolved``,
            ``identity_conflict`` or ``invalid_review_batch``.
        pydantic.ValidationError: If ``checkpoint`` is not valid.
    """
    if not isinstance(checkpoint, WorkflowCheckpoint):
        raise TypeError(f"checkpoint must be a WorkflowCheckpoint, got {type(checkpoint).__name__}")
    batch: tuple[Review, ...] = _items(reviews, "reviews", (Review,), "Review records")
    supplied_records: tuple[_Replacement, ...] = _items(
        replacements, "replacements", (Candidate, Detection), "Candidate or Detection records"
    )
    if checkpoint.workflow_name != _WORKFLOW_NAME or checkpoint.workflow_version != _WORKFLOW_VERSION:
        raise CheckpointError(CheckpointErrorCode.CHECKPOINT_INCOMPATIBLE)
    current = WorkflowCheckpoint.model_validate(checkpoint)

    analysis = current.analysis
    recorded_reviews = {review.id: review for review in analysis.reviews}
    answered = {
        (review.request_id, review.subject_id)
        for review in analysis.reviews
        if review.request_id is not None
    }
    recorded_records: dict[UUID, _Replacement] = {
        record.id: record for record in (*analysis.candidates, *analysis.detections)
    }

    supplied: dict[UUID, _Replacement] = {}
    for record in supplied_records:
        if record.id in supplied:
            raise CheckpointError(CheckpointErrorCode.INVALID_REVIEW_BATCH)
        supplied[record.id] = record

    applied: list[Review] = []
    seen: dict[UUID, Review] = {}
    new_pairs: set[tuple[UUID, UUID]] = set()
    named_by: dict[UUID, UUID] = {}
    for review in batch:
        known = recorded_reviews.get(review.id)
        if known is None:
            known = seen.get(review.id)
        if known is not None and not _same(known, review):
            raise CheckpointError(CheckpointErrorCode.REVIEW_CONFLICT)

        replacement_id = review.replacement_id
        if replacement_id is not None:
            replacement = supplied.get(replacement_id)
            if replacement is None or named_by.setdefault(replacement_id, review.id) != review.id:
                raise CheckpointError(CheckpointErrorCode.INVALID_REVIEW_BATCH)
            recorded = recorded_records.get(replacement_id)
            # An identical record that is already recorded belongs to a skipped
            # review. For a review that is applied, AnalysisResult rejects it,
            # because a record is the output of at most one operation (A1, A11).
            if recorded is not None and not _same(recorded, replacement):
                raise CheckpointError(CheckpointErrorCode.REVIEW_CONFLICT)

        if known is not None:
            continue
        if review.request_id is not None:
            pair = (review.request_id, review.subject_id)
            if pair in answered or pair in new_pairs:
                raise CheckpointError(CheckpointErrorCode.REQUEST_ALREADY_RESOLVED)
            new_pairs.add(pair)
        seen[review.id] = review
        applied.append(review)

    if set(supplied) - set(named_by):
        raise CheckpointError(CheckpointErrorCode.INVALID_REVIEW_BATCH)
    if not applied:
        return checkpoint

    new_replacements = [
        supplied[review.replacement_id] for review in applied if review.replacement_id is not None
    ]
    inputs: list[UUID] = []
    for review in applied:
        for record_id in (review.subject_id, review.request_id):
            if record_id is not None and record_id not in inputs:
                inputs.append(record_id)
    outputs = [review.id for review in applied] + [record.id for record in new_replacements]

    result: WorkflowCheckpoint | None = None
    failure: CheckpointErrorCode | None = None
    try:
        operation = Operation(
            kind=OperationKind.REVIEW,
            producer=_PRODUCER,
            input_ids=tuple(inputs),
            output_ids=tuple(outputs),
        )
        updated = AnalysisResult.model_validate(
            analysis.model_copy(
                update={
                    "candidates": analysis.candidates
                    + tuple(record for record in new_replacements if isinstance(record, Candidate)),
                    "detections": analysis.detections
                    + tuple(record for record in new_replacements if isinstance(record, Detection)),
                    "reviews": analysis.reviews + tuple(applied),
                    "operations": analysis.operations + (operation,),
                }
            )
        )
        result = WorkflowCheckpoint(
            schema_version=1,
            id=current.id,
            workflow_name=current.workflow_name,
            workflow_version=current.workflow_version,
            sequence=current.sequence + 1,
            status="awaiting_review" if _pending_review_requests(updated) else "completed",
            completed_steps=current.completed_steps
            + (CompletedStep(name="review", operation_ids=(operation.id,)),),
            task=current.task,
            confidence_policy=current.confidence_policy,
            analysis=updated,
        )
    except ValidationError as error:
        # Only record the outcome here. The error is raised after this block,
        # so the ValidationError, which repeats the input values, is neither
        # its cause nor its context.
        failure = _failure_code(error)
    if failure is not None or result is None:
        raise CheckpointError(failure or CheckpointErrorCode.INVALID_REVIEW_BATCH)
    return result
