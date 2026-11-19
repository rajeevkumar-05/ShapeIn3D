"""Clearance requirements between assembly components, and the exact decision rules (M014-T02, ADR-006).

A ``ClearanceRequirement`` says how far apart the surfaces of assembly components must be: an assembly-wide
``minimum`` in an explicit ``unit``, with optional per-pair ``ClearanceOverride`` values in the same unit.
``verify_assembly`` measures each requested pair with ``shapein3d.geometry.ClearanceSession`` and records a
``ClearanceMeasurement`` and a separate ``assembly_clearance`` check.

Required values
---------------
A minimum is a ``Decimal``, an ``int`` or a decimal string (``"0.2"``), never a ``float`` or a ``bool``: a float such as
``0.2`` is not the decimal 0.2, so accepting it would compare against a different number than the one written. NaN,
infinities and negative values are rejected, and so are values with more than 100 digits or an exponent beyond
+-100 (a bound on the exact arithmetic, not on any physical size). JSON carries the value as a decimal string.

The value is converted exactly into the meshes' unit: ``R = Fraction(minimum) * unit_factor(unit, mesh_unit)`` and
``R2 = R * R``, so ``Decimal("0.2")`` cm is exactly 2 mm. Nothing is rounded.

Decision (``decide``)
---------------------
With the measured bounds ``L2 <= d2 <= U2`` (``DistanceAnalysis``) and the interference kind of the pair:

| Interference | Outcome |
|---|---|
| ``intersecting``, ``contains``, ``contained`` | ``violated`` for every ``R``, including 0 |
| ``touching`` | ``satisfied`` if ``R = 0``, else ``violated`` |
| ``separate`` | ``violated`` if ``U2 < R2``; ``satisfied`` if ``L2 >= R2``; else ``undetermined`` |
| ``indeterminate`` | ``violated`` if ``U2 < R2``; else ``undetermined`` |
| different units, or the pair was not analysed | ``undetermined`` |

Equality satisfies: two faces exactly ``R`` apart meet a minimum of ``R``. ``undetermined`` is never a pass. The
clearance outcome is independent of ``touching_is_failure``, which applies to the interference check only.
"""

from decimal import Decimal, InvalidOperation
from enum import StrEnum
from fractions import Fraction
from typing import Self

from pydantic import Field, field_validator, model_validator

from shapein3d.contracts import ContractModel, LengthUnit
from shapein3d.geometry import ClearanceLimits, DistanceAnalysis, InterferenceKind, unit_factor

_NAME_MAX = 200
_MAX_DIGITS = 100
_MAX_EXPONENT = 100
_ALWAYS_VIOLATED = frozenset({InterferenceKind.INTERSECTING, InterferenceKind.CONTAINS, InterferenceKind.CONTAINED})


def _check_name(name: object) -> str:
    """The rule of ``AssemblySpec.pairs``: a non-empty string of at most 200 characters."""
    if not isinstance(name, str) or not name or len(name) > _NAME_MAX:
        raise ValueError(f"a component name is a non-empty string of at most {_NAME_MAX} characters")
    return name


def _pair(pair: object) -> tuple[str, str]:
    if not isinstance(pair, (tuple, list)) or len(pair) != 2:
        raise ValueError("a pair is two component names")
    first, second = (_check_name(n) for n in pair)
    if first == second:
        raise ValueError(f"a component cannot be paired with itself: {first!r}")
    return (first, second) if first < second else (second, first)


def _minimum(value: object) -> Decimal:
    """D5: a Decimal, an int or a decimal string; finite, non-negative and of bounded size."""
    if isinstance(value, bool):
        raise ValueError("a clearance is a Decimal, an int or a decimal string, not a bool")
    if isinstance(value, float):
        raise ValueError("a clearance is a Decimal, an int or a decimal string, not a float (write Decimal('0.2') or '0.2')")
    if isinstance(value, int):
        number = Decimal(value)
    elif isinstance(value, str):
        try:
            number = Decimal(value)
        except InvalidOperation:
            raise ValueError(f"not a decimal number: {value!r}") from None
    elif isinstance(value, Decimal):
        number = value
    else:
        raise ValueError(f"a clearance is a Decimal, an int or a decimal string, not {type(value).__name__}")
    if not number.is_finite():
        raise ValueError("a clearance must be finite")
    if number < 0:
        raise ValueError("a clearance cannot be negative")
    _, digits, exponent = number.as_tuple()
    assert isinstance(exponent, int)
    if len(digits) > _MAX_DIGITS or not -_MAX_EXPONENT <= exponent <= _MAX_EXPONENT:
        raise ValueError(f"a clearance has at most {_MAX_DIGITS} digits and an exponent within +-{_MAX_EXPONENT}")
    return number.copy_abs() if number.is_zero() else number  # no negative zero


