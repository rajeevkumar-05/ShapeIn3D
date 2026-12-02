"""Property 36: Mold & Magic writes only inside its allow-list, over the routes and the chat."""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from chat_harness import answer_prompt, chunk_update, fast_deadlines, found_cli, turn_responder, wait_until
from conftest import REPO_ROOT, FakeProcess
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from studio_app import attach_chat
from studio_harness import PASSES_TEXT, Env, running, write_pack

PACK = "OB1_cup"
TEMP_NAME = re.compile(r"\.(answers\.json|notes\.md|state\.json|my_printer\.json)\..+\.tmp")
#: The folders that only hold an allowed file (creating them is allowed).
PARENTS = {("my_apps",), ("my_apps", "moldandmagic"), (".venv",), (".venv", "_logs"), ("packs", PACK.lower(), "history")}


def hook_matchers() -> list[str]:
    found: list[str] = []
    for hook_file in (REPO_ROOT / ".kiro" / "hooks").glob("*.json"):
        data = json.loads(hook_file.read_text(encoding="utf-8"))
        for hook in data.get("hooks", []):
            if isinstance(hook.get("matcher"), str):
                found.append(hook["matcher"])
    return found


def violation(path: str, root: Path) -> str | None:
    """Why ``path`` is not an allowed output of Mold & Magic, or None when it is."""
    if path.isdigit():
        return None  # a file descriptor (``os.fdopen`` of a temporary file that is checked by its name)
    real_root = os.path.normcase(os.path.realpath(root))
    real = os.path.normcase(os.path.realpath(path))
    if "__pycache__" in real:
        return None  # the interpreter's own bytecode, not Mold & Magic's output
    try:
        rel = Path(real).relative_to(real_root).parts
    except ValueError:
        return "outside the repository"
    if rel in PARENTS or not rel:
        return None
    name = rel[-1]
    allowed = (
        (len(rel) >= 4 and rel[0] == "packs" and rel[2] == "history")
        or (len(rel) == 3 and rel[0] == "packs" and (name in ("answers.json", "notes.md") or TEMP_NAME.fullmatch(name)))
        or (rel[:2] == ("my_apps", "moldandmagic") and len(rel) == 3 and (name == "state.json" or TEMP_NAME.fullmatch(name)))
        or (len(rel) == 1 and (name == "my_printer.json" or TEMP_NAME.fullmatch(name)))
        or (rel[:2] == (".venv", "_logs"))
    )
    if not allowed:
        return "not in the allow-list"
    if rel[0] in ("catalogue", "packages", ".kiro"):
        return "in a protected folder"
    shown = "/".join(rel)
    for matcher in hook_matchers():
        if re.search(matcher, shown) or re.search(matcher, shown.replace("/", "\\")):
            return f"matches a hook: {matcher}"
    return None


def _answering(message: dict[str, Any], proc: Any) -> None:
    if message["method"] == "session/prompt":
        proc.send(chunk_update("A reply"))
        answer_prompt(proc, message)


OPS = ("settings", "printer", "check", "approve", "send", "stop", "new", "poll")


def _run(env: Env, ops: Sequence[str]) -> None:
    for op in ops:
        if op == "settings":
            env.ask("POST", "/api/settings", {"theme": "dark"})
        elif op == "printer":
            env.ask("POST", "/api/printer", {"choice": "unknown"})
        elif op == "check":
            env.ask("POST", f"/api/packs/{PACK}/check", {})
        elif op == "approve":
            status, view, _ = env.ask("GET", f"/api/packs/{PACK}")
            if status == 200 and view["version"] is not None:
                env.ask("POST", f"/api/packs/{PACK}/approve", {"sha256": view["version"]["sha256"]})
        elif op == "send":
            env.ask("POST", "/api/chat/send", {"kind": "message", "text": "hello"})
            wait_until(lambda: env.app.chat_state() in ("Ready", "Failed"), 3)
        elif op == "stop":
            env.ask("POST", "/api/chat/stop", {})
        elif op == "new":
            env.ask("POST", "/api/chat/new", {})
            wait_until(lambda: env.app.chat_state() in ("Ready", "Failed"), 5)
        else:
            env.ask("POST", "/api/chat/poll", {"conversation": None, "after": None})


