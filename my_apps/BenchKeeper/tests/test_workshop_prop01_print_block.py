"""Property 1: The Print_Block holds only for a passing, current, safe Pack (key).

Feature: app-02-workshop, Property 1: The Print_Block holds only for a passing, current, safe Pack.

For any Pack facts, any kind (Tool_Pack, Part_Pack or Example_Pack) and any shelf state, ``print_block`` holds exactly
when the folder is a Tool_Pack or Part_Pack, the design loads, the Current_Report's first line is exactly
``PASSES EVERY CHECK`` and is not "maybe earlier", ``part.stl`` is current, no check runs and, for a Part_Pack, the
shelf is readable and holds the Pack's entry with ``safetyCritical`` false.

The clauses about the print routes (approve, open in slicer, download, reprint, printed: each decides again from disk,
refuses, serves no file and changes no file; no route serves ``part_NOT_OK.stl``) are checked here at the level they
exist now: the offers of ``print_offer`` and a decision made from real files read by the Watcher. The routes
themselves come with tasks 6.7 and 12.6, and ``test_workshop_print_routes.py`` and ``test_workshop_reprint.py`` check
their refusals.

**Validates: Requirements 2.9, 9.4, 10.1, 10.2, 10.4, 10.5, 10.7, 11.1, 11.2, 11.4, 11.6, 11.7, 12.5, 12.6, 19.5, 19.6, 19.15**
"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import (
    SECOND_NS,
    ShelfEntryStub,
    facts_with_shelf,
    make_workshop_layout,
    pack_facts,
    shelf_states,
)
from hypothesis import given, settings
from hypothesis import strategies as st
from workshop_history import HistoryKeeper
from workshop_paths import WorkshopPaths
from workshop_report import ParsedReport
from workshop_status import (
    MSG_EXAMPLE_READ_ONLY,
    MSG_NOT_ON_SHELF,
    MSG_REPLACEMENT,
    PackFacts,
    ShelfUnreadable,
    block_reason,
    print_block,
    print_gate,
    print_offer,
)
from workshop_watcher import Watcher

PASSES = "PASSES EVERY CHECK"
MISSING_GRACE_NS = 10 * SECOND_NS  # Requirement 9.1 as Mold & Magic keeps it: a report missing for 10 s is gone


# --- The property, written again from its text (not from the module) ------------------------------------------------


def expected_gate(facts: PackFacts) -> bool:
    """The Print_Gate from its definition: loads, Current_Report that passes and is not maybe-earlier, current
    ``part.stl``, no check running."""
    if not (facts.design_exists and facts.design_loads):
        return False
    if facts.checking:
        return False
    report = facts.report
    if report is None or facts.report_mtime_ns is None:
        return False
    if facts.report_missing_since_ns is not None and facts.now_ns - facts.report_missing_since_ns >= MISSING_GRACE_NS:
        return False
    if facts.report_mtime_ns < facts.design_mtime_ns:
        return False
    if not isinstance(report, ParsedReport) or report.first_line != PASSES:
        return False
    if facts.maybe_earlier:
        return False
    return facts.stl_mtime_ns is not None and facts.stl_mtime_ns >= facts.design_mtime_ns


def shelf_allows(facts: PackFacts, shelf: Any) -> bool:
    """A Part_Pack needs a readable shelf with the Pack's entry, not Safety_Critical."""
    if isinstance(shelf, ShelfUnreadable):
        return False
    mine = [entry for entry in shelf if entry.pack == facts.name]
    return len(mine) >= 1 and all(entry.safety_critical is False for entry in mine)


def expected_block(facts: PackFacts, shelf: Any) -> bool:
    if facts.is_example:
        return False
    if not expected_gate(facts):
        return False
    return facts.kind == "tool" or shelf_allows(facts, shelf)


# --- The Print_Block on any facts, kind and shelf -----------------------------------------------------------------------


@settings(max_examples=100, deadline=None)
@given(facts_with_shelf())
def test_print_block_holds_exactly_when_the_property_says(case: tuple[PackFacts, Any]) -> None:
    """Property 1: the Print_Block equals its definition for every facts, kind and shelf state."""
    facts, shelf = case
    holds = expected_block(facts, shelf)
    assert print_block(facts, shelf) is holds
    assert print_gate(facts).holds is expected_gate(facts)
    assert (block_reason(facts, shelf) is None) is holds


def perfect(kind: str, is_example: bool = False) -> PackFacts:
    """Facts for which the Print_Gate holds."""
    return PackFacts(
        name="TL2_demo" if kind == "tool" else "PT2_demo",
        now_ns=1_000_000,
        kind=kind,  # type: ignore[arg-type]
        is_example=is_example,
        design_exists=True,
        design_loads=True,
        design_mtime_ns=100,
        report=ParsedReport(PASSES, ()),
        report_mtime_ns=101,
        stl_mtime_ns=102,
    )


