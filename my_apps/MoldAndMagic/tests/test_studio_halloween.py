"""The spooky Halloween look: contrast in Light and Dark, the drawings, the decorations (always on) and their rules, the
theme settings (a saved Spooky is read as Dark, a saved decorations value is ignored) and the plain-words rule.

Light shows cobwebs and spiders, Dark shows bats; the graves, the pumpkins and the wooden menu show in both; no ghost
remains anywhere.

Offline, no API key.
"""

from __future__ import annotations

import json
import math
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
CHAT_JS = (ASSETS / "studio-chat.js").read_text(encoding="utf-8")

AA = 4.5
#: The new drawings of the spooky look.
SPOOKY = ("cobweb.svg", "spider.svg", "bat.svg", "wood.svg", "graves.svg", "ground.svg", "pumpkin-trio.svg", "logo.svg")
DRAWINGS = (
    "favicon.svg",
    "flame.svg",
    "sun.svg",
    "moon.svg",
    "wand.svg",
    "bandage.svg",
    "sparkle.svg",
    *SPOOKY,
)
#: The only two pseudo-element drawings: the post of the signpost and the wood behind each plank.
PSEUDO_DRAWINGS = {".signpost::after", "button.plank::before"}
THEME_BLOCKS = {
    "light": r"^:root \{(.*?)^\}",
    "dark": r'^:root\[data-theme="dark"\] \{(.*?)^\}',
    "system-dark": r'^  :root:not\(\[data-theme="light"\]\) \{(.*?)^  \}',
}


def _block(theme: str) -> str:
    block = re.search(THEME_BLOCKS[theme], CSS, re.DOTALL | re.MULTILINE)
    assert block is not None, f"studio.css has no {theme} colour block"
    return block.group(1)


def _colours(theme: str) -> dict[str, str]:
    found = dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6})\s*;", _block(theme)))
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


def _plain_css() -> str:
    """studio.css without its comments."""
    return re.sub(r"/\*.*?\*/", "", CSS, flags=re.DOTALL)


def _media(query: str) -> str:
    match = re.search(re.escape(f"@media {query} {{") + r"(.*?)^\}", CSS, re.DOTALL | re.MULTILINE)
    assert match is not None, f"studio.css has no @media {query}"
    return match.group(1)


def _px(rule: str, name: str) -> int:
    found = re.search(rf"(?:^|[\s;]){name}: (\d+)px", rule)
    assert found is not None, f"no {name} in {rule}"
    return int(found.group(1))


def _svg(name: str) -> str:
    return (ASSETS / name).read_text(encoding="utf-8")


# --- Colours ---------------------------------------------------------------------------------------------------------

#: Every text colour with every background it is drawn on (on-axis on the axis colours: the X, Y and Z labels of the
#: 3D view's axis guide). The signpost's on-plank text on the wood drawing is checked further down.
TEXT_PAIRS = [
    ("on-axis", "axis-x"),
    ("on-axis", "axis-y"),
    ("on-axis", "axis-z"),
    ("text", "bg"),
    ("text", "panel"),
    ("text", "notice-bg"),
    ("text", "banner-bg"),
    ("text", "view-bg"),
    ("muted", "bg"),
    ("muted", "panel"),
    ("muted", "view-bg"),
    ("accent", "bg"),
    ("accent", "panel"),
    ("accent", "notice-bg"),
    ("on-accent", "accent"),
    ("witch", "bg"),
    ("witch", "panel"),
    ("tick", "bg"),
    ("tick", "panel"),
    ("cross", "bg"),
    ("cross", "panel"),
    ("dash", "bg"),
    ("dash", "panel"),
    # The small page buttons: their text on the wood and on its grain, and the full-screen button on the panel.
    ("plank-text", "plank-bg"),
    ("plank-text", "plank-grain"),
    ("plank-text", "panel"),
]


@pytest.mark.parametrize("theme", ("light", "dark"))
@pytest.mark.parametrize(("foreground", "background"), TEXT_PAIRS)
def test_text_pairs_reach_wcag_aa_in_both_themes(theme: str, foreground: str, background: str) -> None:
    colours = _colours(theme)
    ratio = contrast(colours[foreground], colours[background])
    assert ratio >= AA, f"{theme}: {foreground} on {background} is {ratio:.2f}:1"


@pytest.mark.parametrize("theme", ("light", "dark"))
def test_the_menu_text_reads_on_every_colour_of_the_weathered_wood(theme: str) -> None:
    on_plank = _colours(theme)["on-plank"]
    woods = set(re.findall(r'(?:fill|stroke)="(#[0-9a-fA-F]{6})"', _svg("wood.svg")))
    assert len(woods) >= 4, "the wood, its grain, its cracks and its knot"
    for wood in woods:
        assert contrast(on_plank, wood) >= AA, f"{theme}: on-plank on {wood}"
    # The pale nail heads sit at the plank's ends, outside the text (see test_the_plank_text_sits_clear_of_...).


def test_system_dark_uses_the_same_colours_as_dark() -> None:
    assert _colours("system-dark") == _colours("dark")

    def lines(text: str) -> list[str]:
        return [line.strip() for line in text.splitlines()]

    assert lines(_block("system-dark")) == lines(_block("dark"))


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


