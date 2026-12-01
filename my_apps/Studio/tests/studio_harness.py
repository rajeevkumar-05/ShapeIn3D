"""Shared helpers of the route tests: temporary packs, a StudioApp with fakes, and a real server on port 0.

Offline: 127.0.0.1 only, no API key. Not a test file (no ``test_`` prefix).
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from studio_app import StudioApp
from studio_builds import BuildManager
from studio_paths import StudioPaths, pack_dir, split_target
from studio_runner import CapturedResult
from studio_server import ApiRequest, ApiResponse, StudioServer, create_server
from studio_slicers import SlicerRoots

DESIGN = b'{"name": "cup", "parts": []}\n'
SECOND = 1_000_000_000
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
PASSES_TEXT = "PASSES EVERY CHECK\n"
FAILS_TEXT = "FAILS: 1 findings\nmin_wall: wall too thin\n"


def fake_runner(args: Any, **kwargs: Any) -> CapturedResult:
    return CapturedResult(0, json.dumps(BUILD_DOCUMENT).encode("utf-8"), b"", False)


class FakeChecker:
    """Stands in for the CheckRunner: records the packs it was asked to check and starts nothing."""

    def __init__(self) -> None:
        self.started: list[Path] = []

    def is_running(self, pack: str) -> bool:
        return False

    def run_check(self, pack: Path, on_end: Callable[..., None] | None = None) -> threading.Thread:
        self.started.append(pack)
        thread = threading.Thread(target=lambda: None)
        thread.start()
        return thread


def write_pack(
    root: Path,
    name: str,
    *,
    design: bytes | None = DESIGN,
    design_age_s: int = 100,
    report: str | None = None,
    report_delta_s: int = 2,
    stl: str | None = None,
    stl_delta_s: int = 2,
    answers: bytes | None = b'{\n  "object": "A cup",\n  "answers": []\n}\n',
    notes: bytes | None = b"# Notes\n",
) -> Path:
    """Make ``packs/<name>``. File times are set from the design's: ``design_age_s`` before now, the others by delta."""
    folder = root / "packs" / name
    folder.mkdir(parents=True, exist_ok=True)
    base = time.time_ns() - design_age_s * SECOND
    if design is not None:
        (folder / "design.json").write_bytes(design)
        os.utime(folder / "design.json", ns=(base, base))
    if answers is not None:
        (folder / "answers.json").write_bytes(answers)
    if notes is not None:
        (folder / "notes.md").write_bytes(notes)
    if report is not None:
        (folder / "report.txt").write_text(report, encoding="utf-8")
        stamp = base + report_delta_s * SECOND
        os.utime(folder / "report.txt", ns=(stamp, stamp))
    if stl is not None:
        (folder / stl).write_text("solid x\nendsolid x\n", encoding="utf-8")
        stamp = base + stl_delta_s * SECOND
        os.utime(folder / stl, ns=(stamp, stamp))
    return folder


def stand_in_slicers(root: Path) -> SlicerRoots:
    """A stand-in PrusaSlicer for this system, under ``root``."""
    if os.name == "nt":
        program = root / "ProgramFiles" / "Prusa3D" / "PrusaSlicer"
        program.mkdir(parents=True, exist_ok=True)
        (program / "prusa-slicer.exe").write_text("", encoding="utf-8")
        return SlicerRoots("windows", program_files=str(root / "ProgramFiles"))
    exports = root / "flatpak"
    exports.mkdir(parents=True, exist_ok=True)
    (exports / "com.prusa3d.PrusaSlicer").write_text("", encoding="utf-8")
    return SlicerRoots("linux", flatpak_exports=(str(exports),))


def make_paths(root: Path) -> StudioPaths:
    (root / "Assets").mkdir(parents=True, exist_ok=True)
    asset = root / "Assets" / "studio.js"
    if not asset.exists():
        asset.write_text("// js", encoding="utf-8")
    (root / "packs").mkdir(exist_ok=True)
    (root / ".venv" / "_logs").mkdir(parents=True, exist_ok=True)
    return StudioPaths.discover(root, assets=root / "Assets")


