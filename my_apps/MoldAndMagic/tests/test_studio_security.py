"""Security properties of Mold & Magic's path rules."""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from studio_harness import PASSES_TEXT, FAILS_TEXT, Env, running, write_pack
from studio_paths import StudioPaths, is_pack_name, pack_dir, split_target

NAME_RE = re.compile(r"^OB[1-9][0-9]*_[a-z0-9_]+$")

valid_names = st.builds(
    lambda n, s: f"OB{n}_{s}",
    st.integers(min_value=1, max_value=99999),
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_", min_size=1, max_size=30),
)
tricky_names = st.one_of(
    st.text(max_size=40),
    st.sampled_from(["..", ".", "", "OB0_x", "OB1_", "OB1", "ob1_x", "OB1_X", "OB1_a b", "OB01_x"]),
    valid_names.map(lambda n: "../" + n),
    valid_names.map(lambda n: n + "/"),
    valid_names.map(lambda n: "/" + n),
    valid_names.map(lambda n: n + "\\x"),
    valid_names.map(lambda n: n + "%2e"),
    valid_names.map(lambda n: "C:" + n),
    valid_names.map(lambda n: n + "\n"),
    valid_names.map(lambda n: n + "\u00e9"),
)


def _make_link(link: Path, target: Path) -> bool:
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if sys.platform == "win32":
        try:
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
            return True
        except OSError:
            return False
    return False


@pytest.fixture
def layout(tmp_path: Path) -> StudioPaths:
    root = tmp_path / "repo"
    (root / "packs" / "OB1_real").mkdir(parents=True)
    (root / "packs" / "OB2_other").mkdir()
    (root / "outside" / "OB9_out").mkdir(parents=True)
    (root / "packs" / "notapack").mkdir()
    return StudioPaths.discover(root)


def _expected(name: str, layout: StudioPaths) -> bool:
    return NAME_RE.fullmatch(name) is not None and len(name) <= 255 and (layout.packs / name).is_dir()


@given(name=st.one_of(valid_names, tricky_names))
def test_property_1_pack_name_resolves_only_inside_packs(name: str) -> None:
    """**Property 1: A pack name resolves only inside packs/**

    **Validates: Requirements 2.4, 2.6**
    """
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        for existing in ("OB1_real", "OB2_other"):
            (root / "packs" / existing).mkdir(parents=True, exist_ok=True)
        layout = StudioPaths.discover(root)
        # Make the generated name exist when it is valid, so acceptance is exercised too.
        if is_pack_name(name):
            (layout.packs / name).mkdir(exist_ok=True)
        result = pack_dir(layout, name)
        real_packs = Path(os.path.realpath(layout.packs))
        if result is None:
            assert not (NAME_RE.fullmatch(name) and len(name) <= 255) or not (layout.packs / name).is_dir()
        else:
            assert NAME_RE.fullmatch(name) and len(name) <= 255
            assert result.parent == real_packs
            assert result.name == name


@given(name=tricky_names)
def test_property_1_invalid_names_refused(name: str) -> None:
    """**Property 1: A pack name resolves only inside packs/**

    **Validates: Requirements 2.4, 2.6**
    """
    if NAME_RE.fullmatch(name) and len(name) <= 255:
        return
    assert not is_pack_name(name)
    assert pack_dir(StudioPaths.discover(Path(os.devnull).parent / "nowhere"), name) is None


def test_property_1_length_limit(layout: StudioPaths) -> None:
    """**Validates: Requirements 2.4, 2.6**"""
    ok = "OB3_" + "a" * (255 - 4)
    too_long = ok + "a"
    assert is_pack_name(ok) and not is_pack_name(too_long)


def test_property_1_examples(layout: StudioPaths) -> None:
    """**Validates: Requirements 2.4, 2.6**"""
    assert pack_dir(layout, "OB1_real") == Path(os.path.realpath(layout.packs / "OB1_real"))
    assert pack_dir(layout, "OB3_missing") is None
    for bad in ("../OB9_out", "..", "OB1_real/", "OB1_real\\x", "OB1_real%2e", "C:OB1_real", "OB9_out", "notapack"):
        assert pack_dir(layout, bad) is None