def test_contrast_helper_matches_known_values() -> None:
    assert contrast("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)


def test_only_system_fonts() -> None:
    assert "@font-face" not in CSS and "@import" not in CSS
    assert re.findall(r"font-family:\s*([^;]+);", CSS) == ["var(--font)"]


# --- No ghosts ---------------------------------------------------------------------------------------------------


def test_no_ghost_remains_anywhere() -> None:
    assert not (ASSETS / "ghost.svg").exists()
    assert not [path.name for path in ASSETS.iterdir() if "ghost" in path.name.lower()]
    for name, text in (
        ("studio.css", CSS),
        ("studio.html", PAGE),
        ("studio.js", STUDIO_JS),
        ("studio-chat.js", CHAT_JS),
        ("studio-view3d.js", VIEW_JS),
    ):
        assert "ghost" not in text.lower(), name
        assert "peek" not in text.lower(), name
    assert "ghost" not in "".join(_svg(name).lower() for name in DRAWINGS)
    assert not (ASSETS / "plank.svg").exists() and not (ASSETS / "post.svg").exists(), "the old signpost drawings"
    assert not (ASSETS / "bats.svg").exists() and not (ASSETS / "pumpkins-day.svg").exists()


# --- Drawings --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", DRAWINGS)
def test_drawings_are_small_original_svg_files(name: str) -> None:
    path = ASSETS / name
    assert path.is_file(), f"{name} is missing"
    text = path.read_text(encoding="utf-8")
    assert text.lstrip().startswith("<svg") and len(text) < 7000
    for banned in ("<image", "data:", "<script", "<foreignObject", "<style", "style=", "<text", "javascript:"):
        assert banned not in text, f"{name} contains {banned}"
    assert not re.search(r"\son[a-z]+\s*=", text), f"{name} has an event handler"
    # The only references are to the drawing's own parts (#id): nothing outside the file.
    assert all(ref.startswith("#") for ref in re.findall(r'href="([^"]*)"', text)), name
    assert all(ref.startswith("#") for ref in re.findall(r"url\(([^)]*)\)", text)), name
    assert "http" not in re.sub(r'xmlns(:\w+)?="http://www\.w3\.org/[^"]*"', "", text), name


@pytest.mark.parametrize("name", DRAWINGS)
def test_every_drawing_is_named_for_screen_readers_or_hidden_from_them(name: str) -> None:
    text = _svg(name)
    named = "<title" in text or re.search(r'role="img" aria-label="[^"]+"', text)
    assert named or 'aria-hidden="true"' in text, name


@pytest.mark.parametrize("name", [n for n in DRAWINGS if n != "favicon.svg"])
def test_decorative_drawings_are_hidden_from_assistive_technology(name: str) -> None:
    text = _svg(name)
    assert 'aria-hidden="true"' in text
    assert "<title" not in text, "a hidden drawing needs no title"


def test_the_bat_is_a_near_black_silhouette_with_a_strong_orange_rim() -> None:
    bat = _svg("bat.svg")
    body = re.search(r'fill="(#[0-9a-f]{6})" stroke="#ff9533"', bat)
    assert body is not None and max(_rgb(body.group(1))) <= 20, "near-black, so it shows on the navy night"
    assert re.search(r'stroke-opacity="0\.(9\d*|8\d*)"', bat), "a strong orange rim"
    width = re.search(r'stroke="#ff9533" stroke-opacity="[\d.]+" stroke-width="([\d.]+)"', bat)
    assert width is not None and float(width.group(1)) >= 1.2, "a rim thick enough to see"
    assert bat.count("Q") >= 12, "ears, spread wings with a scalloped edge"
    assert "<circle" not in bat and "<ellipse" not in bat, "no big cartoon eyes"


def test_the_web_is_thin_and_grey_with_radial_threads_and_sagging_rings() -> None:
    web = _svg("cobweb.svg")
    colour = re.search(r'stroke="(#[0-9a-f]{6})"', web)
    assert colour is not None
    red, green, blue = _rgb(colour.group(1))
    assert max(red, green, blue) - min(red, green, blue) <= 12 and 110 < red < 180, "grey"
    assert re.search(r'stroke-width="0\.[5-9]\d*"', web), "thin"
    assert web.count("L") >= 5, "radial threads from the corner"
    assert web.count("Q") >= 20, "four rings of sagging arcs"


def test_the_spider_is_a_black_body_with_eight_legs_on_a_thin_thread() -> None:
    spider = _svg("spider.svg")
    assert spider.count("<circle") == 2 and spider.count('fill="#0c0c0e"') == 2, "two black body parts"
    legs = re.findall(r'<path d="(M[^"]*)"', re.search(r'<g fill="none" stroke="#0c0c0e".*?</g>', spider, re.DOTALL).group(0))  # type: ignore[union-attr]
    assert sum(path.count("M") for path in legs) == 8, "eight jointed legs"
    thread = re.search(r'<path d="M11 0V(\d+)" fill="none" stroke="#4a4846" stroke-width="0\.9"/>', spider)
    assert thread is not None and int(thread.group(1)) >= 50, "a thin silk thread"


def test_the_graves_are_five_old_stones_of_different_shapes_with_dead_grass() -> None:
    graves = _svg("graves.svg")
    stones = graves.split('<g fill="#85847f"')[0]
    assert stones.count('fill="#') == 5, "five tombstones"
    assert "Q" in stones and "H458V48H438" in stones, "a rounded stone and a cross"
    assert graves.count("rotate(") >= 4 and "L796 38L806 48L798 62L804 84" in graves, "a leaning, cracked slab"
    assert graves.count('stroke="#4c4a40"') == 1 and graves.count("L") > 30, "dead grass"
    for grey in re.findall(r'fill="(#[0-9a-f]{6})"', stones):
        red, green, blue = _rgb(grey)
        assert max(red, green, blue) - min(red, green, blue) <= 8 and red > 140, "grey stone"
    ground = _svg("ground.svg")
    assert 'fill="#2d2a27"' in ground and ground.count("L") >= 15, "a dark ground line with dead grass"


def _skins(trio: str) -> list[tuple[int, int, int, int]]:
    found = re.findall(r'<ellipse cx="(\d+)" cy="(\d+)" rx="(\d+)" ry="(\d+)" fill="url\(#skin\)"/>', trio)
    return [(int(cx), int(cy), int(rx), int(ry)) for cx, cy, rx, ry in found]


def test_the_pumpkins_are_three_different_sizes_big_at_the_back_and_slightly_overlapping() -> None:
    skins = sorted(_skins(_svg("pumpkin-trio.svg")), key=lambda s: s[2] * s[3], reverse=True)
    assert len(skins) == 3 and len({s[2] * s[3] for s in skins}) == 3, "three pumpkins of different sizes"
    big, *small = skins
    for cx, cy, rx, ry in small:
        assert cy > big[1], "the small ones stand in front (lower)"
        overlap_x = min(cx + rx, big[0] + big[2]) - max(cx - rx, big[0] - big[2])
        overlap_y = min(cy + ry, big[1] + big[3]) - max(cy - ry, big[1] - big[3])
        assert 0 < overlap_x < 1.5 * rx and 0 < overlap_y < 1.5 * ry, "slightly overlapping, not hiding the big one"


def test_the_pumpkins_have_ribs_dry_twisted_stems_and_a_glow() -> None:
    trio = _svg("pumpkin-trio.svg")
    assert 'id="skin"' in trio and trio.count('fill="url(#skin)"') == 3, "shaded deep-orange skin"
    ribs = re.findall(r'stroke-opacity="0\.55"[^>]*>\s*<path d="([^"]*)"', trio)
    assert len(ribs) == 3 and sum(path.count("M") for path in ribs) >= 10, "clear ribs on each pumpkin"
    assert trio.count('stroke="#4a3a1e"') == 3 and trio.count("stroke-dasharray") == 3, "three dry twisted stems"
    assert 'id="candle"' in trio and trio.count('fill="url(#candle)"') == 3, "warm candle light in the faces"
    assert "feGaussianBlur" in trio and trio.count('filter="url(#glow)"') == 3, "a soft glow around each face"
    assert 'fill="url(#floor)"' in trio, "a soft orange glow on the ground"


def test_the_faces_are_carved_with_sharp_triangle_eyes_and_a_jagged_toothy_grin() -> None:
    trio = _svg("pumpkin-trio.svg")
    face = re.search(r'<g id="face">(.*?)</g>', trio, re.DOTALL)
    assert face is not None
    eyes, mouth = re.findall(r'<path d="([^"]*)"', face.group(1))
    assert eyes.count("Z") == 3 and "M-24 -16L-5 -10L-14 2Z" in eyes, "two angry triangle eyes and a triangle nose"
    assert mouth.count("L") >= 20 and "Q" not in mouth and "C" not in mouth, "a jagged grin with no soft curves"
    assert trio.count('<use href="#face"') == 6, "three faces, each drawn as a glow and as the candlelight"
    assert "<circle" not in trio, "no round cartoon eyes"
    logo = _svg("logo.svg")
    assert logo.count('<use href="#face"') == 2 and "Q" in logo and 'stroke-dasharray' not in logo
    assert re.search(r'id="face" d="M8\.500 15L14 16\.500', logo) and "<circle" not in logo


def test_the_wood_is_dark_aged_planking_with_grain_cracks_and_a_knot() -> None:
    wood = _svg("wood.svg")
    assert 'fill="#4a321d"' in wood, "dark aged wood"
    assert wood.count("<path") >= 8 and "S" in wood, "wavy grain lines"
    assert 'stroke="#1c1109"' in wood and "L47 14L43 22" in wood, "a crack"
    assert "<ellipse" in wood, "a knot"
    assert re.search(r'viewBox="0 0 480 48"', wood), "one piece, wide enough for the longest plank"
    assert 'preserveAspectRatio="none"' in wood, "it fills the plank's height and any extra width, with no gaps"
    assert wood.count("L47 14L43 22") == 1 and wood.count("<ellipse") == 2, "one crack and one knot, never a second"
    grain = re.findall(r'<path d="M0 (\d+)[^"]*?480 (\d+)"', wood)
    assert len(grain) == 8, "every grain line runs the full length"


# --- The page: decorations are aria-hidden, take no clicks and sit behind the content -------------------------------


def _tags_with_class(text: str, token: str) -> list[str]:
    tags = re.findall(r'<[a-z]+ class="([^"]*)"[^>]*>', text)
    return [tag for tag in tags if token in tag.split()]


def test_the_header_drawings_are_decorative() -> None:
    tag = re.search(r'<img[^>]*src="/assets/logo\.svg"[^>]*>', PAGE)
    assert tag is not None and 'alt=""' in tag.group(0)
    assert re.search(r'<img class="logo" id="studio-logo"[^>]*aria-hidden="true"', PAGE), "the lantern is always on"
    assert 'href="/assets/favicon.svg"' in PAGE and not (ASSETS / "favicon-classic.svg").exists()
    assert "<img" in PAGE and PAGE.count("<img") == 1, "only the title's pumpkin is an image; the rest are CSS drawings"


def test_every_decoration_in_the_page_and_the_script_is_aria_hidden() -> None:
    page_tags = re.findall(r'<[a-z]+ class="[^"]*\bdeco\b[^"]*"[^>]*>', PAGE)
    assert len(page_tags) == 3, page_tags  # the footer band, the web set and the bat flock
    for tag in page_tags:
        assert 'aria-hidden="true"' in tag, tag
    script_lines = [line for line in STUDIO_JS.splitlines() if "class: `deco " in line or "class: 'deco " in line]
    assert len(script_lines) == 2, script_lines  # the menu's bats and the sparkle
    for line in script_lines:
        assert "'aria-hidden': 'true'" in line, line


def test_the_footer_band_holds_the_graves_and_then_the_pumpkins_in_front() -> None:
    layer = re.search(r'<div class="deco deco-band" aria-hidden="true">(.*?)</div>', PAGE, re.DOTALL)
    assert layer is not None
    assert re.findall(r'<span class="([^"]*)"></span>', layer.group(1)) == [
        "ground",
        "graves",
        "pumpkin-glow",
        "pumpkin-trio",
    ], "the graves first, the pumpkins painted in front of them"
    assert PAGE.index('id="studio-main"') < PAGE.index("deco-band"), "the band comes after all the content"
    assert PAGE.index("deco-band") < PAGE.index("<noscript"), "and before the scripts"
    assert "only-light" not in layer.group(1) and "only-dark" not in layer.group(1), "graves and pumpkins: both themes"
    assert re.findall(r"pumpkins? (?:left|right)|bottom-left", CSS + PAGE) == [], "one group of pumpkins only"


def test_nothing_decorative_receives_pointer_events() -> None:
    assert "pointer-events: none" in _rule(".logo, .spinner, .icon, .deco, .deco *")
    assert "pointer-events: none" in _rule(".signpost::after")
    assert "pointer-events: none" in _rule("button.plank::before")
    assert "pointer-events: auto" not in CSS
    # Every pseudo-element drawing in the stylesheet is one of those two, and nothing else draws from a pseudo-element.
    drawn = {sel.strip() for sel in re.findall(r"([^{},]+::(?:before|after))", _plain_css()) if "*" not in sel}
    bases = {re.sub(r":(hover|focus-visible)(?=::)", "", sel) for sel in drawn}
    assert bases == PSEUDO_DRAWINGS, bases
    # Every decoration in the page is either a .deco (no clicks) or inside one.
    flock = re.search(r'<span class="deco only-dark bat-flock"', PAGE)
    webs = re.search(r'<span class="deco only-light web-set"', PAGE)
    assert flock is not None and webs is not None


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


def test_the_footer_band_is_in_normal_flow_at_the_end_of_the_page() -> None:
    band = _rule(".deco-band")
    assert "position: relative" in band and "overflow: hidden" in band, "its drawings stay inside it"
    assert "fixed" not in band and "z-index" not in band and "inset" not in band
    assert re.search(r"(?:^|[\s;])height: \d+px", band), "it takes its own space"
    assert "deco-layer" not in CSS + PAGE, "no layer fixed to the window"
    assert "padding-bottom" not in _rule("body"), "no padding needed to scroll clear of fixed drawings"
    assert not re.search(r"^\s*body \{ padding-bottom", CSS, re.MULTILINE)


# --- Light shows spiders and webs, Dark shows bats ----------------------------------------------------------------


def test_light_shows_webs_and_spiders_and_dark_shows_bats_in_every_theme_block() -> None:
    assert re.search(r"--light-only: block;\s*--dark-only: none;", _block("light"))
    for theme in ("dark", "system-dark"):
        assert re.search(r"--light-only: none;\s*--dark-only: block;", _block(theme)), theme
    # System follows the computer: dark only when it prefers dark and the person has not chosen Light.
    assert re.search(r'@media \(prefers-color-scheme: dark\) \{\s*:root:not\(\[data-theme="light"\]\) \{', CSS)
    assert CSS.count("--light-only:") == 3 and CSS.count("--dark-only:") == 3
    assert "display: var(--light-only)" in _rule(".only-light") and "display: var(--dark-only)" in _rule(".only-dark")
    # Only those two classes decide whether the webs, spiders and bats show.
    for selector in (".web-set", ".bat-flock", ".bat", ".web-set .web", ".web-set .spider"):
        assert "display" not in _rule(selector), selector


def test_the_web_set_has_two_webs_and_three_spiders_and_only_light_shows_it() -> None:
    web_set = re.search(r'<span class="deco only-light web-set" aria-hidden="true">(.*?)</span>\s*<span class="deco only-dark', PAGE, re.DOTALL)
    assert web_set is not None
    assert re.findall(r'<span class="web (web-[lr])">', web_set.group(1)) == ["web-l", "web-r"], "top-left and top-right"
    assert re.findall(r'<span class="spider (sp\d)">', web_set.group(1)) == ["sp1", "sp2", "sp3"]
    assert "only-dark" not in web_set.group(1) and "bat" not in web_set.group(1)
    assert 'url("/assets/cobweb.svg")' in _rule(".web-set .web") and "scale: -1 1" in _rule(".web-set .web-r")
    assert 'url("/assets/spider.svg")' in _rule(".web-set .spider")
    band = re.search(r"padding: (\d+(?:\.\d+)?)rem 1rem", _rule("#studio-header"))
    assert band is not None
    assert _px(_rule(".web-set .web"), "height") <= float(band.group(1)) * 16, "the webs stay in the free band"


def test_the_spiders_hang_at_different_lengths_inside_the_free_band_and_drift_gently() -> None:
    band = re.search(r"padding: (\d+(?:\.\d+)?)rem 1rem", _rule("#studio-header"))
    assert band is not None
    free = float(band.group(1)) * 16
    lengths = [_px(_rule(f".web-set .sp{n}"), "height") for n in (1, 2, 3)]
    assert len(set(lengths)) == 3, "three different thread lengths"
    drift = re.search(r"@keyframes spider-drift \{.*?translate: 0 (\d+)px; \}\s*\}", CSS, re.DOTALL)
    assert drift is not None
    assert max(lengths) + int(drift.group(1)) <= free, "the spiders never reach the title or the buttons"
    assert int(drift.group(1)) <= 4, "a slow, small up-and-down drift"
    assert re.search(r"animation: spider-drift [6-9]s ease-in-out infinite", _rule(".web-set .spider"))


def test_the_bat_flock_has_about_thirteen_varied_bats_and_flies_across_the_header() -> None:
    flock = re.search(r'<span class="deco only-dark bat-flock" aria-hidden="true">(.*?)</span>\s*<img', PAGE, re.DOTALL)
    assert flock is not None
    assert flock.group(1).count('<span class="bat"></span>') == 13, "10 to 15 bats"
    assert "only-light" not in flock.group(0)
    rules = re.findall(r"^\.bat-flock \.bat:nth-child\((\d+)\) \{([^}]*)\}", CSS, re.MULTILINE)
    assert [int(n) for n, _ in rules] == list(range(1, 14))
    widths = [int(w) for w in re.findall(r"--w: (\d+)px", "".join(body for _, body in rules))]
    ys = [int(y) for y in re.findall(r"--y: (\d+)px", "".join(body for _, body in rules))]
    angles = [int(a) for a in re.findall(r"--r: (-?\d+)deg", "".join(body for _, body in rules))]
    xs = [int(x) for x in re.findall(r"--x: (\d+)%", "".join(body for _, body in rules))]
    assert len(set(widths)) >= 7 and 56 <= max(widths) <= 64 and min(widths) >= 16, "clearly visible, the biggest about 60 px"
    assert len(set(angles)) >= 9 and min(angles) < 0 < max(angles), "varied angles"
    assert xs == sorted(xs) and xs[0] <= 2 and xs[-1] >= 75, "out of the top-left corner and across to the right"
    assert widths[0] >= widths[-1] * 3, "big near the corner, small far away"
    box = _rule(".bat-flock")
    assert "position: absolute" in box and "left: 0" in box and "top: 0" in box and "overflow: hidden" in box
    # The flock is exactly the free band at the top of the header, and every bat (turned, with its drift) fits in it.
    band = re.search(r"padding: (\d+(?:\.\d+)?)rem 1rem", _rule("#studio-header"))
    assert band is not None and f"height: {band.group(1)}rem" in box, "the flock never reaches the title or the menu"
    free = float(band.group(1)) * 16
    assert len(ys) == len(widths) == len(angles) == 13
    for y, w, r in zip(ys, widths, angles, strict=True):
        h = w * 0.53
        turned = w * math.sin(math.radians(abs(r))) + h * math.cos(math.radians(r))
        assert y + h / 2 + turned / 2 + 4 <= free, (y, w, r)
    glow = _rule(".bat-flock .bat:nth-child(1), .bat-flock .bat:nth-child(5), .bat-flock .bat:nth-child(9)")
    assert "drop-shadow" in glow, "a few bats glow softly"
    assert PAGE.index("bat-flock") < PAGE.index('id="studio-name"'), "behind the title, never over it"


def test_three_small_bats_fly_away_from_the_menu_in_dark_only() -> None:
    assert "for (const name of ['m1', 'm2', 'm3'])" in STUDIO_JS
    assert "class: `deco only-dark bat menu-bat ${name}`" in STUDIO_JS and "only-light" not in STUDIO_JS
    menu_widths = []
    for n in (1, 2, 3):
        found = re.search(r"--w: (\d+)px", _rule(f".menu-bat.m{n}"))
        assert found is not None
        menu_widths.append(int(found.group(1)))
    assert max(menu_widths) <= 24, "smaller than the flock's big bats"
    assert "z-index: -1" in _rule(".signpost .menu-bat"), "behind the planks, never over their text"
    assert all(re.search(r"--y: -\d+px", _rule(f".menu-bat.m{n}")) for n in (1, 2, 3)), "in the free band above the menu"
    assert "visibility: hidden" in _media("(max-width: 1099px)"), "hidden where the menu can wrap under the title"


def test_the_bats_flap_slowly_and_drift_and_nothing_else_flies() -> None:
    bat = _rule(".bat")
    assert re.search(r"animation: bat-flap 1\.[5-9]s ease-in-out infinite, bat-drift \d+s ease-in-out infinite alternate", bat)
    assert "url(\"/assets/bat.svg\")" in bat and "rotate: var(--r)" in bat
    flap = re.search(r"@keyframes bat-flap \{(.*?)^\}", CSS, re.DOTALL | re.MULTILINE)
    assert flap is not None
    folds = [float(v) for v in re.findall(r"scale: 1 ([\d.]+);", flap.group(1))]
    assert len(folds) == 2 and 0.5 <= min(folds) < 1 == max(folds), "the wings fold a little, not a flash"
    drift = re.search(r"@keyframes bat-drift \{.*?to \{ translate: (\d+)px -(\d+)px; \}", CSS, re.DOTALL)
    assert drift is not None and int(drift.group(1)) <= 8 and int(drift.group(2)) <= 8, "a small drift"


# --- Graves and pumpkins -----------------------------------------------------------------------------------------


def test_the_graves_lie_along_the_bottom_of_the_band_in_both_themes_in_stone_grey_or_dark_silhouette() -> None:
    for selector in (".deco-band .ground", ".deco-band .graves"):
        rule = _rule(selector)
        assert "position: absolute" in rule and "bottom:" in rule and "left: 0" in rule and "right: 0" in rule
        assert "filter: var(--grave-filter)" in rule and "opacity: var(--grave-opacity)" in rule
    assert 'url("/assets/graves.svg")' in _rule(".deco-band .graves")
    assert 'url("/assets/ground.svg")' in _rule(".deco-band .ground") and "repeat-x" in _rule(".deco-band .ground")
    assert "--grave-filter: none;" in _block("light"), "Light: grey stone as drawn"
    for theme in ("dark", "system-dark"):
        dark = re.search(r"--grave-filter: ([^;]+);", _block(theme))
        assert dark is not None and "brightness(0.3)" in dark.group(1), "Dark: dark silhouettes"
        assert re.search(r"drop-shadow\(0 -1px 0 rgba\(1[5-9]\d, 1[89]\d, 2\d\d, 0\.\d+\)\)", dark.group(1)), "moonlight edge"
    faded = [float(v) for v in re.findall(r"--grave-opacity: ([\d.]+);", CSS)]
    assert len(faded) == 3 and all(0.5 <= v <= 0.95 for v in faded), "partly faded, in the background"
    assert re.search(r"\.graves \{ height: \d+px; background-size: \d+px \d+px; \}", _media("(max-width: 899px)"))


def test_the_pumpkins_stand_at_the_right_of_the_band_and_fit_inside_it() -> None:
    trio = _rule(".deco-band .pumpkin-trio")
    assert "position: absolute" in trio and "bottom: 6px" in trio and re.search(r"right: \d+px", trio)
    assert "left:" not in trio and "top:" not in trio
    assert 'url("/assets/pumpkin-trio.svg")' in trio
    wide_width, wide_height = _px(trio, "width"), _px(trio, "height")
    assert 160 <= wide_width <= 200, "about 160 to 200 px wide on desktop"
    assert _px(_rule(".deco-band"), "height") >= wide_height + 6, "the band is tall enough for them"
    narrow = _media("(max-width: 899px)")
    narrow_trio = re.search(r"\.deco-band \.pumpkin-trio \{ width: (\d+)px; height: (\d+)px; \}", narrow)
    narrow_band = re.search(r"\.deco-band \{ height: (\d+)px; \}", narrow)
    assert narrow_trio is not None and narrow_band is not None
    assert int(narrow_trio.group(1)) < wide_width, "smaller on phones"
    assert int(narrow_band.group(1)) >= int(narrow_trio.group(2)) + 6


def test_the_pumpkin_glow_flickers_softly() -> None:
    assert re.search(r"animation: pumpkin-flicker [\d.]+s ease-in-out infinite;", _rule(".deco-band .pumpkin-trio"))
    assert re.search(r"animation: glow-flicker [\d.]+s ease-in-out infinite;", _rule(".deco-band .pumpkin-glow"))
    keyframes = re.search(r"@keyframes pumpkin-flicker \{(.*?)^\}", CSS, re.DOTALL | re.MULTILINE)
    assert keyframes is not None
    blurs = [int(px) for px in re.findall(r"drop-shadow\(0 0 (\d+)px var\(--pumpkin-glow\)\)", keyframes.group(1))]
    assert len(blurs) >= 3 and max(blurs) - min(blurs) <= 5, "a soft flicker, not a flash"
    glow = re.findall(r"opacity: ([\d.]+);", re.search(r"@keyframes glow-flicker \{(.*?)^\}", CSS, re.DOTALL | re.MULTILINE).group(1))  # type: ignore[union-attr]
    assert min(map(float, glow)) >= 0.7
    for theme in ("light", "dark"):
        assert "--pumpkin-glow: rgba(" in _block(theme), theme
    assert "radial-gradient" in _rule(".deco-band .pumpkin-glow"), "a soft orange glow on the ground"


# --- The wooden menu ---------------------------------------------------------------------------------------------


def test_the_signpost_planks_are_the_header_buttons() -> None:
    assert "class: 'header-actions signpost', attrs: { role: 'group', 'aria-label': 'Menu' }" in STUDIO_JS
    # The three menu items are planks and nothing else is: the welcome checklist, the theme and the chat.
    assert "class: 'welcome-toggle plank'," in STUDIO_JS
    assert "el('button', { type: 'button', class: 'theme-toggle plank' }, ui.themeIcon)" in STUDIO_JS
    assert "el('button', { type: 'button', id: 'chat-toggle', class: 'plank'," in CHAT_JS
    assert len(re.findall(r"\bplank'", STUDIO_JS + CHAT_JS)) == 3
    # Same actions as before.
    assert "welcome.addEventListener('click', toggleWelcome);" in STUDIO_JS
    assert "toggle.addEventListener('click', () => {" in STUDIO_JS and "toggledTheme(shared.settings.theme" in STUDIO_JS
    assert "toggle.addEventListener('click', () => (view.open ? close() : open()));" in CHAT_JS
    assert "ctx.on('header', (container) => container.append(toggle));" in CHAT_JS
    assert "aria-controls" in STUDIO_JS and "aria-expanded" in STUDIO_JS and "'aria-label'" in STUDIO_JS


def test_no_line_runs_through_the_menu_and_no_stray_squares_are_left() -> None:
    signpost = _rule(".header-actions.signpost")
    assert "background" not in signpost and "gradient" not in signpost, "no beam or line across the planks"
    assert "border-image" not in CSS, "no image frames that draw boxes inside the planks"
    post = _rule(".signpost::after")
    assert "z-index: -1" in post and "linear-gradient(90deg" in post, "one plain wooden post, behind the planks"
    assert "url(" not in post, "no picture that could show as white squares"


def test_each_plank_is_one_pointed_weathered_wood_sign_with_the_text_directly_on_it() -> None:
    plank = _rule("button.plank")
    assert re.search(r"(?:^|[\s;])background: none;", plank) and re.search(r"(?:^|[\s;])border: 0;", plank)
    assert "box-shadow: none" in plank and "color: var(--on-plank)" in plank, "no inner box, text on the wood"
    wood = _rule("button.plank::before")
    assert "inset: 0" in wood and "z-index: -1" in wood, "the wood fills the whole button, behind its text"
    assert 'url("/assets/wood.svg") left center / max(480px, 100%) 100% no-repeat' in wood, (
        "weathered wood in one continuous piece: never repeated, so a long plank shows no seam or second crack"
    )
    assert "repeat-x" not in wood
    assert wood.count("radial-gradient") == 2, "two nail heads"
    assert re.search(r"clip-path: polygon\(0 0, calc\(100% - 20px\) 0, 100% 50%, calc\(100% - 20px\) 100%, 0 100%\)", wood), (
        "a pointed end"
    )
    assert "isolation: isolate" in plank and "position: relative" in plank


def test_the_plank_text_sits_clear_of_the_nails_and_the_post() -> None:
    plank = _rule("button.plank")
    padding = re.search(r"padding: [\d.]+rem ([\d.]+)rem [\d.]+rem ([\d.]+)rem;", plank)
    assert padding is not None
    right, left = float(padding.group(1)) * 16, float(padding.group(2)) * 16
    nail_left = re.search(r"3\.4px\) (\d+)px 50% / 8px 8px", _rule("button.plank::before"))
    nail_right = re.search(r"calc\(100% - (\d+)px\) 50% / 8px 8px", _rule("button.plank::before"))
    assert nail_left is not None and nail_right is not None
    tip = re.search(r"polygon\(0 0, calc\(100% - (\d+)px\) 0,", _rule("button.plank::before"))
    assert tip is not None
    left_nail_end = int(nail_left.group(1)) + 8
    right_nail_start = int(nail_right.group(1)) + 8  # measured from the plank's right edge
    assert left - left_nail_end >= 10, "the first nail ends well before the text starts"
    assert right - right_nail_start >= 10, "the text ends well before the second nail"
    assert int(nail_right.group(1)) - int(tip.group(1)) >= 8, "the second nail sits on the flat body, clear of the tip"
    assert right > int(tip.group(1)) + 16, "the text ends before the tip begins"
    assert "white-space: nowrap" in plank and "flex: 0 0 auto" in plank, "a plank never shrinks below its text"
    signpost = _rule(".header-actions.signpost")
    shift = re.search(r"padding: \d+px 0 \d+px (\d+)px;", signpost)
    overlap = re.search(r"margin-left: -(\d+)px", plank)
    post = _px(_rule(".signpost::after"), "width")
    assert shift is not None and overlap is not None
    assert post < int(shift.group(1)) - int(overlap.group(1)) + left, "the post never reaches a plank's text"


def test_the_welcome_plank_is_underlined_only_on_hover_and_focus() -> None:
    assert 'aria-expanded="true"' not in CSS, "an open checklist does not underline the plank"
    hover = _rule(".welcome-toggle.plank:hover, .welcome-toggle.plank:focus-visible")
    assert "text-decoration: underline" in hover
    assert len(re.findall(r"text-decoration: underline", CSS)) == 1


def test_the_planks_keep_their_focus_ring_and_light_up_on_hover_and_focus() -> None:
    assert "outline: 3px solid var(--accent)" in _rule(":focus-visible")
    assert "outline" not in _rule("button.plank") and "outline" not in _rule("button.plank::before")
    assert "min-height: 44px" in _rule("button.plank")
    assert "brightness" in _rule("button.plank:hover, button.plank:focus-visible")


def test_the_planks_stack_neatly_on_narrow_screens() -> None:
    narrow = _media("(max-width: 640px)")
    assert "flex-direction: column" in narrow and "align-items: stretch" in narrow
    assert ".signpost > button.plank { justify-content: flex-start; }" in narrow


def test_the_page_buttons_are_small_planks_too() -> None:
    base = _rule("button, .button")
    assert "background-color: var(--plank-bg)" in base and "var(--plank-grain)" in base
    assert "color: var(--plank-text)" in base and "border: 1px solid var(--plank-edge)" in base
    assert "el('a', { class: 'button', href: '#/', text: '\\u2190 My objects' })" in STUDIO_JS, "My objects unchanged"
    assert "background: var(--accent)" in _rule("button.primary, .button.primary"), "primary stays orange"


# --- Nothing over the 3D view, content above the decorations, motion --------------------------------------------


def test_nothing_sits_over_the_3d_canvas() -> None:
    plain = _plain_css()
    for selector in re.findall(r"([^{}]+)\{[^{}]*\}", plain):
        if ".view3d" in selector or "canvas" in selector:
            assert not re.search(r"::?(before|after)|deco|bat|spider|web|pumpkin|grave|plank|signpost", selector), selector
    assert "background: var(--view-bg)" in _rule(".view3d"), "the view is opaque: the layer behind never shows through"
    assert "overlay" not in plain.replace("#chat-panel.overlay", "").lower()
    assert not re.search(r"\b(deco|bat|spider|pumpkin|grave|web-set|plank)\b", VIEW_JS), "the 3D view draws no decoration"
    # Everything decorative sits at the back: the header's sets and the menu's bats and post. The footer band comes
    # after all the content in the page, so it needs no stacking order.
    for selector in (".signpost .menu-bat", ".signpost::after", "button.plank::before"):
        assert "z-index: -1" in _rule(selector), selector
    assert "position: relative" in _rule(".deco-band")
    for selector in (".web-set", ".bat-flock"):
        assert "z-index" not in _rule(selector), "they sit in the header's own order, before its content"
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", plain):
        if re.search(r"deco|web|bat|spider|pumpkin|grave|ground", selector):
            for z in re.findall(r"z-index: (-?\d+)", body):
                assert int(z) <= 0, selector


def test_the_header_content_paints_above_its_decorations() -> None:
    assert "#studio-header > :not(.deco) { position: relative; }" in CSS
    assert "isolation: isolate" in _rule("#studio-header")
    assert PAGE.index('class="deco only-light web-set"') < PAGE.index('id="studio-name"')
    assert PAGE.index('class="deco only-dark bat-flock"') < PAGE.index('id="studio-name"')
    assert PAGE.index('class="deco only-light web-set"') < PAGE.index('id="studio-logo"')


def test_there_is_no_fog_anywhere() -> None:
    for name, text in (("studio.css", CSS), ("studio.js", STUDIO_JS), ("studio.html", PAGE)):
        assert "fog" not in text.lower(), name
    assert not (ASSETS / "fog.svg").exists()
    assert re.findall(r"\bfog\b", VIEW_JS, re.IGNORECASE) == ["fog"] and "scene.fog = null;" in VIEW_JS
    assert "THREE.Fog" not in VIEW_JS and "FogExp2" not in VIEW_JS


def test_only_bat_flap_spider_drift_and_pumpkin_flicker_move_and_all_of_it_stops_under_reduced_motion() -> None:
    names = set(re.findall(r"@keyframes ([\w-]+)", CSS))
    assert names == {
        "studio-flicker",  # the flame spinner (existing)
        "lantern-glow",  # the title's lantern while busy (existing)
        "sparkle",  # the pass moment (existing)
        "pumpkin-flicker",
        "glow-flicker",
        "spider-drift",
        "bat-flap",
        "bat-drift",
    }
    reduced = _media("(prefers-reduced-motion: reduce)")
    stopped = re.search(r"([^{}]+)\{ animation: none !important; \}", reduced)
    assert stopped is not None
    selectors = {part.strip() for part in stopped.group(1).split(",")}
    assert {".spinner", ".logo", ".logo.busy", ".deco", ".deco *", ".sparkle"} <= selectors
    assert ".moment .sparkle { display: none; }" in reduced
    assert "*, *::before, *::after { scroll-behavior: auto !important; transition: none !important; }" in reduced
    # Every animated rule outside that block is stopped there: by its own selector, or because its elements are .deco
    # (or inside one).
    inside_a_deco = (".deco-band .pumpkin-trio", ".deco-band .pumpkin-glow", ".web-set .spider", ".bat")
    covered_by = {".moment .sparkle": ".sparkle"}
    outside = _plain_css().replace(reduced, "")
    animated = set()
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", outside):
        if re.search(r"(^|[\s;])animation(-name)?:", body):
            animated |= {part.strip() for part in selector.split(",")}
    assert animated >= set(inside_a_deco), "the test found the decoration animations"
    for selector in animated:
        assert selector in inside_a_deco or covered_by.get(selector, selector) in selectors, selector
    # The elements those selectors name carry .deco: the band, the web set, the flock and every menu bat.
    assert '<div class="deco deco-band"' in PAGE and 'class="deco only-light web-set"' in PAGE
    assert 'class="deco only-dark bat-flock"' in PAGE and "class: `deco only-dark bat menu-bat" in STUDIO_JS
    assert "animation" not in "".join(re.findall(r"[^{}]+::(?:before|after)[^{}]*\{[^{}]*\}", _plain_css()))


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
