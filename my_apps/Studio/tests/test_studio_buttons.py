"""The three buttons: properties 26, 53 and 54 (button modes, the sent text and the clipboard text)."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import studio_chat
from chat_harness import fake_bridge, ready_fake, wait_until
from hypothesis import given, settings
from hypothesis import strategies as st
from studio_chat import TextRefused, copy_text, message_text

PACKS = st.from_regex(r"OB[1-9][0-9]{0,3}_[a-z0-9_]{1,20}", fullmatch=True)
ALL_PHASES = [
    studio_chat.IDLE,
    studio_chat.NOT_FOUND,
    studio_chat.STARTING,
    studio_chat.SIGNED_OUT,
    studio_chat.READY,
    studio_chat.IN_TURN,
    studio_chat.CANCELLING,
    studio_chat.RESECURING,
    studio_chat.ENDING,
    studio_chat.FAILED,
    studio_chat.STOPPED,
]


def _state(phase: str) -> studio_chat.ChatState:
    return studio_chat.ChatState(
        phase=phase,
        reason="",
        available=phase in studio_chat.AVAILABLE_PHASES,
        line="x",
        spinner=False,
        offer=(),
        fix="",
    )


# --- Property 53 -----------------------------------------------------------------------------------------------------


@given(st.sampled_from(ALL_PHASES))
def test_p53_modes_copy_exactly_when_chat_is_not_available(phase: str) -> None:
    """**Validates: Requirements 11.1, 11.4, 11.5, 28.4, 28.6**

    Property 53: copy exactly when not Chat_Available; send when Ready; busy while a Turn runs or cancels.
    """
    state = _state(phase)
    modes = studio_chat.button_modes(state)
    assert set(modes) == {"make", "repair", "change"}
    for mode in modes.values():
        assert (mode == "copy") is (not state.available)
        assert (mode == "send") is (phase == studio_chat.READY)
        assert (mode == "busy") is (phase in (studio_chat.IN_TURN, studio_chat.CANCELLING))


def test_p53_the_send_route_refuses_every_send_that_is_not_in_send_mode(
    tmp_path: Path, make_bridge: Callable[..., Any], fake_process: Callable[..., Any]
) -> None:
    """**Validates: Requirements 28.4, 28.6**: a refused send writes nothing to the Chat_Process."""
    prompts: list[dict[str, Any]] = []
    bridge, proc = ready_fake(
        tmp_path, fake_process, make_bridge, lambda m, p: prompts.append(m) if m["method"] == "session/prompt" else None
    )
    states: list[tuple[str, str]] = []

    def attempt() -> None:
        state = bridge.state()
        mode = state.buttons["change"]
        before = len(proc.received)
        result = bridge.send("change", "OB1_x", "text")
        assert result.ok is (mode == "send"), (state.phase, mode)
        if not result.ok:
            assert len(proc.received) == before and result.code in ("turn_running", "chat_not_available")
        states.append((state.phase, mode))

    attempt()  # Ready: sends
    assert wait_until(lambda: len(prompts) == 1)
    attempt()  # InTurn: busy
    assert bridge.stop_turn()
    attempt()  # Cancelling: busy
    proc.send({"id": prompts[0]["id"], "result": {"stopReason": "cancelled"}})
    assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 5)
    proc.exit(1)  # the process ends
    assert bridge.wait_for(lambda s: s.phase == studio_chat.FAILED, 5)
    attempt()  # Failed: copy
    assert [mode for _phase, mode in states] == ["send", "busy", "busy", "copy"]


def test_p53_not_started_not_found_and_signed_out_are_copy(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 11.1, 11.4, 11.5**"""
    from chat_harness import launch, paths_for
    from studio_kiro_cli import NotFound

    never = make_bridge(paths_for(tmp_path / "idle"))
    assert never.state().buttons == {"make": "copy", "repair": "copy", "change": "copy"}
    assert never.send("make").code == "chat_not_available"
    missing = make_bridge(paths_for(tmp_path / "none"), find_cli=lambda: NotFound())
    missing.start()
    assert missing.state().phase == studio_chat.NOT_FOUND and set(missing.state().buttons.values()) == {"copy"}
    assert missing.send("make").code == "chat_not_available"
    (tmp_path / "so").mkdir()
    bridge, _start, _transcript, _paths = launch(tmp_path / "so", make_bridge, "signed_out")
    assert bridge.wait_for(lambda s: s.phase == studio_chat.SIGNED_OUT, 15)
    assert bridge.send("repair").code == "chat_not_available"


