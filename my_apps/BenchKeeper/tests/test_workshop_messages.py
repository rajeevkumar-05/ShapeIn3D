"""The messages for Kiro and Make a tool: fixed examples, the length limit, and the routes (no HTTP, no chat).

The Job_Message, the part message and Fix with Kiro are checked against written-out texts. Invalid tool answers create
no folder. ``GET /api/packs/<pack>?message=<kind>`` returns the same text the chat would send.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import WORKSHOP_DIR, make_workshop_layout
from workshop_app import WorkshopApp
from workshop_builds import BuildManager
from workshop_messages import (
    Empty,
    Message,
    TooLong,
    doubled_mm,
    fix_message,
    format_mm,
    job_message,
    one_line,
    part_message,
    typed_message,
)
from workshop_packs import (
    BoxPiece,
    CylinderPiece,
    ToolAnswers,
    new_part_pack,
    tool_answers,
)
from workshop_paths import WorkshopPaths
from workshop_runner import CapturedResult
from workshop_server import ApiRequest, ApiResponse

PRINTER = {"name": "Ender", "bed": [220, 220, 250], "nozzle": 0.4, "gramsPerHour": 12, "from": "the person"}

DRILL_GUIDE = ToolAnswers(
    name="Drill guide",
    job_type="drilling or marking guide",
    workpiece=BoxPiece(120, 40, 18),
    count=2,
    reachable="the centre of the top face for a 6 mm drill",
    clearance=0.3,
    printer="Prusa",
    material="PETG",
    pack="TL3_drill_guide",
)

JOB_MESSAGE = (
    "/design-interview Design a workshop tool in the folder my_apps/BenchKeeper/tools/TL3_drill_guide/ and use that "
    "folder in place of packs/OB<n>_<name>/. Tool: Drill guide. Job: drilling or marking guide. "
    "Workpiece: box 120 x 40 x 18 mm, measured by the person. It holds 2 at once. "
    "Must stay reachable: the centre of the top face for a 6 mm drill. "
    "Clearance: 0.3 mm on every side, so make every opening that takes the workpiece 0.6 mm larger than the "
    "workpiece in each direction across the opening. Keep the workpiece in the design as a component. "
    "Printer: bed 250 x 210 x 220 mm, nozzle 0.4 mm. Material: PETG. "
    "When the design is written, run python -m shapein3d.parts check my_apps/BenchKeeper/tools/TL3_drill_guide."
)


# --- Pure messages ----------------------------------------------------------------------------------------------------------


def test_job_message_matches_the_written_out_text() -> None:
    assert job_message(DRILL_GUIDE, (250, 210, 220), 0.4) == Message(JOB_MESSAGE)


def test_job_message_for_a_catalogue_cylinder_and_something_else() -> None:
    answers = ToolAnswers(
        name="Battery rack",
        job_type="something else",
        workpiece=CylinderPiece(14.5, 50.5, "EV1_aa_battery"),
        count=10,
        reachable="",
        clearance=0.35,
        printer="Ender",
        material="PLA",
        description="Holds charged cells\nupright",
        pack="TL4_battery_rack",
    )
    result = job_message(answers, (220, 220, 250), 0.4)
    assert isinstance(result, Message)
    text = result.text
    assert "Job: something else. Description: Holds charged cells upright. " in text
    assert "Workpiece: cylinder, diameter 14.5 mm, height 50.5 mm, from catalogue/EV1_aa_battery.json. " in text
    assert "Must stay reachable: nothing in particular. " in text
    assert "Clearance: 0.35 mm on every side" in text and "takes the workpiece 0.7 mm larger" in text
    assert "\n" not in text


def test_clearance_is_doubled_exactly() -> None:
    assert doubled_mm(0.3) == "0.6"
    assert doubled_mm(0.1) == "0.2"
    assert doubled_mm("0.35") == "0.7"
    assert doubled_mm(5.0) == "10"
    assert doubled_mm(0) == "0"


def test_format_mm_keeps_what_was_typed() -> None:
    assert [format_mm(x) for x in (120, 120.0, 0.3, 14.5, 0.1, 1000.0, 2.125)] == ["120", "120", "0.3", "14.5", "0.1", "1000", "2.125"]
    assert format_mm(1.0005) == "1.001"  # at most three decimals


def test_one_line_replaces_breaks_and_drops_control_characters() -> None:
    assert one_line("  a\r\n\r\nb\u2028c\u2029d\u0085e  ") == "a b c d e"
    assert one_line("a\x00b\tc\x1fd") == "abcd"
    assert one_line('say "hi" \u00e9') == 'say "hi" \u00e9'


def test_part_message_names_the_part_and_machine_only() -> None:
    result = part_message("PT2_pump_seal", "Pump seal", "Mixer 3", (220, 220, 250), 0.4, "PETG")
    assert result == Message(
        "/design-interview Design a replacement spare part in the folder my_apps/BenchKeeper/parts/PT2_pump_seal/ and use "
        "that folder in place of packs/OB<n>_<name>/. Part: Pump seal, used on Mixer 3. "
        "Ask me for the measurements of the old part; do not guess any size. "
        "Printer: bed 220 x 220 x 250 mm, nozzle 0.4 mm. Material: PETG. "
        "When the design is written, run python -m shapein3d.parts check my_apps/BenchKeeper/parts/PT2_pump_seal."
    )
    no_machine = part_message("PT2_pump_seal", "Pump seal", "", (220, 220, 250), 0.4, "PETG")
    assert isinstance(no_machine, Message) and "Part: Pump seal. Ask me" in no_machine.text


def test_fix_message_lists_every_finding_line_when_they_fit() -> None:
    lines = ["min_wall: the wall is thin (measured 0.5 mm, required at least 0.8 mm)", "build: a part could not be built"]
    assert fix_message("TL3_drill_guide", lines) == Message(
        "In my_apps/BenchKeeper/tools/TL3_drill_guide/: fix every finding of the last check.\n" + "\n".join(lines)
    )
    assert fix_message("PT2_pump_seal", []).text == "In my_apps/BenchKeeper/parts/PT2_pump_seal/: fix every finding of the last check."


def test_a_long_report_is_cut_to_whole_lines_with_the_more_findings_line() -> None:
    lines = [f"min_wall: finding number {n:03d} " + "x" * 60 for n in range(100)]
    text = fix_message("TL3_drill_guide", lines).text
    assert len(text) <= 2000
    shown = text.split("\n")[1:-1]
    assert shown == lines[: len(shown)] and 0 < len(shown) < 100
    assert text.endswith(f"\nand {100 - len(shown)} more findings in report.txt")


def test_a_message_over_2000_characters_names_the_field_to_shorten() -> None:
    long_reach = replace(DRILL_GUIDE, reachable="r" * 1900)
    result = job_message(long_reach, (250, 210, 220), 0.4)
    assert isinstance(result, TooLong) and result.field == "what must stay reachable" and result.length > 2000
    assert "what must stay reachable" in result.message
    long_desc = replace(DRILL_GUIDE, job_type="something else", description="d" * 1900)
    other = job_message(long_desc, (250, 210, 220), 0.4)
    assert isinstance(other, TooLong) and other.field == "the description"


def test_typed_message_is_trimmed_and_limited() -> None:
    assert typed_message("  hello \n") == Message("hello")
    assert isinstance(typed_message("   \n"), Empty)
    assert typed_message("a" * 2000) == Message("a" * 2000)
    too_long = typed_message("a" * 2001)
    assert isinstance(too_long, TooLong) and too_long.length == 2001


# --- The routes -----------------------------------------------------------------------------------------------------------------


def fake_runner(args: list[str], **_: Any) -> CapturedResult:
    return CapturedResult(0, b"{}", b"", False)


@pytest.fixture
def app(tmp_path: Path) -> WorkshopApp:
    workshop = make_workshop_layout(tmp_path)
    for name in ("printers.json", "materials.json"):
        shutil.copy(WORKSHOP_DIR / "Assets" / name, workshop / "Assets" / name)
    return WorkshopApp(WorkshopPaths.discover(tmp_path), builds=BuildManager(runner=fake_runner), loader=lambda folder: None)


def call(
    app: WorkshopApp,
    method: str,
    *segments: str,
    body: dict[str, Any] | None = None,
    query: dict[str, list[str]] | None = None,
) -> ApiResponse:
    pack = segments[1] if len(segments) > 1 and segments[0] == "packs" else None
    folder = None
    if pack is not None:
        folder = app.paths.tools / pack if pack.startswith("TL") else app.paths.parts / pack
    request = ApiRequest(method, ("api", *segments), query or {}, body, pack, folder, None)  # type: ignore[arg-type]
    return app.handle(request)


def answers_body(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": "Drill guide",
        "jobType": "drilling or marking guide",
        "workpiece": {"shape": "box", "size": [120, 40, 18]},
        "count": 2,
        "reachable": "the centre of the top face for a 6 mm drill",
        "clearance": 0.3,
        "printer": "p1",
        "material": "m1",
    }
    body.update(changes)
    return body


def with_printer(app: WorkshopApp) -> None:
    app.settings.save_item("printers", [PRINTER])


def folders(app: WorkshopApp) -> list[str]:
    return sorted(p.name for p in app.paths.tools.iterdir())


def test_make_a_tool_creates_the_next_folder_with_its_answers(app: WorkshopApp) -> None:
    with_printer(app)
    material = app.settings.read().settings.materials[0]
    response = call(app, "POST", "tools", body=answers_body(material=material.id))
    assert response.status == 200 and response.body == {"pack": "TL1_drill_guide"}
    folder = app.paths.tools / "TL1_drill_guide"
    assert sorted(p.name for p in folder.iterdir()) == ["answers.json", "notes.md"]
    answers = tool_answers(json.loads((folder / "answers.json").read_text("utf-8")), "TL1_drill_guide")
    assert answers is not None
    assert (answers.name, answers.count, answers.clearance, answers.printer, answers.material) == (
        "Drill guide", 2, 0.3, "Ender", material.name
    )
    assert answers.workpiece == BoxPiece(120, 40, 18)
    second = call(app, "POST", "tools", body=answers_body(name="Drill guide", material=material.id))
    assert second.body == {"pack": "TL2_drill_guide"}


def test_the_clearance_is_0_3_when_the_person_does_not_give_one(app: WorkshopApp) -> None:
    with_printer(app)
    body = answers_body(material=app.settings.read().settings.materials[0].id)
    del body["clearance"]
    assert call(app, "POST", "tools", body=body).status == 200
    answers = json.loads((app.paths.tools / "TL1_drill_guide" / "answers.json").read_text("utf-8"))
    assert [e["answer"] for e in answers["answers"] if e["question"] == "How much clearance around it?"] == [0.3]


def test_a_catalogue_workpiece_is_named_in_the_notes(app: WorkshopApp) -> None:
    with_printer(app)
    (app.paths.catalogue / "EV1_aa_battery.json").write_text(
        json.dumps(
            {
                "id": "EV1_aa_battery",
                "label": "AA battery",
                "shape": "cylinder",
                "diameter": 14.5,
                "height": 50.5,
                "source": "https://example.com/aa",
                "checked": "2026-01-01",
            }
        ),
        encoding="utf-8",
    )
    body = answers_body(
        name="Battery rack",
        workpiece={"shape": "catalogue", "id": "EV1_aa_battery"},
        material=app.settings.read().settings.materials[0].id,
    )
    assert call(app, "POST", "tools", body=body).status == 200
    folder = app.paths.tools / "TL1_battery_rack"
    assert "catalogue/EV1_aa_battery.json" in (folder / "notes.md").read_text("utf-8")
    answers = tool_answers(json.loads((folder / "answers.json").read_text("utf-8")))
    assert answers is not None and answers.workpiece == CylinderPiece(14.5, 50.5, "EV1_aa_battery")
    unknown = call(app, "POST", "tools", body={**body, "workpiece": {"shape": "catalogue", "id": "EV9_nothing"}})
    assert unknown.status == 400 and folders(app) == ["TL1_battery_rack"]


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"name": "   "}, ["name", "1 to 80"]),
        ({"name": "x" * 81}, ["name", "1 to 80"]),
        ({"jobType": "welding"}, ["kind of job"]),
        ({"jobType": "something else"}, ["1 to 500"]),
        ({"jobType": "something else", "description": "d" * 501}, ["description", "500"]),
        ({"workpiece": {"shape": "box", "size": [0.05, 40, 18]}}, ["Length", "0.1 to 1000 mm"]),
        ({"workpiece": {"shape": "box", "size": [120, 1000.5, 18]}}, ["Width", "0.1 to 1000 mm"]),
        ({"workpiece": {"shape": "box", "size": [120, 40, None]}}, ["Height", "0.1 to 1000 mm"]),
        ({"workpiece": {"shape": "cylinder", "diameter": 0, "height": 5}}, ["Diameter", "0.1 to 1000 mm"]),
        ({"workpiece": {"shape": "cylinder", "diameter": 5}}, ["Height", "0.1 to 1000 mm"]),
        ({"workpiece": {"shape": "sphere"}}, ["workpiece"]),
        ({"count": 0}, ["1 to 500"]),
        ({"count": 501}, ["1 to 500"]),
        ({"count": True}, ["1 to 500"]),
        ({"count": 2.5}, ["1 to 500"]),
        ({"reachable": "r" * 501}, ["reachable", "500"]),
        ({"clearance": 5.1}, ["clearance", "0.0 to 5.0 mm"]),
        ({"clearance": -0.1}, ["clearance", "0.0 to 5.0 mm"]),
        ({"clearance": "0.3"}, ["clearance", "0.0 to 5.0 mm"]),
        ({"printer": "p9"}, ["printers"]),
        ({"material": "m99"}, ["materials"]),
        ({"colour": "red"}, ["form"]),
    ],
)
def test_invalid_answers_create_nothing(app: WorkshopApp, changes: dict[str, Any], words: list[str]) -> None:
    with_printer(app)
    response = call(app, "POST", "tools", body=answers_body(**changes))
    assert response.status == 400 and response.body["error"]["code"] == "bad_tool"
    for word in words:
        assert word in response.body["error"]["message"]
    assert folders(app) == []


def test_a_missing_workpiece_or_count_creates_nothing(app: WorkshopApp) -> None:
    with_printer(app)
    for key in ("workpiece", "count", "name", "jobType"):
        body = answers_body()
        del body[key]
        assert call(app, "POST", "tools", body=body).status == 400
    assert folders(app) == []


def test_zero_clearance_and_the_largest_values_are_accepted(app: WorkshopApp) -> None:
    with_printer(app)
    material = app.settings.read().settings.materials[0].id
    body = answers_body(
        clearance=0.0, count=500, workpiece={"shape": "box", "size": [1000, 0.1, 1000]}, reachable="r" * 500, material=material
    )
    assert call(app, "POST", "tools", body=body).status == 200


def test_no_tool_is_made_without_a_printer(app: WorkshopApp) -> None:
    response = call(app, "POST", "tools", body=answers_body())
    assert response.status == 409 and response.body["error"]["code"] == "no_printer"
    assert "printer" in response.body["error"]["message"] and folders(app) == []


def test_the_longest_valid_answers_still_make_a_message_that_fits(app: WorkshopApp) -> None:
    """With every answer at its largest the Job_Message stays within 2,000 characters, so Make a tool needs no extra check."""
    with_printer(app)
    body = answers_body(
        name="n" * 80,
        jobType="something else",
        description="d" * 500,
        reachable="r" * 500,
        workpiece={"shape": "box", "size": [1000, 1000, 1000]},
        count=500,
        clearance=5.0,
        material=app.settings.read().settings.materials[0].id,
    )
    made = call(app, "POST", "tools", body=body)
    assert made.status == 200
    sent = call(app, "GET", "packs", made.body["pack"], query={"message": ["design_tool"]})
    assert sent.status == 200 and len(sent.body["message"]) <= 2000


def test_the_tools_list_is_highest_number_first_with_state_and_approval(
    app: WorkshopApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_printer(app)
    material = app.settings.read().settings.materials[0].id
    for name in ("First", "Second", "Third"):
        assert call(app, "POST", "tools", body=answers_body(name=name, material=material)).status == 200
    (app.paths.tools / "TL10_stray").mkdir()
    (app.paths.tools / "notes").mkdir()
    (app.paths.parts / "PT1_part").mkdir()
    real = app.watcher.status
    monkeypatch.setattr(
        app.watcher,
        "status",
        lambda pack, now_ns=None: SimpleNamespace(card_state="passes", card_text="PASSES", approved=True)
        if pack == "TL2_second"
        else real(pack, now_ns),
    )
    listed = call(app, "GET", "tools").body["tools"]
    assert [t["pack"] for t in listed] == ["TL10_stray", "TL3_third", "TL2_second", "TL1_first"]
    by_pack = {t["pack"]: t for t in listed}
    assert by_pack["TL3_third"]["name"] == "Third"
    assert by_pack["TL3_third"]["jobType"] == "drilling or marking guide"
    assert (by_pack["TL3_third"]["state"], by_pack["TL3_third"]["stateText"]) == ("no_design", "No design yet")
    assert by_pack["TL3_third"]["approved"] is False and by_pack["TL3_third"]["approvalText"] is None
    assert by_pack["TL2_second"]["stateText"] == "PASSES" and by_pack["TL2_second"]["approvalText"] == "Approved"
    assert by_pack["TL10_stray"]["name"] == "TL10 stray" and by_pack["TL10_stray"]["jobType"] == "\u2014"


def test_the_message_query_returns_the_job_message_for_the_copy_fallback(app: WorkshopApp) -> None:
    with_printer(app)
    material = app.settings.read().settings.materials[0]
    call(app, "POST", "tools", body=answers_body(material=material.id))
    response = call(app, "GET", "packs", "TL1_drill_guide", query={"message": ["design_tool"]})
    assert response.status == 200
    expected = job_message(
        replace(DRILL_GUIDE, pack="TL1_drill_guide", printer="Ender", material=material.name),
        (220, 220, 250),
        0.4,
    )
    assert isinstance(expected, Message) and response.body == {"message": expected.text}
    assert "/design-interview " in expected.text and "bed 220 x 220 x 250 mm" in expected.text


def test_the_message_query_gives_fix_with_kiro_from_the_report(app: WorkshopApp) -> None:
    with_printer(app)
    call(app, "POST", "tools", body=answers_body(material=app.settings.read().settings.materials[0].id))
    folder = app.paths.tools / "TL1_drill_guide"
    finding = "min_wall: the wall is thin (measured 0.5 mm, required at least 0.8 mm)"
    (folder / "report.txt").write_text(f"FAILS: 1 findings\n{finding}\n", encoding="utf-8")
    body = call(app, "GET", "packs", "TL1_drill_guide", query={"message": ["fix"]}).body
    assert body == {
        "message": f"In my_apps/BenchKeeper/tools/TL1_drill_guide/: fix every finding of the last check.\n{finding}"
    }
    (folder / "report.txt").write_text("not a report", encoding="utf-8")
    plain = call(app, "GET", "packs", "TL1_drill_guide", query={"message": ["fix"]}).body
    assert plain == {"message": "In my_apps/BenchKeeper/tools/TL1_drill_guide/: fix every finding of the last check."}


def test_the_message_query_for_a_part_needs_the_printer_and_material(app: WorkshopApp) -> None:
    with_printer(app)
    pack = new_part_pack(app.paths, "Pump seal", "Mixer 3", today=date(2026, 1, 2))
    material = app.settings.read().settings.materials[0]
    query = {"message": ["design_part"], "printer": ["p1"], "material": [material.id]}
    # A Part_Pack with no Shelf_Entry has no name and machine to send.
    assert call(app, "GET", "packs", pack, query=query).body["error"]["code"] == "not_on_shelf"
    app.shelf.add({"name": "Pump seal", "machine": "Mixer 3", "keep": 4, "inStock": 1, "costToBuy": 350, "safetyCritical": False})
    # The pack made first has no entry; the part the shelf made is the next one.
    pack = "PT2_pump_seal"
    ok = call(app, "GET", "packs", pack, query=query)
    assert ok.status == 200
    text = ok.body["message"]
    assert f"my_apps/BenchKeeper/parts/{pack}/" in text and "Part: Pump seal, used on Mixer 3. " in text
    assert f"Material: {material.name}." in text and "bed 220 x 220 x 250 mm, nozzle 0.4 mm" in text
    # No stock, keep, cost or Photo value goes to Kiro (Requirement 8.7).
    assert "350" not in text
    missing = call(app, "GET", "packs", pack, query={"message": ["design_part"]})
    assert missing.status == 400 and missing.body["error"]["code"] == "bad_query"


def test_the_message_query_refuses_a_kind_that_does_not_fit_the_pack(app: WorkshopApp) -> None:
    with_printer(app)
    call(app, "POST", "tools", body=answers_body(material=app.settings.read().settings.materials[0].id))
    for kind in ("design_part", "nonsense"):
        refused = call(app, "GET", "packs", "TL1_drill_guide", query={"message": [kind]})
        assert refused.status == 400 and refused.body["error"]["code"] == "bad_query"
    two = call(app, "GET", "packs", "TL1_drill_guide", query={"message": ["fix", "fix"]})
    assert two.status == 400


def test_the_message_query_returns_no_text_over_2000_characters(app: WorkshopApp) -> None:
    with_printer(app)
    call(app, "POST", "tools", body=answers_body(material=app.settings.read().settings.materials[0].id))
    folder = app.paths.tools / "TL1_drill_guide"
    answers = json.loads((folder / "answers.json").read_text("utf-8"))
    for entry in answers["answers"]:
        if entry["question"] == "What must stay reachable?":
            entry["answer"] = "r" * 1900
    (folder / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
    response = call(app, "GET", "packs", "TL1_drill_guide", query={"message": ["design_tool"]})
    assert response.status == 409 and response.body["error"]["code"] == "too_long"
    assert "what must stay reachable" in response.body["error"]["message"] and "message" not in response.body
