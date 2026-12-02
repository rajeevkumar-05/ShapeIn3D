"""New Packs: the next free folder, the first ``answers.json`` and ``notes.md`` of a Tool_Pack and a Part_Pack, the
answers read back, and "Save as a spare part" (D8).

Standard library only. Files are written through ``workshop_files``. A Tool_Pack has no Safety_Critical field anywhere
(Requirement 6.10, D5); the safety flag lives in the Shelf_Entry of a Part_Pack (``workshop_shelf``, task 10).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

from workshop_files import (
    DESIGN_READ_BYTES,
    MAX_TEXT_BYTES,
    atomic_write,
    detect_newline,
    get_logger,
    read_bounded,
)
from workshop_paths import (
    PackKind,
    WorkshopPaths,
    example_dir,
    next_pack_name,
    pack_dir,
    pack_kind,
)

__all__ = [
    "TEST_PIECE_TIP",
    "BoxPiece",
    "CatalogueRef",
    "CylinderPiece",
    "PackError",
    "ToolAnswers",
    "claim_pack_folder",
    "copied_from_example_line",
    "copy_example_to_pack",
    "copy_tool_to_part",
    "new_part_pack",
    "new_tool_pack",
    "next_pack_name",
    "part_answers",
    "remove_new_pack",
    "tool_answers",
]

#: Shown in every Tool_Pack view, whatever its state (Requirement 6.9, D15).
TEST_PIECE_TIP = (
    "Print one test piece first: the clearance is built in as sizes, so check the fit before printing the full tool."
)

STAGE = "workshop"
SOURCE_PREFIX = "the person, ShapeIn3D Workshop"

Q_NAME = "What is the tool called?"
Q_JOB_TYPE = "What kind of job is the tool for?"
Q_JOB = "What is the job?"
Q_WORKPIECE = "What does the tool hold or guide, and how big is it?"
Q_COUNT = "How many does it hold at once?"
Q_REACHABLE = "What must stay reachable?"
Q_CLEARANCE = "How much clearance around it?"
Q_PRINTER = "Which printer?"
Q_MATERIAL = "Which material?"
Q_PART_NAME = "What is the spare part called?"
Q_MACHINE = "Which machine or place is it used on?"

MSG_NO_TOOL = "This tool can't be found."
MSG_FILE_MISSING = "This tool can't be copied yet: one of its files is missing or can't be read."
MSG_NO_FOLDER = "ShapeIn3D Workshop could not make the new folder. Nothing was changed."
MSG_NO_EXAMPLE = "That example can't be found."
MSG_EXAMPLE_FILE_MISSING = "This example can't be copied: one of its files is missing or can't be read."

#: How many numbers are tried when another click takes the same folder name.
CLAIM_ATTEMPTS = 1000


class PackError(Exception):
    """A Plain_Message for the person: nothing was changed."""


# --- The answers of a Tool_Pack ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class BoxPiece:
    """A box-shaped Workpiece: length, width, height in mm; ``catalogue_id`` when picked from ``catalogue/``."""

    length: float
    width: float
    height: float
    catalogue_id: str | None = None


@dataclass(frozen=True)
class CylinderPiece:
    """A cylinder-shaped Workpiece: diameter and height in mm; ``catalogue_id`` when picked from ``catalogue/``."""

    diameter: float
    height: float
    catalogue_id: str | None = None


@dataclass(frozen=True)
class ToolAnswers:
    """What the person said when making a tool (Requirement 6.8). ``pack`` is empty until the folder exists."""

    name: str
    job_type: str
    workpiece: BoxPiece | CylinderPiece
    count: int
    reachable: str
    clearance: float
    printer: str
    material: str
    description: str = ""
    pack: str = ""


@dataclass(frozen=True)
class CatalogueRef:
    """The ``catalogue/`` entry a Workpiece was taken from, for the line in ``notes.md``."""

    id: str
    label: str
    source: str


def _source(today: date) -> str:
    return f"{SOURCE_PREFIX}, {today.isoformat()}"


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _json_bytes(document: object) -> bytes:
    return (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _workpiece_json(piece: BoxPiece | CylinderPiece) -> dict[str, object]:
    if isinstance(piece, BoxPiece):
        value: dict[str, object] = {"shape": "box", "size": [piece.length, piece.width, piece.height]}
    else:
        value = {"shape": "cylinder", "diameter": piece.diameter, "height": piece.height}
    if piece.catalogue_id is not None:
        value["catalogue"] = piece.catalogue_id
    return value


def tool_answers_json(answers: ToolAnswers, today: date) -> bytes:
    """The first ``answers.json`` of a Tool_Pack: one entry per answer, stage ``workshop`` (Requirement 6.8)."""
    person = _source(today)
    workpiece_source = (
        f"catalogue/{answers.workpiece.catalogue_id}.json" if answers.workpiece.catalogue_id is not None else person
    )
    rows: list[tuple[str, object, str]] = [
        (Q_NAME, answers.name, person),
        (Q_JOB_TYPE, answers.job_type, person),
    ]
    if answers.description:
        rows.append((Q_JOB, answers.description, person))
    rows += [
        (Q_WORKPIECE, _workpiece_json(answers.workpiece), workpiece_source),
        (Q_COUNT, answers.count, person),
        (Q_REACHABLE, answers.reachable, person),
        (Q_CLEARANCE, answers.clearance, person),
        (Q_PRINTER, answers.printer, person),
        (Q_MATERIAL, answers.material, person),
    ]
    entries = [{"stage": STAGE, "question": q, "answer": a, "source": s} for q, a, s in rows]
    return _json_bytes({"object": answers.name, "answers": entries})


def tool_notes(name: str, today: date, catalogue: CatalogueRef | None = None) -> bytes:
    """The first ``notes.md`` of a Tool_Pack: a title, the "Made with" line and the ``catalogue/`` entry used."""
    lines = [f"# {_one_line(name)}", "", f"Made with ShapeIn3D Workshop on {today.isoformat()}."]
    if catalogue is not None:
        lines += [
            "",
            f"- Workpiece size: catalogue/{catalogue.id}.json ({_one_line(catalogue.label)}), source {catalogue.source}",
        ]
    return ("\n".join(lines) + "\n").encode("utf-8")


def part_answers_json(name: str, machine: str, today: date) -> bytes:
    """The first ``answers.json`` of a Part_Pack: the part's name and machine only (Requirements 8.4, 8.7)."""
    person = _source(today)
    entries = [
        {"stage": STAGE, "question": Q_PART_NAME, "answer": name, "source": person},
        {"stage": STAGE, "question": Q_MACHINE, "answer": machine, "source": person},
    ]
    return _json_bytes({"object": name, "answers": entries})


