"""Tests for workshop_packs: new Pack folders, the first answers and notes, reading the answers back, Save as a spare
part, and the Test_Piece_Tip on every Tool_Pack view. Offline, no process, no API key."""

from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import workshop_packs as wpk
from conftest import WORKSHOP_DIR, make_workshop_layout
from hypothesis import given, settings
from hypothesis import strategies as st
from workshop_app import WorkshopApp
from workshop_builds import BuildManager
from workshop_packs import BoxPiece, CatalogueRef, CylinderPiece, PackError, ToolAnswers
from workshop_paths import WorkshopPaths, is_pack_name
from workshop_runner import CapturedResult
from workshop_server import ApiRequest

TODAY = date(2026, 3, 14)
PERSON = "the person, ShapeIn3D Workshop, 2026-03-14"


@pytest.fixture
def paths(tmp_path: Path) -> WorkshopPaths:
    make_workshop_layout(tmp_path)
    return WorkshopPaths.discover(tmp_path)


def answers(**changes: Any) -> ToolAnswers:
    base = ToolAnswers(
        name="Drilling guide",
        job_type="drilling",
        workpiece=BoxPiece(40.0, 20.5, 10.0),
        count=2,
        reachable="where the drill goes",
        clearance=0.3,
        printer="Prusa MK4",
        material="PETG",
    )
    return ToolAnswers(**{**base.__dict__, **changes})


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


# --- Folders --------------------------------------------------------------------------------------------------------


def test_a_clash_takes_the_next_number(paths: WorkshopPaths, monkeypatch: pytest.MonkeyPatch) -> None:
    (paths.tools / "TL1_x").mkdir()
    offered = iter(["TL1_x", "TL1_x", "TL2_x"])  # another click took TL1_x between the listing and the mkdir
    monkeypatch.setattr(wpk, "next_pack_name", lambda p, kind, name: next(offered))
    pack, folder = wpk.claim_pack_folder(paths, "tool", "x")
    assert pack == "TL2_x" and folder == paths.tools / "TL2_x" and folder.is_dir()


def test_two_new_packs_never_share_a_folder(paths: WorkshopPaths) -> None:
    first = wpk.new_tool_pack(paths, answers(), today=TODAY)
    second = wpk.new_tool_pack(paths, answers(), today=TODAY)
    assert (first.pack, second.pack) == ("TL1_drilling_guide", "TL2_drilling_guide")
    assert wpk.new_part_pack(paths, "Pump seal", "Pump 3", today=TODAY) == "PT1_pump_seal"


def test_the_number_is_one_above_any_entry_that_starts_with_it(paths: WorkshopPaths) -> None:
    (paths.tools / "TL7_Not A Pack!").mkdir()
    (paths.tools / "notes.txt").write_text("x", encoding="utf-8")
    assert wpk.new_tool_pack(paths, answers(), today=TODAY).pack == "TL8_drilling_guide"


def test_a_failed_file_write_removes_the_new_folder(paths: WorkshopPaths, monkeypatch: pytest.MonkeyPatch) -> None:
    def failing(path: Any, data: bytes) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(wpk, "atomic_write", failing)
    with pytest.raises(PackError):
        wpk.new_tool_pack(paths, answers(), today=TODAY)
    with pytest.raises(PackError):
        wpk.new_part_pack(paths, "Seal", "Pump", today=TODAY)
    assert list(paths.tools.iterdir()) == [] and list(paths.parts.iterdir()) == []


# --- The first answers and notes of a Tool_Pack -----------------------------------------------------------------------


def test_the_first_files_of_a_tool_pack(paths: WorkshopPaths) -> None:
    made = wpk.new_tool_pack(paths, answers(description=""), today=TODAY)
    folder = paths.tools / made.pack
    assert sorted(p.name for p in folder.iterdir()) == ["answers.json", "notes.md"]
    document = read_json(folder / "answers.json")
    assert document["object"] == "Drilling guide"
    entries = document["answers"]
    assert [e["question"] for e in entries] == [
        "What is the tool called?",
        "What kind of job is the tool for?",
        "What does the tool hold or guide, and how big is it?",
        "How many does it hold at once?",
        "What must stay reachable?",
        "How much clearance around it?",
        "Which printer?",
        "Which material?",
    ]
    assert {e["stage"] for e in entries} == {"workshop"} and {e["source"] for e in entries} == {PERSON}
    assert entries[2]["answer"] == {"shape": "box", "size": [40.0, 20.5, 10.0]}
    assert entries[3]["answer"] == 2 and entries[5]["answer"] == 0.3
    assert (folder / "notes.md").read_text(encoding="utf-8") == (
        "# Drilling guide\n\nMade with ShapeIn3D Workshop on 2026-03-14.\n"
    )


