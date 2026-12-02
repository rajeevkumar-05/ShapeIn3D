"""The two Example_Packs, the Example_Shelf and Make my own copy (Requirements 2.3, 2.9, 4.9, 19.14, 19.15, 21.4 to 21.13).

The real Check_Command runs only in the first test, on a copy of each Example_Pack in a temporary folder (Req 19.14);
no other pack is re-checked. Every other test uses a temporary BenchKeeper that holds a copy of ``examples/``, a stand-in
build worker (one test uses the real worker) and, for the AutoChecker, a stand-in check. Offline: 127.0.0.1 only.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import conftest
import pytest
import workshop_server as ws
from conftest import REPO_ROOT, WORKSHOP_DIR, make_workshop_layout
from workshop_app import WorkshopApp
from workshop_builds import BuildManager
from workshop_files import close_log, configure_log, read_bounded
from workshop_paths import WorkshopPaths, example_dir
from workshop_runner import CapturedResult, CheckRunner
from workshop_server import ApiRequest, ApiResponse
from workshop_shelf import parse_shelf

EXAMPLES = WORKSHOP_DIR / "examples"
TOOL = next((EXAMPLES / "tools").glob("TL1_*")).name
PART = next((EXAMPLES / "parts").glob("PT1_*")).name
BOTH = (TOOL, PART)
TODAY = date(2026, 12, 5)
SERVER = SimpleNamespace(instance="instance-1", system="linux")
PRINTER = {"name": "Ender", "bed": [220, 220, 250], "nozzle": 0.4, "gramsPerHour": 12, "from": "the person"}
READ_ONLY_WORDS = "Make my own copy"
COPIED_FILES = ("design.json", "answers.json", "notes.md")
CHECK_FILES = ("report.txt", "part.stl", "part_NOT_OK.stl", "preview.html")
PASSES = "PASSES EVERY CHECK"

PART_DOC: dict[str, Any] = {
    "name": "body",
    "vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0],
    "triangles": [0, 1, 2],
    "size": [1, 1, 0],
    "volume_cm3": 1.5,
    "volume_problem": None,
}
DOC: dict[str, Any] = {
    "format": "workshop-build-1",
    "parts": [PART_DOC],
    "components": [],
    "not_built": [],
    "problems": [],
    "triangles": 1,
    "volume_cm3_total": 1.5,
    "volume_missing_part": None,
}
BROKEN_DESIGN = {**DOC, "parts": [], "triangles": 0, "volume_cm3_total": None, "problems": ["parts[0]: no such block 'sphere'"]}
BROKEN_PART = {**DOC, "not_built": [{"name": "body", "text": "the body could not be built"}]}

WRITE_PASSING = (
    "import os, pathlib, sys\n"
    "folder = pathlib.Path(sys.argv[1])\n"
    "mtime = os.stat(folder / 'design.json').st_mtime_ns + 1_000_000_000\n"
    "for name, data in (('report.txt', b'PASSES EVERY CHECK\\n'), ('part.stl', b'solid x\\nendsolid x\\n')):\n"
    "    (folder / name).write_bytes(data)\n"
    "    os.utime(folder / name, ns=(mtime, mtime))\n"
)


def tree_hash(folder: Path) -> str:
    """One hash of every file under ``folder``: its relative path and its bytes."""
    digest = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        digest.update(path.relative_to(folder).as_posix().encode("utf-8") + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()


@pytest.fixture(scope="module", autouse=True)
def committed_examples_stay_as_committed() -> Iterator[None]:
    """Nothing under the repository's ``examples/`` changes while these tests run (Req 21.8)."""
    before = tree_hash(EXAMPLES)
    yield
    assert tree_hash(EXAMPLES) == before


class Clock:
    def __init__(self) -> None:
        self.now = time.time_ns()

    def __call__(self) -> int:
        return self.now