def part_notes(name: str, machine: str, today: date) -> bytes:
    """The first ``notes.md`` of a Part_Pack: a title, the "Made with" line and the machine."""
    lines = [f"# {_one_line(name)}", "", f"Made with ShapeIn3D Workshop on {today.isoformat()}."]
    if _one_line(machine):
        lines += ["", f"- Machine or place: {_one_line(machine)}"]
    return ("\n".join(lines) + "\n").encode("utf-8")


# --- Reading the answers back --------------------------------------------------------------------------------------------


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _workpiece(value: object) -> BoxPiece | CylinderPiece | None:
    if not isinstance(value, Mapping):
        return None
    catalogue = value.get("catalogue")
    if catalogue is not None and not isinstance(catalogue, str):
        return None
    if value.get("shape") == "box":
        size = value.get("size")
        if not isinstance(size, Sequence) or isinstance(size, (str, bytes)) or len(size) != 3:
            return None
        numbers = [_number(item) for item in size]
        if any(n is None for n in numbers):
            return None
        return BoxPiece(float(numbers[0] or 0), float(numbers[1] or 0), float(numbers[2] or 0), catalogue)
    if value.get("shape") == "cylinder":
        diameter, height = _number(value.get("diameter")), _number(value.get("height"))
        if diameter is None or height is None:
            return None
        return CylinderPiece(diameter, height, catalogue)
    return None


