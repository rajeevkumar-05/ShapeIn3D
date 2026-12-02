"""Reading a Pack's ``report.txt`` and turning it into the Check_Panel's marks.

``parse_report`` never raises: it gives a ``ParsedReport`` or ``Unreadable``. ``build_marks`` gives one mark per rule of
``shapein3d.parts.RULES`` (read once, when this module loads), by the design's order of precedence. Only public names
of ``shapein3d.parts`` are used, and the module reads no file.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from shapein3d.parts import RULES

MAX_REPORT_BYTES = 1_000_000
PASSES_LINE = "PASSES EVERY CHECK"

_FAILS_RE = re.compile(r"FAILS: ([1-9][0-9]*) findings")
_ONE_FINDINGS_RE = re.compile(r"\b1 findings\b")


def singular_findings(text: str) -> str:
    """``text`` with "1 findings" shown as "1 finding" (the Report's own first line always says "findings")."""
    return _ONE_FINDINGS_RE.sub("1 finding", text)

_FINDING_RE = re.compile(r"([a-z][a-z0-9_]*): (.*)", re.DOTALL)
_QUANTITY = r"-?[0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]+)?(?: (?:mm2|mm|MPa|pieces|piece|holes|hole))?"
_VALUES_RE = re.compile(
    r"(.*) \((?:measured (?P<measured>" + _QUANTITY + r")(?:, required (?P<req_b>(?:at least |at most )?)(?P<req_b_q>"
    + _QUANTITY
    + r"))?|required (?P<req_a>(?:at least |at most )?)(?P<req_a_q>"
    + _QUANTITY
    + r"))\)",
    re.DOTALL,
)
_QUANTITY_RE = re.compile(r"(?P<number>-?[0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]+)?)(?: (?P<unit>mm2|mm|MPa|pieces|piece|holes|hole))?")

_NON_PANEL = ("build", "design", "export")
_UNIT_WORDS = {"mm2": "mm²"}
_NO_WORDING_REASON = "a check failed"

# --- Wording ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RuleWording:
    """The words of one rule: its title, short reason, tick reason and the reason for a dash."""

    title: str
    short_reason: str
    tick_reason: str
    dash_reason: str


#: The ``fits_bed`` dash: the design names no printer (the Workshop has no Printer_File to point at).
FITS_BED_DASH_REASON = "Not checked: the design names no printer. Choose a printer and click Design it again."

WORDING: Mapping[str, RuleWording] = {
    "sound_mesh": RuleWording(
        "One solid piece", "not one solid piece", "Every part is one closed, solid piece.", ""
    ),
    "fits_bed": RuleWording(
        "Fits your printer",
        "too big for the printer",
        "Every part fits your printer's bed.",
        FITS_BED_DASH_REASON,
    ),
    "flat_base": RuleWording(
        "Sits flat on the bed",
        "base too small to sit flat",
        "Every part has enough flat base on the bed.",
        "",
    ),
    "overhang": RuleWording(
        "Prints without support",
        "needs support",
        "No part hangs out far enough to need support.",
        "",
    ),
    "min_wall": RuleWording(
        "Walls thick enough", "wall too thin", "Every wall is thick enough to print.", ""
    ),
    "hole_edge": RuleWording(
        "Holes stay inside the part",
        "a hole breaks through",
        "Every hole and slot has material all around it.",
        "Not needed here: no holes or slots",
    ),
    "no_collision": RuleWording(
        "Room for the real item",
        "hits the real item",
        "No part runs into the real item.",
        "Not needed here: no real item to hold",
    ),
    "joins": RuleWording(
        "Pieces fit together",
        "pieces don't fit together",
        "The pieces touch where they join and do not overlap.",
        "Not needed here: no pieces are joined",
    ),
    "strength": RuleWording(
        "Strong enough",
        "an arm is too weak",
        "Every arm is strong enough for its load.",
        "Not needed here: no arms",
    ),
}

STATUS_ONLY_REASONS: Mapping[str, str] = {
    "build": "a part can't be built",
    "design": "the design asks for an unknown check",
    "export": "the file couldn't be saved",
}

BUILD_DASH_REASON = "Not checked: a part could not be built"
NOT_CHECKED_YET_REASON = "Not checked yet"

# --- Parsing ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ParsedFinding:
    """One finding line: ``<rule>: <message>`` and an optional values group at its end."""

    rule: str
    message: str
    measured: str | None = None
    required: str | None = None
    bound: Literal["at least", "at most"] | None = None

    @property
    def measured_value(self) -> float | None:
        return _number(self.measured)

    @property
    def required_value(self) -> float | None:
        return _number(self.required)

    @property
    def unit(self) -> str | None:
        for quantity in (self.measured, self.required):
            if quantity is not None:
                found = _QUANTITY_RE.fullmatch(quantity)
                if found is not None and found.group("unit"):
                    return found.group("unit")
        return None

    @property
    def text(self) -> str:
        """The finding's words as the Report has them, without the ``<rule>: `` prefix."""
        return self.message + self.values_text()

    def values_text(self) -> str:
        parts: list[str] = []
        if self.measured is not None:
            parts.append(f"measured {self.measured}")
        if self.required is not None:
            bound = f"{self.bound} " if self.bound else ""
            parts.append(f"required {bound}{self.required}")
        return f" ({', '.join(parts)})" if parts else ""

    def line(self) -> str:
        """The finding as one Report line."""
        return f"{self.rule}: {self.text}"


@dataclass(frozen=True)
class ParsedReport:
    """A Report that follows the two forms of its first line."""

    first_line: str
    findings: tuple[ParsedFinding, ...]

    @property
    def passes(self) -> bool:
        return not self.findings

    def lines(self) -> list[str]:
        return [self.first_line, *(finding.line() for finding in self.findings)]


@dataclass(frozen=True)
class Unreadable:
    """A Report that cannot be read: it is never a pass."""

    reason: str


def parse_report(text: str | bytes) -> ParsedReport | Unreadable:
    """Parse the text of a ``report.txt``. Never raises."""
    try:
        return _parse(text)
    except Exception:  # noqa: BLE001 - the contract is "never raises"
        return Unreadable("the report could not be read")


def _parse(text: str | bytes) -> ParsedReport | Unreadable:
    if isinstance(text, (bytes, bytearray)):
        if len(text) > MAX_REPORT_BYTES:
            return Unreadable("the report is too large")
        try:
            text = bytes(text).decode("utf-8")
        except UnicodeDecodeError:
            return Unreadable("the report is not text")
    lines = [line.removesuffix("\r") for line in text.split("\n")]
    while lines and lines[-1] == "":
        lines.pop()
    if not lines:
        return Unreadable("the report is empty")
    first = lines[0]
    rest = lines[1:]
    if first == PASSES_LINE:
        if rest:
            return Unreadable("the report passes but has more lines")
        return ParsedReport(first, ())
    found = _FAILS_RE.fullmatch(first)
    if found is None:
        return Unreadable("the first line is not one of the two forms")
    if len(rest) != int(found.group(1)):
        return Unreadable("the number of findings does not match the first line")
    findings: list[ParsedFinding] = []
    for line in rest:
        finding = _parse_finding(line)
        if finding is None:
            return Unreadable("a finding line is not in the usual form")
        findings.append(finding)
    return ParsedReport(first, tuple(findings))


def _parse_finding(line: str) -> ParsedFinding | None:
    found = _FINDING_RE.fullmatch(line)
    if found is None:
        return None
    rule, rest = found.group(1), found.group(2)
    values = _VALUES_RE.fullmatch(rest)
    if values is None:
        return ParsedFinding(rule, rest)
    measured = values.group("measured")
    if values.group("req_a_q") is not None:
        required, bound_text = values.group("req_a_q"), values.group("req_a")
    else:
        required, bound_text = values.group("req_b_q"), values.group("req_b")
    bound: Literal["at least", "at most"] | None = None
    if bound_text:
        bound = "at least" if bound_text.strip() == "at least" else "at most"
    return ParsedFinding(rule, values.group(1), measured, required, bound)


def _number(quantity: str | None) -> float | None:
    if quantity is None:
        return None
    found = _QUANTITY_RE.fullmatch(quantity)
    return float(found.group("number")) if found else None


# --- Design facts --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class DesignFacts:
    """What applicability needs to know about the design."""

    has_printer: bool = False
    has_hole_or_slot: bool = False
    has_component: bool = False
    has_join: bool = False
    has_arm: bool = False


def facts_from_design(design: object) -> DesignFacts:
    """The ``DesignFacts`` of a design given as parsed JSON (a mapping). Anything else gives no facts."""
    if not isinstance(design, Mapping):
        return DesignFacts()
    blocks: set[str] = set()
    parts = design.get("parts")
    if isinstance(parts, Sequence) and not isinstance(parts, (str, bytes)):
        for part in parts:
            features = part.get("features") if isinstance(part, Mapping) else None
            if isinstance(features, Sequence) and not isinstance(features, (str, bytes)):
                for feature in features:
                    if isinstance(feature, Mapping) and isinstance(feature.get("block"), str):
                        blocks.add(str(feature["block"]))
    return DesignFacts(
        has_printer=isinstance(design.get("printer"), Mapping),
        has_hole_or_slot=bool(blocks & {"hole", "slot"}),
        has_component=_non_empty(design.get("components")),
        has_join=_non_empty(design.get("joins")),
        has_arm="arm" in blocks,
    )


def _non_empty(value: object) -> bool:
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes)) and len(value) > 0


