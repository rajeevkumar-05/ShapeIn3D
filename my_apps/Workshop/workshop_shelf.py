"""The Parts_Shelf: the ``shelf.json`` model and checks, and every change to it.

Standard library plus the Workshop's own modules. Every change runs under the LedgerLock (one lock shared with the
Settings_File and the Reprint record), reads the file again, checks it, changes it and writes it through a temporary
file and ``os.replace`` (Requirement 8.4). A ``shelf.json`` that is not in its usual form is unreadable as a whole:
every change is then refused and the file is not touched (Requirements 8.11, 11.6). ``read()`` is what every print
route asks, at the moment it decides, so setting the safety flag takes effect at once (Requirement 11.4).
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

import workshop_photos
from workshop_files import (
    StrictJSONError,
    TwoFileWriteError,
    atomic_write,
    detect_newline,
    get_logger,
    parse_strict_json,
    read_bounded,
    write_two_files,
)
from workshop_packs import (
    PackError,
    copy_example_to_pack,
    copy_tool_to_part,
    new_part_pack,
    remove_new_pack,
)
from workshop_paths import WorkshopPaths, example_dir, pack_dir, pack_kind
from workshop_status import ShelfEntryLike, ShelfUnreadable

__all__ = [
    "ShelfEntry",
    "ShelfEntryLike",
    "ShelfFormatError",
    "ShelfRefused",
    "ShelfStore",
    "ShelfUnreadable",
    "parse_shelf",
    "shelf_document",
    "validate_edit",
    "validate_new",
]

FORMAT = 1
NAME_MAX = 80
MACHINE_MAX = 120
QUANTITY_MAX = 10_000

# Plain_Messages (the design's Error Handling table and Requirements 8.2, 8.3, 8.8 to 8.11, 11.5).
MSG_UNREADABLE = (
    "The Parts shelf can't be read, so nothing on it can be changed or printed. Your packs are safe; "
    "ask Kiro to look at my_apps/Workshop/shelf.json."
)
MSG_SAFETY_FIRST = "Answer the safety question first: is this part safety-critical, yes or no?"
MSG_NAME = "The name must be 1 to 80 characters."
MSG_MACHINE = "The machine or place must be at most 120 characters."
MSG_KEEP = "Keep on hand must be a whole number from 0 to 10,000."
MSG_STOCK = "In stock must be a whole number from 0 to 10,000."
MSG_COST = "The cost to buy must be 0 or more, or left empty."
MSG_BAD_FIELDS = "The Workshop page sent a field that is not part of a spare part. Reload the page."
MSG_FIXED_FIELDS = "The Pack, the Photo and the safety flag can't be changed here."
MSG_NO_ENTRY = "That part is not on the Parts shelf."
MSG_NO_PACK = "That spare part's folder can't be found."
MSG_NONE_IN_STOCK = "There is none of this part in stock to take."
MSG_CONFIRM_NAME = "To clear the safety flag, type the part's name exactly as it is on the shelf."
MSG_CONFIRM_DELETE = "Confirm first: deleting removes this part from the Parts shelf."
MSG_NOT_SAVED = "ShapeIn3D Workshop could not save the Parts shelf. Nothing was changed."
MSG_NOT_SAVED_BOTH = (
    "The safety flag could not be saved, and this part's notes may have changed. Ask Kiro to look at this part."
)
MSG_NOT_A_TOOL = "That tool can't be found."
MSG_ON_SHELF = "That part is already on the Parts shelf."
MSG_EXAMPLE = "This is an example. Click Make my own copy to change or print it."

_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_ENTRY_KEYS = ("pack", "name", "machine", "keep", "inStock", "costToBuy", "safetyCritical", "photo", "added")
_NEW_KEYS = frozenset({"name", "machine", "keep", "inStock", "costToBuy", "safetyCritical"})
_EDIT_KEYS = frozenset({"name", "machine", "keep", "inStock", "costToBuy"})
_FIXED_KEYS = frozenset({"pack", "photo", "safetyCritical", "added"})


class ShelfRefused(Exception):
    """A change that was not made, with the HTTP ``status``, a short ``code`` and a Plain_Message."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class ShelfFormatError(ValueError):
    """``shelf.json`` is not in its usual form."""


