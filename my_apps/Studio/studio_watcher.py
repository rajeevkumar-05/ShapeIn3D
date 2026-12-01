"""The watcher: looks at every pack every 0.5 s and keeps one immutable snapshot of each.

A look reads a file again only when its ``os.stat`` signature changed. ``design.json`` is read, hashed and loaded, and
read once more: when its bytes changed in between, the look is repeated, so the hash and the load always describe the
same content. A file that cannot be read for a moment keeps its last good snapshot. The watcher calls the
HistoryKeeper and the BuildManager, raises a revision on every change (including changes that come only with time),
and keeps the last 50 events.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from studio_builds import BuildManager
from studio_files import (
    DESIGN_READ_BYTES,
    StrictJSONError,
    get_logger,
    parse_strict_json,
    read_bounded,
    read_design_bytes,
)
from studio_history import HistoryKeeper
from studio_paths import StudioPaths, is_pack_name, pack_dir
from studio_report import (
    DesignFacts,
    ParsedReport,
    Unreadable,
    facts_from_design,
    parse_report,
    printer_note,
)
from studio_status import (
    PackFacts,
    PackStatus,
    compute_status,
    count_approved,
    new_pack_notice,
    notice_texts,
)

LOOK_INTERVAL_SECONDS = 0.5
MAX_EVENTS = 50
MAX_DESIGN_ATTEMPTS = 3

_COUNT_HEADING = re.compile(r"^##[ \t]+Check count[ \t]*$", re.IGNORECASE)
_ANY_HEADING = re.compile(r"^##[ \t]")
_COUNT_LINE = re.compile(r"^[ \t]*Failed checks in a row:[ \t]*([0-9]+)[ \t]*$")

Loader = Callable[[Path], object]
Signature = tuple[int, int, int]


def _default_loader(folder: Path) -> object:
    from shapein3d.parts import load_design

    return load_design(folder)


def _problem_texts(error: BaseException) -> tuple[str, ...]:
    problems = getattr(error, "problems", None)
    if isinstance(problems, Sequence) and not isinstance(problems, (str, bytes)):
        texts = tuple(str(getattr(problem, "text", problem)) for problem in problems)
        if texts:
            return texts
    return ("The design could not be loaded.",)


def failed_in_a_row(notes: str) -> int | None:
    """The number of the line ``Failed checks in a row: <n>`` under ``## Check count``, or None."""
    inside = False
    for line in notes.splitlines():
        if _COUNT_HEADING.match(line):
            inside = True
        elif _ANY_HEADING.match(line):
            inside = False
        elif inside:
            found = _COUNT_LINE.match(line)
            if found:
                return int(found.group(1))
    return None


def card_title(answers: object, pack: str) -> str:
    """The ``object`` of ``answers.json`` when it is a non-empty string, otherwise the folder name with spaces."""
    if isinstance(answers, Mapping):
        value = answers.get("object")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return pack.replace("_", " ")


def _signature(info: os.stat_result) -> Signature:
    return (info.st_mtime_ns, info.st_size, info.st_ino)


def _iso(ns: int) -> str:
    return datetime.fromtimestamp(ns / 1e9).astimezone().isoformat(timespec="seconds")


# --- Snapshots and events ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PackSnapshot:
    """Everything the watcher knows about one pack. Never changed after it is made."""

    name: str
    title: str
    design_exists: bool = False
    design_loads: bool = False
    design_mtime_ns: int = 0
    design_sha256: str | None = None
    design_problems: tuple[str, ...] = ()
    design_facts: DesignFacts = field(default_factory=DesignFacts)
    design_printer: Mapping[str, Any] | None = None
    part_names: tuple[str, ...] = ()
    version_number: int | None = None
    report: ParsedReport | Unreadable | None = None
    report_mtime_ns: int | None = None
    report_sha256: str | None = None
    report_missing_since_ns: int | None = None
    stl_mtime_ns: int | None = None
    maybe_earlier: bool = False
    approved: bool = False
    failed_in_a_row: int | None = None


