"""The Live_Check harness's wire observer: structured fields in its log, never a text (Requirements 23.10, 30.7)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import studio_chat
from chat_harness import (
    SESSION,
    StandInStart,
    answer_prompt,
    chunk_update,
    completion_update,
    credit,
    drain,
    fast_deadlines,
    found_cli,
    paths_for,
    permission_request,
    ready_fake,
    wait_until,
)
from live_check import LiveCheckObserver


def _lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_the_stand_in_traffic_is_logged_as_fields_and_never_as_text(
    tmp_path: Path, make_bridge: Callable[..., studio_chat.ChatBridge]
) -> None:
    """**Validates: Requirements 23.10, 30.7**: the marker is in the prompt and in the log's source, not in the log."""
    marker = "MARK" + uuid.uuid4().hex
    log = tmp_path / "wire.log"
    observer = LiveCheckObserver(log)
    bridge = make_bridge(
        paths_for(tmp_path / "repo"),
        start_process=StandInStart("stream", tmp_path / "transcript.jsonl"),
        find_cli=found_cli,
        deadlines=fast_deadlines(),
        wire_observer=observer,
    )
    bridge.start()
    assert bridge.wait_for(lambda s: s.available, 20)
    assert bridge.send("message", None, f"{marker} please").ok
    assert bridge.wait_for(lambda s: s.phase == studio_chat.READY and bool(bridge.transcript()[-1].credits), 20)
    bridge.stop()
    raw = log.read_text(encoding="utf-8")
    assert marker not in raw and "Hello" not in raw
    entries = _lines(log)
    methods = [e.get("method") for e in entries if e["dir"] == "out"]
    assert methods[:3] == ["initialize", "session/new", "session/set_config_option"]
    assert all({"time", "dir", "kind"} <= set(e) for e in entries)
    new_answer = next(e for e in entries if e["dir"] == "in" and "presetStores" in e)
    assert [s["scope"] for s in new_answer["presetStores"]] == ["user", "workspace"]
    assert [s["count"] for s in new_answer["presetStores"]] == [0, 0]
    assert any(e.get("autopilotSet") == "off" for e in entries)
    assert any(e.get("autopilot") == ["off"] for e in entries)
    prompt = next(e for e in entries if e.get("method") == "session/prompt")
    assert prompt["textLengths"] == [len(f"{marker} please")]
    chunks = [e for e in entries if e.get("update") == "agent_message_chunk"]
    assert [c["textLength"] for c in chunks] == [5, 5, 5]
    assert any(e.get("stopReason") == "end_turn" for e in entries)
    summaries = next(e for e in entries if e.get("kiroKind") == "turn_completion")
    assert summaries["promptTurnSummaries"][0]["unit"] == "credit"


def test_a_permission_request_and_its_answer_are_logged_by_kind_and_the_texts_by_length(
    tmp_path: Path, fake_process: Callable[..., Any], make_bridge: Callable[..., studio_chat.ChatBridge]
) -> None:
    """**Validates: Requirements 23.10, 30.7**: consent and option kinds, the answer chosen, long strings by length."""
    marker = "MARK" + uuid.uuid4().hex
    log = tmp_path / "wire.log"
    prompts: list[dict[str, Any]] = []
    bridge, proc = ready_fake(
        tmp_path,
        fake_process,
        make_bridge,
        lambda m, p: prompts.append(m) if m["method"] == "session/prompt" else None,
        wire_observer=LiveCheckObserver(log),
    )
    assert bridge.send("message", None, marker).ok
    assert wait_until(lambda: len(prompts) == 1)
    proc.send(chunk_update(f"{marker} reply"))
    proc.send(permission_request("p1", "fs_write", "packs/OB1_x/design.json"))
    proc.send(permission_request("p2", "shell", "git push " + marker * 3))
    proc.send(completion_update("t1", [credit(0.02)]))
    assert drain(bridge, proc)
    answer_prompt(proc, prompts[0])
    assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 5)
    bridge.stop()
    raw = log.read_text(encoding="utf-8")
    assert marker not in raw
    entries = _lines(log)
    asked = [e for e in entries if e.get("method") == "session/request_permission"]
    assert [e["optionKinds"] for e in asked] == [["allow_once", "allow_always", "reject_once", "reject_always"]] * 2
    assert asked[0]["consent"] == {"capability": "fs_write", "resource": "packs/OB1_x/design.json"}
    assert "characters" in asked[1]["consent"]["resource"]  # a long resource is logged by its length
    answers = [e for e in entries if e["dir"] == "out" and "answer" in e]
    assert [a["answer"]["optionKind"] for a in answers] == ["allow_once", "reject_once"]
    assert SESSION not in raw  # the session id is logged by its length only


def test_the_log_starts_empty_and_is_rewritten_at_each_run(tmp_path: Path) -> None:
    """**Validates: Requirement 23.10**"""
    log = tmp_path / "logs" / "wire.log"
    first = LiveCheckObserver(log)
    first("out", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert len(_lines(log)) == 1
    LiveCheckObserver(log)
    assert log.read_text(encoding="utf-8") == ""
