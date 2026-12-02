"""Wire format of the Chat_Bridge (studio_jsonrpc)."""

from __future__ import annotations

import json
import time
from typing import Any

from chat_harness import fake_bridge, permission_request, wait_until
from hypothesis import given, settings
from hypothesis import strategies as st

import studio_jsonrpc as rpc

_chars = st.characters(min_codepoint=0, max_codepoint=0x10FFFF, exclude_categories=())
_texts = st.one_of(
    st.text(alphabet=_chars, max_size=30),
    st.sampled_from(["a\nb", "a\rb", "\u2028\u2029", "caf\u00e9", "\ud800", "\r\n", ""]),
)
_json_values = st.recursive(
    st.one_of(
        st.none(),
        st.booleans(),
        st.integers(min_value=-(2**53), max_value=2**53),
        st.floats(allow_nan=False, allow_infinity=False),
        _texts,
    ),
    lambda children: st.one_of(
        st.lists(children, max_size=4),
        st.dictionaries(_texts, children, max_size=4),
    ),
    max_leaves=12,
)


@given(params=_json_values, method=_texts, rid=st.integers(min_value=0, max_value=10**6))
def test_wire_format_round_trips_on_one_line(params: object, method: str, rid: int) -> None:
    """**Validates: Requirements 25.3**

    Property 37: encoding gives exactly one line break, at the end, valid UTF-8, and decoding
    gives the original message back.
    """
    message = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}
    data = rpc.encode_message(message)
    assert data.count(b"\n") == 1 and data.endswith(b"\n")
    data.decode("utf-8")
    assert data.isascii()
    assert json.loads(data) == message
    decoded = rpc.decode_line(data)
    assert isinstance(decoded, rpc.Request)
    assert decoded.message == message
    assert decoded.id == rid and decoded.method == method


def test_classification() -> None:
    assert isinstance(rpc.decode_line(b'{"jsonrpc":"2.0","id":1,"result":{}}\r\n'), rpc.Response)
    err = rpc.decode_line(b'{"jsonrpc":"2.0","id":1,"error":{"code":-32000,"message":"x"}}')
    assert isinstance(err, rpc.Response) and err.is_error
    assert isinstance(rpc.decode_line(b'{"jsonrpc":"2.0","id":"a","method":"m"}'), rpc.Request)
    assert isinstance(rpc.decode_line(b'{"jsonrpc":"2.0","method":"m"}'), rpc.Notification)
    assert rpc.decode_line(b"\r\n") is None
    assert rpc.decode_line(b"") is None


def test_unreadable_reasons() -> None:
    def reason(raw: bytes) -> str:
        out = rpc.decode_line(raw)
        assert isinstance(out, rpc.Unreadable)
        return out.reason

    assert reason(b"\xff\xfe") == rpc.NOT_UTF8
    assert reason(b"not json") == rpc.NOT_JSON
    assert reason(b'{"jsonrpc":"2.0","id":1,"result":NaN}') == rpc.NOT_JSON
    assert reason(b'{"jsonrpc":"2.0","id":1,"result":Infinity}') == rpc.NOT_JSON
    assert reason(b'{"jsonrpc":"2.0","id":1,"id":2,"result":1}') == rpc.NOT_JSON
    assert reason(b"[1]") == rpc.NOT_OBJECT
    assert reason(b'{"jsonrpc":"1.0","id":1,"result":1}') == rpc.BAD_VERSION
    assert reason(b'{"jsonrpc":"2.0","id":1,"result":1,"error":{}}') == rpc.BAD_SHAPE
    assert reason(b'{"jsonrpc":"2.0","id":1.5,"method":"m"}') == rpc.BAD_ID
    assert reason(b'{"jsonrpc":"2.0","id":true,"method":"m"}') == rpc.BAD_ID


