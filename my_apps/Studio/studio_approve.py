"""Approve: the ``answers.json`` entry and the ``notes.md`` line, inserted as text (Requirement 10).

The old text of both files is kept byte for byte. Both new files are written through temporary files and moved into
place in order, with a rollback of ``answers.json`` when the second move fails.

Standard library plus ``studio_files`` and ``studio_status`` only.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date as _date
from pathlib import Path
from typing import Any, Literal

from studio_files import (
    MAX_TEXT_BYTES,
    StrictJSONError,
    detect_newline,
    get_logger,
    parse_strict_json,
    read_bounded,
    split_bom,
)
from studio_status import count_approved

ENTRY_STAGE = "checkpoint 2"
ENTRY_QUESTION = "Do you approve the checked part?"
APPROVALS_HEADING = "## Approvals"

MSG_NOT_USUAL = (
    "The Studio cannot record the approval because answers.json or notes.md is missing or not in its usual form. "
    "Ask Kiro to repair those files, then click Approve again."
)
MSG_CHANGED = (
    "answers.json or notes.md changed while the Studio was working, so nothing was written. Click Approve again."
)
MSG_WRITE_FAILED = "The Studio could not write the approval, so nothing was recorded. Click Approve again."
MSG_WRITE_FAILED_PARTIAL = (
    "The Studio could not finish writing the approval and could not undo the first file. "
    "Ask Kiro to check answers.json and notes.md in this pack."
)
MSG_ALREADY = "This version is already approved."
MSG_DONE = "Approved. The approval is recorded in answers.json and notes.md."

RefusalCode = Literal["files_not_usual", "files_changed", "write_failed"]


class NotUsualFormError(ValueError):
    """A file is not in the form Approve can edit."""


@dataclass(frozen=True)
class ApproveResult:
    """The outcome of one Approve. ``outcome`` is ``approved``, ``already`` or ``refused`` (then ``code`` is set)."""

    outcome: Literal["approved", "already", "refused"]
    message: str
    version: int
    code: RefusalCode | None = None

    @property
    def approved(self) -> bool:
        return self.outcome in ("approved", "already")


@dataclass(frozen=True)
class FileOps:
    """The file operations Approve uses; tests replace them to inject failures."""

    read: Callable[[Path], bytes] = lambda path: read_bounded(path, MAX_TEXT_BYTES)
    write_temp: Callable[[Path, bytes], None] = lambda path, data: _write_synced(path, data)
    replace: Callable[[Path, Path], None] = lambda source, target: os.replace(source, target)
    remove: Callable[[Path], None] = lambda path: _remove_quietly(path)


def _write_synced(path: Path, data: bytes) -> None:
    with open(path, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _remove_quietly(path: Path) -> None:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


# --- The entry and the line ------------------------------------------------------------------------------------------


def approval_entry(version: int, sha256: str, day: str) -> dict[str, str]:
    """The ``answers.json`` entry of Requirement 10.1."""
    return {
        "stage": ENTRY_STAGE,
        "question": ENTRY_QUESTION,
        "answer": f"Approved in ShapeIn3D Studio: version {version}, design {sha256[:12]}.",
        "source": f"the person, ShapeIn3D Studio, {day}",
    }


def approval_line(version: int, sha256: str, day: str) -> str:
    """The ``notes.md`` line of Requirement 10.2, without a line break."""
    return f"- {day}: the person approved version {version} (design {sha256[:12]}) in ShapeIn3D Studio; the check passed."


# --- The answers.json scanner ----------------------------------------------------------------------------------------


def _skip_string(text: str, start: int) -> int:
    """Index just after the string that starts with the quote at ``start`` (escapes skipped)."""
    i = start + 1
    n = len(text)
    while i < n:
        char = text[i]
        if char == "\\":
            i += 2
            continue
        if char == '"':
            return i + 1
        i += 1
    raise NotUsualFormError("unterminated string")


@dataclass(frozen=True)
class _ArrayFacts:
    open_index: int
    close_index: int
    last_start: int | None
    last_end: int | None


def _scan_array(text: str, open_index: int) -> _ArrayFacts:
    depth = 0
    i = open_index
    n = len(text)
    last_start: int | None = None
    last_end: int | None = None
    expecting_element = False
    while i < n:
        char = text[i]
        if char in " \t\r\n":
            i += 1
            continue
        if depth == 1 and expecting_element and char not in ",]":
            last_start = i
            expecting_element = False
        if char == '"':
            i = _skip_string(text, i)
            if depth == 1:
                last_end = i
            continue
        if char in "[{":
            depth += 1
            if depth == 1:
                expecting_element = True
        elif char in "]}":
            depth -= 1
            if depth == 0:
                return _ArrayFacts(open_index, i, last_start, last_end)
            if depth == 1:
                last_end = i + 1
        elif char == ",":
            if depth == 1:
                expecting_element = True
        elif depth == 1:
            last_end = i + 1
        i += 1
    raise NotUsualFormError("unterminated array")


def find_answers_array(text: str) -> _ArrayFacts:
    """Find the top-level ``"answers"`` array: where it opens and closes, and where its last element is."""
    n = len(text)
    stack: list[str] = []
    previous = ""
    i = 0
    while i < n:
        char = text[i]
        if char in " \t\r\n":
            i += 1
            continue
        if char == '"':
            end = _skip_string(text, i)
            if stack == ["{"] and previous in ("{", ","):
                if json.loads(text[i:end]) == "answers":
                    k = end
                    while k < n and text[k] in " \t\r\n":
                        k += 1
                    if k >= n or text[k] != ":":
                        raise NotUsualFormError("no colon")
                    k += 1
                    while k < n and text[k] in " \t\r\n":
                        k += 1
                    if k >= n or text[k] != "[":
                        raise NotUsualFormError("answers is not a list")
                    return _scan_array(text, k)
            previous = '"'
            i = end
            continue
        if char in "{[":
            stack.append(char)
        elif char in "}]":
            if not stack:
                raise NotUsualFormError("unbalanced")
            stack.pop()
        previous = char
        i += 1
    raise NotUsualFormError("no answers list")


def _leading_space(line: str) -> str:
    match = re.match(r"[ \t]*", line)
    return match.group(0) if match else ""


def _multi_line_entry(entry: dict[str, str], indent: str, unit: str, newline: str) -> str:
    inner = indent + unit
    body = ("," + newline).join(f"{inner}{json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}" for k, v in entry.items())
    return "{" + newline + body + newline + indent + "}"


def answers_insertion(text: str, entry: dict[str, str], newline: str) -> tuple[int, str]:
    """``(position, inserted text)``: the entry laid out like the last element of the ``answers`` array."""
    facts = _scan_array(text, find_answers_array(text).open_index)
    if facts.last_start is None or facts.last_end is None:
        line_start = text.rfind("\n", 0, facts.open_index) + 1
        array_indent = _leading_space(text[line_start : facts.open_index])
        indent = array_indent + "  "
        inserted = newline + indent + _multi_line_entry(entry, indent, "  ", newline)
        if "\n" not in text[facts.open_index : facts.close_index]:
            inserted += newline + array_indent
        return facts.open_index + 1, inserted
    start, end = facts.last_start, facts.last_end
    element = text[start:end]
    line_start = text.rfind("\n", 0, start) + 1
    before = text[line_start:start]
    own_line = before.strip() == ""
    indent = _leading_space(before)
    separator = newline + indent if own_line else " "
    if "\n" in element:
        lines = element.split("\n")
        inner = _leading_space(lines[1].rstrip("\r")) if len(lines) > 1 else ""
        unit = inner[len(indent) :] if inner.startswith(indent) and len(inner) > len(indent) else "  "
        rendered = _multi_line_entry(entry, indent, unit, newline)
    else:
        item_separator = "," if re.search(r',"', element) and ', "' not in element else ", "
        key_separator = ":" if re.search(r'"\s*:\S', element) and '": ' not in element else ": "
        rendered = (
            "{"
            + item_separator.join(
                f"{json.dumps(k, ensure_ascii=False)}{key_separator}{json.dumps(v, ensure_ascii=False)}"
                for k, v in entry.items()
            )
            + "}"
        )
    return end, "," + separator + rendered


# --- The notes.md insertion ------------------------------------------------------------------------------------------

_LINE = re.compile(r"[^\n]*\n|[^\n]+\Z")


def notes_insertion(text: str, line: str, newline: str) -> tuple[int, str]:
    """``(position, inserted text)`` for the approval ``line`` in the ``## Approvals`` section."""
    heading_end: int | None = None
    last_end: int | None = None  # end offset of the last non-empty line of the section
    last_has_newline = True
    for match in _LINE.finditer(text):
        content = match.group(0).rstrip("\n").rstrip("\r")
        if heading_end is None:
            if content == APPROVALS_HEADING:
                heading_end = match.end()
                last_end = match.end()
                last_has_newline = match.group(0).endswith("\n")
            continue
        if content.startswith("# ") or content.startswith("## "):
            break
        if content.strip():
            last_end = match.end()
            last_has_newline = match.group(0).endswith("\n")
    if heading_end is not None and last_end is not None:
        if last_has_newline:
            return last_end, line + newline
        return last_end, newline + line
    prefix = "" if (not text or text.endswith("\n")) else newline
    return len(text), prefix + APPROVALS_HEADING + newline + newline + line + newline


