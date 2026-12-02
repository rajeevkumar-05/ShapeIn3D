"""Tests of ``workshop_status``: the six card states, the status line, the Print_Gate, the Print_Block's messages and
offers, approval counting and the Notice texts. The Print_Block as a property is in ``test_workshop_prop01_print_block``."""

from __future__ import annotations

import pytest
from conftest import ShelfEntryStub
from workshop_report import ParsedReport, Unreadable, parse_report
from workshop_status import (
    EARLIER_VERSION_TEXT,
    MSG_CHECKING,
    MSG_EARLIER_RESULT,
    MSG_EXAMPLE_READ_ONLY,
    MSG_KIRO_WORKING,
    MSG_NOT_ON_SHELF,
    MSG_NOT_PASSING,
    MSG_REPLACEMENT,
    MSG_STL_MISSING,
    MSG_WAIT_FOR_CHECK,
    PENDING_LIMIT_NS,
    PackFacts,
    ShelfUnreadable,
    block_reason,
    card_state,
    compute_status,
    count_approved,
    has_current_report,
    new_pack_notice,
    notice_texts,
    print_gate,
    print_offer,
)

SECOND = 1_000_000_000
PASS = ParsedReport("PASSES EVERY CHECK", ())


def _report(text: str) -> ParsedReport:
    parsed = parse_report(text)
    assert isinstance(parsed, ParsedReport)
    return parsed


FAIL = _report("FAILS: 2 findings\nmin_wall: thin (measured 0.5 mm, required at least 0.8 mm)\nbuild: x\n")


def facts(**changes: object) -> PackFacts:
    """A Tool_Pack that passes: design 100, report 101, part.stl 102, at time 200 s."""
    base: dict[str, object] = {
        "name": "TL1_guide",
        "now_ns": 200 * SECOND,
        "design_exists": True,
        "design_loads": True,
        "design_mtime_ns": 100 * SECOND,
        "report": PASS,
        "report_mtime_ns": 101 * SECOND,
        "stl_mtime_ns": 102 * SECOND,
    }
    base.update(changes)
    return PackFacts(**base)  # type: ignore[arg-type]


# --- The six card states, with the words of Requirement 6.1 -----------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "state", "text"),
    [
        ({"design_exists": False, "design_loads": False}, "no_design", "No design yet"),
        ({"design_loads": False}, "cant_be_read", "Can't be read"),
        ({"report": None, "report_mtime_ns": None, "now_ns": 101 * SECOND}, "kiro_working", "Being designed…"),
        ({"report": None, "report_mtime_ns": None, "now_ns": 100 * SECOND + PENDING_LIMIT_NS}, "not_checked", "Not checked yet"),
        ({"report": Unreadable("odd")}, "not_checked", "Not checked yet"),
        ({}, "passes", "PASSES"),
        ({"report": FAIL}, "fails", "FAILS: 2"),
    ],
)
def test_the_card_state_and_its_words(changes: dict[str, object], state: str, text: str) -> None:
    f = facts(**changes)
    assert card_state(f) == state
    assert compute_status(f).card_text == text


def test_a_report_older_than_the_design_is_not_current() -> None:
    f = facts(report_mtime_ns=99 * SECOND, now_ns=101 * SECOND)
    assert not has_current_report(f)
    assert card_state(f) == "kiro_working"
    status = compute_status(f)
    assert status.status.kind == "working" and status.status.line == "Kiro is working…"
    assert status.previous_label == "Result of the previous version"
    assert status.findings == ()
    assert all(mark.greyed for mark in status.checks)


def test_a_report_missing_for_ten_seconds_is_gone_and_before_that_it_is_kept() -> None:
    kept = facts(report_missing_since_ns=195 * SECOND)
    gone = facts(report_missing_since_ns=190 * SECOND)
    assert card_state(kept) == "passes"
    assert card_state(gone) == "kiro_working"  # the design is 100 s old: still within 15 minutes


def test_checking_shows_the_status_and_greys_nothing_else() -> None:
    status = compute_status(facts(checking=True))
    assert status.status.kind == "checking" and status.status.line == "Checking…" and status.status.spinner
    assert status.card_state == "passes"


def test_a_failing_report_lists_its_findings() -> None:
    status = compute_status(facts(report=FAIL))
    assert status.status.kind == "fail" and status.status.line == "FAILS: 2 findings"
    assert [f.rule for f in status.findings] == ["min_wall", "build"]
    assert status.other_findings == ("build: x",)
    assert status.gate.holds is False


