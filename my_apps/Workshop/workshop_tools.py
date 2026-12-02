"""Make a tool: the check of the person's answers (Requirements 6.2 to 6.7) and the reading of a tool's name and Job_Type.

Pure: no file is read or written here. ``validate_tool`` returns the answers or raises
``ToolRefused`` with a Plain_Message that names the field and its range, so the caller creates nothing.
"""

from __future__ import annotations

import math
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any, Final

import workshop_settings
from workshop_packs import (
    Q_JOB_TYPE,
    STAGE,
    BoxPiece,
    CatalogueRef,
    CylinderPiece,
    ToolAnswers,
)

__all__ = [
    "DEFAULT_CLEARANCE",
    "JOB_TYPES",
    "SOMETHING_ELSE",
    "ToolRefused",
    "job_type_of",
    "validate_tool",
]

JOB_TYPES: Final[tuple[str, ...]] = (
    "drilling or marking guide",
    "holder for gluing, labelling, assembly or painting",
    "sorting or counting tray",
    "tool holder or rack",
    "something else",
)
SOMETHING_ELSE: Final = "something else"

NAME_MAX: Final = 80
TEXT_MAX: Final = 500
SIZE_MIN: Final = 0.1
SIZE_MAX: Final = 1000.0
COUNT_MIN: Final = 1
COUNT_MAX: Final = 500
CLEARANCE_MIN: Final = 0.0
CLEARANCE_MAX: Final = 5.0
DEFAULT_CLEARANCE: Final = 0.3

ANSWER_KEYS: Final = frozenset(
    {"name", "jobType", "description", "workpiece", "count", "reachable", "clearance", "printer", "material"}
)

MSG_NOT_ANSWERS = "Fill in the form to make a tool."
MSG_NAME = f"The name must be 1 to {NAME_MAX} characters, with no control characters."
MSG_JOB_TYPE = "Choose what kind of job the tool is for."
MSG_WORKPIECE = "Choose the workpiece: a box, a cylinder or a component from the list."
MSG_CATALOGUE = "Pick a component from the list of components."
MSG_COUNT = f"How many it holds at once must be from {COUNT_MIN} to {COUNT_MAX}."
MSG_REACHABLE = f"What must stay reachable must be at most {TEXT_MAX} characters."
MSG_DESCRIPTION_NEEDED = f"Describe the job in 1 to {TEXT_MAX} characters."
MSG_DESCRIPTION_LONG = f"The description must be at most {TEXT_MAX} characters."
MSG_CLEARANCE = f"The clearance must be from {CLEARANCE_MIN:.1f} to {CLEARANCE_MAX:.1f} mm."
MSG_PRINTER = "Choose one of your printers."
MSG_MATERIAL = "Choose one of your materials."


class ToolRefused(ValueError):
    """An answer is missing or outside its range. ``message`` is the Plain_Message; ``field`` is the answer's key."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


def _number(value: object) -> float | None:
    """A finite JSON number (not a bool), or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _size(label: str, value: object, field: str) -> float:
    number = _number(value)
    if number is None or not SIZE_MIN <= number <= SIZE_MAX:
        raise ToolRefused(field, f"{label} must be from {SIZE_MIN:g} to {SIZE_MAX:g} mm.")
    return number


def _has_control(text: str) -> bool:
    return any(unicodedata.category(char) == "Cc" for char in text)