def test_property_1_links_pointing_out_and_in(layout: StudioPaths) -> None:
    """**Validates: Requirements 2.4, 2.6**"""
    out_link = layout.packs / "OB5_escape"
    in_link = layout.packs / "OB6_alias"
    if not _make_link(out_link, layout.root / "outside" / "OB9_out"):
        pytest.skip("cannot create links on this machine")
    assert _make_link(in_link, layout.packs / "OB1_real")
    # A link that leads outside packs/ is refused; a link to another name inside packs/ is refused, since the
    # resolved name differs from the segment.
    assert pack_dir(layout, "OB5_escape") is None
    assert pack_dir(layout, "OB6_alias") is None
    # A link whose target has the same name but lives outside packs/ is refused too.
    same = layout.packs / "OB9_out"
    assert _make_link(same, layout.root / "outside" / "OB9_out")
    assert pack_dir(layout, "OB9_out") is None
    # The real packs/ itself reached through a link is accepted.
    alias_root = layout.root / "packs_alias"
    assert _make_link(alias_root, layout.packs)
    via = StudioPaths.discover(layout.root, packs=alias_root)
    assert pack_dir(via, "OB1_real") == Path(os.path.realpath(layout.packs / "OB1_real"))


@given(
    segments=st.lists(
        st.text(alphabet="abcXYZ019_-.", min_size=1, max_size=8).filter(lambda s: s not in (".", "..")),
        min_size=0,
        max_size=4,
    )
)
def test_split_target_accepts_clean_paths(segments: list[str]) -> None:
    """**Validates: Requirements 2.4, 2.6**"""
    target = "/" + "/".join(segments)
    assert split_target(target) == tuple(segments)


@given(
    bad=st.sampled_from(["..", ".", "%2e", "a\\b", "a%b", "a\x00b", "a\nb", "a b", "a?b", "\u00e9", ""]),
    prefix=st.sampled_from(["/", "/api/", "/assets/"]),
)
def test_split_target_refuses_bad_segments(bad: str, prefix: str) -> None:
    """**Validates: Requirements 2.4, 2.6**"""
    target = prefix + bad
    if target == "/":
        assert split_target(target) == ()
        return
    assert split_target(target) is None


def test_split_target_refuses_forms() -> None:
    """**Validates: Requirements 2.4, 2.6**"""
    for target in ("http://x/a", "//host/a", "api/x", "/a//b", "/a/../b", "/a/./b", "/a/", "*", "", "/a\\b"):
        assert split_target(target) is None
    assert split_target("/") == ()
    assert split_target("/api/overview") == ("api", "overview")


def test_discover_defaults_and_overrides(tmp_path: Path) -> None:
    """**Validates: Requirements 2.8, 21.10**"""
    default = StudioPaths.discover()
    assert (default.root / "my_apps" / "MoldAndMagic" / "studio_paths.py").is_file()
    assert default.logs == default.venv / "_logs"
    custom = StudioPaths.discover(tmp_path, packs=tmp_path / "p")
    assert custom.packs == tmp_path / "p" and custom.catalogue == tmp_path / "catalogue"
    with pytest.raises(TypeError):
        StudioPaths.discover(tmp_path, bogus=tmp_path)


# --- Properties 2 and 4: a real server on port 0 ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def served(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Env]:
    root = tmp_path_factory.mktemp("security") / "repo"
    write_pack(root, "OB1_cup", report=PASSES_TEXT, stl="part.stl")
    write_pack(root, "OB3_bad", report=FAILS_TEXT, stl="part_NOT_OK.stl")

    with running(root) as env:

        def boom(request: object) -> object:
            raise RuntimeError("secret detail")

        env.app.add_routes("boom", boom)  # type: ignore[arg-type]
        yield env


_PIECES = [
    "..", ".", "%2e%2e", "%2E", "%", "a\\b", "\\", "", "//", "assets", "api", "packs", "studio.js", "other.js",
    "OB1_cup", "OB3_bad", "part.stl", "part_NOT_OK.stl", "identity", "overview", "x\x00y", "x\x01", "x\x1f", "x\x7f",
    "ab c", "\u00e9", "chat", "poll", "STUDIO.JS", "studio.js/",
]
_targets = st.one_of(
    st.lists(st.sampled_from(_PIECES), min_size=0, max_size=5).map(lambda parts: "/" + "/".join(parts)),
    st.lists(
        st.text(alphabet="abcXYZ019_-.", min_size=1, max_size=8), min_size=0, max_size=4
    ).map(lambda parts: "/" + "/".join(parts)),
    st.sampled_from(["*", "http://x/a", "//host/a", "api/x", "assets/studio.js", "/assets/studio.js?x=%", "/?a=b"]),
)


