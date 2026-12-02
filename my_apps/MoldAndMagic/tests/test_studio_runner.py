"""Offline tests for studio_runner: real child processes, no network, no API key."""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

import studio_runner as runner

PY = sys.executable


def test_flags_match_the_system() -> None:
    kwargs = runner.child_popen_kwargs()
    if runner.IS_WINDOWS:
        assert kwargs["creationflags"] & 0x08000000
    else:
        assert kwargs == {"start_new_session": True}


def test_run_captured_reads_both_streams() -> None:
    code = "import sys; print('out'); print('err', file=sys.stderr)"
    result = runner.run_captured([PY, "-c", code], timeout=60)
    assert result.ok
    assert result.stdout.strip() == b"out"
    assert result.stderr.strip() == b"err"


def test_run_captured_stdin_is_null() -> None:
    result = runner.run_captured([PY, "-c", "import sys; print(repr(sys.stdin.read()))"], timeout=60)
    assert result.stdout.strip() == b"''"


def test_run_captured_timeout_kills() -> None:
    result = runner.run_captured([PY, "-c", "import time; time.sleep(60)"], timeout=1)
    assert result.timed_out
    assert not result.ok


def test_run_logged_log_ends_with_exit_code(tmp_path: Path) -> None:
    log = tmp_path / "logs" / "a.log"
    result = runner.run_logged([PY, "-c", "print('hello'); raise SystemExit(3)"], log_path=log, timeout=60)
    assert result.returncode == 3
    text = log.read_text(encoding="ascii")
    assert "hello" in text
    assert text.endswith("exit 3\n")


def test_run_logged_timeout_and_unstartable(tmp_path: Path) -> None:
    log = tmp_path / "t.log"
    result = runner.run_logged([PY, "-c", "import time; time.sleep(60)"], log_path=log, timeout=1)
    assert result.timed_out
    assert log.read_text(encoding="ascii").rstrip().splitlines()[-1] == f"exit {result.returncode}"
    missing = tmp_path / "m.log"
    result = runner.run_logged([str(tmp_path / "no_such_program")], log_path=missing, timeout=5)
    assert result.returncode == -1
    assert missing.read_text(encoding="ascii").endswith("exit -1\n")


def test_check_runner_runs_real_check_on_pack_without_design(tmp_path: Path) -> None:
    pack = tmp_path / "packs" / "OB1_empty"
    pack.mkdir(parents=True)
    ends: list[runner.CheckEnd] = []
    check = runner.CheckRunner(tmp_path, tmp_path / "logs")
    check.run_check(pack, ends.append).join(300)
    assert len(ends) == 1
    assert ends[0].returncode == 2  # a missing design: no new report
    assert not check.is_running("OB1_empty")
    assert check.log_path("OB1_empty").read_text(encoding="utf-8").endswith("exit 2\n")


def test_check_runner_allows_one_check_per_pack_and_replaces_log(tmp_path: Path) -> None:
    release = tmp_path / "release"

    def sleeping_popen(args: list[str], **kwargs: Any) -> subprocess.Popen[Any]:
        code = f"import pathlib, time\nwhile not pathlib.Path({str(release)!r}).exists(): time.sleep(0.05)\nprint('run')"
        return subprocess.Popen([PY, "-c", code], **kwargs)

    check = runner.CheckRunner(tmp_path, tmp_path / "logs", popen=sleeping_popen)
    pack = tmp_path / "OB1_x"
    ended = threading.Event()
    thread = check.run_check(pack, lambda end: ended.set())
    assert check.is_running("OB1_x")
    with pytest.raises(runner.CheckAlreadyRunning):
        check.run_check(pack)
    release.write_text("go", encoding="ascii")
    thread.join(60)
    assert ended.is_set()
    assert not check.is_running("OB1_x")
    first = check.log_path("OB1_x").read_text(encoding="ascii")
    check.run_check(pack).join(60)  # runs again, and the log is replaced, not appended
    assert check.log_path("OB1_x").read_text(encoding="ascii") == first


def test_check_runner_timeout_is_recorded(tmp_path: Path) -> None:
    def sleeping_popen(args: list[str], **kwargs: Any) -> subprocess.Popen[Any]:
        return subprocess.Popen([PY, "-c", "import time; time.sleep(60)"], **kwargs)

    ends: list[runner.CheckEnd] = []
    check = runner.CheckRunner(tmp_path, tmp_path / "logs", timeout=1, popen=sleeping_popen)
    check.run_check(tmp_path / "OB2_y", ends.append).join(60)
    assert ends and ends[0].timed_out
