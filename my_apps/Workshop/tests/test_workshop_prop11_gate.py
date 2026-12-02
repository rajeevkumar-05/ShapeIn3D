"""Property 11: A change or chat request needs POST, the Workshop's Host and Origin and the token.

For any method, Host, Origin, token, body size and change or chat route, the route acts only when the Host is
``127.0.0.1:<port>`` or ``localhost:<port>``, the method is POST, the Origin is the Workshop's own address, the token
matches and the body is within its limit (64 KB, or 10 MB for the Photo upload); otherwise it answers 403, 405, 411,
413 or 415 with a plain line and changes nothing; and every response holds the CSP and frame headers and no
``Access-Control-Allow-*`` header.

Validates: Requirements 2.1, 2.2, 18.11, 19.9. The server runs on a free test port, so the real 8750 is never bound.
"""

from __future__ import annotations

import http.client
import threading
from collections.abc import Iterator

import pytest
import workshop_server as ws
from conftest import WORKSHOP_DIR, make_workshop_layout
from hypothesis import given, settings
from hypothesis import strategies as st
from workshop_app import WorkshopApp
from workshop_paths import WorkshopPaths

REFUSALS = {403, 405, 411, 413, 415}
SIZES = (8, 100, 65_535, 65_536)
OVER_SIZES = (65_537, 100_000)  # declared in Content-Length; a small body is sent, as the refusal needs only the header
PHOTO_SIZES = (3, 500, 20_000)
JSON_TYPES = ("application/json", "application/json; charset=utf-8", "text/plain", "application/x-www-form-urlencoded")
PHOTO_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif", "application/json", "text/plain")
METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS")
HEADER_TEXT = st.text(alphabet="abcXYZ019.:/-_ ", max_size=24)


class _Acts:
    """Counts the requests that reached a route that changes something."""

    def __init__(self) -> None:
        self.count = 0
        self.photo_bytes: list[int] = []
        self._lock = threading.Lock()

    def hit(self) -> None:
        with self._lock:
            self.count += 1


class _Recorder:
    """A stand-in app: every request that reaches it is an action."""

    def __init__(self, acts: _Acts) -> None:
        self.acts = acts

    def handle(self, request: ws.ApiRequest) -> ws.ApiResponse:
        if request.method != "POST":
            return ws.ApiResponse.error(405, "method_not_allowed", "This action is not available here.")
        self.acts.hit()
        if request.raw_body is not None:
            self.acts.photo_bytes.append(len(request.raw_body))
        return ws.ApiResponse(200, {"ok": True})


class Rig:
    def __init__(self, server: ws.WorkshopServer, acts: _Acts) -> None:
        self.server = server
        self.acts = acts

    @property
    def port(self) -> int:
        return self.server.port


@pytest.fixture(scope="module")
def rigs(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Rig, Rig]]:
    """(real app: /api/stop and a chat route; stand-in app: the Photo route)."""
    root = tmp_path_factory.mktemp("prop11") / "repo"
    root.mkdir()
    make_workshop_layout(root)
    paths = WorkshopPaths.discover(root)
    (paths.parts / "PT1_seal").mkdir()
    page = WORKSHOP_DIR / "workshop.html"

    real_acts = _Acts()
    app = WorkshopApp(paths)

    def chat(request: ws.ApiRequest) -> ws.ApiResponse:
        real_acts.hit()
        return ws.ApiResponse(200, {"chat": True})

    app.add_routes("chat", chat)
    first = ws.create_server(app, paths, port=0, page_path=page)

    def counted_shutdown() -> None:
        real_acts.hit()

    first.request_shutdown = counted_shutdown  # type: ignore[method-assign]
    photo_acts = _Acts()
    second = ws.create_server(_Recorder(photo_acts), paths, port=0, page_path=page)
    servers = (first, second)
    for server in servers:
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()  # a short poll: a quick shutdown
    try:
        yield Rig(first, real_acts), Rig(second, photo_acts)
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()