# --- Property 54 -----------------------------------------------------------------------------------------------------


@given(PACKS, st.text(max_size=60))
def test_p54_message_text_is_exactly_the_template(pack: str, text: str) -> None:
    """**Validates: Requirements 28.1, 28.2, 28.3, 28.5**

    Property 54.
    """
    assert message_text("make", pack, text) == "/design-interview"
    assert message_text("repair", pack, text) == "/design-interview repair: "
    if text.strip():
        assert message_text("change", pack, text) == f"In packs/{pack}: {text}"
        assert message_text("message", pack, text) == text
    else:
        for kind, line in (("change", "Type what you want to change first."), ("message", "Type what you want to say to Kiro first.")):
            with pytest.raises(TextRefused) as refused:
                message_text(kind, pack, text)
            assert refused.value.code == "empty_message" and refused.value.line == line


@given(st.sampled_from(["change", "message"]), st.integers(1999, 2600))
def test_p54_the_length_limit_is_2000_characters(kind: str, length: int) -> None:
    """**Validates: Requirements 28.5, 11.3**"""
    text = "a" * length
    if length <= 2000:
        assert message_text(kind, "OB1_x", text).endswith(text)
        return
    with pytest.raises(TextRefused) as refused:
        message_text(kind, "OB1_x", text)
    assert refused.value.code == "message_too_long" and str(length) in refused.value.line


def test_the_bad_inputs_are_refused_not_raised_as_other_errors() -> None:
    for kind, pack, text in (("nope", None, "x"), ("change", None, "x"), ("change", "", "x"), ("message", None, None)):
        with pytest.raises(TextRefused):
            message_text(kind, pack, text)


@settings(max_examples=12, deadline=None)
@given(
    st.sampled_from(["make", "repair", "change", "message"]),
    PACKS,
    st.text(min_size=1, max_size=40).filter(lambda t: t.strip() != ""),
)
def test_p54_the_stand_in_receives_exactly_that_text_as_the_one_text_block(kind: str, pack: str, text: str) -> None:
    """**Validates: Requirements 28.1, 28.2, 28.3, 28.5**: the Chat_Process gets the template as the one text block."""
    expected = message_text(kind, pack, text)
    prompts: list[dict[str, Any]] = []
    with fake_bridge(lambda m, p: prompts.append(m) if m["method"] == "session/prompt" else None) as (bridge, proc):
        sent = bridge.send(kind, pack, text)
        assert sent.ok
        assert wait_until(lambda: len(prompts) == 1)
        assert prompts[0]["params"]["prompt"] == [{"type": "text", "text": expected}]
        person = [m for m in bridge.transcript() if m.role == "person"]
        assert [m.text for m in person] == [expected]


# --- Property 26 -----------------------------------------------------------------------------------------------------


@given(PACKS, st.text(min_size=1, max_size=60).filter(lambda t: t.strip() != ""))
def test_p26_the_clipboard_text_is_exactly_the_template(pack: str, text: str) -> None:
    """**Validates: Requirements 11.1**

    Property 26, with the other two buttons' copy texts (Requirement 11.4 and 11.5).
    """
    assert copy_text("change", pack, text) == f"In packs/{pack}: {text}"
    assert copy_text("make", pack, text) == "/design-interview "  # with its trailing space
    assert copy_text("repair", pack, text) == "/design-interview repair: "
    assert re.fullmatch(r"In packs/OB[1-9][0-9]*_[a-z0-9_]+: .*", copy_text("change", pack, text), re.DOTALL)


def test_an_empty_change_is_neither_sent_nor_copied() -> None:
    """**Validates: Requirements 11.2**"""
    for text in ("", "   ", "\n\t "):
        with pytest.raises(TextRefused) as refused:
            copy_text("change", "OB1_x", text)
        assert refused.value.line == "Type what you want to change first."