def _is_bad(path: str) -> bool:
    """An independent statement of the refusal rules for the path part of a target."""
    if not path.startswith("/") or path.startswith("//") or "//" in path or "%" in path or "\\" in path:
        return True
    if any(ord(c) < 32 or ord(c) == 127 or ord(c) > 126 or c == " " for c in path):
        return True
    return any(segment in (".", "..") for segment in path.split("/")[1:])


@given(target=_targets)
def test_property_2_only_allow_listed_paths_are_served(served: Env, target: str) -> None:
    """**Property 2: Only allow-listed paths are served**

    **Validates: Requirements 2.5, 2.6, 9.5**
    """
    status, body = served.raw_get(target)
    path = target.partition("?")[0]
    if status == 200:
        assert not _is_bad(path), (target, status)
        assert path == "/" or path == "/assets/studio.js" or path.startswith("/api/")
    if _is_bad(path):
        assert status != 200
        assert b"// js" not in body and b"solid" not in body and b"<script" not in body
    if path.startswith("/assets/") and path != "/assets/studio.js":
        assert status != 200
    assert b"part_NOT_OK" not in body or status != 200


def test_property_2_part_stl_is_served_only_while_the_gate_holds(served: Env) -> None:
    """**Validates: Requirements 9.5**"""
    status, body, headers = served.ask("GET", "/api/packs/OB1_cup/part.stl")
    assert status == 200 and body.startswith(b"solid") and "OB1_cup.stl" in headers["content-disposition"]
    for target in (
        "/api/packs/OB3_bad/part.stl",
        "/api/packs/OB3_bad/part_NOT_OK.stl",
        "/api/packs/OB1_cup/part_NOT_OK.stl",
        "/api/packs/OB9_none/part.stl",
        "/packs/OB1_cup/part.stl",
        "/api/packs/OB1_cup/../OB3_bad/part.stl",
    ):
        assert served.raw_get(target)[0] != 200, target


_ROUTES = [
    "/", "/assets/studio.js", "/assets/nope.js", "/api/identity", "/api/overview?view=list", "/api/packs/OB1_cup",
    "/api/packs/OB1_cup/part.stl", "/api/packs/OB3_bad/part.stl", "/api/packs/OB9_none", "/api/printers",
    "/api/chat/poll", "/api/boom/x", "/nothing", "/../x", "/api/packs/OB1_cup/check", "/api/settings",
]
_METHODS = ["GET", "POST", "PUT", "DELETE", "OPTIONS", "HEAD", "PATCH"]


@given(
    route=st.sampled_from(_ROUTES),
    method=st.sampled_from(_METHODS),
    mode=st.sampled_from(["valid", "bad_host", "bad_token", "bad_origin"]),
)
def test_property_4_every_response_has_the_safe_headers(served: Env, route: str, method: str, mode: str) -> None:
    """**Property 4: Every response carries the safe headers and no CORS header**

    **Validates: Requirements 2.3**
    """
    headers = {
        "valid": {},
        "bad_host": {"Host": "evil.example"},
        "bad_token": {"X-Studio-Token": "wrong"},
        "bad_origin": {"Origin": "http://evil.example"},
    }[mode]
    status, _, got = served.ask(method, route, {}, headers)
    assert "content-security-policy" in got and "script-src" in got["content-security-policy"]
    assert got.get("x-frame-options") == "DENY"
    assert got.get("x-content-type-options") == "nosniff"
    assert not [name for name in got if name.startswith("access-control-")]
    assert status in (200, 202, 400, 403, 404, 405, 409, 411, 413, 415, 500)


# --- Property 3 and the chat routes ----------------------------------------------------------------------------------

MARKER = "MARKCHATTEXT"
CHAT_ROUTES = ("/api/chat/poll", "/api/chat/send", "/api/chat/stop", "/api/chat/new")
CHANGE_ROUTES = (
    "/api/packs/OB1_cup/check",
    "/api/packs/OB1_cup/approve",
    "/api/packs/OB1_cup/open-in-slicer",
    "/api/settings",
    "/api/printer",
    "/api/stop",
)


