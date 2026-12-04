"""The Dashboard's numbers (Requirements 4.1 to 4.5, 4.8, 4.9, 14.10; D9, N7). Pure: no file, clock or server.

The inputs are what the caller read: the Parts_Shelf entries, the Print_Log lines, the Tool_Pack facts, the local
date and the current Currency. The caller passes the Packs of ``tools/`` and ``parts/``, the shelf and the log only, so
the Example_Packs and the Example_Shelf never enter a list, a count or the Monthly_Saving (Requirement 4.9).
"""

from __future__ import annotations

import datetime
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Any

import workshop_costs
from workshop_printlog import LogLine
from workshop_settings import Settings
from workshop_shelf import ShelfEntry

RECENT_LIMIT = 10
TOOLS_LISTED = 5

EMPTY_TEXT = "Nothing here yet: make a tool, add a spare part or open the example"
ESTIMATED = "estimated"


# --- Month (D9) ---------------------------------------------------------------------------------------------------------


def month_of(moment: datetime.date | datetime.datetime, tz: datetime.tzinfo | None = None) -> tuple[int, int]:
    """The ``(year, month)`` of a local calendar date (D9).

    A Print_Log date is already a local date. A ``datetime`` with a time zone is first moved to ``tz`` (the local zone
    when ``tz`` is None); one without a time zone is taken as local time as it is.
    """
    if isinstance(moment, datetime.datetime):
        if moment.tzinfo is not None:
            moment = moment.astimezone(tz)
        return moment.year, moment.month
    return moment.year, moment.month


MONTH_NAMES = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip


def month_label(month: tuple[int, int]) -> str:
    """The month in words, always in English whatever the machine's language: ``December 2026``."""
    return f"{MONTH_NAMES[month[1] - 1]} {month[0]:04d}"


# --- Settings the costs wait for ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class MissingSetting:
    """One setting that keeps a cost to print from being worked out, and where the person fixes it."""

    item: str
    text: str
    link: str = "#/settings"

    def as_json(self) -> dict[str, str]:
        return {"item": self.item, "text": self.text, "link": self.link}


def _names(names: Sequence[str]) -> str:
    return ", ".join(names)


def missing_cost_settings(settings: Settings) -> list[MissingSetting]:
    """The settings the cost to print needs and does not have yet: grams per hour of a printer, price per kg of a
    material and the machine cost per hour. A list is empty when everything is set."""
    missing: list[MissingSetting] = []
    if not settings.printers:
        missing.append(MissingSetting("printers", "Add a printer"))
    else:
        no_speed = [p.name for p in settings.printers if p.grams_per_hour is None]
        if no_speed:
            missing.append(MissingSetting("printers", f"Grams per hour of {_names(no_speed)}"))
    no_price = [m.name for m in settings.materials if m.price_per_kg is None]
    if no_price:
        missing.append(MissingSetting("materials", f"Price per kg of {_names(no_price)}"))
    if settings.machine_cost_per_hour is None:
        missing.append(MissingSetting("machine", "Machine cost per hour"))
    return missing


# --- Below_Stock (Requirement 4.1) ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class BelowStockItem:
    """One Below_Stock entry: ``reprint`` is whether its Reprint button shows, else ``reason`` says why not."""

    pack: str
    name: str
    machine: str
    in_stock: int
    keep: int
    reprint: bool
    reason: str | None
    reason_code: str | None

    @property
    def gap(self) -> int:
        return self.keep - self.in_stock

    def as_json(self) -> dict[str, Any]:
        return {
            "pack": self.pack,
            "name": self.name,
            "machine": self.machine,
            "inStock": self.in_stock,
            "keep": self.keep,
            "reprint": self.reprint,
            "reason": self.reason,
            "reasonCode": self.reason_code,
        }


@dataclass(frozen=True)
class Offer:
    """What the caller decided for one entry: a Reprint button, or the reason (and its code) why there is none."""

    reprint: bool
    reason: str | None = None
    code: str | None = None


def below_stock(entries: Sequence[ShelfEntry], decide: Callable[[ShelfEntry], Offer]) -> list[BelowStockItem]:
    """The entries whose in stock is below keep-on-hand, lowest in-stock ÷ keep first, then name, then Pack."""
    short = [entry for entry in entries if entry.in_stock < entry.keep]
    short.sort(key=lambda entry: (Fraction(entry.in_stock, entry.keep), entry.name, entry.pack))
    items: list[BelowStockItem] = []
    for entry in short:
        offer = decide(entry)
        items.append(
            BelowStockItem(
                pack=entry.pack,
                name=entry.name,
                machine=entry.machine,
                in_stock=entry.in_stock,
                keep=entry.keep,
                reprint=offer.reprint,
                reason=None if offer.reprint else offer.reason,
                reason_code=None if offer.reprint else offer.code,
            )
        )
    return items


