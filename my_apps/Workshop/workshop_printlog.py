"""The Print_Log: one CSV file of Reprints, read strictly and appended safely (Requirements 13.6 to 13.9, 13.11).

Standard library plus ``workshop_costs`` and ``workshop_messages``. The file is UTF-8 without a BOM with ``\\r\\n`` line
ends and this header::

    date,part,name,quantity,reason,printer,material,grams,cost_to_print,cost_to_buy_each,currency

Writing a field (N2): a value starting with ``=``, ``+``, ``-``, ``@``, a tab, a carriage return or ``'`` gets one ``'``
in front and is quoted, so a spreadsheet shows it as text; every other field is quoted only when ``csv.QUOTE_MINIMAL``
would quote it. Reading a field removes that one ``'``, so reading gives back what was written.

One change at a time: callers hold the Workshop's LedgerLock around ``append_line`` and ``rollback``.
"""

from __future__ import annotations

import csv
import datetime
import io
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

import workshop_costs
from workshop_files import read_bounded
from workshop_messages import one_line

HEADER: tuple[str, ...] = (
    "date",
    "part",
    "name",
    "quantity",
    "reason",
    "printer",
    "material",
    "grams",
    "cost_to_print",
    "cost_to_buy_each",
    "currency",
)
REASONS: tuple[str, ...] = ("broke", "restock", "new machine")

#: A field starting with one of these gets a leading ``'`` (N2).
FORMULA_STARTS = "=+-@\t\r'"
GRAMS_PLACES = 2
COST_PLACES = 4
#: The longest Print_Log the Workshop reads: a file larger than this is "unreadable".
MAX_LOG_BYTES = 64 * 1024 * 1024

MSG_UNREADABLE = "The Print_Log cannot be read, so nothing was added to it. Move or fix the file print_log.csv first."

_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_QUANTITY_RE = re.compile(r"[1-9][0-9]{0,8}")
_TOKEN_RE = re.compile(rb'"|\r\n')
_SPECIAL = ',"\r\n'


class LogUnreadable(Exception):
    """The Print_Log cannot be read or has an unknown header. ``message`` is a Plain_Message."""

    def __init__(self, message: str = MSG_UNREADABLE) -> None:
        super().__init__(message)
        self.message = message


# --- One line -----------------------------------------------------------------------------------------------------------


def _decimal_or_none(text: str) -> Decimal | None:
    if text == "":
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


@dataclass(frozen=True)
class LogLine:
    """The 11 fields of one line, as the file holds them (text). The ``*_value`` properties give the parsed values."""

    date: str
    part: str
    name: str
    quantity: str
    reason: str
    printer: str
    material: str
    grams: str
    cost_to_print: str
    cost_to_buy_each: str
    currency: str

    def values(self) -> tuple[str, ...]:
        return (
            self.date,
            self.part,
            self.name,
            self.quantity,
            self.reason,
            self.printer,
            self.material,
            self.grams,
            self.cost_to_print,
            self.cost_to_buy_each,
            self.currency,
        )

    @property
    def day(self) -> datetime.date:
        return datetime.date.fromisoformat(self.date)

    @property
    def quantity_value(self) -> int:
        return int(self.quantity)

    @property
    def grams_value(self) -> Decimal | None:
        return _decimal_or_none(self.grams)

    @property
    def cost_to_print_value(self) -> Decimal | None:
        return _decimal_or_none(self.cost_to_print)

    @property
    def cost_to_buy_each_value(self) -> Decimal | None:
        return _decimal_or_none(self.cost_to_buy_each)


def _valid_date(text: str) -> bool:
    if _DATE_RE.fullmatch(text) is None:
        return False
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def line_from_values(values: Sequence[str]) -> LogLine:
    """A ``LogLine`` of 11 text values; ``ValueError`` unless the date, quantity and Reason are valid."""
    if len(values) != len(HEADER):
        raise ValueError("a line has 11 fields")
    line = LogLine(*values)
    if not _valid_date(line.date):
        raise ValueError("the date is not YYYY-MM-DD")
    if _QUANTITY_RE.fullmatch(line.quantity) is None:
        raise ValueError("the quantity is not a positive whole number")
    if line.reason not in REASONS:
        raise ValueError("the reason is not known")
    return line


def _number_text(value: workshop_costs.Number | None, places: int) -> str:
    """A number in its fixed format, or empty when it is not known."""
    if value is None:
        return ""
    amount = workshop_costs.exact(value)
    if amount is None:
        raise ValueError("a log number is finite")
    return workshop_costs.fixed(amount, places)


def make_line(
    *,
    day: datetime.date,
    part: str,
    name: str,
    quantity: int,
    reason: str,
    printer: str,
    material: str,
    grams: workshop_costs.Number | None,
    cost_to_print: workshop_costs.Number | None,
    cost_to_buy_each: workshop_costs.Number | None,
    currency: str,
) -> LogLine:
    """The line for one Reprint. Free text (name, printer, material) passes through ``one_line``, so no field holds a
    line break; ``quantity`` is written as a whole number, ``grams`` with 2 decimals, the costs with 4, empty when not
    known (Requirement 13.6)."""
    return line_from_values(
        (
            day.isoformat(),
            part,
            one_line(name),
            str(quantity),
            reason,
            one_line(printer),
            one_line(material),
            _number_text(grams, GRAMS_PLACES),
            _number_text(cost_to_print, COST_PLACES),
            _number_text(cost_to_buy_each, COST_PLACES),
            one_line(currency),
        )
    )


