"""The Chat_Bridge: one Kiro chat process, its start, its states and its closing (Requirement 18).

The bridge owns at most one Chat_Process at a time. A Conversation is one Chat_Process and the one session that
``session/new`` made in it. This module holds the process handling (pipes, four threads, a job object on Windows or a
process group on POSIX), the start (``initialize``, ``session/new``, the saved-rules finder, Autopilot ``off``), the
lifecycle states with their Chat_Panel lines, and the closing steps.

A Turn is one message of the person and Kiro's reply to it. The bridge sends it with ``session/prompt``, appends the
reply's chunks in arrival order, decides every Permission_Request with the Workshop_Allow_List, cancels on Stop, and
ends the Turn exactly once. ``poll`` gives the page its events and snapshots. The bridge tells the AutoChecker when it
allows a Check_Command of a Pack and when that command ends (N3). No message text is written to disk or to the
Workshop_Log: only kinds, lengths and codes are logged (Requirement 18.12). Standard library only, apart from the
Workshop's own modules.
"""

from __future__ import annotations

import json
import math
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

import workshop_jsonrpc as rpc
import workshop_messages
from workshop_files import log_event
from workshop_kiro_cli import (
    LOGIN_COMMAND,
    Found,
    KiroCliResult,
    find_kiro_cli,
    install_command,
)
from workshop_paths import WorkshopPaths
from workshop_permissions import SUFFIX, PermissionDecision, decide
from workshop_saved_rules import SAVED_RULES_LINE, ReadText, find_saved_rules
from workshop_server import ApiRequest, ApiResponse

WORKSHOP_VERSION = "1.0.0"

#: What the Chat_Bridge passes to the found Kiro_CLI. Never ``--trust-all-tools`` or ``--trust-tools`` (Req 18.7).
CLI_ARGUMENTS = ("acp", "--agent-engine", "v3")

NEW_CHAT_LINE = "New chat: Kiro knows your tools and parts from their files, not from the earlier chat."

# --- Phases -------------------------------------------------------------------------------------------------------

IDLE = "idle"
NOT_FOUND = "not_found"
STARTING = "starting"
SIGNED_OUT = "signed_out"
READY = "ready"
IN_TURN = "in_turn"
CANCELLING = "cancelling"
RESECURING = "resecuring"
ENDING = "ending"
FAILED = "failed"
STOPPED = "stopped"

#: Chat_Available exactly in these phases.
AVAILABLE_PHASES = frozenset({READY, IN_TURN, CANCELLING})
#: Phases with a Chat_Process that works for the person.
LIVE_PHASES = frozenset({STARTING, READY, IN_TURN, CANCELLING, RESECURING})

# --- Failed reasons -----------------------------------------------------------------------------------------------

START_FAILED = "start_failed"
START_TIMEOUT = "start_timeout"
EXITED = "exited"
AUTOPILOT = "autopilot"
CANCEL_TIMEOUT = "cancel_timeout"
PROTOCOL = "protocol"

LINES: dict[str, str] = {
    NOT_FOUND: (
        "Kiro chat needs the Kiro CLI. Install it with this command, run `kiro-cli login` in a terminal, then "
        "restart the Workshop. Until then, the buttons copy your message for Kiro's chat."
    ),
    STARTING: "Starting Kiro chat…",
    SIGNED_OUT: (
        "Sign in to Kiro: run `kiro-cli login` in a terminal, then click Start chat again. Until then, the buttons "
        "copy your message for Kiro's chat."
    ),
    READY: "Kiro chat is ready. Every message spends Kiro credits.",
    IN_TURN: "Kiro is thinking…",
    CANCELLING: "Stopping…",
    RESECURING: (
        "Kiro chat is paused: Kiro's Autopilot was turned on, so the Workshop is turning it off again."
    ),
    ENDING: "Closing Kiro chat…",
    STOPPED: "Kiro chat is closed.",
    IDLE: "Kiro chat has not started.",
}
STARTING_SLOW_SUFFIX = " This can take up to 2 minutes."
FAILED_LINES: dict[str, str] = {
    START_FAILED: (
        "Kiro chat could not start. Click Start chat again; if it keeps failing, update the Kiro CLI. The buttons "
        "copy meanwhile."
    ),
    START_TIMEOUT: (
        "Kiro chat did not start within 2 minutes. Check your internet connection, then click Start chat again. "
        "The buttons copy meanwhile."
    ),
    EXITED: (
        "Kiro chat stopped unexpectedly. Click Start chat again; your tools and parts are safe. The buttons copy "
        "meanwhile."
    ),
    AUTOPILOT: (
        "Kiro chat is off: the Workshop could not turn Kiro's Autopilot off. Click Start chat again, or use the "
        "copy buttons."
    ),
    CANCEL_TIMEOUT: (
        "Kiro did not stop within 30 seconds, so the Workshop closed this chat. Click Start chat again."
    ),
    PROTOCOL: (
        "Kiro chat could not start: the Kiro CLI answered in a way the Workshop does not understand. Update the "
        "Kiro CLI, then click Start chat again."
    ),
}

OFFERS: dict[str, tuple[str, ...]] = {
    NOT_FOUND: ("copy_command",),
    SIGNED_OUT: ("start_again", "copy_command"),
    READY: ("send", "new_chat"),
    IN_TURN: ("stop",),
    FAILED: ("start_again",),
}
SPINNER_PHASES = frozenset({STARTING, IN_TURN, CANCELLING})

# --- Limits -------------------------------------------------------------------------------------------------------

MAX_EVENTS = 5000
MAX_EVENT_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class Deadlines:
    """Every wait of the bridge, in seconds. Tests pass shorter ones."""

    start_s: float = 120.0
    slow_hint_s: float = 30.0
    cancel_s: float = 30.0
    flush_s: float = 1.0
    exit_wait_s: float = 10.0
    exit_wait_console_s: float = 3.0
    kill_grace_s: float = 2.0
    supervisor_s: float = 0.25
    poll_wait_s: float = 20.0
    poll_gather_s: float = 0.1


# --- The three buttons --------------------------------------------------------------------------------------------

#: Design it, Fix with Kiro and Send (Requirement 18.8).
BUTTON_KINDS = ("design", "fix", "send")
MODE_SEND = "send"
MODE_BUSY = "busy"
MODE_COPY = "copy"


