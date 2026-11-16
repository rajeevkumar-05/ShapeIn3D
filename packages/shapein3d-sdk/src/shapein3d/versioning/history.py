"""Appending revisions to an asset's history, all or nothing.

``append_revisions`` takes an ``AssetHistory`` and a batch of ``AssetRevision``
records and returns the next history. It is synchronous and pure: it reads no
clock, storage or network, and changes none of its arguments. Storing the history
belongs to the application.

Atomic batches
--------------
A batch is all or nothing. The next history is built from new immutable tuples
and validated as a whole, and only then returned. Any failure raises and returns
nothing, so there is never a partly applied batch, and the history passed in is
the same after every failed call.

Append-only
-----------
Every revision already in the history stays as it is, in order, as a prefix of
the result. A revision can only be added at the end, so a recorded revision can
never be replaced, edited, reordered or removed through this function.

Replay and conflicts
--------------------
A revision whose ``id`` is already in the history, with identical content, is
skipped. A batch in which every revision is skipped, including an empty batch,
changes nothing: the history that was passed in is returned itself, with the same
sequence. The same ``id`` with other content raises ``revision_conflict``.

The next revision must have ``sequence`` equal to the history's ``sequence`` plus
one. For a revision with a new ``id``:

- A sequence that the history already holds (equal to or below its sequence, or
  one that an earlier revision of the batch took) means another writer appended
  first: ``stale_revision``.
- A sequence that skips ahead of the next position raises ``sequence_conflict``.

Compare-and-swap
----------------
``expected_sequence`` is the sequence the caller last saw. When it is given and
the batch has at least one new revision, it must equal the history's current
sequence, otherwise ``sequence_conflict`` is raised and nothing is appended. It is
the same check an application's store makes when it saves the result. A replay
of revisions that are already recorded is not an error even if
``expected_sequence`` is out of date, because it changes nothing.

Everything else that is wrong, such as a revision that does not satisfy the
``AssetRevision`` contract (one changed with ``model_copy(update=...)``), a
revision of another asset, a revision that does not name the previous one as its
parent, or a result that would not satisfy ``AssetHistory`` (the generated-asset
operation rule, a repeated operation identifier, a changed asset kind), raises
``invalid_revision_batch``. Where several things are wrong, the first failing
check is reported, in this order: invalid revision, revision conflict,
compare-and-swap, then for each new revision in order its asset, its stale or
skipped sequence, and finally the rules of ``AssetHistory``.

Errors
------
- ``TypeError`` for arguments of the wrong type, including a single
  ``AssetRevision`` where a collection is expected.
- ``VersioningError`` with a ``VersioningErrorCode``. Messages are fixed, and the
  errors have no cause and no context.
- ``pydantic.ValidationError`` when the history passed in is not valid, for
  example one changed with ``model_copy(update=...)``. It is checked first.
"""

from collections.abc import Iterable, Mapping
from uuid import UUID

from pydantic import BaseModel, ValidationError

from shapein3d.contracts import AssetHistory, AssetRevision
from shapein3d.versioning.errors import VersioningError, VersioningErrorCode


def _revisions(value: object) -> tuple[AssetRevision, ...]:
    """Return the batch as a tuple, each item checked to be an ``AssetRevision``.

    A Pydantic model is itself iterable, so a single record would otherwise be
    read as its fields. Text, bytes and mappings are rejected for the same reason.
    """
    if isinstance(value, (str, bytes, bytearray, Mapping, BaseModel)) or not isinstance(value, Iterable):
        raise TypeError(f"revisions must be an iterable of AssetRevision records, got {type(value).__name__}")
    items = tuple(value)
    for item in items:
        if not isinstance(item, AssetRevision):
            raise TypeError(f"revisions must contain only AssetRevision records, got {type(item).__name__}")
    return items


def _revalidated(batch: tuple[AssetRevision, ...]) -> tuple[AssetRevision, ...]:
    """Validate every revision again, so one changed without validation is rejected.

    The ``ValidationError`` is not attached to the error that is raised, because it
    repeats the input values.
    """
    checked: list[AssetRevision] = []
    valid = True
    for revision in batch:
        try:
            checked.append(AssetRevision.model_validate(revision))
        except ValidationError:
            valid = False
            break
    if not valid:
        raise VersioningError(VersioningErrorCode.INVALID_REVISION_BATCH)
    return tuple(checked)


def _same(first: AssetRevision, second: AssetRevision) -> bool:
    """Whether two revisions have equal content in every field."""
    return first.model_dump() == second.model_dump()


def append_revisions(
    history: AssetHistory,
    revisions: Iterable[AssetRevision],
    *,
    expected_sequence: int | None = None,
) -> AssetHistory:
    """Append a batch of revisions to a history, all or nothing.

    See the module documentation for the rules. A batch that changes nothing
    returns ``history`` itself.

    Args:
        history: The history to continue. Not changed.
        revisions: The revisions to append, in order.
        expected_sequence: The sequence the caller last saw, or None to skip the
            compare-and-swap check.

    Returns:
        ``history`` when every revision was already recorded, otherwise a new,
        validated ``AssetHistory``.

    Raises:
        TypeError: If an argument has the wrong type.
        VersioningError: With code ``revision_conflict``, ``stale_revision``,
            ``sequence_conflict`` or ``invalid_revision_batch``.
        ValueError: If ``expected_sequence`` is negative.
        pydantic.ValidationError: If ``history`` is not valid.
    """
    if not isinstance(history, AssetHistory):
        raise TypeError(f"history must be an AssetHistory, got {type(history).__name__}")
    batch = _revisions(revisions)
    if expected_sequence is not None:
        if type(expected_sequence) is not int:
            raise TypeError(f"expected_sequence must be an int or None, got {type(expected_sequence).__name__}")
        if expected_sequence < 0:
            raise ValueError("expected_sequence must not be negative")
    current = AssetHistory.model_validate(history)
    batch = _revalidated(batch)

    recorded: dict[UUID, AssetRevision] = {revision.id: revision for revision in current.revisions}
    fresh: list[AssetRevision] = []
    for revision in batch:
        known = recorded.get(revision.id)
        if known is not None:
            if not _same(known, revision):
                raise VersioningError(VersioningErrorCode.REVISION_CONFLICT)
            continue
        recorded[revision.id] = revision
        fresh.append(revision)
    if not fresh:
        return history

    if expected_sequence is not None and expected_sequence != current.sequence:
        raise VersioningError(VersioningErrorCode.SEQUENCE_CONFLICT)

    length = current.sequence
    for revision in fresh:
        if revision.metadata.asset_id != current.asset_id:
            raise VersioningError(VersioningErrorCode.INVALID_REVISION_BATCH)
        if revision.sequence <= length:
            raise VersioningError(VersioningErrorCode.STALE_REVISION)
        if revision.sequence > length + 1:
            raise VersioningError(VersioningErrorCode.SEQUENCE_CONFLICT)
        length += 1

    result: AssetHistory | None = None
    try:
        result = AssetHistory(
            asset_id=current.asset_id,
            sequence=length,
            revisions=current.revisions + tuple(fresh),
        )
    except ValidationError:
        # Raised after this block: a validation error repeats the input values.
        pass
    if result is None:
        raise VersioningError(VersioningErrorCode.INVALID_REVISION_BATCH)
    return result
