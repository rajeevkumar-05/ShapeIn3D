"""The Launcher: the command-line modes, the single-instance check, the detached start, ``--stop`` and the console.

Standard library only (Mold & Magic's own modules are imported when a mode needs them). Every line it prints is a
Plain_Message; the details of an error go to the Studio_Log (Requirements 1.5, 1.6 and 16.1).
"""

from __future__ import annotations

import http.client
import logging
import os
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import Any

from studio_files import close_log, configure_log, get_logger
from studio_paths import StudioPaths
from studio_server import (
    EXIT_ALREADY_RUNNING,
    EXIT_NO_FREE_PORT,
    HOST,
    PORTS,
    PROBE_TIMEOUT_S,
    NoFreePort,
    StudioAlreadyRunning,
    create_server,
    probe_identity,
    public_address,
    repository_id,
)
from studio_settings import load_state

PORT_COUNT = len(PORTS)
LOWEST_PORT = 1024
HIGHEST_FIRST_PORT = 65535 - (PORT_COUNT - 1)
#: How long a detached start may take before the Launcher gives up waiting (Requirement 1.10).
START_WAIT_S = 8.0
#: ``--hook`` ends within this many seconds, whatever happens (Requirement 18.7).
HOOK_LIMIT_S = 9.5
#: ``--stop`` waits this long for the port to be free again (the 10 s of the chat's close, plus a margin).
STOP_WAIT_S = 15.0
BROWSER_WAIT_S = 2.0
LOG_NAME = "studio.log"

EXIT_USAGE = 2
CTRL_CLOSE_EVENT = 2
CTRL_LOGOFF_EVENT = 5
CTRL_SHUTDOWN_EVENT = 6
CONSOLE_END_EVENTS = (CTRL_CLOSE_EVENT, CTRL_LOGOFF_EVENT, CTRL_SHUTDOWN_EVENT)

# Windows process-creation flags (the ``subprocess`` module has no name for the breakaway one).
_DETACHED_PROCESS = 0x00000008
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_NO_WINDOW = 0x08000000
_CREATE_BREAKAWAY_FROM_JOB = 0x01000000

MSG_STOPPED = "Mold & Magic has stopped."
MSG_NOT_RUNNING = "Mold & Magic is not running."
MSG_KEEP_OPEN = "Keep this window open while you use it. To stop Mold & Magic, press Ctrl+C or close this window."
MSG_INTERNAL = "Something went wrong in Mold & Magic. The details are in .venv/_logs/studio.log."
MSG_COULD_NOT_START = "Mold & Magic could not start. The details are in .venv/_logs/studio.log."
MSG_COULD_NOT_STOP = "Mold & Magic could not be stopped from here. Close the window it runs in, then try again."
MSG_BAD_PORT = f"The port must be a number from {LOWEST_PORT} to {HIGHEST_FIRST_PORT}."


def command_text() -> str:
    """The command that starts Mold & Magic, as the person types it."""
    if os.name == "nt":
        return ".venv\\Scripts\\python.exe my_apps\\MoldAndMagic\\main.py"
    return ".venv/bin/python my_apps/MoldAndMagic/main.py"


def address(port: int) -> str:
    """The address to print or open: the Codespaces one inside a codespace, else ``http://127.0.0.1:<port>/``."""
    return public_address(port)


def say(text: str) -> None:
    """Print one line. Nothing happens when there is no console (a detached start has none)."""
    stream = sys.stdout
    if stream is None:
        return
    try:
        stream.write(text + "\n")
        stream.flush()
    except (OSError, ValueError, UnicodeError):
        pass


# --- The command line ------------------------------------------------------------------------------------------------


@dataclass
class Options:
    mode: str = "foreground"
    port: int = PORTS[0]
    no_browser: bool = False
    launch: str = ""


_MODES = {
    "--background": "background",
    "--hook": "hook",
    "--stop": "stop",
    "--check-engine": "check-engine",
    "--serve": "serve",
}


def _as_port(text: str) -> int | None:
    if not text.isascii() or not text.isdigit():
        return None
    value = int(text)
    return value if LOWEST_PORT <= value <= HIGHEST_FIRST_PORT else None