@settings(max_examples=10, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(ops=st.lists(st.sampled_from(OPS), min_size=1, max_size=8))
def test_p36_the_studio_writes_only_inside_its_allow_list(request: pytest.FixtureRequest, ops: list[str]) -> None:
    """**Property 36: Mold & Magic writes only inside its allow-list**

    **Validates: Requirements 21.5, 21.6, 21.7, 22.12**

    Over the route and chat operations, every path opened for writing, created, renamed or replaced is a pack's
    ``history/``, ``answers.json`` or ``notes.md``, the Studio_State, ``my_printer.json`` or a log under
    ``.venv/_logs/`` (or the temporary file of one of them), and matches no hook's ``matcher``.
    """
    assert hook_matchers()  # the repository's hooks are read
    written_paths: list[str] = request.getfixturevalue("written_paths")
    procs: list[FakeProcess] = []

    def start(argv: Sequence[str], cwd: str) -> FakeProcess:
        proc = FakeProcess(turn_responder(_answering))
        procs.append(proc)
        return proc

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        write_pack(root, PACK, report=PASSES_TEXT, stl="part.stl")
        with running(root) as env:
            start_index = len(written_paths)
            bridge = attach_chat(env.app, start_process=start, find_cli=found_cli, deadlines=fast_deadlines())
            bridge.start()
            assert bridge.wait_for(lambda s: s.available, 10)
            _run(env, ops)
        for proc in procs:
            proc.exit(0)
        bad = [(p, why) for p in written_paths[start_index:] if (why := violation(p, root)) is not None]
        assert not bad, bad


def test_p36_the_stand_in_conversation_writes_nothing_else(
    written_paths: list[str], temp_repo: Path, tmp_path: Path
) -> None:
    """**Validates: Requirements 21.5, 21.6, 22.12**: a whole stand-in conversation with permission decisions."""
    from chat_harness import StandInStart, read_transcript

    transcript = tmp_path / "transcript.jsonl"
    with running(temp_repo) as env:
        start_index = len(written_paths)
        bridge = attach_chat(
            env.app,
            start_process=StandInStart("permissions", transcript),
            find_cli=found_cli,
            deadlines=fast_deadlines(),
        )
        bridge.start()
        assert bridge.wait_for(lambda s: s.available, 20)
        status, body, _ = env.ask("POST", "/api/chat/send", {"kind": "message", "text": "go"})
        assert status == 202, body
        assert bridge.wait_for(lambda s: s.phase == "ready" and any(m.role == "action" for m in bridge.transcript()), 20)
    assert read_transcript(transcript)
    bad = [(p, why) for p in written_paths[start_index:] if (why := violation(p, temp_repo)) is not None]
    assert not bad, bad


def test_violation_flags_what_is_not_allowed(tmp_path: Path) -> None:
    """The rule itself: allowed outputs pass, everything else is named."""
    root = tmp_path / "repo"
    root.mkdir()
    ok = [
        root / "packs" / PACK / "history" / "v0001.json",
        root / "packs" / PACK / "answers.json",
        root / "packs" / PACK / ".notes.md.12.tmp",
        root / "my_apps" / "MoldAndMagic" / "state.json",
        root / "my_apps" / "MoldAndMagic",
        root / "my_printer.json",
        root / ".venv" / "_logs" / "studio.log",
    ]
    bad = [
        root / "packs" / PACK / "design.json",
        root / "packs" / PACK / "part.stl",
        root / "catalogue" / "x.json",
        root / ".kiro" / "hooks" / "x.json",
        root / "packages" / "x.py",
        tmp_path / "elsewhere.txt",
    ]
    assert [violation(str(p), root) for p in ok] == [None] * len(ok)
    assert all(violation(str(p), root) for p in bad)
