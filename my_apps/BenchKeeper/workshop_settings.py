"""The Settings_File model: one validator per item, the per-item save and the Setup_Checklist state.

Standard library plus ``workshop_files``. ``workshop.json`` has one writer, the server, under one lock. A save reads
the current file, replaces one item, validates the whole result and writes it through a temporary file. A refused
value leaves the file byte for byte as it was. A file that is missing, unreadable or not in its usual form shows the
Setup_Checklist; it is renamed to ``workshop.json.broken-<time>`` only when the first new save is written (D11).
"""

from __future__ import annotations

import datetime
import json
import math
import os
import re
import threading
import unicodedata
from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import workshop_files

FORMAT = 1
ITEMS: tuple[str, ...] = ("name", "currency", "printers", "materials", "machine")

# --- Ranges (Requirements 3.2 to 3.7) --------------------------------------------------------------------------------

NAME_MAX = 80
CURRENCY_MAX = 5
DEFAULT_CURRENCY = "\u20b9"  # the rupee sign
PRINTER_NAME_MAX = 80
BED_MIN_MM = 50.0
BED_MAX_MM = 1000.0
NOZZLE_MIN_MM = 0.1
NOZZLE_MAX_MM = 2.0
GRAMS_PER_HOUR_MIN = 0.1
GRAMS_PER_HOUR_MAX = 1000.0
MATERIAL_NAME_MAX = 40
DENSITY_MIN = 0.5
DENSITY_MAX = 3.0
FILL_MIN = 0.05
FILL_MAX = 1.0
DEFAULT_FILL = 0.5
THE_PERSON = "the person"

PRINTER_ID_RE = re.compile(r"p[1-9][0-9]*")
MATERIAL_ID_RE = re.compile(r"m[1-9][0-9]*")
LIST_ID_RE = re.compile(r"[a-z0-9][a-z0-9\-]{0,79}")

MSG_UNREADABLE = (
    "BenchKeeper's settings could not be read. Fill in the setup checklist; the old file is kept until you save."
)
MSG_WELCOME = "Welcome! Fill in the setup checklist to start."
MSG_ONE_VALUE = "Send one value for this setting."
MSG_NO_ITEM = "There is no such setting."
MSG_ADD_PRINTER = "Add at least one printer."

Number = int | float


class SettingError(ValueError):
    """A value is outside its range; the message is a Plain_Message that names the allowed range."""


# --- The model --------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Printer:
    """A Workshop_Printer. ``source`` is a Printer_List id or ``"the person"``."""

    id: str
    name: str
    bed: tuple[Number, Number, Number]
    nozzle: Number
    grams_per_hour: Number | None
    source: str


@dataclass(frozen=True)
class Material:
    """A Material. ``density_source`` is an https URL (with ``density_read`` its date) or ``"the person"`` for both."""

    id: str
    name: str
    density: Number
    density_source: str
    density_read: str
    price_per_kg: Number | None
    fill: Number


@dataclass(frozen=True)
class Settings:
    """The whole Settings_File. ``name`` is None until it is saved."""

    name: str | None
    currency: str
    printers: tuple[Printer, ...]
    materials: tuple[Material, ...]
    machine_cost_per_hour: Number | None
    saved: tuple[str, ...]


def default_settings(materials: Sequence[Material] = ()) -> Settings:
    """What BenchKeeper uses before anything is saved: no name, the default Currency, the default Materials."""
    return Settings(None, DEFAULT_CURRENCY, (), tuple(materials), None, ())


# --- Value checks ------------------------------------------------------------------------------------------------------


