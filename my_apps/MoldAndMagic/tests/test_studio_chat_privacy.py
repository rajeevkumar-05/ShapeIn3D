"""Property 57: no chat text reaches the disk or the Studio_Log."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import studio_chat
from chat_harness import (
    answer_prompt,
    capture_studio_log,
    chunk_update,
    completion_update,
    credit,
    drain,
    fake_bridge,
    launch,
    permission_request,
    wait_until,
)
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st


def _files_holding(root: Path, marker: str) -> list[str]:
    found: list[str] = []
    for path in root.rglob("*"):
        try:
            if path.is_file() and marker.encode("utf-8") in path.read_bytes():
                found.append(str(path))
        except OSError:
            continue
    return found


@settings(max_examples=12, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    people=st.lists(st.text(max_size=12), min_size=1, max_size=3),
    replies=st.lists(st.text(max_size=12), min_size=1, max_size=3),
    refused=st.booleans(),
)
def test_p57_no_chat_text_reaches_the_disk(
    written_paths: list[str], people: list[str], replies: list[str], refused: bool
) -> None:
    """**Validates: Requirements 30.7, 21.5**

    Property 57: a unique marker in the person's messages and in Kiro's replies is in no file Mold & Magic wrote and
    in no line of the Studio_Log.
    """
    marker = "MARK" + uuid.uuid4().hex
    prompts: list[dict[str, Any]] = []
    with capture_studio_log() as log:
        with fake_bridge(lambda m, p: prompts.append(m) if m["method"] == "session/prompt" else None) as (bridge, proc):
            root = Path(str(bridge._paths.root))  # the temporary repository
            for index, person in enumerate(people):
                assert bridge.send("message", None, f"{marker} {person}").ok
                assert wait_until(lambda want=index + 1: len(prompts) == want)
                for reply in replies:
                    proc.send(chunk_update(f"{marker} {reply}"))
                resource = "outside/x.json" if refused else "packs/OB1_x/design.json"
                proc.send(permission_request(f"p{index}", "fs_write", resource))
                proc.send(completion_update(f"t{index}", [credit(0.01)]))
                assert drain(bridge, proc)
                answer_prompt(proc, prompts[-1])
                assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 5)
            assert any(marker in m.text for m in bridge.transcript())  # the text is in memory
            assert _files_holding(root, marker) == []
    assert not log.contains(marker)
    for path in written_paths:
        file = Path(path)
        if file.is_file():
            try:
                assert marker.encode("utf-8") not in file.read_bytes(), path
            except OSError:
                continue


def test_a_conversation_through_the_stand_in_leaves_no_text_on_disk(
    tmp_path: Path, make_bridge: Callable[..., Any]
) -> None:
    """**Validates: Requirements 30.7, 21.5**: Hello from Kiro, the person's marker and the permission lines."""
    marker = "MARK" + uuid.uuid4().hex
    with capture_studio_log() as log:
        bridge, _start, _transcript, paths = launch(tmp_path, make_bridge, "permissions")
        assert bridge.wait_for(lambda s: s.available, 15)
        assert bridge.send("message", None, f"{marker} please").ok
        assert bridge.wait_for(lambda s: s.phase == studio_chat.READY, 20)
        assert any(m.role == "action" for m in bridge.transcript())
        bridge.stop()
    assert not log.contains(marker) and not log.contains("Working")
    assert not log.contains("design.json")  # an action line's resource is chat text too
    assert _files_holding(Path(str(paths.root)), marker) == []
    assert _files_holding(Path(str(paths.root)), "Working") == []
