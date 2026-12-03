"""The Halloween look: contrast in Light and Dark, the drawings, the decorations (always on) and their rules, the
theme settings (a saved Spooky is read as Dark, a saved decorations value is ignored) and the plain-words rule.

Offline, no API key.
"""

from __future__ import annotations

import json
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
VIEW_JS = (ASSETS / "studio-view3d.js").read_text(encoding="utf-8")

AA = 4.5
DRAWINGS = (
    "favicon.svg", "logo.svg", "cobweb.svg", "bats.svg", "flame.svg", "ghost.svg", "pumpkins-day.svg",
    "pumpkins-night.svg", "sun.svg", "moon.svg", "wand.svg", "bandage.svg", "sparkle.svg",
)
THEME_BLOCKS = {
    "light": r"^:root \{(.*?)^\}",
    "dark": r'^:root\[data-theme="dark"\] \{(.*?)^\}',
    "system-dark": r'^  :root:not\(\[data-theme="light"\]\) \{(.*?)^  \}',
}


def _colours(theme: str) -> dict[str, str]:
    block = re.search(THEME_BLOCKS[theme], CSS, re.DOTALL | re.MULTILINE)
    assert block is not None, f"studio.css has no {theme} colour block"
    found = dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6})\s*;", block.group(1)))
    assert found, f"the {theme} block lists no colours"
    return found


def _rgb(colour: str) -> tuple[int, int, int]:
    return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)


