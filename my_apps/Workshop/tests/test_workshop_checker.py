"""Tests for the AutoChecker with a stand-in check: no test here runs the real Check_Command.

The stand-in is ``python -c <script>``: it writes a passing ``report.txt`` and ``part.stl`` (file times one second after
``design.json``), or sleeps, or exits with a chosen code.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest
import workshop_checker as wc
from conftest import make_workshop_layout
from workshop_app import WorkshopApp
from workshop_builds import BuildManager
from workshop_checker import AutoChecker, CheckFacts, should_check
from workshop_history import HistoryKeeper
from workshop_paths import WorkshopPaths
from workshop_runner import CapturedResult, CheckRunner
from workshop_server import ApiRequest
from workshop_status import print_offer
from workshop_watcher import Watcher

PY = sys.executable
SECOND = 1_000_000_000
BASE = 1_000_000_000 * SECOND
PACK = "TL1_widget"
CHECKING = "Checking\u2026"

WRITE_PASSING = (
    "import os, pathlib, sys\n"
    "folder = pathlib.Path(sys.argv[1])\n"
    "mtime = os.stat(folder / 'design.json').st_mtime_ns + 1_000_000_000\n"
    "for name, data in (('report.txt', b'PASSES EVERY CHECK\\n'), ('part.stl', b'solid x\\nendsolid x\\n')):\n"
    "    (folder / name).write_bytes(data)\n"
    "    os.utime(folder / name, ns=(mtime, mtime))\n"
    "print('stand-in check')\n"
)


class Clock:
    def __init__(self, now: int = BASE + 100 * SECOND) -> None:
        self.now = now

    def __call__(self) -> int:
        return self.now


def design_text(label: str) -> str:
    return json.dumps({"parts": [{"name": label, "features": []}]})


def put(path: Path, text: str, mtime_ns: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    os.utime(path, ns=(mtime_ns, mtime_ns))


@dataclass
class World:
    paths: WorkshopPaths
    clock: Clock
    runner: CheckRunner
    watcher: Watcher
    auto: AutoChecker
    calls: list[tuple[list[str], dict[str, Any]]] = field(default_factory=list)
    starts: list[str] = field(default_factory=list)  # one name per started check, recorded as it starts
    script: str = WRITE_PASSING
    loads: bool = True
    threads: list[Any] = field(default_factory=list)  # the thread of each started check; its end handler runs inside it

    @property
    def folder(self) -> Path:
        return self.paths.tools / PACK

    def design(self, label: str, mtime_ns: int = BASE) -> None:
        put(self.folder / "design.json", design_text(label), mtime_ns)

    def look(self, advance_s: float = 0) -> None:
        self.clock.now += int(advance_s * SECOND)
        self.watcher.look_once()

    def wait_idle(self, timeout: float = 60) -> None:
        deadline = time.monotonic() + timeout
        while self.runner.is_running(PACK):
            assert time.monotonic() < deadline, "the stand-in check did not end"
            time.sleep(0.01)
        # The end handler runs inside the check's thread, just after the Pack leaves the running set: join the threads.
        for thread in self.threads:
            thread.join(max(deadline - time.monotonic(), 0.1))
            assert not thread.is_alive(), "the end handler did not finish"


def build_world(tmp_path: Path, *, timeout: float = 900.0) -> World:
    make_workshop_layout(tmp_path)
    paths = WorkshopPaths.discover(tmp_path)
    clock = Clock()
    holder: dict[str, World] = {}

    def popen(args: list[str], **kwargs: Any) -> subprocess.Popen[Any]:
        world = holder["world"]
        world.calls.append((list(args), kwargs))
        return subprocess.Popen([PY, "-c", world.script, args[-1]], **kwargs)

    runner = CheckRunner(tmp_path, paths.logs, timeout=timeout, popen=popen)

    def loader(folder: Path) -> None:
        if not holder["world"].loads:
            raise ValueError("bad design")

    watcher = Watcher(paths, HistoryKeeper(paths), clock_ns=clock, loader=loader, checking=runner.is_running)
    auto = AutoChecker(paths, runner, watcher, clock_ns=clock)
    watcher.add_observer(auto.observe)
    world = World(paths, clock, runner, watcher, auto)
    holder["world"] = world
    real_run_check = runner.run_check

    def recording_run_check(pack: Any, on_end: Any = None) -> Any:
        world.starts.append(Path(pack).name)
        thread = real_run_check(pack, on_end)
        world.threads.append(thread)
        return thread

    runner.run_check = recording_run_check  # type: ignore[method-assign]
    return world


@pytest.fixture
def world(tmp_path: Path) -> World:
    return build_world(tmp_path)


# --- should_check -----------------------------------------------------------------------------------------------------

READY = CheckFacts(
    sha256="a" * 64,
    is_pack=True,
    loads=True,
    has_current_report=False,
    no_report_since=0,
    tried=False,
)


def test_should_check_holds_with_all_six_conditions_and_the_5_second_wait() -> None:
    assert should_check(READY, 5 * SECOND)
    assert should_check(READY, 60 * SECOND)
    assert not should_check(READY, 5 * SECOND - 1)
    assert not should_check(READY, 0)


@pytest.mark.parametrize(
    "change",
    [
        {"is_pack": False},
        {"loads": False},
        {"has_current_report": True},
        {"no_report_since": None},
        {"tried": True},
        {"kiro_checking": frozenset({"call-1"})},
        {"running": True},
    ],
)
def test_should_check_fails_when_any_one_condition_fails(change: dict[str, Any]) -> None:
    assert not should_check(replace(READY, **change), 10 * SECOND)


# --- The command and the log ------------------------------------------------------------------------------------------


def test_it_starts_the_check_command_with_an_argument_list_after_5_seconds(world: World) -> None:
    world.design("a")
    world.look()
    world.look(4)
    assert world.starts == []
    world.look(1)
    assert len(world.starts) == 1
    deadline = time.monotonic() + 30
    while not world.calls:  # the monitor thread starts the program a moment later
        assert time.monotonic() < deadline
        time.sleep(0.02)
    args, kwargs = world.calls[0]
    assert args == [sys.executable, "-m", "shapein3d.parts", "check", str(world.folder)]
    assert kwargs["shell"] is False
    assert kwargs["stdin"] is subprocess.DEVNULL
    assert Path(kwargs["cwd"]) == world.paths.root
    world.wait_idle()
    log = (world.paths.logs / f"workshop-check-{PACK}.log").read_text(encoding="utf-8")
    assert "stand-in check" in log and log.endswith("exit 0\n")


def test_a_passing_stand_in_check_lets_the_print_block_hold(world: World) -> None:
    world.design("a")
    world.look()
    world.look(5)
    world.wait_idle()
    world.look(1)
    status = world.watcher.status(PACK)
    assert status is not None and status.card_state == "passes" and status.gate.holds
    facts = world.watcher.facts(PACK)
    assert facts is not None and print_offer(facts, [], has_printer=True).approve
    assert world.auto.message(PACK) is None


# --- Once per design version -----------------------------------------------------------------------------------------


def test_each_design_version_is_auto_checked_once(world: World) -> None:
    world.design("a")
    world.look()
    world.look(5)
    world.wait_idle()
    world.look(1)
    assert len(world.starts) == 1

    world.design("b", BASE + 10 * SECOND)  # a new version: its report is older than the design
    world.look(1)
    world.look(4)
    assert len(world.starts) == 1
    world.look(1)
    assert len(world.starts) == 2
    world.wait_idle()

    (world.folder / "report.txt").unlink()  # the same version, no report again: never checked a second time
    world.look(1)
    world.look(30)
    world.look(30)
    assert len(world.starts) == 2


def test_a_design_that_cannot_be_read_is_not_checked(world: World) -> None:
    world.loads = False
    world.design("a")
    world.look()
    world.look(60)
    assert world.starts == []


def test_a_pack_with_a_current_report_is_not_checked(world: World) -> None:
    world.design("a")
    put(world.folder / "report.txt", "PASSES EVERY CHECK\n", BASE + SECOND)
    world.look()
    world.look(60)
    assert world.starts == []


def test_an_example_pack_is_never_checked(world: World) -> None:
    put(world.paths.example_tools / "TL1_drilling_guide" / "design.json", design_text("a"), BASE)
    put(world.paths.example_parts / "PT1_knob" / "design.json", design_text("b"), BASE)
    world.look()
    world.look(60)
    world.look(60)
    assert world.starts == []


# --- Allowed Kiro checks ---------------------------------------------------------------------------------------------


def test_no_auto_check_while_an_allowed_kiro_check_runs_and_the_wait_restarts_after_it(world: World) -> None:
    world.design("a")
    world.look()
    world.auto.kiro_check_started(PACK, "call-1")
    world.look(10)
    world.look(60)
    assert world.starts == []
    world.auto.kiro_check_ended(PACK, "call-1")  # ends without a Current_Report: the 5 s start again from here
    world.look(4)
    assert world.starts == []
    world.look(1)
    assert len(world.starts) == 1
    world.wait_idle()


def test_two_allowed_kiro_checks_must_both_end(world: World) -> None:
    world.design("a")
    world.look()
    world.auto.kiro_check_started(PACK, "one")
    world.auto.kiro_check_started(PACK, "two")
    world.look(20)
    world.auto.kiro_check_ended(PACK, "one")
    world.look(20)
    assert world.starts == []
    world.auto.kiro_check_ended(PACK, "two")
    world.look(5)
    assert len(world.starts) == 1
    world.wait_idle()


def test_a_kiro_check_that_never_reports_its_end_counts_as_ended_after_15_minutes(world: World) -> None:
    world.design("a")
    world.look()
    world.auto.kiro_check_started(PACK, "lost")
    world.look(899)
    assert world.starts == []
    world.look(1)  # 900 s: counted as ended now, so the 5 s start again from here
    assert world.starts == []
    world.look(5)
    assert len(world.starts) == 1
    world.wait_idle()


def test_ending_a_check_that_was_never_started_changes_nothing(world: World) -> None:
    world.design("a")
    world.look()
    world.look(3)
    world.auto.kiro_check_ended(PACK, "unknown")
    world.look(2)  # the wait was not restarted
    assert len(world.starts) == 1
    world.wait_idle()


# --- Checking..., timeouts and stopping ---------------------------------------------------------------------------------


def test_while_the_check_runs_the_status_says_checking_and_no_print_action_is_offered(tmp_path: Path) -> None:
    world = build_world(tmp_path)
    release = tmp_path / "release"
    world.script = (
        "import pathlib, time\n"
        f"while not pathlib.Path({str(release)!r}).exists(): time.sleep(0.02)\n" + WRITE_PASSING
    )
    world.design("a")
    world.look()
    world.look(5)
    assert world.runner.is_running(PACK)
    status = world.watcher.status(PACK)
    assert status is not None and status.status.line == CHECKING and status.status.spinner
    assert not status.gate.holds
    facts = world.watcher.facts(PACK)
    assert facts is not None and facts.checking
    offer = print_offer(facts, [], has_printer=True)
    assert not (offer.approve or offer.open_in_slicer or offer.download_stl or offer.reprint)
    world.look(5)  # still running: no second check
    assert len(world.starts) == 1
    release.write_text("go", encoding="ascii")
    world.wait_idle()
    world.look(1)
    after = world.watcher.status(PACK)
    assert after is not None and after.status.line == "PASSES EVERY CHECK"


def test_a_check_over_the_timeout_is_killed_and_explained(tmp_path: Path) -> None:
    world = build_world(tmp_path, timeout=0.3)
    world.script = "import time; time.sleep(60)"
    world.design("a")
    world.look()
    world.look(5)
    world.wait_idle()
    assert world.auto.message(PACK) == wc.MSG_TOO_LONG
    log = (world.paths.logs / f"workshop-check-{PACK}.log").read_text(encoding="utf-8")
    assert "Stopped after 0.3 s." in log and log.rstrip().splitlines()[-1].startswith("exit ")
    world.look(60)  # not tried again
    assert len(world.starts) == 1


def test_exit_2_says_the_design_could_not_be_read_and_a_new_version_clears_the_message(world: World) -> None:
    world.script = "raise SystemExit(2)"
    world.design("a")
    world.look()
    world.look(5)
    world.wait_idle()
    assert world.auto.message(PACK) == wc.MSG_CANT_READ
    world.design("b", BASE + SECOND)
    world.look()
    assert world.auto.message(PACK) is None


def test_stopping_kills_a_running_check_and_starts_no_other(tmp_path: Path) -> None:
    world = build_world(tmp_path)
    world.script = "import time; time.sleep(60)"
    world.design("a")
    world.look()
    world.look(5)
    assert world.runner.is_running(PACK)
    started = time.monotonic()
    world.auto.stop()
    world.wait_idle(20)
    assert time.monotonic() - started < 20
    assert world.auto.message(PACK) is None  # a stopped check leaves no message
    world.design("b", BASE + SECOND)
    world.look()
    world.look(60)
    assert len(world.starts) == 1


# --- The app wiring ----------------------------------------------------------------------------------------------------


def test_the_app_wires_the_auto_checker_into_the_watcher_and_its_stop(tmp_path: Path) -> None:
    make_workshop_layout(tmp_path)
    paths = WorkshopPaths.discover(tmp_path)
    clock = Clock()

    def popen(args: list[str], **kwargs: Any) -> subprocess.Popen[Any]:
        return subprocess.Popen([PY, "-c", "import time; time.sleep(60)"], **kwargs)

    runner = CheckRunner(tmp_path, paths.logs, popen=popen)
    app = WorkshopApp(
        paths,
        checker=runner,
        builds=BuildManager(runner=lambda args, **_: CapturedResult(1, b"", b"", False)),
        loader=lambda folder: None,
        clock_ns=clock,
    )
    put(paths.tools / PACK / "design.json", design_text("a"), BASE)
    app.watcher.look_once()
    clock.now += 5 * SECOND
    app.watcher.look_once()
    assert runner.is_running(PACK)  # set before the monitor thread starts the program
    request = ApiRequest("GET", ("api", "packs", PACK), {}, None, PACK, paths.tools / PACK, None)  # type: ignore[arg-type]
    body = app.handle(request).body
    assert body["checking"] is True and body["status"]["line"] == CHECKING
    assert not any(body["offers"][key] for key in ("approve", "openInSlicer", "downloadStl", "reprint"))
    assert "checkMessage" in body
    app.close()
    deadline = time.monotonic() + 20
    while runner.is_running(PACK):
        assert time.monotonic() < deadline
        time.sleep(0.02)


def test_the_watcher_survives_an_observer_that_fails(world: World) -> None:
    def broken() -> None:
        raise RuntimeError("boom")

    world.watcher.add_observer(broken)
    world.design("a")
    world.look()
    world.look(5)
    assert len(world.starts) == 1  # the AutoChecker was added first and still ran
    world.wait_idle()
