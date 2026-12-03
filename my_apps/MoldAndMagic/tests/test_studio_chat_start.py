"""Property 46 (the Kiro_CLI finder), Property 48 (Chat_Available) and the start examples of Requirement 31.

Properties 46 and 48 and the lifecycle tests use no program at all or the Chat_Stand_In; no test starts a Kiro_CLI.
"""

from __future__ import annotations

import ntpath
import os
import sys
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import studio_chat
from chat_harness import (
    config_update,
    fast_deadlines,
    found_cli,
    launch,
    make_responder,
    paths_for,
    read_transcript,
    received,
    settle,
    wait_until,
)
from conftest import FakeProcess
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from studio_kiro_cli import (
    LOGIN_COMMAND,
    Found,
    NotFound,
    find_kiro_cli,
    install_command,
)


class _FakeClock:
    """A monotonic clock for the bridge that moves only when ``advance`` is called (read from several threads)."""

    def __init__(self, start: float = 1000.0) -> None:
        self._now = start
        self._lock = threading.Lock()

    def __call__(self) -> float:
        with self._lock:
            return self._now

    def advance(self, seconds: float) -> None:
        with self._lock:
            self._now += seconds

LOCAL = "C:\\Users\\someone\\AppData\\Local"
LOCAL_EXE = ntpath.join(LOCAL, "Kiro-Cli", "kiro-cli.exe")


def make_which(result: str | None):
    calls: list[object] = []

    def which(name: str, path: str | None = None) -> str | None:
        calls.append((name, path))
        return result

    return which, calls


@given(
    local_set=st.booleans(),
    local_file=st.booleans(),
    path_program=st.sampled_from([None, "exe", "cmd"]),
    system=st.sampled_from(["windows", "macos", "linux"]),
)
def test_finder_takes_the_first_location_that_exists(
    local_set: bool, local_file: bool, path_program: str | None, system: str
) -> None:
    """**Validates: Requirements 26.1, 26.2**"""
    environ = {"PATH": "C:\\tools"}
    if local_set:
        environ["LOCALAPPDATA"] = LOCAL
    which_result = {
        None: None,
        "exe": "C:\\tools\\kiro-cli.exe",
        "cmd": "C:\\tools\\kiro-cli.cmd",
    }[path_program]
    which, _ = make_which(which_result)
    result = find_kiro_cli(environ, which, system, isfile=lambda p: local_file and p == LOCAL_EXE)

    if local_set and local_file:
        assert result == Found(LOCAL_EXE, "localappdata")
    elif which_result is not None and (system != "windows" or path_program == "exe"):
        assert result == Found(which_result, "path")
    else:
        assert result == NotFound()


def test_empty_localappdata_and_empty_path_give_not_found(tmp_path: Path) -> None:
    """**Validates: Requirements 26.1, 26.2** (two empty temporary folders, as in the design's check list)."""
    local = tmp_path / "local"
    path_dir = tmp_path / "bin"
    local.mkdir()
    path_dir.mkdir()
    environ = {"LOCALAPPDATA": str(local), "PATH": str(path_dir)}
    import shutil

    result = find_kiro_cli(environ, shutil.which, "windows")
    assert result == NotFound()


@pytest.mark.skipif(sys.platform != "win32", reason="the LOCALAPPDATA path uses Windows separators")
def test_a_real_file_in_a_temporary_localappdata_is_found(tmp_path: Path) -> None:
    """**Validates: Requirements 26.1**"""
    exe = tmp_path / "Kiro-Cli" / "kiro-cli.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    which, calls = make_which("C:\\tools\\kiro-cli.exe")
    result = find_kiro_cli({"LOCALAPPDATA": str(tmp_path)}, which, "windows")
    assert isinstance(result, Found)
    assert result.source == "localappdata"
    assert Path(result.path) == exe
    assert calls == []


def test_install_and_login_commands() -> None:
    """**Validates: Requirements 26.2**"""
    assert install_command("windows") == "irm 'https://cli.kiro.dev/install.ps1' | iex"
    assert install_command("macos") == install_command("linux") == "curl -fsSL https://cli.kiro.dev/install | bash"
    assert LOGIN_COMMAND == "kiro-cli login"


# --- Property 48 -------------------------------------------------------------------------------------------------


