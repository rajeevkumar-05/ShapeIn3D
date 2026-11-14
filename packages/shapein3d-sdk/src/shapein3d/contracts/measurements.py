"""Measurement contracts: dimension values with their trust level and origin.

A Measurement records one value for one dimension of one target. Three
separate pieces of information describe how far it can be trusted, and
they must not be confused with one another:

- ``status`` says what kind of claim the value is: an estimate, a value a
  user stated, a verified measurement or a nominal specification.
- ``uncertainty`` is the reported range for the true value.
- ``confidence`` is the producer's score that the record refers to the
  correct target, dimension or product. It says nothing about accuracy.

``provenance`` records how the value was obtained. Its class is chosen by
the measurement method, so each method carries exactly the evidence that
applies to it.
"""

from typing import Annotated, ClassVar, Literal, Self
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from shapein3d.contracts._base import (
    _CONFIDENCE_DESCRIPTION,
    Confidence,
    ContractModel,
    Identifier,
    NonEmptyStr,
)
from shapein3d.contracts.common import MediaRef, ProducerInfo
from shapein3d.contracts.units import (
    DimensionKind,
    LengthUnit,
    MeasurementMethod,
    MeasurementStatus,
)


class MeasurementInterval(ContractModel):
    """A reported range for the true value of a measured dimension.

    ``lower`` and ``upper`` use the owning Measurement's unit. The interval
    has no unit of its own and is only meaningful inside a Measurement.

    - ``coverage`` is None: a plausible reported range without a
      statistical coverage claim, such as a specification's tolerance
      limits, a user's "about 30 cm" or a heuristic bound. Consumers must
      not assign it a coverage level.
    - ``coverage`` is set: the nominal statistical coverage level of the
      procedure that produced the interval, supported by the producer's
      documented uncertainty model and measurement method. For a
      frequentist interval this describes the procedure over repeated
      sampling; it is not necessarily the probability that the true value
      lies in this particular interval. Some uncertainty models, such as
      Bayesian credible intervals, do make a statement about the realized
      interval; the producer's documented model determines which reading
      applies. The level holds only under that model's assumptions and
      does not cover unmodeled errors.

    Coverage values from different methods or producers rest on different
    models and assumptions; consumers must not compare or combine them
    without taking those into account. Coverage must never be inferred
    from the interval's width, and a missing value must never default to a
    level such as 0.95.

    Bounds must satisfy ``0 <= lower < upper``. A measurement with no
    stated uncertainty omits the interval instead of using equal bounds.
    """

    lower: float = Field(
        strict=True,
        ge=0.0,
        description="Lower bound of the interval, in the owning measurement's unit.",
    )
    upper: float = Field(
        strict=True,
        description=(
            "Upper bound of the interval, in the owning measurement's unit. "
            "Must be greater than lower."
        ),
    )
    coverage: Annotated[float, Field(strict=True, gt=0.0, lt=1.0)] | None = Field(
        default=None,
        description=(
            "Nominal statistical coverage level supported by the producer's "
            "documented uncertainty model, strictly between 0 and 1. None "
            "means a plausible range with no statistical coverage claim. "
            "Never inferred from the interval's width."
        ),
    )

    @model_validator(mode="after")
    def _check_bounds(self) -> Self:
        if not self.lower < self.upper:
            raise ValueError(
                f"lower ({self.lower}) must be less than upper ({self.upper})"
            )
        return self


class _ProvenanceBase(ContractModel):
    """Fields shared by every measurement provenance class.

    Each subclass handles exactly one MeasurementMethod through its
    required ``method`` field, which also selects the subclass when the
    MeasurementProvenance union is parsed. ``method`` deliberately has no
    default, so it is always present in serialized output, including with
    ``exclude_defaults=True``.

    ``allowed_statuses`` lists the measurement statuses a value obtained by
    the subclass's method may claim. It is class-level data, not a field.
    """

    allowed_statuses: ClassVar[frozenset[MeasurementStatus]] = frozenset()

    producer: ProducerInfo | None = Field(
        default=None,
        description="Software, model or service that produced or recorded the value.",
    )
    note: NonEmptyStr | None = Field(
        default=None, description="Short human-readable explanation."
    )


class SingleViewEstimateProvenance(_ProvenanceBase):
    """Evidence for a value estimated from one image or video frame.

    No reference of known size was used, so the scale comes from prior
    knowledge and the value can only be an estimate.
    """

    allowed_statuses: ClassVar[frozenset[MeasurementStatus]] = frozenset(
        {MeasurementStatus.ESTIMATED}
    )

    method: Literal[MeasurementMethod.SINGLE_VIEW_ESTIMATE] = Field(
        description="Measurement method. Selects this provenance class."
    )
    media: MediaRef = Field(description="The image or video frame the estimate came from.")


