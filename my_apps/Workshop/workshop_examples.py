"""The two Example_Packs and the Example_Shelf (D14, Requirement 21): finding them, their read-only view and Make my
own copy.

Standard library plus the Workshop's own modules. The two folders are found once, when the Workshop starts: the one
folder of ``examples/tools/`` named ``TL1_<name>`` and the one of ``examples/parts/`` named ``PT1_<name>``; anything
else there is ignored and logged. ``examples/example_shelf.json`` (the format of ``shelf.json``) is read once.

Nothing here writes a file in ``examples/``: the design goes through the BuildManager like a Pack's (its result is kept
in memory by SHA-256 only), and the checks and findings come from the committed ``report.txt``. The state is decided
from that Report and from the build, never from file times, which Git does not keep (Requirement 21.9). The
Watcher, HistoryKeeper, AutoChecker, Dashboard, Tools list, Parts shelf and Print_Log never see an Example_Pack.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from workshop_builds import (
    STATE_FAILED,
    STATE_QUEUED,
    STATE_READY,
    STATE_RUNNING,
    STATE_TOO_LARGE,
    BuildManager,
    BuildStatus,
    build_view,
    meshes_body,
)
from workshop_files import (
    DESIGN_READ_BYTES,
    StrictJSONError,
    get_logger,
    parse_strict_json,
    read_bounded,
    read_design_bytes,
)
from workshop_packs import PackError, copy_example_to_pack
from workshop_paths import PackKind, WorkshopPaths, example_dir
from workshop_report import (
    ParsedReport,
    Unreadable,
    build_marks,
    facts_from_design,
    non_panel_findings,
    parse_report,
    printer_note,
    status_findings,
)
from workshop_server import MSG_BAD_BODY, MSG_EXAMPLE_READ_ONLY
from workshop_shelf import ShelfEntry, ShelfStore, parse_shelf
from workshop_watcher import card_title

__all__ = [
    "EXAMPLE_LABEL",
    "ExamplePack",
    "ExampleRefused",
    "Examples",
    "no_longer_builds_text",
]

EXAMPLE_LABEL = "Example (read-only)"
PASSES_TEXT = "PASSES (example)"
NO_LONGER_BUILDS = "This example no longer builds"
#: How long Make my own copy waits for a build that is still running before it copies anyway (seconds).
COPY_BUILD_WAIT_S = 10.0

MSG_NO_VERSION = "There is no such version of this example."
MSG_CANT_SHOW = "The 3D view needs a design that can be read."
MSG_DESIGN_UNREADABLE = "the design file can't be read"
MSG_DESIGN_TOO_LARGE = "the design file is too large"
MSG_NO_PART_BUILT = "no part could be built"
MSG_REPORT_UNREADABLE = "The check result committed with this example can't be read"
MSG_NOT_CHECKED = "Not checked yet"

_NAME_RE: Mapping[PackKind, re.Pattern[str]] = {
    "tool": re.compile(r"TL1_[a-z0-9_]+"),
    "part": re.compile(r"PT1_[a-z0-9_]+"),
}
_SHA_RE = re.compile(r"[0-9a-f]{64}")


def no_longer_builds_text(reason: str) -> str:
    """``This example no longer builds: <reason>`` (Requirement 21.10)."""
    return f"{NO_LONGER_BUILDS}: {reason}"


class ExampleRefused(Exception):
    """A request that was not carried out, with the HTTP ``status``, a short ``code`` and a Plain_Message."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ExamplePack:
    """One Example_Pack: its name, its kind, its real folder and its title (the ``object`` of its ``answers.json``)."""

    name: str
    kind: PackKind
    folder: Path
    title: str


@dataclass(frozen=True)
class _Design:
    """The design file as read now: its bytes' SHA-256, the part names (for the colours) and the parsed JSON."""

    sha256: str
    part_names: tuple[str, ...]
    document: object