def _luminance(colour: str) -> float:
    channels = []
    for value in _rgb(colour):
        part = value / 255
        channels.append(part / 12.92 if part <= 0.03928 else ((part + 0.055) / 1.055) ** 2.4)
    red, green, blue = channels
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: str, second: str) -> float:
    high, low = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _rule(selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert match is not None, f"studio.css has no rule for {selector}"
    return match.group(1)


def _media(query: str) -> str:
    match = re.search(re.escape(f"@media {query} {{") + r"(.*?)^\}", CSS, re.DOTALL | re.MULTILINE)
    assert match is not None, f"studio.css has no @media {query}"
    return match.group(1)


# --- Colours ---------------------------------------------------------------------------------------------------------

#: Every text colour with every background it is drawn on (accent on notice-bg: the open Welcome checklist button;
#: on-axis on the axis colours: the X, Y and Z labels of the 3D view's axis guide).
TEXT_PAIRS = [
    ("on-axis", "axis-x"), ("on-axis", "axis-y"), ("on-axis", "axis-z"),
    ("text", "bg"), ("text", "panel"), ("text", "notice-bg"), ("text", "banner-bg"), ("text", "view-bg"),
    ("muted", "bg"), ("muted", "panel"), ("muted", "view-bg"),
    ("accent", "bg"), ("accent", "panel"), ("accent", "notice-bg"),
    ("on-accent", "accent"),
    ("witch", "bg"), ("witch", "panel"),
    ("tick", "bg"), ("tick", "panel"),
    ("cross", "bg"), ("cross", "panel"),
    ("dash", "bg"), ("dash", "panel"),
]


@pytest.mark.parametrize("theme", ("light", "dark"))
@pytest.mark.parametrize(("foreground", "background"), TEXT_PAIRS)
def test_text_pairs_reach_wcag_aa_in_both_themes(theme: str, foreground: str, background: str) -> None:
    colours = _colours(theme)
    ratio = contrast(colours[foreground], colours[background])
    assert ratio >= AA, f"{theme}: {foreground} on {background} is {ratio:.2f}:1"


def test_system_dark_uses_the_same_colours_as_dark() -> None:
    assert _colours("system-dark") == _colours("dark")
    system = re.search(THEME_BLOCKS["system-dark"], CSS, re.DOTALL | re.MULTILINE)
    dark = re.search(THEME_BLOCKS["dark"], CSS, re.DOTALL | re.MULTILINE)
    assert system is not None and dark is not None
    def lines(text: str) -> list[str]:
        return [line.strip() for line in text.splitlines()]

    assert lines(system.group(1)) == lines(dark.group(1))


def test_only_light_and_dark_have_colours() -> None:
    assert "spooky" not in CSS.lower()
    assert set(re.findall(r'data-theme="(\w+)"', CSS)) == {"light", "dark"}


def test_dark_is_a_moonlit_night_with_pumpkin_orange() -> None:
    colours = _colours("dark")
    red, green, blue = _rgb(colours["bg"])
    assert max(red, green, blue) < 48 and blue > red and blue > green, "deep navy"
    accent = _rgb(colours["accent"])
    assert accent[0] > 220 and 100 < accent[1] < 170 and accent[2] < 80, "pumpkin orange"
    witch = _rgb(colours["witch"])
    assert witch[2] > witch[1] and witch[0] > witch[1], "witch purple"


def test_light_is_autumn_parchment_with_orange_and_brown() -> None:
    colours = _colours("light")
    red, green, blue = _rgb(colours["bg"])
    assert min(red, green, blue) > 220 and red >= green > blue, "warm off-white"
    accent = _rgb(colours["accent"])
    assert accent[0] > 130 and accent[0] > 2 * accent[1] and accent[2] < 40, "burnt pumpkin orange"
    text = _rgb(colours["text"])
    assert text[0] > text[1] > text[2] and max(text) < 80, "dark brown text"
    pumpkin = _rgb(_colours("light")["pumpkin"])
    assert pumpkin[0] > 200 and 90 < pumpkin[1] < 150, "the decorations' pumpkin orange"


@pytest.mark.parametrize("theme", ("light", "dark"))
def test_both_themes_name_their_pumpkins(theme: str) -> None:
    block = re.search(THEME_BLOCKS[theme], CSS, re.DOTALL | re.MULTILINE)
    assert block is not None
    expected = "pumpkins-night.svg" if theme == "dark" else "pumpkins-day.svg"
    assert f'--pumpkins: url("/assets/{expected}");' in block.group(1)


def test_contrast_helper_matches_known_values() -> None:
    assert contrast("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)


def test_only_system_fonts() -> None:
    assert "@font-face" not in CSS and "@import" not in CSS
    assert re.findall(r"font-family:\s*([^;]+);", CSS) == ["var(--font)"]


# --- Drawings --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", DRAWINGS)
def test_drawings_are_small_original_svg_files(name: str) -> None:
    text = (ASSETS / name).read_text(encoding="utf-8")
    assert text.lstrip().startswith("<svg") and len(text) < 3000
    for banned in ("<image", "data:image", "<script", "<foreignObject", "<style", 'href="http', "style=", "<text"):
        assert banned not in text, f"{name} contains {banned}"


@pytest.mark.parametrize("name", [n for n in DRAWINGS if n != "favicon.svg"])
def test_decorative_drawings_are_hidden_from_assistive_technology(name: str) -> None:
    assert 'aria-hidden="true"' in (ASSETS / name).read_text(encoding="utf-8")


def test_the_night_pumpkins_have_one_glowing_face_and_the_day_ones_a_faint_face() -> None:
    night = (ASSETS / "pumpkins-night.svg").read_text(encoding="utf-8")
    day = (ASSETS / "pumpkins-day.svg").read_text(encoding="utf-8")
    assert night.count("<ellipse") == 3 and day.count("<ellipse") == 3, "three pumpkins"
    assert len(set(re.findall(r'rx="(\d+)"', night))) == 3, "of different sizes"
    assert "feGaussianBlur" in night and night.count('filter="url(#glow)"') == 1
    assert "filter" not in day and 'opacity="0.75"' in day


def test_the_ghost_is_a_sheet_with_two_eye_holes() -> None:
    ghost = (ASSETS / "ghost.svg").read_text(encoding="utf-8")
    assert ghost.count("<ellipse") == 2 and 'fill="#ffffff"' in ghost
    assert ghost.count("Q") >= 3, "a wavy bottom hem"


# --- The page: decorations are aria-hidden, take no clicks and sit behind the content -------------------------------


def test_the_header_drawings_are_decorative() -> None:
    for drawing in ("logo.svg", "cobweb.svg", "bats.svg"):
        tag = re.search(rf'<img[^>]*src="/assets/{drawing}"[^>]*>', PAGE)
        assert tag is not None, drawing
        assert 'alt=""' in tag.group(0)
    assert re.search(r'<img class="logo" id="studio-logo"[^>]*aria-hidden="true"', PAGE), "the lantern is always on"
    assert 'href="/assets/favicon.svg"' in PAGE and not (ASSETS / "favicon-classic.svg").exists()


def test_every_decoration_in_the_page_and_the_script_is_aria_hidden() -> None:
    page_tags = re.findall(r'<[a-z]+ class="deco[ "][^>]*>', PAGE)
    assert len(page_tags) == 3, page_tags  # the window layer, the cobweb and the bats
    for tag in page_tags:
        assert 'aria-hidden="true"' in tag, tag
    script_lines = [line for line in STUDIO_JS.splitlines() if "class: 'deco " in line]
    assert len(script_lines) == 3, script_lines  # the empty-list ghost, the sparkle and the failure ghost
    for line in script_lines:
        assert "'aria-hidden': 'true'" in line, line


def test_the_window_layer_holds_pumpkins_in_both_corners_and_three_ghosts() -> None:
    layer = re.search(r'<div class="deco deco-layer" aria-hidden="true">(.*?)</div>', PAGE, re.DOTALL)
    assert layer is not None
    assert re.findall(r'<span class="pumpkins (left|right)"></span>', layer.group(1)) == ["left", "right"]
    assert re.findall(r'<span class="ghost (g\d)"></span>', layer.group(1)) == ["g1", "g2", "g3"]
    assert PAGE.index("deco-layer") < PAGE.index("<header"), "the layer comes first"


def test_nothing_decorative_receives_pointer_events() -> None:
    assert "pointer-events: none" in _rule(".logo, .spinner, .icon, .deco, .deco *")
    assert "pointer-events: auto" not in CSS


def test_decorations_are_always_shown_and_have_no_switch() -> None:
    for name, text in (("studio.css", CSS), ("studio.js", STUDIO_JS), ("studio.html", PAGE)):
        assert "data-deco" not in text, name
        assert "deco-toggle" not in text, name
    assert "'Halloween decorations'" not in STUDIO_JS, "no button with that label"
    assert not re.search(r"(^|[\s,}])\.deco\s*\{[^}]*display:\s*none", CSS), "nothing hides the decorations"
    for removed in ("decorationsOn", "applyDecorations", "DEFAULT_DECORATIONS", "DECORATIONS_LABEL", "decorations:"):
        assert removed not in STUDIO_JS, removed
    # The Halloween words and drawings that came with the switch are always on too.
    assert "export function friendly(key, plain)" in STUDIO_JS
    assert "export function fixCountText(count)" in STUDIO_JS


def test_the_window_layer_sits_behind_the_page_content() -> None:
    layer = _rule(".deco-layer")
    assert "position: fixed" in layer and "inset: 0" in layer and "z-index: -1" in layer
    assert re.search(r"\.pumpkins\.left \{ left: 4px; \}", CSS)
    assert re.search(r"\.pumpkins\.right \{ right: 4px;", CSS)
    assert "bottom: 0" in _rule(".deco-layer .pumpkins")


def test_ghosts_float_only_in_free_side_margins_and_hide_below_900px() -> None:
    wide = _media("(min-width: 900px)")
    margin = re.search(r"\.page \{ padding-left: (\d+)px; padding-right: (\d+)px; \}", wide)
    assert margin is not None
    free = min(int(margin.group(1)), int(margin.group(2)))
    ghost = _rule(".deco-layer .ghost")
    width = int(re.search(r"width: (\d+)px", ghost).group(1))  # type: ignore[union-attr]
    sway = re.search(r"50% \{ transform: translate\((\d+)px, -\d+px\)", CSS)
    assert sway is not None
    for name in ("g1", "g2", "g3"):
        rule = _rule(f".deco-layer .ghost.{name}")
        side = re.search(r"(?:left|right): (\d+)px", rule)
        assert side is not None and int(side.group(1)) + width + int(sway.group(1)) + 4 <= free, name
        assert re.search(r"top: max\(\d+rem, \d+vh\)", rule), f"{name} stays below the header"
    pumpkins = re.search(r"width: (\d+)px", _rule(".deco-layer .pumpkins"))
    assert pumpkins is not None and 4 + int(pumpkins.group(1)) <= free, "the pumpkins fit the margin too"
    narrow = _media("(max-width: 899px)")
    assert ".deco-layer .ghost { display: none; }" in narrow


def test_the_header_content_paints_above_its_decorations() -> None:
    assert "#studio-header > :not(.deco) { position: relative; }" in CSS
    assert "isolation: isolate" in _rule("#studio-header")
    assert PAGE.index('class="deco web"') < PAGE.index('id="studio-name"')
    assert PAGE.index('class="deco bat-sky"') < PAGE.index('id="studio-name"')


def test_the_bats_fly_once_and_go() -> None:
    assert re.search(r"animation: bats-fly [\d.]+s ease-in [\d.]+s 1 both;", _rule(".bat-sky .bats"))
    assert "animationend" in STUDIO_JS and "removeBats" in STUDIO_JS


def test_there_is_no_fog_anywhere() -> None:
    for name, text in (("studio.css", CSS), ("studio.js", STUDIO_JS), ("studio.html", PAGE)):
        assert "fog" not in text.lower(), name
    assert not (ASSETS / "fog.svg").exists()
    assert re.findall(r"\bfog\b", VIEW_JS, re.IGNORECASE) == ["fog"] and "scene.fog = null;" in VIEW_JS
    assert "THREE.Fog" not in VIEW_JS and "FogExp2" not in VIEW_JS


def test_nothing_moves_under_reduced_motion() -> None:
    reduced = _media("(prefers-reduced-motion: reduce)")
    stopped = re.search(r"([^{}]+)\{ animation: none !important; \}", reduced)
    assert stopped is not None
    selectors = {part.strip() for part in stopped.group(1).split(",")}
    assert {".spinner", ".logo", ".logo.busy", ".deco", ".deco *", ".ghost-peek", ".sparkle"} <= selectors
    assert ".bat-sky, .moment .sparkle { display: none; }" in reduced
    assert "transition: none !important" in reduced


def test_the_flame_spinner_flickers_in_both_themes() -> None:
    spinner = _rule(".spinner")
    assert 'url("/assets/flame.svg")' in spinner and "animation: studio-flicker" in spinner
    assert "@keyframes studio-flicker" in CSS


def test_the_lantern_glows_while_busy_and_lights_up() -> None:
    assert "animation: lantern-glow" in _rule(".logo.busy")
    assert "drop-shadow" in _rule(".logo.lit")
    assert "classList.toggle('busy'" in STUDIO_JS and "classList.add('lit')" in STUDIO_JS


def test_the_list_buttons_carry_their_icons() -> None:
    assert "BUTTON_ICONS = { make: 'wand', repair: 'bandage' }" in STUDIO_JS
    for icon in ("wand", "bandage", "sun", "moon"):
        assert f'.icon-{icon} {{ --icon: url("/assets/{icon}.svg"); }}' in CSS


def test_the_3d_view_has_an_orange_grid_and_a_warm_lantern_in_both_themes() -> None:
    assert "spooky" not in VIEW_JS
    grids = re.findall(r"gridCentre: 0x([0-9a-f]{6})", VIEW_JS)
    lanterns = re.findall(r"lantern: 0x([0-9a-f]{6}), lanternLevel: ([\d.]+)", VIEW_JS)
    assert len(grids) == 2 and len(lanterns) == 2
    for grid in grids:
        red, green, blue = _rgb(f"#{grid}")
        assert red > 180 and red > green > blue, "an orange bed grid"
    for colour, level in lanterns:
        red, green, blue = _rgb(f"#{colour}")
        assert red == 255 and red > green > blue and float(level) > 0, "a warm lantern light"
    assert "prefers-color-scheme: dark" in VIEW_JS, "System follows the computer in the 3D view too"


# --- Settings ----------------------------------------------------------------------------------------------------


def test_only_system_light_and_dark_are_themes() -> None:
    assert studio_app.THEMES == ("system", "light", "dark") == studio_settings._THEMES
    block = re.search(r"export const THEMES = \[(.*?)\];", STUDIO_JS, re.DOTALL)
    assert block is not None
    themes = re.findall(r"\['(\w+)', '(\w+)'\]", block.group(1))
    assert themes == [("system", "System"), ("light", "Light"), ("dark", "Dark")]
    assert "theme-select" not in STUDIO_JS, "the dropdown is gone"


def test_new_people_follow_the_computer_and_saved_choices_win() -> None:
    view = studio_app.StudioApp._settings_view
    assert view({}, {})["theme"] == "system"
    assert view({"theme": "bogus"}, {})["theme"] == "system"
    for saved in ("system", "light", "dark"):
        assert view({"theme": saved}, {})["theme"] == saved
    for saved_value in (True, False, "no"):
        assert "decorations" not in view({"decorations": saved_value}, {}), "the decorations are not a setting"


def test_a_saved_spooky_theme_is_read_as_dark(tmp_path: Path) -> None:
    assert studio_app.StudioApp._settings_view({"theme": "spooky"}, {})["theme"] == "dark"
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"format": 1, "theme": "spooky"}), encoding="utf-8")
    state = studio_settings.StudioState(path)
    assert state.read()["theme"] == "dark"
    state.set_slicer("PrusaSlicer")  # the next write stores Dark
    assert json.loads(path.read_text(encoding="utf-8"))["theme"] == "dark"
    with pytest.raises(ValueError):
        state.set_theme("spooky")


