"""Review contracts: questions put to a person, and the answers they gave.

A ReviewRequest asks a person to look at some records of one target: the
detections of that target, or the candidates for what it is. A detection
operation creates requests when its results need a person, for example because
a score is below the applied threshold. ``reasons`` says why.

A Review records one decision about one record: ``confirmed`` or
``rejected``. A review operation produces reviews. A rejected record is kept.
When the reviewer supplies a correction, ``replacement_id`` names a new record
of the same kind that the same review operation produced. The original record
and every earlier review remain in the result, so the history is complete.

These contracts check only their own fields. Whether the identifiers name the
right records, whether a decision is allowed for its subject, and what a
replacement must agree with need the whole result, so AnalysisResult checks
them (rules A10, A11 and A14).

Neither decision is a statement about physical truth. ``confirmed`` means a
person judged the record correct as recorded. It never makes a measurement
verified.

Latest review
-------------
A record can be reviewed more than once. The review that counts is the last one
for that record in ``AnalysisResult.reviews``. ``reviewed_at`` is informational
only and never decides which review is the latest, because clocks differ.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import AwareDatetime, Field, field_validator

from shapein3d.contracts._base import ContractModel, Identifier, NonEmptyStr
from shapein3d.contracts.media import _ISO_DATE_PREFIX
from shapein3d.contracts.units import ReviewDecision, ReviewReason


class ReviewRequest(ContractModel):
    """A request that a person review some records of one target.

    ``subject_ids`` names the records to review, at least one and without
    duplicates. They must all be candidates or all be detections of
    ``target_id``. The record type is read from the records themselves, so it is
    not a field. ``reasons`` says why the request was made, at least one and
    without duplicates.
    """

    id: Identifier
    target_id: UUID = Field(description="Identifier of the Target whose records are to be reviewed.")
    subject_ids: tuple[UUID, ...] = Field(
        min_length=1,
        description=(
            "Identifiers of the records to review, at least one and without "
            "duplicates. All candidates or all detections, each of target_id."
        ),
    )
    reasons: tuple[ReviewReason, ...] = Field(
        min_length=1,
        description=(
            "Why a review is needed, at least one and without duplicates. "
            "Detection subjects use detection reasons and candidate subjects use "
            "candidate reasons; no_confidence_policy applies to both."
        ),
    )

    @field_validator("subject_ids")
    @classmethod
    def _reject_duplicate_subjects(cls, value: tuple[UUID, ...]) -> tuple[UUID, ...]:
        if len(set(value)) != len(value):
            raise ValueError("subject_ids must not contain duplicates")
        return value

    @field_validator("reasons")
    @classmethod
    def _reject_duplicate_reasons(cls, value: tuple[ReviewReason, ...]) -> tuple[ReviewReason, ...]:
        if len(set(value)) != len(value):
            raise ValueError("reasons must not contain duplicates")
        return value


class Review(ContractModel):
    """One person's decision about one candidate or detection.

    ``request_id`` names the ReviewRequest this review answers, or is None for a
    review that answers no request, such as a later change of mind.
    ``replacement_id`` names a corrected record that replaces the subject. It is
    allowed only with ``rejected``, which AnalysisResult checks. ``reviewer`` is
    an opaque reference supplied by the application; the SDK does not
    authenticate it.
    """

    id: Identifier
    subject_id: UUID = Field(description="Identifier of the candidate or detection reviewed.")
    request_id: UUID | None = Field(
        default=None,
        description="Identifier of the ReviewRequest this review answers, or None.",
    )
    decision: ReviewDecision = Field(
        description=(
            "'confirmed': the record is correct as recorded. 'rejected': it is "
            "wrong or unacceptable. Neither is a claim of physical truth."
        )
    )
    reviewer: NonEmptyStr = Field(
        description=(
            "Opaque reference to the person who reviewed, supplied by the "
            "application. Not authenticated by the SDK."
        )
    )
    replacement_id: UUID | None = Field(
        default=None,
        description=(
            "Identifier of the record that replaces the subject, produced by the "
            "same review operation. Allowed only with a rejected decision."
        ),
    )
    reviewed_at: AwareDatetime | None = Field(
        default=None,
        description=(
            "When the review was made: a timezone-aware datetime or an ISO 8601 "
            "extended-format string with a time zone. Informational only; it never "
            "decides which review is the latest. None when not recorded."
        ),
    )

    @field_validator("reviewed_at", mode="before")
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
            "reviewed_at must be a timezone-aware datetime or an ISO 8601 "
            "extended-format date-time string with a time zone, such as "
            "'2024-05-01T12:00:00Z'; Unix timestamps, booleans and other values "
            "are not accepted"
        )