def test_a_something_else_job_adds_its_description_entry(paths: WorkshopPaths) -> None:
    made = wpk.new_tool_pack(paths, answers(job_type="something else", description="Hold a bottle cap"), today=TODAY)
    entries = read_json(paths.tools / made.pack / "answers.json")["answers"]
    assert entries[2]["question"] == "What is the job?" and entries[2]["answer"] == "Hold a bottle cap"


def test_a_workpiece_from_the_catalogue_names_its_file_in_answers_and_notes(paths: WorkshopPaths) -> None:
    piece = CylinderPiece(20.0, 30.0, catalogue_id="EV1_tin")
    ref = CatalogueRef("EV1_tin", "Tin\nof beans", "https://example.org/tin")
    made = wpk.new_tool_pack(paths, answers(workpiece=piece), today=TODAY, catalogue=ref)
    folder = paths.tools / made.pack
    workpiece = read_json(folder / "answers.json")["answers"][2]
    assert workpiece["source"] == "catalogue/EV1_tin.json"
    assert workpiece["answer"] == {"shape": "cylinder", "diameter": 20.0, "height": 30.0, "catalogue": "EV1_tin"}
    notes = (folder / "notes.md").read_text(encoding="utf-8")
    assert "- Workpiece size: catalogue/EV1_tin.json (Tin of beans), source https://example.org/tin" in notes


def test_tool_answers_read_back_and_ignore_kiros_entries(paths: WorkshopPaths) -> None:
    made = wpk.new_tool_pack(paths, answers(job_type="something else", description="A job"), today=TODAY)
    path = paths.tools / made.pack / "answers.json"
    document = read_json(path)
    document["answers"] += [
        {"stage": 1, "question": "What is the tool called?", "answer": "Kiro's own entry", "source": "x"},
        {"stage": "workshop-kiro", "question": "Which printer?", "answer": "other", "source": "x"},
        {"stage": 2, "question": "What size?", "answer": {"shape": "box", "size": [1, 2, 3]}, "source": "catalogue/x.json"},
    ]
    assert wpk.tool_answers(document, made.pack) == made


@pytest.mark.parametrize("damage", ["no_name", "bad_count", "bool_count", "bad_size", "bad_clearance", "no_entries"])
def test_tool_answers_that_cannot_be_read_back_are_none(paths: WorkshopPaths, damage: str) -> None:
    made = wpk.new_tool_pack(paths, answers(), today=TODAY)
    document = read_json(paths.tools / made.pack / "answers.json")
    entries = document["answers"]
    if damage == "no_name":
        del entries[0]
    elif damage == "bad_count":
        entries[3]["answer"] = "two"
    elif damage == "bool_count":
        entries[3]["answer"] = True
    elif damage == "bad_size":
        entries[2]["answer"] = {"shape": "box", "size": [1, 2]}
    elif damage == "bad_clearance":
        entries[5]["answer"] = "0.3"
    else:
        document = {"object": "x"}
    assert wpk.tool_answers(document) is None
    assert wpk.tool_answers(["not", "a", "mapping"]) is None


# --- Property 17 ------------------------------------------------------------------------------------------------------


@settings(max_examples=40)
@given(
    existing=st.lists(
        st.one_of(
            st.integers(1, 40).map(lambda n: f"TL{n}_a"),
            st.integers(1, 40).map(lambda n: f"TL{n}_Odd name!"),
            st.integers(1, 40).map(lambda n: f"PT{n}_b"),
            st.text(alphabet="abc.txt", min_size=1, max_size=8),
        ),
        max_size=6,
        unique=True,
    ),
    name=st.text(max_size=30),
    pieces=st.one_of(
        st.builds(BoxPiece, *(st.floats(0.1, 1000, allow_nan=False),) * 3),
        st.builds(CylinderPiece, *(st.floats(0.1, 1000, allow_nan=False),) * 2),
    ),
    count=st.integers(1, 500),
    clearance=st.floats(0.0, 5.0, allow_nan=False),
)
def test_property_17_new_packs_take_the_next_number_and_their_answers_round_trip(
    tmp_path_factory: pytest.TempPathFactory,
    existing: list[str],
    name: str,
    pieces: BoxPiece | CylinderPiece,
    count: int,
    clearance: float,
) -> None:
    root = tmp_path_factory.mktemp("prop17")
    make_workshop_layout(root)
    paths = WorkshopPaths.discover(root)
    for entry in existing:
        try:
            if entry.startswith(("TL", "PT")) and "." not in entry:
                (paths.tools if entry.startswith("TL") else paths.parts).joinpath(entry).mkdir()
            else:
                (paths.tools / entry).write_text("x", encoding="utf-8")
        except OSError:
            continue
    highest = max([int(e[2 : e.index("_")]) for e in existing if e.startswith("TL")], default=0)
    made = wpk.new_tool_pack(
        paths, answers(name=name or "x", workpiece=pieces, count=count, clearance=clearance), today=TODAY
    )
    assert is_pack_name(made.pack) and made.pack.startswith(f"TL{highest + 1}_")
    document = read_json(paths.tools / made.pack / "answers.json")
    assert wpk.tool_answers(document, made.pack) == made


