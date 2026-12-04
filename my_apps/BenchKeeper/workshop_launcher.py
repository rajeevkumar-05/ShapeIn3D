"""The Launcher: the command-line modes, the single-instance check, ``--stop`` and the console.

Standard library only (BenchKeeper's own modules are imported when a mode needs them). Every line it prints is a
Plain_Message; the details of an error go to the Workshop_Log (Requirements 1.4, 1.6, 1.8 and 15.3). There is one
port, 8750 (D1): no other port is ever tried.
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import signal
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any

from workshop_files import (
    StrictJSONError,
    atomic_write,
    close_log,
    configure_log,
    get_logger,
    parse_strict_json,
    read_bounded,
)
from workshop_paths import WorkshopPaths
from workshop_server import (
    EXIT_PORT_IN_USE,
    HOST,
    PORT,
    PROBE_TIMEOUT_S,
    TOKEN_HEADER,
    PortInUse,
    WorkshopAlreadyRunning,
    create_server,
    probe_identity,
    public_address,
    repository_id,
)

#: ``--stop`` waits this long for the port to be free again (the 10 s of the chat's close, plus a margin).
STOP_WAIT_S = 15.0
BROWSER_WAIT_S = 2.0
LOG_NAME = "workshop.log"
STATE_FORMAT = 1
THEMES = ("system", "light", "dark")

EXIT_USAGE = 2
CTRL_CLOSE_EVENT = 2
CTRL_LOGOFF_EVENT = 5
CTRL_SHUTDOWN_EVENT = 6
CONSOLE_END_EVENTS = (CTRL_CLOSE_EVENT, CTRL_LOGOFF_EVENT, CTRL_SHUTDOWN_EVENT)

MSG_STOPPED = "BenchKeeper has stopped."
MSG_NOT_RUNNING = "BenchKeeper is not running."
MSG_KEEP_OPEN = "Keep this window open while you use it. To stop BenchKeeper, press Ctrl+C or close this window."
MSG_INTERNAL = "Something went wrong in BenchKeeper. The details are in .venv/_logs/workshop.log."
MSG_COULD_NOT_START = "BenchKeeper could not start. The details are in .venv/_logs/workshop.log."
MSG_COULD_NOT_STOP = (
    "BenchKeeper could not be stopped from here. Close the window it runs in, then try again."
)


def msg_port_in_use(port: int) -> str:
    """The D1 message: names the port, says another program uses it and how to free it."""
    return (
        f"Port {port} is in use by another program, so BenchKeeper can't start. Close that program "
        f"(on Windows, `netstat -ano | findstr :{port}` shows its process id; on macOS and Linux, "
        f"`lsof -i :{port}`), then start BenchKeeper again."
    )


def msg_running(port: int) -> str:
    return f"BenchKeeper is running at {address(port)}"


def msg_already_running(port: int, opening: bool) -> str:
    tail = " Opening it in your browser." if opening else ""
    return f"BenchKeeper is already running at {address(port)}.{tail}"


def command_text() -> str:
    """The command that starts BenchKeeper, as the person types it."""
    if os.name == "nt":
        return ".venv\\Scripts\\python.exe my_apps\\BenchKeeper\\main.py"
    return ".venv/bin/python my_apps/BenchKeeper/main.py"


def address(port: int) -> str:
    """The address to print or open: the Codespaces one inside a codespace, else ``http://127.0.0.1:<port>/``."""
    return public_address(port)


def say(text: str) -> None:
    """Print one line. Nothing happens when there is no console."""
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
    no_browser: bool = False


def parse_args(argv: Sequence[str]) -> tuple[Options, str | None]:
    """The options, or one plain line to print when the command line is wrong (never argparse's usage text)."""
    options = Options()
    for word in argv:
        if word == "--stop":
            options.mode = "stop"
        elif word == "--no-browser":
            options.no_browser = True
        else:
            return options, f"Unknown option {word}. Start BenchKeeper with: {command_text()}"
    return options, None


