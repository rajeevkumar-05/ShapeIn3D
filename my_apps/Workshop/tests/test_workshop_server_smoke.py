"""Smoke test of the server and its gate with a stand-in app, and of the WorkshopApp skeleton behind it.

Offline, 127.0.0.1 only, no API key. The full gate tests are task 2.6.
"""

from __future__ import annotations

import http.client
import json
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import workshop_server as ws
from conftest import WORKSHOP_DIR
from workshop_app import WorkshopApp
from workshop_paths import WorkshopPaths


class _App:
    def handle(self, request: ws.ApiRequest) -> ws.ApiResponse:
        if request.segments == ("api", "boom"):
            raise RuntimeError("secret detail")
        return ws.ApiResponse(
            200,
            {
                "body": request.body,
                "pack": request.pack,
                "example": request.example,
                "photo": None if request.raw_body is None else len(request.raw_body),
                "type": request.content_type,
            },
        )


Serve = Callable[[ws.WorkshopApp], ws.WorkshopServer]


@pytest.fixture
def paths(temp_repo: Path) -> WorkshopPaths:
    found = WorkshopPaths.discover(temp_repo)
    (found.assets / "workshop.js").write_text("// js", encoding="utf-8")
    (found.assets / "notes.txt").write_text("not served", encoding="utf-8")
    (found.tools / "TL1_cup").mkdir()
    (found.parts / "PT1_seal").mkdir()
    (found.example_tools / "TL1_drill").mkdir()
    (found.example_parts / "PT1_knob").mkdir()
    return found


@pytest.fixture
def serve(paths: WorkshopPaths) -> Iterator[Serve]:
    started: list[ws.WorkshopServer] = []

    def make(app: ws.WorkshopApp) -> ws.WorkshopServer:
        srv = ws.create_server(app, paths, port=0, page_path=WORKSHOP_DIR / "workshop.html")
        threading.Thread(target=lambda: srv.serve_forever(0.01), daemon=True).start()  # a short poll: a quick shutdown
        started.append(srv)
        return srv

    try:
        yield make
    finally:
        for srv in started:
            srv.shutdown()
            srv.server_close()


@pytest.fixture
def server(serve: Serve) -> ws.WorkshopServer:
    return serve(_App())