Number = int | float


@dataclass(frozen=True)
class ShelfEntry:
    """One spare part on the shelf. ``cost_to_buy`` is None when it was left empty; ``photo`` is a saved Photo name."""

    pack: str
    name: str
    machine: str
    keep: int
    in_stock: int
    cost_to_buy: Number | None
    safety_critical: bool
    photo: str | None
    added: str

    @property
    def below_stock(self) -> bool:
        return self.in_stock < self.keep

    def as_json(self) -> dict[str, Any]:
        """The entry as ``shelf.json`` holds it."""
        return {
            "pack": self.pack,
            "name": self.name,
            "machine": self.machine,
            "keep": self.keep,
            "inStock": self.in_stock,
            "costToBuy": self.cost_to_buy,
            "safetyCritical": self.safety_critical,
            "photo": self.photo,
            "added": self.added,
        }


@dataclass(frozen=True)
class EntryFields:
    """The checked fields of a new spare part."""

    name: str
    machine: str
    keep: int
    in_stock: int
    cost_to_buy: Number | None
    safety_critical: bool


# -- Field checks -----------------------------------------------------------------------------------------------------


def _bad(message: str) -> ShelfRefused:
    return ShelfRefused(400, "bad_entry", message)


def _has_control_character(text: str) -> bool:
    return any(ord(c) < 0x20 or ord(c) == 0x7F for c in text)


def _text(value: object, lowest: int, longest: int, message: str) -> str:
    if not isinstance(value, str):
        raise _bad(message)
    text = value.strip()
    if not lowest <= len(text) <= longest or _has_control_character(text):
        raise _bad(message)
    return text


