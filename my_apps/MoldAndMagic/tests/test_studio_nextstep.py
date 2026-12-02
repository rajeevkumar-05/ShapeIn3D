"""Property 32 and the examples for every next step row and every Print_Gate condition."""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st
from studio_harness import DESIGN, call, make_app, settle, write_pack
from studio_report import DesignFacts, ParsedReport, Unreadable, parse_report
from studio_status import (
    CHAT_LINE,
    CHECK_NOW_LINE,
    PASTE_LINE,
    PENDING_LIMIT_NS,
    Gate,
    PackFacts,
    PackStatus,
    Situation,
    compute_status,
    next_step,
    print_gate,
)

SECOND = 1_000_000_000
NOW = 10_000_000 * SECOND

PASSES = parse_report("PASSES EVERY CHECK")
FAILS = parse_report("FAILS: 1 findings\nmin_wall: the wall is thin (measured 0.5 mm, required at least 0.8 mm)")
assert isinstance(PASSES, ParsedReport) and isinstance(FAILS, ParsedReport)

CARD_STATES = ("passes", "fails", "kiro_working", "not_checked", "no_design", "cant_be_read")


def make_status(
    card_state: str,
    *,
    design_recent: bool = False,
    report_recent: bool = False,
    failed: int | None = None,
    approved: bool = False,
    maybe_earlier: bool = False,
) -> PackStatus:
    base = compute_status(PackFacts(name="OB1_x", now_ns=NOW))
    return replace(
        base,
        card_state=card_state,  # type: ignore[arg-type]
        design_recent=design_recent,
        report_recent=report_recent,
        failed_in_a_row=failed,
        approved=approved,
        maybe_earlier=maybe_earlier,
    )


# The requirements' table, written as (condition, line) rows and read from the top.
def rows(s: Situation) -> list[tuple[Callable[[], bool], Callable[[], str]]]:
    st_ = s.status
    obj = s.view == "object"
    return [
        (lambda: s.welcome_unfinished, lambda: "Finish the welcome checklist"),
        (
            lambda: not obj and s.started is not None and s.highest_pack_number <= s.started,
            lambda: CHAT_LINE if s.chat_available else PASTE_LINE,
        ),
        (lambda: not obj and s.pack_count == 0, lambda: "No objects yet: click Make something new"),
        (lambda: not obj, lambda: "Open an object, or click Make something new"),
        (lambda: obj and s.old_version, lambda: "This is an old version: click Back to the current version"),
        (lambda: st_ is None, lambda: "Open an object, or click Make something new"),
        (lambda: st_ is not None and st_.card_state == "no_design", lambda: "Answer Kiro's question in the chat"),
        (
            lambda: st_ is not None and st_.card_state == "cant_be_read" and st_.design_recent,
            lambda: "Kiro is fixing the design: wait a moment",
        ),
        (
            lambda: st_ is not None and st_.card_state == "cant_be_read",
            lambda: "Click Ask for a change and ask Kiro to fix it",
        ),
        (lambda: st_ is not None and st_.card_state == "kiro_working", lambda: "Kiro is working… wait for the check"),
        (
            lambda: st_ is not None and (st_.card_state == "not_checked" or st_.maybe_earlier),
            lambda: "Click Check it now",
        ),
        (
            lambda: st_ is not None
            and st_.card_state == "fails"
            and st_.failed_in_a_row is not None
            and st_.failed_in_a_row >= 8,
            lambda: "Kiro needs your decision: read its message in the chat",
        ),
        (
            lambda: st_ is not None and st_.card_state == "fails" and st_.report_recent,
            lambda: "Kiro is fixing it: the next version appears here by itself",
        ),
        (
            lambda: st_ is not None and st_.card_state == "fails",
            lambda: "Click Ask for a change and tell Kiro what to fix",
        ),
        (
            lambda: st_ is not None and st_.card_state == "passes" and not st_.approved,
            lambda: "Look at your part and approve it",
        ),
        (
            lambda: st_ is not None and st_.card_state == "passes" and s.slicer_found,
            lambda: "Open it in your slicer to print",
        ),
        (
            lambda: st_ is not None and st_.card_state == "passes",
            lambda: "Download the STL and open it in your slicer to print",
        ),
    ]


