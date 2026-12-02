"""Reprint: a spare part's STL is opened or downloaded, then "Printed" records the log line and the stock together.

Standard library plus BenchKeeper's own modules. A Reprint that waits for "Printed?" lives in memory only (N5, Req
13.12): a BenchKeeper restart drops it and records nothing (Req 13.13). Its id is 128 random bits (32 hex digits).

``record_reprint`` is the one step that changes files (D6, D7, Req 13.4, 13.9, 13.11). Under the LedgerLock it decides
the Print_Block again, reads ``shelf.json`` and the Print_Log, appends one line, then writes ``shelf.json`` with the
quantity added, for every Reason ("broke" included). When the shelf write fails the line is taken out again, so both
files change or neither. The shelf writer and the log appender are parameters, so the tests make either one fail.
"""

from __future__ import annotations

import re
import secrets
import threading
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

import workshop_costs
import workshop_printlog
import workshop_shelf
from workshop_files import atomic_write, get_logger, read_bounded
from workshop_paths import WorkshopPaths
from workshop_printlog import REASONS, LogLine, LogUnreadable
from workshop_server import MSG_BAD_BODY
from workshop_shelf import ShelfEntry, ShelfFormatError
from workshop_status import MSG_NOT_ON_SHELF

#: The shelf holds at most this many of a part (Req 8.2); a Reprint that would pass it is refused (N6).
MAX_STOCK = workshop_shelf.QUANTITY_MAX
ID_RE = re.compile(r"[0-9a-f]{32}")
OPEN_KEYS = frozenset({"pack", "quantity", "reason", "printer", "material", "slicer"})
REQUIRED_KEYS = OPEN_KEYS - {"slicer"}

MSG_BAD_QUANTITY = "The quantity must be a whole number from 1 to 500."
MSG_BAD_REASON = "Choose why you are printing: broke, restock or new machine."
MSG_CHOOSE_PRINTER = "Choose one of your printers and one of your materials."
MSG_NOT_A_PART = "Only a spare part is reprinted. A tool is opened in the slicer from its own page."
MSG_TOO_MUCH_STOCK = "The shelf can hold at most 10,000 of a part; print fewer."
MSG_LOG_UNREADABLE = (
    "The print log can't be read, so the reprint can't be recorded. Nothing was changed; "
    "ask Kiro to look at my_apps/BenchKeeper/print_log.csv."
)
MSG_NOT_OFFERED = "Open the part in your slicer or download it first."
MSG_SHELF_NOT_SAVED = (
    "The reprint was not recorded because the Parts shelf could not be saved. Try Printed again."
)
MSG_LOG_NOT_SAVED = "The reprint was not recorded because the print log could not be written. Nothing was changed. Try Printed again."
MSG_ROLLBACK_FAILED = (
    "The print log may hold a line for a reprint that was not added to the stock. "
    "Check the last line of my_apps/BenchKeeper/print_log.csv."
)
MSG_GONE = (
    "This reprint is not waiting any more (BenchKeeper may have been restarted). "
    "Nothing was recorded; start the reprint again."
)


