"""Candidate contract: one hypothesis about what a target is.

A Candidate says that a target might be what its ``label`` names. A target can
have several candidates. A detection operation records one candidate for each
label a model proposed, and a person can add a candidate of their own through a
review operation.

Where a candidate came from
---------------------------
A candidate has no field for its origin. Whether it is a machine hypothesis or
a human statement is the kind of the operation that produced it, and is read
with ``record_origin``. A candidate that no operation produced has no
recorded origin.

The rules that depend on that operation need the whole result, so they are
checked by AnalysisResult (rule A13), not here. A candidate produced by a
detection operation (a machine candidate) needs ``rank`` and evidence. A
candidate produced by a review operation (a human candidate) has neither
``rank`` nor ``confidence``.

Fields
------
``rank`` orders the candidates that one operation proposed for one target, with
1 as the model's first choice. It does not have to follow ``confidence``, and
confidence is never used to compute it.

``confidence`` is the producer's score for this label. It is stored exactly as
reported, is not necessarily a calibrated probability, and is not comparable
across producers.

``evidence_ids`` name the detections that support the candidate. Whether they
exist and belong to the same target is checked by AnalysisResult.
"""

from typing import Annotated
from uuid import UUID

from pydantic import Field, field_validator

from shapein3d.contracts._base import (
    _CONFIDENCE_DESCRIPTION,
    Confidence,
    ContractModel,
    Identifier,
    NonEmptyStr,
)


class Candidate(ContractModel):
    """One hypothesis that a target is what ``label`` names.

    See the module documentation. ``rank`` is at least 1 when given, and
    booleans and floats are rejected. ``evidence_ids`` has no duplicates.
    """

    id: Identifier
    target_id: UUID = Field(description="Identifier of the Target this candidate is about.")
    label: NonEmptyStr = Field(
        description=(
            "What the target might be, for example 'M6 hex bolt'. Short "
            "human-readable text, stored exactly as given."
        )
    )
    confidence: Confidence | None = Field(default=None, description=_CONFIDENCE_DESCRIPTION)
    rank: Annotated[int, Field(strict=True, ge=1)] | None = Field(
        default=None,
        description=(
            "Position among the candidates that one operation proposed for the "
            "same target, starting at 1 for the first choice. Required for a "
            "candidate produced by a detection operation and None for one "
            "produced by a review operation. It does not have to follow "
            "confidence."
        ),
    )
    evidence_ids: tuple[UUID, ...] = Field(
        default=(),
        description=(
            "Identifiers of the detections that support this candidate, without "
            "duplicates. At least one is required for a candidate produced by a "
            "detection operation. Each must be a detection of the same target."
        ),
    )

    @field_validator("evidence_ids")
    @classmethod
    def _reject_duplicate_evidence(cls, value: tuple[UUID, ...]) -> tuple[UUID, ...]:
        if len(set(value)) != len(value):
            raise ValueError("evidence_ids must not contain duplicates")
        return value
