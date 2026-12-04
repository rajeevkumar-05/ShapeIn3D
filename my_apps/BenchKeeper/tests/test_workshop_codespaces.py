"""GitHub Codespaces: the one extra Host and Origin, only when the three variables are set. Offline, 127.0.0.1 only."""

from __future__ import annotations

import http.client
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
import workshop_launcher
import workshop_server as ws
from conftest import WORKSHOP_DIR
from workshop_paths import WorkshopPaths

NAME = "shiny-space-waddle-7v6qjxv9w4"
DOMAIN = "app.github.dev"


class _App:
    def handle(self, request: ws.ApiRequest) -> ws.ApiResponse:
        if request.segments == ("api", "download"):
            return ws.ApiResponse(
                200,
                b"solid x\nendsolid x\n",
                "model/stl",
                {"Content-Disposition": 'attachment; filename="PT1_seal.stl"'},
            )
        return ws.ApiResponse(200, {"ok": True})


@pytest.fixture
def server(temp_repo: Path) -> Iterator[ws.WorkshopServer]:
    paths = WorkshopPaths.discover(temp_repo)
    srv = ws.create_server(_App(), paths, port=0, page_path=WORKSHOP_DIR / "workshop.html")
    threading.Thread(target=lambda: srv.serve_forever(0.01), daemon=True).start()
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()


def _in_codespace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODESPACES", "true")
    monkeypatch.setenv("CODESPACE_NAME", NAME)
    monkeypatch.setenv("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", DOMAIN)


def _ask(
    srv: ws.WorkshopServer,
    method: str,
    path: str,
    host: str,
    origin: str | None = None,
    token: str | None = None,
) -> tuple[http.client.HTTPResponse, str]:
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    headers = {"Host": host}
    body = None
    if method == "POST":
        body = b"{}"
        headers.update({ws.TOKEN_HEADER: token or srv.token, "Content-Type": "application/json"})
        if origin is not None:
            headers["Origin"] = origin
    conn.request(method, path, body=body, headers=headers)
    resp = conn.getresponse()
    data = resp.read().decode("utf-8", "replace")
    conn.close()
    return resp, data


def test_codespaces_host_needs_all_three_variables() -> None:
    full = {"CODESPACES": "true", "CODESPACE_NAME": NAME, "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": DOMAIN}
    assert ws.codespaces_host(8750, full) == f"{NAME}-8750.{DOMAIN}"
    for missing in full:
        assert ws.codespaces_host(8750, {k: v for k, v in full.items() if k != missing}) is None
    assert ws.codespaces_host(8750, {**full, "CODESPACES": "1"}) is None
    assert ws.codespaces_host(8750, {**full, "CODESPACE_NAME": "a/b"}) is None
    assert ws.codespaces_host(8750, {**full, "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "*.dev"}) is None


def test_in_a_codespace_its_host_and_https_origin_are_accepted(
    server: ws.WorkshopServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    _in_codespace(monkeypatch)
    host = f"{NAME}-{server.port}.{DOMAIN}"
    local = f"127.0.0.1:{server.port}"
    assert _ask(server, "GET", "/api/anything", host)[0].status == 200
    assert _ask(server, "POST", "/api/x", host, f"https://{host}")[0].status == 200
    # The local addresses still work as before.
    assert _ask(server, "GET", "/api/anything", local)[0].status == 200
    assert _ask(server, "POST", "/api/x", local, f"http://{local}")[0].status == 200


def test_in_a_codespace_everything_else_is_refused(
    server: ws.WorkshopServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    _in_codespace(monkeypatch)
    port = server.port
    host = f"{NAME}-{port}.{DOMAIN}"
    for wrong in (
        f"other-space-{port}.{DOMAIN}",
        f"{NAME}-{port + 1}.{DOMAIN}",
        f"{NAME}-{port}.evil.example",
        f"x.{host}",
        f"{host}:443",
        "evil.example",
    ):
        assert _ask(server, "GET", "/api/anything", wrong)[0].status == 403, wrong
    for origin in (
        f"http://{host}",
        f"https://other-space-{port}.{DOMAIN}",
        f"https://{NAME}-{port + 1}.{DOMAIN}",
        "https://evil.example",
        None,
    ):
        assert _ask(server, "POST", "/api/x", host, origin)[0].status == 403, origin
    # The token check stays.
    assert _ask(server, "POST", "/api/x", host, f"https://{host}", token="wrong")[0].status == 403


def test_outside_a_codespace_its_host_is_refused(server: ws.WorkshopServer) -> None:
    host = f"{NAME}-{server.port}.{DOMAIN}"
    resp, text = _ask(server, "GET", "/", host)
    assert resp.status == 403
    assert f"Open http://127.0.0.1:{server.port}/ instead." in text
    local = f"127.0.0.1:{server.port}"
    assert _ask(server, "POST", "/api/x", local, f"https://{host}")[0].status == 403
    assert workshop_launcher.address(8750) == "http://127.0.0.1:8750/"


def test_in_a_codespace_the_links_use_its_address(
    server: ws.WorkshopServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    _in_codespace(monkeypatch)
    text = _ask(server, "GET", "/", "evil.example")[1]
    assert f"Open https://{NAME}-{server.port}.{DOMAIN}/ instead." in text
    assert workshop_launcher.address(8750) == f"https://{NAME}-8750.{DOMAIN}/"
    assert workshop_launcher.msg_running(8750) == f"BenchKeeper is running at https://{NAME}-8750.{DOMAIN}/"


def test_download_works_through_the_codespaces_address(
    server: ws.WorkshopServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    _in_codespace(monkeypatch)
    resp = _ask(server, "GET", "/api/download", f"{NAME}-{server.port}.{DOMAIN}")[0]
    assert resp.status == 200
    assert resp.getheader("Content-Disposition") == 'attachment; filename="PT1_seal.stl"'


def test_the_page_builds_no_absolute_local_url() -> None:
    for file in [WORKSHOP_DIR / "workshop.html", *sorted((WORKSHOP_DIR / "Assets").glob("*.js"))]:
        text = file.read_text(encoding="utf-8")
        assert "http://127.0.0.1" not in text and "http://localhost" not in text, file.name
