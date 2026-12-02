"""The Cost_Estimate (Requirements 14.2 to 14.8): fixed examples of the six steps and their "how" texts, "not set",
"can't be measured", rounding and a negative saving; then the Cost_Estimate in the Pack view (``GET /api/packs/<pack>``
with a printer, material and quantity choice).

The pure ``estimate`` needs no files. The Pack view tests call ``WorkshopApp.handle`` without HTTP, with a fake build
worker, no check and no slicer.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
import workshop_build_worker as worker
from conftest import WORKSHOP_DIR, make_workshop_layout
from test_workshop_pack_routes import (
    BASE,
    PRINTER,
    SECOND,
    fake_runner,
    make_passing,
    put,
)
from workshop_app import MSG_BAD_QUANTITY, MSG_CHOOSE_PRINTER, WorkshopApp
from workshop_builds import BuildManager
from workshop_costs import (
    STATE_CANT_MEASURE,
    STATE_NOT_SET,
    STATE_OK,
    CostInputs,
    estimate,
    exact,
    fixed,
    plain,
    without_saving,
)
from workshop_paths import WorkshopPaths
from workshop_runner import CapturedResult
from workshop_server import ApiRequest, ApiResponse

FULL = CostInputs(
    volume_cm3=61.3,
    density=1.24,
    fill=0.5,
    price_per_kg=25,
    grams_per_hour=26.5,
    machine_cost_per_hour=10,
    cost_to_buy=40,
    quantity=1,
    currency="\u20b9",
)
MINUS = "\u2212"
TIMES = "\u00d7"
DIVIDE = "\u00f7"
CUBIC = "cm\u00b3"


def texts(inputs: CostInputs) -> list[tuple[str, str, str, str]]:
    return [(s.name, s.state, s.text, s.how) for s in estimate(inputs).steps]


# --- The six steps and their "how" texts ---------------------------------------------------------------------------------


def test_the_six_steps_with_their_fixed_how_texts() -> None:
    assert texts(FULL) == [
        ("grams", STATE_OK, "38 g", f"38 g = 61.3 {CUBIC} {TIMES} 1.24 g/{CUBIC} {TIMES} 0.5 fill"),
        ("hours", STATE_OK, "1 h 26 min", f"1 h 26 min = 38 g {DIVIDE} 26.5 g/h"),
        ("filament", STATE_OK, "\u20b90.95", f"\u20b90.95 = 38 g {DIVIDE} 1000 {TIMES} \u20b925.00/kg"),
        ("machine", STATE_OK, "\u20b914.34", f"\u20b914.34 = 1 h 26 min {TIMES} \u20b910.00/h"),
        ("print", STATE_OK, "\u20b915.29", "\u20b915.29 = \u20b90.95 + \u20b914.34"),
        ("saving", STATE_OK, "\u20b924.71", f"\u20b924.71 = \u20b940.00 {MINUS} \u20b915.29"),
    ]


def test_values_stay_exact_and_totals_are_per_piece_times_quantity() -> None:
    result = estimate(replace(FULL, quantity=3))
    grams = result.step("grams")
    assert grams.per_piece == Fraction(613, 10) * Fraction(124, 100) * Fraction(1, 2) == Fraction(38006, 1000)
    assert grams.total == grams.per_piece * 3
    assert (grams.text, grams.total_text) == ("38 g", "114 g")
    assert result.step("print").total == result.step("print").per_piece * 3  # type: ignore[operator]
    assert result.step("print").total_text == "\u20b945.88"
    assert result.quantity == 3 and result.currency == "\u20b9"


def test_the_currency_is_the_persons() -> None:
    result = estimate(replace(FULL, currency="$"))
    assert result.step("print").text == "$15.29"
    assert result.step("print").how == "$15.29 = $0.95 + $14.34"


def test_a_tool_shows_no_saving_step() -> None:
    assert [s.name for s in without_saving(estimate(FULL))] == ["grams", "hours", "filament", "machine", "print"]


# --- Rounding --------------------------------------------------------------------------------------------------------------


def test_display_rounding_goes_half_up_and_only_in_the_texts() -> None:
    half_gram = estimate(CostInputs(1, 1, 0.5, None, None, None, None))
    assert half_gram.step("grams").text == "1 g" and half_gram.step("grams").per_piece == Fraction(1, 2)
    half_minute = estimate(CostInputs(1, 1, 1, None, 120, None, None))
    assert half_minute.step("hours").text == "0 h 01 min" and half_minute.step("hours").per_piece == Fraction(1, 120)
    half_cent = estimate(CostInputs(10, 1, 1, 0.5, None, None, None))
    assert half_cent.step("filament").text == "\u20b90.01" and half_cent.step("filament").per_piece == Fraction(1, 200)
    long_job = estimate(CostInputs(2000, 1, 1, None, 10, None, None))
    assert long_job.step("hours").text == "200 h 00 min"
    assert [fixed(Fraction(5, 2), 0), fixed(Fraction(-5, 2), 0), fixed(Fraction(-1, 1000), 2)] == ["3", "-3", "0.00"]
    assert [plain(Fraction(124, 100)), plain(Fraction(1, 2)), plain(Fraction(30, 1))] == ["1.24", "0.5", "30"]


def test_exact_reads_a_float_as_it_was_typed() -> None:
    assert exact(0.1) == Fraction(1, 10) and exact(True) is None and exact(float("nan")) is None
    assert exact("1") is None and exact(None) is None


# --- A negative saving --------------------------------------------------------------------------------------------------------


def test_a_negative_saving_reads_printing_costs_more() -> None:
    result = estimate(replace(FULL, cost_to_buy=10, quantity=2))
    saving = result.step("saving")
    assert saving.state == STATE_OK and saving.per_piece is not None and saving.per_piece < 0
    assert saving.text == "printing costs \u20b95.29 more"
    assert saving.total_text == "printing costs \u20b910.58 more"
    assert saving.how == f"-\u20b95.29 = \u20b910.00 {MINUS} \u20b915.29"


def test_a_saving_of_zero_is_money_not_a_cost() -> None:
    result = estimate(CostInputs(10, 1, 1, 100, 10, 0, 1))
    assert result.step("print").text == "\u20b91.00" and result.step("saving").text == "\u20b90.00"


# --- "not set" and "can't be measured" -------------------------------------------------------------------------------------------

NOT_SET_PRICE = "not set: enter the price per kg of the material in the settings"
NOT_SET_SPEED = "not set: enter the grams per hour of the printer in the settings"
NOT_SET_MACHINE = "not set: enter the machine cost per hour in the settings"
NOT_SET_MATERIAL = "not set: choose a material, or add one in the settings"
NOT_SET_BUY = "not set: enter the cost to buy on the parts shelf"
CANT_MEASURE = "can't be measured: the design's volume could not be worked out: check that the design builds"


def test_a_volume_that_cannot_be_measured_reaches_every_step_that_needs_it() -> None:
    for volume in (None, 0, -1, float("nan")):
        got = texts(replace(FULL, volume_cm3=volume))
        assert [(n, s, t) for n, s, t, _ in got] == [(n, STATE_CANT_MEASURE, "can't be measured") for n, *_ in got]
        assert {how for *_, how in got[:5]} == {CANT_MEASURE}
    # A part with no cost to buy: the saving asks for it first (its first missing input), the rest say what is missing.
    got = texts(replace(FULL, volume_cm3=None, cost_to_buy=None))
    assert got[5][1:] == (STATE_NOT_SET, "not set", NOT_SET_BUY) and got[4][1] == STATE_CANT_MEASURE


def test_a_missing_input_shows_not_set_and_the_other_steps_still_show() -> None:
    no_price = estimate(replace(FULL, price_per_kg=None))
    assert [s.state for s in no_price.steps] == [STATE_OK, STATE_OK, STATE_NOT_SET, STATE_OK, STATE_NOT_SET, STATE_NOT_SET]
    assert no_price.step("filament").how == NOT_SET_PRICE
    assert no_price.step("print").how == NOT_SET_PRICE and no_price.step("saving").how == NOT_SET_PRICE
    assert no_price.step("machine").text == "\u20b914.34" and no_price.step("hours").text == "1 h 26 min"

    no_speed = estimate(replace(FULL, grams_per_hour=None))
    assert [s.state for s in no_speed.steps] == [
        STATE_OK,
        STATE_NOT_SET,
        STATE_OK,
        STATE_NOT_SET,
        STATE_NOT_SET,
        STATE_NOT_SET,
    ]
    assert no_speed.step("hours").how == NOT_SET_SPEED and no_speed.step("machine").how == NOT_SET_SPEED
    assert no_speed.step("print").how == NOT_SET_SPEED

    no_rate = estimate(replace(FULL, machine_cost_per_hour=None))
    assert no_rate.step("machine").how == NOT_SET_MACHINE and no_rate.step("print").how == NOT_SET_MACHINE
    assert no_rate.step("filament").state == STATE_OK

    no_material = estimate(replace(FULL, density=None, fill=None))
    assert no_material.step("grams").how == NOT_SET_MATERIAL
    assert all(s.state == STATE_NOT_SET and s.total_text == "not set" for s in no_material.steps)

    no_buy = estimate(replace(FULL, cost_to_buy=None))
    assert no_buy.step("saving").how == NOT_SET_BUY and no_buy.step("print").state == STATE_OK


def test_a_missing_step_holds_no_value() -> None:
    for step in estimate(replace(FULL, price_per_kg=None, volume_cm3=None)).steps:
        assert step.per_piece is None and step.total is None


def test_a_quantity_outside_1_to_500_is_refused() -> None:
    for quantity in (0, 501, -1):
        with pytest.raises(ValueError):
            estimate(replace(FULL, quantity=quantity))
    estimate(replace(FULL, quantity=1))
    estimate(replace(FULL, quantity=500))


# --- The Cost_Estimate in the Pack view ---------------------------------------------------------------------------------------------

MATERIAL = {
    "name": "PLA",
    "density": 1.24,
    "densitySource": "the person",
    "densityRead": "the person",
    "pricePerKg": 800,
    "fill": 0.5,
}
PETG = {**MATERIAL, "name": "PETG", "density": 1.27, "pricePerKg": 1000}
FAST = {**PRINTER, "name": "Fast", "gramsPerHour": 24}


@pytest.fixture
def app(tmp_path: Path) -> WorkshopApp:
    workshop = make_workshop_layout(tmp_path)
    for name in ("printers.json", "materials.json"):
        shutil.copy(WORKSHOP_DIR / "Assets" / name, workshop / "Assets" / name)
    return WorkshopApp(
        WorkshopPaths.discover(tmp_path),
        builds=BuildManager(runner=fake_runner),
        loader=lambda folder: None,
        clock_ns=lambda: BASE + 100 * SECOND,
    )


def view(app: WorkshopApp, pack: str, query: dict[str, list[str]] | None = None) -> ApiResponse:
    folder = app.paths.tools / pack if pack.startswith("TL") else app.paths.parts / pack
    request = ApiRequest("GET", ("api", "packs", pack), query or {}, None, pack, folder, None)  # type: ignore[arg-type]
    return app.handle(request)


def ready_view(app: WorkshopApp, pack: str, sha: str, query: dict[str, list[str]] | None = None) -> ApiResponse:
    """Ask for the view (which queues the build), wait for the fake worker, then ask again."""
    view(app, pack, query)
    app.builds.wait(sha)
    return view(app, pack, query)


def cost_of(response: ApiResponse) -> dict[str, Any]:
    assert response.status == 200
    cost: dict[str, Any] = response.body["cost"]
    return cost


def test_a_tool_view_carries_five_steps_with_the_saved_printer_and_material(app: WorkshopApp) -> None:
    app.settings.save_item("printers", [PRINTER, FAST])
    app.settings.save_item("materials", [MATERIAL, PETG])
    app.settings.save_item("machine", 10)
    sha = make_passing(app.paths.tools / "TL1_guide")
    app.watcher.look_once()
    cost = cost_of(ready_view(app, "TL1_guide", sha))
    assert cost["label"] == "estimate" and cost["currency"] == "\u20b9" and cost["building"] is False
    assert [p["name"] for p in cost["printers"]] == ["Ender", "Fast"]
    assert [m["name"] for m in cost["materials"]] == ["PLA", "PETG"]
    assert (cost["printer"], cost["material"], cost["quantity"]) == ("p1", "m1", 1)
    assert [s["name"] for s in cost["steps"]] == ["grams", "hours", "filament", "machine", "print"]
    by_name = {s["name"]: s for s in cost["steps"]}
    # The fake build is 1.5 cm3: 1.5 x 1.24 x 0.5 = 0.93 g, at 12 g/h and 10 per hour.
    assert by_name["grams"]["text"] == "1 g" and by_name["hours"]["text"] == "0 h 05 min"
    assert by_name["filament"]["text"] == "\u20b90.74" and by_name["machine"]["text"] == "\u20b90.78"
    assert by_name["print"]["text"] == "\u20b91.52"
    assert by_name["grams"]["how"] == f"1 g = 1.5 {CUBIC} {TIMES} 1.24 g/{CUBIC} {TIMES} 0.5 fill"
    assert all(s["estimate"] is True for s in cost["steps"])


def test_the_query_chooses_printer_material_and_quantity(app: WorkshopApp) -> None:
    app.settings.save_item("printers", [PRINTER, FAST])
    app.settings.save_item("materials", [MATERIAL, PETG])
    app.settings.save_item("machine", 10)
    sha = make_passing(app.paths.tools / "TL1_guide")
    app.watcher.look_once()
    cost = cost_of(ready_view(app, "TL1_guide", sha, {"printer": ["p2"], "material": ["m2"], "quantity": ["4"]}))
    assert (cost["printer"], cost["material"], cost["quantity"]) == ("p2", "m2", 4)
    by_name = {s["name"]: s for s in cost["steps"]}
    # 1.5 x 1.27 x 0.5 = 0.9525 g each, at 24 g/h: 0.03969 h.
    assert by_name["grams"]["text"] == "1 g" and by_name["grams"]["totalText"] == "4 g"
    assert by_name["hours"]["text"] == "0 h 02 min" and by_name["hours"]["totalText"] == "0 h 10 min"
    assert by_name["filament"]["text"] == "\u20b90.95" and by_name["filament"]["totalText"] == "\u20b93.81"


def test_a_part_view_has_the_saving_from_its_cost_to_buy(app: WorkshopApp) -> None:
    app.settings.save_item("printers", [PRINTER])
    app.settings.save_item("materials", [MATERIAL])
    app.settings.save_item("machine", 10)
    pack = app.shelf.add({"name": "Pump seal", "machine": "Pump", "keep": 4, "inStock": 1, "costToBuy": 350, "safetyCritical": False})
    sha = make_passing(app.paths.parts / pack)
    app.watcher.look_once()
    cost = cost_of(ready_view(app, pack, sha, {"quantity": ["4"]}))
    assert [s["name"] for s in cost["steps"]][-1] == "saving"
    saving = cost["steps"][-1]
    assert saving["text"] == "\u20b9348.48" and saving["totalText"] == "\u20b91393.92"
    assert saving["how"] == f"\u20b9348.48 = \u20b9350.00 {MINUS} \u20b91.52"


def test_nothing_set_says_what_to_enter_and_nothing_is_invented(app: WorkshopApp) -> None:
    sha = make_passing(app.paths.tools / "TL1_guide")
    app.watcher.look_once()
    cost = cost_of(ready_view(app, "TL1_guide", sha))
    assert cost["printer"] is None and cost["printers"] == []
    by_name = {s["name"]: s for s in cost["steps"]}
    assert by_name["grams"]["state"] == STATE_OK  # the default PLA has a density and a fill
    assert by_name["hours"]["how"] == NOT_SET_SPEED
    assert by_name["filament"]["how"] == NOT_SET_PRICE
    assert by_name["machine"]["how"] == NOT_SET_SPEED


# --- The volume from a real build_design, through the worker ------------------------------------------------------------------

#: A 40 x 40 x 20 mm block: 32.0 cm3.
SMALL_DESIGN = {"name": "block", "parts": [{"name": "body", "features": [{"block": "box", "size": [40, 40, 20], "at": [0, 0, 0]}]}]}
#: A design the worker cannot build (a block the building blocks do not offer): no volume.
BROKEN_DESIGN = {"name": "x", "parts": [{"name": "p", "features": [{"block": "sphere"}]}]}


def worker_runner(args: list[str], **_: Any) -> CapturedResult:
    """The build worker's own function on the design copy named in the arguments (in this process, no subprocess)."""
    document = worker.build_document(args[args.index("--design") + 1])
    return CapturedResult(0, json.dumps(document).encode("utf-8"), b"", False)