class Rig:
    """A WorkshopApp over a temporary BenchKeeper that holds a copy of the committed ``examples/``."""

    def __init__(self, tmp_path: Path, *, stand_in_check: bool = False, real_worker: bool = False) -> None:
        workshop = make_workshop_layout(tmp_path)
        # The preview pages are large and no test here reads them (the real check test makes its own).
        shutil.copytree(EXAMPLES, workshop / "examples", dirs_exist_ok=True, ignore=shutil.ignore_patterns("preview.html"))
        for name in ("printers.json", "materials.json"):
            shutil.copy(WORKSHOP_DIR / "Assets" / name, workshop / "Assets" / name)
        self.root = tmp_path
        self.paths = WorkshopPaths.discover(tmp_path)
        self.document: dict[str, Any] = DOC
        self.exit_code = 0
        self.check_calls: list[list[str]] = []
        self.clock = Clock()
        options: dict[str, Any] = {}
        if stand_in_check:
            options["checker"] = CheckRunner(tmp_path, self.paths.logs, popen=self._stand_in_check)
            options["clock_ns"] = self.clock
        self.app = WorkshopApp(
            self.paths,
            builds=BuildManager() if real_worker else BuildManager(runner=self._worker),
            loader=lambda folder: None,
            today=lambda: TODAY,
            **options,
        )

    def _worker(self, args: list[str], **_: Any) -> CapturedResult:
        return CapturedResult(self.exit_code, json.dumps(self.document).encode(), b"", False)

    def _stand_in_check(self, args: list[str], **kwargs: Any) -> subprocess.Popen[Any]:
        self.check_calls.append(list(args))
        return subprocess.Popen([sys.executable, "-c", WRITE_PASSING, args[-1]], **kwargs)

    @property
    def examples_hash(self) -> str:
        return tree_hash(self.paths.examples)

    def request(
        self,
        method: str,
        *tail: str,
        body: dict[str, Any] | None = None,
        query: dict[str, list[str]] | None = None,
    ) -> ApiResponse:
        name = tail[0] if tail else None
        folder = example_dir(self.paths, name) if name is not None else None
        request = ApiRequest(
            method, ("api", "examples", *tail), query or {}, body, None, None, SERVER,  # type: ignore[arg-type]
            example=name, example_dir=folder,
        )  # fmt: skip
        return self.app.handle(request)

    def view(self, name: str, query: dict[str, list[str]] | None = None) -> dict[str, Any]:
        """The example's view once its build has finished."""
        answer = self.request("GET", name, query=query)
        assert answer.status == 200, answer.body
        body: dict[str, Any] = answer.body
        sha = body["build"]["sha256"]
        if body["build"]["state"] == "building" and sha:
            self.app.builds.wait(sha, 120)
            body = self.request("GET", name, query=query).body
        return body

    def call(self, method: str, path: str, body: dict[str, Any] | None = None, **query: str) -> ApiResponse:
        segments = tuple(path.strip("/").split("/"))
        request = ApiRequest(method, segments, {k: [v] for k, v in query.items()}, body, None, None, SERVER)  # type: ignore[arg-type]
        return self.app.handle(request)

    def finish_setup(self, *, priced: bool = False) -> None:
        """Save all five settings; ``priced`` also sets a price per kg and a machine cost, so a cost to print exists."""
        defaults = self.app.settings_summary()["settings"]
        materials = [{**m, "pricePerKg": 20} for m in defaults["materials"]] if priced else defaults["materials"]
        self.app.settings.save_item("name", "Test Works")
        self.app.settings.save_item("currency", "$")
        self.app.settings.save_item("printers", [PRINTER])
        self.app.settings.save_item("materials", materials)
        self.app.settings.save_item("machine", 5 if priced else None)

    def folders(self, kind: str) -> list[str]:
        folder = self.paths.tools if kind == "tool" else self.paths.parts
        return sorted(os.listdir(folder))


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    made = Rig(tmp_path)
    yield made
    made.app.close()


def error_of(answer: ApiResponse) -> dict[str, str]:
    assert isinstance(answer.body, dict) and "error" in answer.body, answer.body
    error: dict[str, str] = answer.body["error"]
    return error


# --- The real Check_Command on a copy of each Example_Pack (Req 19.14, 21.3) ---------------------------------------------


@pytest.mark.parametrize("name", BOTH)
def test_the_real_check_passes_on_a_copy_of_each_example_pack(name: str, tmp_path: Path) -> None:
    source = next(EXAMPLES.glob(f"*/{name}"))
    copy = tmp_path / name
    shutil.copytree(source, copy)
    for stale in CHECK_FILES:  # the check must write its own files, not pass on the committed ones
        (copy / stale).unlink(missing_ok=True)
    conftest.REAL_CHECK_ALLOWED = True
    try:
        done = subprocess.run(
            [sys.executable, "-m", "shapein3d.parts", "check", str(copy)],
            cwd=REPO_ROOT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=600,
            check=False,
        )
    finally:
        conftest.REAL_CHECK_ALLOWED = False
    assert done.returncode == 0, (done.stdout + done.stderr).decode("utf-8", "replace")[-2000:]
    report = (copy / "report.txt").read_text(encoding="utf-8")
    assert report.splitlines()[0] == PASSES
    assert (copy / "part.stl").is_file() and (copy / "preview.html").is_file()
    assert not (copy / "part_NOT_OK.stl").exists()


