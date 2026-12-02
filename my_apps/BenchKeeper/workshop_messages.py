"""The messages BenchKeeper prepares for Kiro: the Job_Message, the part message, Fix with Kiro and the typed message.

Pure: no file, no clock, no network. Every function returns a ``Message`` or a ``TooLong`` naming the field to
shorten (``Empty`` for a typed message with no text). A message never holds a Photo, a quantity in stock, a cost, a
price or a Print_Log value: those values are not parameters of any function here (Requirements 8.7, 17.3).

Person text is cleaned with ``one_line`` (Requirement 7.7). Lengths are counted in characters, after cleaning.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

from workshop_packs import BoxPiece, CylinderPiece, ToolAnswers
from workshop_paths import pack_kind

__all__ = [
    "MAX_MESSAGE",
    "Empty",
    "Message",
    "TooLong",
    "fix_message",
    "format_mm",
    "job_message",
    "one_line",
    "part_message",
    "typed_message",
]

#: A prepared message has at most this many characters (Requirements 7.8, 10.6).
MAX_MESSAGE: Final = 2000

FIELD_REACHABLE: Final = "what must stay reachable"
FIELD_DESCRIPTION: Final = "the description"
FIELD_PART_NAME: Final = "the part's name"
FIELD_MACHINE: Final = "the machine"
FIELD_TYPED: Final = "your message"

_LINE_BREAKS = frozenset("\r\n\u2028\u2029\u0085")
_THOUSANDTH = Decimal("0.001")


@dataclass(frozen=True)
class Message:
    """A prepared message of at most ``MAX_MESSAGE`` characters."""

    text: str


@dataclass(frozen=True)
class TooLong:
    """The message would have ``length`` characters; ``field`` is what the person should shorten."""

    length: int
    field: str

    @property
    def message(self) -> str:
        """The Plain_Message for the person."""
        return f"This is {self.length} characters long and the limit is {MAX_MESSAGE:,}. Please shorten {self.field}."


@dataclass(frozen=True)
class Empty:
    """A typed message with nothing in it."""

    field: str = FIELD_TYPED

    @property
    def message(self) -> str:
        return "Type a message first."


# --- Cleaning and numbers ------------------------------------------------------------------------------------------------


def one_line(text: str) -> str:
    """Each run of line breaks becomes one space, other control characters go, surrounding spaces are trimmed."""
    out: list[str] = []
    in_break = False
    for char in text:
        if char in _LINE_BREAKS:
            if not in_break:
                out.append(" ")
            in_break = True
            continue
        in_break = False
        if unicodedata.category(char) == "Cc":
            continue
        out.append(char)
    return "".join(out).strip(" ")


def _decimal(value: float | str | Decimal) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, str):
        return Decimal(value.strip())
    if isinstance(value, int):
        return Decimal(value)
    return Decimal(repr(float(value)))  # the shortest text that reads back as the same number: what was typed


def format_mm(value: float | str | Decimal) -> str:
    """At most 3 decimals, trailing zeros removed: 0.3 gives ``0.3``, 120.0 gives ``120``."""
    number = _decimal(value).quantize(_THOUSANDTH, rounding=ROUND_HALF_UP)
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def doubled_mm(value: float | str | Decimal) -> str:
    """Twice the value, computed with ``Decimal`` from the typed text: 0.3 gives ``0.6``."""
    return format_mm(_decimal(value) * 2)


def _printer_text(bed: Sequence[float], nozzle: float) -> str:
    sides = " x ".join(format_mm(side) for side in bed)
    return f"bed {sides} mm, nozzle {format_mm(nozzle)} mm"


def _checked(text: str, fields: Sequence[tuple[str, str]]) -> Message | TooLong:
    """``Message(text)`` when it fits, else ``TooLong`` naming the longest of the person ``fields`` (name, text)."""
    if len(text) <= MAX_MESSAGE:
        return Message(text)
    longest = max(fields, key=lambda item: len(item[1]))[0]
    return TooLong(len(text), longest)


# --- The Job_Message ------------------------------------------------------------------------------------------------------


def _workpiece_text(piece: BoxPiece | CylinderPiece) -> tuple[str, str]:
    """The Workpiece's size and its source (the person's measurement or the named ``catalogue/`` entry)."""
    if isinstance(piece, BoxPiece):
        size = f"box {format_mm(piece.length)} x {format_mm(piece.width)} x {format_mm(piece.height)} mm"
    else:
        size = f"cylinder, diameter {format_mm(piece.diameter)} mm, height {format_mm(piece.height)} mm"
    source = f"from catalogue/{piece.catalogue_id}.json" if piece.catalogue_id is not None else "measured by the person"
    return size, source


NOTHING_REACHABLE = "nothing in particular"


def job_message(answers: ToolAnswers, bed: Sequence[float], nozzle: float) -> Message | TooLong:
    """The Job_Message for a Tool_Pack (Requirements 7.1, 7.4 to 7.7): ``/design-interview `` and one paragraph.

    ``answers.pack`` names the Tool_Pack folder; ``bed`` and ``nozzle`` are the chosen Workshop_Printer's. The Workpiece
    is kept as a component, and every opening that takes it is made twice the Clearance larger in each direction.
    """
    folder = f"my_apps/BenchKeeper/tools/{answers.pack}"
    name = one_line(answers.name)
    job = one_line(answers.job_type)
    description = one_line(answers.description)
    reachable = one_line(answers.reachable) or NOTHING_REACHABLE
    material = one_line(answers.material)
    size, source = _workpiece_text(answers.workpiece)
    clearance = format_mm(answers.clearance)
    description_part = f"Description: {description}. " if description else ""
    text = (
        f"/design-interview Design a workshop tool in the folder {folder}/ and use that folder in place of "
        f"packs/OB<n>_<name>/. Tool: {name}. Job: {job}. {description_part}"
        f"Workpiece: {size}, {source}. It holds {answers.count} at once. "
        f"Must stay reachable: {reachable}. "
        f"Clearance: {clearance} mm on every side, so make every opening that takes the workpiece "
        f"{doubled_mm(answers.clearance)} mm larger than the workpiece in each direction across the opening. "
        f"Keep the workpiece in the design as a component. "
        f"Printer: {_printer_text(bed, nozzle)}. Material: {material}. "
        f"When the design is written, run python -m shapein3d.parts check {folder}."
    )
    return _checked(text, [(FIELD_REACHABLE, reachable), (FIELD_DESCRIPTION, description)])


# --- The part message -----------------------------------------------------------------------------------------------------


def part_message(
    pack: str, name: str, machine: str, bed: Sequence[float], nozzle: float, material: str
) -> Message | TooLong:
    """The message that asks Kiro to design a replacement spare part (Requirement 8.5).

    It holds the part's name and machine, the Workshop_Printer's bed and nozzle and the Material, and no value from
    the Parts_Shelf (stock, keep-on-hand, cost, Photo) or the Print_Log (Requirement 8.7).
    """
    folder = f"my_apps/BenchKeeper/parts/{pack}"
    clean_name, clean_machine = one_line(name), one_line(machine)
    used_on = f", used on {clean_machine}" if clean_machine else ""
    text = (
        f"/design-interview Design a replacement spare part in the folder {folder}/ and use that folder in place of "
        f"packs/OB<n>_<name>/. Part: {clean_name}{used_on}. "
        f"Ask me for the measurements of the old part; do not guess any size. "
        f"Printer: {_printer_text(bed, nozzle)}. Material: {one_line(material)}. "
        f"When the design is written, run python -m shapein3d.parts check {folder}."
    )
    return _checked(text, [(FIELD_PART_NAME, clean_name), (FIELD_MACHINE, clean_machine)])


# --- Fix with Kiro ----------------------------------------------------------------------------------------------------------


def _more_line(left_out: int) -> str:
    return f"and {left_out} more {'finding' if left_out == 1 else 'findings'} in report.txt"


def fix_message(pack: str, finding_lines: Sequence[str]) -> Message:
    """Fix with Kiro (Requirement 10.3, N8): the header, then each finding line of the Report on its own line.

    Whole lines are kept in order while the message, with its closing line, stays within ``MAX_MESSAGE`` characters;
    when some are left out the closing line is ``and <n> more findings in report.txt``. It is never ``TooLong``.
    """
    kind = pack_kind(pack)
    if kind is None:
        raise ValueError("not a Pack name")
    folder = f"my_apps/BenchKeeper/{'tools' if kind == 'tool' else 'parts'}/{pack}/"
    header = f"In {folder}: fix every finding of the last check."
    lines = [one_line(line) for line in finding_lines]
    total = len(lines)
    used, kept = len(header), 0
    for line in lines:
        left_after = total - kept - 1
        closing = 0 if left_after == 0 else 1 + len(_more_line(left_after))
        if used + 1 + len(line) + closing > MAX_MESSAGE:
            break
        used += 1 + len(line)
        kept += 1
    parts = [header, *lines[:kept]]
    if kept < total:
        parts.append(_more_line(total - kept))
    return Message("\n".join(parts))


# --- The typed message ---------------------------------------------------------------------------------------------------------


def typed_message(text: str) -> Message | TooLong | Empty:
    """What the person typed, trimmed: 1 to ``MAX_MESSAGE`` characters."""
    trimmed = text.strip()
    if not trimmed:
        return Empty()
    if len(trimmed) > MAX_MESSAGE:
        return TooLong(len(trimmed), FIELD_TYPED)
    return Message(trimmed)
