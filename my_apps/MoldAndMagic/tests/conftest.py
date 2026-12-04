"""Shared test setup for Mold & Magic's offline tests.

Every test runs with no API key, with network connections to anything but 127.0.0.1 refused, with Hypothesis
writing no database, and with a check at the end of the session that the repository was not changed.
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import shutil
import sys
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from hypothesis import settings

STUDIO_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = STUDIO_DIR.parents[1]

# my_apps/MoldAndMagic first, so the studio_* modules import as top-level modules.
if str(STUDIO_DIR) in sys.path:
    sys.path.remove(str(STUDIO_DIR))
sys.path.insert(0, str(STUDIO_DIR))

# --- No API keys -------------------------------------------------------------------------------------------------

for _name in [n for n in os.environ if n.upper().endswith("_API_KEY")]:
    del os.environ[_name]

# --- Not in a codespace --------------------------------------------------------------------------------------------

# Run inside GitHub Codespaces, the tests still see the local addresses; the Codespaces tests set these themselves.
for _name in ("CODESPACES", "CODESPACE_NAME", "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"):
    os.environ.pop(_name, None)

# --- Hypothesis --------------------------------------------------------------------------------------------------

settings.register_profile("studio", max_examples=100, deadline=None, database=None)
settings.load_profile("studio")

# --- Audit hooks: network guard and write recorder -----------------------------------------------------------------

_LOOPBACK = "127.0.0.1"
_recorders: list[list[str]] = []


class OfflineGuardError(RuntimeError):
    """Raised when a test tries to reach an address other than 127.0.0.1."""


def _is_write_open(mode: object, flags: object) -> bool:
    if isinstance(mode, str) and any(c in mode for c in "wax+"):
        return True
    if isinstance(flags, int):
        return bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC))
    return False


def _audit(event: str, args: tuple[object, ...]) -> None:
    if event == "socket.connect" or event == "socket.sendto":
        address = args[1] if len(args) > 1 else None
        if isinstance(address, tuple) and address and address[0] != _LOOPBACK:
            raise OfflineGuardError(f"blocked by the offline guard: {event} {address[0]}")
        return
    if event == "socket.getaddrinfo":
        host = args[0] if args else None
        if isinstance(host, (str, bytes)) and host not in (_LOOPBACK, b"127.0.0.1", None):
            raise OfflineGuardError(f"blocked by the offline guard: DNS lookup of {host!r}")
        return
    if event == "subprocess.Popen":
        # args are (executable, argv, cwd, env): no test may start the real Kiro CLI.
        names = [str(args[0])] if args else []
        if len(args) > 1 and isinstance(args[1], (list, tuple)) and args[1]:
            names.append(str(args[1][0]))
        if any("kiro-cli" in n.replace("\\", "/").rsplit("/", 1)[-1].lower() for n in names):
            raise OfflineGuardError(f"blocked by the no-other-program guard: {names}")
        return
    if not _recorders:
        return
    recorded: list[str] = []
    if event == "open":
        if _is_write_open(args[1] if len(args) > 1 else None, args[2] if len(args) > 2 else None):
            recorded.append(str(args[0]))
    elif event == "os.mkdir":
        recorded.append(str(args[0]))
    elif event in ("os.rename", "os.replace"):
        recorded.extend(str(a) for a in args[:2])
    for path in recorded:
        for recorder in _recorders:
            recorder.append(path)


sys.addaudithook(_audit)


@pytest.fixture
def written_paths() -> Iterator[list[str]]:
    """The paths that the test opens for writing, creates, renames or replaces, as strings."""
    recorder: list[str] = []
    _recorders.append(recorder)
    try:
        yield recorder
    finally:
        _recorders.remove(recorder)


# --- The fake Chat_Process and the "no other program" guard -----------------------------------------------------------


class _FakeStdin:
    def __init__(self, owner: FakeProcess) -> None:
        self._owner = owner
        self._buffer = b""

    def write(self, data: bytes, /) -> int:
        owner = self._owner
        if owner.stdin_closed or owner.exit_code is not None:
            raise BrokenPipeError("the fake process is gone")
        self._buffer += data
        while b"\n" in self._buffer:
            line, self._buffer = self._buffer.split(b"\n", 1)
            owner.receive(line)
        return len(data)

    def flush(self) -> None:
        if self._owner.exit_code is not None:
            raise BrokenPipeError("the fake process is gone")

    def close(self) -> None:
        self._owner.close_stdin()


class _FakePipe:
    """The reading end of a pipe: lines from a queue, and b"" once the process has ended."""

    def __init__(self, lines: queue.Queue[bytes | None]) -> None:
        self._lines = lines
        self._rest = b""

    def readline(self, size: int = -1, /) -> bytes:
        if self._rest:
            line, self._rest = self._rest, b""
        else:
            item = self._lines.get()
            if item is None:
                self._lines.put(None)
                return b""
            line = item
        if 0 < size < len(line):
            line, self._rest = line[:size], line[size:]
        return line


class FakeProcess:
    """An in-memory Chat_Process: two queues stand for the pipes. No program is started.

    ``responder(message, process)`` runs for every message the bridge writes and may call ``send``. Messages the
    bridge wrote are in ``received``. ``sent_count`` counts the lines this process wrote to its output.
    """

    def __init__(
        self,
        responder: Callable[[dict[str, Any], FakeProcess], None] | None = None,
        exit_on_eof: bool = True,
    ) -> None:
        self.responder = responder
        self.exit_on_eof = exit_on_eof
        self.received: list[dict[str, Any]] = []
        self.sent_count = 0
        self.exit_code: int | None = None
        self.stdin_closed = False
        self.killed = False
        self.started_with: tuple[list[str], str] | None = None
        self._out: queue.Queue[bytes | None] = queue.Queue()
        self._err: queue.Queue[bytes | None] = queue.Queue()
        self._lock = threading.Lock()
        self._exited = threading.Event()
        self.stdin = _FakeStdin(self)
        self.stdout = _FakePipe(self._out)
        self.stderr = _FakePipe(self._err)
        self.pid = 0

    def receive(self, line: bytes) -> None:
        message = json.loads(line.decode("utf-8"))
        self.received.append(message)
        if self.responder is not None:
            self.responder(message, self)

    def send(self, message: dict[str, Any] | bytes | str) -> None:
        """Write one line to the bridge. A dict gets ``jsonrpc`` 2.0; text and bytes go out as they are."""
        if isinstance(message, dict):
            body = dict(message)
            body.setdefault("jsonrpc", "2.0")
            data = json.dumps(body).encode("utf-8")
        elif isinstance(message, str):
            data = message.encode("utf-8")
        else:
            data = message
        with self._lock:
            if self.exit_code is not None:
                return
            self.sent_count += 1
            self._out.put(data + b"\n")

    def send_stderr(self, text: str) -> None:
        self._err.put(text.encode("utf-8") + b"\n")

    def close_stdin(self) -> None:
        self.stdin_closed = True
        if self.exit_on_eof:
            self.exit(0)

    def exit(self, code: int = 0) -> None:
        with self._lock:
            if self.exit_code is not None:
                return
            self.exit_code = code
            self._out.put(None)
            self._err.put(None)
        self._exited.set()

    def poll(self) -> int | None:
        return self.exit_code

    def wait(self, timeout: float | None = None) -> int | None:
        self._exited.wait(timeout)
        return self.exit_code

    def terminate_tree(self, grace: float = 2.0) -> None:
        self.killed = True
        self.exit(-9)

    def start_function(self) -> Callable[[Sequence[str], str], FakeProcess]:
        """A ``start_process`` for the bridge that hands out this process."""

        def start(argv: Sequence[str], cwd: str) -> FakeProcess:
            self.started_with = (list(argv), cwd)
            return self

        return start


@pytest.fixture
def fake_process() -> Iterator[Callable[..., FakeProcess]]:
    """Make a FakeProcess: ``fake_process(responder, exit_on_eof=True)``. Processes still open are ended at the end."""
    made: list[FakeProcess] = []

    def make(
        responder: Callable[[dict[str, Any], FakeProcess], None] | None = None, exit_on_eof: bool = True
    ) -> FakeProcess:
        proc = FakeProcess(responder, exit_on_eof)
        made.append(proc)
        return proc

    try:
        yield make
    finally:
        for proc in made:
            proc.exit(0)


@pytest.fixture
def make_bridge() -> Iterator[Callable[..., Any]]:
    """Make a ChatBridge: ``make_bridge(paths, **options)``. Each one is stopped at the end of the test."""
    import studio_chat

    made: list[studio_chat.ChatBridge] = []

    def make(paths: Any, **options: Any) -> studio_chat.ChatBridge:
        bridge = studio_chat.ChatBridge(paths, **options)
        made.append(bridge)
        return bridge

    try:
        yield make
    finally:
        for bridge in made:
            bridge.stop()


@pytest.fixture(autouse=True)
def no_other_program(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Fail any test whose Chat_Bridge would start a program other than the Chat_Stand_In or the fake process.

    The bridge's own default start is replaced with a guard: it lets only ``<python> chat_stand_in.py ...`` through
    and records anything else, so a swallowed error cannot hide the attempt. The audit hook above also refuses any
    ``subprocess.Popen`` of a ``kiro-cli`` program.
    """
    violations: list[str] = []
    try:
        import studio_chat
    except ImportError:
        yield violations
        return
    real_start = studio_chat.default_start_process

    def guarded(argv: Sequence[str], cwd: str, env: Mapping[str, str] | None = None) -> studio_chat.ProcessHandle:
        ok = (
            len(argv) >= 2
            and os.path.normcase(str(argv[0])) == os.path.normcase(sys.executable)
            and os.path.basename(str(argv[1])) == "chat_stand_in.py"
        )
        if not ok:
            violations.append(" ".join(str(a) for a in argv[:2]))
            raise AssertionError(f"a test tried to start another program: {argv[:2]}")
        return real_start(argv, cwd, env)

    monkeypatch.setattr(studio_chat, "default_start_process", guarded)
    yield violations
    assert not violations, f"the Chat_Bridge tried to start another program: {violations}"


