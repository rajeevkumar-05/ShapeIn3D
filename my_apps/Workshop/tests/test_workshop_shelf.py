"""The Parts shelf and the safety-critical block (Requirements 2.6, 8.3, 8.8 to 8.11, 10.7, 11.2, 11.5, 11.6, 12.6, 19.5).

``ShelfStore`` is tested on a temporary repository; the routes and the print routes on a ``WorkshopApp`` called without
HTTP (the real ``shelf.json`` is read at every decision); one test goes through a real server on 127.0.0.1 for the
Photo's headers. Everything is offline and starts no check, slicer or Kiro_CLI.
"""

from __future__ import annotations

import http.client
import json
import re
import threading
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from conftest import WORKSHOP_DIR, make_workshop_layout
from test_workshop_print_routes import (
    CASES,
    OLD_ANSWERS,
    PASSES,
    PRINTER,
    ROUTES,
    STL,
    Rig,
    assert_refused,
    fake_runner,
)
from workshop_app import WorkshopApp
from workshop_builds import BuildManager
from workshop_packs import part_answers
from workshop_paths import WorkshopPaths
from workshop_photos import MAX_PHOTO_BYTES, PHOTO_NAME_RE, save_photo
from workshop_server import TOKEN_HEADER, ApiRequest, ApiResponse, create_server
from workshop_shelf import (
    ShelfEntry,
    ShelfRefused,
    ShelfStore,
    ShelfUnreadable,
    parse_shelf,
    shelf_document,
)

TODAY = date(2026, 12, 1)
NEW: dict[str, Any] = {
    "name": "Pump seal",
    "machine": "Coolant pump, lathe 2",
    "keep": 4,
    "inStock": 1,
    "costToBuy": 350,
    "safetyCritical": False,
}
PNG = b"\x89PNG\r\n\x1a\n" + b"png-data"
JPEG = b"\xff\xd8\xff\xe0" + b"jpeg-data"
WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"webp-data"
NOT_A_PHOTO_MESSAGE = "Use a JPEG, PNG or WebP photo of at most 10 MB."


@pytest.fixture
def paths(tmp_path: Path) -> WorkshopPaths:
    make_workshop_layout(tmp_path)
    return WorkshopPaths.discover(tmp_path)


@pytest.fixture
def store(paths: WorkshopPaths) -> ShelfStore:
    return ShelfStore(paths, today=lambda: TODAY)


def entries_on_disk(paths: WorkshopPaths) -> list[ShelfEntry]:
    return parse_shelf(paths.shelf_file.read_bytes())


def refusal(call: Any) -> ShelfRefused:
    with pytest.raises(ShelfRefused) as refused:
        call()
    return refused.value


def pack_folders(paths: WorkshopPaths) -> list[str]:
    return sorted(p.name for p in paths.parts.iterdir())


# --- Add -----------------------------------------------------------------------------------------------------------------


def test_add_makes_the_part_pack_and_writes_the_entry(paths: WorkshopPaths, store: ShelfStore) -> None:
    pack = store.add(NEW)
    assert pack == "PT1_pump_seal"
    folder = paths.parts / pack
    assert part_answers(json.loads((folder / "answers.json").read_text("utf-8"))) == ("Pump seal", "Coolant pump, lathe 2")
    assert (folder / "notes.md").is_file()
    expected = ShelfEntry(pack, "Pump seal", "Coolant pump, lathe 2", 4, 1, 350, False, None, "2026-12-01")
    assert entries_on_disk(paths) == [expected] and store.read() == [expected]
    assert store.add(NEW) == "PT2_pump_seal"
    assert [e.pack for e in entries_on_disk(paths)] == ["PT1_pump_seal", "PT2_pump_seal"]


def test_add_takes_the_limits_of_the_ranges_and_leaves_out_the_optional_fields(paths: WorkshopPaths, store: ShelfStore) -> None:
    pack = store.add({"name": "x" * 80, "keep": 10_000, "inStock": 0, "safetyCritical": True})
    entry = entries_on_disk(paths)[0]
    assert pack.startswith("PT1_x") and entry.name == "x" * 80 and entry.machine == "" and entry.cost_to_buy is None
    assert entry.keep == 10_000 and entry.in_stock == 0 and entry.safety_critical is True
    store.add({**NEW, "machine": "m" * 120, "inStock": 10_000, "costToBuy": 0, "keep": 0})
    assert entries_on_disk(paths)[1].cost_to_buy == 0


@pytest.mark.parametrize("answer", ["missing", None, "yes", 1, 0, "true"])
def test_add_needs_a_yes_or_no_safety_answer(paths: WorkshopPaths, store: ShelfStore, answer: object) -> None:
    body = dict(NEW)
    if answer == "missing":
        del body["safetyCritical"]
    else:
        body["safetyCritical"] = answer
    refused = refusal(lambda: store.add(body))
    assert (refused.status, refused.code) == (400, "bad_entry") and "safety question" in refused.message
    assert pack_folders(paths) == [] and not paths.shelf_file.exists()


BAD_FIELDS: list[tuple[str, object]] = [
    ("name", ""),
    ("name", "   "),
    ("name", "x" * 81),
    ("name", 5),
    ("name", "bad\x00name"),
    ("machine", "m" * 121),
    ("machine", 3),
    ("keep", -1),
    ("keep", 10_001),
    ("keep", True),
    ("keep", 1.5),
    ("keep", "4"),
    ("inStock", -1),
    ("inStock", 10_001),
    ("inStock", None),
    ("costToBuy", -0.01),
    ("costToBuy", "350"),
    ("costToBuy", True),
    ("extra", 1),
]


