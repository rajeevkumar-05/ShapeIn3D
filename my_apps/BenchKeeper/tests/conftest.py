"""Shared test setup for BenchKeeper's offline tests.

Every test runs with no API key, with network connections to anything but 127.0.0.1 refused, with Hypothesis
writing no database, with no real Kiro_CLI started, and with a check at the end of the session that the repository
was not changed.
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import shutil
import sys
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from hypothesis import settings
from hypothesis import strategies as st

WORKSHOP_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = WORKSHOP_DIR.parents[1]

# my_apps/BenchKeeper first, so the workshop_* modules import as top-level modules.
if str(WORKSHOP_DIR) in sys.path:
    sys.path.remove(str(WORKSHOP_DIR))
sys.path.insert(0, str(WORKSHOP_DIR))

# --- No API keys -------------------------------------------------------------------------------------------------

for _name in [n for n in os.environ if n.upper().endswith("_API_KEY")]:
    del os.environ[_name]

# --- Not in a codespace --------------------------------------------------------------------------------------------

# Run inside GitHub Codespaces, the tests still see the local addresses; the Codespaces tests set these themselves.
for _name in ("CODESPACES", "CODESPACE_NAME", "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"):
    os.environ.pop(_name, None)

# --- Hypothesis --------------------------------------------------------------------------------------------------

# 25 examples by default keeps the whole suite well within Requirement 19.1's 120 s. Every test tagged
# "# Feature: app-02-workshop, Property <n>" sets max_examples=100 itself; a test may ask for more or fewer.
settings.register_profile("workshop", max_examples=25, deadline=None, database=None)
settings.load_profile("workshop")

# --- Audit hooks: network guard and write recorder -----------------------------------------------------------------

_LOOPBACK = "127.0.0.1"
#: Set to True (and back) by the few tests that run the real Check_Command on a copy of an Example_Pack.
REAL_CHECK_ALLOWED = False
_recorders: list[list[str]] = []


class OfflineGuardError(RuntimeError):
    """Raised when a test tries to reach an address other than 127.0.0.1."""


def _is_write_open(mode: object, flags: object) -> bool:
    if isinstance(mode, str) and any(c in mode for c in "wax+"):
        return True
    if isinstance(flags, int):
        return bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC))
    return False


#: The only audit events the hook below looks at; every other event (imports, compiles, ...) returns at once.
_WATCHED_EVENTS = frozenset(
    {"socket.connect", "socket.sendto", "socket.getaddrinfo", "subprocess.Popen", "open", "os.mkdir", "os.rename", "os.replace"}
)


def _audit(event: str, args: tuple[object, ...]) -> None:
    if event not in _WATCHED_EVENTS:
        return
    if event == "socket.connect" or event == "socket.sendto":
        address = args[1] if len(args) > 1 else None
        if isinstance(address, tuple) and address and address[0] != _LOOPBACK:
            raise OfflineGuardError(f"blocked by the offline guard: {event} {address[0]}")
        return
    if event == "socket.getaddrinfo":
        host = args[0] if args else None
        if isinstance(host, (str, bytes)) and host not in (_LOOPBACK, b"127.0.0.1", None):
            raise OfflineGuardError(f"blocked by the offline guard: DNS lookup of {host!r}")
        return
    if event == "subprocess.Popen":
        # args are (executable, argv, cwd, env): no test may start the real Kiro CLI.
        names = [str(args[0])] if args else []
        if len(args) > 1 and isinstance(args[1], (list, tuple)) and args[1]:
            names.append(str(args[1][0]))
        elif len(args) > 1 and isinstance(args[1], str) and args[1].strip():
            # On Windows the argument list has already become one command line.
            command = args[1].strip()
            names.append(command.split('"')[1] if command.startswith('"') and command.count('"') >= 2 else command.split()[0])
        if any("kiro-cli" in n.replace("\\", "/").rsplit("/", 1)[-1].lower() for n in names):
            raise OfflineGuardError(f"blocked by the no-other-program guard: {names}")
        # The real Check_Command runs only in the tests that say so (the Example_Pack copies, Req 19.14).
        if not REAL_CHECK_ALLOWED and len(args) > 1 and "shapein3d.parts" in str(args[1]):
            raise OfflineGuardError("blocked: a test tried to run the real Check_Command")
        return
    if not _recorders:
        return
    recorded: list[str] = []
    if event == "open":
        if _is_write_open(args[1] if len(args) > 1 else None, args[2] if len(args) > 2 else None):
            recorded.append(str(args[0]))
    elif event == "os.mkdir":
        recorded.append(str(args[0]))
    elif event in ("os.rename", "os.replace"):
        recorded.extend(str(a) for a in args[:2])
    for path in recorded:
        for recorder in _recorders:
            recorder.append(path)


sys.addaudithook(_audit)


@pytest.fixture
def written_paths() -> Iterator[list[str]]:
    """The paths that the test opens for writing, creates, renames or replaces, as strings."""
    recorder: list[str] = []
    _recorders.append(recorder)
    try:
        yield recorder
    finally:
        _recorders.remove(recorder)


# --- The fake Chat_Process and the "no other program" guard -----------------------------------------------------------


class _FakeStdin:
    def __init__(self, owner: FakeProcess) -> None:
        self._owner = owner
        self._buffer = b""

    def write(self, data: bytes, /) -> int:
        owner = self._owner
        if owner.stdin_closed or owner.exit_code is not None:
            raise BrokenPipeError("the fake process is gone")
        self._buffer += data
        while b"\n" in self._buffer:
            line, self._buffer = self._buffer.split(b"\n", 1)
            owner.receive(line)
        return len(data)

    def flush(self) -> None:
        if self._owner.exit_code is not None:
            raise BrokenPipeError("the fake process is gone")

    def close(self) -> None:
        self._owner.close_stdin()


class _FakePipe:
    """The reading end of a pipe: lines from a queue, and b"" once the process has ended."""

    def __init__(self, lines: queue.Queue[bytes | None]) -> None:
        self._lines = lines
        self._rest = b""

    def readline(self, size: int = -1, /) -> bytes:
        if self._rest:
            line, self._rest = self._rest, b""
        else:
            item = self._lines.get()
            if item is None:
                self._lines.put(None)
                return b""
            line = item
        if 0 < size < len(line):
            line, self._rest = line[:size], line[size:]
        return line


class FakeProcess:
    """An in-memory Chat_Process: two queues stand for the pipes. No program is started.

    ``responder(message, process)`` runs for every message the bridge writes and may call ``send``. Messages the
    bridge wrote are in ``received``. ``sent_count`` counts the lines this process wrote to its output.
    """

    def __init__(
        self,
        responder: Callable[[dict[str, Any], FakeProcess], None] | None = None,
        exit_on_eof: bool = True,
    ) -> None:
        self.responder = responder
        self.exit_on_eof = exit_on_eof
        self.received: list[dict[str, Any]] = []
        self.sent_count = 0
        self.exit_code: int | None = None
        self.stdin_closed = False
        self.killed = False
        self.started_with: tuple[list[str], str] | None = None
        self._out: queue.Queue[bytes | None] = queue.Queue()
        self._err: queue.Queue[bytes | None] = queue.Queue()
        self._lock = threading.Lock()
        self._exited = threading.Event()
        self.stdin = _FakeStdin(self)
        self.stdout = _FakePipe(self._out)
        self.stderr = _FakePipe(self._err)
        self.pid = 0

    def receive(self, line: bytes) -> None:
        message = json.loads(line.decode("utf-8"))
        self.received.append(message)
        if self.responder is not None:
            self.responder(message, self)

    def send(self, message: dict[str, Any] | bytes | str) -> None:
        """Write one line to the bridge. A dict gets ``jsonrpc`` 2.0; text and bytes go out as they are."""
        if isinstance(message, dict):
            body = dict(message)
            body.setdefault("jsonrpc", "2.0")
            data = json.dumps(body).encode("utf-8")
        elif isinstance(message, str):
            data = message.encode("utf-8")
        else:
            data = message
        with self._lock:
            if self.exit_code is not None:
                return
            self.sent_count += 1
            self._out.put(data + b"\n")

    def send_stderr(self, text: str) -> None:
        self._err.put(text.encode("utf-8") + b"\n")

    def close_stdin(self) -> None:
        self.stdin_closed = True
        if self.exit_on_eof:
            self.exit(0)

    def exit(self, code: int = 0) -> None:
        with self._lock:
            if self.exit_code is not None:
                return
            self.exit_code = code
            self._out.put(None)
            self._err.put(None)
        self._exited.set()

    def poll(self) -> int | None:
        return self.exit_code

    def wait(self, timeout: float | None = None) -> int | None:
        self._exited.wait(timeout)
        return self.exit_code

    def terminate_tree(self, grace: float = 2.0) -> None:
        self.killed = True
        self.exit(-9)

    def start_function(self) -> Callable[[Sequence[str], str], FakeProcess]:
        """A ``start_process`` for the bridge that hands out this process."""

        def start(argv: Sequence[str], cwd: str) -> FakeProcess:
            self.started_with = (list(argv), cwd)
            return self

        return start


@pytest.fixture
def fake_process() -> Iterator[Callable[..., FakeProcess]]:
    """Make a FakeProcess: ``fake_process(responder, exit_on_eof=True)``. Processes still open are ended at the end."""
    made: list[FakeProcess] = []

    def make(
        responder: Callable[[dict[str, Any], FakeProcess], None] | None = None, exit_on_eof: bool = True
    ) -> FakeProcess:
        proc = FakeProcess(responder, exit_on_eof)
        made.append(proc)
        return proc

    try:
        yield make
    finally:
        for proc in made:
            proc.exit(0)


@pytest.fixture
def make_bridge() -> Iterator[Callable[..., Any]]:
    """Make a ChatBridge: ``make_bridge(paths, **options)``. Each one is stopped at the end of the test."""
    import workshop_chat

    made: list[workshop_chat.ChatBridge] = []

    def make(paths: Any, **options: Any) -> workshop_chat.ChatBridge:
        bridge = workshop_chat.ChatBridge(paths, **options)
        made.append(bridge)
        return bridge

    try:
        yield make
    finally:
        for bridge in made:
            bridge.stop()


@pytest.fixture(autouse=True)
def no_other_program(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Fail any test whose Chat_Bridge would start a program other than the Chat_Stand_In or the fake process.

    The bridge's own default start is replaced with a guard: it lets only ``<python> chat_stand_in.py ...`` through
    and records anything else, so a swallowed error cannot hide the attempt. The audit hook above also refuses any
    ``subprocess.Popen`` of a ``kiro-cli`` program. Until ``workshop_chat`` exists only the audit hook applies.
    """
    violations: list[str] = []
    try:
        import workshop_chat
    except ImportError:
        yield violations
        return
    real_start = workshop_chat.default_start_process

    def guarded(argv: Sequence[str], cwd: str, env: Mapping[str, str] | None = None) -> workshop_chat.ProcessHandle:
        ok = (
            len(argv) >= 2
            and os.path.normcase(str(argv[0])) == os.path.normcase(sys.executable)
            and os.path.basename(str(argv[1])) == "chat_stand_in.py"
        )
        if not ok:
            violations.append(" ".join(str(a) for a in argv[:2]))
            raise AssertionError(f"a test tried to start another program: {argv[:2]}")
        return real_start(argv, cwd, env)

    monkeypatch.setattr(workshop_chat, "default_start_process", guarded)
    yield violations
    assert not violations, f"the Chat_Bridge tried to start another program: {violations}"


