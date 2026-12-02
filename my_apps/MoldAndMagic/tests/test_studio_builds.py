"""Property 16 and unit tests for the BuildManager. The worker is replaced by a fake runner (no process starts)."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from studio_builds import (
    STATE_FAILED,
    STATE_READY,
    STATE_TOO_LARGE,
    BuildManager,
)
from studio_runner import CapturedResult

DOC = {
    "format": "studio-build-1",
    "parts": [{"name": "a", "vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0], "triangles": [0, 1, 2], "size": [1, 1, 0],
               "volume_cm3": None, "volume_problem": "x"}],
    "components": [], "not_built": [], "problems": [], "triangles": 1,
}


def _ok(doc: dict[str, Any] = DOC) -> CapturedResult:
    return CapturedResult(0, json.dumps(doc).encode(), b"", False)


class FakeRunner:
    def __init__(self, result: CapturedResult | None = None) -> None:
        self.calls: list[str] = []
        self.result = result

    def __call__(self, args: list[str], **_: Any) -> CapturedResult:
        self.calls.append(Path(args[-1]).name)
        return self.result if self.result is not None else _ok()


@given(st.lists(st.sampled_from(["h1", "h2", "h3", "h4", "h5"]), min_size=1, max_size=25))
def test_a_built_design_is_cached_by_its_hash(requests: list[str]) -> None:
    """**Property 16: A built design is cached by its hash** **Validates: Requirements 4.6**"""
    runner = FakeRunner()
    manager = BuildManager(runner=runner)
    try:
        payloads: dict[str, Any] = {}
        for sha in requests:
            manager.request(sha, Path(sha))
            status = manager.wait(sha)
            assert status.state == STATE_READY
            if sha in payloads:
                assert status.payload is payloads[sha]
            payloads[sha] = status.payload
        assert sorted(runner.calls) == sorted(set(requests))
    finally:
        manager.shutdown()


def test_the_cache_keeps_at_most_eight_and_drops_the_least_recently_used() -> None:
    runner = FakeRunner()
    manager = BuildManager(runner=runner)
    try:
        for i in range(8):
            manager.request(f"h{i}", Path(f"h{i}"))
            manager.wait(f"h{i}")
        manager.status("h0")  # h0 is now the most recently used
        manager.request("h8", Path("h8"))
        manager.wait("h8")
        cached = manager.cached_hashes()
        assert len(cached) == 8 and "h0" in cached and "h1" not in cached
    finally:
        manager.shutdown()


def test_the_cache_is_limited_by_bytes() -> None:
    manager = BuildManager(runner=FakeRunner(), max_bytes=1)
    try:
        for name in ("a", "b"):
            manager.request(name, Path(name))
            manager.wait(name)
        assert manager.cached_hashes() == ["b"]
    finally:
        manager.shutdown()


def test_the_open_pack_is_built_first() -> None:
    gate = threading.Event()
    started = threading.Event()
    order: list[str] = []

    def runner(args: list[str], **_: Any) -> CapturedResult:
        order.append(Path(args[-1]).name)
        started.set()
        gate.wait(10)
        return _ok()

    manager = BuildManager(runner=runner)
    try:
        manager.request("a", Path("a"))
        assert started.wait(10)
        manager.request("b", Path("b"))
        manager.request("c", Path("c"))
        manager.request("d", Path("d"), priority=True)
        manager.request("c", Path("c"), priority=True)  # already queued: moved, not queued twice
        gate.set()
        manager.wait("b")
        manager.wait("d")
        assert order == ["a", "c", "d", "b"]
    finally:
        gate.set()
        manager.shutdown()


@pytest.mark.parametrize(
    "result",
    [
        CapturedResult(-9, b"", b"", True),
        CapturedResult(1, b"", b"boom", False),
        CapturedResult(-11, b"", b"", False),
        CapturedResult(0, b"not json", b"", False),
        CapturedResult(0, json.dumps({**DOC, "format": "other"}).encode(), b"", False),
        CapturedResult(0, json.dumps(DOC).encode() + b"\n" + json.dumps(DOC).encode(), b"", False),
        CapturedResult(0, json.dumps({**DOC, "parts": [{**DOC["parts"][0], "triangles": [0, 1, 7]}]}).encode(), b"", False),
    ],
)
def test_a_bad_worker_is_a_failure_and_the_manager_keeps_working(result: CapturedResult) -> None:
    manager = BuildManager(runner=FakeRunner(result))
    try:
        manager.request("x", Path("x"))
        status = manager.wait("x")
        assert status.state == STATE_FAILED and status.message
        assert manager.cached_hashes() == []
    finally:
        manager.shutdown()


def test_a_design_over_a_million_triangles_is_too_large() -> None:
    manager = BuildManager(runner=FakeRunner(), max_triangles=0)
    try:
        manager.request("x", Path("x"))
        status = manager.wait("x")
        assert status.state == STATE_TOO_LARGE and status.payload is None and "preview.html" in (status.message or "")
    finally:
        manager.shutdown()


def test_the_workers_standard_error_goes_to_the_log(caplog: pytest.LogCaptureFixture) -> None:
    import logging

    from studio_files import get_logger

    logger = get_logger()
    logger.addHandler(caplog.handler)
    old = logger.level
    logger.setLevel(logging.INFO)
    manager = BuildManager(runner=FakeRunner(CapturedResult(0, json.dumps(DOC).encode(), b"warning text", False)))
    try:
        manager.request("x", Path("x"))
        manager.wait("x")
        assert "warning text" in caplog.text
    finally:
        logger.removeHandler(caplog.handler)
        logger.setLevel(old)
        manager.shutdown()