@pytest.mark.parametrize(("field", "value"), BAD_FIELDS)
def test_add_refuses_a_value_out_of_range_and_creates_nothing(
    paths: WorkshopPaths, store: ShelfStore, field: str, value: object
) -> None:
    refused = refusal(lambda: store.add({**NEW, field: value}))
    assert (refused.status, refused.code) == (400, "bad_entry")
    assert pack_folders(paths) == [] and not paths.shelf_file.exists()


def test_add_removes_the_new_pack_when_the_entry_cannot_be_written(paths: WorkshopPaths) -> None:
    def writer(path: Path, data: bytes) -> None:
        raise OSError("disk full")

    refused = refusal(lambda: ShelfStore(paths, writer=writer, today=lambda: TODAY).add(NEW))
    assert (refused.status, refused.code) == (500, "write_failed")
    assert pack_folders(paths) == [] and not paths.shelf_file.exists()


# --- Edit, take one and delete ----------------------------------------------------------------------------------------------


def test_edit_changes_only_the_named_fields(paths: WorkshopPaths, store: ShelfStore) -> None:
    first = store.add(NEW)
    store.add({**NEW, "name": "Other"})
    before = entries_on_disk(paths)
    updated = store.edit(first, {"keep": 9, "machine": "", "costToBuy": None})
    assert updated == replace(before[0], keep=9, machine="", cost_to_buy=None)
    assert entries_on_disk(paths) == [updated, before[1]]
    assert store.edit(first, {"name": "  New name "}).name == "New name"
    assert (paths.parts / first).is_dir()


@pytest.mark.parametrize("field", ["pack", "photo", "safetyCritical", "added"])
def test_edit_cannot_change_the_pack_the_photo_or_the_flag(paths: WorkshopPaths, store: ShelfStore, field: str) -> None:
    pack = store.add(NEW)
    saved = paths.shelf_file.read_bytes()
    assert refusal(lambda: store.edit(pack, {field: "PT9_x" if field == "pack" else True})).code == "bad_entry"
    assert paths.shelf_file.read_bytes() == saved


def test_edit_refuses_a_bad_value_and_an_unknown_part(paths: WorkshopPaths, store: ShelfStore) -> None:
    pack = store.add(NEW)
    saved = paths.shelf_file.read_bytes()
    assert refusal(lambda: store.edit(pack, {"keep": 10_001})).code == "bad_entry"
    assert refusal(lambda: store.edit("PT9_none", {"keep": 1})).status == 404
    assert paths.shelf_file.read_bytes() == saved


def test_take_one_lowers_the_stock_only_while_it_is_above_zero(paths: WorkshopPaths, store: ShelfStore) -> None:
    pack = store.add(NEW)
    store.add({**NEW, "name": "Other"})
    assert store.take_one(pack).in_stock == 0
    saved = paths.shelf_file.read_bytes()
    refused = refusal(lambda: store.take_one(pack))
    assert (refused.status, refused.code) == (409, "none_in_stock")
    assert paths.shelf_file.read_bytes() == saved
    assert entries_on_disk(paths)[1].in_stock == 1


def test_delete_removes_the_entry_and_its_photo_and_keeps_the_pack_and_the_log(
    paths: WorkshopPaths, store: ShelfStore
) -> None:
    pack = store.add(NEW)
    other = store.add({**NEW, "name": "Other"})
    entry = store.attach_photo(pack, lambda: save(paths, pack, PNG))
    assert entry.photo is not None and (paths.photos / entry.photo).is_file()
    paths.print_log.write_bytes(b"header\nline\n")
    assert refusal(lambda: store.delete(pack, "yes")).code == "bad_entry"
    assert refusal(lambda: store.delete(pack, None)).code == "bad_entry"
    assert len(entries_on_disk(paths)) == 2 and (paths.photos / entry.photo).is_file()
    store.delete(pack, True)
    assert [e.pack for e in entries_on_disk(paths)] == [other]
    assert not (paths.photos / entry.photo).exists()
    assert (paths.parts / pack / "answers.json").is_file() and (paths.parts / pack / "notes.md").is_file()
    assert paths.print_log.read_bytes() == b"header\nline\n"
    assert refusal(lambda: store.delete(pack, True)).status == 404


def save(paths: WorkshopPaths, pack: str, data: bytes) -> str:
    return save_photo(paths.photos, pack, data, "png")


# --- The safety flag ---------------------------------------------------------------------------------------------------------


def test_the_flag_is_set_in_one_step_and_cleared_only_with_the_typed_name(paths: WorkshopPaths, store: ShelfStore) -> None:
    pack = store.add(NEW)
    notes = paths.parts / pack / "notes.md"
    notes_before = notes.read_bytes()
    assert store.set_safety(pack, True).safety_critical is True
    assert entries_on_disk(paths)[0].safety_critical is True and notes.read_bytes() == notes_before
    saved = paths.shelf_file.read_bytes()
    for typed in (None, "", "pump", "Pump seal 2", 7):
        assert refusal(lambda typed=typed: store.set_safety(pack, False, typed)).code == "confirm_mismatch"
    assert paths.shelf_file.read_bytes() == saved and notes.read_bytes() == notes_before
    assert store.set_safety(pack, False, "  PUMP seal ").safety_critical is False
    assert entries_on_disk(paths)[0].safety_critical is False
    assert notes.read_bytes() == notes_before + b"- 2026-12-01: the person cleared the safety-critical flag in ShapeIn3D Workshop.\n"


def test_the_flag_needs_a_yes_or_no(paths: WorkshopPaths, store: ShelfStore) -> None:
    pack = store.add(NEW)
    assert refusal(lambda: store.set_safety(pack, "yes")).code == "bad_entry"
    assert refusal(lambda: store.set_safety(pack, None)).code == "bad_entry"


# --- An unreadable shelf.json ------------------------------------------------------------------------------------------------

