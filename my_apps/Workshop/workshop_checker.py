"""The AutoChecker: when the Workshop runs the Check_Command on a Pack by itself (D3, N3).

``should_check(facts, now)`` is a pure function of six conditions. ``AutoChecker`` collects the facts at each look of
the watcher, starts the check through ``workshop_runner`` (an argument list, no shell, standard input on the null
device, the log in ``.venv/_logs/workshop-check-<pack>.log`` ending with ``exit <code>``, 900 s timeout) and stops every
running check when the Workshop stops. The Chat_Bridge tells it when it allows a check that Kiro runs
(``kiro_check_started`` and ``kiro_check_ended``).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from workshop_files import get_logger
from workshop_paths import WorkshopPaths, pack_dir, pack_kind
from workshop_runner import CheckAlreadyRunning, CheckEnd, CheckRunner
from workshop_status import has_current_report
from workshop_watcher import Watcher

SECOND_NS = 1_000_000_000
#: A design without a Current_Report is checked after this wait (Requirement 9.2).
AUTO_CHECK_WAIT_NS = 5 * SECOND_NS
#: A check that Kiro runs counts as ended after this long, when nothing else ended it (the design's 15 minutes).
KIRO_CHECK_LIMIT_NS = 900 * SECOND_NS

MSG_TOO_LONG = "The check took too long and was stopped. Ask Kiro to look at this design."
MSG_CANT_READ = "The check could not read this design. Ask Kiro to look at it."


@dataclass(frozen=True)
class CheckFacts:
    """What ``should_check`` needs to know about one Pack at one moment.

    ``no_report_since`` is the time (ns) from which the design content has had no Current_Report, counted again from the
    end of an allowed Kiro check; None while there is a Current_Report. ``kiro_checking`` holds the tool call ids of
    the Check_Commands that the Chat_Bridge allowed for this Pack and that still run.
    """

    sha256: str
    is_pack: bool
    loads: bool
    has_current_report: bool
    no_report_since: int | None
    tried: bool
    kiro_checking: frozenset[str] = frozenset()
    running: bool = False


def should_check(facts: CheckFacts, now: int) -> bool:
    """True exactly when all six conditions hold (Property 23): a Tool_Pack or Part_Pack, a design that loads, no
    Current_Report for at least 5 s, no auto-check yet for this content, no allowed Kiro check running, no check of this
    Pack running."""
    return (
        facts.is_pack
        and facts.loads
        and not facts.has_current_report
        and facts.no_report_since is not None
        and now - facts.no_report_since >= AUTO_CHECK_WAIT_NS
        and not facts.tried
        and not facts.kiro_checking
        and not facts.running
    )


@dataclass
class _Track:
    """Bookkeeping of one Pack."""

    sha256: str | None = None
    no_report_since: int | None = None
    tried: set[str] = field(default_factory=set)
    kiro: dict[str, int] = field(default_factory=dict)
    message_sha: str | None = None
    message: str | None = None


class AutoChecker:
    """Decides at each look whether to start the Check_Command, and starts it."""

    def __init__(
        self,
        paths: WorkshopPaths,
        runner: CheckRunner,
        watcher: Watcher,
        *,
        clock_ns: Callable[[], int] = time.time_ns,
    ) -> None:
        self._paths = paths
        self._runner = runner
        self._watcher = watcher
        self._clock = clock_ns
        self._lock = threading.Lock()
        self._tracks: dict[str, _Track] = {}
        self._stopped = False

    # -- what the Chat_Bridge tells it ---------------------------------------------------------------------------------

    def kiro_check_started(self, pack: str, tool_call_id: str) -> None:
        """The Chat_Bridge allowed a Check_Command of ``pack``: no auto-check starts while it runs."""
        with self._lock:
            self._tracks.setdefault(pack, _Track()).kiro[tool_call_id] = self._clock()

    def kiro_check_ended(self, pack: str, tool_call_id: str) -> None:
        """That Check_Command ended (or its Turn ended, or it ran 15 minutes). The 5-second wait starts again now."""
        with self._lock:
            track = self._tracks.setdefault(pack, _Track())
            if track.kiro.pop(tool_call_id, None) is not None:
                track.no_report_since = self._clock()

    # -- facts and decision --------------------------------------------------------------------------------------------

    def check_facts(self, pack: str, now: int) -> CheckFacts | None:
        """The facts of one Pack, updating its bookkeeping; None when the watcher knows no such Pack."""
        snap = self._watcher.snapshot(pack)
        facts = self._watcher.facts(pack, now)
        if snap is None or facts is None:
            return None
        sha = snap.design_sha256 or ""
        current = has_current_report(facts)
        with self._lock:
            track = self._tracks.setdefault(pack, _Track())
            for call_id, started in list(track.kiro.items()):
                if now - started >= KIRO_CHECK_LIMIT_NS:
                    del track.kiro[call_id]
                    track.no_report_since = now
            if track.sha256 != sha:
                track.sha256 = sha
                track.no_report_since = None
            if current:
                track.no_report_since = None
            elif track.no_report_since is None:
                track.no_report_since = now
            return CheckFacts(
                sha256=sha,
                is_pack=pack_kind(pack) is not None and not facts.is_example,
                loads=snap.design_exists and snap.design_loads and bool(snap.design_sha256),
                has_current_report=current,
                no_report_since=track.no_report_since,
                tried=sha in track.tried,
                kiro_checking=frozenset(track.kiro),
                running=self._runner.is_running(pack),
            )

    def observe(self) -> None:
        """One decision round over every Pack the watcher knows (called at the end of each look)."""
        if self._stopped:
            return
        now = self._clock()
        for pack in sorted(self._watcher.snapshots()):
            try:
                self._consider(pack, now)
            except Exception as error:  # noqa: BLE001 - one Pack must not stop the others
                get_logger().error("auto-check decision failed: %s", error.__class__.__name__)

    def _consider(self, pack: str, now: int) -> None:
        facts = self.check_facts(pack, now)
        if facts is None:
            return
        folder = pack_dir(self._paths, pack)
        if folder is None:
            return
        with self._lock:
            if self._stopped or not should_check(facts, now):
                return
            self._tracks[pack].tried.add(facts.sha256)
        self._watcher.note_check_started(pack, facts.sha256)
        sha = facts.sha256
        try:
            self._runner.run_check(folder, lambda end: self._ended(sha, end))
        except CheckAlreadyRunning:
            return

    def _ended(self, sha: str, end: CheckEnd) -> None:
        """Record how an auto-check ended: a Plain_Message for a timeout or for a design the check could not read."""
        if self._stopped:
            return
        text: str | None = None
        if end.timed_out:
            text = MSG_TOO_LONG
        elif end.returncode == 2:
            text = MSG_CANT_READ
        with self._lock:
            track = self._tracks.setdefault(end.pack, _Track())
            track.message_sha = sha
            track.message = text

    def message(self, pack: str) -> str | None:
        """The Plain_Message for the last auto-check of the Pack's current design, or None."""
        snap = self._watcher.snapshot(pack)
        with self._lock:
            track = self._tracks.get(pack)
            if track is None or snap is None or track.message_sha != snap.design_sha256:
                return None
            return track.message

    def stop(self) -> None:
        """The Workshop stops: no new check starts and every running one is killed."""
        self._stopped = True
        self._runner.stop_all()
