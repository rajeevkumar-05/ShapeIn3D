"""The 3D view's page rules: what may sit over the view, the axis guide's clicks and colours, full screen, reduced
motion and the decorations never blocking a drag. The view itself runs in ``tests/js/studio_view3d.test.mjs``
(through test_studio_js.py). Offline, no API key.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

STUDIO_DIR = Path(__file__).resolve().parent.parent
ASSETS = STUDIO_DIR / "Assets"
CSS = (ASSETS / "studio.css").read_text(encoding="utf-8")
STUDIO_JS = (ASSETS / "studio.js").read_text(encoding="utf-8")
VIEW_JS = (ASSETS / "studio-view3d.js").read_text(encoding="utf-8")
PAGE = (STUDIO_DIR / "studio.html").read_text(encoding="utf-8")


def _rule(selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert match is not None, f"studio.css has no rule for {selector}"
    return match.group(1)


def test_the_view_holds_only_its_fallback_and_the_note_and_buttons_sit_under_it() -> None:
    assert (
        "ctx.viewHost = el('div', { class: 'view3d', attrs: { role: 'group', 'aria-label': '3D view of the object' } }, ctx.viewFallback);"
        in STUDIO_JS
    )
    assert "ctx.viewWrap = el('div', { class: 'view-wrap' }, ctx.viewHost, ctx.viewTools, ctx.viewNote);" in STUDIO_JS
    assert "createView(ctx.viewHost, { frame: ctx.viewWrap, toolbar: ctx.viewTools })" in STUDIO_JS
    assert ".view3d .view-note" not in CSS, "the Updating line no longer covers the view"
    # Inside .view3d the only positioned things are the axis guide and the full-screen button.
    positioned = re.findall(r"^\.view3d ([^{]+?)\s*\{[^}]*position:\s*absolute", CSS, re.MULTILINE)
    assert sorted(positioned) == [".axis-guide", ".view-full"]


def test_the_axis_guide_takes_clicks_only_on_its_ends() -> None:
    assert "pointer-events: none" in _rule(".view3d .axis-guide")
    assert "top: 0.25rem" in _rule(".view3d .axis-guide") and "right: 0.25rem" in _rule(".view3d .axis-guide")
    assert "pointer-events: visiblePainted" in _rule(".axis-guide .axis-end")
    assert "pointer-events: none" in _rule(".axis-guide .axis-end text")
    for axis, colour in (("x", "axis-x"), ("y", "axis-y"), ("z", "axis-z")):
        assert f"var(--{colour})" in _rule(f".axis-guide .axis-{axis}")


@pytest.mark.parametrize("block", [r"^:root \{(.*?)^\}", r'^:root\[data-theme="dark"\] \{(.*?)^\}'])
def test_x_is_red_y_green_z_blue_in_both_themes(block: str) -> None:
    found = re.search(block, CSS, re.DOTALL | re.MULTILINE)
    assert found is not None
    colours = dict(re.findall(r"--([a-z-]+):\s*#([0-9a-fA-F]{6})\s*;", found.group(1)))
    rgb = {axis: [int(colours[f"axis-{axis}"][i : i + 2], 16) for i in (0, 2, 4)] for axis in "xyz"}
    assert rgb["x"][0] > max(rgb["x"][1:]), "X red"
    assert rgb["y"][1] > max(rgb["y"][0], rgb["y"][2]), "Y green"
    assert rgb["z"][2] > max(rgb["z"][:2]), "Z blue"


def test_full_screen_fills_the_window_and_keeps_the_guide_and_the_buttons() -> None:
    full = _rule(".view-wrap.is-full")
    assert "position: fixed" in full and "inset: 0" in full and "z-index" in full
    assert "flex: 1 1 auto" in _rule(".view-wrap.is-full .view3d")
    assert "overflow: hidden" in _rule("body.view-expanded-open")
    assert "requestFullscreen" in VIEW_JS and "exitFullscreen" in VIEW_JS and "fullscreenchange" in VIEW_JS


def test_the_buttons_have_a_visible_focus_ring() -> None:
    assert "outline: 3px solid var(--accent)" in _rule(":focus-visible")
    assert "stroke-width: 3" in _rule(".axis-guide .axis-end:focus-visible circle")
    assert "outline-offset: -3px" in _rule(".view3d canvas:focus-visible"), "the canvas ring is drawn inside the view"


def test_the_decorations_never_block_a_drag_and_the_page_keeps_its_import_map() -> None:
    assert "pointer-events: none" in _rule(".logo, .spinner, .icon, .deco, .deco *")
    assert "fixed" not in _rule(".deco-band"), "the graves and pumpkins sit in a band after the content, not over it"
    assert PAGE.index('id="studio-main"') < PAGE.index("deco-band")
    assert '"three": "https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js"' in PAGE
    assert "import { OrbitControls } from 'three/addons/controls/OrbitControls.js';" in VIEW_JS


def test_the_grid_switch_looks_like_the_view_buttons_and_the_grid_keeps_its_depth_test() -> None:
    # The Grid button is a plain button in .view-tools, so it gets their size and the page's focus ring.
    assert "flex: 1 1 auto" in _rule(".view-tools button")
    assert "outline: 3px solid var(--accent)" in _rule(":focus-visible")
    assert "var(--accent)" in _rule('.view-tools button[aria-pressed="true"]')
    assert "'view-button view-grid'" in VIEW_JS and "aria-pressed" in VIEW_JS
    assert re.search(r"depthTest\s*[:=]\s*false", VIEW_JS) is None


def test_reduced_motion_turns_the_damping_off() -> None:
    assert "'(prefers-reduced-motion: reduce)'" in VIEW_JS
    assert "made.enableDamping = !(reducedQuery && reducedQuery.matches);" in VIEW_JS