class ChatServed:
    """A real server with a Chat_Bridge on a fake Chat_Process that has already answered one message."""

    def __init__(self, env: Env, proc: Any, checker: Any) -> None:
        self.env, self.proc, self.checker = env, proc, checker


@pytest.fixture(scope="module")
def chat_served(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ChatServed]:
    from chat_harness import answer_prompt, chunk_update, fast_deadlines, found_cli, turn_responder
    from conftest import FakeProcess
    from studio_app import attach_chat

    def on_prompt(message: dict[str, Any], proc: Any) -> None:
        if message["method"] == "session/prompt":
            proc.send(chunk_update(MARKER))
            answer_prompt(proc, message)

    root = tmp_path_factory.mktemp("chat_security") / "repo"
    write_pack(root, "OB1_cup", report=PASSES_TEXT, stl="part.stl")
    proc = FakeProcess(turn_responder(on_prompt))
    with running(root) as env:
        bridge = attach_chat(env.app, start_process=proc.start_function(), find_cli=found_cli, deadlines=fast_deadlines())
        bridge.start()
        assert bridge.wait_for(lambda s: s.available, 10)
        assert bridge.send("message", None, MARKER).ok
        assert bridge.wait_for(lambda s: s.phase == "ready" and bool(bridge.transcript()[-1].text), 10)
        yield ChatServed(env, proc, env.app.checker)
    proc.exit(0)


def _body_for(route: str) -> dict[str, Any]:
    if route.endswith("/poll"):
        return {"conversation": None, "after": None}
    if route.endswith("/send"):
        return {"kind": "message", "text": ""}  # refused as empty when it passes the gate: nothing is sent to Kiro
    if route.endswith("/approve"):
        return {"sha256": "0" * 64}
    return {}


def _text_of(parsed: Any) -> str:
    return parsed.decode("utf-8", "replace") if isinstance(parsed, (bytes, bytearray)) else json.dumps(parsed)


@given(
    route=st.sampled_from(CHAT_ROUTES + CHANGE_ROUTES),
    method=st.sampled_from(_METHODS),
    host=st.sampled_from(["good", "evil.example", "127.0.0.1:1", "localhost:1", ""]),
    origin=st.sampled_from(["good", "alias", "http://evil.example", "http://127.0.0.1:1", "null", ""]),
    token=st.sampled_from(["good", "wrong", "", "x" * 300]),
)
def test_property_3_a_change_or_chat_request_needs_post_origin_and_token(
    chat_served: ChatServed, route: str, method: str, host: str, origin: str, token: str
) -> None:
    """**Property 3: A change or chat request needs POST, Mold & Magic's Origin and the token**

    **Validates: Requirements 2.1, 2.2, 2.11, 27.12, 31.10**
    """
    env = chat_served.env
    port = env.port
    headers = {
        "Host": f"127.0.0.1:{port}" if host == "good" else host,
        "Origin": f"http://127.0.0.1:{port}" if origin == "good" else f"http://localhost:{port}" if origin == "alias" else origin,
        "X-Studio-Token": env.server.token if token == "good" else token,
    }
    good = (
        method == "POST"
        and host == "good"
        and origin in ("good", "alias")
        and token == "good"
        and route != "/api/stop"
        and route != "/api/chat/new"
    )
    if route in ("/api/stop", "/api/chat/new") and method == "POST" and host == "good" and origin in ("good", "alias") and token == "good":
        return  # these two act when allowed (the server ends, the chat restarts); they are shown in the examples
    written = len(chat_served.proc.received)
    started = len(chat_served.checker.started)
    status, parsed, got = env.ask(method, route, _body_for(route), headers)
    if good:
        assert status not in (403, 405), (method, route, status)
        return
    assert status in (403, 405), (method, route, host, origin, token, status)
    assert MARKER not in _text_of(parsed)
    assert len(chat_served.proc.received) == written, "something was written to the Chat_Process"
    assert len(chat_served.checker.started) == started
    assert not [name for name in got if name.startswith("access-control-")]


# --- Examples of Requirements 22.9 and 31.10 -------------------------------------------------------------------------


