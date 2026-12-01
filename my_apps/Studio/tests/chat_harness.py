"""Helpers for the Chat_Bridge tests: the Chat_Stand_In start, scenario paths, a scripted fake Chat_Process, waits."""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import studio_chat
from studio_chat import Deadlines, ProcessHandle
from studio_kiro_cli import Found
from studio_paths import StudioPaths

TESTS_DIR = Path(__file__).resolve().parent
STAND_IN = TESTS_DIR / "chat_stand_in.py"
SCENARIO_DIR = TESTS_DIR / "chat_scenarios"

#: The scenarios of the design's table.
SCENARIOS = (
    "stream", "two_messages", "no_credits", "stop_pending", "cancel_ignored", "signed_out", "signed_out_on_prompt",
    "autopilot_on", "autopilot_stuck", "presets", "presets_empty", "presets_missing", "presets_unread",
    "never_starts", "exit_mid_turn", "permissions", "blocks_and_web", "noise", "ignore_eof",
)  # fmt: skip

SESSION = "sess_fake"
FAKE_CLI = "C:\\fake\\Kiro-Cli\\kiro-cli.exe"


def scenario_path(name: str) -> Path:
    return SCENARIO_DIR / f"{name}.json"


def fast_deadlines(**changes: float) -> Deadlines:
    """Short waits for tests; pass a field to change it."""
    values: dict[str, float] = {
        "start_s": 20.0,
        "slow_hint_s": 30.0,
        "cancel_s": 2.0,
        "flush_s": 1.0,
        "exit_wait_s": 3.0,
        "exit_wait_console_s": 1.0,
        "kill_grace_s": 0.5,
        "supervisor_s": 0.02,
        "poll_wait_s": 1.0,
        "poll_gather_s": 0.05,
    }
    values.update(changes)
    return Deadlines(**values)


def found_cli() -> Found:
    return Found(FAKE_CLI, "path")


def paths_for(repo: Path) -> StudioPaths:
    repo.mkdir(parents=True, exist_ok=True)
    return StudioPaths.discover(root=repo)


class StandInStart:
    """A ``start_process`` that runs the Chat_Stand_In with the bridge's own arguments."""

    def __init__(self, scenario: str, transcript: Path) -> None:
        self.scenario = scenario
        self.transcript = transcript
        self.processes: list[ProcessHandle] = []
        self.calls: list[tuple[list[str], str]] = []

    def __call__(self, argv: Sequence[str], cwd: str) -> ProcessHandle:
        self.calls.append((list(argv), cwd))
        env = dict(os.environ)
        env["STUDIO_STAND_IN_SCENARIO"] = str(scenario_path(self.scenario))
        env["STUDIO_STAND_IN_TRANSCRIPT"] = str(self.transcript)
        full = [sys.executable, str(STAND_IN), *argv[1:]]
        proc = studio_chat.default_start_process(full, cwd, env)
        self.processes.append(proc)
        return proc


