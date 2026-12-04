"""What a Pack's files say: its card state, status line, marks, Print_Gate, Print_Block, offers and approval.

Everything here is a pure function of the facts it is given (and an injectable clock value ``now_ns``). The watcher
collects the facts; every print route calls ``print_block`` again on facts read from disk at that moment.

The Print_Block is the Print_Gate plus the shelf condition of a Part_Pack (Requirements 10.1, 11.6, N1) and never holds
for an Example_Pack. ``next_step`` is the Next_Step_Line (Requirement 15.1).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from workshop_paths import PackKind
from workshop_report import (
    DesignFacts,
    Mark,
    ParsedReport,
    StatusFinding,
    Unreadable,
    build_marks,
    non_panel_findings,
    short_reason,
    singular_findings,
    status_findings,
)

PENDING_LIMIT_NS = 900 * 1_000_000_000
MISSING_GRACE_NS = 10 * 1_000_000_000
FAILED_IN_A_ROW_LIMIT = 8

CardState = Literal["passes", "fails", "kiro_working", "not_checked", "no_design", "cant_be_read"]
StatusKind = Literal[
    "pass", "fail", "working", "not_checked", "no_design", "cant_be_read", "checking", "report_unreadable"
]
BlockCode = Literal["example_read_only", "safety_critical", "not_on_shelf", "not_ready"]

PREVIOUS_LABEL = "Result of the previous version"
EARLIER_VERSION_TEXT = "This result may be for an earlier version"

# Plain_Messages of the Print_Gate and the Print_Block (Requirements 10.2, 10.7, 11.1, 21.x; the design's Error Handling).
MSG_CANT_READ_DESIGN = "The design can't be read yet, so it can't be printed."
MSG_CHECKING = "Checking… wait for the check to finish."
MSG_KIRO_WORKING = "Kiro is working… wait for the check."
CHECKING_DESIGN = "Checking the design… try again in a moment"
MSG_CHECKING_DESIGN = f"{CHECKING_DESIGN}."
MSG_WAIT_FOR_CHECK = "Wait for the check to finish before printing."
MSG_REPORT_UNREADABLE = "The check result can't be read. Ask Kiro to look at this design."
MSG_NOT_PASSING = "This part does not pass every check yet: click Fix with Kiro."
MSG_EARLIER_RESULT = f"{EARLIER_VERSION_TEXT}. Ask Kiro to check this design again."
MSG_STL_MISSING = "The printable file is missing or out of date. Ask Kiro to check this design again."
MSG_REPLACEMENT = "Use the official replacement part"
MSG_NOT_ON_SHELF = "This part is not on the Parts shelf; add it to the shelf to print it."
MSG_EXAMPLE_READ_ONLY = "This is an example. Click Make my own copy to change or print it."

# --- Facts ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PackFacts:
    """What the watcher knows about one Pack at one moment.

    ``kind`` is ``tool`` for a Tool_Pack and ``part`` for a Part_Pack; ``is_example`` is True for an Example_Pack (of
    either kind). ``report`` is the last report the watcher read (kept for a while when the file is missing);
    ``report_mtime_ns`` is its file time. ``report_missing_since_ns`` is set while the file is missing. ``checking`` is
    True while a Check_Command of this Pack runs.
    """

    name: str
    now_ns: int
    kind: PackKind = "tool"
    is_example: bool = False
    design_exists: bool = False
    design_loads: bool = False
    design_mtime_ns: int = 0
    design_problems: tuple[str, ...] = ()
    design_facts: DesignFacts = field(default_factory=DesignFacts)
    report: ParsedReport | Unreadable | None = None
    report_mtime_ns: int | None = None
    report_missing_since_ns: int | None = None
    stl_mtime_ns: int | None = None
    maybe_earlier: bool = False
    checking: bool = False
    approved: bool = False
    failed_in_a_row: int | None = None
    printer_note: str | None = None
    #: False when Kiro is not installed or not in use: a design waiting for its check is then not "Kiro's work".
    kiro_active: bool = True


@dataclass(frozen=True)
class Gate:
    """The Print_Gate's answer: whether it holds and, when it does not, one plain reason."""

    holds: bool
    why: str | None = None


