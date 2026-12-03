"""The Dashboard summary cards, the searchable shelf table and the orange accent of BenchKeeper's page files.

The rendered cards, the search, the count line and the low-stock badge run in ``tests/js/dom_smoke.mjs`` (see
``test_workshop_page_dom.py``) and ``tests/js/summary_shelf.test.mjs`` (run here too). This file checks the style sheet
and the page files by reading them. Offline, no API key.
"""

from __future__ import annotations

import re
import shutil
import subprocess

import pytest
from conftest import WORKSHOP_DIR
from test_workshop_look import CSS_PATH, MIN_RATIO, _parse, _themes, contrast

HTML_PATH = WORKSHOP_DIR / "workshop.html"
JS_PATH = WORKSHOP_DIR / "Assets" / "workshop.js"
PURE_TESTS = WORKSHOP_DIR / "tests" / "js" / "summary_shelf.test.mjs"
NODE = shutil.which("node")
FILL = "#ff9533"


@pytest.fixture(scope="module")
def css_text() -> str:
    return CSS_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def themes(css_text: str) -> dict[str, dict[str, str]]:
    return _themes(_parse(css_text))


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_accent_ink_reads_on_every_background_it_is_used_on(themes: dict[str, dict[str, str]], theme: str) -> None:
    variables = themes[theme]
    for background in ("--bg", "--panel", "--notice-bg"):
        ratio = contrast(variables["--accent"], variables[background])
        assert ratio >= MIN_RATIO, (theme, background, ratio)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_light_orange_fill_carries_dark_text_in_both_themes(themes: dict[str, dict[str, str]], theme: str) -> None:
    variables = themes[theme]
    assert variables["--accent-fill"].lower() == FILL
    assert contrast(variables["--on-accent"], variables["--accent-fill"]) >= MIN_RATIO


def test_buttons_the_active_tab_and_the_card_edge_use_the_fill_and_the_focus_ring_uses_the_ink() -> None:
    rules = {(rule.selector, name): value for rule in _parse(CSS_PATH.read_text(encoding="utf-8")) for name, value in rule.declarations.items()}
    assert rules[("button.primary, .button.primary", "background")] == "var(--accent-fill)"
    assert rules[('.nav-link[aria-current="page"]', "background")] == "var(--accent-fill)"
    assert rules[(".summary-card::before", "background")] == "var(--accent-fill)"
    assert rules[(":focus-visible", "outline")] == "3px solid var(--accent)"


def test_the_four_summary_cards_sit_in_one_row_and_wrap_on_narrow_screens(css_text: str) -> None:
    assert re.search(r"\.summary-cards\s*\{[^}]*repeat\(4,", css_text)
    assert re.search(r"@media \(max-width: 899px\)\s*\{\s*\.summary-cards\s*\{[^}]*repeat\(2,", css_text)
    assert re.search(r"@media \(max-width: 479px\)\s*\{\s*\.summary-cards\s*\{[^}]*minmax\(0, 1fr\)\s*;", css_text)


def test_the_page_has_a_width_limit_and_one_spacing_and_type_scale(css_text: str) -> None:
    assert re.search(r"\.layout\s*\{[^}]*max-width:\s*var\(--page-max\)", css_text)
    for step in range(1, 7):
        assert f"--space-{step}:" in css_text
    for size in ("sm", "base", "lg", "xl", "2xl"):
        assert f"--text-{size}:" in css_text
    body = css_text.split("*, *::before", 1)[1]
    assert not re.findall(r"font-size:\s*[\d.]+rem", body), "font sizes come from the type scale"


def test_the_shelf_table_has_zebra_rows_right_aligned_numbers_and_a_badge(css_text: str) -> None:
    assert re.search(r"\.shelf-table tbody\.alt td\s*\{[^}]*background:\s*var\(--panel\)", css_text)
    assert re.search(r"\.data-table \.num\s*\{[^}]*text-align:\s*right", css_text)
    assert re.search(r"\.badge-low\s*\{[^}]*color:\s*var\(--cross\)", css_text)


def test_no_inline_styles_no_innerhtml_and_no_new_external_addresses() -> None:
    html = HTML_PATH.read_text(encoding="utf-8")
    script = JS_PATH.read_text(encoding="utf-8")
    css = CSS_PATH.read_text(encoding="utf-8")
    assert not re.search(r"\sstyle\s*=", html)
    assert "nonce=\"{{nonce}}\"" in html
    for forbidden in (r"\binnerHTML\b", r"\bouterHTML\b", r"\binsertAdjacentHTML\b", r"\.style\b", r"setAttribute\(\s*['\"]style"):
        assert not re.search(forbidden, script), forbidden
    assert not re.search(r"https?://|@import|url\(", css)
    assert re.findall(r"https?://[^\s'\"`)]+", html) == ["https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js", "https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/"]


def test_no_decorations_of_the_studio_are_in_the_page_files(css_text: str) -> None:
    for word in ("halloween", "pumpkin", "ghost", "bat", "spider", "cobweb"):
        assert not re.search(rf"\b{word}\b", css_text, re.IGNORECASE), word


@pytest.mark.skipif(NODE is None, reason="node is not installed, so the page script cannot be run without a browser")
def test_the_pure_card_and_search_functions_pass_under_node() -> None:
    assert NODE is not None
    done = subprocess.run(
        [NODE, "--test", str(PURE_TESTS)],
        cwd=WORKSHOP_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
