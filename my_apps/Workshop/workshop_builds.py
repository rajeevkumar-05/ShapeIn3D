"""BuildManager: a queue of design builds, one worker at a time, a cache by SHA-256 and the payload for the page.

Standard library only. A build runs ``workshop_build_worker.py --design <history copy>`` through ``workshop_runner`` and
turns the worker's one ``workshop-build-1`` document into the payload that the Object_View draws and the Cost_Estimate
reads (``payload["volume"]["totalCm3"]`` is the worker's ``volume_cm3_total``).
"""

from __future__ import annotations

import math
import subprocess
import sys
import threading
from collections import OrderedDict, deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from workshop_files import StrictJSONError, get_logger, parse_strict_json
from workshop_runner import CHILD_TIMEOUT_SECONDS, CapturedResult, run_captured

BUILD_FORMAT = "workshop-build-1"
MAX_CACHE_ENTRIES = 8
MAX_CACHE_BYTES = 256 * 1024 * 1024
MAX_TRIANGLES = 1_000_000
MAX_FAILURES_KEPT = 64
STDERR_LOG_LIMIT = 4000

#: ``preview.html``'s colours for the parts, by position in the design, repeated after the eighth.
PART_COLOURS = ("#4c78a8", "#f58518", "#b279a2", "#e45756", "#eeca3b", "#9d755d", "#ff9da6", "#bab0ac")
COMPONENT_COLOUR = "#22c55e"
COMPONENT_OPACITY = 0.3

CUBIC_CM = "cm\u00b3"
VOLUME_PROBLEM = "The volume of this part can't be measured: it is not one closed solid."
TOO_LARGE_TEXT = "This design is too large to show here (more than 1,000,000 triangles). Open preview.html to see it."
FAILED_TEXT = "The 3D view could not be made for this version. The checks and the report are not affected."

STATE_QUEUED = "queued"
STATE_RUNNING = "running"
STATE_READY = "ready"
STATE_TOO_LARGE = "too_large"
STATE_FAILED = "failed"
STATE_UNKNOWN = "unknown"

Runner = Callable[..., CapturedResult]


class BuildDocumentError(ValueError):
    """The worker's output is not one valid ``workshop-build-1`` document."""


# --- Formatting ------------------------------------------------------------------------------------------------------


def _tenth(value: float) -> str:
    text = f"{value:.1f}"
    return "0.0" if text == "-0.0" else text


def format_size(size: Sequence[float]) -> str:
    """``L x W x H mm`` to 0.1 mm."""
    return f"{_tenth(size[0])} x {_tenth(size[1])} x {_tenth(size[2])} mm"


def format_volume(volume_cm3: float) -> str:
    """A volume in cm3 to 0.1."""
    return f"{_tenth(volume_cm3)} {CUBIC_CM}"


def overall_size(vertex_lists: Sequence[Sequence[float]]) -> list[float] | None:
    """The size of the bounds of all the vertices (flat ``x, y, z`` lists), or None when there are none."""
    low = [math.inf] * 3
    high = [-math.inf] * 3
    seen = False
    for vertices in vertex_lists:
        for i in range(0, len(vertices) - 2, 3):
            seen = True
            for axis in range(3):
                value = vertices[i + axis]
                low[axis] = min(low[axis], value)
                high[axis] = max(high[axis], value)
    if not seen:
        return None
    return [high[axis] - low[axis] for axis in range(3)]


def volume_summary(
    parts: Sequence[Mapping[str, Any]], total_cm3: float | None, missing_part: str | None
) -> dict[str, Any]:
    """The volume texts of each built part and the total, or which part's volume is missing.

    ``total_cm3`` and ``missing_part`` are the worker's ``volume_cm3_total`` and ``volume_missing_part``.
    """
    items: list[dict[str, Any]] = []
    missing: list[str] = []
    for part in parts:
        volume = part.get("volume_cm3")
        if volume is None:
            missing.append(str(part["name"]))
            items.append({"name": part["name"], "text": part.get("volume_problem") or VOLUME_PROBLEM})
        else:
            items.append({"name": part["name"], "text": format_volume(float(volume))})
    if missing_part is not None and missing_part not in missing:
        missing.append(missing_part)
    if total_cm3 is not None:
        total_text: str | None = format_volume(total_cm3)
    elif missing:
        total_text = "The total volume is not shown: " + ", ".join(f'"{name}"' for name in missing) + (
            " has no measurable volume." if len(missing) == 1 else " have no measurable volume."
        )
    else:
        total_text = None
    return {"parts": items, "total": total_text, "totalCm3": total_cm3}


