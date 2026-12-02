"""Child processes of Mold & Magic: flags per system, timeouts, killing and log files.

Standard library only. Every child starts from an argument list, never through a shell, with standard input on the
null device. On Windows a child gets ``CREATE_NO_WINDOW``; on POSIX it gets its own session, so its whole group can
be killed. Output goes to a log file that ends with ``exit <code>``, or to pipes for a caller that reads it.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from studio_files import get_logger

#: A check or a build may run this long (15 minutes) before it is stopped.
CHILD_TIMEOUT_SECONDS = 900.0

IS_WINDOWS = os.name == "nt"

PopenFactory = Callable[..., "subprocess.Popen[Any]"]


# --- Flags -----------------------------------------------------------------------------------------------------------


def child_popen_kwargs() -> dict[str, Any]:
    """Popen keyword arguments for a child of the server: no window on Windows, a new session on POSIX."""
    if IS_WINDOWS:
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {"start_new_session": True}


def detached_creation_flags(*, breakaway: bool) -> int:
    """Windows creation flags of a detached start (``--background`` and ``--hook``); 0 elsewhere."""
    if not IS_WINDOWS:
        return 0
    flags = (
        getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    )
    if breakaway:
        flags |= 0x01000000  # CREATE_BREAKAWAY_FROM_JOB
    return flags


def start_detached(
    args: Sequence[str],
    *,
    cwd: str | os.PathLike[str] | None = None,
    popen: PopenFactory = subprocess.Popen,
) -> subprocess.Popen[Any]:
    """Start ``args`` detached from this process, with null stdio and no shell.

    On Windows it first asks to break away from the parent's job, and starts again without that when the system
    refuses.
    """
    common: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        "cwd": os.fspath(cwd) if cwd is not None else None,
        "shell": False,
    }
    if not IS_WINDOWS:
        return popen(list(args), start_new_session=True, **common)
    try:
        return popen(list(args), creationflags=detached_creation_flags(breakaway=True), **common)
    except OSError:
        return popen(list(args), creationflags=detached_creation_flags(breakaway=False), **common)


# --- Killing ---------------------------------------------------------------------------------------------------------


def kill_process(proc: subprocess.Popen[Any]) -> None:
    """Kill a child: its process group on POSIX, the process itself on Windows. Never raises."""
    try:
        if sys.platform == "win32" or IS_WINDOWS:
            proc.kill()
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass


# --- Captured runs (the build worker) --------------------------------------------------------------------------------


@dataclass(frozen=True)
class CapturedResult:
    """The end of a child whose output was read through pipes."""

    returncode: int
    stdout: bytes
    stderr: bytes
    timed_out: bool

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out


def run_captured(
    args: Sequence[str],
    *,
    cwd: str | os.PathLike[str] | None = None,
    timeout: float = CHILD_TIMEOUT_SECONDS,
    env: Mapping[str, str] | None = None,
    popen: PopenFactory = subprocess.Popen,
    on_start: Callable[[subprocess.Popen[Any]], None] | None = None,
) -> CapturedResult:
    """Run ``args`` with stdout and stderr on pipes; kill it after ``timeout`` seconds.

    ``on_start`` receives the process, so a caller can kill it earlier (for example at shutdown).
    """
    proc = popen(
        list(args),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=os.fspath(cwd) if cwd is not None else None,
        env=dict(env) if env is not None else None,
        shell=False,
        close_fds=True,
        **child_popen_kwargs(),
    )
    if on_start is not None:
        on_start(proc)
    timed_out = False
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_process(proc)
        out, err = proc.communicate()
    return CapturedResult(proc.returncode, out or b"", err or b"", timed_out)


# --- Logged runs (the check command) ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class LoggedResult:
    """The end of a child whose output went to a log file."""

    returncode: int
    timed_out: bool
    seconds: float
    log_path: Path


def _append_exit_line(handle: IO[bytes], returncode: int, timed_out: bool, timeout: float) -> None:
    if timed_out:
        handle.write(f"\nStopped after {timeout:g} s.\n".encode("ascii"))
    elif handle.tell() > 0:
        handle.write(b"\n")
    handle.write(f"exit {returncode}\n".encode("ascii"))
    handle.flush()
    try:
        os.fsync(handle.fileno())
    except OSError:
        pass


def run_logged(
    args: Sequence[str],
    *,
    log_path: str | os.PathLike[str],
    cwd: str | os.PathLike[str] | None = None,
    timeout: float = CHILD_TIMEOUT_SECONDS,
    env: Mapping[str, str] | None = None,
    popen: PopenFactory = subprocess.Popen,
    on_start: Callable[[subprocess.Popen[Any]], None] | None = None,
) -> LoggedResult:
    """Run ``args`` with stdout and stderr in ``log_path`` (replaced), kill it after ``timeout`` seconds.

    The log ends with ``exit <code>``, also after a timeout or when the program cannot start (exit -1).
    """
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    timed_out = False
    with open(path, "wb") as log:
        try:
            proc = popen(
                list(args),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                cwd=os.fspath(cwd) if cwd is not None else None,
                env=dict(env) if env is not None else None,
                shell=False,
                close_fds=True,
                **child_popen_kwargs(),
            )
        except OSError as error:
            log.write(f"Could not start the program: {error.__class__.__name__}\n".encode("ascii"))
            _append_exit_line(log, -1, False, timeout)
            return LoggedResult(-1, False, time.monotonic() - started, path)
        if on_start is not None:
            on_start(proc)
        try:
            returncode = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            kill_process(proc)
            returncode = proc.wait()
        log.seek(0, os.SEEK_END)
        _append_exit_line(log, returncode, timed_out, timeout)
    return LoggedResult(returncode, timed_out, time.monotonic() - started, path)


# --- The check command, at most one per pack -------------------------------------------------------------------------


class CheckAlreadyRunning(RuntimeError):
    """A check for this pack is already running."""


@dataclass(frozen=True)
class CheckEnd:
    """How one check command ended; ``returncode`` 0 passes, 1 fails, 2 is a missing or invalid design."""

    pack: str
    returncode: int
    timed_out: bool
    seconds: float
    log_path: Path


class CheckRunner:
    """Starts ``python -m shapein3d.parts check <pack>``, at most one at a time per pack."""

    def __init__(
        self,
        repo_root: str | os.PathLike[str],
        logs_dir: str | os.PathLike[str] | None = None,
        *,
        python: str | None = None,
        timeout: float = CHILD_TIMEOUT_SECONDS,
        popen: PopenFactory = subprocess.Popen,
    ) -> None:
        self._repo = Path(repo_root)
        self._logs = Path(logs_dir) if logs_dir is not None else self._repo / ".venv" / "_logs"
        self._python = python or sys.executable
        self._timeout = timeout
        self._popen = popen
        self._lock = threading.Lock()
        self._running: dict[str, subprocess.Popen[Any] | None] = {}

    def log_path(self, pack: str) -> Path:
        return self._logs / f"studio-check-{pack}.log"

    def is_running(self, pack: str) -> bool:
        with self._lock:
            return pack in self._running

    def run_check(
        self,
        pack: str | os.PathLike[str],
        on_end: Callable[[CheckEnd], None] | None = None,
    ) -> threading.Thread:
        """Start the check for ``pack`` (a pack folder) and return its monitor thread.

        Raises ``CheckAlreadyRunning`` when this pack already has a check running. The monitor records the end
        through ``on_end`` and removes the pack from the running set before it calls it.
        """
        pack_dir = Path(pack)
        name = pack_dir.name
        with self._lock:
            if name in self._running:
                raise CheckAlreadyRunning(name)
            self._running[name] = None
        thread = threading.Thread(
            target=self._monitor, args=(name, pack_dir, on_end), name=f"studio-check-{name}", daemon=True
        )
        try:
            thread.start()
        except BaseException:
            with self._lock:
                self._running.pop(name, None)
            raise
        return thread

    def _remember(self, name: str, proc: subprocess.Popen[Any]) -> None:
        with self._lock:
            self._running[name] = proc

    def _monitor(
        self, name: str, pack_dir: Path, on_end: Callable[[CheckEnd], None] | None
    ) -> None:
        log = get_logger()
        end = CheckEnd(name, -1, False, 0.0, self.log_path(name))
        try:
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"
            result = run_logged(
                [self._python, "-m", "shapein3d.parts", "check", os.fspath(pack_dir)],
                log_path=self.log_path(name),
                cwd=self._repo,
                timeout=self._timeout,
                env=env,
                popen=self._popen,
                on_start=lambda proc: self._remember(name, proc),
            )
            end = CheckEnd(name, result.returncode, result.timed_out, result.seconds, result.log_path)
        except Exception as error:  # the monitor must always record an end
            log.error("check monitor failed for %s: %s", name, error.__class__.__name__)
        finally:
            with self._lock:
                self._running.pop(name, None)
        log.info("check for %s ended: exit %s, timed_out=%s", name, end.returncode, end.timed_out)
        if on_end is not None:
            try:
                on_end(end)
            except Exception as error:
                log.error("check end handler failed for %s: %s", name, error.__class__.__name__)
