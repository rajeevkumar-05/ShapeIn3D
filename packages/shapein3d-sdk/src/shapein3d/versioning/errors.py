"""Errors raised by the versioning layer.

Every failure of ``append_revisions`` that is reported on purpose raises
``VersioningError``, which carries a stable, machine-readable ``code`` from
``VersioningErrorCode``. Applications should branch on ``code``, not on the
message text.

Messages are fixed text chosen by the code. They never include identifiers,
digests, summaries or any other value from the history or the batch. Errors are
raised without a cause and without a context, so the exception chain carries no
Pydantic validation error, whose text repeats input values.
"""

from enum import StrEnum
from types import MappingProxyType

from shapein3d.core.exceptions import ShapeIn3DError


class VersioningErrorCode(StrEnum):
    """Why a versioning operation failed. The values are stable identifiers."""

    REVISION_CONFLICT = "revision_conflict"
    """A revision has the identifier of a revision already in the history (or earlier
    in the batch), but its content is different."""

    STALE_REVISION = "stale_revision"
    """A revision with a new identifier takes a position that the history already
    holds, so another writer got there first."""

    SEQUENCE_CONFLICT = "sequence_conflict"
    """The caller's expected sequence is not the history's sequence, or a revision
    skips ahead of the next position."""

    INVALID_REVISION_BATCH = "invalid_revision_batch"
    """The batch breaks another rule: a revision of a different asset, a wrong parent,
    or a history that would not satisfy the AssetHistory contract."""


_MESSAGES = MappingProxyType(
    {
        VersioningErrorCode.REVISION_CONFLICT: (
            "A revision has the identifier of an existing revision but different content."
        ),
        VersioningErrorCode.STALE_REVISION: (
            "A revision takes a position that the history already holds."
        ),
        VersioningErrorCode.SEQUENCE_CONFLICT: (
            "The history's sequence is not the one the caller expected."
        ),
        VersioningErrorCode.INVALID_REVISION_BATCH: (
            "The revision batch is not valid for this history."
        ),
    }
)
"""Fixed message for each code. None of them contains input values."""


class VersioningError(ShapeIn3DError):
    """A versioning operation failed for the reason given by ``code``.

    Attributes:
        code: Why the operation failed.

    The message is fixed by the code and contains no input values; see the
    module documentation.
    """

    def __init__(self, code: VersioningErrorCode) -> None:
        """Create an error for code.

        Args:
            code: A ``VersioningErrorCode`` member or its string value.

        Raises:
            ValueError: If code is not a versioning error code.
        """
        self.code = VersioningErrorCode(code)
        super().__init__(_MESSAGES[self.code])

    def __reduce__(self) -> tuple[type["VersioningError"], tuple[VersioningErrorCode]]:
        # Rebuild from the code, so pickled errors keep their code.
        return (type(self), (self.code,))
