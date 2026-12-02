"""Property 23: The AutoChecker starts a check only when every condition holds.

Validates: Requirements 9.2, 9.8, 9.9, 9.10, 19.16, 21.8

Two parts: the pure ``should_check`` against its six conditions written out again, and sequences of events (a design
changes, a report appears or goes, an allowed Kiro check starts or ends, a check ends, time passes) over the
``AutoChecker`` with a stand-in runner and watcher, so no process runs.
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from workshop_checker import AUTO_CHECK_WAIT_NS, AutoChecker, CheckFacts, should_check
from workshop_paths import WorkshopPaths
from workshop_report import parse_report
from workshop_runner import CheckAlreadyRunning, CheckEnd
from workshop_status import PackFacts
from workshop_watcher import PackSnapshot

SECOND = 1_000_000_000
PACK = "TL1_widget"
OTHER = "PT1_seal"

# --- should_check ---------------------------------------------------------------------------------------------------


@st.composite
def check_facts(draw: st.DrawFn) -> tuple[CheckFacts, int]:
    now = draw(st.integers(0, 10**12))
    since = draw(st.one_of(st.none(), st.integers(0, now).map(lambda back: now - back if back % 3 else now - 5 * SECOND)))
    ids = draw(st.frozensets(st.sampled_from(["c1", "c2", "c3"]), max_size=3))
    return (
        CheckFacts(
            sha256=draw(st.sampled_from(["a" * 64, "b" * 64])),
            is_pack=draw(st.booleans()),
            loads=draw(st.booleans()),
            has_current_report=draw(st.booleans()),
            no_report_since=since,
            tried=draw(st.booleans()),
            kiro_checking=ids,
            running=draw(st.booleans()),
        ),
        now,
    )


@settings(max_examples=100)
@given(check_facts())
def test_should_check_is_true_exactly_when_all_six_conditions_hold(case: tuple[CheckFacts, int]) -> None:
    facts, now = case
    waited = facts.no_report_since is not None and now - facts.no_report_since >= 5 * SECOND
    expected = (
        facts.is_pack
        and facts.loads
        and not facts.has_current_report
        and waited
        and not facts.tried
        and len(facts.kiro_checking) == 0
        and not facts.running
    )
    assert should_check(facts, now) is expected


# --- Sequences over the AutoChecker ---------------------------------------------------------------------------------


class StubWatcher:
    """The two Packs' design and report state; ``snapshot``, ``snapshots``, ``facts`` and ``note_check_started``."""

    def __init__(self) -> None:
        self.sha = {PACK: "a" * 64, OTHER: "c" * 64}
        self.loads = {PACK: True, OTHER: True}
        self.report = {PACK: False, OTHER: False}

    def snapshot(self, pack: str) -> PackSnapshot:
        return PackSnapshot(
            name=pack, title=pack, design_exists=True, design_loads=self.loads[pack], design_sha256=self.sha[pack]
        )

    def snapshots(self) -> dict[str, PackSnapshot]:
        return {pack: self.snapshot(pack) for pack in self.sha}

    def facts(self, pack: str, now_ns: int | None = None) -> PackFacts:
        has = self.report[pack]
        return PackFacts(
            name=pack,
            now_ns=now_ns or 0,
            kind="tool" if pack.startswith("TL") else "part",
            design_exists=True,
            design_loads=self.loads[pack],
            design_mtime_ns=10,
            report=parse_report("PASSES EVERY CHECK\n") if has else None,
            report_mtime_ns=20 if has else None,
        )

    def note_check_started(self, pack: str, sha256: str | None) -> None:
        return None


class StubRunner:
    """Records starts; a check runs until a ``run_end`` event."""

    def __init__(self) -> None:
        self.running: dict[str, Any] = {}
        self.starts: list[tuple[str, int]] = []
        self.clock: list[int] = [0]

    def is_running(self, pack: str) -> bool:
        return pack in self.running

    def run_check(self, folder: Path, on_end: Any = None) -> None:
        name = folder.name
        if name in self.running:
            raise CheckAlreadyRunning(name)
        self.running[name] = on_end
        self.starts.append((name, self.clock[0]))

    def end(self, pack: str) -> None:
        on_end = self.running.pop(pack, None)
        if on_end is not None:
            on_end(CheckEnd(pack, 0, False, 0.0, Path("x.log")))

    def stop_all(self) -> None:
        return None


