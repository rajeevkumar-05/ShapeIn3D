"""Unit tests for workshop_paths.py (Requirements 2.3, 2.5)."""

from __future__ import annotations

from pathlib import Path

import pytest
import workshop_paths as wp


def test_discover_builds_the_layout_under_the_root(tmp_path: Path) -> None:
    paths = wp.WorkshopPaths.discover(tmp_path)
    workshop = tmp_path / "my_apps" / "BenchKeeper"
    assert paths.tools == workshop / "tools" and paths.parts == workshop / "parts"
    assert paths.example_tools == workshop / "examples" / "tools"
    assert paths.example_parts == workshop / "examples" / "parts"
    assert paths.settings_file == workshop / "workshop.json"
    assert paths.shelf_file == workshop / "shelf.json"
    assert paths.print_log == workshop / "print_log.csv"
    assert paths.log_file == tmp_path / ".venv" / "_logs" / "workshop.log"
    assert paths.assets == workshop / "Assets"


def test_discover_without_a_root_finds_this_repository() -> None:
    paths = wp.WorkshopPaths.discover()
    assert paths.workshop == Path(__file__).resolve().parents[1]


def test_discover_override_and_unknown_field(tmp_path: Path) -> None:
    assert wp.WorkshopPaths.discover(tmp_path, assets=tmp_path / "A").assets == tmp_path / "A"
    with pytest.raises(TypeError):
        wp.WorkshopPaths.discover(tmp_path, nope=tmp_path)


@pytest.mark.parametrize("name", ["TL1_drill_guide", "PT12_pump_seal", "TL9_a", "PT3_x_1", "TL1_" + "a" * 76])
def test_valid_names(name: str) -> None:
    assert wp.is_pack_name(name)
    assert wp.pack_kind(name) == ("tool" if name.startswith("TL") else "part")


@pytest.mark.parametrize(
    "name",
    ["OB1_cup", "TL0_a", "TL01_a", "TL1_", "TL1", "tl1_a", "TL1_A", "TL1-a", "TL1_a\n", " TL1_a", "TL1_" + "a" * 77, "TL1_é", "TL１_a"],
)
def test_invalid_names(name: str) -> None:
    assert not wp.is_pack_name(name)
    assert wp.pack_kind(name) is None


def test_non_strings_are_not_names() -> None:
    for value in (None, 5, b"TL1_a", ["TL1_a"]):
        assert wp.pack_kind(value) is None
        assert wp.pack_dir(wp.WorkshopPaths.discover("."), value) is None


def test_tool_names_resolve_only_in_tools_and_part_names_only_in_parts(temp_repo: Path) -> None:
    paths = wp.WorkshopPaths.discover(temp_repo)
    (paths.tools / "TL1_a").mkdir()
    (paths.parts / "PT1_b").mkdir()
    (paths.tools / "PT2_wrong").mkdir()
    (paths.parts / "TL2_wrong").mkdir()
    assert wp.pack_dir(paths, "TL1_a") == Path(paths.tools / "TL1_a").resolve()
    assert wp.pack_dir(paths, "PT1_b") == Path(paths.parts / "PT1_b").resolve()
    assert wp.pack_dir(paths, "PT2_wrong") is None
    assert wp.pack_dir(paths, "TL2_wrong") is None
    assert wp.pack_dir(paths, "TL3_missing") is None


def test_a_file_is_not_a_pack(temp_repo: Path) -> None:
    paths = wp.WorkshopPaths.discover(temp_repo)
    (paths.tools / "TL1_a").write_text("x", encoding="utf-8")
    assert wp.pack_dir(paths, "TL1_a") is None


def test_example_dir_resolves_only_inside_examples(temp_repo: Path) -> None:
    paths = wp.WorkshopPaths.discover(temp_repo)
    (paths.example_tools / "TL1_drill").mkdir()
    (paths.example_parts / "PT1_knob").mkdir()
    (paths.tools / "TL2_mine").mkdir()
    assert wp.example_dir(paths, "TL1_drill") is not None
    assert wp.example_dir(paths, "PT1_knob") is not None
    assert wp.example_dir(paths, "TL2_mine") is None
    # A Pack named like an Example_Pack never reaches examples/, and the other way round.
    assert wp.pack_dir(paths, "TL1_drill") is None
    assert wp.pack_dir(paths, "TL2_mine") is not None


def test_next_pack_name(temp_repo: Path) -> None:
    paths = wp.WorkshopPaths.discover(temp_repo)
    assert wp.next_pack_name(paths, "tool", "Drill guide!") == "TL1_drill_guide"
    assert wp.next_pack_name(paths, "part", "Pump seal") == "PT1_pump_seal"
    (paths.tools / "TL1_a").mkdir()
    (paths.tools / "TL7_b").mkdir()
    (paths.tools / "PT9_ignored").mkdir()
    (paths.tools / "notes.txt").write_text("x", encoding="utf-8")
    assert wp.next_pack_name(paths, "tool", "x") == "TL8_x"
    assert wp.next_pack_name(paths, "part", "x") == "PT1_x"


def test_next_pack_name_slug_rules(temp_repo: Path) -> None:
    paths = wp.WorkshopPaths.discover(temp_repo)
    assert wp.next_pack_name(paths, "tool", "  ") == "TL1_tool"
    assert wp.next_pack_name(paths, "part", "???") == "PT1_part"
    assert wp.next_pack_name(paths, "tool", "A--B  C") == "TL1_a_b_c"
    long_name = wp.next_pack_name(paths, "tool", "x" * 200)
    assert len(long_name) == 80 and wp.is_pack_name(long_name)


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("/", ()),
        ("/api/overview", ("api", "overview")),
        ("/assets/workshop.js", ("assets", "workshop.js")),
        ("/api/packs/TL1_a/part.stl", ("api", "packs", "TL1_a", "part.stl")),
        ("/a/../b", None),
        ("/a/./b", None),
        ("/a//b", None),
        ("/a%2e%2e/b", None),
        ("/a\\b", None),
        ("http://x/", None),
        ("api/x", None),
        ("/a\x00b", None),
        ("/a b", None),
        ("/a/", None),
    ],
)
def test_split_target(target: str, expected: tuple[str, ...] | None) -> None:
    assert wp.split_target(target) == expected