@pytest.fixture
def real_app(tmp_path: Path) -> WorkshopApp:
    workshop = make_workshop_layout(tmp_path)
    for name in ("printers.json", "materials.json"):
        shutil.copy(WORKSHOP_DIR / "Assets" / name, workshop / "Assets" / name)
    made = WorkshopApp(
        WorkshopPaths.discover(tmp_path),
        builds=BuildManager(runner=worker_runner),
        loader=lambda folder: None,
        clock_ns=lambda: BASE + 100 * SECOND,
    )
    made.settings.save_item("printers", [PRINTER])
    made.settings.save_item("materials", [MATERIAL])
    made.settings.save_item("machine", 10)
    return made


def put_design(folder: Path, design: dict[str, Any]) -> str:
    """A passing Pack folder holding ``design``; returns the design's SHA-256."""
    text = json.dumps(design)
    put(folder / "design.json", text, BASE)
    put(folder / "report.txt", "PASSES EVERY CHECK\n", BASE + SECOND)
    put(folder / "part.stl", b"solid x\nendsolid x\n", BASE + 2 * SECOND)
    return hashlib.sha256(text.encode()).hexdigest()


def test_the_volume_comes_from_a_real_build_through_the_worker(real_app: WorkshopApp) -> None:
    sha = put_design(real_app.paths.tools / "TL1_block", SMALL_DESIGN)
    real_app.watcher.look_once()
    response = ready_view(real_app, "TL1_block", sha)
    assert response.body["build"]["state"] == "ready"
    assert response.body["build"]["totalVolumeCm3"] == pytest.approx(32.0)
    by_name = {s["name"]: s for s in cost_of(response)["steps"]}
    # 32.0 cm3 x 1.24 g/cm3 x 0.5 fill = 19.84 g, at 12 g/h: 1.6533 h; filament at 800 a kg, machine at 10 a hour.
    assert by_name["grams"]["text"] == "20 g"
    assert by_name["grams"]["how"] == f"20 g = 32.0 {CUBIC} {TIMES} 1.24 g/{CUBIC} {TIMES} 0.5 fill"
    assert by_name["hours"]["text"] == "1 h 39 min" and by_name["hours"]["how"] == f"1 h 39 min = 20 g {DIVIDE} 12 g/h"
    assert by_name["filament"]["text"] == "\u20b915.87" and by_name["machine"]["text"] == "\u20b916.53"
    assert by_name["print"]["text"] == "\u20b932.41"
    assert by_name["print"]["how"] == "\u20b932.41 = \u20b915.87 + \u20b916.53"
    assert "saving" not in by_name  # a tool has nothing to buy


