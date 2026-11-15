"""Workflow checkpoint contracts: the saved state of a workflow that can pause.

A WorkflowCheckpoint is a snapshot of one workflow run. It holds the task that
was asked, the confidence policy that was applied and the AnalysisResult built
so far, plus the workflow's identity, a sequence number, a status and the steps
that have completed. An application stores it as JSON, for example while it
waits for a person to answer review requests, and reads it back to continue.

This module defines the data only. It does not run workflows, apply reviews,
store checkpoints or authenticate them. Storage stays with the application.

What a checkpoint holds
-----------------------
Only validated contracts: the embedded AnalysisTask, ConfidencePolicy and
AnalysisResult already exclude provider objects, credentials and media bytes.
The checkpoint adds no field that could hold file paths, URLs, database
connections or other application objects, and it forbids unknown fields.
Applications must still not place secrets in the free text of an
AnalysisTask, which is stored here exactly as it is stored in a task.

Completed steps
---------------
A CompletedStep names a workflow step, ``detect`` or ``review``, and the
identifiers of the operations that carried it out. Every identifier must name
an operation in ``analysis.operations``, and the operation's kind must fit the
step: a ``detect`` step names only ``detection`` operations and a ``review``
step names only ``review`` operations. AnalysisResult already checks the
operations themselves.

Pending review requests
-----------------------
``pending_review_requests`` is a read-only property computed from
``analysis``. It is not a field, so it is not serialized and cannot be
supplied or stored separately, and it cannot disagree with the analysis. A
ReviewRequest is pending until every subject in its ``subject_ids`` has a
Review whose ``request_id`` is that request's ``id`` and whose ``subject_id``
is that subject. A review without a ``request_id`` resolves nothing, and a
review of one subject does not resolve the others. The result keeps the order
of ``analysis.review_requests``.

Integrity rules
---------------
The embedded contracts are validated first, so an invalid task, policy or
analysis is reported as that contract's error and these rules are not checked
until it is fixed. AnalysisResult rules A1 to A14 are never repeated here. The
rules that remain compare the parts with one another:

C1  Every operation id of every completed step names an operation of
    ``analysis.operations``, and that operation's kind fits the step name:
    ``detect`` with ``detection``, ``review`` with ``review``. An id that
    names no operation is reported once, as missing; its kind is not compared.
C2  A checkpoint with status ``awaiting_review`` has at least one pending
    review request.
C3  A checkpoint with status ``completed`` has no pending review request.
C4  For workflow ``detection`` version 1, the analysis has exactly one media
    input, ``completed_steps`` has exactly one ``detect`` step, and every
    ``review`` step comes after the ``detect`` step in ``completed_steps``
    order. Any number of ``review`` steps may follow. When there are several
    ``detect`` steps, which is already reported, the first one is the
    reference for the order. Other workflows, including ``detection`` with
    another version, are not subject to C4.

Problems are collected and reported together as one error of type
``workflow_checkpoint_integrity``, with the same structure as
``analysis_result_integrity``: its context holds ``count`` and ``issues``, a
list ordered by rule and, within a rule, by the order of the checks and then
by position in ``completed_steps``. Each issue has ``rule``, ``collection``,
``index``, ``id``, ``field``, ``value`` and ``detail``, and every value is
JSON-serializable. The collection is ``completed_steps`` for C1 and for a
``review`` step that comes too early under C4, and ``checkpoint`` for C2, C3
and the counts of C4. Issues about a checkpoint carry the checkpoint's own
``id``.

Sequence
--------
``sequence`` is the number of the checkpoint within one run. A first
checkpoint has sequence 0. The contract checks that the value is a
nonnegative integer. It cannot check that a checkpoint follows the one before
it, because it never sees earlier checkpoints. Applications that save
checkpoints concurrently should use ``sequence`` for compare-and-swap in their
own storage.

Schema version
--------------
``schema_version`` identifies the structure of the serialized checkpoint. It
is independent of the AnalysisResult's own ``schema_version``. It is required
and has no default, so it is always serialized, including with
``exclude_defaults=True``, and a document that omits it is rejected instead of
being read as version 1. Version 1 is the only version. It must be the
integer 1; ``true`` and ``1.0`` are rejected, although they compare equal to 1.

A change that keeps every previously valid document valid, such as a new
optional field with a default, may stay in version 1. A change that makes a
valid document invalid or changes what a field means needs version 2 and a
migration plan. This module has no migration code.

Trust
-----
Validation shows that a document is well formed and consistent. It does not
show who wrote it. A checkpoint is not signed or authenticated.
"""

