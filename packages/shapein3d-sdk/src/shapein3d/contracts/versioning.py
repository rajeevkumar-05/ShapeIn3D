"""Versioning contracts: immutable revisions of an asset and their history.

An ``AssetRevision`` records one state of one asset: which asset, which
position in its history, which content, and which revision it follows. An
``AssetHistory`` is the ordered, append-only list of an asset's revisions.
These are data contracts. Nothing here stores, loads or locks anything; the
application owns persistence.

Revision rules (checked by ``AssetRevision``)
---------------------------------------------
- ``sequence`` is at least 1. The first revision has sequence 1 and no
  ``parent_revision_id``; every later revision names its predecessor.
- A revision is not its own parent.
- ``derived_from`` pins revisions of **other** assets that this revision was
  made from, for example the source image of a generated model. The previous
  revision of the same asset is ``parent_revision_id``, so ``derived_from`` never
  names the same asset, never names this revision and has no duplicates.
- A ``generated`` asset's revision names the ``operation_id`` that produced it.
  A ``source`` asset's revision names none, because content from outside was not
  produced by an SDK operation.

History rules (checked by ``AssetHistory``)
-------------------------------------------
- Every revision belongs to the history's asset and to the same ``kind``.
- Revision ``i`` (counting from 1) has ``sequence`` ``i``, and its parent is
  revision ``i - 1``. There are no gaps, forks or reorderings.
- Revision identifiers are unique, and so are the operation identifiers.
- ``sequence`` equals the number of revisions. It is the value an application
  compares when it stores a history: save only if the stored history still has
  the sequence you started from (compare-and-swap). An empty history has
  sequence 0.

Append-only
-----------
A history never changes. ``shapein3d.versioning.append_revisions`` returns a new
history whose revisions begin with the old ones, unchanged and in order. A
history that is not a continuation of another cannot be told apart by the
contract alone, so applications and ``append_revisions`` are what keep history
append-only; the contract rejects every internally inconsistent history.

Provenance
----------
``operation_id`` is a reference. It names the ``Operation`` that produced the
revision, which is recorded wherever the application keeps its operations (for
example in an ``AnalysisResult``). The contract does not check that the
operation exists and does not add an operation kind: ``OperationKind`` is
unchanged. ``derived_from`` records which revisions of other assets a revision
came from. Cycles through ``derived_from`` across different histories cannot be
seen from one history, so the contract checks only what one history can show.

Canonical digest
----------------
``compute_revision_sha256`` is the digest of a revision's logical content. See
that function for the exact form.
"""

import hashlib
import json
import unicodedata
from datetime import datetime
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import AwareDatetime, Field, StringConstraints, field_validator, model_validator

from shapein3d.contracts._base import ContractModel, Identifier
from shapein3d.contracts.assets import AssetMetadata, AssetRef
from shapein3d.contracts.common import ProducerInfo
from shapein3d.contracts.media import _ISO_DATE_PREFIX
from shapein3d.contracts.units import AssetKind

_DIGEST_VERSION = 1
"""Version of the canonical revision document. A change to its form needs a new version."""

_ChangeSummary = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500, strict=True)
]
"""Short single-line text, 1 to 500 characters after trimming."""


