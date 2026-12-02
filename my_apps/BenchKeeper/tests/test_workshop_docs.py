"""BenchKeeper's README: Quick start items, the Privacy section, and the root README's BenchKeeper section."""

from __future__ import annotations

import re
from pathlib import Path

from conftest import REPO_ROOT, WORKSHOP_DIR

README = (WORKSHOP_DIR / "README.md").read_text(encoding="utf-8")
ROOT_README = (REPO_ROOT / "README.md").read_text(encoding="utf-8")


def section(text: str, title: str) -> str:
    match = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", text, re.DOTALL | re.MULTILINE)
    assert match, f"no '## {title}' section"
    return match.group(1)


def test_quick_start_items() -> None:
    text = section(README, "Quick start")
    for item in (
        "setup.bat",
        "sh setup.sh",
        "python my_apps/BenchKeeper/main.py",
        "http://127.0.0.1:8750/",
        "Setup_Checklist",
        "Open the example",
        "Make a tool",
        "Test_Piece_Tip",
        "Add a spare part",
        "Reprint",
        "kiro-cli login",
    ):
        assert item in text, item


def test_privacy_section_in_plain_words() -> None:
    text = section(README, "Privacy")
    assert "sends nothing off your computer" in text
    for item in ("stock", "costs", "prices", "Photos", "print log"):
        assert item in text, item
    assert "never sent to Kiro" in text
    assert "messages you send to Kiro in the chat" in text
    assert "Kiro CLI" in text and "your own sign-in" in text


def test_readme_has_no_vendor_or_model_names() -> None:
    lowered = (README + ROOT_README.split("## BenchKeeper (App 2)")[-1][:3000]).lower()
    # Written in two pieces, so that this file does not contain the names it looks for (see test_workshop_imports.py).
    names = ("open" + "ai", "anthro" + "pic", "cla" + "ude", "g" + "pt", "gem" + "ini", "co" + "pilot", "chat" + "gpt")
    for word in names:
        assert not re.search(rf"\b{word}\b", lowered), word


def test_root_readme_lists_and_has_the_workshop_section() -> None:
    block = re.search(r"^## Contents\n(.*?)(?=^## )", ROOT_README, re.DOTALL | re.MULTILINE)
    assert block and "- [BenchKeeper (App 2)](#benchkeeper-app-2)" in block.group(1).splitlines()
    text = section(ROOT_README, "BenchKeeper (App 2)")
    assert "(my_apps/BenchKeeper/README.md)" in text
    assert "http://127.0.0.1:8750/" in text
    assert "```" not in text


def test_relative_links_exist() -> None:
    root_section = section(ROOT_README, "BenchKeeper (App 2)")
    for text, base in ((README, WORKSHOP_DIR), (root_section, REPO_ROOT)):
        for target in re.findall(r"\]\(([^)#:\s]+)\)", text):
            assert Path(base, target).resolve().exists(), target
