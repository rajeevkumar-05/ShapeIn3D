"""Operation contracts: records of the processing steps that produced results.

An Operation records one step: what kind of step it was, who or what ran it,
which records it read (``input_ids``) and which records it produced
(``output_ids``). A detection operation is a machine step that looks for
targets in one image. A review operation is a human step that confirms or
rejects earlier results.

Records are named by identifier only. This module checks each operation on
its own. Whether the identifiers name real records, whether a record has more
than one producer, and whether provenance forms a cycle are checked by the
contract that holds the records, not here.

Detection operations
--------------------
A detection operation names exactly one input, the image that was analysed,
and carries exactly one ImageRendition for it. The rendition describes the
derived image the model saw, which is not the uploaded file. Its ``sha256``
is the digest of the rendition bytes and is never the media input's digest.

``provider`` is the name of the provider adapter, and ``model`` is the model
as the provider's response reported it. ``task_sha256`` is the digest from
``compute_task_sha256`` and identifies what was asked. ``confidence_rule`` is
the exact rule that was applied to the results, or None when no rule matched
the provider, model name and model version.

A detection operation may have no outputs, because finding nothing is a valid
result.

Review operations
-----------------
A review operation names at least one input and at least one output and has
no provider, model, task digest, confidence rule or renditions.

Machine and human origin
------------------------
``is_machine_generated`` is derived from ``kind``. It is true for detection
operations and false for review operations. It is a read-only property: it is
not a field, it is not serialized, and it cannot be supplied or changed.

Timestamps
----------
``started_at`` and ``completed_at`` are optional. They accept a
timezone-aware ``datetime`` or an ISO 8601 extended-format string with a time
zone, as ``UrlSource.retrieved_at`` does, and reject naive times, Unix
timestamps and booleans. When both are present, ``completed_at`` must not be
earlier than ``started_at``; equal times are valid. Times are not compared
across operations.
"""

from datetime import datetime
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, Field, field_validator, model_validator

from shapein3d.contracts._base import ContractModel, Identifier, NonEmptyStr
from shapein3d.contracts.common import ImageSize, ProducerInfo
from shapein3d.contracts.media import _ISO_DATE_PREFIX, _Sha256
from shapein3d.contracts.tasks import ConfidenceRule
from shapein3d.contracts.units import OperationKind


class ImageRendition(ContractModel):
    """The derived image a model was given for one media input.

    A rendition is made from an uploaded image by the policy named in
    ``policy``. ``oriented-png-rgb-white-v1`` means: the EXIF orientation was
    applied, any transparency was composited over opaque white (255, 255,
    255), the result was converted to 8-bit RGB and saved as a lossless PNG,
    all source metadata was dropped, and the image was not resized.

    ``sha256`` is the digest of the rendition's bytes. It is not the media
    input's digest, which always describes the original upload. Different
    Pillow versions may encode the same pixels to different bytes, so the
    digest identifies the bytes that were sent, not a reproducible output.
    """

    media_id: UUID = Field(
        description="Identifier of the image media input the rendition was made from."
    )
    sha256: _Sha256 = Field(
        description=(
            "SHA-256 digest of the rendition's bytes, as 64 lowercase "
            "hexadecimal characters. Not the digest of the original upload."
        )
    )
    size: ImageSize = Field(
        description=(
            "Size of the rendition in pixels, after orientation was applied. "
            "This is the oriented size of the original image."
        )
    )
    exif_orientation: int = Field(
        strict=True,
        ge=1,
        le=8,
        description=(
            "EXIF orientation value, 1 to 8, read from the original image and "
            "applied to make the rendition. 1 means no change."
        ),
    )
    alpha_composited: bool = Field(
        strict=True,
        description=(
            "Whether the original image had transparency that was composited "
            "over white."
        ),
    )
    policy: Literal["oriented-png-rgb-white-v1"] = Field(
        description=(
            "Identifier of the rendition policy that was applied. Required; "
            "'oriented-png-rgb-white-v1' is the only policy."
        )
    )