@dataclass(frozen=True)
class StatusLine:
    line: str
    kind: StatusKind
    spinner: bool = False
    greyed: bool = False
    note: str | None = None


@dataclass(frozen=True)
class PackStatus:
    """Everything the Object_View and the card need from one Pack's facts."""

    card_state: CardState
    card_text: str
    status: StatusLine
    checks: tuple[Mark, ...]
    findings: tuple[StatusFinding, ...]
    other_findings: tuple[str, ...]
    problems: tuple[str, ...]
    previous_label: str | None
    gate: Gate
    approved: bool
    maybe_earlier: bool
    report_unreadable: bool
    design_recent: bool
    report_recent: bool
    failed_in_a_row: int | None
    kiro_active: bool = True


# --- Pending and the card state ------------------------------------------------------------------------------------


def _effective_report(facts: PackFacts) -> ParsedReport | Unreadable | None:
    """The report the status is based on: the last one, unless it has been missing for 10 s or more."""
    if facts.report is None or facts.report_mtime_ns is None:
        return None
    since = facts.report_missing_since_ns
    if since is not None and facts.now_ns - since >= MISSING_GRACE_NS:
        return None
    return facts.report


def has_current_report(facts: PackFacts) -> bool:
    """Current_Report: a report whose file time is the same as or later than that of ``design.json``."""
    return (
        _effective_report(facts) is not None
        and facts.report_mtime_ns is not None
        and facts.report_mtime_ns >= facts.design_mtime_ns
    )


def card_state(facts: PackFacts) -> CardState:
    """The card state, decided in the order of the design: exactly one of the six."""
    if not facts.design_exists:
        return "no_design"
    if not facts.design_loads:
        return "cant_be_read"
    if not has_current_report(facts):
        age = facts.now_ns - facts.design_mtime_ns
        return "kiro_working" if age < PENDING_LIMIT_NS else "not_checked"
    report = _effective_report(facts)
    if isinstance(report, ParsedReport):
        return "passes" if report.passes else "fails"
    return "not_checked"


def _card_text(state: CardState, report: ParsedReport | Unreadable | None) -> str:
    """The state words of Requirement 6.1."""
    if state == "passes":
        return "PASSES"
    if state == "fails":
        count = len(report.findings) if isinstance(report, ParsedReport) else 0
        return f"FAILS: {count}"
    return {
        "kiro_working": "Being designed…",
        "not_checked": "Not checked yet",
        "no_design": "No design yet",
        "cant_be_read": "Can't be read",
    }[state]


# --- Print_Gate ----------------------------------------------------------------------------------------------------


def print_gate(facts: PackFacts) -> Gate:
    """The Print_Gate (Requirements 9.1, 9.4): pure, and decided again by each handler on fresh facts.

    It holds when ``design.json`` loads, a Current_Report says exactly ``PASSES EVERY CHECK`` and is not "maybe
    earlier", ``part.stl`` is at least as new as ``design.json``, and no Check_Command of this Pack runs.
    """
    if not facts.design_exists or not facts.design_loads:
        return Gate(False, MSG_CANT_READ_DESIGN)
    if facts.checking:
        return Gate(False, MSG_CHECKING)
    report = _effective_report(facts)
    if not has_current_report(facts):
        if card_state(facts) != "kiro_working":
            return Gate(False, MSG_WAIT_FOR_CHECK)
        return Gate(False, MSG_KIRO_WORKING if facts.kiro_active else MSG_CHECKING_DESIGN)
    if not isinstance(report, ParsedReport):
        return Gate(False, MSG_REPORT_UNREADABLE)
    if not report.passes:
        return Gate(False, MSG_NOT_PASSING)
    if facts.maybe_earlier:
        return Gate(False, MSG_EARLIER_RESULT)
    if facts.stl_mtime_ns is None or facts.stl_mtime_ns < facts.design_mtime_ns:
        return Gate(False, MSG_STL_MISSING)
    return Gate(True, None)


# --- Print_Block ---------------------------------------------------------------------------------------------------


class ShelfEntryLike(Protocol):
    """What the Print_Block reads of a Shelf_Entry: its Pack and its Safety_Critical flag."""

    @property
    def pack(self) -> str: ...

    @property
    def safety_critical(self) -> bool: ...


