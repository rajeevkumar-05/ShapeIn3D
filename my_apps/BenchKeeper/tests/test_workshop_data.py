"""The Printer_List, the default Material densities and the catalogue routes (Requirements 3.6, 6.3, 19.12, 20.5).

Offline: the files are read from disk, no page is opened.
"""

from __future__ import annotations

import datetime
import json
import shutil
from pathlib import Path
from typing import Any, cast

import pytest
import workshop_data as data
from conftest import REPO_ROOT, WORKSHOP_DIR
from workshop_app import WorkshopApp
from workshop_paths import WorkshopPaths
from workshop_server import ApiRequest, ApiResponse

ASSETS = WORKSHOP_DIR / "Assets"
PRINTERS = ASSETS / "printers.json"
MATERIALS = ASSETS / "materials.json"


def _is_real_date(text: object) -> bool:
    if not isinstance(text, str) or len(text) != 10:
        return False
    try:
        return datetime.date.fromisoformat(text) <= datetime.date.today()
    except ValueError:
        return False


def _positive(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def get(app: WorkshopApp, path: str) -> ApiResponse:
    segments = tuple(path.strip("/").split("/"))
    return app.handle(ApiRequest("GET", segments, {}, None, None, None, cast(Any, None)))


# --- Assets/printers.json --------------------------------------------------------------------------------------------


def test_every_printer_entry_has_its_fields_positive_sizes_an_https_source_and_a_real_date() -> None:
    document = json.loads(PRINTERS.read_text(encoding="utf-8"))
    assert document["format"] == 1
    entries = document["printers"]
    assert len(entries) >= 1
    ids = [e["id"] for e in entries]
    assert len(set(ids)) == len(ids)
    for entry in entries:
        assert set(entry) == {"id", "maker", "model", "bed", "nozzle", "gramsPerHour", "source", "read"}, entry["id"]
        for key in ("id", "maker", "model"):
            assert isinstance(entry[key], str) and entry[key].strip()
        assert _positive(entry["gramsPerHour"]), entry["id"]
        assert len(entry["bed"]) == 3 and all(_positive(side) for side in entry["bed"]), entry["id"]
        assert _positive(entry["nozzle"]), entry["id"]
        assert entry["source"].startswith("https://"), entry["id"]
        assert _is_real_date(entry["read"]), entry["id"]


def test_the_loader_keeps_every_printer_entry() -> None:
    raw = json.loads(PRINTERS.read_text(encoding="utf-8"))["printers"]
    loaded = data.load_printer_list(PRINTERS)
    assert [p.id for p in loaded] == [e["id"] for e in raw]
    assert loaded[0].bed == tuple(float(v) for v in raw[0]["bed"])


# --- Assets/materials.json -------------------------------------------------------------------------------------------


def test_the_four_default_materials_have_a_density_an_https_source_and_a_real_date_and_no_price() -> None:
    document = json.loads(MATERIALS.read_text(encoding="utf-8"))
    assert document["format"] == 1 and document["fill"] == 0.5
    entries = document["materials"]
    assert [e["name"] for e in entries] == ["PLA", "PETG", "ABS", "TPU"]
    for entry in entries:
        assert set(entry) == {"name", "density", "densitySource", "densityRead"}, entry["name"]
        assert _positive(entry["density"]) and 0.5 <= entry["density"] <= 3.0, entry["name"]
        assert entry["densitySource"].startswith("https://"), entry["name"]
        assert _is_real_date(entry["densityRead"]), entry["name"]
    assert "price" not in MATERIALS.read_text(encoding="utf-8").lower()


def test_the_loader_gives_the_defaults_ids_fill_and_no_price() -> None:
    materials = data.load_material_defaults(MATERIALS)
    assert [(m.id, m.name) for m in materials] == [("m1", "PLA"), ("m2", "PETG"), ("m3", "ABS"), ("m4", "TPU")]
    assert all(m.fill == 0.5 and m.price_per_kg is None for m in materials)


# --- The loaders refuse what is not in form --------------------------------------------------------------------------


def test_broken_entries_are_left_out(tmp_path: Path) -> None:
    good = {
        "id": "a", "maker": "M", "model": "X", "bed": [100, 100, 100], "nozzle": 0.4,
        "source": "https://example.com/a", "read": "2026-01-01",
    }  # fmt: skip
    entries = [
        good,
        {**good, "id": "a"},
        {**good, "id": "b", "source": "http://example.com"},
        {**good, "id": "c", "read": "2026-02-30"},
        {**good, "id": "d", "bed": [100, 0, 100]},
        {**good, "id": "e", "nozzle": True},
        {**good, "id": "f", "model": " "},
        "text",
    ]
    path = tmp_path / "printers.json"
    path.write_text(json.dumps({"format": 1, "printers": entries}), encoding="utf-8")
    assert [p.id for p in data.load_printer_list(path)] == ["a"]
    material = {"name": "PLA", "density": 1.2, "densitySource": "https://example.com/p", "densityRead": "2026-01-01"}
    entries = [
        material,
        {**material, "name": "pla"},
        {**material, "name": "Dense", "density": 5},
        {**material, "name": "Http", "densitySource": "http://example.com"},
        {**material, "name": "Late", "densityRead": "yesterday"},
    ]
    path = tmp_path / "materials.json"
    path.write_text(json.dumps({"format": 1, "fill": 0.5, "materials": entries}), encoding="utf-8")
    assert [m.name for m in data.load_material_defaults(path)] == ["PLA"]


@pytest.mark.parametrize("content", [b"", b"nope", b'{"format": 2, "printers": []}', b'{"format": 1}', b"[]"])
def test_a_file_that_is_not_in_form_raises(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "list.json"
    path.write_bytes(content)
    with pytest.raises(data.DataFileError):
        data.load_printer_list(path)
    with pytest.raises(data.DataFileError):
        data.load_material_defaults(path)


def test_a_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(data.DataFileError):
        data.load_printer_list(tmp_path / "none.json")


# --- Routes ----------------------------------------------------------------------------------------------------------


@pytest.fixture
def app(temp_repo: Path) -> WorkshopApp:
    for name in ("printers.json", "materials.json"):
        shutil.copy(ASSETS / name, temp_repo / "my_apps" / "BenchKeeper" / "Assets" / name)
    return WorkshopApp(WorkshopPaths.discover(temp_repo))


def test_get_printers_answers_the_printer_list(app: WorkshopApp) -> None:
    response = get(app, "/api/printers")
    assert response.status == 200
    # Every file entry comes back as it is, with the flag that says its grams per hour is an estimate.
    expected = [{**e, "gramsPerHourIsEstimate": True} for e in json.loads(PRINTERS.read_text(encoding="utf-8"))["printers"]]
    assert response.body["printers"] == expected


def test_get_printers_answers_500_when_the_list_is_broken(temp_repo: Path) -> None:
    (temp_repo / "my_apps" / "BenchKeeper" / "Assets" / "printers.json").write_text("nope", encoding="utf-8")
    response = get(WorkshopApp(WorkshopPaths.discover(temp_repo)), "/api/printers")
    assert response.status == 500 and response.body["error"]["code"] == "broken_list"


def test_get_catalogue_answers_id_label_shape_sizes_and_source(app: WorkshopApp) -> None:
    catalogue = app.paths.catalogue
    for name in ("EV1_aa_battery.json", "PH2_iphone_15.json"):
        shutil.copy(REPO_ROOT / "catalogue" / name, catalogue / name)
    (catalogue / "README.md").write_text("# not an entry\n", encoding="utf-8")
    (catalogue / "EV9_broken.json").write_text("{}", encoding="utf-8")
    response = get(app, "/api/catalogue")
    assert response.status == 200
    entries = response.body["entries"]
    assert [e["id"] for e in entries] == ["EV1_aa_battery", "PH2_iphone_15"]
    battery, phone = entries
    assert set(battery) == {"id", "label", "shape", "sizes", "source"}
    assert battery["shape"] == "cylinder" and battery["sizes"] == {"diameter": 14.5, "height": 50.5}
    assert phone["shape"] == "box" and phone["sizes"] == {"size": [147.6, 71.6, 7.8]}
    assert phone["source"] == "https://support.apple.com/en-us/111831"


def test_get_catalogue_lists_every_entry_of_the_real_catalogue() -> None:
    real = WorkshopApp(WorkshopPaths.discover(REPO_ROOT))
    response = get(real, "/api/catalogue")
    expected = sorted(p.stem for p in (REPO_ROOT / "catalogue").glob("*.json"))
    assert [e["id"] for e in response.body["entries"]] == expected


def test_get_catalogue_answers_500_without_the_folder(app: WorkshopApp) -> None:
    shutil.rmtree(app.paths.catalogue)
    response = get(app, "/api/catalogue")
    assert response.status == 500 and response.body["error"]["code"] == "broken_list"