def _write_mcp(repo: Path, text: str) -> None:
    target = repo / ".kiro" / "settings"
    target.mkdir(parents=True)
    (target / "mcp.json").write_text(text, encoding="utf-8")


@settings(max_examples=40, deadline=None, suppress_health_check=list(HealthCheck))
@given(
    cli_found=st.booleans(),
    spawn_ok=st.booleans(),
    init=st.sampled_from(["ok", "exit", "error", "old"]),
    new=st.sampled_from(["ok", "exit", "auth", "error"]),
    rules=st.sampled_from(["found", "none", "unknown"]),
    first=st.sampled_from(["off", "on", "error"]),
    updates=st.lists(st.sampled_from(["on", "off"]), max_size=3),
)
def test_p48_chat_is_available_exactly_when_every_start_condition_holds(
    cli_found: bool, spawn_ok: bool, init: str, new: str, rules: str, first: str, updates: list[str]
) -> None:
    """**Validates: Requirements 27.1, 27.2, 27.13, 31.8**

    Property 48. The saved rules (found, not found, not knowable) never change the result.
    """
    with tempfile.TemporaryDirectory() as folder:
        repo = Path(folder) / "repo"
        repo.mkdir()
        stores: object = "default"
        if rules == "found":
            _write_mcp(repo, '{"mcpServers": {"s": {"autoApprove": ["t"]}}}')
        elif rules == "unknown":
            stores = "absent"
            _write_mcp(repo, "{not json")
        proc = FakeProcess(make_responder(init=init, new=new, stores=stores, first=first, updates=updates))

        def start(argv: Any, cwd: str) -> FakeProcess:
            if not spawn_ok:
                raise OSError("cannot start")
            return proc

        bridge = studio_chat.ChatBridge(
            paths_for(repo),
            start_process=start,
            find_cli=lambda: found_cli() if cli_found else NotFound(),
            deadlines=fast_deadlines(start_s=0.4),
        )
        try:
            bridge.start()
            state = settle(bridge, proc)
            expected = (
                cli_found
                and spawn_ok
                and init == "ok"
                and new == "ok"
                and first != "error"
                and "off" in [first, *updates]
            )
            assert state.available is expected, (state.phase, state.reason)
            assert (state.phase == studio_chat.READY) is expected
        finally:
            bridge.stop()
            proc.exit(0)


# --- Start examples (Requirements 31.4, 31.5, 31.8, 26.4) --------------------------------------------------------------