class ReprintRefused(Exception):
    """A Reprint step that was not made: the HTTP ``status``, a short ``code`` and a Plain_Message."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


# --- Quantity ------------------------------------------------------------------------------------------------------------


def default_quantity(keep: int, in_stock: int) -> int:
    """The amount that brings the in-stock quantity up to keep-on-hand, at least 1 (Req 13.1)."""
    return max(1, keep - in_stock)


def max_quantity(in_stock: int) -> int:
    """The most a Reprint may add now: 500, and at most 10,000 minus the in-stock quantity (Req 13.1, N6). Zero or
    less means the shelf is full."""
    return min(workshop_costs.MAX_QUANTITY, MAX_STOCK - in_stock)


def check_stock(in_stock: int, quantity: int) -> None:
    """Refuse a Reprint that would take the stock above 10,000 (N6)."""
    if in_stock + quantity > MAX_STOCK:
        raise ReprintRefused(409, "too_much_stock", MSG_TOO_MUCH_STOCK)


# --- The request ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class OpenRequest:
    """The checked body of ``POST /api/reprints``. ``slicer`` is None when the person chose Download STL."""

    pack: str
    quantity: int
    reason: str
    printer: str
    material: str
    slicer: str | None


def parse_open(body: Mapping[str, Any] | None) -> OpenRequest:
    """Check the shape of the body: the six keys (``slicer`` may be left out or null), a whole quantity of 1 to 500, a
    Reason and text ids. Raises ``ReprintRefused`` (400)."""
    if body is None or not REQUIRED_KEYS <= set(body) <= OPEN_KEYS:
        raise ReprintRefused(400, "bad_body", MSG_BAD_BODY)
    pack, printer, material, slicer = body["pack"], body["printer"], body["material"], body.get("slicer")
    if not isinstance(pack, str) or not isinstance(printer, str) or not isinstance(material, str):
        raise ReprintRefused(400, "bad_body", MSG_BAD_BODY)
    if slicer is not None and not isinstance(slicer, str):
        raise ReprintRefused(400, "bad_body", MSG_BAD_BODY)
    quantity = body["quantity"]
    if (
        isinstance(quantity, bool)
        or not isinstance(quantity, int)
        or not workshop_costs.MIN_QUANTITY <= quantity <= workshop_costs.MAX_QUANTITY
    ):
        raise ReprintRefused(400, "bad_quantity", MSG_BAD_QUANTITY)
    reason = body["reason"]
    if not isinstance(reason, str) or reason not in REASONS:
        raise ReprintRefused(400, "bad_reason", MSG_BAD_REASON)
    return OpenRequest(pack, quantity, reason, printer, material, slicer)


# --- Pending Reprints (in memory) --------------------------------------------------------------------------------------


@dataclass
class PendingReprint:
    """A confirmed Reprint that waits for "Printed?". ``sha256`` is the design's hash when it was opened.

    ``cost`` is the Cost_Estimate for the whole quantity; the log line takes its grams and cost to print from it.
    ``offered`` is true once the STL was opened in a Slicer or served for download; ``recorded`` once Printed
    succeeded (so a second click cannot record it again).
    """

    id: str
    pack: str
    name: str
    sha256: str | None
    quantity: int
    reason: str
    printer: str
    material: str
    cost: workshop_costs.CostEstimate
    cost_to_buy_each: workshop_costs.Number | None
    offered: bool = False
    recorded: bool = False

    def log_line(self, day: date) -> LogLine:
        """The Print_Log line for this Reprint (Req 13.6): grams and cost to print are for the whole quantity."""
        return workshop_printlog.make_line(
            day=day,
            part=self.pack,
            name=self.name,
            quantity=self.quantity,
            reason=self.reason,
            printer=self.printer,
            material=self.material,
            grams=self.cost.step("grams").total,
            cost_to_print=self.cost.step("print").total,
            cost_to_buy_each=self.cost_to_buy_each,
            currency=self.cost.currency,
        )


class ReprintBook:
    """The pending Reprints, in memory only (N5). Safe to use from several request threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[str, PendingReprint] = {}

    def add(
        self,
        *,
        pack: str,
        name: str,
        sha256: str | None,
        quantity: int,
        reason: str,
        printer: str,
        material: str,
        cost: workshop_costs.CostEstimate,
        cost_to_buy_each: workshop_costs.Number | None,
    ) -> PendingReprint:
        """Keep a new pending Reprint under a random 128-bit id."""
        with self._lock:
            reprint_id = secrets.token_hex(16)
            while reprint_id in self._items:
                reprint_id = secrets.token_hex(16)
            pending = PendingReprint(
                reprint_id, pack, name, sha256, quantity, reason, printer, material, cost, cost_to_buy_each
            )
            self._items[reprint_id] = pending
            return pending

    def get(self, reprint_id: str) -> PendingReprint | None:
        with self._lock:
            return self._items.get(reprint_id) if ID_RE.fullmatch(reprint_id) else None

    def remove(self, reprint_id: str) -> bool:
        """Drop a pending Reprint; whether it was there."""
        with self._lock:
            return self._items.pop(reprint_id, None) is not None

    def may_download(self, pack: str, reprint_id: str) -> bool:
        """Whether a Reprint of ``pack`` with this id waits (its STL may be served, N4)."""
        found = self.get(reprint_id)
        return found is not None and found.pack == pack

    def is_offered(self, pack: str, reprint_id: str) -> bool:
        found = self.get(reprint_id)
        return found is not None and found.pack == pack and found.offered

    def mark_offered(self, pack: str, reprint_id: str) -> bool:
        """Mark a Reprint of ``pack`` as offered (its STL was opened or served); whether it exists."""
        with self._lock:
            found = self._items.get(reprint_id) if ID_RE.fullmatch(reprint_id) else None
            if found is None or found.pack != pack:
                return False
            found.offered = True
            return True

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)