def _parse_design(data: bytes) -> tuple[tuple[str, ...], object]:
    """The part names and the parsed JSON of a design; a design that is not JSON has neither."""
    try:
        document = parse_strict_json(data)
    except StrictJSONError:
        return (), None
    parts = document.get("parts") if isinstance(document, dict) else None
    names: list[str] = []
    if isinstance(parts, Sequence) and not isinstance(parts, (str, bytes)):
        for part in parts:
            name = part.get("name") if isinstance(part, Mapping) else None
            if isinstance(name, str):
                names.append(name)
    return tuple(names), document


def _mark_json(mark: Any) -> dict[str, Any]:
    return {
        "rule": mark.rule,
        "title": mark.title,
        "mark": mark.state,
        "reason": mark.reason,
        "more": max(0, len(mark.details) - 1),
        "details": list(mark.details),
        "greyed": mark.greyed,
        "note": mark.note,
    }


def _shelf_json(entry: ShelfEntry) -> dict[str, Any]:
    return {
        "name": entry.name,
        "machine": entry.machine,
        "keep": entry.keep,
        "inStock": entry.in_stock,
        "costToBuy": entry.cost_to_buy,
        "safetyCritical": entry.safety_critical,
        "photo": entry.photo,
    }


class Examples:
    """The Example_Packs found at start, their read-only views and Make my own copy.

    ``builds`` is the app's BuildManager, ``shelf`` its ShelfStore (the one that writes the new Shelf_Entry of a copied
    part), ``saved_printers`` gives the Workshop_Printers as mappings with ``bed`` and ``nozzle`` for the fits_bed note.
    """

    def __init__(
        self,
        paths: WorkshopPaths,
        *,
        builds: BuildManager,
        shelf: ShelfStore,
        saved_printers: Callable[[], Sequence[Mapping[str, Any]]] | None = None,
        today: Callable[[], date] = date.today,
    ) -> None:
        self._paths = paths
        self._builds = builds
        self._shelf = shelf
        self._saved_printers = saved_printers
        self._today = today
        self._packs: dict[str, ExamplePack] = {}
        self._entry: ShelfEntry | None = None
        self._discover()

    # -- Finding them (once, at start) ----------------------------------------------------------------------------------

    def _discover(self) -> None:
        log = get_logger()
        places: tuple[tuple[PackKind, Path], ...] = (
            ("tool", self._paths.example_tools),
            ("part", self._paths.example_parts),
        )
        for kind, parent in places:
            pattern = _NAME_RE[kind]
            try:
                names = sorted(os.listdir(parent))
            except OSError:
                log.warning("the examples folder %s cannot be read", parent.name)
                continue
            found = [n for n in names if pattern.fullmatch(n) and example_dir(self._paths, n) is not None]
            for ignored in [n for n in names if n not in found[:1]]:
                log.info("ignored in examples/%ss: %s", kind, ignored)
            if not found:
                continue
            folder = example_dir(self._paths, found[0])
            if folder is None:
                continue
            self._packs[found[0]] = ExamplePack(found[0], kind, folder, self._title(folder, found[0]))
        part = next((p for p in self._packs.values() if p.kind == "part"), None)
        self._entry = self._read_shelf(part.name) if part is not None else None

    @staticmethod
    def _title(folder: Path, name: str) -> str:
        try:
            answers: object = parse_strict_json(read_bounded(folder / "answers.json"))
        except (OSError, StrictJSONError):
            answers = None
        return card_title(answers, name)

    def _read_shelf(self, part: str) -> ShelfEntry | None:
        """The Example_Shelf's entry of the spare-part example, or None when the file is missing or not in its form."""
        try:
            entries = parse_shelf(read_bounded(self._paths.examples / "example_shelf.json"))
        except Exception as error:  # noqa: BLE001 - a broken Example_Shelf only leaves the shelf details out
            get_logger().warning("example_shelf.json cannot be read: %s", error.__class__.__name__)
            return None
        return next((entry for entry in entries if entry.pack == part), None)

    # -- What the app asks ----------------------------------------------------------------------------------------------

    def has(self, name: object) -> bool:
        return isinstance(name, str) and name in self._packs

    def listing(self) -> list[dict[str, Any]]:
        """The Example_Packs as ``GET /api/examples`` lists them: the tool first, then the spare part."""
        ordered = sorted(self._packs.values(), key=lambda pack: pack.kind != "tool")
        return [{"name": p.name, "kind": p.kind, "title": p.title} for p in ordered]

    def shelf_entry(self, name: str) -> dict[str, Any] | None:
        """The Example_Shelf's entry of the spare-part example (name, machine, keep, stock, cost, flag, Photo)."""
        pack = self._packs.get(name)
        if pack is None or pack.kind != "part" or self._entry is None or self._entry.pack != name:
            return None
        return _shelf_json(self._entry)

    # -- The design and its build -----------------------------------------------------------------------------------------

    def _read_design(self, pack: ExamplePack) -> _Design | str:
        """The design as it is now, or the reason it cannot be used."""
        try:
            data = read_design_bytes(pack.folder / "design.json")
        except OSError:
            return MSG_DESIGN_UNREADABLE
        if len(data) >= DESIGN_READ_BYTES:
            return MSG_DESIGN_TOO_LARGE
        names, document = _parse_design(data)
        return _Design(hashlib.sha256(data).hexdigest(), names, document)

    def _ask_build(self, pack: ExamplePack, design: _Design) -> BuildStatus:
        return self._builds.request(
            design.sha256, pack.folder / "design.json", priority=True, part_names=design.part_names or None
        )

    @staticmethod
    def _failure(status: BuildStatus) -> str | None:
        """Why the build failed (Requirement 21.10), or None when it worked or is not finished."""
        if status.state == STATE_FAILED:
            return status.message or "the 3D view could not be made"
        if status.state != STATE_READY or status.payload is None:
            return None
        payload = status.payload
        if payload["notBuilt"]:
            first = payload["notBuilt"][0]
            return f"{first['name']}: {first['text']}"
        if payload["problems"]:
            return str(payload["problems"][0])
        if not payload["parts"]:
            return MSG_NO_PART_BUILT
        return None

    def _report(self, pack: ExamplePack) -> ParsedReport | Unreadable | None:
        """The committed Report, or None when there is none."""
        try:
            return parse_report(read_bounded(pack.folder / "report.txt"))
        except OSError:
            return None

    # -- The read-only view -----------------------------------------------------------------------------------------------

    def view(self, name: str, cost: Callable[[dict[str, Any]], dict[str, Any]]) -> dict[str, Any]:
        """``GET /api/examples/<example>``: the Object_View data of an Example_Pack, read-only.

        ``cost(build)`` gives the ``cost`` part for the build (the app's Cost_Estimate with the saved printer and
        material, or "not set"). The only offer is ``copy``; there is no History, no approval and no print action.
        """
        pack = self._packs[name]
        design = self._read_design(pack)
        report = self._report(pack)
        parsed = report if isinstance(report, ParsedReport) else None
        if isinstance(design, str):
            failure: str | None = design
            build: dict[str, Any] = build_view(BuildStatus(STATE_FAILED, None, MSG_CANT_SHOW), None)
            design_facts = facts_from_design(None)
            printer: object = None
        else:
            status = self._ask_build(pack, design)
            failure = self._failure(status)
            build = build_view(status, design.sha256)
            design_facts = facts_from_design(design.document)
            printer = design.document.get("printer") if isinstance(design.document, dict) else None
        note = printer_note(printer, self._saved_printers() if self._saved_printers is not None else None)
        state, text, line_kind, note_text = self._state(parsed, report, failure)
        marks = build_marks(parsed, design_facts, pending=False, printer_note=note)
        findings = status_findings(parsed) if parsed is not None else ()
        other = tuple(f.line() for f in non_panel_findings(parsed)) if parsed is not None else ()
        return {
            "example": name,
            "folder": name,
            "kind": pack.kind,
            "title": pack.title,
            "label": EXAMPLE_LABEL,
            "readOnly": True,
            "tip": None,
            "state": state,
            "stateText": text,
            "status": {"line": text, "kind": line_kind, "spinner": False, "greyed": False, "note": note_text},
            "previousLabel": None,
            "findings": [{"rule": f.rule, "label": f.label, "text": f.text, "inPanel": f.in_panel} for f in findings],
            "otherFindings": list(other),
            "problems": [],
            "checks": [_mark_json(mark) for mark in marks],
            "approved": False,
            "old": False,
            "gate": {"holds": False, "why": MSG_EXAMPLE_READ_ONLY},
            "maybeEarlier": False,
            "checking": False,
            "checkMessage": None,
            "build": build,
            "cost": cost(build),
            "printBlock": {
                "holds": False,
                "reason": {"code": "example_read_only", "message": MSG_EXAMPLE_READ_ONLY},
            },
            "offers": ["copy"],
            "shelfEntry": self.shelf_entry(name),
        }

    @staticmethod
    def _state(
        parsed: ParsedReport | None, report: ParsedReport | Unreadable | None, failure: str | None
    ) -> tuple[str, str, str, str | None]:
        """``(state, state text, status kind, note)`` from the committed Report and the build, never from file times."""
        if failure is not None:
            return "no_longer_builds", no_longer_builds_text(failure), "fail", None
        if parsed is not None:
            if parsed.passes:
                return "passes", PASSES_TEXT, "pass", None
            return "fails", f"FAILS: {len(parsed.findings)}", "fail", None
        if isinstance(report, Unreadable):
            return "not_checked", MSG_REPORT_UNREADABLE, "report_unreadable", None
        return "not_checked", MSG_NOT_CHECKED, "not_checked", None

    def meshes(self, name: str, sha: str) -> tuple[int, dict[str, Any]]:
        """``GET /api/examples/<example>/meshes/<sha256>``: the meshes of the design, or 202 while it builds.

        Raises ``ExampleRefused`` for a hash that is not the design's (404) or a build that failed (409).
        """
        pack = self._packs[name]
        design = self._read_design(pack)
        if isinstance(design, str) or _SHA_RE.fullmatch(sha) is None or design.sha256 != sha:
            raise ExampleRefused(404, "no_such_version", MSG_NO_VERSION)
        status = self._ask_build(pack, design)
        if status.state in (STATE_FAILED, STATE_TOO_LARGE):
            raise ExampleRefused(409, "cannot_show", status.message or MSG_CANT_SHOW)
        if status.state == STATE_READY and status.payload is not None:
            return 200, meshes_body(sha, status.payload)
        return 202, {"state": "building"}

    # -- Make my own copy (Requirements 21.11 to 21.13) -------------------------------------------------------------------

    def _check_builds(self, pack: ExamplePack) -> None:
        """Refuse the copy of an example that no longer builds. A build that is still running is waited for briefly."""
        design = self._read_design(pack)
        if isinstance(design, str):
            raise ExampleRefused(409, "no_longer_builds", f"{no_longer_builds_text(design)}. It can't be copied.")
        status = self._ask_build(pack, design)
        if status.state in (STATE_QUEUED, STATE_RUNNING):
            status = self._builds.wait(design.sha256, COPY_BUILD_WAIT_S)
        failure = self._failure(status)
        if failure is not None:
            raise ExampleRefused(409, "no_longer_builds", f"{no_longer_builds_text(failure)}. It can't be copied.")

    def copy(self, name: str, body: Mapping[str, Any] | None) -> str:
        """Copy the example into the next free Tool_Pack or Part_Pack and return its name.

        The tool takes no fields. For the spare part ``body`` holds the Shelf_Entry fields of Requirement 8.2 with the
        safety question answered, and the entry is written as Add writes it; the folder is removed again if that write
        fails. Raises ``ExampleRefused`` or ``ShelfRefused``.
        """
        pack = self._packs[name]
        fields = dict(body or {})
        if pack.kind == "tool" and fields:
            raise ExampleRefused(400, "bad_body", MSG_BAD_BODY)
        self._check_builds(pack)
        if pack.kind == "part":
            return self._shelf.add_from_example(fields, name)
        try:
            return copy_example_to_pack(self._paths, name, today=self._today())
        except PackError as error:
            raise ExampleRefused(409, "not_copied", str(error)) from error
