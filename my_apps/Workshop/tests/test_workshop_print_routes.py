"""The print routes: ``POST /api/packs/<pack>/approve``, ``POST /api/packs/<pack>/open-in-slicer`` and
``GET /api/packs/<pack>/part.stl``, called on ``WorkshopApp.handle`` without HTTP.

Every route decides the Print_Block again from the files on disk (Req 10.4). The build worker is a fake runner, the
design loader a stand-in, the slicer start a recording stand-in and the Reprint check an injected callable. No check,
no slicer and no Kiro_CLI is started.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import WORKSHOP_DIR, ShelfEntryStub, make_workshop_layout
from workshop_app import WorkshopApp
from workshop_builds import BuildManager
from workshop_paths import WorkshopPaths
from workshop_runner import CapturedResult
from workshop_server import ApiRequest, ApiResponse
from workshop_slicers import FREE_SLICER_URL, SlicerRoots
from workshop_status import ShelfUnreadable

SECOND = 1_000_000_000
BASE = 1_000_000_000 * SECOND
PASSES = "PASSES EVERY CHECK\n"
FAILS = "FAILS: 1 findings\nmin_wall: the wall is thin (measured 0.5 mm, required at least 0.8 mm)\n"
PRINTER = {"name": "Ender", "bed": [220, 220, 250], "nozzle": 0.4, "gramsPerHour": 12, "from": "the person"}
STL = b"solid good\nendsolid good\n"
STL_NOT_OK = b"solid NOTOK\nendsolid NOTOK\n"
OLD_ANSWERS = (
    json.dumps(
        {"object": "Guide", "answers": [{"stage": "checkpoint 1", "question": "q", "answer": "yes", "source": "the person"}]},
        indent=2,
    ).encode("utf-8")
    + b"\n"
)
OLD_NOTES = b"# Notes\n\n## Approvals\n- earlier line\n\n## Other\ntext\n"

DOC = {
    "format": "workshop-build-1",
    "parts": [
        {
            "name": "body",
            "vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0],
            "triangles": [0, 1, 2],
            "size": [1, 1, 0],
            "volume_cm3": 1.5,
            "volume_problem": None,
        }
    ],
    "components": [],
    "not_built": [],
    "problems": [],
    "triangles": 1,
    "volume_cm3_total": 1.5,
    "volume_missing_part": None,
}

ROUTES = ("approve", "open-in-slicer", "part.stl")


def design_text(label: str = "a") -> str:
    return json.dumps({"parts": [{"name": "body", "features": [{"block": "box", "size": [1, 1, 1], "at": [0, 0, 0], "label": label}]}]})


def put(path: Path, data: str | bytes, mtime_ns: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    os.utime(path, ns=(mtime_ns, mtime_ns))


def fake_runner(args: list[str], **_: Any) -> CapturedResult:
    return CapturedResult(0, json.dumps(DOC).encode(), b"", False)


def slicer_roots(base: Path, present: bool = True) -> SlicerRoots:
    """Stand-in PrusaSlicer files under ``base`` for the system the tests run on (absolute paths must fit it)."""
    if sys.platform.startswith("win"):
        program_files = base / "ProgramFiles"
        program_files.mkdir(parents=True, exist_ok=True)
        if present:
            exe = program_files / "Prusa3D" / "PrusaSlicer" / "prusa-slicer.exe"
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.write_bytes(b"")
        return SlicerRoots("windows", program_files=str(program_files))
    exports = base / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    if present:
        (exports / "com.prusa3d.PrusaSlicer").write_bytes(b"")
    return SlicerRoots("linux", flatpak_exports=(str(exports),))


class Rig:
    """A WorkshopApp with a recording slicer start and a changeable shelf and Reprint answer."""

    def __init__(self, tmp_path: Path) -> None:
        workshop = make_workshop_layout(tmp_path)
        for name in ("printers.json", "materials.json"):
            shutil.copy(WORKSHOP_DIR / "Assets" / name, workshop / "Assets" / name)
        self.root = tmp_path
        self.paths = WorkshopPaths.discover(tmp_path)
        self.started: list[list[str]] = []
        self.shelf: list[ShelfEntryStub] | ShelfUnreadable = []
        self.offered: set[tuple[str, str]] = set()
        self.app = WorkshopApp(
            self.paths,
            builds=BuildManager(runner=fake_runner),
            loader=lambda folder: None,
            clock_ns=lambda: BASE + 100 * SECOND,
            slicer_roots=slicer_roots(tmp_path),
            slicer_start=self.started.append,
            shelf_state=lambda: self.shelf,
            reprint_offered=lambda pack, reprint_id: (pack, reprint_id) in self.offered,
        )

    def folder(self, pack: str) -> Path:
        return (self.paths.tools if pack.startswith("TL") else self.paths.parts) / pack

    def make(
        self,
        pack: str,
        *,
        report: str | None = PASSES,
        report_at: int = 1,
        stl: bytes | None = STL,
        stl_name: str = "part.stl",
        stl_at: int = 2,
        design_at: int = 0,
    ) -> str:
        """Write a Pack; the times are seconds after ``BASE``. Returns the design's SHA-256."""
        folder = self.folder(pack)
        put(folder / "design.json", design_text(), BASE + design_at * SECOND)
        put(folder / "answers.json", OLD_ANSWERS, BASE)
        put(folder / "notes.md", OLD_NOTES, BASE)
        if report is not None:
            put(folder / "report.txt", report, BASE + report_at * SECOND)
        if stl is not None:
            put(folder / stl_name, stl, BASE + stl_at * SECOND)
        self.app.watcher.look_once()
        return hashlib.sha256(design_text().encode()).hexdigest()

    def call(self, method: str, pack: str, route: str, body: dict[str, Any] | None = None, query: dict[str, list[str]] | None = None) -> ApiResponse:
        request = ApiRequest(
            method,
            ("api", "packs", pack, route),
            query or {},
            body,
            pack,
            self.folder(pack),
            None,  # type: ignore[arg-type]
        )
        return self.app.handle(request)

    def view(self, pack: str) -> dict[str, Any]:
        request = ApiRequest("GET", ("api", "packs", pack), {}, None, pack, self.folder(pack), None)  # type: ignore[arg-type]
        body: dict[str, Any] = self.app.handle(request).body
        return body

    def request(self, route: str, pack: str, sha: str) -> ApiResponse:
        if route == "approve":
            return self.call("POST", pack, route, {"sha256": sha})
        if route == "open-in-slicer":
            return self.call("POST", pack, route, {"slicer": "prusaslicer"})
        return self.call("GET", pack, route)

    def files(self, pack: str) -> tuple[bytes, bytes]:
        folder = self.folder(pack)
        return (folder / "answers.json").read_bytes(), (folder / "notes.md").read_bytes()


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    made = Rig(tmp_path)
    made.app.settings.save_item("printers", [PRINTER])
    return made