# --- The worker's document -------------------------------------------------------------------------------------------


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _check_mesh(item: Any, where: str) -> None:
    if not isinstance(item, dict) or not isinstance(item.get("name"), str):
        raise BuildDocumentError(f"{where} is not an object with a name")
    vertices, triangles = item.get("vertices"), item.get("triangles")
    if not isinstance(vertices, list) or not isinstance(triangles, list):
        raise BuildDocumentError(f"{where} has no vertex and triangle lists")
    if len(vertices) % 3 or len(triangles) % 3:
        raise BuildDocumentError(f"{where} lists are not in threes")
    if not all(_is_number(v) for v in vertices):
        raise BuildDocumentError(f"{where} has a vertex that is not a number")
    count = len(vertices) // 3
    for index in triangles:
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < count:
            raise BuildDocumentError(f"{where} has a triangle index out of range")


def parse_worker_output(stdout: bytes) -> dict[str, Any]:
    """Check that ``stdout`` holds exactly one valid ``workshop-build-1`` document and return it."""
    try:
        document = parse_strict_json(stdout.strip())
    except (StrictJSONError, ValueError, UnicodeDecodeError, RecursionError) as error:
        raise BuildDocumentError("the output is not one JSON document") from error
    if not isinstance(document, dict) or document.get("format") != BUILD_FORMAT:
        raise BuildDocumentError("the document has the wrong format")
    parts, components = document.get("parts"), document.get("components")
    not_built, problems = document.get("not_built"), document.get("problems")
    if not (
        isinstance(parts, list)
        and isinstance(components, list)
        and isinstance(not_built, list)
        and isinstance(problems, list)
    ):
        raise BuildDocumentError("the document lacks a list")
    for i, part in enumerate(parts):
        _check_mesh(part, f"part {i}")
        size = part.get("size")
        if size is not None and not (isinstance(size, list) and len(size) == 3 and all(_is_number(v) for v in size)):
            raise BuildDocumentError(f"part {i} has a bad size")
        volume = part.get("volume_cm3")
        if volume is not None and not _is_number(volume):
            raise BuildDocumentError(f"part {i} has a bad volume")
    for i, component in enumerate(components):
        _check_mesh(component, f"component {i}")
    for item in not_built:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not isinstance(item.get("text"), str):
            raise BuildDocumentError("a part that was not built has no name or text")
    if not all(isinstance(text, str) for text in problems):
        raise BuildDocumentError("a problem is not text")
    if "volume_cm3_total" not in document or "volume_missing_part" not in document:
        raise BuildDocumentError("the document lacks its total volume")
    total, missing = document["volume_cm3_total"], document["volume_missing_part"]
    if total is not None and not _is_number(total):
        raise BuildDocumentError("the total volume is not a number")
    if missing is not None and not isinstance(missing, str):
        raise BuildDocumentError("the part without a volume has no name")
    if total is not None and missing is not None:
        raise BuildDocumentError("the document has a total volume and a part without one")
    return document


