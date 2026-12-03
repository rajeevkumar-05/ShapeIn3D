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
CHAT_JS = (ASSETS / "studio-chat.js").read_text(encoding="utf-8")

AA = 4.5
#: The storybook drawings: the peeking ghost, the pumpkin trio and the signpost's plank and post.
STORYBOOK = ("ghost.svg", "pumpkin-trio.svg", "plank.svg", "post.svg")
DRAWINGS = (
    "favicon.svg", "logo.svg", "cobweb.svg", "bats.svg", "flame.svg", "sun.svg", "moon.svg", "wand.svg",
    "bandage.svg", "sparkle.svg", *STORYBOOK,
)
#: The peeking ghosts: over the signpost, over Download STL and Send, and at the corner of the view-button row.
PEEKS = (".signpost::before", ".peek-btn::before", ".view-tools::after")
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


def _plain_css() -> str:
    """studio.css without its comments."""
    return re.sub(r"/\*.*?\*/", "", CSS, flags=re.DOTALL)


def _media(query: str) -> str:
    match = re.search(re.escape(f"@media {query} {{") + r"(.*?)^\}", CSS, re.DOTALL | re.MULTILINE)
    assert match is not None, f"studio.css has no @media {query}"
    return match.group(1)


# --- Colours ---------------------------------------------------------------------------------------------------------

#: Every text colour with every background it is drawn on (on-axis on the axis colours: the X, Y and Z labels of the
#: 3D view's axis guide). The signpost's on-plank text on the plank drawing is checked further down.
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
    # The small plank buttons: their text on the wood and on its grain, and the full-screen button on the panel.
    ("plank-text", "plank-bg"), ("plank-text", "plank-grain"), ("plank-text", "panel"),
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
def test_the_signpost_text_reads_on_every_colour_of_the_wood(theme: str) -> None:
    # The signpost's planks are plank.svg in both themes, with --on-plank text on top.
    on_plank = _colours(theme)["on-plank"]
    plank = (ASSETS / "plank.svg").read_text(encoding="utf-8")
    woods = set(re.findall(r'(?:fill|stroke)="(#[0-9a-fA-F]{6})"', plank))
    assert len(woods) >= 3, "the wood, its grain and its edge"
    for wood in woods:
        assert contrast(on_plank, wood) >= AA, f"{theme}: on-plank on {wood}"


def test_the_page_has_no_per_theme_pumpkin_pictures_any_more() -> None:
    assert "--pumpkins" not in CSS and "pumpkins-day" not in CSS and "pumpkins-night" not in CSS
    assert not (ASSETS / "pumpkins-day.svg").exists() and not (ASSETS / "pumpkins-night.svg").exists()


