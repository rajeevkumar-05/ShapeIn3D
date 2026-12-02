"""HistoryKeeper: the Versions of each Pack's ``design.json`` and the append-only ``history.jsonl``.

Files in ``tools/<pack>/history/`` or ``parts/<pack>/history/``: ``vNNNN.json`` (the exact bytes of Version N, created
once with mode ``"xb"``) and ``history.jsonl`` (one JSON object per line, appended with one write). Nothing is ever
rewritten, and no file in the folder is named ``design.json``.

Standard library only, apart from the Workshop's own ``workshop_files``, ``workshop_paths`` and ``workshop_report``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from workshop_files import (
    FileTooLargeError,
    StrictJSONError,
    append_line,
    get_logger,
    parse_strict_json,
    read_bounded,
)
from workshop_paths import WorkshopPaths, pack_kind
from workshop_report import ParsedReport, singular_findings

HISTORY_DIR = "history"
LOG_NAME = "history.jsonl"
#: ``history.jsonl`` is read up to this size; a larger log is not read and the Pack works in memory.
MAX_LOG_BYTES = 16_000_000
#: Copies that could not be written stay in memory; at most this many per Pack.
MAX_MEMORY_COPIES = 20

RESULTS = ("passes", "fails", "cant_be_read", "not_checked")

_COPY_RE = re.compile(r"^v([0-9]+)\.json$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")

MEMORY_NOTE = "The History could not be saved to disk, so it is kept only while the Workshop runs."


def copy_name(number: int) -> str:
    """``v0001.json`` ... ``v9999.json``, then ``v10000.json`` and so on."""
    return f"v{number:04d}.json"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass(frozen=True)
class VersionResult:
    """The one result of a Version."""

    result: str
    summary: str | None = None
    findings: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()
    report_time: str | None = None
    maybe_earlier: bool = False
    recorded: str | None = None


@dataclass(frozen=True)
class Version:
    """A Version of ``design.json``, with its result once it has one."""

    number: int
    sha256: str
    file: str
    bytes: int
    seen: str
    result: VersionResult | None = None


@dataclass(frozen=True)
class RuleChanges:
    """For the History list: the rules fixed since the previous Version and the rules still failing."""

    fixed: tuple[str, ...]
    still_failing: tuple[str, ...]


def finding_rule(line: str) -> str:
    """The rule of a finding line (the text before the first ``:``)."""
    return line.split(":", 1)[0].strip()


def rule_changes(before: Sequence[str], after: Sequence[str]) -> RuleChanges:
    """Rules with a finding before and none now (fixed), and rules with a finding in both (still failing).

    Each rule appears once, in the order of its first finding.
    """
    before_rules = list(dict.fromkeys(finding_rule(line) for line in before))
    after_rules = {finding_rule(line) for line in after}
    return RuleChanges(
        fixed=tuple(rule for rule in before_rules if rule not in after_rules),
        still_failing=tuple(rule for rule in before_rules if rule in after_rules),
    )


@dataclass
class _PackHistory:
    versions: dict[int, Version] = field(default_factory=dict)
    results: dict[int, VersionResult] = field(default_factory=dict)
    memory_only: bool = False
    needs_newline: bool = False
    memory_copies: dict[int, bytes] = field(default_factory=dict)


def _strings(value: Any) -> tuple[str, ...]:
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return tuple(value)
    return ()


def _result_from_record(record: Mapping[str, Any]) -> VersionResult | None:
    result = record.get("result")
    if result not in RESULTS:
        return None
    summary = record.get("summary")
    report_time = record.get("report_time")
    recorded = record.get("recorded")
    return VersionResult(
        result=str(result),
        summary=singular_findings(summary) if isinstance(summary, str) else None,
        findings=_strings(record.get("findings")),
        problems=_strings(record.get("problems")),
        report_time=report_time if isinstance(report_time, str) else None,
        maybe_earlier=record.get("maybe_earlier") is True,
        recorded=recorded if isinstance(recorded, str) else None,
    )


def _result_to_record(number: int, result: VersionResult) -> dict[str, Any]:
    record: dict[str, Any] = {"record": "result", "number": number, "result": result.result}
    if result.result in ("passes", "fails"):
        record["summary"] = result.summary or ""
        record["findings"] = list(result.findings)
        record["report_time"] = result.report_time
        record["maybe_earlier"] = result.maybe_earlier
    elif result.result == "cant_be_read":
        record["problems"] = list(result.problems)
    record["recorded"] = result.recorded
    return record


class HistoryKeeper:
    """Records the Versions of every Pack. One keeper serves the watcher; it is safe to call from several threads."""

    def __init__(self, paths: WorkshopPaths, clock: Callable[[], str] = _now) -> None:
        self._paths = paths
        self._clock = clock
        self._lock = threading.RLock()
        self._state: dict[str, _PackHistory] = {}

    # --- Reading ------------------------------------------------------------------------------------------------

    def _dir(self, pack: str) -> Path:
        """``<tools or parts>/<pack>/history``: a Tool_Pack name lives in ``tools/``, a Part_Pack name in ``parts/``."""
        kind = pack_kind(pack)
        if kind is None:
            raise ValueError("not a Pack name")
        return (self._paths.tools if kind == "tool" else self._paths.parts) / pack / HISTORY_DIR

    def _load(self, pack: str) -> _PackHistory:
        """The Pack's state; the log is read the first time the keeper looks at the Pack."""
        state = self._state.get(pack)
        if state is not None:
            return state
        state = _PackHistory()
        self._state[pack] = state
        log_path = self._dir(pack) / LOG_NAME
        try:
            data = read_bounded(log_path, MAX_LOG_BYTES)
        except FileNotFoundError:
            return state
        except (OSError, FileTooLargeError) as error:
            get_logger().warning("history_unreadable pack=%s reason=%s", pack, type(error).__name__)
            state.memory_only = True
            return state
        state.needs_newline = bool(data) and not data.endswith(b"\n")
        for raw in data.split(b"\n"):
            raw = raw.strip()
            if not raw:
                continue
            try:
                record = parse_strict_json(raw)
            except StrictJSONError:
                continue  # a torn or damaged line is skipped
            self._apply_record(state, record)
        return state

    @staticmethod
    def _apply_record(state: _PackHistory, record: Any) -> None:
        if not isinstance(record, dict):
            return
        number = record.get("number")
        if not isinstance(number, int) or isinstance(number, bool) or number < 1:
            return
        kind = record.get("record")
        if kind == "version":
            sha = record.get("sha256")
            file = record.get("file")
            size = record.get("bytes")
            seen = record.get("seen")
            if (
                number in state.versions
                or not isinstance(sha, str)
                or not _SHA_RE.match(sha)
                or file != copy_name(number)
                or not isinstance(size, int)
                or isinstance(size, bool)
                or not isinstance(seen, str)
            ):
                return
            state.versions[number] = Version(number, sha, file, size, seen)
        elif kind == "result" and number not in state.results:
            result = _result_from_record(record)
            if result is not None:
                state.results[number] = result

    # --- Writing ------------------------------------------------------------------------------------------------

    def _append(self, pack: str, state: _PackHistory, record: dict[str, Any]) -> None:
        """Append one log line; on failure the keeper logs the reason and works in memory for this Pack."""
        if state.memory_only:
            return
        try:
            directory = self._dir(pack)
            directory.mkdir(exist_ok=True)
            path = directory / LOG_NAME
            if state.needs_newline:
                append_line(path, "")  # ends a torn last line
                state.needs_newline = False
            append_line(path, json.dumps(record, ensure_ascii=True, separators=(",", ":")))
        except OSError as error:
            get_logger().warning("history_write_failed pack=%s reason=%s", pack, type(error).__name__)
            state.memory_only = True

    def _write_copy(self, pack: str, state: _PackHistory, number: int, data: bytes) -> int:
        """Write ``vNNNN.json`` with mode ``"xb"``; returns the number used. Never overwrites a file."""
        if not state.memory_only:
            try:
                directory = self._dir(pack)
                directory.mkdir(exist_ok=True)
                while True:
                    try:
                        with open(directory / copy_name(number), "xb") as handle:
                            handle.write(data)
                            handle.flush()
                            os.fsync(handle.fileno())
                        return number
                    except FileExistsError:
                        number += 1
            except OSError as error:
                get_logger().warning("history_write_failed pack=%s reason=%s", pack, type(error).__name__)
                state.memory_only = True
        state.memory_copies[number] = data
        while len(state.memory_copies) > MAX_MEMORY_COPIES:
            del state.memory_copies[min(state.memory_copies)]
        return number

    def _next_number(self, pack: str, state: _PackHistory) -> int:
        """One more than the highest number in the log and in the copy file names."""
        highest = max([*state.versions, *state.results, *state.memory_copies], default=0)
        try:
            for name in os.listdir(self._dir(pack)):
                found = _COPY_RE.match(name)
                if found:
                    highest = max(highest, int(found.group(1)))
        except OSError:
            pass
        return highest + 1

    def _record_result(self, pack: str, state: _PackHistory, number: int, result: VersionResult) -> None:
        """Write a result once: never for a number that has one."""
        if number in state.results or number not in state.versions:
            return
        result = replace(result, recorded=self._clock())
        state.results[number] = result
        self._append(pack, state, _result_to_record(number, result))

    # --- The look ---------------------------------------------------------------------------------------------

    def look(
        self,
        pack: str,
        design_bytes: bytes,
        *,
        problems: Sequence[str] = (),
        report: ParsedReport | None = None,
        report_time: str | None = None,
        maybe_earlier: bool = False,
    ) -> tuple[Version, ...]:
        """One look at a Pack whose ``design.json`` could be read. Returns the Versions, oldest first.

        ``problems`` is empty when the design loads, otherwise the problems' plain text. ``report`` is the Pack's
        Current_Report when it exists and could be read, otherwise ``None``.
        """
        with self._lock:
            state = self._load(pack)
            sha = hashlib.sha256(design_bytes).hexdigest()
            newest = state.versions[max(state.versions)] if state.versions else None
            if newest is None or newest.sha256 != sha:
                if newest is not None and newest.number not in state.results:
                    self._record_result(pack, state, newest.number, VersionResult("not_checked"))
                number = self._write_copy(pack, state, self._next_number(pack, state), design_bytes)
                version = Version(number, sha, copy_name(number), len(design_bytes), self._clock())
                state.versions[number] = version
                self._append(
                    pack,
                    state,
                    {
                        "record": "version",
                        "number": number,
                        "sha256": sha,
                        "file": version.file,
                        "bytes": version.bytes,
                        "seen": version.seen,
                    },
                )
                if problems:
                    self._record_result(pack, state, number, VersionResult("cant_be_read", problems=tuple(problems)))
                newest = version
            if newest.number not in state.results and report is not None and not problems:
                self._record_result(
                    pack,
                    state,
                    newest.number,
                    VersionResult(
                        "passes" if report.passes else "fails",
                        summary=report.first_line,
                        findings=tuple(finding.line() for finding in report.findings),
                        report_time=report_time,
                        maybe_earlier=maybe_earlier,
                    ),
                )
            return self._versions(state)

    # --- Queries ----------------------------------------------------------------------------------------------

    @staticmethod
    def _versions(state: _PackHistory) -> tuple[Version, ...]:
        return tuple(replace(state.versions[n], result=state.results.get(n)) for n in sorted(state.versions))

    def versions(self, pack: str) -> tuple[Version, ...]:
        """The Pack's Versions, oldest first, each with its result when it has one."""
        with self._lock:
            return self._versions(self._load(pack))

    def newest(self, pack: str) -> Version | None:
        versions = self.versions(pack)
        return versions[-1] if versions else None

    def is_memory_only(self, pack: str) -> bool:
        """True when the History could not be written for this Pack and is kept in memory only."""
        with self._lock:
            return self._load(pack).memory_only

    def note(self, pack: str) -> str | None:
        """The plain words for the History list when it is kept in memory only."""
        return MEMORY_NOTE if self.is_memory_only(pack) else None

    def version_bytes(self, pack: str, number: int) -> bytes | None:
        """The exact bytes of a Version, from its copy (or from memory when the copy could not be written)."""
        with self._lock:
            state = self._load(pack)
            if number not in state.versions:
                return None
            if number in state.memory_copies:
                return state.memory_copies[number]
            try:
                return read_bounded(self._dir(pack) / copy_name(number), 1_000_001)
            except OSError:
                return None

    def changes(self, pack: str, number: int) -> RuleChanges | None:
        """The checks fixed and still failing for a Version, or ``None`` when the list does not show them.

        Shown only for a Version whose previous Version failed and which has a ``passes`` or ``fails`` result.
        """
        versions = {v.number: v for v in self.versions(pack)}
        current = versions.get(number)
        ordered = sorted(versions)
        if current is None or current.result is None or current.result.result not in ("passes", "fails"):
            return None
        index = ordered.index(number)
        if index == 0:
            return None
        previous = versions[ordered[index - 1]]
        if previous.result is None or previous.result.result != "fails":
            return None
        return rule_changes(previous.result.findings, current.result.findings)
