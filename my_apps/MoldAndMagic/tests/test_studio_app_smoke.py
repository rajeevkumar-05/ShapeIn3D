"""Smoke test of StudioApp behind the real server on port 0, with a temporary repository. Offline, no API key."""

from __future__ import annotations

import http.client
import json
import os
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from studio_app import StudioApp
from studio_builds import BuildManager
from studio_paths import StudioPaths
from studio_runner import CapturedResult
from studio_server import StudioServer, create_server
from studio_slicers import SlicerRoots

DESIGN = b'{"name": "cup", "parts": []}\n'
BUILD_DOCUMENT = {
    "format": "studio-build-1",
    "parts": [
        {
            "name": "cup",
            "vertices": [0, 0, 0, 10, 0, 0, 0, 10, 0, 0, 0, 10],
            "triangles": [0, 1, 2, 0, 1, 3, 0, 2, 3, 1, 2, 3],
            "size": [10, 10, 10],
            "volume_cm3": 1.0,
        }
    ],
    "components": [],
    "not_built": [],
    "problems": [],
}


def _fake_runner(args: Any, **kwargs: Any) -> CapturedResult:
    return CapturedResult(0, json.dumps(BUILD_DOCUMENT).encode("utf-8"), b"", False)


class _FakeChecker:
    def __init__(self) -> None:
        self.started: list[Path] = []

    def is_running(self, pack: str) -> bool:
        return False

    def run_check(self, pack: Path, on_end: Callable[..., None] | None = None) -> threading.Thread:
        self.started.append(pack)
        thread = threading.Thread(target=lambda: None)
        thread.start()
        return thread


def _write_pack(root: Path, name: str, *, report: str | None, stl: str | None) -> None:
    folder = root / "packs" / name
    folder.mkdir(parents=True)
    design = folder / "design.json"
    design.write_bytes(DESIGN)
    (folder / "answers.json").write_text('{\n  "object": "A cup",\n  "answers": []\n}\n', encoding="utf-8")
    (folder / "notes.md").write_text("# Notes\n", encoding="utf-8")
    base = design.stat().st_mtime_ns
    for file_name, text in ((("report.txt"), report), (stl, "solid x\nendsolid x\n" if stl else None)):
        if file_name is not None and text is not None:
            path = folder / file_name
            path.write_text(text, encoding="utf-8")
            os.utime(path, ns=(base + 2_000_000_000, base + 2_000_000_000))


class _Env:
    def __init__(self, root: Path, server: StudioServer, app: StudioApp, thread: threading.Thread) -> None:
        self.root, self.server, self.app, self.thread = root, server, app, thread
        self.started: list[list[str]] = []
        self.checker: _FakeChecker = _FakeChecker()

    def ask(self, method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any, dict[str, str]]:
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=10)
        headers = {"Host": f"127.0.0.1:{self.server.port}"}
        data = None
        if method == "POST":
            headers.update(
                {
                    "Origin": f"http://127.0.0.1:{self.server.port}",
                    "X-Studio-Token": self.server.token,
                    "Content-Type": "application/json",
                }
            )
            data = json.dumps(body or {}).encode("utf-8")
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        content_type = resp.getheader("Content-Type") or ""
        parsed: Any = json.loads(raw) if content_type.startswith("application/json") and raw else raw
        return resp.status, parsed, {k.lower(): v for k, v in resp.getheaders()}


