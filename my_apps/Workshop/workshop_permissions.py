"""The Workshop_Allow_List: a pure decision for each `session/request_permission` of the Chat_Process.

`decide(params, paths)` reads only `params.options[]`, `params._meta.kiro.consent` and `params._meta.kiro.mcpTool`
(plus the repository's paths). It never reads `toolCall.title`, a description, `rawInput`, content, `annotations` or an
option's `name`. Four kinds of action are allowed (Requirement 18.3):

a. a file write whose real path lies strictly inside a Tool_Pack or Part_Pack folder that already exists (other than
   its check files and anything in its `history/`), or strictly inside this repository's `catalogue/`;
b. the Check_Command on one existing Tool_Pack or Part_Pack, or the Blocks_Command;
c. a tool of the MCP server `fetch` or `Context7`;
d. Kiro's built-in `web_fetch` (http and https) or `web_search`.

Everything else is refused: `my_apps/Workshop/examples/`, a path under `tools/` or `parts/` whose pack folder does not
exist yet (the Workshop makes pack folders, N9), the Workshop's own files (`workshop.json`, `shelf.json`,
`print_log.csv`, `photos/`, `state.json`, the code), `packs/` and the rest of the repository. What goes into a
`catalogue/` entry is checked by the repository's existing guard hooks, not here (Requirement 18.15).

The answer is always one-time: the `allow_once` option, else the `reject_once` option, else `cancelled`. It never
chooses an "always" option and never carries `_meta`. Standard library only.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from workshop_paths import WorkshopPaths, pack_kind

Resolver = Callable[[str], str]

SUFFIX = " You can do it in Kiro's own window."
RESOURCE_SHOWN_MAX = 500
WEB_RESOURCE_MAX = 2048

#: A Pack's own check files, in lower case: only the Check_Command writes them (Requirement 18.3 a).
CHECK_FILES = frozenset({"report.txt", "part.stl", "part_not_ok.stl", "preview.html"})
_FORBIDDEN_COMMAND_CHARS = frozenset("&|;<>`$%^")
_DEVICE_NAMES = frozenset(
    {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}
)
_SCHEME_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]+:")
_SHORT_NAME_RE = re.compile(r"~[0-9]")

WRITE_REFUSED_TEXT = (
    "from here Kiro may save only inside an existing tool's or spare part's folder or in catalogue/, and never the "
    "check's own files, the history or the examples."
)


@dataclass(frozen=True)
class PermissionDecision:
    """The result of `decide`.

    `answer` is the JSON-RPC `result` to send. `summary` is one line in plain words. `reason` is a code that the
    Workshop_Log may record (never the resource). `capability` is a short, sanitised label for the log. `check_pack`
    is the Pack's name when the decision allows a Check_Command on it, so the Chat_Bridge can tell the AutoChecker.
    """

    allowed: bool
    answer: dict[str, Any]
    summary: str
    reason: str
    capability: str
    check_pack: str | None = None


class _Unreadable(Exception):
    """The request's structured fields are missing, mistyped or contradictory."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class _Request:
    options: tuple[Mapping[str, Any], ...]
    capability: str
    resources: tuple[str, ...]
    triggering: tuple[str, ...] | None
    mcp_server: str | None
    mcp_tool: str | None
    has_mcp_block: bool


# --- Small helpers -----------------------------------------------------------------------------------------------


def _has_control(text: str) -> bool:
    return any(ord(c) < 0x20 or ord(c) == 0x7F for c in text)


def _label(value: object) -> str:
    if not isinstance(value, str):
        return "unknown"
    cleaned = re.sub(r"[^A-Za-z0-9_]", "?", value)[:32]
    return cleaned or "unknown"