def test_an_unreadable_current_report_is_said_plainly() -> None:
    status = compute_status(facts(report=Unreadable("odd")))
    assert status.report_unreadable and status.status.kind == "report_unreadable"
    assert status.status.note == "Ask Kiro to look at this design."


# --- The Print_Gate ------------------------------------------------------------------------------------------------------


def test_the_gate_holds_for_a_passing_current_pack() -> None:
    gate = print_gate(facts())
    assert gate.holds and gate.why is None


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"design_exists": False}, "The design can't be read yet, so it can't be printed."),
        ({"design_loads": False}, "The design can't be read yet, so it can't be printed."),
        ({"checking": True}, MSG_CHECKING),
        ({"report": None, "report_mtime_ns": None, "now_ns": 101 * SECOND}, MSG_KIRO_WORKING),
        ({"report": None, "report_mtime_ns": None, "now_ns": 100 * SECOND + PENDING_LIMIT_NS}, MSG_WAIT_FOR_CHECK),
        ({"report_mtime_ns": 99 * SECOND, "now_ns": 101 * SECOND}, MSG_KIRO_WORKING),
        ({"report": Unreadable("odd")}, "The check result can't be read. Ask Kiro to look at this design."),
        ({"report": FAIL}, MSG_NOT_PASSING),
        ({"maybe_earlier": True}, MSG_EARLIER_RESULT),
        ({"stl_mtime_ns": None}, MSG_STL_MISSING),
        ({"stl_mtime_ns": 99 * SECOND}, MSG_STL_MISSING),
    ],
)
def test_the_gate_names_the_first_thing_that_is_missing(changes: dict[str, object], why: str) -> None:
    gate = print_gate(facts(**changes))
    assert gate.holds is False
    assert gate.why == why


def test_the_messages_are_the_designs_words_and_end_with_a_next_step() -> None:
    assert MSG_NOT_PASSING == "This part does not pass every check yet: click Fix with Kiro."
    assert MSG_KIRO_WORKING == "Kiro is working… wait for the check."
    assert MSG_REPLACEMENT == "Use the official replacement part"
    assert MSG_NOT_ON_SHELF == "This part is not on the Parts shelf; add it to the shelf to print it."
    assert MSG_EXAMPLE_READ_ONLY == "This is an example. Click Make my own copy to change or print it."
    assert EARLIER_VERSION_TEXT in MSG_EARLIER_RESULT


def test_the_earlier_version_note_shows_on_a_passing_status_and_the_gate_stays_shut() -> None:
    status = compute_status(facts(maybe_earlier=True))
    assert status.maybe_earlier and status.status.note == EARLIER_VERSION_TEXT
    assert status.gate.holds is False


# --- The Print_Block's reasons, in order -------------------------------------------------------------------------------


def test_block_reason_order_for_a_part_pack() -> None:
    part = facts(name="PT3_seal", kind="part", report=FAIL)
    entry_ok = [ShelfEntryStub("PT3_seal", False)]
    entry_critical = [ShelfEntryStub("PT3_seal", True)]
    # a Safety_Critical part says so whatever its check result
    reason = block_reason(part, entry_critical)
    assert reason is not None and (reason.code, reason.message) == ("safety_critical", MSG_REPLACEMENT)
    assert block_reason(part, ShelfUnreadable("damaged")) == block_reason(part, entry_critical)
    # no entry: add it to the shelf
    reason = block_reason(part, [])
    assert reason is not None and (reason.code, reason.message) == ("not_on_shelf", MSG_NOT_ON_SHELF)
    # a safe entry: the check decides
    reason = block_reason(part, entry_ok)
    assert reason is not None and (reason.code, reason.message) == ("not_ready", MSG_NOT_PASSING)
    assert block_reason(facts(name="PT3_seal", kind="part"), entry_ok) is None


def test_block_reason_for_a_tool_pack_ignores_the_shelf() -> None:
    assert block_reason(facts(), ShelfUnreadable("damaged")) is None
    reason = block_reason(facts(report=FAIL), [])
    assert reason is not None and reason.code == "not_ready"


def test_block_reason_for_an_example_pack() -> None:
    reason = block_reason(facts(is_example=True), [])
    assert reason is not None and (reason.code, reason.message) == ("example_read_only", MSG_EXAMPLE_READ_ONLY)


# --- The offers --------------------------------------------------------------------------------------------------------


def test_a_passing_tool_offers_approve_open_download_and_design_it() -> None:
    offer = print_offer(facts(), [], has_printer=True)
    assert offer.reason is None
    assert (offer.approve, offer.open_in_slicer, offer.download_stl, offer.reprint, offer.design_it) == (True, True, True, False, True)
    assert offer.fix_with_kiro is False


