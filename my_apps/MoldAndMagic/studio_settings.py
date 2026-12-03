"""The Studio_State, the Printer_List, the Printer_File and the welcome checklist.

Standard library plus ``studio_files`` and ``studio_paths``. The Studio_State has one writer, the server, under its
own lock; the Launcher only reads it.
"""

from __future__ import annotations

import datetime
import json
import math
import os
import threading
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import studio_files
from studio_paths import is_pack_name

STATE_FORMAT = 1

# --- Printer limits (Requirement 13.7, 13.8) -------------------------------------------------------------------------

BED_MIN_MM = 50.0
BED_MAX_MM = 1000.0
NOZZLE_MIN_MM = 0.1
NOZZLE_MAX_MM = 2.0

DEFAULT_BED: tuple[float, float, float] = (220, 220, 250)
DEFAULT_NOZZLE = 0.4
DEFAULT_MODEL = "the design interview's default printer"
DEFAULT_SOURCE = "the design interview's default"
CUSTOM_MODEL = "a printer not in the list"
CUSTOM_SOURCE = "the person"

RANGES_TEXT = (
    f"Each bed side must be from {BED_MIN_MM:g} to {BED_MAX_MM:g} mm, "
    f"and the nozzle from {NOZZLE_MIN_MM:g} to {NOZZLE_MAX_MM:g} mm."
)

#: The Printer_List needs at least this many printers from at least this many makers (Requirement 13.10).
MIN_PRINTERS = 6
MIN_MAKERS = 2


class PrinterError(ValueError):
    """A printer choice cannot be saved; the message is in plain words."""


