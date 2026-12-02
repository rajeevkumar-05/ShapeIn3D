"""Property 3: Costs move with their inputs (key).

Validates: Requirements 14.9, 19.3

# Feature: app-02-workshop, Property 3: Costs move with their inputs
"""

from __future__ import annotations

from dataclasses import replace
from fractions import Fraction

from hypothesis import given, settings
from hypothesis import strategies as st
from workshop_costs import STATE_OK, CostInputs, estimate

hundredths = st.integers(1, 5_000_000).map(lambda n: Fraction(n, 100))
steps_up = st.integers(1, 1_000_000).map(lambda n: Fraction(n, 100))

COST_STEPS = ("grams", "hours", "filament", "machine", "print")
#: The inputs whose growth can only raise the costs, and the cost steps each one can move.
RAISING = ("volume_cm3", "density", "fill", "price_per_kg", "machine_cost_per_hour")


@st.composite
def valid_inputs(draw: st.DrawFn) -> CostInputs:
    return CostInputs(
        volume_cm3=draw(hundredths),
        density=draw(hundredths),
        fill=draw(hundredths),
        price_per_kg=draw(hundredths),
        grams_per_hour=draw(hundredths),
        machine_cost_per_hour=draw(hundredths),
        cost_to_buy=draw(hundredths),
        quantity=draw(st.integers(1, 500)),
    )


@settings(max_examples=100, deadline=None)
@given(inputs=valid_inputs(), changed=st.sampled_from(RAISING), more=steps_up)
def test_raising_an_input_never_lowers_a_cost(inputs: CostInputs, changed: str, more: Fraction) -> None:
    before = estimate(inputs)
    after = estimate(replace(inputs, **{changed: getattr(inputs, changed) + more}))
    for name in COST_STEPS:
        low, high = before.step(name), after.step(name)
        assert low.state == high.state == STATE_OK
        assert low.per_piece is not None and high.per_piece is not None
        assert high.per_piece >= low.per_piece
        assert low.total is not None and high.total is not None
        assert high.total >= low.total
    # The price of the filament and the machine rate leave the other chain alone.
    if changed == "price_per_kg":
        assert after.step("hours").per_piece == before.step("hours").per_piece
    if changed == "machine_cost_per_hour":
        assert after.step("filament").per_piece == before.step("filament").per_piece
    # The saving moves the other way: dearer printing never saves more.
    assert after.step("saving").per_piece <= before.step("saving").per_piece  # type: ignore[operator]


@settings(max_examples=100, deadline=None)
@given(inputs=valid_inputs(), more=steps_up)
def test_faster_printing_never_raises_time_or_machine_cost(inputs: CostInputs, more: Fraction) -> None:
    before = estimate(inputs)
    after = estimate(replace(inputs, grams_per_hour=inputs.grams_per_hour + more))  # type: ignore[operator]
    for name in ("hours", "machine", "print"):
        low, high = before.step(name), after.step(name)
        assert low.per_piece is not None and high.per_piece is not None
        assert high.per_piece <= low.per_piece
        assert low.total is not None and high.total is not None
        assert high.total <= low.total
    # Grams and the filament cost do not depend on the speed.
    assert after.step("grams").per_piece == before.step("grams").per_piece
    assert after.step("filament").per_piece == before.step("filament").per_piece
