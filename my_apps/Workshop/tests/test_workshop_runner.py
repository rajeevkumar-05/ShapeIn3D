"""Offline tests for workshop_runner: real child processes of the Python interpreter, no network, no API key.

No test here starts the real Check_Command: a stand-in start function replaces ``python -m shapein3d.parts check``.
"""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
import workshop_runner as runner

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
    result = runner.run_captured([PY, "-c", "import time; time.sleep(60)"], timeout=0.3)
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
    result = runner.run_logged([PY, "-c", "import time; time.sleep(60)"], log_path=log, timeout=0.3)
    assert result.timed_out
    assert log.read_text(encoding="ascii").rstrip().splitlines()[-1] == f"exit {result.returncode}"
    missing = tmp_path / "m.log"
    result = runner.run_logged([str(tmp_path / "no_such_program")], log_path=missing, timeout=5)
    assert result.returncode == -1
    assert missing.read_text(encoding="ascii").endswith("exit -1\n")


def test_the_check_log_is_named_for_the_workshop(tmp_path: Path) -> None:
    check = runner.CheckRunner(tmp_path, tmp_path / "logs")
    assert check.log_path("TL3_drill_guide") == tmp_path / "logs" / "workshop-check-TL3_drill_guide.log"
    default = runner.CheckRunner(tmp_path)
    assert default.log_path("PT2_seal") == tmp_path / ".venv" / "_logs" / "workshop-check-PT2_seal.log"


def test_check_runner_starts_the_check_command_with_an_argument_list(tmp_path: Path) -> None:
    started: list[tuple[list[str], dict[str, Any]]] = []

    def stand_in(args: list[str], **kwargs: Any) -> subprocess.Popen[Any]:
        started.append((args, kwargs))
        return subprocess.Popen([PY, "-c", "print('stand-in check')"], **kwargs)

    pack = tmp_path / "tools" / "TL1_guide"
    ends: list[runner.CheckEnd] = []
    check = runner.CheckRunner(tmp_path, tmp_path / "logs", popen=stand_in)
    check.run_check(pack, ends.append).join(60)
    assert len(started) == 1
    args, kwargs = started[0]
    assert args == [PY, "-m", "shapein3d.parts", "check", str(pack)]
    assert kwargs["shell"] is False
    assert kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["stderr"] is subprocess.STDOUT
    assert Path(kwargs["cwd"]) == tmp_path
    assert ends and ends[0].returncode == 0 and ends[0].pack == "TL1_guide"
    assert not check.is_running("TL1_guide")
    text = check.log_path("TL1_guide").read_text(encoding="utf-8")
    assert "stand-in check" in text and text.endswith("exit 0\n")


def test_check_runner_allows_one_check_per_pack_and_replaces_log(tmp_path: Path) -> None:
    release = tmp_path / "release"

    def sleeping_popen(args: list[str], **kwargs: Any) -> subprocess.Popen[Any]:
        code = f"import pathlib, time\nwhile not pathlib.Path({str(release)!r}).exists(): time.sleep(0.05)\nprint('run')"
        return subprocess.Popen([PY, "-c", code], **kwargs)

    check = runner.CheckRunner(tmp_path, tmp_path / "logs", popen=sleeping_popen)
    pack = tmp_path / "TL1_x"
    ended = threading.Event()
    thread = check.run_check(pack, lambda end: ended.set())
    assert check.is_running("TL1_x")
    with pytest.raises(runner.CheckAlreadyRunning):
        check.run_check(pack)
    release.write_text("go", encoding="ascii")
    thread.join(60)
    assert ended.is_set()
    assert not check.is_running("TL1_x")
    first = check.log_path("TL1_x").read_text(encoding="ascii")
    check.run_check(pack).join(60)  # runs again, and the log is replaced, not appended
    assert check.log_path("TL1_x").read_text(encoding="ascii") == first


def test_check_runner_timeout_is_recorded(tmp_path: Path) -> None:
    def sleeping_popen(args: list[str], **kwargs: Any) -> subprocess.Popen[Any]:
        return subprocess.Popen([PY, "-c", "import time; time.sleep(60)"], **kwargs)

    ends: list[runner.CheckEnd] = []
    check = runner.CheckRunner(tmp_path, tmp_path / "logs", timeout=0.3, popen=sleeping_popen)
    check.run_check(tmp_path / "PT2_y", ends.append).join(60)
    assert ends and ends[0].timed_out
    assert "Stopped after 0.3 s." in check.log_path("PT2_y").read_text(encoding="ascii")


def test_a_check_that_cannot_start_still_ends_and_frees_the_pack(tmp_path: Path) -> None:
    def refusing(args: list[str], **kwargs: Any) -> subprocess.Popen[Any]:
        raise OSError("no such program")

    ends: list[runner.CheckEnd] = []
    check = runner.CheckRunner(tmp_path, tmp_path / "logs", popen=refusing)
    check.run_check(tmp_path / "TL5_z", ends.append).join(60)
    assert ends and ends[0].returncode == -1 and not check.is_running("TL5_z")
    assert check.log_path("TL5_z").read_text(encoding="ascii").endswith("exit -1\n")
