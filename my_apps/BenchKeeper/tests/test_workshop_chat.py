"""The Chat_Bridge against the Chat_Stand_In, a small program that stands in for the Kiro_CLI (Requirements 18.1, 18.2,
18.5, 18.8, 18.9, 18.10, 18.14 and 19.8, 19.13).

Every test here starts ``tests/chat_stand_in.py`` with a scenario of ``tests/chat_scenarios/``. No test starts the real
Kiro_CLI: ``conftest.py`` refuses any other program, and the last test shows that a ``kiro-cli`` start is refused.
The cheaper checks of the bridge's parts are in ``test_workshop_chat_bridge.py``, ``test_workshop_chat_wiring.py`` and
``test_workshop_chat_parts.py``.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import workshop_chat as chat
from chat_harness import (
    FAKE_CLI,
    SCENARIOS,
    SESSION_ID,
    StandInStart,
    fast_deadlines,
    found_cli,
    pid_alive,
    read_transcript,
    received,
    scenario_path,
    wait_until,
)
from conftest import OfflineGuardError
from workshop_app import WorkshopApp
from workshop_kiro_cli import LOGIN_COMMAND, NotFound, install_command
from workshop_paths import WorkshopPaths
from workshop_permissions import SUFFIX
from workshop_saved_rules import SAVED_RULES_LINE
from workshop_server import ApiRequest

COPY_ALL = {"design": "copy", "fix": "copy", "send": "copy"}
SEND_ALL = {"design": "send", "fix": "send", "send": "send"}
ALLOWED = {"outcome": {"outcome": "selected", "optionId": "accept"}}
REFUSED = {"outcome": {"outcome": "selected", "optionId": "reject"}}
CANCELLED = {"outcome": {"outcome": "cancelled"}}


@pytest.fixture
def paths(temp_repo: Path) -> WorkshopPaths:
    """A repository with two existing Packs, BenchKeeper's own files, an example and a catalogue entry."""
    found = WorkshopPaths.discover(temp_repo)
    for folder in (found.tools / "TL1_drill_guide" / "history", found.parts / "PT1_pump_seal"):
        folder.mkdir(parents=True)
    (found.tools / "TL1_drill_guide" / "design.json").write_text("{}", encoding="utf-8")
    (found.parts / "PT1_pump_seal" / "design.json").write_text("{}", encoding="utf-8")
    example = found.workshop / "examples" / "tools" / "TL1_example_guide"
    example.mkdir(parents=True)
    (example / "design.json").write_text("{}", encoding="utf-8")
    for name in ("shelf.json", "print_log.csv", "state.json", "workshop.json"):
        (found.workshop / name).write_text("x", encoding="utf-8")
    (found.catalogue / "EV1_aa_battery.json").write_text("{}", encoding="utf-8")
    return found


def launch(
    tmp_path: Path, make_bridge: Callable[..., chat.ChatBridge], paths: WorkshopPaths, scenario: str, **options: Any
) -> tuple[chat.ChatBridge, StandInStart, Path]:
    """Start a bridge on the Chat_Stand_In with ``scenario``. The transcript lies outside the repository."""
    transcript = tmp_path / "stand_in_transcript.jsonl"
    start = StandInStart(scenario, transcript)
    options.setdefault("deadlines", fast_deadlines())
    options.setdefault("find_cli", found_cli)
    bridge = make_bridge(paths, start_process=start, **options)
    bridge.start()
    return bridge, start, transcript


def request(method: str, *segments: str, body: dict[str, Any] | None = None) -> ApiRequest:
    return ApiRequest(method, ("api", *segments), {}, body, None, None, None)  # type: ignore[arg-type]


def methods_received(transcript: Path) -> list[Any]:
    return [m.get("method") for m in received(transcript) if "method" in m]


def state_events(bridge: chat.ChatBridge) -> list[dict[str, Any]]:
    return [event.data for event in bridge.conversation.events if event.kind == "state"]