def assert_refused(response: ApiResponse, code: str) -> str:
    assert response.status == 409, response.body
    assert not isinstance(response.body, bytes)
    assert response.body["error"]["code"] == code
    message: str = response.body["error"]["message"]
    return message


# --- A failing, unchecked and out-of-date Pack ---------------------------------------------------------------------

CASES: dict[str, dict[str, Any]] = {
    "failing": {"report": FAILS, "stl": STL_NOT_OK, "stl_name": "part_NOT_OK.stl"},
    "unchecked": {"report": None, "stl": None},
    "out_of_date": {"design_at": 10, "report_at": 1, "stl_at": 2},
    "stl_out_of_date": {"report_at": 1, "stl_at": -5},
    "no_stl": {"stl": None},
}


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("case", sorted(CASES))
def test_a_pack_that_does_not_pass_is_refused_by_every_print_route(rig: Rig, case: str, route: str) -> None:
    sha = rig.make("TL1_guide", **CASES[case])
    before = rig.files("TL1_guide")
    response = rig.request(route, "TL1_guide", sha)
    assert_refused(response, "not_ready")
    assert rig.started == []
    assert rig.files("TL1_guide") == before
    assert "NOTOK" not in json.dumps(response.body)


@pytest.mark.parametrize("case", sorted(CASES))
def test_a_pack_that_does_not_pass_shows_no_print_action_and_offers_fix_with_kiro(rig: Rig, case: str) -> None:
    rig.make("TL1_guide", **CASES[case])
    view = rig.view("TL1_guide")
    offers = view["offers"]
    assert not (offers["approve"] or offers["openInSlicer"] or offers["downloadStl"] or offers["reprint"])
    assert offers["fixWithKiro"] is True
    assert view["printBlock"]["holds"] is False and view["printBlock"]["reason"]["code"] == "not_ready"


def test_the_failing_pack_view_shows_its_findings(rig: Rig) -> None:
    rig.make("TL1_guide", **CASES["failing"])
    view = rig.view("TL1_guide")
    assert [f["rule"] for f in view["findings"]] == ["min_wall"]
    assert view["printBlock"]["reason"]["message"] == "This part does not pass every check yet: click Fix with Kiro."