@dataclass(frozen=True)
class ChatState:
    """What the Chat_Panel needs to show: one phase, its line, what is offered and what the buttons do."""

    phase: str
    reason: str
    available: bool
    line: str
    spinner: bool
    offer: tuple[str, ...]
    fix: str
    buttons: Mapping[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """The state as the poll answer carries it."""
        fix: dict[str, str] | None = None
        if self.phase == NOT_FOUND:
            fix = {"kind": "install", "command": self.fix}
        elif self.phase == SIGNED_OUT:
            fix = {"kind": "login", "command": self.fix}
        new_chat: str | None = None
        if "new_chat" in self.offer:
            new_chat = "New chat"
        elif "start_again" in self.offer:
            new_chat = "Start chat again"
        return {
            "phase": self.phase,
            "reason": self.reason or None,
            "available": self.available,
            "line": self.line,
            "spinner": self.spinner,
            "offer": {"send": "send" in self.offer, "stop": "stop" in self.offer, "newChat": new_chat},
            "fix": fix,
            "buttons": dict(self.buttons),
        }


def button_modes(state: ChatState) -> dict[str, str]:
    """Each of the three buttons gets one mode: ``send`` (sends it to Kiro), ``busy`` (Kiro is answering: press Stop
    first) or ``copy`` (copies it for Kiro's chat)."""
    if state.available and state.phase == READY:
        mode = MODE_SEND
    elif state.available:
        mode = MODE_BUSY
    else:
        mode = MODE_COPY
    return {kind: mode for kind in BUTTON_KINDS}


# --- The message texts --------------------------------------------------------------------------------------------

MAX_MESSAGE_CHARS = workshop_messages.MAX_MESSAGE
KIND_MESSAGE = "message"
KIND_DESIGN_TOOL = "design_tool"
KIND_DESIGN_PART = "design_part"
KIND_FIX = "fix"
#: The kinds of ``send`` that name a Pack: the Workshop builds their text with ``workshop_messages``.
PACK_KINDS = (KIND_DESIGN_TOOL, KIND_DESIGN_PART, KIND_FIX)
SEND_KINDS = (KIND_MESSAGE, *PACK_KINDS)


@dataclass(frozen=True)
class Refusal:
    """A message the Workshop does not send. ``code`` is the API's stable id, ``line`` the plain words."""

    code: str
    line: str
    status: int = 409


#: ``prepare(kind, pack, printer, material)`` builds the text of a Pack kind with ``workshop_messages``; it needs the
#: Workshop's settings, shelf and Pack files, so the app supplies it.
Prepare = Callable[[str, str | None, str | None, str | None], "workshop_messages.Message | workshop_messages.TooLong | Refusal"]

NO_TURN_SEND_LINE = "Kiro is still answering: press Stop to send something else"
MSG_BAD_KIND = "That kind of message is not known. Reload the page."
MSG_NO_PREPARE = "This message cannot be prepared here. Reload the page."


def _typed_text(text: object) -> workshop_messages.Message | Refusal:
    """The text of a typed ``message``, trimmed: 1 to 2,000 characters."""
    if not isinstance(text, str):
        return Refusal("empty_message", workshop_messages.Empty().message, 400)
    typed = workshop_messages.typed_message(text)
    if isinstance(typed, workshop_messages.Empty):
        return Refusal("empty_message", typed.message, 400)
    if isinstance(typed, workshop_messages.TooLong):
        return Refusal("message_too_long", typed.message, 400)
    return typed


# --- Turns --------------------------------------------------------------------------------------------------------

TURN_RUNNING = "running"
TURN_CANCELLING = "cancelling"
TURN_ENDED = "ended"

COMPLETE = "complete"
STOPPED_TURN = "stopped"
CUT_SHORT = "cut_short"
FAILED_TURN = "failed"
LOST = "lost"
STREAMING = "streaming"

STOPPED_NOTE = "Stopped"
CUT_SHORT_NOTE = "Kiro's reply was cut short. You can ask Kiro to go on."
FAILED_NOTE = "Kiro could not answer this message. Try again, or click New chat."
LOST_NOTE = "Kiro chat stopped before the reply was complete. Click Start chat again; your tools and parts are safe."
UNREADABLE_ACTION_LINE = "Kiro asked for something the Workshop could not read. The Workshop refused it." + SUFFIX

NOT_REPORTED = "credits not reported"
#: Tool call states that end a Check_Command that the bridge allowed.
TOOL_ENDED = frozenset({"completed", "failed"})


def turn_credit(meta: object) -> tuple[str, float] | None:
    """(turnId, credits used) of one ``_meta.kiro`` object of a ``turn_completion``, or None when it reports none."""
    if not isinstance(meta, dict) or meta.get("kind") != "turn_completion":
        return None
    turn_id = meta.get("turnId")
    summaries = meta.get("promptTurnSummaries")
    if not isinstance(turn_id, str) or not isinstance(summaries, list):
        return None
    amounts: list[float] = []
    for entry in summaries:
        if not isinstance(entry, dict) or entry.get("unit") != "credit":
            continue
        usage = entry.get("usage")
        if isinstance(usage, bool) or not isinstance(usage, (int, float)):
            continue
        if math.isfinite(usage) and usage >= 0:
            amounts.append(float(usage))
    if not amounts:
        return None
    return turn_id, math.fsum(amounts)


def format_credits(by_turn: Mapping[str, float]) -> str:
    """The Credits_Line: two decimals, "less than 0.01 credits", or "credits not reported"."""
    if not by_turn:
        return NOT_REPORTED
    total = math.fsum(by_turn.values())
    if 0 < total < 0.005:
        return "less than 0.01 credits"
    return f"{total:.2f} credits"


def credits_line(payloads: Sequence[object]) -> str:
    """The Credits_Line of a list of ``_meta.kiro`` objects: each ``turnId`` counts once, with its latest value."""
    by_turn: dict[str, float] = {}
    for meta in payloads:
        credit = turn_credit(meta)
        if credit is not None:
            by_turn[credit[0]] = credit[1]
    return format_credits(by_turn)


@dataclass
class Turn:
    """One Turn: the person's message, the empty reply, the prompt's id and how it ended (exactly once)."""

    id: int
    person_message: int
    reply_message: int
    prompt_id: int | None = None
    state: str = TURN_RUNNING
    final: str | None = None
    stop_reason: str | None = None
    cancel_sent_at: float | None = None
    last_message_id: str | None = None
    chunks: int = 0
    credits: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class SendResult:
    """The answer to a send: the Turn and the person's message ids, or the refusal's code, plain line and HTTP status."""

    ok: bool
    turn: int = 0
    message: int = 0
    code: str = ""
    line: str = ""
    status: int = 409


# --- The process --------------------------------------------------------------------------------------------------


class PipeIn(Protocol):
    def write(self, data: bytes, /) -> Any: ...

    def flush(self) -> None: ...

    def close(self) -> None: ...


class PipeOut(Protocol):
    def readline(self, size: int = -1, /) -> bytes: ...


class ProcessHandle(Protocol):
    """What the bridge needs from a Chat_Process: three pipes, its state, and ending its whole tree."""

    stdin: PipeIn
    stdout: PipeOut
    stderr: PipeOut

    def poll(self) -> int | None: ...

    def wait(self, timeout: float | None = None) -> int | None:
        """The exit code, or None when the process is still running after ``timeout`` seconds."""
        ...

    def terminate_tree(self, grace: float = 2.0) -> None:
        """End the process and everything it started (Req 18.10). Safe to call when it already ended."""
        ...


#: ``start_process(argv, cwd) -> ProcessHandle``; may raise OSError.
StartProcess = Callable[[Sequence[str], str], ProcessHandle]

if sys.platform == "win32":
    import ctypes

    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_TERMINATE = 0x0001

    class _IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
        )]

    class _BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", ctypes.c_uint32),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", ctypes.c_uint32),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", ctypes.c_uint32),
            ("SchedulingClass", ctypes.c_uint32),
        ]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimits),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    _kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    _kernel32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    _kernel32.SetInformationJobObject.restype = ctypes.c_int
    _kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    _kernel32.OpenProcess.restype = ctypes.c_void_p
    _kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _kernel32.AssignProcessToJobObject.restype = ctypes.c_int
    _kernel32.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    _kernel32.TerminateJobObject.restype = ctypes.c_int
    _kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    _kernel32.CloseHandle.restype = ctypes.c_int


class _WindowsJob:
    """A job object with "kill on job close": the process tree ends when the handle closes (Req 18.10)."""

    def __init__(self, handle: int) -> None:
        self._handle: int | None = handle

    @classmethod
    def create_for(cls, pid: int) -> _WindowsJob | None:
        if sys.platform != "win32":
            return None
        job = _kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        process = _kernel32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, 0, pid)
        ok = bool(
            process
            and _kernel32.SetInformationJobObject(
                job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS, ctypes.byref(limits), ctypes.sizeof(limits)
            )
            and _kernel32.AssignProcessToJobObject(job, process)
        )
        if process:
            _kernel32.CloseHandle(process)
        if not ok:
            _kernel32.CloseHandle(job)
            return None
        return cls(int(job))

    def terminate_and_close(self) -> None:
        if sys.platform != "win32" or self._handle is None:
            return
        handle, self._handle = self._handle, None
        _kernel32.TerminateJobObject(handle, 1)
        _kernel32.CloseHandle(handle)


