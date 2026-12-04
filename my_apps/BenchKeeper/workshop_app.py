"""WorkshopApp: the routes behind ``/api/...``. One handler per route, returning plain data.

The server (``workshop_server``) has already passed the request through its gate. Tests can call ``handle`` without
HTTP. Later tasks add their routes in ``handle`` or through the hook points ``add_routes``, ``add_start_step`` and
``add_stop_step`` (the chat uses all three).
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

import workshop_chat
import workshop_costs
import workshop_dashboard
import workshop_data
import workshop_examples
import workshop_messages
import workshop_photos
import workshop_printlog
import workshop_settings
import workshop_shelf
import workshop_tools
from workshop_approve import approve
from workshop_builds import (
    FAILED_TEXT,
    STATE_FAILED,
    STATE_READY,
    STATE_TOO_LARGE,
    BuildManager,
    BuildStatus,
    build_view,
    meshes_body,
)
from workshop_checker import AutoChecker
from workshop_files import (
    DESIGN_READ_BYTES,
    atomic_write,
    get_logger,
    parse_strict_json,
    read_bounded,
    read_design_bytes,
)
from workshop_history import HistoryKeeper, Version
from workshop_packs import (
    TEST_PIECE_TIP,
    PackError,
    new_tool_pack,
    tool_answers,
)
from workshop_paths import WorkshopPaths, example_dir, is_pack_name, pack_dir, pack_kind
from workshop_report import (
    WORDING,
    ParsedReport,
    Unreadable,
    parse_report,
    short_reason,
)
from workshop_reprint import (
    MSG_GONE,
    MSG_LOG_UNREADABLE,
    MSG_NOT_A_PART,
    MSG_NOT_OFFERED,
    PendingReprint,
    ReprintBook,
    ReprintRefused,
    check_stock,
    default_quantity,
    max_quantity,
    parse_open,
    record_reprint,
)
from workshop_runner import CheckRunner
from workshop_server import (
    APP_ID,
    MSG_BAD_BODY,
    MSG_EXAMPLE_READ_ONLY,
    MSG_NO_EXAMPLE,
    MSG_NO_PACK,
    MSG_NO_PAGE,
    ApiRequest,
    ApiResponse,
    repository_id,
)
from workshop_shelf import ShelfEntry, ShelfRefused, ShelfStore
from workshop_slicers import (
    FREE_SLICER_URL,
    SLICER_IDS,
    Slicer,
    SlicerRoots,
    SlicerStartError,
    find_slicers,
    start_slicer,
)
from workshop_status import (
    MSG_NOT_ON_SHELF,
    VIEWS,
    PackFacts,
    ShelfState,
    ShelfUnreadable,
    Situation,
    block_reason,
    next_step,
    print_offer,
)
from workshop_watcher import Loader, PackSnapshot, Watcher, card_title, default_loader

Route = Callable[[ApiRequest], ApiResponse]

SHA_RE = re.compile(r"[0-9a-f]{64}")
NUMBER_RE = re.compile(r"[0-9]{1,9}")

MSG_METHOD = "This action is not available here."
MSG_BROKEN_LIST = "BenchKeeper could not read its list of printers or components. Reload the page."
MSG_NOT_SAVED = "The settings could not be saved. Nothing was changed."
MSG_NO_VERSION = "There is no such version of this tool or part. Go back to the current version."
MSG_BUILDING_DESIGN = "The 3D view needs a design that can be read."
MSG_CHANGED = "The design changed while you were looking at it. Look at the new version, then approve it."
MSG_HISTORY_MEMORY = "BenchKeeper could not save this tool's history, so nothing was recorded. Try Approve again."
MSG_NO_SLICER = "That slicer was not found on this computer. Choose another one, or click Download STL."
MSG_SLICER_FAILED = "The slicer could not be started. Click Download STL and open the file in your slicer."
MSG_USE_REPRINT = "A spare part is printed from Reprint: click Reprint on the part, then open or download it there."
MSG_STL_GONE = "The printable file is missing. Ask Kiro to check this design again."
MSG_NO_PRINTER = "Add a printer in the settings first."
MSG_BAD_QUERY = "That address is not valid. Go back to the Dashboard."
MSG_TOOL_NOT_MADE = "BenchKeeper could not make the tool. Nothing was changed."
MSG_BAD_MESSAGE = "That kind of message is not available for this one."
MSG_NO_PHOTO = "There is no such photo."
MSG_NO_TOOL_ANSWERS = "This tool has no answers to send. Make the tool again with the form."
MSG_PRINTER_GONE = "The printer chosen for this tool is not in the settings any more. Add it in the settings first."
MSG_CHOOSE_PRINTER = "Choose one of your printers and one of your materials."
MSG_BAD_QUANTITY = "The quantity must be a whole number from 1 to 500."
MESSAGE_KINDS = ("design_tool", "design_part", "fix")
#: How long opening a Reprint waits for a build that is still running, for the estimate in the log line (seconds).
REPRINT_BUILD_WAIT_S = 5.0


class _FromShelf:
    """The cost to buy is read from the Pack's Shelf_Entry (the default); anything else is the value to use."""


FROM_SHELF = _FromShelf()


@dataclass(frozen=True)
class CostChoice:
    """The person's choice for the Cost_Estimate: a saved printer and material (None when none is saved) and a quantity."""

    printer: workshop_settings.Printer | None
    material: workshop_settings.Material | None
    quantity: int


def _error(status: int, code: str, message: str) -> ApiResponse:
    return ApiResponse.error(status, code, message)


def _rule_title(rule: str) -> str:
    wording = WORDING.get(rule)
    return wording.title if wording is not None else short_reason(rule)


