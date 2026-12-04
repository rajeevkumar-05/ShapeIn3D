"""The Dashboard: Below_Stock order, recent prints, tools made, the Monthly_Saving and the empty message, and
``GET /api/overview`` (Requirements 4.1 to 4.5, 4.8, 4.9, 14.10). In memory, apart from one app test in a temporary folder.
"""

from __future__ import annotations

import datetime
import shutil
from collections.abc import Iterator
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import workshop_dashboard as dash
from conftest import WORKSHOP_DIR, make_workshop_layout
from workshop_app import WorkshopApp
from workshop_paths import WorkshopPaths
from workshop_printlog import HEADER_BYTES, LogLine, encode_line, make_line
from workshop_server import ApiRequest
from workshop_shelf import ShelfEntry

TODAY = datetime.date(2025, 6, 15)
RUPEE = "\u20b9"


def entry(pack: str, name: str, stock: int, keep: int, machine: str = "Press") -> ShelfEntry:
    return ShelfEntry(pack, name, machine, keep, stock, None, False, None, "2025-01-01")


def log_line(
    day: datetime.date = TODAY,
    *,
    quantity: int = 1,
    buy: float | None = 10,
    cost: float | None = 4,
    currency: str = RUPEE,
    part: str = "PT1_seal",
) -> LogLine:
    return make_line(
        day=day,
        part=part,
        name="Seal",
        quantity=quantity,
        reason="restock",
        printer="Ender",
        material="PLA",
        grams=20,
        cost_to_print=cost,
        cost_to_buy_each=buy,
        currency=currency,
    )


def allow(_: ShelfEntry) -> dash.Offer:
    return dash.Offer(True)


# --- Below_Stock (4.1) ---------------------------------------------------------------------------------------------


def test_below_stock_holds_only_short_entries_lowest_ratio_first_then_name_then_pack() -> None:
    entries = [
        entry("PT1_enough", "Enough", 5, 5),
        entry("PT2_half", "Half", 1, 2),
        entry("PT3_none", "None left", 0, 4),
        entry("PT5_b", "Same", 1, 2),
        entry("PT4_a", "Same", 1, 2),
        entry("PT6_quarter", "Quarter", 1, 4),
        entry("PT7_above", "Above", 9, 2),
    ]
    items = dash.below_stock(entries, allow)
    assert [i.pack for i in items] == ["PT3_none", "PT6_quarter", "PT2_half", "PT4_a", "PT5_b"]
    first = items[0]
    assert (first.name, first.machine, first.in_stock, first.keep, first.gap) == ("None left", "Press", 0, 4, 4)


def test_each_below_stock_entry_has_a_reprint_button_or_its_reason() -> None:
    def decide(item: ShelfEntry) -> dash.Offer:
        if item.pack == "PT1_ok":
            return dash.Offer(True)
        return dash.Offer(False, "Use the official replacement part", "safety_critical")

    items = dash.below_stock([entry("PT1_ok", "A", 0, 1), entry("PT2_no", "B", 0, 2)], decide)
    by_pack = {i.pack: i.as_json() for i in items}
    assert by_pack["PT1_ok"]["reprint"] is True and by_pack["PT1_ok"]["reason"] is None
    assert by_pack["PT2_no"]["reprint"] is False
    assert by_pack["PT2_no"]["reason"] == "Use the official replacement part"
    assert by_pack["PT2_no"]["reasonCode"] == "safety_critical"


# --- Recent prints (4.2) ----------------------------------------------------------------------------------------------


def test_recent_prints_are_the_last_ten_lines_newest_first() -> None:
    lines = [log_line(TODAY, quantity=n) for n in range(1, 13)]
    recent = dash.recent_prints(lines)
    assert [line.quantity_value for line in recent] == [12, 11, 10, 9, 8, 7, 6, 5, 4, 3]
    assert dash.recent_prints(lines[:2]) == [lines[1], lines[0]]
    assert dash.recent_prints([]) == []


def test_a_recent_print_shows_date_part_quantity_reason_and_the_estimated_cost() -> None:
    shown = dash.print_json(log_line(TODAY, quantity=3, cost=4.5))
    assert shown["date"] == "2025-06-15"
    assert (shown["part"], shown["name"], shown["quantity"], shown["reason"]) == ("PT1_seal", "Seal", 3, "restock")
    assert shown["costText"] == f"{RUPEE}4.50"
    assert dash.print_json(log_line(TODAY, cost=None))["costText"] is None


# --- Tools made (4.3) ---------------------------------------------------------------------------------------------------


