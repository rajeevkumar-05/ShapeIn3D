"""Properties 17 to 20 of Mold & Magic's design, as they hold for BenchKeeper's HistoryKeeper (no network, no API key).

Copied from Mold & Magic's History tests: the keeper writes inside ``tools/<pack>/history/`` and ``parts/<pack>/history/``.
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import make_workshop_layout
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from workshop_history import HistoryKeeper, copy_name, rule_changes
from workshop_paths import WorkshopPaths
from workshop_report import ParsedFinding, ParsedReport

PACK = "TL1_test_pack"
RULES = ("sound_mesh", "fits_bed", "flat_base", "overhang", "min_wall", "hole_edge", "no_collision", "joins", "strength")
CONTENTS = [b'{"v":%d}\n' % i for i in range(4)]
BAD_CONTENTS = {2}  # content ids that do not load

FIXTURE_OK = settings(max_examples=20, suppress_health_check=[HealthCheck.function_scoped_fixture])


def _clock() -> Callable[[], str]:
    ticks = iter(range(10**6))
    return lambda: f"2026-12-01T10:00:{next(ticks) % 60:02d}+00:00"


def _report(rules: list[str]) -> ParsedReport:
    if not rules:
        return ParsedReport("PASSES EVERY CHECK", ())
    findings = tuple(ParsedFinding(rule, f"{rule} problem") for rule in rules)
    return ParsedReport(f"FAILS: {len(findings)} findings", findings)


def _paths(root: Path) -> WorkshopPaths:
    make_workshop_layout(root)
    return WorkshopPaths.discover(root)


def _keeper(root: Path, pack: str = PACK) -> HistoryKeeper:
    paths = _paths(root)
    (paths.tools if pack.startswith("TL") else paths.parts).joinpath(pack).mkdir(exist_ok=True)
    return HistoryKeeper(paths, clock=_clock())


def _folder(root: Path, pack: str = PACK) -> Path:
    return root / "my_apps" / "BenchKeeper" / ("tools" if pack.startswith("TL") else "parts") / pack / "history"


reports = st.one_of(st.none(), st.lists(st.sampled_from(RULES), unique=True, max_size=4).map(_report))
steps = st.lists(st.tuples(st.integers(0, len(CONTENTS) - 1), reports), min_size=1, max_size=8)  # each step writes files, so shorter sequences keep the cost of the examples down


def _look(keeper: HistoryKeeper, content_id: int, report: ParsedReport | None) -> None:
    bad = content_id in BAD_CONTENTS
    keeper.look(
        PACK,
        CONTENTS[content_id],
        problems=("a problem",) if bad else (),
        report=None if bad else report,
    )


# --- Property 17 -----------------------------------------------------------------------------------------------------


@settings(max_examples=20)
@given(steps)
def test_versions_are_the_distinct_contents_in_order(sequence: list[tuple[int, ParsedReport | None]]) -> None:
    """Versions are the distinct contents, numbered in order."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        keeper = _keeper(root)
        expected: list[int] = []
        for content_id, report in sequence:
            _look(keeper, content_id, report)
            if not expected or expected[-1] != content_id:
                expected.append(content_id)
            _look(keeper, content_id, report)  # looking again at the same content adds nothing
        versions = keeper.versions(PACK)
        assert [v.number for v in versions] == list(range(1, len(expected) + 1))
        assert [v.sha256 for v in versions] == [hashlib.sha256(CONTENTS[i]).hexdigest() for i in expected]
        for version, content_id in zip(versions, expected, strict=True):
            assert keeper.version_bytes(PACK, version.number) == CONTENTS[content_id]
            assert version.bytes == len(CONTENTS[content_id])
        # a new keeper reads the same Versions from the log
        assert [v.sha256 for v in HistoryKeeper(WorkshopPaths.discover(root)).versions(PACK)] == [v.sha256 for v in versions]


# --- Property 18 -----------------------------------------------------------------------------------------------------