def test_each_example_pack_has_its_six_files_and_a_committed_passing_report() -> None:
    for name in BOTH:
        folder = next(EXAMPLES.glob(f"*/{name}"))
        for file in (*COPIED_FILES, "report.txt", "part.stl", "preview.html"):
            assert (folder / file).is_file(), (name, file)
        assert (folder / "report.txt").read_text(encoding="utf-8").splitlines()[0] == PASSES


# --- The Example_Shelf (Req 21.4) -----------------------------------------------------------------------------------------


def test_the_example_shelf_entry_is_not_safety_critical_and_has_no_photo_and_no_cost(rig: Rig) -> None:
    entries = parse_shelf(read_bounded(EXAMPLES / "example_shelf.json"))
    assert [entry.pack for entry in entries] == [PART]
    entry = entries[0]
    assert entry.safety_critical is False and entry.photo is None and entry.cost_to_buy is None
    shown = rig.app.examples.shelf_entry(PART)
    assert shown is not None
    assert (shown["name"], shown["machine"]) == (entry.name, entry.machine)
    assert shown["safetyCritical"] is False and shown["photo"] is None and shown["costToBuy"] is None
    assert rig.app.examples.shelf_entry(TOOL) is None


# --- Finding them, the list and the view (Req 21.5, 21.6, 21.9) --------------------------------------------------------------


def test_the_two_example_packs_are_listed_with_name_kind_and_title(rig: Rig) -> None:
    listed = rig.call("GET", "/api/examples").body["examples"]
    assert [(e["name"], e["kind"]) for e in listed] == [(TOOL, "tool"), (PART, "part")]
    assert all(isinstance(e["title"], str) and e["title"] for e in listed)
    assert rig.app.examples_list() == listed
    overview = rig.call("GET", "/api/overview")
    assert overview.status == 200 and overview.body["examples"] == listed


def test_a_folder_that_is_not_one_of_the_two_examples_is_ignored(tmp_path: Path) -> None:
    made = Rig(tmp_path)
    made.app.close()
    for stray in ("TL2_second", "PT2_second", "notes"):
        (made.paths.example_tools / stray).mkdir()
        (made.paths.example_parts / stray).mkdir()
    again = WorkshopApp(made.paths, loader=lambda folder: None)
    try:
        assert [e["name"] for e in again.examples_list()] == [TOOL, PART]
        answer = again.handle(
            ApiRequest("GET", ("api", "examples", "TL2_second"), {}, None, None, None, SERVER, example="TL2_second")  # type: ignore[arg-type]
        )
        assert answer.status == 404
    finally:
        again.close()


@pytest.mark.parametrize("name", BOTH)
def test_the_view_is_read_only_with_its_checks_findings_size_volume_and_cost(rig: Rig, name: str) -> None:
    view = rig.view(name)
    assert view["example"] == name and view["readOnly"] is True and view["label"] == "Example (read-only)"
    assert view["kind"] == ("tool" if name == TOOL else "part")
    assert view["state"] == "passes" and view["stateText"] == "PASSES (example)"
    assert view["status"]["line"] == "PASSES (example)" and view["status"]["kind"] == "pass"
    assert view["offers"] == ["copy"]
    assert view["printBlock"]["holds"] is False and view["printBlock"]["reason"]["code"] == "example_read_only"
    assert view["gate"]["holds"] is False and view["approved"] is False
    assert len(view["checks"]) == 9 and all(c["mark"] in ("tick", "dash") for c in view["checks"])
    assert view["findings"] == [] and view["otherFindings"] == []
    assert view["build"]["state"] == "ready" and view["build"]["size"] and view["build"]["volumes"]
    assert view["cost"]["label"] == "estimate" and view["cost"]["quantity"] == 1
    for absent in ("history", "historyNote", "version", "approval", "reprint", "slicers"):
        assert absent not in view
    entry = view["shelfEntry"]
    if name == PART:
        assert entry is not None and entry["name"] and entry["keep"] == 2 and entry["inStock"] == 1
    else:
        assert entry is None


