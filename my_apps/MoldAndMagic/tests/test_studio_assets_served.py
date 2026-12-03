"""Every file the page, the style sheet and the scripts ask for is served, with the right Content-Type.

A real Mold & Magic server on a free port of 127.0.0.1 (offline, no API key). The references are read from
studio.html, studio.css and the scripts, so a drawing that is named but missing, misnamed or not allow-listed fails
here. The server also serves a file added to the Assets folder after it started: a reused Mold & Magic must show new
drawings without a restart.
"""

from __future__ import annotations

import http.client
import re
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from studio_paths import StudioPaths
from studio_server import ApiRequest, ApiResponse, StudioServer, create_server

STUDIO_DIR = Path(__file__).resolve().parent.parent
ASSETS = STUDIO_DIR / "Assets"
PAGE = STUDIO_DIR / "studio.html"

#: The Content-Type each kind of file must be served with.
EXPECTED_TYPES = {
    ".svg": "image/svg+xml",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}
IMAGE_SUFFIXES = (".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico")

ASSET_REF = re.compile(r"""/assets/([A-Za-z0-9_.-]+)""")
CSS_URL = re.compile(r"""url\(\s*["']?([^"')\s]+)["']?\s*\)""")
HTML_REF = re.compile(r"""\b(?:src|href)="([^"]+)\"""")


class _App:
    def handle(self, request: ApiRequest) -> ApiResponse:
        return ApiResponse(200, {"ok": True})


def _start(paths: StudioPaths) -> StudioServer:
    srv = create_server(_App(), paths, ports=(0,))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _stop(srv: StudioServer) -> None:
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def server() -> Iterator[StudioServer]:
    srv = _start(StudioPaths.discover())
    try:
        yield srv
    finally:
        _stop(srv)


def _get(srv: StudioServer, path: str) -> tuple[int, str, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    try:
        conn.request("GET", path, headers={"Host": f"127.0.0.1:{srv.port}"})
        resp = conn.getresponse()
        return resp.status, resp.getheader("Content-Type") or "", resp.read()
    finally:
        conn.close()


def _referenced_assets() -> dict[str, set[str]]:
    """Every ``/assets/<name>`` that studio.html, studio.css and the scripts name: name -> the files naming it."""
    found: dict[str, set[str]] = {}

    def add(name: str, where: str) -> None:
        found.setdefault(name, set()).add(where)

    for ref in HTML_REF.findall(PAGE.read_text(encoding="utf-8")):
        if ref.startswith("/assets/"):
            add(ref.removeprefix("/assets/"), "studio.html")
        else:
            assert ref.startswith(("https://", "/assets/")), f"studio.html names {ref}, which is not under /assets/"
    css = (ASSETS / "studio.css").read_text(encoding="utf-8")
    for ref in CSS_URL.findall(css):
        assert ref.startswith("/assets/"), f"studio.css asks for {ref}; every drawing must come from /assets/"
        add(ref.removeprefix("/assets/"), "studio.css")
    for script in sorted(ASSETS.glob("*.js")):
        for name in ASSET_REF.findall(script.read_text(encoding="utf-8")):
            add(name, script.name)
    return found


REFERENCED = _referenced_assets()


def test_the_page_and_the_style_sheet_name_every_halloween_drawing() -> None:
    names = set(REFERENCED)
    for drawing in ("wood.svg", "bat.svg", "spider.svg", "cobweb.svg", "graves.svg", "ground.svg", "pumpkin-trio.svg"):
        assert drawing in names, f"{drawing} is no longer referenced; update this list with the new drawings"
    assert "logo.svg" in names and "favicon.svg" in names


@pytest.mark.parametrize("name", sorted(REFERENCED))
def test_every_referenced_asset_is_served_with_its_content_type(server: StudioServer, name: str) -> None:
    where = ", ".join(sorted(REFERENCED[name]))
    assert (ASSETS / name).is_file(), f"{where} names /assets/{name}, but there is no such file"
    status, content_type, data = _get(server, f"/assets/{name}")
    assert status == 200, f"/assets/{name} (named by {where}) answered {status}"
    suffix = Path(name).suffix.lower()
    assert suffix in EXPECTED_TYPES, f"/assets/{name}: no Content-Type rule for {suffix} files"
    assert content_type == EXPECTED_TYPES[suffix], f"/assets/{name} came as {content_type}"
    assert data == (ASSETS / name).read_bytes()


@pytest.mark.parametrize("name", sorted(n for n in REFERENCED if n.lower().endswith(IMAGE_SUFFIXES)))
def test_every_referenced_drawing_is_a_valid_sized_svg(name: str) -> None:
    text = (ASSETS / name).read_text(encoding="utf-8")
    head = re.search(r"<svg\b[^>]*>", text)
    assert head is not None and text.lstrip().startswith("<svg"), f"{name} is not an SVG drawing"
    tag = head.group(0)
    assert 'xmlns="http://www.w3.org/2000/svg"' in tag, f"{name} has no SVG namespace, so a browser will not paint it"
    box = re.search(r'viewBox="([\d.\-\s]+)"', tag)
    assert box is not None, f"{name} has no viewBox"
    width, height = (float(v) for v in box.group(1).split()[2:4])
    assert width > 0 and height > 0, f"{name} has an empty viewBox"


def test_a_drawing_added_after_the_start_is_served(tmp_path: Path) -> None:
    """A reused Mold & Magic keeps running across changes; a new drawing must not answer 404 until a restart."""
    root = tmp_path / "repo"
    assets = tmp_path / "Assets"
    assets.mkdir()
    shutil.copy2(ASSETS / "studio.css", assets / "studio.css")
    (root / "packs").mkdir(parents=True)
    (root / ".venv" / "_logs").mkdir(parents=True)
    srv = _start(StudioPaths.discover(root, assets=assets))
    try:
        assert _get(srv, "/assets/late.svg")[0] == 404
        late = (ASSETS / "bat.svg").read_bytes()
        (assets / "late.svg").write_bytes(late)
        status, content_type, data = _get(srv, "/assets/late.svg")
        assert (status, content_type, data) == (200, "image/svg+xml", late)
        # The rule that admits a file is the same as at the start: nothing outside the pattern, no sub-folders.
        (assets / "Upper.svg").write_bytes(late)
        (assets / "late.py").write_text("import os\n", encoding="utf-8")
        (assets / "sub").mkdir()
        (assets / "sub" / "x.svg").write_bytes(late)
        for target in ("/assets/Upper.svg", "/assets/late.py", "/assets/sub", "/assets/sub/x.svg"):
            assert _get(srv, target)[0] == 404, target
    finally:
        _stop(srv)