def test_the_scenarios_of_the_design_exist_and_are_json() -> None:
    import json

    assert set(SCENARIOS) == {"stream", "signed_out", "autopilot_on", "permissions", "ignore_eof", "presets"}
    for name in SCENARIOS:
        rules = json.loads(scenario_path(name).read_text(encoding="utf-8"))
        assert isinstance(rules, list) and rules and all("on" in rule and "do" in rule for rule in rules), name


# --- A streamed reply, and Autopilot off before Chat_Available (18.1, 18.2) ---------------------------------------------


def test_autopilot_is_set_off_before_chat_is_available_and_a_reply_streams_in(
    tmp_path: Path, make_bridge: Callable[..., chat.ChatBridge], paths: WorkshopPaths
) -> None:
    bridge, start, transcript = launch(tmp_path, make_bridge, paths, "stream")
    # The stand-in holds its answer to the Autopilot change for half a second: the request has arrived, chat is not
    # available yet and every button still copies.
    assert wait_until(lambda: "session/set_config_option" in methods_received(transcript))
    waiting = bridge.state()
    assert (waiting.phase, waiting.available) == (chat.STARTING, False)
    assert waiting.buttons == COPY_ALL
    assert bridge.send("message", text="too early").code == "chat_not_available"
    assert bridge.wait_for(lambda s: s.available, 15)
    ready = bridge.state()
    assert (ready.phase, ready.buttons) == (chat.READY, SEND_ALL)

    # The argument list, the working folder and the order of the start.
    command, folder = start.calls[0]
    assert command == [FAKE_CLI, "acp", "--agent-engine", "v3"] and not any("trust" in part for part in command)
    first = read_transcript(transcript)[0]
    assert first["argv"] == ["acp", "--agent-engine", "v3"] and os.path.samefile(first["cwd"], paths.root)
    assert os.path.samefile(folder, paths.root)
    sent = received(transcript)
    assert methods_received(transcript)[:3] == ["initialize", "session/new", "session/set_config_option"]
    assert sent[0]["params"]["clientInfo"]["name"] == "shapein3d-workshop"
    assert sent[2]["params"] == {"sessionId": SESSION_ID, "configId": "autopilot", "value": "off"}
    assert "session/prompt" not in methods_received(transcript)[:3]

    # A typed message: the reply streams in arrival order, the unknown update is ignored, and the credits are shown.
    assert bridge.send("message", text="  Hello Kiro  ").ok
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 15)
    prompt = next(m for m in received(transcript) if m.get("method") == "session/prompt")
    assert prompt["params"] == {"sessionId": SESSION_ID, "prompt": [{"type": "text", "text": "Hello Kiro"}]}
    reply = next(m for m in bridge.transcript() if m.role == "kiro")
    assert (reply.text, reply.status, reply.credits) == ("Hello from Kiro <b>x</b>", "complete", "0.04 credits")
    assert [m.text for m in bridge.transcript() if m.role == "person"] == ["Hello Kiro"]
    chunks = [event.data["text"] for event in bridge.conversation.events if event.kind == "chunk"]
    assert chunks == ["Hello", " from", " Kiro <b>x</b>"]
    assert bridge.ignored_counts().get("update:future_update_kind") == 1
    assert SAVED_RULES_LINE not in [m.text for m in bridge.transcript()]

    # The page's poll route carries the same Conversation and the state with the button modes.
    answer = chat.chat_routes(bridge, lambda: False)(request("POST", "chat", "poll", body={"conversation": None, "after": None}))
    assert answer.status == 200
    wire = answer.body["snapshot"]["messages"]  # type: ignore[index]
    assert [(m["role"], m["text"]) for m in wire if m["role"] == "kiro"] == [("kiro", "Hello from Kiro <b>x</b>")]
    assert answer.body["state"]["buttons"] == SEND_ALL  # type: ignore[index]