@settings(max_examples=20)
@given(steps)
def test_each_version_gets_the_right_result(sequence: list[tuple[int, ParsedReport | None]]) -> None:
    """Each Version gets the right result, written once."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        keeper = _keeper(root)
        newest: int | None = None
        model: list[list[object]] = []  # [content_id, result kind or None, findings]
        for content_id, report in sequence:
            if newest != content_id:
                if model and model[-1][1] is None:
                    model[-1][1] = "not_checked"
                model.append([content_id, "cant_be_read" if content_id in BAD_CONTENTS else None, ()])
                newest = content_id
            if model[-1][1] is None and report is not None and content_id not in BAD_CONTENTS:
                model[-1][1] = "passes" if report.passes else "fails"
                model[-1][2] = tuple(f.line() for f in report.findings)
            _look(keeper, content_id, report)
        versions = keeper.versions(PACK)
        assert len(versions) == len(model)
        for version, (_, kind, findings) in zip(versions, model, strict=True):
            if kind is None:
                assert version.result is None
                continue
            assert version.result is not None
            assert version.result.result == kind
            if kind == "fails":
                assert version.result.findings == findings
            if kind == "cant_be_read":
                assert version.result.problems == ("a problem",)
        log = (_folder(root) / "history.jsonl").read_text(encoding="utf-8").splitlines()
        numbers = [json.loads(line)["number"] for line in log if json.loads(line)["record"] == "result"]
        assert len(numbers) == len(set(numbers))


# --- Property 19 -----------------------------------------------------------------------------------------------------

rule_lists = st.lists(st.sampled_from(RULES), unique=True, max_size=len(RULES))


@given(rule_lists, rule_lists)
def test_fixed_and_still_failing_are_set_differences(before: list[str], after: list[str]) -> None:
    changes = rule_changes([f"{r}: x (measured 1 mm)" for r in before], [f"{r}: y" for r in after])
    assert set(changes.fixed) == set(before) - set(after)
    assert set(changes.still_failing) == set(before) & set(after)
    assert len(changes.fixed) == len(set(changes.fixed))


@settings(max_examples=15)
@given(st.lists(rule_lists, min_size=2, max_size=2).filter(lambda pair: bool(pair[0])))
def test_keeper_lists_changes_between_consecutive_results(pair: list[list[str]]) -> None:
    before, after = pair
    with tempfile.TemporaryDirectory() as tmp:
        keeper = _keeper(Path(tmp))
        keeper.look(PACK, CONTENTS[0], report=_report(before))
        keeper.look(PACK, CONTENTS[1], report=_report(after))
        changes = keeper.changes(PACK, 2)
        assert changes is not None
        assert set(changes.fixed) == set(before) - set(after)
        assert set(changes.still_failing) == set(before) & set(after)
        assert keeper.changes(PACK, 1) is None


# --- Property 20 -----------------------------------------------------------------------------------------------------


def _hook_matchers(repo: Path) -> list[str]:
    found: list[str] = []
    for hook_file in (repo / ".kiro" / "hooks").glob("*.json"):
        data = json.loads(hook_file.read_text(encoding="utf-8"))
        for hook in data.get("hooks", []):
            if isinstance(hook.get("matcher"), str):
                found.append(hook["matcher"])
    return found


def _history_files(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in folder.iterdir()} if folder.is_dir() else {}


@FIXTURE_OK
@given(steps, st.integers(0, 8))
def test_history_is_append_only_with_safe_names(
    temp_repo_with_hooks: Path, sequence: list[tuple[int, ParsedReport | None]], restart_at: int
) -> None:
    """The History is append-only, no file is named design.json and no name matches a hook's matcher."""
    matchers = _hook_matchers(temp_repo_with_hooks)
    assert matchers  # the repository's hooks are read
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        keeper = _keeper(root)
        folder = _folder(root)
        previous: dict[str, bytes] = {}
        for index, (content_id, report) in enumerate(sequence):
            if index == restart_at:
                keeper = HistoryKeeper(WorkshopPaths.discover(root), clock=_clock())
            _look(keeper, content_id, report)
            current = _history_files(folder)
            for name, data in previous.items():
                if name == "history.jsonl":
                    assert current[name].startswith(data)
                else:
                    assert current[name] == data
            previous = current
        for name in previous:
            assert name == "history.jsonl" or re.fullmatch(r"v[0-9]+\.json", name)
            assert name != "design.json"
            for matcher in matchers:
                for shown in (
                    f"my_apps/BenchKeeper/tools/{PACK}/history/{name}",
                    f"my_apps\\BenchKeeper\\tools\\{PACK}\\history\\{name}",
                ):
                    assert re.search(matcher, shown) is None


