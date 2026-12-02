"""Turns of the Chat_Bridge: properties 49, 50, 51 and 55, and the examples of Requirements 31.2, 31.4 and 31.12."""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import studio_chat
from chat_harness import (
    SESSION,
    OPS,
    answer_prompt,
    chunk_update,
    completion_update,
    credit,
    drain,
    fake_bridge,
    info_update,
    launch,
    read_transcript,
    ready_fake,
    received,
    run_ops,
    wait_until,
)
from conftest import FakeProcess
from hypothesis import given, settings
from hypothesis import strategies as st

NOISE: dict[str, dict[str, Any]] = {
    "turn_end": info_update({"kind": "turn_end", "turnId": "t", "stopReason": "end_turn"}),
    "turn_completion": completion_update("t", [credit(0.1)]),
    "unknown": {"method": "session/update", "params": {"sessionId": SESSION, "update": {"sessionUpdate": "future"}}},
    "plan": {"method": "session/update", "params": {"sessionId": SESSION, "update": {"sessionUpdate": "plan"}}},
    "foreign": chunk_update("FOREIGN", session="sess_other"),
    "kiro_method": {"method": "_kiro/thing", "params": {"a": 1}},
    "image": chunk_update("x", **{"content": {"type": "image", "data": "AAAA"}}),
}


def _prompts(proc: FakeProcess) -> list[dict[str, Any]]:
    return [m for m in proc.received if m.get("method") == "session/prompt"]


def _reply(bridge: studio_chat.ChatBridge) -> studio_chat.Message:
    return [m for m in bridge.transcript() if m.role == "kiro"][-1]


def _done_events(bridge: studio_chat.ChatBridge) -> list[Any]:
    return [e for e in bridge.conversation.events if e.kind == "done"]


# --- Property 50 -----------------------------------------------------------------------------------------------------

ENDINGS = ["end_turn", "cancelled", "max_tokens", "max_turn_requests", "refusal", "weird", "error", "auth", "lost"]
EXPECTED_FINAL = {
    "end_turn": studio_chat.COMPLETE,
    "cancelled": studio_chat.STOPPED_TURN,
    "max_tokens": studio_chat.CUT_SHORT,
    "max_turn_requests": studio_chat.CUT_SHORT,
    "refusal": studio_chat.CUT_SHORT,
    "weird": studio_chat.CUT_SHORT,
    "error": studio_chat.FAILED_TURN,
    "auth": studio_chat.FAILED_TURN,
    "lost": studio_chat.LOST,
}


@settings(max_examples=30, deadline=None)
@given(updates=st.lists(st.sampled_from(sorted(NOISE)), max_size=5), ending=st.sampled_from(ENDINGS))
def test_p50_every_turn_ends_exactly_once_on_its_prompt_response(updates: list[str], ending: str) -> None:
    """**Validates: Requirements 25.8, 25.9, 25.10, 25.12, 28.6**

    Property 50.
    """
    with fake_bridge() as (bridge, proc):
        sent = bridge.send("message", None, "hello")
        assert sent.ok and bridge.state().phase == studio_chat.IN_TURN
        assert wait_until(lambda: len(_prompts(proc)) == 1)
        for name in updates:
            proc.send(NOISE[name])
        assert drain(bridge, proc)
        turn = bridge.current_turn
        assert turn is not None and turn.final is None  # no update ends the Turn
        assert _done_events(bridge) == []
        before = len(proc.received)
        refused = bridge.send("message", None, "second")
        assert not refused.ok and refused.code == "turn_running"
        assert len(proc.received) == before  # nothing was written
        prompt = _prompts(proc)[0]
        if ending == "error":
            proc.send({"id": prompt["id"], "error": {"code": -32603, "message": "boom"}})
        elif ending == "auth":
            proc.send({"id": prompt["id"], "error": {"code": -32000, "message": "Authentication required. Not in."}})
        elif ending == "lost":
            proc.exit(1)
        else:
            answer_prompt(proc, prompt, ending)
        assert wait_until(lambda: bridge.current_turn is None)
        assert len(_done_events(bridge)) == 1
        assert _reply(bridge).status == EXPECTED_FINAL[ending]
        assert bridge.wait_for(lambda s: s.phase not in (studio_chat.IN_TURN, studio_chat.CANCELLING), 5)
        phase = bridge.state().phase
        if ending == "auth":
            assert phase == studio_chat.SIGNED_OUT and _reply(bridge).note == studio_chat.LINES[studio_chat.SIGNED_OUT]
        elif ending == "lost":
            assert phase == studio_chat.FAILED and bridge.state().reason == studio_chat.EXITED
            assert _reply(bridge).note == studio_chat.LOST_NOTE
        else:
            assert phase == studio_chat.READY
        if phase == studio_chat.READY:
            # A late second answer for the same prompt changes nothing.
            proc.send({"id": prompt["id"], "result": {"stopReason": "end_turn"}})
            assert drain(bridge, proc)
            assert len(_done_events(bridge)) == 1


