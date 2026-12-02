"""Property 19: The safety flag is cleared only with the typed name, in both files.

*For any* entry and typed text, clearing the flag succeeds exactly when the text equals the entry's name after trimming
and ignoring letter case; then ``shelf.json`` shows the flag false and ``notes.md`` has exactly one added line; otherwise,
and under an injected failure of either write, both files are unchanged.

One temporary repository serves every example: each example only rewrites ``shelf.json`` and ``notes.md``. Each
example rewrites two files; each test runs 100 examples (design.md), with fsync a no-op in tests.

Validates: Requirement 11.5
"""

# Feature: app-02-workshop, Property 19

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import pytest
from conftest import make_workshop_layout
from hypothesis import assume, given, settings
from hypothesis import strategies as st
from workshop_paths import WorkshopPaths
from workshop_shelf import (
    ShelfEntry,
    ShelfRefused,
    ShelfStore,
    parse_shelf,
    shelf_document,
)

PACK = "PT1_seal"
TODAY = date(2026, 12, 1)
NOTE_LINE = "- 2026-12-01: the person cleared the safety-critical flag in ShapeIn3D Workshop."

ASCII_NAME = (
    st.text(alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -", min_size=1, max_size=30)
    .map(str.strip)
    .filter(bool)
)
#: Any characters a person might type, with no surrogates.
ANY_TEXT = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=40)
#: A stored name: at least one visible character, no control character, at most 80 characters.
STORED_NAME = st.one_of(
    ASCII_NAME,
    ANY_TEXT.map(lambda t: t[:80].strip()).filter(lambda t: bool(t) and not any(ord(c) < 32 or ord(c) == 127 for c in t)),
)
PADDING = st.text(alphabet=" \t\r\n", max_size=4)
EXTRA = st.characters(blacklist_categories=("Cs", "Zs", "Zl", "Zp", "Cc"))
NOTES = st.sampled_from(
    [b"", b"# Seal\n", b"# Seal\r\n\r\n- a line\r\n", b"# Seal\nno final newline", b"\xef\xbb\xbf# Seal\n"]
)


@st.composite
def name_and_typed(draw: st.DrawFn) -> tuple[str, str]:
    """A stored name and a typed text: the name in another case with spaces around it, the name with one more
    character, or any text."""
    name = draw(STORED_NAME)
    how = draw(st.sampled_from(["same", "case", "extra_before", "extra_after", "any"]))
    padded = draw(PADDING) + name + draw(PADDING)
    if how == "same":
        return name, padded
    if how == "case":
        return name, draw(PADDING) + draw(st.sampled_from([name.upper(), name.lower(), name.swapcase()])) + draw(PADDING)
    if how == "extra_before":
        return name, draw(EXTRA) + name
    if how == "extra_after":
        return name, name + draw(EXTRA)
    return name, draw(ANY_TEXT)


@pytest.fixture(scope="module")
def paths(tmp_path_factory: pytest.TempPathFactory) -> WorkshopPaths:
    root = tmp_path_factory.mktemp("prop19")
    make_workshop_layout(root)
    found = WorkshopPaths.discover(root)
    (found.parts / PACK).mkdir()
    return found


def seed(paths: WorkshopPaths, name: str, notes: bytes, *, critical: bool = True) -> tuple[bytes, bytes]:
    """Write ``shelf.json`` with one entry and ``notes.md``; return their bytes."""
    entry = ShelfEntry(PACK, name, "Mixer", 2, 1, None, critical, None, "2026-01-02")
    shelf = shelf_document([entry])
    paths.shelf_file.write_bytes(shelf)
    (paths.parts / PACK / "notes.md").write_bytes(notes)
    return shelf, notes


def files(paths: WorkshopPaths) -> tuple[bytes, bytes]:
    return paths.shelf_file.read_bytes(), (paths.parts / PACK / "notes.md").read_bytes()