def tool_answers(answers_json: object, pack: str = "") -> ToolAnswers | None:
    """Read the Workshop's own entries of a Tool_Pack's parsed ``answers.json`` back into a ``ToolAnswers``.

    Only entries with stage ``workshop`` and one of the fixed questions count: Kiro's own entries are ignored. Returns
    None when an answer is missing or of the wrong kind, so Design it can be clicked again only for what was asked.
    """
    entries = answers_json.get("answers") if isinstance(answers_json, Mapping) else None
    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
        return None
    found: dict[str, object] = {}
    for entry in entries:
        if isinstance(entry, Mapping) and entry.get("stage") == STAGE:
            question = entry.get("question")
            if isinstance(question, str) and question not in found and "answer" in entry:
                found[question] = entry["answer"]

    def text(question: str, *, required: bool = True) -> str | None:
        value = found.get(question)
        if isinstance(value, str):
            return value
        return None if required else ""

    name, job_type = text(Q_NAME), text(Q_JOB_TYPE)
    reachable, printer, material = text(Q_REACHABLE), text(Q_PRINTER), text(Q_MATERIAL)
    description = text(Q_JOB, required=False)
    count, clearance = found.get(Q_COUNT), _number(found.get(Q_CLEARANCE))
    piece = _workpiece(found.get(Q_WORKPIECE))
    if (
        name is None
        or job_type is None
        or reachable is None
        or printer is None
        or material is None
        or description is None
        or piece is None
        or clearance is None
        or isinstance(count, bool)
        or not isinstance(count, int)
    ):
        return None
    return ToolAnswers(
        name=name,
        job_type=job_type,
        workpiece=piece,
        count=count,
        reachable=reachable,
        clearance=clearance,
        printer=printer,
        material=material,
        description=description,
        pack=pack,
    )


def part_answers(answers_json: object) -> tuple[str, str] | None:
    """The part's name and machine from a Part_Pack's parsed ``answers.json`` (the Workshop's own two entries)."""
    entries = answers_json.get("answers") if isinstance(answers_json, Mapping) else None
    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
        return None
    found: dict[str, object] = {}
    for entry in entries:
        if isinstance(entry, Mapping) and entry.get("stage") == STAGE:
            question = entry.get("question")
            if isinstance(question, str) and question not in found and "answer" in entry:
                found[question] = entry["answer"]
    name, machine = found.get(Q_PART_NAME), found.get(Q_MACHINE)
    if isinstance(name, str) and isinstance(machine, str):
        return name, machine
    return None


# --- Folders ---------------------------------------------------------------------------------------------------------------


def _parent(paths: WorkshopPaths, kind: PackKind) -> Path:
    return paths.tools if kind == "tool" else paths.parts


def claim_pack_folder(paths: WorkshopPaths, kind: PackKind, name: str) -> tuple[str, Path]:
    """Make the next free Pack folder with ``os.mkdir`` and return its name and path.

    ``os.mkdir`` fails when the folder exists, so two clicks never share one: a clash takes the next number.
    """
    parent = _parent(paths, kind)
    try:
        os.makedirs(parent, exist_ok=True)
    except OSError as error:
        raise PackError(MSG_NO_FOLDER) from error
    for _ in range(CLAIM_ATTEMPTS):
        pack = next_pack_name(paths, kind, name)
        folder = parent / pack
        try:
            os.mkdir(folder)
        except FileExistsError:
            continue
        except OSError as error:
            get_logger().error("a new pack folder could not be made: %s", error.__class__.__name__)
            raise PackError(MSG_NO_FOLDER) from error
        return pack, folder
    raise PackError(MSG_NO_FOLDER)


def _remove_folder(folder: Path) -> None:
    """Remove a folder this module made itself (never a folder of the person's)."""
    shutil.rmtree(folder, ignore_errors=True)


def remove_new_pack(paths: WorkshopPaths, pack: str) -> None:
    """Remove a Pack folder that was just made and whose Shelf_Entry could not be written. Other names are ignored."""
    folder = pack_dir(paths, pack)
    if folder is not None:
        _remove_folder(folder)


def _fill(folder: Path, files: Mapping[str, bytes]) -> None:
    for file_name, data in files.items():
        atomic_write(folder / file_name, data)


