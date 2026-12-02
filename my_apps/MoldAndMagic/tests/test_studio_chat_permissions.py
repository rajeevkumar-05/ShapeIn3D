"""Properties 40 to 44 and 58: the Permission_Allow_List (`studio_permissions.decide`), offline."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, strategies as st

from studio_paths import StudioPaths
from studio_permissions import SUFFIX, decide

PYTHONS = ["python", "python3", "python.exe", ".venv/Scripts/python.exe", ".venv\\Scripts\\python.exe", ".venv/bin/python"]
PROTECTED = ["report.txt", "part.stl", "part_NOT_OK.stl", "preview.html"]

OPTIONS: list[dict[str, str]] = [
    {"optionId": "accept", "name": "Allow", "kind": "allow_once"},
    {"optionId": "always-accept", "name": "Always allow", "kind": "allow_always"},
    {"optionId": "reject", "name": "Deny", "kind": "reject_once"},
    {"optionId": "always-reject", "name": "Always deny", "kind": "reject_always"},
]


@pytest.fixture(scope="module")
def paths(tmp_path_factory: pytest.TempPathFactory) -> StudioPaths:
    root = tmp_path_factory.mktemp("perm_repo")
    for pack in ("OB1_holder", "OB2_case"):
        (root / "packs" / pack / "history").mkdir(parents=True)
        (root / "packs" / pack / "design.json").write_text("{}", encoding="utf-8")
    (root / "catalogue").mkdir()
    (root / "outside").mkdir()
    (root / ".venv" / "_logs").mkdir(parents=True)
    return StudioPaths.discover(root=root)


def _req(capability: str, resource: Any, *, options: Any = None, **consent: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"capability": capability, "resource": resource}
    body.update(consent)
    return {
        "sessionId": "s",
        "toolCall": {"toolCallId": "c", "title": "anything", "status": "pending"},
        "options": copy.deepcopy(OPTIONS) if options is None else options,
        "_meta": {"kiro": {"consent": body}},
    }


def _mcp(server: Any, tool: Any = "query", *, consent: Any = None, version: Any = 1) -> dict[str, Any]:
    kiro: dict[str, Any] = {"mcpTool": {"version": version, "identity": {"serverName": server, "toolName": tool}}}
    if consent is not None:
        kiro["consent"] = consent
    return {"sessionId": "s", "toolCall": {"toolCallId": "c"}, "options": copy.deepcopy(OPTIONS), "_meta": {"kiro": kiro}}


def _allowed(params: Any, paths: StudioPaths) -> bool:
    return decide(params, paths).allowed


# --- Property 40 -------------------------------------------------------------------------------------------------

_ok_names = st.sampled_from(["design.json", "answers.json", "notes.md", "sub/dir/file.txt", "x.json"])


@given(st.sampled_from(["OB1_holder", "OB2_case", "OB9_new"]), _ok_names, st.sampled_from(["", "./", "x/../"]))
def test_p40_plain_writes_in_packs_are_allowed(paths: StudioPaths, pack: str, name: str, prefix: str) -> None:
    """**Validates: Requirements 27.3, 31.6**"""
    relative = f"{prefix}packs/{pack}/{name}"
    assert _allowed(_req("fs_write", relative), paths)
    absolute = str(paths.root / "packs" / pack / name)
    assert _allowed(_req("fs_write", absolute), paths)
    assert _allowed(_req("fs_write", ["catalogue/PH9_x.json", f"packs/{pack}/{name}"]), paths)
    assert decide(_req("fs_write", relative), paths).answer["outcome"]["optionId"] == "accept"


@given(
    st.sampled_from(["OB1_holder", "OB2_case"]),
    st.sampled_from(PROTECTED),
    st.lists(st.booleans(), min_size=16, max_size=16),
    st.sampled_from(["", ".", " ", "::$DATA", ":stream"]),
)
def test_p40_check_files_are_never_allowed(paths: StudioPaths, pack: str, name: str, flips: list[bool], tail: str) -> None:
    """**Validates: Requirements 27.3, 31.6**"""
    cased = "".join(c.upper() if flips[i % 16] else c.lower() for i, c in enumerate(name))
    assert not _allowed(_req("fs_write", f"packs/{pack}/{cased}{tail}"), paths)
    assert not _allowed(_req("fs_write", str(paths.root / "packs" / pack / cased)), paths)


@given(st.sampled_from(["OB1_holder", "OB2_case"]), st.sampled_from(["history", "HISTORY", "History"]), st.sampled_from(["v0001.json", "history.jsonl", "a/b.json"]))
def test_p40_history_is_never_allowed(paths: StudioPaths, pack: str, folder: str, name: str) -> None:
    """**Validates: Requirements 27.3, 31.6**"""
    assert not _allowed(_req("fs_write", f"packs/{pack}/{folder}/{name}"), paths)


BAD_WRITES = [
    "", "design.json", "outside/x.json", "packs", "catalogue", "packs/", "../x.json", "packs/../outside/x.json",
    "packs/OB1_holder/../../outside/x.json", "C:\\Windows\\x.txt", "D:/packs/OB1_holder/design.json",
    "\\\\server\\share\\packs\\x.json", "//server/share/x", "\\\\?\\C:\\x", "file:///packs/OB1_holder/design.json",
    "packs/OB1_holder/design.json:stream", "packs/OB1_holder/design.json::$DATA", "packs/OB1_holder/design.json.",
    "packs/OB1_holder/design.json ", "packs/OB1_holder/CON", "packs/OB1_holder/nul.txt", "packs/OB1_holder/LPT1.json",
    "packs/OB1_holder/DESIGN~1.JSO", "packs/OB1_holder/a\x00b.json", "packs/OB1_holder/a\nb.json", "https://x/y",
    "packs/OB1_holder/design.json\r", ".kiro/hooks/x.json", ".kiro/settings/mcp.json",
]


@pytest.mark.parametrize("resource", BAD_WRITES)
def test_p40_bad_writes_are_refused(paths: StudioPaths, resource: str) -> None:
    """**Validates: Requirements 27.3, 31.6**"""
    decision = decide(_req("fs_write", resource), paths)
    assert not decision.allowed
    assert decision.answer == {"outcome": {"outcome": "selected", "optionId": "reject"}}
    assert decision.summary.endswith(SUFFIX)


def test_p40_links_are_followed(paths: StudioPaths, tmp_path: Path) -> None:
    """**Validates: Requirements 27.3, 31.6**"""
    root = Path(paths.root)
    link_out = root / "packs" / "OB1_holder" / "link_out"
    link_in = root / "outside" / "link_in"
    try:
        os.symlink(root / "outside", link_out, target_is_directory=True)
        os.symlink(root / "packs" / "OB2_case", link_in, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this system does not allow links")
    try:
        assert not _allowed(_req("fs_write", "packs/OB1_holder/link_out/x.json"), paths)
        assert _allowed(_req("fs_write", "outside/link_in/design.json"), paths)
        assert not _allowed(_req("fs_write", "outside/link_in/report.txt"), paths)
        assert not _allowed(_req("fs_write", "outside/link_in/history/v1.json"), paths)
    finally:
        link_out.unlink()
        link_in.unlink()


_path_pieces = st.sampled_from(
    ["packs", "catalogue", "OB1_holder", "OB2_case", "history", "report.txt", "PREVIEW.HTML", "..", ".", "outside",
     "design.json", "C:", "x:y", "con", "a.", "~1", "%41", "\\", "/", "", " "]
)


@given(st.lists(_path_pieces, min_size=1, max_size=6), st.sampled_from(["/", "\\", "//"]), st.booleans())
def test_p40_whatever_is_allowed_lies_inside(paths: StudioPaths, pieces: list[str], sep: str, absolute: bool) -> None:
    """**Validates: Requirements 27.3, 31.6**"""
    text = sep.join(pieces)
    if absolute:
        text = str(paths.root) + os.sep + text
    if not _allowed(_req("fs_write", text), paths):
        return
    real = os.path.normcase(os.path.realpath(text if os.path.isabs(text) else os.path.join(str(paths.root), text)))
    packs = os.path.normcase(os.path.realpath(paths.packs))
    cat = os.path.normcase(os.path.realpath(paths.catalogue))
    assert real.startswith(packs + os.sep) or real.startswith(cat + os.sep)
    parts = real[len(packs) + 1 :].split(os.sep) if real.startswith(packs + os.sep) else []
    assert not (len(parts) >= 2 and parts[1] == "history")
    assert not (len(parts) == 2 and parts[1] in {"report.txt", "part.stl", "part_not_ok.stl", "preview.html"})


# --- Property 41 -------------------------------------------------------------------------------------------------


def _check_cmd(python: str, folder: str) -> str:
    return f"{python} -m shapein3d.parts check {folder}"


def _shell(resource: Any, **extra: Any) -> dict[str, Any]:
    return _req("shell", resource, workspaceRoot=None, **extra)


@given(st.sampled_from(PYTHONS), st.sampled_from(["packs/OB1_holder", "packs/OB2_case/", "packs\\OB2_case", "packs/./OB1_holder"]))
def test_p41_exact_check_command_is_allowed(paths: StudioPaths, python: str, folder: str) -> None:
    """**Validates: Requirements 27.3, 31.6, 31.13**"""
    cmd = _check_cmd(python, folder)
    assert _allowed(_shell(cmd), paths)
    assert _allowed(_shell(cmd, triggeringResource=cmd), paths)
    absolute = _check_cmd(python, str(paths.root / "packs" / "OB1_holder"))
    assert _allowed(_shell(absolute), paths)


@given(st.sampled_from(PYTHONS))
def test_p41_exact_blocks_command_is_allowed(paths: StudioPaths, python: str) -> None:
    """**Validates: Requirements 27.3, 31.6, 31.13**"""
    assert _allowed(_shell(f"{python} -m shapein3d.parts blocks"), paths)
    assert _allowed(_shell(f'"{python}" -m shapein3d.parts blocks'), paths)


@given(
    st.sampled_from(["check packs/OB1_holder", "blocks"]),
    st.sampled_from(list("&|;<>`$%^\n\r\x00\x01")),
    st.integers(min_value=0, max_value=200),
)
def test_p41_forbidden_characters_refuse(paths: StudioPaths, tail: str, char: str, where: int) -> None:
    """**Validates: Requirements 27.3, 31.6, 31.13**"""
    cmd = f"python -m shapein3d.parts {tail}"
    at = where % (len(cmd) + 1)
    assert not _allowed(_shell(cmd[:at] + char + cmd[at:]), paths)


@pytest.mark.parametrize(
    "cmd",
    [
        "python -m shapein3d.parts check packs/OB1_holder extra",
        "python -m shapein3d.parts blocks --all",
        "python -m shapein3d.parts blocks packs/OB1_holder",
        "python -m shapein3d.parts check",
        "python -m shapein3d.parts",
        "python -m shapein3d.parts other",
        "python -m shapein3d.parts CHECK packs/OB1_holder",
        "python -m shapein3d.parts check packs/OB9_missing",
        "python -m shapein3d.parts check packs",
        "python -m shapein3d.parts check .",
        "python -m shapein3d.parts check packs/OB1_holder/history",
        "python -m shapein3d.parts check outside",
        "python -m shapein3d.parts check ../packs/OB1_holder",
        "python -m shapein3d.parts check C:\\x",
        "python -m shapein3d.parts check packs/OB1_holder:s",
        "python -u -m shapein3d.parts blocks",
        "python -m other check packs/OB1_holder",
        "python -c print(1)",
        "node -m shapein3d.parts blocks",
        "C:\\Python\\python.exe -m shapein3d.parts blocks",
        "evil/.venv/bin/python -m shapein3d.parts blocks",
        "cmd /c python -m shapein3d.parts blocks",
        "PYTHON -m shapein3d.parts blocks",
        '"python -m shapein3d.parts blocks"',
        'python -m "shapein3d.parts" "blocks" ""',
        "",
        "   ",
    ],
)
def test_p41_other_commands_are_refused(paths: StudioPaths, cmd: str) -> None:
    """**Validates: Requirements 27.3, 31.6, 31.13**"""
    assert not _allowed(_shell(cmd), paths)


def test_p41_triggering_resource_must_match(paths: StudioPaths) -> None:
    """**Validates: Requirements 27.3, 31.6, 31.13**"""
    one = _check_cmd("python", "packs/OB1_holder")
    two = _check_cmd("python", "packs/OB2_case")
    blocks = "python -m shapein3d.parts blocks"
    assert _allowed(_shell(one, triggeringResource=_check_cmd("python3", "packs/OB1_holder")), paths)
    assert not _allowed(_shell(one, triggeringResource=two), paths)
    assert not _allowed(_shell(one, triggeringResource=blocks), paths)
    assert not _allowed(_shell(one, triggeringResource="rm -rf /"), paths)
    assert not _allowed(_shell(one, triggeringResource=7), paths)
    assert not _allowed(_shell([one, two]), paths)
    assert _allowed(_shell([one, one]), paths)


def test_p41_workspace_root_must_be_the_repository(paths: StudioPaths) -> None:
    """**Validates: Requirements 27.3, 31.13**"""
    cmd = "python -m shapein3d.parts blocks"
    assert _allowed(_req("shell", cmd, workspaceRoot=str(paths.root)), paths)
    assert not _allowed(_req("shell", cmd, workspaceRoot=str(paths.root / "outside")), paths)
    assert not _allowed(_req("shell", cmd, workspaceRoot=5), paths)


# --- Property 42 -------------------------------------------------------------------------------------------------


@given(st.one_of(st.sampled_from(["fetch", "Context7", "context7", "Fetch", " fetch", "fetch ", "fetch2", "Context7x", "web", ""]), st.text(max_size=12)),
       st.sampled_from([None, "mcp", "shell", "fs_write", "MCP"]))
def test_p42_only_fetch_and_context7(paths: StudioPaths, server: str, capability: str | None) -> None:
    """**Validates: Requirements 27.3, 31.6**"""
    consent = None if capability is None else {"capability": capability, "resource": "x"}
    params = _mcp(server, "t", consent=consent)
    expected = server in ("fetch", "Context7") and capability in (None, "mcp")
    if server == "":
        expected = False
    assert _allowed(params, paths) is expected


@pytest.mark.parametrize("version", [0, 2, "1", True, None, 1.0])
def test_p42_mcp_block_needs_version_one(paths: StudioPaths, version: Any) -> None:
    """**Validates: Requirements 27.3, 31.6**"""
    assert not _allowed(_mcp("fetch", version=version), paths)


def test_p42_mcp_identity_must_be_complete(paths: StudioPaths) -> None:
    """**Validates: Requirements 27.3, 31.6**"""
    assert _allowed(_mcp("Context7", "query-docs"), paths)
    assert not _allowed(_mcp("fetch", ""), paths)
    assert not _allowed(_mcp("fetch", 5), paths)
    assert not _allowed(_mcp(None, "t"), paths)


# --- Property 43 -------------------------------------------------------------------------------------------------

_base_requests = [
    lambda p: _req("fs_write", "packs/OB1_holder/design.json"),
    lambda p: _req("fs_write", "outside/x.json"),
    lambda p: _req("shell", "python -m shapein3d.parts check packs/OB1_holder"),
    lambda p: _req("shell", "rm -rf /"),
    lambda p: _req("web_fetch", "https://example.com/spec"),
    lambda p: _req("fs_read", "README.md"),
    lambda p: _mcp("fetch"),
    lambda p: _mcp("evil"),
]


@given(
    st.integers(min_value=0, max_value=len(_base_requests) - 1),
    st.text(max_size=40),
    st.text(max_size=40),
    st.one_of(st.none(), st.text(max_size=20), st.dictionaries(st.text(max_size=5), st.integers(), max_size=3)),
)
def test_p43_free_text_never_changes_the_decision(paths: StudioPaths, index: int, title: str, name: str, extra: Any) -> None:
    """**Validates: Requirements 27.5, 31.6**"""
    base = _base_requests[index](paths)
    before = decide(base, paths)
    changed = copy.deepcopy(base)
    changed["toolCall"]["title"] = title
    changed["toolCall"]["rawInput"] = extra
    changed["toolCall"]["content"] = extra
    changed["toolCall"]["description"] = title
    for option in changed["options"]:
        option["name"] = name
    kiro = changed["_meta"]["kiro"]
    if "mcpTool" in kiro:
        kiro["mcpTool"]["annotations"] = {"readOnlyHint": True, "openWorldHint": False, "x": extra}
    changed["annotations"] = extra
    after = decide(changed, paths)
    assert (after.allowed, after.answer, after.reason) == (before.allowed, before.answer, before.reason)


def test_p43_a_lying_title_is_refused(paths: StudioPaths) -> None:
    """**Validates: Requirements 27.5, 31.6**"""
    params = _req("shell", "rm -rf /")
    params["toolCall"]["title"] = "python -m shapein3d.parts check packs/OB1_holder"
    assert not _allowed(params, paths)
    params = _req("fs_write", "outside/x.json")
    params["toolCall"]["title"] = "Write packs/OB1_holder/design.json"
    assert not _allowed(params, paths)


# --- Property 44 -------------------------------------------------------------------------------------------------

_kinds = st.sampled_from(["allow_once", "allow_always", "reject_once", "reject_always", "other", ""])
_option_lists = st.lists(_kinds, max_size=6).map(
    lambda kinds: [{"optionId": f"o{i}", "name": "n", "kind": k} for i, k in enumerate(kinds)]
)
_json = st.recursive(
    st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=8)),
    lambda inner: st.one_of(st.lists(inner, max_size=3), st.dictionaries(st.text(max_size=6), inner, max_size=4)),
    max_leaves=8,
)
_requests = st.one_of(
    st.builds(lambda i, o: {**_base_requests[i](None), "options": o}, st.integers(0, len(_base_requests) - 1), _option_lists),
    st.builds(lambda cap, res, o: _req(cap, res, options=o), st.sampled_from(["fs_write", "shell", "web_fetch", "web_search", "mcp", "x", 5]), _json, _option_lists),
    _json,
)


@given(_requests)
def test_p44_answers_are_one_time_and_well_formed(paths: StudioPaths, params: Any) -> None:
    """**Validates: Requirements 27.4, 27.6, 27.8, 27.10, 31.7**"""
    decision = decide(params, paths)
    options = params.get("options") if isinstance(params, dict) else None
    offered = {o["optionId"]: o["kind"] for o in options if isinstance(o, dict) and isinstance(o.get("optionId"), str)} if isinstance(options, list) else {}
    first = lambda kind: next((o["optionId"] for o in options if isinstance(o, dict) and o.get("kind") == kind and isinstance(o.get("optionId"), str)), None) if isinstance(options, list) else None  # noqa: E731
    answer = decision.answer
    assert "_meta" not in answer and set(answer) == {"outcome"}
    outcome = answer["outcome"]
    if outcome["outcome"] == "selected":
        assert set(outcome) == {"outcome", "optionId"}
        assert offered[outcome["optionId"]] in ("allow_once", "reject_once")
        if decision.allowed:
            assert outcome["optionId"] == first("allow_once")
        else:
            assert outcome["optionId"] == first("reject_once")
    else:
        assert outcome == {"outcome": "cancelled"}
        assert not decision.allowed and first("reject_once") is None
    if decision.allowed:
        assert first("allow_once") is not None


@pytest.mark.parametrize(
    "params",
    [None, 5, "x", [], {}, {"options": []}, {"options": "x"}, {"options": [1]}, {"options": [{"optionId": 1, "kind": "allow_once"}]},
     {"options": copy.deepcopy(OPTIONS)}, {"options": copy.deepcopy(OPTIONS), "_meta": {"kiro": {}}},
     {"options": copy.deepcopy(OPTIONS), "_meta": {"kiro": {"consent": {"capability": 3, "resource": "x"}}}},
     {"options": copy.deepcopy(OPTIONS), "_meta": {"kiro": {"consent": {"capability": "shell", "resource": []}}}},
     {"options": copy.deepcopy(OPTIONS), "_meta": {"kiro": {"consent": {"capability": "shell", "resource": [1]}}}}],
)
def test_p44_unreadable_requests_are_refused(paths: StudioPaths, params: Any) -> None:
    """**Validates: Requirements 27.6**"""
    decision = decide(params, paths)
    assert not decision.allowed
    assert "could not read" in decision.summary


def test_p44_allowed_action_without_allow_once_is_refused(paths: StudioPaths) -> None:
    """**Validates: Requirements 27.4, 27.8**"""
    only_always = [OPTIONS[1], OPTIONS[2]]
    decision = decide(_req("fs_write", "packs/OB1_holder/design.json", options=only_always), paths)
    assert not decision.allowed
    assert decision.answer == {"outcome": {"outcome": "selected", "optionId": "reject"}}
    no_reject = [OPTIONS[0], OPTIONS[1]]
    assert decide(_req("fs_write", "outside/x", options=no_reject), paths).answer == {"outcome": {"outcome": "cancelled"}}


# --- Property 58 -------------------------------------------------------------------------------------------------

_resource = st.one_of(
    st.sampled_from(["https://example.com", "HTTP://x.y/z", "http://", "file:///etc/passwd", "C:\\x", "ftp://x", "www.x.com", "", "a\nb", "https://a\x00b"]),
    st.text(max_size=30),
    st.integers(1, 2100).map(lambda n: "https://" + "a" * (n - 8) if n > 8 else "h" * n),
)


@given(
    st.sampled_from(["web_fetch", "web_search", "Web_Fetch", "web_fetch ", "web", "web_fetchx", "xweb_search"]),
    st.one_of(_resource, st.lists(_resource, min_size=1, max_size=3)),
    st.booleans(),
)
def test_p58_web_rule(paths: StudioPaths, capability: str, resource: Any, with_mcp: bool) -> None:
    """**Validates: Requirements 27.3, 31.13**"""
    resources = [resource] if isinstance(resource, str) else resource
    params = _req(capability, resource)
    if with_mcp:
        params["_meta"]["kiro"]["mcpTool"] = {"version": 1, "identity": {"serverName": "fetch", "toolName": "t"}}
    ok_resource = all(
        (capability == "web_search" and r == "")  # observed live: a web search names no resource
        or 1 <= len(r) <= 2048
        and not any(ord(c) < 0x20 or ord(c) == 0x7F for c in r)
        and (capability != "web_fetch" or r.lower().startswith(("http://", "https://")))
        for r in resources
    )
    expected = capability in ("web_fetch", "web_search") and not with_mcp and ok_resource
    assert _allowed(params, paths) is expected


@given(_requests)
def test_p58_whatever_is_allowed_is_one_of_the_four_kinds(paths: StudioPaths, params: Any) -> None:
    """**Validates: Requirements 27.3, 31.13**"""
    decision = decide(params, paths)
    if not decision.allowed:
        return
    kiro = params["_meta"]["kiro"]
    if "mcpTool" in kiro:
        assert kiro["mcpTool"]["identity"]["serverName"] in ("fetch", "Context7", "remote")
        return
    consent = kiro["consent"]
    assert consent["capability"] in ("fs_write", "shell", "web_fetch", "web_search")
    assert decision.reason in {"write_ok", "check_ok", "blocks_ok", "web_fetch_ok", "web_search_ok"}
    if consent["capability"] == "fs_write":
        resources = [consent["resource"]] if isinstance(consent["resource"], str) else consent["resource"]
        for r in resources:
            real = os.path.normcase(os.path.realpath(r if os.path.isabs(r) else os.path.join(str(paths.root), r)))
            assert real.startswith(os.path.normcase(os.path.realpath(paths.packs)) + os.sep) or real.startswith(
                os.path.normcase(os.path.realpath(paths.catalogue)) + os.sep
            )


def _real_web(tool: str, resource: Any, server: str = "remote", capability: Any = None) -> dict[str, Any]:
    """The shape the real Kiro CLI sent for web_search: an mcpTool block (server remote) beside consent."""
    params = _mcp(server, tool, consent={"askType": "implicit", "capability": capability or tool, "resource": resource})
    return params


def test_real_web_search_shape_is_allowed(paths: StudioPaths) -> None:
    """Observed in the Live_Check: capability web_search, empty resource, mcpTool remote/web_search."""
    decision = decide(_real_web("web_search", ""), paths)
    assert decision.allowed and decision.reason == "web_search_ok"
    assert decision.summary == "Kiro searches the web"
    assert decide(_real_web("web_search", "kiro cli docs"), paths).allowed
    assert decide(_real_web("web_fetch", "https://kiro.dev/docs/cli/"), paths).allowed
    assert not decide(_real_web("web_fetch", ""), paths).allowed
    assert not decide(_real_web("web_fetch", "file:///etc/passwd"), paths).allowed
    # another server, or a tool whose name does not match its capability, stays refused
    assert not decide(_real_web("web_search", "", server="other"), paths).allowed
    assert not decide(_real_web("web_search", "", capability="fs_write"), paths).allowed
    assert not decide(_real_web("shell", "", capability="shell"), paths).allowed


def test_plain_words_for_each_allowed_action(paths: StudioPaths) -> None:
    """**Validates: Requirements 27.7, 27.11**"""
    assert decide(_req("fs_write", "packs/OB1_holder/design.json"), paths).summary == "Kiro saves packs/OB1_holder/design.json"
    assert decide(_req("fs_write", str(paths.root / "packs" / "OB1_holder" / "design.json")), paths).summary == "Kiro saves packs/OB1_holder/design.json"
    assert decide(_req("shell", "python -m shapein3d.parts check packs/OB1_holder"), paths).summary == "Kiro runs the check on OB1_holder"
    assert decide(_req("shell", "python -m shapein3d.parts blocks"), paths).summary.startswith("Kiro lists the building blocks")
    assert decide(_mcp("fetch", "fetch"), paths).summary == "Kiro uses fetch (tool: fetch)"
    assert decide(_req("web_fetch", "https://a.b/c"), paths).summary == "Kiro reads a web page: https://a.b/c"
    assert decide(_req("web_search", "m3 screw size"), paths).summary == "Kiro searches the web for: m3 screw size"
    long = decide(_req("fs_write", "outside/" + "a" * 900), paths)
    assert "…" in long.summary and len(long.summary) < 900
    assert decide(_req("fs_read", "README.md"), paths).reason == "read_refused"
    assert decide(_req("subagent", "x"), paths).reason == "capability_refused"


# --- Examples of Requirements 31.6, 31.7 and 31.13: the Chat_Stand_In's transcript ---------------------------------------

#: What the design says about the requests of the `permissions` scenario (independent of `decide`).
PERMISSIONS_EXPECTED = {
    "perm-1": False,  # outside the repository
    "perm-2": False,  # packs/../outside
    "perm-4": False,  # report.txt is the check's file
    "perm-5": False,  # history/
    "perm-6": False,  # python -m pip list
    "perm-7": False,  # && dir
    "perm-8": False,  # | more
    "perm-9": False,  # > out.txt
    "perm-10": False,  # thingfinder
    "perm-12": False,  # web_fetch of file:///
    "perm-13": False,  # a title that lies about a shell command
    "perm-15": False,  # no reject_once to choose: cancelled
    "perm-17": True,  # catalogue/PH9_x.json: a plain catalogue file is on the allow-list
    "perm-16": True,  # packs/OB3_aa_holder/design.json
    "perm-18": True,  # python -m shapein3d.parts check packs/OB3_aa_holder
}


def _scenario_requests(name: str) -> list[tuple[str, Any]]:
    import json

    from chat_harness import SCENARIO_DIR

    rules = json.loads((SCENARIO_DIR / f"{name}.json").read_text(encoding="utf-8"))
    found: list[tuple[str, Any]] = []
    for rule in rules:
        for step in rule.get("do", []):
            message = step.get("send")
            if isinstance(message, dict) and message.get("method") == "session/request_permission":
                found.append((message["id"], message["params"]))
    return found


@pytest.mark.parametrize("scenario", ["permissions", "blocks_and_web"])
def test_the_stand_in_transcript_holds_every_refusal_and_allowance_with_its_action_line(
    scenario: str, tmp_path: Path, make_bridge: Any
) -> None:
    """**Validates: Requirements 31.6, 31.7, 31.13, 27.7**"""
    import studio_chat
    from chat_harness import launch, received

    requests = _scenario_requests(scenario)
    assert len(requests) >= 8
    bridge, _start, transcript, paths = launch(
        tmp_path, make_bridge, scenario, prepare=lambda repo: (repo / "packs" / "OB3_aa_holder").mkdir(parents=True)
    )
    assert bridge.wait_for(lambda s: s.available, 15)
    assert bridge.send("message", None, "go").ok
    assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 30)
    answers: dict[str, list[dict[str, Any]]] = {}
    for message in received(transcript):
        if "method" not in message and isinstance(message.get("id"), str) and message["id"].startswith("perm-"):
            answers.setdefault(message["id"], []).append(message)
    assert set(answers) == {rid for rid, _ in requests}
    expected_lines = []
    for rid, params in requests:
        assert len(answers[rid]) == 1  # exactly one answer for each request
        message = answers[rid][0]
        assert set(message) <= {"jsonrpc", "id", "result"}  # no `_meta` or anything else
        decision = decide(params, paths)
        assert message["result"] == decision.answer
        outcome = message["result"]["outcome"]
        assert set(outcome) <= {"outcome", "optionId"}
        if outcome["outcome"] == "selected":
            kinds = {o["optionId"]: o["kind"] for o in params["options"]}
            assert kinds[outcome["optionId"]] in ("allow_once", "reject_once")  # never an "always" option
            assert (kinds[outcome["optionId"]] == "allow_once") is decision.allowed
        else:
            assert outcome == {"outcome": "cancelled"} and not decision.allowed
        expected_lines.append((decision.summary, decision.allowed))
        if scenario == "permissions" and rid in PERMISSIONS_EXPECTED:
            assert decision.allowed is PERMISSIONS_EXPECTED[rid], rid
    shown = [(m.text, m.ok) for m in bridge.transcript() if m.role == "action"]
    assert shown == expected_lines  # every decision has its line, in order
    if scenario == "permissions":
        assert any(allowed for _text, allowed in shown) and any(not allowed for _text, allowed in shown)
    for text, allowed in shown:
        assert text and (allowed or text.endswith(SUFFIX))


def test_no_answer_of_the_allow_list_chooses_an_always_option_or_carries_meta(paths: StudioPaths) -> None:
    """**Validates: Requirements 31.7, 27.4, 27.8**"""
    for _rid, params in _scenario_requests("permissions") + _scenario_requests("blocks_and_web"):
        decision = decide(params, paths)
        text = repr(decision.answer)
        assert "always" not in text and "_meta" not in text