@settings(max_examples=100, deadline=None)
@given(st.sampled_from(["tool", "part"]), shelf_states("PT2_demo"))
def test_it_never_holds_for_an_example_pack(kind: str, shelf: Any) -> None:
    """Never for an Example_Pack, whatever else holds."""
    facts = perfect(kind, is_example=True)
    assert print_gate(facts).holds
    assert print_block(facts, shelf) is False
    reason = block_reason(facts, shelf)
    assert reason is not None and reason.code == "example_read_only" and reason.message == MSG_EXAMPLE_READ_ONLY


@settings(max_examples=100, deadline=None)
@given(st.lists(st.booleans(), min_size=1, max_size=4), st.lists(st.sampled_from(["PT7_other_part", "PT8_another_part"]), max_size=3))
def test_it_never_holds_for_a_safety_critical_entry(flags: list[bool], others: list[str]) -> None:
    """Never for a Safety_Critical entry, even when every check passes (11.2, 11.7), and other Packs' entries do not matter."""
    facts = perfect("part")
    entries = [ShelfEntryStub("PT2_demo", flag) for flag in flags] + [ShelfEntryStub(name, True) for name in others]
    expected = not any(flags)
    assert print_block(facts, entries) is expected
    reason = block_reason(facts, entries)
    if not expected:
        assert reason is not None and reason.code == "safety_critical" and reason.message == MSG_REPLACEMENT


@settings(max_examples=100, deadline=None)
@given(st.text(max_size=30))
def test_an_unreadable_shelf_blocks_every_part_pack_and_no_tool_pack(why: str) -> None:
    """11.6: an unreadable shelf counts every Part_Pack as Safety_Critical; a Tool_Pack never reads the shelf."""
    shelf = ShelfUnreadable(why)
    part = perfect("part")
    assert print_block(part, shelf) is False
    assert print_offer(part, shelf, has_printer=True).use_replacement is True
    assert print_block(perfect("tool"), shelf) is True


def test_a_part_pack_missing_from_the_shelf_is_blocked_with_the_add_to_shelf_message() -> None:
    """10.7, N1: no entry means no printing, and the page offers "Add it to the parts shelf"."""
    facts = perfect("part")
    for shelf in ([], [ShelfEntryStub("PT7_other_part", False)]):
        assert print_block(facts, shelf) is False
        reason = block_reason(facts, shelf)
        assert reason is not None and reason.code == "not_on_shelf" and reason.message == MSG_NOT_ON_SHELF
        offer = print_offer(facts, shelf, has_printer=True)
        assert offer.add_to_shelf and not offer.use_replacement
        assert not (offer.approve or offer.open_in_slicer or offer.download_stl or offer.reprint)


def test_a_safety_critical_part_gets_the_replacement_message_whatever_its_check_result() -> None:
    """11.1, 11.2: "Use the official replacement part" in place of the print actions, passing or not."""
    shelf = [ShelfEntryStub("PT2_demo", True)]
    failing = PackFacts(name="PT2_demo", now_ns=5, kind="part")
    for facts in (perfect("part"), failing):
        reason = block_reason(facts, shelf)
        assert reason is not None and reason.code == "safety_critical" and reason.message == "Use the official replacement part"
        offer = print_offer(facts, shelf, has_printer=True)
        assert offer.use_replacement
        assert not (offer.approve or offer.open_in_slicer or offer.download_stl or offer.reprint)


# --- What the page offers (the print actions of every route follow it) -------------------------------------------------


@settings(max_examples=100, deadline=None)
@given(facts_with_shelf(), st.booleans())
def test_offers_follow_the_print_block(case: tuple[PackFacts, Any], has_printer: bool) -> None:
    """9.4, 10.2, 12.5, 12.6, D10, N4: no print action unless the Print_Block holds; a Part_Pack is printed only through
    Reprint; without a printer there is no Design it, Reprint or Open in slicer."""
    facts, shelf = case
    offer = print_offer(facts, shelf, has_printer=has_printer)
    holds = expected_block(facts, shelf)
    assert (offer.reason is None) is holds
    if not holds:
        assert not (offer.approve or offer.open_in_slicer or offer.download_stl or offer.reprint)
    if facts.kind == "part":
        assert offer.open_in_slicer is False and offer.download_stl is False
    if facts.kind == "tool":
        assert offer.reprint is False
    if facts.is_example:
        assert not (offer.design_it or offer.fix_with_kiro or offer.approve or offer.reprint)
    if not has_printer:
        assert not (offer.design_it or offer.reprint or offer.open_in_slicer)
    if holds and facts.kind == "tool":
        assert offer.download_stl is True and offer.open_in_slicer is has_printer
        assert offer.approve is (not facts.approved)
    if holds and facts.kind == "part":
        assert offer.reprint is has_printer
    assert offer.fix_with_kiro is (not facts.is_example and not expected_gate(facts))
    assert offer.use_replacement is (
        facts.kind == "part" and not facts.is_example and (isinstance(shelf, ShelfUnreadable) or any(e.pack == facts.name and e.safety_critical for e in shelf))
    )