def test_signed_out_gives_the_login_line_and_copy_buttons(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.4, 26.3**"""
    bridge, _start, transcript, _paths = launch(tmp_path, make_bridge, "signed_out")
    assert bridge.wait_for(lambda s: s.phase == studio_chat.SIGNED_OUT, 15)
    state = bridge.state()
    assert not state.available
    assert "kiro-cli login" in state.line and state.fix == LOGIN_COMMAND
    assert state.offer == ("start_again", "copy_command")
    assert state.buttons == {"make": "copy", "repair": "copy", "change": "copy"}
    assert [m["method"] for m in received(transcript)] == ["initialize", "session/new"]


def test_no_kiro_cli_gives_the_install_command_and_copy_buttons(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.5, 26.2**: two empty temporary folders as LOCALAPPDATA and PATH."""
    local, on_path = tmp_path / "local", tmp_path / "bin"
    local.mkdir()
    on_path.mkdir()
    environ = {"LOCALAPPDATA": str(local), "PATH": str(on_path)}
    for system in ("windows", "linux"):
        bridge = make_bridge(paths_for(tmp_path / system), environ=environ, system=system)
        bridge.start()
        state = bridge.state()
        assert state.phase == studio_chat.NOT_FOUND and not state.available
        assert state.fix == install_command(system)
        assert state.offer == ("copy_command",)
        assert "needs the Kiro CLI" in state.line
        assert set(state.buttons.values()) == {"copy"}


def test_stream_turns_autopilot_off_before_chat_is_available(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.8, 27.1**"""
    bridge, start, transcript, paths = launch(tmp_path, make_bridge, "stream")
    assert bridge.wait_for(lambda s: s.available, 15)
    messages = received(transcript)
    assert [m["method"] for m in messages] == ["initialize", "session/new", "session/set_config_option"]
    initialize, new, change = (m["params"] for m in messages)
    assert initialize == {
        "protocolVersion": 1,
        "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
        "clientInfo": {"name": "shapein3d-studio", "version": studio_chat.STUDIO_VERSION},
    }
    assert new == {"cwd": str(paths.root), "mcpServers": []}
    assert change == {"sessionId": "sess_stand-in-0001", "configId": "autopilot", "value": "off"}
    assert [m["id"] for m in messages] == [0, 1, 2]
    assert all(m["jsonrpc"] == "2.0" for m in messages)
    state = bridge.state()
    assert state.phase == studio_chat.READY and state.offer == ("send", "new_chat")
    assert state.buttons == {"make": "send", "repair": "send", "change": "send"}
    # The Autopilot change came before the state event "ready".
    kinds = [(e.kind, e.data.get("phase")) for e in bridge.conversation.events]
    assert kinds.index(("state", "ready")) > kinds.index(("state", "starting"))
    # argv, working folder and the trust options.
    first = read_transcript(transcript)[0]
    assert first["argv"] == ["acp", "--agent-engine", "v3"]
    assert os.path.normcase(os.path.realpath(first["cwd"])) == os.path.normcase(os.path.realpath(paths.root))
    assert "--trust-all-tools" not in first["argv"] and "--trust-tools" not in first["argv"]
    assert start.calls[0][0][1:] == ["acp", "--agent-engine", "v3"]


def test_autopilot_stuck_leaves_chat_not_available(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.8, 27.1**"""
    bridge, _start, _transcript, _paths = launch(tmp_path, make_bridge, "autopilot_stuck", start_s=2.5)
    assert bridge.wait_for(lambda s: s.phase == studio_chat.FAILED, 15)
    state = bridge.state()
    assert state.reason == studio_chat.AUTOPILOT and not state.available
    assert state.line == studio_chat.FAILED_LINES[studio_chat.AUTOPILOT]
    assert set(state.buttons.values()) == {"copy"}


def test_never_starts_reaches_the_shortened_start_deadline(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.8, 26.4**"""
    bridge, _start, _transcript, _paths = launch(tmp_path, make_bridge, "never_starts", start_s=1.0, exit_wait_s=0.3)
    assert bridge.wait_for(lambda s: s.phase == studio_chat.FAILED, 15)
    state = bridge.state()
    assert state.reason == studio_chat.START_TIMEOUT
    assert "did not start within 2 minutes" in state.line


# --- The start, one step at a time, on the fake process ----------------------------------------------------------------


def _fake_bridge(
    tmp_path: Path, fake_process: Callable[..., FakeProcess], make_bridge: Callable[..., Any], **responder: Any
) -> tuple[studio_chat.ChatBridge, FakeProcess]:
    proc = fake_process(make_responder(**responder))
    bridge = make_bridge(
        paths_for(tmp_path / "repo"),
        start_process=proc.start_function(),
        find_cli=found_cli,
        deadlines=fast_deadlines(start_s=0.5),
    )
    bridge.start()
    return bridge, proc


@pytest.mark.parametrize(
    ("options", "reason"),
    [
        ({"init": "error"}, studio_chat.START_FAILED),
        ({"init": "old"}, studio_chat.PROTOCOL),
        ({"init": "exit"}, studio_chat.START_FAILED),
        ({"new": "error"}, studio_chat.START_FAILED),
        ({"new": "exit"}, studio_chat.START_FAILED),
        ({"with_autopilot": False}, studio_chat.AUTOPILOT),
        ({"first": "error"}, studio_chat.AUTOPILOT),
        ({"first": "on"}, studio_chat.AUTOPILOT),
    ],
)
def test_start_failures_have_their_reason_and_line(
    tmp_path: Path, fake_process: Callable[..., FakeProcess], make_bridge: Callable[..., Any], options: Any, reason: str
) -> None:
    bridge, _proc = _fake_bridge(tmp_path, fake_process, make_bridge, **options)
    assert bridge.wait_for(lambda s: s.phase == studio_chat.FAILED, 10)
    state = bridge.state()
    assert state.reason == reason
    assert state.line == studio_chat.FAILED_LINES[reason]
    assert state.offer == ("start_again",) and not state.available


def test_a_process_that_cannot_start_is_a_plain_failure(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    def start(argv: Any, cwd: str) -> Any:
        raise OSError("no such program")

    bridge = make_bridge(paths_for(tmp_path / "repo"), start_process=start, find_cli=found_cli)
    bridge.start()
    state = bridge.state()
    assert (state.phase, state.reason) == (studio_chat.FAILED, studio_chat.START_FAILED)


def test_the_process_ending_after_ready_is_failed_exited(
    tmp_path: Path, fake_process: Callable[..., FakeProcess], make_bridge: Callable[..., Any]
) -> None:
    bridge, proc = _fake_bridge(tmp_path, fake_process, make_bridge)
    assert bridge.wait_for(lambda s: s.available, 10)
    proc.exit(3)
    assert bridge.wait_for(lambda s: s.phase == studio_chat.FAILED, 10)
    assert bridge.state().reason == studio_chat.EXITED
    assert wait_until(lambda: proc.killed)  # the tree is ended also when the process ended by itself


def test_the_start_line_adds_the_wait_hint_after_the_slow_time(
    tmp_path: Path, fake_process: Callable[..., FakeProcess], make_bridge: Callable[..., Any]
) -> None:
    # The bridge reads a fake clock that only moves when the test moves it, so the first state is read before the
    # slow time on any PC, however busy, and the hint comes only after it.
    clock = _FakeClock()
    proc = fake_process(None)
    bridge = make_bridge(
        paths_for(tmp_path / "repo"),
        start_process=proc.start_function(),
        find_cli=found_cli,
        deadlines=fast_deadlines(slow_hint_s=0.15, start_s=5),
        clock=clock,
    )
    bridge.start()
    state = bridge.state()
    assert state.phase == studio_chat.STARTING and state.spinner
    assert state.line == "Starting Kiro chat…"
    clock.advance(0.1)
    assert bridge.state().line == "Starting Kiro chat…"  # before the slow time: no hint yet
    clock.advance(0.1)
    assert bridge.wait_for(lambda s: s.line.endswith("This can take up to 2 minutes."), 5)
    assert bridge.state().phase == studio_chat.STARTING
    assert bridge.new_chat() is False  # nothing to restart while starting


def test_autopilot_on_after_ready_pauses_chat_and_turns_it_off_again(
    tmp_path: Path, fake_process: Callable[..., FakeProcess], make_bridge: Callable[..., Any]
) -> None:
    """**Validates: Requirements 27.2**"""
    bridge, proc = _fake_bridge(tmp_path, fake_process, make_bridge)
    assert bridge.wait_for(lambda s: s.available, 10)
    proc.send(config_update("on"))
    assert wait_until(lambda: sum(m.get("method") == "session/set_config_option" for m in proc.received) == 2)
    assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 10)
    phases = [e.data["phase"] for e in bridge.conversation.events if e.kind == "state"]
    assert phases[-3:] == ["ready", "resecuring", "ready"]


def test_resecuring_that_is_not_confirmed_fails(
    tmp_path: Path, fake_process: Callable[..., FakeProcess], make_bridge: Callable[..., Any]
) -> None:
    bridge, proc = _fake_bridge(tmp_path, fake_process, make_bridge, resecure="on")
    assert bridge.wait_for(lambda s: s.available, 10)
    proc.send(config_update("on"))
    assert bridge.wait_for(lambda s: s.phase == studio_chat.RESECURING, 10)
    assert not bridge.state().available
    assert bridge.wait_for(lambda s: s.phase == studio_chat.FAILED, 10)
    assert bridge.state().reason == studio_chat.AUTOPILOT


def test_unknown_requests_and_notifications(
    tmp_path: Path, fake_process: Callable[..., FakeProcess], make_bridge: Callable[..., Any]
) -> None:
    """**Validates: Requirements 25.13, 25.14**"""
    bridge, proc = _fake_bridge(tmp_path, fake_process, make_bridge)
    assert bridge.wait_for(lambda s: s.available, 10)
    before = len(proc.received)
    proc.send({"id": "u1", "method": "fs/read_text_file", "params": {}})
    proc.send({"id": 7, "method": "terminal/create", "params": {}})
    proc.send({"method": "_kiro/memory/syncStatus", "params": {"state": "off"}})
    proc.send({"method": "session/update", "params": {"sessionId": "sess_other", "update": {"sessionUpdate": "plan"}}})
    proc.send({"method": "session/update", "params": {"sessionId": "sess_fake", "update": {"sessionUpdate": "plan"}}})
    proc.send('{"jsonrpc":"2.0","id":"dup","method":"x","id":9}')
    proc.send("not json at all")
    assert wait_until(lambda: len(proc.received) >= before + 3)
    assert bridge.wait_for(lambda s: s.available, 5)
    answers = {m.get("id"): m for m in proc.received[before:]}
    assert answers["u1"]["error"] == {"code": -32601, "message": "Method not found"}
    assert answers[7]["error"]["code"] == -32601
    assert answers[9]["error"] == {"code": -32600, "message": "Invalid Request"}
    assert len(proc.received) == before + 3  # nothing else was sent
    counts = bridge.ignored_counts()
    assert counts["notification:_kiro/memory/syncStatus"] == 1
    assert counts["update:other_session"] == 1 and counts["update:plan"] == 1


def test_a_line_over_the_limit_is_skipped_and_the_next_one_is_read(
    tmp_path: Path,
    fake_process: Callable[..., FakeProcess],
    make_bridge: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import studio_jsonrpc

    monkeypatch.setattr(studio_jsonrpc, "MAX_LINE_BYTES", 4000)
    bridge, proc = _fake_bridge(tmp_path, fake_process, make_bridge)
    assert bridge.wait_for(lambda s: s.available, 10)
    before = len(proc.received)
    proc.send('{"jsonrpc":"2.0","method":"x","params":"' + "a" * 9000 + '"}')
    proc.send({"id": "after", "method": "later/request"})
    assert wait_until(lambda: len(proc.received) > before)
    assert proc.received[before]["id"] == "after"
    assert bridge.state().available


def test_stderr_is_drained_and_logged_by_level_and_length_only(
    tmp_path: Path, fake_process: Callable[..., FakeProcess], make_bridge: Callable[..., Any]
) -> None:
    from chat_harness import capture_studio_log

    with capture_studio_log() as log:
        bridge, proc = _fake_bridge(tmp_path, fake_process, make_bridge)
        assert bridge.wait_for(lambda s: s.available, 10)
        proc.send_stderr("2026-11-30 ERROR something secret-text happened")
        assert wait_until(lambda: log.contains("chat_stderr level=error length="))
    assert not log.contains("secret-text")


def test_the_wire_observer_sees_both_directions(
    tmp_path: Path, fake_process: Callable[..., FakeProcess], make_bridge: Callable[..., Any]
) -> None:
    seen: list[tuple[str, str]] = []
    proc = fake_process(make_responder())
    bridge = make_bridge(
        paths_for(tmp_path / "repo"),
        start_process=proc.start_function(),
        find_cli=found_cli,
        wire_observer=lambda direction, message: seen.append((direction, str(message.get("method", "response")))),
    )
    bridge.start()
    assert bridge.wait_for(lambda s: s.available, 10)
    assert ("out", "initialize") in seen and ("in", "response") in seen


def test_new_chat_starts_a_new_process_and_conversation(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 25.6**"""
    procs: list[FakeProcess] = []

    def start(argv: Any, cwd: str) -> FakeProcess:
        procs.append(FakeProcess(make_responder()))
        return procs[-1]

    bridge = make_bridge(paths_for(tmp_path / "repo"), start_process=start, find_cli=found_cli, deadlines=fast_deadlines())
    bridge.start()
    assert bridge.wait_for(lambda s: s.available, 10)
    first_id = bridge.conversation.id
    assert bridge.new_chat() is True
    assert bridge.wait_for(lambda s: s.available and bridge.conversation.id != first_id, 10)
    assert len(procs) == 2 and procs[0].killed
    assert [m.text for m in bridge.transcript()] == [studio_chat.NEW_CHAT_LINE]
    assert all(m.get("method") != "session/load" for p in procs for m in p.received)  # no earlier session is loaded
    procs[1].exit(1)
    assert bridge.wait_for(lambda s: s.phase == studio_chat.FAILED, 10)
    assert bridge.start_again() is True  # Start chat again
    assert bridge.wait_for(lambda s: s.available, 10)
    assert len(procs) == 3


def test_button_modes_copy_unless_chat_is_available() -> None:
    """**Validates: Requirements 28.4, 11.1**"""
    for phase in (
        studio_chat.IDLE, studio_chat.NOT_FOUND, studio_chat.STARTING, studio_chat.SIGNED_OUT,
        studio_chat.RESECURING, studio_chat.ENDING, studio_chat.FAILED, studio_chat.STOPPED,
    ):  # fmt: skip
        state = _state(phase)
        assert set(studio_chat.button_modes(state).values()) == {"copy"}
    assert set(studio_chat.button_modes(_state(studio_chat.READY)).values()) == {"send"}
    for phase in (studio_chat.IN_TURN, studio_chat.CANCELLING):
        assert set(studio_chat.button_modes(_state(phase)).values()) == {"busy"}
    assert set(studio_chat.button_modes(_state(studio_chat.READY)).keys()) == {"make", "repair", "change"}


def _state(phase: str) -> studio_chat.ChatState:
    return studio_chat.ChatState(
        phase=phase,
        reason="",
        available=phase in studio_chat.AVAILABLE_PHASES,
        line="",
        spinner=False,
        offer=(),
        fix="",
    )


def test_event_log_keeps_at_most_5000_events() -> None:
    conversation = studio_chat.Conversation()
    for i in range(5200):
        conversation.add_event("chunk", {"n": i})
    assert len(conversation.events) == studio_chat.MAX_EVENTS
    assert conversation.events[0].seq == 201 and conversation.next_seq == 5201
    big = studio_chat.Conversation()
    for _ in range(10):
        big.add_event("chunk", {"text": "x" * 1_000_000})
    assert big.event_bytes <= studio_chat.MAX_EVENT_BYTES and len(big.events) == 4



# --- Property 47 -----------------------------------------------------------------------------------------------------

_error_messages = st.one_of(
    st.sampled_from(
        [
            "Authentication required. Not logged in.",
            "Authentication required",
            "Please note: Authentication required",
            "authentication required",
            " Authentication required",
            "",
            "Something else",
        ]
    ),
    st.text(max_size=20).map(lambda tail: "Authentication required" + tail),
    st.text(max_size=20),
    st.sampled_from([None, 5, ["Authentication required"]]),
)


@settings(max_examples=30, deadline=None)
@given(
    where=st.sampled_from(["session/new", "session/prompt"]),
    code=st.sampled_from([-32000, -32603, -32601, -32001, 0, 1]),
    message=_error_messages,
)
def test_p47_signed_out_follows_the_authentication_required_error(where: str, code: int, message: Any) -> None:
    """**Validates: Requirements 26.3**

    Property 47: Signed_Out exactly when the code is -32000 and the message starts with "Authentication required".
    """
    from chat_harness import drain, fake_bridge, turn_responder

    error = {"code": code, "message": message}
    expected = code == -32000 and isinstance(message, str) and message.startswith("Authentication required")
    if where == "session/prompt":

        def on_prompt(msg: dict[str, Any], proc: Any) -> None:
            if msg["method"] == "session/prompt":
                proc.send({"id": msg["id"], "error": error})

        with fake_bridge(on_prompt) as (bridge, proc):
            assert bridge.send("message", None, "hi").ok
            assert bridge.wait_for(lambda s: s.phase != studio_chat.IN_TURN, 8)
            state = bridge.state()
            assert (state.phase == studio_chat.SIGNED_OUT) is expected
            if not expected:
                assert state.phase == studio_chat.READY  # a plain failure of this one message
            assert wait_until(lambda: bridge.current_turn is None)
            drain(bridge, proc, 0.2)
        return
    base = turn_responder()

    def responder(msg: dict[str, Any], proc: Any) -> None:
        if msg.get("method") == "session/new":
            proc.send({"id": msg["id"], "error": error})
        else:
            base(msg, proc)

    with tempfile.TemporaryDirectory() as folder:
        proc = FakeProcess(responder)
        bridge = studio_chat.ChatBridge(
            paths_for(Path(folder) / "repo"),
            start_process=proc.start_function(),
            find_cli=found_cli,
            deadlines=fast_deadlines(),
        )
        try:
            bridge.start()
            assert bridge.wait_for(lambda s: s.phase in (studio_chat.SIGNED_OUT, studio_chat.FAILED), 8)
            state = bridge.state()
            assert (state.phase == studio_chat.SIGNED_OUT) is expected
            if not expected:
                assert (state.phase, state.reason) == (studio_chat.FAILED, studio_chat.START_FAILED)
        finally:
            bridge.stop()
            proc.exit(0)