@pytest.mark.parametrize("route", ROUTES)
def test_a_pack_with_no_design_is_refused(rig: Rig, route: str) -> None:
    rig.folder("TL1_guide").mkdir(parents=True)
    assert_refused(rig.request(route, "TL1_guide", "a" * 64), "not_ready")


@pytest.mark.parametrize("route", ROUTES)
def test_a_design_that_cannot_be_read_is_refused(rig: Rig, route: str) -> None:
    sha = rig.make("TL1_guide")

    def refusing(folder: Path) -> None:
        raise ValueError("bad")

    rig.app._loader = refusing
    assert_refused(rig.request(route, "TL1_guide", sha), "not_ready")


@pytest.mark.parametrize("route", ROUTES)
def test_a_running_check_blocks_every_print_route(rig: Rig, route: str, monkeypatch: pytest.MonkeyPatch) -> None:
    sha = rig.make("TL1_guide")
    monkeypatch.setattr(rig.app.checker, "is_running", lambda pack: True)
    assert "Checking" in assert_refused(rig.request(route, "TL1_guide", sha), "not_ready")


@pytest.mark.parametrize("route", ROUTES)
def test_the_block_is_decided_from_disk_not_from_the_watcher(rig: Rig, route: str) -> None:
    sha = rig.make("TL1_guide")
    assert rig.view("TL1_guide")["printBlock"]["holds"] is True
    # The report changes and the watcher has not looked yet: the route reads the file itself.
    put(rig.folder("TL1_guide") / "report.txt", FAILS, BASE + 3 * SECOND)
    assert_refused(rig.request(route, "TL1_guide", sha), "not_ready")
    assert rig.started == []


def test_part_not_ok_stl_is_never_served(rig: Rig) -> None:
    rig.make("TL1_guide", stl=STL, stl_name="part.stl")
    put(rig.folder("TL1_guide") / "part_NOT_OK.stl", STL_NOT_OK, BASE + 3 * SECOND)
    response = rig.call("GET", "TL1_guide", "part.stl")
    assert response.status == 200 and response.body == STL
    only_not_ok = rig.make("TL2_other", stl=STL_NOT_OK, stl_name="part_NOT_OK.stl")
    assert only_not_ok
    assert_refused(rig.call("GET", "TL2_other", "part.stl"), "not_ready")


def test_a_request_with_the_wrong_method_is_refused(rig: Rig) -> None:
    sha = rig.make("TL1_guide")
    assert rig.call("GET", "TL1_guide", "approve").status == 405
    assert rig.call("GET", "TL1_guide", "open-in-slicer").status == 405
    assert rig.call("POST", "TL1_guide", "part.stl", {"sha256": sha}).status == 405
    assert rig.started == [] and rig.files("TL1_guide") == (OLD_ANSWERS, OLD_NOTES)


# --- Approve ----------------------------------------------------------------------------------------------------------


def test_approve_records_one_entry_and_one_line_with_the_workshop_wording(rig: Rig) -> None:
    sha = rig.make("TL1_guide")
    response = rig.call("POST", "TL1_guide", "approve", {"sha256": sha})
    assert response.status == 200 and response.body == {"approved": True, "already": False, "version": 1}
    answers_bytes, notes_bytes = rig.files("TL1_guide")
    answers = json.loads(answers_bytes)
    assert answers["answers"][:-1] == json.loads(OLD_ANSWERS)["answers"] and len(answers["answers"]) == 2
    entry = answers["answers"][-1]
    assert entry["stage"] == "checkpoint 2"
    assert entry["answer"] == f"Approved in ShapeIn3D Workshop: version 1, design {sha[:12]}."
    assert entry["source"].startswith("the person, ShapeIn3D Workshop, ")
    added = [line for line in notes_bytes.splitlines(keepends=True) if line not in OLD_NOTES.splitlines(keepends=True)]
    assert len(added) == 1 and b"in ShapeIn3D Workshop;" in added[0] and sha[:12].encode() in added[0]
    assert notes_bytes.replace(added[0], b"") == OLD_NOTES
    assert b"Studio" not in answers_bytes + notes_bytes


def test_a_second_approve_changes_nothing(rig: Rig) -> None:
    sha = rig.make("TL1_guide")
    assert rig.call("POST", "TL1_guide", "approve", {"sha256": sha}).status == 200
    after_first = rig.files("TL1_guide")
    rig.app.watcher.look_once()
    second = rig.call("POST", "TL1_guide", "approve", {"sha256": sha})
    assert second.status == 200 and second.body == {"approved": True, "already": True, "version": 1}
    assert rig.files("TL1_guide") == after_first
    view = rig.view("TL1_guide")
    assert view["approved"] is True and view["offers"]["approve"] is False


