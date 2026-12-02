"""Property 56: a reloaded page rebuilds the same transcript, and the poll's timing."""

from __future__ import annotations

import threading
import time
from typing import Any
from unittest import mock

import studio_chat
from chat_harness import (
    answer_prompt,
    chunk_update,
    drain,
    fake_bridge,
    permission_request,
    wait_until,
)
from hypothesis import given, settings
from hypothesis import strategies as st

OPS = st.sampled_from(["send", "chunk", "chunk2", "perm_ok", "perm_no", "end", "noise"])


def apply_event(transcript: list[dict[str, Any]], event: dict[str, Any]) -> list[dict[str, Any]]:
    """What the page does with one event (the reducer of `studio-chat.js`, in Python)."""
    kind = event["type"]
    if kind == "message":
        transcript.append(dict(event["message"]))
    elif kind == "action":
        transcript.append(
            {"id": event["message"], "role": "action", "text": event["text"], "allowed": event["allowed"]}
        )
    elif kind == "chunk":
        for message in transcript:
            if message["id"] == event["message"]:
                message["text"] += event["text"]
    elif kind == "done":
        for message in transcript:
            if message["id"] == event["message"]:
                message.update(status=event["status"], note=event["note"], credits=event["credits"])
    return transcript


def rebuild(answer: dict[str, Any], page: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The page's transcript after it applies a poll answer to its transcript so far."""
    if answer["snapshot"] is not None:
        return [dict(m) for m in answer["snapshot"]["messages"]]
    for event in answer["events"]:
        apply_event(page, event)
    return page


def _run(bridge: Any, proc: Any, prompts: list[dict[str, Any]], ops: list[str]) -> None:
    for index, op in enumerate(ops):
        if op == "send":
            before = len(prompts)
            if bridge.send("message", None, f"m{index}").ok:
                assert wait_until(lambda want=before + 1: len(prompts) == want)
        elif op in ("chunk", "chunk2"):
            proc.send(chunk_update(f"t{index} ", "a" if op == "chunk" else "b"))
        elif op in ("perm_ok", "perm_no"):
            resource = "packs/OB1_x/a.json" if op == "perm_ok" else "outside/a.json"
            proc.send(permission_request(f"p{index}", "fs_write", resource))
        elif op == "end" and prompts:
            answer_prompt(proc, prompts[-1])
        else:
            proc.send({"method": "_kiro/noise", "params": {}})
        assert drain(bridge, proc)


@settings(max_examples=20, deadline=None)
@given(ops=st.lists(OPS, max_size=12), cursor=st.one_of(st.none(), st.integers(0, 80), st.just("foreign")))
def test_p56_a_reloaded_page_rebuilds_the_same_transcript(ops: list[str], cursor: Any) -> None:
    """**Validates: Requirements 30.5**

    Property 56: applying the answer for a cursor to the page's transcript at that cursor gives the transcript
    that applying every event from the start gives, the streaming reply included.
    """
    prompts: list[dict[str, Any]] = []
    with fake_bridge(lambda m, p: prompts.append(m) if m["method"] == "session/prompt" else None) as (bridge, proc):
        _run(bridge, proc, prompts, ops)
        conversation = bridge.conversation.id
        everything = bridge.poll(conversation, 0, wait_s=0.01)
        assert everything["snapshot"] is None
        full: list[dict[str, Any]] = []
        for event in everything["events"]:
            apply_event(full, event)
        latest = everything["next"] - 1
        if cursor == "foreign":
            ask_conversation, ask_after, page = "another-conversation", latest, []
        elif cursor is None:
            ask_conversation, ask_after, page = conversation, None, []
        else:
            ask_conversation, ask_after = conversation, cursor
            page = []
            for event in everything["events"]:
                if event["seq"] <= cursor:
                    apply_event(page, event)
        answer = bridge.poll(ask_conversation, ask_after, wait_s=0.01)
        assert answer["conversation"] == conversation and answer["next"] == everything["next"]
        valid = isinstance(ask_after, int) and 0 <= ask_after <= latest and ask_conversation == conversation
        assert (answer["snapshot"] is None) is valid
        assert rebuild(answer, page) == full
        assert full == [studio_chat.message_wire(m) for m in bridge.transcript()]


def test_a_cursor_older_than_the_kept_events_gets_a_snapshot_with_the_streaming_reply() -> None:
    """**Validates: Requirements 30.5**"""
    prompts: list[dict[str, Any]] = []
    with mock.patch.object(studio_chat, "MAX_EVENTS", 6):
        with fake_bridge(lambda m, p: prompts.append(m) if m["method"] == "session/prompt" else None) as (bridge, proc):
            assert bridge.send("message", None, "hi").ok
            assert wait_until(lambda: len(prompts) == 1)
            for index in range(20):
                proc.send(chunk_update(f"{index};"))
            assert drain(bridge, proc)
            conversation = bridge.conversation.id
            old = bridge.poll(conversation, 1, wait_s=0.01)
            assert old["snapshot"] is not None and old["events"] == []
            reply = [m for m in old["snapshot"]["messages"] if m["role"] == "kiro"][0]
            assert reply["status"] == "streaming" and reply["text"] == "".join(f"{i};" for i in range(20))
            recent = bridge.poll(conversation, old["next"] - 3, wait_s=0.01)
            assert recent["snapshot"] is None and len(recent["events"]) == 2


def test_poll_answers_at_once_when_events_exist_and_waits_when_none() -> None:
    """**Validates: Requirements 25.7**"""
    with fake_bridge() as (bridge, proc):
        conversation = bridge.conversation.id
        first = bridge.poll(conversation, 0, wait_s=5)
        assert first["events"] and first["snapshot"] is None
        latest = first["next"] - 1
        begun = time.monotonic()
        empty = bridge.poll(conversation, latest, wait_s=0.3)
        assert empty["events"] == [] and 0.25 <= time.monotonic() - begun < 2
        # A new event wakes a waiting poll, and the poll gathers a little more before it answers.
        answers: list[dict[str, Any]] = []
        waiter = threading.Thread(target=lambda: answers.append(bridge.poll(conversation, latest, wait_s=5, gather_s=0.2)))
        begun = time.monotonic()
        waiter.start()
        time.sleep(0.2)
        assert bridge.send("message", None, "x").ok
        waiter.join(5)
        assert answers and time.monotonic() - begun < 3
        assert {e["type"] for e in answers[0]["events"]} >= {"message"}
        assert proc.exit_code is None


def test_a_poll_with_a_bad_cursor_is_a_snapshot() -> None:
    with fake_bridge() as (bridge, _proc):
        conversation = bridge.conversation.id
        for after in (None, -1, 10**6, True):
            answer = bridge.poll(conversation, after, wait_s=0.01)  # type: ignore[arg-type]
            assert answer["snapshot"] is not None
        assert bridge.poll(None, None, wait_s=0.01)["snapshot"] is not None
        state = bridge.poll(None, None, wait_s=0.01)["state"]
        assert state["phase"] == "ready" and state["offer"] == {"send": True, "stop": False, "newChat": "New chat"}
        assert state["fix"] is None and state["reason"] is None and state["buttons"]["make"] == "send"
