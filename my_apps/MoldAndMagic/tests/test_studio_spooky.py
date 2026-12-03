"""The Spooky (Kiroween) theme: contrast of its colours, the drawings, the default, and the plain-words rule.

Offline, no API key.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import studio_app
import studio_settings

STUDIO_DIR = Path(__file__).resolve().parent.parent
ASSETS = STUDIO_DIR / "Assets"
CSS = (ASSETS / "studio.css").read_text(encoding="utf-8")
PAGE = (STUDIO_DIR / "studio.html").read_text(encoding="utf-8")
STUDIO_JS = (ASSETS / "studio.js").read_text(encoding="utf-8")

AA = 4.5
DRAWINGS = ("favicon.svg", "logo.svg", "cobweb.svg", "bats.svg", "flame.svg")


def _spooky_colours() -> dict[str, str]:
    block = re.search(r':root\[data-theme="spooky"\]\s*\{(.*?)\}', CSS, re.DOTALL)
    assert block is not None, "studio.css has no Spooky colour block"
    found = dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6})\s*;", block.group(1)))
    assert found, "the Spooky block lists no colours"
    return found


def _luminance(colour: str) -> float:
    channels = []
    for start in (1, 3, 5):
        value = int(colour[start : start + 2], 16) / 255
        channels.append(value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4)
    red, green, blue = channels
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: str, second: str) -> float:
    high, low = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


#: Every text colour with every background it is drawn on.
TEXT_PAIRS = [
    ("text", "bg"), ("text", "panel"), ("text", "notice-bg"), ("text", "banner-bg"),
    ("muted", "bg"), ("muted", "panel"),
    ("accent", "bg"), ("accent", "panel"),
    ("on-accent", "accent"),
    ("tick", "bg"), ("tick", "panel"),
    ("cross", "bg"), ("cross", "panel"),
    ("dash", "bg"), ("dash", "panel"),
]


@pytest.mark.parametrize(("foreground", "background"), TEXT_PAIRS)
def test_spooky_text_pairs_reach_wcag_aa(foreground: str, background: str) -> None:
    colours = _spooky_colours()
    ratio = contrast(colours[foreground], colours[background])
    assert ratio >= AA, f"{foreground} on {background} is {ratio:.2f}:1"


def test_spooky_palette_is_what_was_asked_for() -> None:
    colours = _spooky_colours()
    red, green, blue = (int(colours["bg"][i : i + 2], 16) for i in (1, 3, 5))
    assert max(red, green, blue) < 48 and blue > green, "the background is near-black purple"
    accent = [int(colours["accent"][i : i + 2], 16) for i in (1, 3, 5)]
    assert accent[0] > 220 and 100 < accent[1] < 170 and accent[2] < 80, "pumpkin orange"
    tick = [int(colours["tick"][i : i + 2], 16) for i in (1, 3, 5)]
    assert tick[1] > tick[0] and tick[1] > tick[2], "passes are green"
    cross = [int(colours["cross"][i : i + 2], 16) for i in (1, 3, 5)]
    assert cross[0] > cross[1] + 60 and cross[0] > cross[2] + 60, "failures are red"


def test_contrast_helper_matches_known_values() -> None:
    assert contrast("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)


@pytest.mark.parametrize("name", DRAWINGS)
def test_drawings_are_small_original_svg_files(name: str) -> None:
    text = (ASSETS / name).read_text(encoding="utf-8")
    assert text.lstrip().startswith("<svg") and len(text) < 3000
    for banned in ("<image", "data:image", "<script", "<foreignObject", "<style", "href=\"http", "style="):
        assert banned not in text, f"{name} contains {banned}"


@pytest.mark.parametrize("name", ("logo.svg", "cobweb.svg", "bats.svg", "flame.svg"))
def test_decorative_drawings_are_hidden_from_assistive_technology(name: str) -> None:
    assert 'aria-hidden="true"' in (ASSETS / name).read_text(encoding="utf-8")


def test_the_header_drawings_are_decorative_and_do_not_catch_clicks() -> None:
    for drawing in ("logo.svg", "cobweb.svg"):
        tag = re.search(rf'<img[^>]*src="/assets/{drawing}"[^>]*>', PAGE)
        assert tag is not None, drawing
        assert 'alt=""' in tag.group(0) and 'aria-hidden="true"' in tag.group(0)
    assert 'href="/assets/favicon.svg"' in PAGE
    web = re.search(r':root\[data-theme="spooky"\] #studio-header > \.web\s*\{(.*?)\}', CSS, re.DOTALL)
    assert web is not None and "pointer-events: none" in web.group(1)
    assert "#studio-header > :not(.web) { position: relative; }" in CSS, "the header's content must paint above the web"


def test_the_empty_state_bats_are_decorative() -> None:
    line = next(row for row in STUDIO_JS.splitlines() if "/assets/bats.svg" in row)
    assert "alt: ''" in line and "'aria-hidden': 'true'" in line


def test_spooky_drawings_show_only_in_spooky() -> None:
    assert re.search(r"^\.deco \{ display: none; \}", CSS, re.MULTILINE)
    assert ':root[data-theme="spooky"] .deco { display: block; }' in CSS


def test_the_flame_stands_still_under_reduced_motion() -> None:
    reduced = re.search(r"@media \(prefers-reduced-motion: reduce\) \{\s*:root\[data-theme=\"spooky\"\] \.spinner \{([^}]*)\}", CSS)
    assert reduced is not None and "animation: none" in reduced.group(1)
    assert "flame.svg" in CSS and "studio-flicker" in CSS


def test_the_theme_switch_lists_four_themes_in_order() -> None:
    block = re.search(r"export const THEMES = \[(.*?)\];", STUDIO_JS, re.DOTALL)
    assert block is not None
    assert re.findall(r"\['(\w+)', '(\w+)'\]", block.group(1)) == [
        ("system", "System"), ("light", "Light"), ("dark", "Dark"), ("spooky", "Spooky"),
    ]
    assert "theme: 'spooky'" in STUDIO_JS


def test_spooky_is_a_theme_the_server_accepts() -> None:
    assert "spooky" in studio_app.THEMES and "spooky" in studio_settings._THEMES


def test_new_people_get_spooky_and_saved_choices_win() -> None:
    view = studio_app.StudioApp._settings_view
    assert view({}, {})["theme"] == "spooky"
    assert view({"theme": "bogus"}, {})["theme"] == "spooky"
    for saved in ("system", "light", "dark", "spooky"):
        assert view({"theme": saved}, {})["theme"] == saved


def test_spooky_wording_is_short_and_leaves_checks_alone() -> None:
    block = re.search(r"export const SPOOKY_TEXT = \{(.*?)\n\};", STUDIO_JS, re.DOTALL)
    assert block is not None
    texts = re.findall(r"^\s*\w+: '([^']*)',", block.group(1), re.MULTILINE)
    assert texts and all(len(text) <= 80 for text in texts)
    assert "No creations yet. Make something new to cast your first spell." in texts
    keys = re.findall(r"^\s*(\w+): '", block.group(1), re.MULTILINE)
    assert not {"pass", "passes", "fail", "fails", "finding", "findings", "error"} & {key.lower() for key in keys}