# --- Recording -----------------------------------------------------------------------------------------------------------


def _read_shelf(paths: WorkshopPaths) -> list[ShelfEntry]:
    """The entries of ``shelf.json`` (none when the file is missing). Raises ``ReprintRefused`` when it cannot be read."""
    try:
        try:
            data = read_bounded(paths.shelf_file)
        except FileNotFoundError:
            return []
        return workshop_shelf.parse_shelf(data)
    except (OSError, ShelfFormatError) as error:
        get_logger().error("shelf.json cannot be read for a reprint: %s", error.__class__.__name__)
        raise ReprintRefused(409, "shelf_unreadable", workshop_shelf.MSG_UNREADABLE) from error


def record_reprint(
    paths: WorkshopPaths,
    pending: PendingReprint,
    writer: Callable[[Any, bytes], None] = atomic_write,
    *,
    lock: AbstractContextManager[Any] | None = None,
    check_block: Callable[[], None] | None = None,
    today: Callable[[], date] = date.today,
    appender: Callable[[Any, LogLine], int] | None = None,
) -> int:
    """Record a Reprint that the person says was printed; return the new in-stock quantity.

    Under the LedgerLock: ``check_block`` decides the Print_Block again from disk and raises ``ReprintRefused``; then
    ``shelf.json`` and the Print_Log are read, the stock total is checked against 10,000, one line is appended and
    ``shelf.json`` is written through ``writer`` with the quantity added (every Reason, D7). When the shelf write
    fails the line is rolled back; when that fails too, the refusal says so. Every refusal leaves both files as they
    were. ``pending`` is marked ``recorded`` only after both writes.
    """
    with lock if lock is not None else threading.RLock():
        if pending.recorded:
            raise ReprintRefused(404, "no_such_reprint", MSG_GONE)
        if check_block is not None:
            check_block()
        entries = _read_shelf(paths)
        index = next((i for i, entry in enumerate(entries) if entry.pack == pending.pack), None)
        if index is None:
            raise ReprintRefused(409, "not_on_shelf", MSG_NOT_ON_SHELF)
        stock = entries[index].in_stock + pending.quantity
        check_stock(entries[index].in_stock, pending.quantity)
        entries[index] = replace(entries[index], in_stock=stock)
        document = workshop_shelf.shelf_document(entries)
        try:
            line = pending.log_line(today())
            before = (appender or workshop_printlog.append_line)(paths.print_log, line)
        except LogUnreadable as error:
            raise ReprintRefused(409, "log_unreadable", MSG_LOG_UNREADABLE) from error
        except (OSError, ValueError) as error:
            get_logger().error("the print log line could not be written: %s", error.__class__.__name__)
            raise ReprintRefused(500, "write_failed", MSG_LOG_NOT_SAVED) from error
        try:
            writer(paths.shelf_file, document)
        except Exception as error:  # whatever the shelf write raised, the log line goes back out
            get_logger().error("the shelf could not be written for a reprint: %s", error.__class__.__name__)
            if not workshop_printlog.rollback(paths.print_log, before):
                get_logger().error("the print log line could not be rolled back")
                raise ReprintRefused(500, "rollback_failed", MSG_ROLLBACK_FAILED) from error
            raise ReprintRefused(500, "write_failed", MSG_SHELF_NOT_SAVED) from error
        pending.recorded = True
        return stock
