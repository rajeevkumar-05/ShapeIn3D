"""Run mypy (configured in pyproject.toml) and compare its errors with the committed baseline.

Usage (from anywhere, in an environment with the ``images`` and ``geometry-mesh`` extras and mypy):

    python scripts/check_types.py            # check
    python scripts/check_types.py --update   # rewrite mypy-baseline.txt from the current errors

The baseline lists errors that existed when type checking was introduced (M013). An entry is the file,
the error code and the message, without the line number, so that unrelated edits that move code do not
change it; identical entries are counted. The check fails when:

- mypy reports an error that is not in the baseline (a new error), or reports an entry more often;
- a baseline entry no longer occurs (it was fixed: remove it with --update, so it cannot come back);
- mypy itself fails to run.

Only remove entries from the baseline. New code must type-check without one.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent.parent
BASELINE = PACKAGE_DIR / "mypy-baseline.txt"
ERROR = re.compile(r"^(?P<path>.+?):(?P<line>\d+): error: (?P<message>.*?)(?:  \[(?P<code>[a-z0-9-]+)\])?$")
HEADER = (
    "# mypy errors that existed before type checking was enforced (M013). Checked by scripts/check_types.py.\n"
    "# Format: <file>: [<code>] <message>. Remove entries as they are fixed; never add entries for new code.\n"
)


def run_mypy() -> tuple[int, list[str]]:
    completed = subprocess.run(
        [sys.executable, "-m", "mypy", "--no-pretty", "--no-error-summary", "--hide-error-context", "--show-error-codes"],
        cwd=PACKAGE_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    lines = (completed.stdout + completed.stderr).splitlines()
    return completed.returncode, lines


def entries(lines: list[str]) -> Counter[str]:
    found: Counter[str] = Counter()
    for line in lines:
        match = ERROR.match(line)
        if match is None:
            continue
        path = match["path"].replace("\\", "/")
        code = match["code"] or "no-code"
        found[f"{path}: [{code}] {match['message'].strip()}"] += 1
    return found


def read_baseline() -> Counter[str]:
    if not BASELINE.exists():
        return Counter()
    return Counter(
        line for line in BASELINE.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")
    )


def write_baseline(found: Counter[str]) -> None:
    body = "".join(f"{entry}\n" for entry in sorted(found.elements()))
    BASELINE.write_text(HEADER + body, encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--update", action="store_true", help="Rewrite the baseline from the current errors.")
    args = parser.parse_args()

    status, lines = run_mypy()
    found = entries(lines)
    if status not in (0, 1) or (status == 1 and not found):
        print("\n".join(lines))
        print(f"mypy did not run to completion (exit status {status})")
        return 2
    if args.update:
        write_baseline(found)
        print(f"wrote {BASELINE.name}: {sum(found.values())} entries")
        return 0

    baseline = read_baseline()
    new = found - baseline
    fixed = baseline - found
    if new:
        print(f"{sum(new.values())} new mypy error(s), not in {BASELINE.name}:")
        for line in lines:
            match = ERROR.match(line)
            if match is not None and entries([line]) & new:
                print(f"  {line}")
    if fixed:
        print(f"{sum(fixed.values())} baseline entr(y/ies) no longer reported; remove them with --update:")
        for entry in sorted(fixed.elements()):
            print(f"  {entry}")
    if new or fixed:
        return 1
    print(f"type check ok: no new errors ({sum(baseline.values())} baseline entries remain)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
