"""Slicer_Finder tests (Req 12.2, 12.3). Offline: stand-in files under temporary roots and a stand-in start."""

from __future__ import annotations

import itertools
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
import workshop_slicers as ss
from hypothesis import given, settings
from hypothesis import strategies as st
from workshop_slicers import (
    Slicer,
    SlicerRoots,
    SlicerStartError,
    find_slicers,
    start_slicer,
)

ABSOLUTE_STL = {
    "windows": "C:\\repo\\tools\\TL1_x\\part.stl",
    "macos": "/repo/tools/TL1_x/part.stl",
    "linux": "/repo/tools/TL1_x/part.stl",
}


def _place(root: Path, system: str, ids: set[str], cura_versions: list[str]) -> SlicerRoots:
    """Create stand-in files for the wanted slicers and return the roots."""
    if system == "windows":
        base = root / "ProgramFiles"
        base.mkdir()
        for spec in ss._SPECS:
            if spec.id in ids:
                exe = base.joinpath(*spec.windows)
                exe.parent.mkdir(parents=True, exist_ok=True)
                exe.write_bytes(b"")
        if "cura" in ids:
            for version in cura_versions:
                exe = base / f"UltiMaker Cura {version}" / ss._CURA_EXE
                exe.parent.mkdir(parents=True, exist_ok=True)
                exe.write_bytes(b"")
        return SlicerRoots("windows", program_files=str(base))
    if system == "macos":
        base = root / "Applications"
        base.mkdir()
        for spec in ss._SPECS:
            if spec.id in ids:
                (base / spec.macos).mkdir()
        if "cura" in ids:
            (base / ss._CURA_BUNDLE).mkdir()
        return SlicerRoots("macos", applications=str(base))
    first, second = root / "exports1", root / "exports2"
    first.mkdir()
    second.mkdir()
    for index, spec in enumerate(s for s in ss._SPECS if s.id in ids):
        (second if index % 2 else first).joinpath(spec.flatpak).write_bytes(b"")
    return SlicerRoots("linux", flatpak_exports=(str(first), str(second)))


_EXAMPLES = itertools.count()


@pytest.fixture(scope="module")
def scratch() -> Iterator[Path]:
    """One temporary folder for every example of the property below."""
    with tempfile.TemporaryDirectory() as raw:
        yield Path(raw)


_VERSIONS = st.lists(
    st.from_regex(r"[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,2}", fullmatch=True), min_size=1, max_size=3, unique=True
)


@settings(max_examples=30)
@given(
    system=st.sampled_from(["windows", "macos", "linux"]),
    ids=st.sets(st.sampled_from(list(ss.SLICER_IDS))),
    versions=_VERSIONS,
)
def test_finder_reports_exactly_present_slicers_and_starts_safely(
    scratch: Path, system: str, ids: set[str], versions: list[str]
) -> None:
    """**Validates: Requirements 12.2, 12.3**"""
    root = scratch / f"example{next(_EXAMPLES)}"  # a new folder per example, all removed with the module's folder
    root.mkdir()
    roots = _place(root, system, ids, versions)
    found = find_slicers(roots)
    expected = {i for i in ids if not (i == "cura" and system == "linux")}
    assert [s.id for s in found] == [i for i in ss.SLICER_IDS if i in expected]
    stl = ABSOLUTE_STL[system]
    for slicer in found:
        calls: list[list[str]] = []
        args = start_slicer(slicer, stl, start=calls.append)
        assert calls == [args]
        if system == "macos":
            assert args == ["/usr/bin/open", "-a", slicer.path, stl]
        else:
            assert args == [slicer.path, stl]
        assert stl in args and sum(a.lower().endswith(".stl") for a in args) == 1