GOOD_ENTRY: dict[str, Any] = {
    "pack": "PT1_seal",
    "name": "Seal",
    "machine": "",
    "keep": 2,
    "inStock": 1,
    "costToBuy": None,
    "safetyCritical": False,
    "photo": None,
    "added": "2026-01-02",
}


def document(*entries: dict[str, Any], **top: Any) -> bytes:
    return json.dumps({"format": 1, "entries": list(entries), **top}).encode("utf-8")


UNREADABLE: dict[str, bytes] = {
    "not_json": b"not json",
    "empty_file": b"",
    "a_list": b"[]",
    "repeated_key": b'{"format": 1, "format": 1, "entries": []}',
    "other_format": json.dumps({"format": 2, "entries": []}).encode(),
    "boolean_format": json.dumps({"format": True, "entries": []}).encode(),
    "extra_top_field": document(foo=1),
    "entries_not_a_list": json.dumps({"format": 1, "entries": {}}).encode(),
    "missing_field": document({k: v for k, v in GOOD_ENTRY.items() if k != "added"}),
    "extra_field": document({**GOOD_ENTRY, "x": 1}),
    "flag_is_text": document({**GOOD_ENTRY, "safetyCritical": "no"}),
    "flag_is_number": document({**GOOD_ENTRY, "safetyCritical": 0}),
    "tool_pack_name": document({**GOOD_ENTRY, "pack": "TL1_seal"}),
    "two_entries_one_pack": document(GOOD_ENTRY, GOOD_ENTRY),
    "stock_over_range": document({**GOOD_ENTRY, "inStock": 10_001}),
    "keep_is_float": document({**GOOD_ENTRY, "keep": 2.0}),
    "negative_cost": document({**GOOD_ENTRY, "costToBuy": -1}),
    "photo_of_another_pack": document({**GOOD_ENTRY, "photo": "PT2_other-0123456789abcdef.png"}),
    "photo_not_a_name": document({**GOOD_ENTRY, "photo": "../x.png"}),
    "bad_date": document({**GOOD_ENTRY, "added": "2026-13-45"}),
    "name_too_long": document({**GOOD_ENTRY, "name": "n" * 81}),
    "nan": b'{"format": 1, "entries": [{"keep": NaN}]}',
}


@pytest.mark.parametrize("name", sorted(UNREADABLE))
def test_an_unreadable_shelf_refuses_every_change_and_is_left_as_it_was(paths: WorkshopPaths, store: ShelfStore, name: str) -> None:
    (paths.parts / "PT1_seal").mkdir()
    (paths.parts / "PT1_seal" / "notes.md").write_bytes(b"# Seal\n")
    paths.shelf_file.write_bytes(UNREADABLE[name])
    folders = pack_folders(paths)
    changes = [
        lambda: store.add(NEW),
        lambda: store.add(NEW, from_tool="TL1_guide"),
        lambda: store.edit("PT1_seal", {"keep": 1}),
        lambda: store.take_one("PT1_seal"),
        lambda: store.delete("PT1_seal", True),
        lambda: store.set_safety("PT1_seal", True),
        lambda: store.set_safety("PT1_seal", False, "Seal"),
        lambda: store.attach_photo("PT1_seal", lambda: pytest.fail("a photo was saved")),
    ]
    for change in changes:
        refused = refusal(change)
        assert (refused.status, refused.code) == (409, "shelf_unreadable")
        assert "can't be read" in refused.message and "shelf.json" in refused.message
    assert paths.shelf_file.read_bytes() == UNREADABLE[name]
    assert pack_folders(paths) == folders and (paths.parts / "PT1_seal" / "notes.md").read_bytes() == b"# Seal\n"
    assert isinstance(store.read(), ShelfUnreadable) and store.entry("PT1_seal") is None
    assert not paths.photos.exists()


def test_a_missing_shelf_is_an_empty_shelf(paths: WorkshopPaths, store: ShelfStore) -> None:
    assert store.read() == [] and store.state() == []


def test_a_shelf_file_that_is_a_folder_is_unreadable(paths: WorkshopPaths, store: ShelfStore) -> None:
    paths.shelf_file.mkdir()
    assert isinstance(store.read(), ShelfUnreadable)


def test_the_shelf_file_round_trips(paths: WorkshopPaths) -> None:
    entries = [
        ShelfEntry("PT1_seal", "Seal", "", 0, 0, None, False, None, "2026-01-02"),
        ShelfEntry("PT2_cap", "Cap \u00e9", "Lathe 2", 10_000, 10_000, 12.5, True, "PT2_cap-0123456789abcdef.webp", "2026-12-31"),
        ShelfEntry("PT3_knob", "Knob", "Mill", 3, 2, 0, False, "PT3_knob-0123456789abcdef.jpg", "2026-02-28"),
    ]
    assert parse_shelf(shelf_document(entries)) == entries


# --- Photos on entries -------------------------------------------------------------------------------------------------------


def test_a_new_photo_replaces_the_old_one_and_a_failed_write_keeps_the_old(paths: WorkshopPaths, store: ShelfStore) -> None:
    pack = store.add(NEW)
    first = store.attach_photo(pack, lambda: save(paths, pack, PNG)).photo
    assert first is not None
    second = store.attach_photo(pack, lambda: save(paths, pack, PNG + b"2")).photo
    assert second is not None and second != first
    assert sorted(p.name for p in paths.photos.iterdir()) == [second]

    def writer(path: Path, data: bytes) -> None:
        raise OSError("disk full")

    failing = ShelfStore(paths, writer=writer)
    refused = refusal(lambda: failing.attach_photo(pack, lambda: save(paths, pack, PNG + b"3")))
    assert refused.code == "write_failed"
    assert sorted(p.name for p in paths.photos.iterdir()) == [second]
    assert entries_on_disk(paths)[0].photo == second