def test_lenient_fallback_finds_method_and_id() -> None:
    out = rpc.decode_line(b'{"jsonrpc":"2.0","id":7,"method":"session/request_permission","params":{"a":1,"a":2}}')
    assert isinstance(out, rpc.Unreadable)
    assert out.lenient_method == "session/request_permission" and out.lenient_id == 7


def test_encode_refuses_nan() -> None:
    try:
        rpc.encode_message({"id": 1, "method": "m", "params": float("nan")})
    except ValueError:
        return
    raise AssertionError("NaN was encoded")


def test_pending_table() -> None:
    table = rpc.PendingTable()
    a = table.register("initialize", deadline=10.0)
    b = table.register("session/new", deadline=None)
    assert (a, b) == (0, 1)
    assert table.resolve(99) is None and table.resolve("0") is None
    assert [e.id for e in table.expired(10.0)] == [0]
    entry = table.resolve(1)
    assert entry is not None and entry.method == "session/new"
    assert table.resolve(1) is None and len(table) == 0


# --- Property 38 -----------------------------------------------------------------------------------------------------

_METHODS = ["fs/read_text_file", "terminal/create", "session/request_permission", "_kiro/x", "session/update", "weird"]
_line_kinds = st.one_of(
    st.tuples(st.just("request"), st.sampled_from(_METHODS), st.booleans()),
    st.tuples(st.just("bad_permission"), st.just("session/request_permission"), st.booleans()),
    st.tuples(st.just("lenient"), st.sampled_from(_METHODS), st.booleans()),
    st.tuples(st.just("notification"), st.sampled_from(_METHODS), st.booleans()),
    st.tuples(st.just("garbage"), st.sampled_from(["not json", "[1]", "{", "\u00e9", "null"]), st.booleans()),
)


@settings(max_examples=25, deadline=None)
@given(lines=st.lists(_line_kinds, max_size=12))
def test_p38_every_request_gets_exactly_one_answer(lines: list[tuple[str, str, bool]]) -> None:
    """**Validates: Requirements 25.13, 27.6**

    Property 38: a permission request is answered with an outcome, any other request with an error at once, an
    unreadable line that leniently shows a request is answered too, and no line stops the reader.
    """
    expected: dict[Any, str] = {}
    with fake_bridge() as (bridge, proc):
        for index, (kind, method, as_text) in enumerate(lines):
            rid: Any = f"r{index}" if as_text else index
            if kind == "request" and method == "session/request_permission":
                proc.send(permission_request(rid, "fs_write", "packs/OB1_x/a.json"))
                expected[rid] = "outcome"
            elif kind == "request":
                proc.send({"id": rid, "method": method, "params": {}})
                expected[rid] = "error"
            elif kind == "bad_permission":
                proc.send({"id": rid, "method": method, "params": None})
                expected[rid] = "outcome"
            elif kind == "lenient":  # a repeated key makes the line unreadable, but its method and id show
                proc.send(
                    '{"jsonrpc":"2.0","id":'
                    + json.dumps(rid)
                    + ',"method":'
                    + json.dumps(method)
                    + ',"params":{"a":1,"a":2}}'
                )
                expected[rid] = "outcome" if method == "session/request_permission" else "error"
            elif kind == "notification":
                proc.send({"method": method, "params": {}})
            else:
                proc.send(method)
        proc.send({"id": "last", "method": "terminal/kill", "params": {}})  # the reader must still be running
        expected["last"] = "error"
        assert wait_until(lambda: len([m for m in proc.received if "method" not in m]) >= len(expected), 8)
        time.sleep(0.05)
        answers = [m for m in proc.received if "method" not in m]
        assert len(answers) == len(expected)  # no id is answered twice, nothing else is written
        by_id = {m["id"]: m for m in answers}
        assert set(by_id) == set(expected)
        for rid, kind in expected.items():
            if kind == "outcome":
                assert "outcome" in by_id[rid]["result"]
            else:
                assert by_id[rid]["error"]["code"] in (-32601, -32600)
        assert bridge.state().available