@dataclass(frozen=True)
class ShelfUnreadable:
    """``shelf.json`` cannot be read: every Part_Pack counts as Safety_Critical (Requirement 11.6)."""

    reason: str


#: The shelf as the Print_Block sees it: the entries, or ``ShelfUnreadable``.
ShelfState = Sequence[ShelfEntryLike] | ShelfUnreadable


@dataclass(frozen=True)
class BlockReason:
    """The first condition that keeps a Pack from printing: a code for the routes and a Plain_Message."""

    code: BlockCode
    message: str


def block_reason(facts: PackFacts, shelf: ShelfState) -> BlockReason | None:
    """The first failing condition of the Print_Block, or None when it holds.

    Order: an Example_Pack; for a Part_Pack the shelf (unreadable or a Safety_Critical entry gives "Use the official
    replacement part" whatever the check says, Requirements 11.2 and 11.6; no entry gives the add-to-shelf message,
    N1); then the Print_Gate. A Tool_Pack never looks at the shelf.
    """
    if facts.is_example:
        return BlockReason("example_read_only", MSG_EXAMPLE_READ_ONLY)
    if facts.kind == "part":
        if isinstance(shelf, ShelfUnreadable):
            return BlockReason("safety_critical", MSG_REPLACEMENT)
        entries = [entry for entry in shelf if entry.pack == facts.name]
        if any(entry.safety_critical is not False for entry in entries):
            return BlockReason("safety_critical", MSG_REPLACEMENT)
        if not entries:
            return BlockReason("not_on_shelf", MSG_NOT_ON_SHELF)
    gate = print_gate(facts)
    if not gate.holds:
        return BlockReason("not_ready", gate.why or MSG_NOT_PASSING)
    return None


def print_block(facts: PackFacts, shelf: ShelfState) -> bool:
    """Whether the Pack can be printed: Print_Gate holds and, for a Part_Pack, its Shelf_Entry exists and is not
    Safety_Critical. Never for an Example_Pack."""
    return block_reason(facts, shelf) is None


@dataclass(frozen=True)
class PrintOffer:
    """Which actions the page may offer for a Pack, and the reason when the Print_Block does not hold."""

    approve: bool
    open_in_slicer: bool
    download_stl: bool
    reprint: bool
    design_it: bool
    fix_with_kiro: bool
    add_to_shelf: bool
    use_replacement: bool
    reason: BlockReason | None


def print_offer(facts: PackFacts, shelf: ShelfState, *, has_printer: bool) -> PrintOffer:
    """The actions to offer (Requirements 3.13, 10.2, 10.7, 11.1, 12.2, 12.5; D10, N4).

    Approve, Open in slicer, Download STL and Reprint need the Print_Block. Without a Workshop_Printer there is no
    Design it, Reprint or Open in slicer; Approve and Download STL follow the Print_Block only. A Part_Pack is printed
    only through Reprint, so it never offers Open in slicer or Download STL. Approve is not offered once the current
    version is approved.
    """
    reason = block_reason(facts, shelf)
    holds = reason is None
    tool = facts.kind == "tool"
    return PrintOffer(
        approve=holds and not facts.approved,
        open_in_slicer=holds and tool and has_printer,
        download_stl=holds and tool,
        reprint=holds and not tool and has_printer,
        design_it=not facts.is_example and has_printer,
        fix_with_kiro=not facts.is_example and not print_gate(facts).holds,
        add_to_shelf=reason is not None and reason.code == "not_on_shelf",
        use_replacement=reason is not None and reason.code == "safety_critical",
        reason=reason,
    )


# --- The status ----------------------------------------------------------------------------------------------------