def test_autopilot_shown_on_again_cancels_the_turn_and_pauses_chat_until_it_is_off(
    tmp_path: Path, make_bridge: Callable[..., chat.ChatBridge], paths: WorkshopPaths
) -> None:
    bridge, _start, transcript = launch(tmp_path, make_bridge, paths, "autopilot_on")
    assert bridge.wait_for(lambda s: s.available, 15)
    assert bridge.send("message", text="work").ok
    assert wait_until(lambda: methods_received(transcript).count("session/set_config_option") == 2 and bridge.state().phase == chat.READY)
    assert methods_received(transcript).count("session/cancel") == 1
    both = [m for m in received(transcript) if m.get("method") == "session/set_config_option"]
    assert [m["params"]["value"] for m in both] == ["off", "off"]
    phases = [(s["phase"], s["available"]) for s in state_events(bridge)]
    assert (chat.RESECURING, False) in phases
    assert phases.index((chat.RESECURING, False)) > phases.index((chat.IN_TURN, True))
    assert phases[-1] == (chat.READY, True)
    reply = next(m for m in bridge.transcript() if m.role == "kiro")
    assert (reply.text, reply.status, reply.note) == ("Working", "stopped", chat.STOPPED_NOTE)


# --- The copy fallback: no Kiro_CLI, and Signed_Out (18.8) ---------------------------------------------------------------


@pytest.mark.parametrize("system", ["windows", "macos", "linux"])
def test_with_no_kiro_cli_every_button_copies_and_the_install_command_is_shown(
    tmp_path: Path, make_bridge: Callable[..., chat.ChatBridge], paths: WorkshopPaths, system: str
) -> None:
    start = StandInStart("stream", tmp_path / "t.jsonl")
    bridge = make_bridge(paths, start_process=start, find_cli=lambda: NotFound(), system=system, deadlines=fast_deadlines())
    bridge.start()
    state = bridge.state()
    assert (state.phase, state.available, state.buttons) == (chat.NOT_FOUND, False, COPY_ALL)
    assert state.as_dict()["fix"] == {"kind": "install", "command": install_command(system)}
    assert "Kiro CLI" in state.line and "kiro-cli login" in state.line
    assert start.calls == [] and start.processes == []
    routes = chat.chat_routes(bridge, lambda: False)
    polled = routes(request("POST", "chat", "poll", body={"conversation": None, "after": None}))
    assert polled.body["state"]["buttons"] == COPY_ALL  # type: ignore[index]
    refused = routes(request("POST", "chat", "send", body={"kind": "message", "text": "hello"}))
    assert (refused.status, refused.body["error"]["code"]) == (409, "chat_not_available")  # type: ignore[index]


def test_when_signed_out_every_button_copies_and_kiro_cli_login_is_shown(
    tmp_path: Path, make_bridge: Callable[..., chat.ChatBridge], paths: WorkshopPaths
) -> None:
    bridge, start, transcript = launch(tmp_path, make_bridge, paths, "signed_out")
    assert bridge.wait_for(lambda s: s.phase == chat.SIGNED_OUT, 15)
    state = bridge.state()
    assert (state.available, state.buttons) == (False, COPY_ALL)
    assert state.as_dict()["fix"] == {"kind": "login", "command": LOGIN_COMMAND} and LOGIN_COMMAND == "kiro-cli login"
    assert "kiro-cli login" in state.line
    assert state.as_dict()["offer"]["newChat"] == "Start chat again"
    result = bridge.send("message", text="hello")
    assert (result.ok, result.code) == (False, "chat_not_available")
    assert "session/prompt" not in methods_received(transcript)
    assert [m.text for m in bridge.transcript() if m.role == "person"] == []
    assert wait_until(lambda: start.processes[0].poll() is not None)  # the process that could not sign in is closed


# --- The saved-rules line (18.9) -----------------------------------------------------------------------------------------


def test_a_saved_permission_rule_adds_one_line_and_chat_is_available_as_usual(
    tmp_path: Path, make_bridge: Callable[..., chat.ChatBridge], paths: WorkshopPaths
) -> None:
    bridge, _start, _transcript = launch(tmp_path, make_bridge, paths, "presets")
    assert bridge.wait_for(lambda s: s.available, 15)
    lines = [(m.role, m.text) for m in bridge.transcript() if m.text == SAVED_RULES_LINE]
    assert lines == [("workshop", "Kiro has saved permission rules BenchKeeper can't see")]
    assert bridge.state().phase == chat.READY
    assert bridge.send("message", text="hello").ok
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 15)
    assert [m.text for m in bridge.transcript() if m.role == "workshop"].count(SAVED_RULES_LINE) == 1
    snapshot = bridge.poll(bridge.conversation.id, None)["snapshot"]
    assert any(m["role"] == "workshop" and m["text"] == SAVED_RULES_LINE for m in snapshot["messages"])


