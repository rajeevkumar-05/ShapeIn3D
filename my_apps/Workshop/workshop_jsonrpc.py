"""Newline-delimited JSON-RPC 2.0 for the Chat_Bridge: pure, standard library only.

Encoding gives one ASCII line per message. Decoding is strict (UTF-8, JSON without
NaN, Infinity or repeated keys) and classifies a line as a response, a request, a
notification or unreadable. Unreadable lines carry a reason code, never their content.

The ``initialize`` request names this client ``shapein3d-workshop`` (``CLIENT_NAME``).
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

JSONRPC_VERSION = "2.0"
MAX_LINE_BYTES = 8 * 1024 * 1024
#: ``clientInfo.name`` of the ``initialize`` request.
CLIENT_NAME = "shapein3d-workshop"

# Reason codes for unreadable lines.
NOT_UTF8 = "not_utf8"
NOT_JSON = "not_json"
NOT_OBJECT = "not_object"
BAD_VERSION = "bad_version"
BAD_SHAPE = "bad_shape"
BAD_ID = "bad_id"
LINE_TOO_LONG = "line_too_long"

# A JSON-RPC id the Workshop accepts from the Chat_Process: a string or an integer.
RpcId = str | int


class _StrictJsonError(ValueError):
    pass


def encode_message(message: dict[str, Any]) -> bytes:
    """One message as one ASCII line ending in a single newline.

    `jsonrpc` is set to "2.0" when missing. Raises ValueError or TypeError for values
    JSON cannot carry (NaN, Infinity, objects that are not JSON values).
    """
    body = dict(message)
    body.setdefault("jsonrpc", JSONRPC_VERSION)
    text = json.dumps(body, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    return text.encode("ascii") + b"\n"


def request_message(request_id: RpcId, method: str, params: Any = None) -> dict[str, Any]:
    msg: dict[str, Any] = {"jsonrpc": JSONRPC_VERSION, "id": request_id, "method": method}
    if params is not None:
        msg["params"] = params
    return msg


def notification_message(method: str, params: Any = None) -> dict[str, Any]:
    msg: dict[str, Any] = {"jsonrpc": JSONRPC_VERSION, "method": method}
    if params is not None:
        msg["params"] = params
    return msg


def result_message(request_id: RpcId, result: Any) -> dict[str, Any]:
    return {"jsonrpc": JSONRPC_VERSION, "id": request_id, "result": result}


def error_message(request_id: RpcId | None, code: int, text: str) -> dict[str, Any]:
    return {
        "jsonrpc": JSONRPC_VERSION,
        "id": request_id,
        "error": {"code": code, "message": text},
    }


def _reject_constant(name: str) -> Any:
    raise _StrictJsonError(f"constant {name} is not allowed")


def _no_repeated_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise _StrictJsonError("repeated key")
        out[key] = value
    return out


def _is_id(value: Any) -> bool:
    return isinstance(value, (str, int)) and not isinstance(value, bool)


@dataclass(frozen=True)
class Response:
    id: RpcId | None
    result: Any
    error: Any
    is_error: bool
    message: dict[str, Any]


@dataclass(frozen=True)
class Request:
    id: RpcId
    method: str
    params: Any
    message: dict[str, Any]


@dataclass(frozen=True)
class Notification:
    method: str
    params: Any
    message: dict[str, Any]


@dataclass(frozen=True)
class Unreadable:
    reason: str
    # Set only by the lenient fallback: a method and an id found in a line that did not
    # pass the strict rules, so the bridge can still answer it.
    lenient_method: str | None = None
    lenient_id: RpcId | None = None
    lenient_message: dict[str, Any] | None = None


Classified = Response | Request | Notification | Unreadable


def classify(message: Any) -> Classified:
    """Classify an already parsed top-level value."""
    if not isinstance(message, dict):
        return Unreadable(NOT_OBJECT)
    if message.get("jsonrpc") != JSONRPC_VERSION:
        return Unreadable(BAD_VERSION)
    has_method = "method" in message
    has_id = "id" in message
    if has_method:
        method = message["method"]
        if not isinstance(method, str):
            return Unreadable(BAD_SHAPE)
        if "result" in message or "error" in message:
            return Unreadable(BAD_SHAPE)
        params = message.get("params")
        if not has_id:
            return Notification(method, params, message)
        if not _is_id(message["id"]):
            return Unreadable(BAD_ID)
        return Request(message["id"], method, params, message)
    if not has_id:
        return Unreadable(BAD_SHAPE)
    has_result = "result" in message
    has_error = "error" in message
    if has_result == has_error:
        return Unreadable(BAD_SHAPE)
    rid = message["id"]
    if rid is not None and not _is_id(rid):
        return Unreadable(BAD_ID)
    return Response(rid, message.get("result"), message.get("error"), has_error, message)


def _lenient(text: str, reason: str) -> Unreadable:
    try:
        loaded = json.loads(text)
    except (ValueError, RecursionError):
        return Unreadable(reason)
    if isinstance(loaded, dict):
        method = loaded.get("method")
        rid = loaded.get("id")
        if isinstance(method, str) and _is_id(rid):
            return Unreadable(reason, method, rid, loaded)
    return Unreadable(reason)


def decode_line(raw: bytes) -> Classified | None:
    """Decode and classify one line of bytes. Returns None for an empty line."""
    if raw.endswith(b"\n"):
        raw = raw[:-1]
    if raw.endswith(b"\r"):
        raw = raw[:-1]
    if not raw.strip():
        return None
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
        return _lenient(text, NOT_UTF8)
    try:
        parsed = json.loads(
            text, parse_constant=_reject_constant, object_pairs_hook=_no_repeated_keys
        )
    except (_StrictJsonError, ValueError, RecursionError):
        return _lenient(text, NOT_JSON)
    return classify(parsed)


# ---------------------------------------------------------------------------
# Pending table
# ---------------------------------------------------------------------------


@dataclass
class PendingEntry:
    id: int
    method: str
    deadline: float | None
    callback: Callable[[Response], None] | None


class PendingTable:
    """Request ids and the requests waiting for an answer. Thread safe.

    `register` allocates the next id and stores the entry under one lock, so no
    response can arrive before its entry exists.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._next_id = 0
        self._entries: dict[int, PendingEntry] = {}

    def register(
        self,
        method: str,
        deadline: float | None = None,
        callback: Callable[[Response], None] | None = None,
    ) -> int:
        with self._lock:
            rid = self._next_id
            self._next_id += 1
            self._entries[rid] = PendingEntry(rid, method, deadline, callback)
            return rid

    def resolve(self, response_id: Any) -> PendingEntry | None:
        """Remove and return the entry for an id, or None when the id is unknown."""
        if not isinstance(response_id, int) or isinstance(response_id, bool):
            return None
        with self._lock:
            return self._entries.pop(response_id, None)

    def expired(self, now: float) -> list[PendingEntry]:
        """Remove and return every entry whose deadline has passed."""
        with self._lock:
            late = [e for e in self._entries.values() if e.deadline is not None and e.deadline <= now]
            for entry in late:
                del self._entries[entry.id]
            return late

    def drain(self) -> list[PendingEntry]:
        """Remove and return every entry (the Chat_Process ended)."""
        with self._lock:
            entries = list(self._entries.values())
            self._entries.clear()
            return entries

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)