def test_tools_made_counts_passing_approved_tools_and_lists_the_five_newest() -> None:
    facts = [dash.ToolFact(f"TL{n}_t", f"Tool {n}", True, n * 10) for n in range(1, 8)]
    facts.append(dash.ToolFact("TL8_unapproved", "Not approved", False, 999))
    made = dash.tools_made(facts)
    assert made.count == 7
    assert [t.pack for t in made.newest] == ["TL7_t", "TL6_t", "TL5_t", "TL4_t", "TL3_t"]
    assert dash.tools_made([]).count == 0


# --- Monthly_Saving (4.4, 4.5, 14.10, D9, N7) ------------------------------------------------------------------------


def test_the_monthly_saving_covers_the_months_complete_lines_in_the_current_currency() -> None:
    lines = [
        log_line(TODAY, quantity=2, buy=10, cost=4),  # 20 - 4 = 16
        log_line(datetime.date(2025, 6, 1), quantity=1, buy=7.5, cost=2.25),  # 5.25
        log_line(datetime.date(2025, 5, 31), quantity=9, buy=100, cost=1),  # last month
        log_line(datetime.date(2025, 7, 1), quantity=9, buy=100, cost=1),  # next month
        log_line(TODAY, buy=None, cost=3),  # no cost to buy
        log_line(TODAY, buy=5, cost=None),  # no cost to print
        log_line(TODAY, currency="$", buy=50, cost=1),  # another currency
    ]
    saving = dash.monthly_saving(lines, TODAY, RUPEE)
    assert saving.amount == Fraction(2125, 100)
    assert (saving.covered, saving.left_out_missing, saving.left_out_currency, saving.month_lines) == (2, 2, 1, 5)
    body = saving.as_json()
    assert body["label"] == "estimated"
    assert body["amount"] == "21.25" and body["text"] == f"{RUPEE}21.25"
    assert body["month"] == "June 2025"
    assert body["covered"] == 2 and body["leftOut"] == 3
    assert "2 lines" in body["how"]
    assert "2 lines without a cost" in body["leftOutText"]
    assert f"1 line in another currency than {RUPEE}" in body["leftOutText"]


def test_a_line_in_another_currency_is_left_out_and_counted_even_with_both_costs() -> None:
    saving = dash.monthly_saving([log_line(TODAY, currency="$", buy=50, cost=1)], TODAY, RUPEE)
    assert saving.amount == 0 and saving.covered == 0 and saving.left_out_currency == 1
    assert saving.left_out_text == f"Left out: 1 line in another currency than {RUPEE}."
    # The same line counts when the current Currency is the dollar.
    assert dash.monthly_saving([log_line(TODAY, currency="$", buy=50, cost=1)], TODAY, "$").amount == 49


def test_a_negative_monthly_saving_says_printing_costs_more() -> None:
    saving = dash.monthly_saving([log_line(TODAY, quantity=1, buy=2, cost=5)], TODAY, RUPEE)
    assert saving.amount == -3
    assert saving.amount_text == f"printing costs {RUPEE}3.00 more"


def test_month_of_uses_the_local_calendar_month() -> None:
    assert dash.month_of(datetime.date(2025, 1, 31)) == (2025, 1)
    late_utc = datetime.datetime(2025, 1, 31, 23, 30, tzinfo=datetime.UTC)
    assert dash.month_of(late_utc, datetime.timezone(datetime.timedelta(hours=2))) == (2025, 2)
    assert dash.month_of(late_utc, datetime.UTC) == (2025, 1)
    assert dash.month_of(datetime.datetime(2025, 3, 1, 0, 5)) == (2025, 3)


# --- The empty message (4.8) -------------------------------------------------------------------------------------------


def build(**options: Any) -> dash.Dashboard:
    values: dict[str, Any] = {
        "entries": [],
        "lines": [],
        "tools": [],
        "tool_packs": 0,
        "decide": allow,
        "today": TODAY,
        "currency": RUPEE,
    }
    values.update(options)
    return dash.build_dashboard(**values)


def test_nothing_at_all_gives_the_empty_message() -> None:
    body = build().as_json()
    assert body["empty"] is True
    assert body["emptyText"] == "Nothing here yet: make a tool, add a spare part or open the example"


@pytest.mark.parametrize(
    "options",
    [
        {"entries": [entry("PT1_a", "A", 1, 1)]},
        {"tool_packs": 1},
        {"lines": [log_line()]},
        {"entries": None, "shelf_message": "broken"},
        {"lines": None, "log_message": "broken"},
    ],
)
def test_anything_on_the_workshop_or_an_unreadable_file_gives_no_empty_message(options: dict[str, Any]) -> None:
    body = build(**options).as_json()
    assert body["empty"] is False and body["emptyText"] is None