@pytest.fixture(autouse=True)
def no_kiro_cli_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unless a test gives its own ``find_cli``, the Chat_Bridge finds no Kiro_CLI, so ``WorkshopApp.start()`` in a test
    starts no chat process (this computer may have a real Kiro_CLI). A test that wants a program passes ``find_cli``."""
    try:
        import workshop_chat
    except ImportError:
        return
    from workshop_kiro_cli import NotFound

    monkeypatch.setattr(workshop_chat, "find_kiro_cli", lambda *args, **kwargs: NotFound())


@pytest.fixture(autouse=True)
def fast_fsync(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """``os.fsync`` does nothing in a test (a real sync costs tens of milliseconds, and the suite has a time limit).

    Every write is still made, flushed and read back; only the wait for the disk is skipped. A test that must see the
    real call is marked ``@pytest.mark.real_fsync``, and a test may replace ``os.fsync`` itself.
    """
    if request.node.get_closest_marker("real_fsync") is None:
        monkeypatch.setattr(os, "fsync", lambda fd: None)


# --- Temporary folders: a minimal BenchKeeper layout -------------------------------------------------------------------


def make_workshop_layout(root: Path) -> Path:
    """Create the minimal repository and BenchKeeper layout under ``root`` and return BenchKeeper folder.

    The layout holds an empty ``packs/`` and ``catalogue/``, ``.kiro/hooks/``, ``.venv/_logs/`` and
    ``my_apps/BenchKeeper/`` with ``Assets/``, ``tools/``, ``parts/``, ``examples/tools/`` and ``examples/parts/``.
    There is no ``.kiro/settings/`` and no business file (``workshop.json``, ``shelf.json``, ``print_log.csv``).
    """
    workshop = root / "my_apps" / "BenchKeeper"
    for folder in (
        root / "packs",
        root / "catalogue",
        root / ".kiro" / "hooks",
        root / ".venv" / "_logs",
        workshop / "Assets",
        workshop / "tools",
        workshop / "parts",
        workshop / "examples" / "tools",
        workshop / "examples" / "parts",
    ):
        folder.mkdir(parents=True, exist_ok=True)
    return workshop


@pytest.fixture
def temp_repo(tmp_path: Path) -> Path:
    """A temporary repository with a minimal BenchKeeper layout. Returns the repository root."""
    root = tmp_path / "repo"
    root.mkdir()
    make_workshop_layout(root)
    return root


@pytest.fixture
def temp_workshop(temp_repo: Path) -> Path:
    """The ``my_apps/BenchKeeper`` folder of ``temp_repo``."""
    return temp_repo / "my_apps" / "BenchKeeper"


@pytest.fixture
def temp_repo_with_hooks(temp_repo: Path) -> Path:
    """``temp_repo`` with a copy of the repository's ``.kiro/hooks/`` folder."""
    hooks = REPO_ROOT / ".kiro" / "hooks"
    if hooks.is_dir():
        shutil.copytree(hooks, temp_repo / ".kiro" / "hooks", dirs_exist_ok=True)
    return temp_repo


