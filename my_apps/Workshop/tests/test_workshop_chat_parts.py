"""The small chat modules: the Kiro_CLI finder, the JSON-RPC framing and the saved-rules finder."""

from __future__ import annotations

import json
from pathlib import Path

import workshop_jsonrpc as rpc
from workshop_kiro_cli import Found, NotFound, find_kiro_cli, install_command
from workshop_saved_rules import SAVED_RULES_LINE, find_saved_rules


def which_returning(found: str | None):  # type: ignore[no-untyped-def]
    return lambda name, path=None: found


def test_the_finder_prefers_the_localappdata_file_then_the_path_program() -> None:
    env = {"LOCALAPPDATA": "C:\\Users\\a\\AppData\\Local", "PATH": "x"}
    local = find_kiro_cli(env, which_returning("C:\\bin\\kiro-cli.exe"), "windows", isfile=lambda p: True)
    assert local == Found("C:\\Users\\a\\AppData\\Local\\Kiro-Cli\\kiro-cli.exe", "localappdata")
    on_path = find_kiro_cli(env, which_returning("C:\\bin\\kiro-cli.exe"), "windows", isfile=lambda p: False)
    assert on_path == Found("C:\\bin\\kiro-cli.exe", "path")


def test_a_cmd_program_on_windows_is_skipped_and_nothing_found_is_not_found() -> None:
    assert find_kiro_cli({}, which_returning("C:\\bin\\kiro-cli.cmd"), "windows") == NotFound()
    assert find_kiro_cli({}, which_returning(None), "linux") == NotFound()
    assert find_kiro_cli({}, which_returning("/usr/bin/kiro-cli"), "linux") == Found("/usr/bin/kiro-cli", "path")


def test_the_install_commands_follow_the_system() -> None:
    assert install_command("windows") == "irm 'https://cli.kiro.dev/install.ps1' | iex"
    assert install_command("macos") == install_command("linux") == "curl -fsSL https://cli.kiro.dev/install | bash"


def test_framing_is_one_ascii_line_and_names_the_workshop() -> None:
    line = rpc.encode_message(rpc.request_message(0, "initialize", {"clientInfo": {"name": rpc.CLIENT_NAME}, "t": "é"}))
    assert line.endswith(b"\n") and line.count(b"\n") == 1 and line.isascii()
    assert json.loads(line)["params"]["clientInfo"]["name"] == "shapein3d-workshop"


def test_decoding_is_strict_and_classifies_every_line() -> None:
    assert isinstance(rpc.decode_line(b'{"jsonrpc":"2.0","id":1,"result":{}}\n'), rpc.Response)
    assert isinstance(rpc.decode_line(b'{"jsonrpc":"2.0","id":"a","method":"m"}'), rpc.Request)
    assert isinstance(rpc.decode_line(b'{"jsonrpc":"2.0","method":"m"}'), rpc.Notification)
    assert rpc.decode_line(b"  \n") is None
    for raw, reason in [
        (b'{"jsonrpc":"2.0","id":1,"id":2,"result":1}', rpc.NOT_JSON),
        (b'{"jsonrpc":"2.0","id":1,"result":NaN}', rpc.NOT_JSON),
        (b"[1]", rpc.NOT_OBJECT),
        (b'{"id":1,"result":1}', rpc.BAD_VERSION),
        (b'{"jsonrpc":"2.0","id":true,"method":"m"}', rpc.BAD_ID),
        (b"\xff\xfe", rpc.NOT_UTF8),
    ]:
        item = rpc.decode_line(raw)
        assert isinstance(item, rpc.Unreadable) and item.reason == reason, raw


def test_a_request_that_is_not_strict_json_can_still_be_answered() -> None:
    item = rpc.decode_line(b'{"jsonrpc":"2.0","id":7,"method":"session/request_permission","params":NaN}')
    assert isinstance(item, rpc.Unreadable)
    assert (item.lenient_method, item.lenient_id) == ("session/request_permission", 7)


def test_the_pending_table_gives_each_request_one_id() -> None:
    table = rpc.PendingTable()
    first, second = table.register("a"), table.register("b")
    assert (first, second) == (0, 1)
    entry = table.resolve(first)
    assert entry is not None and entry.method == "a"
    assert table.resolve(first) is None and table.resolve(True) is None
    assert len(table.drain()) == 1


def test_saved_rules_are_found_in_the_session_answer_and_in_the_agent_files(tmp_path: Path) -> None:
    assert SAVED_RULES_LINE == "Kiro has saved permission rules the Workshop can't see"
    none = find_saved_rules({"result": {"_meta": {"kiro": {"presetStores": []}}}}, tmp_path)
    assert not none.found
    preset = {"result": {"_meta": {"kiro": {"presetStores": [{"id": "user", "read": {"ok": True, "presets": [{"x": 1}]}}]}}}}
    assert find_saved_rules(preset, tmp_path).sources == ("preset:user",)
    agents = tmp_path / ".kiro" / "agents"
    agents.mkdir(parents=True)
    (agents / "a.json").write_text(json.dumps({"allowedTools": ["fs_write"]}), encoding="utf-8")
    (agents / "b.json").write_text(json.dumps({"permissions": {"rules": [{"effect": "deny"}]}}), encoding="utf-8")
    found = find_saved_rules({"result": {}}, tmp_path)
    assert found.found and found.sources == ("agent:.kiro/agents/a.json",)
    assert "preset:missing" in found.unknown