def test_the_cost_works_with_no_printer_saved_and_follows_a_saved_one(rig: Rig) -> None:
    bare = rig.view(PART)["cost"]
    assert bare["printers"] == [] and bare["printer"] is None
    by_name = {step["name"]: step["state"] for step in bare["steps"]}
    assert by_name["hours"] == "not_set"  # no printer: no grams per hour
    rig.app.settings.save_item("printers", [PRINTER])
    saved = rig.view(PART)["cost"]
    assert saved["printer"] == saved["printers"][0]["id"] and saved["material"]
    assert {step["name"]: step["state"] for step in saved["steps"]}["hours"] == "ok"
    assert {step["name"]: step["state"] for step in saved["steps"]}["saving"] != "ok"  # the Example_Shelf has no cost to buy


def test_a_cost_to_buy_on_the_persons_own_shelf_never_reaches_an_example(rig: Rig) -> None:
    """The copy takes the example's own name part, so a person's Part_Pack can have the Example_Pack's name."""
    rig.finish_setup(priced=True)
    before = {s["name"]: s["state"] for s in rig.view(PART)["cost"]["steps"]}
    assert before["print"] == "ok" and before["saving"] == "not_set"  # the Example_Shelf has no cost to buy
    own = PART.split("_", 1)[1].replace("_", " ")
    assert rig.app.shelf.add({"name": own, "machine": "", "keep": 1, "inStock": 1, "costToBuy": 99, "safetyCritical": False}) == PART
    after = {s["name"]: s["state"] for s in rig.view(PART)["cost"]["steps"]}
    assert after["saving"] == "not_set"


def test_the_overview_of_an_example_gives_the_example_next_step_line(rig: Rig) -> None:
    assert rig.call("GET", "/api/overview", view="object", example=PART).status == 200  # works with no printer saved
    rig.finish_setup()
    assert rig.call("GET", "/api/overview", view="object", example=TOOL).body["nextStep"] == (
        "This is an example: make your own copy to change or print it"
    )


def test_the_meshes_of_an_example_are_served_for_its_own_hash_only(rig: Rig) -> None:
    sha = rig.view(TOOL)["build"]["sha256"]
    answer = rig.request("GET", TOOL, "meshes", sha)
    assert answer.status == 200 and answer.body["sha256"] == sha and answer.body["parts"][0]["name"] == "body"
    assert error_of(rig.request("GET", TOOL, "meshes", "b" * 64))["code"] == "no_such_version"
    assert error_of(rig.request("GET", TOOL, "meshes", "nonsense"))["code"] == "no_such_version"


def test_both_examples_build_with_the_real_worker_and_show_as_passing_examples(tmp_path: Path) -> None:
    made = Rig(tmp_path, real_worker=True)
    try:
        for name in BOTH:
            view = made.view(name)
            assert view["state"] == "passes", view["stateText"]
            assert view["build"]["state"] == "ready" and view["build"]["notBuilt"] == []
            assert view["build"]["size"] and view["build"]["totalVolumeCm3"]
            sha = view["build"]["sha256"]
            meshes = made.request("GET", name, "meshes", sha)
            assert meshes.status == 200 and meshes.body["parts"] and meshes.body["parts"][0]["vertices"]
    finally:
        made.app.close()


# --- The state comes from the Report and the build, never from file times (Req 21.9) -----------------------------------------


def test_file_times_never_change_the_state(rig: Rig) -> None:
    before = rig.view(TOOL)
    folder = rig.paths.example_tools / TOOL
    day = 24 * 3600
    now = time.time()
    os.utime(folder / "design.json", (now + 400 * day, now + 400 * day))  # newer than the Report
    os.utime(folder / "report.txt", (now - 900 * day, now - 900 * day))  # very old
    os.utime(folder / "part.stl", (now - 900 * day, now - 900 * day))
    assert rig.view(TOOL) == before
    assert before["state"] == "passes"


def test_a_failing_committed_report_shows_its_findings(rig: Rig) -> None:
    report = rig.paths.example_tools / TOOL / "report.txt"
    report.write_text(
        "FAILS: 1 findings\nmin_wall: the wall is thin (measured 0.5 mm, required at least 0.8 mm)\n", encoding="utf-8"
    )
    view = rig.view(TOOL)
    assert view["state"] == "fails" and view["stateText"] == "FAILS: 1"
    assert [f["rule"] for f in view["findings"]] == ["min_wall"]
    assert [c["mark"] for c in view["checks"] if c["rule"] == "min_wall"] == ["cross"]


