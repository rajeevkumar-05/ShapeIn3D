"""Printer checks, the saving card, the shelf row and the status words (fixes 1, 2, 3, 5, and the smaller ones with them).

Offline: the app is called without HTTP, in a temporary repository; the status functions are pure.
"""

from __future__ import annotations

import datetime
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import workshop_dashboard as dash
import workshop_data
import workshop_settings as ws
from conftest import WORKSHOP_DIR
from workshop_app import WorkshopApp
from workshop_paths import WorkshopPaths, pack_dir
from workshop_report import ParsedReport
from workshop_server import ApiRequest, ApiResponse
from workshop_status import (
    MSG_CHECKING_DESIGN,
    MSG_KIRO_WORKING,
    PackFacts,
    Situation,
    compute_status,
    next_step,
    print_gate,
)

TODAY = datetime.date(2026, 12, 15)
SECOND = 1_000_000_000
OWN_PRINTER = {"name": "Ender", "bed": [220, 220, 250], "nozzle": 0.4, "gramsPerHour": 12, "from": "the person"}
SHELF_PART = {"name": "Pump seal", "machine": "Pump", "keep": 3, "inStock": 1, "costToBuy": 9, "safetyCritical": False}


@pytest.fixture
def app(temp_repo: Path) -> WorkshopApp:
    for name in ("printers.json", "materials.json"):
        shutil.copy(WORKSHOP_DIR / "Assets" / name, temp_repo / "my_apps" / "BenchKeeper" / "Assets" / name)
    return WorkshopApp(WorkshopPaths.discover(temp_repo), loader=lambda folder: None, today=lambda: TODAY)


def call(app: WorkshopApp, method: str, segments: tuple[str, ...], body: dict[str, Any] | None = None) -> ApiResponse:
    server = SimpleNamespace(instance="instance-1", system="windows")
    pack = segments[2] if len(segments) >= 3 and segments[1] == "shelf" else None
    folder = pack_dir(app.paths, pack) if pack is not None else None
    return app.handle(ApiRequest(method, segments, {}, body, pack, folder, cast(Any, server)))


def save(app: WorkshopApp, item: str, value: object) -> ApiResponse:
    return call(app, "POST", ("api", "settings", item), {"value": value})


# --- 1. An empty printer list is refused and does not tick the checklist -----------------------------------------------


def test_an_empty_printer_list_is_refused_with_a_plain_message(app: WorkshopApp) -> None:
    response = save(app, "printers", [])
    assert response.status == 400
    assert response.body["error"]["message"] == "Add at least one printer."
    assert not app.paths.settings_file.exists()


def test_an_empty_printer_list_leaves_the_file_and_the_tick_alone(app: WorkshopApp) -> None:
    assert save(app, "name", "Shop").status == 200
    assert "printers" not in app.settings_summary()["setup"]["saved"]
    before = app.paths.settings_file.read_bytes()
    assert save(app, "printers", []).status == 400
    assert app.paths.settings_file.read_bytes() == before
    setup = app.settings_summary()["setup"]
    assert setup["items"]["printers"] is False and setup["hasPrinter"] is False
    # Once a printer is saved the item is ticked, and removing the last one is refused again.
    assert save(app, "printers", [OWN_PRINTER]).status == 200
    assert app.settings_summary()["setup"]["items"]["printers"] is True
    assert save(app, "printers", []).status == 400
    assert len(app.settings.read().settings.printers) == 1


# --- 2. Listed printers carry an estimated grams per hour; the saving card names what is missing ----------------------


def test_every_listed_printer_has_an_estimated_grams_per_hour_in_range() -> None:
    printers = workshop_data.load_printer_list(WORKSHOP_DIR / "Assets" / "printers.json")
    assert printers
    for printer in printers:
        assert printer.grams_per_hour is not None, printer.id
        assert ws.GRAMS_PER_HOUR_MIN <= printer.grams_per_hour <= ws.GRAMS_PER_HOUR_MAX
        body = printer.as_json()
        assert body["gramsPerHour"] == printer.grams_per_hour and body["gramsPerHourIsEstimate"] is True


def test_the_printer_list_route_gives_the_estimate_and_it_saves_as_a_printer(app: WorkshopApp) -> None:
    listed = call(app, "GET", ("api", "printers")).body["printers"][0]
    entry = {"name": listed["model"], "bed": listed["bed"], "nozzle": listed["nozzle"], "gramsPerHour": listed["gramsPerHour"], "from": listed["id"]}
    assert save(app, "printers", [entry]).status == 200
    assert app.settings.read().settings.printers[0].grams_per_hour == listed["gramsPerHour"] > 0


def test_a_list_entry_without_or_with_a_wild_estimate_has_none() -> None:
    base = {"id": "x", "maker": "M", "model": "N", "bed": [200, 200, 200], "nozzle": 0.4, "source": "https://example.com", "read": "2026-12-01"}
    assert workshop_data.parse_list_printer(base).grams_per_hour is None  # type: ignore[union-attr]
    assert workshop_data.parse_list_printer({**base, "gramsPerHour": 5000}).grams_per_hour is None  # type: ignore[union-attr]
    assert workshop_data.parse_list_printer({**base, "gramsPerHour": 12}).grams_per_hour == 12  # type: ignore[union-attr]


def settings_with(**changes: Any) -> ws.Settings:
    printer = ws.Printer("p1", "Ender", (220, 220, 250), 0.4, 12, "the person")
    material = ws.Material("m1", "PLA", 1.24, "the person", "the person", 800, 0.5)
    base = ws.Settings("Shop", "$", (printer,), (material,), 20, ws.ITEMS)
    return ws.Settings(**{**base.__dict__, **changes})


