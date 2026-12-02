"""The Server and the Launcher (Requirements 1.4, 2.1, 2.5, 15.4, 19.9).

Every server here runs on a free test port, so the real port 8750 is never bound. The Launcher is run in this
process with that port. Offline: only 127.0.0.1 is used, no real browser opens and no real Kiro_CLI starts.
"""

from __future__ import annotations

import http.client
import inspect
import json
import socket
import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import workshop_launcher as launcher
import workshop_server as ws
from conftest import WORKSHOP_DIR
from workshop_app import WorkshopApp
from workshop_files import close_log, configure_log
from workshop_paths import WorkshopPaths

# --- Helpers ---------------------------------------------------------------------------------------------------------

_bind_attempts: list[tuple[Any, ...]] = []
_watching = threading.Event()


def _watch_binds(event: str, args: tuple[Any, ...]) -> None:
    if event == "socket.bind" and _watching.is_set():
        _bind_attempts.append(args[1] if len(args) > 1 else ())


sys.addaudithook(_watch_binds)


def free_port() -> int:
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])
    finally:
        probe.close()


def ask(
    port: int,
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
) -> tuple[http.client.HTTPResponse, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    head = {"Host": f"127.0.0.1:{port}"}
    head.update(headers or {})
    connection.request(method, path, body=body, headers=head)
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response, data


def post_headers(server: ws.WorkshopServer) -> dict[str, str]:
    return {
        "Origin": f"http://127.0.0.1:{server.port}",
        ws.TOKEN_HEADER: server.token,
        "Content-Type": "application/json",
    }


def code_of(data: bytes) -> str:
    return str(json.loads(data)["error"]["code"])


class _Boom(WorkshopApp):
    """The real app with one route that fails with a secret detail."""

    def handle(self, request: ws.ApiRequest) -> ws.ApiResponse:
        if request.segments == ("api", "boom"):
            raise RuntimeError("secret detail 0451")
        return super().handle(request)


@pytest.fixture
def paths(temp_repo: Path) -> WorkshopPaths:
    found = WorkshopPaths.discover(temp_repo)
    (found.assets / "workshop.js").write_text("// js", encoding="utf-8")
    (found.assets / "secret.txt").write_text("not served", encoding="utf-8")
    (found.tools / "TL1_cup").mkdir()
    return found


@pytest.fixture
def server(paths: WorkshopPaths) -> Iterator[ws.WorkshopServer]:
    configure_log(paths.log_file)
    srv = ws.create_server(_Boom(paths), paths, port=0, page_path=WORKSHOP_DIR / "workshop.html")
    thread = threading.Thread(target=lambda: srv.serve_forever(0.01), daemon=True)  # a short poll: a quick shutdown
    thread.start()
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()
        close_log()


# --- Identity and the gate -------------------------------------------------------------------------------------------


def test_identity_names_the_workshop_and_this_repository(server: ws.WorkshopServer, paths: WorkshopPaths) -> None:
    response, data = ask(server.port, "GET", "/api/identity")
    answer = json.loads(data)
    assert response.status == 200
    assert answer["app"] == "shapein3d-workshop"
    assert answer["repository"] == ws.repository_id(paths.root)
    assert answer["port"] == server.port and answer["instance"] == server.instance


def test_a_wrong_host_is_refused(server: ws.WorkshopServer) -> None:
    for host in ("evil.example", f"evil.example:{server.port}", "127.0.0.1", f"127.0.0.1:{server.port + 1}", ""):
        response, _ = ask(server.port, "GET", "/api/identity", {"Host": host})
        assert response.status == 403, host
    assert ask(server.port, "GET", "/api/identity", {"Host": f"localhost:{server.port}"})[0].status == 200


def test_a_wrong_or_missing_origin_or_token_is_refused(server: ws.WorkshopServer) -> None:
    good = post_headers(server)
    assert ask(server.port, "POST", "/api/stop", {**good, "Origin": "http://evil.example"}, b"{}")[0].status == 403
    assert ask(server.port, "POST", "/api/stop", {**good, "Origin": f"http://127.0.0.1:{server.port + 1}"}, b"{}")[0].status == 403
    assert ask(server.port, "POST", "/api/stop", {k: v for k, v in good.items() if k != "Origin"}, b"{}")[0].status == 403
    assert ask(server.port, "POST", "/api/stop", {**good, ws.TOKEN_HEADER: "wrong"}, b"{}")[0].status == 403
    assert ask(server.port, "POST", "/api/stop", {k: v for k, v in good.items() if k != ws.TOKEN_HEADER}, b"{}")[0].status == 403
    # Every refusal left the server answering.
    assert ask(server.port, "GET", "/api/identity")[0].status == 200


def test_the_stop_route_is_post_only_and_needs_the_token(server: ws.WorkshopServer) -> None:
    assert ask(server.port, "GET", "/api/stop")[0].status == 405
    response, data = ask(server.port, "POST", "/api/stop", post_headers(server), b"{}")
    assert response.status == 200 and json.loads(data) == {"stopping": True}


# --- Files -----------------------------------------------------------------------------------------------------------


def test_traversal_and_unknown_files_are_refused(server: ws.WorkshopServer) -> None:
    served = ask(server.port, "GET", "/assets/workshop.js")
    assert served[0].status == 200 and served[1] == b"// js"
    for path in (
        "/assets/secret.txt",
        "/assets/nothing.js",
        "/assets/../workshop_server.py",
        "/assets/%2e%2e/workshop_server.py",
        "/assets/..%5cworkshop_server.py",
        "/assets//workshop.js",
        "/Assets/workshop.js",
        "/workshop_server.py",
        "/../etc/passwd",
        "/api/../workshop_server.py",
        "/api/packs/../shelf",
        "/api/packs/TL1_cup/../../x",
        "//workshop.js",
        "/%2e%2e/x",
        "/workshop.json",
        "/state.json",
    ):
        response, _ = ask(server.port, "GET", path)
        assert response.status in (400, 404), (path, response.status)


def test_unknown_pack_and_example_names_are_refused(server: ws.WorkshopServer) -> None:
    for path in ("/api/packs/TL2_none", "/api/packs/OB1_cup", "/api/packs/..", "/api/packs/PT1_cup"):
        assert ask(server.port, "GET", path)[0].status in (400, 404), path
    response, data = ask(server.port, "GET", "/api/examples/TL9_none")
    assert response.status == 404 and code_of(data) == "no_such_example"


# --- The address -----------------------------------------------------------------------------------------------------


def test_the_real_address_is_127_0_0_1_8750() -> None:
    assert (ws.HOST, ws.PORT) == ("127.0.0.1", 8750)
    assert inspect.signature(ws.create_server).parameters["port"].default == 8750
    assert inspect.signature(launcher.main).parameters["port"].default == 8750
    assert launcher.PORT == 8750


def test_the_server_listens_on_127_0_0_1_only(server: ws.WorkshopServer) -> None:
    host, port = server.socket.getsockname()[:2]
    assert host == "127.0.0.1" and port == server.port
    # The port is held exclusively: nobody else can bind it.
    assert launcher.port_is_free(server.port) is False
    with pytest.raises(OSError):
        second = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            second.bind(("127.0.0.1", server.port))
        finally:
            second.close()


def test_the_host_check_follows_the_bound_port(server: ws.WorkshopServer) -> None:
    assert server.port != 8750
    assert ask(server.port, "GET", "/api/identity", {"Host": "127.0.0.1:8750"})[0].status == 403


# --- A port held by another program ----------------------------------------------------------------------------------


class _Studio(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = json.dumps({"app": "shapein3d-studio", "repository": "x", "port": self.server.server_port}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def studio_stand_in() -> Iterator[int]:
    """A stand-in "Studio" on a free port: it answers the identity of ``shapein3d-studio``."""
    holder = ThreadingHTTPServer(("127.0.0.1", 0), _Studio)
    threading.Thread(target=lambda: holder.serve_forever(0.01), daemon=True).start()
    try:
        yield int(holder.server_address[1])
    finally:
        holder.shutdown()
        holder.server_close()


@pytest.fixture
def silent_holder() -> Iterator[int]:
    """A program that listens on a free port and never answers."""
    held = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    held.bind(("127.0.0.1", 0))
    held.listen(4)
    try:
        yield int(held.getsockname()[1])
    finally:
        held.close()


@pytest.fixture
def quiet_launcher(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """No browser, no global hooks left behind; returns the addresses the Launcher tried to open."""
    opened: list[str] = []
    monkeypatch.setattr(launcher, "open_browser", lambda url, wait=0.0: opened.append(url) or True)
    monkeypatch.setattr(launcher, "install_console_handler", lambda callback: False)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    return opened


def _run_launcher(args: list[str], paths: WorkshopPaths, port: int) -> int:
    _bind_attempts.clear()
    _watching.set()
    try:
        return launcher.main(args, paths, port)
    finally:
        _watching.clear()


def test_a_port_held_by_a_studio_gives_the_message_a_non_zero_exit_and_no_other_bind(
    studio_stand_in: int, paths: WorkshopPaths, quiet_launcher: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    port = studio_stand_in
    code = _run_launcher(["--no-browser"], paths, port)
    out = capsys.readouterr().out
    assert code == 4 == ws.EXIT_PORT_IN_USE
    assert out.strip().splitlines() == [launcher.msg_port_in_use(port)]
    assert f"Port {port} is in use by another program" in out
    assert "netstat -ano" in out and "lsof -i" in out
    assert _bind_attempts and all(attempt == ("127.0.0.1", port) for attempt in _bind_attempts)
    assert quiet_launcher == []
    assert not paths.state.exists()


def test_the_message_for_the_real_port_names_8750() -> None:
    text = launcher.msg_port_in_use(8750)
    assert text.startswith("Port 8750 is in use by another program, so the Workshop can't start.")
    assert "`netstat -ano | findstr :8750`" in text and "`lsof -i :8750`" in text
    assert text.endswith("then start the Workshop again.")


def test_a_port_held_by_a_silent_program_gives_the_same_message(
    silent_holder: int,
    paths: WorkshopPaths,
    quiet_launcher: list[str],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The probe waits for an answer that never comes: a short wait gives the same result.
    monkeypatch.setattr(ws.probe_identity, "__defaults__", (0.2,))
    code = _run_launcher([], paths, silent_holder)
    assert code == 4
    assert capsys.readouterr().out.strip() == launcher.msg_port_in_use(silent_holder)
    assert all(attempt == ("127.0.0.1", silent_holder) for attempt in _bind_attempts)
    assert quiet_launcher == []


def test_a_wrong_command_line_prints_one_line_and_exits_2(
    paths: WorkshopPaths, quiet_launcher: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert launcher.main(["--port", "9000"], paths, free_port()) == 2
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1 and lines[0].startswith("Unknown option --port.")


# --- Running, reusing and stopping -----------------------------------------------------------------------------------


def _wait_for(check: Any, seconds: float = 10.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.05)
    return False


def test_the_launcher_serves_reuses_and_stops(
    paths: WorkshopPaths, quiet_launcher: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    port = free_port()
    results: list[int] = []
    state: dict[str, Any] = {"token": ""}
    thread = threading.Thread(target=lambda: results.append(launcher.main(["--no-browser"], paths, port)), daemon=True)
    thread.start()
    try:
        assert _wait_for(lambda: ws.probe_identity(port, ws.repository_id(paths.root)))
        state.update(json.loads(paths.state.read_text(encoding="utf-8")))
        assert state["port"] == port and state["pid"] > 0 and state["token"] and state["instance"]
        # A second Launcher reuses it: it opens the page and exits with 0, with no second server.
        assert launcher.main([], paths, port) == 0
        assert quiet_launcher == [f"http://127.0.0.1:{port}/"]
        # --stop ends the first one cleanly.
        assert launcher.main(["--stop"], paths, port) == 0
        thread.join(15.0)
        assert results == [0]
        assert launcher.port_is_free(port)
    finally:
        if thread.is_alive():
            ask(port, "POST", "/api/stop", {"Origin": f"http://127.0.0.1:{port}", ws.TOKEN_HEADER: state["token"], "Content-Type": "application/json"}, b"{}")
            thread.join(10.0)
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines == [
        f"ShapeIn3D Workshop is running at http://127.0.0.1:{port}/",
        launcher.MSG_KEEP_OPEN,
        f"ShapeIn3D Workshop is already running at http://127.0.0.1:{port}/. Opening it in your browser.",
        launcher.MSG_STOPPED,
        launcher.MSG_STOPPED,
    ]
    after = json.loads(paths.state.read_text(encoding="utf-8"))
    assert "port" not in after and "token" not in after


def test_the_state_file_keeps_the_theme(paths: WorkshopPaths) -> None:
    paths.state.write_text(json.dumps({"format": 1, "theme": "dark"}), encoding="utf-8")
    launcher.write_server_state(paths.state, port=1234, pid=5, instance="i", token="t")
    assert json.loads(paths.state.read_text(encoding="utf-8")) == {
        "format": 1,
        "instance": "i",
        "pid": 5,
        "port": 1234,
        "theme": "dark",
        "token": "t",
    }
    launcher.clear_server_state(paths.state, "other")
    assert json.loads(paths.state.read_text(encoding="utf-8"))["port"] == 1234
    launcher.clear_server_state(paths.state, "i")
    assert json.loads(paths.state.read_text(encoding="utf-8")) == {"format": 1, "theme": "dark"}


def test_stop_with_nothing_running_says_so(
    paths: WorkshopPaths, quiet_launcher: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert launcher.main(["--stop"], paths, free_port()) == 0
    assert capsys.readouterr().out.strip() == launcher.MSG_NOT_RUNNING


def test_stop_does_not_touch_a_studio_on_the_port(
    studio_stand_in: int, paths: WorkshopPaths, quiet_launcher: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert launcher.main(["--stop"], paths, studio_stand_in) == 0
    assert capsys.readouterr().out.strip() == launcher.MSG_NOT_RUNNING


# --- An error inside a route -----------------------------------------------------------------------------------------


def test_an_injected_exception_gives_a_plain_500_and_the_server_keeps_answering(
    server: ws.WorkshopServer, paths: WorkshopPaths
) -> None:
    response, data = ask(server.port, "GET", "/api/boom")
    assert response.status == 500 and code_of(data) == "internal"
    message = json.loads(data)["error"]["message"]
    assert message == ws.MSG_INTERNAL and ".venv/_logs/workshop.log" in message
    assert b"secret detail" not in data and b"Traceback" not in data and b"RuntimeError" not in data
    assert ask(server.port, "GET", "/api/identity")[0].status == 200
    assert ask(server.port, "GET", "/api/boom")[0].status == 500
    assert ask(server.port, "GET", "/")[0].status == 200
    # The details are in the log, not in the answer.
    assert _wait_for(lambda: "secret detail 0451" in paths.log_file.read_text(encoding="utf-8"))


def test_the_token_never_reaches_the_log(server: ws.WorkshopServer, paths: WorkshopPaths) -> None:
    ask(server.port, "GET", "/api/boom")
    ask(server.port, "POST", "/api/stop", {**post_headers(server), ws.TOKEN_HEADER: "wrong"}, b"{}")
    assert _wait_for(lambda: paths.log_file.exists() and "boom" in paths.log_file.read_text(encoding="utf-8"))
    assert server.token not in paths.log_file.read_text(encoding="utf-8")
