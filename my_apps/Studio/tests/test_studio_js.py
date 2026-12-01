"""Runs the page's Node.js tests (``tests/js/*.test.mjs``) and checks the page's templates against the server's.

The tests are skipped when Node.js is not installed. They need no network and no API key.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import studio_chat as chat

JS_DIR = Path(__file__).resolve().parent / "js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed, so the page's helpers are not run")

KINDS = ("make", "repair", "change", "message", "other")
TEXTS = ("", "   ", "hi", " lead and trail ", "x" * 2000, "x" * 2001, "\U0001f600" * 2000, "line one\nline two")
PACKS = (None, "", "OB1_galaxy_a36_case")


def _server_answer(call, kind, pack, text):  # type: ignore[no-untyped-def]
    try:
        return {"ok": True, "text": call(kind, pack, text)}
    except chat.TextRefused as refusal:
        return {"ok": False, "line": refusal.line}


def test_node_suite_passes() -> None:
    files = sorted(str(path) for path in JS_DIR.glob("*.test.mjs"))
    assert files, "no Node test files found"
    done = subprocess.run(
        [str(NODE), "--test", *files],
        cwd=str(JS_DIR),
        capture_output=True,
        text=True,
        timeout=120,
        stdin=subprocess.DEVNULL,
    )
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]


def test_page_templates_match_the_server() -> None:
    cases = [[kind, pack, text] for kind in KINDS for pack in PACKS for text in TEXTS]
    done = subprocess.run(
        [str(NODE), str(JS_DIR / "parity.mjs")],
        cwd=str(JS_DIR),
        input=json.dumps(cases),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    results = json.loads(done.stdout)
    assert len(results) == len(cases)
    for (kind, pack, text), got in zip(cases, results, strict=True):
        assert got["copy"] == _server_answer(chat.copy_text, kind, pack, text), (kind, pack, text[:20])
        assert got["message"] == _server_answer(chat.message_text, kind, pack, text), (kind, pack, text[:20])
