"""Checkpoints: moving a saved workflow state forward.

- ``apply_reviews``: apply a batch of reviews, with their replacement records,
  to a ``WorkflowCheckpoint``, all or nothing, and return the next checkpoint.
  It adds one review operation, appends to the history and never edits it, and
  skips reviews that are already recorded.
- ``CheckpointError`` and ``CheckpointErrorCode``: the safe failures.

The SDK does not store, sign or load checkpoints. Applications keep them and
should compare ``WorkflowCheckpoint.sequence`` when they save one, so that two
reviewers cannot overwrite each other. See ``shapein3d.checkpoints.reviews``.
"""

from shapein3d.checkpoints.errors import CheckpointError, CheckpointErrorCode
from shapein3d.checkpoints.reviews import apply_reviews

__all__ = [
    "CheckpointError",
    "CheckpointErrorCode",
    "apply_reviews",
]
