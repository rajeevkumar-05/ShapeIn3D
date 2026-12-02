"""What a pack's files say: its card state, status line, marks, Print_Gate, approval and the next step line.

Everything here is a pure function of the facts it is given (and an injectable clock value ``now_ns``). The watcher
collects the facts; the handlers call ``print_gate`` again on facts read from disk at that moment.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from studio_report import (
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

PREVIOUS_LABEL = "Result of the previous version"
EARLIER_VERSION_TEXT = "This result may be for an earlier version"

# --- Facts ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PackFacts:
    """What the watcher knows about one pack at one moment.

    ``report`` is the last report the watcher read (kept for a while when the file is missing); ``report_mtime_ns`` is
    its file time. ``report_missing_since_ns`` is set while the file is missing.
    """

    name: str
    now_ns: int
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
    """Everything the Object_View and the card need from one pack's facts."""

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
    offer_check: bool
    maybe_earlier: bool
    report_unreadable: bool
    design_recent: bool
    report_recent: bool
    failed_in_a_row: int | None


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
    if state == "passes":
        return "PASSES"
    if state == "fails":
        count = len(report.findings) if isinstance(report, ParsedReport) else 0
        return f"FAILS: {count}"
    return {
        "kiro_working": "Kiro is working…",
        "not_checked": "Not checked yet",
        "no_design": "No design yet",
        "cant_be_read": "Can't be read",
    }[state]


# --- Print_Gate ----------------------------------------------------------------------------------------------------


def print_gate(facts: PackFacts) -> Gate:
    """The Print_Gate (Requirements 9.1 and 9.3): pure, and decided again by each handler on fresh facts."""
    if not facts.design_exists or not facts.design_loads:
        return Gate(False, "The design can't be read yet, so it can't be printed.")
    report = _effective_report(facts)
    if not has_current_report(facts):
        return Gate(False, "Wait for the check to finish before printing.")
    if not isinstance(report, ParsedReport):
        return Gate(False, "The check result can't be read. Click Check it now.")
    if not report.passes:
        return Gate(False, "The part has to pass every check before it can be printed.")
    if facts.maybe_earlier:
        return Gate(False, f"{EARLIER_VERSION_TEXT}. Click Check it now.")
    if facts.stl_mtime_ns is None or facts.stl_mtime_ns < facts.design_mtime_ns:
        return Gate(False, "The printable file is missing or out of date. Click Check it now.")
    return Gate(True, None)


def offer_check(facts: PackFacts) -> bool:
    """Whether to offer Check it now: Not_Checked (A1), an unreadable report, or a result that may be for an earlier
    version (A2). Never while a check already runs."""
    if facts.checking or not facts.design_exists or not facts.design_loads:
        return False
    state = card_state(facts)
    if state == "not_checked":
        return True
    return state in ("passes", "fails") and facts.maybe_earlier


# --- The status ----------------------------------------------------------------------------------------------------


def compute_status(facts: PackFacts) -> PackStatus:
    """Turn a pack's facts into its ``PackStatus``."""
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
            status = StatusLine(
                "The check result can't be read", "report_unreadable", note="Click Check it now."
            )
        elif state == "passes" or state == "fails":
            assert isinstance(report, ParsedReport)
            note = EARLIER_VERSION_TEXT if facts.maybe_earlier else None
            status = StatusLine(singular_findings(report.first_line), "pass" if state == "passes" else "fail", note=note)
        elif state == "kiro_working":
            status = StatusLine("Kiro is working…", "working", spinner=True)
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
        card_text=_card_text(state, report if current else None),
        status=status,
        checks=checks,
        findings=findings,
        other_findings=other,
        problems=problems,
        previous_label=previous_label,
        gate=print_gate(facts),
        approved=facts.approved,
        offer_check=offer_check(facts),
        maybe_earlier=facts.maybe_earlier and state in ("passes", "fails"),
        report_unreadable=unreadable,
        design_recent=facts.design_exists and age_design < PENDING_LIMIT_NS,
        report_recent=age_report < PENDING_LIMIT_NS,
        failed_in_a_row=facts.failed_in_a_row,
    )


# --- Approval counting ---------------------------------------------------------------------------------------------

_HEX_RUN = re.compile(r"[0-9a-f]{12}")


def count_approved(answers: object, sha256: str, version_number: int) -> bool:
    """Whether the current Version counts as approved (Requirement 10.6, A3).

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


# --- The next step line --------------------------------------------------------------------------------------------

CHAT_LINE = "Answer Kiro's questions in the chat panel"
PASTE_LINE = "Paste it into Kiro's chat (Ctrl+V), then answer Kiro's questions"
CHECK_NOW_LINE = "Click Check it now"


@dataclass(frozen=True)
class Situation:
    """What the next step table looks at. ``status`` is the open pack's status (Object_View only).

    Row 2 holds in the Objects_List while ``started`` is set and the highest OB number in ``packs/`` is at most
    ``started``, because a new pack always takes the next number.
    """

    view: Literal["objects", "object"] = "objects"
    welcome_unfinished: bool = False
    chat_available: bool = False
    pack_count: int = 0
    highest_pack_number: int = 0
    started: int | None = None
    old_version: bool = False
    status: PackStatus | None = None
    slicer_found: bool = False


def next_step(situation: Situation) -> str:
    """The line of the first matching row of the requirements' next step table. Always returns a line."""
    if situation.welcome_unfinished:
        return "Finish the welcome checklist"
    if situation.view == "objects":
        if situation.started is not None and situation.highest_pack_number <= situation.started:
            return CHAT_LINE if situation.chat_available else PASTE_LINE
        if situation.pack_count == 0:
            return "No objects yet: click Make something new"
        return "Open an object, or click Make something new"
    if situation.old_version:
        return "This is an old version: click Back to the current version"
    status = situation.status
    if status is None:
        return "Open an object, or click Make something new"
    state = status.card_state
    if state == "no_design":
        return "Answer Kiro's question in the chat"
    if state == "cant_be_read":
        if status.design_recent:
            return "Kiro is fixing the design: wait a moment"
        return "Click Ask for a change and ask Kiro to fix it"
    if state == "kiro_working":
        return "Kiro is working… wait for the check"
    if state == "not_checked" or status.maybe_earlier:
        return CHECK_NOW_LINE
    if state == "fails":
        count = status.failed_in_a_row
        if count is not None and count >= FAILED_IN_A_ROW_LIMIT:
            return "Kiro needs your decision: read its message in the chat"
        if status.report_recent:
            return "Kiro is fixing it: the next version appears here by itself"
        return "Click Ask for a change and tell Kiro what to fix"
    if not status.approved:
        return "Look at your part and approve it"
    if situation.slicer_found:
        return "Open it in your slicer to print"
    return "Download the STL and open it in your slicer to print"


# --- Notices -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class NoticeTexts:
    """``if_open`` shows when the pack is open; ``if_other`` names the object and goes with an Open button."""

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


def new_pack_notice(title: str) -> NoticeTexts:
    """The Notice for a new Pack: it names the object (Requirement 15.4)."""
    text = f"New object: {title}"
    return NoticeTexts(text, text)
