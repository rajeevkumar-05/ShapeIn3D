"""Property 4: A Reprint records both the log line and the stock, or neither (key).

Validates: Requirements 13.4, 13.5, 13.9, 13.11, 19.4

# Feature: app-02-workshop, Property 4: A Reprint records both the log line and the stock, or neither

``record_reprint`` runs on a real shelf file and a real Print_Log in one temporary folder (each example resets the two
files). The shelf, the Print_Log (missing, empty, readable, unknown header, not CSV), the pending Reprint, the
Print_Block and the injected failure (none, the log append, the shelf write) are generated. A Cancel is tried on the
pending Reprints in memory.
"""

from __future__ import annotations

import dataclasses
from datetime import date
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from workshop_costs import CostInputs, estimate
from workshop_files import atomic_write
from workshop_paths import WorkshopPaths
from workshop_printlog import HEADER_BYTES, REASONS, LogLine, encode_line, parse_log
from workshop_reprint import (
    MAX_STOCK,
    PendingReprint,
    ReprintBook,
    ReprintRefused,
    record_reprint,
)
from workshop_shelf import ShelfEntry, parse_shelf, shelf_document

DAY = date(2025, 3, 4)
PACK = "PT1_seal"

ALPHABET = list("abXY019 =+-@'\"") + ["\u00fc", "\u20b9"]
names = st.text(alphabet=st.sampled_from(ALPHABET), min_size=1, max_size=12).map(str.strip).filter(bool)
free_text = st.one_of(names, st.builds(lambda start, rest: start + rest, st.sampled_from(list("=+-@'")), names))
stocks = st.one_of(st.integers(0, MAX_STOCK), st.sampled_from([0, 9_500, 9_999, MAX_STOCK]))


def entry(pack: str, name: str, in_stock: int, keep: int, cost: float | None) -> ShelfEntry:
    return ShelfEntry(pack, name, "", keep, in_stock, cost, False, None, "2025-01-01")


@st.composite
def shelves(draw: st.DrawFn) -> tuple[bytes, list[ShelfEntry] | None]:
    """``(file bytes, entries)``: a shelf that holds the Pack (mostly), one that does not, a missing file is not
    drawn (the Print_Block refuses it first) and a damaged one (entries None)."""
    kind = draw(st.sampled_from(["with", "with", "with", "without", "damaged"]))
    if kind == "damaged":
        return b"{not json", None
    others = [
        entry(f"PT{n}_other", draw(names), draw(stocks), draw(st.integers(0, 50)), None)
        for n in range(2, 2 + draw(st.integers(0, 2)))
    ]
    mine = [entry(PACK, draw(names), draw(stocks), draw(st.integers(0, 50)), draw(st.sampled_from([None, 3.5])))]
    entries = [*others, *mine] if kind == "with" else others
    entries = draw(st.permutations(entries))
    return shelf_document(entries), entries


@st.composite
def logs(draw: st.DrawFn) -> tuple[bytes | None, bool, list[LogLine]]:
    """``(file bytes or None for no file, readable, its lines)``."""
    kind = draw(st.sampled_from(["missing", "empty", "lines", "lines", "header", "garbage"]))
    if kind == "missing":
        return None, True, []
    if kind == "empty":
        return b"", True, []
    if kind == "header":
        return b"date,part\r\n", False, []
    if kind == "garbage":
        return b"\xff\xfe not a log\r\n", False, []
    lines = [
        LogLine(
            "2025-01-0" + str(n + 1),
            draw(free_text),
            draw(free_text),
            str(draw(st.integers(1, 500))),
            draw(st.sampled_from(REASONS)),
            draw(free_text),
            draw(free_text),
            "12.50",
            "3.2000",
            "",
            "\u20b9",
        )
        for n in range(draw(st.integers(0, 2)))
    ]
    return HEADER_BYTES + b"".join(encode_line(line) for line in lines), True, lines


@st.composite
def pending_reprints(draw: st.DrawFn) -> PendingReprint:
    quantity = draw(st.integers(1, 500))
    cost = estimate(
        CostInputs(
            volume_cm3=draw(st.sampled_from([None, 1.5, 61.3])),
            density=1.24,
            fill=0.5,
            price_per_kg=draw(st.sampled_from([None, 25])),
            grams_per_hour=draw(st.sampled_from([None, 26.5])),
            machine_cost_per_hour=draw(st.sampled_from([None, 10])),
            cost_to_buy=None,
            quantity=quantity,
            currency=draw(free_text),
        )
    )
    return PendingReprint(
        id="0" * 32,
        pack=PACK,
        name=draw(free_text),
        sha256=None,
        quantity=quantity,
        reason=draw(st.sampled_from(REASONS)),
        printer=draw(free_text),
        material=draw(free_text),
        cost=cost,
        cost_to_buy_each=draw(st.sampled_from([None, 3.5, 350])),
        offered=True,
    )