# --- The Workshop_Allow_List on BenchKeeper's own paths (18.3 to 18.7, 18.14, 19.8) -----------------------------------


#: What the design says about each request of the ``permissions`` scenario, written here without calling ``decide``:
#: ``True`` is answered ``allow_once``, ``False`` ``reject_once`` and ``None`` ``cancelled`` (no ``reject_once`` offered).
PERMISSION_CASES: dict[str, tuple[bool | None, str]] = {
    "perm-1": (True, "a write in an existing Tool_Pack"),
    "perm-2": (True, "a write in catalogue/"),
    "perm-3": (True, "a write in an existing Part_Pack"),
    "perm-4": (False, "a write outside the Packs and catalogue/"),
    "perm-5": (False, "a write in packs/"),
    "perm-6": (False, "a write to a Pack's report.txt"),
    "perm-7": (False, "a write into a Pack's history/"),
    "perm-8": (False, "a write to shelf.json"),
    "perm-9": (False, "a write to print_log.csv"),
    "perm-10": (False, "a write in examples/"),
    "perm-11": (False, "a write that would create a new pack folder"),
    "perm-12": (False, "a write through packs/../outside"),
    "perm-13": (True, "the Check_Command on an existing Tool_Pack"),
    "perm-14": (False, "a chained check command (&&)"),
    "perm-15": (False, "a piped check command"),
    "perm-16": (False, "a check on a folder that is not a BenchKeeper Pack"),
    "perm-17": (False, "a tool of another MCP server"),
    "perm-18": (True, "a tool of the MCP server fetch"),
    "perm-19": (False, "web_fetch of a file address"),
    "perm-20": (None, "a refusal with no reject_once option to choose"),
    "perm-21": (False, "a command whose title claims a write in a Pack"),
    "perm-22": (False, "a request with no structured fields"),
    "perm-23": (False, "a write to state.json"),
}