class ClearanceOverride(ContractModel):
    """The minimum clearance of one unordered pair of components, in the requirement's unit."""

    pair: tuple[str, str] = Field(description="Two component names; stored as (smaller, larger).")
    minimum: Decimal = Field(description="The minimum distance between the two surfaces, in the requirement's unit (decimal string in JSON).")

    @field_validator("pair", mode="before")
    @classmethod
    def _normalised(cls, pair: object) -> tuple[str, str]:
        return _pair(pair)

    @field_validator("minimum", mode="before")
    @classmethod
    def _exact(cls, value: object) -> Decimal:
        return _minimum(value)


class ClearanceRequirement(ContractModel):
    """How far apart the surfaces of the assembly's components must be. See the module documentation."""

    minimum: Decimal = Field(description="The default minimum distance between surfaces, in 'unit' (decimal string in JSON).")
    unit: LengthUnit = Field(description="The unit of 'minimum' and of every override. Required: there is no default.")
    overrides: tuple[ClearanceOverride, ...] = Field(default=(), description="Per-pair minimums; they take precedence. Sorted by pair.")
    limits: ClearanceLimits = Field(default_factory=ClearanceLimits, description="Bounds of the measurements; counted budgets are shared.")

    @field_validator("minimum", mode="before")
    @classmethod
    def _exact(cls, value: object) -> Decimal:
        return _minimum(value)

    @field_validator("overrides")
    @classmethod
    def _sorted(cls, overrides: tuple[ClearanceOverride, ...]) -> tuple[ClearanceOverride, ...]:
        seen: set[tuple[str, str]] = set()
        for override in overrides:
            if override.pair in seen:
                raise ValueError(f"the pair {override.pair!r} has more than one override")
            seen.add(override.pair)
        return tuple(sorted(overrides, key=lambda o: o.pair))

    def minimum_for(self, first: str, second: str) -> tuple[Decimal, bool]:
        """The minimum for the pair, in ``unit``, and whether an override supplied it."""
        key = (first, second) if first < second else (second, first)
        for override in self.overrides:
            if override.pair == key:
                return override.minimum, True
        return self.minimum, False


def required_squared(minimum: Decimal, unit: LengthUnit, mesh_unit: LengthUnit) -> tuple[int, int]:
    """``R2`` in ``mesh_unit`` squared, as a reduced fraction: ``(Fraction(minimum) * unit_factor(unit, mesh_unit))**2``."""
    value = (Fraction(minimum) * unit_factor(unit, mesh_unit)) ** 2
    return (value.numerator, value.denominator)


class ClearanceOutcome(StrEnum):
    """Whether a pair keeps its required clearance. The values are stable identifiers."""

    SATISFIED = "satisfied"
    """Proven: ``L2 >= R2`` (or touching with ``R = 0``)."""
    VIOLATED = "violated"
    """Proven: ``U2 < R2``, or the components touch (with ``R > 0``), intersect or contain one another."""
    UNDETERMINED = "undetermined"
    """Neither could be proven. Never a pass."""


class ClearanceMeasurement(ContractModel):
    """The clearance of one pair: the requirement applied, the measured bounds and the outcome."""

    required: Decimal = Field(description="The minimum applied to this pair, in 'unit' (decimal string in JSON).")
    unit: LengthUnit = Field(description="The unit of 'required' (the requirement's unit).")
    overridden: bool = Field(strict=True, description="Whether an override supplied 'required'.")
    required_squared: tuple[int, int] | None = Field(
        description="R2 in the meshes' unit squared, a reduced fraction. None when the two meshes have different units."
    )
    basis: InterferenceKind = Field(description="The interference kind the outcome rests on ('indeterminate' if not analysed).")
    distance: DistanceAnalysis | None = Field(description="The distance measurement; None when the decision did not need one.")
    outcome: ClearanceOutcome = Field(description="Whether the pair keeps the required clearance.")

    @field_validator("required", mode="before")
    @classmethod
    def _exact(cls, value: object) -> Decimal:
        return _minimum(value)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.outcome is not decide(self.basis, self.distance, self.required_squared):
            raise ValueError("the outcome does not follow from the basis, the distance and the requirement")
        return self


def decide(kind: InterferenceKind, distance: DistanceAnalysis | None, required: tuple[int, int] | None) -> ClearanceOutcome:
    """The clearance outcome of a pair. Exact; see the table in the module documentation.

    ``required`` is ``R2`` (None when the meshes' units differ); ``distance`` holds ``L2`` and ``U2`` (None when the
    pair was not measured).
    """
    if kind in _ALWAYS_VIOLATED:
        return ClearanceOutcome.VIOLATED
    if required is None:
        return ClearanceOutcome.UNDETERMINED
    r2 = Fraction(*required)
    if kind is InterferenceKind.TOUCHING:
        return ClearanceOutcome.SATISFIED if r2 == 0 else ClearanceOutcome.VIOLATED
    if distance is None:
        return ClearanceOutcome.UNDETERMINED
    upper, lower = distance.upper_squared_distance, distance.lower_squared_distance
    if upper is not None and Fraction(*upper) < r2:
        return ClearanceOutcome.VIOLATED
    if kind is InterferenceKind.SEPARATE and lower is not None and Fraction(*lower) >= r2:
        return ClearanceOutcome.SATISFIED
    return ClearanceOutcome.UNDETERMINED