def _number(value: object) -> Number | None:
    """A finite JSON number (not a bool, not a string), or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        if not math.isfinite(float(value)):
            return None
    except OverflowError:
        return None
    return value


def _in_range(value: object, low: float, high: float | None, message: str) -> Number:
    number = _number(value)
    if number is None or number < low or (high is not None and number > high):
        raise SettingError(message)
    return number


def _text(value: object, longest: int, message: str) -> str:
    """A string of 1 to ``longest`` characters after trimming, with no control character."""
    if not isinstance(value, str):
        raise SettingError(message)
    text = value.strip()
    if not 1 <= len(text) <= longest or any(unicodedata.category(c) in ("Cc", "Cs") for c in text):
        raise SettingError(message)
    return text


def _is_date(value: object) -> bool:
    if not isinstance(value, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _fmt(number: float) -> str:
    return f"{number:g}"


def _keys(raw: object, allowed: Collection[str], required: Collection[str], message: str) -> dict[str, Any]:
    if not isinstance(raw, dict) or not set(required) <= set(raw) <= set(allowed):
        raise SettingError(message)
    return raw


def _unique_ids(ids: Sequence[str]) -> bool:
    return len(set(ids)) == len(ids)


# --- One validator per item ------------------------------------------------------------------------------------------


def validate_name(value: object) -> str:
    return _text(value, NAME_MAX, f"The workshop name must be 1 to {NAME_MAX} characters, with no control characters.")


def validate_currency(value: object) -> str:
    return _text(
        value, CURRENCY_MAX, f"The currency must be 1 to {CURRENCY_MAX} characters, with no control characters."
    )


def validate_machine(value: object) -> Number | None:
    """The machine cost per hour: 0 or more, or None (not set)."""
    if value is None:
        return None
    return _in_range(value, 0, None, "The machine cost per hour must be a number, 0 or more, or left not set.")


def _printer_message() -> str:
    return (
        f"A printer needs a name of 1 to {PRINTER_NAME_MAX} characters, a bed of three sides each "
        f"{_fmt(BED_MIN_MM)} to {_fmt(BED_MAX_MM)} mm, a nozzle of {_fmt(NOZZLE_MIN_MM)} to {_fmt(NOZZLE_MAX_MM)} mm "
        f"and grams per hour of {_fmt(GRAMS_PER_HOUR_MIN)} to {_fmt(GRAMS_PER_HOUR_MAX)} or not set."
    )


def _assign_ids(raw_items: Sequence[object], pattern: re.Pattern[str], letter: str, message: str) -> list[object]:
    """Give each item without an ``id`` the next free one (one above the highest in use); keep the ones it has."""
    used: list[int] = []
    for item in raw_items:
        if isinstance(item, dict) and isinstance(item.get("id"), str) and pattern.fullmatch(item["id"]):
            used.append(int(item["id"][1:]))
    highest = max(used, default=0)
    result: list[object] = []
    for item in raw_items:
        if not isinstance(item, dict):
            raise SettingError(message)
        if "id" in item:
            result.append(item)
            continue
        highest += 1
        result.append({**item, "id": f"{letter}{highest}"})
    return result


def validate_printers(value: object, printer_ids: Collection[str] | None = None) -> tuple[Printer, ...]:
    """The list of Workshop_Printers. ``printer_ids`` are the Printer_List ids that ``from`` may name (None: any text)."""
    message = _printer_message()
    if not isinstance(value, list):
        raise SettingError(message)
    allowed = {"id", "name", "bed", "nozzle", "gramsPerHour", "from"}
    printers: list[Printer] = []
    for raw in _assign_ids(value, PRINTER_ID_RE, "p", message):
        entry = _keys(raw, allowed, allowed, message)
        printer_id = entry["id"]
        if not isinstance(printer_id, str) or PRINTER_ID_RE.fullmatch(printer_id) is None:
            raise SettingError(message)
        bed_raw = entry["bed"]
        if not isinstance(bed_raw, list) or len(bed_raw) != 3:
            raise SettingError(message)
        bed = [_in_range(side, BED_MIN_MM, BED_MAX_MM, message) for side in bed_raw]
        nozzle = _in_range(entry["nozzle"], NOZZLE_MIN_MM, NOZZLE_MAX_MM, message)
        grams = entry["gramsPerHour"]
        if grams is not None:
            grams = _in_range(grams, GRAMS_PER_HOUR_MIN, GRAMS_PER_HOUR_MAX, message)
        source = entry["from"]
        known = source in printer_ids if printer_ids is not None else LIST_ID_RE.fullmatch(str(source)) is not None
        if not isinstance(source, str) or not (source == THE_PERSON or known):
            raise SettingError(message)
        printers.append(
            Printer(printer_id, _text(entry["name"], PRINTER_NAME_MAX, message), (bed[0], bed[1], bed[2]), nozzle, grams, source)
        )
    if not _unique_ids([p.id for p in printers]):
        raise SettingError(message)
    return tuple(printers)


def _material_message() -> str:
    return (
        f"A material needs a name of 1 to {MATERIAL_NAME_MAX} characters that no other material has, a density of "
        f"{_fmt(DENSITY_MIN)} to {_fmt(DENSITY_MAX)} g/cm\u00b3, a price per kg of 0 or more or not set, and a fill "
        f"of {_fmt(FILL_MIN)} to {_fmt(FILL_MAX)}."
    )


def validate_materials(value: object) -> tuple[Material, ...]:
    """The list of Materials. Names are unique ignoring case; a density comes from an https page or from the person."""
    message = _material_message()
    if not isinstance(value, list):
        raise SettingError(message)
    allowed = {"id", "name", "density", "densitySource", "densityRead", "pricePerKg", "fill"}
    materials: list[Material] = []
    for raw in _assign_ids(value, MATERIAL_ID_RE, "m", message):
        entry = _keys(raw, allowed, allowed, message)
        material_id = entry["id"]
        if not isinstance(material_id, str) or MATERIAL_ID_RE.fullmatch(material_id) is None:
            raise SettingError(message)
        density = _in_range(entry["density"], DENSITY_MIN, DENSITY_MAX, message)
        source, read = entry["densitySource"], entry["densityRead"]
        from_person = source == THE_PERSON and read == THE_PERSON
        from_page = isinstance(source, str) and source.startswith("https://") and len(source) > 8 and _is_date(read)
        if not (from_person or from_page):
            raise SettingError(message)
        price = entry["pricePerKg"]
        if price is not None:
            price = _in_range(price, 0, None, message)
        fill = _in_range(entry["fill"], FILL_MIN, FILL_MAX, message)
        materials.append(
            Material(material_id, _text(entry["name"], MATERIAL_NAME_MAX, message), density, source, read, price, fill)
        )
    if not _unique_ids([m.id for m in materials]) or not _unique_ids([m.name.casefold() for m in materials]):
        raise SettingError(message)
    return tuple(materials)


# --- Document <-> Settings -------------------------------------------------------------------------------------------


def settings_to_document(settings: Settings) -> dict[str, Any]:
    """The ``workshop.json`` content of ``settings``."""
    return {
        "format": FORMAT,
        "name": settings.name,
        "currency": settings.currency,
        "printers": [
            {
                "id": p.id,
                "name": p.name,
                "bed": list(p.bed),
                "nozzle": p.nozzle,
                "gramsPerHour": p.grams_per_hour,
                "from": p.source,
            }
            for p in settings.printers
        ],
        "materials": [
            {
                "id": m.id,
                "name": m.name,
                "density": m.density,
                "densitySource": m.density_source,
                "densityRead": m.density_read,
                "pricePerKg": m.price_per_kg,
                "fill": m.fill,
            }
            for m in settings.materials
        ],
        "machineCostPerHour": settings.machine_cost_per_hour,
        "setup": {"saved": list(settings.saved)},
    }


def parse_settings(document: object, printer_ids: Collection[str] | None = None) -> Settings:
    """The Settings of a ``workshop.json`` document. Raises ``SettingError`` when it is not in its usual form."""
    top = {"format", "name", "currency", "printers", "materials", "machineCostPerHour", "setup"}
    doc = _keys(document, top, top, MSG_UNREADABLE)
    if doc["format"] != FORMAT or isinstance(doc["format"], bool):
        raise SettingError(MSG_UNREADABLE)
    setup = _keys(doc["setup"], {"saved"}, {"saved"}, MSG_UNREADABLE)
    saved = setup["saved"]
    if (
        not isinstance(saved, list)
        or any(not isinstance(i, str) or i not in ITEMS for i in saved)
        or len(set(saved)) != len(saved)
        or list(saved) != [i for i in ITEMS if i in saved]
    ):
        raise SettingError(MSG_UNREADABLE)
    name = doc["name"]
    if name is None:
        if "name" in saved:
            raise SettingError(MSG_UNREADABLE)
    else:
        name = validate_name(name)
        if name != doc["name"]:
            raise SettingError(MSG_UNREADABLE)
    return Settings(
        name,
        validate_currency(doc["currency"]),
        validate_printers(doc["printers"], printer_ids),
        validate_materials(doc["materials"]),
        validate_machine(doc["machineCostPerHour"]),
        tuple(saved),
    )


# --- The store ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SettingsRead:
    """What the file holds. ``status`` is ``ok``, ``missing`` or ``unreadable``; ``settings`` are the defaults unless ok."""

    settings: Settings
    status: str

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def setup_state(read: SettingsRead) -> dict[str, Any]:
    """The Setup_Checklist: which items are saved, whether it is finished and, if the file is no good, the message.

    It is finished when all five items are saved and at least one Workshop_Printer exists (Requirement 3.1, 3.13).
    """
    settings = read.settings
    done = {item: item in settings.saved for item in ITEMS}
    finished = read.ok and all(done.values()) and len(settings.printers) >= 1
    return {
        "finished": finished,
        "saved": list(settings.saved),
        "items": done,
        "hasPrinter": len(settings.printers) >= 1,
        "message": None if read.ok else MSG_WELCOME if read.status == "missing" else MSG_UNREADABLE,
    }


class SettingsStore:
    """``workshop.json`` under one lock. ``materials`` are the defaults used until the Materials item is saved."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        *,
        materials: Sequence[Material] = (),
        printer_ids: Collection[str] | None = None,
        lock: AbstractContextManager[Any] | None = None,
        now: Callable[[], datetime.datetime] = datetime.datetime.now,
    ) -> None:
        self._path = Path(path)
        self._defaults = default_settings(materials)
        self._printer_ids = printer_ids
        self._lock = lock if lock is not None else threading.RLock()
        self._now = now

    @property
    def path(self) -> Path:
        return self._path

    def read(self) -> SettingsRead:
        """The settings, or the defaults with a ``missing`` or ``unreadable`` status (the file is never touched)."""
        with self._lock:
            return self._read()

    def _read(self) -> SettingsRead:
        try:
            data = workshop_files.read_bounded(self._path)
        except FileNotFoundError:
            return SettingsRead(self._defaults, "missing")
        except OSError:
            workshop_files.log_event("settings_unreadable", reason="read_error")
            return SettingsRead(self._defaults, "unreadable")
        try:
            return SettingsRead(parse_settings(workshop_files.parse_strict_json(data), self._printer_ids), "ok")
        except (workshop_files.StrictJSONError, SettingError):
            workshop_files.log_event("settings_unreadable", reason="not_usual_form")
            return SettingsRead(self._defaults, "unreadable")

    def validate_item(self, item: str, value: object) -> Settings:
        """The current settings with ``item`` replaced by ``value`` (checked), without writing anything."""
        if item not in ITEMS:
            raise SettingError(MSG_NO_ITEM)
        with self._lock:
            return self._replaced(self._read().settings, item, value)

    def _replaced(self, base: Settings, item: str, value: object) -> Settings:
        if item == "name":
            changed = replace(base, name=validate_name(value))
        elif item == "currency":
            changed = replace(base, currency=validate_currency(value))
        elif item == "printers":
            printers = validate_printers(value, self._printer_ids)
            if not printers:
                raise SettingError(MSG_ADD_PRINTER)
            changed = replace(base, printers=printers)
        elif item == "materials":
            changed = replace(base, materials=validate_materials(value))
        elif item == "machine":
            changed = replace(base, machine_cost_per_hour=validate_machine(value))
        else:
            raise SettingError(MSG_NO_ITEM)
        saved = tuple(i for i in ITEMS if i in base.saved or i == item)
        return replace(changed, saved=saved)

    def save_item(self, item: str, value: object) -> SettingsRead:
        """Replace one item and write the file. Raises ``SettingError`` (file untouched) or ``OSError`` (write failed)."""
        if item not in ITEMS:
            raise SettingError(MSG_NO_ITEM)
        with self._lock:
            current = self._read()
            updated = self._replaced(current.settings, item, value)
            # The whole result is validated again, as it will be read back.
            parse_settings(json.loads(json.dumps(settings_to_document(updated))), self._printer_ids)
            payload = json.dumps(settings_to_document(updated), indent=2, allow_nan=False, ensure_ascii=False) + "\n"
            if current.status == "unreadable":
                self._keep_broken_file()
            self._path.parent.mkdir(parents=True, exist_ok=True)
            workshop_files.atomic_write(self._path, payload.encode("utf-8"))
            return SettingsRead(updated, "ok")

    def _keep_broken_file(self) -> None:
        """Rename the broken file to ``workshop.json.broken-<time>`` (the first save only; never earlier)."""
        stamp = self._now().strftime("%Y%m%d-%H%M%S")
        target = self._path.with_name(f"{self._path.name}.broken-{stamp}")
        number = 1
        while target.exists():
            number += 1
            target = self._path.with_name(f"{self._path.name}.broken-{stamp}-{number}")
        os.replace(self._path, target)


def summary(read: SettingsRead) -> Mapping[str, Any]:
    """The settings as the page needs them: the document plus the Setup_Checklist state."""
    return {"settings": settings_to_document(read.settings), "setup": setup_state(read)}