# --- Recent prints (Requirement 4.2) --------------------------------------------------------------------------------------


def recent_prints(lines: Sequence[LogLine], limit: int = RECENT_LIMIT) -> list[LogLine]:
    """The last ``limit`` lines in file order, newest first."""
    return list(reversed(lines[-limit:])) if limit > 0 else []


def print_json(line: LogLine) -> dict[str, Any]:
    """A Print_Log line for the page: date, part, quantity, Reason and the estimated cost."""
    cost = workshop_costs.exact(line.cost_to_print_value)
    cost_text = None if cost is None else workshop_costs.money_text(cost, line.currency)
    return {
        "date": line.date,
        "part": line.part,
        "name": line.name,
        "quantity": line.quantity_value,
        "reason": line.reason,
        "costToPrint": line.cost_to_print or None,
        "currency": line.currency,
        "costText": cost_text,
    }


# --- The Print log view: the lines, newest first ----------------------------------------------------------------------------

#: The most lines ``GET /api/printlog`` lists; older lines stay in ``print_log.csv``.
PRINT_LOG_LIMIT = 1000


def log_line_json(line: LogLine) -> dict[str, Any]:
    """A Print_Log line for the Print log view: the Dashboard's fields and the printer, material, grams and cost to buy."""
    return {
        **print_json(line),
        "printer": line.printer,
        "material": line.material,
        "grams": line.grams or None,
        "costToBuyEach": line.cost_to_buy_each or None,
    }


def log_listing(lines: Sequence[LogLine] | None, message: str | None = None, limit: int = PRINT_LOG_LIMIT) -> dict[str, Any]:
    """The body of ``GET /api/printlog``: the newest ``limit`` lines, newest first.

    ``lines`` is None (with the Plain_Message) when the Print_Log cannot be read: ``readable`` is false and the list is
    empty. A missing file is an empty readable log. ``note`` says "Showing the newest <limit> of <total> lines." when
    there are more than ``limit`` lines.
    """
    if lines is None:
        return {"readable": False, "message": message, "total": 0, "shown": 0, "note": None, "lines": []}
    total = len(lines)
    shown = recent_prints(lines, limit)
    note = f"Showing the newest {limit} of {total} lines." if total > limit else None
    return {
        "readable": True,
        "message": None,
        "total": total,
        "shown": len(shown),
        "note": note,
        "lines": [log_line_json(line) for line in shown],
    }


# --- Tools made (Requirement 4.3) -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolFact:
    """What the Dashboard needs of one Tool_Pack. ``made`` is True when its current version passes every check and is
    approved; ``stamp_ns`` is the time of its Current_Report (the newest approval or report time)."""

    pack: str
    name: str
    made: bool
    stamp_ns: int


@dataclass(frozen=True)
class ToolsMade:
    count: int
    newest: tuple[ToolFact, ...]

    def as_json(self) -> dict[str, Any]:
        return {"count": self.count, "newest": [{"pack": t.pack, "name": t.name} for t in self.newest]}


def _tool_number(pack: str) -> int:
    digits = pack[2:].split("_", 1)[0]
    return int(digits) if digits.isdigit() else 0


def tools_made(tools: Sequence[ToolFact], listed: int = TOOLS_LISTED) -> ToolsMade:
    """How many tools are made and the ``listed`` newest, newest time first, then the higher TL number."""
    made = [tool for tool in tools if tool.made]
    made.sort(key=lambda tool: (tool.stamp_ns, _tool_number(tool.pack)), reverse=True)
    return ToolsMade(len(made), tuple(made[:listed]))


# --- Monthly_Saving (Requirements 4.4, 4.5, 14.10; D9, N7) ---------------------------------------------------------------------


