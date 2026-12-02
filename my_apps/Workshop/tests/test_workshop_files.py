"""Unit tests for workshop_files.py (Requirements 2.8, 15.4)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
import workshop_files as wf


@pytest.fixture
def log_path(tmp_path: Path) -> Iterator[Path]:
    path = tmp_path / "logs" / "workshop.log"
    yield path
    wf.close_log()


# --- bounded reads ---------------------------------------------------------------------------------------------------


def test_read_bounded_accepts_exactly_the_limit(tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_bytes(b"x" * wf.MAX_TEXT_BYTES)
    assert len(wf.read_bounded(file)) == wf.MAX_TEXT_BYTES


def test_read_bounded_refuses_one_byte_more(tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_bytes(b"x" * (wf.MAX_TEXT_BYTES + 1))
    with pytest.raises(wf.FileTooLargeError):
        wf.read_bounded(file)


def test_read_design_bytes_stops_at_1000001(tmp_path: Path) -> None:
    file = tmp_path / "design.json"
    file.write_bytes(b"x" * 2_000_000)
    assert len(wf.read_design_bytes(file)) == 1_000_001


# --- strict JSON -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [b'{"a": 1, "a": 2}', b'{"a": NaN}', b'{"a": Infinity}', b'{"a": 1e999}', b"\xff\xfe", b"{", b""],
)
def test_strict_json_refuses_with_one_error_type(text: bytes) -> None:
    with pytest.raises(wf.StrictJSONError):
        wf.parse_strict_json(text)


def test_strict_json_accepts_a_bom_and_nested_data() -> None:
    assert wf.parse_strict_json(b'\xef\xbb\xbf{"a": [1, 2.5, {"b": null}]}') == {"a": [1, 2.5, {"b": None}]}


# --- atomic write ----------------------------------------------------------------------------------------------------


def test_atomic_write_replaces_and_leaves_no_temporary_file(tmp_path: Path) -> None:
    target = tmp_path / "workshop.json"
    target.write_bytes(b"old")
    wf.atomic_write(target, b"new")
    assert target.read_bytes() == b"new"
    assert [p.name for p in tmp_path.iterdir()] == ["workshop.json"]


def test_atomic_write_failure_keeps_the_old_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "workshop.json"
    target.write_bytes(b"old")

    def refuse(source: object, destination: object) -> None:
        raise PermissionError("no")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(PermissionError):
        wf.atomic_write(target, b"new")
    monkeypatch.undo()
    assert target.read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["workshop.json"]


# --- the two-file write ----------------------------------------------------------------------------------------------


def test_two_files_both_change(tmp_path: Path) -> None:
    first, second = tmp_path / "answers.json", tmp_path / "notes.md"
    first.write_bytes(b"a0")
    second.write_bytes(b"n0")
    wf.write_two_files(first, b"a1", second, b"n1")
    assert (first.read_bytes(), second.read_bytes()) == (b"a1", b"n1")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["answers.json", "notes.md"]


def test_two_files_second_failure_puts_the_first_back(tmp_path: Path) -> None:
    first, second = tmp_path / "answers.json", tmp_path / "notes.md"
    first.write_bytes(b"a0")
    second.write_bytes(b"n0")

    def replace(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        if Path(target) == second:
            raise PermissionError("locked")
        os.replace(source, target)

    with pytest.raises(wf.TwoFileWriteError) as caught:
        wf.write_two_files(first, b"a1", second, b"n1", replace=replace)
    assert caught.value.rolled_back is True
    assert (first.read_bytes(), second.read_bytes()) == (b"a0", b"n0")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["answers.json", "notes.md"]


def test_two_files_first_failure_changes_nothing(tmp_path: Path) -> None:
    first, second = tmp_path / "answers.json", tmp_path / "notes.md"
    first.write_bytes(b"a0")
    second.write_bytes(b"n0")

    def replace(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        raise PermissionError("locked")

    with pytest.raises(wf.TwoFileWriteError) as caught:
        wf.write_two_files(first, b"a1", second, b"n1", replace=replace)
    assert caught.value.rolled_back is True
    assert (first.read_bytes(), second.read_bytes()) == (b"a0", b"n0")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["answers.json", "notes.md"]


def test_two_files_new_first_file_is_removed_on_rollback(tmp_path: Path) -> None:
    first, second = tmp_path / "shelf.json", tmp_path / "notes.md"
    second.write_bytes(b"n0")

    def replace(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        if Path(target) == second:
            raise PermissionError("locked")
        os.replace(source, target)

    with pytest.raises(wf.TwoFileWriteError):
        wf.write_two_files(first, b"s1", second, b"n1", replace=replace)
    assert not first.exists()
    assert second.read_bytes() == b"n0"


# --- lines, newlines and BOM -----------------------------------------------------------------------------------------


def test_append_line_adds_one_line_and_refuses_a_line_break(tmp_path: Path) -> None:
    file = tmp_path / "log.csv"
    wf.append_line(file, "a,b")
    wf.append_line(file, "c,d")
    assert file.read_bytes() == b"a,b\nc,d\n"
    with pytest.raises(ValueError):
        wf.append_line(file, "x\ny")


def test_newline_and_bom_helpers() -> None:
    assert wf.detect_newline(b"a\r\nb\r\nc\n") == "\r\n"
    assert wf.detect_newline(b"a\nb\r\n") == "\n"
    assert wf.split_bom(b"\xef\xbb\xbfabc") == (b"\xef\xbb\xbf", b"abc")
    assert wf.split_bom(b"abc") == (b"", b"abc")
    assert wf.with_newline("a\r\nb\rc\nd", "\r\n") == "a\r\nb\r\nc\r\nd"


# --- the Workshop_Log ------------------------------------------------------------------------------------------------


def test_log_writes_events_and_hides_a_registered_secret(log_path: Path) -> None:
    wf.configure_log(log_path)
    wf.register_secret("s3cret-token")
    wf.log_event("started", port=8750)
    wf.get_logger().info("the token is s3cret-token")
    for handler in wf.get_logger().handlers:
        handler.flush()
    text = log_path.read_text(encoding="utf-8")
    assert "started port=8750" in text
    assert "s3cret-token" not in text and "[redacted]" in text


def test_log_can_be_configured_twice_with_one_handler(log_path: Path) -> None:
    wf.configure_log(log_path)
    wf.configure_log(log_path)
    assert len([h for h in wf.get_logger().handlers if getattr(h, "_workshop_handler", False)]) == 1