def test_a_photo_for_a_part_that_is_not_on_the_shelf_is_not_saved(paths: WorkshopPaths, store: ShelfStore) -> None:
    store.add(NEW)
    refused = refusal(lambda: store.attach_photo("PT9_none", lambda: pytest.fail("a photo was saved")))
    assert refused.status == 404


# --- Save as a spare part ----------------------------------------------------------------------------------------------------


def make_tool(paths: WorkshopPaths, pack: str = "TL1_guide") -> Path:
    folder = paths.tools / pack
    folder.mkdir()
    (folder / "design.json").write_bytes(b'{"parts": []}')
    (folder / "answers.json").write_bytes(OLD_ANSWERS)
    (folder / "notes.md").write_bytes(b"# Guide\n")
    (folder / "report.txt").write_bytes(PASSES.encode())
    return folder


def test_save_as_a_spare_part_copies_the_three_files_and_writes_the_entry(paths: WorkshopPaths, store: ShelfStore) -> None:
    tool = make_tool(paths)
    pack = store.add(NEW, from_tool="TL1_guide")
    assert pack == "PT1_guide"
    folder = paths.parts / pack
    assert sorted(p.name for p in folder.iterdir()) == ["answers.json", "design.json", "notes.md"]
    assert (folder / "design.json").read_bytes() == (tool / "design.json").read_bytes()
    assert (folder / "answers.json").read_bytes() == OLD_ANSWERS
    assert (folder / "notes.md").read_text("utf-8") == (
        "# Guide\n- Copied from my_apps/Workshop/tools/TL1_guide on 2026-12-01 with ShapeIn3D Workshop.\n"
    )
    assert entries_on_disk(paths)[0].pack == pack and entries_on_disk(paths)[0].name == "Pump seal"


def test_save_as_a_spare_part_removes_the_copy_when_the_entry_cannot_be_written(paths: WorkshopPaths) -> None:
    make_tool(paths)

    def writer(path: Path, data: bytes) -> None:
        raise OSError("disk full")

    refused = refusal(lambda: ShelfStore(paths, writer=writer, today=lambda: TODAY).add(NEW, from_tool="TL1_guide"))
    assert refused.code == "write_failed"
    assert pack_folders(paths) == [] and not paths.shelf_file.exists()
    assert (paths.tools / "TL1_guide" / "design.json").is_file()


@pytest.mark.parametrize("tool", ["TL9_none", "PT1_seal", "nonsense"])
def test_save_as_a_spare_part_needs_an_existing_tool(paths: WorkshopPaths, store: ShelfStore, tool: str) -> None:
    (paths.parts / "PT1_seal").mkdir()
    assert refusal(lambda: store.add(NEW, from_tool=tool)).status == 404
    assert pack_folders(paths) == ["PT1_seal"] and not paths.shelf_file.exists()


# --- Add it to the parts shelf: an entry for a Part_Pack folder that has none (Requirement 10.7, N1) ---------------------


def test_an_entry_can_be_attached_to_an_existing_part_pack_without_a_new_folder(paths: WorkshopPaths, store: ShelfStore) -> None:
    folder = paths.parts / "PT4_old_seal"
    folder.mkdir()
    (folder / "notes.md").write_text("by hand\n", encoding="utf-8")
    assert store.add(NEW, existing_pack="PT4_old_seal") == "PT4_old_seal"
    assert pack_folders(paths) == ["PT4_old_seal"]
    assert (folder / "notes.md").read_text(encoding="utf-8") == "by hand\n"
    expected = ShelfEntry("PT4_old_seal", "Pump seal", "Coolant pump, lathe 2", 4, 1, 350, False, None, "2026-12-01")
    assert entries_on_disk(paths) == [expected]
    # A flagged answer is kept as given.
    (paths.parts / "PT5_other").mkdir()
    store.add({**NEW, "safetyCritical": True}, existing_pack="PT5_other")
    assert [e.safety_critical for e in entries_on_disk(paths)] == [False, True]


@pytest.mark.parametrize("answer", ["missing", None, "yes", 1])
def test_attaching_an_entry_needs_a_yes_or_no_safety_answer(paths: WorkshopPaths, store: ShelfStore, answer: object) -> None:
    (paths.parts / "PT1_seal").mkdir()
    body = dict(NEW)
    if answer == "missing":
        del body["safetyCritical"]
    else:
        body["safetyCritical"] = answer
    refused = refusal(lambda: store.add(body, existing_pack="PT1_seal"))
    assert (refused.status, refused.code) == (400, "bad_entry") and "safety question" in refused.message
    assert pack_folders(paths) == ["PT1_seal"] and not paths.shelf_file.exists()


@pytest.mark.parametrize(
    ("pack", "status", "code"),
    [
        ("PT9_missing", 404, "no_such_pack"),
        ("TL1_guide", 404, "no_such_pack"),
        ("nonsense", 404, "no_such_pack"),
        ("../parts/PT1_seal", 404, "no_such_pack"),
        ("PT1_example_seal", 409, "example_read_only"),
        ("PT1_seal", 409, "already_on_shelf"),
    ],
)
def test_attaching_an_entry_refuses_what_is_not_a_part_pack_without_an_entry(
    paths: WorkshopPaths, store: ShelfStore, pack: str, status: int, code: str
) -> None:
    make_tool(paths)
    (paths.example_parts / "PT1_example_seal").mkdir()
    store.add(NEW)
    (paths.parts / "PT1_seal").mkdir()
    store.add({**NEW, "name": "Seal"}, existing_pack="PT1_seal")
    before = (pack_folders(paths), paths.shelf_file.read_bytes())
    refused = refusal(lambda: store.add(NEW, existing_pack=pack))
    assert (refused.status, refused.code) == (status, code)
    assert (pack_folders(paths), paths.shelf_file.read_bytes()) == before
    assert [p.name for p in paths.example_parts.iterdir()] == ["PT1_example_seal"]