# --- Writing -----------------------------------------------------------------------------------------------------------


def guard(field: str) -> str:
    """The formula guard (N2): one ``'`` in front of a field that starts with ``=``, ``+``, ``-``, ``@``, a tab, a
    carriage return or ``'``."""
    return "'" + field if field[:1] != "" and field[0] in FORMULA_STARTS else field


def unguard(field: str) -> str:
    """The reader's step: one leading ``'`` is removed."""
    return field.removeprefix("'")


def encode_field(field: str) -> str:
    """A field as the file holds it: guarded fields are always quoted, others only when ``csv.QUOTE_MINIMAL`` would."""
    guarded = guard(field)
    if guarded != field or any(char in guarded for char in _SPECIAL):
        return '"' + guarded.replace('"', '""') + '"'
    return guarded


def encode_row(values: Sequence[str]) -> bytes:
    """One row with its ``\\r\\n``, UTF-8. ``UnicodeEncodeError`` (a ``ValueError``) for text that is not Unicode text."""
    return (",".join(encode_field(value) for value in values) + "\r\n").encode("utf-8")


HEADER_BYTES = encode_row(HEADER)


def encode_line(line: LogLine) -> bytes:
    return encode_row(line.values())


# --- Reading -----------------------------------------------------------------------------------------------------------


def _scan(data: bytes) -> tuple[list[bytes], int]:
    """Split ``data`` into complete records (each with its ``\\r\\n``) and the offset where the torn tail starts.

    A ``\\r\\n`` inside a quoted field does not end a record.
    """
    records: list[bytes] = []
    start = 0
    quoted = False
    for token in _TOKEN_RE.finditer(data):
        if token.group() == b'"':
            quoted = not quoted
        elif not quoted:
            records.append(data[start : token.end()])
            start = token.end()
    return records, start


def _parse_record(record: bytes) -> list[str]:
    """The fields of one complete record, strictly. Raises ``LogUnreadable`` unless it is exactly one row."""
    try:
        text = record.decode("utf-8")
        rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except (UnicodeDecodeError, csv.Error) as error:
        raise LogUnreadable() from error
    if len(rows) != 1:
        raise LogUnreadable()
    return rows[0]


def parse_log(data: bytes) -> tuple[list[LogLine], int]:
    """``(lines, end)``: the lines of a Print_Log's bytes and the offset where its complete lines end.

    A torn last line (no line end) is skipped. Raises ``LogUnreadable`` for an unknown header, a line that is not 11
    fields with a valid date, a positive whole quantity and a Reason, or text that is not UTF-8.
    """
    records, end = _scan(data)
    if not records:
        if data[end:] and not HEADER_BYTES.startswith(data[end:]):
            raise LogUnreadable()
        return [], end
    if records[0] != HEADER_BYTES:
        raise LogUnreadable()
    lines: list[LogLine] = []
    for record in records[1:]:
        try:
            lines.append(line_from_values([unguard(field) for field in _parse_record(record)]))
        except ValueError as error:
            raise LogUnreadable() from error
    return lines, end


def _read_all(path: str | os.PathLike[str]) -> bytes:
    """The file's bytes; a missing file is empty. Raises ``LogUnreadable`` when it cannot be read or is too large."""
    try:
        return read_bounded(path, MAX_LOG_BYTES)
    except FileNotFoundError:
        return b""
    except OSError as error:
        raise LogUnreadable() from error


def read_log(path: str | os.PathLike[str]) -> list[LogLine]:
    """Every line of the Print_Log in file order; a missing file has none. Raises ``LogUnreadable``."""
    return parse_log(_read_all(path))[0]


# --- Appending and rolling back -----------------------------------------------------------------------------------------


def append_line(path: str | os.PathLike[str], line: LogLine) -> int:
    """Append one line and return the file's size before it was written (for ``rollback``).

    The file is read first: an unreadable one or an unknown header raises ``LogUnreadable`` and nothing is written. A
    torn last line left by a crash is cut off first. The header (when the file is new) and the line go out in one
    ``write``, then flush and ``os.fsync``. When the write fails, the partial bytes are rolled back before the error
    is raised again.
    """
    payload_line = encode_line(line)
    data = _read_all(path)
    _, end = parse_log(data)
    if end != len(data):
        os.truncate(path, end)
    payload = payload_line if end > 0 else HEADER_BYTES + payload_line
    with open(path, "ab") as handle:
        before = os.fstat(handle.fileno()).st_size
        try:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        except OSError:
            handle.close()
            rollback(path, before)
            raise
    return before


def rollback(path: str | os.PathLike[str], size_before: int) -> bool:
    """Take back an appended line: truncate the file to ``size_before`` (a file that was new is removed), then read it
    again and confirm it ends where it did. Returns whether it does."""
    target = Path(path)
    try:
        if size_before == 0:
            target.unlink(missing_ok=True)
            return not target.exists()
        os.truncate(target, size_before)
        return len(read_bounded(target, MAX_LOG_BYTES)) == size_before
    except OSError:
        return False