# --- The Workshop_State (state.json) ---------------------------------------------------------------------------------

_SERVER_KEYS = ("port", "pid", "instance", "token")


def load_state(path: str | os.PathLike[str]) -> dict[str, Any]:
    """The state file at ``path``; a missing, broken or odd file counts as empty."""
    try:
        data = parse_strict_json(read_bounded(path))
    except (OSError, StrictJSONError):
        return {"format": STATE_FORMAT}
    state: dict[str, Any] = {"format": STATE_FORMAT}
    if not isinstance(data, dict) or data.get("format") != STATE_FORMAT:
        return state
    port, pid = data.get("port"), data.get("pid")
    if isinstance(port, int) and not isinstance(port, bool) and isinstance(pid, int) and not isinstance(pid, bool):
        state["port"], state["pid"] = port, pid
        for key in ("instance", "token"):
            if isinstance(data.get(key), str):
                state[key] = data[key]
    if data.get("theme") in THEMES:
        state["theme"] = data["theme"]
    return state


def _save_state(path: Path, state: dict[str, Any]) -> None:
    payload = json.dumps(state, indent=2, sort_keys=True, allow_nan=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, payload.encode("utf-8"))


def write_server_state(path: Path, *, port: int, pid: int, instance: str, token: str) -> None:
    """Record the running Server (port, pid, instance, token) and keep the person's theme."""
    state = load_state(path)
    state.update(port=port, pid=pid, instance=instance, token=token)
    _save_state(path, state)


def clear_server_state(path: Path, instance: str) -> None:
    """Remove the Server's entries when they are this instance's own; the theme stays."""
    state = load_state(path)
    if state.get("instance") != instance:
        return
    for key in _SERVER_KEYS:
        state.pop(key, None)
    _save_state(path, state)


# --- Finding a running BenchKeeper --------------------------------------------------------------------------------------


def port_is_free(port: int) -> bool:
    """True when nothing listens on ``127.0.0.1:<port>``: a bind that works means nobody has it."""
    import socket

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind((HOST, port))
    except OSError:
        return False
    finally:
        probe.close()
    return True


def find_running(
    paths: WorkshopPaths,
    port: int,
    *,
    probe: Callable[..., bool] = probe_identity,
    is_free: Callable[[int], bool] = port_is_free,
    timeout: float = PROBE_TIMEOUT_S,
) -> bool:
    """True when this repository's BenchKeeper answers on ``port``. A port nobody listens on is never asked."""
    if is_free(port):
        return False
    return bool(probe(port, repository_id(paths.root), timeout))


# --- The browser -----------------------------------------------------------------------------------------------------


def open_browser(url: str, wait: float = BROWSER_WAIT_S) -> bool:
    """Open ``url`` in the default browser. The call may block (a stand-in browser), so it runs in a thread."""
    outcome: list[bool] = []

    def run() -> None:
        try:
            outcome.append(bool(webbrowser.open(url)))
        except Exception:  # noqa: BLE001 - no browser is not an error of BenchKeeper
            get_logger().warning("browser_failed")

    worker = threading.Thread(target=run, name="workshop-browser", daemon=True)
    worker.start()
    worker.join(max(wait, 0.0))
    return bool(outcome and outcome[0])


# --- Errors nobody caught --------------------------------------------------------------------------------------------


def log_failure(paths: WorkshopPaths, label: str, exc_info: Any) -> None:
    """Write the details of an error to the Workshop_Log, opening it just for this when it is not open."""
    logger = get_logger()
    configured = any(getattr(handler, "_workshop_handler", False) for handler in logger.handlers)
    try:
        if not configured:
            configure_log(paths.logs / LOG_NAME)
        logger.error(label, exc_info=exc_info)
    except Exception:  # noqa: BLE001, S110 - the log must never raise a second error
        pass
    finally:
        if not configured:
            close_log()


def install_excepthooks(paths: WorkshopPaths) -> None:
    """An error nobody caught: the details to the Workshop_Log and one plain line on the console."""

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