class AssetRevision(ContractModel):
    """One immutable state of one asset.

    See the module documentation for the rules. ``id`` identifies the revision
    and is generated when omitted. The asset's identity is
    ``metadata.asset_id``, available as ``asset_id``.
    """

    id: Identifier
    sequence: int = Field(
        strict=True,
        ge=1,
        description="Position of this revision in the asset's history, counting from 1.",
    )
    metadata: AssetMetadata = Field(
        description="The asset and the content of this revision: kind, media type, size and digest."
    )
    parent_revision_id: UUID | None = Field(
        default=None,
        description=(
            "Identity of the revision this one follows. None for the first "
            "revision (sequence 1) and required for every later one."
        ),
    )
    derived_from: tuple[AssetRef, ...] = Field(
        default=(),
        description=(
            "Revisions of other assets this revision was made from, without "
            "duplicates. Never the same asset: use parent_revision_id for that."
        ),
    )
    operation_id: UUID | None = Field(
        default=None,
        description=(
            "Identity of the operation that produced this revision. Required "
            "for a generated asset and not allowed for a source asset. The "
            "operation itself is recorded elsewhere and is not checked here."
        ),
    )
    producer: ProducerInfo | None = Field(
        default=None,
        description="The software or service that recorded this revision, if known.",
    )
    change_summary: _ChangeSummary | None = Field(
        default=None,
        description="Short single-line text saying what changed, up to 500 characters, or None.",
    )
    created_at: AwareDatetime | None = Field(
        default=None,
        description=(
            "When the revision was made: a timezone-aware datetime or an ISO "
            "8601 extended-format string with a time zone. Informational only; "
            "it never decides the order of revisions. None when not recorded."
        ),
    )

    @property
    def asset_id(self) -> UUID:
        """Logical identity of the asset this revision belongs to."""
        return self.metadata.asset_id

    @field_validator("change_summary")
    @classmethod
    def _single_line_text(cls, value: str | None) -> str | None:
        if value is not None and any(unicodedata.category(character) == "Cc" for character in value):
            raise ValueError("change_summary must be a single line without control characters")
        return value

    @field_validator("created_at", mode="before")
    @classmethod
    def _require_datetime_or_iso_string(cls, value: Any) -> Any:
        # Pydantic would otherwise read numbers and numeric strings as Unix
        # timestamps. Strings are parsed and checked for a time zone by
        # AwareDatetime after this validator.
        if value is None or isinstance(value, datetime):
            return value
        if isinstance(value, str) and _ISO_DATE_PREFIX.match(value):
            return value
        raise ValueError(
            "created_at must be a timezone-aware datetime or an ISO 8601 "
            "extended-format date-time string with a time zone, such as "
            "'2024-05-01T12:00:00Z'; Unix timestamps, booleans and other values "
            "are not accepted"
        )

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if self.sequence == 1 and self.parent_revision_id is not None:
            raise ValueError("the first revision (sequence 1) must not have a parent_revision_id")
        if self.sequence > 1 and self.parent_revision_id is None:
            raise ValueError("a revision after the first must name its parent_revision_id")
        if self.parent_revision_id == self.id:
            raise ValueError("a revision must not be its own parent")
        seen: set[tuple[UUID, UUID]] = set()
        for reference in self.derived_from:
            if reference.asset_id == self.metadata.asset_id:
                raise ValueError(
                    "derived_from must name revisions of other assets; the previous "
                    "revision of the same asset is parent_revision_id"
                )
            pair = (reference.asset_id, reference.revision_id)
            if pair in seen:
                raise ValueError("derived_from must not contain duplicates")
            seen.add(pair)
        if self.metadata.kind is AssetKind.GENERATED and self.operation_id is None:
            raise ValueError("a revision of a generated asset must name the operation_id that produced it")
        if self.metadata.kind is AssetKind.SOURCE and self.operation_id is not None:
            raise ValueError("a revision of a source asset must not name an operation_id")
        return self