def _number(value: object) -> float | None:
    """A finite real number (not a bool), or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


# --- Studio_State ----------------------------------------------------------------------------------------------------

_WELCOME_FLAGS = ("kiroLogin", "finished", "skipped")
_THEMES = ("system", "light", "dark")
#: Themes that were removed, and the theme a saved one is read as.
_OLD_THEMES = {"spooky": "dark"}


def saved_theme(value: object) -> str | None:
    """A saved theme as one of the current themes: a removed one maps to its replacement, anything else is None."""
    if isinstance(value, str):
        value = _OLD_THEMES.get(value, value)
    return value if value in _THEMES else None


def _clean_state(raw: object) -> dict[str, Any]:
    """Keep only the parts of a loaded state that have the right shape; everything else is dropped."""
    state: dict[str, Any] = {"format": STATE_FORMAT}
    if not isinstance(raw, dict) or raw.get("format") != STATE_FORMAT:
        return state
    server = raw.get("server")
    if isinstance(server, dict):
        state["server"] = dict(server)
    welcome = raw.get("welcome")
    if isinstance(welcome, dict):
        state["welcome"] = {k: welcome[k] for k in _WELCOME_FLAGS if isinstance(welcome.get(k), bool)}
    if isinstance(raw.get("lastPack"), str):
        state["lastPack"] = raw["lastPack"]
    theme = saved_theme(raw.get("theme"))
    if theme is not None:
        state["theme"] = theme
    if isinstance(raw.get("decorations"), bool):
        state["decorations"] = raw["decorations"]
    if isinstance(raw.get("slicer"), str):
        state["slicer"] = raw["slicer"]
    return state


def load_state(path: str | os.PathLike[str]) -> dict[str, Any]:
    """The Studio_State at ``path``. A missing or broken file counts as empty (a broken one is logged)."""
    try:
        data = studio_files.read_bounded(path)
    except FileNotFoundError:
        return {"format": STATE_FORMAT}
    except OSError:
        studio_files.log_event("state_unreadable", reason="read_error")
        return {"format": STATE_FORMAT}
    try:
        return _clean_state(studio_files.parse_strict_json(data))
    except studio_files.StrictJSONError:
        studio_files.log_event("state_unreadable", reason="not_json")
        return {"format": STATE_FORMAT}


class StudioState:
    """The Studio_State file, read and written under one lock, each write atomic."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self._path

    def read(self) -> dict[str, Any]:
        with self._lock:
            return load_state(self._path)

    def update(self, change: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        """Load the state, let ``change`` edit it, write it atomically and return it."""
        with self._lock:
            state = load_state(self._path)
            change(state)
            state = _clean_state(state)
            payload = json.dumps(state, indent=2, sort_keys=True, allow_nan=False) + "\n"
            self._path.parent.mkdir(parents=True, exist_ok=True)
            studio_files.atomic_write(self._path, payload.encode("utf-8"))
            return state

    def set_server(self, server: Mapping[str, Any]) -> dict[str, Any]:
        return self.update(lambda s: s.__setitem__("server", dict(server)))

    def clear_server(self) -> dict[str, Any]:
        return self.update(lambda s: s.pop("server", None) and None)

    def set_last_pack(self, name: str) -> dict[str, Any]:
        return self.update(lambda s: s.__setitem__("lastPack", name))

    def set_theme(self, theme: str) -> dict[str, Any]:
        if theme not in _THEMES:
            raise ValueError("theme is system, light or dark")
        return self.update(lambda s: s.__setitem__("theme", theme))

    def set_decorations(self, on: bool) -> dict[str, Any]:
        if not isinstance(on, bool):
            raise ValueError("decorations is true or false")
        return self.update(lambda s: s.__setitem__("decorations", on))

    def set_slicer(self, slicer: str) -> dict[str, Any]:
        return self.update(lambda s: s.__setitem__("slicer", slicer))

    def set_welcome(self, **flags: bool) -> dict[str, Any]:
        for key in flags:
            if key not in _WELCOME_FLAGS:
                raise ValueError(f"unknown welcome flag {key!r}")

        def change(state: dict[str, Any]) -> None:
            state.setdefault("welcome", {}).update(flags)

        return self.update(change)


def reopen_pack(last_pack: object, packs: Collection[str]) -> str | None:
    """The pack the page reopens (Requirement 1.11): ``last_pack`` when it is a pack name that exists, else None.

    None means the Objects_List.
    """
    if is_pack_name(last_pack) and last_pack in packs:
        return str(last_pack)
    return None


# --- Printer_List ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ListPrinter:
    id: str
    maker: str
    model: str
    bed: tuple[float, float, float]
    nozzle: float
    source: str
    read: str


def _is_date(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def parse_list_printer(entry: object) -> ListPrinter | None:
    """A complete, sourced entry as a ``ListPrinter``, or None when any field is missing or wrong."""
    if not isinstance(entry, dict):
        return None
    texts = {}
    for key in ("id", "maker", "model", "source", "read"):
        value = entry.get(key)
        if not isinstance(value, str) or not value.strip():
            return None
        texts[key] = value
    if not texts["source"].startswith("https://") or not _is_date(texts["read"]):
        return None
    bed_raw = entry.get("bed")
    if not isinstance(bed_raw, list) or len(bed_raw) != 3:
        return None
    sides = [_number(v) for v in bed_raw]
    nozzle = _number(entry.get("nozzle"))
    if nozzle is None or nozzle <= 0 or any(s is None or s <= 0 for s in sides):
        return None
    bed = (float(sides[0] or 0), float(sides[1] or 0), float(sides[2] or 0))
    return ListPrinter(texts["id"], texts["maker"], texts["model"], bed, nozzle, texts["source"], texts["read"])


def load_printer_list(path: str | os.PathLike[str]) -> list[ListPrinter]:
    """The valid printers of ``Assets/printers.json``, in file order, ids unique. Broken entries are left out and logged."""
    try:
        document = studio_files.parse_strict_json(studio_files.read_bounded(path))
    except (OSError, studio_files.StrictJSONError):
        studio_files.log_event("printer_list_unreadable")
        return []
    entries = document.get("printers") if isinstance(document, dict) and document.get("format") == 1 else None
    if not isinstance(entries, list):
        studio_files.log_event("printer_list_unreadable")
        return []
    printers: list[ListPrinter] = []
    seen: set[str] = set()
    for entry in entries:
        printer = parse_list_printer(entry)
        if printer is None or printer.id in seen:
            studio_files.log_event("printer_list_entry_left_out")
            continue
        seen.add(printer.id)
        printers.append(printer)
    return printers


def printer_list_is_complete(printers: list[ListPrinter]) -> bool:
    """At least 6 printers from at least 2 makers (Requirement 13.10)."""
    return len(printers) >= MIN_PRINTERS and len({p.maker for p in printers}) >= MIN_MAKERS


# --- Printer_File ----------------------------------------------------------------------------------------------------


def _today() -> str:
    return datetime.date.today().isoformat()


def _number_text(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


def _printer_document(
    maker: str | None, model: str, bed: tuple[float, float, float], nozzle: float, source: str, date: str
) -> dict[str, Any]:
    document: dict[str, Any] = {}
    if maker is not None:
        document["maker"] = maker
    document.update(
        {
            "model": model,
            "bed": [_number_text(v) for v in bed],
            "nozzle": _number_text(nozzle),
            "source": source,
            "date": date,
        }
    )
    return document


def list_printer_document(printer: ListPrinter, date: str | None = None) -> dict[str, Any]:
    """The Printer_File content for a printer of the list."""
    return _printer_document(printer.maker, printer.model, printer.bed, printer.nozzle, printer.source, date or _today())


def custom_printer_document(bed: object, nozzle: object, date: str | None = None) -> dict[str, Any]:
    """The Printer_File content for "My printer is not in the list". Raises ``PrinterError`` outside the ranges."""
    if not isinstance(bed, (list, tuple)) or len(bed) != 3:
        raise PrinterError(f"Give the bed as three sizes: length, width and height. {RANGES_TEXT}")
    sides = [_number(v) for v in bed]
    nozzle_mm = _number(nozzle)
    if nozzle_mm is None or any(s is None for s in sides):
        raise PrinterError(f"Sizes must be numbers. {RANGES_TEXT}")
    if any(not BED_MIN_MM <= float(s or 0) <= BED_MAX_MM for s in sides):
        raise PrinterError(f"A bed side is out of range. {RANGES_TEXT}")
    if not NOZZLE_MIN_MM <= nozzle_mm <= NOZZLE_MAX_MM:
        raise PrinterError(f"The nozzle is out of range. {RANGES_TEXT}")
    bed_mm = (float(sides[0] or 0), float(sides[1] or 0), float(sides[2] or 0))
    return _printer_document(None, CUSTOM_MODEL, bed_mm, nozzle_mm, CUSTOM_SOURCE, date or _today())


def default_printer_document(date: str | None = None) -> dict[str, Any]:
    """The Printer_File content for "I don't know": 220 x 220 x 250 mm and a 0.4 mm nozzle."""
    return _printer_document(None, DEFAULT_MODEL, DEFAULT_BED, DEFAULT_NOZZLE, DEFAULT_SOURCE, date or _today())


def write_printer_file(path: str | os.PathLike[str], document: Mapping[str, Any]) -> None:
    """Write the Printer_File through a temporary file."""
    payload = json.dumps(dict(document), indent=2, allow_nan=False) + "\n"
    studio_files.atomic_write(path, payload.encode("utf-8"))


def printer_file_is_readable(path: str | os.PathLike[str]) -> bool:
    """True when the Printer_File holds a bed of three positive sizes and a positive nozzle."""
    try:
        document = studio_files.parse_strict_json(studio_files.read_bounded(path))
    except (OSError, studio_files.StrictJSONError):
        return False
    if not isinstance(document, dict):
        return False
    bed = document.get("bed")
    nozzle = _number(document.get("nozzle"))
    if not isinstance(bed, list) or len(bed) != 3 or nozzle is None or nozzle <= 0:
        return False
    return all((n := _number(v)) is not None and n > 0 for v in bed)


# --- Welcome checklist -----------------------------------------------------------------------------------------------

CHAT_STATES = (
    "NotFound",
    "Starting",
    "Ending",
    "Ready",
    "InTurn",
    "Cancelling",
    "Resecuring",
    "SignedOut",
    "Failed",
)
_CHAT_SIGNED_IN = {"Ready", "InTurn", "Cancelling", "Resecuring"}
_CHAT_CHECKING = {"Starting", "Ending"}


@dataclass(frozen=True)
class WelcomeItem:
    key: str
    ticked: bool
    #: "box" (the person ticks it), "checking" (spinner), "login" (show `kiro-cli login` and Start chat again),
    #: "reason" (show the Chat_Panel's reason and Start chat again) or "" for a plain item.
    action: str = ""


def kiro_login_item(chat_state: str, kiro_login_ticked: bool) -> WelcomeItem:
    """"Log in to Kiro" by the Chat_Bridge's phase (Requirements 13.4 and 13.12)."""
    if chat_state == "NotFound":
        return WelcomeItem("kiroLogin", bool(kiro_login_ticked), "box")
    if chat_state in _CHAT_CHECKING:
        return WelcomeItem("kiroLogin", False, "checking")
    if chat_state in _CHAT_SIGNED_IN:
        return WelcomeItem("kiroLogin", True)
    if chat_state == "SignedOut":
        return WelcomeItem("kiroLogin", False, "login")
    return WelcomeItem("kiroLogin", False, "reason")


def welcome_items(
    *, engine_ready: bool, page_loaded: bool, printer_readable: bool, chat_state: str, kiro_login_ticked: bool
) -> list[WelcomeItem]:
    """The 4 items of the welcome checklist, in order."""
    return [
        WelcomeItem("engine", bool(engine_ready)),
        WelcomeItem("studio", bool(page_loaded)),
        kiro_login_item(chat_state, kiro_login_ticked),
        WelcomeItem("printer", bool(printer_readable)),
    ]


def welcome_finished(items: list[WelcomeItem]) -> bool:
    """True once all four items are ticked at the same time."""
    return len(items) == 4 and all(item.ticked for item in items)


def welcome_visible(state: Mapping[str, Any], reopened: bool = False) -> bool:
    """The checklist shows when it is neither finished nor skipped, and whenever the person reopens it."""
    welcome = state.get("welcome") or {}
    return reopened or not (welcome.get("finished") or welcome.get("skipped"))
