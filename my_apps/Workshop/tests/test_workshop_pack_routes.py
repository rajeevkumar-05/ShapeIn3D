"""``GET /api/packs/<pack>``, ``/versions/<n>`` and ``/meshes/<sha256>``: called on ``WorkshopApp.handle`` without HTTP.

The build worker is replaced by a fake runner, the design loader by a stand-in, and no check runs.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest
from conftest import WORKSHOP_DIR, ShelfEntryStub, make_workshop_layout
from workshop_app import WorkshopApp
from workshop_builds import BuildManager
from workshop_paths import WorkshopPaths
from workshop_runner import CapturedResult
from workshop_server import ApiRequest, ApiResponse

SECOND = 1_000_000_000
BASE = 1_000_000_000 * SECOND
PASSES = "PASSES EVERY CHECK\n"
FAILS = "FAILS: 1 findings\nmin_wall: the wall is thin (measured 0.5 mm, required at least 0.8 mm)\n"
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
    "components": [{"name": "item", "vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0], "triangles": [0, 1, 2]}],
    "not_built": [],
    "problems": [],
    "triangles": 2,
    "volume_cm3_total": 1.5,
    "volume_missing_part": None,
}
PRINTER = {"name": "Ender", "bed": [220, 220, 250], "nozzle": 0.4, "gramsPerHour": 12, "from": "the person"}


def design_text(label: str) -> str:
    return json.dumps({"parts": [{"name": "body", "features": [{"block": "box", "size": [1, 1, 1], "at": [0, 0, 0], "label": label}]}]})


def put(path: Path, text: str | bytes, mtime_ns: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
    os.utime(path, ns=(mtime_ns, mtime_ns))


def fake_runner(args: list[str], **_: Any) -> CapturedResult:
    return CapturedResult(0, json.dumps(DOC).encode(), b"", False)


@pytest.fixture
def app(tmp_path: Path) -> WorkshopApp:
    workshop = make_workshop_layout(tmp_path)
    for name in ("printers.json", "materials.json"):
        shutil.copy(WORKSHOP_DIR / "Assets" / name, workshop / "Assets" / name)
    paths = WorkshopPaths.discover(tmp_path)
    workshop_app = WorkshopApp(
        paths,
        builds=BuildManager(runner=fake_runner),
        loader=lambda folder: None,
        clock_ns=lambda: BASE + 100 * SECOND,
    )
    return workshop_app


def get(app: WorkshopApp, pack: str, *rest: str, method: str = "GET") -> ApiResponse:
    folder = app.paths.tools / pack if pack.startswith("TL") else app.paths.parts / pack
    request = ApiRequest(
        method,
        ("api", "packs", pack, *rest),
        {},
        None,
        pack,
        folder,
        None,  # type: ignore[arg-type]
    )
    return app.handle(request)


def make_passing(folder: Path, label: str = "a") -> str:
    put(folder / "design.json", design_text(label), BASE)
    put(folder / "report.txt", PASSES, BASE + SECOND)
    put(folder / "part.stl", b"solid x\nendsolid x\n", BASE + 2 * SECOND)
    return hashlib.sha256(design_text(label).encode()).hexdigest()


def test_the_view_of_a_passing_tool_offers_the_print_actions(app: WorkshopApp) -> None:
    app.settings.save_item("printers", [PRINTER])
    sha = make_passing(app.paths.tools / "TL1_guide")
    app.watcher.look_once()
    response = get(app, "TL1_guide")
    assert response.status == 200
    body = response.body
    assert body["pack"] == "TL1_guide" and body["kind"] == "tool"
    assert body["state"] == "passes" and body["stateText"] == "PASSES"
    assert body["status"]["line"] == "PASSES EVERY CHECK" and body["status"]["kind"] == "pass"
    assert [c["mark"] for c in body["checks"]].count("tick") >= 1 and len(body["checks"]) == 9
    assert body["gate"] == {"holds": True, "why": None}
    assert body["printBlock"] == {"holds": True, "reason": None}
    assert body["offers"] == {
        "approve": True,
        "openInSlicer": True,
        "downloadStl": True,
        "reprint": False,
        "designIt": True,
        "fixWithKiro": False,
        "addToShelf": False,
        "useReplacement": False,
    }
    assert body["version"]["sha256"] == sha and body["version"]["number"] == 1
    assert body["old"] is False and body["approved"] is False and body["checking"] is False
    assert [h["number"] for h in body["history"]] == [1]


def test_a_failing_pack_offers_fix_with_kiro_and_names_the_findings(app: WorkshopApp) -> None:
    app.settings.save_item("printers", [PRINTER])
    folder = app.paths.tools / "TL1_guide"
    put(folder / "design.json", design_text("a"), BASE)
    put(folder / "report.txt", FAILS, BASE + SECOND)
    app.watcher.look_once()
    body = get(app, "TL1_guide").body
    assert body["state"] == "fails" and body["stateText"] == "FAILS: 1"
    assert [f["rule"] for f in body["findings"]] == ["min_wall"]
    offers = body["offers"]
    assert offers["fixWithKiro"] is True
    assert not (offers["approve"] or offers["openInSlicer"] or offers["downloadStl"] or offers["reprint"])
    assert body["printBlock"]["holds"] is False
    assert body["printBlock"]["reason"] == {
        "code": "not_ready",
        "message": "This part does not pass every check yet: click Fix with Kiro.",
    }


def test_without_a_printer_there_is_no_design_it_and_no_open_in_slicer(app: WorkshopApp) -> None:
    make_passing(app.paths.tools / "TL1_guide")
    app.watcher.look_once()
    offers = get(app, "TL1_guide").body["offers"]
    assert offers["designIt"] is False and offers["openInSlicer"] is False
    assert offers["approve"] is True and offers["downloadStl"] is True


def test_a_part_is_blocked_until_the_shelf_says_otherwise(app: WorkshopApp) -> None:
    app.settings.save_item("printers", [PRINTER])
    make_passing(app.paths.parts / "PT1_seal")
    app.watcher.look_once()
    # the real shelf is read at each decision: no shelf.json means no entry for the part
    body = get(app, "PT1_seal").body
    assert body["kind"] == "part"
    assert body["printBlock"]["reason"]["code"] == "not_on_shelf" and body["offers"]["addToShelf"] is True
    assert body["offers"]["reprint"] is False

    # a shelf.json that cannot be read counts every part as Safety_Critical
    app.paths.shelf_file.write_bytes(b"not json")
    body = get(app, "PT1_seal").body
    assert body["printBlock"]["reason"]["code"] == "safety_critical"
    assert body["offers"]["useReplacement"] is True and body["offers"]["reprint"] is False

    app.shelf_state = list
    body = get(app, "PT1_seal").body
    assert body["printBlock"]["reason"]["code"] == "not_on_shelf" and body["offers"]["addToShelf"] is True

    app.shelf_state = lambda: [ShelfEntryStub("PT1_seal", False)]
    offers = get(app, "PT1_seal").body["offers"]
    assert offers["reprint"] is True and offers["approve"] is True
    assert offers["openInSlicer"] is False and offers["downloadStl"] is False  # a part is printed only through Reprint

    app.shelf_state = lambda: [ShelfEntryStub("PT1_seal", True)]
    body = get(app, "PT1_seal").body
    assert body["printBlock"]["reason"]["message"] == "Use the official replacement part"
    assert body["offers"]["reprint"] is False


def test_the_build_info_comes_from_the_worker_and_holds_the_total_volume(app: WorkshopApp) -> None:
    sha = make_passing(app.paths.tools / "TL1_guide")
    app.watcher.look_once()
    app.builds.wait(sha)
    first = get(app, "TL1_guide").body["build"]
    app.builds.wait(sha)
    build = get(app, "TL1_guide").body["build"]
    assert first["state"] in ("building", "ready")
    assert build["state"] == "ready"
    assert build["size"] == "1.0 x 1.0 x 0.0 mm"
    assert build["totalVolume"] == "1.5 cm\u00b3" and build["totalVolumeCm3"] == 1.5
    assert build["volumes"] == [{"name": "body", "text": "1.5 cm\u00b3"}]


def test_a_design_that_cannot_be_read_has_no_3d_view(tmp_path: Path) -> None:
    make_workshop_layout(tmp_path)
    paths = WorkshopPaths.discover(tmp_path)

    def refusing(folder: Path) -> None:
        raise ValueError("bad")

    app = WorkshopApp(paths, builds=BuildManager(runner=fake_runner), loader=refusing, clock_ns=lambda: BASE + 100 * SECOND)
    put(paths.tools / "TL1_guide" / "design.json", "nonsense", BASE)
    app.watcher.look_once()
    body = get(app, "TL1_guide").body
    assert body["state"] == "cant_be_read" and body["stateText"] == "Can't be read"
    assert body["build"]["state"] == "cannot_show"
    assert body["problems"]
    assert body["offers"]["fixWithKiro"] is True


def test_old_versions_show_no_print_actions(app: WorkshopApp) -> None:
    app.settings.save_item("printers", [PRINTER])
    folder = app.paths.tools / "TL1_guide"
    make_passing(folder, "a")
    app.watcher.look_once()
    put(folder / "design.json", design_text("b"), BASE + 3 * SECOND)
    put(folder / "report.txt", PASSES, BASE + 4 * SECOND)
    put(folder / "part.stl", b"solid y\nendsolid y\n", BASE + 5 * SECOND)
    app.watcher.look_once()
    current = get(app, "TL1_guide").body
    assert [h["number"] for h in current["history"]] == [2, 1]
    assert current["version"]["number"] == 2 and current["old"] is False
    old = get(app, "TL1_guide", "versions", "1").body
    assert old["old"] is True and old["version"]["number"] == 1
    assert not any(old["offers"][key] for key in ("approve", "openInSlicer", "downloadStl", "reprint", "fixWithKiro"))
    same = get(app, "TL1_guide", "versions", "2").body
    assert same["old"] is False


@pytest.mark.parametrize("number", ["9", "0", "x", "1" * 10, "1.5"])
def test_an_unknown_version_is_a_plain_404(app: WorkshopApp, number: str) -> None:
    make_passing(app.paths.tools / "TL1_guide")
    app.watcher.look_once()
    response = get(app, "TL1_guide", "versions", number)
    assert response.status == 404
    assert response.body["error"]["code"] == "no_such_version"
    assert "Go back to the current version" in response.body["error"]["message"]


def test_the_meshes_of_a_version_are_served_once_built(app: WorkshopApp) -> None:
    sha = make_passing(app.paths.tools / "TL1_guide")
    app.watcher.look_once()
    first = get(app, "TL1_guide", "meshes", sha)
    assert first.status in (200, 202)
    app.builds.wait(sha)
    response = get(app, "TL1_guide", "meshes", sha)
    assert response.status == 200
    body = response.body
    assert body["sha256"] == sha
    assert [p["name"] for p in body["parts"]] == ["body"] and set(body["parts"][0]) == {"name", "colour", "vertices", "triangles"}
    assert [c["name"] for c in body["components"]] == ["item"] and body["components"][0]["opacity"] == 0.3


@pytest.mark.parametrize("sha", ["f" * 64, "x" * 64, "abc", "A" * 64])
def test_meshes_of_an_unknown_version_are_404(app: WorkshopApp, sha: str) -> None:
    make_passing(app.paths.tools / "TL1_guide")
    app.watcher.look_once()
    response = get(app, "TL1_guide", "meshes", sha)
    assert response.status == 404 and response.body["error"]["code"] == "no_such_version"


def test_only_get_is_answered_and_other_paths_are_404(app: WorkshopApp) -> None:
    make_passing(app.paths.tools / "TL1_guide")
    app.watcher.look_once()
    assert get(app, "TL1_guide", method="POST").status == 405
    assert get(app, "TL1_guide", "versions", "1", method="POST").status == 405
    assert get(app, "TL1_guide", "something").status == 404


def test_close_stops_the_watcher_and_the_build_worker(app: WorkshopApp) -> None:
    app.start()
    assert app.watcher._thread is not None and app.watcher._thread.is_alive()
    app.close()
    assert app.watcher._thread is not None and not app.watcher._thread.is_alive()
    assert app.builds.request("a" * 64, Path("x")).state == "failed"