# --- GET /api/overview (4.7, 4.9, 15.2) ---------------------------------------------------------------------------------


SERVER = SimpleNamespace(instance="instance-1", system="windows")


def overview(app: WorkshopApp, **query: str) -> Any:
    request = ApiRequest("GET", ("api", "overview"), {k: [v] for k, v in query.items()}, None, None, None, SERVER)  # type: ignore[arg-type]
    return app.handle(request)


@pytest.fixture
def app(tmp_path: Path) -> Iterator[WorkshopApp]:
    workshop = make_workshop_layout(tmp_path)
    for name in ("printers.json", "materials.json"):
        shutil.copy(WORKSHOP_DIR / "Assets" / name, workshop / "Assets" / name)
    made = WorkshopApp(WorkshopPaths.discover(tmp_path), loader=lambda folder: None, today=lambda: TODAY)
    yield made
    made.close()


def test_the_overview_of_an_empty_workshop_carries_every_part_of_the_payload(app: WorkshopApp) -> None:
    response = overview(app)
    assert response.status == 200
    body = response.body
    assert set(body) == {
        "instance", "revision", "startCommand", "view", "nextStep", "settings", "setup", "printers", "tools",
        "shelf", "dashboard", "events", "examples",
    }  # fmt: skip
    assert body["instance"] == "instance-1" and body["view"] == "dashboard"
    assert body["nextStep"] == "Finish the setup checklist"
    assert body["setup"]["finished"] is False
    assert body["tools"] == [] and body["events"] == [] and body["examples"] == []
    assert body["shelf"] == {"readable": True, "message": None, "count": 0, "belowStock": 0}
    assert body["dashboard"]["empty"] is True
    assert body["startCommand"].endswith("BenchKeeper\\main.py")


def test_the_overview_dashboard_uses_the_shelf_the_log_and_the_current_currency(app: WorkshopApp) -> None:
    app.settings.save_item("currency", "$")
    app.settings.save_item("printers", [{"name": "Ender", "bed": [220, 220, 250], "nozzle": 0.4, "gramsPerHour": 12, "from": "the person"}])
    app.shelf.add({"name": "Seal", "machine": "Pump", "keep": 3, "inStock": 1, "costToBuy": 9, "safetyCritical": False})
    lines = [log_line(TODAY, quantity=2, buy=10, cost=4, currency="$"), log_line(TODAY, currency=RUPEE)]
    app.paths.print_log.write_bytes(HEADER_BYTES + b"".join(encode_line(line) for line in lines))
    body = overview(app).body
    assert body["shelf"]["count"] == 1 and body["shelf"]["belowStock"] == 1
    below = body["dashboard"]["belowStock"]
    assert [(b["name"], b["inStock"], b["keep"]) for b in below] == [("Seal", 1, 3)]
    # The new Part_Pack has no design yet, so its Reprint button gives the reason.
    assert below[0]["reprint"] is False and below[0]["reason"]
    saving = body["dashboard"]["monthlySaving"]
    assert saving["currency"] == "$" and saving["amount"] == "16.00"
    assert saving["covered"] == 1 and saving["leftOutOtherCurrency"] == 1
    assert len(body["dashboard"]["recentPrints"]) == 2
    assert body["dashboard"]["empty"] is False


def test_the_overview_leaves_the_example_packs_out_of_the_dashboard(app: WorkshopApp) -> None:
    example = app.paths.example_tools / "TL1_example_guide"
    example.mkdir(parents=True)
    (example / "design.json").write_text("{}", encoding="utf-8")
    app.watcher.look_once()
    body = overview(app).body
    assert body["tools"] == []
    assert body["dashboard"]["empty"] is True
    assert body["dashboard"]["toolsMade"] == {"count": 0, "newest": []}
    # What the examples module will list is carried as it is.
    app.examples_list = lambda: [{"name": "TL1_example_guide", "kind": "tool", "title": "Drill guide"}]
    assert overview(app).body["examples"] == [{"name": "TL1_example_guide", "kind": "tool", "title": "Drill guide"}]


@pytest.mark.parametrize(
    "query",
    [
        {"view": "elsewhere"},
        {"view": "object"},
        {"view": "object", "pack": "not a pack"},
        {"view": "object", "pack": "TL1_a", "example": "TL1_a"},
        {"since": "-1"},
        {"since": "x"},
    ],
)
def test_the_overview_refuses_a_bad_query(app: WorkshopApp, query: dict[str, str]) -> None:
    response = overview(app, **query)
    assert response.status == 400 and response.body["error"]["code"] == "bad_query"