def test_attaching_an_entry_keeps_the_folder_when_the_entry_cannot_be_written(paths: WorkshopPaths) -> None:
    folder = paths.parts / "PT1_seal"
    folder.mkdir()
    (folder / "design.json").write_text("{}", encoding="utf-8")

    def writer(path: Path, data: bytes) -> None:
        raise OSError("disk full")

    refused = refusal(lambda: ShelfStore(paths, writer=writer, today=lambda: TODAY).add(NEW, existing_pack="PT1_seal"))
    assert refused.code == "write_failed"
    assert pack_folders(paths) == ["PT1_seal"] and (folder / "design.json").is_file() and not paths.shelf_file.exists()


def test_attaching_an_entry_to_an_unreadable_shelf_is_refused_and_leaves_the_file(paths: WorkshopPaths, store: ShelfStore) -> None:
    (paths.parts / "PT1_seal").mkdir()
    paths.shelf_file.write_bytes(b"{ not json")
    assert refusal(lambda: store.add(NEW, existing_pack="PT1_seal")).code == "shelf_unreadable"
    assert paths.shelf_file.read_bytes() == b"{ not json"


def test_an_existing_pack_and_a_tool_to_copy_cannot_be_given_together(paths: WorkshopPaths, store: ShelfStore) -> None:
    make_tool(paths)
    (paths.parts / "PT1_seal").mkdir()
    assert refusal(lambda: store.add(NEW, from_tool="TL1_guide", existing_pack="PT1_seal")).code == "bad_entry"
    assert pack_folders(paths) == ["PT1_seal"] and not paths.shelf_file.exists()


# --- The routes and the print routes (the real shelf is read at every decision) -------------------------------------------


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    made = Rig(tmp_path)
    made.app.settings.save_item("printers", [PRINTER])
    made.app.shelf_state = made.app.shelf.state
    yield made
    made.app.close()


def put_entry(rig: Rig, *, critical: bool = False, pack: str = "PT1_seal") -> None:
    entry = ShelfEntry(pack, "Seal", "Mixer 3", 7771, 8882, 99991, critical, None, "2026-01-02")
    rig.paths.shelf_file.write_bytes(shelf_document([entry]))


def route(rig: Rig, method: str, *tail: str, body: dict[str, Any] | None = None, raw: bytes | None = None, ctype: str | None = None) -> ApiResponse:
    pack = tail[0] if tail else None
    request = ApiRequest(
        method,
        ("api", "shelf", *tail),
        {},
        body,
        pack,
        None if pack is None else rig.folder(pack),
        None,  # type: ignore[arg-type]
        raw_body=raw,
        content_type=ctype,
    )
    return rig.app.handle(request)


def photo_route(rig: Rig, pack: str, data: bytes | None, ctype: str | None) -> ApiResponse:
    return route(rig, "POST", pack, "photo", raw=data, ctype=ctype)


def part_case(rig: Rig, case: str) -> str:
    return rig.make("PT1_seal", **({} if case == "passing" else CASES[case]))


def call_route(rig: Rig, name: str, sha: str) -> ApiResponse:
    if name == "part.stl":
        rig.offered.add(("PT1_seal", "r1"))
        return rig.call("GET", "PT1_seal", "part.stl", query={"reprint": ["r1"]})
    return rig.request(name, "PT1_seal", sha)


@pytest.mark.parametrize("name", ROUTES)
@pytest.mark.parametrize("case", ["passing", "failing", "unchecked"])
def test_a_safety_critical_part_is_refused_by_every_print_route_whatever_its_check_result(rig: Rig, case: str, name: str) -> None:
    sha = part_case(rig, case)
    put_entry(rig, critical=True)
    message = assert_refused(call_route(rig, name, sha), "safety_critical")
    assert message == "Use the official replacement part"
    assert rig.started == []
    offers = rig.view("PT1_seal")["offers"]
    assert offers["useReplacement"] is True
    assert not (offers["approve"] or offers["openInSlicer"] or offers["downloadStl"] or offers["reprint"])


@pytest.mark.parametrize("name", ROUTES)
def test_an_unreadable_shelf_json_blocks_every_part_pack(rig: Rig, name: str) -> None:
    sha = part_case(rig, "passing")
    rig.paths.shelf_file.write_bytes(b"{ not json")
    assert_refused(call_route(rig, name, sha), "safety_critical")
    other = rig.make("PT2_cap")
    assert_refused(rig.call("POST", "PT2_cap", "approve", {"sha256": other}), "safety_critical")
    listed = route(rig, "GET").body
    assert listed["readable"] is False and "can't be read" in listed["message"] and listed["entries"] == []
    assert rig.paths.shelf_file.read_bytes() == b"{ not json"


def test_an_unreadable_shelf_json_still_lets_a_tool_pack_print(rig: Rig) -> None:
    sha = rig.make("TL1_guide")
    rig.paths.shelf_file.write_bytes(b"{ not json")
    assert rig.call("POST", "TL1_guide", "approve", {"sha256": sha}).status == 200


@pytest.mark.parametrize("name", ROUTES)
@pytest.mark.parametrize("entry_of_another_part", [False, True])
def test_a_part_pack_with_no_entry_is_refused_by_every_print_route(rig: Rig, name: str, entry_of_another_part: bool) -> None:
    sha = part_case(rig, "passing")
    if entry_of_another_part:
        put_entry(rig, pack="PT7_other")
    message = assert_refused(call_route(rig, name, sha), "not_on_shelf")
    assert "shelf" in message
    view = rig.view("PT1_seal")
    assert view["offers"]["addToShelf"] is True and view["printBlock"]["reason"]["code"] == "not_on_shelf"


