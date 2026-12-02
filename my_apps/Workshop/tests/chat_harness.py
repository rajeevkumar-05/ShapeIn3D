"""Helpers for the Chat_Stand_In tests: the stand-in start, scenario paths, transcript reading and waits.

Its name does not start with ``test_``, so pytest does not collect it. Nothing here can start the Kiro_CLI: the only
program that ``StandInStart`` runs is ``chat_stand_in.py`` with the current Python.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import workshop_chat
from workshop_chat import Deadlines, ProcessHandle
from workshop_kiro_cli import Found

TESTS_DIR = Path(__file__).resolve().parent
STAND_IN = TESTS_DIR / "chat_stand_in.py"
SCENARIO_DIR = TESTS_DIR / "chat_scenarios"

#: The scenarios the Workshop needs (design: "The Chat_Stand_In").
SCENARIOS = ("stream", "signed_out", "autopilot_on", "permissions", "ignore_eof", "presets")

FAKE_CLI = "C:\\fake\\Kiro-Cli\\kiro-cli.exe"
#: The session id that ``chat_stand_in.py`` puts where a scenario says ``{"$session": true}``.
SESSION_ID = "sess_stand-in-0001"


def scenario_path(name: str) -> Path:
    return SCENARIO_DIR / f"{name}.json"


def fast_deadlines(**changes: float) -> Deadlines:
    """Short waits for the tests; pass a field to change it."""
    values: dict[str, float] = {
        "start_s": 20.0,
        "slow_hint_s": 30.0,
        "cancel_s": 2.0,
        "flush_s": 1.0,
        "exit_wait_s": 3.0,
        "exit_wait_console_s": 1.0,
        "kill_grace_s": 0.5,
        "supervisor_s": 0.02,
        "poll_wait_s": 0.3,
        "poll_gather_s": 0.02,
    }
    values.update(changes)
    return Deadlines(**values)


def found_cli() -> Found:
    return Found(FAKE_CLI, "path")


class StandInStart:
    """A ``start_process`` that runs the Chat_Stand_In with the bridge's own arguments."""

    def __init__(self, scenario: str, transcript: Path) -> None:
        self.scenario = scenario
        self.transcript = transcript
        self.processes: list[ProcessHandle] = []
        self.calls: list[tuple[list[str], str]] = []

    def __call__(self, argv: Sequence[str], cwd: str) -> ProcessHandle:
        self.calls.append((list(argv), cwd))
        env = dict(os.environ)
        env["WORKSHOP_STAND_IN_SCENARIO"] = str(scenario_path(self.scenario))
        env["WORKSHOP_STAND_IN_TRANSCRIPT"] = str(self.transcript)
        full = [sys.executable, str(STAND_IN), *argv[1:]]
        proc = workshop_chat.default_start_process(full, cwd, env)
        self.processes.append(proc)
        return proc


def read_transcript(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def received(path: Path) -> list[dict[str, Any]]:
    """The messages the stand-in received, in order."""
    return [entry["received"] for entry in read_transcript(path) if "received" in entry]


def wait_until(condition: Callable[[], bool], timeout: float = 10.0, step: float = 0.02) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(step)
    return condition()


def pid_alive(pid: int) -> bool:
    """True when a process with this id still runs."""
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.OpenProcess(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_uint32()
    ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    kernel32.CloseHandle(handle)
    return bool(ok) and code.value == 259  # STILL_ACTIVE