def test_a_report_that_cannot_be_read_is_not_a_pass(rig: Rig) -> None:
    (rig.paths.example_tools / TOOL / "report.txt").write_text("garbage\n", encoding="utf-8")
    view = rig.view(TOOL)
    assert view["state"] == "not_checked" and view["status"]["kind"] == "report_unreadable"
    (rig.paths.example_tools / TOOL / "report.txt").unlink()
    assert rig.view(TOOL)["stateText"] == "Not checked yet"


# --- A broken example shows "no longer builds" (Req 21.10) -----------------------------------------------------------------------


def change_design(folder: Path) -> None:
    """A new design hash, so that the build is made again."""
    with open(folder / "design.json", "ab") as handle:
        handle.write(b"\n")


@pytest.mark.parametrize(
    ("document", "exit_code", "reason"),
    [
        (BROKEN_DESIGN, 0, "parts[0]: no such block 'sphere'"),
        (BROKEN_PART, 0, "body: the body could not be built"),
        (DOC, 1, "The 3D view could not be made"),
    ],
)
def test_a_broken_example_shows_no_longer_builds_with_the_reason(
    rig: Rig, document: dict[str, Any], exit_code: int, reason: str
) -> None:
    rig.document, rig.exit_code = document, exit_code
    change_design(rig.paths.example_tools / TOOL)
    view = rig.view(TOOL)
    assert view["state"] == "no_longer_builds"
    assert view["stateText"].startswith("This example no longer builds: ")
    assert reason in view["stateText"]
    assert view["status"]["line"] == view["stateText"] and view["status"]["kind"] == "fail"
    assert view["offers"] == ["copy"]  # the page still offers only Make my own copy


def test_a_missing_design_file_shows_no_longer_builds(rig: Rig) -> None:
    (rig.paths.example_tools / TOOL / "design.json").unlink()
    view = rig.request("GET", TOOL).body
    assert view["stateText"] == "This example no longer builds: the design file can't be read"
    assert view["build"]["state"] == "cannot_show"


def test_an_example_that_no_longer_builds_is_not_copied(rig: Rig) -> None:
    rig.document = BROKEN_DESIGN
    for name in BOTH:
        change_design(next(rig.paths.examples.glob(f"*/{name}")))
    for name, body in ((TOOL, {}), (PART, {"name": "x", "keep": 1, "inStock": 1, "safetyCritical": False})):
        answer = rig.request("POST", name, "copy", body=body)
        assert answer.status == 409 and error_of(answer)["code"] == "no_longer_builds", answer.body
        assert "This example no longer builds" in error_of(answer)["message"]
    assert rig.folders("tool") == [] and rig.folders("part") == []
    assert not rig.paths.shelf_file.exists()


# --- Every change and print request refuses an Example_Pack (Req 2.9, 19.15) ------------------------------------------------------


@pytest.fixture
def http_rig(tmp_path: Path) -> Iterator[tuple[Rig, ws.WorkshopServer]]:
    made = Rig(tmp_path)
    made.app.settings.save_item("printers", [PRINTER])
    configure_log(made.paths.log_file)
    server = ws.create_server(made.app, made.paths, port=0)
    thread = threading.Thread(target=lambda: server.serve_forever(0.01), daemon=True)
    thread.start()
    try:
        yield made, server
    finally:
        server.shutdown()
        server.server_close()
        close_log()


def http_ask(
    server: ws.WorkshopServer, method: str, path: str, body: Any = None, content_type: str = "application/json"
) -> tuple[int, Any]:
    headers = {"Host": f"127.0.0.1:{server.port}"}
    data: bytes | None = None
    if method == "POST":
        headers.update(
            {"Origin": f"http://127.0.0.1:{server.port}", ws.TOKEN_HEADER: server.token, "Content-Type": content_type}
        )
        data = body if isinstance(body, bytes) else json.dumps(body if body is not None else {}).encode("utf-8")
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=30)
    try:
        connection.request(method, path, body=data, headers=headers)
        response = connection.getresponse()
        raw = response.read()
        status = response.status
    finally:
        connection.close()
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw


SHELF_FIELDS = {"name": "Knob", "machine": "", "keep": 1, "inStock": 1, "costToBuy": None, "safetyCritical": False}
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