from typing import Any, Literal, Self
from uuid import UUID

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from shapein3d.contracts._base import ContractModel, Identifier, NonEmptyStr
from shapein3d.contracts.analysis import AnalysisResult
from shapein3d.contracts.measurement_set import _issue
from shapein3d.contracts.reviews import ReviewRequest
from shapein3d.contracts.tasks import AnalysisTask, ConfidencePolicy
from shapein3d.contracts.units import OperationKind

_DETECTION_WORKFLOW = "detection"
_DETECTION_WORKFLOW_VERSION = 1
"""Identity of the one workflow whose shape the checkpoint checks (rule C4)."""

_STEP_OPERATION_KIND = {
    "detect": OperationKind.DETECTION,
    "review": OperationKind.REVIEW,
}
"""The kind of operation each step name may name (rule C1)."""


def _pending_review_requests(analysis: AnalysisResult) -> tuple[ReviewRequest, ...]:
    """Return the requests that still have a subject without a citing review."""
    answered = {
        (review.request_id, review.subject_id)
        for review in analysis.reviews
        if review.request_id is not None
    }
    return tuple(
        request
        for request in analysis.review_requests
        if any((request.id, subject_id) not in answered for subject_id in request.subject_ids)
    )


class CompletedStep(ContractModel):
    """One completed workflow step and the operations that carried it out.

    ``name`` is ``detect`` or ``review``. ``operation_ids`` lists at least one
    operation, without duplicates. Whether they name operations of the
    checkpoint's analysis is checked by WorkflowCheckpoint.
    """

    name: Literal["detect", "review"] = Field(
        description="Name of the completed step: 'detect' or 'review'. No other name is accepted."
    )
    operation_ids: tuple[UUID, ...] = Field(
        min_length=1,
        description=(
            "Identifiers of the operations that carried out this step, at least "
            "one and without duplicates. Each names an operation in the "
            "checkpoint's analysis."
        ),
    )

    @field_validator("operation_ids")
    @classmethod
    def _reject_duplicate_operations(cls, value: tuple[UUID, ...]) -> tuple[UUID, ...]:
        if len(set(value)) != len(value):
            raise ValueError("operation_ids must not contain duplicates")
        return value