@pytest.mark.parametrize("name", ["open-in-slicer", "part.stl"])
def test_a_passing_part_is_refused_by_open_in_slicer_and_download_outside_a_reprint(rig: Rig, name: str) -> None:
    sha = part_case(rig, "passing")
    put_entry(rig)
    refused = rig.request(name, "PT1_seal", sha)
    assert_refused(refused, "use_reprint")
    assert rig.started == []
    offers = rig.view("PT1_seal")["offers"]
    assert offers["openInSlicer"] is False and offers["downloadStl"] is False


def test_a_part_with_an_entry_that_is_not_flagged_can_be_approved_and_is_served_to_an_offered_reprint(rig: Rig) -> None:
    sha = part_case(rig, "passing")
    put_entry(rig)
    assert rig.call("POST", "PT1_seal", "approve", {"sha256": sha}).status == 200
    rig.offered.add(("PT1_seal", "r1"))
    served = rig.call("GET", "PT1_seal", "part.stl", query={"reprint": ["r1"]})
    assert served.status == 200 and served.body == STL


def test_setting_the_flag_takes_effect_at_once_and_clearing_it_needs_the_typed_name(rig: Rig) -> None:
    sha = part_case(rig, "passing")
    put_entry(rig)
    assert rig.call("POST", "PT1_seal", "approve", {"sha256": sha}).status == 200
    answer = route(rig, "POST", "PT1_seal", "safety", body={"safetyCritical": True})
    assert answer.status == 200 and answer.body["safetyCritical"] is True
    assert_refused(rig.call("POST", "PT1_seal", "approve", {"sha256": sha}), "safety_critical")
    assert rig.view("PT1_seal")["offers"]["useReplacement"] is True
    wrong = route(rig, "POST", "PT1_seal", "safety", body={"safetyCritical": False, "confirm": "Sea"})
    assert (wrong.status, wrong.body["error"]["code"]) == (400, "confirm_mismatch")
    assert_refused(rig.call("POST", "PT1_seal", "approve", {"sha256": sha}), "safety_critical")
    cleared = route(rig, "POST", "PT1_seal", "safety", body={"safetyCritical": False, "confirm": " SEAL "})
    assert cleared.status == 200 and cleared.body["safetyCritical"] is False
    notes = rig.files("PT1_seal")[1].decode("utf-8")
    assert notes.count("the person cleared the safety-critical flag in ShapeIn3D Workshop.") == 1
    assert rig.call("POST", "PT1_seal", "approve", {"sha256": sha}).status == 200


def test_the_default_shelf_state_is_the_real_shelf_read_at_each_decision(tmp_path: Path) -> None:
    made = Rig(tmp_path)
    app = WorkshopApp(made.paths, builds=BuildManager(runner=fake_runner), loader=lambda folder: None)
    try:
        assert app.shelf_state() == []
        made.paths.shelf_file.write_bytes(shelf_document([ShelfEntry("PT1_seal", "Seal", "", 1, 1, None, True, None, "2026-01-02")]))
        state = app.shelf_state()
        assert not isinstance(state, ShelfUnreadable)
        assert [(e.pack, e.safety_critical) for e in state] == [("PT1_seal", True)]
        made.paths.shelf_file.write_bytes(b"garbage")
        assert isinstance(app.shelf_state(), ShelfUnreadable)
    finally:
        app.close()
        made.app.close()


def test_the_shelf_routes_add_list_edit_take_and_delete(rig: Rig) -> None:
    added = route(rig, "POST", body=NEW)
    assert (added.status, added.body) == (200, {"pack": "PT1_pump_seal"})
    listed = route(rig, "GET").body
    (entry,) = listed["entries"]
    assert listed["readable"] is True
    assert entry["pack"] == "PT1_pump_seal" and entry["keep"] == 4 and entry["inStock"] == 1 and entry["photo"] is None
    assert entry["belowStock"] is True and entry["safetyCritical"] is False and entry["safetyText"] is None
    assert entry["state"] == "no_design" and entry["stateText"] == "No design yet"
    edited = route(rig, "POST", "PT1_pump_seal", body={"inStock": 4})
    assert edited.status == 200 and edited.body["belowStock"] is False and edited.body["keep"] == 4
    assert route(rig, "POST", "PT1_pump_seal", body={"photo": "x"}).body["error"]["code"] == "bad_entry"
    taken = route(rig, "POST", "PT1_pump_seal", "take", body={})
    assert taken.status == 200 and taken.body["inStock"] == 3 and taken.body["belowStock"] is True
    flagged = route(rig, "POST", "PT1_pump_seal", "safety", body={"safetyCritical": True})
    assert flagged.body["safetyCritical"] is True
    assert route(rig, "GET").body["entries"][0]["safetyText"] == "Safety-critical"
    assert route(rig, "POST", "PT1_pump_seal", "delete", body={}).body["error"]["code"] == "bad_entry"
    assert route(rig, "POST", "PT1_pump_seal", "delete", body={"confirm": True}).body == {"deleted": True}
    assert route(rig, "GET").body["entries"] == []
    assert (rig.paths.parts / "PT1_pump_seal").is_dir()
    assert route(rig, "POST", "PT1_pump_seal", "take", body={}).body["error"]["code"] == "no_such_entry"


def test_the_shelf_routes_refuse_a_wrong_method_and_a_wrong_body(rig: Rig) -> None:
    route(rig, "POST", body=NEW)
    assert route(rig, "GET", "PT1_pump_seal", "take").status == 405
    assert route(rig, "GET", "PT1_pump_seal").status == 405
    assert route(rig, "POST", "PT1_pump_seal", "nonsense", body={}).status == 405
    assert route(rig, "DELETE").status == 405
    assert route(rig, "POST", body={**NEW, "fromTool": 5}).body["error"]["code"] == "bad_entry"
    assert route(rig, "POST", "PT1_pump_seal", "safety", body={"safetyCritical": True, "x": 1}).status == 400
    assert route(rig, "POST", "PT1_pump_seal", "delete", body={"confirm": True, "x": 1}).status == 400
    assert route(rig, "POST", body={k: v for k, v in NEW.items() if k != "safetyCritical"}).body["error"]["code"] == "bad_entry"