def test_the_notes_under_a_reply(tmp_path: Path, make_bridge: Callable[..., Any], fake_process: Any) -> None:
    """**Validates: Requirements 25.8, 25.9, 25.10**"""
    prompts: list[dict[str, Any]] = []
    bridge, proc = ready_fake(
        tmp_path, fake_process, make_bridge, lambda m, p: prompts.append(m) if m["method"] == "session/prompt" else None
    )
    notes = {}
    for reason in ("end_turn", "cancelled", "max_tokens"):
        assert bridge.send("message", None, reason).ok
        assert wait_until(lambda: len(prompts) > len(notes))
        answer_prompt(proc, prompts[-1], reason)
        assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 5)
        notes[reason] = _reply(bridge).note
    assert notes == {"end_turn": None, "cancelled": "Stopped", "max_tokens": studio_chat.CUT_SHORT_NOTE}
    assert studio_chat.CUT_SHORT_NOTE == "Kiro's reply was cut short. You can ask Kiro to go on."
    assert bridge.send("message", None, "x").ok
    assert wait_until(lambda: len(prompts) == 4)
    proc.send({"id": prompts[-1]["id"], "error": {"code": -32603, "message": "boom"}})
    assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 5)
    assert _reply(bridge).note == "Kiro could not answer this message. Try again, or click New chat."


# --- Property 51 -----------------------------------------------------------------------------------------------------

_chunk_texts = st.one_of(
    st.text(max_size=8),
    st.sampled_from(["a", "b\n", "\nc", "d\r", "e\r\n", " ", "line\n\n"]),
)
_chunks = st.tuples(_chunk_texts, st.sampled_from(["a", "b", None]))


@settings(max_examples=30, deadline=None)
@given(
    items=st.lists(
        st.one_of(
            _chunks.map(lambda c: ("chunk", c)),
            st.sampled_from(sorted(NOISE)).map(lambda n: ("noise", n)),
        ),
        max_size=12,
    )
)
def test_p51_a_reply_is_its_chunks_in_arrival_order(items: list[tuple[str, Any]]) -> None:
    """**Validates: Requirements 25.7, 25.14**

    Property 51. The model: the concatenation of this session's text chunks, with one blank line where the messageId
    changes and the text so far does not end with a line break.
    """
    expected = ""
    previous: str | None = None
    count = 0
    for kind, value in items:
        if kind != "chunk":
            continue
        text, mid = value
        if not text:
            continue
        if count and mid != previous and expected and not expected.endswith(("\n", "\r")):
            expected += "\n\n"
        expected += text
        previous, count = mid, count + 1
    with fake_bridge() as (bridge, proc):
        assert bridge.send("message", None, "hi").ok
        assert wait_until(lambda: len(_prompts(proc)) == 1)
        for kind, value in items:
            proc.send(chunk_update(value[0], value[1]) if kind == "chunk" else NOISE[value])
        assert drain(bridge, proc)
        assert _reply(bridge).text == expected
        streamed = "".join(e.data["text"] for e in bridge.conversation.events if e.kind == "chunk")
        assert streamed == expected
        answer_prompt(proc, _prompts(proc)[0])
        assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 5)
        assert _reply(bridge).text == expected


