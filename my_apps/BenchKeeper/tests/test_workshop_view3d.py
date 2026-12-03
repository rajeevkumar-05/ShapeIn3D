"""The 3D view: runs ``tests/js/view3d.test.mjs`` (the view's camera, axis guide, view buttons, keyboard shortcuts and
full screen on a stand-in page with a stand-in three.js) and checks the view's page rules.

Offline: node talks to no server and no browser. The node part is skipped, with the reason, when node is not installed.
"""

from __future__ import annotations

import re
import shutil
import subprocess

import pytest
from conftest import WORKSHOP_DIR
from test_workshop_look import contrast

JS_DIR = WORKSHOP_DIR / "tests" / "js"
NODE = shutil.which("node")
CSS = (WORKSHOP_DIR / "Assets" / "workshop.css").read_text(encoding="utf-8")
VIEW_JS = (WORKSHOP_DIR / "Assets" / "workshop-view3d.js").read_text(encoding="utf-8")
PAGE_JS = (WORKSHOP_DIR / "Assets" / "workshop.js").read_text(encoding="utf-8")


@pytest.mark.skipif(NODE is None, reason="node is not installed, so the 3D view cannot be run without a browser")
def test_the_view_runs_against_a_stand_in_page_and_three_js() -> None:
    assert NODE is not None
    done = subprocess.run(
        [NODE, "--test", str(JS_DIR / "view3d.test.mjs")],
        cwd=JS_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        stdin=subprocess.DEVNULL,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]


def _block(selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert match is not None, f"workshop.css has no rule for {selector}"
    return match.group(1)


def _theme(name: str) -> dict[str, str]:
    pattern = {"light": r"^:root \{(.*?)^\}", "dark": r'^:root\[data-theme="dark"\] \{(.*?)^\}'}[name]
    block = re.search(pattern, CSS, re.DOTALL | re.MULTILINE)
    assert block is not None
    return dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6})\s*;", block.group(1)))


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_axis_guide_is_red_green_blue_with_readable_labels(theme: str) -> None:
    colours = _theme(theme)
    for axis in ("x", "y", "z"):
        assert contrast(colours["on-axis"].lower(), colours[f"axis-{axis}"].lower()) >= 4.5, (theme, axis)
    red, green, blue = (colours[f"axis-{axis}"].lower() for axis in ("x", "y", "z"))
    assert int(red[1:3], 16) > int(red[3:5], 16) and int(green[3:5], 16) > int(green[1:3], 16)
    assert int(blue[5:7], 16) > int(blue[1:3], 16)


def test_the_axis_guide_takes_clicks_only_on_its_ends_and_the_view_has_no_fog() -> None:
    assert "pointer-events: none" in _block(".view3d .axis-guide")
    assert "pointer-events: auto" in _block(".axis-guide .axis-end")
    assert "fog" not in CSS.lower() and "fog" not in PAGE_JS.lower()
    assert re.findall(r"\bfog\b", VIEW_JS, re.IGNORECASE) == ["fog"] and "scene.fog = null;" in VIEW_JS


def test_the_full_view_fills_the_window_and_keeps_its_buttons() -> None:
    full = _block(".view-wrap.is-full")
    assert "position: fixed" in full and "inset: 0" in full
    assert "flex: 1 1 auto" in _block(".view-wrap.is-full .view3d")
    assert "overflow: hidden" in _block("body.view-expanded-open")
    assert "ctx.viewWrap = el('div', { class: 'view-wrap' }, ctx.viewHost, ctx.viewTools, ctx.viewNote);" in PAGE_JS
    assert "createView(ctx.viewHost, { frame: ctx.viewWrap, toolbar: ctx.viewTools })" in PAGE_JS


def test_the_grid_switch_looks_like_the_view_buttons_and_the_grid_keeps_its_depth_test() -> None:
    # The Grid button is a plain button in .view-tools, so it gets their size and the page's focus ring.
    assert "flex: 1 1 auto" in _block(".view-tools button")
    assert "outline: 3px solid var(--accent)" in _block(":focus-visible")
    assert "var(--accent)" in _block('.view-tools button[aria-pressed="true"]')
    assert "'view-button view-grid'" in VIEW_JS and "aria-pressed" in VIEW_JS
    assert "'workshop-grid'" in VIEW_JS
    assert re.search(r"depthTest\s*[:=]\s*false", VIEW_JS) is None


def test_the_view_code_is_benchkeepers_own() -> None:
    assert "studio" not in VIEW_JS.lower() and "MoldAndMagic" not in VIEW_JS
    assert re.findall(r"""\bfrom\s+['"]([^'"]+)['"]""", VIEW_JS) == ["three", "three/addons/controls/OrbitControls.js"]