_APPLIES = {
    "fits_bed": lambda facts: facts.has_printer,
    "hole_edge": lambda facts: facts.has_hole_or_slot,
    "no_collision": lambda facts: facts.has_component,
    "joins": lambda facts: facts.has_join,
    "strength": lambda facts: facts.has_arm,
}


def rule_applies(rule: str, facts: DesignFacts) -> bool:
    """Whether the rule applies to a design with these facts (the Wording table's last column)."""
    check = _APPLIES.get(rule)
    return True if check is None else bool(check(facts))


# --- Marks ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Mark:
    """One row of the Check_Panel."""

    rule: str
    title: str
    state: Literal["cross", "tick", "dash"]
    reason: str
    details: tuple[str, ...] = ()
    greyed: bool = False
    note: str | None = None


def rule_names() -> tuple[str, ...]:
    """The names of the rules of ``RULES``, in order."""
    return tuple(info.name for info in RULES)


def short_reason(rule: str) -> str:
    """The short reason of a rule, also for ``build``, ``design`` and ``export``."""
    wording = WORDING.get(rule)
    if wording is not None:
        return wording.short_reason
    return STATUS_ONLY_REASONS.get(rule, _NO_WORDING_REASON)


def plain_values(finding: ParsedFinding) -> str:
    """The finding's values in plain words, or its message when it has none.

    ``0.5 mm; needs at least 0.8 mm``, ``120 mm; needs at most 100 mm``, ``needs 0.05 mm``.
    """
    measured = _plain_quantity(finding.measured)
    required = _plain_quantity(finding.required)
    if measured is None and required is None:
        return finding.message
    need = None
    if required is not None:
        need = f"needs {finding.bound} {required}" if finding.bound else f"needs {required}"
    return "; ".join(part for part in (measured, need) if part is not None)


