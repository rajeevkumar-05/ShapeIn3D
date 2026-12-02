"""Property 7: The Job_Message holds each answer once and nothing else of the person's (key).

Validates: Requirements 7.1, 7.4, 7.5, 7.6, 7.7, 19.11
"""

from __future__ import annotations

import re
from decimal import Decimal

from conftest import beds, nozzles, tool_answers_values
from hypothesis import given, settings
from workshop_messages import Message, TooLong, job_message
from workshop_packs import BoxPiece, ToolAnswers

PACK = "TL3_drill_guide"
_BREAKS = re.compile(r"[\r\n\u2028\u2029\u0085]+")
_CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def tidy(text: str) -> str:
    """The person's text with each run of line breaks as one space, other control characters gone, ends trimmed."""
    return _CONTROLS.sub("", _BREAKS.sub(" ", text)).strip(" ")


def mm(value: float) -> str:
    """What the person typed: the number's shortest text, without a trailing ``.0``."""
    text = repr(value)
    return text.removesuffix(".0")


def expected(a: ToolAnswers, bed: tuple[float, float, float], nozzle: float) -> str:
    """The Job_Message written out in full, with each answer once in its slot (an independent copy of the layout)."""
    piece = a.workpiece
    if isinstance(piece, BoxPiece):
        size = f"box {mm(piece.length)} x {mm(piece.width)} x {mm(piece.height)} mm"
    else:
        size = f"cylinder, diameter {mm(piece.diameter)} mm, height {mm(piece.height)} mm"
    source = f"from catalogue/{piece.catalogue_id}.json" if piece.catalogue_id else "measured by the person"
    double = Decimal(mm(a.clearance)) * 2
    double_text = format(double.normalize(), "f")
    description = tidy(a.description)
    reachable = tidy(a.reachable) or "nothing in particular"
    folder = f"my_apps/BenchKeeper/tools/{PACK}"
    return (
        f"/design-interview Design a workshop tool in the folder {folder}/ and use that folder in place of "
        f"packs/OB<n>_<name>/. Tool: {tidy(a.name)}. Job: {a.job_type}. "
        + (f"Description: {description}. " if description else "")
        + f"Workpiece: {size}, {source}. It holds {a.count} at once. Must stay reachable: {reachable}. "
        f"Clearance: {mm(a.clearance)} mm on every side, so make every opening that takes the workpiece "
        f"{double_text} mm larger than the workpiece in each direction across the opening. "
        "Keep the workpiece in the design as a component. "
        f"Printer: bed {mm(bed[0])} x {mm(bed[1])} x {mm(bed[2])} mm, nozzle {mm(nozzle)} mm. "
        f"Material: {tidy(a.material)}. "
        f"When the design is written, run python -m shapein3d.parts check {folder}."
    )


@settings(max_examples=100, deadline=None)
@given(answers=tool_answers_values(PACK), bed=beds, nozzle=nozzles)
def test_job_message_holds_each_answer_once_and_nothing_else(
    answers: ToolAnswers, bed: tuple[float, float, float], nozzle: float
) -> None:
    result = job_message(answers, bed, nozzle)
    wanted = expected(answers, bed, nozzle)
    if len(wanted) > 2000:
        assert isinstance(result, TooLong)
        return
    assert isinstance(result, Message)
    text = result.text
    assert text == wanted
    assert text.startswith("/design-interview ")
    assert len(text.splitlines()) == 1 and "\n" not in text and "\r" not in text
    assert f"my_apps/BenchKeeper/tools/{PACK}/" in text
    assert "in place of packs/OB<n>_<name>/" in text
    assert "Keep the workpiece in the design as a component." in text
    assert text.endswith(f"run python -m shapein3d.parts check my_apps/BenchKeeper/tools/{PACK}.")
    assert f"{mm(answers.clearance)} mm on every side" in text
    assert f"{format((Decimal(mm(answers.clearance)) * 2).normalize(), 'f')} mm larger than the workpiece" in text