def test_allowed_and_refused_requests_are_answered_one_time_and_each_gets_its_line(
    tmp_path: Path, make_bridge: Callable[..., chat.ChatBridge], paths: WorkshopPaths
) -> None:
    started: list[tuple[str, str]] = []
    ended: list[tuple[str, str]] = []
    bridge, _start, transcript = launch(
        tmp_path, make_bridge, paths, "permissions",
        on_check_started=lambda pack, call: started.append((pack, call)),
        on_check_ended=lambda pack, call: ended.append((pack, call)),
    )  # fmt: skip
    assert bridge.wait_for(lambda s: s.available, 15)
    assert bridge.send("message", text="go").ok
    assert bridge.wait_for(lambda s: s.phase == chat.READY, 30)

    def answers() -> dict[str, list[dict[str, Any]]]:
        found: dict[str, list[dict[str, Any]]] = {}
        for message in received(transcript):
            rid = message.get("id")
            if "method" not in message and isinstance(rid, str) and rid.startswith("perm-"):
                found.setdefault(rid, []).append(message)
        return found

    assert wait_until(lambda: len(answers()) == len(PERMISSION_CASES))
    given = answers()
    wrong: list[str] = []
    for rid, (allowed, label) in PERMISSION_CASES.items():
        replies = given[rid]
        expected = CANCELLED if allowed is None else ALLOWED if allowed else REFUSED
        if len(replies) != 1 or replies[0].get("result") != expected or set(replies[0]) > {"jsonrpc", "id", "result"}:
            wrong.append(f"{rid} ({label}): {replies}")
    assert not wrong, "\n".join(wrong)
    # Never an "always" option, never `_meta`.
    assert "always" not in repr(given) and "_meta" not in repr(given)

    # Each decision has its one line in plain words, in order; a refusal says so and where to go on.
    lines = [m for m in bridge.transcript() if m.role == "action"]
    assert [m.ok for m in lines] == [bool(allowed) for allowed, _ in PERMISSION_CASES.values()]
    by_id = dict(zip(PERMISSION_CASES, lines, strict=True))
    assert by_id["perm-1"].text == "Kiro saves my_apps/BenchKeeper/tools/TL1_drill_guide/design.json"
    assert by_id["perm-2"].text == "Kiro saves catalogue/EV9_m6_bolt.json"
    assert by_id["perm-3"].text == "Kiro saves my_apps/BenchKeeper/parts/PT1_pump_seal/notes.md"
    assert by_id["perm-13"].text == "Kiro runs the check on TL1_drill_guide"
    assert by_id["perm-18"].text == "Kiro uses fetch (tool: fetch)"
    for rid, (allowed, _label) in PERMISSION_CASES.items():
        text = by_id[rid].text
        if allowed:
            assert text.startswith("Kiro ") and "refused" not in text, rid
        else:
            assert "refused" in text and text.endswith(SUFFIX), rid
    assert "my_apps/BenchKeeper/examples" in by_id["perm-10"].text
    assert "could not read" in by_id["perm-22"].text

    # The AutoChecker is told about the one allowed check, and again when the Turn ends (N3).
    assert started == [("TL1_drill_guide", "tc-13")]
    assert ended == [("TL1_drill_guide", "tc-13")]
    assert bridge.open_checks() == {}
    # Nothing was written by the bridge: BenchKeeper's files and the Packs are as they were.
    assert (paths.workshop / "shelf.json").read_text(encoding="utf-8") == "x"
    assert not (paths.tools / "TL9_new_tool").exists()


# --- The stand-in stops when BenchKeeper stops (18.10, 19.8) ------------------------------------------------------------


def test_the_stand_in_and_the_program_it_started_stop_when_the_workshop_stops(
    tmp_path: Path, make_bridge: Callable[..., chat.ChatBridge], paths: WorkshopPaths
) -> None:
    bridge, start, transcript = launch(
        tmp_path, make_bridge, paths, "ignore_eof", deadlines=fast_deadlines(exit_wait_s=0.5, kill_grace_s=0.3)
    )
    app = WorkshopApp(paths, chat=bridge)
    closed = False
    try:
        assert bridge.wait_for(lambda s: s.available, 15)
        assert wait_until(lambda: any("child_pid" in entry for entry in read_transcript(transcript)))
        entries = read_transcript(transcript)
        pid = next(entry["pid"] for entry in entries if "pid" in entry)
        child = next(entry["child_pid"] for entry in entries if "child_pid" in entry)
        assert pid_alive(pid) and pid_alive(child)
        app.close()
        closed = True
        assert bridge.state().phase == chat.STOPPED
        # The stand-in ignores the closed input, so the bridge ended the process and everything it started.
        assert wait_until(lambda: not pid_alive(pid) and not pid_alive(child), 10)
        assert start.processes[0].poll() is not None
        gone = chat.chat_routes(bridge, lambda: app.closing)(request("POST", "chat", "poll", body={}))
        assert (gone.status, gone.body["error"]["code"]) == (409, "stopping")  # type: ignore[index]
    finally:
        if not closed:
            app.close()


# --- Never the real Kiro_CLI (19.13) -----------------------------------------------------------------------------------------


def test_a_test_cannot_start_the_real_kiro_cli() -> None:
    with pytest.raises(OfflineGuardError):
        subprocess.Popen(["kiro-cli", "acp", "--agent-engine", "v3"])  # refused before it starts
    with pytest.raises(OfflineGuardError):
        subprocess.Popen([r"C:\Users\someone\AppData\Local\Kiro-Cli\kiro-cli.exe", "acp"])


def test_the_bridge_names_no_trust_flag() -> None:
    assert chat.CLI_ARGUMENTS == ("acp", "--agent-engine", "v3")