# --- Examples --------------------------------------------------------------------------------------------------------


def test_a_part_pack_keeps_its_history_in_parts(tmp_path: Path) -> None:
    keeper = _keeper(tmp_path, "PT1_seal")
    keeper.look("PT1_seal", CONTENTS[0])
    assert (tmp_path / "my_apps" / "BenchKeeper" / "parts" / "PT1_seal" / "history" / copy_name(1)).read_bytes() == CONTENTS[0]
    assert not (tmp_path / "my_apps" / "BenchKeeper" / "tools" / "PT1_seal").exists()


def test_a_name_that_is_not_a_pack_is_refused(tmp_path: Path) -> None:
    keeper = HistoryKeeper(_paths(tmp_path))
    with pytest.raises(ValueError):
        keeper.look("OB1_old_style", CONTENTS[0])


def test_torn_last_line_is_skipped_and_numbers_stay_above_copy_names(tmp_path: Path) -> None:
    keeper = _keeper(tmp_path)
    keeper.look(PACK, CONTENTS[0])
    folder = _folder(tmp_path)
    (folder / copy_name(5)).write_bytes(b"left without a log line")  # a crash between copy and log
    with open(folder / "history.jsonl", "ab") as handle:
        handle.write(b'{"record":"version","number":2,"sha')  # torn
    fresh = HistoryKeeper(WorkshopPaths.discover(tmp_path), clock=_clock())
    assert [v.number for v in fresh.versions(PACK)] == [1]
    fresh.look(PACK, CONTENTS[1])
    assert [v.number for v in fresh.versions(PACK)] == [1, 6]
    assert (folder / copy_name(5)).read_bytes() == b"left without a log line"
    again = HistoryKeeper(WorkshopPaths.discover(tmp_path), clock=_clock())
    assert [v.number for v in again.versions(PACK)] == [1, 6]
    assert again.versions(PACK)[0].result is not None and again.versions(PACK)[0].result.result == "not_checked"


def test_unwritable_history_works_in_memory_and_says_so(tmp_path: Path) -> None:
    keeper = _keeper(tmp_path)
    _folder(tmp_path).write_bytes(b"a file, not a folder")
    keeper.look(PACK, CONTENTS[0])
    keeper.look(PACK, CONTENTS[1], report=_report([]))
    assert keeper.is_memory_only(PACK)
    assert keeper.note(PACK) == "The History could not be saved to disk, so it is kept only while BenchKeeper runs."
    versions = keeper.versions(PACK)
    assert [v.number for v in versions] == [1, 2]
    assert versions[0].result is not None and versions[0].result.result == "not_checked"
    assert versions[1].result is not None and versions[1].result.result == "passes"
    assert keeper.version_bytes(PACK, 2) == CONTENTS[1]


@settings(max_examples=15)
@given(st.booleans(), st.lists(st.sampled_from(RULES), unique=True, max_size=4))
def test_report_time_and_maybe_earlier_are_recorded_once(maybe_earlier: bool, rules: list[str]) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        keeper = _keeper(Path(tmp))
        keeper.look(PACK, CONTENTS[0], report=_report(rules), report_time="T1", maybe_earlier=maybe_earlier)
        keeper.look(PACK, CONTENTS[0], report=_report(["strength"]), report_time="T2", maybe_earlier=not maybe_earlier)
        for keeper_view in (keeper, HistoryKeeper(WorkshopPaths.discover(Path(tmp)))):
            result = keeper_view.versions(PACK)[0].result
            assert result is not None
            assert result.result == ("fails" if rules else "passes")
            assert result.report_time == "T1"
            assert result.maybe_earlier is maybe_earlier
