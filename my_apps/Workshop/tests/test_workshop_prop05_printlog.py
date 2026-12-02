"""Property 5: Print_Log lines round-trip, and no field reads as a formula (key).

Validates: Requirements 13.6, 13.7, 13.8, 19.4

# Feature: app-02-workshop, Property 5: Print_Log lines round-trip, and no field reads as a formula
"""

from __future__ import annotations

import csv
import io
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from workshop_printlog import (
    FORMULA_STARTS,
    HEADER,
    HEADER_BYTES,
    REASONS,
    LogLine,
    append_line,
    encode_field,
    encode_line,
    encode_row,
    line_from_values,
    parse_log,
    read_log,
)

# A small alphabet that holds every character the file format must handle (a comma, quotes, line breaks, a tab, a
# NUL, spaces and the formula starters) and non-ASCII letters, a currency sign and an emoji. A pool of characters
# generates far faster than Unicode categories, which matters for the suite's time limit.
ALPHABET = list("abcXY019 ,;\"'=+-@\t\r\n\x00") + ["\u00fc", "\u00df", "\u5bc6", "\u20b9", "\u2013", "\U0001f527"]
text = st.text(alphabet=st.sampled_from(ALPHABET), max_size=12)
#: Free text that may start with one of the characters a spreadsheet reads as a formula, or with a quote.
free_text = st.one_of(text, st.builds(lambda start, rest: start + rest, st.sampled_from(list(FORMULA_STARTS)), text))
number_field = st.one_of(
    st.just(""),
    st.integers(0, 10**9).map(lambda n: f"{n // 100}.{n % 100:02d}"),
    st.integers(0, 10**9).map(lambda n: f"{n // 10000}.{n % 10000:04d}"),
)


@st.composite
def log_lines(draw: st.DrawFn) -> LogLine:
    return line_from_values(
        (
            draw(st.dates()).isoformat(),
            draw(free_text),
            draw(free_text),
            str(draw(st.integers(1, 10**8))),
            draw(st.sampled_from(REASONS)),
            draw(free_text),
            draw(free_text),
            draw(number_field),
            draw(number_field),
            draw(number_field),
            draw(free_text),
        )
    )


FSYNC_CALLS: list[int] = []


@pytest.fixture(scope="module")
def log_file(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """One temporary file for the whole module; each example removes it first."""
    yield tmp_path_factory.mktemp("printlog") / "print_log.csv"


def _raw_rows(data: bytes) -> list[list[str]]:
    """The file's rows read with the plain ``csv`` module, with no formula guard removed."""
    return list(csv.reader(io.StringIO(data.decode("utf-8"), newline=""), strict=True))


def check_round_trip(data: bytes, lines: list[LogLine]) -> None:
    """The bytes of a Print_Log that holds ``lines`` read back as the same field values, and no field in them starts
    with a character that a spreadsheet reads as a formula."""
    assert data.startswith(HEADER_BYTES) and not data.startswith(b"\xef\xbb\xbf") and data.endswith(b"\r\n")
    assert parse_log(data) == (lines, len(data))  # the Workshop's reader

    rows = _raw_rows(data)  # the plain csv module, which removes no guard
    assert rows[0] == list(HEADER) and len(rows) == len(lines) + 1
    for row, line in zip(rows[1:], lines, strict=True):
        assert len(row) == len(HEADER)
        for stored, value in zip(row, line.values(), strict=True):
            assert not stored.startswith(("=", "+", "-", "@", "\t", "\r"))
            if value[:1] != "" and value[0] in FORMULA_STARTS:
                assert stored == "'" + value
                assert encode_field(value).startswith('"')  # quoted as well
            else:
                assert stored == value


@settings(max_examples=100, deadline=None)
@given(lines=st.lists(log_lines(), min_size=1, max_size=3))
def test_written_lines_read_back_and_no_field_reads_as_a_formula(lines: list[LogLine]) -> None:
    """The bytes ``append_line`` writes (the header, then each line as ``encode_line`` makes it), read back in memory."""
    check_round_trip(HEADER_BYTES + b"".join(encode_line(line) for line in lines), lines)


@settings(max_examples=100, deadline=None)
@given(lines=st.lists(log_lines(), min_size=1, max_size=3))
def test_appended_lines_in_a_real_file_read_back_the_same(lines: list[LogLine], log_file: Path) -> None:
    """The same property through ``append_line`` and a real file (one file for the module, fsync only counted)."""
    if log_file.exists():
        os.truncate(log_file, 0)  # the same file for every example: cheaper than deleting and creating one
    FSYNC_CALLS.clear()
    with pytest.MonkeyPatch.context() as patch:  # only counts: the real sync is tested in test_workshop_printlog.py
        patch.setattr(os, "fsync", FSYNC_CALLS.append)
        sizes = [append_line(log_file, line) for line in lines]
    assert len(FSYNC_CALLS) == len(lines)  # one flush and sync per appended line
    data = log_file.read_bytes()
    # Each append returns the size before it, so the first is 0 and the others are where the previous one ended.
    assert sizes[0] == 0 and sizes == sorted(sizes) and sizes[-1] < len(data)
    check_round_trip(data, lines)
    assert read_log(log_file) == lines


@settings(max_examples=100, deadline=None)
@given(lines=st.lists(log_lines(), max_size=3), cut=st.data())
def test_a_torn_last_line_is_skipped(lines: list[LogLine], cut: st.DataObject) -> None:
    good = HEADER_BYTES + b"".join(encode_line(line) for line in lines)
    torn = cut.draw(log_lines().map(encode_line))
    kept = cut.draw(st.integers(1, len(torn) - 1))
    found, end = parse_log(good + torn[:kept])
    assert found == lines
    assert end == len(good)


unguarded_text = text.map(lambda value: "x" + value if value[:1] != "" and value[0] in FORMULA_STARTS else value)


@settings(max_examples=100, deadline=None)
@given(fields=st.lists(unguarded_text, min_size=11, max_size=11))
def test_unguarded_rows_are_what_the_csv_module_writes(fields: list[str]) -> None:
    buffer = io.StringIO(newline="")
    csv.writer(buffer, quoting=csv.QUOTE_MINIMAL).writerow(fields)
    assert encode_row(fields) == buffer.getvalue().encode("utf-8")