@st.composite
def situations(draw: st.DrawFn) -> Situation:
    status = draw(
        st.one_of(
            st.none(),
            st.builds(
                make_status,
                st.sampled_from(CARD_STATES),
                design_recent=st.booleans(),
                report_recent=st.booleans(),
                failed=st.one_of(st.none(), st.integers(0, 12)),
                approved=st.booleans(),
                maybe_earlier=st.booleans(),
            ),
        )
    )
    return Situation(
        view=draw(st.sampled_from(["objects", "object"])),
        welcome_unfinished=draw(st.booleans()),
        chat_available=draw(st.booleans()),
        pack_count=draw(st.integers(0, 5)),
        highest_pack_number=draw(st.integers(0, 6)),
        started=draw(st.one_of(st.none(), st.integers(0, 6))),
        old_version=draw(st.booleans()),
        status=status,
        slicer_found=draw(st.booleans()),
    )


@given(situations())
def test_next_step_is_the_first_matching_row(situation: Situation) -> None:
    """Property 32: The next-step line is the first matching row.

    **Validates: Requirements 14.1**
    """
    expected = next(line() for condition, line in rows(situation) if condition())
    got = next_step(situation)
    assert got == expected
    assert got


# --- One example per row -------------------------------------------------------------------------------------------


def facts(**kw: object) -> PackFacts:
    base: dict[str, object] = {
        "name": "OB1_x",
        "now_ns": NOW,
        "design_exists": True,
        "design_loads": True,
        "design_mtime_ns": NOW - 60 * SECOND,
        "report": PASSES,
        "report_mtime_ns": NOW - 30 * SECOND,
        "stl_mtime_ns": NOW - 30 * SECOND,
        "design_facts": DesignFacts(),
    }
    base.update(kw)
    return PackFacts(**base)  # type: ignore[arg-type]


def line_for(f: PackFacts, **kw: object) -> str:
    return next_step(Situation(view="object", status=compute_status(f), **kw))  # type: ignore[arg-type]


def test_rows_1_to_4_objects_list() -> None:
    assert next_step(Situation(welcome_unfinished=True)) == "Finish the welcome checklist"
    assert next_step(Situation(welcome_unfinished=True, view="object")) == "Finish the welcome checklist"
    assert next_step(Situation(started=2, highest_pack_number=2, pack_count=2, chat_available=True)) == (
        "Answer Kiro's questions in the chat panel"
    )
    assert next_step(Situation(started=2, highest_pack_number=2, pack_count=2)) == (
        "Paste it into Kiro's chat (Ctrl+V), then answer Kiro's questions"
    )
    assert next_step(Situation(started=2, highest_pack_number=3, pack_count=3)) == (
        "Open an object, or click Make something new"
    )
    assert next_step(Situation()) == "No objects yet: click Make something new"
    assert next_step(Situation(pack_count=2, highest_pack_number=2)) == "Open an object, or click Make something new"


def test_rows_5_to_9_object_view() -> None:
    assert next_step(Situation(view="object", old_version=True, status=compute_status(facts()))) == (
        "This is an old version: click Back to the current version"
    )
    assert line_for(facts(design_exists=False, design_loads=False)) == "Answer Kiro's question in the chat"
    broken_recent = facts(design_loads=False, design_mtime_ns=NOW - 60 * SECOND, report=None, report_mtime_ns=None)
    assert line_for(broken_recent) == "Kiro is fixing the design: wait a moment"
    broken_old = replace(broken_recent, design_mtime_ns=NOW - PENDING_LIMIT_NS - SECOND)
    assert line_for(broken_old) == "Click Ask for a change and ask Kiro to fix it"
    working = facts(report=None, report_mtime_ns=None)
    assert line_for(working) == "Kiro is working… wait for the check"