def test_save_as_a_spare_part_goes_through_the_add_route(rig: Rig) -> None:
    rig.make("TL1_guide")
    answer = route(rig, "POST", body={**NEW, "fromTool": "TL1_guide"})
    assert (answer.status, answer.body) == (200, {"pack": "PT1_guide"})
    assert (rig.paths.parts / "PT1_guide" / "design.json").read_bytes() == (rig.paths.tools / "TL1_guide" / "design.json").read_bytes()
    assert route(rig, "POST", body={**NEW, "fromTool": "TL9_none"}).body["error"]["code"] == "no_such_pack"
    assert route(rig, "POST", body={**NEW, "fromTool": "../tools/TL1_guide"}).status == 404
    assert len(rig.paths.shelf_file.read_bytes()) > 0 and len(route(rig, "GET").body["entries"]) == 1


def test_the_add_route_attaches_an_entry_to_an_existing_part_pack(rig: Rig) -> None:
    (rig.paths.parts / "PT1_by_hand").mkdir()
    (rig.paths.example_parts / "PT1_example_seal").mkdir()
    rig.make("TL1_guide")
    body = {**NEW, "existingPack": "PT1_by_hand"}
    assert route(rig, "POST", body={k: v for k, v in body.items() if k != "safetyCritical"}).body["error"]["code"] == "bad_entry"
    assert sorted(p.name for p in rig.paths.parts.iterdir()) == ["PT1_by_hand"] and not rig.paths.shelf_file.exists()
    answer = route(rig, "POST", body=body)
    assert (answer.status, answer.body) == (200, {"pack": "PT1_by_hand"})
    assert sorted(p.name for p in rig.paths.parts.iterdir()) == ["PT1_by_hand"]
    (entry,) = route(rig, "GET").body["entries"]
    assert entry["pack"] == "PT1_by_hand" and entry["state"] == "no_design"
    for pack, status, code in [
        ("PT1_by_hand", 409, "already_on_shelf"),
        ("PT1_example_seal", 409, "example_read_only"),
        ("TL1_guide", 404, "no_such_pack"),
        ("PT7_none", 404, "no_such_pack"),
    ]:
        refused = route(rig, "POST", body={**NEW, "existingPack": pack})
        assert (refused.status, refused.body["error"]["code"]) == (status, code)
    assert route(rig, "POST", body={**NEW, "existingPack": 5}).body["error"]["code"] == "bad_entry"
    assert route(rig, "POST", body={**NEW, "existingPack": "PT1_by_hand", "fromTool": "TL1_guide"}).status == 400
    assert len(route(rig, "GET").body["entries"]) == 1
    # The photo route works for the attached entry.
    assert photo_route(rig, "PT1_by_hand", PNG, "image/png").status == 200


def test_the_part_message_carries_the_entrys_name_and_machine_and_no_private_shelf_data(rig: Rig) -> None:
    rig.make("TL1_guide")
    assert route(rig, "POST", body={**NEW, "name": "Pump seal", "machine": "Mixer 3", "keep": 7771, "inStock": 8882, "costToBuy": 99991, "fromTool": "TL1_guide"}).status == 200
    uploaded = photo_route(rig, "PT1_guide", PNG, "image/png")
    photo = uploaded.body["photo"]
    material = rig.app.settings.read().settings.materials[0]
    query = {"message": ["design_part"], "printer": ["p1"], "material": [material.id]}
    sent = rig.app.handle(
        ApiRequest("GET", ("api", "packs", "PT1_guide"), query, None, "PT1_guide", rig.folder("PT1_guide"), None)  # type: ignore[arg-type]
    )
    assert sent.status == 200
    text = sent.body["message"]
    assert "Part: Pump seal, used on Mixer 3. " in text
    for marker in ("7771", "8882", "99991", photo, "Guide"):
        assert marker not in text, marker


# --- Photos --------------------------------------------------------------------------------------------------------------------


def saved_photos(rig: Rig) -> list[str]:
    return sorted(p.name for p in rig.paths.photos.iterdir()) if rig.paths.photos.exists() else []


@pytest.mark.parametrize(("data", "ctype", "ext"), [(PNG, "image/png", "png"), (JPEG, "image/jpeg", "jpg"), (WEBP, "image/webp", "webp")])
def test_a_photo_is_saved_under_a_name_the_workshop_makes(rig: Rig, data: bytes, ctype: str, ext: str) -> None:
    rig.make("PT1_seal")
    put_entry(rig)
    answer = photo_route(rig, "PT1_seal", data, ctype.upper())
    assert answer.status == 200
    name = answer.body["photo"]
    assert PHOTO_NAME_RE.fullmatch(name) and re.fullmatch(rf"PT1_seal-[0-9a-f]{{16}}\.{ext}", name)
    assert saved_photos(rig) == [name] and (rig.paths.photos / name).read_bytes() == data
    assert parse_shelf(rig.paths.shelf_file.read_bytes())[0].photo == name


@pytest.mark.parametrize(
    ("data", "ctype"),
    [
        (PNG, "image/jpeg"),
        (JPEG, "image/png"),
        (WEBP, "image/png"),
        (b"GIF89a" + b"x" * 20, "image/png"),
        (b"GIF89a" + b"x" * 20, "image/gif"),
        (b"<svg></svg>", "image/svg+xml"),
        (b"<html>hello</html>", "image/png"),
        (b"RIFF\x10\x00\x00\x00WAVEfmt ", "image/webp"),
        (PNG, "text/html"),
        (PNG, None),
        (b"", "image/png"),
        (None, "image/png"),
    ],
)
def test_a_photo_with_the_wrong_type_is_refused_and_nothing_is_saved(rig: Rig, data: bytes | None, ctype: str | None) -> None:
    rig.make("PT1_seal")
    put_entry(rig)
    saved = rig.paths.shelf_file.read_bytes()
    answer = photo_route(rig, "PT1_seal", data, ctype)
    assert (answer.status, answer.body["error"]["code"], answer.body["error"]["message"]) == (415, "not_a_photo", NOT_A_PHOTO_MESSAGE)
    assert saved_photos(rig) == [] and rig.paths.shelf_file.read_bytes() == saved