def test_nothing_is_reported_missing_when_every_cost_setting_is_set() -> None:
    assert dash.missing_cost_settings(settings_with()) == []


def test_each_missing_setting_is_named_with_a_link_to_settings() -> None:
    no_speed = ws.Printer("p1", "Ender", (220, 220, 250), 0.4, None, "the person")
    no_price = ws.Material("m1", "PLA", 1.24, "the person", "the person", None, 0.5)
    missing = dash.missing_cost_settings(settings_with(printers=(no_speed,), materials=(no_price,), machine_cost_per_hour=None))
    assert [m.item for m in missing] == ["printers", "materials", "machine"]
    assert missing[0].text == "Grams per hour of Ender"
    assert missing[1].text == "Price per kg of PLA"
    assert missing[2].text == "Machine cost per hour"
    assert all(m.link == "#/settings" for m in missing)
    assert dash.missing_cost_settings(settings_with(printers=()))[0].text == "Add a printer"


def test_the_overview_saving_card_lists_the_missing_settings(app: WorkshopApp) -> None:
    printer = {**OWN_PRINTER, "gramsPerHour": None}
    assert save(app, "printers", [printer]).status == 200
    saving = call(app, "GET", ("api", "overview")).body["dashboard"]["monthlySaving"]
    texts = [m["text"] for m in saving["missingSettings"]]
    assert "Grams per hour of Ender" in texts and "Machine cost per hour" in texts
    assert all(m["link"] == "#/settings" for m in saving["missingSettings"])


# --- 3. The shelf row: no Reprint without a design, nothing to take at 0 -------------------------------------------------


def test_a_part_with_no_design_is_listed_as_no_design(app: WorkshopApp) -> None:
    # The page shows "Design it" instead of "Reprint" for this state.
    app.shelf.add(dict(SHELF_PART))
    entries = call(app, "GET", ("api", "shelf")).body["entries"]
    assert [(e["name"], e["state"], e["inStock"]) for e in entries] == [("Pump seal", "no_design", 1)]


def test_take_one_is_refused_at_zero_in_stock_and_with_unknown_fields(app: WorkshopApp) -> None:
    pack = app.shelf.add({**SHELF_PART, "inStock": 1})
    unknown = call(app, "POST", ("api", "shelf", pack, "take"), {"quantity": 5})
    assert unknown.status == 400 and unknown.body["error"]["code"] == "bad_entry"
    assert call(app, "POST", ("api", "shelf", pack, "take"), {}).body["inStock"] == 0
    again = call(app, "POST", ("api", "shelf", pack, "take"), {})
    assert again.status >= 400
    assert app.shelf.entry(pack).in_stock == 0  # type: ignore[union-attr]


# --- 6. The month in words, and the saved currency only ---------------------------------------------------------------


def test_the_saving_month_is_in_words() -> None:
    assert dash.month_label((2026, 12)) == "December 2026"
    assert dash.month_label((2025, 1)) == "January 2025"


def test_the_default_currency_is_shown_until_another_is_saved(app: WorkshopApp) -> None:
    body = call(app, "GET", ("api", "overview")).body["dashboard"]["monthlySaving"]
    assert body["currency"] == "\u20b9" and body["month"] == "December 2026"
    assert save(app, "name", "Shop").status == 200
    assert call(app, "GET", ("api", "overview")).body["dashboard"]["monthlySaving"]["currency"] == "\u20b9"
    assert save(app, "currency", "$").status == 200
    assert call(app, "GET", ("api", "overview")).body["dashboard"]["monthlySaving"]["currency"] == "$"


# --- 5. Waiting for a check says so plainly when Kiro is not in use ----------------------------------------------------------


def waiting(**changes: Any) -> PackFacts:
    """A design 1 s old with no report yet."""
    base: dict[str, Any] = {
        "name": "TL1_guide",
        "now_ns": 101 * SECOND,
        "design_exists": True,
        "design_loads": True,
        "design_mtime_ns": 100 * SECOND,
    }
    base.update(changes)
    return PackFacts(**base)


def test_while_kiro_works_the_words_still_say_so() -> None:
    status = compute_status(waiting())
    assert status.status.line == "Kiro is working…"
    assert print_gate(waiting()).why == MSG_KIRO_WORKING


def test_without_kiro_the_status_says_the_design_is_being_checked() -> None:
    facts = waiting(kiro_active=False)
    status = compute_status(facts)
    assert status.card_state == "kiro_working" and status.status.kind == "working" and status.status.spinner
    assert status.status.line == "Checking the design… try again in a moment"
    assert status.card_text == "Checking…"
    assert print_gate(facts).why == MSG_CHECKING_DESIGN == "Checking the design… try again in a moment."
    assert next_step(Situation(view="object", status=status)) == "Checking the design… try again in a moment"
    assert "Kiro" not in status.status.line and "Kiro" not in (print_gate(facts).why or "")


def test_a_finished_check_is_not_reworded_when_kiro_is_not_in_use() -> None:
    facts = waiting(
        kiro_active=False,
        now_ns=200 * SECOND,
        report=ParsedReport("PASSES EVERY CHECK", ()),
        report_mtime_ns=101 * SECOND,
        stl_mtime_ns=102 * SECOND,
    )
    assert compute_status(facts).card_state == "passes"
    assert print_gate(facts).holds


def test_the_app_counts_kiro_as_not_in_use_until_its_chat_is_ready(app: WorkshopApp) -> None:
    assert app._kiro_active() is False