def _shown(value: str, root: str | None = None) -> str:
    """A resource as shown to the person: control characters blanked, repository-relative when inside, cut at 500."""
    text = "".join(" " if ord(c) < 0x20 or ord(c) == 0x7F else c for c in value)
    if root is not None and os.path.isabs(text):
        try:
            rel = os.path.relpath(text, root)
        except ValueError:
            rel = None
        if rel is not None and not rel.startswith("..") and not os.path.isabs(rel):
            text = rel.replace("\\", "/")
    if len(text) > RESOURCE_SHOWN_MAX:
        text = text[:RESOURCE_SHOWN_MAX] + "…"
    return text


def _shown_all(values: Sequence[str], root: str | None) -> str:
    return ", ".join(_shown(v, root) for v in values)


def _well_formed_options(options: object) -> list[Mapping[str, Any]] | None:
    if not isinstance(options, list):
        return None
    result: list[Mapping[str, Any]] = []
    for option in options:
        if not isinstance(option, dict):
            return None
        if not isinstance(option.get("optionId"), str) or not isinstance(option.get("kind"), str):
            return None
        result.append(option)
    return result


def _first_of_kind(options: object, kind: str) -> str | None:
    if not isinstance(options, list):
        return None
    for option in options:
        if (
            isinstance(option, dict)
            and option.get("kind") == kind
            and isinstance(option.get("optionId"), str)
        ):
            return str(option["optionId"])
    return None


def _selected(option_id: str) -> dict[str, Any]:
    return {"outcome": {"outcome": "selected", "optionId": option_id}}


def _cancelled() -> dict[str, Any]:
    return {"outcome": {"outcome": "cancelled"}}


def _refuse_answer(options: object) -> dict[str, Any]:
    reject = _first_of_kind(options, "reject_once")
    return _selected(reject) if reject is not None else _cancelled()


def _resources(value: object) -> tuple[str, ...] | None:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
        return tuple(value)
    return None


def _norm(path: str) -> str:
    return os.path.normcase(path)


# --- Step 1: read the request ------------------------------------------------------------------------------------


def _read_request(params: object, paths: WorkshopPaths, resolve: Resolver) -> _Request:
    if not isinstance(params, dict):
        raise _Unreadable("unreadable")
    options = _well_formed_options(params.get("options"))
    if options is None:
        raise _Unreadable("unreadable")
    meta = params.get("_meta")
    kiro = meta.get("kiro") if isinstance(meta, dict) else None
    if not isinstance(kiro, dict):
        raise _Unreadable("unreadable")

    consent = kiro.get("consent")
    has_mcp_block = "mcpTool" in kiro and kiro["mcpTool"] is not None
    server: str | None = None
    tool: str | None = None
    if has_mcp_block:
        block = kiro["mcpTool"]
        identity = block.get("identity") if isinstance(block, dict) else None
        version = block.get("version") if isinstance(block, dict) else None
        if not isinstance(block, dict) or type(version) is not int or version != 1 or not isinstance(identity, dict):
            raise _Unreadable("unreadable")
        server_name = identity.get("serverName")
        tool_name = identity.get("toolName")
        if not isinstance(server_name, str) or not server_name or not isinstance(tool_name, str) or not tool_name:
            raise _Unreadable("unreadable")
        server, tool = server_name, tool_name
        consent_capability = consent.get("capability") if isinstance(consent, dict) else None
        if (
            server == "remote"
            and tool in ("web_search", "web_fetch")
            and consent_capability == tool
        ):
            # Kiro's own web tools carry an mcpTool block (server "remote") next to their own capability.
            has_mcp_block = False
            server = tool = None
        elif consent is not None and consent_capability != "mcp":
            raise _Unreadable("contradictory")
        else:
            capability = "mcp"
    if not has_mcp_block:
        if not isinstance(consent, dict) or not isinstance(consent.get("capability"), str):
            raise _Unreadable("unreadable")
        capability = str(consent["capability"])

    resources: tuple[str, ...] = ()
    triggering: tuple[str, ...] | None = None
    if isinstance(consent, dict):
        root_value = consent.get("workspaceRoot")
        if root_value is not None:
            if not isinstance(root_value, str) or not root_value or _has_control(root_value):
                raise _Unreadable("workspace_root")
            candidate = root_value if os.path.isabs(root_value) else os.path.join(str(paths.root), root_value)
            try:
                same = _norm(resolve(candidate)) == _norm(resolve(str(paths.root)))
            except (OSError, ValueError):
                same = False
            if not same:
                raise _Unreadable("workspace_root")
        trig_value = consent.get("triggeringResource")
        if trig_value is not None:
            triggering = _resources(trig_value)
            if triggering is None:
                raise _Unreadable("unreadable")
        if not has_mcp_block:
            found = _resources(consent.get("resource"))
            if found is None:
                raise _Unreadable("unreadable")
            resources = found
    return _Request(
        options=tuple(options),
        capability=capability,
        resources=resources,
        triggering=triggering,
        mcp_server=server,
        mcp_tool=tool,
        has_mcp_block=has_mcp_block,
    )


