"""The Settings_File and the ``POST /api/settings/<item>`` routes (Requirements 3.6, 3.9, 3.10, 3.11, 19.7).

Offline: the app is called without HTTP, in a temporary repository.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, cast

import pytest
import workshop_files
import workshop_settings as ws
from conftest import WORKSHOP_DIR
from workshop_app import WorkshopApp
from workshop_paths import WorkshopPaths
from workshop_server import ApiRequest, ApiResponse

PRINTER = {"name": "Prusa MK4S", "bed": [250, 210, 220], "nozzle": 0.4, "gramsPerHour": 12.5, "from": "prusa-mk4s"}
MATERIAL = {
    "name": "Silk PLA",
    "density": 1.25,
    "densitySource": "the person",
    "densityRead": "the person",
    "pricePerKg": 1600,
    "fill": 0.4,
}
GOOD: dict[str, object] = {
    "name": "Sharma Engineering Works",
    "currency": "$",
    "printers": [PRINTER],
    "materials": [MATERIAL],
    "machine": 20,
}


@pytest.fixture
def app(temp_repo: Path) -> WorkshopApp:
    for name in ("printers.json", "materials.json"):
        shutil.copy(WORKSHOP_DIR / "Assets" / name, temp_repo / "my_apps" / "BenchKeeper" / "Assets" / name)
    return WorkshopApp(WorkshopPaths.discover(temp_repo))


def post(app: WorkshopApp, item: str, body: dict[str, Any] | None) -> ApiResponse:
    request = ApiRequest("POST", ("api", "settings", item), {}, body, None, None, cast(Any, None))
    return app.handle(request)


def save(app: WorkshopApp, item: str, value: object) -> ApiResponse:
    return post(app, item, {"value": value})


def settings_path(app: WorkshopApp) -> Path:
    return app.paths.settings_file


def error_code(response: ApiResponse) -> str:
    return str(response.body["error"]["code"])


# --- Each item saved and read back -----------------------------------------------------------------------------------


@pytest.mark.parametrize("item", ws.ITEMS)
def test_each_item_is_saved_and_read_back(app: WorkshopApp, item: str) -> None:
    response = save(app, item, GOOD[item])
    assert response.status == 200
    read = app.settings.read()
    assert read.status == "ok"
    assert item in read.settings.saved
    document = ws.settings_to_document(read.settings)
    if item == "name":
        assert document["name"] == GOOD["name"]
    elif item == "machine":
        assert document["machineCostPerHour"] == 20
    elif item == "printers":
        assert document["printers"] == [{"id": "p1", **PRINTER}]
    elif item == "materials":
        assert document["materials"] == [{"id": "m1", **MATERIAL}]
    else:
        assert document["currency"] == "$"
    assert response.body["settings"] == document


def test_saving_one_item_keeps_every_other_value(app: WorkshopApp) -> None:
    for item in ws.ITEMS:
        assert save(app, item, GOOD[item]).status == 200
    before = json.loads(settings_path(app).read_text(encoding="utf-8"))
    assert save(app, "currency", "USD").status == 200
    after = json.loads(settings_path(app).read_text(encoding="utf-8"))
    assert after.pop("currency") == "USD" and before.pop("currency") == "$"
    assert after == before


def test_defaults_before_any_save(app: WorkshopApp) -> None:
    read = app.settings.read()
    assert read.status == "missing"
    settings = read.settings
    assert settings.currency == "\u20b9"
    assert settings.name is None and settings.printers == () and settings.machine_cost_per_hour is None
    assert [m.name for m in settings.materials] == ["PLA", "PETG", "ABS", "TPU"]
    assert all(m.fill == 0.5 and m.price_per_kg is None for m in settings.materials)
    assert all(m.density_source.startswith("https://") for m in settings.materials)


def test_first_save_writes_the_defaults_with_that_item(app: WorkshopApp) -> None:
    assert save(app, "name", "  My shop  ").status == 200
    document = json.loads(settings_path(app).read_text(encoding="utf-8"))
    assert document["name"] == "My shop"
    assert document["currency"] == "\u20b9"
    assert [m["name"] for m in document["materials"]] == ["PLA", "PETG", "ABS", "TPU"]
    assert document["setup"] == {"saved": ["name"]}


def test_the_file_is_written_through_a_temporary_file(
    app: WorkshopApp, monkeypatch: pytest.MonkeyPatch, written_paths: list[str]
) -> None:
    real = workshop_files.atomic_write
    seen: list[Path] = []

    def spy(path: str | Path, data: bytes) -> None:
        seen.append(Path(path))
        real(path, data)

    monkeypatch.setattr(workshop_files, "atomic_write", spy)
    assert save(app, "name", "Shop").status == 200
    assert seen == [settings_path(app)]
    assert any(".workshop.json." in p and p.endswith(".tmp") for p in written_paths)


# --- Out-of-range values ---------------------------------------------------------------------------------------------

BAD_VALUES: list[tuple[str, object, str]] = [
    ("name", "", "1 to 80"),
    ("name", "   ", "1 to 80"),
    ("name", "x" * 81, "1 to 80"),
    ("name", "a\nb", "control"),
    ("name", 5, "1 to 80"),
    ("currency", "", "1 to 5"),
    ("currency", "ABCDEF", "1 to 5"),
    ("currency", None, "1 to 5"),
    ("printers", [{**PRINTER, "bed": [49, 210, 220]}], "50 to 1000"),
    ("printers", [{**PRINTER, "bed": [250, 1001, 220]}], "50 to 1000"),
    ("printers", [{**PRINTER, "bed": [250, 210]}], "50 to 1000"),
    ("printers", [{**PRINTER, "nozzle": 0.05}], "0.1 to 2"),
    ("printers", [{**PRINTER, "nozzle": 2.5}], "0.1 to 2"),
    ("printers", [{**PRINTER, "gramsPerHour": 0}], "0.1 to 1000"),
    ("printers", [{**PRINTER, "gramsPerHour": 1000.5}], "0.1 to 1000"),
    ("printers", [{**PRINTER, "nozzle": "0.4"}], "0.1 to 2"),
    ("printers", [{**PRINTER, "nozzle": True}], "0.1 to 2"),
    ("printers", [{**PRINTER, "name": ""}], "1 to 80"),
    ("printers", [{**PRINTER, "from": "not in the list"}], "1 to 80"),
    ("printers", [{**PRINTER, "id": "x1"}], "1 to 80"),
    ("printers", [{**PRINTER, "id": "p1"}, {**PRINTER, "id": "p1"}], "1 to 80"),
    ("printers", {"name": "x"}, "1 to 80"),
    ("materials", [{**MATERIAL, "density": 0.49}], "0.5 to 3"),
    ("materials", [{**MATERIAL, "density": 3.01}], "0.5 to 3"),
    ("materials", [{**MATERIAL, "pricePerKg": -1}], "0 or more"),
    ("materials", [{**MATERIAL, "fill": 0.04}], "0.05 to 1"),
    ("materials", [{**MATERIAL, "fill": 1.01}], "0.05 to 1"),
    ("materials", [{**MATERIAL, "fill": "0.5"}], "0.05 to 1"),
    ("materials", [{**MATERIAL, "name": "x" * 41}], "1 to 40"),
    ("materials", [MATERIAL, {**MATERIAL, "name": "SILK pla"}], "no other material"),
    ("materials", [{**MATERIAL, "densitySource": "http://example.com", "densityRead": "2026-12-01"}], "0.5 to 3"),
    ("materials", [{**MATERIAL, "densitySource": "https://example.com", "densityRead": "2026-13-45"}], "0.5 to 3"),
    ("machine", -0.5, "0 or more"),
    ("machine", "20", "0 or more"),
    ("machine", True, "0 or more"),
    ("machine", float("nan"), "0 or more"),
    ("machine", float("inf"), "0 or more"),
]


@pytest.mark.parametrize(("item", "value", "range_text"), BAD_VALUES)
def test_out_of_range_value_is_refused_and_the_file_is_unchanged(
    app: WorkshopApp, item: str, value: object, range_text: str
) -> None:
    for first in ws.ITEMS:
        assert save(app, first, GOOD[first]).status == 200
    before = settings_path(app).read_bytes()
    response = save(app, item, value)
    assert response.status == 400
    assert error_code(response) == "bad_setting"
    assert range_text in response.body["error"]["message"]
    assert settings_path(app).read_bytes() == before


def test_a_refused_first_save_creates_no_file(app: WorkshopApp) -> None:
    assert save(app, "name", "").status == 400
    assert not settings_path(app).exists()


@pytest.mark.parametrize("value", [0, 0.0, None])
def test_machine_cost_zero_or_not_set_is_accepted(app: WorkshopApp, value: object) -> None:
    assert save(app, "machine", value).status == 200
    assert app.settings.read().settings.machine_cost_per_hour == value
    assert "machine" in app.settings.read().settings.saved


def test_edge_values_are_accepted(app: WorkshopApp) -> None:
    printer = {"name": "x" * 80, "bed": [50, 1000, 50.5], "nozzle": 2.0, "gramsPerHour": None, "from": "the person"}
    material = {**MATERIAL, "density": 3.0, "fill": 0.05, "pricePerKg": None}
    assert save(app, "printers", [printer]).status == 200
    assert save(app, "materials", [material, {**material, "name": "Other", "density": 0.5, "fill": 1.0}]).status == 200
    assert save(app, "currency", "12345").status == 200
    assert save(app, "name", "n" * 80).status == 200


def test_ids_are_given_to_new_items(app: WorkshopApp) -> None:
    assert save(app, "printers", [PRINTER, {**PRINTER, "name": "Second"}]).status == 200
    printers = app.settings.read().settings.printers
    assert [p.id for p in printers] == ["p1", "p2"]
    assert save(app, "printers", [{**PRINTER, "id": "p2"}, {**PRINTER, "name": "New"}]).status == 200
    assert [p.id for p in app.settings.read().settings.printers] == ["p2", "p3"]


def test_a_printer_can_only_name_a_printer_list_id_or_the_person(app: WorkshopApp) -> None:
    assert save(app, "printers", [{**PRINTER, "from": "bambu-lab-a1"}]).status == 200
    assert save(app, "printers", [{**PRINTER, "from": "no-such-printer"}]).status == 400


@pytest.mark.parametrize("body", [None, {}, {"x": 1}, {"value": 1, "extra": 2}])
def test_a_body_without_exactly_one_value_is_refused(app: WorkshopApp, body: dict[str, Any] | None) -> None:
    response = post(app, "name", body)
    assert response.status == 400 and error_code(response) == "bad_setting"


def test_an_unknown_item_is_refused(app: WorkshopApp) -> None:
    response = save(app, "colour", "red")
    assert response.status == 404
    assert not settings_path(app).exists()


def test_only_post_is_accepted(app: WorkshopApp) -> None:
    request = ApiRequest("GET", ("api", "settings", "name"), {}, None, None, None, cast(Any, None))
    assert app.handle(request).status == 405


def test_a_failed_write_changes_nothing(app: WorkshopApp, monkeypatch: pytest.MonkeyPatch) -> None:
    assert save(app, "name", "Shop").status == 200
    before = settings_path(app).read_bytes()

    def fail(path: object, data: bytes) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(workshop_files, "atomic_write", fail)
    response = save(app, "name", "Other")
    assert response.status == 500 and error_code(response) == "write_failed"
    assert settings_path(app).read_bytes() == before


# --- The Setup_Checklist ---------------------------------------------------------------------------------------------


def test_the_checklist_is_finished_after_all_five_items_and_one_printer(app: WorkshopApp) -> None:
    assert app.settings_summary()["setup"]["finished"] is False
    for item in ws.ITEMS[:-1]:
        response = save(app, item, GOOD[item])
        assert response.body["setup"]["finished"] is False
    response = save(app, "machine", None)
    assert response.body["setup"]["finished"] is True
    assert response.body["setup"]["saved"] == list(ws.ITEMS)
    assert response.body["setup"]["message"] is None


def test_all_five_saved_but_no_printer_is_not_finished(app: WorkshopApp) -> None:
    for item in ws.ITEMS:
        if item != "printers":
            assert save(app, item, GOOD[item]).status == 200
    response = save(app, "printers", [])  # an empty list is refused, so the printers item is never ticked
    assert response.status == 400 and response.body["error"]["message"] == "Add at least one printer."
    setup = app.settings_summary()["setup"]
    assert setup["finished"] is False and setup["hasPrinter"] is False
    assert "printers" not in setup["saved"]


def test_a_missing_file_shows_a_welcome_not_an_error(app: WorkshopApp) -> None:
    setup = app.settings_summary()["setup"]
    assert setup["finished"] is False and setup["message"] == ws.MSG_WELCOME
    assert setup["message"] == "Welcome! Fill in the setup checklist to start."
    assert "could not be read" not in setup["message"] and "old file" not in setup["message"]
    assert not settings_path(app).exists()


def test_an_existing_file_that_cannot_be_read_keeps_the_error_message(app: WorkshopApp) -> None:
    settings_path(app).write_bytes(b"not json at all")
    setup = app.settings_summary()["setup"]
    assert setup["message"] == ws.MSG_UNREADABLE
    assert "could not be read" in setup["message"]


BROKEN_FILES = [
    b"not json at all",
    b"",
    b'{"format": 1}',
    b'{"format": 2, "name": null}',
    b"[1, 2]",
    b'{"a": 1, "a": 2}',
    b'\xff\xfe\x00',
]


@pytest.mark.parametrize("content", BROKEN_FILES)
def test_a_broken_file_shows_the_checklist_and_is_kept_until_a_save(app: WorkshopApp, content: bytes) -> None:
    settings_path(app).write_bytes(content)
    summary = app.settings_summary()
    assert summary["setup"]["finished"] is False
    assert summary["setup"]["message"] == ws.MSG_UNREADABLE
    # Reading, and a refused save, leave it where it is.
    assert save(app, "name", "").status == 400
    assert settings_path(app).read_bytes() == content
    assert list(settings_path(app).parent.glob("workshop.json.broken-*")) == []
    # The first good save keeps it under a new name and writes a new file.
    assert save(app, "name", "New shop").status == 200
    kept = list(settings_path(app).parent.glob("workshop.json.broken-*"))
    assert len(kept) == 1 and kept[0].read_bytes() == content
    assert app.settings.read().status == "ok"
    assert app.settings_summary()["settings"]["name"] == "New shop"


def test_a_file_with_an_out_of_range_value_counts_as_broken(app: WorkshopApp) -> None:
    assert save(app, "name", "Shop").status == 200
    document = json.loads(settings_path(app).read_text(encoding="utf-8"))
    document["currency"] = "TOOLONG"
    settings_path(app).write_text(json.dumps(document), encoding="utf-8")
    assert app.settings.read().status == "unreadable"


def test_no_broken_copy_is_made_when_the_file_is_fine_or_missing(app: WorkshopApp) -> None:
    assert save(app, "name", "A").status == 200
    assert save(app, "name", "B").status == 200
    assert list(settings_path(app).parent.glob("workshop.json.broken-*")) == []


def test_two_broken_files_in_one_second_keep_different_names(app: WorkshopApp) -> None:
    for text in (b"one", b"two"):
        settings_path(app).write_bytes(text)
        assert save(app, "name", "x").status == 200
    kept = sorted(p.read_bytes() for p in settings_path(app).parent.glob("workshop.json.broken-*"))
    assert kept == [b"one", b"two"]
