"""Unit tests for the watcher: baseline, the 10 s wait, unreadable moments, time-only changes, earlier versions."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

import studio_watcher
from studio_history import HistoryKeeper
from studio_paths import StudioPaths
from studio_watcher import Watcher, card_title, failed_in_a_row

SECOND = 1_000_000_000
BASE = 1_000_000_000 * SECOND  # a fixed "now" in nanoseconds
PACK = "OB1_widget"
PASSES = "PASSES EVERY CHECK\n"


class Clock:
    def __init__(self, now: int = BASE) -> None:
        self.now = now

    def __call__(self) -> int:
        return self.now


def put(path: Path, text: str, mtime_ns: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, ns=(mtime_ns, mtime_ns))


def design_text(label: str) -> str:
    return json.dumps({"parts": [{"name": label, "features": []}]})


@pytest.fixture
def world(tmp_path: Path) -> tuple[StudioPaths, Clock, Watcher]:
    paths = StudioPaths.discover(root=tmp_path)
    paths.packs.mkdir()
    clock = Clock()
    watcher = Watcher(paths, HistoryKeeper(paths.packs), clock_ns=clock, loader=lambda folder: None)
    return paths, clock, watcher


def test_baseline_raises_no_event_then_new_pack_and_new_report_do(world: tuple[StudioPaths, Clock, Watcher]) -> None:
    paths, clock, watcher = world
    pack = paths.packs / PACK
    put(pack / "design.json", design_text("a"), BASE)
    put(pack / "report.txt", PASSES, BASE + SECOND)

    watcher.look_once()
    watcher.look_once()
    assert watcher.events() == []
    assert watcher.snapshot(PACK) is not None

    put(paths.packs / "OB2_other" / "design.json", design_text("b"), BASE)
    watcher.look_once()
    assert [(e.kind, e.pack) for e in watcher.events()] == [("new_pack", "OB2_other")]

    put(pack / "report.txt", PASSES, BASE + 2 * SECOND)
    watcher.look_once()
    kinds = [(e.kind, e.pack) for e in watcher.events()]
    assert kinds[-1] == ("new_report", PACK)
    assert watcher.events()[-1].if_open == "New version: passes every check"
    assert [e.id for e in watcher.events()] == [1, 2]


def test_folders_that_are_not_packs_are_skipped(world: tuple[StudioPaths, Clock, Watcher]) -> None:
    paths, _, watcher = world
    (paths.packs / "notes_folder").mkdir()
    put(paths.packs / PACK / "design.json", design_text("a"), BASE)
    watcher.look_once()
    assert watcher.skipped() == ("notes_folder",)
    assert set(watcher.snapshots()) == {PACK}


def test_missing_report_is_kept_for_ten_seconds(world: tuple[StudioPaths, Clock, Watcher]) -> None:
    paths, clock, watcher = world
    pack = paths.packs / PACK
    put(pack / "design.json", design_text("a"), BASE)
    put(pack / "report.txt", PASSES, BASE + SECOND)
    clock.now = BASE + 2 * SECOND
    watcher.look_once()
    status = watcher.status(PACK)
    assert status is not None and status.card_state == "passes"

    (pack / "report.txt").unlink()
    clock.now = BASE + 3 * SECOND
    watcher.look_once()
    clock.now = BASE + 8 * SECOND
    watcher.look_once()
    status = watcher.status(PACK)
    assert status is not None and status.card_state == "passes"

    before = watcher.revision
    clock.now = BASE + 14 * SECOND
    watcher.look_once()
    status = watcher.status(PACK)
    assert status is not None and status.card_state == "kiro_working"
    assert watcher.revision > before


def test_a_file_that_cannot_be_read_keeps_its_last_snapshot(
    world: tuple[StudioPaths, Clock, Watcher], monkeypatch: pytest.MonkeyPatch
) -> None:
    paths, _, watcher = world
    design = paths.packs / PACK / "design.json"
    put(design, design_text("a"), BASE)
    watcher.look_once()
    first = watcher.snapshot(PACK)
    assert first is not None and first.design_sha256 == hashlib.sha256(design_text("a").encode()).hexdigest()

    put(design, design_text("b"), BASE + SECOND)
    real = studio_watcher.read_design_bytes

    def locked(path: str | os.PathLike[str]) -> bytes:
        raise PermissionError("sharing violation")

    monkeypatch.setattr(studio_watcher, "read_design_bytes", locked)
    watcher.look_once()
    assert watcher.snapshot(PACK) is first

    monkeypatch.setattr(studio_watcher, "read_design_bytes", real)
    watcher.look_once()
    second = watcher.snapshot(PACK)
    assert second is not None and second.design_sha256 == hashlib.sha256(design_text("b").encode()).hexdigest()


def test_design_that_changes_during_the_look_is_looked_at_again(
    world: tuple[StudioPaths, Clock, Watcher]
) -> None:
    paths, clock, _ = world
    design = paths.packs / PACK / "design.json"
    put(design, design_text("a"), BASE)
    calls: list[int] = []

    def loader(folder: Path) -> None:
        calls.append(1)
        if len(calls) == 1:  # the file changes while it is being loaded
            put(design, design_text("b"), BASE + SECOND)

    watcher = Watcher(paths, HistoryKeeper(paths.packs), clock_ns=clock, loader=loader)
    watcher.look_once()
    snap = watcher.snapshot(PACK)
    assert len(calls) == 2
    assert snap is not None and snap.design_sha256 == hashlib.sha256(design_text("b").encode()).hexdigest()


def test_revision_changes_with_time_alone(world: tuple[StudioPaths, Clock, Watcher]) -> None:
    paths, clock, watcher = world
    put(paths.packs / PACK / "design.json", design_text("a"), BASE)
    clock.now = BASE + SECOND
    watcher.look_once()
    watcher.look_once()
    steady = watcher.revision
    watcher.look_once()
    assert watcher.revision == steady
    status = watcher.status(PACK)
    assert status is not None and status.card_state == "kiro_working"

    clock.now = BASE + 901 * SECOND
    watcher.look_once()
    assert watcher.revision > steady
    status = watcher.status(PACK)
    assert status is not None and status.card_state == "not_checked"


def _two_versions_then_report(world: tuple[StudioPaths, Clock, Watcher]) -> str:
    paths, clock, watcher = world
    pack = paths.packs / PACK
    put(pack / "design.json", design_text("a"), BASE)
    watcher.look_once()
    put(pack / "design.json", design_text("b"), BASE + SECOND)
    watcher.look_once()
    return hashlib.sha256(design_text("b").encode()).hexdigest()


def test_report_after_two_versions_may_be_for_an_earlier_version(world: tuple[StudioPaths, Clock, Watcher]) -> None:
    paths, clock, watcher = world
    _two_versions_then_report(world)
    put(paths.packs / PACK / "report.txt", PASSES, BASE + 2 * SECOND)
    clock.now = BASE + 3 * SECOND
    watcher.look_once()
    status = watcher.status(PACK)
    assert status is not None and status.maybe_earlier
    assert status.offer_check


def test_report_after_one_version_is_not_marked(world: tuple[StudioPaths, Clock, Watcher]) -> None:
    paths, clock, watcher = world
    pack = paths.packs / PACK
    put(pack / "design.json", design_text("a"), BASE)
    watcher.look_once()
    put(pack / "report.txt", PASSES, BASE + SECOND)
    clock.now = BASE + 2 * SECOND
    watcher.look_once()
    status = watcher.status(PACK)
    assert status is not None and not status.maybe_earlier and status.card_state == "passes"


def test_report_of_a_check_started_on_the_current_design_is_not_marked(
    world: tuple[StudioPaths, Clock, Watcher]
) -> None:
    paths, clock, watcher = world
    sha = _two_versions_then_report(world)
    watcher.note_check_started(PACK, sha)
    put(paths.packs / PACK / "report.txt", PASSES, BASE + 2 * SECOND)
    clock.now = BASE + 3 * SECOND
    watcher.look_once()
    status = watcher.status(PACK)
    assert status is not None and not status.maybe_earlier


def test_facts_from_answers_and_notes(world: tuple[StudioPaths, Clock, Watcher]) -> None:
    paths, _, watcher = world
    pack = paths.packs / PACK
    put(pack / "design.json", design_text("a"), BASE)
    put(pack / "answers.json", json.dumps({"object": "A small widget", "answers": []}), BASE)
    put(pack / "notes.md", "# Notes\n\n## Check count\n\nFailed checks in a row: 3\n- 2026 FAIL 1\n", BASE)
    watcher.look_once()
    snap = watcher.snapshot(PACK)
    assert snap is not None
    assert snap.title == "A small widget"
    assert snap.failed_in_a_row == 3
    assert snap.part_names == ("a",)
    assert snap.version_number == 1


def test_helpers() -> None:
    assert failed_in_a_row("## Other\nFailed checks in a row: 9\n") is None
    assert failed_in_a_row("## Check count\nFailed checks in a row: 0\n## Next\n") == 0
    assert card_title({"object": "  "}, "OB3_a_b") == "OB3 a b"
    assert card_title(None, "OB3_a_b") == "OB3 a b"