@pytest.fixture()
def env(tmp_path: Path) -> Iterator[_Env]:
    root = tmp_path / "repo"
    (root / "Assets").mkdir(parents=True)
    (root / "Assets" / "studio.js").write_text("// js", encoding="utf-8")
    _write_pack(root, "OB1_cup", report="PASSES EVERY CHECK\n", stl="part.stl")
    _write_pack(root, "OB3_bad", report="FAILS: 1 findings\nmin_wall: wall too thin\n", stl="part_NOT_OK.stl")
    (root / "packs" / "OB2_empty").mkdir()
    (root / "packs" / "drafts").mkdir()
    if os.name == "nt":
        program = root / "ProgramFiles" / "Prusa3D" / "PrusaSlicer"
        program.mkdir(parents=True)
        (program / "prusa-slicer.exe").write_text("", encoding="utf-8")
        roots = SlicerRoots("windows", program_files=str(root / "ProgramFiles"))
    else:
        exports = root / "flatpak"
        exports.mkdir()
        (exports / "com.prusa3d.PrusaSlicer").write_text("", encoding="utf-8")
        roots = SlicerRoots("linux", flatpak_exports=(str(exports),))
    paths = StudioPaths.discover(root, assets=root / "Assets")
    fake = _FakeChecker()
    started: list[list[str]] = []
    app = StudioApp(
        paths,
        builds=BuildManager(runner=_fake_runner),
        checker=fake,  # type: ignore[arg-type]
        loader=lambda folder: None,
        slicer_roots=roots,
        slicer_start=started.append,
        engine_check=lambda: (True, "The design engine works."),
    )
    server = create_server(app, paths, ports=(0,))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    app.watcher.look_once()
    app.watcher.look_once()
    result = _Env(root, server, app, thread)
    result.started, result.checker = started, fake
    try:
        yield result
    finally:
        app.close()
        server.shutdown()
        server.server_close()


def test_read_routes(env: _Env) -> None:
    status, body, _ = env.ask("GET", "/api/identity")
    assert status == 200 and body["app"] == "shapein3d-studio" and body["port"] == env.server.port

    status, body, _ = env.ask("GET", "/api/overview?view=list")
    assert status == 200
    assert [p["pack"] for p in body["packs"]] == ["OB3_bad", "OB2_empty", "OB1_cup"]
    states = {p["pack"]: p["state"] for p in body["packs"]}
    assert states["OB1_cup"] == "passes" and states["OB2_empty"] == "no_design"
    assert body["skipped"]["folders"] == ["drafts"] and "drafts" in body["skipped"]["text"]
    assert body["welcome"]["show"] is True and body["settings"]["theme"] == "system"
    assert "decorations" not in body["settings"], "the Halloween decorations are always on: no setting"
    assert env.ask("GET", "/api/overview?view=object")[0] == 400
    assert env.ask("GET", "/api/overview?since=x")[0] == 400

    status, view, _ = env.ask("GET", "/api/packs/OB1_cup")
    assert status == 200 and view["state"] == "passes" and view["gate"]["holds"] is True
    assert view["version"]["number"] == 1 and len(view["checks"]) >= 1
    sha = view["version"]["sha256"]
    assert env.ask("GET", "/api/packs/OB1_cup/versions/1")[1]["old"] is False
    assert env.ask("GET", "/api/packs/OB1_cup/versions/9")[0] == 404

    deadline = time.monotonic() + 10
    while True:
        status, meshes, _ = env.ask("GET", f"/api/packs/OB1_cup/meshes/{sha}")
        if status != 202 or time.monotonic() > deadline:
            break
        time.sleep(0.1)
    assert status == 200 and meshes["parts"][0]["name"] == "cup"
    assert env.ask("GET", f"/api/packs/OB1_cup/meshes/{'0' * 64}")[0] == 404
    assert env.ask("GET", "/api/printers")[0] == 500
    assert env.ask("POST", "/api/identity")[0] == 405


