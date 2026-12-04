"""StudioApp: the routes behind ``/api/...``. One handler per route, returning plain data.

The server (``studio_server``) has already passed the request through its gate. Tests can call ``handle`` without
HTTP. The chat routes and the chat step of the shutdown come later: ``add_routes`` and ``add_stop_step`` are the hook
points, and ``chat_state`` / ``chat_available`` are the two facts the overview needs from the chat.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import studio_chat as chat
from studio_approve import approve
from studio_builds import (
    FAILED_TEXT,
    STATE_FAILED,
    STATE_QUEUED,
    STATE_READY,
    STATE_RUNNING,
    STATE_TOO_LARGE,
    BuildManager,
    BuildStatus,
)
from studio_files import (
    StrictJSONError,
    get_logger,
    parse_strict_json,
    read_bounded,
    read_design_bytes,
)
from studio_history import HistoryKeeper, Version
from studio_body import posed_vertices
from studio_parts_routes import PartsRoutes, blocked_reason, merge_marks, pack_parts_inside
from studio_paths import StudioPaths, is_pack_name, pack_dir
from studio_report import WORDING, ParsedReport, Unreadable, parse_report, short_reason
from studio_runner import CheckAlreadyRunning, CheckEnd, CheckRunner, run_captured
from studio_server import APP_ID, ApiRequest, ApiResponse, repository_id
from studio_settings import (
    PrinterError,
    StudioState,
    custom_printer_document,
    default_printer_document,
    list_printer_document,
    load_printer_list,
    printer_file_is_readable,
    printer_list_is_complete,
    reopen_pack,
    saved_theme,
    welcome_finished,
    welcome_items,
    welcome_visible,
    write_printer_file,
)
from studio_slicers import (
    FREE_SLICER_URL,
    SLICER_IDS,
    Slicer,
    SlicerRoots,
    SlicerStartError,
    find_slicers,
    start_slicer,
)
from studio_status import PackFacts, PackStatus, Situation, next_step, print_gate
from studio_watcher import PackSnapshot, Watcher

SHA_RE = re.compile(r"[0-9a-f]{64}")
NUMBER_RE = re.compile(r"[0-9]{1,9}")
ENGINE_TIMEOUT_S = 120.0
#: The settings the page may save. The Halloween decorations are always on, so there is no setting for them.
SETTING_KEYS = ("theme", "slicer", "lastPack", "welcome")
THEMES = ("system", "light", "dark")
DEFAULT_THEME = "system"  # for a person who has not chosen a theme yet; a saved choice always wins
WELCOME_SETTINGS = ("kiroLogin", "skipped", "reopened")

ChatState = Callable[[], str]
Route = Callable[[ApiRequest], ApiResponse]
Loader = Callable[[Path], object]
EngineCheck = Callable[[], tuple[bool, str]]

MSG_NO_PAGE = "There is no such page in Mold & Magic. Go back to My objects."
MSG_METHOD = "This action is not available here."
MSG_BAD_QUERY = "That address is not valid. Go back to My objects."
MSG_BAD_BODY = "The Mold & Magic page sent something it should not have. Reload it."
MSG_NO_VERSION = "There is no such version of this object. Go back to the current version."
MSG_NOT_READY = "The part is not ready to print."
MSG_NO_DESIGN = "This object has no design yet. Answer Kiro's questions first."
MSG_CHECKING = "A check is already running for this object. Wait for it to finish."
MSG_CHANGED = "The design changed while you were looking at it. Look at the new version, then approve it."
MSG_NO_SLICER = "That slicer was not found on this computer. Choose another one, or click Download STL."
MSG_SLICER_FAILED = "The slicer could not be started. Click Download STL and open the file in your slicer."
MSG_PRINTER_LIST = "The list of printers could not be read. Choose My printer is not in the list, or ask Kiro to repair it."
MSG_BAD_SETTING = "That setting is not valid. Reload the page and try again."
MSG_HISTORY_MEMORY = (
    "Mold & Magic could not save this object's History to disk, so it cannot record the approval. "
    "Ask Kiro to check that the packs folder can be written."
)
MSG_WRITE_FAILED = "Mold & Magic could not save that. Try again."
MSG_BUILDING_DESIGN = "The 3D view needs a design that can be read."

# --- Small helpers ---------------------------------------------------------------------------------------------------


def _error(status: int, code: str, message: str) -> ApiResponse:
    return ApiResponse.error(status, code, message)


def _utc(ns: int) -> str:
    return datetime.fromtimestamp(ns / 1e9, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pack_number(pack: str) -> int:
    return int(pack[2:].split("_", 1)[0])


def _number_text(value: object) -> str:
    return f"{value:g}" if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)


def _rule_title(rule: str) -> str:
    wording = WORDING.get(rule)
    return wording.title if wording is not None else short_reason(rule)


def _default_loader(folder: Path) -> object:
    from shapein3d.parts import load_design

    return load_design(folder)


def _run_engine_check() -> tuple[bool, str]:
    """Run ``studio_build_worker.py --engine-check`` in a child process."""
    script = Path(__file__).with_name("studio_build_worker.py")
    failed = (False, "The design engine does not work. Run the setup script again and restart Mold & Magic.")
    result = run_captured([sys.executable, str(script), "--engine-check"], timeout=ENGINE_TIMEOUT_S)
    try:
        document = json.loads(result.stdout.decode("utf-8").strip().splitlines()[-1])
    except (ValueError, IndexError, UnicodeDecodeError):
        return failed
    if not isinstance(document, dict) or not isinstance(document.get("text"), str):
        return failed
    return document.get("ok") is True and result.returncode == 0, str(document["text"])


# --- The app ---------------------------------------------------------------------------------------------------------


class StudioApp:
    """Builds the parts (history, builds, watcher, check runner, state) and answers every ``/api/...`` request."""

    def __init__(
        self,
        paths: StudioPaths,
        *,
        history: HistoryKeeper | None = None,
        builds: BuildManager | None = None,
        checker: CheckRunner | None = None,
        state: StudioState | None = None,
        loader: Loader = _default_loader,
        slicer_roots: SlicerRoots | None = None,
        slicer_start: Callable[[list[str]], None] | None = None,
        engine_check: EngineCheck = _run_engine_check,
        clock_ns: Callable[[], int] = time.time_ns,
        watcher: Watcher | None = None,
    ) -> None:
        self.paths = paths
        self.history = history or HistoryKeeper(paths.packs)
        self.builds = builds or BuildManager()
        self.checker = checker or CheckRunner(paths.root, paths.logs)
        self.state = state or StudioState(paths.state)
        self._loader = loader
        self._slicer_roots = slicer_roots
        self._slicer_start = slicer_start
        self._engine_check = engine_check
        self._clock = clock_ns
        self.watcher = watcher or Watcher(
            paths,
            self.history,
            self.builds,
            clock_ns=clock_ns,
            loader=loader,
            saved_printer=self.saved_printer,
            checking=self.checker.is_running,
        )
        #: The chat's phase name (``studio_settings.CHAT_STATES``) and whether Chat_Available. Tasks 16.x replace them.
        self.chat_state: ChatState = lambda: "NotFound"
        self.chat_available: Callable[[], bool] = lambda: False
        self._routes: dict[str, Route] = {}
        self._start_steps: list[Callable[[], None]] = []
        self._stop_steps: list[Callable[[], None]] = []
        self._lock = threading.Lock()
        self._stopped = False
        #: True from the moment Mold & Magic is told to stop: chat routes stop answering (design, Closing chat).
        self.closing = False
        self._page_loaded = False
        self._reopened = False
        self._engine: tuple[str, str] = ("checking", "Checking the design engine…")
        self._engine_thread: threading.Thread | None = None
        #: Build around my parts: the parts library (read now; a bad file turns the feature off, never Mold & Magic).
        self.parts = PartsRoutes(self.saved_printer)
        self._routes["parts"] = self.parts

    # -- Start, hooks and stop ----------------------------------------------------------------------------------------

    def start(self) -> None:
        """Start the watcher, the engine check and the added start steps (the chat).

        Call it after the bind and the Studio_State write, and never in a server that exits with code 3 or 4.
        """
        self.watcher.start()
        for step in self._start_steps:
            try:
                step()
            except Exception as error:  # noqa: BLE001 - one failing step must not stop Mold & Magic
                get_logger().error("start step failed: %s", error.__class__.__name__)
        if self._engine_thread is None:
            self._engine_thread = threading.Thread(target=self._run_engine, name="studio-engine", daemon=True)
            self._engine_thread.start()

    def _run_engine(self) -> None:
        try:
            ok, text = self._engine_check()
        except Exception as error:  # noqa: BLE001 - any failure means the engine does not work
            get_logger().error("engine check failed: %s", error.__class__.__name__)
            ok, text = False, "The design engine does not work. Run the setup script again and restart Mold & Magic."
        self._engine = ("ready" if ok else "failed", text)

    def add_routes(self, name: str, route: Route) -> None:
        """Hook point: ``route`` answers every ``/api/<name>/...`` request (the chat routes use ``"chat"``)."""
        self._routes[name] = route

    def add_start_step(self, step: Callable[[], None]) -> None:
        """Hook point: ``step`` runs in ``start()`` after the watcher (the chat step)."""
        self._start_steps.append(step)

    def add_stop_step(self, step: Callable[[], None]) -> None:
        """Hook point: ``step`` runs when Mold & Magic stops, before the watcher and the build worker (the chat step)."""
        self._stop_steps.append(step)

    def close(self) -> None:
        """Stop Mold & Magic's parts, once: the added steps first, then the watcher, then the build worker."""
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
        method = request.method
        if seg == ("api", "identity"):
            return self._only("GET", method, self._identity, request)
        if seg == ("api", "overview"):
            return self._only("GET", method, self._overview, request)
        if seg == ("api", "printers"):
            return self._only("GET", method, self._printers, request)
        if seg == ("api", "settings"):
            return self._only("POST", method, self._settings, request)
        if seg == ("api", "printer"):
            return self._only("POST", method, self._printer, request)
        if seg == ("api", "stop"):
            return self._only("POST", method, self._stop, request)
        if len(seg) >= 3 and seg[1] == "packs" and request.pack is not None and request.pack_dir is not None:
            return self._pack_route(request)
        return _error(404, "no_such_page", MSG_NO_PAGE)

    @staticmethod
    def _only(allowed: str, method: str, handler: Route, request: ApiRequest) -> ApiResponse:
        if method != allowed:
            return _error(405, "method_not_allowed", MSG_METHOD)
        return handler(request)

    def _pack_route(self, request: ApiRequest) -> ApiResponse:
        seg, method = request.segments, request.method
        if len(seg) == 3:
            return self._only("GET", method, self._pack_view, request)
        if len(seg) == 5 and seg[3] == "versions":
            return self._only("GET", method, self._version_view, request)
        if len(seg) == 5 and seg[3] == "meshes":
            return self._only("GET", method, self._meshes, request)
        if len(seg) == 4 and seg[3] == "part.stl":
            return self._only("GET", method, self._download, request)
        if len(seg) == 4 and seg[3] == "check":
            return self._only("POST", method, self._check, request)
        if len(seg) == 4 and seg[3] == "approve":
            return self._only("POST", method, self._approve, request)
        if len(seg) == 4 and seg[3] == "open-in-slicer":
            return self._only("POST", method, self._open_in_slicer, request)
        return _error(404, "no_such_page", MSG_NO_PAGE)

    # -- Shared readers -----------------------------------------------------------------------------------------------

    def saved_printer(self) -> Mapping[str, Any] | None:
        """The Printer_File's content when it can be read, otherwise None."""
        path = self.paths.printer_file
        if not printer_file_is_readable(path):
            return None
        try:
            document = parse_strict_json(read_bounded(path))
        except (OSError, StrictJSONError):
            return None
        return document if isinstance(document, dict) else None

    def _slicers(self) -> list[Slicer]:
        return find_slicers(self._slicer_roots)

    def _snapshot(self, pack: str) -> PackSnapshot | None:
        """The pack's snapshot; a pack folder the watcher has not looked at yet is waited for briefly."""
        deadline = time.monotonic() + 2.0
        while True:
            snap = self.watcher.snapshot(pack)
            if snap is not None or time.monotonic() >= deadline:
                return snap
            self.watcher.wait_for_revision(self.watcher.revision, 0.25)

    def _disk_facts(self, pack: str, folder: Path) -> tuple[PackFacts, str | None]:
        """The Print_Gate's facts read from disk now (not from the watcher), and the design's SHA-256."""
        now = self._clock()
        design_path = folder / "design.json"
        try:
            design_mtime = os.stat(design_path).st_mtime_ns
            data = read_design_bytes(design_path)
        except OSError:
            return PackFacts(name=pack, now_ns=now), None
        sha = hashlib.sha256(data).hexdigest()
        try:
            self._loader(folder)
            loads = len(data) < 1_000_001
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
        # Whether a report may be for an earlier version is known only to the watcher. A report it has not seen yet
        # is held back, so the gate never opens on a result the watcher has not judged.
        maybe = snap is None or snap.report_mtime_ns != report_mtime or snap.maybe_earlier
        facts = PackFacts(
            name=pack,
            now_ns=now,
            design_exists=True,
            design_loads=loads,
            design_mtime_ns=design_mtime,
            report=report,
            report_mtime_ns=report_mtime,
            stl_mtime_ns=stl_mtime,
            maybe_earlier=maybe,
        )
        return facts, sha

    def _situation(
        self, view: str, status: PackStatus | None, *, old: bool = False, started: int | None = None
    ) -> Situation:
        snaps = self.watcher.snapshots()
        state = self.state.read()
        return Situation(
            view="object" if view == "object" else "objects",
            welcome_unfinished=self._welcome_unfinished(state),
            chat_available=bool(self.chat_available()),
            pack_count=len(snaps),
            highest_pack_number=max((_pack_number(name) for name in snaps), default=0),
            started=started,
            old_version=old,
            status=status,
            slicer_found=bool(self._slicers()),
        )

    def _welcome_unfinished(self, state: Mapping[str, Any]) -> bool:
        return welcome_visible(state, False)

    # -- GET /api/identity and /api/overview --------------------------------------------------------------------------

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

    @staticmethod
    def _query_int(request: ApiRequest, name: str) -> int | None | str:
        """The query value as a number, None when absent, or ``"bad"``."""
        values = request.query.get(name)
        if not values:
            return None
        if len(values) != 1 or NUMBER_RE.fullmatch(values[0]) is None:
            return "bad"
        return int(values[0])

    def _overview(self, request: ApiRequest) -> ApiResponse:
        query = request.query
        view = (query.get("view") or ["list"])[0]
        pack: str | None = query["pack"][0] if query.get("pack") else None
        old = self._query_int(request, "old")
        started = self._query_int(request, "started")
        since = self._query_int(request, "since")
        if (
            view not in ("list", "object")
            or "bad" in (old, started, since)
            or any(len(query.get(key, [])) > 1 for key in ("view", "pack"))
            or (pack is not None and not is_pack_name(pack))
            or (view == "object" and pack is None)
        ):
            return _error(400, "bad_query", MSG_BAD_QUERY)
        self._page_loaded = True
        self.watcher.set_open_pack(pack if view == "object" else None)
        snaps = self.watcher.snapshots()
        state = self.state.read()

        cards = []
        for name in sorted(snaps, key=_pack_number, reverse=True):
            snap = snaps[name]
            status = self.watcher.status(name)
            if status is None:
                continue
            current = snap.report_mtime_ns is not None and snap.report_mtime_ns >= snap.design_mtime_ns
            cards.append(
                {
                    "pack": name,
                    "number": _pack_number(name),
                    "title": snap.title,
                    "folder": name,
                    "state": status.card_state,
                    "stateText": status.card_text,
                    "approved": status.approved,
                    "reportTime": _utc(snap.report_mtime_ns) if current and snap.report_mtime_ns is not None else None,
                }
            )
        open_status = self.watcher.status(pack) if view == "object" and pack is not None else None
        situation = self._situation(
            view,
            open_status,
            old=isinstance(old, int),
            started=started if isinstance(started, int) else None,
        )
        welcome, state = self._welcome(state)
        body = {
            "instance": request.server.instance,
            "revision": self.watcher.revision,
            "platform": request.server.system,
            "startCommand": self._start_command(request.server.system),
            "nextStep": next_step(situation),
            "packs": cards,
            "skipped": self._skipped(),
            "events": [
                {"id": e.id, "pack": e.pack, "ifOpen": e.if_open, "ifOther": e.if_other}
                for e in self.watcher.events(since if isinstance(since, int) else 0)
            ],
            "welcome": welcome,
            "settings": self._settings_view(state, snaps),
        }
        return ApiResponse(200, body)

    @staticmethod
    def _start_command(system: str) -> str:
        if system == "windows":
            return ".venv\\Scripts\\python.exe my_apps\\MoldAndMagic\\main.py"
        return ".venv/bin/python my_apps/MoldAndMagic/main.py"

    def _skipped(self) -> dict[str, Any]:
        folders = list(self.watcher.skipped())
        if not folders:
            return {"folders": [], "text": None}
        listed = ", ".join(folders)
        if len(folders) == 1:
            text = f"Mold & Magic skips 1 folder in packs/ whose name is not OB<n>_<name>: {listed}. Kiro can rename it."
        else:
            text = (
                f"Mold & Magic skips {len(folders)} folders in packs/ whose names are not OB<n>_<name>: {listed}. "
                "Kiro can rename them."
            )
        return {"folders": folders, "text": text}

    @staticmethod
    def _settings_view(state: Mapping[str, Any], packs: Mapping[str, object]) -> dict[str, Any]:
        return {
            "theme": saved_theme(state.get("theme")) or DEFAULT_THEME,
            "slicer": state.get("slicer") if isinstance(state.get("slicer"), str) else None,
            "lastPack": reopen_pack(state.get("lastPack"), set(packs)),
        }

    def _printer_text(self) -> str | None:
        printer = self.saved_printer()
        if printer is None:
            return None
        bed = printer.get("bed")
        size = " x ".join(_number_text(side) for side in bed) if isinstance(bed, list) else "?"
        model = str(printer.get("model", ""))
        maker = printer.get("maker")
        name = f"{maker} {model}" if isinstance(maker, str) and maker and maker not in model else model
        return f"{name}: {size} mm bed, {_number_text(printer.get('nozzle'))} mm nozzle"

    def _welcome(self, state: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        """The welcome checklist for the overview; records ``finished`` once all four items are ticked together."""
        saved = state.get("welcome") or {}
        engine_state, engine_text = self._engine
        chat_state = self.chat_state()
        items = welcome_items(
            engine_ready=engine_state == "ready",
            page_loaded=self._page_loaded,
            printer_readable=printer_file_is_readable(self.paths.printer_file),
            chat_state=chat_state,
            kiro_login_ticked=bool(saved.get("kiroLogin")),
        )
        if welcome_finished(items) and not saved.get("finished"):
            state = self.state.set_welcome(finished=True)
        by_key = {item.key: item for item in items}
        login = by_key["kiroLogin"]
        login_text = {
            "box": "Tick this after you sign in to Kiro and open this folder",
            "checking": "Checking your Kiro sign-in…",
            "login": "Run `kiro-cli login` in a terminal, then click Start chat again",
            "reason": "Kiro chat did not start. Click Start chat again",
        }.get(login.action, "Signed in to Kiro")
        printer_text = self._printer_text()
        body = {
            "show": welcome_visible(state, self._reopened),
            "finished": bool((state.get("welcome") or {}).get("finished")),
            "engine": {"state": engine_state, "text": engine_text},
            "studio": {"ticked": by_key["studio"].ticked},
            "kiroLogin": {
                "mode": "manual" if login.action == "box" else "automatic",
                "action": login.action,
                "ticked": login.ticked,
                "text": login_text,
            },
            "printer": {"saved": by_key["printer"].ticked, "text": printer_text or "Choose your printer"},
        }
        return body, state

    # -- GET /api/printers --------------------------------------------------------------------------------------------

    def _printers(self, request: ApiRequest) -> ApiResponse:
        printers = load_printer_list(self.paths.assets / "printers.json")
        if not printer_list_is_complete(printers):
            get_logger().warning("printer_list_broken entries=%d", len(printers))
            return _error(500, "printer_list_broken", MSG_PRINTER_LIST)
        return ApiResponse(
            200,
            {
                "printers": [
                    {
                        "id": p.id,
                        "maker": p.maker,
                        "model": p.model,
                        "bed": list(p.bed),
                        "nozzle": p.nozzle,
                        "source": p.source,
                        "read": p.read,
                    }
                    for p in printers
                ],
                "saved": self.saved_printer(),
            },
        )

    # -- GET pack and version views -----------------------------------------------------------------------------------

    def _pack_view(self, request: ApiRequest) -> ApiResponse:
        pack = str(request.pack)
        snap = self._snapshot(pack)
        if snap is None:
            return _error(404, "no_such_pack", "There is no such object in Mold & Magic. Go back to My objects.")
        return self._view(pack, request.pack_dir, snap, self.history.newest(pack), old=False)

    def _version_view(self, request: ApiRequest) -> ApiResponse:
        pack = str(request.pack)
        number = request.segments[4]
        snap = self._snapshot(pack)
        if snap is None:
            return _error(404, "no_such_pack", "There is no such object in Mold & Magic. Go back to My objects.")
        found = None
        if NUMBER_RE.fullmatch(number):
            found = next((v for v in self.history.versions(pack) if v.number == int(number)), None)
        if found is None:
            return _error(404, "no_such_version", MSG_NO_VERSION)
        newest = self.history.newest(pack)
        return self._view(pack, request.pack_dir, snap, found, old=newest is None or found.number != newest.number)

    def _view(self, pack: str, folder: Path | None, snap: PackSnapshot, version: Version | None, *, old: bool) -> ApiResponse:
        status = self.watcher.status(pack)
        if status is None or folder is None:
            return _error(404, "no_such_pack", "There is no such object in Mold & Magic. Go back to My objects.")
        approved_line = "Approved" if status.approved else "Not approved yet"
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
        parts_inside = self._parts_inside(folder)
        marks = merge_marks(marks, parts_inside)
        blocked = blocked_reason(parts_inside)
        body: dict[str, Any] = {
            "pack": pack,
            "title": snap.title,
            "folder": pack,
            "state": status.card_state,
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
            "approval": {"approved": status.approved, "text": approved_line},
            "gate": {"holds": status.gate.holds, "why": status.gate.why},
            "maybeEarlier": status.maybe_earlier,
            "checking": self.checker.is_running(pack),
            "offerCheck": status.offer_check,
            "build": self._build_info(pack, folder, snap, version, current=not old),
            "slicers": [{"id": s.id, "name": s.name} for s in self._slicers()],
            "slicerLink": FREE_SLICER_URL,
            "history": self._history_list(pack),
            "historyNote": self.history.note(pack),
            "nextStep": next_step(self._situation("object", status, old=old)),
            "partsInside": parts_inside,
        }
        if blocked is not None:
            body["gate"] = {"holds": False, "why": blocked}
            if body["status"]["kind"] == "pass":
                body["status"] = {**body["status"], "kind": "fail", "line": blocked}
        return ApiResponse(200, body)

    def _parts_inside(self, folder: Path) -> dict[str, Any] | None:
        """The pack's "Parts inside" summary when it was made from a parts list (``parts_inside.json``)."""
        try:
            return pack_parts_inside(folder, self.parts.library, self.saved_printer())
        except Exception as error:  # noqa: BLE001 - a broken parts list must not break the pack view
            get_logger().warning("parts_inside_failed %s", error.__class__.__name__)
            return {"problem": "The parts list could not be read.", "rows": [], "findings": [], "notes": [], "ok": False}

    def _assembled_poses(self, folder: Path) -> dict[str, dict[str, Any]]:
        """Where each part made in print pose sits on the object (a car's wheels), when the design is the one its
        parts list makes; otherwise nothing is moved."""
        info = self._parts_inside(folder)
        if not info or not info.get("designMatches"):
            return {}
        return {str(pose["part"]): pose for pose in info.get("assembled") or []}

    def _parts_block(self, folder: Path) -> ApiResponse | None:
        why = blocked_reason(self._parts_inside(folder))
        return _error(409, "not_ready", why) if why else None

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

    def _request_build(self, pack: str, folder: Path, snap: PackSnapshot, version: Version, current: bool) -> BuildStatus:
        copy = folder / "history" / version.file
        if not copy.is_file():
            return self.builds.status(version.sha256)
        return self.builds.request(
            version.sha256, copy, priority=True, part_names=snap.part_names if current else None
        )

    def _build_info(
        self, pack: str, folder: Path, snap: PackSnapshot, version: Version | None, *, current: bool
    ) -> dict[str, Any]:
        """The ``build`` part of the pack view. Asking for it queues the Version's build."""
        empty: dict[str, Any] = {
            "sha256": version.sha256 if version else None,
            "state": "cannot_show",
            "message": None,
            "size": None,
            "partSizes": [],
            "volumes": [],
            "totalVolume": None,
            "notBuilt": [],
        }
        if version is None:
            return {**empty, "message": MSG_BUILDING_DESIGN}
        if current and not snap.design_loads:
            return {**empty, "message": MSG_BUILDING_DESIGN}
        built = self._request_build(pack, folder, snap, version, current)
        if built.state in (STATE_QUEUED, STATE_RUNNING):
            return {**empty, "state": "building"}
        if built.state == STATE_READY and built.payload is not None:
            payload = built.payload
            return {
                **empty,
                "state": "ready",
                "size": payload["size"]["text"],
                "partSizes": payload["size"]["parts"],
                "volumes": payload["volume"]["parts"],
                "totalVolume": payload["volume"]["total"],
                "notBuilt": payload["notBuilt"],
                "problems": payload["problems"],
            }
        if built.state in (STATE_FAILED, STATE_TOO_LARGE):
            return {**empty, "message": built.message or FAILED_TEXT}
        return {**empty, "state": "building"}

    # -- GET meshes ---------------------------------------------------------------------------------------------------

    def _meshes(self, request: ApiRequest) -> ApiResponse:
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
        built = self._request_build(pack, folder, snap, version, current)
        if built.state in (STATE_FAILED, STATE_TOO_LARGE):
            return _error(409, "cannot_show", built.message or FAILED_TEXT)
        if built.state == STATE_READY and built.payload is not None:
            payload = built.payload
            poses = self._assembled_poses(folder) if current else {}
            parts = []
            for p in payload["parts"]:
                item = {k: p[k] for k in ("name", "colour", "vertices", "triangles")}
                if p["name"] in poses:  # a car's wheel: shown on its shaft, not flat as it prints
                    item["vertices"] = posed_vertices(p["vertices"], poses[p["name"]])
                parts.append(item)
            return ApiResponse(
                200,
                {
                    "sha256": sha,
                    "parts": parts,
                    "components": [
                        {k: c[k] for k in ("name", "colour", "opacity", "vertices", "triangles")}
                        for c in payload["components"]
                    ],
                },
            )
        return ApiResponse(202, {"state": "building"})

    # -- GET part.stl -------------------------------------------------------------------------------------------------

    def _download(self, request: ApiRequest) -> ApiResponse:
        pack, folder = str(request.pack), request.pack_dir
        if folder is None:
            return _error(404, "no_such_pack", "There is no such object in Mold & Magic. Go back to My objects.")
        facts, _ = self._disk_facts(pack, folder)
        gate = print_gate(facts)
        if not gate.holds:
            return _error(409, "not_ready", gate.why or MSG_NOT_READY)
        refused = self._parts_block(folder)
        if refused is not None:
            return refused
        try:
            data = (folder / "part.stl").read_bytes()
        except OSError:
            return _error(409, "not_ready", "The printable file is missing. Click Check it now.")
        return ApiResponse(
            200,
            data,
            "model/stl",
            {"Content-Disposition": f'attachment; filename="{pack}.stl"'},
        )

    # -- POST check, approve and open-in-slicer -----------------------------------------------------------------------

    def _check(self, request: ApiRequest) -> ApiResponse:
        pack, folder = str(request.pack), request.pack_dir
        if folder is None:
            return _error(404, "no_such_pack", "There is no such object in Mold & Magic. Go back to My objects.")
        if not (folder / "design.json").is_file():
            return _error(409, "no_design", MSG_NO_DESIGN)
        _, sha = self._disk_facts(pack, folder)
        self.watcher.note_check_started(pack, sha)
        try:
            self.checker.run_check(folder, self._check_ended)
        except CheckAlreadyRunning:
            return _error(409, "already_checking", MSG_CHECKING)
        return ApiResponse(202, {"checking": True})

    @staticmethod
    def _check_ended(end: CheckEnd) -> None:
        get_logger().info("check_ended pack=%s exit=%s timed_out=%s", end.pack, end.returncode, end.timed_out)

    def _body_sha(self, request: ApiRequest) -> str | None:
        value = (request.body or {}).get("sha256")
        return value if isinstance(value, str) and SHA_RE.fullmatch(value) else None

    def _approve(self, request: ApiRequest) -> ApiResponse:
        pack, folder = str(request.pack), request.pack_dir
        wanted = self._body_sha(request)
        if folder is None:
            return _error(404, "no_such_pack", "There is no such object in Mold & Magic. Go back to My objects.")
        if wanted is None:
            return _error(400, "bad_body", MSG_BAD_BODY)
        facts, sha = self._disk_facts(pack, folder)
        gate = print_gate(facts)
        if not gate.holds:
            return _error(409, "not_ready", gate.why or MSG_NOT_READY)
        refused = self._parts_block(folder)
        if refused is not None:
            return refused
        newest = self.history.newest(pack)
        if sha != wanted or newest is None or newest.sha256 != sha:
            return _error(409, "design_changed", MSG_CHANGED)
        if self.history.is_memory_only(pack):
            return _error(500, "write_failed", MSG_HISTORY_MEMORY)
        result = approve(folder, newest.number, sha)
        if result.approved:
            return ApiResponse(
                200, {"approved": True, "already": result.outcome == "already", "version": result.version}
            )
        code = result.code or "write_failed"
        return _error(500 if code == "write_failed" else 409, code, result.message)

    def _open_in_slicer(self, request: ApiRequest) -> ApiResponse:
        pack, folder = str(request.pack), request.pack_dir
        chosen = (request.body or {}).get("slicer")
        if folder is None:
            return _error(404, "no_such_pack", "There is no such object in Mold & Magic. Go back to My objects.")
        if not isinstance(chosen, str) or chosen not in SLICER_IDS:
            return _error(404, "no_such_slicer", MSG_NO_SLICER)
        facts, _ = self._disk_facts(pack, folder)
        gate = print_gate(facts)
        if not gate.holds:
            return _error(409, "not_ready", gate.why or MSG_NOT_READY)
        refused = self._parts_block(folder)
        if refused is not None:
            return refused
        slicer = next((s for s in self._slicers() if s.id == chosen), None)
        if slicer is None:
            return _error(404, "no_such_slicer", MSG_NO_SLICER)
        try:
            start_slicer(slicer, str((folder / "part.stl").resolve()), start=self._slicer_start)
        except SlicerStartError as error:
            get_logger().warning("slicer_failed code=%s", error.code)
            return _error(500, "slicer_failed", MSG_SLICER_FAILED)
        return ApiResponse(200, {"opening": slicer.name})

    # -- POST settings, printer and stop ------------------------------------------------------------------------------

    def _settings(self, request: ApiRequest) -> ApiResponse:
        body = request.body or {}
        bad = _error(400, "bad_setting", MSG_BAD_SETTING)
        if any(key not in SETTING_KEYS for key in body):
            return bad
        changes: list[Callable[[dict[str, Any]], None]] = []
        if "theme" in body:
            theme = body["theme"]
            if theme not in THEMES:
                return bad
            changes.append(lambda s: s.__setitem__("theme", theme))
        if "slicer" in body:
            slicer = body["slicer"]
            if slicer is not None and slicer not in SLICER_IDS:
                return bad
            changes.append(lambda s: s.pop("slicer", None) if slicer is None else s.__setitem__("slicer", slicer))
        if "lastPack" in body:
            last = body["lastPack"]
            if last is not None and not is_pack_name(last):
                return bad
            changes.append(lambda s: s.pop("lastPack", None) if last is None else s.__setitem__("lastPack", last))
        reopened: bool | None = None
        if "welcome" in body:
            welcome = body["welcome"]
            if (
                not isinstance(welcome, dict)
                or any(key not in WELCOME_SETTINGS for key in welcome)
                or any(not isinstance(value, bool) for value in welcome.values())
            ):
                return bad
            stored = {k: v for k, v in welcome.items() if k != "reopened"}
            reopened = welcome.get("reopened")
            if stored:
                changes.append(lambda s: s.setdefault("welcome", {}).update(stored))

        def apply(state: dict[str, Any]) -> None:
            for change in changes:
                change(state)

        state = self.state.update(apply)
        if reopened is not None:
            self._reopened = reopened
        return ApiResponse(200, self._settings_view(state, self.watcher.snapshots()))

    def _printer(self, request: ApiRequest) -> ApiResponse:
        body = request.body or {}
        choice = body.get("choice")
        bad_list = "That printer is not in the list. Choose one from the list, or choose My printer is not in the list."
        try:
            if choice == "list":
                found = next((p for p in load_printer_list(self.paths.assets / "printers.json") if p.id == body.get("id")), None)
                if found is None:
                    return _error(400, "bad_printer", bad_list)
                document = list_printer_document(found)
            elif choice == "custom":
                document = custom_printer_document(body.get("bed"), body.get("nozzle"))
            elif choice == "unknown":
                document = default_printer_document()
            else:
                return _error(400, "bad_printer", "Choose a printer from the list, or tell Mold & Magic the sizes.")
        except PrinterError as error:
            return _error(400, "bad_printer", str(error))
        try:
            write_printer_file(self.paths.printer_file, document)
        except OSError:
            return _error(500, "write_failed", MSG_WRITE_FAILED)
        return ApiResponse(200, document)

    def _stop(self, request: ApiRequest) -> ApiResponse:
        """Answer, then end: chat first (its routes stop answering at once), the watcher and the worker, the server."""
        self.closing = True
        server = request.server

        def finish() -> None:
            try:
                self.close()
            finally:
                server.request_shutdown()

        threading.Thread(target=finish, name="studio-stop", daemon=True).start()
        return ApiResponse(200, {"stopping": True})


# --- The chat routes -------------------------------------------------------------------------------------------------

MSG_CHAT_BAD = "The Mold & Magic page sent something it should not have. Reload it."
MSG_NO_PACK = "There is no such object in Mold & Magic. Go back to My objects."
MSG_NO_TURN = "Kiro is not answering anything right now."
MSG_TURN_FIRST = "Press Stop first, then click New chat."
MSG_CLOSING = "Kiro chat is closing; try again in a moment."
MSG_INSTALL_FIRST = "Install the Kiro CLI first, then restart Mold & Magic."
CHAT_SEND_KEYS = frozenset({"kind", "text", "pack"})
SEND_STATUS = {
    "turn_running": 409,
    "chat_not_available": 409,
    "empty_message": 400,
    "message_too_long": 400,
    "no_such_pack": 404,
    "bad_kind": 400,
}
#: The bridge's phase as ``studio_settings.CHAT_STATES`` names it (the welcome checklist and the Next_Step_Line).
CHAT_STATE_NAMES = {
    chat.IDLE: "Starting",
    chat.NOT_FOUND: "NotFound",
    chat.STARTING: "Starting",
    chat.SIGNED_OUT: "SignedOut",
    chat.READY: "Ready",
    chat.IN_TURN: "InTurn",
    chat.CANCELLING: "Cancelling",
    chat.RESECURING: "Resecuring",
    chat.ENDING: "Ending",
    chat.FAILED: "Failed",
    chat.STOPPED: "Ending",
}


class ChatRoutes:
    """``POST /api/chat/poll``, ``send``, ``stop`` and ``new``: thin handlers over the ChatBridge.

    The server's gate has already checked the Host, the method, the Origin, the token and the body. The text that goes
    to Kiro is built by the bridge from ``kind`` and the person's text, never here.
    """

    def __init__(self, app: StudioApp, bridge: chat.ChatBridge) -> None:
        self.app = app
        self.bridge = bridge

    def __call__(self, request: ApiRequest) -> ApiResponse:
        seg = request.segments
        if len(seg) != 3 or seg[2] not in ("poll", "send", "stop", "new"):
            return _error(404, "no_such_page", MSG_NO_PAGE)
        if request.method != "POST":
            return _error(405, "method_not_allowed", MSG_METHOD)
        if self.app.closing:
            return _error(409, "chat_closing", MSG_CLOSING)
        body = request.body or {}
        if seg[2] == "poll":
            return self._poll(body)
        if seg[2] == "send":
            return self._send(body)
        if seg[2] == "stop":
            return self._stop()
        return self._new()

    @staticmethod
    def _bad() -> ApiResponse:
        return _error(400, "bad_chat_request", MSG_CHAT_BAD)

    def _poll(self, body: dict[str, Any]) -> ApiResponse:
        conversation, after = body.get("conversation"), body.get("after")
        if set(body) - {"conversation", "after"}:
            return self._bad()
        if conversation is not None and not isinstance(conversation, str):
            return self._bad()
        if after is not None and (not isinstance(after, int) or isinstance(after, bool) or after < 0):
            return self._bad()
        return ApiResponse(200, self.bridge.poll(conversation, after))

    def _send(self, body: dict[str, Any]) -> ApiResponse:
        kind, text, pack = body.get("kind"), body.get("text"), body.get("pack")
        if (
            set(body) - CHAT_SEND_KEYS
            or not isinstance(kind, str)
            or (text is not None and not isinstance(text, str))
            or (pack is not None and not isinstance(pack, str))
        ):
            return self._bad()
        if kind == chat.KIND_CHANGE and pack is not None and pack_dir(self.app.paths, pack) is None:
            return _error(404, "no_such_pack", MSG_NO_PACK)
        result = self.bridge.send(kind, pack if kind == chat.KIND_CHANGE else None, text)
        if result.ok:
            return ApiResponse(202, {"turn": result.turn, "message": result.message})
        code = result.code or "chat_not_available"
        status = SEND_STATUS.get(code, 409)
        if code == "bad_kind":
            return self._bad()
        return _error(status, code, result.line or chat.LINES[chat.FAILED])

    def _stop(self) -> ApiResponse:
        if self.bridge.stop_turn():
            return ApiResponse(202, {"stopping": True})
        return _error(409, "no_turn", MSG_NO_TURN)

    def _new(self) -> ApiResponse:
        phase = self.bridge.state().phase
        if phase == chat.NOT_FOUND:
            return _error(409, "cli_not_found", MSG_INSTALL_FIRST)
        if self.bridge.new_chat():
            return ApiResponse(202, {"starting": True})
        phase = self.bridge.state().phase
        if phase in (chat.IN_TURN, chat.CANCELLING):
            return _error(409, "turn_running", MSG_TURN_FIRST)
        return _error(409, "chat_closing", MSG_CLOSING)


def attach_chat(app: StudioApp, bridge: chat.ChatBridge | None = None, **options: Any) -> chat.ChatBridge:
    """Connect a Chat_Bridge to the app: the four routes, the chat facts, and the start and stop steps.

    The bridge starts in ``app.start()``, which the launcher calls after the bind and the Studio_State write, so a
    server that exits with code 3 or 4 never starts a Chat_Process. ``app.close()`` stops the chat first, then the
    watcher and the build worker. ``options`` go to ``ChatBridge`` (tests pass the stand-in's start and deadlines).
    """
    made = bridge or chat.ChatBridge(app.paths, **options)
    app.add_routes("chat", ChatRoutes(app, made))
    app.add_start_step(made.start)
    app.add_stop_step(made.stop)
    app.chat_state = lambda: CHAT_STATE_NAMES.get(made.state().phase, "Failed")
    app.chat_available = lambda: made.state().available
    return made