@dataclass(frozen=True)
class MonthlySaving:
    """The saving of one month in one Currency, and how many of the month's lines it covers or leaves out.

    ``covered + left_out_missing + left_out_currency == month_lines``. A line in another currency counts as "another
    currency" whatever its costs; a line in the current Currency without both costs counts as "missing".
    """

    month: str
    currency: str
    amount: Fraction
    covered: int
    left_out_missing: int
    left_out_currency: int
    missing_settings: tuple[MissingSetting, ...] = ()

    @property
    def month_lines(self) -> int:
        return self.covered + self.left_out_missing + self.left_out_currency

    @property
    def left_out(self) -> int:
        return self.left_out_missing + self.left_out_currency

    @property
    def amount_text(self) -> str:
        return workshop_costs.saving_text(self.amount, self.currency)

    @property
    def how_text(self) -> str:
        lines = _lines(self.covered)
        return (
            f"Estimated: for each of the {lines} of {self.month} in {self.currency or 'your currency'} with both costs, "
            "cost to buy × quantity − cost to print, added up."
        )

    @property
    def left_out_text(self) -> str | None:
        if self.left_out == 0:
            return None
        parts: list[str] = []
        if self.left_out_missing:
            parts.append(f"{_lines(self.left_out_missing)} without a cost to buy or a cost to print")
        if self.left_out_currency:
            parts.append(f"{_lines(self.left_out_currency)} in another currency than {self.currency or 'the one you chose'}")
        return f"Left out: {', '.join(parts)}."

    def as_json(self) -> dict[str, Any]:
        return {
            "label": ESTIMATED,
            "month": self.month,
            "currency": self.currency,
            "amount": workshop_costs.fixed(self.amount, 2),
            "text": self.amount_text,
            "how": self.how_text,
            "covered": self.covered,
            "monthLines": self.month_lines,
            "leftOut": self.left_out,
            "leftOutMissingCost": self.left_out_missing,
            "leftOutOtherCurrency": self.left_out_currency,
            "leftOutText": self.left_out_text,
            "missingSettings": [m.as_json() for m in self.missing_settings],
        }


def _lines(count: int) -> str:
    return f"{count} line" if count == 1 else f"{count} lines"


def monthly_saving(lines: Sequence[LogLine], today: datetime.date, currency: str) -> MonthlySaving:
    """The sum of ``cost to buy each × quantity − cost to print`` over the lines of ``today``'s month, in ``currency``,
    that have both costs. Sums are exact fractions; nothing is rounded here."""
    month = month_of(today)
    amount = Fraction(0)
    covered = missing = other = 0
    for line in lines:
        if month_of(line.day) != month:
            continue
        if line.currency != currency:
            other += 1
            continue
        buy = workshop_costs.exact(line.cost_to_buy_each_value)
        make = workshop_costs.exact(line.cost_to_print_value)
        if buy is None or make is None:
            missing += 1
            continue
        amount += buy * line.quantity_value - make
        covered += 1
    return MonthlySaving(month_label(month), currency, amount, covered, missing, other)


# --- The Dashboard ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Dashboard:
    """Everything the Dashboard shows. ``shelf_message`` and ``log_message`` are set when that file cannot be read."""

    below_stock: tuple[BelowStockItem, ...]
    recent: tuple[LogLine, ...]
    tools: ToolsMade
    saving: MonthlySaving
    empty: bool
    shelf_message: str | None = None
    log_message: str | None = None

    @property
    def first_reprint(self) -> BelowStockItem | None:
        """The first Below_Stock part, in order, whose Reprint offer holds (Next_Step_Line row 3)."""
        return next((item for item in self.below_stock if item.reprint), None)

    def as_json(self) -> dict[str, Any]:
        return {
            "empty": self.empty,
            "emptyText": EMPTY_TEXT if self.empty else None,
            "belowStock": [item.as_json() for item in self.below_stock],
            "recentPrints": [print_json(line) for line in self.recent],
            "toolsMade": self.tools.as_json(),
            "monthlySaving": self.saving.as_json(),
            "shelfMessage": self.shelf_message,
            "logMessage": self.log_message,
        }


def build_dashboard(
    *,
    entries: Sequence[ShelfEntry] | None,
    lines: Sequence[LogLine] | None,
    tools: Sequence[ToolFact],
    tool_packs: int,
    decide: Callable[[ShelfEntry], Offer],
    today: datetime.date,
    currency: str,
    shelf_message: str | None = None,
    log_message: str | None = None,
    missing_settings: Sequence[MissingSetting] = (),
) -> Dashboard:
    """Put the Dashboard together. ``entries`` or ``lines`` is None when that file cannot be read (its message is
    shown instead); the empty message needs both to be readable, no entry, no Tool_Pack and no log line."""
    shelf = list(entries) if entries is not None else []
    log = list(lines) if lines is not None else []
    empty = entries is not None and lines is not None and not shelf and tool_packs == 0 and not log
    return Dashboard(
        below_stock=tuple(below_stock(shelf, decide)),
        recent=tuple(recent_prints(log)),
        tools=tools_made(tools),
        saving=replace(monthly_saving(log, today, currency), missing_settings=tuple(missing_settings)),
        empty=empty,
        shelf_message=shelf_message,
        log_message=log_message,
    )
