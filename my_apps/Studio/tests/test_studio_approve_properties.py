"""Properties 22, 23 and 24: what Approve inserts, writing both files or neither, and idempotence."""

from __future__ import annotations

import json
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st
from studio_approve import APPROVALS_HEADING, FileOps, approve, approval_line

sha256s = st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)
versions = st.integers(1, 9)
days = st.dates().map(lambda d: d.isoformat())

# Text for old entries. None of it counts as an approval, and none has a run of 12 hex digits.
texts = st.one_of(
    st.sampled_from(["pen", "a ] bracket", 'quote " inside', "brace } {", '"answers": [', "back\\slash", "caf\u00e9 \u2713", ""]),
    st.text(alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="0123456789abcdefABCDEF"), max_size=12),
)
old_entries = st.lists(
    st.fixed_dictionaries(
        {"stage": st.sampled_from(["interview", "checkpoint 1"]), "answer": texts, "source": texts}
    ),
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
    text = json.dumps(value, indent=layout, separators=separators if layout is None else (",", ": "), ensure_ascii=draw(st.booleans()))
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


@given(answers_files(), notes_files(), versions, sha256s, days)
def test_approve_preserves_old_bytes_and_adds_one_entry_and_one_line(
    answers: bytes, notes: bytes, version: int, sha: str, day: str
) -> None:
    """**Validates: Requirements 10.1, 10.2, 10.3**"""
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
    assert f"version {version}, design {sha[:12]}" in entry["answer"]
    assert day in entry["source"]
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


class FailingOps:
    """FileOps whose second temporary write, or whose move of notes.md, fails."""

    def __init__(self, fail: str) -> None:
        self.fail = fail
        self.writes = 0
        self.real = FileOps()

    def ops(self) -> FileOps:
        def write_temp(path: Path, data: bytes) -> None:
            self.writes += 1
            if self.fail == "second_write" and self.writes == 2:
                raise OSError("injected")
            self.real.write_temp(path, data)

        def replace(source: Path, target: Path) -> None:
            if self.fail == "second_replace" and target.name == "notes.md":
                raise OSError("injected")
            self.real.replace(source, target)

        return FileOps(read=self.real.read, write_temp=write_temp, replace=replace, remove=self.real.remove)


@given(answers_files(), notes_files(), versions, sha256s, st.sampled_from(["none", "second_write", "second_replace"]))
def test_approve_writes_both_files_or_neither(answers: bytes, notes: bytes, version: int, sha: str, fail: str) -> None:
    """**Validates: Requirements 10.4**"""
    with pack_with(answers, notes) as folder:
        result = approve(folder, version, sha, today="2026-12-01", ops=FailingOps(fail).ops())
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
        "answer": f"Approved in ShapeIn3D Studio: version {version}, design {sha[:12]}.",
        "source": "the person",
    }
    position = draw(st.integers(0, len(entries)))
    return draw(answers_files([*entries[:position], approved, *entries[position:]]))


@given(st.data(), notes_files(), versions, sha256s, days)
def test_approve_of_an_approved_version_changes_nothing(
    data: st.DataObject, notes: bytes, version: int, sha: str, day: str
) -> None:
    """**Validates: Requirements 10.5**"""
    answers = data.draw(approved_answers(sha, version))
    with pack_with(answers, notes) as folder:
        result = approve(folder, version, sha, today=day)
        assert (folder / "answers.json").read_bytes() == answers
        assert (folder / "notes.md").read_bytes() == notes
        assert sorted(p.name for p in folder.iterdir()) == ["answers.json", "notes.md"]
    assert result.outcome == "already" and result.approved
