"""Errors raised by the checkpoints layer.

Every failure of ``apply_reviews`` that the layer reports on purpose raises
``CheckpointError``, which carries a stable, machine-readable ``code`` from
``CheckpointErrorCode``. Applications should branch on ``code``, not on the
message text.

Messages are fixed text chosen by the code. They never include identifiers,
reviewer names, labels or any other value from the checkpoint or the batch.
Errors are raised without a cause and without a context, so the exception
chain carries no Pydantic validation error, whose text repeats input values.
"""

from enum import StrEnum
from types import MappingProxyType

from shapein3d.core.exceptions import ShapeIn3DError


class CheckpointErrorCode(StrEnum):
    """Why a checkpoint operation failed. The values are stable identifiers."""

    CHECKPOINT_INCOMPATIBLE = "checkpoint_incompatible"
    """The checkpoint belongs to a workflow name or version this SDK cannot apply reviews to."""

    REVIEW_CONFLICT = "review_conflict"
    """A review, or a replacement, has the same identifier as a record that is already
    in the checkpoint or earlier in the batch, but its content is different."""

    REQUEST_ALREADY_RESOLVED = "request_already_resolved"
    """A review with a new identifier answers a (request, subject) pair that another
    review has already answered, in the checkpoint or earlier in the batch."""

    IDENTITY_CONFLICT = "identity_conflict"
    """Applying the batch would leave a target with more than one selected candidate."""

    INVALID_REVIEW_BATCH = "invalid_review_batch"
    """The batch breaks another rule: a replacement is missing, unused, shared or already
    recorded, or the checkpoint that results would not be a valid AnalysisResult
    (rules A1 to A14) or WorkflowCheckpoint."""


_MESSAGES = MappingProxyType(
    {
        CheckpointErrorCode.CHECKPOINT_INCOMPATIBLE: (
            "The checkpoint's workflow name or version is not supported."
        ),
        CheckpointErrorCode.REVIEW_CONFLICT: (
            "A review or replacement has the identifier of an existing record but different content."
        ),
        CheckpointErrorCode.REQUEST_ALREADY_RESOLVED: (
            "A review request has already been answered for a subject of the batch."
        ),
        CheckpointErrorCode.IDENTITY_CONFLICT: (
            "The batch would leave a target with more than one selected candidate."
        ),
        CheckpointErrorCode.INVALID_REVIEW_BATCH: "The review batch is not valid for this checkpoint.",
    }
)
"""Fixed message for each code. None of them contains input values."""


class CheckpointError(ShapeIn3DError):
    """A checkpoint operation failed for the reason given by ``code``.

    Attributes:
        code: Why the operation failed.

    The message is fixed by the code and contains no input values; see the
    module documentation.
    """

    def __init__(self, code: CheckpointErrorCode) -> None:
        """Create an error for code.

        Args:
            code: A ``CheckpointErrorCode`` member or its string value.

        Raises:
            ValueError: If code is not a checkpoint error code.
        """
        self.code = CheckpointErrorCode(code)
        super().__init__(_MESSAGES[self.code])

    def __reduce__(self) -> tuple[type["CheckpointError"], tuple[CheckpointErrorCode]]:
        # Rebuild from the code, so pickled errors keep their code.
        return (type(self), (self.code,))
