"""The Cost_Estimate: six steps from the design's volume to the saving against buying the part (pure).

Standard library only. ``estimate`` works on exact fractions of the numbers it is given and never rounds them;
rounding happens only in the display texts (grams to 1 g, time to the minute, money to 2 decimals in the Currency).
A step whose input is missing takes the state of the first missing input, and so does every step that needs it
(Requirement 14.8).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Any

STATE_OK = "ok"
STATE_NOT_SET = "not_set"
STATE_CANT_MEASURE = "cant_measure"

TEXT_NOT_SET = "not set"
TEXT_CANT_MEASURE = "can't be measured"
STATE_TEXT = {STATE_NOT_SET: TEXT_NOT_SET, STATE_CANT_MEASURE: TEXT_CANT_MEASURE}

MIN_QUANTITY = 1
MAX_QUANTITY = 500
DEFAULT_CURRENCY = "\u20b9"
ESTIMATE_LABEL = "estimate"

STEP_NAMES = ("grams", "hours", "filament", "machine", "print", "saving")
LABELS = {
    "grams": "Filament used",
    "hours": "Print time",
    "filament": "Filament cost",
    "machine": "Machine cost",
    "print": "Cost to print",
    "saving": "Saving",
}

#: Each input a step can be missing, with its state and what to enter.
VOLUME = "volume"
MATERIAL = "material"
GRAMS_PER_HOUR = "grams_per_hour"
PRICE_PER_KG = "price_per_kg"
MACHINE_COST = "machine_cost_per_hour"
COST_TO_BUY = "cost_to_buy"
MISSING: dict[str, tuple[str, str]] = {
    VOLUME: (STATE_CANT_MEASURE, "the design's volume could not be worked out: check that the design builds"),
    MATERIAL: (STATE_NOT_SET, "choose a material, or add one in the settings"),
    GRAMS_PER_HOUR: (STATE_NOT_SET, "enter the grams per hour of the printer in the settings"),
    PRICE_PER_KG: (STATE_NOT_SET, "enter the price per kg of the material in the settings"),
    MACHINE_COST: (STATE_NOT_SET, "enter the machine cost per hour in the settings"),
    COST_TO_BUY: (STATE_NOT_SET, "enter the cost to buy on the parts shelf"),
}

Number = int | float | Fraction | Decimal

_HALF = Fraction(1, 2)


# --- Exact numbers and display ------------------------------------------------------------------------------------------


def exact(value: object) -> Fraction | None:
    """The exact value of a finite number as a fraction (a float by its shortest text, as it was typed), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, Decimal):
        return Fraction(value) if value.is_finite() else None
    if isinstance(value, float):
        return Fraction(Decimal(repr(value))) if math.isfinite(value) else None
    return None


def round_half_up(value: Fraction) -> int:
    """The whole number nearest to ``value`` (a half goes up); ``value`` is zero or more."""
    return math.floor(value + _HALF)


def fixed(value: Fraction, places: int) -> str:
    """``value`` with ``places`` decimals, a half rounded away from zero."""
    scale = 10**places
    cents = round_half_up(abs(value) * scale)
    sign = "-" if value < 0 and cents else ""
    whole, part = divmod(cents, scale)
    return f"{sign}{whole}.{part:0{places}d}" if places else f"{sign}{whole}"


def plain(value: Fraction, places: int = 3) -> str:
    """``value`` to at most ``places`` decimals with no trailing zeros: 1.24 gives ``1.24``, 0.5 gives ``0.5``."""
    text = fixed(value, places)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def grams_text(grams: Fraction) -> str:
    return f"{round_half_up(grams)} g"


def time_text(hours: Fraction) -> str:
    """``H h MM min``, rounded to the minute."""
    minutes = round_half_up(hours * 60)
    return f"{minutes // 60} h {minutes % 60:02d} min"


def money_text(amount: Fraction, currency: str) -> str:
    """Money with 2 decimals after the Currency; a negative amount has a minus sign in front of the Currency."""
    text = fixed(amount, 2)
    return f"-{currency}{text[1:]}" if text.startswith("-") else f"{currency}{text}"


def saving_text(saving: Fraction, currency: str) -> str:
    """A saving, or ``printing costs <amount> more`` when it is below zero (Requirement 14.5)."""
    if saving < 0:
        return f"printing costs {money_text(-saving, currency)} more"
    return money_text(saving, currency)


# --- The model ----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CostInputs:
    """What the estimate needs. None means "not set"; a ``volume_cm3`` of None (or zero or less) means "can't be measured".

    ``density`` and ``fill`` come from the Material (both None when no Material is chosen).
    """

    volume_cm3: Number | None
    density: Number | None
    fill: Number | None
    price_per_kg: Number | None
    grams_per_hour: Number | None
    machine_cost_per_hour: Number | None
    cost_to_buy: Number | None
    quantity: int = 1
    currency: str = DEFAULT_CURRENCY


@dataclass(frozen=True)
class Step:
    """One step. ``per_piece`` and ``total`` are exact and unrounded (None unless ``state`` is ``ok``).

    ``text`` and ``total_text`` are the display values ("38 g", "not set"); ``how`` says how the value was worked out
    with the numbers used, or what to enter when it is missing.
    """

    name: str
    label: str
    per_piece: Fraction | None
    total: Fraction | None
    state: str
    how: str
    text: str
    total_text: str

    def as_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "state": self.state,
            "text": self.text,
            "totalText": self.total_text,
            "how": self.how,
            "estimate": True,
        }