def read_transcript(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def received(path: Path) -> list[dict[str, Any]]:
    """The messages the stand-in received, in order."""
    return [entry["received"] for entry in read_transcript(path) if "received" in entry]


def wait_until(condition: Callable[[], bool], timeout: float = 10.0, step: float = 0.02) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(step)
    return condition()


def pid_alive(pid: int) -> bool:
    """True when a process with this id still runs."""
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.OpenProcess(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_uint32()
    ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    kernel32.CloseHandle(handle)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


class LogLines:
    """The Studio_Log's lines while the context is open."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def contains(self, text: str) -> bool:
        return any(text in line for line in self.lines)


class _Collect(logging.Handler):
    def __init__(self, sink: list[str]) -> None:
        super().__init__(logging.INFO)
        self._sink = sink

    def emit(self, record: logging.LogRecord) -> None:
        self._sink.append(record.getMessage())


@contextmanager
def capture_studio_log() -> Iterator[LogLines]:
    logger = logging.getLogger("studio")
    captured = LogLines()
    handler = _Collect(captured.lines)
    previous = logger.level
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    try:
        yield captured
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)


# --- A scripted fake Chat_Process ------------------------------------------------------------------------------------

AUTH_ERROR = {
    "code": -32000,
    "message": "Authentication required. Not logged in. Set the KIRO_API_KEY environment variable or run `kiro-cli "
    "login` first. Then reconnect to start the Kiro agent.",
}


def autopilot_option(value: str) -> dict[str, Any]:
    return {
        "type": "select",
        "id": "autopilot",
        "name": "Autopilot",
        "currentValue": value,
        "options": [{"value": "on", "name": "On"}, {"value": "off", "name": "Off"}],
    }


def config_update(value: str) -> dict[str, Any]:
    return {
        "method": "session/update",
        "params": {
            "sessionId": SESSION,
            "update": {"sessionUpdate": "config_option_update", "configOptions": [autopilot_option(value)]},
        },
    }


def session_new_result(stores: object = "default", with_autopilot: bool = True) -> dict[str, Any]:
    meta: dict[str, Any] = {"schemaVersion": "1.0.0", "id": SESSION}
    if stores == "default":
        stores = [
            {"scope": "user", "file": "u.yaml", "read": {"ok": True, "presets": []}},
            {"scope": "workspace", "file": "w.yaml", "read": {"ok": True, "presets": []}},
        ]
    if stores != "absent":
        meta["kiro"] = {"presetStores": stores}
    return {
        "sessionId": SESSION,
        "_meta": meta,
        "configOptions": [autopilot_option("on")] if with_autopilot else [],
    }


def make_responder(
    *,
    init: str = "ok",
    new: str = "ok",
    stores: object = "default",
    first: str = "off",
    updates: Sequence[str] = (),
    resecure: str = "off",
    with_autopilot: bool = True,
) -> Callable[[dict[str, Any], Any], None]:
    """A responder for ``FakeProcess``.

    ``init``: ``ok``, ``exit`` (the process ends), ``error``, ``old`` (protocolVersion 2). ``new``: ``ok``, ``exit``,
    ``auth``, ``error``. ``first``: the answer to the first Autopilot change (``off``, ``on`` or ``error``), followed
    by one ``config_option_update`` for each of ``updates``. ``resecure``: the answer to later changes.
    """
    sets: list[int] = []

    def responder(message: dict[str, Any], proc: Any) -> None:
        method, rid = message.get("method"), message.get("id")
        if method == "initialize":
            if init == "exit":
                proc.exit(1)
            elif init == "error":
                proc.send({"id": rid, "error": {"code": -32603, "message": "x"}})
            else:
                version = 2 if init == "old" else 1
                proc.send({"id": rid, "result": {"protocolVersion": version, "agentCapabilities": {}}})
        elif method == "session/new":
            if new == "exit":
                proc.exit(1)
            elif new == "auth":
                proc.send({"id": rid, "error": AUTH_ERROR})
            elif new == "error":
                proc.send({"id": rid, "error": {"code": -32603, "message": "x"}})
            else:
                proc.send({"id": rid, "result": session_new_result(stores, with_autopilot)})
        elif method == "session/set_config_option":
            sets.append(1)
            value = first if len(sets) == 1 else resecure
            if value == "error":
                proc.send({"id": rid, "error": {"code": -32603, "message": "x"}})
            else:
                proc.send({"id": rid, "result": {"configOptions": [autopilot_option(value)]}})
            if len(sets) == 1:
                for update in updates:
                    proc.send(config_update(update))
        elif rid is not None:
            proc.send({"id": rid, "error": {"code": -32601, "message": "Method not found"}})

    return responder


def turn_responder(
    on_prompt: Callable[[dict[str, Any], Any], None] | None = None, **start: Any
) -> Callable[[dict[str, Any], Any], None]:
    """``make_responder(**start)`` plus ``on_prompt(message, proc)`` for every ``session/prompt`` and ``session/cancel``."""
    base = make_responder(**start)

    def responder(message: dict[str, Any], proc: Any) -> None:
        if message.get("method") in ("session/prompt", "session/cancel"):
            if on_prompt is not None:
                on_prompt(message, proc)
        else:
            base(message, proc)

    return responder


def chunk_update(text: str, mid: str | None = "m1", session: str = SESSION, **extra: Any) -> dict[str, Any]:
    update: dict[str, Any] = {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}}
    if mid is not None:
        update["messageId"] = mid
    update.update(extra)
    return {"method": "session/update", "params": {"sessionId": session, "update": update}}


def info_update(kiro: dict[str, Any], session: str = SESSION) -> dict[str, Any]:
    update = {"sessionUpdate": "session_info_update", "_meta": {"kiro": kiro}}
    return {"method": "session/update", "params": {"sessionId": session, "update": update}}


def completion_update(turn_id: Any, summaries: Any, **extra: Any) -> dict[str, Any]:
    kiro = {"kind": "turn_completion", "turnId": turn_id, "promptTurnSummaries": summaries}
    kiro.update(extra)
    return info_update(kiro)


def credit(usage: Any, unit: Any = "credit") -> dict[str, Any]:
    return {"unit": unit, "unitPlural": "credits", "usage": usage}


def answer_prompt(proc: Any, message: dict[str, Any], reason: str = "end_turn") -> None:
    proc.send({"id": message["id"], "result": {"stopReason": reason}})


def permission_request(rid: Any, capability: str, resource: str, session: str = SESSION) -> dict[str, Any]:
    options = [
        {"optionId": "accept", "name": "Allow", "kind": "allow_once"},
        {"optionId": "always-accept", "name": "Always allow", "kind": "allow_always"},
        {"optionId": "reject", "name": "Deny", "kind": "reject_once"},
        {"optionId": "always-reject", "name": "Always deny", "kind": "reject_always"},
    ]
    meta = {"kiro": {"consent": {"capability": capability, "resource": resource}}}
    return {
        "id": rid,
        "method": "session/request_permission",
        "params": {"sessionId": session, "toolCall": {"toolCallId": "tc", "title": "Kiro asks"}, "options": options,
                   "_meta": meta},
    }  # fmt: skip


def ready_fake(
    tmp_path: Path,
    fake_process: Callable[..., Any],
    make_bridge: Callable[..., studio_chat.ChatBridge],
    on_prompt: Callable[[dict[str, Any], Any], None] | None = None,
    **options: Any,
) -> tuple[studio_chat.ChatBridge, Any]:
    """A bridge on a fake process that is Chat_Available. ``options`` go to the bridge, except ``start_*`` ones."""
    start = {k: options.pop(k) for k in list(options) if k in ("init", "new", "stores", "first", "updates", "resecure")}
    proc = fake_process(turn_responder(on_prompt, **start))
    options.setdefault("deadlines", fast_deadlines())
    bridge = make_bridge(
        paths_for(tmp_path / "repo"), start_process=proc.start_function(), find_cli=found_cli, **options
    )
    bridge.start()
    assert bridge.wait_for(lambda s: s.available, 10), bridge.state()
    return bridge, proc


@contextmanager
def fake_bridge(
    on_prompt: Callable[[dict[str, Any], Any], None] | None = None, **options: Any
) -> Iterator[tuple[studio_chat.ChatBridge, Any]]:
    """A Chat_Available bridge on a fake process, with its own temporary repository (for Hypothesis tests)."""
    import tempfile

    from conftest import FakeProcess

    start = {k: options.pop(k) for k in list(options) if k in ("init", "new", "stores", "first", "updates", "resecure")}
    with tempfile.TemporaryDirectory() as folder:
        proc = FakeProcess(turn_responder(on_prompt, **start))
        options.setdefault("deadlines", fast_deadlines())
        bridge = studio_chat.ChatBridge(
            paths_for(Path(folder) / "repo"), start_process=proc.start_function(), find_cli=found_cli, **options
        )
        try:
            bridge.start()
            assert bridge.wait_for(lambda s: s.available, 10), bridge.state()
            yield bridge, proc
        finally:
            bridge.stop()
            proc.exit(0)


OPS = ("send", "release", "stop", "new", "die", "perm", "autopilot")


def run_ops(ops: Sequence[str]) -> tuple[list[Any], set[str]]:
    """Run a sequence of operations on a bridge with fake processes; return (every process made, Conversation ids).

    ``send`` sends a message (its prompt is held), ``release`` answers the held prompt, ``stop`` is the Stop button,
    ``new`` is New chat, ``die`` ends the current process (then Start chat again), ``perm`` sends a Permission_Request
    and ``autopilot`` shows Autopilot ``on``. The bridge is stopped at the end.
    """
    import tempfile

    from conftest import FakeProcess

    procs: list[Any] = []
    held: list[tuple[Any, Any]] = []

    def on_prompt(message: dict[str, Any], proc: Any) -> None:
        if message["method"] == "session/prompt":
            held.append((proc, message["id"]))
        else:  # session/cancel
            while held:
                owner, rid = held.pop()
                owner.send({"id": rid, "result": {"stopReason": "cancelled"}})

    def start(argv: Sequence[str], cwd: str) -> Any:
        proc = FakeProcess(turn_responder(on_prompt))
        procs.append(proc)
        return proc

    busy = (
        studio_chat.STARTING,
        studio_chat.ENDING,
        studio_chat.CANCELLING,
        studio_chat.RESECURING,
    )
    with tempfile.TemporaryDirectory() as folder:
        bridge = studio_chat.ChatBridge(
            paths_for(Path(folder) / "repo"), start_process=start, find_cli=found_cli, deadlines=fast_deadlines()
        )

        def at_rest() -> bool:
            proc = procs[-1]
            return bridge.state().phase not in busy and (
                proc.exit_code is not None or bridge.incoming_count == proc.sent_count
            )

        try:
            bridge.start()
            assert bridge.wait_for(lambda s: s.available, 10)
            seen = {bridge.conversation.id}
            for op in ops:
                state = bridge.state()
                if op == "send":
                    sent = bridge.send("message", None, "hi")
                    assert sent.ok == (state.phase == studio_chat.READY)
                elif op == "release":
                    while held:
                        owner, rid = held.pop()
                        owner.send({"id": rid, "result": {"stopReason": "end_turn"}})
                elif op == "stop":
                    bridge.stop_turn()
                elif op == "new":
                    bridge.new_chat()
                elif op == "perm":
                    procs[-1].send(permission_request(f"p{len(procs[-1].received)}", "fs_write", "packs/OB1_x/a.json"))
                elif op == "autopilot":
                    procs[-1].send(config_update("on"))
                else:
                    procs[-1].exit(1)
                    assert bridge.wait_for(lambda s: s.phase == studio_chat.FAILED, 8)
                assert wait_until(at_rest, 8), bridge.state()
                if bridge.state().phase == studio_chat.FAILED:
                    assert bridge.new_chat()  # Start chat again
                    assert bridge.wait_for(lambda s: s.available, 10)
                    held.clear()
                seen.add(bridge.conversation.id)
        finally:
            bridge.stop()
            for proc in procs:
                proc.exit(0)
    return procs, seen


def drain(bridge: studio_chat.ChatBridge, proc: Any, timeout: float = 8.0) -> bool:
    """Wait until the bridge has handled every line the fake process wrote."""
    return wait_until(lambda: bridge.incoming_count == proc.sent_count, timeout)


def launch(
    tmp_path: Path,
    make_bridge: Callable[..., studio_chat.ChatBridge],
    scenario: str,
    *,
    prepare: Callable[[Path], None] | None = None,
    decide_fn: Callable[..., Any] | None = None,
    **deadline_changes: float,
) -> tuple[studio_chat.ChatBridge, StandInStart, Path, StudioPaths]:
    """Start a bridge on the Chat_Stand_In with ``scenario``, on a fresh temporary repository (``prepare`` fills it).

    ``decide_fn`` replaces the Permission_Allow_List (the test seam for a decision that waits).
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    if prepare is not None:
        prepare(repo)
    transcript = tmp_path / "stand_in_transcript.jsonl"
    start = StandInStart(scenario, transcript)
    paths = paths_for(repo)
    bridge = make_bridge(
        paths,
        start_process=start,
        find_cli=found_cli,
        deadlines=fast_deadlines(**deadline_changes),
        decide_fn=decide_fn,
    )
    bridge.start()
    return bridge, start, transcript, paths


def settle(bridge: studio_chat.ChatBridge, proc: Any, timeout: float = 8.0) -> studio_chat.ChatState:
    """Wait until the bridge has handled everything the fake process sent and has stopped changing."""
    end = time.monotonic() + timeout
    stable = 0
    while time.monotonic() < end:
        state = bridge.state()
        if state.phase in (studio_chat.FAILED, studio_chat.NOT_FOUND, studio_chat.SIGNED_OUT, studio_chat.STOPPED):
            return state
        if state.phase == studio_chat.READY and proc.sent_count == bridge.incoming_count:
            stable += 1
            if stable >= 5:
                return state
        else:
            stable = 0
        time.sleep(0.01)
    return bridge.state()
