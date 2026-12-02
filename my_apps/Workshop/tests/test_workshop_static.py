"""The page's static rules (Requirements 2.7, 2.8 and 17.4): no way to run text as code or markup, one external script
source, the right Content-Security-Policy, and every element the script looks up exists. Offline, no API key.
"""

from __future__ import annotations

import http.client
import re
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
import workshop_server as ws
from conftest import WORKSHOP_DIR
from workshop_paths import WorkshopPaths

PAGE = WORKSHOP_DIR / "workshop.html"
THREE_BASE = "https://cdn.jsdelivr.net/npm/three@0.160.0/"
FORBIDDEN = {
    "innerHTML": r"\binnerHTML\b",
    "outerHTML": r"\bouterHTML\b",
    "insertAdjacentHTML": r"\binsertAdjacentHTML\b",
    "document.write": r"\bdocument\s*\.\s*write(ln)?\b",
    "eval": r"\beval\b",
    "exec": r"\bexec\b",
    "new Function": r"\bnew\s+Function\b",
}


#: Folders of Packs and Photos: their ``preview.html`` files are written by the Check_Command, not by the page's author.
MADE_AT_RUN_TIME = {"examples", "tools", "parts", "photos"}


def page_files() -> list[Path]:
    """Every .js and .html file of the app outside its tests and its Packs (the page, the page script and the 3D view)."""
    found = [
        path
        for path in WORKSHOP_DIR.rglob("*")
        if path.suffix in {".js", ".html"}
        and "tests" not in path.relative_to(WORKSHOP_DIR).parts
        and path.relative_to(WORKSHOP_DIR).parts[0] not in MADE_AT_RUN_TIME
    ]
    return sorted(found, key=lambda path: path.name)


def script_text() -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in page_files()}


def test_the_files_under_test_are_the_page_and_its_three_scripts() -> None:
    assert [p.name for p in page_files()] == ["workshop-chat.js", "workshop-view3d.js", "workshop.html", "workshop.js"]


@pytest.mark.parametrize("name", sorted(FORBIDDEN))
def test_no_way_to_run_text_as_code_or_markup(name: str) -> None:
    hits = [file for file, text in script_text().items() if re.search(FORBIDDEN[name], text)]
    assert not hits, f"{name} found in {hits}"


def test_the_only_external_script_is_three_js_0_160_0_from_jsdelivr() -> None:
    page = PAGE.read_text(encoding="utf-8")
    tags = re.findall(r"<script\b[^>]*>", page)
    assert tags, "the page has its scripts"
    for tag in tags:
        source = re.search(r'\bsrc="([^"]*)"', tag)
        if source:
            assert source.group(1).startswith("/assets/"), tag
        else:
            assert 'type="importmap"' in tag and 'nonce="{{nonce}}"' in tag, tag
    assert re.search(r'<script type="module" src="/assets/workshop\.js"></script>', page)
    # Every absolute address in the page and the scripts is the three.js 0.160.0 build on cdn.jsdelivr.net.
    for name, text in script_text().items():
        for url in re.findall(r"https?://[^\s\"'`<>)]+", text):
            assert url.startswith(THREE_BASE), (name, url)
    imports = re.search(r'<script type="importmap"[^>]*>(.*?)</script>', page, flags=re.DOTALL)
    assert imports
    assert set(re.findall(r'"(three[^"]*)"', imports.group(1))) == {"three", "three/addons/"}
    assert len(re.findall(r"https://[^\s\"']+", imports.group(1))) == 2


def test_the_scripts_import_only_three_or_the_apps_own_file() -> None:
    allowed = re.compile(r"three|three/addons/[\w/.-]+\.js|/assets/workshop-view3d\.js|/assets/workshop-chat\.js")
    for name, text in script_text().items():
        if not name.endswith(".js"):
            continue
        specifiers = re.findall(r"""\bfrom\s+['"]([^'"]+)['"]""", text)
        specifiers += re.findall(r"""\bimport\s*\(\s*['"]([^'"]+)['"]""", text)
        specifiers += re.findall(r"""^import\s+['"]([^'"]+)['"]""", text, flags=re.MULTILINE)
        for specifier in specifiers:
            assert allowed.fullmatch(specifier), (name, specifier)
    assert (WORKSHOP_DIR / "Assets" / "workshop-view3d.js").is_file()
    assert (WORKSHOP_DIR / "Assets" / "workshop-chat.js").is_file()