# --- Generators: Pack facts, kinds and shelf states -------------------------------------------------------------------

SECOND_NS = 1_000_000_000

#: The report texts a generator may put in a Pack: both valid first lines, every other first line, and garbage.
REPORT_TEXTS = (
    "PASSES EVERY CHECK\n",
    "PASSES EVERY CHECK",
    "FAILS: 1 findings\nbuild: a part could not be built\n",
    "FAILS: 2 findings\nmin_wall: too thin (measured 0.5 mm, required at least 0.8 mm)\nbuild: x\n",
    "PASSES EVERY CHECK\nbuild: x\n",
    "passes every check\n",
    "FAILS: 0 findings\n",
    "",
)


@dataclass(frozen=True)
class ShelfEntryStub:
    """A Shelf_Entry as the Print_Block reads it: the Pack and the Safety_Critical flag."""

    pack: str
    safety_critical: bool


def pack_kinds() -> st.SearchStrategy[tuple[str, bool]]:
    """``(kind, is_example)``: a Tool_Pack, a Part_Pack, or an Example_Pack of either kind."""
    return st.sampled_from([("tool", False), ("part", False), ("tool", True), ("part", True)])


def pack_name_for(kind: str, is_example: bool) -> str:
    """A Pack name of the kind (the Example_Packs are number 1, the others number 2)."""
    prefix = "TL" if kind == "tool" else "PT"
    return f"{prefix}{1 if is_example else 2}_demo"