def test_chunks_outside_a_turn_are_ignored_and_counted() -> None:
    with fake_bridge() as (bridge, proc):
        proc.send(chunk_update("late"))
        assert drain(bridge, proc)
        assert [m for m in bridge.transcript() if m.role == "kiro"] == []
        assert bridge.ignored_counts()["update:agent_message_chunk_outside_turn"] == 1


# --- Property 55 -----------------------------------------------------------------------------------------------------

_turn_ids = st.one_of(st.sampled_from(["t1", "t2", "t3"]), st.none(), st.integers(0, 3))
_usage = st.one_of(
    st.floats(min_value=-1, max_value=3, allow_nan=False, allow_infinity=False),
    st.sampled_from([0, 1, 2, "0.5", None, True, [1]]),
    st.floats(min_value=0, max_value=0.004),
)
_summary = st.one_of(
    st.fixed_dictionaries({"unit": st.sampled_from(["credit", "token", None, 5]), "usage": _usage}),
    st.fixed_dictionaries({"unit": st.just("credit")}),
    st.just("junk"),
)
_payloads = st.lists(
    st.fixed_dictionaries(
        {
            "kind": st.sampled_from(["turn_completion", "turn_completion", "turn_end"]),
            "turnId": _turn_ids,
            "promptTurnSummaries": st.one_of(st.lists(_summary, max_size=3), st.none(), st.just("x")),
        }
    ),
    max_size=5,
)


def _model_credits(payloads: list[dict[str, Any]]) -> str:
    by_turn: dict[str, float] = {}
    for payload in payloads:
        summaries = payload["promptTurnSummaries"]
        if payload["kind"] != "turn_completion" or not isinstance(payload["turnId"], str):
            continue
        if not isinstance(summaries, list):
            continue
        amounts = [
            float(s["usage"])
            for s in summaries
            if isinstance(s, dict)
            and s.get("unit") == "credit"
            and isinstance(s.get("usage"), (int, float))
            and not isinstance(s.get("usage"), bool)
            and s["usage"] >= 0
        ]
        if amounts:
            by_turn[payload["turnId"]] = math.fsum(amounts)
    if not by_turn:
        return "credits not reported"
    total = math.fsum(by_turn.values())
    return "less than 0.01 credits" if 0 < total < 0.005 else f"{total:.2f} credits"


@settings(max_examples=30, deadline=None)
@given(payloads=_payloads)
def test_p55_the_credits_line_is_the_sum_of_the_credit_summaries(payloads: list[dict[str, Any]]) -> None:
    """**Validates: Requirements 29.5, 29.6, 31.12**

    Property 55, through the bridge and through the pure function.
    """
    expected = _model_credits(payloads)
    assert studio_chat.credits_line(payloads) == expected
    with fake_bridge() as (bridge, proc):
        assert bridge.send("message", None, "hi").ok
        assert wait_until(lambda: len(_prompts(proc)) == 1)
        for payload in payloads:
            proc.send(info_update(payload))
        assert drain(bridge, proc)
        answer_prompt(proc, _prompts(proc)[0])
        assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 5)
        assert _reply(bridge).credits == expected
        done = _done_events(bridge)[0]
        assert done.data["credits"] == expected


