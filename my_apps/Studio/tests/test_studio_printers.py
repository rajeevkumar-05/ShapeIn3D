"""Printer_List tests (Property 31). Offline: reads the real Assets/printers.json with the standard library only."""

from __future__ import annotations

import datetime
import json
import math
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from hypothesis import given
from hypothesis import strategies as st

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
