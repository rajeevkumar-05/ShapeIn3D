"""The Print_Log (Requirements 13.6 to 13.9, 13.11): the header, the number formats, the formula guard, the strict
reader, the append with its size before, and the rollback. Every test uses a temporary file and no network."""

from __future__ import annotations

import datetime
import os
from decimal import Decimal
from pathlib import Path

import pytest
from workshop_printlog import (
    HEADER,
    HEADER_BYTES,
    LogLine,
    LogUnreadable,
    append_line,
    encode_field,
    guard,
    line_from_values,
    make_line,
    parse_log,
    read_log,
    rollback,
    unguard,
)

DAY = datetime.date(2026, 12, 1)


def sample(**changes: str) -> LogLine:
    values = {
        "date": "2026-12-01",
        "part": "PT1_pump_seal",
        "name": "Pump seal",
        "quantity": "4",
        "reason": "restock",
        "printer": "Ender",
        "material": "PLA",
        "grams": "152.02",
        "cost_to_print": "6.0768",
        "cost_to_buy_each": "350.0000",
        "currency": "\u20b9",
    }
    values.update(changes)
    return line_from_values(list(values.values()))


@pytest.fixture
def log(tmp_path: Path) -> Path:
    return tmp_path / "print_log.csv"


def test_the_header_is_the_eleven_fields_in_order() -> None:
    assert HEADER_BYTES == (
        b"date,part,name,quantity,reason,printer,material,grams,cost_to_print,cost_to_buy_each,currency\r\n"
    )
    assert len(HEADER) == 11


def test_a_new_file_gets_the_header_then_the_line_with_crlf_and_no_bom(log: Path) -> None:
    assert append_line(log, sample()) == 0
    expected = HEADER_BYTES + "2026-12-01,PT1_pump_seal,Pump seal,4,restock,Ender,PLA,152.02,6.0768,350.0000,\u20b9\r\n".encode()
    assert log.read_bytes() == expected
    assert read_log(log) == [sample()]


def test_make_line_writes_fixed_number_formats_and_one_line_text() -> None:
    line = make_line(
        day=DAY,
        part="PT1_pump_seal",
        name="Pump\r\nseal\n",
        quantity=4,
        reason="broke",
        printer="Ender\t3",
        material="PLA",
        grams=Decimal("152.025"),
        cost_to_print=6.07683,
        cost_to_buy_each=None,
        currency="\u20b9",
    )
    assert line.values() == (
        "2026-12-01",
        "PT1_pump_seal",
        "Pump seal",
        "4",
        "broke",
        "Ender3",
        "PLA",
        "152.03",
        "6.0768",
        "",
        "\u20b9",
    )
    assert line.quantity_value == 4 and line.day == DAY
    assert line.grams_value == Decimal("152.03") and line.cost_to_buy_each_value is None
    assert line.cost_to_print_value == Decimal("6.0768")


@pytest.mark.parametrize("bad", [{"quantity": 0}, {"quantity": -1}, {"reason": "other"}])
def test_make_line_refuses_a_quantity_or_reason_outside_the_rules(bad: dict[str, object]) -> None:
    arguments: dict[str, object] = {
        "day": DAY,
        "part": "PT1_a",
        "name": "n",
        "quantity": 1,
        "reason": "broke",
        "printer": "p",
        "material": "m",
        "grams": 1,
        "cost_to_print": 1,
        "cost_to_buy_each": 1,
        "currency": "$",
    }
    arguments.update(bad)
    with pytest.raises(ValueError):
        make_line(**arguments)  # type: ignore[arg-type]


# --- The formula guard (N2) ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("start", ["=", "+", "-", "@", "\t", "\r", "'"])
def test_a_field_that_a_spreadsheet_could_read_as_a_formula_gets_a_quote_and_is_quoted(start: str) -> None:
    value = start + "1+1"
    assert guard(value) == "'" + value
    assert unguard(guard(value)) == value
    assert encode_field(value) == '"' + "'" + value + '"'


def test_other_fields_are_quoted_only_when_csv_needs_it() -> None:
    assert encode_field("plain") == "plain"
    assert encode_field("") == ""
    assert encode_field("a=1") == "a=1" and encode_field("1-2") == "1-2" and encode_field("it's") == "it's"
    assert encode_field("a,b") == '"a,b"'
    assert encode_field('say "hi"') == '"say ""hi"""'
    assert encode_field("two\r\nlines") == '"two\r\nlines"'


def test_a_formula_like_line_round_trips_and_is_written_with_the_guard(log: Path) -> None:
    line = sample(name="=HYPERLINK(\"x\")", printer="@sum", material="-1", currency="'", part="+PT")
    append_line(log, line)
    data = log.read_bytes().decode("utf-8")
    assert "\"'=HYPERLINK(\"\"x\"\")\"" in data and "\"'@sum\"" in data and "\"'-1\"" in data
    assert "\"''\"" in data and "\"'+PT\"" in data
    assert read_log(log) == [line]


def test_non_ascii_text_and_embedded_line_breaks_round_trip(log: Path) -> None:
    line = sample(name="Dichtung f\u00fcr Pumpe \u2013 \u5bc6\u5c01", printer="a\r\nb", material="c\rd")
    append_line(log, line)
    assert read_log(log) == [line]


# --- The strict reader ------------------------------------------------------------------------------------------------------