def _post(env: Env, path: str, *, headers: dict[str, str | None]) -> tuple[int, bytes]:
    """POST ``path`` with exactly these headers (a None value leaves the header out)."""
    import http.client

    conn = http.client.HTTPConnection("127.0.0.1", env.port, timeout=10)
    conn.putrequest("POST", path, skip_host=True, skip_accept_encoding=True)
    data = json.dumps(_body_for(path)).encode("utf-8")
    full = {"Content-Type": "application/json", "Content-Length": str(len(data)), **headers}
    for key, value in full.items():
        if value is not None:
            conn.putheader(key, value)
    conn.endheaders(data)
    resp = conn.getresponse()
    body = resp.read()
    conn.close()
    return resp.status, body


def _good(env: Env) -> dict[str, str | None]:
    return {
        "Host": f"127.0.0.1:{env.port}",
        "Origin": f"http://127.0.0.1:{env.port}",
        "X-Studio-Token": env.server.token,
    }


@pytest.mark.parametrize("route", CHAT_ROUTES + CHANGE_ROUTES)
def test_each_chat_and_change_route_is_refused_as_the_gate_says(chat_served: ChatServed, route: str) -> None:
    """**Validates: Requirements 22.9, 31.10, 2.1, 2.2, 2.11**: wrong Host, wrong or missing Origin, wrong or missing token."""
    env = chat_served.env
    written = len(chat_served.proc.received)
    cases: list[tuple[dict[str, str | None], int]] = [
        ({"Host": "evil.example"}, 403),
        ({"Host": None}, 403),
        ({"Origin": "http://evil.example"}, 403),
        ({"Origin": None}, 403),
        ({"Origin": f"https://127.0.0.1:{env.port}"}, 403),
        ({"X-Studio-Token": "wrong"}, 403),
        ({"X-Studio-Token": None}, 403),
        ({"X-Studio-Token": ""}, 403),
    ]
    for change, expected in cases:
        headers = {**_good(env), **change}
        status, body = _post(env, route, headers=headers)
        assert status == expected, (route, change, status)
        assert MARKER.encode() not in body
    for method in ("GET", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"):
        status, parsed, got = env.ask(method, route, None, {})
        assert status == 405, (method, route, status)
        assert "access-control-allow-origin" not in got
        assert MARKER not in _text_of(parsed)
    assert len(chat_served.proc.received) == written


def test_a_chat_route_with_the_right_headers_answers(chat_served: ChatServed) -> None:
    """**Validates: Requirements 2.11, 31.10**: the same routes answer when the gate passes."""
    env = chat_served.env
    status, body, _ = env.ask("POST", "/api/chat/poll", {"conversation": None, "after": None})
    assert status == 200 and body["snapshot"] is not None and body["state"]["phase"] == "ready"
    assert any(m["text"] == MARKER for m in body["snapshot"]["messages"])  # the text is shown to the page that asks
    assert env.ask("POST", "/api/chat/stop", {})[1]["error"]["code"] == "no_turn"
    assert env.ask("POST", "/api/chat/send", {"kind": "message", "text": ""})[1]["error"]["code"] == "empty_message"
    assert env.ask("POST", "/api/chat/poll", {"conversation": 5})[1]["error"]["code"] == "bad_chat_request"
    assert env.ask("POST", "/api/chat/nothing", {})[0] == 404


def test_path_traversal_and_unknown_files_are_not_served(chat_served: ChatServed) -> None:
    """**Validates: Requirements 22.9, 2.5, 2.6**"""
    env = chat_served.env
    for target in (
        "/assets/../studio_app.py", "/assets/..%2fstudio_app.py", "/assets/%2e%2e/x", "/../etc/passwd",
        "/assets/nothere.js", "/assets/studio.py", "/api/chat/../overview", "/api/chat//poll", "/studio_app.py",
        "/packs/OB1_cup/design.json", "/api/packs/OB1_cup/../../x", "/api/packs/..%5cx/check",
    ):
        status, body = env.raw_get(target)
        assert status != 200, target
        assert b"import " not in body and b"solid" not in body, target


def test_the_server_listens_on_127_0_0_1_only(chat_served: ChatServed) -> None:
    """**Validates: Requirements 22.9, 2.1**"""
    from studio_server import HOST

    server = chat_served.env.server
    assert HOST == "127.0.0.1"
    assert server.server_address[0] == "127.0.0.1"
    assert server.socket.getsockname()[0] == "127.0.0.1"  # not 0.0.0.0, so no other computer can connect