def make_app(
    root: Path,
    *,
    loader: Callable[[Path], object] | None = None,
    builds: BuildManager | None = None,
    checker: Any = None,
    slicer_roots: SlicerRoots | None = None,
    slicer_start: Callable[[list[str]], None] | None = None,
    real_checker: bool = False,
) -> tuple[StudioApp, StudioPaths, list[list[str]]]:
    """A StudioApp with fakes (a fake build runner, check runner and engine check). Returns the slicer starts too."""
    paths = make_paths(root)
    started: list[list[str]] = []
    options: dict[str, Any] = {}
    if not real_checker:
        options["checker"] = checker or FakeChecker()
    app = StudioApp(
        paths,
        builds=builds or BuildManager(runner=fake_runner),
        loader=loader or (lambda folder: None),
        slicer_roots=slicer_roots if slicer_roots is not None else stand_in_slicers(root),
        slicer_start=slicer_start or started.append,
        engine_check=lambda: (True, "The design engine works."),
        **options,
    )
    return app, paths, started


def settle(app: StudioApp) -> None:
    """Two looks of the watcher: the first sets the baseline, the second records the History."""
    app.watcher.look_once()
    app.watcher.look_once()


def call(
    app: StudioApp,
    paths: StudioPaths,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
) -> ApiResponse:
    """Call ``app.handle`` without HTTP, as the server would after its gate."""
    target, _, query = path.partition("?")
    segments = split_target(target)
    assert segments is not None
    from urllib.parse import parse_qs

    pack = segments[2] if len(segments) > 2 and segments[1] == "packs" else None
    folder = pack_dir(paths, pack) if pack is not None else None
    server = SimpleNamespace(instance="test-instance", port=1, system="windows", request_shutdown=lambda: None)
    request = ApiRequest(
        method, segments, parse_qs(query, keep_blank_values=True), body, pack, folder, server  # type: ignore[arg-type]
    )
    return app.handle(request)


class Env:
    """A running server with its app, and a small HTTP client."""

    def __init__(self, server: StudioServer, app: StudioApp, paths: StudioPaths, thread: threading.Thread) -> None:
        self.server, self.app, self.paths, self.thread = server, app, paths, thread

    @property
    def port(self) -> int:
        return self.server.port

    def ask(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, Any, dict[str, str]]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        head = {"Host": f"127.0.0.1:{self.port}"}
        data = None
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            head.update(
                {
                    "Origin": f"http://127.0.0.1:{self.port}",
                    "X-Studio-Token": self.server.token,
                    "Content-Type": "application/json",
                }
            )
            data = json.dumps(body or {}).encode("utf-8")
        head.update(headers or {})
        conn.request(method, path, body=data, headers=head)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        content_type = resp.getheader("Content-Type") or ""
        parsed: Any = raw
        if content_type.startswith("application/json") and raw:
            parsed = json.loads(raw)
        return resp.status, parsed, {k.lower(): v for k, v in resp.getheaders()}

    def raw_get(self, target: str) -> tuple[int, bytes]:
        """Send ``GET <target>`` as written (no client-side clean-up). Status 0 when the server sent nothing."""
        request = f"GET {target} HTTP/1.0\r\nHost: 127.0.0.1:{self.port}\r\n\r\n".encode("latin-1", "replace")
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(request)
            data = b""
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                data += chunk
        head, _, body = data.partition(b"\r\n\r\n")
        parts = head.split(b" ", 2)
        status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
        return status, body

    def close(self) -> None:
        self.app.close()
        self.server.shutdown()
        self.server.server_close()


@contextmanager
def running(root: Path, **options: Any) -> Iterator[Env]:
    """A real server on port 0 over ``root`` (its packs must be written first), with the watcher looked at twice."""
    app, paths, started = make_app(root, **options)
    server = create_server(app, paths, ports=(0,))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settle(app)
    env = Env(server, app, paths, thread)
    env.started = started  # type: ignore[attr-defined]
    try:
        yield env
    finally:
        env.close()