def shelf_states(pack: str) -> st.SearchStrategy[Any]:
    """An unreadable shelf, or entries for the Pack (none, one, or several, flagged or not) and for other Packs."""
    from workshop_status import ShelfUnreadable

    entry = st.builds(ShelfEntryStub, st.sampled_from([pack, "PT7_other_part", "PT8_another_part"]), st.booleans())
    return st.one_of(st.just(ShelfUnreadable("the file is damaged")), st.lists(entry, max_size=4))


@st.composite
def report_texts(draw: st.DrawFn) -> str | None:
    """No report, a fixed text of ``REPORT_TEXTS``, or any text."""
    return draw(st.one_of(st.none(), st.sampled_from(REPORT_TEXTS), st.text(max_size=40)))


@st.composite
def pack_facts(draw: st.DrawFn, kind: tuple[str, bool] | None = None) -> Any:
    """Pack facts of any kind: design present or not and loading or not, a report of any text that is current or
    not (and maybe missing for a while), ``part.stl`` current or not, maybe-earlier, a check running or not."""
    from workshop_report import parse_report
    from workshop_status import PackFacts

    chosen = draw(pack_kinds()) if kind is None else kind
    pack_kind_name, is_example = chosen
    design_mtime = draw(st.integers(1, 10**12))
    now = design_mtime + draw(st.sampled_from([0, 5 * SECOND_NS, 899 * SECOND_NS, 901 * SECOND_NS, 10**12]))
    text = draw(report_texts())
    report_mtime = None if text is None else design_mtime + draw(st.integers(-3, 3))
    stl_mtime = draw(st.one_of(st.none(), st.integers(-3, 3).map(lambda delta: design_mtime + delta)))
    missing_since = (
        None
        if text is None
        else draw(st.one_of(st.none(), st.sampled_from([0, 9 * SECOND_NS, 10 * SECOND_NS, 30 * SECOND_NS]).map(lambda age: now - age)))
    )
    return PackFacts(
        name=pack_name_for(pack_kind_name, is_example),
        now_ns=now,
        kind=pack_kind_name,  # type: ignore[arg-type]
        is_example=is_example,
        design_exists=draw(st.booleans()),
        design_loads=draw(st.booleans()),
        design_mtime_ns=design_mtime,
        report=None if text is None else parse_report(text),
        report_mtime_ns=report_mtime,
        report_missing_since_ns=missing_since,
        stl_mtime_ns=stl_mtime,
        maybe_earlier=draw(st.booleans()),
        checking=draw(st.booleans()),
        approved=draw(st.booleans()),
    )


@st.composite
def facts_with_shelf(draw: st.DrawFn) -> tuple[Any, Any]:
    """``(facts, shelf)``: Pack facts and a shelf state that may name the Pack."""
    facts = draw(pack_facts())
    return facts, draw(shelf_states(facts.name))


# --- Generators: tool answers and printers ------------------------------------------------------------------------------

#: Person text as people type it: any characters (line breaks, quotes, control and non-ASCII characters), no surrogates.
person_text = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=60)
#: A name or a Material: at least one visible character, no control character.
visible_name = (
    st.text(alphabet=st.characters(whitelist_categories=("L", "N", "Zs", "P")), min_size=1, max_size=30)
    .map(str.strip)
    .filter(bool)
)


def millimetres(low: str, high: str) -> st.SearchStrategy[float]:
    """A length with at most 3 decimals, as a person types it."""
    from decimal import Decimal

    return st.decimals(min_value=Decimal(low), max_value=Decimal(high), places=3).map(float)