# --- Path text rules shared by the write rule and the command rule -------------------------------------------------


def _path_text_ok(text: str) -> bool:
    """Refuse the text forms that could reach another place: control characters, shares, URIs, streams, Windows names."""
    if not text or _has_control(text):
        return False
    if text.startswith(("\\\\", "//")):
        return False
    if _SCHEME_RE.match(text):
        return False
    colon = text.find(":")
    if colon != -1 and not (colon == 1 and text[0].isalpha() and text.count(":") == 1):
        return False
    for segment in re.split(r"[\\/]", text):
        if segment in ("", ".", ".."):
            continue
        if segment.endswith((".", " ")):
            return False
        stem = segment.split(".", 1)[0].rstrip(" ").lower()
        if stem in _DEVICE_NAMES:
            return False
        if _SHORT_NAME_RE.search(segment):
            return False
    return True


def _absolute(text: str, paths: WorkshopPaths) -> str:
    return text if os.path.isabs(text) else os.path.join(str(paths.root), text)


def _below(real_path: str, real_base: str) -> list[str] | None:
    """The path segments below `real_base` (their own letter case), or None when the path is not strictly inside it."""
    try:
        path_n, base_n = _norm(real_path), _norm(real_base)
        if os.path.commonpath([path_n, base_n]) != base_n or path_n == base_n:
            return None
        rel = os.path.relpath(real_path, real_base)
    except ValueError:
        return None
    return [part for part in rel.split(os.sep) if part]


def _pack_folder_ok(real_base: str, name: str, kind: str) -> bool:
    """True when `name` is a Pack name of `kind` and a folder of that name exists directly inside `real_base`."""
    return pack_kind(name) == kind and os.path.isdir(os.path.join(real_base, name))


def write_refusal(resource: str, paths: WorkshopPaths, resolve: Resolver = os.path.realpath) -> str | None:
    """None when a write to `resource` is allowed, otherwise the reason code of the refusal."""
    if not _path_text_ok(resource):
        return "write_unsafe"
    try:
        real = resolve(_absolute(resource, paths))
        real_tools = resolve(str(paths.tools))
        real_parts = resolve(str(paths.parts))
        real_catalogue = resolve(str(paths.catalogue))
    except (OSError, ValueError):
        return "write_unsafe"
    for base, kind in ((real_tools, "tool"), (real_parts, "part")):
        below = _below(real, base)
        if below is None:
            continue
        if len(below) < 2:
            return "write_outside"  # a pack folder itself, or a file directly in tools/ or parts/
        if not _pack_folder_ok(base, below[0], kind):
            return "write_no_pack"  # no such pack folder: the Workshop makes pack folders, not Kiro (N9)
        if below[1].lower() == "history":
            return "write_protected"
        if len(below) == 2 and below[1].lower() in CHECK_FILES:
            return "write_protected"
        return None
    if _below(real, real_catalogue) is not None:
        return None
    return "write_outside"


# --- The command rule --------------------------------------------------------------------------------------------


