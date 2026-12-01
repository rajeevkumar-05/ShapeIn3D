"""Slicer_Finder tests (Property 27). Offline: stand-in files under temporary roots and a stand-in start."""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from studio_harness import DESIGN, PASSES_TEXT, call, make_app, settle, write_pack

import studio_slicers as ss
from studio_slicers import Slicer, SlicerRoots, SlicerStartError, find_slicers, start_slicer

ABSOLUTE_STL = {
    "windows": "C:\\repo\\packs\\OB1_x\\part.stl",
    "macos": "/repo/packs/OB1_x/part.stl",
    "linux": "/repo/packs/OB1_x/part.stl",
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


_VERSIONS = st.lists(
    st.from_regex(r"[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,2}", fullmatch=True), min_size=1, max_size=3, unique=True
)


@given(
    system=st.sampled_from(["windows", "macos", "linux"]),
    ids=st.sets(st.sampled_from(list(ss.SLICER_IDS))),
    versions=_VERSIONS,
)
def test_finder_reports_exactly_present_slicers_and_starts_safely(
    system: str, ids: set[str], versions: list[str]
) -> None:
    """**Validates: Requirements 12.1, 12.4**"""
    with tempfile.TemporaryDirectory() as tmp:
        roots = _place(Path(tmp), system, ids, versions)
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


def test_free_slicer_link_is_https() -> None:
    assert ss.FREE_SLICER_URL.startswith("https://www.prusa3d.com/")


# --- Property 28: download serves only the current passing STL ----------------------------------------------------------

_REPORTS = [PASSES_TEXT, "FAILS: 1 findings\nmin_wall: wall too thin\n", "garbage\n", None]


@settings(max_examples=30)
@given(
    report=st.sampled_from(_REPORTS),
    report_delta_s=st.sampled_from([-5, 0, 3]),
    stl=st.sampled_from(["none", "not_ok_only", "older", "same", "newer", "both"]),
    loads=st.booleans(),
)
def test_download_serves_only_the_current_passing_stl(
    report: str | None, report_delta_s: int, stl: str, loads: bool
) -> None:
    """**Property 28: Download serves only the current passing STL**

    **Validates: Requirements 12.6, 9.5**
    """
    ok_name = None if stl in ("none", "not_ok_only") else "part.stl"
    delta = {"older": -5, "same": 0, "newer": 3, "both": 3}.get(stl, 0)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        folder = write_pack(root, "OB4_mug", report=report, report_delta_s=report_delta_s, stl=ok_name, stl_delta_s=delta)
        if stl in ("not_ok_only", "both"):
            (folder / "part_NOT_OK.stl").write_text("solid NOTOK\nendsolid NOTOK\n", encoding="utf-8")
        app, paths, _ = make_app(root, loader=(lambda f: None) if loads else _unreadable)
        try:
            settle(app)
            response = call(app, paths, "GET", "/api/packs/OB4_mug/part.stl")
        finally:
            app.close()
        holds = (
            loads
            and report == PASSES_TEXT
            and report_delta_s >= 0
            and stl in ("same", "newer", "both")
        )
        if holds:
            assert response.status == 200
            assert response.body == (folder / "part.stl").read_bytes()
            assert response.headers["Content-Disposition"] == 'attachment; filename="OB4_mug.stl"'
        else:
            assert response.status == 409 and response.body["error"]["code"] == "not_ready"
        assert b"NOTOK" not in (response.body if isinstance(response.body, bytes) else b"")


def _unreadable(folder: Path) -> object:
    raise ValueError("the design cannot be read")


# --- Examples of Requirement 22.7 ----------------------------------------------------------------------------------


def _approved_answers() -> bytes:
    sha = hashlib.sha256(DESIGN).hexdigest()
    entry = {"stage": "checkpoint 2", "question": "q", "answer": f"Approved in ShapeIn3D Studio: version 1, design {sha[:12]}.", "source": "s"}
    return json.dumps({"object": "A mug", "answers": [entry]}).encode("utf-8")


def test_no_slicer_found_offers_download_and_the_free_slicer_link(tmp_path: Path) -> None:
    """**Validates: Requirements 22.7, 12.5, 12.7**"""
    root = tmp_path / "repo"
    write_pack(root, "OB1_mug", report=PASSES_TEXT, stl="part.stl", answers=_approved_answers())
    empty_roots = SlicerRoots("windows", program_files=str(tmp_path / "nothing"))
    app, paths, started = make_app(root, slicer_roots=empty_roots)
    try:
        settle(app)
        app.state.update(lambda state: state.__setitem__("welcome", {"finished": True}))
        view = call(app, paths, "GET", "/api/packs/OB1_mug").body
        opened = call(app, paths, "POST", "/api/packs/OB1_mug/open-in-slicer", {"slicer": "prusaslicer"})
        download = call(app, paths, "GET", "/api/packs/OB1_mug/part.stl")
    finally:
        app.close()
    assert view["gate"]["holds"] is True and view["slicers"] == []
    assert view["slicerLink"] == ss.FREE_SLICER_URL
    assert view["nextStep"] == "Download the STL and open it in your slicer to print"
    assert opened.status == 404 and opened.body["error"]["code"] == "no_such_slicer"
    assert download.status == 200 and started == []


def test_a_found_slicer_gets_only_the_program_and_the_absolute_stl_path(tmp_path: Path) -> None:
    """**Validates: Requirements 22.7, 12.4**"""
    root = tmp_path / "repo"
    folder = write_pack(root, "OB1_mug", report=PASSES_TEXT, stl="part.stl")
    app, paths, started = make_app(root)
    try:
        settle(app)
        view = call(app, paths, "GET", "/api/packs/OB1_mug").body
        opened = call(app, paths, "POST", "/api/packs/OB1_mug/open-in-slicer", {"slicer": "prusaslicer"})
    finally:
        app.close()
    assert [s["id"] for s in view["slicers"]] == ["prusaslicer"]
    assert opened.status == 200 and opened.body == {"opening": "PrusaSlicer"}
    assert len(started) == 1 and len(started[0]) == 2
    assert started[0][1] == str((folder / "part.stl").resolve()) and Path(started[0][1]).is_absolute()
    assert started[0][0].lower().endswith(("prusa-slicer.exe", "com.prusa3d.prusaslicer"))


def test_a_start_that_fails_gives_a_plain_message_and_offers_download(tmp_path: Path) -> None:
    """**Validates: Requirements 22.7, 12.5**"""
    root = tmp_path / "repo"
    write_pack(root, "OB1_mug", report=PASSES_TEXT, stl="part.stl")

    def failing(args: list[str]) -> None:
        raise OSError("boom")

    app, paths, _ = make_app(root, slicer_start=failing)
    try:
        settle(app)
        opened = call(app, paths, "POST", "/api/packs/OB1_mug/open-in-slicer", {"slicer": "prusaslicer"})
        download = call(app, paths, "GET", "/api/packs/OB1_mug/part.stl")
    finally:
        app.close()
    assert opened.status == 500 and opened.body["error"]["code"] == "slicer_failed"
    message = opened.body["error"]["message"]
    assert "Download STL" in message and "boom" not in message and "OSError" not in message
    assert download.status == 200