def test_the_chat_script_is_loaded_by_the_page_script_and_imports_nothing() -> None:
    page = PAGE.read_text(encoding="utf-8")
    assert '<link rel="modulepreload" href="/assets/workshop-chat.js">' in page
    texts = script_text()
    assert "import('/assets/workshop-chat.js')" in texts["workshop.js"]
    chat = texts["workshop-chat.js"]
    assert not re.search(r"""\bimport\s*[({'"]|\bfrom\s+['"]""", chat), "the chat script gets everything from init(context)"
    assert re.search(r"export function init\(ctx\)", chat)

def test_the_page_has_no_inline_script_or_style_or_event_attributes() -> None:
    page = PAGE.read_text(encoding="utf-8")
    assert not re.search(r"<style\b", page)
    assert not re.search(r"\sstyle\s*=", page)
    assert not re.search(r"\son[a-z]+\s*=", page)
    assert not re.search(r"javascript:", page, flags=re.IGNORECASE)
    for name, text in script_text().items():
        if name.endswith(".js"):
            assert not re.search(r"""setAttribute\(\s*['"]style['"]""", text), name
            assert "javascript:" not in text.lower(), name


# --- the Content-Security-Policy ------------------------------------------------------------------------------------


def directives(policy: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for part in policy.split(";"):
        words = part.split()
        if words:
            found[words[0]] = words[1:]
    return found


def check_policy(policy: str, nonce: str) -> None:
    found = directives(policy)
    assert found["default-src"] == ["'none'"]
    assert found["script-src"] == ["'self'", f"'nonce-{nonce}'", THREE_BASE]
    assert found["style-src"] == ["'self'"]
    assert found["img-src"] == ["'self'"]
    assert found["connect-src"] == ["'self'"]
    assert found["frame-ancestors"] == ["'none'"]
    assert found["base-uri"] == ["'none'"]
    assert found["form-action"] == ["'none'"]
    assert "unsafe" not in policy


def test_the_policy_allows_only_itself_one_nonce_and_three_js() -> None:
    check_policy(ws.content_security_policy("abc123"), "abc123")


@pytest.fixture
def server(temp_repo: Path) -> Iterator[ws.WorkshopServer]:
    paths = WorkshopPaths.discover(temp_repo)
    (paths.assets / "workshop.css").write_text("/* css */", encoding="utf-8")

    class App:
        def handle(self, request: ws.ApiRequest) -> ws.ApiResponse:
            return ws.ApiResponse(200, {})

    srv = ws.create_server(App(), paths, port=0, page_path=PAGE)
    threading.Thread(target=lambda: srv.serve_forever(0.01), daemon=True).start()
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()


def get(srv: ws.WorkshopServer, path: str) -> tuple[http.client.HTTPResponse, str]:
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    conn.request("GET", path, headers={"Host": f"127.0.0.1:{srv.port}"})
    response = conn.getresponse()
    text = response.read().decode("utf-8")
    conn.close()
    return response, text


def test_the_page_and_the_assets_are_served_with_the_policy(server: ws.WorkshopServer) -> None:
    page, text = get(server, "/")
    policy = page.getheader("Content-Security-Policy") or ""
    nonce = policy.split("'nonce-")[1].split("'")[0]
    check_policy(policy, nonce)
    assert f'<script type="importmap" nonce="{nonce}">' in text
    assert f'content="{server.token}"' in text
    assert page.getheader("X-Frame-Options") == "DENY"
    assert page.getheader("X-Content-Type-Options") == "nosniff"
    asset, _ = get(server, "/assets/workshop.css")
    other = asset.getheader("Content-Security-Policy") or ""
    check_policy(other, other.split("'nonce-")[1].split("'")[0])


# --- every element id the script looks up ---------------------------------------------------------------------------


def test_every_element_id_the_script_looks_up_exists_or_is_created_by_it() -> None:
    page = PAGE.read_text(encoding="utf-8")
    script = (WORKSHOP_DIR / "Assets" / "workshop.js").read_text(encoding="utf-8")
    on_page = set(re.findall(r'\bid="([^"{]+)"', page))
    created = set(re.findall(r"""\bid:\s*'([\w-]+)'""", script)) | set(re.findall(r"""\.id\s*=\s*'([\w-]+)'""", script))
    looked_up = set(re.findall(r"""getElementById\(\s*['"]([\w-]+)['"]\s*\)""", script))
    looked_up |= set(re.findall(r"""querySelector(?:All)?\(\s*['"]#([\w-]+)['"]""", script))
    assert {"workshop-main", "side-nav", "menu-button", "notice", "banner", "next-step"} <= looked_up
    missing = looked_up - on_page - created
    assert not missing, f"the script looks up {sorted(missing)}, which are in neither workshop.html nor made by the script"
    # The other direction for what the page itself points at.
    for target in re.findall(r'aria-controls="([\w-]+)"', page):
        assert target in on_page, target
    assert not any(not re.fullmatch(r"[\w-]+", n) for n in on_page)