def parse_args(argv: Sequence[str]) -> tuple[Options, str | None]:
    """The options, or one plain line to print when the command line is wrong (never argparse's usage text)."""
    options = Options()
    if "--hook" in argv:
        # The hook reads nothing and ignores whatever else cmd.exe passes on (";", another Python, "exit", "0").
        options.mode = "hook"
        for index, word in enumerate(argv):
            if word == "--no-browser":
                options.no_browser = True
            elif word == "--port" and index + 1 < len(argv):
                options.port = _as_port(argv[index + 1]) or options.port
            elif word.startswith("--port="):
                options.port = _as_port(word[7:]) or options.port
        return options, None
    modes: list[str] = []
    index = 0
    while index < len(argv):
        word = argv[index]
        name, equals, inline = word.partition("=")
        if word in _MODES:
            modes.append(_MODES[word])
        elif word == "--no-browser":
            options.no_browser = True
        elif name in ("--port", "--launch"):
            value = inline if equals else None
            if value is None:
                index += 1
                value = argv[index] if index < len(argv) else None
            if value is None:
                return options, f"Option {name} needs a value. Start Mold & Magic with: {command_text()}"
            if name == "--launch":
                options.launch = value
            else:
                port = _as_port(value)
                if port is None:
                    return options, MSG_BAD_PORT
                options.port = port
        else:
            return options, f"Unknown option {word}. Start Mold & Magic with: {command_text()}"
        index += 1
    if len(set(modes)) > 1:
        return options, f"Use only one of --background, --hook, --stop and --check-engine. Start Mold & Magic with: {command_text()}"
    if modes:
        options.mode = modes[0]
    return options, None


# --- Finding a running Mold & Magic ----------------------------------------------------------------------------------------


def port_is_free(port: int) -> bool:
    """True when nothing listens on ``127.0.0.1:<port>``: a bind that works means nobody has it (0.3 ms)."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind((HOST, port))
    except OSError:
        return False
    finally:
        probe.close()
    return True


def candidate_ports(paths: StudioPaths, first: int) -> list[int]:
    """The port in the Studio_State first, then the 11 ports from ``first`` (8731 to 8741 by default)."""
    ports: list[int] = []
    server = load_state(paths.state).get("server")
    saved = server.get("port") if isinstance(server, dict) else None
    if isinstance(saved, int) and not isinstance(saved, bool) and 1 <= saved <= 65535:
        ports.append(saved)
    ports.extend(port for port in range(first, first + PORT_COUNT) if port not in ports)
    return ports


def find_running(
    paths: StudioPaths,
    first: int,
    *,
    probe: Callable[..., bool] = probe_identity,
    is_free: Callable[[int], bool] = port_is_free,
    timeout: float = PROBE_TIMEOUT_S,
) -> int | None:
    """The port of this repository's running Mold & Magic, or None. A port nobody listens on is never asked."""
    repository = repository_id(paths.root)
    for port in candidate_ports(paths, first):
        if is_free(port):
            continue
        if probe(port, repository, timeout):
            return port
    return None


# --- The browser -----------------------------------------------------------------------------------------------------


def open_browser(url: str, wait: float = BROWSER_WAIT_S) -> bool:
    """Open ``url`` in the default browser. The call may block (a stand-in browser), so it runs in a thread."""
    outcome: list[bool] = []

    def run() -> None:
        try:
            outcome.append(bool(webbrowser.open(url)))
        except Exception:  # noqa: BLE001 - no browser is not an error of Mold & Magic
            get_logger().warning("browser_failed")

    worker = threading.Thread(target=run, name="studio-browser", daemon=True)
    worker.start()
    worker.join(max(wait, 0.0))
    return bool(outcome and outcome[0])


# --- The detached start ----------------------------------------------------------------------------------------------


def detached_command(options: Options, launch: str) -> list[str]:
    """``main.py --serve --launch ID --port N`` with the same Python (``pythonw`` on Windows: no console window)."""
    executable = sys.executable
    if os.name == "nt":
        windowless = os.path.join(os.path.dirname(executable), "pythonw.exe")
        if os.path.isfile(windowless):
            executable = windowless
    script = str(Path(__file__).resolve().with_name("main.py"))
    return [executable, script, "--serve", "--launch", launch, "--port", str(options.port)]


def spawn_detached(command: list[str], cwd: str) -> subprocess.Popen[bytes]:
    """Start ``command`` apart from this process: no shell, null stdio, no inherited handles."""
    if sys.platform == "win32":
        base = _DETACHED_PROCESS | _CREATE_NEW_PROCESS_GROUP | _CREATE_NO_WINDOW
        try:
            return subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                cwd=cwd,
                creationflags=base | _CREATE_BREAKAWAY_FROM_JOB,
            )
        except OSError:
            # A job that does not allow breakaway refuses it: start again without it.
            get_logger().info("breakaway_refused")
            return subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                cwd=cwd,
                creationflags=base,
            )
    return subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        cwd=cwd,
        start_new_session=True,
    )


