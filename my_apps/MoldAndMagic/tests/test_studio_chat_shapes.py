"""The Chat_Stand_In's scenarios carry the shapes observed from the Kiro_CLI (Requirement 31.15).

The observed shapes are those of ``acp_signed_out.log`` and ``acp_two_turns_summary.log``: the authentication-required
error, ``agent_message_chunk`` text, ``turn_completion`` credit summaries sent before the prompt's response, and the
``presetStores`` entries of the ``session/new`` answer.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from chat_harness import SCENARIO_DIR, SCENARIOS

ALL = sorted(p.name for p in SCENARIO_DIR.glob("*.json"))


def _load(name: str) -> list[dict[str, Any]]:
    data = json.loads((SCENARIO_DIR / name).read_text(encoding="utf-8"))
    assert isinstance(data, list)
    return data


def _steps() -> list[tuple[str, dict[str, Any], int, list[dict[str, Any]]]]:
    """(file, step, index of the step in its rule, all steps of the rule) for every step of every scenario."""
    found = []
    for name in ALL:
        for rule in _load(name):
            steps = rule["do"]
            for index, step in enumerate(steps):
                found.append((name, step, index, steps))
    return found


def _updates(step: dict[str, Any]) -> list[dict[str, Any]]:
    message = step.get("send")
    if isinstance(message, dict) and message.get("method") == "session/update":
        if isinstance(message["params"]["sessionId"], str):
            return []  # the `noise` scenario's update for another session
        assert message["params"]["sessionId"] == {"$session": True}
        return [message["params"]["update"]]
    return []


def test_one_scenario_file_for_each_row_of_the_table() -> None:
    assert ALL == sorted(f"{name}.json" for name in SCENARIOS)


@pytest.mark.parametrize("name", ALL)
def test_every_rule_is_well_formed(name: str) -> None:
    known = {"reply", "error", "send", "wait", "await", "raw", "spawn_child", "exit", "ignore_eof"}
    for rule in _load(name):
        assert set(rule) <= {"on", "do", "nth"}
        assert isinstance(rule["on"], str) and isinstance(rule["do"], list)
        for step in rule["do"]:
            assert len(step) == 1 and set(step) <= known


def test_authentication_required_error_has_code_and_message() -> None:
    errors = [step["error"] for _, step, _, _ in _steps() if "error" in step and step["error"]["code"] == -32000]
    assert errors, "no scenario sends the authentication-required error"
    for error in errors:
        assert error["code"] == -32000
        assert error["message"].startswith("Authentication required. Not logged in.")
    assert {n for n, s, _, _ in _steps() if "error" in s and s["error"]["code"] == -32000} == {
        "signed_out.json",
        "signed_out_on_prompt.json",
    }


def test_agent_message_chunks_hold_text_content() -> None:
    chunks = [u for _, s, _, _ in _steps() for u in _updates(s) if u["sessionUpdate"] == "agent_message_chunk"]
    assert chunks
    for update in chunks:
        assert update["content"]["type"] == "text"
        assert isinstance(update["content"]["text"], str)


def test_turn_completion_carries_credit_summaries_before_the_response() -> None:
    seen = 0
    for name, step, index, steps in _steps():
        for update in _updates(step):
            kiro = update.get("_meta", {}).get("kiro", {})
            if kiro.get("kind") != "turn_completion":
                continue
            seen += 1
            summaries = kiro["promptTurnSummaries"]
            assert summaries and all(s["unit"] == "credit" and isinstance(s["usage"], float) for s in summaries)
            assert isinstance(kiro["turnId"], str)
            replies = [i for i, other in enumerate(steps) if "reply" in other]
            assert replies and index < replies[-1], f"{name}: turn_completion must come before the response"
    assert seen >= 4


def test_session_new_answers_hold_preset_stores_with_scope_file_and_read() -> None:
    results = []
    for name in ALL:
        for rule in _load(name):
            if rule["on"] != "session/new":
                continue
            for step in rule["do"]:
                if "reply" in step:
                    results.append((name, step["reply"]))
    assert len(results) >= 12
    for name, result in results:
        assert result["sessionId"] == {"$session": True}
        ids = [o["id"] for o in result["configOptions"]]
        assert "autopilot" in ids
        kiro = result["_meta"].get("kiro")
        if name == "presets_missing.json":
            assert kiro is None
            continue
        for store in kiro["presetStores"]:
            assert isinstance(store["scope"], str) and isinstance(store["file"], str)
            assert isinstance(store["read"], dict) and isinstance(store["read"]["ok"], bool)
            if store["read"]["ok"]:
                assert isinstance(store["read"]["presets"], list)


def test_stream_has_both_stores_and_autopilot_on() -> None:
    rule = next(r for r in _load("stream.json") if r["on"] == "session/new")
    reply = next(s["reply"] for s in rule["do"] if "reply" in s)
    assert [s["scope"] for s in reply["_meta"]["kiro"]["presetStores"]] == ["user", "workspace"]
    autopilot = next(o for o in reply["configOptions"] if o["id"] == "autopilot")
    assert autopilot["currentValue"] == "on"
    assert rule["do"][0]["send"]["params"]["update"]["sessionUpdate"] == "config_option_update"