@settings(max_examples=100, deadline=None)
@given(pack_facts())
def test_a_check_that_is_running_hides_every_print_action(facts: PackFacts) -> None:
    """9.4: while the Check_Command runs, the gate does not hold and nothing can be printed."""
    from dataclasses import replace

    running = replace(facts, checking=True)
    assert print_gate(running).holds is False
    assert print_block(running, [ShelfEntryStub(running.name, False)]) is False


# --- Decided from the files on disk ----------------------------------------------------------------------------------

BASE_NS = 10**18
GOOD_DESIGN = '{"parts": []}'
BAD_DESIGN = "bad design"
REPORT_FILES = {
    "none": None,
    "passes": "PASSES EVERY CHECK\n",
    "fails": "FAILS: 1 findings\nbuild: a part could not be built\n",
    "garbage": "this is not a report\n",
    "extra_line": "PASSES EVERY CHECK\nbuild: x\n",
}


def _load(folder: Path) -> None:
    if (folder / "design.json").read_text(encoding="utf-8").startswith("bad"):
        raise ValueError("the design does not load")


def _put(path: Path, data: str | bytes, mtime_ns: int) -> None:
    if isinstance(data, str):
        data = data.encode("utf-8")
    path.write_bytes(data)
    os.utime(path, ns=(mtime_ns, mtime_ns))


@st.composite
def disk_cases(draw: st.DrawFn) -> dict[str, Any]:
    kind = draw(st.sampled_from(["tool", "part"]))
    name = "TL1_disk" if kind == "tool" else "PT1_disk"
    return {
        "kind": kind,
        "name": name,
        "design": draw(st.sampled_from(["missing", "good", "bad"])),
        "report": draw(st.sampled_from(list(REPORT_FILES))),
        "report_delta": draw(st.sampled_from([-2, 0, 2])),
        "stl": draw(st.sampled_from(["none", "old", "current"])),
        "not_ok": draw(st.booleans()),
        "running": draw(st.booleans()),
        "shelf": draw(shelf_states(name)),
    }


@pytest.fixture(scope="module")
def disk_paths() -> Iterator[WorkshopPaths]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        root.mkdir()
        make_workshop_layout(root)
        yield WorkshopPaths.discover(root)


@settings(max_examples=100, deadline=None)
@given(case=disk_cases())
def test_the_decision_from_files_on_disk_follows_the_property(case: dict[str, Any], disk_paths: WorkshopPaths) -> None:
    """10.4, 10.5, 11.2: the facts the Watcher reads from the Pack's files give the same Print_Block as the definition,
    and ``part_NOT_OK.stl`` never opens the gate."""
    # One repository layout for every example (making one per example is slow on Windows); each example makes its Pack
    # folder and removes it again.
    paths = disk_paths
    folder = (paths.tools if case["kind"] == "tool" else paths.parts) / case["name"]
    folder.mkdir()
    try:
        if case["design"] != "missing":
            _put(folder / "design.json", GOOD_DESIGN if case["design"] == "good" else BAD_DESIGN, BASE_NS)
        report = REPORT_FILES[case["report"]]
        if report is not None:
            _put(folder / "report.txt", report, BASE_NS + case["report_delta"] * SECOND_NS)
        if case["stl"] != "none":
            _put(folder / "part.stl", b"solid x\nendsolid x\n", BASE_NS - SECOND_NS if case["stl"] == "old" else BASE_NS + SECOND_NS)
        if case["not_ok"]:
            _put(folder / "part_NOT_OK.stl", b"solid x\nendsolid x\n", BASE_NS + SECOND_NS)

        watcher = Watcher(
            paths,
            HistoryKeeper(paths),
            clock_ns=lambda: BASE_NS + 100 * SECOND_NS,
            loader=_load,
            checking=lambda pack: bool(case["running"]),
        )
        watcher.look_once()
        facts = watcher.facts(case["name"])
        assert facts is not None
        expected = (
            case["design"] == "good"
            and case["report"] == "passes"
            and case["report_delta"] >= 0
            and case["stl"] == "current"
            and not case["running"]
            and (case["kind"] == "tool" or shelf_allows(facts, case["shelf"]))
        )
        assert print_block(facts, case["shelf"]) is expected
        if case["stl"] == "none":
            assert print_block(facts, case["shelf"]) is False  # a part_NOT_OK.stl alone is never enough
    finally:
        shutil.rmtree(folder, ignore_errors=True)