def refusal_cases(name: str) -> list[tuple[str, str, Any, str]]:
    """``(method, path, body, content type)`` of every change or print request that names the example."""
    json_type = "application/json"
    return [
        ("POST", f"/api/packs/{name}/approve", {"sha256": "a" * 64}, json_type),
        ("POST", f"/api/packs/{name}/open-in-slicer", {"slicer": "prusaslicer"}, json_type),
        ("GET", f"/api/packs/{name}/part.stl", None, json_type),
        ("GET", f"/api/packs/{name}/part.stl?reprint=abc", None, json_type),
        ("POST", f"/api/shelf/{name}", {"keep": 3}, json_type),
        ("POST", f"/api/shelf/{name}/take", {}, json_type),
        ("POST", f"/api/shelf/{name}/safety", {"safetyCritical": True}, json_type),
        ("POST", f"/api/shelf/{name}/delete", {"confirm": True}, json_type),
        ("POST", f"/api/shelf/{name}/photo", PNG, "image/png"),
        ("POST", "/api/shelf", {**SHELF_FIELDS, "existingPack": name}, json_type),
        ("POST", "/api/shelf", {**SHELF_FIELDS, "fromTool": name}, json_type),
        (
            "POST",
            "/api/reprints",
            {"pack": name, "quantity": 1, "reason": "restock", "printer": "p1", "material": "m1"},
            json_type,
        ),
        ("POST", f"/api/examples/{name}", {}, json_type),
        ("POST", f"/api/examples/{name}/approve", {"sha256": "a" * 64}, json_type),
        ("POST", f"/api/examples/{name}/open-in-slicer", {"slicer": "prusaslicer"}, json_type),
        ("POST", f"/api/examples/{name}/reprint", {}, json_type),
        ("POST", f"/api/examples/{name}/settings", {}, json_type),
        ("POST", f"/api/examples/{name}/anything/else", {}, json_type),
        ("GET", f"/api/examples/{name}/part.stl", None, json_type),
    ]


@pytest.mark.parametrize("name", BOTH)
def test_every_change_and_print_route_refuses_both_examples_and_writes_nothing(
    http_rig: tuple[Rig, ws.WorkshopServer], name: str
) -> None:
    made, server = http_rig
    before = made.examples_hash
    for method, path, body, content_type in refusal_cases(name):
        status, answer = http_ask(server, method, path, body, content_type)
        assert status == 409, (method, path, status, answer)
        assert answer["error"]["code"] == "example_read_only", (method, path, answer)
        assert READ_ONLY_WORDS in answer["error"]["message"], (method, path)
    assert made.examples_hash == before
    assert made.folders("tool") == [] and made.folders("part") == []
    for ledger in (made.paths.shelf_file, made.paths.print_log):
        assert not ledger.exists()
    assert not (made.paths.photos).exists() or not list(made.paths.photos.iterdir())


def test_the_other_methods_and_unknown_examples_are_refused_or_not_found(http_rig: tuple[Rig, ws.WorkshopServer]) -> None:
    made, server = http_rig
    status, answer = http_ask(server, "GET", f"/api/examples/{TOOL}")
    assert status == 200 and answer["example"] == TOOL
    assert http_ask(server, "GET", "/api/examples")[0] == 200
    assert http_ask(server, "GET", "/api/examples/TL9_nothing")[0] == 404
    assert http_ask(server, "POST", "/api/examples/TL9_nothing/copy", {})[0] == 404
    assert http_ask(server, "GET", f"/api/examples/{TOOL}/meshes/{'c' * 64}")[0] == 404
    assert http_ask(server, "GET", f"/api/examples/{TOOL}/nothing")[0] == 404
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
    try:
        connection.request("DELETE", f"/api/examples/{TOOL}", headers={"Host": f"127.0.0.1:{server.port}"})
        assert connection.getresponse().status == 405
    finally:
        connection.close()
    assert made.folders("tool") == []


# --- Make my own copy (Req 21.11 to 21.13) --------------------------------------------------------------------------------------------


COPIED_LINE = re.compile(
    r"- Copied from my_apps/BenchKeeper/examples/(tools|parts)/<example> on [0-9]{4}-[0-9]{2}-[0-9]{2} with BenchKeeper\."
)


def copied_folder(name: str) -> str:
    return f"my_apps/BenchKeeper/examples/{'tools' if name == TOOL else 'parts'}/{name}"


def assert_is_a_copy(made: Rig, name: str, pack: str) -> Path:
    folder = (made.paths.tools if name == TOOL else made.paths.parts) / pack
    source = next(EXAMPLES.glob(f"*/{name}"))
    assert sorted(os.listdir(folder)) == sorted(COPIED_FILES)
    for file in ("design.json", "answers.json"):
        assert (folder / file).read_bytes() == (source / file).read_bytes()
    notes = (folder / "notes.md").read_bytes()
    original = (source / "notes.md").read_bytes()
    assert notes.startswith(original)
    assert COPIED_LINE.fullmatch(notes[len(original) :].decode("utf-8").strip().replace(name, "<example>")) is not None
    assert copied_folder(name) in notes[len(original) :].decode("utf-8")
    assert notes.endswith(b"\n")
    return folder


