"""Property 25: approval counting follows the version digits."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from hypothesis import given
from studio_harness import DESIGN, FAILS_TEXT, PASSES_TEXT, call, make_app, settle, write_pack
from hypothesis import strategies as st
from studio_status import count_approved

sha256s = st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)
versions = st.integers(1, 5)

# Words with no run of 12 hex digits in them.
words = st.sampled_from(
    ["Approved", "approved", "  Approved", "APPROVED at checkpoint 2", "Not approved", "Looks good", "", "ok", "2026-11-30"]
)
stages = st.sampled_from(["checkpoint 2", "checkpoint 1", "Checkpoint 2", "checkpoint 2 ", "interview"])


@st.composite
def entries(draw: st.DrawFn, sha: str) -> dict[str, object]:
    answer: object = draw(words)
    extra = draw(st.sampled_from(["", "none", "own", "other"]))
    if extra == "own":
        answer = f"{answer} version {sha[:12]}"
    elif extra == "other":
        answer = f"{answer} version {'f' * 12}"
    if draw(st.integers(0, 9)) == 0:
        answer = draw(st.one_of(st.none(), st.integers(), st.lists(st.text(max_size=3), max_size=2)))
    return {"stage": draw(stages), "answer": answer}


def reference(entry_list: list[dict[str, object]], sha: str, version: int) -> bool:
    for entry in entry_list:
        answer = entry["answer"]
        if entry["stage"] != "checkpoint 2" or not isinstance(answer, str):
            continue
        if not answer.strip().casefold().startswith("approved"):
            continue
        runs = re.findall(r"[0-9a-f]{12}", answer.lower())
        if any(run == sha[:12] for run in runs) or sha[:12] in answer.lower():
            return True
        if not runs and version == 1:
            return True
    return False


@given(st.data(), sha256s, versions)
def test_approval_counting_follows_the_version_digits(data: st.DataObject, sha: str, version: int) -> None:
    """**Validates: Requirements 10.6**"""
    entry_list = data.draw(st.lists(entries(sha), max_size=5))
    answers = {"answers": entry_list}
    assert count_approved(answers, sha, version) == reference(entry_list, sha, version)


def test_examples() -> None:
    sha = "ab12cd34ef56" + "0" * 52
    own = {"answers": [{"stage": "checkpoint 2", "answer": "Approved (Version 2, ab12cd34ef56, 2026-11-30)"}]}
    assert count_approved(own, sha, 2)
    assert not count_approved(own, "ffffffffffff" + "0" * 52, 2)
    outside = {"answers": [{"stage": "checkpoint 2", "answer": "Approved by the person"}]}
    assert count_approved(outside, sha, 1)
    assert not count_approved(outside, sha, 2)
    not_approved = {"answers": [{"stage": "checkpoint 2", "answer": "Not approved yet"}]}
    assert not count_approved(not_approved, sha, 1)
    wrong_stage = {"answers": [{"stage": "checkpoint 1", "answer": "Approved"}]}
    assert not count_approved(wrong_stage, sha, 1)
    assert not count_approved(None, sha, 1)
    assert not count_approved({"answers": "x"}, sha, 1)


# --- Examples of Requirement 22.5, through the route ----------------------------------------------------------------

SHA = hashlib.sha256(DESIGN).hexdigest()
OLD_ANSWERS = json.dumps(
    {"object": "A cup", "answers": [{"stage": "checkpoint 1", "question": "q", "answer": "yes", "source": "the person"}]},
    indent=2,
).encode("utf-8") + b"\n"
OLD_NOTES = b"# Notes\n\n## References\n- a link\n\n## Approvals\n- earlier line\n\n## Other\ntext\n"


def _approve(app: object, paths: object, sha: str = SHA) -> object:
    return call(app, paths, "POST", "/api/packs/OB1_cup/approve", {"sha256": sha})  # type: ignore[arg-type]


def test_approve_adds_one_record_to_each_file_and_keeps_the_old_text(tmp_path: Path) -> None:
    """**Validates: Requirements 22.5, 10.1, 10.2**"""
    root = tmp_path / "repo"
    folder = write_pack(root, "OB1_cup", report=PASSES_TEXT, stl="part.stl", answers=OLD_ANSWERS, notes=OLD_NOTES)
    app, paths, _ = make_app(root)
    try:
        settle(app)
        response = _approve(app, paths)
    finally:
        app.close()
    assert response.status == 200 and response.body == {"approved": True, "already": False, "version": 1}  # type: ignore[attr-defined]
    answers = json.loads((folder / "answers.json").read_text(encoding="utf-8"))
    old = json.loads(OLD_ANSWERS)
    assert answers["answers"][:-1] == old["answers"] and len(answers["answers"]) == 2
    assert answers["answers"][-1]["stage"] == "checkpoint 2" and SHA[:12] in answers["answers"][-1]["answer"]
    new_answers_bytes = (folder / "answers.json").read_bytes()
    assert new_answers_bytes.startswith(OLD_ANSWERS[: OLD_ANSWERS.index(b"\n  ]")])  # old text up to the array's end
    assert new_answers_bytes.endswith(b"\n  ]\n}\n")
    new_notes = (folder / "notes.md").read_bytes()
    added = [line for line in new_notes.splitlines(keepends=True) if line not in OLD_NOTES.splitlines(keepends=True)]
    assert len(added) == 1 and SHA[:12].encode() in added[0]
    assert new_notes.replace(added[0], b"") == OLD_NOTES
    assert new_notes.index(added[0]) < new_notes.index(b"## Other")  # inside the Approvals section


def test_a_second_approve_adds_nothing(tmp_path: Path) -> None:
    """**Validates: Requirements 22.5, 10.5**"""
    root = tmp_path / "repo"
    folder = write_pack(root, "OB1_cup", report=PASSES_TEXT, stl="part.stl", answers=OLD_ANSWERS, notes=OLD_NOTES)
    app, paths, _ = make_app(root)
    try:
        settle(app)
        assert _approve(app, paths).status == 200  # type: ignore[attr-defined]
        after_first = ((folder / "answers.json").read_bytes(), (folder / "notes.md").read_bytes())
        app.watcher.look_once()
        second = _approve(app, paths)
    finally:
        app.close()
    assert second.status == 200 and second.body == {"approved": True, "already": True, "version": 1}  # type: ignore[attr-defined]
    assert ((folder / "answers.json").read_bytes(), (folder / "notes.md").read_bytes()) == after_first


def test_nothing_changes_when_the_print_gate_does_not_hold(tmp_path: Path) -> None:
    """**Validates: Requirements 22.5, 10.7**"""
    root = tmp_path / "repo"
    folder = write_pack(root, "OB1_cup", report=FAILS_TEXT, stl="part_NOT_OK.stl", answers=OLD_ANSWERS, notes=OLD_NOTES)
    app, paths, _ = make_app(root)
    try:
        settle(app)
        response = _approve(app, paths)
    finally:
        app.close()
    assert response.status == 409 and response.body["error"]["code"] == "not_ready"  # type: ignore[attr-defined]
    assert (folder / "answers.json").read_bytes() == OLD_ANSWERS and (folder / "notes.md").read_bytes() == OLD_NOTES


def test_nothing_changes_when_answers_json_is_broken_or_missing(tmp_path: Path) -> None:
    """**Validates: Requirements 22.5, 10.7**"""
    root = tmp_path / "repo"
    broken = write_pack(root, "OB1_cup", report=PASSES_TEXT, stl="part.stl", answers=b"{not json", notes=OLD_NOTES)
    missing = write_pack(root, "OB2_cup", report=PASSES_TEXT, stl="part.stl", answers=None, notes=OLD_NOTES)
    app, paths, _ = make_app(root)
    try:
        settle(app)
        first = _approve(app, paths)
        second = call(app, paths, "POST", "/api/packs/OB2_cup/approve", {"sha256": SHA})
    finally:
        app.close()
    for response in (first, second):
        assert response.status == 409 and response.body["error"]["code"] == "files_not_usual"  # type: ignore[attr-defined]
        assert "Traceback" not in json.dumps(response.body)  # type: ignore[attr-defined]
    assert (broken / "answers.json").read_bytes() == b"{not json" and (broken / "notes.md").read_bytes() == OLD_NOTES
    assert not (missing / "answers.json").exists() and (missing / "notes.md").read_bytes() == OLD_NOTES