class WorkflowCheckpoint(ContractModel):
    """The saved state of one workflow run.

    See the module documentation for the integrity rules, the derived
    ``pending_review_requests``, the sequence number and the schema version.
    Every field except ``id`` is required, so a serialized checkpoint always
    holds its complete state. ``id`` is generated when omitted.
    """

    schema_version: Literal[1] = Field(
        description=(
            "Version of the WorkflowCheckpoint structure. Required; 1 is the "
            "only version. Consumers must reject versions they do not support."
        )
    )
    id: Identifier
    workflow_name: NonEmptyStr = Field(
        description="Name of the workflow that produced the checkpoint, such as 'detection'."
    )
    workflow_version: int = Field(
        strict=True,
        ge=1,
        description="Version of the workflow, an integer of at least 1.",
    )
    sequence: int = Field(
        strict=True,
        ge=0,
        description=(
            "Position of this checkpoint within its run, an integer of at least "
            "0. A first checkpoint has sequence 0. Required. Applications can "
            "use it for compare-and-swap when they store checkpoints."
        ),
    )
    status: Literal["awaiting_review", "completed"] = Field(
        description=(
            "'awaiting_review': at least one review request is pending. "
            "'completed': no review request is pending."
        )
    )
    completed_steps: tuple[CompletedStep, ...] = Field(
        description=(
            "The steps completed so far, in the order they completed. Each names "
            "operations of the analysis. Required, and may be empty for a "
            "workflow that has no shape rule."
        )
    )
    task: AnalysisTask = Field(description="What the workflow was asked to do.")
    confidence_policy: ConfidencePolicy = Field(
        description="The confidence rules that decide when a person is asked to review."
    )
    analysis: AnalysisResult = Field(
        description="Everything the workflow has recorded so far."
    )

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_integer_version(cls, value: Any) -> Any:
        # Literal[1] alone accepts True and 1.0, because they equal 1. They
        # are reported with the same error type as any other wrong version.
        if isinstance(value, bool) or not isinstance(value, int):
            raise PydanticCustomError("literal_error", "Input should be 1", {"expected": "1"})
        return value

    @property
    def pending_review_requests(self) -> tuple[ReviewRequest, ...]:
        """The review requests of ``analysis`` that still need answers.

        Computed on every access from ``analysis`` and never stored. A request
        is pending until every subject has a review that cites it. The order
        is that of ``analysis.review_requests``.
        """
        return _pending_review_requests(self.analysis)

    @model_validator(mode="after")
    def _check_integrity(self) -> Self:
        issues = self._operation_issues()
        issues.extend(self._status_issues())
        issues.extend(self._detection_workflow_issues())
        if issues:
            raise PydanticCustomError(
                "workflow_checkpoint_integrity",
                "WorkflowCheckpoint has {count} integrity issue(s): {summary}",
                {
                    "count": len(issues),
                    "summary": "; ".join(
                        f"{issue['rule']} {issue['collection']}[{issue['index']}]: "
                        f"{issue['detail']}"
                        for issue in issues
                    ),
                    "issues": issues,
                },
            )
        return self

    def _operation_issues(self) -> list[dict[str, Any]]:
        """C1: every completed operation id names an operation of the analysis,
        and the operation's kind fits the step.

        The kind is compared only for an id that names an operation, so an
        unknown id gives one issue, not two.
        """
        kinds = {operation.id: operation.kind for operation in self.analysis.operations}
        issues: list[dict[str, Any]] = []
        for index, step in enumerate(self.completed_steps):
            expected = _STEP_OPERATION_KIND[step.name]
            for position, operation_id in enumerate(step.operation_ids):
                kind = kinds.get(operation_id)
                if kind is None:
                    issues.append(
                        _issue(
                            "C1", "completed_steps", index, self.id,
                            f"operation_ids[{position}]", str(operation_id),
                            f"operation_ids[{position}] {operation_id} of the "
                            f"'{step.name}' step does not name an operation in "
                            "analysis.operations",
                        )
                    )
                elif kind is not expected:
                    issues.append(
                        _issue(
                            "C1", "completed_steps", index, self.id,
                            f"operation_ids[{position}]", str(operation_id),
                            f"operation_ids[{position}] {operation_id} of the "
                            f"'{step.name}' step names a {kind.value} operation; a "
                            f"'{step.name}' step needs {expected.value} operations",
                        )
                    )
        return issues

    def _status_issues(self) -> list[dict[str, Any]]:
        """C2 and C3: the status agrees with the pending review requests."""
        pending = self.pending_review_requests
        if self.status == "awaiting_review" and not pending:
            return [
                _issue(
                    "C2", "checkpoint", 0, self.id, "status", self.status,
                    "status 'awaiting_review' needs at least one pending review request, "
                    "but every review request in the analysis is resolved",
                )
            ]
        if self.status == "completed" and pending:
            return [
                _issue(
                    "C3", "checkpoint", 0, self.id, "status", self.status,
                    f"status 'completed' needs no pending review request, but "
                    f"{len(pending)} are pending: "
                    + ", ".join(str(request.id) for request in pending),
                )
            ]
        return []

    def _detection_workflow_issues(self) -> list[dict[str, Any]]:
        """C4: the shape of detection workflow version 1."""
        if (
            self.workflow_name != _DETECTION_WORKFLOW
            or self.workflow_version != _DETECTION_WORKFLOW_VERSION
        ):
            return []
        issues: list[dict[str, Any]] = []
        media_count = len(self.analysis.media_inputs)
        if media_count != 1:
            issues.append(
                _issue(
                    "C4", "checkpoint", 0, self.id, "analysis.media_inputs", media_count,
                    "workflow 'detection' version 1 needs exactly one media input, "
                    f"got {media_count}",
                )
            )
        detect_count = sum(1 for step in self.completed_steps if step.name == "detect")
        if detect_count != 1:
            issues.append(
                _issue(
                    "C4", "checkpoint", 0, self.id, "completed_steps", detect_count,
                    "workflow 'detection' version 1 needs exactly one completed "
                    f"'detect' step, got {detect_count}",
                )
            )
        first_detect = next(
            (index for index, step in enumerate(self.completed_steps) if step.name == "detect"),
            None,
        )
        if first_detect is not None:
            # Every step before the first detect step is a review step.
            for index in range(first_detect):
                issues.append(
                    _issue(
                        "C4", "completed_steps", index, self.id, "name", "review",
                        f"workflow 'detection' version 1 needs every 'review' step after "
                        f"the 'detect' step, but completed_steps[{index}] is a 'review' "
                        f"step before the 'detect' step at completed_steps[{first_detect}]",
                    )
                )
        return issues