def _split_command(command: str) -> list[str] | None:
    if _has_control(command.replace("\t", " ")) or any(c in _FORBIDDEN_COMMAND_CHARS for c in command):
        return None
    text = command.strip(" \t")
    quotes = text.count('"')
    if quotes == 0:
        return re.split(r"[ \t]+", text) if text else None
    if quotes != 2:
        return None
    first = text.index('"')
    last = text.rindex('"')
    if last - first < 2:
        return None
    if first > 0 and text[first - 1] not in " \t":
        return None
    if last < len(text) - 1 and text[last + 1] not in " \t":
        return None
    before = text[:first].strip(" \t")
    after = text[last + 1 :].strip(" \t")
    tokens = (re.split(r"[ \t]+", before) if before else []) + [text[first + 1 : last]]
    tokens += re.split(r"[ \t]+", after) if after else []
    return tokens


def _python_ok(token: str, paths: WorkshopPaths) -> bool:
    if token in ("python", "python3", "python.exe"):
        return True
    if not token or token.strip() != token:
        return False
    text = token.replace("\\", "/")
    root = str(paths.root)
    candidate = os.path.normpath(text if os.path.isabs(text) else os.path.join(root, text))
    allowed = (
        os.path.join(str(paths.venv), "Scripts", "python.exe"),
        os.path.join(str(paths.venv), "bin", "python"),
    )
    return _norm(candidate) in {_norm(os.path.normpath(a)) for a in allowed}


def command_key(
    command: str, paths: WorkshopPaths, resolve: Resolver = os.path.realpath
) -> tuple[str, ...] | None:
    """`("check", <pack>)` or `("blocks",)` for an allowed command, otherwise None.

    The check folder must resolve, links followed, to an existing Tool_Pack directly inside the real `tools/` or an
    existing Part_Pack directly inside the real `parts/`.
    """
    tokens = _split_command(command)
    if tokens is None or len(tokens) not in (4, 5):
        return None
    if tokens[1] != "-m" or tokens[2] != "shapein3d.parts":
        return None
    if not _python_ok(tokens[0], paths):
        return None
    if len(tokens) == 4:
        return ("blocks",) if tokens[3] == "blocks" else None
    if tokens[3] != "check":
        return None
    folder = tokens[4]
    if folder.endswith(("/", "\\")):
        folder = folder[:-1]
    if not _path_text_ok(folder):
        return None
    try:
        real = resolve(_absolute(folder, paths))
        real_tools = resolve(str(paths.tools))
        real_parts = resolve(str(paths.parts))
    except (OSError, ValueError):
        return None
    name = os.path.basename(real)
    kind = pack_kind(name)
    if kind is None or not os.path.isdir(real):
        return None
    expected = real_tools if kind == "tool" else real_parts
    if _norm(os.path.dirname(real)) != _norm(expected):
        return None
    return ("check", name)


# --- The web rule ------------------------------------------------------------------------------------------------


def web_refusal(capability: str, resources: Sequence[str]) -> bool:
    """True when the built-in web request must be refused."""
    for resource in resources:
        if capability == "web_search" and resource == "":
            continue  # observed: a web search names no resource
        if not 1 <= len(resource) <= WEB_RESOURCE_MAX or _has_control(resource):
            return True
        if capability == "web_fetch" and not resource.lower().startswith(("http://", "https://")):
            return True
    return False


# --- Step 2 and 3: decide and answer -----------------------------------------------------------------------------


