"""Tests for studio_settings: Studio_State, Printer_File, Printer_List, welcome checklist, reopen route."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
import studio_settings as ss
from hypothesis import given
from hypothesis import strategies as st

DATE = "2026-12-01"


# --- Property 29: a custom printer is saved only within the ranges (Requirements 13.7, 13.9) -----------------------

_sizes = st.one_of(
    st.floats(min_value=-10, max_value=1500),
    st.sampled_from([50, 1000, 49.99, 1000.01, 0, math.nan, math.inf, -math.inf]),
)
_nozzles = st.one_of(
    st.floats(min_value=-1, max_value=4),
    st.sampled_from([0.1, 2.0, 0.09, 2.01, math.nan, math.inf]),
)


@given(bed=st.tuples(_sizes, _sizes, _sizes), nozzle=_nozzles)
def test_property_29_custom_printer_only_within_ranges(bed: tuple[float, float, float], nozzle: float) -> None:
    """**Property 29: A custom printer is saved only within the ranges**

    **Validates: Requirements 13.7, 13.9**
    """
    ok = all(math.isfinite(s) and 50 <= s <= 1000 for s in bed) and math.isfinite(nozzle) and 0.1 <= nozzle <= 2.0
    if ok:
        doc = ss.custom_printer_document(list(bed), nozzle, DATE)
        assert doc["bed"] == [ss._number_text(float(s)) for s in bed]
        assert doc["nozzle"] == ss._number_text(float(nozzle))
        assert doc["source"] == "the person" and doc["date"] == DATE
        assert "bed" in doc and "nozzle" in doc
    else:
        with pytest.raises(ss.PrinterError) as error:
            ss.custom_printer_document(list(bed), nozzle, DATE)
        assert "50" in str(error.value) and "1000" in str(error.value) and "0.1" in str(error.value)


@pytest.mark.parametrize("bed", [None, "abc", [1, 2], [100, 100, True], [100, 100, "x"]])
def test_custom_printer_refuses_wrong_shapes(bed: object) -> None:
    with pytest.raises(ss.PrinterError):
        ss.custom_printer_document(bed, 0.4, DATE)


# --- Property 30: a chosen list printer is saved with its fields (Requirement 13.6) ----------------------------------

_texts = st.text(alphabet="abcdefghij KLMN-0123456789", min_size=1, max_size=12).filter(lambda t: t.strip() != "")
_dims = st.integers(min_value=1, max_value=2000)


@given(
    maker=_texts,
    model=_texts,
    bed=st.tuples(_dims, _dims, _dims),
    nozzle=st.sampled_from([0.2, 0.4, 0.6, 0.8]),
)
def test_property_30_list_printer_saved_with_fields(
    maker: str, model: str, bed: tuple[int, int, int], nozzle: float
) -> None:
    """**Property 30: A chosen list printer is saved with its fields**

    **Validates: Requirements 13.6**
    """
    entry = {
        "id": "p",
        "maker": maker,
        "model": model,
        "bed": list(bed),
        "nozzle": nozzle,
        "source": "https://example.com/spec",
        "read": "2026-12-01",
    }
    printer = ss.parse_list_printer(entry)
    assert printer is not None
    doc = ss.list_printer_document(printer, DATE)
    assert doc == {
        "maker": maker,
        "model": model,
        "bed": list(bed),
        "nozzle": nozzle,
        "source": "https://example.com/spec",
        "date": DATE,
    }


def test_printer_file_roundtrip_and_default(tmp_path: Path) -> None:
    target = tmp_path / "my_printer.json"
    ss.write_printer_file(target, ss.default_printer_document(DATE))
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["bed"] == [220, 220, 250] and data["nozzle"] == 0.4
    assert data["source"] == "the design interview's default"
    assert ss.printer_file_is_readable(target)
    assert not ss.printer_file_is_readable(tmp_path / "missing.json")
    target.write_text("{broken", encoding="utf-8")
    assert not ss.printer_file_is_readable(target)
    assert list(tmp_path.glob("*.tmp")) == []


def test_real_printer_list_is_complete() -> None:
    printers = ss.load_printer_list(Path(__file__).resolve().parents[1] / "Assets" / "printers.json")
    assert ss.printer_list_is_complete(printers)


def test_printer_list_leaves_out_incomplete_entries(tmp_path: Path) -> None:
    good = {"id": "a", "maker": "M", "model": "X", "bed": [100, 100, 100], "nozzle": 0.4,
            "source": "https://example.com/x", "read": DATE}
    bad_nozzle = {**good, "id": "b", "nozzle": None}
    bad_source = {**good, "id": "c", "source": "http://example.com"}
    duplicate = dict(good)
    path = tmp_path / "printers.json"
    path.write_text(json.dumps({"format": 1, "printers": [good, bad_nozzle, bad_source, duplicate]}), encoding="utf-8")
    assert [p.id for p in ss.load_printer_list(path)] == ["a"]
    path.write_text("nope", encoding="utf-8")
    assert ss.load_printer_list(path) == []


# --- Property 7: the reopen route follows the saved pack (Requirement 1.11) ------------------------------------------


@given(
    packs=st.sets(st.from_regex(r"OB[1-9][0-9]{0,2}_[a-z0-9_]{1,10}", fullmatch=True), max_size=6),
    last=st.one_of(st.none(), st.integers(), st.text(max_size=20), st.from_regex(r"OB[1-9][0-9]{0,2}_[a-z0-9_]{1,10}", fullmatch=True)),
)
def test_property_7_reopen_follows_saved_pack(packs: set[str], last: object) -> None:
    """**Property 7: The reopen route follows the saved pack**

    **Validates: Requirements 1.11**
    """
    result = ss.reopen_pack(last, packs)
    if isinstance(last, str) and last in packs:
        assert result == last
    else:
        assert result is None


# --- Studio_State ---------------------------------------------------------------------------------------------------


def test_state_missing_or_broken_counts_as_empty(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    state = ss.StudioState(path)
    assert state.read() == {"format": 1}
    path.write_text("{not json", encoding="utf-8")
    assert state.read() == {"format": 1}
    state.set_last_pack("OB1_pen_holder")  # a broken file is replaced at the next write
    assert json.loads(path.read_text(encoding="utf-8"))["lastPack"] == "OB1_pen_holder"


def test_state_updates_keep_other_parts_and_leave_no_temp_files(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    state = ss.StudioState(path)
    state.set_server({"port": 8731, "pid": 1})
    state.set_theme("dark")
    state.set_slicer("PrusaSlicer")
    state.set_welcome(kiroLogin=True)
    state.set_welcome(finished=True)
    data = state.read()
    assert data["server"]["port"] == 8731 and data["theme"] == "dark" and data["slicer"] == "PrusaSlicer"
    assert data["welcome"] == {"kiroLogin": True, "finished": True}
    state.clear_server()
    assert "server" not in state.read()
    assert list(tmp_path.glob("*.tmp")) == []
    with pytest.raises(ValueError):
        state.set_theme("purple")
    with pytest.raises(ValueError):
        state.set_welcome(other=True)


# --- Welcome checklist ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("chat", "ticked", "action"),
    [
        ("NotFound", False, "box"),
        ("Starting", False, "checking"),
        ("Ending", False, "checking"),
        ("Ready", True, ""),
        ("InTurn", True, ""),
        ("Cancelling", True, ""),
        ("Resecuring", True, ""),
        ("SignedOut", False, "login"),
        ("Failed", False, "reason"),
    ],
)
def test_kiro_login_follows_chat_state(chat: str, ticked: bool, action: str) -> None:
    item = ss.kiro_login_item(chat, False)
    assert (item.ticked, item.action) == (ticked, action)


def test_not_found_box_and_finish() -> None:
    items = ss.welcome_items(
        engine_ready=True, page_loaded=True, printer_readable=True, chat_state="NotFound", kiro_login_ticked=True
    )
    assert len(items) == 4 and ss.welcome_finished(items)
    items = ss.welcome_items(
        engine_ready=True, page_loaded=True, printer_readable=False, chat_state="Ready", kiro_login_ticked=False
    )
    assert not ss.welcome_finished(items)


def test_welcome_visibility() -> None:
    assert ss.welcome_visible({})
    assert not ss.welcome_visible({"welcome": {"finished": True}})
    assert not ss.welcome_visible({"welcome": {"skipped": True}})
    assert ss.welcome_visible({"welcome": {"finished": True}}, reopened=True)
