"""The Live_Check harness: the real Mold & Magic server in this process, with a wire observer, for a run by hand.

Run it once from the repository root, as a background process (pytest does not collect it, its name has no
``test_`` prefix)::

    .venv\\Scripts\\python.exe my_apps\\MoldAndMagic\\tests\\live_check.py

It starts the real server on a free port with the real ``find_kiro_cli`` and the real Chat_Process start, prints the
address, and writes ``.venv/_logs/studio_live_check.log``: for every message in either direction the time, the method
or kind, the id and the structured fields (``_meta.kiro.consent``, ``_meta.kiro.mcpTool``, the option kinds, the answer
chosen, ``stopReason``, ``promptTurnSummaries``, the Autopilot values, the ``presetStores`` scopes and counts) and the
length of each text, never the text. ``--stand-in <scenario>`` runs the Chat_Stand_In on a temporary copy of the
repository instead (for the browser check of the Chat_Panel). Stop it with Ctrl+C or Mold & Magic's stop request.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
STUDIO_DIR = TESTS_DIR.parent
REPO_ROOT = STUDIO_DIR.parents[1]
for _folder in (str(TESTS_DIR), str(STUDIO_DIR)):
    if _folder not in sys.path:
        sys.path.insert(0, _folder)

LOG_NAME = "studio_live_check.log"
MAX_SHORT_TEXT = 40


def _scrub(value: Any) -> Any:
    """A structured value with every long string replaced by its length (so no text can pass through)."""
    if isinstance(value, str):
        return value if len(value) <= MAX_SHORT_TEXT else f"<{len(value)} characters>"
    if isinstance(value, dict):
        return {str(key): _scrub(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    return value


def _text_length(content: Any) -> int | None:
    if isinstance(content, dict) and isinstance(content.get("text"), str):
        return len(content["text"])
    return None


def _autopilot_values(options: Any) -> list[str]:
    values: list[str] = []
    if isinstance(options, list):
        for option in options:
            if isinstance(option, dict) and option.get("id") == "autopilot":
                values.append(str(option.get("currentValue")))
    return values


def _stores(meta: Any) -> list[dict[str, Any]] | None:
    kiro = meta.get("kiro") if isinstance(meta, dict) else None
    stores = kiro.get("presetStores") if isinstance(kiro, dict) else None
    if not isinstance(stores, list):
        return None
    found: list[dict[str, Any]] = []
    for store in stores:
        if not isinstance(store, dict):
            continue
        read = store.get("read")
        presets = read.get("presets") if isinstance(read, dict) else None
        found.append(
            {
                "scope": _scrub(store.get("scope")),
                "ok": bool(isinstance(read, dict) and read.get("ok") is True),
                "count": len(presets) if isinstance(presets, list) else None,
            }
        )
    return found


class LiveCheckObserver:
    """The Chat_Bridge's wire observer: one JSON line per message, with lengths in place of texts."""

    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self._clock = clock
        self._lock = threading.Lock()
        self._options: dict[str, list[str]] = {}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")

    def __call__(self, direction: str, message: dict[str, Any]) -> None:
        entry = self.describe(direction, message)
        with self._lock:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=True, sort_keys=True) + "\n")

    def describe(self, direction: str, message: dict[str, Any]) -> dict[str, Any]:
        method = message.get("method")
        rid = message.get("id")
        kind = "response" if method is None else "request" if rid is not None else "notification"
        entry: dict[str, Any] = {
            "time": datetime.fromtimestamp(self._clock(), tz=UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
            "dir": direction,
            "kind": kind,
            "method": method if isinstance(method, str) else None,
            "id": rid if isinstance(rid, (int, str)) else None,
        }
        params = message.get("params")
        if isinstance(params, dict):
            self._params(entry, params)
        result = message.get("result")
        if isinstance(result, dict):
            self._result(entry, result, rid)
        error = message.get("error")
        if isinstance(error, dict):
            text = error.get("message")
            entry["error"] = {"code": error.get("code"), "messageLength": len(text) if isinstance(text, str) else None}
        return {key: value for key, value in entry.items() if value is not None}

    def _params(self, entry: dict[str, Any], params: dict[str, Any]) -> None:
        prompt = params.get("prompt")
        if isinstance(prompt, list):
            entry["textLengths"] = [n for n in (_text_length(part) for part in prompt) if n is not None]
        meta = params.get("_meta")
        kiro = meta.get("kiro") if isinstance(meta, dict) else None
        if isinstance(kiro, dict):
            for key in ("consent", "mcpTool"):
                if key in kiro:
                    entry[key] = _scrub(kiro[key])
        options = params.get("options")
        if isinstance(options, list):
            kinds = [str(o.get("kind")) for o in options if isinstance(o, dict)]
            entry["optionKinds"] = kinds
            ids = [str(o.get("optionId")) for o in options if isinstance(o, dict)]
            if entry.get("id") is not None:
                self._options[str(entry["id"])] = [f"{i}={k}" for i, k in zip(ids, kinds, strict=False)]
        if isinstance(params.get("value"), str):
            entry["autopilotSet"] = params["value"]
        update = params.get("update")
        if isinstance(update, dict):
            self._update(entry, update)

    def _update(self, entry: dict[str, Any], update: dict[str, Any]) -> None:
        entry["update"] = update.get("sessionUpdate")
        length = _text_length(update.get("content"))
        if length is not None:
            entry["textLength"] = length
        values = _autopilot_values(update.get("configOptions"))
        if values:
            entry["autopilot"] = values
        meta = update.get("_meta")
        kiro = meta.get("kiro") if isinstance(meta, dict) else None
        if isinstance(kiro, dict):
            entry["kiroKind"] = _scrub(kiro.get("kind"))
            for key in ("turnId", "promptTurnSummaries", "session_usage", "sessionUsage"):
                if key in kiro:
                    entry[key] = _scrub(kiro[key])

    def _result(self, entry: dict[str, Any], result: dict[str, Any], rid: Any) -> None:
        if isinstance(result.get("stopReason"), str):
            entry["stopReason"] = result["stopReason"]
        values = _autopilot_values(result.get("configOptions"))
        if values:
            entry["autopilot"] = values
        stores = _stores(result.get("_meta"))
        if stores is not None:
            entry["presetStores"] = stores
        if isinstance(result.get("sessionId"), str):
            entry["sessionIdLength"] = len(result["sessionId"])
        outcome = result.get("outcome")
        if isinstance(outcome, dict):
            chosen = outcome.get("optionId")
            known = {pair.split("=", 1)[0]: pair.split("=", 1)[1] for pair in self._options.pop(str(rid), [])}
            entry["answer"] = {
                "outcome": _scrub(outcome.get("outcome")),
                "optionId": _scrub(chosen),
                "optionKind": known.get(str(chosen)),
            }


def _copy_repository(destination: Path) -> None:
    """A temporary copy of what Mold & Magic reads: the packs and the hooks, an empty catalogue, its own log folder."""
    shutil.copytree(REPO_ROOT / "packs", destination / "packs", ignore=shutil.ignore_patterns("history", "__pycache__"))
    hooks = REPO_ROOT / ".kiro" / "hooks"
    if hooks.is_dir():
        shutil.copytree(hooks, destination / ".kiro" / "hooks")
    (destination / "catalogue").mkdir()
    (destination / ".venv" / "_logs").mkdir(parents=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Mold & Magic with a wire observer for the Live_Check.")
    parser.add_argument("--stand-in", metavar="SCENARIO", help="use the Chat_Stand_In on a temporary copy of the repository")
    args = parser.parse_args(argv)

    from studio_app import StudioApp, attach_chat
    from studio_files import configure_log
    from studio_paths import StudioPaths
    from studio_server import create_server

    temp: tempfile.TemporaryDirectory[str] | None = None
    options: dict[str, Any] = {}
    if args.stand_in:
        from chat_harness import StandInStart, found_cli, scenario_path

        if not scenario_path(args.stand_in).is_file():
            print(f"There is no stand-in scenario called {args.stand_in}.")
            return 2
        temp = tempfile.TemporaryDirectory(prefix="studio_live_check_")
        root = Path(temp.name) / "repo"
        root.mkdir()
        _copy_repository(root)
        paths = StudioPaths.discover(root, assets=STUDIO_DIR / "Assets")
        options["start_process"] = StandInStart(args.stand_in, Path(temp.name) / "stand_in_transcript.jsonl")
        options["find_cli"] = found_cli
    else:
        paths = StudioPaths.discover(REPO_ROOT)

    log_path = REPO_ROOT / ".venv" / "_logs" / LOG_NAME
    observer = LiveCheckObserver(log_path)
    configure_log(paths.logs / "studio.log")
    app = StudioApp(paths)
    attach_chat(app, wire_observer=observer, **options)
    server = create_server(app, paths, ports=(0,))
    thread = threading.Thread(target=server.serve_forever, name="live-check-server", daemon=True)
    thread.start()
    app.start()
    print(f"Mold & Magic (Live_Check) is running at http://127.0.0.1:{server.port}/", flush=True)
    print(f"The wire log is {log_path}", flush=True)
    try:
        while thread.is_alive():
            thread.join(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
        if temp is not None:
            temp.cleanup()
    print("Mold & Magic (Live_Check) has stopped.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