class PopenProcess:
    """A real Chat_Process: a ``subprocess.Popen`` with its tree under a job object or in its own process group."""

    def __init__(self, popen: subprocess.Popen[bytes], job: _WindowsJob | None) -> None:
        assert popen.stdin is not None and popen.stdout is not None and popen.stderr is not None
        self._popen = popen
        self._job = job
        self.stdin: PipeIn = popen.stdin
        self.stdout: PipeOut = popen.stdout
        self.stderr: PipeOut = popen.stderr
        self.pid = popen.pid

    def poll(self) -> int | None:
        return self._popen.poll()

    def wait(self, timeout: float | None = None) -> int | None:
        try:
            return self._popen.wait(timeout)
        except subprocess.TimeoutExpired:
            return None

    def terminate_tree(self, grace: float = 2.0) -> None:
        if sys.platform == "win32":
            if self._job is not None:
                self._job.terminate_and_close()
            else:
                self._kill_single()
        else:
            self._kill_group(grace)
        self.wait(2.0)

    def _kill_single(self) -> None:
        try:
            self._popen.kill()
        except OSError:
            pass

    def _kill_group(self, grace: float) -> None:
        if sys.platform == "win32":
            return
        try:
            os.killpg(self.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            return
        deadline = time.monotonic() + grace
        while time.monotonic() < deadline:
            try:
                os.killpg(self.pid, 0)
            except (ProcessLookupError, PermissionError):
                return
            time.sleep(0.05)
        try:
            os.killpg(self.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def default_start_process(
    argv: Sequence[str], cwd: str, env: Mapping[str, str] | None = None
) -> ProcessHandle:
    """Start the program with no shell and pipes for all three streams (Req 18.1).

    Windows: no console window, and the process goes into a job object right after the start. POSIX: its own
    session, so its whole group can be ended.
    """
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    popen = subprocess.Popen(
        list(argv),
        cwd=cwd,
        env=dict(env) if env is not None else None,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        shell=False,
        **kwargs,
    )
    job = _WindowsJob.create_for(popen.pid)
    if sys.platform == "win32" and job is None:
        log_event("chat_job_failed")
    return PopenProcess(popen, job)


# --- The Conversation ---------------------------------------------------------------------------------------------


@dataclass
class Message:
    """One line of the transcript: ``person``, ``kiro``, ``workshop`` or ``action``. Held in memory only."""

    id: int
    role: str
    text: str
    ok: bool | None = None
    status: str | None = None
    note: str | None = None
    credits: str | None = None


def message_wire(message: Message) -> dict[str, Any]:
    """One message as the poll answer carries it."""
    wire: dict[str, Any] = {"id": message.id, "role": message.role, "text": message.text}
    if message.role == "kiro":
        wire.update(status=message.status, note=message.note, credits=message.credits)
    elif message.role == "action":
        wire["allowed"] = bool(message.ok)
    return wire


@dataclass(frozen=True)
class Event:
    seq: int
    kind: str
    data: dict[str, Any]
    size: int


class Conversation:
    """One Conversation: its id, its messages and its event log (at most 5,000 events or 4 MB)."""

    def __init__(self) -> None:
        self.id = uuid.uuid4().hex
        self.messages: list[Message] = []
        self.events: deque[Event] = deque()
        self.next_seq = 1
        self.event_bytes = 0
        self.next_turn = 1
        self._next_message = 1

    def add_message(self, role: str, text: str, ok: bool | None = None) -> Message:
        message = Message(self._next_message, role, text, ok)
        self._next_message += 1
        self.messages.append(message)
        return message

    def message(self, message_id: int) -> Message | None:
        for item in reversed(self.messages):
            if item.id == message_id:
                return item
        return None

    def add_event(self, kind: str, data: dict[str, Any]) -> Event:
        size = len(json.dumps(data, ensure_ascii=True, separators=(",", ":")))
        event = Event(self.next_seq, kind, data, size)
        self.next_seq += 1
        self.events.append(event)
        self.event_bytes += size
        while len(self.events) > 1 and (len(self.events) > MAX_EVENTS or self.event_bytes > MAX_EVENT_BYTES):
            self.event_bytes -= self.events.popleft().size
        return event


class _Run:
    """One Chat_Process with its pending requests, its writer queue and its threads."""

    def __init__(self, proc: ProcessHandle, started: float, deadline: float) -> None:
        self.proc = proc
        self.pending = rpc.PendingTable()
        self.writer_queue: queue.Queue[bytes | None] = queue.Queue()
        self.session_id: str | None = None
        self.autopilot_asked = False
        self.autopilot_off = False
        self.pending_permissions: set[rpc.RpcId] = set()
        self.started = started
        self.deadline = deadline
        self.slow_hint_sent = False
        self.stop_event = threading.Event()
        self.close_lock = threading.Lock()
        self.ended = False
        self.threads: dict[str, threading.Thread] = {}


# --- Small helpers ------------------------------------------------------------------------------------------------

_LEVEL_RE = re.compile(r"\b(error|warn|warning|info|debug|trace)\b", re.IGNORECASE)


def current_system() -> str:
    """``windows``, ``macos`` or ``linux``."""
    if sys.platform == "win32":
        return "windows"
    return "macos" if sys.platform == "darwin" else "linux"


def is_auth_error(error: object) -> bool:
    """The observed sign-in error: code -32000 and a message that starts with "Authentication required"."""
    return (
        isinstance(error, dict)
        and error.get("code") == -32000
        and isinstance(error.get("message"), str)
        and error["message"].startswith("Authentication required")
    )


def find_autopilot(options: object) -> tuple[bool, str | None]:
    """(the option exists, its current value) in a ``configOptions`` list."""
    if isinstance(options, list):
        for option in options:
            if isinstance(option, dict) and option.get("id") == "autopilot":
                value = option.get("currentValue")
                return True, value if isinstance(value, str) else None
    return False, None


def _refusal_for(params: object) -> dict[str, Any]:
    """The answer to a Permission_Request that could not be read: its ``reject_once`` option, else cancelled."""
    options = params.get("options") if isinstance(params, dict) else None
    if isinstance(options, list):
        for option in options:
            if (
                isinstance(option, dict)
                and option.get("kind") == "reject_once"
                and isinstance(option.get("optionId"), str)
            ):
                return {"outcome": {"outcome": "selected", "optionId": option["optionId"]}}
    return {"outcome": {"outcome": "cancelled"}}


def _tool_call_id(params: object) -> str | None:
    """The tool call's id of a Permission_Request (bookkeeping for a Check_Command; never part of the decision)."""
    call = params.get("toolCall") if isinstance(params, dict) else None
    call_id = call.get("toolCallId") if isinstance(call, dict) else None
    return call_id if isinstance(call_id, str) and call_id else None


CANCELLED_ANSWER: dict[str, Any] = {"outcome": {"outcome": "cancelled"}}

DecideFn = Callable[[object, WorkshopPaths], PermissionDecision]
WireObserver = Callable[[str, dict[str, Any]], None]
#: ``(pack, tool call id)``: the AutoChecker's ``kiro_check_started`` and ``kiro_check_ended``.
CheckHook = Callable[[str, str], None]


# --- The bridge ---------------------------------------------------------------------------------------------------


class ChatBridge:
    """Owns at most one Chat_Process and the Conversation made in it.

    Public use: ``start()``, ``send(kind, ...)``, ``stop_turn()`` (the Stop button), ``new_chat()`` (also "Start chat
    again"), ``poll(conversation, after)``, ``stop()`` (the Workshop ends), ``state()``, ``transcript()`` and
    ``wait_for(predicate, timeout)``. Everything else is internal.
    """

    def __init__(
        self,
        paths: WorkshopPaths,
        *,
        start_process: StartProcess | None = None,
        find_cli: Callable[[], KiroCliResult] | None = None,
        environ: Mapping[str, str] | None = None,
        system: str | None = None,
        deadlines: Deadlines | None = None,
        clock: Callable[[], float] = time.monotonic,
        read_text: ReadText | None = None,
        decide_fn: DecideFn | None = None,
        wire_observer: WireObserver | None = None,
        workshop_version: str = WORKSHOP_VERSION,
        prepare: Prepare | None = None,
        on_check_started: CheckHook | None = None,
        on_check_ended: CheckHook | None = None,
    ) -> None:
        self._paths = paths
        self._start_process = start_process
        self._environ = os.environ if environ is None else environ
        self._system = system or current_system()
        self._find_cli = find_cli or (lambda: find_kiro_cli(self._environ, shutil.which, self._system))
        self._dl = deadlines or Deadlines()
        self._clock = clock
        self._read_text = read_text
        self._decide: DecideFn = decide_fn or decide
        self._observer = wire_observer
        self._version = workshop_version
        self._prepare = prepare
        self._on_check_started = on_check_started
        self._on_check_ended = on_check_ended
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._phase = IDLE
        self._reason = ""
        self._conv = Conversation()
        self._run: _Run | None = None
        self._stopping = False
        self._turn: Turn | None = None
        self._incoming = 0
        self._ignored: dict[str, int] = {}
        #: Check_Commands that the bridge allowed and that have not ended: tool call id -> Pack name.
        self._checks: dict[str, str] = {}
        self._check_serial = 0

    # -- Public ------------------------------------------------------------------------------------------------------

    @property
    def conversation(self) -> Conversation:
        return self._conv

    @property
    def incoming_count(self) -> int:
        """How many lines from the current Chat_Process the bridge has handled (a test aid)."""
        with self._lock:
            return self._incoming

    def ignored_counts(self) -> dict[str, int]:
        """Updates and notifications that were ignored, counted by kind."""
        with self._lock:
            return dict(self._ignored)

    def open_checks(self) -> dict[str, str]:
        """The allowed Check_Commands still running, tool call id -> Pack name (a test aid)."""
        with self._lock:
            return dict(self._checks)

    def start(self) -> None:
        """Begin the first Conversation. Does nothing unless the bridge has not started."""
        with self._lock:
            if self._phase != IDLE or self._stopping:
                return
        self._begin()

    def new_chat(self) -> bool:
        """New chat, or Start chat again: end the current Chat_Process and start a new Conversation.

        Refused (False) while starting, while a Turn runs, while resecuring, and once the Workshop is stopping.
        """
        with self._lock:
            if self._stopping or self._phase not in (READY, FAILED, SIGNED_OUT, NOT_FOUND):
                return False
            run = self._run
            self._set_state(ENDING)
        threading.Thread(target=self._restart, args=(run,), name="chat-restart", daemon=True).start()
        return True

    start_again = new_chat

    @property
    def current_turn(self) -> Turn | None:
        """The running Turn, or None (a test aid)."""
        with self._lock:
            return self._turn

    def _message_for(
        self, kind: str, pack: str | None, text: str | None, printer: str | None, material: str | None
    ) -> workshop_messages.Message | Refusal:
        """The text of one send, built with ``workshop_messages``: the typed text, or a Pack kind through ``prepare``."""
        if kind == KIND_MESSAGE:
            return _typed_text(text)
        if kind not in PACK_KINDS:
            return Refusal("bad_kind", MSG_BAD_KIND, 400)
        if self._prepare is None:
            return Refusal("bad_kind", MSG_NO_PREPARE, 400)
        made = self._prepare(kind, pack, printer, material)
        if isinstance(made, workshop_messages.TooLong):
            return Refusal("message_too_long", made.message, 409)
        return made

    def send(
        self,
        kind: str,
        pack: str | None = None,
        text: str | None = None,
        printer: str | None = None,
        material: str | None = None,
    ) -> SendResult:
        """Send a message to Kiro. Refused unless the state is Ready and no Turn runs; nothing is written then.

        ``kind`` is ``message`` (the typed ``text``), ``design_tool`` or ``fix`` (a ``pack``), or ``design_part`` (a
        ``pack`` with a ``printer`` and a ``material`` id).
        """
        made = self._message_for(kind, pack, text, printer, material)
        if isinstance(made, Refusal):
            return SendResult(False, code=made.code, line=made.line, status=made.status)
        body = made.text
        with self._lock:
            run = self._run
            if self._turn is not None or self._phase in (IN_TURN, CANCELLING):
                return SendResult(False, code="turn_running", line=NO_TURN_SEND_LINE)
            if self._phase != READY or run is None or run.session_id is None or self._stopping:
                return SendResult(False, code="chat_not_available", line=self._state_locked().line)
            conv = self._conv
            person = self._add_line("person", body)
            reply = conv.add_message("kiro", "", None)
            reply.status = STREAMING
            conv.add_event("message", message_wire(reply))
            turn = Turn(conv.next_turn, person.id, reply.id)
            conv.next_turn += 1
            self._turn = turn
            self._set_state(IN_TURN)
            turn.prompt_id = self._request(
                run,
                "session/prompt",
                {"sessionId": run.session_id, "prompt": [{"type": "text", "text": body}]},
            )
            log_event("chat_turn_start", turn=turn.id, kind=kind, length=len(body))
            return SendResult(True, turn=turn.id, message=person.id)

    def stop_turn(self) -> bool:
        """The Stop button: cancel the running Turn. False when no Turn runs."""
        with self._lock:
            run, turn = self._run, self._turn
            if run is None or turn is None or run.session_id is None or self._stopping:
                return False
            if turn.state == TURN_RUNNING:
                self._cancel_turn(run, turn)
                if self._phase == IN_TURN:
                    self._set_state(CANCELLING)
            return True

    def poll(
        self, conversation: str | None, after: int | None, wait_s: float | None = None, gather_s: float | None = None
    ) -> dict[str, Any]:
        """The chat poll answer.

        Answers at once when events after ``after`` exist, otherwise within ``wait_s`` (20 s), with ``gather_s``
        (100 ms) more after the first new event. A missing, foreign or too old cursor gets a snapshot.
        """
        wait = self._dl.poll_wait_s if wait_s is None else wait_s
        gather = self._dl.poll_gather_s if gather_s is None else gather_s
        end = time.monotonic() + wait
        gathered_until: float | None = None
        first = True
        with self._cond:
            while True:
                conv = self._conv
                valid = isinstance(after, int) and not isinstance(after, bool) and 0 <= after < conv.next_seq
                if conversation != conv.id or not valid or (conv.events and conv.events[0].seq > (after or 0) + 1):
                    return self._poll_answer(conv, None)
                assert after is not None
                now = time.monotonic()
                if conv.next_seq - 1 > after:
                    if first or self._phase == STOPPED:
                        return self._poll_answer(conv, after)
                    if gathered_until is None:
                        gathered_until = now + gather
                    if now >= gathered_until:
                        return self._poll_answer(conv, after)
                    self._cond.wait(min(gathered_until - now, 0.05))
                else:
                    if now >= end:
                        return self._poll_answer(conv, after)
                    self._cond.wait(min(end - now, 0.05))
                first = False

    def _poll_answer(self, conv: Conversation, after: int | None) -> dict[str, Any]:
        answer: dict[str, Any] = {
            "conversation": conv.id,
            "next": conv.next_seq,
            "state": self._state_locked().as_dict(),
            "snapshot": None,
            "events": [],
        }
        if after is None:
            answer["snapshot"] = {"messages": [message_wire(m) for m in conv.messages]}
        else:
            answer["events"] = [_wire_event(e) for e in conv.events if e.seq > after]
        return answer

    def stop(self, console_close: bool = False) -> None:
        """Close chat for good (the Workshop stops): Requirement 18.10. Safe to call twice."""
        with self._lock:
            if self._phase == STOPPED:
                return
            self._stopping = True
            run = self._run
            if self._phase != ENDING:
                self._set_state(ENDING)
            if run is not None:
                # A running Turn gets its cancel and every pending request is answered; it ends as lost.
                self._answer_pending_cancelled(run)
                turn = self._turn
                if turn is not None and run.session_id is not None:
                    self._cancel_turn(run, turn)
            self._lose_turn()
            self._end_checks()
        if run is not None:
            self._end_run(run, console_close)
        with self._lock:
            self._run = None
            self._set_state(STOPPED)

    def state(self) -> ChatState:
        with self._lock:
            return self._state_locked()

    def transcript(self) -> list[Message]:
        with self._lock:
            return [replace(m) for m in self._conv.messages]

    def wait_for(self, predicate: Callable[[ChatState], bool], timeout: float) -> bool:
        """Wait until ``predicate(state)`` holds; False after ``timeout`` seconds."""
        end = time.monotonic() + timeout
        with self._cond:
            while True:
                if predicate(self._state_locked()):
                    return True
                remaining = end - time.monotonic()
                if remaining <= 0:
                    return False
                self._cond.wait(min(remaining, 0.05))

    # -- State -------------------------------------------------------------------------------------------------------

    def _state_locked(self) -> ChatState:
        phase, reason = self._phase, self._reason
        if phase == FAILED:
            line = FAILED_LINES.get(reason, FAILED_LINES[START_FAILED])
        else:
            line = LINES[phase]
        if phase == STARTING and self._run is not None and self._clock() - self._run.started >= self._dl.slow_hint_s:
            line += STARTING_SLOW_SUFFIX
        fix = ""
        if phase == NOT_FOUND:
            fix = install_command(self._system)
        elif phase == SIGNED_OUT:
            fix = LOGIN_COMMAND
        state = ChatState(
            phase=phase,
            reason=reason,
            available=phase in AVAILABLE_PHASES,
            line=line,
            spinner=phase in SPINNER_PHASES or phase == RESECURING,
            offer=OFFERS.get(phase, ()),
            fix=fix,
        )
        return replace(state, buttons=button_modes(state))

    def _set_state(self, phase: str, reason: str = "") -> None:
        with self._lock:
            previous = self._phase
            if previous == phase and self._reason == reason:
                return
            self._phase, self._reason = phase, reason
            self._conv.add_event("state", self._state_locked().as_dict())
            log_event("chat_state", phase=phase, reason=reason or "none", previous=previous)
            self._cond.notify_all()

    def _add_line(self, role: str, text: str, ok: bool | None = None) -> Message:
        with self._lock:
            message = self._conv.add_message(role, text, ok)
            if role == "action":
                self._conv.add_event("action", {"message": message.id, "allowed": bool(ok), "text": text})
            else:
                self._conv.add_event("message", message_wire(message))
            self._cond.notify_all()
            return message

    def _count_ignored(self, kind: str) -> None:
        with self._lock:
            first = kind not in self._ignored
            self._ignored[kind] = self._ignored.get(kind, 0) + 1
        if first:
            log_event("chat_ignored", kind=_safe_kind(kind))

    def _is_current(self, run: _Run) -> bool:
        return run is self._run

    # -- Allowed Check_Commands (N3) ---------------------------------------------------------------------------------

    def _check_started(self, params: object, pack: str, request_id: rpc.RpcId) -> None:
        """Remember an allowed Check_Command and tell the AutoChecker, so it starts no check of that Pack meanwhile."""
        call_id = _tool_call_id(params)
        if call_id is None:
            self._check_serial += 1
            call_id = f"permission-{request_id}-{self._check_serial}"
        with self._lock:
            self._checks[call_id] = pack
        self._tell(self._on_check_started, pack, call_id)

    def _end_checks(self, call_id: str | None = None) -> None:
        """End one allowed Check_Command (its tool call ended), or every one (the Turn ended or the chat closed)."""
        with self._lock:
            if call_id is None:
                ended = list(self._checks.items())
                self._checks.clear()
            else:
                pack = self._checks.pop(call_id, None)
                ended = [] if pack is None else [(call_id, pack)]
        for ended_id, pack in ended:
            self._tell(self._on_check_ended, pack, ended_id)

    @staticmethod
    def _tell(hook: CheckHook | None, pack: str, call_id: str) -> None:
        if hook is None:
            return
        try:
            hook(pack, call_id)
        except Exception as problem:  # noqa: BLE001 - the AutoChecker never changes what the bridge does
            log_event("chat_check_hook_error", error=type(problem).__name__)

    # -- Start -------------------------------------------------------------------------------------------------------

    def _begin(self) -> None:
        """A new Conversation: find the Kiro_CLI, start the Chat_Process, send ``initialize``."""
        with self._lock:
            if self._stopping:
                return
            self._end_checks()
            self._conv = Conversation()
            self._turn = None
            self._incoming = 0  # counts the lines of this Conversation's Chat_Process
            self._conv.add_event("conversation", {"id": self._conv.id})
            self._add_line("workshop", NEW_CHAT_LINE)
            self._run = None
            result = self._find_cli()
            if not isinstance(result, Found):
                self._set_state(NOT_FOUND)
                return
            self._set_state(STARTING)
            start = self._start_process or default_start_process
            try:
                proc = start([result.path, *CLI_ARGUMENTS], str(self._paths.root))
            except Exception as problem:  # noqa: BLE001 - any start failure is one plain failure
                log_event("chat_start_error", error=type(problem).__name__)
                self._set_state(FAILED, START_FAILED)
                return
            now = self._clock()
            run = _Run(proc, now, now + self._dl.start_s)
            self._run = run
            for name, target in (
                ("reader", self._read_loop),
                ("stderr", self._stderr_loop),
                ("writer", self._write_loop),
                ("supervisor", self._supervise),
            ):
                thread = threading.Thread(target=target, args=(run,), name=f"chat-{name}", daemon=True)
                run.threads[name] = thread
                thread.start()
            log_event("chat_started", source=result.source)
            self._request(
                run,
                "initialize",
                {
                    "protocolVersion": 1,
                    "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
                    "clientInfo": {"name": rpc.CLIENT_NAME, "version": self._version},
                },
            )

    def _restart(self, run: _Run | None) -> None:
        if run is not None:
            self._end_run(run, False)
        with self._lock:
            if self._stopping:
                return
        self._begin()

    # -- Sending -----------------------------------------------------------------------------------------------------

    def _observe(self, direction: str, message: dict[str, Any]) -> None:
        observer = self._observer
        if observer is not None:
            try:
                observer(direction, message)
            except Exception:  # noqa: BLE001, S110 - an observer never changes what the bridge does
                pass

    def _send(self, run: _Run, message: dict[str, Any]) -> bool:
        try:
            data = rpc.encode_message(message)
        except (TypeError, ValueError):
            log_event("chat_encode_failed")
            return False
        self._observe("out", message)
        run.writer_queue.put(data)
        return True

    def _request(self, run: _Run, method: str, params: Any = None) -> int:
        """Allocate the id, register the pending entry, then queue the line."""
        rid = run.pending.register(method)
        self._send(run, rpc.request_message(rid, method, params))
        return rid

    def _answer(self, run: _Run, request_id: rpc.RpcId, result: Any) -> None:
        self._send(run, rpc.result_message(request_id, result))

    def _answer_error(self, run: _Run, request_id: rpc.RpcId, code: int, text: str) -> None:
        self._send(run, rpc.error_message(request_id, code, text))

    # -- Threads -----------------------------------------------------------------------------------------------------

    def _write_loop(self, run: _Run) -> None:
        while True:
            item = run.writer_queue.get()
            if item is None:
                return
            try:
                run.proc.stdin.write(item)
                run.proc.stdin.flush()
            except (OSError, ValueError):
                self._process_lost(run, "write")
                return

    def _stderr_loop(self, run: _Run) -> None:
        """Drain the error stream; only each line's level tag and length are logged."""
        while True:
            try:
                line = run.proc.stderr.readline(65536)
            except (OSError, ValueError):
                return
            if not line:
                return
            text = line[:120].decode("utf-8", errors="replace")
            match = _LEVEL_RE.search(text)
            log_event("chat_stderr", level=match.group(1).lower() if match else "none", length=len(line))

    def _read_loop(self, run: _Run) -> None:
        limit = rpc.MAX_LINE_BYTES
        while True:
            try:
                raw = run.proc.stdout.readline(limit + 1)
            except (OSError, ValueError):
                break
            if not raw:
                break
            if len(raw) > limit and not raw.endswith(b"\n"):
                self._skip_long_line(run)
                log_event("chat_unreadable", reason=rpc.LINE_TOO_LONG)
                with self._lock:
                    self._incoming += 1
                    self._cond.notify_all()
                continue
            decoded = rpc.decode_line(raw)
            if decoded is None:
                continue
            deferred: Callable[[], None] | None = None
            with self._lock:
                try:
                    deferred = self._handle_incoming(run, decoded)
                except Exception as problem:  # noqa: BLE001 - a bad message never stops the reader
                    log_event("chat_handler_error", error=type(problem).__name__)
                if deferred is None:
                    self._incoming += 1
                    self._cond.notify_all()
            if deferred is not None:
                # Work that must not hold the lock (a decision that may wait); the request stays pending meanwhile.
                try:
                    deferred()
                except Exception as problem:  # noqa: BLE001
                    log_event("chat_handler_error", error=type(problem).__name__)
                with self._lock:
                    self._incoming += 1
                    self._cond.notify_all()
        self._process_lost(run, "eof")

    def _skip_long_line(self, run: _Run) -> None:
        while True:
            try:
                more = run.proc.stdout.readline(rpc.MAX_LINE_BYTES + 1)
            except (OSError, ValueError):
                return
            if not more or more.endswith(b"\n"):
                return

    def _supervise(self, run: _Run) -> None:
        while not run.stop_event.wait(self._dl.supervisor_s):
            with self._lock:
                if not self._is_current(run):
                    continue
                now = self._clock()
                if self._phase in LIVE_PHASES and run.proc.poll() is not None:
                    self._process_lost(run, "poll")
                    continue
                if self._phase == STARTING and not run.slow_hint_sent and now - run.started >= self._dl.slow_hint_s:
                    run.slow_hint_sent = True
                    self._conv.add_event("state", self._state_locked().as_dict())
                    self._cond.notify_all()
                turn = self._turn
                if (
                    turn is not None
                    and turn.state == TURN_CANCELLING
                    and turn.cancel_sent_at is not None
                    and now - turn.cancel_sent_at >= self._dl.cancel_s
                    and self._phase in LIVE_PHASES
                ):
                    self._fail(run, CANCEL_TIMEOUT)  # the Turn ends as lost, then the process is stopped
                    continue
                if self._phase in (STARTING, RESECURING) and now >= run.deadline:
                    reason = START_TIMEOUT if not run.autopilot_asked else AUTOPILOT
                    self._fail(run, reason)

    # -- Incoming messages -------------------------------------------------------------------------------------------

    def _handle_incoming(self, run: _Run, item: rpc.Classified) -> Callable[[], None] | None:
        """Handle one line under the lock. A returned callable is the part to run outside the lock."""
        if isinstance(item, rpc.Unreadable):
            self._on_unreadable(run, item)
        elif isinstance(item, rpc.Response):
            self._observe("in", item.message)
            entry = run.pending.resolve(item.id)
            if entry is None:
                log_event("chat_unknown_response")
            elif self._is_current(run):
                self._on_response(run, entry.method, item)
        elif isinstance(item, rpc.Request):
            self._observe("in", item.message)
            return self._on_request(run, item)
        else:
            self._observe("in", item.message)
            self._on_notification(run, item)
        return None

    def _on_unreadable(self, run: _Run, item: rpc.Unreadable) -> None:
        log_event("chat_unreadable", reason=item.reason)
        if item.lenient_method is None or item.lenient_id is None:
            return
        if item.lenient_method == "session/request_permission":
            params = item.lenient_message.get("params") if item.lenient_message else None
            self._answer(run, item.lenient_id, _refusal_for(params))
        else:
            self._answer_error(run, item.lenient_id, -32600, "Invalid Request")

    def _on_request(self, run: _Run, request: rpc.Request) -> Callable[[], None] | None:
        if request.method == "session/request_permission":
            return self._on_permission(run, request)
        log_event("chat_unknown_request")
        self._answer_error(run, request.id, -32601, "Method not found")
        return None

    def _on_permission(self, run: _Run, request: rpc.Request) -> Callable[[], None] | None:
        """Decide a Permission_Request as it arrives and answer it exactly once (Req 18.4, 18.5, 18.6)."""
        turn = self._turn
        cancelling = self._phase == CANCELLING or (turn is not None and turn.state == TURN_CANCELLING)
        if self._phase in (ENDING, STOPPED) or cancelling or not self._is_current(run):
            self._answer(run, request.id, CANCELLED_ANSWER)
            return None
        run.pending_permissions.add(request.id)
        params = request.params

        def decide_and_answer() -> None:
            decision: PermissionDecision | None = None
            try:
                decision = self._decide(params, self._paths)
            except Exception as problem:  # noqa: BLE001 - an unreadable request is refused, never left unanswered
                log_event("chat_permission_error", error=type(problem).__name__)
            with self._lock:
                if request.id not in run.pending_permissions:
                    log_event("chat_permission_dropped")  # Stop already answered it `cancelled`
                    return
                run.pending_permissions.discard(request.id)
                if decision is None:
                    self._answer(run, request.id, _refusal_for(params))
                    self._add_line("action", UNREADABLE_ACTION_LINE, False)
                    return
                self._answer(run, request.id, decision.answer)
                log_event(
                    "chat_permission",
                    capability=decision.capability,
                    allowed=decision.allowed,
                    reason=decision.reason,
                )
                self._add_line("action", decision.summary, decision.allowed)
                if decision.allowed and decision.check_pack is not None:
                    self._check_started(params, decision.check_pack, request.id)

        return decide_and_answer

    def _on_notification(self, run: _Run, note: rpc.Notification) -> None:
        if note.method != "session/update":
            self._count_ignored(f"notification:{note.method}")
            return
        params = note.params
        if (
            not isinstance(params, dict)
            or run.session_id is None
            or params.get("sessionId") != run.session_id
            or not self._is_current(run)
        ):
            self._count_ignored("update:other_session")
            return
        update = params.get("update")
        kind = update.get("sessionUpdate") if isinstance(update, dict) else None
        if kind == "config_option_update" and isinstance(update, dict):
            self._on_config_update(run, update)
            return
        if kind == "agent_message_chunk" and isinstance(update, dict):
            self._on_chunk(update)
            return
        if kind == "session_info_update" and isinstance(update, dict) and self._on_turn_completion(update):
            return
        if kind == "tool_call_update" and isinstance(update, dict) and self._on_tool_update(update):
            return
        self._count_ignored(f"update:{kind if isinstance(kind, str) else 'unknown'}")

    def _on_tool_update(self, update: dict[str, Any]) -> bool:
        """A tool call that ended (completed or failed) ends the allowed Check_Command it was (N3). False for any other."""
        call_id = update.get("toolCallId")
        if not isinstance(call_id, str) or call_id not in self._checks:
            return False
        if update.get("status") in TOOL_ENDED:
            self._end_checks(call_id)
        return True

    def _on_chunk(self, update: dict[str, Any]) -> None:
        """Append a text chunk to the running Turn's reply, in arrival order."""
        turn = self._turn
        reply = self._conv.message(turn.reply_message) if turn is not None else None
        if turn is None or reply is None:
            self._count_ignored("update:agent_message_chunk_outside_turn")
            return
        content = update.get("content")
        text = content.get("text") if isinstance(content, dict) else None
        if not (isinstance(content, dict) and content.get("type") == "text" and isinstance(text, str)):
            kind = content.get("type") if isinstance(content, dict) else None
            log_event("chat_chunk_skipped", type=_safe_kind(kind if isinstance(kind, str) else "unknown"))
            return
        if not text:
            return
        message_id = update.get("messageId")
        message_id = message_id if isinstance(message_id, str) else None
        prefix = ""
        if turn.chunks and message_id != turn.last_message_id and reply.text and not reply.text.endswith(("\n", "\r")):
            prefix = "\n\n"
        turn.chunks += 1
        turn.last_message_id = message_id
        reply.text += prefix + text
        self._conv.add_event("chunk", {"message": reply.id, "text": prefix + text})
        self._cond.notify_all()

    def _on_turn_completion(self, update: dict[str, Any]) -> bool:
        """Record a ``turn_completion``'s credits. False when this is another kind of info update."""
        meta = update.get("_meta")
        kiro = meta.get("kiro") if isinstance(meta, dict) else None
        if not isinstance(kiro, dict) or kiro.get("kind") != "turn_completion":
            return False
        turn = self._turn
        credit = turn_credit(kiro)
        if turn is not None and credit is not None:
            turn.credits[credit[0]] = credit[1]
        return turn is not None

    # -- Responses and the start steps -------------------------------------------------------------------------------

    def _on_response(self, run: _Run, method: str, response: rpc.Response) -> None:
        if method == "initialize":
            self._on_initialize(run, response)
        elif method == "session/new":
            self._on_session_new(run, response)
        elif method == "session/set_config_option":
            self._on_set_option(run, response)
        elif method == "session/prompt":
            self._on_prompt(run, response)

    def _on_prompt(self, run: _Run, response: rpc.Response) -> None:
        """The answer to ``session/prompt`` ends the Turn."""
        turn = self._turn
        if turn is None or turn.prompt_id != response.id:
            log_event("chat_unexpected_prompt_answer")
            return
        if response.is_error:
            if is_auth_error(response.error):
                self._finish_turn(FAILED_TURN, LINES[SIGNED_OUT])
                self._signed_out(run)
            else:
                self._finish_turn(FAILED_TURN, FAILED_NOTE)
                self._turn_over()
            return
        result = response.result
        reason = result.get("stopReason") if isinstance(result, dict) else None
        if reason == "end_turn":
            self._finish_turn(COMPLETE, None, reason)
        elif reason == "cancelled":
            self._finish_turn(STOPPED_TURN, STOPPED_NOTE, reason)
        else:
            self._finish_turn(CUT_SHORT, CUT_SHORT_NOTE, reason if isinstance(reason, str) else None)
        self._turn_over()

    def _finish_turn(self, final: str, note: str | None, stop_reason: str | None = None) -> None:
        """End the running Turn, once, with its final state, the line under the reply and the Credits_Line.

        Every Check_Command that the bridge allowed ends with the Turn (N3).
        """
        self._end_checks()
        turn = self._turn
        if turn is None or turn.final is not None:
            return
        turn.final, turn.state, turn.stop_reason = final, TURN_ENDED, stop_reason
        self._turn = None
        reply = self._conv.message(turn.reply_message)
        if reply is not None:
            reply.status, reply.note, reply.credits = final, note, format_credits(turn.credits)
            self._conv.add_event(
                "done", {"message": reply.id, "status": final, "note": note, "credits": reply.credits}
            )
        log_event("chat_turn_end", turn=turn.id, final=final)
        self._cond.notify_all()

    def _lose_turn(self, note: str = LOST_NOTE) -> None:
        """A Turn that has not ended when its Chat_Process ends or is stopped ends as lost."""
        with self._lock:
            self._finish_turn(LOST, note)

    def _turn_over(self) -> None:
        """After a Turn ended on its answer, chat is Ready again unless something else holds it."""
        if self._phase in (IN_TURN, CANCELLING):
            self._set_state(READY)

    def _answer_pending_cancelled(self, run: _Run) -> None:
        for request_id in list(run.pending_permissions):
            self._answer(run, request_id, CANCELLED_ANSWER)
        run.pending_permissions.clear()

    def _cancel_turn(self, run: _Run, turn: Turn) -> None:
        """Answer every pending request ``cancelled`` and send ``session/cancel`` once for this Turn."""
        self._answer_pending_cancelled(run)
        if turn.state == TURN_RUNNING and run.session_id is not None:
            turn.state = TURN_CANCELLING
            turn.cancel_sent_at = self._clock()
            self._send(run, rpc.notification_message("session/cancel", {"sessionId": run.session_id}))

    def _on_initialize(self, run: _Run, response: rpc.Response) -> None:
        if response.is_error:
            self._fail(run, START_FAILED)
            return
        result = response.result
        if not isinstance(result, dict) or result.get("protocolVersion") != 1:
            self._fail(run, PROTOCOL)
            return
        self._request(run, "session/new", {"cwd": str(self._paths.root), "mcpServers": []})

    def _on_session_new(self, run: _Run, response: rpc.Response) -> None:
        if response.is_error:
            if is_auth_error(response.error):
                self._signed_out(run)
            else:
                self._fail(run, START_FAILED)
            return
        result = response.result
        session_id = result.get("sessionId") if isinstance(result, dict) else None
        if not isinstance(session_id, str) or not session_id:
            self._fail(run, PROTOCOL)
            return
        exists, _value = find_autopilot(result.get("configOptions") if isinstance(result, dict) else None)
        if not exists:
            self._fail(run, AUTOPILOT)
            return
        run.session_id = session_id
        self._look_for_saved_rules(response.message)
        run.autopilot_asked = True
        self._request_autopilot_off(run)

    def _look_for_saved_rules(self, answer: dict[str, Any]) -> None:
        """Add the one Workshop line when a saved rule is found. Never changes the state (Req 18.9)."""
        try:
            saved = find_saved_rules(answer, self._paths.root, self._read_text)
        except Exception as problem:  # noqa: BLE001 - the finder does not raise; this is only a guard
            log_event("chat_saved_rules_error", error=type(problem).__name__)
            return
        for code in saved.unknown:
            log_event("chat_saved_rules_unknown", code=_safe_kind(code))
        if saved.found:
            self._add_line("workshop", SAVED_RULES_LINE)

    def _request_autopilot_off(self, run: _Run) -> None:
        assert run.session_id is not None
        self._request(
            run,
            "session/set_config_option",
            {"sessionId": run.session_id, "configId": "autopilot", "value": "off"},
        )

    def _on_set_option(self, run: _Run, response: rpc.Response) -> None:
        if response.is_error or not isinstance(response.result, dict):
            self._fail(run, AUTOPILOT)
            return
        exists, value = find_autopilot(response.result.get("configOptions"))
        if not exists:
            self._fail(run, AUTOPILOT)
        elif value == "off":
            self._autopilot_confirmed(run)

    def _autopilot_confirmed(self, run: _Run) -> None:
        if self._phase in (STARTING, RESECURING) and run.autopilot_asked and self._is_current(run):
            run.autopilot_off = True
            # A Turn that was cancelled for the Autopilot change may still wait for its answer.
            self._set_state(CANCELLING if self._turn is not None else READY)

    def _on_config_update(self, run: _Run, update: dict[str, Any]) -> None:
        exists, value = find_autopilot(update.get("configOptions"))
        if not exists:
            return
        if value == "off":
            self._autopilot_confirmed(run)
        elif value == "on" and self._phase in AVAILABLE_PHASES:
            self._resecure(run)

    def _resecure(self, run: _Run) -> None:
        """Autopilot shows ``on`` after the confirmation: pause chat and turn it off again (Req 18.13)."""
        if self._turn is not None:
            self._cancel_turn(run, self._turn)
        run.autopilot_off = False
        run.deadline = self._clock() + self._dl.start_s
        self._set_state(RESECURING)
        self._request_autopilot_off(run)

    # -- Ending a state ----------------------------------------------------------------------------------------------

    def _fail(self, run: _Run, reason: str) -> None:
        with self._lock:
            if not self._is_current(run) or self._phase not in LIVE_PHASES:
                return
            self._lose_turn(FAILED_LINES[CANCEL_TIMEOUT] if reason == CANCEL_TIMEOUT else LOST_NOTE)
            self._set_state(FAILED, reason)
        self._close_async(run)

    def _signed_out(self, run: _Run) -> None:
        with self._lock:
            if not self._is_current(run) or self._phase not in LIVE_PHASES:
                return
            self._lose_turn()
            self._set_state(SIGNED_OUT)
        self._close_async(run)

    def _process_lost(self, run: _Run, how: str) -> None:
        with self._lock:
            if not self._is_current(run) or self._phase not in LIVE_PHASES:
                return
            log_event("chat_process_lost", how=how)
            self._lose_turn()
            self._set_state(FAILED, START_FAILED if self._phase == STARTING else EXITED)
        self._close_async(run)

    def _close_async(self, run: _Run) -> None:
        """Stop a Chat_Process that still runs, on its own thread (never from the reader or the writer)."""
        threading.Thread(target=self._end_run, args=(run, False), name="chat-close", daemon=True).start()

    def _end_run(self, run: _Run, console_close: bool) -> None:
        """Close the Chat_Process (Requirement 18.10). Runs once per process; a second caller waits for the first."""
        with run.close_lock:
            if run.ended:
                return
            started = time.monotonic()
            # Let the writer send what it has queued, then close the input.
            run.writer_queue.put(None)
            writer = run.threads.get("writer")
            if writer is not None and writer is not threading.current_thread():
                writer.join(self._dl.flush_s)
            try:
                run.proc.stdin.close()
            except (OSError, ValueError):
                pass
            # Wait for the process to end by itself.
            wait_s = self._dl.exit_wait_console_s if console_close else self._dl.exit_wait_s
            run.proc.wait(wait_s)
            # End the whole tree, also when the process ended by itself.
            run.proc.terminate_tree(self._dl.kill_grace_s)
            run.stop_event.set()
            # Wait for the threads to reach the end of their pipes.
            for name in ("reader", "stderr", "supervisor"):
                thread = run.threads.get(name)
                if thread is not None and thread is not threading.current_thread():
                    thread.join(2.0)
            run.ended = True
            with self._lock:
                ignored = ",".join(f"{k}:{v}" for k, v in sorted(self._ignored.items()))
            code = run.proc.poll()
            log_event(
                "chat_end",
                exit_code="none" if code is None else code,
                seconds=str(round(time.monotonic() - started, 2)),
                ignored=_safe_kind(ignored) or "none",
            )


def _wire_event(event: Event) -> dict[str, Any]:
    """One event as the poll answer carries it: ``{"seq", "type", ...}``."""
    if event.kind == "state":
        return {"seq": event.seq, "type": "state", "state": event.data}
    if event.kind == "message":
        return {"seq": event.seq, "type": "message", "message": event.data}
    return {"seq": event.seq, "type": event.kind, **event.data}


def _safe_kind(text: str) -> str:
    """A log code: no spaces or line breaks, at most 200 characters."""
    return "".join(ch if ch.isalnum() or ch in "-_.:/,=" else "_" for ch in text)[:200]


# --- The routes ---------------------------------------------------------------------------------------------------

MSG_CHAT_METHOD = "This action is not available here."
MSG_CHAT_PAGE = "There is no such page in ShapeIn3D Workshop. Go back to the Dashboard."
MSG_CHAT_BODY = "The Workshop page sent something it should not have. Reload it."
MSG_CHAT_STOPPING = "ShapeIn3D Workshop is stopping, so Kiro chat is closed."
MSG_NO_TURN = "Kiro is not answering now, so there is nothing to stop."
MSG_NOT_NOW = "Kiro chat cannot start a new chat right now. Wait for it, or press Stop first."

_POLL_KEYS = frozenset({"conversation", "after"})
_SEND_KEYS = frozenset({"kind", "text", "pack", "printer", "material"})


def _text_or_none(value: object) -> str | None | bool:
    """The value when it is a string or None; False when it is anything else."""
    if value is None or isinstance(value, str):
        return value
    return False


def chat_routes(bridge: ChatBridge, closing: Callable[[], bool]) -> Callable[[ApiRequest], ApiResponse]:
    """The four chat routes, ``POST /api/chat/poll``, ``/send``, ``/stop`` and ``/new``.

    The server's gate has already checked the Host, Origin, token and body size (Requirement 18.11). Once the
    Workshop is told to stop (``closing()``), the routes answer 409 ``stopping``.
    """

    def route(request: ApiRequest) -> ApiResponse:
        seg = request.segments
        if len(seg) != 3 or seg[2] not in ("poll", "send", "stop", "new"):
            return ApiResponse.error(404, "no_such_page", MSG_CHAT_PAGE)
        if request.method != "POST":
            return ApiResponse.error(405, "method_not_allowed", MSG_CHAT_METHOD)
        if closing():
            return ApiResponse.error(409, "stopping", MSG_CHAT_STOPPING)
        action = seg[2]
        body = request.body if request.body is not None else {}
        if action == "poll":
            return _poll(bridge, body)
        if action == "send":
            return _send(bridge, body)
        if body:
            return ApiResponse.error(400, "bad_body", MSG_CHAT_BODY)
        if action == "stop":
            if bridge.stop_turn():
                return ApiResponse(200, {"stopping": True})
            return ApiResponse.error(409, "no_turn", MSG_NO_TURN)
        if bridge.new_chat():
            return ApiResponse(200, {"started": True})
        return ApiResponse.error(409, "chat_busy", MSG_NOT_NOW)

    return route


def _poll(bridge: ChatBridge, body: dict[str, Any]) -> ApiResponse:
    """``{"conversation": <id or null>, "after": <last seq or null>}``: the events after ``after``, or a snapshot."""
    conversation, after = body.get("conversation"), body.get("after")
    ok = (
        set(body) <= _POLL_KEYS
        and (conversation is None or isinstance(conversation, str))
        and (after is None or (isinstance(after, int) and not isinstance(after, bool)))
    )
    if not ok:
        return ApiResponse.error(400, "bad_body", MSG_CHAT_BODY)
    return ApiResponse(200, bridge.poll(conversation, after))


def _send(bridge: ChatBridge, body: dict[str, Any]) -> ApiResponse:
    """``{"kind": ..., "text"?, "pack"?, "printer"?, "material"?}``: send one message to Kiro."""
    values = {name: _text_or_none(body.get(name)) for name in ("kind", "text", "pack", "printer", "material")}
    if (
        not set(body) <= _SEND_KEYS
        or not isinstance(values["kind"], str)
        or any(value is False for value in values.values())
    ):
        return ApiResponse.error(400, "bad_body", MSG_CHAT_BODY)

    def pick(name: str) -> str | None:
        value = values[name]
        return value if isinstance(value, str) else None

    result = bridge.send(
        str(values["kind"]), pack=pick("pack"), text=pick("text"), printer=pick("printer"), material=pick("material")
    )
    if result.ok:
        return ApiResponse(200, {"turn": result.turn, "message": result.message})
    return ApiResponse.error(result.status, result.code, result.line)