class WorkshopApp:
    """Answers every ``/api/...`` request. Holds the parts that later tasks add (ledger, chat)."""

    def __init__(
        self,
        paths: WorkshopPaths,
        *,
        history: HistoryKeeper | None = None,
        builds: BuildManager | None = None,
        checker: CheckRunner | None = None,
        loader: Loader = default_loader,
        clock_ns: Callable[[], int] = time.time_ns,
        watcher: Watcher | None = None,
        slicer_roots: SlicerRoots | None = None,
        slicer_start: Callable[[list[str]], None] | None = None,
        shelf_state: Callable[[], ShelfState] | None = None,
        reprint_offered: Callable[[str, str], bool] | None = None,
        reprint_writer: Callable[[Any, bytes], None] | None = None,
        today: Callable[[], date] = date.today,
        examples_list: Callable[[], list[dict[str, Any]]] | None = None,
        chat: workshop_chat.ChatBridge | None = None,
    ) -> None:
        self.paths = paths
        self._clock = clock_ns
        #: The local date of the Dashboard's month (D9); tests inject it.
        self._today = today
        self._loader = loader
        self._slicer_roots = slicer_roots
        self._slicer_start = slicer_start
        self._routes: dict[str, Route] = {}
        self._start_steps: list[Callable[[], None]] = []
        self._stop_steps: list[Callable[[], None]] = []
        self._lock = threading.Lock()
        self._stopped = False
        #: True from the moment BenchKeeper is told to stop: chat routes stop answering.
        self.closing = False
        self._printers: list[workshop_data.ListPrinter] | None = None
        self._material_defaults: list[workshop_settings.Material] = []
        self._load_assets()
        #: The LedgerLock: one lock for every write to ``workshop.json``, ``shelf.json`` and the Print_Log (and the
        #: Reprint record), so a stock change and a log line are never interleaved with another write.
        self.ledger_lock = threading.RLock()
        self.settings = workshop_settings.SettingsStore(
            paths.settings_file,
            materials=self._material_defaults,
            printer_ids=None if self._printers is None else {p.id for p in self._printers},
            lock=self.ledger_lock,
        )
        self.shelf = ShelfStore(paths, lock=self.ledger_lock)
        self.history = history or HistoryKeeper(paths)
        self.builds = builds or BuildManager()
        #: The two Example_Packs, found once now (D14). They are never given to the watcher, the history or the
        #: AutoChecker, so nothing else of BenchKeeper sees them.
        self.examples = workshop_examples.Examples(
            paths, builds=self.builds, shelf=self.shelf, saved_printers=self._saved_printers, today=today
        )
        #: The two Example_Packs as ``GET /api/examples`` lists them (name, kind, title); the Overview carries it as
        #: ``examples``. A test may give its own list.
        self.examples_list: Callable[[], list[dict[str, Any]]] = examples_list or self.examples.listing
        self.checker = checker or CheckRunner(paths.root, paths.logs)
        self.watcher = watcher or Watcher(
            paths,
            self.history,
            self.builds,
            clock_ns=clock_ns,
            loader=loader,
            saved_printers=self._saved_printers,
            checking=self.checker.is_running,
            kiro_active=self._kiro_active,
        )
        #: The Chat_Bridge (Requirement 18): it starts after the watcher and closes before it and the AutoChecker. A
        #: test may pass a bridge of its own; the bridge starts no process until ``start()``.
        self.chat = chat or workshop_chat.ChatBridge(
            paths,
            prepare=self.chat_prepare,
            on_check_started=lambda pack, call: self.autochecker.kiro_check_started(pack, call),
            on_check_ended=lambda pack, call: self.autochecker.kiro_check_ended(pack, call),
        )
        self.add_routes("chat", workshop_chat.chat_routes(self.chat, lambda: self.closing))
        self.add_start_step(self.chat.start)
        self.add_stop_step(self.chat.stop)
        #: The AutoChecker decides at the end of each look of the watcher; it stops after the chat when BenchKeeper stops.
        self.autochecker = AutoChecker(paths, self.checker, self.watcher, clock_ns=clock_ns)
        self.watcher.add_observer(self.autochecker.observe)
        self.add_stop_step(self.autochecker.stop)
        #: The shelf as the Print_Block sees it: ``shelf.json`` read again at every decision, so setting the safety
        #: flag takes effect at once, and an unreadable file counts every Part_Pack as Safety_Critical.
        self.shelf_state: Callable[[], ShelfState] = shelf_state or self.shelf.state
        #: The Reprints that wait for "Printed?", in memory only (N5).
        self.reprints = ReprintBook()
        #: ``(pack, reprint id) -> bool``: whether the STL of that Part_Pack may be served for that Reprint (N4): a
        #: Reprint of that Pack waits. Serving it marks the Reprint as offered. Tests may inject another answer.
        self.reprint_offered: Callable[[str, str], bool] = reprint_offered or self.reprints.may_download
        #: The shelf file writer of the Reprint record; tests replace it to make the shelf write fail.
        self._reprint_writer: Callable[[Any, bytes], None] = reprint_writer or atomic_write

    def _kiro_active(self) -> bool:
        """Whether Kiro's chat is installed, signed in and running, so a design waiting for its check is Kiro's work."""
        return bool(self.chat.state().available)

    def _load_assets(self) -> None:
        """Read ``Assets/printers.json`` and ``Assets/materials.json`` once; a broken one is logged and answered as 500."""
        try:
            self._printers = workshop_data.load_printer_list(self.paths.assets / "printers.json")
        except workshop_data.DataFileError:
            get_logger().error("printers.json cannot be read")
        try:
            self._material_defaults = workshop_data.load_material_defaults(self.paths.assets / "materials.json")
        except workshop_data.DataFileError:
            get_logger().error("materials.json cannot be read")

    # -- Start, hooks and stop ----------------------------------------------------------------------------------------

    def _saved_printers(self) -> list[dict[str, Any]]:
        """The Workshop_Printers as plain mappings (``name``, ``bed``, ``nozzle``) for the fits_bed note."""
        return [
            {"name": p.name, "bed": list(p.bed), "nozzle": p.nozzle} for p in self.settings.read().settings.printers
        ]

    def start(self) -> None:
        """Start the watcher, then run the added start steps. Call it after the bind, and never in a server that exits
        with code 4."""
        self.watcher.start()
        for step in self._start_steps:
            try:
                step()
            except Exception as error:  # noqa: BLE001 - one failing step must not stop BenchKeeper
                get_logger().error("start step failed: %s", error.__class__.__name__)

    def add_routes(self, name: str, route: Route) -> None:
        """Hook point: ``route`` answers every ``/api/<name>/...`` request (the chat routes use ``"chat"``)."""
        self._routes[name] = route

    def add_start_step(self, step: Callable[[], None]) -> None:
        """Hook point: ``step`` runs in ``start()``."""
        self._start_steps.append(step)

    def add_stop_step(self, step: Callable[[], None]) -> None:
        """Hook point: ``step`` runs when BenchKeeper stops, in the order added (the chat step first)."""
        self._stop_steps.append(step)

    def close(self) -> None:
        """Stop BenchKeeper's parts, once: the added steps in the order added, then the watcher, then the build worker.

        A failing step is logged and the others still run.
        """
        self.closing = True
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
        for step in [*self._stop_steps, self.watcher.stop, self.builds.shutdown]:
            try:
                step()
            except Exception as error:  # noqa: BLE001 - every step must run
                get_logger().error("stop step failed: %s", error.__class__.__name__)

    # -- Routing ------------------------------------------------------------------------------------------------------

    def handle(self, request: ApiRequest) -> ApiResponse:
        seg = request.segments
        extra = self._routes.get(seg[1]) if len(seg) > 1 else None
        if extra is not None:
            return extra(request)
        if seg == ("api", "identity"):
            return self._only("GET", request, self._identity)
        if seg == ("api", "overview"):
            return self._only("GET", request, self._overview)
        if seg == ("api", "stop"):
            return self._only("POST", request, self._stop)
        if seg == ("api", "printers"):
            return self._only("GET", request, self._printer_list)
        if seg == ("api", "catalogue"):
            return self._only("GET", request, self._catalogue)
        if len(seg) == 3 and seg[1] == "settings":
            return self._only("POST", request, self._save_setting)
        if seg == ("api", "tools"):
            if request.method == "POST":
                return self._make_tool(request)
            return self._only("GET", request, self._tools_list)
        if seg == ("api", "printlog"):
            return self._only("GET", request, self._print_log)
        if seg == ("api", "shelf"):
            if request.method == "POST":
                return self._shelf_add(request)
            return self._only("GET", request, self._shelf_list)
        if len(seg) >= 3 and seg[1] == "shelf" and request.pack is not None and request.pack_dir is not None:
            return self._shelf_route(request)
        if len(seg) == 3 and seg[1] == "photos":
            return self._only("GET", request, self._photo)
        if len(seg) >= 3 and seg[1] == "packs" and request.pack is not None and request.pack_dir is not None:
            return self._pack_route(request)
        if len(seg) >= 2 and seg[1] == "reprints":
            return self._reprint_route(request)
        if len(seg) >= 2 and seg[1] == "examples":
            return self._examples_route(request)
        return _error(404, "no_such_page", MSG_NO_PAGE)

    @staticmethod
    def _only(allowed: str, request: ApiRequest, handler: Route) -> ApiResponse:
        if request.method != allowed:
            return _error(405, "method_not_allowed", MSG_METHOD)
        return handler(request)

    def _pack_route(self, request: ApiRequest) -> ApiResponse:
        """``/api/packs/<pack>/...``: the Pack view, an old version, the meshes and the print routes."""
        seg, method = request.segments, request.method
        if len(seg) == 3:
            return self._only("GET", request, self._pack_view)
        if len(seg) == 5 and seg[3] == "versions":
            return self._only("GET", request, self._version_view)
        if len(seg) == 5 and seg[3] == "meshes":
            return self._only("GET", request, self._meshes)
        if len(seg) == 4 and seg[3] == "part.stl":
            return self._only("GET", request, self._download)
        if len(seg) == 4 and seg[3] == "approve":
            return self._only("POST", request, self._approve)
        if len(seg) == 4 and seg[3] == "open-in-slicer":
            return self._only("POST", request, self._open_in_slicer)
        return _error(404 if method == "GET" else 405, "no_such_page", MSG_NO_PAGE)

    def _examples_route(self, request: ApiRequest) -> ApiResponse:
        """``/api/examples/...``: Example_Packs only read; the one change is ``POST /api/examples/<example>/copy``,
        which writes into ``tools/`` or ``parts/`` and never into ``examples/`` (Requirements 2.3, 2.9, 21.8).

        Every other change, approve, reprint, open-in-slicer or download request is refused with ``example_read_only``.
        """
        seg = request.segments
        is_copy = request.method == "POST" and len(seg) == 4 and seg[3] == "copy"
        if request.method != "GET" and not is_copy:
            return _error(409, "example_read_only", MSG_EXAMPLE_READ_ONLY)
        if seg == ("api", "examples"):
            return ApiResponse(200, {"examples": self.examples_list()})
        name = request.example
        if name is None or not self.examples.has(name):
            return _error(404, "no_such_example", MSG_NO_EXAMPLE)
        if is_copy:
            return self._example_copy(request, name)
        if len(seg) == 3:
            return self._example_view(request, name)
        if len(seg) == 5 and seg[3] == "meshes":
            return self._example_meshes(name, seg[4])
        if len(seg) == 4 and seg[3] == "part.stl":
            return _error(409, "example_read_only", MSG_EXAMPLE_READ_ONLY)
        return _error(404, "no_such_page", MSG_NO_PAGE)

    def _example_view(self, request: ApiRequest, name: str) -> ApiResponse:
        """``GET /api/examples/<example>``: the read-only Object_View data. It works with no Workshop_Printer saved:
        the Cost_Estimate then says what is not set (Requirement 21.5)."""
        choice = self._cost_choice(request, name, recorded=False)
        if isinstance(choice, ApiResponse):
            return choice
        entry = self.examples.shelf_entry(name)
        cost_to_buy = entry["costToBuy"] if entry is not None else None

        def cost(build: dict[str, Any]) -> dict[str, Any]:
            return self._cost_body(name, build, choice, cost_to_buy=cost_to_buy)

        return ApiResponse(200, self.examples.view(name, cost))

    def _example_meshes(self, name: str, sha: str) -> ApiResponse:
        try:
            status, body = self.examples.meshes(name, sha)
        except workshop_examples.ExampleRefused as refused:
            return _error(refused.status, refused.code, refused.message)
        return ApiResponse(status, body)

    def _example_copy(self, request: ApiRequest, name: str) -> ApiResponse:
        """``POST /api/examples/<example>/copy`` (Requirements 21.11 to 21.13): ``{}`` for the tool; the Shelf_Entry
        fields of Requirement 8.2, with the safety question answered, for the spare part."""
        try:
            pack = self.examples.copy(name, request.body)
        except workshop_examples.ExampleRefused as refused:
            return _error(refused.status, refused.code, refused.message)
        except ShelfRefused as refused:
            return self._refused(refused)
        return ApiResponse(200, {"pack": pack})

    # -- Routes -------------------------------------------------------------------------------------------------------

    def _printer_list(self, request: ApiRequest) -> ApiResponse:
        if self._printers is None:
            return _error(500, "broken_list", MSG_BROKEN_LIST)
        return ApiResponse(200, {"printers": [p.as_json() for p in self._printers]})

    def _catalogue(self, request: ApiRequest) -> ApiResponse:
        try:
            entries = workshop_data.load_catalogue(self.paths.catalogue)
        except workshop_data.DataFileError:
            return _error(500, "broken_list", MSG_BROKEN_LIST)
        return ApiResponse(200, {"entries": entries})

    def settings_summary(self) -> dict[str, Any]:
        """The settings and the Setup_Checklist state, for the page and the Overview."""
        return dict(workshop_settings.summary(self.settings.read()))

    def _save_setting(self, request: ApiRequest) -> ApiResponse:
        """``POST /api/settings/<item>`` with ``{"value": ...}``: replace that one item (Requirements 3.8 to 3.11)."""
        item = request.segments[2]
        if item not in workshop_settings.ITEMS:
            return _error(404, "no_such_setting", workshop_settings.MSG_NO_ITEM)
        body = request.body
        if not isinstance(body, dict) or set(body) != {"value"}:
            return _error(400, "bad_setting", workshop_settings.MSG_ONE_VALUE)
        try:
            read = self.settings.save_item(item, body["value"])
        except workshop_settings.SettingError as error:
            return _error(400, "bad_setting", str(error))
        except OSError:
            get_logger().error("settings write failed")
            return _error(500, "write_failed", MSG_NOT_SAVED)
        return ApiResponse(200, dict(workshop_settings.summary(read)))

    # -- Tools: Make a tool and the Tools list ---------------------------------------------------------------------------

    def _make_tool(self, request: ApiRequest) -> ApiResponse:
        """``POST /api/tools`` with the Make a tool answers: make the next free Tool_Pack (Requirements 6.2 to 6.8).

        A refused answer names its field and range and creates nothing. Without a Workshop_Printer nothing is made
        (409 ``no_printer``, D10).
        """
        current = self.settings.read().settings
        if not current.printers:
            return _error(409, "no_printer", MSG_NO_PRINTER)
        body = request.body if request.body is not None else {}
        wants_catalogue = isinstance(body.get("workpiece"), dict) and body["workpiece"].get("shape") == "catalogue"
        entries: list[dict[str, Any]] = []
        if wants_catalogue:
            try:
                entries = workshop_data.load_catalogue(self.paths.catalogue)
            except workshop_data.DataFileError:
                return _error(500, "broken_list", MSG_BROKEN_LIST)
        try:
            answers, ref = workshop_tools.validate_tool(
                body, printers=current.printers, materials=current.materials, catalogue=entries
            )
        except workshop_tools.ToolRefused as refused:
            return _error(400, "bad_tool", refused.message)
        try:
            made = new_tool_pack(self.paths, answers, today=date.today(), catalogue=ref)
        except PackError as error:
            return _error(500, "write_failed", str(error))
        except OSError:
            get_logger().error("a tool could not be made")
            return _error(500, "write_failed", MSG_TOOL_NOT_MADE)
        return ApiResponse(200, {"pack": made.pack})

    @staticmethod
    def _answers_of(folder: Path) -> object:
        """The parsed ``answers.json`` of a Pack, or None when it cannot be read."""
        try:
            return parse_strict_json(read_bounded(folder / "answers.json"))
        except (OSError, ValueError):
            return None

    def _tools_list(self, request: ApiRequest) -> ApiResponse:
        """``GET /api/tools``: every Tool_Pack, highest TL number first (Requirement 6.1)."""
        return ApiResponse(200, {"tools": self._tool_rows()})

    def _tool_rows(self) -> list[dict[str, Any]]:
        """The Tools list rows: one per Tool_Pack, highest TL number first."""
        try:
            names = os.listdir(self.paths.tools)
        except OSError:
            names = []
        found: list[tuple[int, dict[str, Any]]] = []
        for pack in names:
            folder = pack_dir(self.paths, pack) if pack_kind(pack) == "tool" else None
            if folder is None or not folder.is_dir():
                continue
            answers = self._answers_of(folder)
            status = self.watcher.status(pack)
            found.append(
                (
                    int(pack[2:].split("_", 1)[0]),
                    {
                        "pack": pack,
                        "name": card_title(answers, pack),
                        "jobType": workshop_tools.job_type_of(answers),
                        "state": status.card_state if status is not None else "no_design",
                        "stateText": status.card_text if status is not None else "No design yet",
                        "approved": bool(status and status.approved),
                        "approvalText": "Approved" if status is not None and status.approved else None,
                    },
                )
            )
        found.sort(key=lambda item: item[0], reverse=True)
        return [item for _, item in found]

    # -- The Print log ------------------------------------------------------------------------------------------------

    def _print_log(self, request: ApiRequest) -> ApiResponse:
        """``GET /api/printlog``: the newest 1000 lines of the Print_Log, newest first, read strictly. A missing file is
        an empty list; one that cannot be read gives ``readable: false`` and its Plain_Message (like ``GET /api/shelf``)."""
        try:
            lines: list[workshop_printlog.LogLine] | None = workshop_printlog.read_log(self.paths.print_log)
            message = None
        except workshop_printlog.LogUnreadable as error:
            get_logger().error("print_log.csv cannot be read")
            lines, message = None, error.message
        return ApiResponse(200, workshop_dashboard.log_listing(lines, message))

    # -- Parts shelf and Photos -----------------------------------------------------------------------------------------

    @staticmethod
    def _entry_body(entry: ShelfEntry) -> dict[str, Any]:
        """A Shelf_Entry as the page gets it: the fields of ``shelf.json`` and the Below_Stock flag."""
        return {**entry.as_json(), "belowStock": entry.below_stock}

    def _shelf_list(self, request: ApiRequest) -> ApiResponse:
        """``GET /api/shelf``: every entry with stock, keep, the Below_Stock flag, the safety state, the Photo name and
        its Part_Pack's state (Requirement 8.1). An unreadable ``shelf.json`` gives ``readable: false`` and its
        Plain_Message; the Packs still show (Requirement 8.11)."""
        found = self.shelf.read()
        if isinstance(found, ShelfUnreadable):
            return ApiResponse(200, {"readable": False, "message": found.reason, "entries": []})
        listed: list[dict[str, Any]] = []
        for entry in found:
            status = self.watcher.status(entry.pack)
            listed.append(
                {
                    **self._entry_body(entry),
                    "safetyText": "Safety-critical" if entry.safety_critical else None,
                    "state": status.card_state if status is not None else "no_design",
                    "stateText": status.card_text if status is not None else "No design yet",
                }
            )
        return ApiResponse(200, {"readable": True, "entries": listed})

    @staticmethod
    def _refused(refused: ShelfRefused) -> ApiResponse:
        return _error(refused.status, refused.code, refused.message)

    def _shelf_add(self, request: ApiRequest) -> ApiResponse:
        """``POST /api/shelf``: add a spare part and make its Part_Pack; ``fromTool`` names the Tool_Pack to copy
        (Save as a spare part, Requirements 8.2 to 8.4, 8.6); ``existingPack`` names a Part_Pack folder with no entry
        to attach the entry to, without making a folder (Requirement 10.7, N1)."""
        body = dict(request.body or {})
        from_tool = body.pop("fromTool", None)
        existing = body.pop("existingPack", None)
        if (from_tool is not None and not isinstance(from_tool, str)) or (
            existing is not None and not isinstance(existing, str)
        ):
            return _error(400, "bad_entry", workshop_shelf.MSG_BAD_FIELDS)
        try:
            pack = self.shelf.add(body, from_tool=from_tool, existing_pack=existing)
        except ShelfRefused as refused:
            return self._refused(refused)
        return ApiResponse(200, {"pack": pack})

    def _shelf_route(self, request: ApiRequest) -> ApiResponse:
        """``/api/shelf/<pack>`` and its ``take``, ``safety``, ``delete`` and ``photo`` routes (all POST)."""
        seg = request.segments
        if len(seg) == 3:
            return self._only("POST", request, self._shelf_edit)
        handlers: dict[str, Route] = {
            "take": self._shelf_take,
            "safety": self._shelf_safety,
            "delete": self._shelf_delete,
            "photo": self._shelf_photo,
        }
        handler = handlers.get(seg[3]) if len(seg) == 4 else None
        if handler is None:
            return _error(404 if request.method == "GET" else 405, "no_such_page", MSG_NO_PAGE)
        return self._only("POST", request, handler)

    def _shelf_edit(self, request: ApiRequest) -> ApiResponse:
        try:
            entry = self.shelf.edit(str(request.pack), request.body or {})
        except ShelfRefused as refused:
            return self._refused(refused)
        return ApiResponse(200, self._entry_body(entry))

    def _shelf_take(self, request: ApiRequest) -> ApiResponse:
        if request.body:
            return _error(400, "bad_entry", workshop_shelf.MSG_BAD_FIELDS)
        try:
            entry = self.shelf.take_one(str(request.pack))
        except ShelfRefused as refused:
            return self._refused(refused)
        return ApiResponse(200, self._entry_body(entry))

    def _shelf_safety(self, request: ApiRequest) -> ApiResponse:
        """``{"safetyCritical": true}`` sets the flag; ``{"safetyCritical": false, "confirm": "<typed name>"}`` clears it."""
        body = request.body or {}
        if not set(body) <= {"safetyCritical", "confirm"}:
            return _error(400, "bad_entry", workshop_shelf.MSG_BAD_FIELDS)
        try:
            entry = self.shelf.set_safety(str(request.pack), body.get("safetyCritical"), body.get("confirm"))
        except ShelfRefused as refused:
            return self._refused(refused)
        return ApiResponse(200, self._entry_body(entry))

    def _shelf_delete(self, request: ApiRequest) -> ApiResponse:
        body = request.body or {}
        if not set(body) <= {"confirm"}:
            return _error(400, "bad_entry", workshop_shelf.MSG_BAD_FIELDS)
        try:
            self.shelf.delete(str(request.pack), body.get("confirm"))
        except ShelfRefused as refused:
            return self._refused(refused)
        return ApiResponse(200, {"deleted": True})

    def _shelf_photo(self, request: ApiRequest) -> ApiResponse:
        """``POST /api/shelf/<pack>/photo``: the body is the picture. Kept only as a JPEG, PNG or WebP of at most
        10,485,760 bytes whose first bytes agree with the ``Content-Type`` (Requirement 2.6)."""
        data = request.raw_body if request.raw_body is not None else b""
        try:
            ext = workshop_photos.check_photo(data, request.content_type)
        except workshop_photos.PhotoRefused as refused:
            return _error(refused.status, refused.code, refused.message)
        pack = str(request.pack)

        def make_photo() -> str:
            try:
                return workshop_photos.save_photo(self.paths.photos, pack, data, ext)
            except OSError as error:
                get_logger().error("a photo could not be saved: %s", error.__class__.__name__)
                raise ShelfRefused(500, "write_failed", workshop_shelf.MSG_NOT_SAVED) from error

        try:
            entry = self.shelf.attach_photo(pack, make_photo)
        except ShelfRefused as refused:
            return self._refused(refused)
        return ApiResponse(200, self._entry_body(entry))

    def _photo(self, request: ApiRequest) -> ApiResponse:
        """``GET /api/photos/<name>``: a saved Photo, with the content type its extension fixes (Requirement 2.4)."""
        name = request.segments[2]
        found = workshop_photos.photo_file(self.paths.photos, name)
        if found is None:
            return _error(404, "no_such_photo", MSG_NO_PHOTO)
        try:
            data = read_bounded(found, workshop_photos.MAX_PHOTO_BYTES)
        except OSError:
            return _error(404, "no_such_photo", MSG_NO_PHOTO)
        return ApiResponse(200, data, workshop_photos.content_type_of(name))

    # -- Messages for Kiro (the copy fallback) ------------------------------------------------------------------------------

    def _prepared_message(self, request: ApiRequest) -> ApiResponse:
        """``GET /api/packs/<pack>?message=<kind>``: the text the chat would send, for the copy fallback (Req 18.8).

        ``design_tool`` and ``fix`` need nothing more; ``design_part`` takes ``printer`` and ``material`` ids. A message
        over 2,000 characters is not returned (Requirements 7.8, 10.6).
        """
        pack, folder = str(request.pack), request.pack_dir
        kinds = request.query.get("message") or []
        if folder is None:
            return _error(404, "no_such_pack", MSG_NO_PACK)
        if len(kinds) != 1 or kinds[0] not in MESSAGE_KINDS:
            return _error(400, "bad_query", MSG_BAD_MESSAGE)
        printer_ids, material_ids = request.query.get("printer") or [], request.query.get("material") or []
        result = self.prepare_message(
            pack,
            folder,
            kinds[0],
            printer_ids[0] if len(printer_ids) == 1 else None,
            material_ids[0] if len(material_ids) == 1 else None,
        )
        if isinstance(result, ApiResponse):
            return result
        if isinstance(result, workshop_messages.TooLong):
            return _error(409, "too_long", result.message)
        return ApiResponse(200, {"message": result.text})

    def prepare_message(
        self, pack: str, folder: Path, kind: str, printer_id: str | None, material_id: str | None
    ) -> workshop_messages.Message | workshop_messages.TooLong | ApiResponse:
        """The text of one message for Kiro (``design_tool``, ``design_part`` or ``fix``), or the refusal as a response.

        The one place that builds these texts: the copy fallback (``?message=<kind>``) and the Chat_Bridge's send both
        call it, so a copied message and a sent one are the same text (Requirement 18.8).
        """
        pack_type = pack_kind(pack)
        if kind == "fix":
            return workshop_messages.fix_message(pack, self._finding_lines(folder))
        if kind == "design_tool" and pack_type == "tool":
            return self._tool_message(pack, folder)
        if kind == "design_part" and pack_type == "part":
            return self._part_message(pack, printer_id, material_id)
        return _error(400, "bad_query", MSG_BAD_MESSAGE)

    def chat_prepare(
        self, kind: str, pack: str | None, printer_id: str | None, material_id: str | None
    ) -> workshop_messages.Message | workshop_messages.TooLong | workshop_chat.Refusal:
        """``Prepare`` for the Chat_Bridge: ``prepare_message`` with a Refusal in place of an error response."""
        folder = pack_dir(self.paths, pack) if isinstance(pack, str) else None
        if pack is None or folder is None:
            return workshop_chat.Refusal("no_such_pack", MSG_NO_PACK, 404)
        made = self.prepare_message(pack, folder, kind, printer_id, material_id)
        if isinstance(made, ApiResponse):
            error = made.body["error"]
            return workshop_chat.Refusal(error["code"], error["message"], made.status)
        return made

    @staticmethod
    def _finding_lines(folder: Path) -> list[str]:
        """The finding lines of the Pack's ``report.txt`` as the Report has them; none when it cannot be read."""
        try:
            report = parse_report(read_bounded(folder / "report.txt"))
        except OSError:
            return []
        return [] if isinstance(report, Unreadable) else [finding.line() for finding in report.findings]

    def _tool_message(self, pack: str, folder: Path) -> workshop_messages.Message | workshop_messages.TooLong | ApiResponse:
        answers = tool_answers(self._answers_of(folder), pack)
        if answers is None:
            return _error(409, "no_answers", MSG_NO_TOOL_ANSWERS)
        printers = self.settings.read().settings.printers
        if not printers:
            return _error(409, "no_printer", MSG_NO_PRINTER)
        printer = next((p for p in printers if p.name == answers.printer), None)
        if printer is None:
            return _error(409, "no_printer", MSG_PRINTER_GONE)
        return workshop_messages.job_message(answers, printer.bed, printer.nozzle)

    def _part_message(
        self, pack: str, printer_id: str | None, material_id: str | None
    ) -> workshop_messages.Message | workshop_messages.TooLong | ApiResponse:
        current = self.settings.read().settings
        if not current.printers:
            return _error(409, "no_printer", MSG_NO_PRINTER)
        printer = next((p for p in current.printers if printer_id is not None and p.id == printer_id), None)
        material = next((m for m in current.materials if material_id is not None and m.id == material_id), None)
        if printer is None or material is None:
            return _error(400, "bad_query", MSG_CHOOSE_PRINTER)
        # The name and machine come from the Shelf_Entry, read now: a part copied from a tool has the tool's answers.
        shelf = self.shelf.read()
        if isinstance(shelf, ShelfUnreadable):
            return _error(409, "shelf_unreadable", shelf.reason)
        entry = next((e for e in shelf if e.pack == pack), None)
        if entry is None:
            return _error(409, "not_on_shelf", MSG_NOT_ON_SHELF)
        return workshop_messages.part_message(pack, entry.name, entry.machine, printer.bed, printer.nozzle, material.name)

    # -- GET pack and version views -----------------------------------------------------------------------------------

    def _snapshot(self, pack: str) -> PackSnapshot | None:
        """The Pack's snapshot; a Pack folder the watcher has not looked at yet is waited for briefly."""
        deadline = time.monotonic() + 2.0
        while True:
            snap = self.watcher.snapshot(pack)
            if snap is not None or time.monotonic() >= deadline:
                return snap
            self.watcher.wait_for_revision(self.watcher.revision, 0.25)

    def _pack_view(self, request: ApiRequest) -> ApiResponse:
        if "message" in request.query:
            return self._prepared_message(request)
        pack = str(request.pack)
        snap = self._snapshot(pack)
        if snap is None:
            return _error(404, "no_such_pack", MSG_NO_PACK)
        choice = self._cost_choice(request, pack)
        if isinstance(choice, ApiResponse):
            return choice
        return self._view(pack, request.pack_dir, snap, self.history.newest(pack), choice, old=False)

    def _version_view(self, request: ApiRequest) -> ApiResponse:
        pack = str(request.pack)
        number = request.segments[4]
        snap = self._snapshot(pack)
        if snap is None:
            return _error(404, "no_such_pack", MSG_NO_PACK)
        found = None
        if NUMBER_RE.fullmatch(number):
            found = next((v for v in self.history.versions(pack) if v.number == int(number)), None)
        if found is None:
            return _error(404, "no_such_version", MSG_NO_VERSION)
        choice = self._cost_choice(request, pack)
        if isinstance(choice, ApiResponse):
            return choice
        newest = self.history.newest(pack)
        return self._view(
            pack, request.pack_dir, snap, found, choice, old=newest is None or found.number != newest.number
        )

    def _offers(self, pack: str, *, old: bool) -> dict[str, Any]:
        """What the page may offer (the Print_Block and the printer rule); nothing is offered on an old version."""
        facts = self.watcher.facts(pack)
        has_printer = bool(self.settings.read().settings.printers)
        if facts is None:
            return {"printBlock": {"holds": False, "reason": None}, "offers": {}}
        offer = print_offer(facts, self.shelf_state(), has_printer=has_printer)
        reason = offer.reason
        return {
            "printBlock": {
                "holds": reason is None,
                "reason": None if reason is None else {"code": reason.code, "message": reason.message},
            },
            "offers": {
                "approve": offer.approve and not old,
                "openInSlicer": offer.open_in_slicer and not old,
                "downloadStl": offer.download_stl and not old,
                "reprint": offer.reprint and not old,
                "designIt": offer.design_it,
                "fixWithKiro": offer.fix_with_kiro and not old,
                "addToShelf": offer.add_to_shelf,
                "useReplacement": offer.use_replacement,
            },
        }

    # -- The Cost_Estimate in the Pack view ---------------------------------------------------------------------------------

    def _cost_choice(self, request: ApiRequest, pack: str, *, recorded: bool = True) -> CostChoice | ApiResponse:
        """The printer, material and quantity for the Cost_Estimate (Requirements 14.1, 14.6).

        ``?printer=<id>&material=<id>&quantity=<n>`` choose them. Without them the printer and material are the ones
        the tool was made with when saved ones of that name exist (never for an Example_Pack: ``recorded=False``),
        else the first saved ones; the quantity is 1.
        """
        current = self.settings.read().settings
        asked = {name: request.query.get(name) for name in ("printer", "material", "quantity")}
        if any(values is not None and len(values) != 1 for values in asked.values()):
            return _error(400, "bad_query", MSG_CHOOSE_PRINTER)
        printer_id, material_id, quantity_text = (
            (values[0] if values else None) for values in (asked["printer"], asked["material"], asked["quantity"])
        )
        folder = request.pack_dir
        made_with = (
            tool_answers(self._answers_of(folder), pack)
            if recorded and folder is not None and pack_kind(pack) == "tool"
            else None
        )
        printer = current.printers[0] if current.printers else None
        material = current.materials[0] if current.materials else None
        if made_with is not None:
            printer = next((p for p in current.printers if p.name == made_with.printer), printer)
            material = next((m for m in current.materials if m.name == made_with.material), material)
        if printer_id is not None:
            printer = next((p for p in current.printers if p.id == printer_id), None)
            if printer is None:
                return _error(400, "bad_query", MSG_CHOOSE_PRINTER)
        if material_id is not None:
            material = next((m for m in current.materials if m.id == material_id), None)
            if material is None:
                return _error(400, "bad_query", MSG_CHOOSE_PRINTER)
        quantity = 1
        if quantity_text is not None:
            if not NUMBER_RE.fullmatch(quantity_text) or not (
                workshop_costs.MIN_QUANTITY <= int(quantity_text) <= workshop_costs.MAX_QUANTITY
            ):
                return _error(400, "bad_query", MSG_BAD_QUANTITY)
            quantity = int(quantity_text)
        return CostChoice(printer, material, quantity)

    def _cost_body(
        self, pack: str, build: dict[str, Any], choice: CostChoice, *, cost_to_buy: float | None | _FromShelf = FROM_SHELF
    ) -> dict[str, Any]:
        """The ``cost`` part of the Pack view: the choices and the six steps (five for a tool, which has no price to buy)."""
        current = self.settings.read().settings
        body: dict[str, Any] = {
            "label": workshop_costs.ESTIMATE_LABEL,
            "printers": [{"id": p.id, "name": p.name} for p in current.printers],
            "materials": [{"id": m.id, "name": m.name} for m in current.materials],
            "printer": choice.printer.id if choice.printer is not None else None,
            "material": choice.material.id if choice.material is not None else None,
            "quantity": choice.quantity,
            "currency": current.currency,
            "building": build["state"] == "building",
            "steps": [],
        }
        if body["building"]:
            return body
        cost = self._cost_estimate(pack, build, choice, cost_to_buy)
        steps = cost.steps if pack_kind(pack) == "part" else workshop_costs.without_saving(cost)
        body["steps"] = [step.as_json() for step in steps]
        return body

    def _cost_estimate(
        self,
        pack: str,
        build: dict[str, Any],
        choice: CostChoice,
        cost_to_buy: float | None | _FromShelf = FROM_SHELF,
    ) -> workshop_costs.CostEstimate:
        """The six steps for the build's volume and the choice (a part's cost to buy comes from its Shelf_Entry, or is
        given: an Example_Pack's comes from the Example_Shelf, never from the person's shelf)."""
        current = self.settings.read().settings
        if isinstance(cost_to_buy, _FromShelf):
            entry = self.shelf.entry(pack) if pack_kind(pack) == "part" else None
            cost_to_buy = entry.cost_to_buy if entry is not None else None
        material, printer = choice.material, choice.printer
        return workshop_costs.estimate(
            workshop_costs.CostInputs(
                volume_cm3=build["totalVolumeCm3"] if build["state"] == "ready" else None,
                density=material.density if material is not None else None,
                fill=material.fill if material is not None else None,
                price_per_kg=material.price_per_kg if material is not None else None,
                grams_per_hour=printer.grams_per_hour if printer is not None else None,
                machine_cost_per_hour=current.machine_cost_per_hour,
                cost_to_buy=cost_to_buy,
                quantity=choice.quantity,
                currency=current.currency,
            )
        )

    def _view(
        self, pack: str, folder: Path | None, snap: PackSnapshot, version: Version | None, choice: CostChoice, *, old: bool
    ) -> ApiResponse:
        status = self.watcher.status(pack)
        if status is None or folder is None:
            return _error(404, "no_such_pack", MSG_NO_PACK)
        build = self._build_info(pack, folder, snap, version, current=not old)
        marks = [
            {
                "rule": m.rule,
                "title": m.title,
                "mark": m.state,
                "reason": m.reason,
                "more": max(0, len(m.details) - 1),
                "details": list(m.details),
                "greyed": m.greyed,
                "note": m.note,
            }
            for m in status.checks
        ]
        body: dict[str, Any] = {
            "pack": pack,
            "kind": pack_kind(pack),
            "tip": TEST_PIECE_TIP if pack_kind(pack) == "tool" else None,
            "title": snap.title,
            "folder": pack,
            "state": status.card_state,
            "stateText": status.card_text,
            "approved": status.approved,
            "old": old,
            "status": {
                "line": status.status.line,
                "kind": status.status.kind,
                "spinner": status.status.spinner,
                "greyed": status.status.greyed,
                "note": status.status.note,
            },
            "previousLabel": status.previous_label,
            "findings": [
                {"rule": f.rule, "label": f.label, "text": f.text, "inPanel": f.in_panel} for f in status.findings
            ],
            "otherFindings": list(status.other_findings),
            "problems": list(status.problems),
            "checks": marks,
            "version": (
                {"number": version.number, "sha256": version.sha256, "seen": version.seen} if version is not None else None
            ),
            "approval": {"approved": status.approved, "text": "Approved" if status.approved else "Not approved yet"},
            "gate": {"holds": status.gate.holds, "why": status.gate.why},
            "maybeEarlier": status.maybe_earlier,
            "checking": self.checker.is_running(pack),
            "checkMessage": self.autochecker.message(pack),
            "build": build,
            "cost": self._cost_body(pack, build, choice),
            "history": self._history_list(pack),
            "historyNote": self.history.note(pack),
            "slicers": [{"id": s.id, "name": s.name} for s in self._slicers()],
            "slicerLink": FREE_SLICER_URL,
            "reprint": self.reprint_dialog(pack),
            **self._offers(pack, old=old),
        }
        return ApiResponse(200, body)

    def _history_list(self, pack: str) -> list[dict[str, Any]]:
        listed: list[dict[str, Any]] = []
        for v in reversed(self.history.versions(pack)):
            result = v.result
            changes = self.history.changes(pack, v.number)
            text = "Not checked yet"
            if result is not None:
                text = {
                    "passes": result.summary or "PASSES EVERY CHECK",
                    "fails": result.summary or "FAILS",
                    "cant_be_read": "Can't be read",
                    "not_checked": "Not checked",
                }.get(result.result, "Not checked")
            listed.append(
                {
                    "number": v.number,
                    "seen": v.seen,
                    "result": result.result if result is not None else None,
                    "resultText": text,
                    "maybeEarlier": bool(result and result.maybe_earlier),
                    "fixed": [_rule_title(r) for r in changes.fixed] if changes else [],
                    "stillFailing": [_rule_title(r) for r in changes.still_failing] if changes else [],
                }
            )
        return listed

    def _request_build(self, folder: Path, snap: PackSnapshot, version: Version, current: bool) -> BuildStatus:
        copy = folder / "history" / version.file
        if not copy.is_file():
            return self.builds.status(version.sha256)
        return self.builds.request(
            version.sha256, copy, priority=True, part_names=snap.part_names if current else None
        )

    def _build_info(
        self, pack: str, folder: Path, snap: PackSnapshot, version: Version | None, *, current: bool
    ) -> dict[str, Any]:
        """The ``build`` part of the Pack view. Asking for it queues the Version's build."""
        empty: dict[str, Any] = {
            "sha256": version.sha256 if version else None,
            "state": "cannot_show",
            "message": None,
            "size": None,
            "partSizes": [],
            "volumes": [],
            "totalVolume": None,
            "totalVolumeCm3": None,
            "notBuilt": [],
        }
        if version is None:
            return {**empty, "message": MSG_BUILDING_DESIGN}
        if current and not snap.design_loads:
            return {**empty, "message": MSG_BUILDING_DESIGN}
        return build_view(self._request_build(folder, snap, version, current), version.sha256)

    def _meshes(self, request: ApiRequest) -> ApiResponse:
        """``GET /api/packs/<pack>/meshes/<sha256>``: the meshes of a Version, 202 while it builds."""
        pack, sha = str(request.pack), request.segments[4]
        folder = request.pack_dir
        version = None
        if SHA_RE.fullmatch(sha):
            version = next((v for v in self.history.versions(pack) if v.sha256 == sha), None)
        snap = self.watcher.snapshot(pack)
        if version is None or folder is None or snap is None:
            return _error(404, "no_such_version", MSG_NO_VERSION)
        newest = self.history.newest(pack)
        current = newest is not None and newest.sha256 == sha
        if current and not snap.design_loads:
            return _error(409, "cannot_show", MSG_BUILDING_DESIGN)
        built = self._request_build(folder, snap, version, current)
        if built.state in (STATE_FAILED, STATE_TOO_LARGE):
            return _error(409, "cannot_show", built.message or FAILED_TEXT)
        if built.state == STATE_READY and built.payload is not None:
            return ApiResponse(200, meshes_body(sha, built.payload))
        return ApiResponse(202, {"state": "building"})

    # -- Print routes: Approve, Open in slicer and part.stl ---------------------------------------------------------------

    def _slicers(self) -> list[Slicer]:
        return find_slicers(self._slicer_roots)

    def _disk_facts(self, pack: str, folder: Path) -> tuple[PackFacts, str | None]:
        """The Print_Block's facts read from disk now (not from the watcher), and the design's SHA-256.

        A report the watcher has not looked at yet counts as "maybe earlier", so the block never opens on a result
        the watcher has not judged.
        """
        now = self._clock()
        kind = pack_kind(pack) or "tool"
        try:
            design_mtime = os.stat(folder / "design.json").st_mtime_ns
            data = read_design_bytes(folder / "design.json")
        except OSError:
            return PackFacts(name=pack, now_ns=now, kind=kind), None
        sha = hashlib.sha256(data).hexdigest()
        try:
            self._loader(folder)
            loads = len(data) < DESIGN_READ_BYTES
        except Exception:  # noqa: BLE001 - any failure means the design cannot be read
            loads = False
        report: ParsedReport | Unreadable | None = None
        report_mtime: int | None = None
        try:
            report_mtime = os.stat(folder / "report.txt").st_mtime_ns
            report = parse_report(read_bounded(folder / "report.txt"))
        except OSError:
            report, report_mtime = None, None
        try:
            stl_mtime: int | None = os.stat(folder / "part.stl").st_mtime_ns
        except OSError:
            stl_mtime = None
        snap = self.watcher.snapshot(pack)
        maybe = snap is None or snap.report_mtime_ns != report_mtime or snap.maybe_earlier
        facts = PackFacts(
            name=pack,
            now_ns=now,
            kind=kind,
            design_exists=True,
            design_loads=loads,
            design_mtime_ns=design_mtime,
            report=report,
            report_mtime_ns=report_mtime,
            stl_mtime_ns=stl_mtime,
            maybe_earlier=maybe,
            checking=self.checker.is_running(pack),
        )
        return facts, sha

    def _blocked(self, pack: str, folder: Path) -> tuple[ApiResponse | None, str | None]:
        """Decide the Print_Block from disk: ``(refusal or None, design sha256)``. Every print route starts here."""
        facts, sha = self._disk_facts(pack, folder)
        reason = block_reason(facts, self.shelf_state())
        if reason is not None:
            return _error(409, reason.code, reason.message), sha
        return None, sha

    def _download(self, request: ApiRequest) -> ApiResponse:
        """``GET /api/packs/<pack>/part.stl``: ``part.stl`` only, never ``part_NOT_OK.stl``.

        A Part_Pack is served only for a Reprint that is offered (``?reprint=<id>``, N4).
        """
        pack, folder = str(request.pack), request.pack_dir
        if folder is None:
            return _error(404, "no_such_pack", MSG_NO_PACK)
        refusal, _ = self._blocked(pack, folder)
        if refusal is not None:
            return refusal
        reprint_id: str | None = None
        if pack_kind(pack) == "part":
            ids = request.query.get("reprint") or []
            if len(ids) != 1 or not self.reprint_offered(pack, ids[0]):
                return _error(409, "use_reprint", MSG_USE_REPRINT)
            reprint_id = ids[0]
        try:
            data = (folder / "part.stl").read_bytes()
        except OSError:
            return _error(409, "not_ready", MSG_STL_GONE)
        if reprint_id is not None:
            # The STL is served: the Reprint may now ask "Printed?" (Req 13.3).
            self.reprints.mark_offered(pack, reprint_id)
        return ApiResponse(200, data, "model/stl", {"Content-Disposition": f'attachment; filename="{pack}.stl"'})

    def _approve(self, request: ApiRequest) -> ApiResponse:
        """``POST /api/packs/<pack>/approve`` with ``{"sha256"}``: record the approval of the newest version."""
        pack, folder = str(request.pack), request.pack_dir
        if folder is None:
            return _error(404, "no_such_pack", MSG_NO_PACK)
        wanted = (request.body or {}).get("sha256")
        if not isinstance(wanted, str) or not SHA_RE.fullmatch(wanted):
            return _error(400, "bad_body", MSG_BAD_BODY)
        refusal, sha = self._blocked(pack, folder)
        if refusal is not None:
            return refusal
        newest = self.history.newest(pack)
        if sha != wanted or newest is None or newest.sha256 != sha:
            return _error(409, "design_changed", MSG_CHANGED)
        if self.history.is_memory_only(pack):
            return _error(500, "write_failed", MSG_HISTORY_MEMORY)
        result = approve(folder, newest.number, sha)
        if result.approved:
            return ApiResponse(200, {"approved": True, "already": result.outcome == "already", "version": result.version})
        code = result.code or "write_failed"
        return _error(500 if code == "write_failed" else 409, code, result.message)

    def _open_in_slicer(self, request: ApiRequest) -> ApiResponse:
        """``POST /api/packs/<pack>/open-in-slicer`` with ``{"slicer"}``: Tool_Packs only (a part goes through Reprint)."""
        pack, folder = str(request.pack), request.pack_dir
        if folder is None:
            return _error(404, "no_such_pack", MSG_NO_PACK)
        refusal, _ = self._blocked(pack, folder)
        if refusal is not None:
            return refusal
        if pack_kind(pack) == "part":
            return _error(409, "use_reprint", MSG_USE_REPRINT)
        chosen = (request.body or {}).get("slicer")
        if not isinstance(chosen, str) or chosen not in SLICER_IDS:
            return _error(404, "no_such_slicer", MSG_NO_SLICER)
        slicer = next((s for s in self._slicers() if s.id == chosen), None)
        if slicer is None:
            return _error(404, "no_such_slicer", MSG_NO_SLICER)
        try:
            start_slicer(slicer, str((folder / "part.stl").resolve()), start=self._slicer_start)
        except SlicerStartError as error:
            get_logger().warning("slicer_failed code=%s", error.code)
            return _error(500, "slicer_failed", MSG_SLICER_FAILED)
        return ApiResponse(200, {"opening": slicer.name})

    # -- Reprint: open, Printed and Cancel (Requirement 13) ---------------------------------------------------------------

    def _reprint_route(self, request: ApiRequest) -> ApiResponse:
        """``POST /api/reprints``, ``POST /api/reprints/<id>/printed`` and ``POST /api/reprints/<id>/cancel``."""
        seg = request.segments
        if seg == ("api", "reprints"):
            return self._only("POST", request, self._reprint_open)
        if len(seg) == 4 and seg[3] == "printed":
            return self._only("POST", request, self._reprint_printed)
        if len(seg) == 4 and seg[3] == "cancel":
            return self._only("POST", request, self._reprint_cancel)
        return _error(404 if request.method == "GET" else 405, "no_such_page", MSG_NO_PAGE)

    def reprint_dialog(self, pack: str) -> dict[str, Any] | None:
        """What the Reprint dialog asks for a spare part: the default and the largest quantity, the Reasons and the
        in-stock quantity (Requirement 13.1); None when the part has no readable Shelf_Entry."""
        entry = self.shelf.entry(pack) if pack_kind(pack) == "part" else None
        if entry is None:
            return None
        largest = max(0, max_quantity(entry.in_stock))
        return {
            "defaultQuantity": max(1, min(default_quantity(entry.keep, entry.in_stock), largest)),
            "maxQuantity": largest,
            "inStock": entry.in_stock,
            "reasons": list(workshop_printlog.REASONS),
        }

    def _reprint_start(self, pending: PendingReprint, slicer_id: str | None, folder: Path) -> ApiResponse:
        """Start the chosen Slicer with the Pack's ``part.stl``, or answer the Download STL link (Requirement 13.2).

        A started Slicer makes the Reprint ``offered``. A Slicer that is missing or cannot be started answers the
        Plain_Message and the link; nothing is recorded.
        """
        link = f"/api/packs/{pending.pack}/part.stl?reprint={pending.id}"
        if slicer_id is None:
            return ApiResponse(200, {"id": pending.id, "offered": False, "download": link})
        slicer = next((s for s in self._slicers() if s.id == slicer_id), None)
        if slicer is None:
            return ApiResponse(200, {"id": pending.id, "offered": False, "download": link, "message": MSG_NO_SLICER})
        try:
            start_slicer(slicer, str((folder / "part.stl").resolve()), start=self._slicer_start)
        except SlicerStartError as error:
            get_logger().warning("slicer_failed code=%s", error.code)
            message = f"{slicer.name} could not be started. Use Download STL and open the file in your slicer."
            return ApiResponse(200, {"id": pending.id, "offered": False, "download": link, "message": message})
        self.reprints.mark_offered(pending.pack, pending.id)
        return ApiResponse(200, {"id": pending.id, "offered": True, "opening": slicer.name})

    def _reprint_open(self, request: ApiRequest) -> ApiResponse:
        """``POST /api/reprints`` (Requirements 13.1, 13.2; N5, N6): check the request, the Print_Block from disk, the
        Print_Log and the stock total, keep a pending Reprint in memory, then start the Slicer or answer a link."""
        try:
            asked = parse_open(request.body)
        except ReprintRefused as refused:
            return _error(refused.status, refused.code, refused.message)
        pack = asked.pack
        kind = pack_kind(pack)
        if kind is None:
            return _error(400, "bad_body", MSG_BAD_BODY)
        folder = pack_dir(self.paths, pack)
        if folder is None:
            if example_dir(self.paths, pack) is not None:
                return _error(409, "example_read_only", MSG_EXAMPLE_READ_ONLY)
            return _error(404, "no_such_pack", MSG_NO_PACK)
        if kind != "part":
            return _error(400, "not_a_part", MSG_NOT_A_PART)
        current = self.settings.read().settings
        if not current.printers:
            return _error(409, "no_printer", MSG_NO_PRINTER)
        printer = next((p for p in current.printers if p.id == asked.printer), None)
        material = next((m for m in current.materials if m.id == asked.material), None)
        if printer is None or material is None:
            return _error(400, "bad_body", MSG_CHOOSE_PRINTER)
        refusal, sha = self._blocked(pack, folder)
        if refusal is not None:
            return refusal
        entry = self.shelf.entry(pack)
        if entry is None:
            return _error(409, "not_on_shelf", MSG_NOT_ON_SHELF)
        try:
            check_stock(entry.in_stock, asked.quantity)
        except ReprintRefused as refused:
            return _error(refused.status, refused.code, refused.message)
        try:
            workshop_printlog.read_log(self.paths.print_log)
        except workshop_printlog.LogUnreadable:
            return _error(409, "log_unreadable", MSG_LOG_UNREADABLE)
        snap, newest = self.watcher.snapshot(pack), self.history.newest(pack)
        empty: dict[str, Any] = {"state": "cannot_show", "totalVolumeCm3": None}
        build = self._build_info(pack, folder, snap, newest, current=True) if snap is not None else empty
        if build["state"] == "building" and newest is not None:
            # The log line holds the estimate, so a build that is still running is waited for (briefly).
            self.builds.wait(newest.sha256, REPRINT_BUILD_WAIT_S)
            build = self._build_info(pack, folder, snap, newest, current=True) if snap is not None else empty
        cost = self._cost_estimate(pack, build, CostChoice(printer, material, asked.quantity))
        pending = self.reprints.add(
            pack=pack,
            name=entry.name,
            sha256=sha,
            quantity=asked.quantity,
            reason=asked.reason,
            printer=printer.name,
            material=material.name,
            cost=cost,
            cost_to_buy_each=entry.cost_to_buy,
        )
        return self._reprint_start(pending, asked.slicer, folder)

    def _pending(self, request: ApiRequest) -> PendingReprint | ApiResponse:
        pending = self.reprints.get(request.segments[2])
        if pending is None:
            return _error(404, "no_such_reprint", MSG_GONE)
        return pending

    def _reprint_printed(self, request: ApiRequest) -> ApiResponse:
        """``POST /api/reprints/<id>/printed`` (Requirements 13.3, 13.4, 13.9, 13.11): needs the STL to have been opened
        or served; records the log line and the stock together or neither (``record_reprint``)."""
        pending = self._pending(request)
        if isinstance(pending, ApiResponse):
            return pending
        if not pending.offered:
            return _error(409, "not_offered", MSG_NOT_OFFERED)
        folder = pack_dir(self.paths, pending.pack)
        if folder is None:
            return _error(404, "no_such_pack", MSG_NO_PACK)

        def check_block() -> None:
            facts, _ = self._disk_facts(pending.pack, folder)
            reason = block_reason(facts, self.shelf_state())
            if reason is not None:
                raise ReprintRefused(409, reason.code, reason.message)

        try:
            stock = record_reprint(
                self.paths, pending, self._reprint_writer, lock=self.ledger_lock, check_block=check_block
            )
        except ReprintRefused as refused:
            return _error(refused.status, refused.code, refused.message)
        self.reprints.remove(pending.id)
        return ApiResponse(200, {"recorded": True, "inStock": stock})

    def _reprint_cancel(self, request: ApiRequest) -> ApiResponse:
        """``POST /api/reprints/<id>/cancel`` (Requirement 13.5): forget the Reprint; no file changes."""
        pending = self._pending(request)
        if isinstance(pending, ApiResponse):
            return pending
        self.reprints.remove(pending.id)
        return ApiResponse(200, {"cancelled": True})

    # -- GET /api/overview ----------------------------------------------------------------------------------------------

    @staticmethod
    def _start_command(system: str) -> str:
        if system == "windows":
            return ".venv\\Scripts\\python.exe my_apps\\BenchKeeper\\main.py"
        return ".venv/bin/python my_apps/BenchKeeper/main.py"

    def _tool_names(self) -> list[str]:
        """The Tool_Pack folders in ``tools/`` (the Example_Packs are not there)."""
        try:
            names = os.listdir(self.paths.tools)
        except OSError:
            return []
        return [n for n in names if pack_kind(n) == "tool" and (pack_dir(self.paths, n) is not None)]

    def _below_stock_offer(self, shelf: ShelfState, *, has_printer: bool) -> Callable[[ShelfEntry], workshop_dashboard.Offer]:
        """The Reprint offer of a Below_Stock entry: the Print_Block and the printer rule decide (Requirement 4.1, D10)."""

        def decide(entry: ShelfEntry) -> workshop_dashboard.Offer:
            facts = self.watcher.facts(entry.pack) or PackFacts(name=entry.pack, now_ns=self._clock(), kind="part")
            offer = print_offer(facts, shelf, has_printer=has_printer)
            if offer.reprint:
                return workshop_dashboard.Offer(True)
            if offer.reason is not None:
                return workshop_dashboard.Offer(False, offer.reason.message, offer.reason.code)
            return workshop_dashboard.Offer(False, MSG_NO_PRINTER, "no_printer")

        return decide

    def _dashboard(
        self,
        shelf: ShelfState,
        *,
        has_printer: bool,
        currency: str,
        missing_settings: Sequence[workshop_dashboard.MissingSetting] = (),
    ) -> tuple[workshop_dashboard.Dashboard, list[ShelfEntry] | None]:
        """The Dashboard from the shelf, the Print_Log and the Tool_Packs; the Example_Packs are not among them."""
        entries = None if isinstance(shelf, ShelfUnreadable) else [e for e in shelf if isinstance(e, ShelfEntry)]
        shelf_message = shelf.reason if isinstance(shelf, ShelfUnreadable) else None
        lines: list[workshop_printlog.LogLine] | None
        log_message: str | None = None
        try:
            lines = workshop_printlog.read_log(self.paths.print_log)
        except workshop_printlog.LogUnreadable as error:
            lines, log_message = None, error.message
        facts: list[workshop_dashboard.ToolFact] = []
        for name, snap in self.watcher.snapshots().items():
            if pack_kind(name) != "tool":
                continue
            status = self.watcher.status(name)
            made = status is not None and status.card_state == "passes" and status.approved
            facts.append(workshop_dashboard.ToolFact(name, snap.title, made, snap.report_mtime_ns or 0))
        dashboard = workshop_dashboard.build_dashboard(
            entries=entries,
            lines=lines,
            tools=facts,
            tool_packs=len(self._tool_names()),
            decide=self._below_stock_offer(shelf, has_printer=has_printer),
            today=self._today(),
            currency=currency,
            shelf_message=shelf_message,
            log_message=log_message,
            missing_settings=missing_settings,
        )
        return dashboard, entries

    def _situation(
        self,
        view: str,
        pack: str | None,
        example: str | None,
        *,
        setup_finished: bool,
        has_printer: bool,
        dashboard: workshop_dashboard.Dashboard,
        shelf: ShelfState,
    ) -> Situation:
        """What the Next_Step_Line table looks at, for the view the page sent."""
        first = dashboard.first_reprint
        base = Situation(
            view=view,  # type: ignore[arg-type]
            setup_finished=setup_finished,
            has_printer=has_printer,
            reprint_name=first.name if first is not None else None,
            reprint_gap=first.gap if first is not None else 0,
        )
        if view != "object":
            return base
        if example is not None:
            return replace(base, is_example=True, kind=pack_kind(example) or "tool")
        assert pack is not None
        facts = self.watcher.facts(pack)
        return replace(
            base,
            kind=pack_kind(pack) or "tool",
            block=block_reason(facts, shelf) if facts is not None else None,
            status=self.watcher.status(pack),
        )

    def _overview(self, request: ApiRequest) -> ApiResponse:
        """``GET /api/overview?view=&pack=&example=&since=``: everything the page polls for (Requirements 4.7, 15.2).

        The body: ``instance``, ``revision``, ``startCommand``, ``view``, ``nextStep``, ``settings`` (the settings
        document), ``setup`` (the Setup_Checklist state), ``printers``, ``tools`` (the Tools list), ``shelf`` (the
        summary: ``readable``, ``message``, ``count``, ``belowStock``), ``dashboard``, ``events`` (after ``since``) and
        ``examples`` (the two Example_Packs).
        """
        query = request.query
        view = (query.get("view") or ["dashboard"])[0]
        pack = query["pack"][0] if query.get("pack") else None
        example = query["example"][0] if query.get("example") else None
        since_values = query.get("since") or []
        bad = (
            view not in VIEWS
            or any(len(query.get(key, [])) > 1 for key in ("view", "pack", "example", "since"))
            or (since_values and NUMBER_RE.fullmatch(since_values[0]) is None)
            or (pack is not None and not is_pack_name(pack))
            or (example is not None and (not is_pack_name(example) or pack is not None))
            or (view == "object" and pack is None and example is None)
        )
        if bad:
            return _error(400, "bad_query", MSG_BAD_QUERY)
        since = int(since_values[0]) if since_values else 0
        self.watcher.set_open_pack(pack if view == "object" else None)
        read = self.settings.read()
        document = workshop_settings.summary(read)
        setup = workshop_settings.setup_state(read)
        has_printer = bool(read.settings.printers)
        shelf = self.shelf_state()
        dashboard, entries = self._dashboard(
            shelf,
            has_printer=has_printer,
            currency=read.settings.currency,
            missing_settings=workshop_dashboard.missing_cost_settings(read.settings),
        )
        situation = self._situation(
            view,
            pack,
            example,
            setup_finished=bool(setup["finished"]),
            has_printer=has_printer,
            dashboard=dashboard,
            shelf=shelf,
        )
        body: dict[str, Any] = {
            "instance": request.server.instance,
            "revision": self.watcher.revision,
            "startCommand": self._start_command(request.server.system),
            "view": view,
            "nextStep": next_step(situation),
            "settings": document["settings"],
            "setup": setup,
            "printers": document["settings"].get("printers", []),
            "tools": self._tool_rows(),
            "shelf": {
                "readable": entries is not None,
                "message": dashboard.shelf_message,
                "count": len(entries) if entries is not None else 0,
                "belowStock": len(dashboard.below_stock),
            },
            "dashboard": dashboard.as_json(),
            "events": [
                {"id": e.id, "pack": e.pack, "ifOpen": e.if_open, "ifOther": e.if_other}
                for e in self.watcher.events(since)
            ],
            "examples": self.examples_list(),
        }
        return ApiResponse(200, body)

    def _stop(self, request: ApiRequest) -> ApiResponse:
        """``main.py --stop``: answer first, then let the server end (the app closes when the server closes)."""
        request.server.request_shutdown()
        return ApiResponse(200, {"stopping": True})

    def _identity(self, request: ApiRequest) -> ApiResponse:
        server = request.server
        return ApiResponse(
            200,
            {
                "app": APP_ID,
                "repository": repository_id(self.paths.root),
                "instance": server.instance,
                "pid": os.getpid(),
                "port": server.port,
            },
        )