def _send(
    rig: Rig,
    method: str,
    path: str,
    headers: dict[str, str],
    body: bytes,
    length: str | None,
) -> http.client.HTTPResponse:
    """One request with exactly these headers; ``length`` is the Content-Length header text, or None to omit it."""
    connection = http.client.HTTPConnection("127.0.0.1", rig.port, timeout=10)
    connection.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    for name, value in headers.items():
        connection.putheader(name, value)
    if length is not None:
        connection.putheader("Content-Length", length)
    connection.endheaders(body if body else None)
    response = connection.getresponse()
    response.read()
    connection.close()
    return response


def _json_body(total: int) -> bytes:
    return b'{"a":"' + b"x" * (total - 8) + b'"}'


def _assert_safe_headers(response: http.client.HTTPResponse) -> None:
    names = [name.lower() for name in response.headers]
    assert not [name for name in names if name.startswith("access-control-")]
    assert "frame-ancestors 'none'" in (response.headers.get("Content-Security-Policy") or "")
    assert response.headers.get("X-Frame-Options") == "DENY"


@st.composite
def _requests(draw: st.DrawFn, port: int, token: str) -> dict[str, object]:
    host = draw(
        st.one_of(
            st.sampled_from([f"127.0.0.1:{port}", f"localhost:{port}", f"LOCALHOST:{port}"]),
            st.sampled_from([f"127.0.0.1:{port + 1}", "127.0.0.1", "localhost", "evil.example", f"evil.example:{port}"]),
            HEADER_TEXT,
        )
    )
    origin = draw(
        st.one_of(
            st.none(),
            st.sampled_from([f"http://127.0.0.1:{port}", f"http://localhost:{port}"]),
            st.sampled_from([f"http://127.0.0.1:{port + 1}", "http://evil.example", "null", f"https://127.0.0.1:{port}"]),
            HEADER_TEXT,
        )
    )
    sent_token = draw(st.one_of(st.none(), st.just(token), st.just(token + "x"), st.just(token[:-1]), HEADER_TEXT))
    return {
        "method": draw(st.sampled_from(METHODS)),
        "host": host,
        "origin": origin,
        "token": sent_token,
        "content_type": draw(st.one_of(st.none(), st.sampled_from(JSON_TYPES))),
        "size": draw(st.sampled_from(SIZES + OVER_SIZES)),
        "length_missing": draw(st.booleans()) and draw(st.booleans()),
        "path": draw(st.sampled_from(("/api/stop", "/api/chat/send", "/api/chat/poll"))),
    }


def _headers(case: dict[str, object]) -> dict[str, str]:
    headers = {"Host": str(case["host"])}
    if case["origin"] is not None:
        headers["Origin"] = str(case["origin"])
    if case["token"] is not None:
        headers[ws.TOKEN_HEADER] = str(case["token"])
    if case["content_type"] is not None:
        headers["Content-Type"] = str(case["content_type"])
    return headers


def test_a_change_or_chat_request_acts_only_when_every_condition_holds(rigs: tuple[Rig, Rig]) -> None:
    rig = rigs[0]
    token = rig.server.token

    @settings(max_examples=100, deadline=None)
    @given(_requests(rig.port, token))
    def check(case: dict[str, object]) -> None:
        size = int(str(case["size"]))
        # A length over the limit is a lied header with no body: the refusal needs only the header, and an unread
        # body would only make the closing connection reset on Windows.
        body = b"" if size > ws.MAX_BODY_BYTES or case["length_missing"] else _json_body(size)
        length = None if case["length_missing"] else str(size)
        valid = (
            case["method"] == "POST"
            and str(case["host"]).lower() in (f"127.0.0.1:{rig.port}", f"localhost:{rig.port}")
            and case["origin"] in (f"http://127.0.0.1:{rig.port}", f"http://localhost:{rig.port}")
            and case["token"] == token
            and str(case["content_type"]).replace(" ", "").lower() in ("application/json", "application/json;charset=utf-8")
            and length is not None
            and size <= ws.MAX_BODY_BYTES
        )
        before = rig.acts.count
        response = _send(rig, str(case["method"]), str(case["path"]), _headers(case), body, length)
        _assert_safe_headers(response)
        acted = rig.acts.count - before
        if valid:
            # A route that exists acts; /api/chat/poll is a chat route, so it is a POST too.
            assert response.status == 200 and acted == 1, case
        else:
            assert acted == 0, case
            assert response.status in REFUSALS, (case, response.status)

    check()