def test_make_my_own_copy_of_the_tool_makes_the_next_free_tool_pack(rig: Rig) -> None:
    before = rig.examples_hash
    (rig.paths.tools / "TL7_other").mkdir()
    answer = rig.request("POST", TOOL, "copy", body={})
    assert answer.status == 200 and answer.body == {"pack": "TL8_" + TOOL.split("_", 1)[1]}
    assert_is_a_copy(rig, TOOL, answer.body["pack"])
    second = rig.request("POST", TOOL, "copy", body={})
    assert second.body == {"pack": "TL9_" + TOOL.split("_", 1)[1]}
    assert rig.examples_hash == before
    assert not rig.paths.shelf_file.exists()  # a tool has no Shelf_Entry
    assert [n for n in os.listdir(rig.paths.tools) if n.startswith(".")] == []


def test_the_copy_of_a_tool_is_a_tool_pack_with_the_test_piece_tip_and_no_history_yet(rig: Rig) -> None:
    pack = rig.request("POST", TOOL, "copy", body={}).body["pack"]
    rig.app.watcher.look_once()
    request = ApiRequest("GET", ("api", "packs", pack), {}, None, pack, rig.paths.tools / pack, SERVER)  # type: ignore[arg-type]
    answer = rig.app.handle(request)
    assert answer.status == 200 and answer.body["kind"] == "tool"
    assert answer.body["tip"] and answer.body["printBlock"]["holds"] is False  # no Current_Report yet


def test_the_tool_copy_takes_no_fields(rig: Rig) -> None:
    answer = rig.request("POST", TOOL, "copy", body={"name": "x"})
    assert answer.status == 400 and error_of(answer)["code"] == "bad_body"
    assert rig.folders("tool") == []


def test_make_my_own_copy_of_the_part_needs_the_fields_and_the_safety_answer(rig: Rig) -> None:
    fields = {"name": "Knob copy", "machine": "Cupboard", "keep": 2, "inStock": 1, "costToBuy": 4.5}
    unanswered = rig.request("POST", PART, "copy", body=fields)
    assert unanswered.status == 400 and error_of(unanswered)["code"] == "bad_entry"
    assert "Answer the safety question first" in error_of(unanswered)["message"]
    bad = rig.request("POST", PART, "copy", body={**fields, "safetyCritical": False, "keep": -1})
    assert bad.status == 400
    assert rig.folders("part") == [] and not rig.paths.shelf_file.exists()


def test_make_my_own_copy_of_the_part_creates_the_pack_and_its_shelf_entry(rig: Rig) -> None:
    before = rig.examples_hash
    fields = {"name": "Knob copy", "machine": "Cupboard", "keep": 2, "inStock": 1, "costToBuy": None}
    answer = rig.request("POST", PART, "copy", body={**fields, "safetyCritical": False})
    assert answer.status == 200
    pack = answer.body["pack"]
    assert pack == "PT1_" + PART.split("_", 1)[1]
    assert_is_a_copy(rig, PART, pack)
    entry = rig.app.shelf.entry(pack)
    assert entry is not None
    assert (entry.name, entry.machine, entry.keep, entry.in_stock, entry.safety_critical) == ("Knob copy", "Cupboard", 2, 1, False)
    # The copy is an ordinary Pack: it is on the shelf, and the example is not.
    listed = rig.call("GET", "/api/shelf").body["entries"]
    assert [e["pack"] for e in listed] == [pack]
    assert rig.examples_hash == before
    again = rig.request("POST", PART, "copy", body={**fields, "safetyCritical": False})
    assert again.body["pack"] == "PT2_" + PART.split("_", 1)[1]


def test_a_part_copied_as_safety_critical_is_not_printable(rig: Rig) -> None:
    fields = {"name": "Knob", "machine": "", "keep": 1, "inStock": 0, "costToBuy": None, "safetyCritical": True}
    pack = rig.request("POST", PART, "copy", body=fields).body["pack"]
    entry = rig.app.shelf.entry(pack)
    assert entry is not None and entry.safety_critical is True


