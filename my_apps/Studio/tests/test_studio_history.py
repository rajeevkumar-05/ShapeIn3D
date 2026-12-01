"""Properties 17 to 20 and a few examples for the HistoryKeeper (no network, no API key)."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from collections.abc import Callable
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from studio_history import HistoryKeeper, copy_name, rule_changes
from studio_report import ParsedFinding, ParsedReport

PACK = "OB1_test_pack"
RULES = ("sound_mesh", "fits_bed", "flat_base", "overhang", "min_wall", "hole_edge", "no_collision", "joins", "strength")
CONTENTS = [b'{"v":%d}\n' % i for i in range(4)]
BAD_CONTENTS = {2}  # content ids that do not load

FIXTURE_OK = settings(max_examples=40, suppress_health_check=[HealthCheck.function_scoped_fixture])


def _clock() -> Callable[[], str]:
    ticks = iter(range(10**6))
    return lambda: f"2026-12-01T10:00:{next(ticks) % 60:02d}+00:00"


def _report(rules: list[str]) -> ParsedReport:
    if not rules:
        return ParsedReport("PASSES EVERY CHECK", ())
    findings = tuple(ParsedFinding(rule, f"{rule} problem") for rule in rules)
    return ParsedReport(f"FAILS: {len(findings)} findings", findings)


def _keeper(root: Path) -> HistoryKeeper:
    (root / "packs" / PACK).mkdir(parents=True, exist_ok=True)
    return HistoryKeeper(root / "packs", clock=_clock())


reports = st.one_of(st.none(), st.lists(st.sampled_from(RULES), unique=True, max_size=4).map(_report))
steps = st.lists(st.tuples(st.integers(0, len(CONTENTS) - 1), reports), min_size=1, max_size=14)


def _look(keeper: HistoryKeeper, content_id: int, report: ParsedReport | None) -> None:
    bad = content_id in BAD_CONTENTS
    keeper.look(
        PACK,
        CONTENTS[content_id],
        problems=("a problem",) if bad else (),
        report=None if bad else report,
    )


# --- Property 17 -----------------------------------------------------------------------------------------------------


@settings(max_examples=40)
@given(steps)
def test_property_17_versions_are_the_distinct_contents_in_order(sequence: list[tuple[int, ParsedReport | None]]) -> None:
    """**Property 17: Versions are the distinct contents, numbered in order**

    **Validates: Requirements 8.1, 8.2, 8.3**
    """
    with tempfile.TemporaryDirectory() as tmp:
        keeper = _keeper(Path(tmp))
        expected: list[int] = []
        for content_id, report in sequence:
            _look(keeper, content_id, report)
            if not expected or expected[-1] != content_id:
                expected.append(content_id)
            # looking again at the same content adds nothing
            _look(keeper, content_id, report)
        versions = keeper.versions(PACK)
        assert [v.number for v in versions] == list(range(1, len(expected) + 1))
        assert [v.sha256 for v in versions] == [hashlib.sha256(CONTENTS[i]).hexdigest() for i in expected]
        for version, content_id in zip(versions, expected, strict=True):
            assert keeper.version_bytes(PACK, version.number) == CONTENTS[content_id]
            assert version.bytes == len(CONTENTS[content_id])
        # a new keeper reads the same Versions from the log
        assert [v.sha256 for v in HistoryKeeper(Path(tmp) / "packs").versions(PACK)] == [v.sha256 for v in versions]


# --- Property 18 -----------------------------------------------------------------------------------------------------


@settings(max_examples=40)
@given(steps)
def test_property_18_each_version_gets_the_right_result(sequence: list[tuple[int, ParsedReport | None]]) -> None:
    """**Property 18: Each Version gets the right result**

    **Validates: Requirements 8.4, 8.5, 8.6**
    """
    with tempfile.TemporaryDirectory() as tmp:
        keeper = _keeper(Path(tmp))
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
        # each result is written once
        log = (Path(tmp) / "packs" / PACK / "history" / "history.jsonl").read_text(encoding="utf-8").splitlines()
        numbers = [json.loads(line)["number"] for line in log if json.loads(line)["record"] == "result"]
        assert len(numbers) == len(set(numbers))


# --- Property 19 -----------------------------------------------------------------------------------------------------

rule_lists = st.lists(st.sampled_from(RULES), unique=True, max_size=len(RULES))


@given(rule_lists, rule_lists)
def test_property_19_fixed_and_still_failing_are_set_differences(before: list[str], after: list[str]) -> None:
    """**Property 19: The fixed and still-failing sets are the rule-set differences**

    **Validates: Requirements 8.7**
    """
    changes = rule_changes([f"{r}: x (measured 1 mm)" for r in before], [f"{r}: y" for r in after])
    assert set(changes.fixed) == set(before) - set(after)
    assert set(changes.still_failing) == set(before) & set(after)
    assert len(changes.fixed) == len(set(changes.fixed))


@given(st.lists(rule_lists, min_size=2, max_size=2).filter(lambda pair: pair[0]))
def test_property_19_keeper_lists_changes_between_consecutive_results(pair: list[list[str]]) -> None:
    """**Property 19: The fixed and still-failing sets are the rule-set differences**

    **Validates: Requirements 8.7**
    """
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
@given(steps, st.integers(0, 14))
def test_property_20_history_is_append_only_with_safe_names(
    temp_repo: Path, sequence: list[tuple[int, ParsedReport | None]], restart_at: int
) -> None:
    """**Property 20: The History is append-only with safe names**

    **Validates: Requirements 8.9, 8.10**
    """
    matchers = _hook_matchers(temp_repo)
    assert matchers  # the repository's hooks are read
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        keeper = _keeper(root)
        folder = root / "packs" / PACK / "history"
        previous: dict[str, bytes] = {}
        for index, (content_id, report) in enumerate(sequence):
            if index == restart_at:
                keeper = HistoryKeeper(root / "packs", clock=_clock())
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
                for shown in (f"packs/{PACK}/history/{name}", f"packs\\{PACK}\\history\\{name}"):
                    assert re.search(matcher, shown) is None


# --- Examples --------------------------------------------------------------------------------------------------------


def test_torn_last_line_is_skipped_and_numbers_stay_above_copy_names(tmp_path: Path) -> None:
    keeper = _keeper(tmp_path)
    keeper.look(PACK, CONTENTS[0])
    folder = tmp_path / "packs" / PACK / "history"
    (folder / copy_name(5)).write_bytes(b"left without a log line")  # a crash between copy and log
    with open(folder / "history.jsonl", "ab") as handle:
        handle.write(b'{"record":"version","number":2,"sha')  # torn
    fresh = HistoryKeeper(tmp_path / "packs", clock=_clock())
    assert [v.number for v in fresh.versions(PACK)] == [1]
    fresh.look(PACK, CONTENTS[1])
    assert [v.number for v in fresh.versions(PACK)] == [1, 6]
    assert (folder / copy_name(5)).read_bytes() == b"left without a log line"
    again = HistoryKeeper(tmp_path / "packs", clock=_clock())
    assert [v.number for v in again.versions(PACK)] == [1, 6]
    assert again.versions(PACK)[0].result is not None and again.versions(PACK)[0].result.result == "not_checked"


def test_unwritable_history_works_in_memory_and_says_so(tmp_path: Path) -> None:
    keeper = _keeper(tmp_path)
    (tmp_path / "packs" / PACK / "history").write_bytes(b"a file, not a folder")
    keeper.look(PACK, CONTENTS[0])
    keeper.look(PACK, CONTENTS[1], report=_report([]))
    assert keeper.is_memory_only(PACK)
    assert keeper.note(PACK)
    versions = keeper.versions(PACK)
    assert [v.number for v in versions] == [1, 2]
    assert versions[0].result is not None and versions[0].result.result == "not_checked"
    assert versions[1].result is not None and versions[1].result.result == "passes"
    assert keeper.version_bytes(PACK, 2) == CONTENTS[1]


@given(st.booleans(), st.lists(st.sampled_from(RULES), unique=True, max_size=4))
def test_property_18_report_time_and_maybe_earlier_are_recorded_once(maybe_earlier: bool, rules: list[str]) -> None:
    """**Property 18: Each Version gets the right result**

    **Validates: Requirements 8.4, 8.5, 8.6**
    """
    with tempfile.TemporaryDirectory() as tmp:
        keeper = _keeper(Path(tmp))
        keeper.look(PACK, CONTENTS[0], report=_report(rules), report_time="T1", maybe_earlier=maybe_earlier)
        keeper.look(PACK, CONTENTS[0], report=_report(["strength"]), report_time="T2", maybe_earlier=not maybe_earlier)
        for keeper_view in (keeper, HistoryKeeper(Path(tmp) / "packs")):
            result = keeper_view.versions(PACK)[0].result
            assert result is not None
            assert result.result == ("fails" if rules else "passes")
            assert result.report_time == "T1"
            assert result.maybe_earlier is maybe_earlier
