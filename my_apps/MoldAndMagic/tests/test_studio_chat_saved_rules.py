"""The Saved_Permission_Rule finder (Requirements 27.9, 27.14) and the saved-rules line of the Chat_Bridge (31.14)."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import studio_chat
from chat_harness import (
    capture_studio_log,
    fast_deadlines,
    found_cli,
    launch,
    make_responder,
    paths_for,
    settle,
)
from conftest import FakeProcess
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from studio_files import MAX_TEXT_BYTES, read_bounded
from studio_saved_rules import find_saved_rules

REPO_ROOT = Path(__file__).resolve().parents[3]


def _answer(stores: object) -> dict[str, object]:
    return {"result": {"_meta": {"kiro": {"presetStores": stores}}}}


def _write(repo: Path, relative: str, data: object) -> None:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def test_preset_store_with_presets_counts(tmp_path: Path) -> None:
    result = find_saved_rules(_answer([{"id": "user", "read": {"ok": True, "presets": ["p"]}}]), tmp_path)
    assert result.found and result.sources == ("preset:user",)


def test_preset_store_with_allow_rule_counts_and_deny_does_not(tmp_path: Path) -> None:
    allow = _answer([{"id": "a", "read": {"ok": True, "rules": [{"effect": "evaluate"}]}}])
    deny = _answer([{"id": "a", "read": {"ok": True, "rules": [{"effect": "deny"}, {"effect": "ask"}]}}])
    assert find_saved_rules(allow, tmp_path).found
    assert not find_saved_rules(deny, tmp_path).found


def test_unread_or_missing_presets_cannot_tell(tmp_path: Path) -> None:
    for answer in ({}, _answer("x"), _answer([{"id": "u", "read": {"ok": False, "presets": ["p"]}}]), _answer([3])):
        result = find_saved_rules(answer, tmp_path)
        assert not result.found and result.unknown


def test_mcp_auto_approve_counts_unless_disabled(tmp_path: Path) -> None:
    _write(
        tmp_path,
        ".kiro/settings/mcp.json",
        {"mcpServers": {"Context7": {"autoApprove": ["query-docs"]}, "off": {"disabled": True, "autoApprove": ["x"]}}},
    )
    result = find_saved_rules({}, tmp_path)
    assert result.found
    assert result.sources == ("mcp:.kiro/settings/mcp.json:Context7",)


def test_mcp_empty_auto_approve_and_missing_file(tmp_path: Path) -> None:
    assert not find_saved_rules({}, tmp_path).found
    _write(tmp_path, ".kiro/settings/mcp.json", {"mcpServers": {"s": {"autoApprove": []}}})
    assert not find_saved_rules({}, tmp_path).found


def test_mcp_cannot_tell_cases(tmp_path: Path) -> None:
    for text in ("{not json", '{"mcpServers": []}', '{"a": 1, "a": 2}', "x" * 1_000_001):
        _write(tmp_path, ".kiro/settings/mcp.json", text)
        result = find_saved_rules({}, tmp_path)
        assert not result.found and any(".kiro/settings/mcp.json" in code for code in result.unknown)


def test_agent_profiles(tmp_path: Path) -> None:
    _write(tmp_path, ".kiro/agents/a.json", {"allowedTools": ["fs_read"]})
    _write(tmp_path, ".kiro/agents/b.json", {"policies": ["preset-x"]})
    _write(tmp_path, ".kiro/agents/c.json", {"permissions": {"x": [{"y": {"effect": "allow"}}]}})
    _write(tmp_path, ".kiro/agents/d.json", {"permissions": {"x": {"effect": "deny"}}})
    _write(tmp_path, ".kiro/agents/e.json", "broken")
    (tmp_path / ".kiro/agents/.gitkeep").write_text("", encoding="utf-8")
    result = find_saved_rules({}, tmp_path)
    assert result.sources == tuple(f".kiro/agents/{n}.json".join(("agent:", "")) for n in "abc")
    assert any("e.json" in code for code in result.unknown)


def test_deny_only_profile_counts_as_no_rule(tmp_path: Path) -> None:
    _write(tmp_path, ".kiro/agents/deny.json", {"permissions": {"rules": [{"effect": "deny"}, {"effect": "ask"}]}})
    assert not find_saved_rules({}, tmp_path).found


def test_only_fifty_agent_files_are_read(tmp_path: Path) -> None:
    for i in range(55):
        _write(tmp_path, f".kiro/agents/p{i:02d}.json", {})
    reads: list[str] = []

    def reader(path: str) -> bytes:
        reads.append(path)
        return b"{}"

    result = find_saved_rules({}, tmp_path, reader)
    agent_reads = [r for r in reads if r.endswith(".json") and "agents" in r]
    assert len(agent_reads) == 50 and not result.found


def test_reads_stay_inside_the_repository(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.json").write_text('{"allowedTools": ["x"]}', encoding="utf-8")
    (repo / ".kiro").mkdir(parents=True)
    try:
        os.symlink(outside, repo / ".kiro" / "agents", target_is_directory=True)
    except (OSError, NotImplementedError):
        return  # links not allowed on this machine
    result = find_saved_rules({}, repo)
    assert not result.found
    assert result.unknown


def test_result_holds_codes_only(tmp_path: Path) -> None:
    _write(tmp_path, ".kiro/settings/mcp.json", {"mcpServers": {"s": {"autoApprove": ["SECRET-TOOL"]}}})
    result = find_saved_rules({}, tmp_path)
    assert "SECRET-TOOL" not in repr(result)


def test_copy_of_the_repository_mcp_settings(tmp_path: Path) -> None:
    source = REPO_ROOT / ".kiro" / "settings" / "mcp.json"
    if not source.is_file():
        return
    target = tmp_path / ".kiro" / "settings"
    target.mkdir(parents=True)
    shutil.copyfile(source, target / "mcp.json")
    expected = any(
        isinstance(s, dict) and not s.get("disabled") and s.get("autoApprove")
        for s in json.loads(source.read_text(encoding="utf-8")).get("mcpServers", {}).values()
    )
    assert find_saved_rules({}, tmp_path).found is expected


# --- Property 59 and the examples of Requirement 31.14 (the Chat_Bridge on a temporary repository) ---------------------

LINE = "Kiro has saved permission rules Mold & Magic can't see"

_store = st.fixed_dictionaries(
    {"ok": st.sampled_from([True, False, "yes"]), "presets": st.sampled_from([[], ["p"], "mistyped", None])}
)
_stores = st.one_of(st.just("absent"), st.just("notalist"), st.lists(_store, max_size=3))
_mcp = st.one_of(
    st.just(("missing",)),
    st.just(("unreadable",)),
    st.just(("badjson",)),
    st.lists(
        st.fixed_dictionaries({"disabled": st.booleans(), "auto": st.sampled_from([[], ["t"], "notlist"])}),
        max_size=3,
    ).map(lambda servers: ("servers", servers)),
)
_agent = st.one_of(
    st.just(("broken",)),
    st.just(("tools", [])),
    st.just(("tools", ["x"])),
    st.just(("policies", ["p"])),
    st.just(("policies", [])),
    st.sampled_from(["allow", "evaluate", "deny", "ask"]).map(lambda effect: ("effect", effect)),
)


def _stores_value(stores: Any) -> Any:
    if isinstance(stores, list):
        return [
            {"scope": f"s{i}", "file": "f.yaml", "read": {"ok": s["ok"], "presets": s["presets"]}}
            for i, s in enumerate(stores)
        ]
    return stores


def _write_repo(repo: Path, mcp: tuple[Any, ...], agents: list[tuple[Any, ...]]) -> None:
    settings_dir = repo / ".kiro" / "settings"
    if mcp[0] == "unreadable":
        (settings_dir / "mcp.json").mkdir(parents=True)  # a folder where the file should be
    elif mcp[0] == "badjson":
        settings_dir.mkdir(parents=True)
        (settings_dir / "mcp.json").write_text("{nope", encoding="utf-8")
    elif mcp[0] == "servers":
        settings_dir.mkdir(parents=True)
        servers = {
            f"srv{i}": {"disabled": s["disabled"], "autoApprove": s["auto"]} for i, s in enumerate(mcp[1])
        }
        (settings_dir / "mcp.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    for index, (kind, *rest) in enumerate(agents):
        target = repo / ".kiro" / "agents"
        target.mkdir(parents=True, exist_ok=True)
        if kind == "broken":
            text = "{broken"
        elif kind == "tools":
            text = json.dumps({"allowedTools": rest[0]})
        elif kind == "policies":
            text = json.dumps({"policies": rest[0]})
        else:
            text = json.dumps({"permissions": {"rules": [{"effect": rest[0]}]}})
        (target / f"a{index}.json").write_text(text, encoding="utf-8")


def _expect_rule(stores: Any, mcp: tuple[Any, ...], agents: list[tuple[Any, ...]]) -> bool:
    if isinstance(stores, list) and any(
        s["ok"] is True and isinstance(s["presets"], list) and s["presets"] for s in stores
    ):
        return True
    if mcp[0] == "servers" and any(not s["disabled"] and isinstance(s["auto"], list) and s["auto"] for s in mcp[1]):
        return True
    for kind, *rest in agents:
        if kind in ("tools", "policies") and rest[0]:
            return True
        if kind == "effect" and rest[0] in ("allow", "evaluate"):
            return True
    return False


@settings(max_examples=40, deadline=None, suppress_health_check=list(HealthCheck))
@given(stores=_stores, mcp=_mcp, agents=st.lists(_agent, max_size=3))
def test_p59_the_saved_rules_line_shows_exactly_when_a_readable_source_holds_a_rule(
    stores: Any, mcp: tuple[Any, ...], agents: list[tuple[Any, ...]]
) -> None:
    """**Validates: Requirements 27.9, 27.13, 27.14, 27.15, 31.14**

    Property 59, on the fake process and a temporary repository for each example.
    """
    with tempfile.TemporaryDirectory() as folder:
        repo = Path(folder) / "repo"
        repo.mkdir()
        _write_repo(repo, mcp, agents)
        reads: list[str] = []

        def read_text(path: str) -> bytes:
            reads.append(path)
            return read_bounded(path, MAX_TEXT_BYTES)

        proc = FakeProcess(make_responder(stores=_stores_value(stores)))
        bridge = studio_chat.ChatBridge(
            paths_for(repo),
            start_process=proc.start_function(),
            find_cli=found_cli,
            deadlines=fast_deadlines(start_s=5.0),
            read_text=read_text,
        )
        try:
            bridge.start()
            state = settle(bridge, proc)
            # Chat_Available exactly as it would be with no saved rules.
            assert state.phase == studio_chat.READY and state.available
            texts = [m.text for m in bridge.transcript()]
            assert texts[0] == studio_chat.NEW_CHAT_LINE
            if _expect_rule(stores, mcp, agents):
                assert texts == [studio_chat.NEW_CHAT_LINE, LINE]
            else:
                assert texts == [studio_chat.NEW_CHAT_LINE]
            real_repo = os.path.realpath(repo)
            for path in reads:
                assert os.path.commonpath([real_repo, os.path.realpath(path)]) == real_repo
        finally:
            bridge.stop()
            proc.exit(0)


def _texts(bridge: studio_chat.ChatBridge) -> list[str]:
    return [m.text for m in bridge.transcript()]


def test_presets_shows_the_line_once_and_chat_is_available(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.14, 27.9, 27.13**"""
    bridge, _start, _transcript, _paths = launch(tmp_path, make_bridge, "presets")
    assert bridge.wait_for(lambda s: s.available, 15)
    assert _texts(bridge) == [studio_chat.NEW_CHAT_LINE, LINE]