class Operation(ContractModel):
    """One recorded processing step.

    See the module documentation for the rules of each operation kind and for
    what is checked elsewhere. ``kind`` is required and has no default, so it
    is always present in serialized output.
    """

    id: Identifier
    kind: OperationKind = Field(
        description="Kind of step: 'detection' (machine) or 'review' (human)."
    )
    producer: ProducerInfo = Field(
        description="The SDK component that recorded the operation."
    )
    provider: NonEmptyStr | None = Field(
        default=None,
        description=(
            "Name of the provider adapter that was called. Required for a "
            "detection operation and None for a review operation."
        ),
    )
    model: ProducerInfo | None = Field(
        default=None,
        description=(
            "Model that produced the results, as the provider's response "
            "reported it. Required for a detection operation and None for a "
            "review operation."
        ),
    )
    input_ids: tuple[UUID, ...] = Field(
        description=(
            "Identifiers of the records the step read, without duplicates. A "
            "detection operation has exactly one, the image media input. A "
            "review operation has at least one."
        )
    )
    output_ids: tuple[UUID, ...] = Field(
        default=(),
        description=(
            "Identifiers of the records the step produced, without duplicates "
            "and none that is also an input. May be empty for a detection "
            "operation. A review operation has at least one."
        ),
    )
    renditions: tuple[ImageRendition, ...] = Field(
        default=(),
        description=(
            "The derived images the model was given. A detection operation has "
            "exactly one, for its input image. A review operation has none."
        ),
    )
    task_sha256: _Sha256 | None = Field(
        default=None,
        description=(
            "Digest of the analysis task that was sent, from "
            "compute_task_sha256, as 64 lowercase hexadecimal characters. "
            "Required for a detection operation and None for a review operation."
        ),
    )
    confidence_rule: ConfidenceRule | None = Field(
        default=None,
        description=(
            "The exact confidence rule applied to the results, or None when no "
            "rule matched the provider, model name and model version. Always "
            "None for a review operation."
        ),
    )
    started_at: AwareDatetime | None = Field(
        default=None,
        description=(
            "When the step started: a timezone-aware datetime or an ISO 8601 "
            "extended-format string with a time zone. None when not recorded."
        ),
    )
    completed_at: AwareDatetime | None = Field(
        default=None,
        description=(
            "When the step finished, in the same formats as started_at. Not "
            "earlier than started_at when both are given. None when not recorded."
        ),
    )

    @property
    def is_machine_generated(self) -> bool:
        """True for a detection operation and False for a review operation."""
        return self.kind is OperationKind.DETECTION

    @field_validator("started_at", "completed_at", mode="before")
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
            "a timestamp must be a timezone-aware datetime or an ISO 8601 "
            "extended-format date-time string with a time zone, such as "
            "'2024-05-01T12:00:00Z'; Unix timestamps, booleans and other values "
            "are not accepted"
        )

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        self._check_links()
        self._check_times()
        if self.kind is OperationKind.DETECTION:
            self._check_detection()
        elif self.kind is OperationKind.REVIEW:
            self._check_review()
        return self

    def _check_links(self) -> None:
        for name, ids in (("input_ids", self.input_ids), ("output_ids", self.output_ids)):
            if len(set(ids)) != len(ids):
                raise ValueError(f"{name} must not contain duplicates")
        shared = set(self.input_ids) & set(self.output_ids)
        if shared:
            raise ValueError(
                "an id must not be both an input and an output; shared: "
                + ", ".join(sorted(str(item) for item in shared))
            )
        if self.id in self.input_ids or self.id in self.output_ids:
            raise ValueError("the operation's own id must not appear in input_ids or output_ids")

    def _check_times(self) -> None:
        if (
            self.started_at is not None
            and self.completed_at is not None
            and self.completed_at < self.started_at
        ):
            raise ValueError(
                f"completed_at ({self.completed_at.isoformat()}) must not be "
                f"earlier than started_at ({self.started_at.isoformat()})"
            )

    def _check_detection(self) -> None:
        for name, value in (
            ("provider", self.provider),
            ("model", self.model),
            ("task_sha256", self.task_sha256),
        ):
            if value is None:
                raise ValueError(f"{name} is required for a detection operation")
        if len(self.input_ids) != 1:
            raise ValueError(
                "a detection operation needs exactly one input id, got "
                f"{len(self.input_ids)}"
            )
        if len(self.renditions) != 1:
            raise ValueError(
                "a detection operation needs exactly one rendition, got "
                f"{len(self.renditions)}"
            )
        if self.renditions[0].media_id != self.input_ids[0]:
            raise ValueError(
                f"the rendition's media_id ({self.renditions[0].media_id}) must "
                f"equal the input id ({self.input_ids[0]})"
            )

    def _check_review(self) -> None:
        for name, value in (
            ("provider", self.provider),
            ("model", self.model),
            ("task_sha256", self.task_sha256),
            ("confidence_rule", self.confidence_rule),
        ):
            if value is not None:
                raise ValueError(f"{name} must be None for a review operation")
        if self.renditions:
            raise ValueError("renditions must be empty for a review operation")
        if not self.input_ids:
            raise ValueError("a review operation needs at least one input id")
        if not self.output_ids:
            raise ValueError("a review operation needs at least one output id")
