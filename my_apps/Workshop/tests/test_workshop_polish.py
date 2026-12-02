"""Wording fixes: "1 finding" (singular), "Checking…" for the Workshop's own check, and the Reprint dialog text."""

from __future__ import annotations

from conftest import SECOND_NS as SECOND
from workshop_messages import _more_line
from workshop_report import parse_report, singular_findings
from workshop_status import PackFacts, Situation, compute_status, next_step

DESIGN_AT = 1_000 * SECOND
NOW = DESIGN_AT + 5 * SECOND
FAILS_ONE = "FAILS: 1 findings\nmin_wall: too thin (measured 0.5 mm, required at least 0.8 mm)\n"
FAILS_TWO = "FAILS: 2 findings\nbuild: a\nbuild: b\n"


def _facts(report_text: str | None, *, checking: bool = False) -> PackFacts:
    return PackFacts(
        name="TL1_cup",
        now_ns=NOW,
        design_exists=True,
        design_loads=True,
        design_mtime_ns=DESIGN_AT,
        report=parse_report(report_text) if report_text is not None else None,
        report_mtime_ns=DESIGN_AT + SECOND if report_text is not None else None,
        checking=checking,
    )


def test_one_finding_is_singular_and_more_are_plural() -> None:
    assert singular_findings("FAILS: 1 findings") == "FAILS: 1 finding"
    assert singular_findings("FAILS: 2 findings") == "FAILS: 2 findings"
    assert singular_findings("FAILS: 11 findings") == "FAILS: 11 findings"
    assert singular_findings("FAILS: 21 findings") == "FAILS: 21 findings"


def test_the_status_line_says_1_finding() -> None:
    assert compute_status(_facts(FAILS_ONE)).status.line == "FAILS: 1 finding"
    assert compute_status(_facts(FAILS_TWO)).status.line == "FAILS: 2 findings"


def test_the_closing_line_of_a_long_report_is_singular_for_one() -> None:
    assert _more_line(1) == "and 1 more finding in report.txt"
    assert _more_line(2) == "and 2 more findings in report.txt"


def test_own_check_running_says_checking_not_kiro_is_working() -> None:
    status = compute_status(_facts(None, checking=True))
    assert status.status.line == "Checking…"
    assert status.card_text == "Checking…"
    line = next_step(Situation(view="object", status=status))
    assert line.startswith("Checking…") and "Kiro" not in line


def test_kiro_is_working_only_when_no_check_runs() -> None:
    status = compute_status(_facts(None, checking=False))
    assert status.status.line == "Kiro is working…"
    assert next_step(Situation(view="object", status=status)).startswith("Kiro is working…")
