"""Closing chat (Requirement 31.9): input closed, the process ends, and nothing it started keeps running."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import studio_chat
from chat_harness import OPS, fast_deadlines, launch, pid_alive, read_transcript, run_ops, wait_until
from hypothesis import given, settings
from hypothesis import strategies as st

FIVE = {"initialize", "session/new", "session/set_config_option", "session/prompt", "session/cancel"}
#: How far below a wait a measured time may come out. Windows advances ``time.monotonic`` in ticks of about 15.6 ms,
#: so a real 0.5 s wait can be measured as 0.4948 s; 0.05 s is three ticks, far less than the wait itself.
CLOCK_TOLERANCE_S = 0.05


@settings(max_examples=15, deadline=None)
@given(ops=st.lists(st.sampled_from(list(OPS)), min_size=1, max_size=10))
def test_p39_the_bridge_sends_only_the_five_methods(ops: list[str]) -> None:
    """**Validates: Requirements 25.15, 26.7, 30.4**

    Property 39: over sends, Stop, New chat, Autopilot changes, permission requests, process loss and shutdown,
    every line written is an answer or one of the five methods; Autopilot is only ever set to ``off``.
    """
    procs, _seen = run_ops(ops)
    for proc in procs:
        for message in proc.received:
            if "method" not in message:
                assert "id" in message and ("result" in message or "error" in message)  # an answer
                continue
            assert message["method"] in FIVE, message
            if message["method"] == "session/set_config_option":
                assert message["params"]["configId"] == "autopilot" and message["params"]["value"] == "off"
            if message["method"] == "session/cancel":
                assert "id" not in message  # a notification
            if message["method"] == "session/new":
                assert message["params"] == {"cwd": message["params"]["cwd"], "mcpServers": []}


def test_stream_stop_closes_the_input_and_the_stand_in_ends(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.9, 30.1**

    The stand-in ends only when its input closes (exit code 0). A killed process would not have that code.
    """
    bridge, start, _transcript, _paths = launch(tmp_path, make_bridge, "stream")
    assert bridge.wait_for(lambda s: s.available, 15)
    proc = start.processes[0]
    begun = time.monotonic()
    bridge.stop()
    assert time.monotonic() - begun < 8
    assert bridge.state().phase == studio_chat.STOPPED
    assert proc.poll() == 0
    bridge.stop()  # a second stop changes nothing
    assert bridge.state().phase == studio_chat.STOPPED
    assert bridge.new_chat() is False


def test_ignore_eof_is_stopped_after_the_shortened_wait_and_its_grandchild_is_gone(
    tmp_path: Path, make_bridge: Callable[..., Any]
) -> None:
    """**Validates: Requirements 31.9, 30.2**"""
    bridge, start, transcript, _paths = launch(tmp_path, make_bridge, "ignore_eof", exit_wait_s=0.5)
    assert bridge.wait_for(lambda s: s.available, 15)
    assert wait_until(lambda: any("child_pid" in e for e in read_transcript(transcript)), 10)
    child = next(e["child_pid"] for e in read_transcript(transcript) if "child_pid" in e)
    proc = start.processes[0]
    assert pid_alive(child) and proc.poll() is None
    begun = time.monotonic()
    bridge.stop()
    elapsed = time.monotonic() - begun
    assert 0.5 - CLOCK_TOLERANCE_S <= elapsed < 8  # the shortened wait was waited (within the clock's tick)
    assert proc.poll() is not None and proc.poll() != 0
    assert wait_until(lambda: not pid_alive(child), 5), "the grandchild still runs"


def test_a_console_close_uses_the_shorter_wait(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 30.1**: 3 s instead of 10 s after a Windows console close event."""
    bridge, start, _transcript, _paths = launch(
        tmp_path, make_bridge, "ignore_eof", exit_wait_s=6.0, exit_wait_console_s=0.3
    )
    assert bridge.wait_for(lambda s: s.available, 15)
    begun = time.monotonic()
    bridge.stop(console_close=True)
    assert time.monotonic() - begun < 5
    assert start.processes[0].poll() is not None


def test_closing_during_a_turn_cancels_it_and_ends_it_as_lost(
    tmp_path: Path, make_bridge: Callable[..., Any]
) -> None:
    """**Validates: Requirements 30.1**: step 2 of Closing chat; the prompt's answer is not waited for."""
    bridge, _start, _transcript, _paths = launch(tmp_path, make_bridge, "cancel_ignored", exit_wait_s=0.5)
    assert bridge.wait_for(lambda s: s.available, 15)
    assert bridge.send("message", None, "go").ok
    assert wait_until(lambda: [m for m in bridge.transcript() if m.role == "kiro"][-1].text == "Working", 10)
    bridge.stop()
    reply = [m for m in bridge.transcript() if m.role == "kiro"][-1]
    assert reply.status == studio_chat.LOST and reply.note == studio_chat.LOST_NOTE
    assert bridge.state().phase == studio_chat.STOPPED
    assert _start.processes[0].poll() is not None


def test_a_failed_chat_stops_the_process_that_still_runs(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 30.2**: entering SignedOut ends the Chat_Process (here it ends on its closed input)."""
    bridge, start, _transcript, _paths = launch(tmp_path, make_bridge, "signed_out")
    assert bridge.wait_for(lambda s: s.phase == studio_chat.SIGNED_OUT, 15)
    assert wait_until(lambda: start.processes[0].poll() is not None, 10)


def test_a_second_server_start_begins_a_fresh_conversation_and_keeps_the_history(tmp_path: Path) -> None:
    """**Validates: Requirements 31.11, 30.4, 30.8**

    Two server starts on one repository with the stand-in: the second sends ``session/new`` (never a load of the
    earlier session), starts another Conversation with the "New chat" line, and the Packs' History is kept.
    """
    from chat_harness import StandInStart, found_cli, received
    from studio_app import attach_chat
    from studio_harness import PASSES_TEXT, running, write_pack

    root = tmp_path / "repo"
    write_pack(root, "OB1_cup", report=PASSES_TEXT, stl="part.stl")
    history = root / "packs" / "OB1_cup" / "history"
    transcripts = [tmp_path / "first.jsonl", tmp_path / "second.jsonl"]
    runs: list[tuple[str, int, str]] = []
    first_log = b""
    for index, transcript in enumerate(transcripts):
        with running(root) as env:
            bridge = attach_chat(
                env.app, start_process=StandInStart("stream", transcript), find_cli=found_cli,
                deadlines=fast_deadlines(),
            )
            bridge.start()
            assert bridge.wait_for(lambda s: s.available, 20)
            status, body, _ = env.ask("POST", "/api/chat/send", {"kind": "message", "text": "hello"})
            assert status == 202, body
            assert bridge.wait_for(lambda s: s.phase == studio_chat.READY and not s.spinner, 20)
            first_line = bridge.transcript()[0]
            runs.append((bridge.conversation.id, len(bridge.transcript()), first_line.text))
        if index == 0:
            first_log = (history / "history.jsonl").read_bytes()
    assert runs[0][0] != runs[1][0]
    assert runs[0][2] == runs[1][2] == studio_chat.NEW_CHAT_LINE
    for transcript in transcripts:
        methods = [m.get("method") for m in received(transcript)]
        assert methods.count("session/new") == 1 and "session/load" not in methods
        assert methods.count("initialize") == 1
    assert (history / "history.jsonl").read_bytes().startswith(first_log) and first_log
    assert (history / "v0001.json").is_file()
