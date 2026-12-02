"""Property 2: Every cost step follows its formula, or says what is missing (key).

Validates: Requirements 14.2, 14.3, 14.4, 14.5, 14.6, 14.8, 19.3

# Feature: app-02-workshop, Property 2: Every cost step follows its formula, or says what is missing
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, localcontext
from fractions import Fraction
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st
from workshop_costs import (
    STATE_CANT_MEASURE,
    STATE_NOT_SET,
    STATE_OK,
    CostInputs,
    estimate,
)

CURRENCIES = ["\u20b9", "$", "EUR ", "kr"]


@st.composite
def numbers(draw: st.DrawFn, low: int, high: int) -> tuple[Any, Fraction]:
    """A number of hundredths as an int, a Decimal or a float, with its exact value."""
    hundredths = draw(st.integers(low, high))
    exact_value = Fraction(hundredths, 100)
    kind = draw(st.sampled_from(["decimal", "float", "int"]))
    if kind == "int" and hundredths % 100 == 0:
        return hundredths // 100, exact_value
    if kind == "float":
        return float(Decimal(hundredths).scaleb(-2)), exact_value
    return Decimal(hundredths).scaleb(-2), exact_value


def _display(value: Fraction, places: int) -> str:
    """Round half up with ``Decimal`` (not the module's own fractions code), then format."""
    with localcontext() as context:
        context.prec = 80
        exact_decimal = Decimal(value.numerator) / Decimal(value.denominator)
        return format(abs(exact_decimal).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP), "f")


def _money(value: Fraction, currency: str) -> str:
    text = _display(value, 2)
    return f"-{currency}{text}" if value < 0 and Decimal(text) != 0 else f"{currency}{text}"


def _time(hours: Fraction) -> str:
    minutes = int(_display(hours * 60, 0))
    return f"{minutes // 60} h {minutes % 60:02d} min"


def _saving(value: Fraction, currency: str) -> str:
    if value < 0:
        return f"printing costs {currency}{_display(value, 2)} more"
    return _money(value, currency)


@settings(max_examples=100, deadline=None)
@given(
    volume=st.none() | numbers(1, 5_000_000),
    material=st.none() | st.tuples(numbers(50, 300), numbers(5, 100)),
    price=st.none() | numbers(0, 1_000_000),
    gph=st.none() | numbers(10, 100_000),
    machine=st.none() | numbers(0, 100_000),
    buy=st.none() | numbers(0, 10_000_000),
    quantity=st.integers(1, 500),
    currency=st.sampled_from(CURRENCIES),
)
def test_every_step_follows_its_formula_or_says_what_is_missing(
    volume: Any,
    material: Any,
    price: Any,
    gph: Any,
    machine: Any,
    buy: Any,
    quantity: int,
    currency: str,
) -> None:
    def value(item: Any) -> Any:
        return None if item is None else item[0]

    def exact(item: Any) -> Fraction | None:
        return None if item is None else item[1]

    result = estimate(
        CostInputs(
            volume_cm3=value(volume),
            density=None if material is None else material[0][0],
            fill=None if material is None else material[1][0],
            price_per_kg=value(price),
            grams_per_hour=value(gph),
            machine_cost_per_hour=value(machine),
            cost_to_buy=value(buy),
            quantity=quantity,
            currency=currency,
        )
    )
    assert [s.name for s in result.steps] == ["grams", "hours", "filament", "machine", "print", "saving"]
    assert result.quantity == quantity and result.currency == currency

    # The states: the first missing input's state, passed on to every step that needs it.
    grams_state = STATE_CANT_MEASURE if volume is None else STATE_NOT_SET if material is None else STATE_OK
    hours_state = grams_state if grams_state != STATE_OK else STATE_OK if gph is not None else STATE_NOT_SET
    filament_state = grams_state if grams_state != STATE_OK else STATE_OK if price is not None else STATE_NOT_SET
    machine_state = hours_state if hours_state != STATE_OK else STATE_OK if machine is not None else STATE_NOT_SET
    print_state = filament_state if filament_state != STATE_OK else machine_state
    saving_state = STATE_NOT_SET if buy is None else print_state
    expected_states = [grams_state, hours_state, filament_state, machine_state, print_state, saving_state]
    assert [s.state for s in result.steps] == expected_states

    # The formulas, on the exact unrounded values.
    grams = hours = filament = machine_cost = printed = saving = None
    if grams_state == STATE_OK:
        grams = exact(volume) * material[0][1] * material[1][1]
        if hours_state == STATE_OK:
            hours = grams / exact(gph)
            if machine_state == STATE_OK:
                machine_cost = hours * exact(machine)
        if filament_state == STATE_OK:
            filament = grams / 1000 * exact(price)
    if print_state == STATE_OK:
        printed = filament + machine_cost
        if buy is not None:
            saving = exact(buy) - printed
    expected = [grams, hours, filament, machine_cost, printed, saving]
    for step, per_piece in zip(result.steps, expected, strict=True):
        assert step.per_piece == per_piece
        assert step.total == (None if per_piece is None else per_piece * quantity)
        if per_piece is None:
            assert step.total is None
            assert step.how.startswith({STATE_NOT_SET: "not set: ", STATE_CANT_MEASURE: "can't be measured: "}[step.state])
            assert step.text == step.total_text == step.how.split(":")[0]
        else:
            assert step.state == STATE_OK

    # The display texts: rounded only for display, and a negative saving as "printing costs <amount> more".
    if grams is not None:
        assert result.steps[0].text == f"{_display(grams, 0)} g"
        assert result.steps[0].total_text == f"{_display(grams * quantity, 0)} g"
    if hours is not None:
        assert result.steps[1].text == _time(hours)
        assert result.steps[1].total_text == _time(hours * quantity)
    for index, amount in ((2, filament), (3, machine_cost), (4, printed)):
        if amount is not None:
            assert result.steps[index].text == _money(amount, currency)
            assert result.steps[index].total_text == _money(amount * quantity, currency)
    if saving is not None:
        assert result.steps[5].text == _saving(saving, currency)
        assert result.steps[5].total_text == _saving(saving * quantity, currency)
        assert (saving < 0) == result.steps[5].text.startswith("printing costs ")
        if saving < 0:
            assert result.steps[5].text.endswith(" more")