@pytest.mark.parametrize("saved", (True, False))
def test_a_saved_decorations_value_is_ignored_and_dropped(tmp_path: Path, saved: bool) -> None:
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"format": 1, "theme": "light", "decorations": saved}), encoding="utf-8")
    state = studio_settings.StudioState(path)
    assert state.read() == {"format": 1, "theme": "light"}
    state.set_slicer("PrusaSlicer")  # the next write leaves the old value out of the file
    assert "decorations" not in json.loads(path.read_text(encoding="utf-8"))
    assert not hasattr(state, "set_decorations")
    assert "decorations" not in studio_app.SETTING_KEYS


# --- Words -------------------------------------------------------------------------------------------------------


def test_halloween_wording_is_short_and_leaves_checks_alone() -> None:
    block = re.search(r"export const HALLOWEEN_TEXT = \{(.*?)\n\};", STUDIO_JS, re.DOTALL)
    assert block is not None
    texts = re.findall(r"^\s*\w+: '([^']*)',", block.group(1), re.MULTILINE)
    assert texts and all(len(text) <= 80 for text in texts)
    assert "No creations yet. Make something new to cast your first spell." in texts
    assert "Spell complete: ready to print" in texts
    keys = re.findall(r"^\s*(\w+): '", block.group(1), re.MULTILINE)
    assert not {"pass", "passes", "fail", "fails", "finding", "findings", "error"} & {key.lower() for key in keys}
    assert "export const APPROVED_TEXT = 'Approved. Ready to print.';" in STUDIO_JS
