"""Offline checks of the test harness itself (conftest.py)."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT, WORKSHOP_DIR, OfflineGuardError


def test_workshop_dir_is_first_on_sys_path() -> None:
    # pytest itself may put the tests folder in front of it.
    assert str(WORKSHOP_DIR) in sys.path[:2]
    assert WORKSHOP_DIR == REPO_ROOT / "my_apps" / "BenchKeeper"


def test_no_api_key_variable_is_left() -> None:
    assert [n for n in os.environ if n.upper().endswith("_API_KEY")] == []


def test_non_loopback_socket_is_refused() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock, pytest.raises(OfflineGuardError):
        sock.connect(("192.0.2.1", 80))


def test_kiro_cli_cannot_be_started() -> None:
    with pytest.raises(OfflineGuardError):
        subprocess.Popen(["kiro-cli", "--version"])


def test_temp_repo_has_the_minimal_layout(temp_repo: Path, temp_workshop: Path) -> None:
    assert temp_workshop == temp_repo / "my_apps" / "BenchKeeper"
    for part in (
        "Assets",
        "tools",
        "parts",
        "examples/tools",
        "examples/parts",
    ):
        assert (temp_workshop / part).is_dir()
    for part in ("packs", "catalogue", ".kiro/hooks", ".venv/_logs"):
        assert (temp_repo / part).is_dir()
    assert not (temp_repo / ".kiro" / "settings").exists()
    assert not (temp_workshop / "workshop.json").exists()


def test_written_paths_records_writes(tmp_path: Path, written_paths: list[str]) -> None:
    target = tmp_path / "x.txt"
    target.write_text("x", encoding="utf-8")
    assert str(target) in written_paths


def test_layout_files_exist() -> None:
    for name in ("main.py", "tools/.gitkeep", "parts/.gitkeep", "Assets", "examples/tools", "examples/parts"):
        assert (WORKSHOP_DIR / name).exists()