@dataclass
class StartResult:
    """``state`` is ``ready`` (with a port), ``running`` (another start won), ``no_port``, ``failed`` or ``timeout``."""

    state: str
    port: int | None = None


def wait_for_start(
    paths: StudioPaths, launch: str, process: subprocess.Popen[bytes], limit_s: float
) -> StartResult:
    """Read the Studio_State every 100 ms for the launch ID, then ask the identity (at most ``limit_s``)."""
    repository = repository_id(paths.root)
    deadline = time.monotonic() + limit_s
    while True:
        server = load_state(paths.state).get("server")
        if isinstance(server, dict) and server.get("launch") == launch and isinstance(server.get("port"), int):
            port = int(server["port"])
            if probe_identity(port, repository, max(0.2, min(PROBE_TIMEOUT_S, deadline - time.monotonic()))):
                return StartResult("ready", port)
        code = process.poll()
        if code is not None:
            if code == EXIT_ALREADY_RUNNING:
                return StartResult("running")
            if code == EXIT_NO_FREE_PORT:
                return StartResult("no_port")
            return StartResult("failed")
        if time.monotonic() >= deadline:
            return StartResult("timeout")
        time.sleep(0.1)


def msg_no_free_port(first: int) -> str:
    return (
        f"Mold & Magic could not find a free port between {first} and {first + PORT_COUNT - 1}. "
        "Close the program using them, or stop the other Mold & Magic, and try again."
    )


def msg_already_running(port: int, opening: bool) -> str:
    tail = " Opening it in your browser." if opening else ""
    return f"Mold & Magic is already running at {address(port)}.{tail}"


def log_failure(paths: StudioPaths, label: str, exc_info: Any) -> None:
    """Write the details of an error to the Studio_Log, opening it just for this when it is not open."""
    logger = get_logger()
    configured = any(getattr(handler, "_studio_handler", False) for handler in logger.handlers)
    try:
        if not configured:
            configure_log(paths.logs / LOG_NAME)
        logger.error(label, exc_info=exc_info)
    except Exception:  # noqa: BLE001 - the log must never raise a second error
        pass
    finally:
        if not configured:
            close_log()


