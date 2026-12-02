"""Unit tests for studio_files.py (Requirements 2.7, 10.3)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

import studio_files as sf


@pytest.fixture
def log_path(tmp_path: Path) -> Iterator[Path]:
    path = tmp_path / "logs" / "studio.log"
    yield path
    sf.close_log()


# --- bounded reads ---------------------------------------------------------------------------------------------------


def test_read_bounded_accepts_exactly_the_limit(tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_bytes(b"x" * sf.MAX_TEXT_BYTES)
    assert len(sf.read_bounded(file)) == sf.MAX_TEXT_BYTES


def test_read_bounded_refuses_one_byte_more(tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_bytes(b"x" * (sf.MAX_TEXT_BYTES + 1))
    with pytest.raises(sf.FileTooLargeError):
        sf.read_bounded(file)


def test_read_design_bytes_stops_at_1000001(tmp_path: Path) -> None:
    file = tmp_path / "design.json"
    file.write_bytes(b"x" * 2_000_000)
    assert len(sf.read_design_bytes(file)) == 1_000_001


# --- strict JSON -----------------------------------------------------------------------------------------------------


def test_strict_json_accepts_plain_and_bom() -> None:
    assert sf.parse_strict_json(b'{"a": [1, 2.5, "x"]}') == {"a": [1, 2.5, "x"]}
    assert sf.parse_strict_json(sf.UTF8_BOM + b'{"a": 1}') == {"a": 1}


@pytest.mark.parametrize(
    "text",
    [
        b'{"a": 1, "a": 2}',
        b'{"o": {"k": 1, "k": 1}}',
        b'{"a": NaN}',
        b'{"a": Infinity}',
        b'{"a": -Infinity}',
        b'{"a": 1e999}',
        b'{"a": ',
        b"\xff\xfe",
        b"[" * 100000,
    ],
)
def test_strict_json_refuses(text: bytes) -> None:
    with pytest.raises(sf.StrictJSONError):
        sf.parse_strict_json(text)


# --- atomic write and append -----------------------------------------------------------------------------------------


def test_atomic_write_replaces_and_leaves_no_temp(tmp_path: Path) -> None:
    file = tmp_path / "f.json"
    file.write_bytes(b"old")
    sf.atomic_write(file, b"new")
    assert file.read_bytes() == b"new"
    assert [p.name for p in tmp_path.iterdir()] == ["f.json"]


def test_atomic_write_interrupted_keeps_old_file_and_removes_temp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = tmp_path / "f.json"
    file.write_bytes(b"old")

    def boom(src: object, dst: object) -> None:
        raise OSError("injected")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError, match="injected"):
        sf.atomic_write(file, b"new")
    assert file.read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["f.json"]


def test_atomic_write_creates_a_new_file(tmp_path: Path) -> None:
    file = tmp_path / "new.txt"
    sf.atomic_write(file, b"hello")
    assert file.read_bytes() == b"hello"


def test_append_line_adds_one_line_each_time(tmp_path: Path) -> None:
    file = tmp_path / "h.jsonl"
    sf.append_line(file, '{"n":1}')
    sf.append_line(file, '{"n":2}')
    assert file.read_bytes() == b'{"n":1}\n{"n":2}\n'


def test_append_line_refuses_a_line_break(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        sf.append_line(tmp_path / "h.jsonl", "a\nb")
    assert not (tmp_path / "h.jsonl").exists()


# --- newline style and BOM -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"a\nb\nc\n", "\n"),
        (b"a\r\nb\r\nc\n", "\r\n"),
        (b"a\r\nb\nc\n", "\n"),  # a tie goes to LF
        (b"a\r\nb\r\n", "\r\n"),
        (b"no break", "\n"),
        (b"", "\n"),
    ],
)
def test_detect_newline(data: bytes, expected: str) -> None:
    assert sf.detect_newline(data) == expected


def test_split_bom_and_with_newline() -> None:
    assert sf.split_bom(sf.UTF8_BOM + b"abc") == (sf.UTF8_BOM, b"abc")
    assert sf.split_bom(b"abc") == (b"", b"abc")
    assert sf.with_newline("a\nb\r\nc\rd", "\r\n") == "a\r\nb\r\nc\r\nd"
    assert sf.with_newline("a\r\nb", "\n") == "a\nb"


# --- the Studio_Log --------------------------------------------------------------------------------------------------


def test_log_rotates_at_1mb_keeping_one_old_copy(log_path: Path) -> None:
    logger = sf.configure_log(log_path)
    line = "x" * 1000
    for _ in range(2500):
        logger.info(line)
    sf.close_log()
    names = sorted(p.name for p in log_path.parent.iterdir())
    assert names == ["studio.log", "studio.log.1"]
    assert log_path.stat().st_size <= sf.LOG_MAX_BYTES


def test_every_module_gets_the_same_logger_and_configure_is_repeatable(log_path: Path) -> None:
    sf.configure_log(log_path)
    sf.configure_log(log_path)
    assert sf.get_logger() is sf.get_logger()
    assert sum(1 for h in sf.get_logger().handlers if getattr(h, "_studio_handler", False)) == 1
    sf.log_event("chat_started", code=3)
    sf.close_log()
    assert "chat_started code=3" in log_path.read_text(encoding="utf-8")


def test_log_redacts_a_registered_secret(log_path: Path) -> None:
    sf.configure_log(log_path)
    sf.register_secret("tok-123456")
    sf.get_logger().info("request with %s", "tok-123456")
    sf.close_log()
    text = log_path.read_text(encoding="utf-8")
    assert "tok-123456" not in text
    assert "[redacted]" in text
    sf._secrets.discard("tok-123456")