def _decide_action(request: _Request, paths: WorkshopPaths, resolve: Resolver) -> tuple[bool, str, str, str | None]:
    """(allowed, reason, summary, check pack) for a request that was read without error."""
    root = str(paths.root)
    capability = request.capability

    if request.has_mcp_block:
        server = request.mcp_server or ""
        tool = request.mcp_tool or ""
        shown = _shown(tool)
        if server in ("fetch", "Context7"):
            return True, "mcp_ok", f"Kiro uses {_shown(server)} (tool: {shown})", None
        return (
            False,
            "mcp_server",
            f"Kiro asked to use {shown} of {_shown(server)}. The Workshop refused: from here Kiro may use only the "
            "fetch and Context7 servers." + SUFFIX,
            None,
        )

    resources = request.resources
    if capability == "fs_write":
        reasons = [write_refusal(r, paths, resolve) for r in resources]
        bad = [code for code in reasons if code is not None]
        if not bad:
            return True, "write_ok", f"Kiro saves {_shown_all(resources, root)}", None
        return (
            False,
            bad[0],
            f"Kiro asked to save {_shown_all(resources, root)}. The Workshop refused: {WRITE_REFUSED_TEXT}" + SUFFIX,
            None,
        )

    if capability == "shell":
        every = resources + (request.triggering or ())
        keys = {command_key(command, paths, resolve) for command in every}
        if None not in keys and len(keys) == 1:
            key = next(iter(keys))
            assert key is not None
            if key[0] == "check":
                return True, "check_ok", f"Kiro runs the check on {key[1]}", key[1]
            return True, "blocks_ok", "Kiro lists the building blocks (python -m shapein3d.parts blocks)", None
        return (
            False,
            "command_refused",
            f"Kiro asked to run: {_shown_all(resources, root)}. The Workshop refused: from here Kiro may run only "
            "python -m shapein3d.parts check <the folder of one tool or spare part> and "
            "python -m shapein3d.parts blocks." + SUFFIX,
            None,
        )

    if capability in ("web_fetch", "web_search"):
        if not web_refusal(capability, resources):
            if capability == "web_fetch":
                return True, "web_fetch_ok", f"Kiro reads a web page: {_shown_all(resources, None)}", None
            return (
                True,
                "web_search_ok",
                (
                    f"Kiro searches the web for: {_shown_all(resources, None)}"
                    if any(resources)
                    else "Kiro searches the web"
                ),
                None,
            )
        return (
            False,
            "web_refused",
            f"Kiro asked to use its own web tool for {_shown_all(resources, None)}. The Workshop refused: from here "
            "Kiro may read only http and https web pages." + SUFFIX,
            None,
        )

    if capability == "fs_read":
        return (
            False,
            "read_refused",
            f"Kiro asked to read {_shown_all(resources, root)}. The Workshop refused: Kiro reads this folder without "
            "asking; other places are not allowed from here." + SUFFIX,
            None,
        )

    return (
        False,
        "capability_refused",
        f"Kiro asked to use {_shown(capability)} for {_shown_all(resources, root)}. The Workshop refused: that is "
        "not one of the actions allowed from here." + SUFFIX,
        None,
    )


def decide(
    params: object, paths: WorkshopPaths, resolve: Resolver = os.path.realpath
) -> PermissionDecision:
    """Decide one Permission_Request. Pure: it reads only the structured fields and the repository's paths."""
    raw_options = params.get("options") if isinstance(params, dict) else None
    try:
        request = _read_request(params, paths, resolve)
    except _Unreadable as problem:
        return PermissionDecision(
            allowed=False,
            answer=_refuse_answer(raw_options),
            summary="Kiro asked for something the Workshop could not read, so the Workshop refused it." + SUFFIX,
            reason=problem.reason,
            capability="unknown",
        )

    capability_label = "mcp" if request.has_mcp_block else _label(request.capability)
    allowed, reason, summary, check_pack = _decide_action(request, paths, resolve)
    if allowed:
        allow_id = _first_of_kind(list(request.options), "allow_once")
        if allow_id is not None:
            return PermissionDecision(True, _selected(allow_id), summary, reason, capability_label, check_pack)
        return PermissionDecision(
            allowed=False,
            answer=_refuse_answer(list(request.options)),
            summary="Kiro asked for an action that the Workshop allows, but offered no one-time permission, so the "
            "Workshop refused it." + SUFFIX,
            reason="no_allow_once",
            capability=capability_label,
        )
    return PermissionDecision(False, _refuse_answer(list(request.options)), summary, reason, capability_label)