# --- Approve ---------------------------------------------------------------------------------------------------------


def _decode(data: bytes) -> tuple[bytes, str]:
    bom, rest = split_bom(data)
    try:
        return bom, rest.decode("utf-8")
    except UnicodeDecodeError as error:
        raise NotUsualFormError("not UTF-8") from error


def _verify_answers(old_text: str, new_text: str, position: int, inserted: str, old_value: Any, entry: dict[str, str]) -> None:
    if new_text[:position] != old_text[:position] or new_text[position + len(inserted) :] != old_text[position:]:
        raise NotUsualFormError("insertion check failed")
    try:
        new_value = parse_strict_json(new_text)
    except StrictJSONError as error:
        raise NotUsualFormError("result is not JSON") from error
    expected = dict(old_value)
    expected["answers"] = [*old_value["answers"], entry]
    if new_value != expected:
        raise NotUsualFormError("result differs from the old value plus the entry")


def approve(
    pack_dir: str | os.PathLike[str],
    version: int,
    sha256: str,
    *,
    today: str | None = None,
    ops: FileOps | None = None,
) -> ApproveResult:
    """Record the approval of Version ``version`` (design ``sha256``) in the pack's two files.

    The caller has already checked the Print_Gate and that ``sha256`` is the newest Version (steps 1 of [Approve]).
    Nothing is written when the Version already counts as approved. ``today`` is the person's local date
    (``YYYY-MM-DD``); it defaults to today.
    """
    ops = ops or FileOps()
    log = get_logger()
    folder = Path(pack_dir)
    answers_path = folder / "answers.json"
    notes_path = folder / "notes.md"
    day = today or _date.today().isoformat()

    def refuse(code: RefusalCode, message: str) -> ApproveResult:
        log.info("approve refused code=%s", code)
        return ApproveResult("refused", message, version, code)

    try:
        answers_bytes = ops.read(answers_path)
        notes_bytes = ops.read(notes_path)
        answers_bom, answers_text = _decode(answers_bytes)
        notes_bom, notes_text = _decode(notes_bytes)
        value = parse_strict_json(answers_text)
        if (
            not isinstance(value, dict)
            or not isinstance(value.get("answers"), list)
            or not all(isinstance(item, dict) for item in value["answers"])
        ):
            raise NotUsualFormError("answers.json is not an object with a list of objects")
        if count_approved(value, sha256, version):
            return ApproveResult("already", MSG_ALREADY, version)
        entry = approval_entry(version, sha256, day)
        answers_newline = detect_newline(answers_bytes)
        position, inserted = answers_insertion(answers_text, entry, answers_newline)
        new_answers = answers_text[:position] + inserted + answers_text[position:]
        _verify_answers(answers_text, new_answers, position, inserted, value, entry)
        line = approval_line(version, sha256, day)
        notes_position, notes_inserted = notes_insertion(notes_text, line, detect_newline(notes_bytes))
        new_notes = notes_text[:notes_position] + notes_inserted + notes_text[notes_position:]
        if (
            new_notes[:notes_position] != notes_text[:notes_position]
            or new_notes[notes_position + len(notes_inserted) :] != notes_text[notes_position:]
            or line not in notes_inserted
        ):
            raise NotUsualFormError("notes insertion check failed")
        new_answers_bytes = answers_bom + new_answers.encode("utf-8")
        new_notes_bytes = notes_bom + new_notes.encode("utf-8")
    except (OSError, StrictJSONError, NotUsualFormError, UnicodeError, RecursionError):
        return refuse("files_not_usual", MSG_NOT_USUAL)

    pid = os.getpid()
    answers_tmp = folder / f".answers.json.{pid}.tmp"
    notes_tmp = folder / f".notes.md.{pid}.tmp"
    rollback_tmp = folder / f".answers.json.{pid}.undo.tmp"
    temps = (answers_tmp, notes_tmp, rollback_tmp)
    try:
        try:
            ops.write_temp(answers_tmp, new_answers_bytes)
            ops.write_temp(notes_tmp, new_notes_bytes)
        except OSError:
            return refuse("write_failed", MSG_WRITE_FAILED)
        try:
            unchanged = ops.read(answers_path) == answers_bytes and ops.read(notes_path) == notes_bytes
        except OSError:
            unchanged = False
        if not unchanged:
            return refuse("files_changed", MSG_CHANGED)
        try:
            ops.replace(answers_tmp, answers_path)
        except OSError:
            return refuse("write_failed", MSG_WRITE_FAILED)
        try:
            ops.replace(notes_tmp, notes_path)
        except OSError:
            try:
                ops.write_temp(rollback_tmp, answers_bytes)
                ops.replace(rollback_tmp, answers_path)
            except OSError:
                return refuse("write_failed", MSG_WRITE_FAILED_PARTIAL)
            return refuse("write_failed", MSG_WRITE_FAILED)
    finally:
        for temp in temps:
            try:
                ops.remove(temp)
            except OSError:
                log.info("approve could not remove a temporary file")
    log.info("approve done version=%d", version)
    return ApproveResult("approved", MSG_DONE, version)