def test_download_check_approve_and_slicer(env: _Env) -> None:
    status, data, headers = env.ask("GET", "/api/packs/OB1_cup/part.stl")
    assert status == 200 and data.startswith(b"solid") and "OB1_cup.stl" in headers["content-disposition"]
    status, body, _ = env.ask("GET", "/api/packs/OB3_bad/part.stl")
    assert status == 409 and body["error"]["code"] == "not_ready"

    assert env.ask("POST", "/api/packs/OB2_empty/check")[1]["error"]["code"] == "no_design"
    status, body, _ = env.ask("POST", "/api/packs/OB1_cup/check")
    assert status == 202 and body == {"checking": True} and len(env.checker.started) == 1

    sha = env.ask("GET", "/api/packs/OB1_cup")[1]["version"]["sha256"]
    assert env.ask("POST", "/api/packs/OB1_cup/approve", {"sha256": "0" * 64})[1]["error"]["code"] == "design_changed"
    assert env.ask("POST", "/api/packs/OB3_bad/approve", {"sha256": sha})[1]["error"]["code"] == "not_ready"
    status, body, _ = env.ask("POST", "/api/packs/OB1_cup/approve", {"sha256": sha})
    assert status == 200 and body == {"approved": True, "already": False, "version": 1}
    answers = json.loads((env.root / "packs" / "OB1_cup" / "answers.json").read_text(encoding="utf-8"))
    assert answers["answers"][-1]["stage"] == "checkpoint 2"
    env.app.watcher.look_once()
    assert env.ask("POST", "/api/packs/OB1_cup/approve", {"sha256": sha})[1]["already"] is True

    status, body, _ = env.ask("POST", "/api/packs/OB1_cup/open-in-slicer", {"slicer": "prusaslicer"})
    assert status == 200 and body == {"opening": "PrusaSlicer"} and env.started[0][-1].endswith("part.stl")
    assert env.ask("POST", "/api/packs/OB1_cup/open-in-slicer", {"slicer": "cura"})[1]["error"]["code"] == "no_such_slicer"


def test_settings_printer_and_stop(env: _Env) -> None:
    status, body, _ = env.ask("POST", "/api/settings", {"theme": "dark", "slicer": "prusaslicer"})
    assert status == 200 and body["theme"] == "dark" and body["slicer"] == "prusaslicer"
    assert env.ask("POST", "/api/settings", {"theme": "pink"})[1]["error"]["code"] == "bad_setting"
    assert env.ask("POST", "/api/settings", {"theme": "spooky"})[1]["error"]["code"] == "bad_setting"
    assert env.ask("POST", "/api/settings", {"other": 1})[0] == 400

    # The Halloween decorations are always on: the server no longer accepts a decorations setting.
    for value in (False, True, "off"):
        status, body, _ = env.ask("POST", "/api/settings", {"decorations": value})
        assert status == 400 and body["error"]["code"] == "bad_setting"
    status, body, _ = env.ask("POST", "/api/settings", {"theme": "dark", "decorations": False})
    assert status == 400, "a request that carries it changes nothing"
    assert "decorations" not in env.ask("GET", "/api/overview?view=list")[1]["settings"]

    # The header's Welcome checklist button: open, then close.
    status, body, _ = env.ask("POST", "/api/settings", {"welcome": {"reopened": True}})
    assert status == 200 and env.ask("GET", "/api/overview?view=list")[1]["welcome"]["show"] is True
    status, body, _ = env.ask("POST", "/api/settings", {"welcome": {"skipped": True, "reopened": False}})
    assert status == 200 and env.ask("GET", "/api/overview?view=list")[1]["welcome"]["show"] is False
    status, body, _ = env.ask("POST", "/api/settings", {"welcome": {"reopened": True}})
    assert env.ask("GET", "/api/overview?view=list")[1]["welcome"]["show"] is True, "it opens again after a close"

    status, body, _ = env.ask("POST", "/api/printer", {"choice": "unknown"})
    assert status == 200 and body["bed"] == [220, 220, 250]
    assert (env.root / "my_printer.json").is_file()
    assert env.ask("POST", "/api/printer", {"choice": "custom", "bed": [1, 1, 1], "nozzle": 0.4})[0] == 400

    status, body, _ = env.ask("POST", "/api/stop")
    assert status == 200 and body == {"stopping": True}
    env.thread.join(10)
    assert not env.thread.is_alive()