@pytest.mark.parametrize("path", ["/api/chat/poll", "/api/chat/send", "/api/chat/stop", "/api/chat/new"])
@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"])
def test_a_chat_route_answers_only_a_post(rigs: tuple[Rig, Rig], path: str, method: str) -> None:
    rig = rigs[0]
    headers = {
        "Host": f"127.0.0.1:{rig.port}",
        "Origin": f"http://127.0.0.1:{rig.port}",
        ws.TOKEN_HEADER: rig.server.token,
        "Content-Type": "application/json",
    }
    before = rig.acts.count
    response = _send(rig, method, path, headers, b"{}", "2")
    assert response.status == 405
    assert rig.acts.count == before
    _assert_safe_headers(response)


def test_a_get_of_the_stop_route_does_not_stop_the_server(rigs: tuple[Rig, Rig]) -> None:
    rig = rigs[0]
    before = rig.acts.count
    response = _send(rig, "GET", "/api/stop", {"Host": f"127.0.0.1:{rig.port}"}, b"", None)
    assert response.status == 405 and rig.acts.count == before


def test_the_photo_upload_follows_the_same_gate_and_its_own_limit(rigs: tuple[Rig, Rig]) -> None:
    rig = rigs[1]
    token = rig.server.token
    url = "/api/shelf/PT1_seal/photo"

    @settings(max_examples=100, deadline=None)
    @given(
        method=st.sampled_from(METHODS),
        origin_ok=st.booleans(),
        token_ok=st.booleans(),
        host_ok=st.booleans(),
        content_type=st.sampled_from(PHOTO_TYPES),
        size=st.sampled_from(PHOTO_SIZES),
        declared=st.sampled_from((None, ws.MAX_PHOTO_BYTES + 1, 50_000_000)),
    )
    def check(
        method: str, origin_ok: bool, token_ok: bool, host_ok: bool, content_type: str, size: int, declared: int | None
    ) -> None:
        headers = {
            "Host": f"127.0.0.1:{rig.port}" if host_ok else "evil.example",
            "Content-Type": content_type,
        }
        if origin_ok:
            headers["Origin"] = f"http://127.0.0.1:{rig.port}"
        if token_ok:
            headers[ws.TOKEN_HEADER] = token
        # A lied length is refused from the header alone, so no body is sent with it (an unread body would only make
        # the closing connection reset on Windows).
        body = b"\xff\xd8\xff" + b"0" * (size - 3) if declared is None else b""
        # ``declared`` None: the true length. A declared length is a lie that is refused from the header alone.
        length = str(len(body)) if declared is None else str(declared)
        valid = (
            method == "POST"
            and origin_ok
            and token_ok
            and host_ok
            and content_type in ("image/jpeg", "image/png", "image/webp")
            and declared is None
        )
        before = len(rig.acts.photo_bytes)
        response = _send(rig, method, url, headers, body, length)
        _assert_safe_headers(response)
        if valid:
            assert response.status == 200
            assert rig.acts.photo_bytes[before:] == [size]
        else:
            assert len(rig.acts.photo_bytes) == before
            assert response.status in REFUSALS | {400}, (method, headers, declared, response.status)

    check()


def test_the_module_does_not_use_the_real_port() -> None:
    assert ws.PORT == 8750

