"""Printer_List tests (Property 31). Offline: reads the real Assets/printers.json with the standard library only."""

from __future__ import annotations

import datetime
import json
import math
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
from hypothesis import given
from hypothesis import strategies as st

import studio_files
import studio_settings as ss

PRINTERS_JSON = Path(__file__).resolve().parents[1] / "Assets" / "printers.json"


def _positive(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )


def _entry_problems(entry: Any) -> list[str]:
    """Why an entry is not complete and sourced; empty when it is."""
    if not isinstance(entry, dict):
        return ["not an object"]
    problems: list[str] = []
    for key in ("id", "maker", "model"):
        if not isinstance(entry.get(key), str) or not entry[key].strip():
            problems.append(key)
    bed = entry.get("bed")
    if not isinstance(bed, list) or len(bed) != 3 or not all(_positive(side) for side in bed):
        problems.append("bed")
    if not _positive(entry.get("nozzle")):
        problems.append("nozzle")
    source = entry.get("source")
    parsed = urlparse(source) if isinstance(source, str) else None
    if parsed is None or parsed.scheme != "https" or not parsed.netloc:
        problems.append("source")
    read = entry.get("read")
    try:
        if not isinstance(read, str):
            raise ValueError
        datetime.date.fromisoformat(read)
    except ValueError:
        problems.append("read")
    return problems


def _entries() -> list[dict[str, Any]]:
    document = json.loads(PRINTERS_JSON.read_text(encoding="utf-8"))
    assert document["format"] == 1
    entries = document["printers"]
    assert isinstance(entries, list)
    return entries


def test_list_has_at_least_6_printers_from_at_least_2_makers() -> None:
    entries = _entries()
    assert len(entries) >= 6
    assert len({entry["maker"] for entry in entries}) >= 2


def test_ids_are_unique() -> None:
    ids = [entry["id"] for entry in _entries()]
    assert len(ids) == len(set(ids))


def test_read_dates_are_not_in_the_future() -> None:
    today = datetime.date.today()
    for entry in _entries():
        assert datetime.date.fromisoformat(entry["read"]) <= today, entry["id"]


@given(st.sampled_from(_entries()))
def test_every_entry_is_complete_and_sourced(entry: dict[str, Any]) -> None:
    """**Validates: Requirements 13.10, 22.11**"""
    assert _entry_problems(entry) == []


@given(
    st.sampled_from(_entries()),
    st.sampled_from(
        [
            ("bed", [0, 100, 100]),
            ("bed", [100, 100]),
            ("bed", [-1, 100, 100]),
            ("bed", "180x180x180"),
            ("nozzle", 0),
            ("nozzle", -0.4),
            ("nozzle", None),
            ("nozzle", True),
            ("source", "http://example.com/a"),
            ("source", ""),
            ("source", None),
            ("read", "2026-13-40"),
            ("read", "yesterday"),
            ("read", None),
            ("maker", ""),
        ]
    ),
)
def test_the_check_rejects_a_broken_entry(entry: dict[str, Any], change: tuple[str, Any]) -> None:
    """**Validates: Requirements 13.10, 22.11**"""
    key, value = change
    assert key in _entry_problems({**entry, key: value})


@given(st.sampled_from(_entries()), st.sampled_from(["bed", "nozzle", "source", "read", "maker", "model", "id"]))
def test_the_check_rejects_a_missing_field(entry: dict[str, Any], key: str) -> None:
    """**Validates: Requirements 13.10, 22.11**"""
    broken = {k: v for k, v in entry.items() if k != key}
    assert key in _entry_problems(broken)


# --- Properties 29 and 30 --------------------------------------------------------------------------------------------

_SIZES = st.floats(min_value=-10, max_value=1100, allow_nan=False, allow_infinity=False)
_EDGES = st.sampled_from([49.99, 50.0, 1000.0, 1000.01, 0.0, 0.09, 0.1, 2.0, 2.01])


def _in_ranges(bed: list[float], nozzle: float) -> bool:
    return all(50 <= side <= 1000 for side in bed) and 0.1 <= nozzle <= 2.0


@given(
    bed=st.lists(st.one_of(_SIZES, _EDGES), min_size=3, max_size=3),
    nozzle=st.one_of(st.floats(min_value=-1, max_value=3, allow_nan=False, allow_infinity=False), _EDGES),
)
def test_a_custom_printer_is_saved_only_within_the_ranges(bed: list[float], nozzle: float) -> None:
    # Feature: app-01-studio, Property 29: A custom printer is saved only within the ranges
    """**Validates: Requirements 13.7, 13.9**"""
    if _in_ranges(bed, nozzle):
        document = ss.custom_printer_document(bed, nozzle)
        assert document["bed"] == bed and document["nozzle"] == nozzle
        assert "side" not in document and "nozzle_mm" not in document
    else:
        with pytest.raises(ss.PrinterError) as error:
            ss.custom_printer_document(bed, nozzle)
        assert "from 50 to 1000 mm" in str(error.value) and "from 0.1 to 2 mm" in str(error.value)


@given(
    bed=st.one_of(
        st.none(),
        st.text(max_size=5),
        st.lists(st.sampled_from([100, "100", None, True, float("nan"), float("inf")]), max_size=4),
    ),
    nozzle=st.sampled_from([0.4, "0.4", None, True, float("nan")]),
)
def test_a_custom_printer_with_wrong_types_is_refused(bed: object, nozzle: object) -> None:
    # Feature: app-01-studio, Property 29: A custom printer is saved only within the ranges
    """**Validates: Requirements 13.7, 13.9**"""
    if isinstance(bed, list) and len(bed) == 3 and all(v == 100 for v in bed) and nozzle == 0.4:
        return  # a valid printer: Property 29's range test covers it
    with pytest.raises(ss.PrinterError):
        ss.custom_printer_document(bed, nozzle)


def test_a_saved_custom_printer_uses_the_field_names_bed_and_nozzle(tmp_path: Path) -> None:
    # Feature: app-01-studio, Property 29: A custom printer is saved only within the ranges
    """**Validates: Requirements 13.7, 13.9**"""
    target = tmp_path / "my_printer.json"
    ss.write_printer_file(target, ss.custom_printer_document([180, 180.5, 200], 0.6, "2026-01-02"))
    saved = studio_files.parse_strict_json(target.read_bytes())
    assert saved["bed"] == [180, 180.5, 200] and saved["nozzle"] == 0.6 and saved["date"] == "2026-01-02"
    assert ss.printer_file_is_readable(target)


@given(st.sampled_from(ss.load_printer_list(PRINTERS_JSON)))
def test_a_chosen_list_printer_is_saved_with_its_fields(printer: ss.ListPrinter) -> None:
    # Feature: app-01-studio, Property 30: A chosen list printer is saved with its fields
    """**Validates: Requirements 13.6**"""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "my_printer.json"
        ss.write_printer_file(target, ss.list_printer_document(printer, "2026-01-02"))
        saved = studio_files.parse_strict_json(target.read_bytes())
    assert saved["maker"] == printer.maker and saved["model"] == printer.model
    assert saved["bed"] == list(printer.bed) and len(saved["bed"]) == 3
    assert saved["nozzle"] == printer.nozzle
    assert saved["source"] == printer.source and saved["source"].startswith("https://")
    assert saved["date"] == "2026-01-02"


def test_every_printer_of_the_real_list_loads() -> None:
    # Feature: app-01-studio, Property 30: A chosen list printer is saved with its fields
    """**Validates: Requirements 13.6**"""
    assert len(ss.load_printer_list(PRINTERS_JSON)) == len(_entries())
