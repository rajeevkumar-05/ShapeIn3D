"""Property 45: every chat line is a Plain_Message."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import studio_chat
from chat_harness import SCENARIO_DIR
from studio_paths import StudioPaths
from studio_permissions import SUFFIX, decide

#: A traceback, an exception name, an HTTP status code, raw JSON or a Python value is not a plain message.
_NOT_PLAIN = re.compile(r"Traceback|Exception|\b\w+Error\b|\bHTTP\b|\b[45]\d\d\b|[{}\[\]]|\bNone\b|\bnull\b|\bTrue\b")


def assert_plain(text: str) -> None:
    assert text.strip(), "an empty line"
    assert not _NOT_PLAIN.search(text), text
    assert "\n" not in text


def _all_state_lines() -> list[str]:
    lines = list(studio_chat.LINES.values())
    lines += list(studio_chat.FAILED_LINES.values())
    lines += [line + studio_chat.STARTING_SLOW_SUFFIX for line in [studio_chat.LINES[studio_chat.STARTING]]]
    return lines


def test_state_lines_and_reply_notes_are_plain() -> None:
    """**Validates: Requirements 16.1, 27.7, 27.11**"""
    assert set(studio_chat.FAILED_LINES) == {
        studio_chat.START_FAILED,
        studio_chat.START_TIMEOUT,
        studio_chat.EXITED,
        studio_chat.AUTOPILOT,
        studio_chat.CANCEL_TIMEOUT,
        studio_chat.PROTOCOL,
    }
    notes = [
        studio_chat.STOPPED_NOTE,
        studio_chat.CUT_SHORT_NOTE,
        studio_chat.FAILED_NOTE,
        studio_chat.LOST_NOTE,
        studio_chat.UNREADABLE_ACTION_LINE,
        studio_chat.NO_TURN_SEND_LINE,
        studio_chat.NEW_CHAT_LINE,
        studio_chat.SAVED_RULES_LINE,
        studio_chat.EMPTY_CHANGE_LINE,
        studio_chat.EMPTY_MESSAGE_LINE,
        studio_chat.too_long_line(2001),
        studio_chat.NOT_REPORTED,
    ]
    for line in [*_all_state_lines(), *notes]:
        assert_plain(line)


def test_the_state_of_every_phase_has_a_plain_line() -> None:
    """**Validates: Requirements 16.1**"""
    for phase in (
        studio_chat.IDLE,
        studio_chat.NOT_FOUND,
        studio_chat.STARTING,
        studio_chat.SIGNED_OUT,
        studio_chat.READY,
        studio_chat.IN_TURN,
        studio_chat.CANCELLING,
        studio_chat.RESECURING,
        studio_chat.ENDING,
        studio_chat.STOPPED,
    ):
        assert_plain(studio_chat.LINES[phase])


def _requests(name: str) -> list[dict[str, Any]]:
    steps = json.loads((SCENARIO_DIR / f"{name}.json").read_text(encoding="utf-8"))
    found: list[dict[str, Any]] = []
    for rule in steps:
        for step in rule.get("do", []):
            message = step.get("send")
            if isinstance(message, dict) and message.get("method") == "session/request_permission":
                found.append(message["params"])
    return found


@pytest.mark.parametrize("scenario", ["permissions", "blocks_and_web"])
def test_every_decided_request_has_a_plain_line_and_a_refusal_ends_with_the_hint(
    scenario: str, tmp_path: Path
) -> None:
    """**Validates: Requirements 27.7, 27.11**"""
    root = tmp_path / "repo"
    (root / "packs" / "OB3_aa_holder").mkdir(parents=True)
    paths = StudioPaths.discover(root=root)
    requests = _requests(scenario)
    assert len(requests) >= 8
    allowed = refused = 0
    for params in requests:
        decision = decide(params, paths)
        assert_plain(decision.summary)
        if decision.allowed:
            allowed += 1
        else:
            refused += 1
            assert decision.summary.endswith(SUFFIX)
    assert allowed and refused


def test_unreadable_requests_have_a_plain_refusal() -> None:
    """**Validates: Requirements 27.11**"""
    assert studio_chat.UNREADABLE_ACTION_LINE.endswith(SUFFIX)