@pytest.fixture(scope="module")
def paths() -> Iterator[WorkshopPaths]:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        for folder in ("tools/" + PACK, "parts/" + OTHER, "examples/tools", "examples/parts"):
            (root / "my_apps" / "BenchKeeper" / folder).mkdir(parents=True)
        yield WorkshopPaths.discover(root)


EVENTS = st.one_of(
    st.tuples(st.just("tick"), st.sampled_from([0, 1, 4, 5, 6, 30]), st.just(0)),
    st.tuples(st.just("design"), st.sampled_from([PACK, OTHER]), st.integers(0, 2)),
    st.tuples(st.just("unload"), st.sampled_from([PACK, OTHER]), st.booleans()),
    st.tuples(st.just("report"), st.sampled_from([PACK, OTHER]), st.booleans()),
    st.tuples(st.just("kiro_start"), st.sampled_from([PACK, OTHER]), st.sampled_from(["c1", "c2"])),
    st.tuples(st.just("kiro_end"), st.sampled_from([PACK, OTHER]), st.sampled_from(["c1", "c2"])),
    st.tuples(st.just("run_end"), st.sampled_from([PACK, OTHER]), st.just(0)),
)


@settings(max_examples=100)
@given(st.lists(EVENTS, max_size=40))
def test_sequences_start_a_check_only_when_every_condition_holds(paths: WorkshopPaths, events: list[Any]) -> None:
    watcher, runner = StubWatcher(), StubRunner()
    now = [1000 * SECOND]
    auto = AutoChecker(paths, runner, watcher, clock_ns=lambda: now[0])  # type: ignore[arg-type]
    packs = (PACK, OTHER)
    # The model: when the design content last changed or lost its report or an allowed Kiro check ended.
    since = {p: now[0] for p in packs}
    kiro: dict[str, dict[str, int]] = {p: {} for p in packs}
    tried: dict[str, set[str]] = {p: set() for p in packs}
    seen_starts = 0

    def look() -> None:
        nonlocal seen_starts
        runner.clock[0] = now[0]
        for pack in packs:  # an allowed Kiro check counts as ended after 15 minutes
            for call_id, started in list(kiro[pack].items()):
                if now[0] - started >= 900 * SECOND:
                    del kiro[pack][call_id]
                    since[pack] = now[0]
        before = {p: runner.is_running(p) for p in packs}
        auto.observe()
        for pack, started_at in runner.starts[seen_starts:]:
            sha = watcher.sha[pack]
            # every condition held at the moment of the start
            assert not before[pack], "a second check ran at once"
            assert watcher.loads[pack], "a design that does not load was checked"
            assert not watcher.report[pack], "a Pack with a Current_Report was checked"
            assert not kiro[pack], "a check started while an allowed Kiro check ran"
            assert started_at - since[pack] >= AUTO_CHECK_WAIT_NS, "the 5 s wait was not over"
            assert sha not in tried[pack], "one design version was checked twice"
            tried[pack].add(sha)
        seen_starts = len(runner.starts)

    look()
    for kind, a, b in events:
        if kind == "tick":
            now[0] += int(a) * SECOND
        elif kind == "design":
            if watcher.sha[a] != f"{b:x}" * 64:
                since[a] = now[0]
            watcher.sha[a] = f"{b:x}" * 64
        elif kind == "unload":
            watcher.loads[a] = not b
        elif kind == "report":
            if watcher.report[a] and not b:
                since[a] = now[0]
            watcher.report[a] = b
        elif kind == "kiro_start":
            auto.kiro_check_started(a, b)
            kiro[a][b] = now[0]
        elif kind == "kiro_end":
            auto.kiro_check_ended(a, b)
            if b in kiro[a]:
                del kiro[a][b]
                since[a] = now[0]
        elif kind == "run_end":
            runner.end(a)
        look()
        assert len({name for name in runner.running}) == len(runner.running)