def _plain_quantity(quantity: str | None) -> str | None:
    if quantity is None:
        return None
    found = _QUANTITY_RE.fullmatch(quantity)
    if found is None or not found.group("unit"):
        return quantity
    unit = found.group("unit")
    return f"{found.group('number')} {_UNIT_WORDS.get(unit, unit)}"


def build_marks(
    report: ParsedReport | None,
    facts: DesignFacts,
    *,
    pending: bool = False,
    printer_note: str | None = None,
) -> tuple[Mark, ...]:
    """One mark for each rule of ``RULES``, in order, by the precedence of the design.

    1. a finding of the rule: a cross; 2. the rule does not apply: a dash; 3. a ``build`` finding: a dash; 4. a tick.
    With no report every rule is a dash ("Not checked yet"), never a tick. ``pending`` greys the marks.
    """
    marks: list[Mark] = []
    has_build = report is not None and any(f.rule == "build" for f in report.findings)
    for info in RULES:
        wording = WORDING.get(info.name)
        title = wording.title if wording else info.description
        note = printer_note if info.name == "fits_bed" else None
        if report is None:
            marks.append(Mark(info.name, title, "dash", NOT_CHECKED_YET_REASON, (), pending, note))
            continue
        own = [f for f in report.findings if f.rule == info.name]
        if own:
            reason = plain_values(own[0])
            if len(own) > 1:
                reason += f" and {len(own) - 1} more"
            marks.append(Mark(info.name, title, "cross", reason, tuple(f.text for f in own), pending, note))
        elif not rule_applies(info.name, facts):
            marks.append(Mark(info.name, title, "dash", wording.dash_reason if wording else "Not needed here", (), pending, note))
        elif has_build:
            marks.append(Mark(info.name, title, "dash", BUILD_DASH_REASON, (), pending, note))
        else:
            marks.append(Mark(info.name, title, "tick", wording.tick_reason if wording else "Passed.", (), pending, note))
    return tuple(marks)