def _workpiece(
    value: object, catalogue: Sequence[Mapping[str, Any]]
) -> tuple[BoxPiece | CylinderPiece, CatalogueRef | None]:
    if not isinstance(value, Mapping):
        raise ToolRefused("workpiece", MSG_WORKPIECE)
    shape = value.get("shape")
    if shape == "box":
        size = value.get("size")
        if not isinstance(size, list) or len(size) != 3:
            raise ToolRefused("workpiece", f"Length, width and height must each be from {SIZE_MIN:g} to {SIZE_MAX:g} mm.")
        length = _size("Length", size[0], "workpiece")
        width = _size("Width", size[1], "workpiece")
        height = _size("Height", size[2], "workpiece")
        return BoxPiece(length, width, height), None
    if shape == "cylinder":
        diameter = _size("Diameter", value.get("diameter"), "workpiece")
        height = _size("Height", value.get("height"), "workpiece")
        return CylinderPiece(diameter, height), None
    if shape == "catalogue":
        wanted = value.get("id")
        entry = next((e for e in catalogue if isinstance(wanted, str) and e.get("id") == wanted), None)
        if entry is None:
            raise ToolRefused("workpiece", MSG_CATALOGUE)
        sizes = entry["sizes"]
        piece: BoxPiece | CylinderPiece
        if entry["shape"] == "box":
            a, b, c = sizes["size"]
            piece = BoxPiece(float(a), float(b), float(c), entry["id"])
        else:
            piece = CylinderPiece(float(sizes["diameter"]), float(sizes["height"]), entry["id"])
        return piece, CatalogueRef(entry["id"], entry["label"], entry["source"])
    raise ToolRefused("workpiece", MSG_WORKPIECE)


def validate_tool(
    body: object,
    *,
    printers: Sequence[workshop_settings.Printer],
    materials: Sequence[workshop_settings.Material],
    catalogue: Sequence[Mapping[str, Any]],
) -> tuple[ToolAnswers, CatalogueRef | None]:
    """Check the Make a tool answers; return them as ``ToolAnswers`` (``pack`` empty) and the ``catalogue/`` entry used.

    Raises ``ToolRefused`` naming the first answer that is missing or out of range.
    """
    if not isinstance(body, Mapping) or not set(body) <= ANSWER_KEYS:
        raise ToolRefused("body", MSG_NOT_ANSWERS)

    name = body.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= NAME_MAX or _has_control(name.strip()):
        raise ToolRefused("name", MSG_NAME)

    job_type = body.get("jobType")
    if not isinstance(job_type, str) or job_type not in JOB_TYPES:
        raise ToolRefused("jobType", MSG_JOB_TYPE)

    description = ""
    if job_type == SOMETHING_ELSE:
        raw = body.get("description")
        if not isinstance(raw, str) or not raw.strip():
            raise ToolRefused("description", MSG_DESCRIPTION_NEEDED)
        if len(raw) > TEXT_MAX:
            raise ToolRefused("description", MSG_DESCRIPTION_LONG)
        description = raw

    piece, ref = _workpiece(body.get("workpiece"), catalogue)

    count = body.get("count")
    if isinstance(count, bool) or not isinstance(count, int) or not COUNT_MIN <= count <= COUNT_MAX:
        raise ToolRefused("count", MSG_COUNT)

    reachable = body.get("reachable", "")
    if not isinstance(reachable, str) or len(reachable) > TEXT_MAX:
        raise ToolRefused("reachable", MSG_REACHABLE)

    clearance = DEFAULT_CLEARANCE if "clearance" not in body else _number(body["clearance"])
    if clearance is None or not CLEARANCE_MIN <= clearance <= CLEARANCE_MAX:
        raise ToolRefused("clearance", MSG_CLEARANCE)

    printer = next((p for p in printers if p.id == body.get("printer")), None)
    if printer is None:
        raise ToolRefused("printer", MSG_PRINTER)
    material = next((m for m in materials if m.id == body.get("material")), None)
    if material is None:
        raise ToolRefused("material", MSG_MATERIAL)

    answers = ToolAnswers(
        name=name.strip(),
        job_type=job_type,
        workpiece=piece,
        count=count,
        reachable=reachable,
        clearance=clearance,
        printer=printer.name,
        material=material.name,
        description=description,
    )
    return answers, ref


def job_type_of(answers_json: object) -> str:
    """The Job_Type in a Tool_Pack's ``answers.json`` (the Workshop's own entry), else ``"—"`` (Requirement 6.1)."""
    entries = answers_json.get("answers") if isinstance(answers_json, Mapping) else None
    if isinstance(entries, list):
        for entry in entries:
            if isinstance(entry, Mapping) and entry.get("stage") == STAGE and entry.get("question") == Q_JOB_TYPE:
                answer = entry.get("answer")
                if isinstance(answer, str) and answer.strip():
                    return answer
    return "\u2014"