def compute_status(facts: PackFacts) -> PackStatus:
    """Turn a Pack's facts into its ``PackStatus``."""
    state = card_state(facts)
    report = _effective_report(facts)
    current = has_current_report(facts)
    pending = facts.design_exists and facts.design_loads and not current
    previous = report if isinstance(report, ParsedReport) and pending else None

    checks: tuple[Mark, ...] = ()
    findings: tuple[StatusFinding, ...] = ()
    other: tuple[str, ...] = ()
    previous_label: str | None = None
    problems: tuple[str, ...] = ()
    unreadable = False

    if state == "no_design":
        status = StatusLine("No design yet: Kiro is still asking questions", "no_design")
    elif state == "cant_be_read":
        problems = facts.design_problems
        status = StatusLine("This design can't be read", "cant_be_read")
    else:
        shown = report if current else previous
        parsed = shown if isinstance(shown, ParsedReport) else None
        checks = build_marks(parsed, facts.design_facts, pending=pending, printer_note=facts.printer_note)
        if parsed is not None:
            findings = status_findings(parsed)
            other = tuple(f.line() for f in non_panel_findings(parsed))
        if current and isinstance(report, Unreadable):
            unreadable = True
            status = StatusLine("The check result can't be read", "report_unreadable", note="Ask Kiro to look at this design.")
        elif state == "passes" or state == "fails":
            assert isinstance(report, ParsedReport)
            note = EARLIER_VERSION_TEXT if facts.maybe_earlier else None
            status = StatusLine(singular_findings(report.first_line), "pass" if state == "passes" else "fail", note=note)
        elif state == "kiro_working":
            status = StatusLine("Kiro is working…" if facts.kiro_active else CHECKING_DESIGN, "working", spinner=True)
            previous_label = PREVIOUS_LABEL if previous is not None else None
        else:
            status = StatusLine("Not checked yet", "not_checked", greyed=True)
            previous_label = PREVIOUS_LABEL if previous is not None else None
        if previous is None and pending:
            findings = ()
            other = ()
        if facts.checking:
            status = StatusLine("Checking…", "checking", spinner=True, note=status.note)

    age_design = facts.now_ns - facts.design_mtime_ns
    age_report = facts.now_ns - facts.report_mtime_ns if facts.report_mtime_ns is not None else PENDING_LIMIT_NS
    return PackStatus(
        card_state=state,
        card_text=(
            "Checking…"
            if state == "kiro_working" and (facts.checking or not facts.kiro_active)
            else _card_text(state, report if current else None)
        ),
        status=status,
        checks=checks,
        findings=findings,
        other_findings=other,
        problems=problems,
        previous_label=previous_label,
        gate=print_gate(facts),
        approved=facts.approved,
        maybe_earlier=facts.maybe_earlier and state in ("passes", "fails"),
        report_unreadable=unreadable,
        design_recent=facts.design_exists and age_design < PENDING_LIMIT_NS,
        report_recent=age_report < PENDING_LIMIT_NS,
        failed_in_a_row=facts.failed_in_a_row,
        kiro_active=facts.kiro_active,
    )


# --- Approval counting ---------------------------------------------------------------------------------------------

_HEX_RUN = re.compile(r"[0-9a-f]{12}")


def count_approved(answers: object, sha256: str, version_number: int) -> bool:
    """Whether the current Version counts as approved (Requirement 12.1, as Mold & Magic's A3).

    A checkpoint 2 approval is an entry whose ``stage`` is exactly ``"checkpoint 2"`` and whose ``answer`` is a string
    that starts with "Approved" (ignoring case and leading spaces). The Version is approved when one such entry holds
    its first 12 hex digits, or when one holds no 12-hex-digit run at all and the Version is Version 1.
    """
    entries: object = answers.get("answers") if isinstance(answers, Mapping) else None
    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
        return False
    wanted = sha256.lower()[:12]
    for entry in entries:
        if not isinstance(entry, Mapping) or entry.get("stage") != "checkpoint 2":
            continue
        answer = entry.get("answer")
        if not isinstance(answer, str) or not answer.lstrip().lower().startswith("approved"):
            continue
        lowered = answer.lower()
        if wanted and wanted in lowered:
            return True
        if _HEX_RUN.search(lowered) is None and version_number == 1:
            return True
    return False


# --- Next_Step_Line ------------------------------------------------------------------------------------------------

View = Literal["dashboard", "tools", "shelf", "log", "settings", "object"]
VIEWS: tuple[str, ...] = ("dashboard", "tools", "shelf", "log", "settings", "object")