def test_an_approved_tool_does_not_offer_approve_again() -> None:
    assert print_offer(facts(approved=True), [], has_printer=True).approve is False


def test_without_a_printer_there_is_no_design_it_reprint_or_open_in_slicer() -> None:
    """D10 and Requirement 3.13: Approve and Download STL follow the Print_Block only."""
    tool = print_offer(facts(), [], has_printer=False)
    assert (tool.design_it, tool.open_in_slicer) == (False, False)
    assert (tool.approve, tool.download_stl) == (True, True)
    part = print_offer(facts(name="PT3_seal", kind="part"), [ShelfEntryStub("PT3_seal", False)], has_printer=False)
    assert (part.design_it, part.reprint) == (False, False)
    assert part.approve is True


def test_a_passing_part_is_printed_only_through_reprint() -> None:
    """N4, Requirements 12.5 and 12.6: no bare Open in slicer and no bare Download STL for a Part_Pack."""
    offer = print_offer(facts(name="PT3_seal", kind="part"), [ShelfEntryStub("PT3_seal", False)], has_printer=True)
    assert offer.reprint is True
    assert (offer.open_in_slicer, offer.download_stl) == (False, False)


def test_a_failing_pack_offers_fix_with_kiro_and_no_print_action() -> None:
    offer = print_offer(facts(report=FAIL), [], has_printer=True)
    assert offer.fix_with_kiro is True
    assert not (offer.approve or offer.open_in_slicer or offer.download_stl or offer.reprint)
    assert offer.reason is not None and offer.reason.message == MSG_NOT_PASSING


def test_a_part_off_the_shelf_offers_add_to_shelf_and_a_critical_one_the_replacement() -> None:
    part = facts(name="PT3_seal", kind="part")
    off = print_offer(part, [], has_printer=True)
    assert off.add_to_shelf and not off.use_replacement
    critical = print_offer(part, [ShelfEntryStub("PT3_seal", True)], has_printer=True)
    assert critical.use_replacement and not critical.add_to_shelf


def test_an_example_pack_offers_nothing_to_change_or_print() -> None:
    offer = print_offer(facts(is_example=True), [], has_printer=True)
    assert not (offer.approve or offer.open_in_slicer or offer.download_stl or offer.reprint or offer.design_it or offer.fix_with_kiro)


# --- Approval counting -------------------------------------------------------------------------------------------------


def _approval(answer: str, stage: str = "checkpoint 2") -> dict[str, object]:
    return {"answers": [{"stage": stage, "question": "q", "answer": answer, "source": "s"}]}


def test_approval_counting_follows_the_design_hash_prefix() -> None:
    sha = "3f2a9c01b7de" + "0" * 52
    line = "Approved in ShapeIn3D Workshop: version 4, design 3f2a9c01b7de."
    assert count_approved(_approval(line), sha, 4) is True
    assert count_approved(_approval(line), "aaaaaaaaaaaa" + "0" * 52, 4) is False
    assert count_approved(_approval("Approved"), sha, 1) is True  # no hash in the line: Version 1 only
    assert count_approved(_approval("Approved"), sha, 2) is False
    assert count_approved(_approval("  approved in the old way"), sha, 1) is True
    assert count_approved(_approval(line, stage="workshop"), sha, 4) is False
    assert count_approved(_approval("Rejected"), sha, 1) is False
    assert count_approved({"answers": "no"}, sha, 1) is False
    assert count_approved(None, sha, 1) is False


# --- Notices -----------------------------------------------------------------------------------------------------------


def test_notice_texts() -> None:
    passing = notice_texts("Drill guide", PASS, None)
    assert passing is not None
    assert passing.if_open == "New version: passes every check"
    assert passing.if_other == "Drill guide: the new version passes every check"
    failing = notice_texts("Drill guide", FAIL, 3)
    assert failing is not None and failing.if_open == "Kiro is fixing: wall too thin"
    stuck = notice_texts("Drill guide", FAIL, 8)
    assert stuck is not None and stuck.if_open == "Kiro needs your decision: wall too thin"
    assert notice_texts("x", Unreadable("odd"), None) is None


def test_the_new_pack_notice_names_a_tool_or_a_spare_part() -> None:
    assert new_pack_notice("Drill guide").if_open == "New tool: Drill guide"
    assert new_pack_notice("Pump seal", "part").if_other == "New spare part: Pump seal"
