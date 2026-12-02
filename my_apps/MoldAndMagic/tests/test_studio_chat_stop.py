"""Stop: property 52 and the examples of Requirements 31.3 and 31.8."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import studio_chat
from chat_harness import (
    answer_prompt,
    chunk_update,
    drain,
    fake_bridge,
    launch,
    permission_request,
    received,
    wait_until,
)
from hypothesis import given, settings
from hypothesis import strategies as st
from studio_permissions import decide


def _answers(proc: Any) -> list[dict[str, Any]]:
    """The bridge's answers to the process's requests (messages with an id and no method)."""
    return [m for m in proc.received if "method" not in m]


def _prompts(proc: Any) -> list[dict[str, Any]]:
    return [m for m in proc.received if m.get("method") == "session/prompt"]


def _cancels(proc: Any) -> list[dict[str, Any]]:
    return [m for m in proc.received if m.get("method") == "session/cancel"]


CANCELLED = {"outcome": {"outcome": "cancelled"}}


@settings(max_examples=25, deadline=None)
@given(before=st.integers(0, 3), after=st.integers(0, 3), hold=st.booleans(), ending=st.sampled_from(["cancelled", "end_turn"]))
def test_p52_stop_cancels_every_pending_permission_and_the_turn(
    before: int, after: int, hold: bool, ending: str
) -> None:
    """**Validates: Requirements 29.3, 31.3**

    Property 52. With ``hold`` the decisions wait (so requests before Stop are still pending when Stop comes);
    without it they are answered at once.
    """
    release = threading.Event()
    if not hold:
        release.set()

    deciding = threading.Event()

    def waiting_decide(params: Any, paths: Any) -> Any:
        deciding.set()
        release.wait(10)
        return decide(params, paths)

    with fake_bridge(decide_fn=waiting_decide) as (bridge, proc):
        assert bridge.send("message", None, "go").ok
        assert wait_until(lambda: len(_prompts(proc)) == 1)
        ids = iter(range(100, 200))
        pre = [next(ids) for _ in range(before)]
        # The reader stops at the first held decision, so only one request can be pending at a time.
        for rid in pre[: (1 if hold else before)]:
            proc.send(permission_request(rid, "fs_write", "packs/OB1_x/design.json"))
        if hold:
            assert before == 0 or deciding.wait(5)  # the first request is being decided
        else:
            assert drain(bridge, proc)
        assert bridge.stop_turn() is True
        assert bridge.stop_turn() is True  # a second Stop sends nothing more
        assert bridge.state().phase == studio_chat.CANCELLING
        release.set()
        late = [next(ids) for _ in range(after)]
        assert wait_until(lambda: len(_cancels(proc)) == 1)
        for rid in late:
            proc.send(permission_request(rid, "fs_write", "packs/OB1_x/design.json"))
        assert drain(bridge, proc)
        answers: dict[Any, list[Any]] = {}
        for message in _answers(proc):
            if message.get("id") in set(pre[: (1 if hold else before)] + late):
                answers.setdefault(message["id"], []).append(message["result"])
        for rid in late:
            assert answers[rid] == [CANCELLED]  # arriving while Cancelling: cancelled
        for rid in pre[: (1 if hold else before)]:
            assert len(answers[rid]) == 1  # answered exactly once
            if hold:
                assert answers[rid] == [CANCELLED]  # pending at Stop: cancelled, the later decision is dropped
        assert len(_cancels(proc)) == 1
        answer_prompt(proc, _prompts(proc)[0], ending)
        assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 5)
        reply = [m for m in bridge.transcript() if m.role == "kiro"][-1]
        assert reply.status == (studio_chat.STOPPED_TURN if ending == "cancelled" else studio_chat.COMPLETE)
        if ending == "cancelled":
            assert reply.note == "Stopped"
        assert len(_cancels(proc)) == 1


def test_stop_without_a_turn_is_refused() -> None:
    with fake_bridge() as (bridge, _proc):
        assert bridge.stop_turn() is False


# --- Examples of Requirements 31.3 and 31.8 --------------------------------------------------------------------------


def test_stop_pending_answers_both_requests_cancelled_and_sends_one_cancel(
    tmp_path: Path, make_bridge: Callable[..., Any]
) -> None:
    """**Validates: Requirements 31.3, 29.3, 29.4**"""
    release = threading.Event()
    seen: list[str] = []

    def waiting_decide(params: Any, paths: Any) -> Any:
        seen.append("decide")
        release.wait(10)
        return decide(params, paths)

    bridge, _start, transcript, _paths = launch(tmp_path, make_bridge, "stop_pending", decide_fn=waiting_decide)
    assert bridge.wait_for(lambda s: s.available, 15)
    assert bridge.send("message", None, "go").ok
    assert wait_until(lambda: bool(seen), 10)  # perm-1 is pending, its decision waits
    assert bridge.stop_turn()
    assert bridge.state().phase == studio_chat.CANCELLING
    assert wait_until(lambda: any(m.get("method") == "session/cancel" for m in received(transcript)), 10)
    release.set()  # perm-1's decision is ready now, after it was answered: it is dropped
    assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 15)
    messages = received(transcript)
    answers = {m["id"]: m["result"] for m in messages if "method" not in m and "result" in m and str(m["id"]).startswith("perm")}
    assert answers == {"perm-1": CANCELLED, "perm-2": CANCELLED}
    assert [m.get("method") for m in messages].count("session/cancel") == 1
    reply = [m for m in bridge.transcript() if m.role == "kiro"][-1]
    assert reply.status == studio_chat.STOPPED_TURN and reply.note == "Stopped"
    assert [m for m in bridge.transcript() if m.role == "action"] == []  # no decision was shown for a cancelled request


def test_cancel_ignored_is_stopped_after_the_shortened_wait(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.8, 29.4**"""
    bridge, start, _transcript, _paths = launch(
        tmp_path, make_bridge, "cancel_ignored", cancel_s=0.5, exit_wait_s=0.5
    )
    assert bridge.wait_for(lambda s: s.available, 15)
    assert bridge.send("message", None, "go").ok
    assert wait_until(lambda: [m for m in bridge.transcript() if m.role == "kiro"][-1].text == "Working", 10)
    assert bridge.stop_turn()
    assert bridge.wait_for(lambda s: s.phase == studio_chat.FAILED, 10)
    state = bridge.state()
    assert state.reason == studio_chat.CANCEL_TIMEOUT and state.line == studio_chat.FAILED_LINES[studio_chat.CANCEL_TIMEOUT]
    reply = [m for m in bridge.transcript() if m.role == "kiro"][-1]
    assert reply.status == studio_chat.LOST and reply.note == studio_chat.FAILED_LINES[studio_chat.CANCEL_TIMEOUT]
    assert wait_until(lambda: start.processes[0].poll() is not None, 10)


