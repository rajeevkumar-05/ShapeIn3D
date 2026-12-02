"""Property 34 (no answer leaks internals) and the broken-pack examples of Requirement 22.8.

Properties 10 is in ``test_studio_report.py``. Offline: 127.0.0.1 only, no API key.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from studio_app import _default_loader
from studio_files import get_logger
from studio_harness import PASSES_TEXT, Env, running, write_pack

LEAK = re.compile(r"Traceback|\b[A-Z][A-Za-z]*(Error|Exception)\b|File \"|secret detail")
GOOD_DESIGN = b'{"name": "b", "parts": [{"name": "body", "features": [{"block": "box", "size": [20, 10, 5], "at": [0, 0, 0]}]}]}\n'


class _Records(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture(scope="module")
def served(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Env]:
    root = tmp_path_factory.mktemp("errors") / "repo"
    write_pack(root, "OB1_cup", report=PASSES_TEXT, stl="part.stl")
    with running(root) as env:
        yield env


_FAULTS = ["none", "history", "snapshots", "snapshot", "builds", "status"]
_EXCEPTIONS = [RuntimeError, KeyError, ZeroDivisionError, OSError, ValueError, AttributeError]
_ENDPOINTS: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", "/api/overview?view=list", None),
    ("GET", "/api/overview?view=object&pack=OB1_cup", None),
    ("GET", "/api/packs/OB1_cup", None),
    ("GET", "/api/packs/OB1_cup/versions/1", None),
    ("GET", "/api/packs/OB1_cup/meshes/" + "a" * 64, None),
    ("GET", "/api/packs/OB1_cup/part.stl", None),
    ("GET", "/api/printers", None),
    ("POST", "/api/packs/OB1_cup/check", {}),
    ("POST", "/api/packs/OB1_cup/approve", {"sha256": "b" * 64}),
    ("POST", "/api/packs/OB1_cup/approve", {"sha256": 5}),
    ("POST", "/api/packs/OB1_cup/open-in-slicer", {"slicer": "prusaslicer"}),
    ("POST", "/api/settings", {"theme": "pink"}),
    ("POST", "/api/printer", {"choice": "custom", "bed": "x", "nozzle": None}),
    ("GET", "/api/packs/OB9_none", None),
    ("GET", "/api/nothing", None),
]


def _raiser(kind: type[Exception]) -> Any:
    def raise_it(*args: object, **kwargs: object) -> object:
        raise kind("secret detail")

    return raise_it


@given(
    endpoint=st.sampled_from(_ENDPOINTS),
    fault=st.sampled_from(_FAULTS),
    exception=st.sampled_from(_EXCEPTIONS),
)
def test_no_person_facing_message_leaks_internals(
    served: Env, endpoint: tuple[str, str, dict[str, Any] | None], fault: str, exception: type[Exception]
) -> None:
    """**Property 34: No person-facing message leaks internals**

    **Validates: Requirements 16.1, 16.2**
    """
    method, path, body = endpoint
    targets = {
        "history": (served.app.history, "newest"),
        "snapshots": (served.app.watcher, "snapshots"),
        "snapshot": (served.app.watcher, "snapshot"),
        "builds": (served.app.builds, "request"),
        "status": (served.app.watcher, "status"),
    }
    handler = _Records()
    get_logger().addHandler(handler)
    if fault != "none":
        owner, name = targets[fault]
        setattr(owner, name, _raiser(exception))
    try:
        status, answer, _ = served.ask(method, path, body)
    finally:
        if fault != "none":
            delattr(owner, name)
        get_logger().removeHandler(handler)
    text = answer.decode("utf-8", "replace") if isinstance(answer, bytes) else json.dumps(answer)
    if not (status == 200 and isinstance(answer, bytes)):  # a downloaded file is not a message
        assert LEAK.search(text) is None, (status, text)
    if status == 500:
        assert handler.records  # the detail went to the Studio_Log
    again, _, _ = served.ask("GET", "/api/identity")
    assert again == 200


def test_an_unexpected_error_gives_a_plain_500_and_is_logged(served: Env) -> None:
    """**Validates: Requirements 16.1, 16.2**"""
    handler = _Records()
    get_logger().addHandler(handler)
    served.app.history.newest = _raiser(RuntimeError)  # type: ignore[method-assign]
    try:
        status, answer, _ = served.ask("GET", "/api/packs/OB1_cup")
    finally:
        del served.app.history.newest
        get_logger().removeHandler(handler)
    assert status == 500 and answer["error"]["code"] == "internal"
    assert LEAK.search(json.dumps(answer)) is None
    assert any("request_failed" in r.getMessage() and r.exc_info for r in handler.records)
    assert served.ask("GET", "/api/identity")[0] == 200


# --- Examples of Requirement 22.8 ----------------------------------------------------------------------------------


def test_broken_packs_give_plain_messages_and_the_server_keeps_answering(tmp_path: Path) -> None:
    """**Validates: Requirements 22.8, 16.2**"""
    root = tmp_path / "repo"
    write_pack(root, "OB1_nodesign", design=None)
    write_pack(root, "OB2_badjson", design=b"{not json", report=PASSES_TEXT)
    write_pack(
        root,
        "OB3_problems",
        design=b'{"name": "p", "parts": [{"name": "body", "features": [{"block": "nope", "size": [1, 1, 1]}]}]}\n',
    )
    write_pack(root, "OB4_unreadable_report", design=GOOD_DESIGN, report="this is not a report\n", stl="part.stl")
    write_pack(root, "OB5_no_answers", design=GOOD_DESIGN, report=PASSES_TEXT, stl="part.stl", answers=None)
    expected_state = {
        "OB1_nodesign": "no_design",
        "OB2_badjson": "cant_be_read",
        "OB3_problems": "cant_be_read",
        "OB4_unreadable_report": "not_checked",
        "OB5_no_answers": "passes",
    }
    with running(root, loader=_default_loader) as env:
        status, overview, _ = env.ask("GET", "/api/overview?view=list")
        assert status == 200 and "Traceback" not in json.dumps(overview)
        assert {c["pack"]: c["state"] for c in overview["packs"]} == expected_state
        assert {c["pack"]: c["stateText"] for c in overview["packs"]}["OB2_badjson"] == "Can't be read"
        for pack in expected_state:
            status, view, _ = env.ask("GET", f"/api/packs/{pack}")
            text = json.dumps(view)
            assert status == 200, pack
            assert "Traceback" not in text and LEAK.search(view["status"]["line"]) is None, pack
            assert view["status"]["line"], pack
            assert all(LEAK.search(p) is None for p in view["problems"]), pack
            assert env.ask("GET", "/api/identity")[0] == 200
        problems = env.ask("GET", "/api/packs/OB3_problems")[1]["problems"]
        assert problems and all(isinstance(p, str) and p for p in problems)
        assert env.ask("GET", "/api/packs/OB4_unreadable_report")[1]["gate"]["holds"] is False
        assert env.ask("GET", "/api/packs/OB5_no_answers")[1]["title"] == "OB5 no answers"
        # The actions on a broken pack are refused in plain words.
        for pack in ("OB1_nodesign", "OB2_badjson", "OB3_problems", "OB4_unreadable_report"):
            status, body, _ = env.ask("GET", f"/api/packs/{pack}/part.stl")
            assert status == 409 and body["error"]["code"] == "not_ready" and "Traceback" not in json.dumps(body)
        status, body, _ = env.ask("POST", "/api/packs/OB1_nodesign/check", {})
        assert status == 409 and body["error"]["code"] == "no_design"
        assert env.ask("GET", "/api/identity")[0] == 200
