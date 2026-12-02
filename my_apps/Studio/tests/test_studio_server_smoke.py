"""Smoke test of the server and its gate with a stand-in app. Offline, 127.0.0.1 only, no API key."""

from __future__ import annotations

import http.client
import json
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from studio_paths import StudioPaths
from studio_server import (
    MAX_BODY_BYTES,
    ApiRequest,
    ApiResponse,
    StudioServer,
    create_server,
)


class _App:
    def handle(self, request: ApiRequest) -> ApiResponse:
        if request.segments == ("api", "identity"):
            return ApiResponse(200, {"ok": True})
        if request.segments == ("api", "boom"):
            raise RuntimeError("secret detail")
        return ApiResponse(200, {"body": request.body, "pack": request.pack})


@pytest.fixture()
def server() -> Iterator[StudioServer]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "packs" / "OB1_cup").mkdir(parents=True)
        (root / "Assets").mkdir()
        (root / "Assets" / "studio.js").write_text("// js", encoding="utf-8")
        paths = StudioPaths.discover(root, assets=root / "Assets")
        srv = create_server(_App(), paths, ports=(0,))
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            yield srv
        finally:
            srv.shutdown()
            srv.server_close()


def _ask(
    srv: StudioServer,
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
) -> tuple[http.client.HTTPResponse, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    head = {"Host": f"127.0.0.1:{srv.port}"}
    head.update(headers or {})
    conn.request(method, path, body=body, headers=head)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp, data


def _post_headers(srv: StudioServer) -> dict[str, str]:
    return {
        "Origin": f"http://127.0.0.1:{srv.port}",
        "X-Studio-Token": srv.token,
        "Content-Type": "application/json",
    }


def test_page_has_nonce_headers_and_no_cors(server: StudioServer) -> None:
    resp, data = _ask(server, "GET", "/")
    text = data.decode()
    csp = resp.getheader("Content-Security-Policy") or ""
    assert resp.status == 200
    assert server.token in text and "{{" not in text
    nonce = csp.split("'nonce-")[1].split("'")[0]
    assert f'nonce="{nonce}"' in text
    assert resp.getheader("X-Frame-Options") == "DENY"
    assert resp.getheader("Access-Control-Allow-Origin") is None


def test_host_path_and_method_refusals(server: StudioServer) -> None:
    assert _ask(server, "GET", "/", {"Host": "evil.example"})[0].status == 403
    assert _ask(server, "GET", "/assets/../x")[0].status == 404
    assert _ask(server, "GET", "/assets/other.js")[0].status == 404
    assert _ask(server, "OPTIONS", "/api/identity")[0].status == 405
    assert _ask(server, "GET", "/api/chat/poll")[0].status == 405
    assert _ask(server, "GET", "/assets/studio.js")[0].status == 200


def test_post_needs_origin_token_and_json(server: StudioServer) -> None:
    body = b"{}"
    ok = _post_headers(server)
    assert _ask(server, "POST", "/api/x", {**ok, "Origin": "http://evil.example"}, body)[0].status == 403
    assert _ask(server, "POST", "/api/x", {**ok, "X-Studio-Token": "wrong"}, body)[0].status == 403
    assert _ask(server, "POST", "/api/x", {**ok, "Content-Type": "text/plain"}, body)[0].status == 415
    assert _ask(server, "POST", "/api/x", ok, b"[1]")[0].status == 400
    resp, data = _ask(server, "POST", "/api/x", ok, b'{"a": 1}')
    assert resp.status == 200 and json.loads(data)["body"] == {"a": 1}
    assert resp.getheader("Cache-Control") == "no-store"


def test_json_body_limit_is_64_kb_and_a_larger_one_gets_413_with_a_plain_message(server: StudioServer) -> None:
    ok = _post_headers(server)
    filler = "x" * (MAX_BODY_BYTES - len('{"a": ""}'))
    exact = ('{"a": "' + filler + '"}').encode()
    assert len(exact) == MAX_BODY_BYTES
    assert _ask(server, "POST", "/api/x", ok, exact)[0].status == 200
    for size in (MAX_BODY_BYTES + 1, 600_000):
        big = ('{"a": "' + "x" * size + '"}').encode()
        resp, data = _ask(server, "POST", "/api/x", ok, big)  # a dropped connection would raise here
        assert resp.status == 413
        error = json.loads(data)["error"]
        assert error["code"] == "body_too_large"
        assert error["message"] == "That is too much text for one request. Make it shorter."


def test_pack_gate_and_plain_500(server: StudioServer) -> None:
    assert _ask(server, "GET", "/api/packs/OB1_cup")[0].status == 200
    resp, data = _ask(server, "GET", "/api/packs/OB2_none")
    assert resp.status == 404 and json.loads(data)["error"]["code"] == "no_such_pack"
    resp, data = _ask(server, "GET", "/api/boom")
    assert resp.status == 500 and b"secret detail" not in data and b"Traceback" not in data