@dataclass(frozen=True)
class WatchEvent:
    """A new pack or a new Current_Report, with the two Notice texts."""

    id: int
    kind: str
    pack: str
    if_open: str
    if_other: str


@dataclass
class _Internal:
    """Private bookkeeping of one pack (touched only by the look loop)."""

    design_sig: Signature | None = None
    report_sig: Signature | None = None
    answers_sig: Signature | None = None
    notes_sig: Signature | None = None
    stl_sig: Signature | None = None
    answers: object = None
    versions_at_report: int | None = None
    announced_report: tuple[int, str] | None = None
    check_started_sha: str | None = None
    requested_sha: str | None = None
    design_data: bytes | None = None


def _status_signature(status: PackStatus) -> tuple[object, ...]:
    return (
        status.card_state,
        status.status.kind,
        status.status.line,
        status.status.note,
        status.gate.holds,
        status.offer_check,
        status.maybe_earlier,
        status.design_recent,
        status.report_recent,
        len(status.checks),
    )


class Watcher:
    """Looks at every pack, keeps the snapshots and raises a revision whenever anything changes."""

    def __init__(
        self,
        paths: StudioPaths,
        history: HistoryKeeper,
        builds: BuildManager | None = None,
        *,
        clock_ns: Callable[[], int] = time.time_ns,
        loader: Loader = _default_loader,
        saved_printer: Callable[[], Mapping[str, Any] | None] | None = None,
        checking: Callable[[str], bool] | None = None,
        interval: float = LOOK_INTERVAL_SECONDS,
    ) -> None:
        self._paths = paths
        self._history = history
        self._builds = builds
        self._clock = clock_ns
        self._loader = loader
        self._saved_printer = saved_printer
        self._checking = checking
        self._interval = interval
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._snapshots: dict[str, PackSnapshot] = {}
        self._internal: dict[str, _Internal] = {}
        self._signatures: dict[str, tuple[object, ...]] = {}
        self._events: list[WatchEvent] = []
        self._skipped: tuple[str, ...] = ()
        self._revision = 0
        self._next_event = 1
        self._baseline_done = False
        self._open_pack: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- answers for the server -----------------------------------------------------------------------------------

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    def snapshot(self, pack: str) -> PackSnapshot | None:
        with self._lock:
            return self._snapshots.get(pack)

    def snapshots(self) -> dict[str, PackSnapshot]:
        with self._lock:
            return dict(self._snapshots)

    def events(self, after: int = 0) -> list[WatchEvent]:
        with self._lock:
            return [event for event in self._events if event.id > after]

    def skipped(self) -> tuple[str, ...]:
        with self._lock:
            return self._skipped

    def set_open_pack(self, pack: str | None) -> None:
        self._open_pack = pack

    def note_check_started(self, pack: str, sha256: str | None) -> None:
        """A Check it now started on this design content: its report is never marked as for an earlier version."""
        with self._lock:
            internal = self._internal.setdefault(pack, _Internal())
            internal.check_started_sha = sha256

    def facts(self, pack: str, now_ns: int | None = None) -> PackFacts | None:
        snap = self.snapshot(pack)
        if snap is None:
            return None
        return self._facts_of(snap, self._clock() if now_ns is None else now_ns)

    def _facts_of(self, snap: PackSnapshot, now: int) -> PackFacts:
        saved = self._saved_printer() if self._saved_printer is not None else None
        return PackFacts(
            name=snap.name,
            now_ns=now,
            design_exists=snap.design_exists,
            design_loads=snap.design_loads,
            design_mtime_ns=snap.design_mtime_ns,
            design_problems=snap.design_problems,
            design_facts=snap.design_facts,
            report=snap.report,
            report_mtime_ns=snap.report_mtime_ns,
            report_missing_since_ns=snap.report_missing_since_ns,
            stl_mtime_ns=snap.stl_mtime_ns,
            maybe_earlier=snap.maybe_earlier,
            checking=bool(self._checking(snap.name)) if self._checking is not None else False,
            approved=snap.approved,
            failed_in_a_row=snap.failed_in_a_row,
            printer_note=printer_note(snap.design_printer, saved),
        )

    def status(self, pack: str, now_ns: int | None = None) -> PackStatus | None:
        facts = self.facts(pack, now_ns)
        return compute_status(facts) if facts is not None else None

    def wait_for_revision(self, since: int, timeout: float) -> int:
        """Wait until the revision is above ``since`` or ``timeout`` passes; return the revision."""
        with self._cond:
            self._cond.wait_for(lambda: self._revision > since, timeout)
            return self._revision

    # -- running ----------------------------------------------------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="studio-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.look_once()
            except Exception as error:  # noqa: BLE001 - the loop must keep going
                get_logger().error("watcher look failed: %s", error.__class__.__name__)
            self._stop.wait(self._interval)

    # -- one look at every pack -------------------------------------------------------------------------------------

    def look_once(self) -> None:
        """One look over ``packs/``. The first one sets the baseline and raises no event."""
        now = self._clock()
        names: list[str] = []
        skipped: list[str] = []
        try:
            entries = sorted(os.listdir(self._paths.packs))
        except OSError:
            entries = []
            get_logger().warning("packs folder could not be listed")
        for name in entries:
            full = self._paths.packs / name
            try:
                if not full.is_dir():
                    continue
            except OSError:
                continue
            if is_pack_name(name) and pack_dir(self._paths, name) is not None:
                names.append(name)
            else:
                skipped.append(name)

        changed = False
        new_events: list[tuple[str, str, str, str]] = []
        baseline = self._baseline_done
        for name in names:
            try:
                changed |= self._look_pack(name, now, baseline, new_events)
            except Exception as error:  # noqa: BLE001 - keep the last good snapshot
                get_logger().error("look at a pack failed: %s", error.__class__.__name__)

        with self._cond:
            if tuple(skipped) != self._skipped:
                self._skipped = tuple(skipped)
                changed = True
            for kind, pack, if_open, if_other in new_events:
                self._events.append(WatchEvent(self._next_event, kind, pack, if_open, if_other))
                self._next_event += 1
            if new_events:
                del self._events[: max(0, len(self._events) - MAX_EVENTS)]
                changed = True
            changed |= self._time_changes(now)
            self._baseline_done = True
            if changed:
                self._revision += 1
                self._cond.notify_all()

    def _time_changes(self, now: int) -> bool:
        """Compare each pack's status with the last one: statuses change with time alone. Holds the lock."""
        changed = False
        for name, snap in self._snapshots.items():
            signature = _status_signature(compute_status(self._facts_of(snap, now)))
            if self._signatures.get(name) != signature:
                self._signatures[name] = signature
                changed = True
        return changed

    # -- one pack ---------------------------------------------------------------------------------------------------

    def _look_pack(self, name: str, now: int, baseline: bool, new_events: list[tuple[str, str, str, str]]) -> bool:
        folder = self._paths.packs / name
        with self._lock:
            old = self._snapshots.get(name)
            internal = self._internal.setdefault(name, _Internal())
        snap = old if old is not None else PackSnapshot(name=name, title=card_title(None, name))

        snap = self._look_answers(folder, snap, internal)
        snap = self._look_notes(folder, snap, internal)
        snap, data = self._look_design(folder, snap, internal)
        snap = self._look_stl(folder, snap, internal)
        snap, report_is_new = self._look_report(folder, snap, internal, now)
        snap = self._look_history(name, folder, snap, internal, data, report_is_new)

        if baseline and old is None:
            new_events.append(("new_pack", name, *self._pack_notice(snap)))
        if baseline and report_is_new and self._is_current(snap) and isinstance(snap.report, ParsedReport):
            texts = notice_texts(snap.title, snap.report, snap.failed_in_a_row)
            if texts is not None:
                new_events.append(("new_report", name, texts.if_open, texts.if_other))

        if snap != old:
            with self._lock:
                self._snapshots[name] = snap
            return True
        return False

    @staticmethod
    def _pack_notice(snap: PackSnapshot) -> tuple[str, str]:
        texts = new_pack_notice(snap.title)
        return texts.if_open, texts.if_other

    @staticmethod
    def _is_current(snap: PackSnapshot) -> bool:
        return snap.report_mtime_ns is not None and snap.report_mtime_ns >= snap.design_mtime_ns

    def _look_answers(self, folder: Path, snap: PackSnapshot, internal: _Internal) -> PackSnapshot:
        path = folder / "answers.json"
        try:
            info = os.stat(path)
        except FileNotFoundError:
            internal.answers_sig = None
            internal.answers = None
            return replace(snap, title=card_title(None, snap.name))
        except OSError:
            return snap
        sig = _signature(info)
        if sig == internal.answers_sig:
            return snap
        try:
            answers: object = parse_strict_json(read_bounded(path))
        except (StrictJSONError, ValueError):
            answers = None
        except OSError:
            return snap
        internal.answers_sig = sig
        internal.answers = answers
        return replace(snap, title=card_title(answers, snap.name))

    def _look_notes(self, folder: Path, snap: PackSnapshot, internal: _Internal) -> PackSnapshot:
        path = folder / "notes.md"
        try:
            info = os.stat(path)
        except FileNotFoundError:
            internal.notes_sig = None
            return replace(snap, failed_in_a_row=None)
        except OSError:
            return snap
        sig = _signature(info)
        if sig == internal.notes_sig:
            return snap
        try:
            text = read_bounded(path).decode("utf-8", errors="replace")
        except OSError:
            return snap
        internal.notes_sig = sig
        return replace(snap, failed_in_a_row=failed_in_a_row(text))

    def _look_stl(self, folder: Path, snap: PackSnapshot, internal: _Internal) -> PackSnapshot:
        try:
            info = os.stat(folder / "part.stl")
        except FileNotFoundError:
            return replace(snap, stl_mtime_ns=None)
        except OSError:
            return snap
        return replace(snap, stl_mtime_ns=info.st_mtime_ns)

    def _look_design(
        self, folder: Path, snap: PackSnapshot, internal: _Internal
    ) -> tuple[PackSnapshot, bytes | None]:
        """Returns the snapshot and the design bytes that it describes (None when there are none to hand on)."""
        path = folder / "design.json"
        try:
            info = os.stat(path)
        except FileNotFoundError:
            internal.design_sig = None
            internal.design_data = None
            return (
                replace(
                    snap,
                    design_exists=False,
                    design_loads=False,
                    design_mtime_ns=0,
                    design_sha256=None,
                    design_problems=(),
                    design_facts=DesignFacts(),
                    design_printer=None,
                    part_names=(),
                ),
                None,
            )
        except OSError:
            return snap, None
        sig = _signature(info)
        if sig == internal.design_sig and snap.design_exists and internal.design_data is not None:
            return snap, internal.design_data
        for _ in range(MAX_DESIGN_ATTEMPTS):
            try:
                data = read_design_bytes(path)
                loads, problems, parsed = self._load(folder, data)
                again = read_design_bytes(path)
            except OSError:
                return snap, None
            if again != data:
                continue
            internal.design_sig = sig
            internal.design_data = data
            facts = facts_from_design(parsed) if loads else DesignFacts()
            printer = parsed.get("printer") if loads and isinstance(parsed, Mapping) else None
            return (
                replace(
                    snap,
                    design_exists=True,
                    design_loads=loads,
                    design_mtime_ns=info.st_mtime_ns,
                    design_sha256=hashlib.sha256(data).hexdigest(),
                    design_problems=problems,
                    design_facts=facts,
                    design_printer=dict(printer) if isinstance(printer, Mapping) else None,
                    part_names=self._part_names(parsed) if loads else (),
                ),
                data,
            )
        return snap, None

    def _load(self, folder: Path, data: bytes) -> tuple[bool, tuple[str, ...], object]:
        parsed: object = None
        try:
            parsed = parse_strict_json(data)
        except (StrictJSONError, ValueError):
            parsed = None
        if len(data) >= DESIGN_READ_BYTES:
            return False, ("The design file is too large.",), parsed
        try:
            self._loader(folder)
        except Exception as error:  # noqa: BLE001 - every failure is "can't be read"
            return False, _problem_texts(error), parsed
        return True, (), parsed

    @staticmethod
    def _part_names(parsed: object) -> tuple[str, ...]:
        parts = parsed.get("parts") if isinstance(parsed, Mapping) else None
        if not isinstance(parts, Sequence) or isinstance(parts, (str, bytes)):
            return ()
        return tuple(
            str(part["name"]) for part in parts if isinstance(part, Mapping) and isinstance(part.get("name"), str)
        )

    def _look_report(
        self, folder: Path, snap: PackSnapshot, internal: _Internal, now: int
    ) -> tuple[PackSnapshot, bool]:
        """Returns the snapshot and whether a report that was not seen before is now current."""
        path = folder / "report.txt"
        try:
            info = os.stat(path)
        except FileNotFoundError:
            internal.report_sig = None
            if snap.report is not None and snap.report_missing_since_ns is None:
                return replace(snap, report_missing_since_ns=now), False
            return snap, False
        except OSError:
            return snap, False
        sig = _signature(info)
        if sig == internal.report_sig:
            if snap.report_missing_since_ns is not None:
                return replace(snap, report_missing_since_ns=None), False
            return snap, False
        try:
            data = read_bounded(path)
        except OSError:
            return snap, False
        internal.report_sig = sig
        sha = hashlib.sha256(data).hexdigest()
        report = parse_report(data)
        new = (info.st_mtime_ns, sha) != internal.announced_report
        changed = replace(
            snap,
            report=report,
            report_mtime_ns=info.st_mtime_ns,
            report_sha256=sha,
            report_missing_since_ns=None,
        )
        return changed, new and info.st_mtime_ns >= snap.design_mtime_ns

    def _look_history(
        self,
        name: str,
        folder: Path,
        snap: PackSnapshot,
        internal: _Internal,
        data: bytes | None,
        report_is_new: bool,
    ) -> PackSnapshot:
        if not snap.design_exists or data is None or snap.design_sha256 != hashlib.sha256(data).hexdigest():
            return snap
        versions = self._history.look(name, data, problems=snap.design_problems)
        count = len(versions)
        if internal.versions_at_report is None:
            internal.versions_at_report = max(count - 1, 0)
        maybe = snap.maybe_earlier
        if report_is_new:
            marked = count - internal.versions_at_report > 1
            if internal.check_started_sha is not None and internal.check_started_sha == snap.design_sha256:
                marked = False
            maybe = marked
            internal.versions_at_report = count
            if snap.report_mtime_ns is not None and snap.report_sha256 is not None:
                internal.announced_report = (snap.report_mtime_ns, snap.report_sha256)
        newest = versions[-1] if versions else None
        if (
            newest is not None
            and newest.result is None
            and self._is_current(snap)
            and isinstance(snap.report, ParsedReport)
            and snap.report_missing_since_ns is None
            and not snap.design_problems
        ):
            self._history.look(
                name,
                data,
                report=snap.report,
                report_time=_iso(snap.report_mtime_ns or 0),
                maybe_earlier=maybe,
            )
        if newest is not None and snap.report_mtime_ns is not None and internal.announced_report is None:
            internal.announced_report = (snap.report_mtime_ns, snap.report_sha256 or "")
        approved = newest is not None and count_approved(internal.answers, snap.design_sha256, newest.number)
        if newest is not None and snap.design_loads and self._builds is not None:
            if internal.requested_sha != snap.design_sha256:
                internal.requested_sha = snap.design_sha256
                self._builds.request(
                    snap.design_sha256,
                    folder / "history" / newest.file,
                    priority=name == self._open_pack,
                    part_names=snap.part_names,
                )
        return replace(snap, maybe_earlier=maybe, approved=approved, version_number=newest.number if newest else None)