def triangle_count(document: Mapping[str, Any]) -> int:
    """The triangles of all parts and components, counted from their lists."""
    return sum(len(item["triangles"]) // 3 for key in ("parts", "components") for item in document[key])


def build_payload(document: Mapping[str, Any], part_names: Sequence[str] | None = None) -> dict[str, Any]:
    """The payload for the page from a checked worker document.

    ``part_names`` is the design's part order, used for the colour of each part (a part that was not built keeps its
    position, so the colours of the others do not move). Without it, the built parts use their own order.
    """
    position = {name: i for i, name in enumerate(part_names)} if part_names else {}
    parts: list[dict[str, Any]] = []
    for i, part in enumerate(document["parts"]):
        index = position.get(part["name"], i)
        size = part.get("size")
        if size is None:
            size = overall_size([part["vertices"]])
        parts.append(
            {
                "name": part["name"],
                "colour": PART_COLOURS[index % len(PART_COLOURS)],
                "vertices": part["vertices"],
                "triangles": part["triangles"],
                "size": size,
                "sizeText": format_size(size) if size is not None else None,
            }
        )
    components = [
        {
            "name": item["name"],
            "colour": COMPONENT_COLOUR,
            "opacity": COMPONENT_OPACITY,
            "vertices": item["vertices"],
            "triangles": item["triangles"],
        }
        for item in document["components"]
    ]
    overall = overall_size([p["vertices"] for p in parts])
    return {
        "parts": parts,
        "components": components,
        "notBuilt": [{"name": item["name"], "text": item["text"]} for item in document["not_built"]],
        "problems": list(document["problems"]),
        "size": {
            "overall": overall,
            "text": format_size(overall) if overall is not None else None,
            "parts": [{"name": p["name"], "text": p["sizeText"]} for p in parts] if len(parts) > 1 else [],
        },
        "volume": volume_summary(document["parts"], document["volume_cm3_total"], document["volume_missing_part"]),
        "triangles": triangle_count(document),
    }


# --- The manager -----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class BuildStatus:
    """Where one build is: ``state`` is one of the ``STATE_*`` names; ``payload`` is set when ready."""

    state: str
    payload: dict[str, Any] | None = None
    message: str | None = None


def build_view(status: BuildStatus, sha: str | None) -> dict[str, Any]:
    """The ``build`` part of an Object_View for a build that was asked for (a Pack's Version or an Example_Pack).

    ``state`` is ``building`` while it is queued or running, ``ready`` with the size and volumes, or ``cannot_show``
    with a Plain_Message.
    """
    empty: dict[str, Any] = {
        "sha256": sha,
        "state": "cannot_show",
        "message": None,
        "size": None,
        "partSizes": [],
        "volumes": [],
        "totalVolume": None,
        "totalVolumeCm3": None,
        "notBuilt": [],
    }
    if status.state in (STATE_QUEUED, STATE_RUNNING):
        return {**empty, "state": "building"}
    if status.state == STATE_READY and status.payload is not None:
        payload = status.payload
        return {
            **empty,
            "state": "ready",
            "size": payload["size"]["text"],
            "partSizes": payload["size"]["parts"],
            "volumes": payload["volume"]["parts"],
            "totalVolume": payload["volume"]["total"],
            "totalVolumeCm3": payload["volume"]["totalCm3"],
            "notBuilt": payload["notBuilt"],
            "problems": payload["problems"],
        }
    if status.state in (STATE_FAILED, STATE_TOO_LARGE):
        return {**empty, "message": status.message or FAILED_TEXT}
    return {**empty, "state": "building"}


def meshes_body(sha: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    """The answer of a ``.../meshes/<sha256>`` route for a ready build."""
    return {
        "sha256": sha,
        "parts": [{k: p[k] for k in ("name", "colour", "vertices", "triangles")} for p in payload["parts"]],
        "components": [
            {k: c[k] for k in ("name", "colour", "opacity", "vertices", "triangles")} for c in payload["components"]
        ],
    }


@dataclass
class _Request:
    sha: str
    path: Path
    part_names: tuple[str, ...] | None


@dataclass
class _Entry:
    status: BuildStatus
    weight: int = 0


@dataclass
class _State:
    queue: deque[_Request] = field(default_factory=deque)
    running: str | None = None
    cache: OrderedDict[str, _Entry] = field(default_factory=OrderedDict)
    failed: OrderedDict[str, str] = field(default_factory=OrderedDict)


class BuildManager:
    """Builds designs one at a time, keyed by the SHA-256 of their bytes, and caches the results."""

    def __init__(
        self,
        worker_script: str | Path | None = None,
        *,
        python: str | None = None,
        timeout: float = CHILD_TIMEOUT_SECONDS,
        max_entries: int = MAX_CACHE_ENTRIES,
        max_bytes: int = MAX_CACHE_BYTES,
        max_triangles: int = MAX_TRIANGLES,
        runner: Runner = run_captured,
        on_change: Callable[[str], None] | None = None,
    ) -> None:
        self._script = Path(worker_script) if worker_script else Path(__file__).with_name("workshop_build_worker.py")
        self._python = python or sys.executable
        self._timeout = timeout
        self._max_entries = max_entries
        self._max_bytes = max_bytes
        self._max_triangles = max_triangles
        self._runner = runner
        self._on_change = on_change
        self._cond = threading.Condition()
        self._state = _State()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen[Any] | None = None
        self._closed = False

    # -- requests and answers --

    def request(
        self,
        sha: str,
        design_path: str | Path,
        *,
        priority: bool = False,
        part_names: Sequence[str] | None = None,
    ) -> BuildStatus:
        """Ask for a build. A hash that is cached, running or queued is not queued again.

        ``priority`` (the open Pack's current Version) puts the request first among the queued ones.
        """
        with self._cond:
            if sha in self._state.cache:
                self._state.cache.move_to_end(sha)
                return self._state.cache[sha].status
            if sha in self._state.failed:
                return BuildStatus(STATE_FAILED, None, self._state.failed[sha])
            if self._state.running == sha:
                return BuildStatus(STATE_RUNNING)
            for queued in self._state.queue:
                if queued.sha == sha:
                    if priority and self._state.queue[0] is not queued:
                        self._state.queue.remove(queued)
                        self._state.queue.appendleft(queued)
                    return BuildStatus(STATE_QUEUED)
            if self._closed:
                return BuildStatus(STATE_FAILED, None, FAILED_TEXT)
            item = _Request(sha, Path(design_path), tuple(part_names) if part_names else None)
            if priority:
                self._state.queue.appendleft(item)
            else:
                self._state.queue.append(item)
            self._start_thread()
            self._cond.notify_all()
            return BuildStatus(STATE_QUEUED)

    def status(self, sha: str) -> BuildStatus:
        """The state of ``sha``: ready (and then most recently used), queued, running, failed or unknown."""
        with self._cond:
            entry = self._state.cache.get(sha)
            if entry is not None:
                self._state.cache.move_to_end(sha)
                return entry.status
            if sha in self._state.failed:
                return BuildStatus(STATE_FAILED, None, self._state.failed[sha])
            if self._state.running == sha:
                return BuildStatus(STATE_RUNNING)
            if any(item.sha == sha for item in self._state.queue):
                return BuildStatus(STATE_QUEUED)
            return BuildStatus(STATE_UNKNOWN)

    def retry(self, sha: str) -> None:
        """Forget a failure, so the next request builds again."""
        with self._cond:
            self._state.failed.pop(sha, None)

    def wait(self, sha: str, timeout: float = 30.0) -> BuildStatus:
        """Wait until ``sha`` is neither queued nor running (for callers that need the answer, such as tests)."""
        with self._cond:
            self._cond.wait_for(
                lambda: self._state.running != sha and all(i.sha != sha for i in self._state.queue), timeout
            )
        return self.status(sha)

    def cached_hashes(self) -> list[str]:
        with self._cond:
            return list(self._state.cache)

    def cache_bytes(self) -> int:
        with self._cond:
            return sum(entry.weight for entry in self._state.cache.values())

    def shutdown(self) -> None:
        """Stop taking requests, drop the queue and kill a running worker."""
        with self._cond:
            self._closed = True
            self._state.queue.clear()
            proc = self._proc
            self._cond.notify_all()
        if proc is not None:
            try:
                proc.kill()
            except OSError:
                pass

    # -- the worker thread --

    def _start_thread(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, name="workshop-builds", daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        while True:
            with self._cond:
                while not self._state.queue and not self._closed:
                    if not self._cond.wait(timeout=5.0) and not self._state.queue:
                        self._thread = None
                        return
                if self._closed:
                    self._thread = None
                    return
                item = self._state.queue.popleft()
                self._state.running = item.sha
            try:
                status, weight = self._build(item)
            except Exception as error:  # noqa: BLE001 - the loop must survive anything
                get_logger().error("build failed unexpectedly: %s", error.__class__.__name__)
                status, weight = BuildStatus(STATE_FAILED, None, FAILED_TEXT), 0
            with self._cond:
                self._state.running = None
                self._proc = None
                if status.state == STATE_FAILED:
                    self._state.failed[item.sha] = status.message or FAILED_TEXT
                    while len(self._state.failed) > MAX_FAILURES_KEPT:
                        self._state.failed.popitem(last=False)
                else:
                    self._state.cache[item.sha] = _Entry(status, weight)
                    self._evict()
                self._cond.notify_all()
            if self._on_change is not None:
                try:
                    self._on_change(item.sha)
                except Exception as error:  # noqa: BLE001 - a failing handler must not stop the builds
                    get_logger().error("build change handler failed: %s", error.__class__.__name__)

    def _evict(self) -> None:
        cache = self._state.cache
        while len(cache) > 1 and (
            len(cache) > self._max_entries or sum(e.weight for e in cache.values()) > self._max_bytes
        ):
            cache.popitem(last=False)

    def _remember_proc(self, proc: subprocess.Popen[Any]) -> None:
        with self._cond:
            self._proc = proc

    def _build(self, item: _Request) -> tuple[BuildStatus, int]:
        log = get_logger()
        args = [self._python, str(self._script), "--design", str(item.path)]
        result = self._runner(args, timeout=self._timeout, on_start=self._remember_proc)
        if result.stderr:
            log.info("build worker stderr: %s", result.stderr[:STDERR_LOG_LIMIT].decode("utf-8", "replace"))
        if result.timed_out:
            log.error("build worker timed out")
            return BuildStatus(STATE_FAILED, None, "The 3D view took too long and was stopped. " + FAILED_TEXT), 0
        if result.returncode != 0:
            log.error("build worker failed: exit %s", result.returncode)
            return BuildStatus(STATE_FAILED, None, FAILED_TEXT), 0
        try:
            document = parse_worker_output(result.stdout)
        except BuildDocumentError as error:
            log.error("build worker output refused: %s", error)
            return BuildStatus(STATE_FAILED, None, FAILED_TEXT), 0
        if triangle_count(document) > self._max_triangles:
            return BuildStatus(STATE_TOO_LARGE, None, TOO_LARGE_TEXT), 0
        return BuildStatus(STATE_READY, build_payload(document, item.part_names), None), len(result.stdout)
