"""Saved_Permission_Rule finder (Requirement 18.9).

``find_saved_rules`` looks for rules that let Kiro act without asking, in three places: the ``presetStores`` of the
``session/new`` answer, ``.kiro/settings/mcp.json`` and the files directly in ``.kiro/agents/`` (at most 50). Files are
read only inside the repository, at most 1 MB each, through an injected reader. Nothing is written. The result holds
short codes only, never a rule's content.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from workshop_files import MAX_TEXT_BYTES, log_event, parse_strict_json, read_bounded

#: The one line the Chat_Panel shows when a rule is found (Requirement 18.9).
SAVED_RULES_LINE = "Kiro has saved permission rules the Workshop can't see"

MAX_AGENT_FILES = 50
MCP_RELATIVE = ".kiro/settings/mcp.json"
AGENTS_RELATIVE = ".kiro/agents"

#: Only these effects let Kiro act without asking; ``deny`` and ``ask`` make it stricter.
ALLOW_EFFECTS = frozenset({"allow", "evaluate"})

#: ``read_text(path) -> bytes | str``. The default reads at most 1 MB.
ReadText = Callable[[str], "bytes | str"]


@dataclass(frozen=True)
class SavedRules:
    """``found``: a readable source holds a rule. ``sources`` and ``unknown`` hold codes, never rule content."""

    found: bool
    sources: tuple[str, ...]
    unknown: tuple[str, ...]


def _default_read(path: str) -> bytes:
    return read_bounded(path, MAX_TEXT_BYTES)


def _inside(repo: str, path: str) -> bool:
    """True when ``path`` (links followed) lies inside ``repo`` (links followed)."""
    try:
        real_repo = os.path.realpath(repo)
        real_path = os.path.realpath(path)
        return os.path.commonpath([real_repo, real_path]) == real_repo
    except ValueError:
        return False


def _safe_code(value: object, fallback: str) -> str:
    """A short code from a store or server name: letters, digits, ``-``, ``_`` and ``.``, at most 40 characters."""
    if isinstance(value, str):
        cleaned = "".join(ch for ch in value if ch.isalnum() or ch in "-_.")[:40]
        if cleaned:
            return cleaned
    return fallback


def _holds_allow_effect(value: Any, depth: int = 0) -> bool:
    """True when an object with ``effect`` of ``allow`` or ``evaluate`` occurs anywhere inside ``value``."""
    if depth > 64:
        return False
    if isinstance(value, Mapping):
        effect = value.get("effect")
        if isinstance(effect, str) and effect in ALLOW_EFFECTS:
            return True
        return any(_holds_allow_effect(item, depth + 1) for item in value.values())
    if isinstance(value, list):
        return any(_holds_allow_effect(item, depth + 1) for item in value)
    return False


def _nonempty_list(value: object) -> bool:
    return isinstance(value, list) and len(value) > 0


def _check_presets(answer: object, sources: list[str], unknown: list[str]) -> None:
    result = answer.get("result") if isinstance(answer, Mapping) else None
    meta = result.get("_meta") if isinstance(result, Mapping) else None
    kiro = meta.get("kiro") if isinstance(meta, Mapping) else None
    stores = kiro.get("presetStores") if isinstance(kiro, Mapping) else None
    if not isinstance(stores, list):
        unknown.append("preset:missing")
        return
    for index, store in enumerate(stores):
        if not isinstance(store, Mapping):
            unknown.append(f"preset:{index}:type")
            continue
        code = _safe_code(store.get("id", store.get("name", store.get("scope"))), str(index))
        read = store.get("read")
        if not isinstance(read, Mapping) or read.get("ok") is not True:
            unknown.append(f"preset:{code}:not_read")
            continue
        presets = read.get("presets")
        rules = read.get("rules")
        has_rule = _nonempty_list(presets)
        if not has_rule and isinstance(rules, list):
            has_rule = any(
                isinstance(rule, Mapping) and isinstance(rule.get("effect"), str) and rule["effect"] in ALLOW_EFFECTS
                for rule in rules
            )
        if has_rule:
            sources.append(f"preset:{code}")


def _load_json(
    repo: str, relative: str, read_text: ReadText, unknown: list[str], missing_is_unknown: bool = False
) -> Any | None:
    """Read and parse one file inside the repository. ``None`` when missing or unusable (a code is added if unusable)."""
    path = os.path.join(repo, *relative.split("/"))
    if not _inside(repo, path):
        unknown.append(f"outside:{relative}")
        return None
    try:
        raw = read_text(path)
    except FileNotFoundError:
        if missing_is_unknown:
            unknown.append(f"missing:{relative}")
        return None
    except OSError:
        unknown.append(f"unreadable:{relative}")
        return None
    except Exception:  # noqa: BLE001 - an injected reader may raise anything; this never fails the start
        unknown.append(f"unreadable:{relative}")
        return None
    size = len(raw.encode("utf-8")) if isinstance(raw, str) else len(raw)
    if size > MAX_TEXT_BYTES:
        unknown.append(f"too_large:{relative}")
        return None
    try:
        return parse_strict_json(raw)
    except ValueError:
        unknown.append(f"not_json:{relative}")
        return None


def _check_mcp(repo: str, read_text: ReadText, sources: list[str], unknown: list[str]) -> None:
    data = _load_json(repo, MCP_RELATIVE, read_text, unknown)
    if data is None:
        return
    servers = data.get("mcpServers") if isinstance(data, Mapping) else None
    if not isinstance(servers, Mapping):
        unknown.append(f"shape:{MCP_RELATIVE}")
        return
    for name, server in servers.items():
        if not isinstance(server, Mapping) or server.get("disabled") is True:
            continue
        if _nonempty_list(server.get("autoApprove")):
            sources.append(f"mcp:{MCP_RELATIVE}:{_safe_code(name, '?')}")


def _agent_has_rule(profile: Mapping[str, Any]) -> bool:
    if _nonempty_list(profile.get("allowedTools")):
        return True
    if _nonempty_list(profile.get("policies")):
        return True
    return _holds_allow_effect(profile.get("permissions"))


def _check_agents(repo: str, read_text: ReadText, sources: list[str], unknown: list[str]) -> None:
    folder = os.path.join(repo, *AGENTS_RELATIVE.split("/"))
    if not _inside(repo, folder):
        unknown.append(f"outside:{AGENTS_RELATIVE}")
        return
    try:
        with os.scandir(folder) as entries:
            names = sorted(e.name for e in entries if e.name.lower().endswith(".json") and e.is_file())
    except FileNotFoundError:
        return
    except OSError:
        unknown.append(f"unreadable:{AGENTS_RELATIVE}")
        return
    if len(names) > MAX_AGENT_FILES:
        unknown.append(f"too_many:{AGENTS_RELATIVE}")
        names = names[:MAX_AGENT_FILES]
    for name in names:
        relative = f"{AGENTS_RELATIVE}/{name}"
        data = _load_json(repo, relative, read_text, unknown)
        if data is None:
            continue
        if not isinstance(data, Mapping):
            unknown.append(f"shape:{relative}")
            continue
        if _agent_has_rule(data):
            sources.append(f"agent:{relative}")


def find_saved_rules(answer: object, repo: str | os.PathLike[str], read_text: ReadText | None = None) -> SavedRules:
    """Find rules in ``answer`` (the ``session/new`` answer) and in the repository's Kiro settings files.

    Never raises. A source that cannot be told adds a code to ``unknown`` and nothing to ``found``.
    """
    reader: ReadText = read_text if read_text is not None else _default_read
    repo_text = os.fspath(repo)
    sources: list[str] = []
    unknown: list[str] = []
    try:
        _check_presets(answer, sources, unknown)
        _check_mcp(repo_text, reader, sources, unknown)
        _check_agents(repo_text, reader, sources, unknown)
    except Exception:  # noqa: BLE001 - finding rules never fails the start
        unknown.append("finder:error")
    result = SavedRules(found=bool(sources), sources=tuple(sources), unknown=tuple(unknown))
    log_event("saved_rules", found=result.found, sources=len(result.sources), unknown=",".join(result.unknown) or "none")
    return result