def test_credits_examples() -> None:
    """**Validates: Requirements 29.5, 29.6**"""
    assert studio_chat.credits_line([completion_update("a", [credit(0.0382)])["params"]["update"]["_meta"]["kiro"]]) == (
        "0.04 credits"
    )
    one = {"kind": "turn_completion", "turnId": "a", "promptTurnSummaries": [credit(0.1), credit(0.2), credit(5, "token")]}
    again = {"kind": "turn_completion", "turnId": "a", "promptTurnSummaries": [credit(0.5)]}
    other = {"kind": "turn_completion", "turnId": "b", "promptTurnSummaries": [credit(0.25, "credit")]}
    assert studio_chat.credits_line([one]) == "0.30 credits"
    assert studio_chat.credits_line([one, again]) == "0.50 credits"  # a repeated turnId replaces its value
    assert studio_chat.credits_line([one, other]) == "0.55 credits"
    assert studio_chat.credits_line([{**one, "promptTurnSummaries": [credit(0.004)]}]) == "less than 0.01 credits"
    assert studio_chat.credits_line([{**one, "promptTurnSummaries": [credit(0)]}]) == "0.00 credits"
    assert studio_chat.credits_line([]) == "credits not reported"


# --- Property 49 -----------------------------------------------------------------------------------------------------


@settings(max_examples=15, deadline=None)
@given(ops=st.lists(st.sampled_from(list(OPS)), min_size=1, max_size=10))
def test_p49_one_conversation_has_one_chat_process(ops: list[str]) -> None:
    """**Validates: Requirements 25.1, 25.5, 25.6, 30.6**

    Property 49.
    """
    procs, seen = run_ops(ops)
    assert len(seen) == len(procs)  # one Chat_Process for each Conversation
    for proc in procs:
        methods = [m.get("method") for m in proc.received]
        assert methods.count("session/new") <= 1 and methods.count("initialize") <= 1
        assert proc.exit_code is not None  # every Chat_Process was ended, none left behind


def test_each_conversation_starts_one_process_and_prompts_go_to_it(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 25.1, 25.5, 25.6, 30.6**"""
    from chat_harness import fast_deadlines, found_cli, paths_for, turn_responder

    procs: list[FakeProcess] = []

    def on_prompt(message: dict[str, Any], proc: Any) -> None:
        if message["method"] == "session/prompt":
            answer_prompt(proc, message)

    def start(argv: Any, cwd: str) -> FakeProcess:
        procs.append(FakeProcess(turn_responder(on_prompt)))
        return procs[-1]

    bridge = make_bridge(paths_for(tmp_path / "repo"), start_process=start, find_cli=found_cli, deadlines=fast_deadlines())
    bridge.start()
    conversations: list[str] = []
    for round_number in range(3):
        assert bridge.wait_for(lambda s: s.available, 10)
        conversations.append(bridge.conversation.id)
        assert bridge.send("message", None, f"m{round_number}").ok
        assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 5)
        if round_number < 2:
            assert bridge.new_chat()
            assert wait_until(lambda: bridge.conversation.id != conversations[-1], 10)
    assert len(set(conversations)) == 3 and len(procs) == 3
    for proc in procs:
        methods = [m["method"] for m in proc.received if "method" in m]
        assert methods.count("session/new") == 1 and methods.count("session/prompt") == 1


# --- Examples of Requirements 31.2, 31.4 and 31.12 -----------------------------------------------------------------


def test_stream_chunks_in_order_end_turn_and_credits(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.2, 31.12, 25.7**"""
    bridge, _start, transcript, _paths = launch(tmp_path, make_bridge, "stream")
    assert bridge.wait_for(lambda s: s.available, 15)
    sent = bridge.send("message", None, "hello kiro")
    assert sent.ok and sent.turn == 1
    assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 15)
    reply = _reply(bridge)
    assert reply.text == "Hello from Kiro" and reply.status == studio_chat.COMPLETE and reply.note is None
    assert reply.credits == "0.04 credits"
    chunks = [e.data["text"] for e in bridge.conversation.events if e.kind == "chunk"]
    assert chunks == ["Hello", " from", " Kiro"]
    prompt = [m for m in received(transcript) if m.get("method") == "session/prompt"]
    assert len(prompt) == 1
    assert prompt[0]["params"]["prompt"] == [{"type": "text", "text": "hello kiro"}]
    person = [m for m in bridge.transcript() if m.role == "person"]
    assert [m.text for m in person] == ["hello kiro"]
    assert bridge.ignored_counts()["update:future_update_kind"] == 1
    assert bridge.ignored_counts()["update:session_info_update"] == 1  # turn_end never ends a Turn


