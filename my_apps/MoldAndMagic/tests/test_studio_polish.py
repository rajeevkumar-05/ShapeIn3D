"""Wording fix: "1 finding" (singular) on the status line and in the history."""

from __future__ import annotations

from studio_report import parse_report, singular_findings
from studio_status import PackFacts, compute_status

SECOND = 1_000_000_000
DESIGN_AT = 1_000 * SECOND
NOW = DESIGN_AT + 5 * SECOND


def _facts(report_text: str) -> PackFacts:
    return PackFacts(
        name="OB1_cup",
        now_ns=NOW,
        design_exists=True,
        design_loads=True,
        design_mtime_ns=DESIGN_AT,
        report=parse_report(report_text),
        report_mtime_ns=DESIGN_AT + SECOND,
    )


def test_one_finding_is_singular_and_more_are_plural() -> None:
    assert singular_findings("FAILS: 1 findings") == "FAILS: 1 finding"
    assert singular_findings("FAILS: 2 findings") == "FAILS: 2 findings"
    assert singular_findings("FAILS: 11 findings") == "FAILS: 11 findings"


def test_the_status_line_says_1_finding() -> None:
    one = compute_status(_facts("FAILS: 1 findings\nmin_wall: wall too thin\n"))
    assert one.status.line == "FAILS: 1 finding"
    two = compute_status(_facts("FAILS: 2 findings\nbuild: a\nbuild: b\n"))
    assert two.status.line == "FAILS: 2 findings"