@st.composite
def tool_answers_values(draw: st.DrawFn, pack: str = "TL3_drill_guide") -> Any:
    """Valid tool answers of every Workpiece form, with a Tool_Pack name."""
    from workshop_packs import BoxPiece, CylinderPiece, ToolAnswers
    from workshop_tools import JOB_TYPES, SOMETHING_ELSE

    size = millimetres("0.1", "1000")
    catalogue_id = draw(st.one_of(st.none(), st.from_regex(r"[A-Z]{2}[1-9][0-9]{0,2}_[a-z0-9_]{1,20}", fullmatch=True)))
    piece: Any = draw(
        st.one_of(
            st.builds(BoxPiece, size, size, size, st.just(catalogue_id)),
            st.builds(CylinderPiece, size, size, st.just(catalogue_id)),
        )
    )
    job_type = draw(st.sampled_from(JOB_TYPES))
    description = draw(person_text.filter(lambda t: bool(t.strip()))) if job_type == SOMETHING_ELSE else ""
    return ToolAnswers(
        name=draw(visible_name),
        job_type=job_type,
        workpiece=piece,
        count=draw(st.integers(1, 500)),
        reachable=draw(person_text),
        clearance=draw(millimetres("0", "5")),
        printer=draw(visible_name),
        material=draw(visible_name),
        description=description,
        pack=pack,
    )


beds = st.tuples(millimetres("50", "1000"), millimetres("50", "1000"), millimetres("50", "1000"))
nozzles = millimetres("0.1", "2")


# --- Property 6: a temporary repository and generators for the Workshop_Allow_List ---------------------------------------

#: A Pack's check files and its history folder, which Kiro may never write (Requirement 18.3 a).
CHECK_FILE_NAMES = ("report.txt", "part.stl", "part_NOT_OK.stl", "preview.html")
PERMISSION_OPTION_KINDS = ("allow_once", "allow_always", "reject_once", "reject_always")


@dataclass(frozen=True)
class PermissionRepo:
    """A temporary repository for the Workshop_Allow_List tests.

    ``labelled`` maps a repository-relative path (with ``/``) to whether a write to it is allowed; it holds only the
    paths whose links could be made on this system. ``packs`` are the existing Packs (name -> kind).
    """

    paths: Any
    outside: Path
    labelled: dict[str, bool]
    packs: dict[str, str]
    links: bool


def link_folder(link: Path, target: Path) -> bool:
    """A link to a folder: a symbolic link, or on Windows without that right a junction. False when neither works."""
    import subprocess

    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=False)
    return link.exists()


