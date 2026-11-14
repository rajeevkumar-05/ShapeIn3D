"""Common base class and shared field types for ShapeIn3D data contracts."""

from typing import Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class ContractModel(BaseModel):
    """Base class for every ShapeIn3D data contract.

    Contracts are the data structures that SDK modules and applications
    exchange. Subclasses declare fields with normal type hints, and
    Pydantic validates them when an instance is created. Invalid data
    raises ``pydantic.ValidationError``.

    Every contract inherits these rules:

    - ``frozen=True``: fields cannot be reassigned after creation.
      Instances are hashable only when all of their field values are
      hashable; ``hash()`` raises TypeError if a field holds a list or
      dict.
    - ``extra="forbid"``: unknown or misspelled field names are rejected
      instead of being silently dropped.
    - ``allow_inf_nan=False``: float fields reject NaN and infinity, which
      are not valid JSON and are never meaningful as measurements.
    - ``revalidate_instances="always"``: a contract instance passed into
      another contract is validated again, so a nested instance that was
      created without validation, for example with
      ``model_copy(update=...)``, is rejected there. ``model_copy`` itself
      still does not validate; the copy is checked when it is used.

    Numeric contract fields are declared strict, so booleans and numeric
    strings are rejected. Strictness is declared explicitly on each numeric
    field, for example ``Field(strict=True)``; it is not enabled globally
    through ``ConfigDict``, so non-numeric fields keep Pydantic's normal
    conversions.

    Freezing is shallow. It blocks reassigning a field, but it does not
    make a mutable value stored in a field immutable: a list or dict
    field can still be changed in place. To keep contracts immutable:

    - Declare collection fields as tuples, for example
      ``tuple[str, ...]``, not lists.
    - Nest other ContractModel subclasses, which are frozen too, rather
      than dicts or other mutable objects.

    Do not add custom deep-freezing code unless a concrete requirement
    calls for it.

    Instances support Pydantic's standard serialization, including
    ``model_dump()``, ``model_dump_json()``, ``model_validate_json()`` and
    ``model_json_schema()``.
    """

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        allow_inf_nan=False,
        revalidate_instances="always",
    )


# Shared field types. They are internal to the contracts package and are not
# exported from ``shapein3d.contracts``.

Identifier = Annotated[
    UUID,
    Field(
        default_factory=uuid4,
        description=(
            "Unique identifier of this record. A random UUID is generated "
            "when the field is omitted."
        ),
    ),
]
"""Identifier of a contract record, generated automatically when omitted."""

_CONFIDENCE_DESCRIPTION = (
    "Producer-reported score from 0 to 1 expressing the producer's "
    "confidence that the result identifies the correct target, "
    "dimension or product. It is not necessarily a calibrated "
    "probability, scores from different producers must not be "
    "assumed comparable, and it must not be interpreted as "
    "measurement accuracy or uncertainty."
)
"""Schema description for confidence fields.

``Confidence`` carries this text. For an optional field, Pydantic places the
type's description inside the numeric branch of ``anyOf``, so contracts that
declare ``Confidence | None`` must also pass this constant as the field-level
``description``.
"""

Confidence = Annotated[
    float,
    Field(strict=True, ge=0.0, le=1.0, description=_CONFIDENCE_DESCRIPTION),
]
"""Producer-reported confidence score from 0 to 1.

The score expresses the producer's confidence that a result identifies the
correct target, dimension or product. It is not necessarily a calibrated
probability. Scores from different producers must not be assumed
comparable. Confidence says nothing about how accurate a measured value is
and must not be used as, or converted into, measurement uncertainty.

The field is strict: booleans and numeric strings are rejected, while
integers 0 and 1 are accepted.
"""

NonEmptyStr = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, strict=True)
]
"""Text with surrounding whitespace removed, at least one character long.

The type is strict: only actual strings are accepted. Bytes and other
types are rejected rather than converted.
"""
