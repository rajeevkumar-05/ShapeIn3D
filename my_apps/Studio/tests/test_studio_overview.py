"""Property 5: every file situation gives exactly one card state."""

from __future__ import annotations

import hashlib
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st
from studio_harness import DESIGN, FAILS_TEXT, PASSES_TEXT, call, make_app, settle, write_pack
from studio_report import ParsedFinding, ParsedReport, Unreadable
from studio_status import PENDING_LIMIT_NS, PackFacts, compute_status

SECOND = 1_000_000_000
NOW = 10_000_000 * SECOND
STATES = {"passes", "fails", "kiro_working", "not_checked", "no_design", "cant_be_read"}


def report_of(kind: str) -> ParsedReport | Unreadable | None:
    if kind == "none":
        return None
    if kind == "passes":
        return ParsedReport("PASSES EVERY CHECK", ())
    if kind == "fails":
        return ParsedReport("FAILS: 1 findings", (ParsedFinding("min_wall", "wall too thin"),))
    return Unreadable("the first line is not one of the two forms")


@given(
    design_exists=st.booleans(),
    loads=st.booleans(),
    kind=st.sampled_from(["none", "passes", "fails", "unreadable"]),
    age_s=st.integers(0, 3 * 900),
    report_delta_s=st.integers(-100, 100),
    stl_present=st.booleans(),
    approved=st.booleans(),
)
def test_every_file_situation_gives_exactly_one_card_state(
    design_exists: bool,
    loads: bool,
    kind: str,
    age_s: int,
    report_delta_s: int,
    stl_present: bool,
    approved: bool,
) -> None:
    """**Validates: Requirements 3.3**"""
    design_mtime = NOW - age_s * SECOND
    report = report_of(kind)
    facts = PackFacts(
        name="OB1_x",
        now_ns=NOW,
        design_exists=design_exists,
        design_loads=loads,
        design_mtime_ns=design_mtime,
        report=report,
        report_mtime_ns=None if report is None else design_mtime + report_delta_s * SECOND,
        stl_mtime_ns=design_mtime if stl_present else None,
        approved=approved,
    )
    status = compute_status(facts)
    assert status.card_state in STATES
    current = report is not None and report_delta_s >= 0
    if not design_exists:
        expected = "no_design"
    elif not loads:
        expected = "cant_be_read"
    elif not current:
        expected = "kiro_working" if age_s * SECOND < PENDING_LIMIT_NS else "not_checked"
    elif kind == "passes":
        expected = "passes"
    elif kind == "fails":
        expected = "fails"
    else:
        expected = "not_checked"
    assert status.card_state == expected
    assert status.approved is approved


# --- Property 6: the cards ---------------------------------------------------------------------------------------------

_TITLE_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cc", "Cs", "Zs", "Zl", "Zp")), min_size=1, max_size=20
)
_TITLES = st.one_of(
    st.just(("missing", None)),
    st.just(("broken", None)),
    st.just(("blank", "   ")),
    st.just(("number", 5)),
    st.just(("empty", "")),
    _TITLE_TEXT.map(lambda text: ("text", text)),
)
_SUFFIX = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_", min_size=1, max_size=12)
_NOT_PACKS = st.sets(st.sampled_from(["drafts", "OB0_x", "ob1_x", "OB_x", "notes", "OB1", "tmp_1", "OB2-x", "OB3_Up"]))


def _write_answers(folder: Path, kind: str, value: object) -> None:
    if kind == "missing":
        return
    if kind == "broken":
        (folder / "answers.json").write_text("{not json", encoding="utf-8")
        return
    (folder / "answers.json").write_text(json.dumps({"object": value, "answers": []}), encoding="utf-8")