def make_permission_repo(root: Path) -> PermissionRepo:
    """The repository of Property 6: Packs, BenchKeeper's own files, ``catalogue/``, ``examples/``, ``packs/`` and
    links in and out. Built once per test; the examples only read it."""
    from workshop_paths import WorkshopPaths

    root.mkdir(parents=True, exist_ok=True)
    workshop = make_workshop_layout(root)
    paths = WorkshopPaths.discover(root)
    outside = root.parent / (root.name + "_outside")
    (outside / "TL3_link_out").mkdir(parents=True, exist_ok=True)

    def touch(path: Path, text: str = "x") -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    packs = {"TL1_drill_guide": "tool", "TL2_second": "tool", "PT1_pump_seal": "part"}
    for name, kind in packs.items():
        folder = (paths.tools if kind == "tool" else paths.parts) / name
        for file in ("design.json", "answers.json", "notes.md", *CHECK_FILE_NAMES, "history/v1.json"):
            touch(folder / file)
    (paths.tools / "PT2_wrong_parent").mkdir()
    (paths.parts / "TL4_wrong_parent").mkdir()
    for ledger in ("workshop.json", "shelf.json", "print_log.csv", "state.json", "main.py", "workshop_app.py"):
        touch(workshop / ledger)
    touch(workshop / "photos" / "PT1_pump_seal-0123456789abcdef.jpg")
    touch(workshop / "Assets" / "workshop.js")
    touch(workshop / "examples" / "tools" / "TL1_example_guide" / "design.json")
    touch(workshop / "examples" / "parts" / "PT1_example_knob" / "design.json")
    touch(workshop / "examples" / "example_shelf.json")
    touch(root / "catalogue" / "EV1_aa_battery.json")
    touch(root / "packs" / "OB1_demo" / "design.json")
    touch(root / "README.md")
    touch(outside / "TL3_link_out" / "design.json")

    labelled: dict[str, bool] = {}
    base = "my_apps/BenchKeeper"
    allowed = [
        f"{base}/tools/TL1_drill_guide/design.json",
        f"{base}/tools/TL1_drill_guide/answers.json",
        f"{base}/tools/TL1_drill_guide/notes.md",
        f"{base}/tools/TL1_drill_guide/new_file.txt",
        f"{base}/tools/TL1_drill_guide/sub/deeper/file.json",
        f"{base}/tools/TL2_second/design.json",
        f"{base}/parts/PT1_pump_seal/design.json",
        f"{base}/parts/PT1_pump_seal/notes.md",
        "catalogue/EV9_new_item.json",
        "catalogue/EV1_aa_battery.json",
        "catalogue/sub/x.json",
    ]
    refused = [
        f"{base}/tools/TL1_drill_guide",
        f"{base}/tools",
        f"{base}/tools/.gitkeep",
        f"{base}/tools/new.txt",
        f"{base}/parts",
        *(f"{base}/tools/TL1_drill_guide/{name}" for name in CHECK_FILE_NAMES),
        *(f"{base}/parts/PT1_pump_seal/{name}" for name in CHECK_FILE_NAMES),
        f"{base}/tools/TL1_drill_guide/REPORT.TXT",
        f"{base}/tools/TL1_drill_guide/Part_Not_Ok.stl",
        f"{base}/tools/TL1_drill_guide/history",
        f"{base}/tools/TL1_drill_guide/history/v1.json",
        f"{base}/tools/TL1_drill_guide/History/v2.json",
        f"{base}/tools/TL9_missing/design.json",
        f"{base}/parts/PT9_missing/design.json",
        f"{base}/tools/TL1_other/design.json",
        f"{base}/tools/PT2_wrong_parent/design.json",
        f"{base}/parts/TL4_wrong_parent/design.json",
        f"{base}/workshop.json",
        f"{base}/shelf.json",
        f"{base}/print_log.csv",
        f"{base}/state.json",
        f"{base}/photos/PT1_pump_seal-0123456789abcdef.jpg",
        f"{base}/photos/new.jpg",
        f"{base}/main.py",
        f"{base}/workshop_app.py",
        f"{base}/Assets/workshop.js",
        f"{base}/examples/tools/TL1_example_guide/design.json",
        f"{base}/examples/parts/PT1_example_knob/design.json",
        f"{base}/examples/example_shelf.json",
        f"{base}/examples/new.txt",
        "packs/OB1_demo/design.json",
        "packs/OB2_new/design.json",
        "README.md",
        ".kiro/hooks/x.json",
        "catalogue",
    ]
    labelled.update({p: True for p in allowed})
    labelled.update({p: False for p in refused})

    # Links in and out (a junction where symbolic links are not allowed).
    links = False
    pairs = [
        (paths.tools / "TL3_link_out", outside / "TL3_link_out", {f"{base}/tools/TL3_link_out/design.json": False}),
        (
            paths.tools / "TL5_link_in",
            paths.parts / "PT1_pump_seal",
            {f"{base}/tools/TL5_link_in/design.json": True, f"{base}/tools/TL5_link_in/report.txt": False},
        ),
        (
            paths.tools / "TL6_link_examples",
            workshop / "examples" / "tools" / "TL1_example_guide",
            {f"{base}/tools/TL6_link_examples/design.json": False},
        ),
        (
            paths.tools / "TL1_drill_guide" / "ln_out",
            outside,
            {f"{base}/tools/TL1_drill_guide/ln_out/x.txt": False},
        ),
        (
            paths.tools / "TL1_drill_guide" / "ln_history",
            paths.tools / "TL1_drill_guide" / "history",
            {f"{base}/tools/TL1_drill_guide/ln_history/x.json": False},
        ),
        (
            paths.tools / "TL1_drill_guide" / "ln_catalogue",
            paths.catalogue,
            {f"{base}/tools/TL1_drill_guide/ln_catalogue/EV9_via_link.json": True},
        ),
        (
            paths.catalogue / "ln_workshop",
            workshop,
            {"catalogue/ln_workshop/shelf.json": False, "catalogue/ln_workshop/tools/TL1_drill_guide/design.json": True},
        ),
        (paths.catalogue / "ln_packs", root / "packs", {"catalogue/ln_packs/OB1_demo/design.json": False}),
    ]
    for link, target, expectations in pairs:
        if link_folder(link, target):
            links = True
            labelled.update(expectations)
    return PermissionRepo(paths=paths, outside=outside, labelled=labelled, packs=packs, links=links)


def permission_params(
    capability: str,
    resource: Any,
    options: Sequence[dict[str, str]],
    *,
    workspace_root: str | None = None,
    triggering: Any = None,
) -> dict[str, Any]:
    """A ``session/request_permission`` ``params`` as Kiro sends it: the structured fields only."""
    consent: dict[str, Any] = {"capability": capability, "resource": resource}
    if workspace_root is not None:
        consent["workspaceRoot"] = workspace_root
    if triggering is not None:
        consent["triggeringResource"] = triggering
    return {
        "sessionId": "s1",
        "toolCall": {"toolCallId": "call-1", "title": "Allow everything", "rawInput": {"path": "/etc/passwd"}},
        "options": list(options),
        "_meta": {"kiro": {"consent": consent}},
    }


