"""The chat inside ``WorkshopApp``: its routes, its start and stop hooks, and the one place the messages are built."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import workshop_chat as chat
from conftest import FakeProcess
from workshop_app import WorkshopApp
from workshop_kiro_cli import Found
from workshop_paths import WorkshopPaths, pack_dir
from workshop_server import ApiRequest

AUTOPILOT_OFF = [{"id": "autopilot", "currentValue": "off"}]


def responder(message: dict[str, Any], proc: FakeProcess) -> None:
    method = message.get("method")
    if method == "initialize":
        proc.send({"id": message["id"], "result": {"protocolVersion": 1}})
    elif method == "session/new":
        proc.send({"id": message["id"], "result": {"sessionId": "s1", "configOptions": [{"id": "autopilot", "currentValue": "on"}]}})
    elif method == "session/set_config_option":
        proc.send({"id": message["id"], "result": {"configOptions": AUTOPILOT_OFF}})


@pytest.fixture
def paths(temp_repo: Path) -> WorkshopPaths:
    found = WorkshopPaths.discover(temp_repo)
    folder = found.tools / "TL1_drill_guide"
    folder.mkdir()
    (folder / "report.txt").write_text("FAILS: 1 findings\nbuild: a part could not be built\n", encoding="utf-8")
    return found


def request(method: str, *segments: str, query: dict[str, list[str]] | None = None, body: dict[str, Any] | None = None,
            pack: str | None = None, folder: Path | None = None) -> ApiRequest:
    return ApiRequest(method, ("api", *segments), query or {}, body, pack, folder, None)  # type: ignore[arg-type]


def test_the_chat_routes_answer_and_stop_answering_once_the_workshop_closes(paths: WorkshopPaths) -> None:
    app = WorkshopApp(paths)
    try:
        answer = app.handle(request("POST", "chat", "poll", body={"conversation": None, "after": None}))
        assert answer.status == 200
        assert answer.body["state"]["phase"] == "idle"
        assert app.handle(request("GET", "chat", "poll")).status == 405
    finally:
        app.close()
    after = app.handle(request("POST", "chat", "poll", body={}))
    assert (after.status, after.body["error"]["code"]) == (409, "stopping")


def test_start_and_close_run_the_chat_and_close_it_first(paths: WorkshopPaths, make_bridge: Callable[..., Any],
                                                          fake_process: Callable[..., FakeProcess]) -> None:
    proc = fake_process(responder)
    bridge = make_bridge(paths, start_process=proc.start_function(), find_cli=lambda: Found("kiro-cli.exe", "path"))
    app = WorkshopApp(paths, chat=bridge)
    order: list[str] = []
    app.add_stop_step(lambda: order.append(f"chat:{bridge.state().phase}"))
    app.start()
    try:
        assert bridge.wait_for(lambda s: s.phase == chat.READY, 10)
    finally:
        app.close()
    assert bridge.state().phase == chat.STOPPED
    assert proc.killed
    # A step added later runs after the chat's own step, so the chat had closed already.
    assert order == [f"chat:{chat.STOPPED}"]
    assert app.closing


def test_the_chat_builds_its_messages_with_the_same_function_as_the_copy_fallback(paths: WorkshopPaths) -> None:
    app = WorkshopApp(paths)
    try:
        folder = pack_dir(paths, "TL1_drill_guide")
        assert folder is not None
        copied = app.handle(
            request("GET", "packs", "TL1_drill_guide", query={"message": ["fix"]}, pack="TL1_drill_guide", folder=folder)
        )
        sent = app.chat_prepare("fix", "TL1_drill_guide", None, None)
        assert copied.status == 200
        assert sent.text == copied.body["message"]  # type: ignore[union-attr]
        assert sent.text.startswith("In my_apps/BenchKeeper/tools/TL1_drill_guide/: fix every finding of the last check.")  # type: ignore[union-attr]

        missing = app.chat_prepare("fix", "TL7_missing", None, None)
        assert isinstance(missing, chat.Refusal) and (missing.code, missing.status) == ("no_such_pack", 404)
        none = app.chat_prepare("fix", None, None, None)
        assert isinstance(none, chat.Refusal) and none.code == "no_such_pack"
        no_printer = app.chat_prepare("design_tool", "TL1_drill_guide", None, None)
        assert isinstance(no_printer, chat.Refusal) and no_printer.code in ("no_answers", "no_printer")
        wrong_kind = app.chat_prepare("design_part", "TL1_drill_guide", "p1", "m1")
        assert isinstance(wrong_kind, chat.Refusal) and wrong_kind.code == "bad_query"
    finally:
        app.close()


def test_no_chat_process_starts_unless_the_app_starts(paths: WorkshopPaths) -> None:
    """Making the app starts nothing: the bridge is idle until ``start()`` (so tests never reach a real Kiro_CLI)."""
    app = WorkshopApp(paths)
    try:
        time.sleep(0.05)
        assert app.chat.state().phase == chat.IDLE
    finally:
        app.close()
