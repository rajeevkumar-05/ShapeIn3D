"""The Next_Step_Line: one example per row of Requirement 15.1, the order of the rows, and the printer rule (D10)."""

from __future__ import annotations

from dataclasses import replace

import pytest
from conftest import SECOND_NS as SECOND
from conftest import ShelfEntryStub
from workshop_report import parse_report
from workshop_status import (
    BlockReason,
    PackFacts,
    PackStatus,
    Situation,
    block_reason,
    compute_status,
    next_step,
    print_offer,
)

DESIGN_AT = 1_000 * SECOND
NOW = DESIGN_AT + 5 * SECOND
PASSES = "PASSES EVERY CHECK\n"
FAILS = "FAILS: 1 findings\nmin_wall: too thin (measured 0.5 mm, required at least 0.8 mm)\n"

SAFETY = BlockReason("safety_critical", "Use the official replacement part")
NOT_ON_SHELF = BlockReason("not_on_shelf", "This part is not on the Parts shelf; add it to the shelf to print it.")


def facts_of(
    kind: str = "tool",
    *,
    design: bool = True,
    loads: bool = True,
    report: str | None = PASSES,
    approved: bool = False,
    checking: bool = False,
    now: int = NOW,
    stl: bool = True,
) -> PackFacts:
    return PackFacts(
        name="TL2_demo" if kind == "tool" else "PT2_demo",
        now_ns=now,
        kind=kind,  # type: ignore[arg-type]
        design_exists=design,
        design_loads=loads,
        design_mtime_ns=DESIGN_AT,
        report=None if report is None else parse_report(report),
        report_mtime_ns=None if report is None else DESIGN_AT + SECOND,
        stl_mtime_ns=DESIGN_AT + 2 * SECOND if stl else None,
        approved=approved,
        checking=checking,
    )


def status_of(**options: object) -> PackStatus:
    return compute_status(facts_of(**options))  # type: ignore[arg-type]


def object_view(status: PackStatus | None, **fields: object) -> Situation:
    return Situation(view="object", status=status, **fields)  # type: ignore[arg-type]


# --- One example per row of Requirement 15.1 -------------------------------------------------------------------------


def test_row_1_setup_not_finished() -> None:
    assert next_step(Situation(setup_finished=False)) == "Finish the setup checklist"


def test_row_2_no_workshop_printer() -> None:
    assert next_step(Situation(has_printer=False)) == "Add a printer in the settings"


def test_row_3_dashboard_with_a_below_stock_part_that_can_be_reprinted() -> None:
    line = next_step(Situation(reprint_name="Pump seal", reprint_gap=3))
    assert line == "Reprint Pump seal: 3 below keep-on-hand"


def test_row_4_dashboard_otherwise_and_the_other_list_views() -> None:
    assert next_step(Situation()) == "Make a tool or add a spare part"
    for view in ("tools", "shelf", "log", "settings"):
        # A Below_Stock part changes the line on the Dashboard only.
        assert next_step(Situation(view=view, reprint_name="Seal", reprint_gap=1)) == "Make a tool or add a spare part"  # type: ignore[arg-type]


def test_row_5_safety_critical_part() -> None:
    line = next_step(object_view(status_of(kind="part", approved=True), kind="part", block=SAFETY))
    assert line == "Use the official replacement part"


def test_row_6_example_pack() -> None:
    line = next_step(object_view(None, is_example=True))
    assert line == "This is an example: make your own copy to change or print it"


def test_row_7_part_pack_without_a_shelf_entry() -> None:
    assert next_step(object_view(status_of(kind="part"), kind="part", block=NOT_ON_SHELF)) == "Add it to the parts shelf"


def test_row_8_no_design_json() -> None:
    assert next_step(object_view(status_of(design=False, report=None))) == "Answer Kiro's questions in the chat"


def test_row_9_checked_or_designed_right_now() -> None:
    working = status_of(report=None)  # a young design without a report: Kiro is working
    assert working.card_state == "kiro_working"
    assert next_step(object_view(working)) == "Kiro is working… wait for the check"
    checking = status_of(checking=True)
    assert checking.status.kind == "checking"
    assert next_step(object_view(checking)) == "Kiro is working… wait for the check"


@pytest.mark.parametrize(
    "options, state",
    [
        ({"report": FAILS}, "fails"),
        ({"loads": False, "report": None}, "cant_be_read"),
        ({"report": None, "now": DESIGN_AT + 1_000 * SECOND}, "not_checked"),
        ({"report": "garbage that is no report"}, "not_checked"),
    ],
)
def test_row_10_a_failing_pack_and_the_states_that_need_kiro_too(options: dict[str, object], state: str) -> None:
    status = status_of(**options)
    assert status.card_state == state
    assert next_step(object_view(status)) == "Click Fix with Kiro"


def test_row_11_passing_and_not_approved() -> None:
    assert next_step(object_view(status_of())) == "Look at it and approve it"


def test_row_12_passing_approved_tool_pack() -> None:
    line = next_step(object_view(status_of(approved=True)))
    assert line == "Print one test piece first, then open it in your slicer"


def test_row_13_passing_approved_part_pack() -> None:
    line = next_step(object_view(status_of(kind="part", approved=True), kind="part"))
    assert line == "Reprint it when you need more"


# --- The order of the rows ----------------------------------------------------------------------------------------------


def test_the_first_matching_row_wins() -> None:
    approved = status_of(approved=True)
    # Rows 1 and 2 beat every view.
    assert next_step(object_view(approved, setup_finished=False, has_printer=False)) == "Finish the setup checklist"
    assert next_step(object_view(approved, has_printer=False)) == "Add a printer in the settings"
    assert next_step(Situation(has_printer=False, reprint_name="Seal", reprint_gap=1)) == "Add a printer in the settings"
    # Row 5 beats 6, 7 and 8; row 6 beats the Pack's state; row 7 beats 8.
    assert next_step(object_view(None, kind="part", block=SAFETY, is_example=True)) == "Use the official replacement part"
    assert next_step(object_view(status_of(report=FAILS), is_example=True)) == "This is an example: make your own copy to change or print it"
    assert next_step(object_view(status_of(design=False, report=None), kind="part", block=NOT_ON_SHELF)) == "Add it to the parts shelf"
    # Row 8 beats 9 and 10; row 9 beats 10.
    assert next_step(object_view(status_of(design=False, report=None, checking=True))) == "Answer Kiro's questions in the chat"
    assert next_step(object_view(status_of(report=FAILS, checking=True))) == "Kiro is working… wait for the check"


def test_an_object_view_of_an_unknown_pack_still_gets_a_line() -> None:
    assert next_step(object_view(None)) == "Make a tool or add a spare part"


# --- No printer: no Design it, Reprint or Open in slicer (D10, Requirement 3.13) -----------------------------------------


@pytest.mark.parametrize("kind", ["tool", "part"])
def test_no_printer_hides_design_it_reprint_and_open_in_slicer(kind: str) -> None:
    facts = facts_of(kind, approved=True)
    shelf = [ShelfEntryStub(facts.name, False)]
    assert block_reason(facts, shelf) is None
    with_printer = print_offer(facts, shelf, has_printer=True)
    without = print_offer(facts, shelf, has_printer=False)
    assert with_printer.design_it
    assert with_printer.open_in_slicer == (kind == "tool") and with_printer.reprint == (kind == "part")
    assert not without.design_it and not without.reprint and not without.open_in_slicer
    # The rest follows the Print_Block only.
    assert replace(without, design_it=True, reprint=with_printer.reprint, open_in_slicer=with_printer.open_in_slicer) == with_printer
