"""Runs the chat panel script against a stand-in DOM and a fake poll and send server with node (tests/js/chat_smoke.mjs).

Offline: node talks to no server and no browser, and no Kiro CLI is started. Skipped, with the reason, when node is not
installed.
"""

from __future__ import annotations

import shutil
import subprocess

import pytest
from conftest import WORKSHOP_DIR

SMOKE = WORKSHOP_DIR / "tests" / "js" / "chat_smoke.mjs"
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node is not installed, so the chat panel script cannot be run without a browser")
def test_the_chat_panel_runs_against_a_stand_in_dom_and_a_fake_server() -> None:
    assert NODE is not None
    done = subprocess.run(
        [NODE, str(SMOKE)],
        cwd=WORKSHOP_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=90,
        check=False,
    )
    failures = [line for line in done.stdout.splitlines() if line.startswith(("FAIL", "CRASH"))]
    assert done.returncode == 0 and not failures, "\n".join(failures) + done.stderr[-2000:]
    assert " 0 failed" in done.stdout
