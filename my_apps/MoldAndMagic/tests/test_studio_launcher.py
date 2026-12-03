"""The Launcher (Requirements 1.1, 1.2, 1.5 to 1.10, 18.4 to 18.8): main.py and studio_launcher.py.

The servers run on a temporary copy of the repository layout (``my_apps/MoldAndMagic`` and ``packs/``), on a free range of
ports. Every child gets LOCALAPPDATA and PATH pointing to empty folders, so the real Kiro_CLI is never found, and
BROWSER pointing to a stand-in that records what it opens, so no real browser opens.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import random
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import studio_launcher
from studio_files import close_log
from studio_paths import StudioPaths
from studio_server import probe_identity, repository_id

STUDIO_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = STUDIO_DIR.parents[1]
#: How long ``--background`` may take to start a server and see it answer. A busy or slow PC needs well over 10 s
#: for a cold Python start plus the SDK import; a server that never starts still fails this.
BACKGROUND_START_LIMIT_S = 30
#: How long the Studio_State may still hold "server" after ``--stop`` has printed its line.
STATE_CLEARED_WAIT_S = 5.0

BROWSER_STAND_IN = '''"""Stand-in browser: records the address it is given."""
import sys

with open(sys.argv[1], "a", encoding="utf-8") as handle:
    handle.write(sys.argv[2] + "\\n")
'''


def _free_range(count: int = 11) -> int:
    """The first of ``count`` consecutive ports that nobody listens on."""
    for _ in range(200):
        first = random.randrange(20000, 60000)
        sockets: list[socket.socket] = []
        try:
            for port in range(first, first + count):
                probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sockets.append(probe)
                probe.bind(("127.0.0.1", port))
            return first
        except OSError:
            continue
        finally:
            for probe in sockets:
                probe.close()
    raise RuntimeError("no free range of ports")


@dataclass
class Layout:
    root: Path
    first_port: int
    env: dict[str, str]
    browser_log: Path
    outputs: list[str]

    @property
    def main(self) -> Path:
        return self.root / "my_apps" / "MoldAndMagic" / "main.py"

    @property
    def state_file(self) -> Path:
        return self.root / "my_apps" / "MoldAndMagic" / "state.json"

    @property
    def paths(self) -> StudioPaths:
        return StudioPaths.discover(self.root)

    def run(self, *args: str, timeout: float = 60.0, python_flags: tuple[str, ...] = ()) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [sys.executable, *python_flags, str(self.main), *args],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            env=self.env,
            timeout=timeout,
            cwd=str(self.root),
        )
        self.outputs.append(result.stdout + result.stderr)
        return result

    def state(self) -> dict[str, Any]:
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))  # type: ignore[no-any-return]
        except (OSError, ValueError):
            return {}

    def server(self) -> dict[str, Any]:
        found = self.state().get("server")
        return found if isinstance(found, dict) else {}

    def opened(self) -> list[str]:
        try:
            return self.browser_log.read_text(encoding="utf-8").split()
        except OSError:
            return []

    def wait_opened(self, count: int, seconds: float = 8.0) -> list[str]:
        deadline = time.monotonic() + seconds
        while len(self.opened()) < count and time.monotonic() < deadline:
            time.sleep(0.1)
        return self.opened()

    def identity(self, port: int | None = None) -> dict[str, Any] | None:
        import http.client

        connection = http.client.HTTPConnection("127.0.0.1", port or self.first_port, timeout=3)
        try:
            connection.request("GET", "/api/identity")
            response = connection.getresponse()
            return json.loads(response.read()) if response.status == 200 else None  # type: ignore[no-any-return]
        except (OSError, ValueError):
            return None
        finally:
            connection.close()

    def port_is_free(self, port: int) -> bool:
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            probe.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False
        finally:
            probe.close()


@pytest.fixture
def layout(tmp_path: Path) -> Iterator[Layout]:
    """A temporary repository: Mold & Magic's code and assets, ``packs/``, its own ``.venv/_logs``; servers stopped at the end."""
    root = tmp_path / "repo"
    studio = root / "my_apps" / "MoldAndMagic"
    studio.mkdir(parents=True)
    for source in STUDIO_DIR.glob("*.py"):
        shutil.copy2(source, studio / source.name)
    shutil.copy2(STUDIO_DIR / "studio.html", studio / "studio.html")
    shutil.copytree(STUDIO_DIR / "Assets", studio / "Assets")
    shutil.copytree(REPO_ROOT / "packs", root / "packs", ignore=shutil.ignore_patterns("history", "__pycache__"))
    (root / ".venv" / "_logs").mkdir(parents=True)
    empty_local = tmp_path / "empty_local"
    empty_path = tmp_path / "empty_path"
    empty_local.mkdir()
    empty_path.mkdir()
    stand_in = tmp_path / "browser_stand_in.py"
    stand_in.write_text(BROWSER_STAND_IN, encoding="utf-8")
    browser_log = tmp_path / "browser.log"
    python = sys.executable.replace("\\", "/")
    env = dict(os.environ)
    env.update(
        {
            "LOCALAPPDATA": str(empty_local),
            "PATH": str(empty_path),
            "BROWSER": f'"{python}" "{stand_in.as_posix()}" "{browser_log.as_posix()}" %s',
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    for name in [n for n in env if n.upper().endswith("_API_KEY")]:
        del env[name]
    made = Layout(root, _free_range(), env, browser_log, [])
    try:
        yield made
    finally:
        try:
            made.run("--stop", "--port", str(made.first_port), timeout=40)
        except (subprocess.TimeoutExpired, OSError):
            pass
        pid = made.server().get("pid")
        port = made.server().get("port")
        answer = made.identity(port) if isinstance(port, int) else None
        if isinstance(pid, int) and answer is not None and answer.get("pid") == pid:
            try:
                os.kill(pid, 15)  # only a server of this layout that is still answering
            except OSError:
                pass
        for text in made.outputs:
            assert "Traceback" not in text, text


# --- The command line ------------------------------------------------------------------------------------------------


def test_main_parses_on_python_3_6() -> None:
    """main.py must parse on Python 3.6 or later (Requirement 1.8, design: Restart with the .venv Python)."""
    source = (STUDIO_DIR / "main.py").read_text(encoding="utf-8")
    ast.parse(source, feature_version=(3, 6))
    assert "from __future__" not in source


def test_unknown_option_gives_one_plain_line(layout: Layout) -> None:
    result = layout.run("--frobnicate", "--port", str(layout.first_port))
    assert result.returncode == studio_launcher.EXIT_USAGE
    lines = result.stdout.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("Unknown option --frobnicate. Start Mold & Magic with: ")
    assert "main.py" in lines[0]
    assert "usage" not in (result.stdout + result.stderr).lower()
    assert result.stderr == ""


def test_parse_args() -> None:
    options, error = studio_launcher.parse_args(["--background", "--port", "9000", "--no-browser"])
    assert error is None and (options.mode, options.port, options.no_browser) == ("background", 9000, True)
    options, error = studio_launcher.parse_args(["--serve", "--launch", "abc", "--port=9100"])
    assert error is None and (options.mode, options.launch, options.port) == ("serve", "abc", 9100)
    assert studio_launcher.parse_args([])[0].mode == "foreground"
    assert studio_launcher.parse_args(["--port", "80"])[1] == studio_launcher.MSG_BAD_PORT
    assert "needs a value" in (studio_launcher.parse_args(["--port"])[1] or "")
    assert "Use only one" in (studio_launcher.parse_args(["--stop", "--background"])[1] or "")
    # The hook reads nothing and ignores whatever cmd.exe passes on.
    options, error = studio_launcher.parse_args(["--hook", ";", ".venv/bin/python", "my_apps/MoldAndMagic/main.py", "--hook", ";", "exit", "0"])
    assert error is None and options.mode == "hook"
    options, error = studio_launcher.parse_args(["--bogus", "--hook", "--port", "9200", "--no-browser"])
    assert error is None and (options.mode, options.port, options.no_browser) == ("hook", 9200, True)


# --- Single instance, the identity, --background and --stop -----------------------------------------------------------


def test_background_starts_one_server_reuses_it_and_stops_it(layout: Layout) -> None:
    first = layout.first_port
    began = time.monotonic()
    started = layout.run("--background", "--port", str(first))
    assert time.monotonic() - began < BACKGROUND_START_LIMIT_S
    assert started.returncode == 0, started.stdout + started.stderr
    assert started.stdout.strip() == f"Mold & Magic is running at http://127.0.0.1:{first}/"
    assert layout.wait_opened(1) == [f"http://127.0.0.1:{first}/"]

    # The identity answer (Requirement 1.3: 127.0.0.1 only; the repository is the temporary one).
    identity = layout.identity()
    assert identity is not None
    assert identity["app"] == "shapein3d-studio"
    assert identity["repository"] == repository_id(layout.root)
    assert identity["port"] == first and isinstance(identity["pid"], int) and identity["instance"]
    assert probe_identity(first, repository_id(layout.root))
    assert not probe_identity(first, repository_id(layout.root / "elsewhere"))
    server = layout.server()
    assert server["port"] == first and server["pid"] == identity["pid"] and server["token"] and server["launch"]

    # A second --background reuses it: exit 0, one line, the page opens again, and no second server.
    again = layout.run("--background", "--port", str(first))
    assert again.returncode == 0
    assert again.stdout.strip() == f"Mold & Magic is already running at http://127.0.0.1:{first}/. Opening it in your browser."
    assert layout.wait_opened(2) == [f"http://127.0.0.1:{first}/"] * 2
    assert layout.server()["pid"] == identity["pid"]
    assert layout.port_is_free(first + 1)
    assert layout.identity(first + 1) is None

    # --stop: the server answers, closes, and the port is free before the line is printed.
    stopped = layout.run("--stop", "--port", str(first))
    assert stopped.returncode == 0
    assert stopped.stdout.strip() == "Mold & Magic has stopped."
    assert layout.port_is_free(first)
    # The server clears its entry as it shuts down, which can land a moment after the port is free.
    deadline = time.monotonic() + STATE_CLEARED_WAIT_S
    while "server" in layout.state() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert "server" not in layout.state()

    none = layout.run("--stop", "--port", str(first))
    assert none.returncode == 0
    assert none.stdout.strip() == "Mold & Magic is not running."


def test_stop_without_a_studio(layout: Layout) -> None:
    result = layout.run("--stop", "--port", str(layout.first_port))
    assert result.returncode == 0
    assert result.stdout.strip() == "Mold & Magic is not running."
    assert layout.opened() == []


def test_background_no_browser_opens_nothing(layout: Layout) -> None:
    result = layout.run("--background", "--no-browser", "--port", str(layout.first_port))
    assert result.returncode == 0
    time.sleep(0.5)
    assert layout.opened() == []


def test_foreground_prints_two_lines_and_the_stop_line_only_after_it_has_closed(layout: Layout) -> None:
    first = layout.first_port
    process = subprocess.Popen(
        [sys.executable, str(layout.main), "--no-browser", "--port", str(first)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=layout.env,
        cwd=str(layout.root),
    )
    lines: list[str] = []
    reader = threading.Thread(target=lambda: lines.extend(iter(process.stdout.readline, "")), daemon=True)  # type: ignore[union-attr]
    reader.start()
    try:
        deadline = time.monotonic() + 30
        while len(lines) < 2 and time.monotonic() < deadline:
            time.sleep(0.1)
        assert [line.rstrip() for line in lines[:2]] == [
            f"Mold & Magic is running at http://127.0.0.1:{first}/",
            "Keep this window open while you use it. To stop Mold & Magic, press Ctrl+C or close this window.",
        ]
        assert layout.identity() is not None
        assert layout.server()["port"] == first
        stopped = layout.run("--stop", "--port", str(first))
        assert stopped.stdout.strip() == "Mold & Magic has stopped."
        assert process.wait(timeout=30) == 0
        reader.join(5)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
    assert [line.rstrip() for line in lines][-1] == "Mold & Magic has stopped."
    assert len(lines) == 3
    assert (process.stderr.read() if process.stderr else "") == ""


# --- --hook -------------------------------------------------------------------------------------------------------------


def test_hook_starts_the_studio_opens_the_page_and_prints_one_line(layout: Layout) -> None:
    first = layout.first_port
    began = time.monotonic()
    result = layout.run("--hook", "--port", str(first), ";", ".venv/bin/python", "my_apps/MoldAndMagic/main.py", "--hook", ";", "exit", "0")
    assert time.monotonic() - began < 9.5
    assert result.returncode == 0
    assert result.stdout.strip() == f"Mold & Magic is running at http://127.0.0.1:{first}/"
    assert len(result.stdout.splitlines()) == 1
    assert layout.wait_opened(1) == [f"http://127.0.0.1:{first}/"]
    assert layout.identity() is not None


def test_hook_with_a_running_studio_prints_one_line_and_opens_nothing(layout: Layout) -> None:
    first = layout.first_port
    assert layout.run("--background", "--no-browser", "--port", str(first)).returncode == 0
    pid = layout.server()["pid"]
    result = layout.run("--hook", "--port", str(first))
    assert result.returncode == 0
    assert result.stdout.strip() == f"Mold & Magic is already running at http://127.0.0.1:{first}/"
    assert len(result.stdout.splitlines()) == 1
    time.sleep(0.5)
    assert layout.opened() == []
    assert layout.server()["pid"] == pid


def test_hook_exits_0_even_when_every_port_is_taken(layout: Layout) -> None:
    holders: list[socket.socket] = []
    try:
        for port in range(layout.first_port, layout.first_port + 11):
            holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            holder.bind(("127.0.0.1", port))
            holder.listen(1)
            holders.append(holder)
        began = time.monotonic()
        result = layout.run("--hook", "--port", str(layout.first_port))
    finally:
        for holder in holders:
            holder.close()
    assert time.monotonic() - began < 9.5 + 3
    assert result.returncode == 0
    assert len(result.stdout.splitlines()) == 1
    assert layout.opened() == []


# --- The .venv restart decision and the setup message (main.py) ---------------------------------------------------------


def test_setup_message_without_parts_and_without_venv_python(layout: Layout) -> None:
    """A Python that cannot find shapein3d.parts (-S: no site-packages) and no .venv Python: the setup message."""
    expected = (
        "Mold & Magic needs its setup first: run setup.bat (Windows) or sh setup.sh (macOS and Linux) "
        "in the repository folder, then start Mold & Magic again."
    )
    result = layout.run("--port", str(layout.first_port), python_flags=("-S",))
    assert result.returncode == 1
    assert result.stdout.strip() == expected
    hook = layout.run("--hook", "--port", str(layout.first_port), python_flags=("-S",))
    assert hook.returncode == 0
    assert hook.stdout.strip() == expected
    assert layout.identity() is None


def _load_main(root: Path) -> ModuleType:
    """The temporary copy's main.py as a module (its ROOT is the temporary repository)."""
    spec = importlib.util.spec_from_file_location("studio_main_under_test", root / "my_apps" / "MoldAndMagic" / "main.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_restart_with_the_venv_python(layout: Layout, monkeypatch: pytest.MonkeyPatch) -> None:
    main = _load_main(layout.root)
    calls: list[list[str]] = []
    monkeypatch.setattr(main, "can_find_parts", lambda: False)
    monkeypatch.setattr(main.signal, "signal", lambda *a: None)

    def fake_call(command: list[str]) -> int:
        calls.append(command)
        return 7

    monkeypatch.setattr(main.subprocess, "call", fake_call)
    if os.name == "nt":
        target = layout.root / ".venv" / "Scripts" / "python.exe"
    else:
        target = layout.root / ".venv" / "bin" / "python"
    # No .venv Python: the setup message, 1 (0 for --hook).
    assert main.main(["--stop"]) == 1
    assert main.main(["--hook"]) == 0
    assert calls == []
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"")
    if os.name != "nt":
        monkeypatch.setattr(main.os, "execv", lambda path, command: calls.append(list(command)) or sys.exit(7))
        with pytest.raises(SystemExit) as raised:
            main.main(["--stop", "--port", "9000"])
        assert raised.value.code == 7
    else:
        assert main.main(["--stop", "--port", "9000"]) == 7
    assert calls == [[str(target), str(layout.main), "--stop", "--port", "9000"]]
    # The .venv Python is the running one: no restart, so no loop; the setup message instead.
    monkeypatch.setattr(main.sys, "executable", str(target))
    calls.clear()
    assert main.main(["--stop"]) == 1
    assert calls == []


def test_an_old_python_restarts_even_when_parts_can_be_found(layout: Layout, monkeypatch: pytest.MonkeyPatch) -> None:
    main = _load_main(layout.root)
    monkeypatch.setattr(main, "python_is_old", lambda: True)
    monkeypatch.setattr(main, "can_find_parts", lambda: True)
    assert main.MIN_PYTHON == (3, 12)
    assert main.main(["--stop"]) == 1  # no .venv Python in the temporary repository


def test_a_working_python_hands_over_to_the_launcher(layout: Layout, monkeypatch: pytest.MonkeyPatch) -> None:
    main = _load_main(layout.root)
    monkeypatch.setattr(main, "python_is_old", lambda: False)
    monkeypatch.setattr(main, "can_find_parts", lambda: True)
    monkeypatch.setattr(sys, "path", list(sys.path))  # main.py puts its own folder first
    seen: list[list[str]] = []
    monkeypatch.setattr(studio_launcher, "main", lambda argv=None, paths=None: seen.append(list(argv or [])) or 5)
    assert main.main(["--stop", "--port", "9100"]) == 5
    assert seen == [["--stop", "--port", "9100"]]


# --- The launcher's pieces ----------------------------------------------------------------------------------------------


def test_find_running_asks_the_state_port_first_and_never_a_free_port(tmp_path: Path) -> None:
    paths = StudioPaths.discover(tmp_path)
    paths.state.parent.mkdir(parents=True)
    paths.state.write_text(json.dumps({"format": 1, "server": {"port": 9999}}), encoding="utf-8")
    assert studio_launcher.candidate_ports(paths, 8731) == [9999, *range(8731, 8742)]
    asked: list[int] = []

    def probe(port: int, repository: str, timeout: float) -> bool:
        asked.append(port)
        return port == 8733

    found = studio_launcher.find_running(paths, 8731, probe=probe, is_free=lambda port: port not in (9999, 8731, 8733))
    assert found == 8733
    assert asked == [9999, 8731, 8733]
    assert studio_launcher.find_running(paths, 8731, probe=probe, is_free=lambda port: True) is None


def test_the_console_close_event_closes_chat_first_with_the_short_wait() -> None:
    calls: list[str] = []

    class Bridge:
        def stop(self, console_close: bool = False) -> None:
            calls.append(f"chat console_close={console_close}")

    class App:
        def close(self) -> None:
            calls.append("app")

    handled = studio_launcher.handle_console_event(
        studio_launcher.CTRL_CLOSE_EVENT, Bridge(), App(), lambda: calls.append("forget")
    )
    assert handled is True
    assert calls == ["chat console_close=True", "app", "forget"]
    calls.clear()
    for kind in (studio_launcher.CTRL_LOGOFF_EVENT, studio_launcher.CTRL_SHUTDOWN_EVENT):
        assert studio_launcher.handle_console_event(kind, Bridge(), App(), lambda: None) is True
    # Ctrl+C and Ctrl+Break are not close events: left to Python.
    calls.clear()
    assert studio_launcher.handle_console_event(0, Bridge(), App(), lambda: calls.append("forget")) is False
    assert studio_launcher.handle_console_event(1, Bridge(), App(), lambda: calls.append("forget")) is False
    assert calls == []


def test_the_excepthooks_print_one_plain_line_and_write_the_details_to_the_log(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = StudioPaths.discover(tmp_path)
    close_log()
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    studio_launcher.install_excepthooks(paths)
    try:
        raise ValueError("secret detail")
    except ValueError:
        sys.excepthook(*sys.exc_info())  # type: ignore[arg-type]
    failure = threading.ExceptHookArgs((RuntimeError, RuntimeError("in a thread"), None, threading.current_thread()))
    threading.excepthook(failure)
    out = capsys.readouterr().out
    assert out.splitlines() == [studio_launcher.MSG_INTERNAL] * 2
    assert "Traceback" not in out and "secret detail" not in out
    log = (paths.logs / "studio.log").read_text(encoding="utf-8")
    assert "ValueError: secret detail" in log and "in a thread" in log


def test_detached_command_and_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    options = studio_launcher.Options(port=9100)
    command = studio_launcher.detached_command(options, "launch-id")
    assert command[1].endswith("main.py")
    assert command[2:] == ["--serve", "--launch", "launch-id", "--port", "9100"]
    if os.name == "nt":
        assert os.path.basename(command[0]).lower() in ("pythonw.exe", "python.exe")
    assert studio_launcher.HOOK_LIMIT_S == 9.5 and studio_launcher.STOP_WAIT_S == 15.0 and studio_launcher.START_WAIT_S == 8.0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows creation flags")
def test_the_detached_start_asks_for_breakaway_first_and_again_without_it(monkeypatch: pytest.MonkeyPatch) -> None:
    flags: list[int] = []

    def fake_popen(command: list[str], **kwargs: Any) -> str:
        flags.append(kwargs["creationflags"])
        assert kwargs["close_fds"] is True and kwargs["stdin"] == subprocess.DEVNULL
        if kwargs["creationflags"] & 0x01000000:
            raise PermissionError("breakaway refused")
        return "started"

    monkeypatch.setattr(studio_launcher.subprocess, "Popen", fake_popen)
    assert studio_launcher.spawn_detached(["x"], ".") == "started"  # type: ignore[comparison-overlap]
    base = 0x00000008 | 0x00000200 | 0x08000000
    assert flags == [base | 0x01000000, base]


def test_every_test_run_used_an_empty_path_and_a_stand_in_browser(layout: Layout) -> None:
    """The guard of this file: the children cannot find the real Kiro_CLI or a real browser."""
    assert os.listdir(layout.env["PATH"]) == []
    assert os.listdir(layout.env["LOCALAPPDATA"]) == []
    assert "browser_stand_in.py" in layout.env["BROWSER"]