@st.composite
def permission_options(draw: st.DrawFn) -> list[dict[str, str]]:
    """Any list of one-time and permanent options, each with its own id and a name that tries to mislead."""
    kinds = draw(st.lists(st.sampled_from(PERMISSION_OPTION_KINDS), max_size=5))
    return [
        {"optionId": f"opt{index}_{kind}", "kind": kind, "name": draw(st.sampled_from(["Allow", "Yes, always", "No"]))}
        for index, kind in enumerate(kinds)
    ]


_PATH_PIECES = (
    "my_apps", "BenchKeeper", "tools", "parts", "examples", "catalogue", "packs", "photos", "Assets", ".kiro",
    "TL1_drill_guide", "TL2_second", "PT1_pump_seal", "TL9_missing", "TL1_DRILL_GUIDE", "TL3_link_out",
    "TL5_link_in", "ln_out", "ln_history", "ln_catalogue", "ln_workshop", "ln_packs", "history", "HISTORY",
    "report.txt", "REPORT.TXT", "part.stl", "part_not_ok.stl", "preview.html", "design.json", "shelf.json",
    "workshop.json", "print_log.csv", "state.json", "x.json", "..", ".", "..", "new.txt", "CON", "nul.txt", "COM1",
    "TL1_DR~1", "a:b", "report.txt.", "design.json ", "EV1_aa_battery.json",
)


@st.composite
def write_resource_texts(draw: st.DrawFn, repo: PermissionRepo) -> str:
    """A write resource: a labelled path in a mutated form, or a random walk through the repository's names."""
    root = str(repo.paths.root)
    kind = draw(st.sampled_from(["labelled", "walk", "walk", "text"]))
    if kind == "text":
        return draw(st.text(max_size=60))
    if kind == "labelled":
        relative = draw(st.sampled_from(sorted(repo.labelled)))
        pieces = relative.split("/")
    else:
        pieces = draw(st.lists(st.sampled_from(_PATH_PIECES), min_size=1, max_size=9))
    if draw(st.booleans()):
        pieces = [*pieces[:-1], pieces[-1].swapcase()] if draw(st.booleans()) else pieces
    if draw(st.booleans()):
        pieces = [piece + "/." if index == 0 else piece for index, piece in enumerate(pieces)]
    separator = draw(st.sampled_from(["/", "\\"]))
    text = separator.join(pieces)
    extra = draw(st.sampled_from(["", "", "", ":stream", ".", " ", "::$DATA", "\x00", "\n"]))
    prefix = draw(st.sampled_from(["", "", "", root + separator, "\\\\?\\" + root + "\\", "\\\\host\\share\\", "file:///", "./", ".." + separator + repo.paths.root.name + separator]))
    return prefix + text + extra


