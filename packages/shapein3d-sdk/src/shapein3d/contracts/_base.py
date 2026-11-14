"""Common base class for ShapeIn3D data contracts."""

from pydantic import BaseModel, ConfigDict


class ContractModel(BaseModel):
    """Base class for every ShapeIn3D data contract.

    Contracts are the data structures that SDK modules and applications
    exchange. Subclasses declare fields with normal type hints, and
    Pydantic validates them when an instance is created. Invalid data
    raises ``pydantic.ValidationError``.

    Every contract inherits these rules:

    - ``frozen=True``: fields cannot be reassigned after creation, and
      instances are hashable.
    - ``extra="forbid"``: unknown or misspelled field names are rejected
      instead of being silently dropped.
    - ``allow_inf_nan=False``: float fields reject NaN and infinity, which
      are not valid JSON and are never meaningful as measurements.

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
    )