def test_approve_refuses_a_design_that_is_not_the_newest(rig: Rig) -> None:
    rig.make("TL1_guide")
    response = rig.call("POST", "TL1_guide", "approve", {"sha256": "f" * 64})
    assert_refused(response, "design_changed")
    assert rig.files("TL1_guide") == (OLD_ANSWERS, OLD_NOTES)


@pytest.mark.parametrize("body", [None, {}, {"sha256": 5}, {"sha256": "abc"}, {"sha256": "F" * 64}])
def test_approve_needs_a_sha256_in_the_body(rig: Rig, body: dict[str, Any] | None) -> None:
    rig.make("TL1_guide")
    response = rig.call("POST", "TL1_guide", "approve", body)
    assert response.status == 400 and response.body["error"]["code"] == "bad_body"
    assert rig.files("TL1_guide") == (OLD_ANSWERS, OLD_NOTES)


def test_approve_with_answers_json_broken_writes_nothing(rig: Rig) -> None:
    sha = rig.make("TL1_guide")
    put(rig.folder("TL1_guide") / "answers.json", b"{not json", BASE)
    response = rig.call("POST", "TL1_guide", "approve", {"sha256": sha})
    assert_refused(response, "files_not_usual")
    assert "Traceback" not in json.dumps(response.body)
    assert rig.files("TL1_guide") == (b"{not json", OLD_NOTES)