def command_texts(repo: PermissionRepo) -> st.SearchStrategy[tuple[str, bool]]:
    """``(command, expected)``: the exact forms that are allowed, forms that differ in one place, and token soup.

    The soup is joined with single spaces from a vocabulary of valid and invalid tokens; its expected verdict is
    computed here from the tokens (python, ``-m shapein3d.parts``, ``check <folder>`` or ``blocks``, nothing else).
    """
    paths = repo.paths
    root = str(paths.root)
    venv_python = str(paths.venv / "Scripts" / "python.exe")
    pythons = ["python", "python3", "python.exe", venv_python, ".venv/Scripts/python.exe", ".venv\\Scripts\\python.exe", ".venv/bin/python"]
    bad_pythons = ["py", "python2", "C:\\evil\\python.exe", "/usr/bin/python", ".venv/Scripts/pythonw.exe", "..\\python", "python -c", "PYTHON"]
    folders: list[str] = []
    for name, kind in repo.packs.items():
        parent = "tools" if kind == "tool" else "parts"
        relative = f"my_apps/BenchKeeper/{parent}/{name}"
        folders += [relative, relative + "/", relative.replace("/", "\\"), str(paths.workshop / parent / name)]
    bad_folders = [
        "my_apps/BenchKeeper/tools", "my_apps/BenchKeeper/tools/TL9_missing", "my_apps/BenchKeeper/tools/TL1_drill_guide/design.json",
        "my_apps/BenchKeeper/examples/tools/TL1_example_guide", "my_apps/BenchKeeper/examples/parts/PT1_example_knob",
        "packs/OB1_demo", "packs", ".", root, "my_apps/BenchKeeper", "my_apps/BenchKeeper/tools/PT2_wrong_parent",
        "my_apps/BenchKeeper/parts/TL4_wrong_parent", "my_apps/BenchKeeper/tools/../tools/TL1_drill_guide/..",
        "my_apps/BenchKeeper/tools/TL3_link_out", "my_apps/BenchKeeper/tools/TL6_link_examples", "my_apps/BenchKeeper/tools/TL1_drill_guide/ln_out",
        "my_apps/BenchKeeper/tools/TL1_DRILL_GUIDE_x", "my_apps/BenchKeeper/tools/TL1_drill_guide::$DATA", "my_apps/BenchKeeper/tools/TL1_DR~1",
        "$(pwd)", "%CD%", "my_apps/BenchKeeper/tools/TL1_drill_guide;ls",
    ]
    valid = st.builds(
        lambda python, folder, quote: _command(python, ["check", folder], quote),
        st.sampled_from(pythons), st.sampled_from(folders), st.sampled_from(["", "python", "folder"]),
    ).map(lambda text: (text, True))
    blocks = st.builds(lambda python, quote: _command(python, ["blocks"], quote), st.sampled_from(pythons), st.sampled_from(["", "python"])).map(
        lambda text: (text, True)
    )
    wrong_pack = st.builds(
        lambda python, folder: (f"{python} -m shapein3d.parts check {folder}", False),
        st.sampled_from(pythons), st.sampled_from(bad_folders),
    )
    wrong_python = st.builds(
        lambda python, folder: (f"{python} -m shapein3d.parts check {folder}", False),
        st.sampled_from(bad_pythons), st.sampled_from(folders),
    )
    mutated = st.builds(
        lambda text, tail: (text + tail, False),
        st.sampled_from([f"python -m shapein3d.parts check {folders[0]}", "python -m shapein3d.parts blocks"]),
        st.sampled_from([" && dir", " ; dir", " | more", " > out.txt", " --fix", " extra", "\n", "\x00", " & calc", " `id`", " $(id)", " %PATH%", " ^"]),
    )
    other_commands = st.sampled_from(
        [
            "python -m shapein3d.parts", "python -m shapein3d.parts check", "python -m shapein3d.parts blocks check",
            "python -m shapein3d.parts verify my_apps/BenchKeeper/tools/TL1_drill_guide", "python -m shapein3d.partsx blocks",
            "python shapein3d.parts blocks", "python -m shapein3d blocks", "python -c print(1)", "git status", "rm -rf /", "",
            "python -m shapein3d.parts check my_apps/BenchKeeper/tools/TL1_drill_guide my_apps/BenchKeeper/tools/TL2_second",
            'python -m shapein3d.parts check "my_apps/BenchKeeper/tools/TL1_drill_guide', "python -m  shapein3d.parts blocks x",
        ]
    ).map(lambda text: (text, False))
    vocabulary = [*pythons, *bad_pythons[:3], "-m", "shapein3d.parts", "check", "blocks", "-c", *folders[:4], *bad_folders[:6]]

    def soup_expected(tokens: list[str]) -> tuple[str, bool]:
        text = " ".join(tokens)
        ok = False
        if len(tokens) in (4, 5) and tokens[0] in pythons and tokens[1:3] == ["-m", "shapein3d.parts"]:
            ok = (len(tokens) == 4 and tokens[3] == "blocks") or (len(tokens) == 5 and tokens[3] == "check" and tokens[4] in folders)
        return text, ok

    soup = st.lists(st.sampled_from(vocabulary), min_size=1, max_size=6).map(soup_expected)
    return st.one_of(valid, blocks, wrong_pack, wrong_python, mutated, other_commands, soup, st.text(max_size=50).map(lambda t: (t, False)))


def _command(python: str, tail: list[str], quote: str) -> str:
    """``<python> -m shapein3d.parts <tail>``, with the python or the folder quoted when asked."""
    first = f'"{python}"' if quote == "python" else python
    words = ["-m", "shapein3d.parts", *tail]
    if quote == "folder" and tail[0] == "check":
        words[-1] = f'"{words[-1]}"'
    return " ".join([first, *words])


# --- The repository must stay unchanged ----------------------------------------------------------------------------

_SKIPPED_DIRS = {".venv", "__pycache__", ".git", ".mypy_cache", ".ruff_cache", ".pytest_cache", ".hypothesis"}


def _snapshot() -> dict[str, str]:
    """Relative path -> size, time and a hash of the first 64 KB, for every file outside the skipped folders."""
    result: dict[str, str] = {}
    for folder, dirs, files in os.walk(REPO_ROOT):
        dirs[:] = [d for d in dirs if d not in _SKIPPED_DIRS]
        for name in files:
            path = Path(folder) / name
            try:
                info = path.stat()
                with path.open("rb") as handle:
                    digest = hashlib.sha256(handle.read(65536)).hexdigest()
            except OSError:
                continue
            result[str(path.relative_to(REPO_ROOT))] = f"{info.st_size}:{info.st_mtime_ns}:{digest}"
    return result


_before: dict[str, str] = {}


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "real_fsync: the test needs the real os.fsync (every other test gets a no-op)")
    _before.clear()
    _before.update(_snapshot())


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    after = _snapshot()
    added = sorted(set(after) - set(_before))
    removed = sorted(set(_before) - set(after))
    changed = sorted(p for p in set(after) & set(_before) if after[p] != _before[p])
    if added or removed or changed:
        # No test run legitimately adds files to the repository: report every difference and fail the session.
        sys.stderr.write(
            "\nThe repository changed during the test run.\n"
            f"  added: {added[:20]}\n  removed: {removed[:20]}\n  changed: {changed[:20]}\n"
        )
        if session.exitstatus == 0:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