def test_a_photo_over_10_mb_is_refused_and_one_of_exactly_10_mb_is_kept(rig: Rig) -> None:
    rig.make("PT1_seal")
    put_entry(rig)
    answer = photo_route(rig, "PT1_seal", PNG + b"0" * (MAX_PHOTO_BYTES - len(PNG) + 1), "image/png")
    assert (answer.status, answer.body["error"]["code"]) == (413, "not_a_photo")
    assert saved_photos(rig) == []
    exact = PNG + b"0" * (MAX_PHOTO_BYTES - len(PNG))
    assert len(exact) == MAX_PHOTO_BYTES
    assert photo_route(rig, "PT1_seal", exact, "image/png").status == 200
    assert len(saved_photos(rig)) == 1


def test_a_new_photo_replaces_the_old_file(rig: Rig) -> None:
    rig.make("PT1_seal")
    put_entry(rig)
    first = photo_route(rig, "PT1_seal", PNG, "image/png").body["photo"]
    second = photo_route(rig, "PT1_seal", JPEG, "image/jpeg").body["photo"]
    assert first != second and saved_photos(rig) == [second]


def test_a_photo_for_an_unreadable_shelf_or_a_part_off_the_shelf_is_not_saved(rig: Rig) -> None:
    rig.make("PT1_seal")
    assert photo_route(rig, "PT1_seal", PNG, "image/png").body["error"]["code"] == "no_such_entry"
    rig.paths.shelf_file.write_bytes(b"garbage")
    assert photo_route(rig, "PT1_seal", PNG, "image/png").body["error"]["code"] == "shelf_unreadable"
    assert saved_photos(rig) == [] and rig.paths.shelf_file.read_bytes() == b"garbage"


def test_a_photo_is_served_only_by_a_name_of_the_pattern_with_its_fixed_type(rig: Rig) -> None:
    rig.make("PT1_seal")
    put_entry(rig)
    name = photo_route(rig, "PT1_seal", PNG, "image/png").body["photo"]

    def get(photo_name: str) -> ApiResponse:
        request = ApiRequest("GET", ("api", "photos", photo_name), {}, None, None, None, None)  # type: ignore[arg-type]
        return rig.app.handle(request)

    served = get(name)
    assert (served.status, served.body, served.content_type) == (200, PNG, "image/png")
    (rig.paths.photos / "PT1_seal-aaaaaaaaaaaaaaaa.jpg").write_bytes(PNG)
    assert get("PT1_seal-aaaaaaaaaaaaaaaa.jpg").content_type == "image/jpeg"
    (rig.paths.photos / "notes.txt").write_bytes(b"secret")
    for bad in (
        "notes.txt",
        "PT1_seal-ZZZZZZZZZZZZZZZZ.png",
        "PT1_seal-0123456789abcde.png",
        "PT1_seal-0123456789abcdef.gif",
        "PT1_seal-0123456789abcdef.png",  # of the pattern, but not there
        "pt1_seal-0123456789abcdef.png",
        "OB1_seal-0123456789abcdef.png",
        "..",
        name + "/x",
    ):
        answer = get(bad)
        assert (answer.status, answer.body["error"]["code"]) == (404, "no_such_photo"), bad
    post = rig.app.handle(ApiRequest("POST", ("api", "photos", name), {}, {}, None, None, None))  # type: ignore[arg-type]
    assert post.status == 405


def test_a_photo_goes_through_a_real_server_with_the_headers_of_the_gate(rig: Rig) -> None:
    rig.make("PT1_seal")
    put_entry(rig)
    server = create_server(rig.app, rig.paths, port=0, page_path=WORKSHOP_DIR / "workshop.html")
    thread = threading.Thread(target=lambda: server.serve_forever(0.01), daemon=True)  # a short poll: a quick shutdown
    thread.start()
    headers = {
        "Host": f"127.0.0.1:{server.port}",
        "Origin": f"http://127.0.0.1:{server.port}",
        TOKEN_HEADER: server.token,
    }

    def ask(method: str, path: str, extra: dict[str, str] | None = None, body: bytes | None = None) -> tuple[http.client.HTTPResponse, bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
        connection.request(method, path, body=body, headers={**headers, **(extra or {})})
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response, data

    try:
        response, data = ask("POST", "/api/shelf/PT1_seal/photo", {"Content-Type": "image/png"}, PNG)
        assert response.status == 200
        name = json.loads(data)["photo"]
        spoofed, spoof_data = ask("POST", "/api/shelf/PT1_seal/photo", {"Content-Type": "image/png"}, JPEG)
        assert spoofed.status == 415 and json.loads(spoof_data)["error"]["code"] == "not_a_photo"
        response, data = ask("GET", f"/api/photos/{name}")
        assert response.status == 200 and data == PNG
        assert response.getheader("Content-Type") == "image/png"
        assert response.getheader("X-Content-Type-Options") == "nosniff"
        assert response.getheader("Access-Control-Allow-Origin") is None
        assert ask("GET", "/api/photos/notes.txt")[0].status == 404
        assert ask("GET", "/api/photos/..%2fworkshop.json")[0].status == 404
        listed, listed_data = ask("GET", "/api/shelf")
        assert listed.status == 200 and json.loads(listed_data)["entries"][0]["photo"] == name
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