@settings(max_examples=30)
@given(
    numbers=st.sets(st.integers(min_value=1, max_value=400), max_size=8),
    suffixes=st.lists(_SUFFIX, min_size=8, max_size=8),
    titles=st.lists(_TITLES, min_size=8, max_size=8),
    others=_NOT_PACKS,
)
def test_cards_are_one_per_pack_in_descending_order_with_the_right_title(
    numbers: set[int], suffixes: list[str], titles: list[tuple[str, object]], others: set[str]
) -> None:
    """**Property 6: Cards are one per pack, in descending OB number, with the right title**

    **Validates: Requirements 3.1, 3.2, 3.7**
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        expected: dict[str, str] = {}
        for number, suffix, (kind, value) in zip(sorted(numbers), suffixes, titles, strict=False):
            name = f"OB{number}_{suffix}"
            folder = write_pack(root, name, answers=None, notes=None)
            _write_answers(folder, kind, value)
            fallback = name.replace("_", " ")
            expected[name] = value if kind == "text" and isinstance(value, str) else fallback
        for other in others:
            (root / "packs" / other).mkdir(parents=True, exist_ok=True)
        app, paths, _ = make_app(root)
        try:
            settle(app)
            body = call(app, paths, "GET", "/api/overview?view=list").body
        finally:
            app.close()
        cards = body["packs"]
        assert [c["pack"] for c in cards] == sorted(expected, key=lambda n: int(n[2:].split("_")[0]), reverse=True)
        assert len({c["pack"] for c in cards}) == len(cards)
        assert {c["pack"]: c["title"] for c in cards} == expected
        assert sorted(body["skipped"]["folders"]) == sorted(others)
        if others:
            assert all(name in body["skipped"]["text"] for name in others)
        else:
            assert body["skipped"]["text"] is None


# --- Examples of Requirement 22.3 ----------------------------------------------------------------------------------


def _answers_approving(sha: str) -> bytes:
    entry = {
        "stage": "checkpoint 2",
        "question": "Do you approve the checked part?",
        "answer": f"Approved in ShapeIn3D Studio: version 1, design {sha[:12]}.",
        "source": "the person, ShapeIn3D Studio, 2026-01-01",
    }
    return json.dumps({"object": "Approved cup", "answers": [entry]}, indent=2).encode("utf-8")


def _utc_text(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime_ns / 1e9, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_every_card_state_with_report_dates(tmp_path: Path) -> None:
    """**Validates: Requirements 22.3, 3.1, 3.3, 3.6, 3.7**"""
    root = tmp_path / "repo"
    sha = hashlib.sha256(DESIGN).hexdigest()
    write_pack(root, "OB1_passes", report=PASSES_TEXT, stl="part.stl")
    write_pack(root, "OB2_fails", report=FAILS_TEXT, stl="part_NOT_OK.stl")
    write_pack(root, "OB3_working", design_age_s=5)
    write_pack(root, "OB4_stale", design_age_s=2000)
    write_pack(root, "OB5_nodesign", design=None)
    write_pack(root, "OB6_broken", report=PASSES_TEXT, stl="part.stl")
    write_pack(root, "OB7_approved", report=PASSES_TEXT, stl="part.stl", answers=_answers_approving(sha))
    (root / "packs" / "drafts").mkdir()

    def loader(folder: Path) -> object:
        if folder.name == "OB6_broken":
            raise ValueError("cannot be read")
        return None

    app, paths, _ = make_app(root, loader=loader)
    try:
        settle(app)
        body = call(app, paths, "GET", "/api/overview?view=list").body
    finally:
        app.close()
    cards = {c["pack"]: c for c in body["packs"]}
    assert [c["pack"] for c in body["packs"]] == [f"OB{n}_{s}" for n, s in (
        (7, "approved"), (6, "broken"), (5, "nodesign"), (4, "stale"), (3, "working"), (2, "fails"), (1, "passes"))]
    states = {name: card["state"] for name, card in cards.items()}
    assert states == {
        "OB1_passes": "passes",
        "OB2_fails": "fails",
        "OB3_working": "kiro_working",
        "OB4_stale": "not_checked",
        "OB5_nodesign": "no_design",
        "OB6_broken": "cant_be_read",
        "OB7_approved": "passes",
    }
    assert cards["OB7_approved"]["approved"] is True and cards["OB1_passes"]["approved"] is False
    assert cards["OB7_approved"]["title"] == "Approved cup"
    assert cards["OB2_fails"]["stateText"] == "FAILS: 1"
    for name in ("OB1_passes", "OB2_fails", "OB7_approved"):
        assert cards[name]["reportTime"] == _utc_text(root / "packs" / name / "report.txt")
    assert cards["OB3_working"]["reportTime"] is None and cards["OB4_stale"]["reportTime"] is None
    assert body["skipped"]["folders"] == ["drafts"]
    assert "drafts" in body["skipped"]["text"] and "OB<n>_<name>" in body["skipped"]["text"]


def test_an_empty_packs_folder_says_no_objects_yet(tmp_path: Path) -> None:
    """**Validates: Requirements 22.3, 3.6**"""
    root = tmp_path / "repo"
    app, paths, _ = make_app(root)
    try:
        settle(app)
        body = call(app, paths, "GET", "/api/overview?view=list").body
    finally:
        app.close()
    assert body["packs"] == []
    assert body["nextStep"] == "Finish the welcome checklist"  # the welcome is shown on a new machine
    assert body["skipped"] == {"folders": [], "text": None}


def test_the_empty_list_line_once_the_welcome_is_finished(tmp_path: Path) -> None:
    """**Validates: Requirements 22.3, 3.6, 14.1**"""
    root = tmp_path / "repo"
    app, paths, _ = make_app(root)
    try:
        settle(app)
        app.state.update(lambda state: state.__setitem__("welcome", {"finished": True}))
        body = call(app, paths, "GET", "/api/overview?view=list").body
    finally:
        app.close()
    assert body["packs"] == []
    assert body["nextStep"] == "No objects yet: click Make something new"


# --- Property 7 ------------------------------------------------------------------------------------------------------

_PACK_POOL = ["OB1_cup", "OB2_vase", "OB3_hook", "OB10_box"]
_LAST_PACKS = st.one_of(
    st.sampled_from(_PACK_POOL + ["OB4_gone", "ob1_cup", "OB0_zero", "drafts", "..", "OB1_cup/..", ""]),
    st.text(max_size=12),
)


@settings(max_examples=30)
@given(existing=st.sets(st.sampled_from(_PACK_POOL)), last_pack=st.one_of(st.none(), _LAST_PACKS))
def test_the_reopen_route_follows_the_saved_pack(existing: set[str], last_pack: str | None) -> None:
    # Feature: app-01-studio, Property 7: The reopen route follows the saved pack
    """**Property 7: The reopen route follows the saved pack**

    **Validates: Requirements 1.11**
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        for name in sorted(existing):
            write_pack(root, name)
        app, paths, _ = make_app(root)
        try:
            settle(app)
            if last_pack is not None:
                app.state.update(lambda state: state.__setitem__("lastPack", last_pack))
            body = call(app, paths, "GET", "/api/overview?view=list").body
        finally:
            app.close()
    expected = last_pack if last_pack is not None and last_pack in existing else None
    assert body["settings"]["lastPack"] == expected