def new_tool_pack(
    paths: WorkshopPaths, answers: ToolAnswers, *, today: date, catalogue: CatalogueRef | None = None
) -> ToolAnswers:
    """Make the next free Tool_Pack with its ``answers.json`` and ``notes.md``; return the answers with the Pack name.

    The caller has validated the answers (task 8.4). When a file cannot be written the folder is removed again.
    """
    pack, folder = claim_pack_folder(paths, "tool", answers.name)
    try:
        _fill(
            folder,
            {"answers.json": tool_answers_json(answers, today), "notes.md": tool_notes(answers.name, today, catalogue)},
        )
    except OSError as error:
        _remove_folder(folder)
        raise PackError(MSG_NO_FOLDER) from error
    return replace(answers, pack=pack)


def new_part_pack(paths: WorkshopPaths, name: str, machine: str, *, today: date) -> str:
    """Make the next free Part_Pack with its ``answers.json`` and ``notes.md`` (name and machine only); return its name.

    When a file cannot be written the folder is removed again. The caller removes the folder (``remove_new_pack``) if
    the Shelf_Entry write fails afterwards.
    """
    pack, folder = claim_pack_folder(paths, "part", name)
    try:
        _fill(
            folder,
            {"answers.json": part_answers_json(name, machine, today), "notes.md": part_notes(name, machine, today)},
        )
    except OSError as error:
        _remove_folder(folder)
        raise PackError(MSG_NO_FOLDER) from error
    return pack


# --- Save as a spare part (D8) ---------------------------------------------------------------------------------------------

COPIED_FILES = ("design.json", "answers.json", "notes.md")


def copied_from_line(tool_pack: str, today: date) -> str:
    return f"- Copied from my_apps/Workshop/tools/{tool_pack} on {today.isoformat()} with ShapeIn3D Workshop."


def _with_line(notes: bytes, line: str) -> bytes:
    """``notes`` with ``line`` added at the end, in the file's own line-ending style."""
    newline = detect_newline(notes)
    data = notes
    if data and not data.endswith(b"\n"):
        data += newline.encode("ascii")
    return data + line.encode("utf-8") + newline.encode("ascii")


def _part_name_of(tool_pack: str, answers: bytes) -> str:
    try:
        document = json.loads(answers.decode("utf-8-sig"))
    except ValueError:
        document = None
    label = document.get("object") if isinstance(document, dict) else None
    if isinstance(label, str) and label.strip():
        return label
    return re.sub(r"^TL[0-9]+_", "", tool_pack)


def copy_tool_to_part(
    paths: WorkshopPaths,
    tool_pack: str,
    *,
    today: date,
    shelf_write: Callable[[str], None],
) -> str:
    """Copy a Tool_Pack's three files into a new Part_Pack and return the Part_Pack's name (Requirement 8.6, D8).

    ``design.json``, ``answers.json`` and ``notes.md`` are copied byte for byte into a temporary folder in ``parts/``;
    one line "Copied from my_apps/Workshop/tools/<TL pack> on <date> with ShapeIn3D Workshop." is added to its
    ``notes.md``; the folder is renamed into place under the next free ``PT<n>_<name>``; and only then is
    ``shelf_write(<part pack>)`` called to write the Shelf_Entry. When that raises, the new folder is removed again and
    the error is raised as it was. The report, the STL and the preview are not copied.
    """
    source = pack_dir(paths, tool_pack) if pack_kind(tool_pack) == "tool" else None
    if source is None:
        raise PackError(MSG_NO_TOOL)
    try:
        data = {
            file_name: read_bounded(source / file_name, DESIGN_READ_BYTES if file_name == "design.json" else MAX_TEXT_BYTES)
            for file_name in COPIED_FILES
        }
    except OSError as error:
        raise PackError(MSG_FILE_MISSING) from error
    data["notes.md"] = _with_line(data["notes.md"], copied_from_line(tool_pack, today))
    name = _part_name_of(tool_pack, data["answers.json"])

    try:
        os.makedirs(paths.parts, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".copy-", dir=paths.parts))
    except OSError as error:
        raise PackError(MSG_NO_FOLDER) from error
    placed: Path | None = None
    try:
        try:
            for file_name, content in data.items():
                (staging / file_name).write_bytes(content)
            placed = _rename_into_place(paths, staging, name)
        except OSError as error:
            get_logger().error("the tool could not be copied: %s", error.__class__.__name__)
            raise PackError(MSG_NO_FOLDER) from error
        try:
            shelf_write(placed.name)
        except BaseException:
            _remove_folder(placed)
            raise
    finally:
        _remove_folder(staging)  # gone already once it was renamed into place
    assert placed is not None
    return placed.name