LINE_SETUP = "Finish the setup checklist"
LINE_PRINTER = "Add a printer in the settings"
LINE_DASHBOARD = "Make a tool or add a spare part"
LINE_REPLACEMENT = MSG_REPLACEMENT
LINE_EXAMPLE = "This is an example: make your own copy to change or print it"
LINE_ADD_TO_SHELF = "Add it to the parts shelf"
LINE_NO_DESIGN = "Answer Kiro's questions in the chat"
LINE_WORKING = "Kiro is working… wait for the check"
LINE_CHECKING = "Checking… wait for the check"
LINE_FIX = "Click Fix with Kiro"
LINE_APPROVE = "Look at it and approve it"
LINE_TEST_PIECE = "Print one test piece first, then open it in your slicer"
LINE_REPRINT_IT = "Reprint it when you need more"


@dataclass(frozen=True)
class Situation:
    """What the Next_Step_Line table looks at (Requirement 15.1).

    ``reprint_name`` and ``reprint_gap`` describe the first Below_Stock part, in Below_Stock order, whose Print_Block
    holds (None when there is none). ``block`` is the open Pack's Print_Block reason; only its ``safety_critical`` and
    ``not_on_shelf`` codes matter here. ``status`` is the open Pack's status (None when the Pack is not known).
    """

    view: View = "dashboard"
    setup_finished: bool = True
    has_printer: bool = True
    reprint_name: str | None = None
    reprint_gap: int = 0
    kind: PackKind = "tool"
    is_example: bool = False
    block: BlockReason | None = None
    status: PackStatus | None = None


def next_step(situation: Situation) -> str:
    """The line of the first matching row of Requirement 15.1, read from the top. Always returns a line.

    Rows 1 and 2 apply in every view; the Tools, Parts shelf, Print log and Settings views then show row 4. Rows 5 to 13
    apply in the Object_View of one Pack.
    """
    if not situation.setup_finished:
        return LINE_SETUP
    if not situation.has_printer:
        return LINE_PRINTER
    if situation.view == "dashboard":
        if situation.reprint_name is not None:
            return f"Reprint {situation.reprint_name}: {situation.reprint_gap} below keep-on-hand"
        return LINE_DASHBOARD
    if situation.view != "object":
        return LINE_DASHBOARD
    code = situation.block.code if situation.block is not None else None
    if situation.kind == "part" and code == "safety_critical":
        return LINE_REPLACEMENT
    if situation.is_example:
        return LINE_EXAMPLE
    if situation.kind == "part" and code == "not_on_shelf":
        return LINE_ADD_TO_SHELF
    status = situation.status
    if status is None:
        return LINE_DASHBOARD
    if status.card_state == "no_design":
        return LINE_NO_DESIGN
    if status.status.kind == "checking":
        return LINE_CHECKING
    if status.card_state == "kiro_working":
        return LINE_WORKING if status.kiro_active else CHECKING_DESIGN
    if status.card_state != "passes":
        return LINE_FIX
    if not status.approved:
        return LINE_APPROVE
    return LINE_TEST_PIECE if situation.kind == "tool" else LINE_REPRINT_IT


# --- Notices -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class NoticeTexts:
    """``if_open`` shows when the Pack is open; ``if_other`` names the Pack and goes with an Open button."""

    if_open: str
    if_other: str


def notice_texts(
    title: str, report: ParsedReport | Unreadable, failed_in_a_row: int | None
) -> NoticeTexts | None:
    """The Notice texts for a new Current_Report, or None when the report cannot be read."""
    if not isinstance(report, ParsedReport):
        return None
    if report.passes:
        return NoticeTexts("New version: passes every check", f"{title}: the new version passes every check")
    reason = short_reason(report.findings[0].rule)
    if failed_in_a_row is not None and failed_in_a_row >= FAILED_IN_A_ROW_LIMIT:
        text = f"Kiro needs your decision: {reason}"
    else:
        text = f"Kiro is fixing: {reason}"
    return NoticeTexts(text, f"{title}: {text}")


def new_pack_notice(title: str, kind: PackKind = "tool") -> NoticeTexts:
    """The Notice for a new Pack: it names the tool or spare part."""
    text = f"New {'tool' if kind == 'tool' else 'spare part'}: {title}"
    return NoticeTexts(text, text)
