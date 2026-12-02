"""Property 21: the Monthly_Saving sums exactly this month's complete lines.

**Validates: Requirements 4.4, 4.5, 14.10, 19.18**

In memory only: the lines are made with ``make_line`` and never written to a file.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from fractions import Fraction

from hypothesis import given, settings
from hypothesis import strategies as st
from workshop_dashboard import monthly_saving
from workshop_printlog import REASONS, LogLine, make_line

TODAY = datetime.date(2025, 6, 15)
CURRENCIES = ("\u20b9", "$", "EUR")

costs = st.one_of(st.none(), st.decimals(min_value=Decimal(0), max_value=Decimal(5000), places=4))
# 61 days either side of the 15th reach the month before and the month after, and the year's other months.
days = st.integers(-61, 61).map(lambda offset: TODAY + datetime.timedelta(days=offset))


@st.composite
def log_lines(draw: st.DrawFn) -> LogLine:
    return make_line(
        day=draw(days),
        part="PT1_seal",
        name="Seal",
        quantity=draw(st.integers(1, 40)),
        reason=draw(st.sampled_from(REASONS)),
        printer="Ender",
        material="PLA",
        grams=draw(st.one_of(st.none(), st.integers(1, 200))),
        cost_to_print=draw(costs),
        cost_to_buy_each=draw(costs),
        currency=draw(st.sampled_from(CURRENCIES)),
    )


def expected(lines: list[LogLine], currency: str) -> tuple[Fraction, int, int]:
    """The sum, the covered count and the month's line count, worked out from the fields as written."""
    total = Fraction(0)
    covered = 0
    month_lines = 0
    for line in lines:
        day = datetime.date.fromisoformat(line.date)
        if (day.year, day.month) != (TODAY.year, TODAY.month):
            continue
        month_lines += 1
        if line.currency == currency and line.cost_to_buy_each != "" and line.cost_to_print != "":
            total += Fraction(line.cost_to_buy_each) * int(line.quantity) - Fraction(line.cost_to_print)
            covered += 1
    return total, covered, month_lines


@settings(max_examples=100, deadline=None)
@given(lines=st.lists(log_lines(), max_size=25), currency=st.sampled_from(CURRENCIES))
def test_the_monthly_saving_sums_exactly_the_months_complete_lines(lines: list[LogLine], currency: str) -> None:
    total, covered, month_lines = expected(lines, currency)
    result = monthly_saving(lines, TODAY, currency)
    assert result.amount == total
    assert result.covered == covered
    assert result.month_lines == month_lines
    assert result.covered + result.left_out == month_lines
    assert result.left_out_missing + result.left_out_currency == result.left_out
    assert result.left_out_currency == sum(
        1
        for line in lines
        if line.date.startswith("2025-06") and line.currency != currency
    )
    assert result.currency == currency
    assert result.as_json()["label"] == "estimated"