def install_excepthooks(paths: StudioPaths) -> None:
    """An error nobody caught: the details to the Studio_Log and one plain line on the console."""

    def on_error(kind: type[BaseException], error: BaseException, trace: TracebackType | None) -> None:
        if issubclass(kind, KeyboardInterrupt):
            return
        log_failure(paths, "unhandled_error", (kind, error, trace))
        say(MSG_INTERNAL)

    def on_thread_error(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is SystemExit or args.exc_value is None:
            return
        log_failure(paths, "thread_error", (args.exc_type, args.exc_value, args.exc_traceback))
        say(MSG_INTERNAL)

    sys.excepthook = on_error
    threading.excepthook = on_thread_error


# --- The modes that talk to a running Mold & Magic -------------------------------------------------------------------------


def start_detached_studio(paths: StudioPaths, options: Options, limit_s: float) -> StartResult:
    """Start the server apart from this process and wait for it. A start that cannot be made is ``failed``."""
    launch = secrets.token_hex(16)
    try:
        process = spawn_detached(detached_command(options, launch), str(paths.root))
    except OSError:
        log_failure(paths, "detach_failed", sys.exc_info())
        return StartResult("failed")
    return wait_for_start(paths, launch, process, limit_s)


def run_background(paths: StudioPaths, options: Options) -> int:
    """Reuse the running Mold & Magic, or start one apart from this console and return (within 10 s)."""
    port = find_running(paths, options.port)
    if port is not None:
        say(msg_already_running(port, not options.no_browser))
        if not options.no_browser:
            open_browser(address(port))
        return 0
    result = start_detached_studio(paths, options, START_WAIT_S)
    if result.state == "running":
        port = find_running(paths, options.port)
        result = StartResult("ready", port) if port is not None else StartResult("failed")
    if result.state == "ready" and result.port is not None:
        if not options.no_browser:
            open_browser(address(result.port))
        say(f"Mold & Magic is running at {address(result.port)}")
        return 0
    if result.state == "no_port":
        say(msg_no_free_port(options.port))
    elif result.state == "timeout":
        say(f"Mold & Magic is taking longer than usual to start. Open {address(options.port)} in a moment.")
    else:
        say(MSG_COULD_NOT_START)
    return 1


def run_hook(paths: StudioPaths, options: Options) -> int:
    """As ``--background`` but with no browser when Mold & Magic already runs, one line, and always exit code 0."""
    started = time.monotonic()
    lock = threading.Lock()
    printed: list[bool] = []

    def line(text: str) -> None:
        with lock:
            if printed:
                return
            printed.append(True)
            say(text)

    def too_slow() -> None:
        line(f"Mold & Magic did not answer in time. Open {address(options.port)} in a moment.")
        if sys.stdout is not None:
            try:
                sys.stdout.flush()
            except (OSError, ValueError):
                pass
        os._exit(0)

    watchdog = threading.Timer(HOOK_LIMIT_S, too_slow)
    watchdog.daemon = True
    watchdog.start()
    try:
        port = find_running(paths, options.port)
        if port is not None:
            line(f"Mold & Magic is already running at {address(port)}")
            return 0
        wait = max(1.0, min(START_WAIT_S, HOOK_LIMIT_S - 1.5 - (time.monotonic() - started)))
        result = start_detached_studio(paths, options, wait)
        if result.state == "running":
            port = find_running(paths, options.port)
            result = StartResult("ready", port) if port is not None else StartResult("failed")
        if result.state == "ready" and result.port is not None:
            if not options.no_browser:
                open_browser(address(result.port), min(BROWSER_WAIT_S, HOOK_LIMIT_S - 0.5 - (time.monotonic() - started)))
            line(f"Mold & Magic is running at {address(result.port)}")
        elif result.state == "no_port":
            line(msg_no_free_port(options.port))
        elif result.state == "timeout":
            line(f"Mold & Magic is still starting. Open {address(options.port)} in a moment.")
        else:
            line(MSG_COULD_NOT_START)
    except Exception:  # noqa: BLE001 - the hook never fails the session
        log_failure(paths, "hook_failed", sys.exc_info())
        line(MSG_INTERNAL)
    finally:
        watchdog.cancel()
    return 0


def run_stop(paths: StudioPaths, options: Options, wait_s: float = STOP_WAIT_S) -> int:
    """``POST /api/stop`` with the Origin and the token, then wait for the port to be free (chat is closed by then)."""
    port = find_running(paths, options.port)
    if port is None:
        say(MSG_NOT_RUNNING)
        return 0
    server = load_state(paths.state).get("server")
    token = server.get("token") if isinstance(server, dict) and server.get("port") == port else None
    if not isinstance(token, str) or not token:
        get_logger().warning("stop_without_token")
        say(MSG_COULD_NOT_STOP)
        return 1
    connection = http.client.HTTPConnection(HOST, port, timeout=10)
    try:
        connection.request(
            "POST",
            "/api/stop",
            body="{}",
            headers={"Origin": f"http://{HOST}:{port}", "X-Studio-Token": token, "Content-Type": "application/json"},
        )
        status = connection.getresponse().status
    except (OSError, http.client.HTTPException):
        status = 0
    finally:
        connection.close()
    if status != 200:
        say(MSG_COULD_NOT_STOP)
        return 1
    deadline = time.monotonic() + wait_s
    while not port_is_free(port):
        if time.monotonic() >= deadline:
            say(MSG_COULD_NOT_STOP)
            return 1
        time.sleep(0.1)
    say(MSG_STOPPED)
    return 0


def run_check_engine() -> int:
    """The engine check of Requirement 13.2 in this process, for the setup scripts."""
    from studio_app import _run_engine_check

    ok, text = _run_engine_check()
    say(text)
    return 0 if ok else 1


# --- The server in this process (foreground, and the detached child) -------------------------------------------------


def handle_console_event(kind: int, bridge: Any, app: Any, forget: Callable[[], None]) -> bool:
    """A Windows console-close, logoff or shutdown event: close chat first (3 s), then the rest. True when handled."""
    if kind not in CONSOLE_END_EVENTS:
        return False
    get_logger().info("console_close event=%s", kind)
    try:
        bridge.stop(console_close=True)
    finally:
        try:
            app.close()
        finally:
            forget()
    return True


_console_handler: Any = None


def install_console_handler(callback: Callable[[int], bool]) -> bool:
    """Register ``callback`` with ``SetConsoleCtrlHandler`` (Windows only). The callback must return quickly for Ctrl+C."""
    global _console_handler
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    prototype = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

    def routine(kind: int) -> bool:
        try:
            return callback(int(kind))
        except Exception:  # noqa: BLE001 - never let an error escape into the system's handler thread
            get_logger().error("console_handler_failed", exc_info=sys.exc_info())
            return False

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.SetConsoleCtrlHandler.argtypes = [prototype, wintypes.BOOL]
    kernel32.SetConsoleCtrlHandler.restype = wintypes.BOOL
    _console_handler = prototype(routine)  # kept alive for the life of the process
    return bool(kernel32.SetConsoleCtrlHandler(_console_handler, True))


def install_signal_handlers(server: Any) -> None:
    """POSIX: SIGHUP and SIGTERM run the full shutdown (``serve_forever`` returns, then the server closes)."""
    if os.name != "posix":
        return

    def stop(signum: int, frame: Any) -> None:
        server.request_shutdown()

    for name in ("SIGHUP", "SIGTERM"):
        number = getattr(signal, name, None)
        if number is not None:
            try:
                signal.signal(number, stop)
            except ValueError:  # not the main thread
                pass


def _now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def run_server(paths: StudioPaths, options: Options, *, foreground: bool) -> int:
    """Bind, write the Studio_State, serve, and shut down in order (chat first). Returns the exit code."""
    configure_log(paths.logs / LOG_NAME)
    try:
        return _run_server(paths, options, foreground)
    finally:
        close_log()


def _run_server(paths: StudioPaths, options: Options, foreground: bool) -> int:
    from studio_app import StudioApp, attach_chat

    app = StudioApp(paths)
    bridge = attach_chat(app)
    ports = tuple(range(options.port, options.port + PORT_COUNT))
    try:
        server = create_server(app, paths, ports=ports)
    except StudioAlreadyRunning:
        get_logger().info("already_running")
        return EXIT_ALREADY_RUNNING
    except NoFreePort:
        get_logger().error("no_free_port first=%s", options.port)
        return EXIT_NO_FREE_PORT
    url = address(server.port)

    def forget() -> None:
        def drop(state: dict[str, Any]) -> None:
            saved = state.get("server")
            if isinstance(saved, dict) and saved.get("instance") == server.instance:
                del state["server"]

        try:
            app.state.update(drop)
        except OSError:
            get_logger().warning("state_not_cleared")

    try:
        app.state.set_server(
            {
                "port": server.port,
                "pid": os.getpid(),
                "instance": server.instance,
                "token": server.token,
                "launch": options.launch,
                "started": _now_text(),
            }
        )
    except OSError:
        get_logger().error("state_not_written", exc_info=sys.exc_info())
    install_signal_handlers(server)
    if foreground:
        install_console_handler(lambda kind: handle_console_event(kind, bridge, app, forget))
        say(f"Mold & Magic is running at {url}")
        say(MSG_KEEP_OPEN)

    def after_start() -> None:
        # The watcher, the engine check and the chat start after the server answers (Q9).
        app.start()

    starter = threading.Thread(target=after_start, name="studio-start", daemon=True)
    starter.start()
    if foreground and not options.no_browser:
        threading.Thread(target=open_browser, args=(url, 0.0), name="studio-browser", daemon=True).start()
    code = 0
    previous: Any = None
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        get_logger().info("interrupted")
    except Exception:  # noqa: BLE001 - the Server ends after an error it catches (Q10)
        get_logger().error("server_ended", exc_info=sys.exc_info())
        say(MSG_INTERNAL)
        code = 1
    finally:
        # A second Ctrl+C during the shutdown must not cut chat's close short or print a traceback.
        try:
            previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
        except ValueError:
            pass
        starter.join(5.0)
        try:
            server.server_close()  # the app closes first (chat, watcher, worker), then the socket
        finally:
            forget()
            if previous is not None:
                signal.signal(signal.SIGINT, previous)
    if foreground:
        say(MSG_STOPPED)
    return code


# --- The entry -------------------------------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None, paths: StudioPaths | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    paths = paths or StudioPaths.discover()
    if not get_logger().handlers:
        # Until the Studio_Log is opened for a real error, the log says nothing (and the console gets no stray line).
        get_logger().addHandler(logging.NullHandler())
    install_excepthooks(paths)
    options, error = parse_args(args)
    if error is not None:
        say(error)
        return EXIT_USAGE
    mode = options.mode
    if mode == "hook":
        return run_hook(paths, options)
    if mode == "stop":
        return run_stop(paths, options)
    if mode == "background":
        return run_background(paths, options)
    if mode == "check-engine":
        return run_check_engine()
    if mode == "serve":
        return run_server(paths, options, foreground=False)
    # The foreground mode: reuse a running Mold & Magic, or serve in this console.
    port = find_running(paths, options.port)
    if port is None:
        code = run_server(paths, options, foreground=True)
        if code == EXIT_NO_FREE_PORT:
            say(msg_no_free_port(options.port))
            return code
        if code != EXIT_ALREADY_RUNNING:
            return code
        port = find_running(paths, options.port)
        if port is None:
            say(MSG_COULD_NOT_START)
            return 1
    say(msg_already_running(port, not options.no_browser))
    if not options.no_browser:
        open_browser(address(port))
    return 0
