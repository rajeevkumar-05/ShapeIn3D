"""Property 8: A message over 2,000 characters is never sent or copied.

Validates: Requirements 7.8, 10.3, 10.6, 19.17
"""

from __future__ import annotations

from dataclasses import replace

from conftest import beds, nozzles, tool_answers_values
from hypothesis import given, settings
from hypothesis import strategies as st
from workshop_messages import (
    Empty,
    Message,
    TooLong,
    fix_message,
    job_message,
    one_line,
    part_message,
    typed_message,
)
from workshop_packs import ToolAnswers

LIMIT = 2000
long_text = st.text(alphabet=st.characters(blacklist_categories=("Cs", "Cc")), min_size=0, max_size=1600)
finding_text = (
    st.text(alphabet=st.characters(blacklist_categories=("Cs", "Cc")), min_size=1, max_size=400)
    .map(str.strip)
    .filter(lambda text: bool(text) and not text.startswith("and "))
)
pack_names = st.sampled_from(["TL1_a", "TL23_drill_guide", "PT4_pump_seal", "PT120_" + "x" * 60])


@settings(max_examples=100, deadline=None)
@given(
    base=tool_answers_values(),
    reachable=long_text,
    description=long_text,
    bed=beds,
    nozzle=nozzles,
)
def test_job_message_is_returned_exactly_when_it_fits(
    base: ToolAnswers, reachable: str, description: str, bed: tuple[float, float, float], nozzle: float
) -> None:
    answers = replace(base, reachable=reachable, description=description)
    result = job_message(answers, bed, nozzle)
    if isinstance(result, Message):
        assert len(result.text) <= LIMIT
        return
    assert isinstance(result, TooLong)
    assert result.length > LIMIT
    longest = (
        "what must stay reachable"
        if len(one_line(reachable)) >= len(one_line(description))
        else "the description"
    )
    # Equal lengths may name either; otherwise the longer one is named.
    if len(one_line(reachable)) != len(one_line(description)):
        assert result.field == longest
    else:
        assert result.field in ("what must stay reachable", "the description")
    assert result.field in result.message and "2,000" in result.message


@settings(max_examples=100, deadline=None)
@given(name=long_text, machine=long_text, bed=beds, nozzle=nozzles, material=st.text(max_size=40))
def test_part_message_is_returned_exactly_when_it_fits(
    name: str, machine: str, bed: tuple[float, float, float], nozzle: float, material: str
) -> None:
    result = part_message("PT2_pump_seal", name, machine, bed, nozzle, material)
    if isinstance(result, Message):
        assert len(result.text) <= LIMIT
    else:
        assert isinstance(result, TooLong) and result.length > LIMIT
        assert result.field in ("the part's name", "the machine")


@settings(max_examples=100, deadline=None)
@given(text=st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=2600))
def test_typed_message_is_one_to_2000_characters_after_trimming(text: str) -> None:
    result = typed_message(text)
    trimmed = text.strip()
    if not trimmed:
        assert isinstance(result, Empty)
    elif len(trimmed) <= LIMIT:
        assert result == Message(trimmed)
    else:
        assert isinstance(result, TooLong) and result.length == len(trimmed)


@settings(max_examples=100, deadline=None)
@given(pack=pack_names, lines=st.lists(finding_text, max_size=40))
def test_fix_message_keeps_whole_finding_lines_while_they_fit(pack: str, lines: list[str]) -> None:
    folder = "tools" if pack.startswith("TL") else "parts"
    header = f"In my_apps/BenchKeeper/{folder}/{pack}/: fix every finding of the last check."
    result = fix_message(pack, lines)
    assert isinstance(result, Message)
    parts = result.text.split("\n")
    assert len(result.text) <= LIMIT
    assert parts[0] == header
    total = len(lines)
    kept = len(parts) - 1
    if kept and parts[-1].startswith("and ") and parts[-1].endswith(" more findings in report.txt"):
        kept -= 1
    shown = parts[1 : 1 + kept]
    assert shown == [one_line(line) for line in lines[:kept]]
    if kept == total:
        assert len(parts) == 1 + total
        return
    left_out = total - kept
    assert parts[-1] == f"and {left_out} more findings in report.txt"
    # One more whole line would not have fitted together with its own closing line.
    bigger = "\n".join([header, *(one_line(line) for line in lines[: kept + 1])])
    if kept + 1 < total:
        bigger += f"\nand {total - kept - 1} more findings in report.txt"
    assert len(bigger) > LIMIT
