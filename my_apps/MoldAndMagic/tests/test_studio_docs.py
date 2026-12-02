"""The README's Quick start and Chat with Kiro sections, the Start_Hook file and the setup scripts."""

from __future__ import annotations

import json
import re

from conftest import REPO_ROOT

README = (REPO_ROOT / "README.md").read_text(encoding="utf-8")


def section(title: str) -> str:
    match = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## )", README, re.S | re.M)
    assert match, f"no '## {title}' section"
    return match.group(1)


def contents() -> list[str]:
    block = re.search(r"^## Contents\n(.*?)(?=^## )", README, re.S | re.M)
    assert block
    return [line for line in block.group(1).splitlines() if line.startswith("- ")]


def test_contents_lists_the_two_sections_first() -> None:
    entries = contents()
    assert entries[0] == "- [Quick start](#quick-start)"
    assert entries[1] == "- [Chat with Kiro](#chat-with-kiro)"


def test_sections_follow_the_contents_in_order() -> None:
    headings = re.findall(r"^## (.+)$", README, re.M)
    assert headings[:3] == ["Contents", "Quick start", "Chat with Kiro"]


def test_quick_start_content() -> None:
    text = section("Quick start")
    assert "[setup.bat](setup.bat)" in text and "sh setup.sh" in text
    assert "Make something new" in text
    assert "http://127.0.0.1:8731/" in text
    assert len(re.findall(r"^\d\. ", text, re.M)) == 5


def test_chat_with_kiro_content() -> None:
    text = section("Chat with Kiro")
    assert "kiro-cli login" in text
    assert "irm 'https://cli.kiro.dev/install.ps1' | iex" in text
    assert "curl -fsSL https://cli.kiro.dev/install | bash" in text
    assert "credits" in text and "autoApprove" in text


def test_sections_have_no_python_block_and_one_extra() -> None:
    both = section("Quick start") + section("Chat with Kiro")
    assert "```" not in both
    extras = set(re.findall(r"\[([a-z0-9-]+)\]", both)) & {"images", "geometry-mesh", "dev"}
    assert extras <= {"geometry-mesh"}


def test_relative_links_exist() -> None:
    both = section("Quick start") + section("Chat with Kiro")
    for target in re.findall(r"\]\(([^)#:]+)\)", both):
        assert (REPO_ROOT / target).exists(), target


def test_start_hook_shape() -> None:
    data = json.loads((REPO_ROOT / ".kiro" / "hooks" / "start-studio.json").read_text(encoding="utf-8"))
    assert data["version"] == "v1"
    (hook,) = data["hooks"]
    assert hook["trigger"] == "SessionStart"
    assert hook["action"]["type"] == "command"
    assert "matcher" not in hook
    assert 0 < hook["timeout"] <= 15
    assert "main.py --hook" in hook["action"]["command"]


def test_setup_scripts_have_the_next_step_line() -> None:
    for name in ("setup.bat", "setup.sh"):
        text = (REPO_ROOT / name).read_text(encoding="utf-8").replace("^&", "&")  # ^& is cmd.exe's escape
        assert "Setup is done. Next: open this folder in Kiro; Mold & Magic starts by itself." in text
        assert "--check-engine" in text and "geometry-mesh" in text
        assert "https://www.python.org/downloads/" in text
    assert b"\r" not in (REPO_ROOT / "setup.sh").read_bytes()