# --- --stop ----------------------------------------------------------------------------------------------------------


def run_stop(paths: WorkshopPaths, port: int, wait_s: float = STOP_WAIT_S) -> int:
    """``POST /api/stop`` with the Origin and the token, then wait for the port to be free (chat is closed by then)."""
    if not find_running(paths, port):
        say(MSG_NOT_RUNNING)
        return 0
    state = load_state(paths.state)
    token = state.get("token") if state.get("port") == port else None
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
            headers={"Origin": f"http://{HOST}:{port}", TOKEN_HEADER: token, "Content-Type": "application/json"},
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


# --- The server in this process --------------------------------------------------------------------------------------


def handle_console_event(kind: int, app: Any, forget: Callable[[], None]) -> bool:
    """A Windows console-close, logoff or shutdown event: close the app (chat first), then forget the state."""
    if kind not in CONSOLE_END_EVENTS:
        return False
    get_logger().info("console_close event=%s", kind)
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


def run_server(paths: WorkshopPaths, options: Options, port: int) -> int:
    """Bind ``port``, write the state, serve and shut down in order. Returns the exit code (4: the port is taken)."""
    configure_log(paths.logs / LOG_NAME)
    try:
        return _run_server(paths, options, port)
    finally:
        close_log()


def _run_server(paths: WorkshopPaths, options: Options, port: int) -> int:
    from workshop_app import WorkshopApp

    app = WorkshopApp(paths)
    try:
        server = create_server(app, paths, port=port)
    except WorkshopAlreadyRunning:
        get_logger().info("already_running port=%s", port)
        say(msg_already_running(port, not options.no_browser))
        if not options.no_browser:
            open_browser(address(port))
        return 0
    except PortInUse:
        get_logger().error("port_in_use port=%s", port)
        say(msg_port_in_use(port))
        return EXIT_PORT_IN_USE
    url = address(server.port)

    def forget() -> None:
        try:
            clear_server_state(paths.state, server.instance)
        except OSError:
            get_logger().warning("state_not_cleared")

    try:
        write_server_state(
            paths.state, port=server.port, pid=os.getpid(), instance=server.instance, token=server.token
        )
    except OSError:
        get_logger().error("state_not_written", exc_info=sys.exc_info())
    install_signal_handlers(server)
    install_console_handler(lambda kind: handle_console_event(kind, app, forget))
    say(msg_running(server.port))
    say(MSG_KEEP_OPEN)

    def after_start() -> None:
        # The watcher and the chat start after the server answers.
        app.start()

    starter = threading.Thread(target=after_start, name="workshop-start", daemon=True)
    starter.start()
    if not options.no_browser:
        threading.Thread(target=open_browser, args=(url, 0.0), name="workshop-browser", daemon=True).start()
    code = 0
    previous: Any = None
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        get_logger().info("interrupted")
    except Exception:  # noqa: BLE001 - the Server ends after an error it catches
        get_logger().error("server_ended", exc_info=sys.exc_info())
        say(MSG_INTERNAL)
        code = 1
    finally:
        # A second Ctrl+C during the shutdown must not cut the chat's close short or print a traceback.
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
    say(MSG_STOPPED)
    return code


# --- The entry -------------------------------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None, paths: WorkshopPaths | None = None, port: int = PORT) -> int:
    """Run the Launcher. ``port`` is 8750; tests pass a free port where the real one would clash."""
    args = list(sys.argv[1:] if argv is None else argv)
    paths = paths or WorkshopPaths.discover()
    if not get_logger().handlers:
        # Until the Workshop_Log is opened for a real error, the log says nothing (and the console gets no stray line).
        get_logger().addHandler(logging.NullHandler())
    install_excepthooks(paths)
    options, error = parse_args(args)
    if error is not None:
        say(error)
        return EXIT_USAGE
    if options.mode == "stop":
        return run_stop(paths, port)
    return run_server(paths, options, port)