def _quantity(value: object, message: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= QUANTITY_MAX:
        raise _bad(message)
    return value


def _cost(value: object) -> Number | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _bad(MSG_COST)
    if isinstance(value, float) and not math.isfinite(value):
        raise _bad(MSG_COST)
    if value < 0:
        raise _bad(MSG_COST)
    return value


def _safety(value: object) -> bool:
    if not isinstance(value, bool):
        raise _bad(MSG_SAFETY_FIRST)
    return value


def validate_new(body: Mapping[str, Any]) -> EntryFields:
    """Check the fields of Add (Requirement 8.2). ``safetyCritical`` must be ``true`` or ``false``: a missing or other
    value is refused with "Answer the safety question first" (Requirement 8.3, D5). ``machine`` and ``costToBuy`` may be
    left out (an empty machine, no cost)."""
    if not set(body) <= _NEW_KEYS:
        raise _bad(MSG_BAD_FIELDS)
    return EntryFields(
        name=_text(body.get("name"), 1, NAME_MAX, MSG_NAME),
        machine=_text(body.get("machine", ""), 0, MACHINE_MAX, MSG_MACHINE),
        keep=_quantity(body.get("keep"), MSG_KEEP),
        in_stock=_quantity(body.get("inStock"), MSG_STOCK),
        cost_to_buy=_cost(body.get("costToBuy")),
        safety_critical=_safety(body.get("safetyCritical")),
    )


def validate_edit(body: Mapping[str, Any]) -> dict[str, Any]:
    """Check the fields an Edit names (Requirement 8.8) and return ``{attribute: value}`` for those fields only.

    ``pack``, ``photo`` and ``safetyCritical`` (and ``added``) cannot be changed here: the flag has its own route.
    """
    if set(body) & _FIXED_KEYS:
        raise _bad(MSG_FIXED_FIELDS)
    if not set(body) <= _EDIT_KEYS:
        raise _bad(MSG_BAD_FIELDS)
    changes: dict[str, Any] = {}
    if "name" in body:
        changes["name"] = _text(body["name"], 1, NAME_MAX, MSG_NAME)
    if "machine" in body:
        changes["machine"] = _text(body["machine"], 0, MACHINE_MAX, MSG_MACHINE)
    if "keep" in body:
        changes["keep"] = _quantity(body["keep"], MSG_KEEP)
    if "inStock" in body:
        changes["in_stock"] = _quantity(body["inStock"], MSG_STOCK)
    if "costToBuy" in body:
        changes["cost_to_buy"] = _cost(body["costToBuy"])
    return changes


# -- The file ----------------------------------------------------------------------------------------------------------


def _entry_from_json(raw: object) -> ShelfEntry:
    if not isinstance(raw, dict) or set(raw) != set(_ENTRY_KEYS):
        raise ShelfFormatError("an entry has other fields than the usual ones")
    pack = raw["pack"]
    if not isinstance(pack, str) or pack_kind(pack) != "part":
        raise ShelfFormatError("an entry does not name a Part_Pack")
    try:
        name = _text(raw["name"], 1, NAME_MAX, MSG_NAME)
        machine = _text(raw["machine"], 0, MACHINE_MAX, MSG_MACHINE)
        keep = _quantity(raw["keep"], MSG_KEEP)
        in_stock = _quantity(raw["inStock"], MSG_STOCK)
        cost = _cost(raw["costToBuy"])
        flag = raw["safetyCritical"]
    except ShelfRefused as refused:
        raise ShelfFormatError(refused.message) from refused
    if not isinstance(flag, bool):
        raise ShelfFormatError("safetyCritical is not true or false")
    photo = raw["photo"]
    if photo is not None and (
        not isinstance(photo, str) or workshop_photos.PHOTO_NAME_RE.fullmatch(photo) is None or not photo.startswith(f"{pack}-")
    ):
        raise ShelfFormatError("a Photo name is not of the usual form")
    added = raw["added"]
    if not isinstance(added, str) or _DATE_RE.fullmatch(added) is None:
        raise ShelfFormatError("an added date is not a date")
    try:
        date.fromisoformat(added)
    except ValueError as error:
        raise ShelfFormatError("an added date is not a date") from error
    return ShelfEntry(pack, name, machine, keep, in_stock, cost, flag, photo, added)


def parse_shelf(data: bytes) -> list[ShelfEntry]:
    """The entries of a ``shelf.json``; raise ``ShelfFormatError`` when the file is not in its usual form.

    Usual form: strict JSON, ``format`` 1, ``entries`` a list, every entry with exactly the nine fields in range, a
    Part_Pack name, a yes or no safety flag, and at most one entry per Pack.
    """
    try:
        document = parse_strict_json(data)
    except StrictJSONError as error:
        raise ShelfFormatError(str(error)) from error
    if not isinstance(document, dict) or set(document) != {"format", "entries"}:
        raise ShelfFormatError("the file has other fields than format and entries")
    format_number = document["format"]
    if isinstance(format_number, bool) or format_number != FORMAT or not isinstance(format_number, int):
        raise ShelfFormatError("an unknown format")
    raw_entries = document["entries"]
    if not isinstance(raw_entries, list):
        raise ShelfFormatError("entries is not a list")
    entries = [_entry_from_json(raw) for raw in raw_entries]
    if len({entry.pack for entry in entries}) != len(entries):
        raise ShelfFormatError("two entries name the same Pack")
    return entries


def shelf_document(entries: list[ShelfEntry]) -> bytes:
    """The bytes of a ``shelf.json`` holding ``entries``."""
    document = {"format": FORMAT, "entries": [entry.as_json() for entry in entries]}
    return (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _notes_with_line(notes: bytes, line: str) -> bytes:
    """``notes`` with one line added at the end, in the file's own line-ending style."""
    newline = detect_newline(notes).encode("ascii")
    data = notes
    if data and not data.endswith(b"\n"):
        data += newline
    return data + line.encode("utf-8") + newline


# -- The store ---------------------------------------------------------------------------------------------------------


class ShelfStore:
    """``shelf.json`` under the LedgerLock.

    ``lock`` is the LedgerLock (a re-entrant lock shared with the Settings_File and the Reprint record). ``writer`` and
    ``replace`` are the file moves that tests swap to inject failures.
    """

    def __init__(
        self,
        paths: WorkshopPaths,
        *,
        lock: AbstractContextManager[Any] | None = None,
        today: Callable[[], date] = date.today,
        writer: Callable[[Path, bytes], None] = atomic_write,
        replace: Callable[[str | os.PathLike[str], str | os.PathLike[str]], None] = os.replace,
    ) -> None:
        self._paths = paths
        self._lock = lock if lock is not None else threading.RLock()
        self._today = today
        self._writer = writer
        self._replace = replace

    @property
    def path(self) -> Path:
        return self._paths.shelf_file

    # -- Reading --------------------------------------------------------------------------------------------------

    def _entries(self) -> list[ShelfEntry]:
        """The entries; a missing file is an empty shelf. Raises ``OSError`` or ``ShelfFormatError``."""
        try:
            data = read_bounded(self.path)
        except FileNotFoundError:
            return []
        return parse_shelf(data)

    def read(self) -> list[ShelfEntry] | ShelfUnreadable:
        """The shelf as the Print_Block and the page see it: the entries, or ``ShelfUnreadable``. Never changes a file."""
        try:
            return self._entries()
        except (OSError, ShelfFormatError) as error:
            get_logger().error("shelf.json cannot be read: %s", error.__class__.__name__)
            return ShelfUnreadable(MSG_UNREADABLE)

    def state(self) -> list[ShelfEntry] | ShelfUnreadable:
        """``read()``, under the name the Print_Block's callers use."""
        return self.read()

    def _load(self) -> list[ShelfEntry]:
        """The entries for a change (under the lock); an unreadable file refuses the change."""
        found = self.read()
        if isinstance(found, ShelfUnreadable):
            raise ShelfRefused(409, "shelf_unreadable", MSG_UNREADABLE)
        return found

    def _write(self, entries: list[ShelfEntry]) -> None:
        try:
            self._writer(self.path, shelf_document(entries))
        except OSError as error:
            get_logger().error("shelf.json could not be written: %s", error.__class__.__name__)
            raise ShelfRefused(500, "write_failed", MSG_NOT_SAVED) from error

    @staticmethod
    def _index(entries: list[ShelfEntry], pack: str) -> int:
        for index, entry in enumerate(entries):
            if entry.pack == pack:
                return index
        raise ShelfRefused(404, "no_such_entry", MSG_NO_ENTRY)

    def entry(self, pack: str) -> ShelfEntry | None:
        """The entry of ``pack``, or None (also when the shelf cannot be read)."""
        found = self.read()
        if isinstance(found, ShelfUnreadable):
            return None
        return next((entry for entry in found if entry.pack == pack), None)

    # -- Changes --------------------------------------------------------------------------------------------------

    def _new_entry(self, pack: str, fields: EntryFields) -> ShelfEntry:
        return ShelfEntry(
            pack=pack,
            name=fields.name,
            machine=fields.machine,
            keep=fields.keep,
            in_stock=fields.in_stock,
            cost_to_buy=fields.cost_to_buy,
            safety_critical=fields.safety_critical,
            photo=None,
            added=self._today().isoformat(),
        )

    def add(
        self, body: Mapping[str, Any], *, from_tool: str | None = None, existing_pack: str | None = None
    ) -> str:
        """Add a spare part and return its Part_Pack's name (Requirements 8.2 to 8.4, 8.6, 10.7).

        The safety answer is required first. The Part_Pack is made (or, with ``from_tool``, copied from that
        Tool_Pack), then the entry is written; when the entry cannot be written the new folder is removed again.
        With ``existing_pack`` the entry is attached to that existing Part_Pack folder, which has none (N1): no folder
        is made, and none is removed when the write fails.
        """
        with self._lock:
            entries = self._load()
            fields = validate_new(body)
            if existing_pack is not None:
                if from_tool is not None:
                    raise _bad(MSG_BAD_FIELDS)
                return self._add_existing(entries, fields, existing_pack)
            if from_tool is not None:
                return self._add_from_tool(entries, fields, from_tool)
            try:
                pack = new_part_pack(self._paths, fields.name, fields.machine, today=self._today())
            except PackError as error:
                raise ShelfRefused(500, "write_failed", str(error)) from error
            try:
                self._write([*entries, self._new_entry(pack, fields)])
            except BaseException:
                remove_new_pack(self._paths, pack)
                raise
            return pack

    def _add_existing(self, entries: list[ShelfEntry], fields: EntryFields, pack: str) -> str:
        """Attach a new entry to the Part_Pack folder ``pack``; refuse anything that is not a Part_Pack of ``parts/``
        without an entry. The folder is not made here, so it is never removed here."""
        if (
            pack_kind(pack) is not None
            and pack_dir(self._paths, pack) is None
            and example_dir(self._paths, pack) is not None
        ):
            raise ShelfRefused(409, "example_read_only", MSG_EXAMPLE)
        if pack_kind(pack) != "part" or pack_dir(self._paths, pack) is None:
            raise ShelfRefused(404, "no_such_pack", MSG_NO_PACK)
        if any(entry.pack == pack for entry in entries):
            raise ShelfRefused(409, "already_on_shelf", MSG_ON_SHELF)
        self._write([*entries, self._new_entry(pack, fields)])
        return pack

    def _add_from_tool(self, entries: list[ShelfEntry], fields: EntryFields, tool_pack: str) -> str:
        if (
            pack_kind(tool_pack) is not None
            and pack_dir(self._paths, tool_pack) is None
            and example_dir(self._paths, tool_pack) is not None
        ):
            raise ShelfRefused(409, "example_read_only", MSG_EXAMPLE)
        if pack_kind(tool_pack) != "tool" or pack_dir(self._paths, tool_pack) is None:
            raise ShelfRefused(404, "no_such_pack", MSG_NOT_A_TOOL)

        def write_entry(pack: str) -> None:
            self._write([*entries, self._new_entry(pack, fields)])

        try:
            return copy_tool_to_part(self._paths, tool_pack, today=self._today(), shelf_write=write_entry)
        except PackError as error:
            raise ShelfRefused(409, "not_copied", str(error)) from error

    def add_from_example(self, body: Mapping[str, Any], example: str) -> str:
        """Make my own copy of the spare-part Example_Pack (Requirement 21.12): copy its three files into the next free
        Part_Pack and write the new Shelf_Entry, as Add does.

        The fields are those of Add, and the safety answer is required (the page asks the question with no answer
        chosen). The new folder is removed again when the entry cannot be written.
        """
        with self._lock:
            entries = self._load()
            fields = validate_new(body)

            def write_entry(pack: str) -> None:
                self._write([*entries, self._new_entry(pack, fields)])

            try:
                return copy_example_to_pack(self._paths, example, today=self._today(), after=write_entry)
            except PackError as error:
                raise ShelfRefused(409, "not_copied", str(error)) from error

    def _change(self, pack: str, change: Callable[[ShelfEntry], ShelfEntry]) -> ShelfEntry:
        with self._lock:
            entries = self._load()
            index = self._index(entries, pack)
            updated = change(entries[index])
            if updated != entries[index]:
                entries[index] = updated
                self._write(entries)
            return updated

    def edit(self, pack: str, body: Mapping[str, Any]) -> ShelfEntry:
        """Change only the fields the request names (Requirement 8.8); every other field and entry stays as it was."""
        with self._lock:
            self._load()
            changes = validate_edit(body)
            return self._change(pack, lambda entry: replace(entry, **changes))

    def take_one(self, pack: str) -> ShelfEntry:
        """Lower the in-stock quantity by 1 when it is above 0 (Requirement 8.9, D7)."""

        def take(entry: ShelfEntry) -> ShelfEntry:
            if entry.in_stock <= 0:
                raise ShelfRefused(409, "none_in_stock", MSG_NONE_IN_STOCK)
            return replace(entry, in_stock=entry.in_stock - 1)

        return self._change(pack, take)

    def delete(self, pack: str, confirm: object) -> None:
        """Remove the entry, then its Photo file; keep the Part_Pack and the Print_Log (Requirement 8.10).

        ``confirm`` must be ``True`` (the page asks first).
        """
        with self._lock:
            entries = self._load()
            index = self._index(entries, pack)
            if confirm is not True:
                raise _bad(MSG_CONFIRM_DELETE)
            gone = entries.pop(index)
            self._write(entries)
            workshop_photos.remove_photo(self._paths.photos, gone.photo)

    def set_safety(self, pack: str, value: object, confirm: object = None) -> ShelfEntry:
        """Set or clear the Safety_Critical flag (Requirements 11.4, 11.5, D5).

        ``True`` is one step. Clearing needs ``confirm`` equal to the entry's name after trimming both and ignoring
        letter case; then one line with the date goes into the Part_Pack's ``notes.md`` and the flag into
        ``shelf.json`` through the two-file write, so neither changes alone.
        """
        flag = _safety(value)
        with self._lock:
            entries = self._load()
            index = self._index(entries, pack)
            entry = entries[index]
            if flag:
                if not entry.safety_critical:
                    entries[index] = replace(entry, safety_critical=True)
                    self._write(entries)
                return entries[index]
            if not isinstance(confirm, str) or confirm.strip().casefold() != entry.name.strip().casefold():
                raise ShelfRefused(400, "confirm_mismatch", MSG_CONFIRM_NAME)
            folder = pack_dir(self._paths, pack)
            if folder is None:
                raise ShelfRefused(404, "no_such_pack", MSG_NO_PACK)
            notes_path = folder / "notes.md"
            try:
                notes = read_bounded(notes_path)
            except FileNotFoundError:
                notes = b""
            except OSError as error:
                get_logger().error("notes.md cannot be read: %s", error.__class__.__name__)
                raise ShelfRefused(500, "write_failed", MSG_NOT_SAVED) from error
            line = f"- {self._today().isoformat()}: the person cleared the safety-critical flag in ShapeIn3D Workshop."
            entries[index] = replace(entry, safety_critical=False)
            try:
                write_two_files(
                    notes_path,
                    _notes_with_line(notes, line),
                    self.path,
                    shelf_document(entries),
                    replace=self._replace,
                )
            except TwoFileWriteError as error:
                get_logger().error("the safety flag could not be cleared: rolled_back=%s", error.rolled_back)
                raise ShelfRefused(
                    500, "write_failed", MSG_NOT_SAVED if error.rolled_back else MSG_NOT_SAVED_BOTH
                ) from error
            return entries[index]

    def attach_photo(self, pack: str, make_photo: Callable[[], str]) -> ShelfEntry:
        """Point the entry at a new Photo and remove the old one afterwards (Requirement 2.6).

        ``make_photo`` saves the file and returns its name; it runs only when the shelf can be read and the entry
        exists. When the entry cannot be written the new file is removed again.
        """
        with self._lock:
            entries = self._load()
            index = self._index(entries, pack)
            old = entries[index].photo
            name = make_photo()
            entries[index] = replace(entries[index], photo=name)
            try:
                self._write(entries)
            except BaseException:
                workshop_photos.remove_photo(self._paths.photos, name)
                raise
            if old is not None and old != name:
                workshop_photos.remove_photo(self._paths.photos, old)
            return entries[index]