def test_contrast_helper_matches_known_values() -> None:
    assert contrast("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)


def test_only_system_fonts() -> None:
    assert "@font-face" not in CSS and "@import" not in CSS
    assert re.findall(r"font-family:\s*([^;]+);", CSS) == ["var(--font)"]


# --- Drawings --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", DRAWINGS)
def test_drawings_are_small_original_svg_files(name: str) -> None:
    path = ASSETS / name
    assert path.is_file(), f"{name} is missing"
    text = path.read_text(encoding="utf-8")
    assert text.lstrip().startswith("<svg") and len(text) < 4000
    for banned in ("<image", "data:", "<script", "<foreignObject", "<style", "style=", "<text", "javascript:"):
        assert banned not in text, f"{name} contains {banned}"
    assert not re.search(r"\son[a-z]+\s*=", text), f"{name} has an event handler"
    # The only references are to the drawing's own parts (#id): nothing outside the file.
    assert all(ref.startswith("#") for ref in re.findall(r'href="([^"]*)"', text)), name
    assert all(ref.startswith("#") for ref in re.findall(r"url\(([^)]*)\)", text)), name
    assert "http" not in re.sub(r'xmlns(:\w+)?="http://www\.w3\.org/[^"]*"', "", text), name


@pytest.mark.parametrize("name", DRAWINGS)
def test_every_drawing_is_named_for_screen_readers_or_hidden_from_them(name: str) -> None:
    text = (ASSETS / name).read_text(encoding="utf-8")
    named = "<title" in text or re.search(r'role="img" aria-label="[^"]+"', text)
    assert named or 'aria-hidden="true"' in text, name


@pytest.mark.parametrize("name", [n for n in DRAWINGS if n != "favicon.svg"])
def test_decorative_drawings_are_hidden_from_assistive_technology(name: str) -> None:
    text = (ASSETS / name).read_text(encoding="utf-8")
    assert 'aria-hidden="true"' in text
    assert "<title" not in text, "a hidden drawing needs no title"


def test_the_pumpkin_trio_is_three_glowing_jack_o_lanterns_with_leaves_and_a_vine() -> None:
    trio = (ASSETS / "pumpkin-trio.svg").read_text(encoding="utf-8")
    # Each pumpkin is three lobes; the middle lobe's size tells the pumpkins apart.
    middles = re.findall(r'<ellipse cx="\d+" cy="\d+" rx="(\d+)" ry="(\d+)" fill="#f28a2a"/>', trio)
    assert len(middles) == 3, "three pumpkins"
    sizes = sorted(int(rx) * int(ry) for rx, ry in middles)
    assert sizes[2] > 2 * sizes[1] and sizes[1] > sizes[0], "a big one and two small ones of different sizes"
    big_y = re.search(r'<ellipse cx="\d+" cy="(\d+)" rx="22" ry="29" fill="#f28a2a"/>', trio)
    small_y = [int(cy) for cy in re.findall(r'<ellipse cx="\d+" cy="(\d+)" rx="1[24]" ry="1[69]" fill="#f28a2a"/>', trio)]
    assert big_y is not None and len(small_y) == 2 and all(cy > int(big_y.group(1)) for cy in small_y), (
        "the big one sits at the back, the small ones in front"
    )
    assert "radialGradient" in trio and 'fill="url(#candle)"' in trio, "a warm candle glow in the faces"
    assert "feGaussianBlur" in trio and 'filter="url(#glow)"' in trio, "the glow is soft"
    assert trio.count('<use href="#faces"') == 2, "three carved faces, drawn as a glow and as the candlelight"
    leaves = re.search(r'<g fill="#79a83f"[^>]*>(.*?)</g>', trio, re.DOTALL)
    assert leaves is not None and leaves.group(1).count("<path") == 3, "a few leaves"
    vine = re.search(r'<g fill="none" stroke="#5f8a2e"[^>]*>(.*?)</g>', trio, re.DOTALL)
    assert vine is not None and vine.group(1).count("<path") >= 1, "a little vine"


def test_the_ghost_is_round_and_white_with_big_eyes_a_blush_and_a_wave() -> None:
    ghost = (ASSETS / "ghost.svg").read_text(encoding="utf-8")
    assert 'fill="#ffffff"' in ghost and "feGaussianBlur" in ghost, "white, with a soft glow"
    eyes = re.findall(r'<ellipse cx="[\d.]+" cy="[\d.]+" rx="([\d.]+)" ry="([\d.]+)" fill="#2a2140"/>', ghost)
    assert len(eyes) == 2 and all(float(ry) >= 4 for _, ry in eyes), "two big eyes"
    assert ghost.count('fill="#ff9fb4"') == 2, "a small blush on each cheek"
    assert ghost.count("Q") >= 6, "a wavy hem and a little waving arm"
    assert 'stroke="#b7aed6"' in ghost, "a soft outline, so the white ghost shows on the cream page too"


def test_the_plank_is_an_arrow_and_the_post_has_a_cap_and_grass() -> None:
    plank = (ASSETS / "plank.svg").read_text(encoding="utf-8")
    assert 'viewBox="0 0 120 40"' in plank and "L117 20L99 2.5" in plank, "the arrow tip at the right end"
    post = (ASSETS / "post.svg").read_text(encoding="utf-8")
    assert 'viewBox="0 0 16 64"' in post and 'fill="#6f9a3a"' in post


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


def test_the_window_layer_holds_only_the_pumpkin_trio() -> None:
    layer = re.search(r'<div class="deco deco-layer" aria-hidden="true">(.*?)</div>', PAGE, re.DOTALL)
    assert layer is not None
    assert layer.group(1).split() == ["<span", 'class="pumpkin-trio"></span>']
    assert PAGE.index("deco-layer") < PAGE.index("<header"), "the layer comes first"
    assert 'class="ghost ' not in PAGE and ".deco-layer .ghost" not in CSS, "the side-margin ghosts are gone"


def test_nothing_decorative_receives_pointer_events() -> None:
    assert "pointer-events: none" in _rule(".logo, .spinner, .icon, .deco, .deco *")
    assert "pointer-events: none" in _rule(", ".join((".signpost::before", ".signpost::after", *PEEKS[1:])))
    assert "pointer-events: auto" not in CSS
    # Every pseudo-element drawing in the stylesheet is one of those (hovered or focused, or not).
    drawn = {sel.strip() for sel in re.findall(r"([^{},]+::(?:before|after))", _plain_css()) if "*" not in sel}
    bases = {re.sub(r":(hover|focus-within|focus-visible)(?=::)", "", sel) for sel in drawn}
    assert bases == {".signpost::before", ".signpost::after", ".peek-btn::before", ".view-tools::after"}, bases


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


def test_the_pumpkin_trio_sits_in_the_bottom_right_corner_and_the_page_clears_it() -> None:
    trio = _rule(".deco-layer .pumpkin-trio")
    assert "position: absolute" in trio and "bottom: 0" in trio and re.search(r"right: \d+px", trio)
    assert "left:" not in trio and "top:" not in trio
    assert 'url("/assets/pumpkin-trio.svg")' in trio
    wide_height = int(re.search(r"height: (\d+)px", trio).group(1))  # type: ignore[union-attr]
    wide_padding = re.search(r"^body \{ padding-bottom: (\d+)px; \}", CSS, re.MULTILINE)
    assert wide_padding is not None and int(wide_padding.group(1)) > wide_height, "the end of the page clears it"
    narrow = _media("(max-width: 899px)")
    narrow_trio = re.search(r"\.deco-layer \.pumpkin-trio \{ width: (\d+)px; height: (\d+)px; \}", narrow)
    narrow_padding = re.search(r"body \{ padding-bottom: (\d+)px; \}", narrow)
    assert narrow_trio is not None and narrow_padding is not None
    assert int(narrow_padding.group(1)) > int(narrow_trio.group(2))


def test_the_pumpkin_glow_flickers_softly() -> None:
    assert re.search(r"animation: pumpkin-flicker [\d.]+s ease-in-out infinite;", _rule(".deco-layer .pumpkin-trio"))
    keyframes = re.search(r"@keyframes pumpkin-flicker \{(.*?)^\}", CSS, re.DOTALL | re.MULTILINE)
    assert keyframes is not None
    blurs = [int(px) for px in re.findall(r"drop-shadow\(0 0 (\d+)px var\(--pumpkin-glow\)\)", keyframes.group(1))]
    assert len(blurs) >= 3 and max(blurs) - min(blurs) <= 5, "a soft flicker, not a flash"
    for theme in ("light", "dark"):
        block = re.search(THEME_BLOCKS[theme], CSS, re.DOTALL | re.MULTILINE)
        assert block is not None and "--pumpkin-glow: rgba(" in block.group(1), theme


# --- The signpost menu -------------------------------------------------------------------------------------------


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


def test_the_planks_are_arrow_shaped_wood_with_a_soft_glow_and_keep_the_focus_ring() -> None:
    plank = _rule("button.plank")
    assert 'border-image: url("/assets/plank.svg")' in plank, "the arrow-shaped wooden sign"
    assert "drop-shadow" in plank and "var(--plank-glow)" in plank, "a soft glow"
    assert "color: var(--on-plank)" in plank
    assert "outline" not in plank and "min-height: 44px" in plank
    assert "outline: 3px solid var(--accent)" in _rule(":focus-visible")
    assert "drop-shadow" in _rule("button.plank:hover, button.plank:focus-visible")


def test_the_signpost_has_a_post_and_stacks_its_planks_on_narrow_screens() -> None:
    post = _rule(".signpost::after")
    assert 'url("/assets/post.svg")' in post and "z-index: -1" in post, "the post stands behind the planks"
    assert "isolation: isolate" in _rule(".header-actions.signpost")
    narrow = _media("(max-width: 640px)")
    assert "flex-direction: column" in narrow and "align-items: stretch" in narrow


def test_the_page_buttons_are_small_planks_too() -> None:
    base = _rule("button, .button")
    assert "background-color: var(--plank-bg)" in base and "var(--plank-grain)" in base
    assert "color: var(--plank-text)" in base and "border: 1px solid var(--plank-edge)" in base
    assert "el('a', { class: 'button', href: '#/', text: '\\u2190 My objects' })" in STUDIO_JS, "My objects unchanged"
    assert "background: var(--accent)" in _rule("button.primary, .button.primary"), "primary stays orange"


# --- Peeking ghosts ----------------------------------------------------------------------------------------------


def test_the_ghosts_peek_from_behind_the_signpost_download_send_and_the_view_buttons() -> None:
    shared = _rule(", ".join(PEEKS))
    assert 'content: ""' in shared and "position: absolute" in shared
    assert 'url("/assets/ghost.svg")' in shared and re.search(r"animation: ghost-bob [\d.]+s ease-in-out infinite", shared)
    assert "button('Download STL', () => downloadStl(ctx), { class: 'peek-btn'," in STUDIO_JS
    assert "const slicerRow = el('div', { class: 'row peek-row' });" in STUDIO_JS
    assert "el('button', { type: 'button', class: 'primary peek-btn', text: 'Send' })" in CHAT_JS
    assert "el('div', { class: 'row peek-row' }, sendButton, newChatButton)" in CHAT_JS


def _px(rule: str, name: str) -> int:
    found = re.search(rf"(?:^|[\s;]){name}: (\d+)px", rule)
    assert found is not None, f"no {name} in {rule}"
    return int(found.group(1))


def test_the_peeking_ghosts_never_cover_the_button_text_or_change_the_button() -> None:
    shared = _rule(", ".join(PEEKS))
    resting = _px(shared, "height")
    # Download STL and Send: the ghost's box ends at the button's top edge, inside the room its row keeps.
    assert _rule(".peek-btn").strip() == "position: relative;", "no change to the button's size or click area"
    assert "bottom: 100%" in _rule(".peek-btn::before")
    raised = _px(_rule(".peek-btn:hover::before, .peek-btn:focus-visible::before"), "height")
    room = re.search(r"padding-top: ([\d.]+)rem", _rule(".peek-row"))
    assert room is not None and resting < raised <= float(room.group(1)) * 16
    # The signpost: the ghost's box ends at the top edge of the planks, inside the signpost's top padding.
    signpost = _rule(".header-actions.signpost")
    top = re.search(r"padding: (\d+)px", signpost)
    assert top is not None and f"bottom: calc(100% - {top.group(1)}px)" in _rule(".signpost::before")
    raised = _px(_rule(".signpost:hover::before, .signpost:focus-within::before"), "height")
    assert resting < raised <= int(top.group(1))


def test_a_hovered_or_focused_button_makes_its_ghost_rise() -> None:
    for selector in (
        ".signpost:hover::before, .signpost:focus-within::before",
        ".peek-btn:hover::before, .peek-btn:focus-visible::before",
        ".view-tools:hover::after, .view-tools:focus-within::after",
    ):
        assert re.search(r"height: \d+px|translate: 0 -\d+px", _rule(selector)), selector


def test_nothing_sits_over_the_3d_canvas() -> None:
    plain = _plain_css()
    for selector in re.findall(r"([^{}]+)\{[^{}]*\}", plain):
        if ".view3d" in selector or "canvas" in selector:
            assert not re.search(r"::?(before|after)|ghost|deco|pumpkin|plank|signpost|peek", selector), selector
    assert ".view3d" not in _rule(", ".join(PEEKS)) and "fog" not in plain
    # The view's background is opaque, so the trio behind the page never shows through it.
    assert "background: var(--view-bg)" in _rule(".view3d")
    # The view-button row's ghost stays inside the row (it is under the view, not over it).
    assert "el('div', { class: 'view-wrap' }, ctx.viewHost, ctx.viewTools, ctx.viewNote)" in STUDIO_JS
    corner_rule = re.search(r"^\.view-tools::after \{(.*?)^\}", CSS, re.DOTALL | re.MULTILINE)
    assert corner_rule is not None
    corner = corner_rule.group(1)
    assert "z-index: -1" in corner and "bottom: 0" in corner and "top:" not in corner
    hovered = _rule(".view-tools:hover::after, .view-tools:focus-within::after")
    rise = re.search(r"translate: 0 -(\d+)px", hovered)
    bob = re.search(r"@keyframes ghost-bob-side \{.*?translateY\(-(\d+)px\)", CSS, re.DOTALL)
    assert rise is not None and bob is not None
    assert _px(corner, "height") + int(rise.group(1)) + int(bob.group(1)) <= 44, "within one 44 px button row"
    row = re.search(r"^\.view-tools \{ position: relative; isolation: isolate; padding-right: (\d+)px; \}", CSS, re.M)
    assert row is not None, "the row keeps the strip for the ghost and its own stacking, so the ghost tucks behind"
    assert "deco" not in VIEW_JS and "ghost" not in VIEW_JS and "pumpkin" not in VIEW_JS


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
    assert {".spinner", ".logo", ".logo.busy", ".deco", ".deco *", ".ghost-peek", ".sparkle", *PEEKS} <= selectors
    assert ".bat-sky, .moment .sparkle { display: none; }" in reduced
    assert "*, *::before, *::after { scroll-behavior: auto !important; transition: none !important; }" in reduced
    # Every animated thing in the stylesheet is stopped there: by its own selector, or as a .deco (or inside one).
    covered_by = {
        ".deco-layer .pumpkin-trio": ".deco *",  # the trio is inside the .deco layer
        ".bat-sky .bats": ".deco *",  # the bats are inside the .deco bat-sky
        ".empty-state .ghost-peek": ".ghost-peek",
        ".moment .sparkle": ".sparkle",
    }
    outside = _plain_css().replace(reduced, "")
    animated = set()
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", outside):
        if re.search(r"(^|[\s;])animation(-name)?:", body):
            animated |= {part.strip() for part in selector.split(",")}
    assert animated, "the test found the animations"
    for selector in animated:
        assert covered_by.get(selector, selector) in selectors, f"{selector} still moves under reduced motion"
    assert '<div class="deco deco-layer"' in PAGE and '<span class="deco bat-sky"' in PAGE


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
