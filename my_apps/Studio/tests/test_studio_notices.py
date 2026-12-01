"""Property 33: the notice text follows the report transition."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st
from studio_report import ParsedFinding, ParsedReport, Unreadable, short_reason
from studio_status import new_pack_notice, notice_texts

RULE_NAMES = (
    "sound_mesh",
    "fits_bed",
    "flat_base",
    "overhang",
    "min_wall",
    "hole_edge",
    "no_collision",
    "joins",
    "strength",
    "build",
    "design",
    "export",
    "something_new",
)

titles = st.text(min_size=1, max_size=40).filter(lambda t: t.strip() != "")


def failing(rules: list[str]) -> ParsedReport:
    findings = tuple(ParsedFinding(rule, "a message") for rule in rules)
    return ParsedReport(f"FAILS: {len(findings)} findings", findings)


@given(titles, st.one_of(st.none(), st.integers(0, 20)))
def test_a_passing_report_gives_the_pass_notice(title: str, count: int | None) -> None:
    """**Validates: Requirements 15.1**"""
    texts = notice_texts(title, ParsedReport("PASSES EVERY CHECK", ()), count)
    assert texts is not None
    assert texts.if_open == "New version: passes every check"
    assert texts.if_other.startswith(title)


@given(titles, st.lists(st.sampled_from(RULE_NAMES), min_size=1, max_size=5), st.one_of(st.none(), st.integers(0, 20)))
def test_a_failing_report_names_the_first_findings_short_reason(
    title: str, rules: list[str], count: int | None
) -> None:
    """**Validates: Requirements 15.2, 15.3, 15.4**"""
    texts = notice_texts(title, failing(rules), count)
    assert texts is not None
    reason = short_reason(rules[0])
    if count is not None and count >= 8:
        assert texts.if_open == f"Kiro needs your decision: {reason}"
    else:
        assert texts.if_open == f"Kiro is fixing: {reason}"
    assert texts.if_other == f"{title}: {texts.if_open}"


def test_examples() -> None:
    wall = failing(["min_wall"])
    texts = notice_texts("Cup", wall, None)
    assert texts is not None and texts.if_open == "Kiro is fixing: wall too thin"
    texts = notice_texts("Cup", wall, 7)
    assert texts is not None and texts.if_open == "Kiro is fixing: wall too thin"
    texts = notice_texts("Cup", wall, 8)
    assert texts is not None and texts.if_open == "Kiro needs your decision: wall too thin"
    unknown = notice_texts("Cup", failing(["something_new"]), None)
    assert unknown is not None and unknown.if_open == "Kiro is fixing: a check failed"


def test_an_unreadable_report_gives_no_notice_and_a_new_pack_names_the_object() -> None:
    assert notice_texts("Cup", Unreadable("empty"), None) is None
    texts = new_pack_notice("Cup")
    assert "Cup" in texts.if_open and "Cup" in texts.if_other