def failing_appender(path: Any, line: LogLine) -> int:
    raise OSError("the log cannot be written")


def failing_writer(path: Any, data: bytes) -> None:
    raise OSError("the shelf cannot be written")


def blocked() -> None:
    raise ReprintRefused(409, "not_ready", "This part does not pass every check yet: click Fix with Kiro.")


@pytest.fixture(scope="module")
def paths(tmp_path_factory: pytest.TempPathFactory) -> WorkshopPaths:
    root = tmp_path_factory.mktemp("reprint_prop")
    (root / "my_apps" / "BenchKeeper").mkdir(parents=True)
    return WorkshopPaths.discover(root)


def reset(paths: WorkshopPaths, shelf: bytes, log: bytes | None) -> tuple[bytes, bytes]:
    paths.shelf_file.write_bytes(shelf)
    if log is None:
        paths.print_log.unlink(missing_ok=True)
    else:
        paths.print_log.write_bytes(log)
    return shelf, log or b""


def files(paths: WorkshopPaths) -> tuple[bytes, bytes]:
    """The two files' bytes; a Print_Log that does not exist counts as empty (a rolled-back new log is removed)."""
    return paths.shelf_file.read_bytes(), paths.print_log.read_bytes() if paths.print_log.exists() else b""


@settings(max_examples=100, deadline=None)
@given(
    shelf=shelves(),
    log=logs(),
    pending=pending_reprints(),
    failure=st.sampled_from(["none", "none", "log_append", "shelf_write"]),
    block_holds=st.booleans(),
)
def test_printed_records_the_line_and_the_stock_or_neither(
    paths: WorkshopPaths,
    shelf: tuple[bytes, list[ShelfEntry] | None],
    log: tuple[bytes | None, bool, list[LogLine]],
    pending: PendingReprint,
    failure: str,
    block_holds: bool,
) -> None:
    shelf_bytes, entries = shelf
    log_bytes, log_readable, old_lines = log
    before = reset(paths, shelf_bytes, log_bytes)
    mine = next((e for e in entries or [] if e.pack == PACK), None)
    fits = mine is not None and mine.in_stock + pending.quantity <= MAX_STOCK
    should_record = failure == "none" and block_holds and log_readable and fits

    kwargs: dict[str, Any] = {"check_block": None if block_holds else blocked, "today": lambda: DAY}
    if failure == "log_append":
        kwargs["appender"] = failing_appender
    writer = failing_writer if failure == "shelf_write" else atomic_write

    if not should_record:
        with pytest.raises(ReprintRefused):
            record_reprint(paths, pending, writer, **kwargs)
        assert files(paths) == before  # neither file changed, byte for byte
        assert pending.recorded is False
        return

    new_stock = record_reprint(paths, pending, writer, **kwargs)
    assert mine is not None and entries is not None
    assert new_stock == mine.in_stock + pending.quantity and pending.recorded is True
    shelf_after, log_after = files(paths)
    # The stock: only this entry changed, by the quantity, whatever the Reason ("broke" included).
    assert parse_shelf(shelf_after) == [dataclasses.replace(e, in_stock=new_stock) if e.pack == PACK else e for e in entries]
    # The log: the old lines, then exactly one new line with the Reprint's values.
    lines, end = parse_log(log_after)
    assert end == len(log_after)
    assert lines == [*old_lines, pending.log_line(DAY)]
    last = lines[-1]
    assert (last.part, last.quantity_value, last.reason) == (PACK, pending.quantity, pending.reason)
    # A second Printed for the same Reprint records nothing more.
    with pytest.raises(ReprintRefused):
        record_reprint(paths, pending, writer, **kwargs)
    assert files(paths) == (shelf_after, log_after)


@settings(max_examples=100, deadline=None)
@given(shelf=shelves(), log=logs(), pending=pending_reprints())
def test_a_cancel_changes_neither_file(
    paths: WorkshopPaths,
    shelf: tuple[bytes, list[ShelfEntry] | None],
    log: tuple[bytes | None, bool, list[LogLine]],
    pending: PendingReprint,
) -> None:
    before = reset(paths, shelf[0], log[0])
    book = ReprintBook()
    kept = book.add(
        pack=pending.pack,
        name=pending.name,
        sha256=None,
        quantity=pending.quantity,
        reason=pending.reason,
        printer=pending.printer,
        material=pending.material,
        cost=pending.cost,
        cost_to_buy_each=pending.cost_to_buy_each,
    )
    assert len(kept.id) == 32 and book.get(kept.id) is kept
    assert book.remove(kept.id) is True
    assert book.get(kept.id) is None and len(book) == 0
    assert files(paths) == before

