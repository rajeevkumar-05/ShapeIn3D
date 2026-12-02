"""The Chat_Bridge against the in-process fake process (Requirements 18.1, 18.2, 18.7, 18.10, 18.12, 18.13).

Cheap checks that the modules work. The full chat tests with the stand-in program are in ``test_workshop_chat.py``.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import workshop_chat as chat
import workshop_messages
from conftest import FakeProcess, permission_params
from workshop_files import get_logger
from workshop_kiro_cli import Found, NotFound
from workshop_paths import WorkshopPaths
from workshop_server import ApiRequest

CLI = Found("C:/kiro/kiro-cli.exe", "path")
FAST = chat.Deadlines(start_s=5.0, slow_hint_s=2.0, cancel_s=2.0, flush_s=0.5, exit_wait_s=1.0, kill_grace_s=0.1,
                      supervisor_s=0.05, poll_wait_s=0.3, poll_gather_s=0.01)
AUTOPILOT_ON = [{"id": "autopilot", "currentValue": "on"}]
AUTOPILOT_OFF = [{"id": "autopilot", "currentValue": "off"}]


def update(kind: str, **fields: Any) -> dict[str, Any]:
    return {"method": "session/update", "params": {"sessionId": "s1", "update": {"sessionUpdate": kind, **fields}}}


def chunk(text: str, message_id: str = "m1") -> dict[str, Any]:
    return update("agent_message_chunk", content={"type": "text", "text": text}, messageId=message_id)


class Script:
    """A responder: answers the start steps and records what the bridge asked. ``hold_autopilot`` waits for the test."""

    def __init__(self, hold_autopilot: bool = False, on_prompt: Callable[[dict[str, Any], FakeProcess], None] | None = None) -> None:
        self.hold = hold_autopilot
        self.on_prompt = on_prompt

    def __call__(self, message: dict[str, Any], proc: FakeProcess) -> None:
        method = message.get("method")
        if method == "initialize":
            proc.send({"id": message["id"], "result": {"protocolVersion": 1}})
        elif method == "session/new":
            proc.send({"id": message["id"], "result": {"sessionId": "s1", "configOptions": AUTOPILOT_ON}})
        elif method == "session/set_config_option" and not self.hold:
            proc.send({"id": message["id"], "result": {"configOptions": AUTOPILOT_OFF}})
        elif method == "session/prompt" and self.on_prompt is not None:
            self.on_prompt(message, proc)


def until(condition: Callable[[], bool], seconds: float = 5.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


@pytest.fixture
def paths(temp_repo: Path) -> WorkshopPaths:
    found = WorkshopPaths.discover(temp_repo)
    (found.tools / "TL1_drill_guide").mkdir()
    return found


def methods(proc: FakeProcess) -> list[Any]:
    return [m.get("method") for m in proc.received]


def start(make_bridge: Callable[..., chat.ChatBridge], fake_process: Callable[..., FakeProcess], paths: WorkshopPaths,
          script: Script | None = None, **options: Any) -> tuple[chat.ChatBridge, FakeProcess]:
    proc = fake_process(script or Script())
    bridge = make_bridge(paths, start_process=proc.start_function(), find_cli=lambda: CLI, deadlines=FAST, **options)
    bridge.start()
    return bridge, proc


def test_the_process_is_started_with_an_argument_list_and_no_trust_flag(make_bridge: Any, fake_process: Any, paths: WorkshopPaths) -> None:
    bridge, proc = start(make_bridge, fake_process, paths)
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 5)
    assert proc.started_with == ([CLI.path, "acp", "--agent-engine", "v3"], str(paths.root))
    first = proc.received[0]
    assert first["method"] == "initialize"
    assert first["params"]["clientInfo"]["name"] == "shapein3d-workshop"
    assert not any("trust" in part for part in proc.started_with[0])


def test_chat_is_available_only_once_autopilot_off_is_confirmed(make_bridge: Any, fake_process: Any, paths: WorkshopPaths) -> None:
    bridge, proc = start(make_bridge, fake_process, paths, Script(hold_autopilot=True))
    assert until(lambda: "session/set_config_option" in methods(proc))
    asked = next(m for m in proc.received if m.get("method") == "session/set_config_option")
    assert asked["params"] == {"sessionId": "s1", "configId": "autopilot", "value": "off"}
    assert not bridge.state().available
    assert bridge.state().buttons == {"design": "copy", "fix": "copy", "send": "copy"}
    proc.send({"id": asked["id"], "result": {"configOptions": AUTOPILOT_OFF}})
    assert bridge.wait_for(lambda s: s.available, 5)
    assert bridge.state().buttons == {"design": "send", "fix": "send", "send": "send"}


def test_autopilot_on_again_pauses_chat_until_it_is_off(make_bridge: Any, fake_process: Any, paths: WorkshopPaths) -> None:
    script = Script()
    bridge, proc = start(make_bridge, fake_process, paths, script)
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 5)
    script.hold = True  # from now on the fake answers nothing, so RESECURING lasts until the test replies (no race)
    sets_before = methods(proc).count("session/set_config_option")
    proc.send(update("config_option_update", configOptions=AUTOPILOT_ON))
    assert bridge.wait_for(lambda s: s.phase == chat.RESECURING and not s.available, 5)
    assert until(lambda: methods(proc).count("session/set_config_option") == sets_before + 1)
    again = [m for m in proc.received if m.get("method") == "session/set_config_option"][-1]
    proc.send({"id": again["id"], "result": {"configOptions": AUTOPILOT_OFF}})
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 5)


def test_a_typed_message_streams_its_reply_and_reports_credits(make_bridge: Any, fake_process: Any, paths: WorkshopPaths) -> None:
    def answer(message: dict[str, Any], proc: FakeProcess) -> None:
        proc.send(chunk("Hello"))
        proc.send(chunk(", world", "m1"))
        proc.send(update("session_info_update", _meta={"kiro": {"kind": "turn_completion", "turnId": "t1",
                                                                "promptTurnSummaries": [{"unit": "credit", "usage": 0.25}]}}))
        proc.send({"id": message["id"], "result": {"stopReason": "end_turn"}})

    bridge, proc = start(make_bridge, fake_process, paths, Script(on_prompt=answer))
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 5)
    sent = bridge.send("message", text="  What is a jig?  ")
    assert sent.ok
    assert until(lambda: bridge.current_turn is None and bridge.state().phase == chat.READY)
    prompt = next(m for m in proc.received if m.get("method") == "session/prompt")
    assert prompt["params"]["prompt"] == [{"type": "text", "text": "What is a jig?"}]
    roles = [(m.role, m.text) for m in bridge.transcript()]
    assert ("person", "What is a jig?") in roles
    kiro = next(m for m in bridge.transcript() if m.role == "kiro")
    assert (kiro.text, kiro.status, kiro.credits) == ("Hello, world", "complete", "0.25 credits")


def test_a_message_is_refused_while_a_turn_runs_and_before_chat_is_ready(make_bridge: Any, fake_process: Any, paths: WorkshopPaths) -> None:
    bridge, proc = start(make_bridge, fake_process, paths, Script(hold_autopilot=True))
    assert until(lambda: "session/set_config_option" in methods(proc))
    early = bridge.send("message", text="hello")
    assert (early.ok, early.code) == (False, "chat_not_available")
    asked = next(m for m in proc.received if m.get("method") == "session/set_config_option")
    proc.send({"id": asked["id"], "result": {"configOptions": AUTOPILOT_OFF}})
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 5)
    assert bridge.send("message", text="first").ok
    second = bridge.send("message", text="second")
    assert (second.ok, second.code) == (False, "turn_running")
    assert bridge.stop_turn()
    assert until(lambda: "session/cancel" in methods(proc))


def test_the_kinds_are_built_with_workshop_messages(make_bridge: Any, fake_process: Any, paths: WorkshopPaths) -> None:
    seen: list[tuple[Any, ...]] = []

    def prepare(kind: str, pack: str | None, printer: str | None, material: str | None) -> Any:
        seen.append((kind, pack, printer, material))
        if pack == "TL9_long":
            return workshop_messages.TooLong(2500, "the description")
        if pack == "TL9_none":
            return chat.Refusal("no_such_pack", "There is no such tool or part.", 404)
        return workshop_messages.Message(f"/design-interview {kind} {pack}")

    bridge, proc = start(make_bridge, fake_process, paths, prepare=prepare)
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 5)
    long = bridge.send("design_tool", pack="TL9_long")
    assert (long.ok, long.code, long.status) == (False, "message_too_long", 409)
    assert "2,000" in long.line
    none = bridge.send("design_tool", pack="TL9_none")
    assert (none.code, none.status) == ("no_such_pack", 404)
    assert bridge.send("bogus", pack="TL1_drill_guide").code == "bad_kind"
    assert bridge.send("message", text="x" * 2001).code == "message_too_long"
    assert bridge.send("message", text="   ").code == "empty_message"
    assert "session/prompt" not in methods(proc)
    assert bridge.send("design_part", pack="PT1_x", printer="p1", material="m1").ok
    assert seen[-1] == ("design_part", "PT1_x", "p1", "m1")
    assert until(lambda: "session/prompt" in methods(proc))
    prompt = next(m for m in proc.received if m.get("method") == "session/prompt")
    assert prompt["params"]["prompt"][0]["text"] == "/design-interview design_part PT1_x"


def request_check(proc: FakeProcess, request_id: str, call_id: str, folder: str = "my_apps/BenchKeeper/tools/TL1_drill_guide") -> None:
    options = [{"optionId": "once", "kind": "allow_once"}, {"optionId": "no", "kind": "reject_once"}]
    params = permission_params("shell", f"python -m shapein3d.parts check {folder}", options)
    params["toolCall"]["toolCallId"] = call_id
    proc.send({"id": request_id, "method": "session/request_permission", "params": params})


def answer_of(proc: FakeProcess, request_id: str) -> Any:
    found = [m for m in proc.received if m.get("id") == request_id and "result" in m]
    return found[0]["result"] if found else None


def test_an_allowed_check_is_told_to_the_autochecker_until_its_tool_call_ends(make_bridge: Any, fake_process: Any, paths: WorkshopPaths) -> None:
    started: list[tuple[str, str]] = []
    ended: list[tuple[str, str]] = []
    bridge, proc = start(
        make_bridge, fake_process, paths, Script(on_prompt=lambda m, p: None),
        on_check_started=lambda pack, call: started.append((pack, call)),
        on_check_ended=lambda pack, call: ended.append((pack, call)),
    )
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 5)
    assert bridge.send("message", text="check it").ok
    request_check(proc, "p1", "call-7")
    assert until(lambda: answer_of(proc, "p1") is not None)
    assert answer_of(proc, "p1") == {"outcome": {"outcome": "selected", "optionId": "once"}}
    assert started == [("TL1_drill_guide", "call-7")] and ended == []
    assert bridge.open_checks() == {"call-7": "TL1_drill_guide"}
    proc.send(update("tool_call_update", toolCallId="call-7", status="in_progress"))
    proc.send(update("tool_call_update", toolCallId="call-7", status="completed"))
    assert until(lambda: ended == [("TL1_drill_guide", "call-7")])
    assert bridge.open_checks() == {}


def test_the_end_of_the_turn_ends_an_allowed_check_and_a_refused_one_is_not_told(make_bridge: Any, fake_process: Any, paths: WorkshopPaths) -> None:
    started: list[str] = []
    ended: list[str] = []
    bridge, proc = start(
        make_bridge, fake_process, paths, Script(on_prompt=lambda m, p: None),
        on_check_started=lambda pack, call: started.append(call), on_check_ended=lambda pack, call: ended.append(call),
    )
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 5)
    sent = bridge.send("message", text="check it")
    assert sent.ok
    request_check(proc, "p1", "call-1")
    request_check(proc, "p2", "call-2", "packs/OB1_demo")
    assert until(lambda: answer_of(proc, "p1") is not None and answer_of(proc, "p2") is not None)
    assert answer_of(proc, "p2") == {"outcome": {"outcome": "selected", "optionId": "no"}}
    assert started == ["call-1"]
    prompt = next(m for m in proc.received if m.get("method") == "session/prompt")
    proc.send({"id": prompt["id"], "result": {"stopReason": "end_turn"}})
    assert until(lambda: ended == ["call-1"])
    refusals = [m.text for m in bridge.transcript() if m.role == "action" and m.ok is False]
    assert len(refusals) == 1 and "BenchKeeper refused" in refusals[0]


def test_a_saved_rule_adds_the_one_line_and_chat_still_starts(make_bridge: Any, fake_process: Any, paths: WorkshopPaths) -> None:
    settings = paths.kiro / "settings"
    settings.mkdir(parents=True)
    (settings / "mcp.json").write_text('{"mcpServers": {"x": {"autoApprove": ["tool"]}}}', encoding="utf-8")
    bridge, _proc = start(make_bridge, fake_process, paths)
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 5)
    lines = [m.text for m in bridge.transcript() if m.role == "workshop"]
    assert "Kiro has saved permission rules BenchKeeper can't see" in lines


def test_no_kiro_cli_means_not_found_and_the_install_command(make_bridge: Any, paths: WorkshopPaths) -> None:
    bridge = make_bridge(paths, find_cli=lambda: NotFound(), system="windows", deadlines=FAST)
    bridge.start()
    state = bridge.state()
    assert (state.phase, state.available) == (chat.NOT_FOUND, False)
    assert state.as_dict()["fix"] == {"kind": "install", "command": "irm 'https://cli.kiro.dev/install.ps1' | iex"}
    assert state.buttons == {"design": "copy", "fix": "copy", "send": "copy"}


def test_signed_out_shows_the_login_command(make_bridge: Any, fake_process: Any, paths: WorkshopPaths) -> None:
    def signed_out(message: dict[str, Any], proc: FakeProcess) -> None:
        if message.get("method") == "initialize":
            proc.send({"id": message["id"], "result": {"protocolVersion": 1}})
        elif message.get("method") == "session/new":
            proc.send({"id": message["id"], "error": {"code": -32000, "message": "Authentication required"}})

    bridge, _proc = start(make_bridge, fake_process, paths, signed_out)  # type: ignore[arg-type]
    assert bridge.wait_for(lambda s: s.phase == chat.SIGNED_OUT, 5)
    assert bridge.state().as_dict()["fix"] == {"kind": "login", "command": "kiro-cli login"}


def test_stop_cancels_the_turn_closes_the_input_and_ends_the_process(make_bridge: Any, fake_process: Any, paths: WorkshopPaths) -> None:
    ended: list[str] = []
    bridge, proc = start(
        make_bridge, fake_process, paths, Script(on_prompt=lambda m, p: None), on_check_ended=lambda pack, call: ended.append(call)
    )
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 5)
    assert bridge.send("message", text="work").ok
    request_check(proc, "p1", "call-3")
    assert until(lambda: answer_of(proc, "p1") is not None)
    bridge.stop()
    assert "session/cancel" in methods(proc)
    assert proc.stdin_closed and proc.killed
    assert bridge.state().phase == chat.STOPPED
    assert ended == ["call-3"]
    last = [m for m in bridge.transcript() if m.role == "kiro"][-1]
    assert last.status == "lost"
    bridge.stop()  # a second call changes nothing


class _Collect(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


def test_no_chat_text_reaches_the_log(make_bridge: Any, fake_process: Any, paths: WorkshopPaths) -> None:
    marker = "zebra-marker-7731"

    def answer(message: dict[str, Any], proc: FakeProcess) -> None:
        proc.send(chunk(f"reply {marker}"))
        proc.send({"id": message["id"], "result": {"stopReason": "end_turn"}})

    logger = get_logger()
    collected, level = _Collect(), logger.level
    logger.addHandler(collected)
    logger.setLevel(logging.DEBUG)
    try:
        bridge, _proc = start(make_bridge, fake_process, paths, Script(on_prompt=answer))
        assert bridge.wait_for(lambda s: s.phase == chat.READY, 5)
        assert bridge.send("message", text=f"hello {marker}").ok
        assert until(lambda: bridge.state().phase == chat.READY and bridge.current_turn is None)
        bridge.stop()
    finally:
        logger.removeHandler(collected)
        logger.setLevel(level)
    text = "\n".join(collected.lines)
    assert "chat_turn_start" in text
    assert marker not in text


def test_a_process_that_ends_by_itself_fails_the_chat(make_bridge: Any, fake_process: Any, paths: WorkshopPaths) -> None:
    bridge, proc = start(make_bridge, fake_process, paths)
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 5)
    proc.exit(1)
    assert bridge.wait_for(lambda s: s.phase == chat.FAILED, 5)
    assert bridge.state().reason == chat.EXITED


# --- The routes -------------------------------------------------------------------------------------------------------------


def post(route: Callable[[ApiRequest], Any], action: str, body: dict[str, Any] | None = None, method: str = "POST") -> Any:
    request = ApiRequest(method, ("api", "chat", action), {}, body, None, None, None)  # type: ignore[arg-type]
    return route(request)


def test_the_four_routes(make_bridge: Any, fake_process: Any, paths: WorkshopPaths) -> None:
    closing = [False]
    bridge, _proc = start(make_bridge, fake_process, paths, Script(on_prompt=lambda m, p: None))
    route = chat.chat_routes(bridge, lambda: closing[0])
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 5)

    first = post(route, "poll", {"conversation": None, "after": None})
    assert first.status == 200
    body = first.body
    assert set(body) == {"conversation", "next", "state", "snapshot", "events"}
    assert body["state"]["available"] is True and body["snapshot"]["messages"][0]["role"] == "workshop"
    quiet = post(route, "poll", {"conversation": body["conversation"], "after": body["next"] - 1})
    assert quiet.status == 200 and quiet.body["events"] == [] and quiet.body["snapshot"] is None

    sent = post(route, "send", {"kind": "message", "text": "hi"})
    assert sent.status == 200 and set(sent.body) == {"turn", "message"}
    busy = post(route, "send", {"kind": "message", "text": "again"})
    assert (busy.status, busy.body["error"]["code"]) == (409, "turn_running")
    assert post(route, "new", {}).status == 409
    stopped = post(route, "stop", {})
    assert (stopped.status, stopped.body) == (200, {"stopping": True})

    assert post(route, "send", {"kind": "message", "text": 5}).status == 400
    assert post(route, "send", {"kind": "message", "extra": 1}).status == 400
    assert post(route, "poll", {"after": "x"}).status == 400
    assert post(route, "stop", {"x": 1}).status == 400
    assert post(route, "poll", {}, method="GET").status == 405
    assert post(route, "other", {}).status == 404

    closing[0] = True
    gone = post(route, "poll", {})
    assert (gone.status, gone.body["error"]["code"]) == (409, "stopping")