def test_a_part_shows_its_saving_or_that_printing_costs_more(real_app: WorkshopApp) -> None:
    dear = real_app.shelf.add({"name": "Dear", "machine": "", "keep": 1, "inStock": 0, "costToBuy": 350, "safetyCritical": False})
    cheap = real_app.shelf.add({"name": "Cheap", "machine": "", "keep": 1, "inStock": 0, "costToBuy": 10, "safetyCritical": False})
    sha = put_design(real_app.paths.parts / dear, SMALL_DESIGN)
    put_design(real_app.paths.parts / cheap, SMALL_DESIGN)
    real_app.watcher.look_once()
    saving = cost_of(ready_view(real_app, dear, sha, {"quantity": ["2"]}))["steps"][-1]
    assert (saving["text"], saving["totalText"]) == ("\u20b9317.59", "\u20b9635.19")
    assert saving["how"] == f"\u20b9317.59 = \u20b9350.00 {MINUS} \u20b932.41"
    loss = cost_of(ready_view(real_app, cheap, sha, {"quantity": ["2"]}))["steps"][-1]
    assert (loss["text"], loss["totalText"]) == ("printing costs \u20b922.41 more", "printing costs \u20b944.81 more")
    assert loss["how"] == f"-\u20b922.41 = \u20b910.00 {MINUS} \u20b932.41"


