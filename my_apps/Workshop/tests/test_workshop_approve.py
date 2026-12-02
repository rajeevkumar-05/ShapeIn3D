"""``workshop_approve``: what Approve inserts, writing both files or neither, and idempotence (Req 12.1).

Adapted from the Studio's Approve tests with "ShapeIn3D Workshop" in the texts. Offline, in temporary folders. The
Hypothesis tests are bounded to keep the Workshop_Tests under two minutes.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from workshop_approve import (
    APPROVALS_HEADING,
    MSG_WRITE_FAILED,
    MSG_WRITE_FAILED_PARTIAL,
    ApproveResult,
    FileOps,
    approval_entry,
    approval_line,
    approve,
)

SHA = "3f2a9c01b7de" + "0" * 52
DAY = "2026-12-01"
ENTRY_ANSWER = "Approved in ShapeIn3D Workshop: version 4, design 3f2a9c01b7de."

# --- Examples --------------------------------------------------------------------------------------------------------


def make_pack(folder: Path, answers: bytes, notes: bytes) -> Path:
    (folder / "answers.json").write_bytes(answers)
    (folder / "notes.md").write_bytes(notes)
    return folder


def run(pack: Path, **kwargs: FileOps) -> ApproveResult:
    return approve(pack, 4, SHA, today=DAY, **kwargs)


def test_the_entry_and_the_line_name_the_workshop() -> None:
    entry = approval_entry(4, SHA, DAY)
    assert entry == {
        "stage": "checkpoint 2",
        "question": "Do you approve the checked part?",
        "answer": ENTRY_ANSWER,
        "source": f"the person, ShapeIn3D Workshop, {DAY}",
    }
    line = approval_line(4, SHA, DAY)
    assert line == f"- {DAY}: the person approved version 4 (design 3f2a9c01b7de) in ShapeIn3D Workshop; the check passed."
    assert "\n" not in line and "Studio" not in line


def test_indented_file_keeps_layout_and_old_bytes(tmp_path: Path) -> None:
    old = json.dumps({"object": "pen", "answers": [{"stage": "s", "answer": "a"}], "x": [1]}, indent=2).encode()
    pack = make_pack(tmp_path, old, b"# Notes\n\n## Approvals\n- earlier\n\n## Other\ntext\n")
    result = run(pack)
    assert result.outcome == "approved" and result.approved and result.version == 4
    new = (pack / "answers.json").read_text()
    data = json.loads(new)
    assert data["answers"][-1]["answer"] == ENTRY_ANSWER and len(data["answers"]) == 2
    assert '    {\n      "stage": "checkpoint 2",' in new
    notes = (pack / "notes.md").read_text()
    assert "- earlier\n- 2026-12-01: the person approved version 4 (design 3f2a9c01b7de)" in notes
    assert notes.index("## Other") > notes.index("approved version 4")
    assert not list(tmp_path.glob(".*.tmp"))


def test_crlf_bom_and_a_notes_file_with_no_approvals_section(tmp_path: Path) -> None:
    old = b'\xef\xbb\xbf{\r\n  "answers": [\r\n    {"stage": "s", "answer": "a"}\r\n  ]\r\n}\r\n'
    pack = make_pack(tmp_path, old, b"# Notes\r\n")
    assert run(pack).outcome == "approved"
    raw = (pack / "answers.json").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and b"\n" not in raw.replace(b"\r\n", b"")
    assert json.loads(raw.decode("utf-8-sig"))["answers"][1]["stage"] == "checkpoint 2"
    notes = (pack / "notes.md").read_bytes()
    assert notes.startswith(b"# Notes\r\n## Approvals\r\n\r\n- 2026-12-01:") and notes.endswith(b"passed.\r\n")


def test_empty_answers_array_and_notes_without_a_final_newline(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, b'{\n  "answers": []\n}\n', b"no newline at end")
    assert run(pack).outcome == "approved"
    assert len(json.loads((pack / "answers.json").read_text())["answers"]) == 1
    assert (pack / "notes.md").read_text().startswith("no newline at end\n## Approvals\n\n- ")


def test_an_approved_version_writes_nothing(tmp_path: Path) -> None:
    old = json.dumps({"answers": [{"stage": "checkpoint 2", "answer": ENTRY_ANSWER}]}).encode()
    pack = make_pack(tmp_path, old, b"x\n")
    result = run(pack)
    assert result.outcome == "already" and result.approved
    assert (pack / "answers.json").read_bytes() == old and (pack / "notes.md").read_bytes() == b"x\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["answers.json", "notes.md"]


def test_files_that_are_not_in_the_usual_form_are_refused(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, b'{"answers": [1]}', b"x\n")
    assert run(pack).code == "files_not_usual"
    pack = make_pack(tmp_path, b'{"answers": [], "answers": []}', b"x\n")
    assert run(pack).code == "files_not_usual"
    pack = make_pack(tmp_path, b'{"answers": []}', b"\xff\xfe")
    refused = run(pack)
    assert refused.code == "files_not_usual" and not refused.approved
    assert "ShapeIn3D Workshop" in refused.message
    (pack / "notes.md").unlink()
    assert run(pack).code == "files_not_usual"


def test_a_file_that_changed_is_refused_and_nothing_is_written(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, b'{"answers": []}', b"x\n")
    real = FileOps()
    calls = {"n": 0}

    def read(path: Path) -> bytes:
        calls["n"] += 1
        data = real.read(path)
        return data + b" " if calls["n"] > 2 and path.name == "notes.md" else data

    result = run(pack, ops=FileOps(read=read))
    assert result.code == "files_changed" and "Click Approve again" in result.message
    assert (pack / "answers.json").read_bytes() == b'{"answers": []}'
    assert not list(tmp_path.glob(".*.tmp"))


@pytest.mark.parametrize("fail_on", ["answers.json", "notes.md"])
def test_a_failed_move_leaves_both_files_as_they_were(tmp_path: Path, fail_on: str) -> None:
    pack = make_pack(tmp_path, b'{"answers": []}', b"x\n")

    def replace(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        if Path(target).name == fail_on:
            raise OSError("boom")
        os.replace(source, target)

    result = run(pack, ops=FileOps(replace=replace))
    assert result.code == "write_failed" and result.message == MSG_WRITE_FAILED
    assert (pack / "answers.json").read_bytes() == b'{"answers": []}'
    assert (pack / "notes.md").read_bytes() == b"x\n"
    assert not list(tmp_path.glob(".*.tmp"))


def test_a_failed_temporary_write_leaves_both_files_as_they_were(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, b'{"answers": []}', b"x\n")
    with mock.patch("workshop_files.tempfile.mkstemp", side_effect=OSError("disk full")):
        result = run(pack)
    assert result.code == "write_failed" and result.message == MSG_WRITE_FAILED
    assert (pack / "answers.json").read_bytes() == b'{"answers": []}'
    assert (pack / "notes.md").read_bytes() == b"x\n"


def test_a_rollback_that_fails_says_so(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, b'{"answers": []}', b"x\n")
    real_replace = os.replace

    def replace(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        if Path(target).name == "notes.md":
            raise OSError("boom")
        real_replace(source, target)

    with mock.patch("workshop_files.os.replace", side_effect=OSError("no rollback")):
        result = run(pack, ops=FileOps(replace=replace))
    assert result.code == "write_failed" and result.message == MSG_WRITE_FAILED_PARTIAL
    assert "Ask Kiro" in result.message


# --- Properties (bounded) ---------------------------------------------------------------------------------------------

sha256s = st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)
versions = st.integers(1, 9)
days = st.dates().map(lambda d: d.isoformat())

# Text for old entries. None of it counts as an approval, and none has a run of 12 hex digits.
texts = st.one_of(
    st.sampled_from(["pen", "a ] bracket", 'quote " inside', "brace } {", '"answers": [', "back\\slash", "caf\u00e9 \u2713", ""]),
    st.text(alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="0123456789abcdefABCDEF"), max_size=12),
)
old_entries = st.lists(
    st.fixed_dictionaries({"stage": st.sampled_from(["interview", "checkpoint 1"]), "answer": texts, "source": texts}),
    max_size=4,
)
layouts = st.sampled_from([None, 1, 2, 4, "\t"])
newlines = st.sampled_from(["\n", "\r\n"])


@st.composite
def answers_files(draw: st.DrawFn, entries: list[dict[str, str]] | None = None) -> bytes:
    items = entries if entries is not None else draw(old_entries)
    value: dict[str, object] = {"object": draw(texts), "answers": items}
    if draw(st.booleans()):
        value["extra"] = {"list": [1, 2, {"answers": []}], "text": draw(texts)}
    if draw(st.booleans()):
        value = dict(reversed(list(value.items())))
    layout = draw(layouts)
    separators = (", ", ": ") if layout is not None else draw(st.sampled_from([(", ", ": "), (",", ":")]))
    text = json.dumps(
        value, indent=layout, separators=separators if layout is None else (",", ": "), ensure_ascii=draw(st.booleans())
    )
    if draw(st.booleans()):
        text += "\n"
    newline = draw(newlines)
    data = text.replace("\n", newline).encode("utf-8")
    return (b"\xef\xbb\xbf" if draw(st.booleans()) else b"") + data


@st.composite
def notes_files(draw: st.DrawFn) -> bytes:
    newline = draw(newlines)
    body = st.sampled_from(["- a note", "Some text", "", "- earlier approval", "[link](x)", "### Sub heading"])
    before = draw(st.lists(body, max_size=3))
    section = draw(st.lists(st.sampled_from(["- first", "- second", ""]), max_size=3))
    after = draw(st.lists(st.sampled_from(["## Check count", "Failed checks in a row: 0", "# Other"]), max_size=3))
    lines = ["# Notes", *before]
    if draw(st.booleans()):
        lines += [APPROVALS_HEADING, *section]
        if after:
            lines += ["", *after]
    text = newline.join(lines)
    if draw(st.booleans()):
        text += newline
    return text.encode("utf-8")


@contextmanager
def pack_with(answers: bytes, notes: bytes) -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as raw:
        folder = Path(raw)
        (folder / "answers.json").write_bytes(answers)
        (folder / "notes.md").write_bytes(notes)
        yield folder


def one_insertion(old: str, new: str) -> str | None:
    """The inserted text when ``new`` is ``old`` with exactly one insertion, otherwise None."""
    extra = len(new) - len(old)
    if extra <= 0:
        return None
    common = 0
    while common < len(old) and old[common] == new[common]:
        common += 1
    for position in range(common, -1, -1):
        if new[:position] == old[:position] and new[position + extra :] == old[position:]:
            return new[position : position + extra]
    return None


def split(data: bytes) -> tuple[bytes, str]:
    bom = b"\xef\xbb\xbf" if data.startswith(b"\xef\xbb\xbf") else b""
    return bom, data[len(bom) :].decode("utf-8")


def uses_crlf(text: str) -> bool:
    return text.count("\r\n") > text.count("\n") - text.count("\r\n")


@settings(max_examples=30)
@given(answers_files(), notes_files(), versions, sha256s, days)
def test_approve_preserves_old_bytes_and_adds_one_entry_and_one_line(
    answers: bytes, notes: bytes, version: int, sha: str, day: str
) -> None:
    """**Validates: Requirements 12.1**"""
    with pack_with(answers, notes) as folder:
        result = approve(folder, version, sha, today=day)
        assert result.outcome == "approved"
        new_answers = (folder / "answers.json").read_bytes()
        new_notes = (folder / "notes.md").read_bytes()
        assert not list(folder.glob(".*.tmp"))

    old_bom, old_text = split(answers)
    new_bom, new_text = split(new_answers)
    assert new_bom == old_bom
    inserted = one_insertion(old_text, new_text)
    assert inserted is not None
    old_value = json.loads(old_text)
    new_value = json.loads(new_text)
    assert new_value["answers"][:-1] == old_value["answers"]
    assert len(new_value["answers"]) == len(old_value["answers"]) + 1
    entry = new_value["answers"][-1]
    assert entry["stage"] == "checkpoint 2"
    assert f"Approved in ShapeIn3D Workshop: version {version}, design {sha[:12]}." == entry["answer"]
    assert entry["source"] == f"the person, ShapeIn3D Workshop, {day}"
    assert {k: v for k, v in new_value.items() if k != "answers"} == {k: v for k, v in old_value.items() if k != "answers"}
    if "\n" in old_text:
        crlf = uses_crlf(old_text)
        assert inserted.count("\r\n") == (inserted.count("\n") if crlf else 0)
        assert crlf or "\r" not in inserted

    notes_bom, old_notes = split(notes)
    new_notes_bom, new_notes_text = split(new_notes)
    assert new_notes_bom == notes_bom
    line = approval_line(version, sha, day)
    inserted_notes = one_insertion(old_notes, new_notes_text)
    assert inserted_notes is not None
    assert new_notes_text.count(line) == 1 and line in inserted_notes
    lines = new_notes_text.splitlines()
    assert lines.count(APPROVALS_HEADING) == 1
    start = lines.index(APPROVALS_HEADING)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith(("# ", "## "))), len(lines))
    assert line in lines[start + 1 : end]
    if APPROVALS_HEADING not in old_notes.splitlines():
        assert new_notes_text.startswith(old_notes) and lines[-1] == line


@settings(max_examples=25)
@given(answers_files(), notes_files(), versions, sha256s, st.sampled_from(["none", "first_replace", "second_replace"]))
def test_approve_writes_both_files_or_neither(answers: bytes, notes: bytes, version: int, sha: str, fail: str) -> None:
    """**Validates: Requirements 12.1**"""

    def replace(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        name = Path(target).name
        if (fail == "first_replace" and name == "answers.json") or (fail == "second_replace" and name == "notes.md"):
            raise OSError("injected")
        os.replace(source, target)

    with pack_with(answers, notes) as folder:
        result = approve(folder, version, sha, today="2026-12-01", ops=FileOps(replace=replace))
        after_answers = (folder / "answers.json").read_bytes()
        after_notes = (folder / "notes.md").read_bytes()
        assert not list(folder.glob(".*.tmp"))
    if fail == "none":
        assert result.outcome == "approved"
        assert after_answers != answers and after_notes != notes
    else:
        assert result.outcome == "refused" and result.code == "write_failed"
        assert after_answers == answers and after_notes == notes


@st.composite
def approved_answers(draw: st.DrawFn, sha: str, version: int) -> bytes:
    entries = draw(old_entries)
    approved = {
        "stage": "checkpoint 2",
        "question": "Do you approve the checked part?",
        "answer": f"Approved in ShapeIn3D Workshop: version {version}, design {sha[:12]}.",
        "source": "the person",
    }
    position = draw(st.integers(0, len(entries)))
    return draw(answers_files([*entries[:position], approved, *entries[position:]]))


@settings(max_examples=25)
@given(st.data(), notes_files(), versions, sha256s, days)
def test_approve_of_an_approved_version_changes_nothing(
    data: st.DataObject, notes: bytes, version: int, sha: str, day: str
) -> None:
    """**Validates: Requirements 12.1**"""
    answers = data.draw(approved_answers(sha, version))
    with pack_with(answers, notes) as folder:
        result = approve(folder, version, sha, today=day)
        assert (folder / "answers.json").read_bytes() == answers
        assert (folder / "notes.md").read_bytes() == notes
        assert sorted(p.name for p in folder.iterdir()) == ["answers.json", "notes.md"]
    assert result.outcome == "already" and result.approved