def _ask(
    srv: ws.WorkshopServer,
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


def _post_headers(srv: ws.WorkshopServer, content_type: str = "application/json") -> dict[str, str]:
    return {
        "Origin": f"http://127.0.0.1:{srv.port}",
        ws.TOKEN_HEADER: srv.token,
        "Content-Type": content_type,
    }


def _code(data: bytes) -> str:
    return str(json.loads(data)["error"]["code"])


# --- constants --------------------------------------------------------------------------------------------------------


def test_the_address_and_names_are_the_workshops() -> None:
    assert ws.HOST == "127.0.0.1" and ws.PORT == 8750
    assert ws.APP_ID == "shapein3d-workshop"
    assert ws.MAX_BODY_BYTES == 64 * 1024 and ws.MAX_PHOTO_BYTES == 10 * 1024 * 1024


# --- page, headers, static files --------------------------------------------------------------------------------------


def test_page_has_nonce_headers_and_no_cors(server: ws.WorkshopServer) -> None:
    resp, data = _ask(server, "GET", "/")
    text = data.decode()
    csp = resp.getheader("Content-Security-Policy") or ""
    assert resp.status == 200
    assert server.token in text and "{{" not in text
    nonce = csp.split("'nonce-")[1].split("'")[0]
    assert f'nonce="{nonce}"' in text
    assert "cdn.jsdelivr.net/npm/three@0.160.0/" in csp and "frame-ancestors 'none'" in csp
    assert resp.getheader("X-Frame-Options") == "DENY"
    assert resp.getheader("X-Content-Type-Options") == "nosniff"


def test_no_response_carries_a_cross_origin_header(server: ws.WorkshopServer) -> None:
    ok = _post_headers(server)
    answers = [
        _ask(server, "GET", "/"),
        _ask(server, "GET", "/assets/workshop.js"),
        _ask(server, "GET", "/assets/nothing.js"),
        _ask(server, "GET", "/api/anything"),
        _ask(server, "GET", "/", {"Host": "evil.example"}),
        _ask(server, "POST", "/api/x", {**ok, "Origin": "http://evil.example"}, b"{}"),
        _ask(server, "POST", "/api/x", ok, b'{"a": 1}'),
        _ask(server, "OPTIONS", "/api/x", {"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"}),
        _ask(server, "GET", "/api/boom"),
    ]
    for resp, _ in answers:
        assert not [name for name, _v in resp.getheaders() if name.lower().startswith("access-control-")]


def test_only_the_allow_listed_asset_is_served(server: ws.WorkshopServer) -> None:
    resp, data = _ask(server, "GET", "/assets/workshop.js")
    assert resp.status == 200 and data == b"// js" and "javascript" in (resp.getheader("Content-Type") or "")
    for path in ("/assets/notes.txt", "/assets/other.js", "/assets/../workshop_server.py", "/assets/%2e%2e/x", "/Assets/workshop.js"):
        assert _ask(server, "GET", path)[0].status == 404


# --- the gate -----------------------------------------------------------------------------------------------------------


def test_host_path_and_method_refusals(server: ws.WorkshopServer) -> None:
    assert _ask(server, "GET", "/", {"Host": "evil.example"})[0].status == 403
    assert _ask(server, "GET", "/", {"Host": "127.0.0.1:8751"})[0].status == 403
    assert _ask(server, "GET", "/", {"Host": f"localhost:{server.port}"})[0].status == 200
    assert _ask(server, "OPTIONS", "/api/identity")[0].status == 405
    assert _ask(server, "GET", "/api/chat/poll")[0].status == 405
    for path in ("/x", "/api", "/assets", "/api/a/../b", "//x", "/api//x", "/api/a%2fb", "/api/a\\b"):
        assert _ask(server, "GET", path)[0].status == 404


def test_post_needs_origin_token_and_json(server: ws.WorkshopServer) -> None:
    body = b"{}"
    ok = _post_headers(server)
    assert _ask(server, "POST", "/api/x", {k: v for k, v in ok.items() if k != "Origin"}, body)[0].status == 403
    assert _ask(server, "POST", "/api/x", {**ok, "Origin": "http://evil.example"}, body)[0].status == 403
    assert _ask(server, "POST", "/api/x", {k: v for k, v in ok.items() if k != ws.TOKEN_HEADER}, body)[0].status == 403
    assert _ask(server, "POST", "/api/x", {**ok, ws.TOKEN_HEADER: "wrong"}, body)[0].status == 403
    assert _ask(server, "POST", "/api/x", {**ok, "Content-Type": "text/plain"}, body)[0].status == 415
    assert _ask(server, "POST", "/api/x", ok, b"[1]")[0].status == 400
    resp, data = _ask(server, "POST", "/api/x", ok, b'{"a": 1}')
    assert resp.status == 200 and json.loads(data)["body"] == {"a": 1}
    assert resp.getheader("Cache-Control") == "no-store"


def test_json_body_limit_is_64_kb(server: ws.WorkshopServer) -> None:
    ok = _post_headers(server)
    filler = "x" * (ws.MAX_BODY_BYTES - len('{"a": ""}'))
    exact = ('{"a": "' + filler + '"}').encode()
    assert len(exact) == ws.MAX_BODY_BYTES
    assert _ask(server, "POST", "/api/x", ok, exact)[0].status == 200
    resp, data = _ask(server, "POST", "/api/x", ok, exact + b" ")
    assert resp.status == 413 and _code(data) == "body_too_large"


def test_photo_upload_is_the_only_body_up_to_10_mb(server: ws.WorkshopServer) -> None:
    url = "/api/shelf/PT1_seal/photo"
    photo = b"\xff\xd8\xff" + b"0" * 200_000
    resp, data = _ask(server, "POST", url, _post_headers(server, "image/jpeg"), photo)
    assert resp.status == 200
    assert json.loads(data)["photo"] == len(photo) and json.loads(data)["type"] == "image/jpeg"
    # Another type, JSON on the photo route, and a photo type on another route are refused.
    resp, data = _ask(server, "POST", url, _post_headers(server, "image/gif"), photo)
    assert resp.status == 415 and _code(data) == "not_a_photo"
    assert _ask(server, "POST", url, _post_headers(server), b"{}")[0].status == 415
    assert _ask(server, "POST", "/api/x", _post_headers(server, "image/png"), b"x")[0].status == 415
    # Over 10,485,760 bytes: refused from the header, before the body is read.
    resp, data = _ask(
        server,
        "POST",
        url,
        {**_post_headers(server, "image/png"), "Content-Length": str(ws.MAX_PHOTO_BYTES + 1)},
        b"x",
    )
    assert resp.status == 413 and _code(data) == "not_a_photo"
    # The photo route still needs the Origin and the token.
    bad = {**_post_headers(server, "image/png"), ws.TOKEN_HEADER: "wrong"}
    assert _ask(server, "POST", url, bad, photo)[0].status == 403


def test_a_photo_of_exactly_10_mb_is_read_whole(server: ws.WorkshopServer) -> None:
    photo = b"\x89PNG\r\n\x1a\n" + b"0" * (ws.MAX_PHOTO_BYTES - 8)
    resp, data = _ask(server, "POST", "/api/shelf/PT1_seal/photo", _post_headers(server, "image/png"), photo)
    assert resp.status == 200 and json.loads(data)["photo"] == ws.MAX_PHOTO_BYTES


# --- Packs and Example_Packs ------------------------------------------------------------------------------------------


def test_pack_gate_and_plain_500(server: ws.WorkshopServer) -> None:
    resp, data = _ask(server, "GET", "/api/packs/TL1_cup")
    assert resp.status == 200 and json.loads(data)["pack"] == "TL1_cup"
    assert _ask(server, "GET", "/api/shelf/PT1_seal")[0].status == 200
    for path in ("/api/packs/TL2_none", "/api/packs/OB1_cup", "/api/packs/PT1_cup", "/api/shelf/TL1_cup"):
        resp, data = _ask(server, "GET", path)
        assert resp.status == 404 and _code(data) == "no_such_pack"
    resp, data = _ask(server, "GET", "/api/boom")
    assert resp.status == 500 and _code(data) == "internal"
    assert b"secret detail" not in data and b"Traceback" not in data
    assert b".venv/_logs/workshop.log" in data
    assert _ask(server, "GET", "/api/packs/TL1_cup")[0].status == 200  # still answering


def test_a_change_or_download_naming_an_example_pack_is_refused(server: ws.WorkshopServer) -> None:
    ok = _post_headers(server)
    for method, path in (
        ("POST", "/api/packs/TL1_drill/approve"),
        ("POST", "/api/packs/TL1_drill/open-in-slicer"),
        ("GET", "/api/packs/TL1_drill/part.stl"),
        ("POST", "/api/shelf/PT1_knob/take"),
    ):
        resp, data = _ask(server, method, path, ok if method == "POST" else None, b"{}" if method == "POST" else None)
        assert resp.status == 409 and _code(data) == "example_read_only", (method, path)
        assert "Make my own copy" in json.loads(data)["error"]["message"]
    # A read of the same name as a Pack is only "no such pack": the example view lives under /api/examples/.
    assert _ask(server, "GET", "/api/packs/TL1_drill")[0].status == 404


def test_example_names_resolve_only_to_examples(server: ws.WorkshopServer) -> None:
    resp, data = _ask(server, "GET", "/api/examples/TL1_drill")
    assert resp.status == 200 and json.loads(data)["example"] == "TL1_drill"
    assert _ask(server, "GET", "/api/examples/PT1_knob/meshes/" + "0" * 64)[0].status == 200
    for path in ("/api/examples/TL1_cup", "/api/examples/PT1_seal", "/api/examples/OB1_x"):
        resp, data = _ask(server, "GET", path)
        assert resp.status == 404 and _code(data) == "no_such_example"


# --- the exclusive bind -------------------------------------------------------------------------------------------------


def test_the_server_listens_on_loopback_only(server: ws.WorkshopServer) -> None:
    assert server.server_address[0] == "127.0.0.1"


def test_a_second_bind_of_the_same_port_is_refused_and_no_other_port_is_tried(
    server: ws.WorkshopServer, paths: WorkshopPaths
) -> None:
    probed: list[int] = []

    def probe(port: int, repository: str) -> bool:
        probed.append(port)
        return False

    with pytest.raises(ws.PortInUse) as caught:
        ws.create_server(_App(), paths, port=server.port, probe=probe)
    assert caught.value.exit_code == 4
    assert probed == [server.port]


def test_a_port_held_by_this_workshop_is_reported_as_already_running(
    server: ws.WorkshopServer, paths: WorkshopPaths
) -> None:
    with pytest.raises(ws.WorkshopAlreadyRunning) as caught:
        ws.create_server(_App(), paths, port=server.port, probe=lambda port, repository: True)
    assert caught.value.exit_code == 0


# --- the real WorkshopApp ---------------------------------------------------------------------------------------------


def test_identity_names_the_workshop(serve: Serve, paths: WorkshopPaths) -> None:
    srv = serve(WorkshopApp(paths))
    resp, data = _ask(srv, "GET", "/api/identity")
    answer = json.loads(data)
    assert resp.status == 200
    assert answer["app"] == "shapein3d-workshop"
    assert answer["repository"] == ws.repository_id(paths.root)
    assert answer["instance"] == srv.instance and answer["port"] == srv.port and isinstance(answer["pid"], int)
    assert ws.probe_identity(srv.port, ws.repository_id(paths.root)) is True
    assert ws.probe_identity(srv.port, "0" * 16) is False


def test_the_app_answers_unknown_routes_and_wrong_methods_plainly(serve: Serve, paths: WorkshopPaths) -> None:
    srv = serve(WorkshopApp(paths))
    resp, data = _ask(srv, "GET", "/api/nothing")
    assert resp.status == 404 and _code(data) == "no_such_page"
    resp, data = _ask(srv, "POST", "/api/identity", _post_headers(srv), b"{}")
    assert resp.status == 405 and _code(data) == "method_not_allowed"


def test_every_change_under_examples_is_refused_except_copy(serve: Serve, paths: WorkshopPaths) -> None:
    srv = serve(WorkshopApp(paths))
    ok = _post_headers(srv)
    for path in ("/api/examples/TL1_drill/approve", "/api/examples/TL1_drill/reprint", "/api/examples/PT1_knob/photo"):
        resp, data = _ask(srv, "POST", path, ok, b"{}")
        assert resp.status == 409 and _code(data) == "example_read_only"
    assert _ask(srv, "POST", "/api/examples", ok, b"{}")[0].status == 409
    # The copy route is the one change an example allows. This example folder has no files, so its copy is refused
    # because it does not build, and not as "read only".
    resp, data = _ask(srv, "POST", "/api/examples/TL1_drill/copy", ok, b"{}")
    assert resp.status == 409 and _code(data) == "no_longer_builds"


def test_hook_routes_and_stop_steps(paths: WorkshopPaths) -> None:
    app = WorkshopApp(paths)
    order: list[str] = []
    app.add_start_step(lambda: order.append("start"))
    app.add_stop_step(lambda: order.append("chat"))
    app.add_stop_step(lambda: 1 / 0)
    app.add_stop_step(lambda: order.append("last"))
    app.start()
    app.close()
    app.close()
    assert order == ["start", "chat", "last"]
    assert app.closing is True


def test_closing_the_server_closes_the_app_once(serve: Serve, paths: WorkshopPaths) -> None:
    app = WorkshopApp(paths)
    calls: list[str] = []
    app.add_stop_step(lambda: calls.append("stopped"))
    srv = serve(app)
    srv.shutdown()
    srv.server_close()
    srv.server_close()
    assert calls == ["stopped"]