def _rename_into_place(paths: WorkshopPaths, staging: Path, name: str) -> Path:
    """Rename ``staging`` to the next free ``PT<n>_<name>``; a clash takes the next number."""
    return _rename_into(paths, "part", staging, name)


# --- Make my own copy of an Example_Pack (D14, Requirements 21.11 to 21.13) -------------------------------------------------


def copied_from_example_line(example: str, today: date) -> str:
    folder = "tools" if pack_kind(example) == "tool" else "parts"
    return f"- Copied from my_apps/Workshop/examples/{folder}/{example} on {today.isoformat()} with ShapeIn3D Workshop."


def copy_example_to_pack(
    paths: WorkshopPaths,
    example: str,
    *,
    today: date,
    after: Callable[[str], None] | None = None,
) -> str:
    """Copy an Example_Pack's three files into the next free Tool_Pack or Part_Pack and return its name.

    ``design.json``, ``answers.json`` and ``notes.md`` are copied byte for byte into a temporary folder in ``tools/`` or
    ``parts/``; one line "Copied from my_apps/Workshop/examples/<tools|parts>/<example> on <date> with ShapeIn3D
    Workshop." is added to its ``notes.md``; the folder is renamed to the next free number with the example's name
    part. The report, the STL and the preview are not copied, so the copy has no Current_Report and the AutoChecker
    checks it before any print action is offered. Then ``after(<new pack>)`` runs (the Shelf_Entry write of a part);
    when it raises, the new folder is removed again and the error is raised as it was. Nothing is written in
    ``examples/``.
    """
    kind = pack_kind(example)
    source = example_dir(paths, example)
    if kind is None or source is None:
        raise PackError(MSG_NO_EXAMPLE)
    try:
        data = {
            file_name: read_bounded(source / file_name, DESIGN_READ_BYTES if file_name == "design.json" else MAX_TEXT_BYTES)
            for file_name in COPIED_FILES
        }
    except OSError as error:
        raise PackError(MSG_EXAMPLE_FILE_MISSING) from error
    data["notes.md"] = _with_line(data["notes.md"], copied_from_example_line(example, today))
    name = re.sub(r"^(TL|PT)[0-9]+_", "", example)
    parent = _parent(paths, kind)
    try:
        os.makedirs(parent, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".copy-", dir=parent))
    except OSError as error:
        raise PackError(MSG_NO_FOLDER) from error
    placed: Path | None = None
    try:
        try:
            for file_name, content in data.items():
                (staging / file_name).write_bytes(content)
            placed = _rename_into(paths, kind, staging, name)
        except OSError as error:
            get_logger().error("the example could not be copied: %s", error.__class__.__name__)
            raise PackError(MSG_NO_FOLDER) from error
        if after is not None:
            try:
                after(placed.name)
            except BaseException:
                _remove_folder(placed)
                raise
    finally:
        _remove_folder(staging)  # gone already once it was renamed into place
    assert placed is not None
    return placed.name


def _rename_into(paths: WorkshopPaths, kind: PackKind, staging: Path, name: str) -> Path:
    """Rename ``staging`` to the next free Pack folder of ``kind``; a clash takes the next number."""
    parent = _parent(paths, kind)
    for _ in range(CLAIM_ATTEMPTS):
        target = parent / next_pack_name(paths, kind, name)
        if target.exists():
            continue
        try:
            os.rename(staging, target)
        except FileExistsError:
            continue
        except PermissionError:
            # Windows reports a name that was taken a moment ago as "access denied"
            if target.exists():
                continue
            raise
        return target
    raise OSError("no free Pack name")
