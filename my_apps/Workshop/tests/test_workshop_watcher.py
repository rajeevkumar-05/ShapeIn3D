"""Unit tests for the watcher: baseline, the 10 s wait, unreadable moments, time-only changes, earlier versions, the two
Pack folders, the ledger files and the Example_Packs it never looks at."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest
import workshop_watcher
from conftest import make_workshop_layout
from workshop_history import HistoryKeeper
from workshop_paths import WorkshopPaths
from workshop_watcher import Watcher, card_title, failed_in_a_row

SECOND = 1_000_000_000
BASE = 1_000_000_000 * SECOND  # a fixed "now" in nanoseconds
PACK = "TL1_widget"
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
def world(tmp_path: Path) -> tuple[WorkshopPaths, Clock, Watcher]:
    make_workshop_layout(tmp_path)
    paths = WorkshopPaths.discover(tmp_path)
    clock = Clock()
    watcher = Watcher(paths, HistoryKeeper(paths), clock_ns=clock, loader=lambda folder: None)
    return paths, clock, watcher


def test_baseline_raises_no_event_then_new_pack_and_new_report_do(world: tuple[WorkshopPaths, Clock, Watcher]) -> None:
    paths, _, watcher = world
    pack = paths.tools / PACK
    put(pack / "design.json", design_text("a"), BASE)
    put(pack / "report.txt", PASSES, BASE + SECOND)

    watcher.look_once()
    watcher.look_once()
    assert watcher.events() == []
    assert watcher.snapshot(PACK) is not None

    put(paths.tools / "TL2_other" / "design.json", design_text("b"), BASE)
    watcher.look_once()
    assert [(e.kind, e.pack) for e in watcher.events()] == [("new_pack", "TL2_other")]
    assert watcher.events()[0].if_open == "New tool: TL2 other"

    put(paths.parts / "PT1_seal" / "design.json", design_text("c"), BASE)
    watcher.look_once()
    assert [(e.kind, e.pack) for e in watcher.events()][-1] == ("new_pack", "PT1_seal")
    assert watcher.events()[-1].if_open == "New spare part: PT1 seal"

    put(pack / "report.txt", PASSES, BASE + 2 * SECOND)
    watcher.look_once()
    kinds = [(e.kind, e.pack) for e in watcher.events()]
    assert kinds[-1] == ("new_report", PACK)
    assert watcher.events()[-1].if_open == "New version: passes every check"
    assert [e.id for e in watcher.events()] == [1, 2, 3]


def test_it_looks_in_tools_and_parts_and_skips_what_is_not_a_pack_there(world: tuple[WorkshopPaths, Clock, Watcher]) -> None:
    paths, _, watcher = world
    (paths.tools / "notes_folder").mkdir()
    (paths.tools / "PT9_wrong_place").mkdir()  # a Part_Pack name in tools/
    (paths.parts / "TL9_wrong_place").mkdir()  # a Tool_Pack name in parts/
    (paths.parts / "OB1_old_style").mkdir()
    put(paths.tools / PACK / "design.json", design_text("a"), BASE)
    put(paths.parts / "PT1_seal" / "design.json", design_text("b"), BASE)
    watcher.look_once()
    assert set(watcher.skipped()) == {"notes_folder", "PT9_wrong_place", "TL9_wrong_place", "OB1_old_style"}
    assert set(watcher.snapshots()) == {PACK, "PT1_seal"}
    facts = watcher.facts("PT1_seal")
    assert facts is not None and facts.kind == "part" and facts.is_example is False
    tool = watcher.facts(PACK)
    assert tool is not None and tool.kind == "tool"


def test_it_never_looks_in_examples(world: tuple[WorkshopPaths, Clock, Watcher]) -> None:
    paths, _, watcher = world
    put(paths.example_tools / "TL1_drilling_guide" / "design.json", design_text("a"), BASE)
    put(paths.example_parts / "PT1_knob" / "design.json", design_text("b"), BASE)
    watcher.look_once()
    watcher.look_once()
    assert watcher.snapshots() == {}
    assert watcher.skipped() == ()
    assert not (paths.example_tools / "TL1_drilling_guide" / "history").exists()
    assert not (paths.example_parts / "PT1_knob" / "history").exists()
    assert watcher.events() == []


def test_the_revision_rises_when_a_ledger_file_changes(world: tuple[WorkshopPaths, Clock, Watcher]) -> None:
    paths, _, watcher = world
    watcher.look_once()
    watcher.look_once()
    steady = watcher.revision
    watcher.look_once()
    assert watcher.revision == steady  # nothing changed: no new revision
    for name, path in (("settings", paths.settings_file), ("shelf", paths.shelf_file), ("log", paths.print_log)):
        before = watcher.revision
        put(path, f"{name} one", BASE)  # appears
        watcher.look_once()
        assert watcher.revision > before, name
        before = watcher.revision
        put(path, f"{name} two, longer", BASE + SECOND)  # changes
        watcher.look_once()
        assert watcher.revision > before, name
        before = watcher.revision
        path.unlink()  # disappears
        watcher.look_once()
        assert watcher.revision > before, name


def test_ledger_files_present_at_the_start_are_the_baseline(world: tuple[WorkshopPaths, Clock, Watcher]) -> None:
    paths, _, watcher = world
    put(paths.shelf_file, "{}", BASE)
    watcher.look_once()
    watcher.look_once()
    steady = watcher.revision
    watcher.look_once()
    assert watcher.revision == steady


def test_missing_report_is_kept_for_ten_seconds(world: tuple[WorkshopPaths, Clock, Watcher]) -> None:
    paths, clock, watcher = world
    pack = paths.tools / PACK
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
    world: tuple[WorkshopPaths, Clock, Watcher], monkeypatch: pytest.MonkeyPatch
) -> None:
    paths, _, watcher = world
    design = paths.tools / PACK / "design.json"
    put(design, design_text("a"), BASE)
    watcher.look_once()
    first = watcher.snapshot(PACK)
    assert first is not None and first.design_sha256 == hashlib.sha256(design_text("a").encode()).hexdigest()

    put(design, design_text("b"), BASE + SECOND)
    real = workshop_watcher.read_design_bytes

    def locked(path: str | os.PathLike[str]) -> bytes:
        raise PermissionError("sharing violation")

    monkeypatch.setattr(workshop_watcher, "read_design_bytes", locked)
    watcher.look_once()
    assert watcher.snapshot(PACK) is first

    monkeypatch.setattr(workshop_watcher, "read_design_bytes", real)
    watcher.look_once()
    second = watcher.snapshot(PACK)
    assert second is not None and second.design_sha256 == hashlib.sha256(design_text("b").encode()).hexdigest()


def test_design_that_changes_during_the_look_is_looked_at_again(world: tuple[WorkshopPaths, Clock, Watcher]) -> None:
    paths, clock, _ = world
    design = paths.tools / PACK / "design.json"
    put(design, design_text("a"), BASE)
    calls: list[int] = []

    def loader(folder: Path) -> None:
        calls.append(1)
        if len(calls) == 1:  # the file changes while it is being loaded
            put(design, design_text("b"), BASE + SECOND)

    watcher = Watcher(paths, HistoryKeeper(paths), clock_ns=clock, loader=loader)
    watcher.look_once()
    snap = watcher.snapshot(PACK)
    assert len(calls) == 2
    assert snap is not None and snap.design_sha256 == hashlib.sha256(design_text("b").encode()).hexdigest()


def test_revision_changes_with_time_alone(world: tuple[WorkshopPaths, Clock, Watcher]) -> None:
    paths, clock, watcher = world
    put(paths.tools / PACK / "design.json", design_text("a"), BASE)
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


def _two_versions_then_report(world: tuple[WorkshopPaths, Clock, Watcher]) -> str:
    paths, _, watcher = world
    pack = paths.tools / PACK
    put(pack / "design.json", design_text("a"), BASE)
    watcher.look_once()
    put(pack / "design.json", design_text("b"), BASE + SECOND)
    watcher.look_once()
    return hashlib.sha256(design_text("b").encode()).hexdigest()


def test_report_after_two_versions_may_be_for_an_earlier_version(world: tuple[WorkshopPaths, Clock, Watcher]) -> None:
    paths, clock, watcher = world
    _two_versions_then_report(world)
    put(paths.tools / PACK / "report.txt", PASSES, BASE + 2 * SECOND)
    clock.now = BASE + 3 * SECOND
    watcher.look_once()
    status = watcher.status(PACK)
    assert status is not None and status.maybe_earlier
    assert status.gate.holds is False


def test_report_after_one_version_is_not_marked(world: tuple[WorkshopPaths, Clock, Watcher]) -> None:
    paths, clock, watcher = world
    pack = paths.tools / PACK
    put(pack / "design.json", design_text("a"), BASE)
    watcher.look_once()
    put(pack / "report.txt", PASSES, BASE + SECOND)
    clock.now = BASE + 2 * SECOND
    watcher.look_once()
    status = watcher.status(PACK)
    assert status is not None and not status.maybe_earlier and status.card_state == "passes"


def test_report_of_a_check_started_on_the_current_design_is_not_marked(world: tuple[WorkshopPaths, Clock, Watcher]) -> None:
    paths, clock, watcher = world
    sha = _two_versions_then_report(world)
    watcher.note_check_started(PACK, sha)
    put(paths.tools / PACK / "report.txt", PASSES, BASE + 2 * SECOND)
    clock.now = BASE + 3 * SECOND
    watcher.look_once()
    status = watcher.status(PACK)
    assert status is not None and not status.maybe_earlier


def test_facts_from_answers_and_notes(world: tuple[WorkshopPaths, Clock, Watcher]) -> None:
    paths, _, watcher = world
    pack = paths.tools / PACK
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


def test_approval_is_counted_from_answers(world: tuple[WorkshopPaths, Clock, Watcher]) -> None:
    paths, _, watcher = world
    pack = paths.tools / PACK
    put(pack / "design.json", design_text("a"), BASE)
    sha = hashlib.sha256(design_text("a").encode()).hexdigest()
    approval = {
        "stage": "checkpoint 2",
        "question": "q",
        "answer": f"Approved in ShapeIn3D Workshop: version 1, design {sha[:12]}.",
        "source": "the person, ShapeIn3D Workshop, 2026-12-01",
    }
    put(pack / "answers.json", json.dumps({"object": "Guide", "answers": [approval]}), BASE)
    watcher.look_once()
    status = watcher.status(PACK)
    assert status is not None and status.approved is True


def test_the_facts_know_about_a_running_check_and_the_saved_printers(tmp_path: Path) -> None:
    make_workshop_layout(tmp_path)
    paths = WorkshopPaths.discover(tmp_path)
    running: set[str] = set()
    saved = [{"name": "Ender", "bed": [220, 220, 250], "nozzle": 0.4}]
    watcher = Watcher(
        paths,
        HistoryKeeper(paths),
        clock_ns=Clock(BASE + 5 * SECOND),
        loader=lambda folder: None,
        saved_printers=lambda: saved,
        checking=lambda pack: pack in running,
    )
    design = {"printer": {"bed": [180, 180, 180], "nozzle": 0.4}, "parts": [{"name": "a", "features": []}]}
    put(paths.tools / PACK / "design.json", json.dumps(design), BASE)
    watcher.look_once()
    facts = watcher.facts(PACK)
    assert facts is not None and facts.checking is False
    assert facts.printer_note is not None and "180 x 180 x 180 mm bed" in facts.printer_note
    running.add(PACK)
    facts = watcher.facts(PACK)
    assert facts is not None and facts.checking is True
    status = watcher.status(PACK)
    assert status is not None and status.status.kind == "checking"
    saved.append({"name": "Small", "bed": [180, 180, 180], "nozzle": 0.4})
    facts = watcher.facts(PACK)
    assert facts is not None and facts.printer_note is None


def test_helpers() -> None:
    assert failed_in_a_row("## Other\nFailed checks in a row: 9\n") is None
    assert failed_in_a_row("## Check count\nFailed checks in a row: 0\n## Next\n") == 0
    assert card_title({"object": "  "}, "TL3_a_b") == "TL3 a b"
    assert card_title(None, "PT3_a_b") == "PT3 a b"