def test_empty_roots_find_nothing(tmp_path: Path) -> None:
    assert find_slicers(SlicerRoots("windows", program_files=str(tmp_path))) == []
    assert find_slicers(SlicerRoots("macos", applications=str(tmp_path))) == []
    assert find_slicers(SlicerRoots("linux", flatpak_exports=(str(tmp_path),))) == []
    assert find_slicers(SlicerRoots("windows", program_files=str(tmp_path / "missing"))) == []
    assert find_slicers(SlicerRoots("windows")) == []


def test_cura_reports_highest_version_and_ignores_other_folders(tmp_path: Path) -> None:
    roots = _place(tmp_path, "windows", {"cura"}, ["5.9.0", "5.10.1", "5.2.0"])
    base = Path(roots.program_files)
    (base / "UltiMaker Cura 9.9.9").mkdir()  # no program inside
    (base / "UltiMaker Cura 9.9.9-evil name").mkdir()
    (base / "Cura 8.0.0").mkdir()
    found = find_slicers(roots)
    assert [s.path for s in found] == [str(base / "UltiMaker Cura 5.10.1" / ss._CURA_EXE)]


def test_cura_release_ranks_above_prerelease(tmp_path: Path) -> None:
    base = tmp_path / "pf"
    for name in ("UltiMaker Cura 5.9.0-beta.1", "UltiMaker Cura 5.9.0"):
        (base / name).mkdir(parents=True)
        (base / name / ss._CURA_EXE).write_bytes(b"")
    found = find_slicers(SlicerRoots("windows", program_files=str(base)))
    assert [s.path for s in found] == [str(base / "UltiMaker Cura 5.9.0" / ss._CURA_EXE)]


def test_flatpak_found_in_either_exports_folder(tmp_path: Path) -> None:
    only_second = tmp_path / "b"
    only_second.mkdir()
    (only_second / "com.prusa3d.PrusaSlicer").write_bytes(b"")
    found = find_slicers(SlicerRoots("linux", flatpak_exports=(str(tmp_path / "a"), str(only_second))))
    assert [s.id for s in found] == ["prusaslicer"]


def test_start_refuses_relative_stl_and_vanished_slicer(tmp_path: Path) -> None:
    exe = tmp_path / "prusa-slicer.exe"
    exe.write_bytes(b"")
    slicer = Slicer("prusaslicer", "PrusaSlicer", str(exe), "windows")
    calls: list[list[str]] = []
    with pytest.raises(SlicerStartError) as relative:
        start_slicer(slicer, "part.stl", start=calls.append)
    assert relative.value.code == "stl_not_absolute"
    exe.unlink()
    with pytest.raises(SlicerStartError) as gone:
        start_slicer(slicer, ABSOLUTE_STL["windows"], start=calls.append)
    assert gone.value.code == "slicer_gone"
    assert calls == []


def test_start_failure_becomes_a_reason_code(tmp_path: Path) -> None:
    exe = tmp_path / "x"
    exe.write_bytes(b"")
    slicer = Slicer("orcaslicer", "OrcaSlicer", str(exe), "linux")

    def failing(_args: list[str]) -> None:
        raise OSError("boom")

    with pytest.raises(SlicerStartError) as error:
        start_slicer(slicer, ABSOLUTE_STL["linux"], start=failing)
    assert error.value.code == "start_failed"


def test_the_environment_roots_follow_the_system() -> None:
    windows = SlicerRoots.from_environment("windows", {"ProgramFiles": "C:\\PF", "ProgramW6432": "D:\\PF64"})
    assert windows.program_files == "D:\\PF64"
    assert SlicerRoots.from_environment("windows", {"ProgramFiles": "C:\\PF"}).program_files == "C:\\PF"
    assert SlicerRoots.from_environment("windows", {}).program_files == ""
    assert SlicerRoots.from_environment("macos", {}).applications == "/Applications"
    assert SlicerRoots.from_environment("linux", {}).flatpak_exports


def test_free_slicer_link_is_https() -> None:
    assert ss.FREE_SLICER_URL.startswith("https://www.prusa3d.com/")