class AssetHistory(ContractModel):
    """The append-only list of one asset's revisions.

    See the module documentation. A new asset has an empty history with
    sequence 0. ``head`` is the latest revision, or None.
    """

    asset_id: UUID = Field(description="Logical identity of the asset this history belongs to.")
    sequence: int = Field(
        default=0,
        strict=True,
        ge=0,
        description=(
            "Number of revisions, equal to the sequence of the latest one. "
            "Applications compare it when they store the history (compare-and-swap)."
        ),
    )
    revisions: tuple[AssetRevision, ...] = Field(
        default=(),
        description="The revisions in order, from sequence 1 to sequence. Append-only.",
    )

    @property
    def head(self) -> AssetRevision | None:
        """The latest revision, or None for an empty history."""
        return self.revisions[-1] if self.revisions else None

    @model_validator(mode="after")
    def _check_integrity(self) -> Self:
        if self.sequence != len(self.revisions):
            raise ValueError(
                f"sequence ({self.sequence}) must equal the number of revisions ({len(self.revisions)})"
            )
        ids: set[UUID] = set()
        operations: set[UUID] = set()
        for index, revision in enumerate(self.revisions):
            position = index + 1
            if revision.metadata.asset_id != self.asset_id:
                raise ValueError(f"revisions[{index}] belongs to a different asset than the history")
            if revision.sequence != position:
                raise ValueError(f"revisions[{index}] has sequence {revision.sequence}, expected {position}")
            if revision.metadata.kind is not self.revisions[0].metadata.kind:
                raise ValueError(f"revisions[{index}] has a different asset kind than the first revision")
            # Revision 0 has sequence 1, and AssetRevision already requires it to have no parent.
            if index and revision.parent_revision_id != self.revisions[index - 1].id:
                raise ValueError(f"revisions[{index}] must name revisions[{index - 1}] as its parent")
            if revision.id in ids:
                raise ValueError(f"revisions[{index}] repeats the revision id of an earlier revision")
            ids.add(revision.id)
            if revision.operation_id is not None:
                if revision.operation_id in operations:
                    raise ValueError(f"revisions[{index}] repeats the operation_id of an earlier revision")
                operations.add(revision.operation_id)
        return self


def _canonical_revision_json(revision: AssetRevision) -> bytes:
    metadata = revision.metadata
    document = {
        "digest_version": _DIGEST_VERSION,
        "asset_id": str(metadata.asset_id),
        "sequence": revision.sequence,
        "parent_revision_id": None if revision.parent_revision_id is None else str(revision.parent_revision_id),
        "kind": metadata.kind.value,
        "media_type": metadata.media_type,
        "byte_size": metadata.byte_size,
        "content": {"algorithm": metadata.digest.algorithm, "value": metadata.digest.value},
        "derived_from": sorted([str(item.asset_id), str(item.revision_id)] for item in revision.derived_from),
        "operation_id": None if revision.operation_id is None else str(revision.operation_id),
    }
    return json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def compute_revision_sha256(revision: AssetRevision) -> str:
    """Return the digest of a revision's logical content: 64 lowercase hex characters.

    The digest is the SHA-256 of one canonical byte string with exactly these
    members::

        digest_version      1
        asset_id            the asset's UUID in lowercase hyphenated form
        sequence            an integer
        parent_revision_id  a UUID string, or null
        kind                "source" or "generated"
        media_type          the media type
        byte_size           an integer
        content             {"algorithm": ..., "value": ...}
        derived_from        [asset_id, revision_id] pairs, sorted
        operation_id        a UUID string, or null

    It is serialized as JSON with sorted keys, the separators ``,`` and ``:``,
    non-ASCII characters written as themselves and NaN and infinity disallowed,
    and the UTF-8 bytes are hashed, as ``compute_task_sha256`` does. The order of
    ``derived_from`` does not matter.

    The digest does not include the revision's own ``id``, the ``producer``,
    ``change_summary`` or ``created_at``. Two revisions with the same position,
    parent, content and sources therefore have the same digest even when their
    identifiers differ, and any change to a hashed value changes it. Its form is
    pinned by golden vectors in the tests, and ``digest_version`` makes a future
    change deliberate.

    Raises:
        TypeError: If ``revision`` is not an ``AssetRevision``.
        pydantic.ValidationError: If ``revision`` was changed after validation
            so that it no longer satisfies the contract.
    """
    if not isinstance(revision, AssetRevision):
        raise TypeError(f"revision must be an AssetRevision, got {type(revision).__name__}")
    checked = AssetRevision.model_validate(revision)
    return hashlib.sha256(_canonical_revision_json(checked)).hexdigest()