class PlanarReferenceProvenance(_ProvenanceBase):
    """Evidence for a value measured on the plane of a known reference.

    Linking a measurement to a calibration states that the measured points
    lie on that reference's plane. Values are valid only for features on
    that plane. Whether the linked calibrations exist is checked by the
    contract that contains them.
    """

    allowed_statuses: ClassVar[frozenset[MeasurementStatus]] = frozenset(
        {MeasurementStatus.ESTIMATED}
    )

    method: Literal[MeasurementMethod.PLANAR_REFERENCE] = Field(
        description="Measurement method. Selects this provenance class."
    )
    calibration_ids: tuple[UUID, ...] = Field(
        min_length=1,
        description=(
            "Identifiers of the calibrations used. At least one, without "
            "duplicates."
        ),
    )

    @field_validator("calibration_ids")
    @classmethod
    def _reject_duplicates(cls, value: tuple[UUID, ...]) -> tuple[UUID, ...]:
        if len(set(value)) != len(value):
            raise ValueError("calibration_ids must not contain duplicates")
        return value


class UserInputProvenance(_ProvenanceBase):
    """Evidence for a value a user stated without saying how it was obtained."""

    allowed_statuses: ClassVar[frozenset[MeasurementStatus]] = frozenset(
        {MeasurementStatus.USER_PROVIDED}
    )

    method: Literal[MeasurementMethod.USER_INPUT] = Field(
        description="Measurement method. Selects this provenance class."
    )


class PhysicalMeasurementProvenance(_ProvenanceBase):
    """Evidence for a value measured on the real object with an instrument.

    The status is ``user_provided`` unless the measurement came from a
    trusted process that justifies ``verified``.
    """

    allowed_statuses: ClassVar[frozenset[MeasurementStatus]] = frozenset(
        {MeasurementStatus.USER_PROVIDED, MeasurementStatus.VERIFIED}
    )

    method: Literal[MeasurementMethod.PHYSICAL_MEASUREMENT] = Field(
        description="Measurement method. Selects this provenance class."
    )
    instrument: NonEmptyStr | None = Field(
        default=None,
        description="Measuring instrument, for example 'steel ruler, 1 mm graduations'.",
    )


class SpecificationProvenance(_ProvenanceBase):
    """Evidence for a nominal value taken from a published specification.

    At least one of ``input_id`` or ``citation`` is required, so the value
    can be traced to its source. A product identifier alone does not say
    where the number came from.
    """

    allowed_statuses: ClassVar[frozenset[MeasurementStatus]] = frozenset(
        {MeasurementStatus.NOMINAL}
    )

    method: Literal[MeasurementMethod.SPECIFICATION] = Field(
        description="Measurement method. Selects this provenance class."
    )
    input_id: UUID | None = Field(
        default=None,
        description="Identifier of the media input holding the specification, such as a web page.",
    )
    citation: NonEmptyStr | None = Field(
        default=None,
        description="Human-readable reference to the specification, such as a datasheet title.",
    )
    product_identifier: NonEmptyStr | None = Field(
        default=None,
        description="Manufacturer's product, model or part number.",
    )

    @model_validator(mode="after")
    def _require_source(self) -> Self:
        if self.input_id is None and self.citation is None:
            raise ValueError("specification provenance requires input_id or citation")
        return self


MeasurementProvenance = Annotated[
    SingleViewEstimateProvenance
    | PlanarReferenceProvenance
    | UserInputProvenance
    | PhysicalMeasurementProvenance
    | SpecificationProvenance,
    Field(discriminator="method"),
]
"""How a measurement value was obtained. The ``method`` field selects the class."""


class Measurement(ContractModel):
    """One value for one dimension of one target.

    ``value`` and ``uncertainty`` are both in ``unit``; contracts never
    convert units. ``target_id`` identifies the measured object or
    component; the contract that holds the targets checks that it exists.

    The measurement method is stored only in ``provenance.method``. The
    read-only ``method`` property returns it and is not serialized.

    Validation rules:

    - ``value`` is positive.
    - When ``uncertainty`` is given, ``lower <= value <= upper``.
    - ``status`` must be one the provenance class allows: estimated for
      single-view and planar-reference values, user_provided for user
      input, user_provided or verified for physical measurements, and
      nominal for specifications. High confidence never changes this.
    """

    id: Identifier
    target_id: UUID = Field(description="Identifier of the measured object or component.")
    dimension: DimensionKind = Field(description="Which dimension of the target is measured.")
    value: float = Field(
        strict=True, gt=0.0, description="Measured or stated value, in unit."
    )
    unit: LengthUnit = Field(description="Unit of value and of the uncertainty bounds.")
    status: MeasurementStatus = Field(
        description="What kind of claim the value is: estimated, user_provided, verified or nominal."
    )
    uncertainty: MeasurementInterval | None = Field(
        default=None, description="Reported range for the true value, in unit."
    )
    confidence: Confidence | None = Field(default=None, description=_CONFIDENCE_DESCRIPTION)
    provenance: MeasurementProvenance = Field(
        description="How the value was obtained. Its method field selects the evidence type."
    )

    @property
    def method(self) -> MeasurementMethod:
        """The measurement method, read from ``provenance.method``."""
        return self.provenance.method

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        interval = self.uncertainty
        if interval is not None and not interval.lower <= self.value <= interval.upper:
            raise ValueError(
                f"value ({self.value}) must lie within the uncertainty interval "
                f"[{interval.lower}, {interval.upper}]"
            )
        allowed = type(self.provenance).allowed_statuses
        if self.status not in allowed:
            names = ", ".join(sorted(status.value for status in allowed))
            raise ValueError(
                f"status {self.status.value!r} is not allowed for method "
                f"{self.provenance.method.value!r}; allowed: {names}"
            )
        return self