def test_approve_says_that_the_history_could_not_be_saved(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    sha = rig.make("TL1_guide")
    monkeypatch.setattr(rig.app.history, "is_memory_only", lambda pack: True)
    response = rig.call("POST", "TL1_guide", "approve", {"sha256": sha})
    assert response.status == 500 and response.body["error"]["code"] == "write_failed"
    assert rig.files("TL1_guide") == (OLD_ANSWERS, OLD_NOTES)


# --- Open in slicer and Download STL ------------------------------------------------------------------------------------


def test_open_in_slicer_starts_the_found_slicer_with_the_absolute_stl_only(rig: Rig) -> None:
    rig.make("TL1_guide")
    view = rig.view("TL1_guide")
    assert [s["id"] for s in view["slicers"]] == ["prusaslicer"] and view["offers"]["openInSlicer"] is True
    response = rig.call("POST", "TL1_guide", "open-in-slicer", {"slicer": "prusaslicer"})
    assert response.status == 200 and response.body == {"opening": "PrusaSlicer"}
    assert len(rig.started) == 1 and len(rig.started[0]) == 2
    stl = rig.started[0][1]
    assert stl == str((rig.folder("TL1_guide") / "part.stl").resolve()) and Path(stl).is_absolute()


@pytest.mark.parametrize("body", [None, {}, {"slicer": "nope"}, {"slicer": 3}, {"slicer": ""}])
def test_an_unknown_slicer_is_not_started(rig: Rig, body: dict[str, Any] | None) -> None:
    rig.make("TL1_guide")
    response = rig.call("POST", "TL1_guide", "open-in-slicer", body)
    assert response.status == 404 and response.body["error"]["code"] == "no_such_slicer"
    assert rig.started == []


def test_no_slicer_found_offers_download_stl_and_the_free_slicer_link(rig: Rig, tmp_path: Path) -> None:
    rig.make("TL1_guide")
    rig.app._slicer_roots = slicer_roots(tmp_path / "empty", present=False)
    view = rig.view("TL1_guide")
    assert view["slicers"] == [] and view["slicerLink"] == FREE_SLICER_URL
    assert view["offers"]["downloadStl"] is True
    opened = rig.call("POST", "TL1_guide", "open-in-slicer", {"slicer": "prusaslicer"})
    assert opened.status == 404 and opened.body["error"]["code"] == "no_such_slicer"
    assert "Download STL" in opened.body["error"]["message"]
    download = rig.call("GET", "TL1_guide", "part.stl")
    assert download.status == 200 and download.body == STL
    assert download.content_type == "model/stl"
    assert download.headers["Content-Disposition"] == 'attachment; filename="TL1_guide.stl"'
    assert rig.started == []


def test_a_slicer_that_cannot_start_gives_a_plain_message_and_download_still_works(rig: Rig) -> None:
    rig.make("TL1_guide")

    def failing(args: list[str]) -> None:
        raise OSError("boom")

    rig.app._slicer_start = failing
    response = rig.call("POST", "TL1_guide", "open-in-slicer", {"slicer": "prusaslicer"})
    assert response.status == 500 and response.body["error"]["code"] == "slicer_failed"
    message = response.body["error"]["message"]
    assert "Download STL" in message and "boom" not in message and "OSError" not in message
    assert rig.call("GET", "TL1_guide", "part.stl").status == 200


# --- Part_Packs: the shelf condition and Reprint ------------------------------------------------------------------------


def passing_part(rig: Rig, entry: bool | None) -> str:
    """A passing Part_Pack; ``entry`` is the Safety_Critical flag of its Shelf_Entry, or None for no entry."""
    sha = rig.make("PT1_seal")
    rig.shelf = [] if entry is None else [ShelfEntryStub("PT1_seal", entry)]
    return sha


@pytest.mark.parametrize("route", ROUTES)
def test_a_safety_critical_part_is_refused_by_every_print_route(rig: Rig, route: str) -> None:
    sha = passing_part(rig, True)
    rig.offered.add(("PT1_seal", "r1"))
    response = rig.call("GET", "PT1_seal", "part.stl", query={"reprint": ["r1"]}) if route == "part.stl" else rig.request(route, "PT1_seal", sha)
    assert assert_refused(response, "safety_critical") == "Use the official replacement part"
    assert rig.started == [] and rig.files("PT1_seal") == (OLD_ANSWERS, OLD_NOTES)


@pytest.mark.parametrize("route", ROUTES)
def test_an_unreadable_shelf_blocks_every_part_route(rig: Rig, route: str) -> None:
    sha = passing_part(rig, False)
    rig.shelf = ShelfUnreadable("damaged")
    assert_refused(rig.request(route, "PT1_seal", sha), "safety_critical")


@pytest.mark.parametrize("route", ROUTES)
def test_a_part_with_no_shelf_entry_is_refused(rig: Rig, route: str) -> None:
    sha = passing_part(rig, None)
    assert "shelf" in assert_refused(rig.request(route, "PT1_seal", sha), "not_on_shelf")


def test_the_safety_flag_takes_effect_at_once(rig: Rig) -> None:
    sha = passing_part(rig, False)
    assert rig.call("POST", "PT1_seal", "approve", {"sha256": sha}).status == 200
    rig.shelf = [ShelfEntryStub("PT1_seal", True)]
    assert_refused(rig.call("POST", "PT1_seal", "approve", {"sha256": sha}), "safety_critical")


def test_a_passing_part_is_not_opened_or_downloaded_outside_a_reprint(rig: Rig) -> None:
    sha = passing_part(rig, False)
    opened = rig.request("open-in-slicer", "PT1_seal", sha)
    assert_refused(opened, "use_reprint")
    assert "Reprint" in opened.body["error"]["message"]
    assert_refused(rig.call("GET", "PT1_seal", "part.stl"), "use_reprint")
    assert_refused(rig.call("GET", "PT1_seal", "part.stl", query={"reprint": ["r1"]}), "use_reprint")
    assert_refused(rig.call("GET", "PT1_seal", "part.stl", query={"reprint": ["r1", "r2"]}), "use_reprint")
    assert rig.started == []


def test_a_part_is_served_only_for_an_offered_reprint_of_that_part(rig: Rig) -> None:
    passing_part(rig, False)
    rig.offered.add(("PT1_seal", "r1"))
    assert_refused(rig.call("GET", "PT1_seal", "part.stl", query={"reprint": ["r2"]}), "use_reprint")
    served = rig.call("GET", "PT1_seal", "part.stl", query={"reprint": ["r1"]})
    assert served.status == 200 and served.body == STL
    assert served.headers["Content-Disposition"] == 'attachment; filename="PT1_seal.stl"'


def test_the_reprint_answer_defaults_to_no(tmp_path: Path) -> None:
    made = Rig(tmp_path)
    default_app = WorkshopApp(made.paths, builds=BuildManager(runner=fake_runner), loader=lambda folder: None)
    check: Callable[[str, str], bool] = default_app.reprint_offered
    assert check("PT1_seal", "anything") is False
    default_app.close()
    made.app.close()


def test_a_part_with_a_shelf_entry_can_be_approved(rig: Rig) -> None:
    sha = passing_part(rig, False)
    response = rig.call("POST", "PT1_seal", "approve", {"sha256": sha})
    assert response.status == 200 and response.body["approved"] is True