def test_no_line_for_empty_missing_or_unread_stores(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.14, 27.14**"""
    for name in ("presets_empty", "presets_missing", "presets_unread"):
        folder = tmp_path / name
        folder.mkdir()
        with capture_studio_log() as log:
            bridge, _start, _transcript, _paths = launch(folder, make_bridge, name)
            assert bridge.wait_for(lambda s: s.available, 15), name
        assert _texts(bridge) == [studio_chat.NEW_CHAT_LINE], name
        if name == "presets_unread":
            assert log.contains("preset:workspace:not_read"), "the unread store is logged"
        if name == "presets_missing":
            assert log.contains("preset:missing")
        bridge.stop()


def test_stream_shows_the_line_for_an_mcp_auto_approve_entry(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    """**Validates: Requirements 31.14, 27.9**"""

    def prepare(repo: Path) -> None:
        _write(repo, ".kiro/settings/mcp.json", {"mcpServers": {"Context7": {"autoApprove": ["query-docs"]}}})

    bridge, _start, _transcript, _paths = launch(tmp_path, make_bridge, "stream", prepare=prepare)
    assert bridge.wait_for(lambda s: s.available, 15)
    assert _texts(bridge) == [studio_chat.NEW_CHAT_LINE, LINE]


def test_stream_shows_the_line_for_an_agent_profile_with_an_allow_rule(
    tmp_path: Path, make_bridge: Callable[..., Any]
) -> None:
    """**Validates: Requirements 31.14, 27.9**"""

    def prepare(repo: Path) -> None:
        _write(repo, ".kiro/agents/mine.json", {"permissions": {"rules": [{"effect": "allow"}]}})

    bridge, _start, _transcript, _paths = launch(tmp_path, make_bridge, "stream", prepare=prepare)
    assert bridge.wait_for(lambda s: s.available, 15)
    assert _texts(bridge) == [studio_chat.NEW_CHAT_LINE, LINE]


def test_stream_on_a_bare_repository_shows_no_line(tmp_path: Path, make_bridge: Callable[..., Any]) -> None:
    bridge, _start, _transcript, _paths = launch(tmp_path, make_bridge, "stream")
    assert bridge.wait_for(lambda s: s.available, 15)
    assert _texts(bridge) == [studio_chat.NEW_CHAT_LINE]