def test_row_10_and_the_unreadable_report() -> None:
    not_checked = facts(report=None, report_mtime_ns=None, design_mtime_ns=NOW - PENDING_LIMIT_NS - SECOND)
    assert line_for(not_checked) == CHECK_NOW_LINE
    assert line_for(facts(maybe_earlier=True)) == CHECK_NOW_LINE
    unreadable = Unreadable("the first line is not one of the two forms")
    assert line_for(facts(report=unreadable)) == CHECK_NOW_LINE


def test_rows_11_to_13_failing_check() -> None:
    fail = facts(report=FAILS, report_mtime_ns=NOW - 30 * SECOND)
    assert line_for(replace(fail, failed_in_a_row=8)) == "Kiro needs your decision: read its message in the chat"
    assert line_for(replace(fail, failed_in_a_row=7)) == (
        "Kiro is fixing it: the next version appears here by itself"
    )
    old = replace(fail, design_mtime_ns=NOW - 2 * PENDING_LIMIT_NS, report_mtime_ns=NOW - PENDING_LIMIT_NS - SECOND)
    assert line_for(old) == "Click Ask for a change and tell Kiro what to fix"


def test_rows_14_to_16_passing_check() -> None:
    assert line_for(facts(approved=False), slicer_found=True) == "Look at your part and approve it"
    assert line_for(facts(approved=True), slicer_found=True) == "Open it in your slicer to print"
    assert line_for(facts(approved=True), slicer_found=False) == (
        "Download the STL and open it in your slicer to print"
    )


def test_a_failed_3d_build_does_not_change_the_line() -> None:
    # The line comes from the Report; the build failure is a Notice only (the status takes no build fact).
    assert line_for(facts(approved=False)) == "Look at your part and approve it"


# --- Print_Gate, one condition at a time ---------------------------------------------------------------------------


def test_print_gate_holds_when_every_condition_holds() -> None:
    assert print_gate(facts()) == Gate(True, None)


def test_print_gate_each_condition_alone() -> None:
    assert not print_gate(facts(design_exists=False, design_loads=False)).holds
    assert not print_gate(facts(design_loads=False)).holds
    assert not print_gate(facts(report=None, report_mtime_ns=None)).holds
    assert not print_gate(facts(report_mtime_ns=NOW - 120 * SECOND)).holds  # report older than design.json
    assert not print_gate(facts(report=Unreadable("x"))).holds
    assert not print_gate(facts(report=FAILS)).holds
    assert not print_gate(facts(maybe_earlier=True)).holds
    assert not print_gate(facts(stl_mtime_ns=None)).holds
    assert not print_gate(facts(stl_mtime_ns=NOW - 120 * SECOND)).holds  # part.stl older than design.json
    for blocked in (
        facts(design_loads=False),
        facts(report=FAILS),
        facts(maybe_earlier=True),
        facts(stl_mtime_ns=None),
    ):
        gate = print_gate(blocked)
        assert gate.why


def test_print_gate_keeps_a_report_missing_for_less_than_10_seconds() -> None:
    kept = facts(report_missing_since_ns=NOW - 5 * SECOND)
    assert print_gate(kept).holds
    gone = facts(report_missing_since_ns=NOW - 10 * SECOND)
    assert not print_gate(gone).holds


# --- Property 21: the Print_Gate holds only when everything is ready and current -------------------------------------

EXACT_PASS = "PASSES EVERY CHECK\n"
REPORT_TEXTS = [
    EXACT_PASS,
    "PASSES EVERY CHECK",
    "passes every check\n",
    "PASSES EVERY CHECK.\n",
    " PASSES EVERY CHECK\n",
    "\nPASSES EVERY CHECK\n",
    "PASSES EVERY CHECK and more\n",
    "FAILS: 1 findings\nmin_wall: wall too thin\n",
    "garbage\n",
    "",
]


def _is_exact_pass(text: str) -> bool:
    return text.split("\n", 1)[0] == "PASSES EVERY CHECK" and text.rstrip("\n") == "PASSES EVERY CHECK"