def test_the_part_copy_is_refused_when_the_shelf_cannot_be_read(rig: Rig) -> None:
    rig.paths.shelf_file.write_text("not json", encoding="utf-8")
    fields = {"name": "Knob", "machine": "", "keep": 1, "inStock": 1, "costToBuy": None, "safetyCritical": False}
    answer = rig.request("POST", PART, "copy", body=fields)
    assert answer.status == 409 and error_of(answer)["code"] == "shelf_unreadable"
    assert rig.folders("part") == []
    assert rig.paths.shelf_file.read_text(encoding="utf-8") == "not json"


def test_the_copied_folder_is_removed_when_the_shelf_entry_cannot_be_written(rig: Rig) -> None:
    def refuse(path: Path, data: bytes) -> None:
        raise OSError("the disk is full")

    rig.app.shelf._writer = refuse
    fields = {"name": "Knob", "machine": "", "keep": 1, "inStock": 1, "costToBuy": None, "safetyCritical": False}
    answer = rig.request("POST", PART, "copy", body=fields)
    assert answer.status == 500 and error_of(answer)["code"] == "write_failed"
    assert rig.folders("part") == [] and not rig.paths.shelf_file.exists()


@pytest.mark.parametrize("name", BOTH)
def test_a_copy_is_checked_by_the_autochecker_before_any_print_action_is_offered(tmp_path: Path, name: str) -> None:
    made = Rig(tmp_path, stand_in_check=True)
    try:
        body = {} if name == TOOL else {"name": "Knob", "machine": "", "keep": 1, "inStock": 1, "safetyCritical": False}
        pack = made.request("POST", name, "copy", body=body).body["pack"]
        folder = (made.paths.tools if name == TOOL else made.paths.parts) / pack
        assert not (folder / "report.txt").exists()  # the report, STL and preview are not copied
        made.app.watcher.look_once()
        offers = made.app.handle(
            ApiRequest("GET", ("api", "packs", pack), {}, None, pack, folder, SERVER)  # type: ignore[arg-type]
        ).body
        assert offers["printBlock"]["holds"] is False
        assert not any(offers["offers"][k] for k in ("approve", "openInSlicer", "downloadStl", "reprint"))
        made.clock.now += 6 * 1_000_000_000  # the 5-second wait of Requirement 9.2
        made.app.watcher.look_once()
        deadline = time.monotonic() + 60
        while made.app.checker.is_running(pack):
            assert time.monotonic() < deadline, "the stand-in check did not end"
            time.sleep(0.01)
        assert [Path(call[-1]).name for call in made.check_calls] == [pack]  # one check, of the copy only
        assert (folder / "report.txt").read_text(encoding="utf-8").splitlines()[0] == PASSES
        made.clock.now += 6 * 1_000_000_000
        made.app.watcher.look_once()
        assert len(made.check_calls) == 1
    finally:
        made.app.close()


# --- Examples are absent from the Dashboard, the Parts shelf and the Print log (Req 4.9, 21.8) ----------------------------------------


def test_examples_are_absent_from_the_dashboard_the_parts_shelf_and_the_print_log(rig: Rig) -> None:
    rig.finish_setup()
    rig.app.watcher.look_once()
    overview = rig.call("GET", "/api/overview").body
    text = json.dumps({k: v for k, v in overview.items() if k != "examples"})
    for name in BOTH:
        assert name not in text
        assert name.split("_", 1)[1] not in text
    assert overview["tools"] == [] and overview["shelf"]["count"] == 0
    assert overview["dashboard"]["belowStock"] == [] and overview["dashboard"]["recentPrints"] == []
    assert overview["dashboard"]["toolsMade"]["count"] == 0
    assert overview["dashboard"]["empty"] is True
    assert rig.call("GET", "/api/tools").body["tools"] == []
    assert rig.call("GET", "/api/shelf").body["entries"] == []
    assert rig.call("GET", "/api/printlog").body["lines"] == []
    assert rig.app.watcher.snapshots() == {}
    assert rig.app.watcher.events() == []


def test_an_example_has_no_history_and_no_check_and_nothing_is_written_in_examples(rig: Rig) -> None:
    before = rig.examples_hash
    for name in BOTH:
        rig.view(name)
        rig.request("GET", name, "meshes", rig.view(name)["build"]["sha256"])
    rig.app.watcher.look_once()
    rig.app.watcher.look_once()
    assert len(rig.app.history.versions(TOOL)) == 0 and len(rig.app.history.versions(PART)) == 0
    for folder in rig.paths.examples.rglob("history"):
        raise AssertionError(f"a history folder appeared: {folder}")
    assert rig.examples_hash == before