def test_a_design_that_cannot_be_built_cannot_be_measured(real_app: WorkshopApp) -> None:
    sha = put_design(real_app.paths.tools / "TL1_broken", BROKEN_DESIGN)
    real_app.watcher.look_once()
    cost = cost_of(ready_view(real_app, "TL1_broken", sha))
    assert [s["state"] for s in cost["steps"]] == [STATE_CANT_MEASURE] * 5
    assert {s["text"] for s in cost["steps"]} == {"can't be measured"}
    assert {s["how"] for s in cost["steps"]} == {CANT_MEASURE}


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ({"printer": ["p9"]}, MSG_CHOOSE_PRINTER),
        ({"material": ["m9"]}, MSG_CHOOSE_PRINTER),
        ({"printer": ["p1", "p2"]}, MSG_CHOOSE_PRINTER),
        ({"quantity": ["0"]}, MSG_BAD_QUANTITY),
        ({"quantity": ["501"]}, MSG_BAD_QUANTITY),
        ({"quantity": ["two"]}, MSG_BAD_QUANTITY),
        ({"quantity": ["1", "2"]}, MSG_CHOOSE_PRINTER),
    ],
)
def test_a_bad_choice_is_refused_with_a_plain_message(app: WorkshopApp, query: dict[str, list[str]], message: str) -> None:
    app.settings.save_item("printers", [PRINTER, FAST])
    make_passing(app.paths.tools / "TL1_guide")
    app.watcher.look_once()
    response = view(app, "TL1_guide", query)
    assert response.status == 400 and response.body["error"]["message"] == message