def test_a_missing_or_empty_log_has_no_lines(log: Path) -> None:
    assert read_log(log) == []
    log.write_bytes(b"")
    assert read_log(log) == []


@pytest.mark.parametrize(
    "data",
    [
        b"date,part\r\n",  # an unknown header
        b"\xef\xbb\xbf" + HEADER_BYTES,  # a BOM
        HEADER_BYTES.replace(b"date", b"day"),
        b"not a log at all",  # not even the start of the header
        HEADER_BYTES + b"2026-12-01,PT1_a,n,1,broke\r\n",  # too few fields
        HEADER_BYTES + b"2026-13-01,PT1_a,n,1,broke,p,m,,,,$\r\n",  # not a date
        HEADER_BYTES + b"2026-12-01,PT1_a,n,0,broke,p,m,,,,$\r\n",  # not a positive quantity
        HEADER_BYTES + b"2026-12-01,PT1_a,n,1.5,broke,p,m,,,,$\r\n",
        HEADER_BYTES + b"2026-12-01,PT1_a,n,1,sold,p,m,,,,$\r\n",  # not a Reason
        HEADER_BYTES + b"\r\n",  # an empty line
        HEADER_BYTES + b'2026-12-01,PT1_a,"n"x,1,broke,p,m,,,,$\r\n',  # bad quoting
        HEADER_BYTES + b"2026-12-01,PT1_a,\xff,1,broke,p,m,,,,$\r\n",  # not UTF-8
        HEADER_BYTES.rstrip(b"\r\n") + b"\n2026-12-01,PT1_a,n,1,broke,p,m,,,,$\n",  # line feeds only
    ],
)
def test_an_unknown_header_or_a_bad_line_makes_the_log_unreadable(log: Path, data: bytes) -> None:
    log.write_bytes(data)
    with pytest.raises(LogUnreadable) as error:
        read_log(log)
    assert "Print_Log" in error.value.message
    # Nothing is appended to a log that cannot be read.
    with pytest.raises(LogUnreadable):
        append_line(log, sample())
    assert log.read_bytes() == data


def test_a_torn_last_line_is_skipped_and_a_torn_header_is_an_empty_log() -> None:
    good = HEADER_BYTES + b"2026-12-01,PT1_a,n,1,broke,p,m,,,,$\r\n"
    assert len(parse_log(good + b"2026-12-01,PT1_a,n,2,brok")[0]) == 1
    assert parse_log(good + b'2026-12-01,PT1_a,"two\r\nlines')[0] == parse_log(good)[0]
    assert parse_log(HEADER_BYTES[:20]) == ([], 0)
    assert parse_log(HEADER_BYTES.rstrip(b"\r\n")) == ([], 0)


def test_the_next_append_cuts_a_torn_tail_instead_of_gluing_to_it(log: Path) -> None:
    append_line(log, sample())
    complete = log.read_bytes()
    log.write_bytes(complete + b"2026-12-01,PT1_a,n,2,brok")
    before = append_line(log, sample(quantity="5"))
    assert before == len(complete)
    assert [line.quantity for line in read_log(log)] == ["4", "5"]
    log.write_bytes(HEADER_BYTES[:12])
    assert append_line(log, sample()) == 0
    assert read_log(log) == [sample()]


# --- Append and rollback ------------------------------------------------------------------------------------------------------


def test_append_returns_the_size_before_and_rollback_restores_the_bytes(log: Path) -> None:
    first = append_line(log, sample())
    after_first = log.read_bytes()
    second = append_line(log, sample(quantity="9"))
    assert first == 0 and second == len(after_first)
    assert rollback(log, second) is True
    assert log.read_bytes() == after_first
    assert rollback(log, 0) is True and not log.exists()  # a new file is removed again
    assert rollback(log, 0) is True  # and again with nothing to remove


def test_rollback_reports_false_when_the_file_cannot_be_cut(log: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    append_line(log, sample())
    size = log.stat().st_size

    def refuse(path: object, length: int) -> None:
        raise PermissionError("locked")

    monkeypatch.setattr(os, "truncate", refuse)
    assert rollback(log, size - 5) is False
    assert log.stat().st_size == size


@pytest.mark.real_fsync
def test_each_append_is_one_write_then_one_real_fsync(log: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_fsync = os.fsync
    synced: list[int] = []

    def spy(fd: int) -> None:
        synced.append(os.fstat(fd).st_size)  # the whole line is already in the file when the sync is asked for
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", spy)
    append_line(log, sample())
    assert synced == [log.stat().st_size]
    append_line(log, sample(quantity="2"))
    assert len(synced) == 2 and synced[1] == log.stat().st_size


def test_a_failed_write_is_rolled_back_and_raised(log: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    append_line(log, sample())
    before = log.read_bytes()

    def broken(fd: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", broken)
    with pytest.raises(OSError, match="disk full"):
        append_line(log, sample(quantity="7"))
    assert log.read_bytes() == before
    log.unlink()
    monkeypatch.setattr(os, "fsync", broken)
    with pytest.raises(OSError):
        append_line(log, sample())
    assert not log.exists()


def test_text_that_cannot_be_encoded_is_refused_before_the_file_is_touched(log: Path) -> None:
    append_line(log, sample())
    before = log.read_bytes()
    with pytest.raises(ValueError):
        append_line(log, sample(name="lone \ud800 surrogate"))
    assert log.read_bytes() == before