def assert_cleared_with_one_line(paths: WorkshopPaths, before: tuple[bytes, bytes]) -> None:
    shelf, notes = files(paths)
    (entry,) = parse_shelf(shelf)
    assert entry.safety_critical is False
    assert shelf == shelf_document([ShelfEntry(PACK, entry.name, "Mixer", 2, 1, None, False, None, "2026-01-02")])
    old_notes = before[1]
    assert notes.startswith(old_notes)
    added = notes[len(old_notes) :]
    # exactly one added line (plus the line break that ended the old last line, if it had none)
    assert added.lstrip(b"\r\n").rstrip(b"\r\n").decode("utf-8") == NOTE_LINE
    assert added.count(NOTE_LINE.encode("utf-8")) == 1


@settings(max_examples=100, deadline=None)
@given(pair=name_and_typed(), notes=NOTES)
def test_the_flag_clears_exactly_when_the_trimmed_names_match_ignoring_case(
    paths: WorkshopPaths, pair: tuple[str, str], notes: bytes
) -> None:
    name, typed = pair
    assume(bool(name))
    saved = seed(paths, name, notes)
    stored = parse_shelf(saved[0])[0].name
    store = ShelfStore(paths, today=lambda: TODAY)
    if typed.strip().casefold() == stored.casefold():
        assert store.set_safety(PACK, False, typed).safety_critical is False
        assert_cleared_with_one_line(paths, saved)
    else:
        with pytest.raises(ShelfRefused) as refused:
            store.set_safety(PACK, False, typed)
        assert refused.value.code == "confirm_mismatch"
        assert files(paths) == saved


@settings(max_examples=100, deadline=None)
@given(name=ASCII_NAME, failing_move=st.sampled_from([1, 2]), notes=NOTES)
def test_a_failure_of_either_write_leaves_both_files_unchanged(
    paths: WorkshopPaths, name: str, failing_move: int, notes: bytes
) -> None:
    saved = seed(paths, name, notes)
    moves = 0

    def replace(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        nonlocal moves
        moves += 1
        if moves == failing_move:
            raise OSError("injected failure")
        os.replace(source, target)

    with pytest.raises(ShelfRefused) as refused:
        ShelfStore(paths, today=lambda: TODAY, replace=replace).set_safety(PACK, False, name)
    assert refused.value.code == "write_failed"
    assert files(paths) == saved
    leftovers = [p.name for p in paths.workshop.iterdir() if p.name.endswith(".tmp")] + [
        p.name for p in (paths.parts / PACK).iterdir() if p.name.endswith(".tmp")
    ]
    assert leftovers == []


def test_setting_the_flag_needs_no_typed_name_and_touches_only_shelf_json(paths: WorkshopPaths) -> None:
    _, saved_notes = seed(paths, "Seal", b"# Seal\n", critical=False)
    entry = ShelfStore(paths, today=lambda: TODAY).set_safety(PACK, True, "anything")
    assert entry.safety_critical is True
    assert files(paths)[1] == saved_notes
    assert parse_shelf(files(paths)[0])[0].safety_critical is True


def test_the_notes_line_keeps_the_files_line_endings(paths: WorkshopPaths) -> None:
    seed(paths, "Seal", b"# Seal\r\n\r\n- a line\r\n")
    ShelfStore(paths, today=lambda: TODAY).set_safety(PACK, False, "  seal ")
    assert files(paths)[1] == b"# Seal\r\n\r\n- a line\r\n" + NOTE_LINE.encode("utf-8") + b"\r\n"


def test_a_missing_notes_file_is_started_with_the_line(paths: WorkshopPaths) -> None:
    seed(paths, "Seal", b"")
    Path(paths.parts / PACK / "notes.md").unlink()
    ShelfStore(paths, today=lambda: TODAY).set_safety(PACK, False, "Seal")
    assert files(paths)[1] == NOTE_LINE.encode("utf-8") + b"\n"