@given(
    loads=st.booleans(),
    report_text=st.one_of(st.none(), st.sampled_from(REPORT_TEXTS)),
    report_delta_s=st.integers(-50, 50),
    stl=st.sampled_from(["none", "older", "same", "newer"]),
    maybe_earlier=st.booleans(),
    missing_for_s=st.one_of(st.none(), st.integers(0, 20)),
)
def test_the_print_gate_holds_only_when_everything_is_ready_and_current(
    loads: bool,
    report_text: str | None,
    report_delta_s: int,
    stl: str,
    maybe_earlier: bool,
    missing_for_s: int | None,
) -> None:
    """**Property 21: The Print_Gate holds only when everything is ready and current**

    **Validates: Requirements 7.3, 9.1, 9.2, 9.3, 9.4**
    """
    design = NOW - 100 * SECOND
    report = None if report_text is None else parse_report(report_text)
    stl_mtime = {"none": None, "older": design - SECOND, "same": design, "newer": design + 5 * SECOND}[stl]
    facts_ = PackFacts(
        name="OB1_x",
        now_ns=NOW,
        design_exists=True,
        design_loads=loads,
        design_mtime_ns=design,
        report=report,
        report_mtime_ns=None if report is None else design + report_delta_s * SECOND,
        report_missing_since_ns=None if missing_for_s is None else NOW - missing_for_s * SECOND,
        stl_mtime_ns=stl_mtime,
        maybe_earlier=maybe_earlier,
    )
    report_kept = missing_for_s is None or missing_for_s < 10
    expected = (
        loads
        and report_text is not None
        and report_kept
        and report_delta_s >= 0
        and _is_exact_pass(report_text)
        and not maybe_earlier
        and stl in ("same", "newer")
    )
    gate = print_gate(facts_)
    assert gate.holds is expected
    assert (gate.why is None) is expected


def _expected_hold(loads: bool, report_text: str | None, delta: int, stl: str) -> bool:
    return (
        loads
        and report_text is not None
        and delta >= 0
        and _is_exact_pass(report_text)
        and stl in ("same", "newer")
    )


@settings(max_examples=30)
@given(
    loads=st.booleans(),
    report_text=st.one_of(st.none(), st.sampled_from(REPORT_TEXTS)),
    report_delta_s=st.sampled_from([-5, 0, 3]),
    stl=st.sampled_from(["none", "not_ok_only", "older", "same", "newer"]),
)
def test_the_approve_slicer_and_download_handlers_decide_the_gate_again_from_disk(
    loads: bool, report_text: str | None, report_delta_s: int, stl: str
) -> None:
    """**Validates: Requirements 7.3, 9.1, 9.2, 9.3, 9.4**"""
    file_name = {"none": None, "not_ok_only": "part_NOT_OK.stl"}.get(stl, "part.stl")
    stl_delta = {"older": -5, "same": 0, "newer": 3}.get(stl, 0)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        folder = write_pack(
            root, "OB1_x", report=report_text, report_delta_s=report_delta_s, stl=file_name, stl_delta_s=stl_delta
        )
        answers_before = (folder / "answers.json").read_bytes()
        app, paths, started = make_app(root, loader=(lambda f: None) if loads else _raise_unreadable)
        try:
            settle(app)
            sha = hashlib.sha256(DESIGN).hexdigest()
            holds = _expected_hold(loads, report_text, report_delta_s, stl)
            download = call(app, paths, "GET", "/api/packs/OB1_x/part.stl")
            slicer = call(app, paths, "POST", "/api/packs/OB1_x/open-in-slicer", {"slicer": "prusaslicer"})
            approve = call(app, paths, "POST", "/api/packs/OB1_x/approve", {"sha256": sha})
        finally:
            app.close()
        if holds:
            assert download.status == 200 and download.body == (folder / "part.stl").read_bytes()
            assert slicer.status == 200 and len(started) == 1
            assert approve.status == 200 and approve.body["approved"] is True
        else:
            for response in (download, slicer, approve):
                assert response.status == 409 and response.body["error"]["code"] == "not_ready"
            assert started == []
            assert (folder / "answers.json").read_bytes() == answers_before


def _raise_unreadable(folder: Path) -> object:
    raise ValueError("the design cannot be read")
