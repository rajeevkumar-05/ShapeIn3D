"""Property 10: A Pack name resolves only inside its own folder (Requirement 2.3).

For any string, ``pack_dir`` returns a folder only when the string matches ``^(TL|PT)[1-9][0-9]*_[a-z0-9_]+$``, is at
most 80 characters and resolves, with links followed, to a folder directly inside the real ``tools/`` for ``TL`` or
the real ``parts/`` for ``PT`` whose name equals the string; every other string is refused.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
import workshop_paths as wp
from conftest import make_workshop_layout
from hypothesis import given, settings
from hypothesis import strategies as st

# The rule of the property, written again here so that the test does not lean on the module's own pattern.
RULE = re.compile(r"(TL|PT)[1-9][0-9]*_[a-z0-9_]+")

REAL_TOOLS = ["TL1_drill_guide", "TL2_a", "TL10_jig_for_the_long_part", "TL3_" + "a" * 76]
REAL_PARTS = ["PT1_pump_seal", "PT2_x_1", "PT20_knob"]
# Folders that exist but must never resolve.
WRONG_KIND_IN_TOOLS = ["PT5_in_tools"]
WRONG_KIND_IN_PARTS = ["TL5_in_parts"]
LINKED = ["TL6_link_out", "TL7_link_in", "TL8_same_name_elsewhere"]
TOO_LONG = "TL4_" + "a" * 77  # 81 characters, made as a real folder when the system allows it


@pytest.fixture(scope="module")
def layout(tmp_path_factory: pytest.TempPathFactory) -> Iterator[wp.WorkshopPaths]:
    root = tmp_path_factory.mktemp("prop10") / "repo"
    root.mkdir()
    make_workshop_layout(root)
    paths = wp.WorkshopPaths.discover(root)
    for name in REAL_TOOLS:
        (paths.tools / name).mkdir()
    for name in REAL_PARTS:
        (paths.parts / name).mkdir()
    for name in WRONG_KIND_IN_TOOLS:
        (paths.tools / name).mkdir()
    for name in WRONG_KIND_IN_PARTS:
        (paths.parts / name).mkdir()
    try:
        (paths.tools / TOO_LONG).mkdir()
    except OSError:
        pass
    outside = root / "outside"
    (outside / "TL6_link_out").mkdir(parents=True)
    (outside / "TL8_same_name_elsewhere").mkdir(parents=True)
    (paths.parts / "PT9_target").mkdir()
    _link(paths.tools / "TL6_link_out", outside / "TL6_link_out")
    _link(paths.tools / "TL7_link_in", paths.parts / "PT9_target")
    _link(paths.tools / "TL8_same_name_elsewhere", outside / "TL8_same_name_elsewhere")
    yield paths


def _link(link: Path, target: Path) -> None:
    """A link to a folder: a symbolic link, or on Windows without that right a junction. No link: no entry."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=False)


POOL = REAL_TOOLS + REAL_PARTS + WRONG_KIND_IN_TOOLS + WRONG_KIND_IN_PARTS + LINKED + [TOO_LONG, "PT9_target"]
AFFIXES = ["", "./", "../", "..\\", "/", "\\", " ", "\n", "\x00", "%2e", "x", "_", "TL1_", "PT1_", ".", ".."]

names = st.one_of(
    st.sampled_from(POOL),
    st.text(max_size=100),
    st.text(alphabet="TLPT0123456789_abcxyzXYZ./\\% :\n\x00", max_size=100),
    st.from_regex(RULE, fullmatch=True),
    st.builds(lambda base, pre, post: pre + base + post, st.sampled_from(POOL), st.sampled_from(AFFIXES), st.sampled_from(AFFIXES)),
    st.builds(lambda base: base.swapcase(), st.sampled_from(POOL)),
    st.builds(lambda n: "TL1_" + "a" * n, st.integers(min_value=70, max_value=90)),
)


def _real_folders(paths: wp.WorkshopPaths) -> dict[str, str]:
    """name -> prefix for every real (not linked) folder directly inside the right parent."""
    found: dict[str, str] = {}
    for prefix, parent in (("TL", paths.tools), ("PT", paths.parts)):
        for entry in parent.iterdir():
            linked = entry.is_symlink() or os.path.isjunction(entry)
            if entry.is_dir() and not linked and entry.name.startswith(prefix):
                found[entry.name] = prefix
    return found


@settings(max_examples=100, deadline=None)
@given(name=names)
def test_a_name_resolves_only_inside_its_own_folder(layout: wp.WorkshopPaths, name: str) -> None:
    result = wp.pack_dir(layout, name)
    real = _real_folders(layout)
    allowed = RULE.fullmatch(name) is not None and len(name) <= 80 and name in real
    if not allowed:
        assert result is None
        return
    assert result is not None
    parent = layout.tools if name.startswith("TL") else layout.parts
    assert result.name == name
    assert os.path.normcase(os.path.realpath(result.parent)) == os.path.normcase(os.path.realpath(parent))
    assert os.path.normcase(str(result)) == os.path.normcase(os.path.realpath(result))


def test_every_listed_real_pack_resolves(layout: wp.WorkshopPaths) -> None:
    for name in REAL_TOOLS + REAL_PARTS:
        assert wp.pack_dir(layout, name) is not None


def test_the_unwanted_folders_do_not_resolve(layout: wp.WorkshopPaths) -> None:
    for name in WRONG_KIND_IN_TOOLS + WRONG_KIND_IN_PARTS + LINKED + [TOO_LONG]:
        assert wp.pack_dir(layout, name) is None
