"""Static checks of the page: no markup injection, no style attributes, the import map and the asset names.

Offline, 127.0.0.1 only, no API key. Requirements 2.3, 2.5, 2.9 and 4.1.
"""

from __future__ import annotations

import http.client
import json
import re
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from studio_paths import StudioPaths
from studio_server import STATIC_NAME_RE, ApiRequest, ApiResponse, StudioServer, create_server

STUDIO_DIR = Path(__file__).resolve().parent.parent
ASSETS = STUDIO_DIR / "Assets"
PAGE = STUDIO_DIR / "studio.html"

FORBIDDEN = ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write")
STYLE_ATTRIBUTE_CALL = re.compile(r"""setAttribute\(\s*['"`]style['"`]""", re.IGNORECASE)
STYLE_ATTRIBUTE_TEXT = re.compile(r"""\sstyle\s*=""", re.IGNORECASE)
IMPORT_MAP = re.compile(r'<script type="importmap" nonce="([^"]*)">(.*?)</script>', re.DOTALL)


class _App:
    def handle(self, request: ApiRequest) -> ApiResponse:
        return ApiResponse(200, {"ok": True})


@pytest.fixture(scope="module")
def server() -> Iterator[StudioServer]:
    srv = create_server(_App(), StudioPaths.discover(), ports=(0,))
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()


def _get(srv: StudioServer, path: str) -> tuple[http.client.HTTPResponse, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    conn.request("GET", path, headers={"Host": f"127.0.0.1:{srv.port}"})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp, data


def _js_files() -> list[Path]:
    return sorted(ASSETS.glob("*.js"))


def test_the_page_scripts_exist() -> None:
    names = {path.name for path in _js_files()}
    assert {"studio.js", "studio-chat.js", "studio-view3d.js"} <= names


@pytest.mark.parametrize("path", _js_files(), ids=lambda p: p.name)
def test_scripts_never_write_markup(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    for name in FORBIDDEN:
        assert name not in text, f"{path.name} uses {name}"
    assert not STYLE_ATTRIBUTE_CALL.search(text), f"{path.name} sets a style attribute"
    assert "javascript:" not in text.lower(), f"{path.name} has a javascript: address"


def test_the_html_has_no_style_attribute() -> None:
    template = PAGE.read_text(encoding="utf-8")
    assert not STYLE_ATTRIBUTE_TEXT.search(template)
    assert "<style" not in template.lower()
    assert not re.search(r"\son[a-z]+\s*=", template, re.IGNORECASE), "inline event handlers are not allowed"


def test_served_page_names_three_and_carries_the_csp_nonce(server: StudioServer) -> None:
    resp, data = _get(server, "/")
    text = data.decode("utf-8")
    csp = resp.getheader("Content-Security-Policy") or ""
    assert resp.status == 200
    assert not STYLE_ATTRIBUTE_TEXT.search(text)
    nonce = csp.split("'nonce-")[1].split("'")[0]
    found = IMPORT_MAP.search(text)
    assert found is not None, "the page has no import map"
    assert found.group(1) == nonce
    imports = json.loads(found.group(2))["imports"]
    assert imports["three"] == "https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js"
    assert imports["three/addons/"] == "https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/"
    assert '<script type="module" src="/assets/studio.js"></script>' in text
    assert "{{" not in text


def test_every_asset_name_matches_the_static_pattern_and_is_served(server: StudioServer) -> None:
    files = [entry for entry in ASSETS.iterdir() if entry.is_file()]
    assert files
    for entry in files:
        assert STATIC_NAME_RE.fullmatch(entry.name), f"{entry.name} does not match the static file pattern"
        resp, data = _get(server, f"/assets/{entry.name}")
        assert resp.status == 200, entry.name
        assert data == entry.read_bytes()


def test_the_chat_picture_is_an_original_drawing() -> None:
    svg = (ASSETS / "kiro-chat.svg").read_text(encoding="utf-8")
    assert svg.lstrip().startswith("<svg")
    assert "<image" not in svg and "data:image" not in svg, "the picture must be drawn, not embedded"
    assert "Paste here" in svg and "Kiro's chat" in svg
    assert not STYLE_ATTRIBUTE_TEXT.search(svg.replace("<style", ""))
