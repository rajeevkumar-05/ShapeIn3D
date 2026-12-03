"""BenchKeeper's own look (Requirements 5.2 and 5.4): accents of its own, and every colour pair readable.

The pairs are read from the rules of ``Assets/workshop.css`` (not only from its header comment): each text colour is
checked against the background of its own rule, or against the page and panel backgrounds when the rule sets none; each
border colour the same way. Offline, no API key.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pytest
from conftest import WORKSHOP_DIR

CSS_PATH = WORKSHOP_DIR / "Assets" / "workshop.css"
MIN_RATIO = 4.5
STUDIO_ACCENTS = ("#2563eb", "#60a5fa")
NOT_COLOURS = ("--space-", "--text-", "--page-max")  # the spacing scale, the type scale and the page width
HEX = re.compile(r"#[0-9a-fA-F]{6}\b")
VAR = re.compile(r"var\(\s*(--[\w-]+)\s*\)")


@dataclass(frozen=True)
class Rule:
    selector: str
    in_dark_media: bool
    declarations: dict[str, str]


def _parse(text: str) -> list[Rule]:
    """The leaf rules of a style sheet, with the ``@media`` blocks around them noted (no nested rules are used)."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    rules: list[Rule] = []
    stack: list[str] = []
    start = 0
    for position, char in enumerate(text):
        if char == "{":
            stack.append(text[start:position].strip())
            start = position + 1
        elif char == "}":
            body = text[start:position]
            if body.strip() and stack and not stack[-1].startswith("@"):
                declarations: dict[str, str] = {}
                for item in body.split(";"):
                    name, colon, value = item.partition(":")
                    if colon:
                        declarations[name.strip().lower()] = value.strip()
                dark = any("prefers-color-scheme" in s and "dark" in s for s in stack)
                rules.append(Rule(stack[-1], dark, declarations))
            if stack:
                stack.pop()
            start = position + 1
    return rules


def _themes(rules: list[Rule]) -> dict[str, dict[str, str]]:
    """The custom properties of the light theme and of the dark theme (the two dark blocks must agree)."""
    light: dict[str, str] = {}
    dark_blocks: list[dict[str, str]] = []
    for rule in rules:
        variables = {k: v for k, v in rule.declarations.items() if k.startswith("--")}
        if "--bg" not in variables:
            continue
        if rule.in_dark_media or 'data-theme="dark"' in rule.selector:
            dark_blocks.append(variables)
        else:
            light.update(variables)
    assert len(dark_blocks) == 2, "one dark block for the system setting and one for the Dark button"
    first, second = dark_blocks
    assert {k: v for k, v in first.items() if k.startswith("--")} == second
    return {"light": light, "dark": {**light, **second}}


def _colour(value: str, variables: dict[str, str]) -> str | None:
    """The one hex colour a value stands for (a ``var()`` or a literal), or None when it holds none."""
    found = VAR.search(value)
    if found:
        resolved = variables.get(found.group(1), "")
        match = HEX.search(resolved)
        assert match, f"{found.group(1)} is not defined as a #rrggbb colour"
        return match.group(0).lower()
    match = HEX.search(value)
    return match.group(0).lower() if match else None


def _luminance(colour: str) -> float:
    channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio of two ``#rrggbb`` colours."""
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _pairs(rules: list[Rule], variables: dict[str, str]) -> list[tuple[str, str, str, str]]:
    """(selector, property, foreground, background) for every text and border colour the rules set."""
    pairs: list[tuple[str, str, str, str]] = []
    for rule in rules:
        if any(k.startswith("--") for k in rule.declarations):
            continue
        own = rule.declarations.get("background") or rule.declarations.get("background-color")
        own_colour = _colour(own, variables) if own else None
        backgrounds = [own_colour] if own_colour else [variables["--bg"].lower(), variables["--panel"].lower()]
        foregrounds: list[tuple[str, str]] = []
        for name, value in rule.declarations.items():
            if name == "color" or (name.startswith(("border", "outline")) and "radius" not in name):
                colour = _colour(value, variables)
                if colour:
                    foregrounds.append((name, colour))
        if own_colour and "color" not in rule.declarations:
            foregrounds.append(("color (inherited)", variables["--text"].lower()))
        for name, colour in foregrounds:
            for background in backgrounds:
                pairs.append((rule.selector, name, colour, background))
    return pairs


@pytest.fixture(scope="module")
def css_text() -> str:
    return CSS_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def themes(css_text: str) -> dict[str, dict[str, str]]:
    return _themes(_parse(css_text))


def test_the_accents_are_not_the_studios_blues(css_text: str, themes: dict[str, dict[str, str]]) -> None:
    for theme, variables in themes.items():
        assert variables["--accent"].lower() not in STUDIO_ACCENTS, theme
    assert themes["light"]["--accent"].lower() == "#c2410c"
    assert themes["dark"]["--accent"].lower() == "#fb923c"
    assert not any(blue in css_text.lower() for blue in STUDIO_ACCENTS)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_colour_pair_in_the_rules_is_at_least_4_5_to_1(css_text: str, themes: dict[str, dict[str, str]], theme: str) -> None:
    rules = _parse(css_text)
    pairs = _pairs(rules, themes[theme])
    assert len(pairs) > 40, "the parser found too few colour pairs to mean anything"
    weak = [
        f"{selector} {name} {fg} on {bg}: {contrast(fg, bg):.2f}"
        for selector, name, fg, bg in pairs
        if contrast(fg, bg) < MIN_RATIO
    ]
    assert not weak, "\n".join(weak)


def test_every_variable_a_rule_uses_is_defined_in_both_themes(css_text: str, themes: dict[str, dict[str, str]]) -> None:
    used = set(VAR.findall(css_text))
    for theme, variables in themes.items():
        assert used <= set(variables) | {"--font"}, (theme, sorted(used - set(variables)))
        for name in used - {"--font"}:
            if name.startswith(NOT_COLOURS):
                assert name in variables, (theme, name)
                continue
            assert HEX.fullmatch(variables[name]), (theme, name)


def test_the_stated_ratios_in_the_header_comment_are_right(css_text: str) -> None:
    comment = re.search(r"/\*(.*?)\*/", css_text, flags=re.DOTALL)
    assert comment
    stated = re.findall(r"([\w-]+)\s+(#[0-9a-fA-F]{6})\s+on\s+([\w-]+)\s+(#[0-9a-fA-F]{6})\s+(\d+\.\d+)", comment.group(1))
    assert len(stated) >= 40
    for _, fg, _, bg, ratio in stated:
        assert abs(contrast(fg.lower(), bg.lower()) - float(ratio)) <= 0.011, (fg, bg, ratio)
        assert float(ratio) >= MIN_RATIO


def test_contrast_matches_known_values() -> None:
    assert contrast("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast("#777777", "#777777") == pytest.approx(1.0)
    assert contrast("#c2410c", "#ffffff") == pytest.approx(5.18, abs=0.01)
