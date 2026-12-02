"""Tests of ``studio_report``: parsing, the 9 marks, applicability and the status-line findings.

Properties 9 to 13 of the design. The oracle for the round trip is the ``report.txt`` that the public check command
writes (``python -m shapein3d.parts check <copy>``), not a private SDK name.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from studio_report import (
    BUILD_DASH_REASON,
    WORDING,
    DesignFacts,
    Mark,
    ParsedFinding,
    ParsedReport,
    Unreadable,
    build_marks,
    facts_from_design,
    non_panel_findings,
    parse_report,
    plain_values,
    printer_note,
    rule_applies,
    rule_names,
    status_findings,
)

from shapein3d.parts import RULES


# --- Strategies ------------------------------------------------------------------------------------------------

UNITS = ["mm", "mm2", "MPa", "piece", "pieces", "hole", "holes"]
RULE_IDS = st.one_of(st.sampled_from(rule_names() + ("build", "design", "export")), st.from_regex(r"[a-z][a-z0-9_]{0,12}", fullmatch=True))
NUMBERS = st.one_of(
    st.integers(-1000, 100000).map(str),
    st.decimals(min_value=-1000, max_value=100000, places=3, allow_nan=False, allow_infinity=False).map(lambda d: format(d, "f")),
)
QUANTITIES = st.tuples(NUMBERS, st.one_of(st.none(), st.sampled_from(UNITS))).map(lambda t: t[0] if t[1] is None else f"{t[0]} {t[1]}")
MESSAGES = st.text(st.characters(blacklist_categories=("Cc", "Cs", "Zl", "Zp"), blacklist_characters="\n\r"), max_size=60).map(
    lambda s: " ".join(s.split())
)


@st.composite
def findings(draw: st.DrawFn) -> ParsedFinding:
    rule = draw(RULE_IDS)
    message = draw(MESSAGES)
    measured = draw(st.one_of(st.none(), QUANTITIES))
    required = draw(st.one_of(st.none(), QUANTITIES))
    bound = draw(st.sampled_from(["at least", "at most", None])) if required is not None else None
    return ParsedFinding(rule, message, measured, required, bound)  # type: ignore[arg-type]


def report_text(items: list[ParsedFinding]) -> str:
    first = f"FAILS: {len(items)} findings" if items else "PASSES EVERY CHECK"
    return "\n".join([first, *(f.line() for f in items)]) + "\n"


FACTS = st.builds(DesignFacts, st.booleans(), st.booleans(), st.booleans(), st.booleans(), st.booleans())
REPORTS = st.lists(findings(), max_size=6).map(lambda items: parse_report(report_text(items)))

# --- Property 9: a report the check command writes round-trips ---------------------------------------------------


def _run_check(folder: Path) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "shapein3d.parts", "check", str(folder)],
        capture_output=True,
        text=True,
        timeout=900,
        stdin=subprocess.DEVNULL,
        cwd=folder.parent,
    )
    assert result.returncode in (0, 1), result.stderr
    return (folder / "report.txt").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def real_reports(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    """``report.txt`` of the public check command on temporary copies of a pack: one that passes, one that fails."""
    base = tmp_path_factory.mktemp("packs")
    reports: dict[str, str] = {}
    # Tiny designs keep the real check fast (the full OB1 design takes a minute or more to check).
    block = {"block": "box", "size": [20, 20, 5], "at": [0, 0, 0]}
    design = {"name": "tiny", "printer": {"bed": [220, 220, 250], "nozzle": 0.4}, "parts": [{"name": "body", "features": [block]}]}
    passing = base / "OB1_passing"
    passing.mkdir()
    (passing / "design.json").write_text(json.dumps(design), encoding="utf-8")
    reports["passes"] = _run_check(passing)
    failing = base / "OB1_failing"
    failing.mkdir()
    design["printer"] = {"bed": [10, 10, 10], "nozzle": 1.5}
    (failing / "design.json").write_text(json.dumps(design), encoding="utf-8")
    reports["fails"] = _run_check(failing)
    return reports


def test_real_passing_report_parses_as_a_pass(real_reports: dict[str, str]) -> None:
    parsed = parse_report(real_reports["passes"])
    assert isinstance(parsed, ParsedReport)
    assert parsed.first_line == "PASSES EVERY CHECK"
    assert parsed.findings == ()


def test_real_failing_report_round_trips(real_reports: dict[str, str]) -> None:
    """**Property 9** **Validates: Requirements 5.1**"""
    text = real_reports["fails"]
    lines = text.splitlines()
    parsed = parse_report(text)
    assert isinstance(parsed, ParsedReport)
    assert re.fullmatch(r"FAILS: [1-9][0-9]* findings", lines[0])
    assert parsed.first_line == lines[0]
    assert len(parsed.findings) == len(lines) - 1
    assert {f.rule for f in parsed.findings} >= {"fits_bed"}
    assert parsed.lines() == lines
    for finding, line in zip(parsed.findings, lines[1:], strict=True):
        assert line.startswith(f"{finding.rule}: {finding.message}")
        assert finding.line() == line
    with_values = [f for f in parsed.findings if f.measured is not None]
    assert with_values, "the failing copy should have findings with measured values"
    assert all(f.required is not None for f in with_values)


@given(st.lists(findings(), max_size=8))
def test_rendered_findings_round_trip(items: list[ParsedFinding]) -> None:
    """**Property 9** (on the report format) **Validates: Requirements 5.1**"""
    text = report_text(items)
    parsed = parse_report(text)
    assert isinstance(parsed, ParsedReport)
    assert parsed.lines() == text.splitlines()
    assert [(f.rule, f.measured, f.required, f.bound) for f in parsed.findings] == [
        (f.rule, f.measured, f.required, f.bound) for f in items
    ]
    assert [f.message for f in parsed.findings] == [f.message for f in items]


# --- Property 10: a non-conforming report is Unreadable ------------------------------------------------------------


@given(st.text(max_size=300))
def test_parse_never_raises_and_never_passes_wrongly(text: str) -> None:
    """**Property 10** **Validates: Requirements 5.9**"""
    parsed = parse_report(text)
    lines = text.split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    first = lines[0].removesuffix("\r") if lines else ""
    if isinstance(parsed, ParsedReport) and parsed.passes:
        assert first == "PASSES EVERY CHECK" and len(lines) == 1
    if not (first == "PASSES EVERY CHECK" and len(lines) == 1):
        found = re.fullmatch(r"FAILS: ([1-9][0-9]*) findings", first)
        if found is None or len(lines) - 1 != int(found.group(1)):
            assert isinstance(parsed, Unreadable)


@given(
    st.sampled_from(
        ["", "passes every check", "PASSES EVERY CHECK extra", "FAILS: 0 findings", "FAILS: 01 findings", "FAILS: 1 finding", "\ufeffPASSES EVERY CHECK"]
    ),
    st.lists(MESSAGES, max_size=3),
)
def test_bad_first_lines_are_unreadable(first: str, rest: list[str]) -> None:
    """**Property 10** **Validates: Requirements 5.9**"""
    assert isinstance(parse_report("\n".join([first, *rest])), Unreadable)


def test_count_mismatch_and_extra_lines_are_unreadable() -> None:
    assert isinstance(parse_report("FAILS: 2 findings\nbuild: x"), Unreadable)
    assert isinstance(parse_report("FAILS: 1 findings\nbuild: x\nbuild: y"), Unreadable)
    assert isinstance(parse_report("PASSES EVERY CHECK\nbuild: x"), Unreadable)
    assert isinstance(parse_report("FAILS: 1 findings\nnot a finding line"), Unreadable)
    assert isinstance(parse_report(b"\xff\xfe"), Unreadable)
    assert isinstance(parse_report(""), Unreadable)


def test_values_group_in_plain_words() -> None:
    parsed = parse_report(
        "FAILS: 3 findings\n"
        'min_wall: the wall of part "cup" is thin (measured 0.5 mm, required at least 0.8 mm)\n'
        "fits_bed: part is long (measured 120 mm, required at most 100 mm)\n"
        "hole_edge: too close (required 0.05 mm)"
    )
    assert isinstance(parsed, ParsedReport)
    wall, bed, hole = parsed.findings
    assert wall.message == 'the wall of part "cup" is thin'
    assert plain_values(wall) == "0.5 mm; needs at least 0.8 mm"
    assert plain_values(bed) == "120 mm; needs at most 100 mm"
    assert plain_values(hole) == "needs 0.05 mm"
    assert wall.measured_value == 0.5 and wall.required_value == 0.8 and wall.unit == "mm"


# --- Property 11: one mark per rule by the precedence --------------------------------------------------------------


@given(REPORTS, FACTS)
def test_every_rule_gets_exactly_one_mark_by_precedence(parsed: ParsedReport | Unreadable, facts: DesignFacts) -> None:
    """**Property 11** **Validates: Requirements 6.1, 6.3, 6.4, 6.8**"""
    assert isinstance(parsed, ParsedReport)
    marks = build_marks(parsed, facts)
    assert [m.rule for m in marks] == [info.name for info in RULES]
    has_build = any(f.rule == "build" for f in parsed.findings)
    for mark in marks:
        own = [f for f in parsed.findings if f.rule == mark.rule]
        if own:
            assert mark.state == "cross"
            assert mark.details == tuple(f.text for f in own)
            assert mark.reason.startswith(plain_values(own[0]))
            assert mark.reason.endswith(f" and {len(own) - 1} more") == (len(own) > 1)
        elif has_build or not rule_applies(mark.rule, facts):
            assert mark.state == "dash"
            assert mark.details == ()
        else:
            assert mark.state == "tick"
        assert not mark.greyed


def test_build_finding_gives_dash_reason() -> None:
    parsed = parse_report("FAILS: 1 findings\nbuild: a part could not be built")
    assert isinstance(parsed, ParsedReport)
    marks = {m.rule: m for m in build_marks(parsed, DesignFacts(True, True, True, True, True))}
    assert marks["sound_mesh"].state == "dash" and marks["sound_mesh"].reason == BUILD_DASH_REASON


def test_passing_report_all_ticks_and_pending_is_greyed() -> None:
    parsed = parse_report("PASSES EVERY CHECK")
    assert isinstance(parsed, ParsedReport)
    marks = build_marks(parsed, DesignFacts(True, True, True, True, True), pending=True)
    assert all(m.state == "tick" and m.greyed for m in marks)


def test_no_report_is_never_a_tick() -> None:
    assert all(m.state == "dash" for m in build_marks(None, DesignFacts()))


def test_more_than_one_finding_says_and_n_more() -> None:
    parsed = parse_report(
        "FAILS: 2 findings\nmin_wall: a (measured 0.5 mm, required at least 0.8 mm)\nmin_wall: b (measured 0.6 mm, required at least 0.8 mm)"
    )
    assert isinstance(parsed, ParsedReport)
    wall = next(m for m in build_marks(parsed, DesignFacts()) if m.rule == "min_wall")
    assert wall.reason == "0.5 mm; needs at least 0.8 mm and 1 more"
    assert len(wall.details) == 2


# --- Property 12: applicability ------------------------------------------------------------------------------------


@given(FACTS)
def test_applicability_matches_the_wording_table(facts: DesignFacts) -> None:
    """**Property 12** **Validates: Requirements 6.5**"""
    expected = {
        "fits_bed": facts.has_printer,
        "hole_edge": facts.has_hole_or_slot,
        "no_collision": facts.has_component,
        "joins": facts.has_join,
        "strength": facts.has_arm,
    }
    ok = parse_report("PASSES EVERY CHECK")
    assert isinstance(ok, ParsedReport)
    for mark in build_marks(ok, facts):
        applies = expected.get(mark.rule, True)
        assert rule_applies(mark.rule, facts) == applies
        assert (mark.state == "tick") == applies
        if not applies:
            assert mark.state == "dash" and mark.reason == WORDING[mark.rule].dash_reason != ""


def test_facts_from_design() -> None:
    design = {
        "printer": {"bed": [1, 2, 3]},
        "components": [{"name": "c"}],
        "joins": [{"parts": ["a", "b"]}],
        "parts": [{"name": "a", "features": [{"block": "hole"}, {"block": "arm"}]}],
    }
    assert facts_from_design(design) == DesignFacts(True, True, True, True, True)
    assert facts_from_design({"parts": [{"features": [{"block": "box"}]}]}) == DesignFacts()
    assert facts_from_design([1, 2]) == DesignFacts()


# --- Property 13: findings outside the panel ------------------------------------------------------------------------


@given(REPORTS, FACTS)
def test_non_panel_findings_only_under_the_status_line(parsed: ParsedReport | Unreadable, facts: DesignFacts) -> None:
    """**Property 13** **Validates: Requirements 6.10**"""
    assert isinstance(parsed, ParsedReport)
    marks = build_marks(parsed, facts)
    panel_rules = set(rule_names()) - {"build", "design", "export"}
    outside = non_panel_findings(parsed)
    assert all(f.rule not in panel_rules for f in outside)
    for mark in marks:
        # Texts can coincide between rules (for example two empty messages), so compare by rule, not by text.
        own = tuple(f.text for f in parsed.findings if f.rule == mark.rule)
        assert mark.details == own
    status = status_findings(parsed)
    assert len(status) == len(parsed.findings)
    assert [s.text for s in status] == [f.text for f in parsed.findings]
    assert all(not s.text.startswith(f"{s.rule}: ") or f.message.startswith(f"{s.rule}: ") for s, f in zip(status, parsed.findings, strict=True))
    assert {s.rule for s in status if not s.in_panel} == {f.rule for f in outside}


# --- Notes and wording -----------------------------------------------------------------------------------------


def test_every_rule_has_wording() -> None:
    assert set(rule_names()) <= set(WORDING)


def test_printer_note() -> None:
    saved = {"maker": "Prusa", "model": "MK4S", "bed": [250, 210, 220], "nozzle": 0.4}
    note = printer_note({"bed": [220, 220, 250], "nozzle": 0.4}, saved)
    assert note == (
        "Checked for a 220 x 220 x 250 mm bed and a 0.4 mm nozzle, not your saved printer (Prusa MK4S). "
        "Ask Kiro to check it for your printer."
    )
    assert printer_note({"bed": [250, 210, 220], "nozzle": 0.4}, saved) is None
    assert printer_note(None, saved) is None
    assert printer_note({"bed": [1, 2, 3]}, None) is None
    parsed = parse_report("PASSES EVERY CHECK")
    assert isinstance(parsed, ParsedReport)
    marks: tuple[Mark, ...] = build_marks(parsed, DesignFacts(has_printer=True), printer_note=note)
    assert [m.rule for m in marks if m.note] == ["fits_bed"]