# --- The first files of a Part_Pack -----------------------------------------------------------------------------------


def test_the_first_files_of_a_part_pack_hold_the_name_and_machine_only(paths: WorkshopPaths) -> None:
    pack = wpk.new_part_pack(paths, "Pump seal", "Pump 3 in the dairy", today=TODAY)
    folder = paths.parts / pack
    document = read_json(folder / "answers.json")
    assert document["object"] == "Pump seal"
    assert [(e["question"], e["answer"], e["source"]) for e in document["answers"]] == [
        ("What is the spare part called?", "Pump seal", PERSON),
        ("Which machine or place is it used on?", "Pump 3 in the dairy", PERSON),
    ]
    assert (folder / "notes.md").read_text(encoding="utf-8") == (
        "# Pump seal\n\nMade with ShapeIn3D Workshop on 2026-03-14.\n\n- Machine or place: Pump 3 in the dairy\n"
    )
    text = (folder / "answers.json").read_text(encoding="utf-8") + (folder / "notes.md").read_text(encoding="utf-8")
    assert "safety" not in text.lower()


# --- Save as a spare part (D8) -----------------------------------------------------------------------------------------


def make_tool(paths: WorkshopPaths, newline: bytes = b"\n") -> str:
    made = wpk.new_tool_pack(paths, answers(), today=TODAY)
    folder = paths.tools / made.pack
    (folder / "design.json").write_bytes(b'{"parts": [], "x": "\xc3\xa9"}\r\n')
    (folder / "notes.md").write_bytes(b"# Tool" + newline + b"- a line" + newline)
    for extra in ("report.txt", "part.stl", "preview.html"):
        (folder / extra).write_bytes(b"extra")
    (folder / "history").mkdir()
    return made.pack


def test_save_as_a_spare_part_copies_three_files_byte_for_byte(paths: WorkshopPaths) -> None:
    tool = make_tool(paths)
    seen: list[str] = []

    def shelf_write(part: str) -> None:
        seen.append(part)
        assert (paths.parts / part / "design.json").is_file()  # the folder is in place before the entry is written

    part = wpk.copy_tool_to_part(paths, tool, today=TODAY, shelf_write=shelf_write)
    assert part == "PT1_drilling_guide" and seen == [part]
    source, target = paths.tools / tool, paths.parts / part
    assert sorted(p.name for p in target.iterdir()) == ["answers.json", "design.json", "notes.md"]
    assert (target / "design.json").read_bytes() == (source / "design.json").read_bytes()
    assert (target / "answers.json").read_bytes() == (source / "answers.json").read_bytes()
    line = f"- Copied from my_apps/Workshop/tools/{tool} on 2026-03-14 with ShapeIn3D Workshop.\n"
    assert (target / "notes.md").read_bytes() == (source / "notes.md").read_bytes() + line.encode("utf-8")
    assert [p.name for p in paths.parts.iterdir()] == [part]  # no temporary folder is left


def test_the_copied_line_follows_the_notes_line_endings_and_a_missing_final_newline(paths: WorkshopPaths) -> None:
    tool = make_tool(paths, newline=b"\r\n")
    (paths.tools / tool / "notes.md").write_bytes(b"# Tool\r\n- no final newline")
    part = wpk.copy_tool_to_part(paths, tool, today=TODAY, shelf_write=lambda p: None)
    notes = (paths.parts / part / "notes.md").read_bytes()
    assert notes.startswith(b"# Tool\r\n- no final newline\r\n- Copied from ") and notes.endswith(b"ShapeIn3D Workshop.\r\n")


def test_a_failing_shelf_write_removes_the_new_folder(paths: WorkshopPaths) -> None:
    tool = make_tool(paths)

    def failing(part: str) -> None:
        raise OSError("shelf is locked")

    with pytest.raises(OSError, match="shelf is locked"):
        wpk.copy_tool_to_part(paths, tool, today=TODAY, shelf_write=failing)
    assert list(paths.parts.iterdir()) == []
    assert (paths.tools / tool / "design.json").is_file()  # the tool is untouched
    # the next copy takes the same number again
    assert wpk.copy_tool_to_part(paths, tool, today=TODAY, shelf_write=lambda p: None) == "PT1_drilling_guide"