# --- Findings under the status line --------------------------------------------------------------------------------


@dataclass(frozen=True)
class StatusFinding:
    """A finding as it shows under the status line: its short reason and the Report's words."""

    rule: str
    label: str
    text: str
    in_panel: bool


def status_findings(report: ParsedReport) -> tuple[StatusFinding, ...]:
    """Every finding, labelled with its short reason, without the ``<rule>: `` prefix."""
    names = set(rule_names())
    return tuple(
        StatusFinding(f.rule, short_reason(f.rule), f.text, f.rule in names and f.rule not in _NON_PANEL)
        for f in report.findings
    )


def non_panel_findings(report: ParsedReport) -> tuple[ParsedFinding, ...]:
    """Findings of ``build``, ``design``, ``export`` or of a rule that is not in ``RULES``: status line only."""
    names = set(rule_names()) - set(_NON_PANEL)
    return tuple(f for f in report.findings if f.rule not in names)


# --- The fits_bed note ---------------------------------------------------------------------------------------------


def _g(value: object) -> str:
    return f"{value:g}" if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)


def _bed_text(bed: object) -> str | None:
    if isinstance(bed, Sequence) and not isinstance(bed, (str, bytes)) and len(bed) == 3:
        return " x ".join(_g(side) for side in bed)
    return None


def _same_printer(design_bed: str, design_nozzle: object, saved: object) -> bool:
    """Whether a Workshop_Printer has the design's bed and, when the design names one, its nozzle."""
    if not isinstance(saved, Mapping) or _bed_text(saved.get("bed")) != design_bed:
        return False
    saved_nozzle = saved.get("nozzle")
    if design_nozzle is None or saved_nozzle is None:
        return True
    return _g(design_nozzle) == _g(saved_nozzle)


def printer_note(design_printer: object, saved_printers: Sequence[object] | None) -> str | None:
    """The note under ``fits_bed`` when the design was checked for a bed and nozzle that no Workshop_Printer has.

    ``saved_printers`` are the Workshop_Printers as mappings with ``bed`` and ``nozzle``. With none saved, or when the
    design names no printer, there is no note.
    """
    if not isinstance(design_printer, Mapping) or not saved_printers:
        return None
    design_bed = _bed_text(design_printer.get("bed"))
    if design_bed is None:
        return None
    design_nozzle = design_printer.get("nozzle")
    if any(_same_printer(design_bed, design_nozzle, saved) for saved in saved_printers):
        return None
    checked = f"a {design_bed} mm bed"
    if design_nozzle is not None:
        checked += f" and a {_g(design_nozzle)} mm nozzle"
    return f"Checked for {checked}, which is none of your saved printers. Choose a printer and click Design it again."