# --- A temporary repository ----------------------------------------------------------------------------------------


@pytest.fixture
def temp_repo(tmp_path: Path) -> Path:
    """A temporary repository: copies of packs/ and .kiro/hooks/, an empty catalogue/ and its own .venv/_logs/.

    There is no .kiro/settings/ unless a test adds one.
    """
    root = tmp_path / "repo"
    root.mkdir()
    shutil.copytree(REPO_ROOT / "packs", root / "packs", ignore=shutil.ignore_patterns("history", "__pycache__"))
    hooks = REPO_ROOT / ".kiro" / "hooks"
    if hooks.is_dir():
        shutil.copytree(hooks, root / ".kiro" / "hooks")
    else:
        (root / ".kiro" / "hooks").mkdir(parents=True)
    (root / "catalogue").mkdir()
    (root / ".venv" / "_logs").mkdir(parents=True)
    return root


# --- The repository must stay unchanged ----------------------------------------------------------------------------

_SKIPPED_DIRS = {".venv", "__pycache__", ".git", ".mypy_cache", ".ruff_cache", ".pytest_cache", ".hypothesis"}


def _snapshot() -> dict[str, str]:
    """Relative path -> size, time and a hash of the first 64 KB, for every file outside the skipped folders."""
    result: dict[str, str] = {}
    for folder, dirs, files in os.walk(REPO_ROOT):
        dirs[:] = [d for d in dirs if d not in _SKIPPED_DIRS]
        for name in files:
            path = Path(folder) / name
            try:
                info = path.stat()
                with path.open("rb") as handle:
                    digest = hashlib.sha256(handle.read(65536)).hexdigest()
            except OSError:
                continue
            result[str(path.relative_to(REPO_ROOT))] = f"{info.st_size}:{info.st_mtime_ns}:{digest}"
    return result


_before: dict[str, str] = {}


def pytest_configure(config: pytest.Config) -> None:
    _before.clear()
    _before.update(_snapshot())


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    after = _snapshot()
    added = sorted(set(after) - set(_before))
    removed = sorted(set(_before) - set(after))
    changed = sorted(p for p in set(after) & set(_before) if after[p] != _before[p])
    if added or removed or changed:
        # Files that a test run legitimately adds are none: report every difference and fail the session.
        sys.stderr.write(
            "\nThe repository changed during the test run.\n"
            f"  added: {added[:20]}\n  removed: {removed[:20]}\n  changed: {changed[:20]}\n"
        )
        if session.exitstatus == 0:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
