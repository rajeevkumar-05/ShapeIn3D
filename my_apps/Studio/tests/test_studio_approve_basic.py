"""Examples for studio_approve: layouts, notes section, refusals and the rollback."""

from __future__ import annotations

import json
from pathlib import Path

from studio_approve import FileOps, approve

SHA = "3f2a9c01b7de" + "0" * 52
DAY = "2026-12-01"
ENTRY_ANSWER = "Approved in ShapeIn3D Studio: version 4, design 3f2a9c01b7de."


def make_pack(tmp_path: Path, answers: bytes, notes: bytes) -> Path:
    (tmp_path / "answers.json").write_bytes(answers)
    (tmp_path / "notes.md").write_bytes(notes)
    return tmp_path


def run(pack: Path, **kwargs: object):  # type: ignore[no-untyped-def]
    return approve(pack, 4, SHA, today=DAY, **kwargs)  # type: ignore[arg-type]


def test_indented_file_keeps_layout_and_old_bytes(tmp_path: Path) -> None:
    old = json.dumps({"object": "pen", "answers": [{"stage": "s", "answer": "a"}], "x": [1]}, indent=2).encode()
    pack = make_pack(tmp_path, old, b"# Notes\n\n## Approvals\n- earlier\n\n## Other\ntext\n")
    result = run(pack)
    assert result.outcome == "approved"
    new = (pack / "answers.json").read_text()
    data = json.loads(new)
    assert data["answers"][-1]["answer"] == ENTRY_ANSWER
    assert len(data["answers"]) == 2
    assert '    {\n      "stage": "checkpoint 2",' in new
    notes = (pack / "notes.md").read_text()
    assert "- earlier\n- 2026-12-01: the person approved version 4 (design 3f2a9c01b7de)" in notes
    assert notes.index("## Other") > notes.index("approved version 4")
    assert not list(tmp_path.glob(".*.tmp"))


def test_crlf_bom_one_line_and_empty_array(tmp_path: Path) -> None:
    old = b'\xef\xbb\xbf{\r\n  "answers": [\r\n    {"stage": "s", "answer": "a"}\r\n  ]\r\n}\r\n'
    pack = make_pack(tmp_path, old, b"# Notes\r\n")
    assert run(pack).outcome == "approved"
    raw = (pack / "answers.json").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and b"\n" not in raw.replace(b"\r\n", b"")
    assert json.loads(raw.decode("utf-8-sig"))["answers"][1]["stage"] == "checkpoint 2"
    notes = (pack / "notes.md").read_bytes()
    assert notes.startswith(b"# Notes\r\n## Approvals\r\n\r\n- 2026-12-01:") and notes.endswith(b"passed.\r\n")


def test_empty_answers_array(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, b'{\n  "answers": []\n}\n', b"no newline at end")
    assert run(pack).outcome == "approved"
    assert len(json.loads((pack / "answers.json").read_text())["answers"]) == 1
    assert (pack / "notes.md").read_text().startswith("no newline at end\n## Approvals\n\n- ")


def test_already_approved_writes_nothing(tmp_path: Path) -> None:
    old = json.dumps({"answers": [{"stage": "checkpoint 2", "answer": ENTRY_ANSWER}]}).encode()
    pack = make_pack(tmp_path, old, b"x\n")
    result = run(pack)
    assert result.outcome == "already"
    assert (pack / "answers.json").read_bytes() == old and (pack / "notes.md").read_bytes() == b"x\n"


def test_not_usual_files_are_refused(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, b'{"answers": [1]}', b"x\n")
    assert run(pack).code == "files_not_usual"
    pack = make_pack(tmp_path, b'{"answers": [], "answers": []}', b"x\n")
    assert run(pack).code == "files_not_usual"
    (pack / "notes.md").unlink()
    assert run(pack).code == "files_not_usual"


def test_changed_file_is_refused(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, b'{"answers": []}', b"x\n")
    real = FileOps()
    calls = {"n": 0}

    def read(path: Path) -> bytes:
        calls["n"] += 1
        data = real.read(path)
        return data + b" " if calls["n"] > 2 and path.name == "notes.md" else data

    result = run(pack, ops=FileOps(read=read))
    assert result.code == "files_changed"
    assert (pack / "answers.json").read_bytes() == b'{"answers": []}'
    assert not list(tmp_path.glob(".*.tmp"))


def test_second_replace_failure_rolls_back(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, b'{"answers": []}', b"x\n")
    real = FileOps()

    def replace(source: Path, target: Path) -> None:
        if target.name == "notes.md":
            raise OSError("boom")
        real.replace(source, target)

    result = run(pack, ops=FileOps(replace=replace))
    assert result.code == "write_failed"
    assert (pack / "answers.json").read_bytes() == b'{"answers": []}'
    assert (pack / "notes.md").read_bytes() == b"x\n"
    assert not list(tmp_path.glob(".*.tmp"))