@pytest.mark.parametrize("missing", ["design.json", "answers.json", "notes.md"])
def test_a_tool_with_a_file_missing_is_not_copied(paths: WorkshopPaths, missing: str) -> None:
    tool = make_tool(paths)
    (paths.tools / tool / missing).unlink()
    called: list[str] = []
    with pytest.raises(PackError, match="can't be copied"):
        wpk.copy_tool_to_part(paths, tool, today=TODAY, shelf_write=called.append)
    assert called == [] and list(paths.parts.iterdir()) == []


@pytest.mark.parametrize("name", ["TL9_nothing_here", "PT1_a_part", "../tools/TL1_x", "nonsense"])
def test_only_an_existing_tool_pack_can_be_copied(paths: WorkshopPaths, name: str) -> None:
    (paths.parts / "PT1_a_part").mkdir()
    with pytest.raises(PackError):
        wpk.copy_tool_to_part(paths, name, today=TODAY, shelf_write=lambda p: None)


def test_a_clash_when_renaming_takes_the_next_part_number(paths: WorkshopPaths, monkeypatch: pytest.MonkeyPatch) -> None:
    tool = make_tool(paths)
    (paths.parts / "PT1_drilling_guide").mkdir()
    offered = iter(["PT1_drilling_guide", "PT2_drilling_guide"])
    monkeypatch.setattr(wpk, "next_pack_name", lambda p, kind, name: next(offered))
    assert wpk.copy_tool_to_part(paths, tool, today=TODAY, shelf_write=lambda p: None) == "PT2_drilling_guide"
    assert (paths.parts / "PT1_drilling_guide").is_dir() and list((paths.parts / "PT1_drilling_guide").iterdir()) == []


def test_remove_new_pack_removes_only_a_pack_folder(paths: WorkshopPaths) -> None:
    pack = wpk.new_part_pack(paths, "Seal", "Pump", today=TODAY)
    (paths.parts / "keep_me").mkdir()
    wpk.remove_new_pack(paths, "keep_me")
    wpk.remove_new_pack(paths, "../tools")
    assert (paths.parts / "keep_me").is_dir() and paths.tools.is_dir()
    wpk.remove_new_pack(paths, pack)
    assert not (paths.parts / pack).exists()


# --- The Test_Piece_Tip and no safety flag on a Tool_Pack ---------------------------------------------------------------


def _app(tmp_path: Path) -> WorkshopApp:
    workshop = make_workshop_layout(tmp_path)
    for file_name in ("printers.json", "materials.json"):
        shutil.copy(WORKSHOP_DIR / "Assets" / file_name, workshop / "Assets" / file_name)
    return WorkshopApp(
        WorkshopPaths.discover(tmp_path),
        builds=BuildManager(runner=lambda args, **_: CapturedResult(1, b"", b"", False)),
        loader=lambda folder: None,
    )


def _view(app: WorkshopApp, pack: str) -> dict[str, Any]:
    folder = app.paths.tools / pack if pack.startswith("TL") else app.paths.parts / pack
    request = ApiRequest("GET", ("api", "packs", pack), {}, None, pack, folder, None)  # type: ignore[arg-type]
    return dict(app.handle(request).body)


def _keys(value: object) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for item in value.values() for k in _keys(item)}
    if isinstance(value, list):
        return {k for item in value for k in _keys(item)}
    return set()


def test_every_tool_pack_view_carries_the_tip_and_no_safety_field(tmp_path: Path) -> None:
    app = _app(tmp_path)
    made = wpk.new_tool_pack(app.paths, answers(), today=TODAY)  # no design yet
    part = wpk.new_part_pack(app.paths, "Seal", "Pump", today=TODAY)
    app.watcher.look_once()
    empty = _view(app, made.pack)
    assert empty["state"] == "no_design" and empty["tip"] == wpk.TEST_PIECE_TIP
    (app.paths.tools / made.pack / "design.json").write_text(json.dumps({"parts": []}), encoding="utf-8")
    app.watcher.look_once()
    designed = _view(app, made.pack)
    assert designed["tip"] == wpk.TEST_PIECE_TIP
    assert not any("safety" in key.lower() for key in _keys(designed))
    assert _view(app, part)["tip"] is None


def test_the_tip_text_is_the_designs_wording() -> None:
    assert wpk.TEST_PIECE_TIP == (
        "Print one test piece first: the clearance is built in as sizes, so check the fit before printing the full tool."
    )