def test_autopilot_on_during_a_turn_cancels_it_and_turns_autopilot_off_again(
    tmp_path: Path, make_bridge: Callable[..., Any]
) -> None:
    """**Validates: Requirements 31.8, 27.2**"""
    bridge, _start, transcript, _paths = launch(tmp_path, make_bridge, "autopilot_on")
    assert bridge.wait_for(lambda s: s.available, 15)
    assert bridge.send("message", None, "go").ok
    assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 15)
    messages = received(transcript)
    methods = [m.get("method") for m in messages]
    assert methods.count("session/cancel") == 1
    options = [m for m in messages if m.get("method") == "session/set_config_option"]
    assert len(options) == 2 and all(m["params"] == {"sessionId": options[0]["params"]["sessionId"], "configId": "autopilot", "value": "off"} for m in options)
    reply = [m for m in bridge.transcript() if m.role == "kiro"][-1]
    assert reply.status == studio_chat.STOPPED_TURN
    phases = [e.data["phase"] for e in bridge.conversation.events if e.kind == "state"]
    assert "resecuring" in phases and phases[-1] == "ready"
    assert bridge.state().available


def test_a_chunk_after_stop_still_reaches_the_reply() -> None:
    """**Validates: Requirements 29.3**: the Turn runs until its answer arrives."""
    with fake_bridge() as (bridge, proc):
        assert bridge.send("message", None, "go").ok
        assert wait_until(lambda: len(_prompts(proc)) == 1)
        assert bridge.stop_turn()
        proc.send(chunk_update("tail"))
        assert drain(bridge, proc)
        assert [m for m in bridge.transcript() if m.role == "kiro"][-1].text == "tail"
        assert bridge.send("message", None, "again").code == "turn_running"
