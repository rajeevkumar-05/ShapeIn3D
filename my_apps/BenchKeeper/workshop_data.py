"""The Printer_List, the default Material densities and the ``catalogue/`` entries, read from their files.

Standard library plus ``workshop_files`` and ``workshop_settings``. ``Assets/printers.json`` and
``Assets/materials.json`` are read once at start (D11, D12); the catalogue is read when asked.
"""

from __future__ import annotations

import datetime
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import workshop_files
import workshop_settings as settings_model


class DataFileError(Exception):
    """A data file cannot be read as a whole (missing, too large, not strict JSON or not in its form)."""


def _number(value: object) -> float | None:
    """A finite real number (not a bool), or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _is_date(value: object) -> bool:
    if not isinstance(value, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_https(value: object) -> bool:
    return isinstance(value, str) and value.startswith("https://") and len(value) > len("https://")


def _read_document(path: str | os.PathLike[str], list_key: str) -> tuple[dict[str, Any], list[Any]]:
    try:
        document = workshop_files.parse_strict_json(workshop_files.read_bounded(path))
    except (OSError, workshop_files.StrictJSONError) as error:
        raise DataFileError(f"{Path(path).name} cannot be read") from error
    if not isinstance(document, dict) or document.get("format") != 1 or isinstance(document.get("format"), bool):
        raise DataFileError(f"{Path(path).name} is not in its usual form")
    entries = document.get(list_key)
    if not isinstance(entries, list):
        raise DataFileError(f"{Path(path).name} is not in its usual form")
    return document, entries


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
    #: A typical filament use per hour for this kind of printer. It is an estimate, not a measured or published figure;
    #: the person can change it in Settings. None when the list gives no estimate.
    grams_per_hour: float | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "maker": self.maker,
            "model": self.model,
            "bed": list(self.bed),
            "nozzle": self.nozzle,
            "source": self.source,
            "read": self.read,
            "gramsPerHour": self.grams_per_hour,
            "gramsPerHourIsEstimate": self.grams_per_hour is not None,
        }


def parse_list_printer(entry: object) -> ListPrinter | None:
    """A complete, sourced entry as a ``ListPrinter``, or None when any field is missing or wrong."""
    if not isinstance(entry, dict):
        return None
    texts: dict[str, str] = {}
    for key in ("id", "maker", "model", "source", "read"):
        value = entry.get(key)
        if not isinstance(value, str) or not value.strip():
            return None
        texts[key] = value
    if not _is_https(texts["source"]) or not _is_date(texts["read"]):
        return None
    bed_raw = entry.get("bed")
    if not isinstance(bed_raw, list) or len(bed_raw) != 3:
        return None
    sides = [_number(v) for v in bed_raw]
    nozzle = _number(entry.get("nozzle"))
    if nozzle is None or nozzle <= 0 or any(s is None or s <= 0 for s in sides):
        return None
    x, y, z = (float(s or 0) for s in sides)
    grams = _number(entry.get("gramsPerHour"))
    if grams is not None and not settings_model.GRAMS_PER_HOUR_MIN <= grams <= settings_model.GRAMS_PER_HOUR_MAX:
        grams = None
    return ListPrinter(
        texts["id"], texts["maker"], texts["model"], (x, y, z), nozzle, texts["source"], texts["read"], grams
    )


def load_printer_list(path: str | os.PathLike[str]) -> list[ListPrinter]:
    """The valid printers of ``Assets/printers.json``, in file order, ids unique. Raises ``DataFileError``.

    A broken or repeated entry is left out and logged.
    """
    _, entries = _read_document(path, "printers")
    printers: list[ListPrinter] = []
    seen: set[str] = set()
    for entry in entries:
        printer = parse_list_printer(entry)
        if printer is None or printer.id in seen:
            workshop_files.log_event("printer_list_entry_left_out")
            continue
        seen.add(printer.id)
        printers.append(printer)
    return printers


# --- Default Materials -----------------------------------------------------------------------------------------------


def load_material_defaults(path: str | os.PathLike[str]) -> list[settings_model.Material]:
    """The default Materials of ``Assets/materials.json`` with ids ``m1``, ``m2``, ... Raises ``DataFileError``.

    Each entry needs a name, a density in range, an https source and a real read date; a broken or repeated entry is
    left out and logged. Every default has the file's fill and no price.
    """
    document, entries = _read_document(path, "materials")
    fill = document.get("fill", settings_model.DEFAULT_FILL)
    if _number(fill) is None or not settings_model.FILL_MIN <= float(fill) <= settings_model.FILL_MAX:
        raise DataFileError(f"{Path(path).name} is not in its usual form")
    materials: list[settings_model.Material] = []
    for entry in entries:
        material = _parse_default_material(entry, f"m{len(materials) + 1}", fill)
        if material is None or material.name.casefold() in {m.name.casefold() for m in materials}:
            workshop_files.log_event("material_default_left_out")
            continue
        materials.append(material)
    return materials


def _parse_default_material(entry: object, material_id: str, fill: float) -> settings_model.Material | None:
    if not isinstance(entry, dict):
        return None
    name, density = entry.get("name"), _number(entry.get("density"))
    source, read = entry.get("densitySource"), entry.get("densityRead")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= settings_model.MATERIAL_NAME_MAX:
        return None
    if density is None or not settings_model.DENSITY_MIN <= density <= settings_model.DENSITY_MAX:
        return None
    if not _is_https(source) or not _is_date(read):
        return None
    return settings_model.Material(material_id, name.strip(), entry["density"], str(source), str(read), None, fill)


# --- catalogue/ ------------------------------------------------------------------------------------------------------

_CATALOGUE_NAME_RE = re.compile(r"(?:PH|BD|EV)[1-9][0-9]*_[a-z0-9_]+\.json")


def load_catalogue(folder: str | os.PathLike[str]) -> list[dict[str, Any]]:
    """The ``catalogue/`` entries as ``{id, label, shape, sizes, source}``, ordered by id. Raises ``DataFileError``.

    ``sizes`` is ``{"size": [l, w, h]}`` for a box and ``{"diameter": d, "height": h}`` for a cylinder. A file that
    does not follow the catalogue's format is left out and logged.
    """
    try:
        names = sorted(n for n in os.listdir(folder) if _CATALOGUE_NAME_RE.fullmatch(n))
    except OSError as error:
        raise DataFileError("the catalogue cannot be read") from error
    entries: list[dict[str, Any]] = []
    for name in names:
        entry = _catalogue_entry(Path(folder) / name)
        if entry is None:
            workshop_files.log_event("catalogue_entry_left_out")
            continue
        entries.append(entry)
    return entries


def _catalogue_entry(path: Path) -> dict[str, Any] | None:
    try:
        raw = workshop_files.parse_strict_json(workshop_files.read_bounded(path))
    except (OSError, workshop_files.StrictJSONError):
        return None
    if not isinstance(raw, dict) or raw.get("id") != path.stem:
        return None
    label, shape, source = raw.get("label"), raw.get("shape"), raw.get("source")
    if not isinstance(label, str) or not label.strip() or not _is_https(source):
        return None
    sizes: dict[str, Any]
    if shape == "box":
        size = raw.get("size")
        if not isinstance(size, list) or len(size) != 3 or any((_number(v) or 0) <= 0 for v in size):
            return None
        sizes = {"size": list(size)}
    elif shape == "cylinder":
        if any((_number(raw.get(k)) or 0) <= 0 for k in ("diameter", "height")):
            return None
        sizes = {"diameter": raw["diameter"], "height": raw["height"]}
    else:
        return None
    return {"id": path.stem, "label": label, "shape": shape, "sizes": sizes, "source": source}