def test_two_messages_use_one_process_and_one_session(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.2, 25.5, 25.6**"""
    bridge, start, transcript, _paths = launch(tmp_path, make_bridge, "two_messages")
    assert bridge.wait_for(lambda s: s.available, 15)
    for text in ("one", "two"):
        assert bridge.send("message", None, text).ok
        assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 15)
    assert len(start.calls) == 1
    methods = [m.get("method") for m in received(transcript)]
    assert methods.count("session/new") == 1 and methods.count("session/prompt") == 2
    assert [m.text for m in bridge.transcript() if m.role == "kiro"] == ["first", "second"]


def test_no_credits_says_so(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.12, 29.6**"""
    bridge, _start, _transcript, _paths = launch(tmp_path, make_bridge, "no_credits")
    assert bridge.wait_for(lambda s: s.available, 15)
    assert bridge.send("message", None, "hi").ok
    assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 15)
    assert _reply(bridge).credits == "credits not reported"


def test_signed_out_on_prompt_gives_signed_out(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.4, 26.3, 25.10**"""
    bridge, _start, _transcript, _paths = launch(tmp_path, make_bridge, "signed_out_on_prompt")
    assert bridge.wait_for(lambda s: s.available, 15)
    assert bridge.send("message", None, "hi").ok
    assert bridge.wait_for(lambda s: s.phase == studio_chat.SIGNED_OUT, 15)
    state = bridge.state()
    assert "kiro-cli login" in state.line and not state.available
    assert state.buttons == {"make": "copy", "repair": "copy", "change": "copy"}
    reply = _reply(bridge)
    assert reply.status == studio_chat.FAILED_TURN and reply.note == studio_chat.LINES[studio_chat.SIGNED_OUT]


def test_exit_mid_turn_ends_the_turn_as_lost_and_resends_nothing(
    tmp_path: Path, make_bridge: Callable[..., Any]
) -> None:
    """**Validates: Requirements 31.4, 25.12, 25.16**"""
    bridge, start, transcript, _paths = launch(tmp_path, make_bridge, "exit_mid_turn")
    assert bridge.wait_for(lambda s: s.available, 15)
    assert bridge.send("message", None, "hi").ok
    assert bridge.wait_for(lambda s: s.phase == studio_chat.FAILED, 15)
    state = bridge.state()
    assert state.reason == studio_chat.EXITED and state.line == studio_chat.FAILED_LINES[studio_chat.EXITED]
    reply = _reply(bridge)
    assert reply.status == studio_chat.LOST and reply.note == studio_chat.LOST_NOTE and reply.text == "Half"
    assert bridge.current_turn is None
    assert wait_until(lambda: start.processes[0].poll() is not None)
    assert [m.get("method") for m in received(transcript)].count("session/prompt") == 1
    assert len(start.calls) == 1  # nothing was started again by itself


def test_noise_is_skipped_and_answered(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.2, 25.13, 25.14, 25.16**"""
    bridge, _start, transcript, _paths = launch(tmp_path, make_bridge, "noise")
    assert bridge.wait_for(lambda s: s.available, 15)
    assert bridge.send("message", None, "hi").ok
    assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 15)
    reply = _reply(bridge)
    assert reply.text == "Real" and reply.status == studio_chat.COMPLETE and reply.credits == "0.04 credits"
    answers = {m.get("id"): m for m in received(transcript) if "method" not in m}
    assert answers["unk-1"]["error"]["code"] == -32601
    counts = bridge.ignored_counts()
    assert counts["notification:_kiro/memory/syncStatus"] == 1
    assert counts["update:other_session"] >= 1  # the foreign chunk (and the update before `session/new` answered)
    assert "FOREIGN" not in reply.text
    assert [e for e in read_transcript(transcript) if "received_unreadable" in e] == []  # the bridge wrote clean lines