@dataclass(frozen=True)
class CostEstimate:
    steps: tuple[Step, ...]
    quantity: int
    currency: str

    def step(self, name: str) -> Step:
        for step in self.steps:
            if step.name == name:
                return step
        raise KeyError(name)


def _missing_step(name: str, leaf: str) -> Step:
    state, enter = MISSING[leaf]
    state_text = STATE_TEXT[state]
    return Step(name, LABELS[name], None, None, state, f"{state_text}: {enter}", state_text, state_text)


def _inherited(name: str, source: Step) -> Step:
    """A step that needs ``source`` and cannot be worked out: it takes the same state and the same "what to enter"."""
    return Step(name, LABELS[name], None, None, source.state, source.how, source.text, source.total_text)


def _ok_step(
    name: str, per_piece: Fraction, quantity: int, text: str, total_text: str, how: str
) -> Step:
    return Step(name, LABELS[name], per_piece, per_piece * quantity, STATE_OK, how, text, total_text)


def estimate(inputs: CostInputs) -> CostEstimate:
    """Work out the six steps (Requirements 14.2 to 14.8). ``quantity`` is 1 to 500."""
    quantity, currency = inputs.quantity, inputs.currency
    if isinstance(quantity, bool) or not isinstance(quantity, int) or not MIN_QUANTITY <= quantity <= MAX_QUANTITY:
        raise ValueError(f"the quantity is {MIN_QUANTITY} to {MAX_QUANTITY}")
    volume = exact(inputs.volume_cm3)
    if volume is not None and volume <= 0:
        volume = None
    density, fill = exact(inputs.density), exact(inputs.fill)
    gph, price = exact(inputs.grams_per_hour), exact(inputs.price_per_kg)
    machine_rate, buy = exact(inputs.machine_cost_per_hour), exact(inputs.cost_to_buy)

    def money(amount: Fraction) -> str:
        return money_text(amount, currency)

    # grams = volume x density x fill
    if volume is None:
        grams = _missing_step("grams", VOLUME)
    elif density is None or fill is None:
        grams = _missing_step("grams", MATERIAL)
    else:
        value = volume * density * fill
        how = f"{grams_text(value)} = {fixed(volume, 1)} cm\u00b3 \u00d7 {plain(density)} g/cm\u00b3 \u00d7 {plain(fill)} fill"
        grams = _ok_step("grams", value, quantity, grams_text(value), grams_text(value * quantity), how)

    # hours = grams / grams per hour
    if grams.per_piece is None:
        hours = _inherited("hours", grams)
    elif gph is None:
        hours = _missing_step("hours", GRAMS_PER_HOUR)
    else:
        value = grams.per_piece / gph
        how = f"{time_text(value)} = {grams.text} \u00f7 {plain(gph)} g/h"
        hours = _ok_step("hours", value, quantity, time_text(value), time_text(value * quantity), how)

    # filament cost = grams / 1000 x price per kg
    if grams.per_piece is None:
        filament = _inherited("filament", grams)
    elif price is None:
        filament = _missing_step("filament", PRICE_PER_KG)
    else:
        value = grams.per_piece / 1000 * price
        how = f"{money(value)} = {grams.text} \u00f7 1000 \u00d7 {money(price)}/kg"
        filament = _ok_step("filament", value, quantity, money(value), money(value * quantity), how)

    # machine cost = hours x machine cost per hour
    if hours.per_piece is None:
        machine = _inherited("machine", hours)
    elif machine_rate is None:
        machine = _missing_step("machine", MACHINE_COST)
    else:
        value = hours.per_piece * machine_rate
        how = f"{money(value)} = {hours.text} \u00d7 {money(machine_rate)}/h"
        machine = _ok_step("machine", value, quantity, money(value), money(value * quantity), how)

    # cost to print = filament cost + machine cost
    if filament.per_piece is None:
        printed = _inherited("print", filament)
    elif machine.per_piece is None:
        printed = _inherited("print", machine)
    else:
        value = filament.per_piece + machine.per_piece
        how = f"{money(value)} = {filament.text} + {machine.text}"
        printed = _ok_step("print", value, quantity, money(value), money(value * quantity), how)

    # saving = cost to buy - cost to print
    if buy is None:
        saving = _missing_step("saving", COST_TO_BUY)
    elif printed.per_piece is None:
        saving = _inherited("saving", printed)
    else:
        value = buy - printed.per_piece
        how = f"{money(value)} = {money(buy)} \u2212 {printed.text}"
        saving = _ok_step(
            "saving", value, quantity, saving_text(value, currency), saving_text(value * quantity, currency), how
        )

    return CostEstimate((grams, hours, filament, machine, printed, saving), quantity, currency)


def without_saving(cost: CostEstimate) -> tuple[Step, ...]:
    """The steps a Tool_Pack shows: a tool has no cost to buy, so it has no saving step."""
    return tuple(step for step in cost.steps if step.name != "saving")
