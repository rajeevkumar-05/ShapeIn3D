"""The Chat_Stand_In: a small program that speaks the Chat_Process's newline-delimited JSON-RPC 2.0.

Standard library only, no socket. Its name does not start with ``test_``, so pytest does not collect it. The tests
start it in place of the Kiro_CLI; nothing here starts, imports or reaches the real program.

Environment:
  WORKSHOP_STAND_IN_SCENARIO    path of a scenario file in ``tests/chat_scenarios/``;
  WORKSHOP_STAND_IN_TRANSCRIPT  a file that gets, one JSON line each, the argv and working folder, then every message
                                the stand-in receives (and, for ``spawn_child``, the grandchild's pid).

A scenario is a list of rules ``{"on": <method>, "do": [<steps>], "nth": <optional>}``. A rule with ``nth`` applies
only to the nth message of that method (counted from 1). The first rule that applies runs its steps. A request
with no rule gets the JSON-RPC error -32601. Steps:

  {"reply": <result>}                  answer the request that triggered the rule
  {"error": {"code": .., "message": ..}}  answer it with an error
  {"send": <message>}                  send a notification or a request of the stand-in's own
  {"wait": <seconds>}                  sleep
  {"await": <method>}                  read messages until one with this method arrives
  {"raw": "<line>"}                    write this text as one line (an unreadable line)
  {"spawn_child": true}                start a grandchild that sleeps, and record its pid
  {"exit": <code>}                     end at once
  {"ignore_eof": true}                 keep running after the input closes

Anywhere in a reply or a sent message, ``{"$session": true}`` becomes the session id.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from typing import Any

SESSION_ID = "sess_stand-in-0001"
MAX_IDLE_AFTER_EOF_S = 60.0

_out_lock = threading.Lock()
_transcript_path = os.environ.get("WORKSHOP_STAND_IN_TRANSCRIPT", "")
_ignore_eof = False


def record(entry: dict[str, Any]) -> None:
    if not _transcript_path:
        return
    with _out_lock, open(_transcript_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, separators=(",", ":")) + "\n")


def write_line(text: str) -> None:
    with _out_lock:
        sys.stdout.write(text + "\n")
        sys.stdout.flush()


def write_message(message: dict[str, Any]) -> None:
    body = dict(message)
    body.setdefault("jsonrpc", "2.0")
    write_line(json.dumps(body, separators=(",", ":")))


def substitute(value: Any) -> Any:
    if isinstance(value, dict):
        if value == {"$session": True}:
            return SESSION_ID
        return {key: substitute(item) for key, item in value.items()}
    if isinstance(value, list):
        return [substitute(item) for item in value]
    return value


def read_message() -> dict[str, Any] | None:
    """The next message from the bridge, or None when its input closed."""
    while True:
        raw = sys.stdin.buffer.readline()
        if not raw:
            return None
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            continue
        try:
            message = json.loads(text)
        except ValueError:
            record({"received_unreadable": len(text)})
            continue
        record({"received": message})
        if isinstance(message, dict):
            return message


def on_eof() -> None:
    if _ignore_eof:
        deadline = time.monotonic() + MAX_IDLE_AFTER_EOF_S
        while time.monotonic() < deadline:
            time.sleep(0.2)
    sys.stdout.flush()
    os._exit(0)


class Stand:
    def __init__(self, rules: list[dict[str, Any]]) -> None:
        self.rules = rules
        self.counts: dict[str, int] = {}

    def handle(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        if not isinstance(method, str):
            return
        count = self.counts.get(method, 0) + 1
        self.counts[method] = count
        request_id = message.get("id")
        for rule in self.rules:
            if rule.get("on") == method and rule.get("nth", count) == count:
                self.run(rule.get("do", []), request_id)
                return
        if request_id is not None:
            write_message({"id": request_id, "error": {"code": -32601, "message": "Method not found"}})

    def run(self, steps: list[dict[str, Any]], request_id: Any) -> None:
        global _ignore_eof
        for step in steps:
            if "reply" in step:
                write_message({"id": request_id, "result": substitute(step["reply"])})
            elif "error" in step:
                write_message({"id": request_id, "error": substitute(step["error"])})
            elif "send" in step:
                write_message(substitute(step["send"]))
            elif "wait" in step:
                time.sleep(float(step["wait"]))
            elif "await" in step:
                self.await_method(str(step["await"]))
            elif "raw" in step:
                write_line(str(step["raw"]))
            elif "spawn_child" in step:
                child = subprocess.Popen(
                    [sys.executable, "-c", "import time; time.sleep(60)"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                record({"child_pid": child.pid})
            elif "exit" in step:
                sys.stdout.flush()
                os._exit(int(step["exit"]))
            elif "ignore_eof" in step:
                _ignore_eof = bool(step["ignore_eof"])

    def await_method(self, method: str) -> None:
        while True:
            message = read_message()
            if message is None:
                on_eof()
                return
            if message.get("method") == method:
                return
            self.handle(message)


def main() -> None:
    record({"argv": sys.argv[1:], "cwd": os.getcwd(), "pid": os.getpid()})
    scenario_path = os.environ.get("WORKSHOP_STAND_IN_SCENARIO", "")
    with open(scenario_path, encoding="utf-8") as handle:
        rules = json.load(handle)
    stand = Stand(rules)
    while True:
        message = read_message()
        if message is None:
            on_eof()
            return
        stand.handle(message)


if __name__ == "__main__":
    main()
