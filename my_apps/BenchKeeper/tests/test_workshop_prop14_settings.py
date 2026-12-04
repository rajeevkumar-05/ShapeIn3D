"""Property 14: Settings round-trip.

Feature: app-02-workshop, Property 14.
**Validates: Requirements 3.10, 19.7**
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
import workshop_files
import workshop_settings as ws
from hypothesis import given, settings
from hypothesis import strategies as st

_TEXT = st.characters(blacklist_categories=("Cc", "Cs"))


def _trimmed(longest: int) -> st.SearchStrategy[str]:
    return st.text(_TEXT, min_size=1, max_size=longest).filter(lambda s: s == s.strip() and s != "")


def _numbers(low: float, high: float) -> st.SearchStrategy[ws.Number]:
    return st.one_of(st.floats(low, high, allow_nan=False, allow_infinity=False), st.integers(int(low) + 1, int(high)))


_printer_source = st.one_of(st.just(ws.THE_PERSON), st.from_regex(ws.LIST_ID_RE, fullmatch=True))
_side = _numbers(ws.BED_MIN_MM, ws.BED_MAX_MM)


@st.composite
def _printers(draw: st.DrawFn) -> tuple[ws.Printer, ...]:
    count = draw(st.integers(1, 4))  # an empty printer list is refused on purpose (see the test at the end)
    result = []
    for number in range(1, count + 1):
        grams = draw(st.one_of(st.none(), _numbers(ws.GRAMS_PER_HOUR_MIN, ws.GRAMS_PER_HOUR_MAX)))
        result.append(
            ws.Printer(
                f"p{number}",
                draw(_trimmed(ws.PRINTER_NAME_MAX)),
                (draw(_side), draw(_side), draw(_side)),
                draw(_numbers(ws.NOZZLE_MIN_MM, ws.NOZZLE_MAX_MM)),
                grams,
                draw(_printer_source),
            )
        )
    return tuple(result)


@st.composite
def _materials(draw: st.DrawFn) -> tuple[ws.Material, ...]:
    names = draw(st.lists(_trimmed(ws.MATERIAL_NAME_MAX), max_size=4, unique_by=lambda n: n.casefold()))
    result = []
    for number, name in enumerate(names, start=1):
        if draw(st.booleans()):
            source, read = ws.THE_PERSON, ws.THE_PERSON
        else:
            source = "https://" + draw(st.from_regex(r"[a-z]{1,10}\.[a-z]{2,3}/[a-z0-9]{0,10}", fullmatch=True))
            read = draw(st.dates()).isoformat()
        result.append(
            ws.Material(
                f"m{number}",
                name,
                draw(_numbers(ws.DENSITY_MIN, ws.DENSITY_MAX)),
                source,
                read,
                draw(st.one_of(st.none(), _numbers(0, 1e9))),
                draw(_numbers(ws.FILL_MIN, ws.FILL_MAX)),
            )
        )
    return tuple(result)


@st.composite
def valid_settings(draw: st.DrawFn) -> ws.Settings:
    saved = tuple(i for i in ws.ITEMS if draw(st.booleans()))
    name = draw(_trimmed(ws.NAME_MAX)) if "name" in saved else draw(st.one_of(st.none(), _trimmed(ws.NAME_MAX)))
    return ws.Settings(
        name,
        draw(_trimmed(ws.CURRENCY_MAX)),
        draw(_printers()),
        draw(_materials()),
        draw(st.one_of(st.none(), _numbers(0, 1e9))),
        saved,
    )


@pytest.fixture(scope="module")
def folder() -> Iterator[Path]:
    """One temporary folder for every example (making and removing a folder per example is slow on Windows)."""
    with tempfile.TemporaryDirectory() as raw:
        yield Path(raw)


def _plain_write(path: str | os.PathLike[str], data: bytes) -> None:
    """One open, one write: the same bytes on disk as ``atomic_write`` leaves, without its temporary file, sync and
    replace (about four slow file operations on Windows). ``atomic_write`` itself is tested in test_workshop_files.py."""
    with open(path, "wb") as handle:
        handle.write(data)


@pytest.fixture(scope="module", autouse=True)
def plain_writes() -> Iterator[None]:
    """The examples below test the settings' round trip, not the atomic replace, so they write plainly."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(workshop_files, "atomic_write", _plain_write)
        yield


@settings(max_examples=100, deadline=None)
@given(valid_settings())
def test_written_settings_read_back_equal(folder: Path, settings: ws.Settings) -> None:
    path = folder / "written.json"
    payload = json.dumps(ws.settings_to_document(settings), indent=2, allow_nan=False, ensure_ascii=False) + "\n"
    workshop_files.atomic_write(path, payload.encode("utf-8"))
    read = ws.SettingsStore(path).read()
    assert read.status == "ok"
    assert read.settings == settings


@settings(max_examples=100, deadline=None)
@given(valid_settings())
def test_saving_every_item_reads_back_the_same_values(folder: Path, settings: ws.Settings) -> None:
    document = ws.settings_to_document(settings)
    values = {
        "name": settings.name if settings.name is not None else "Workshop",
        "currency": document["currency"],
        "printers": document["printers"],
        "materials": document["materials"],
        "machine": document["machineCostPerHour"],
    }
    path = folder / "workshop.json"
    path.unlink(missing_ok=True)  # every example starts from no file
    store = ws.SettingsStore(path)
    for item in ws.ITEMS:
        store.save_item(item, values[item])
    read = ws.SettingsStore(path).read()
    assert read.status == "ok"
    expected = ws.Settings(
        values["name"],
        settings.currency,
        settings.printers,
        settings.materials,
        settings.machine_cost_per_hour,
        ws.ITEMS,
    )
    assert read.settings == expected


def test_an_empty_printer_list_is_refused_and_nothing_is_written(tmp_path: Path) -> None:
    path = tmp_path / "workshop.json"
    store = ws.SettingsStore(path)
    with pytest.raises(ws.SettingError) as caught:
        store.save_item("printers", [])
    assert str(caught.value) == ws.MSG_ADD_PRINTER == "Add at least one printer."
    assert not path.exists()
