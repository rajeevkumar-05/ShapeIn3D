"""``python -m shapein3d.parts <command>``: list the building blocks and rules, or check a pack folder.

Commands
--------
``blocks [--json]``
    Every block and every rule, with its fields and one-line description, generated from ``BLOCKS`` and ``RULES``,
    so the list cannot disagree with what ``load_design`` accepts and ``check_design`` applies. ``--json`` prints
    the same as JSON: ``{"blocks": [...], "rules": [...]}``.
``check <folder> [--json]``
    Reads ``<folder>/design.json``, runs ``check_design`` and writes into the folder:

    - ``report.txt``: ``PASSES EVERY CHECK`` or ``FAILS: <n> findings``, then each finding on its own line, in plain
      words, with its measured and required values;
    - ``part.stl`` when the design passes, or ``part_NOT_OK.stl`` when parts were built but it fails: every built
      part merged, exported with ``shapein3d.exporters``. The other file is removed; with no part built, both are;
    - ``preview.html``: the parts and components in three.js, with the report's first line and the sizes.

    It prints the report and the files it wrote; with ``--json`` it prints the report as JSON instead. Each file is
    written to a temporary file in the folder and then moved into place. ``report.txt`` is removed first and written
    last, so it is there only when every other output of the same run was written.

Exit codes
----------
0: the design passes every check (``blocks`` always). 1: it fails. 2: the folder or its ``design.json`` is missing
or invalid, or an output cannot be written or removed: one line on stderr that starts with ``error:``, never a
traceback. A usage error (an unknown command, no folder) also exits with 2, after argparse's usage message.
"""

import argparse
import contextlib
import io
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from shapein3d.parts._blocks import BLOCKS
from shapein3d.parts._check import check_design
from shapein3d.parts._design import Design, load_design
from shapein3d.parts._preview import preview_html
from shapein3d.parts._problems import DesignError, Problem, ProblemCode
from shapein3d.parts._report import NOT_OK_FILE, PREVIEW_FILE, REPORT_FILE, STL_FILE, export_pack, report_json, report_lines
from shapein3d.parts._rules import RULES

PASSED, FAILED, ERROR = 0, 1, 2
"""The exit codes: the design passes, it fails, or the command could not run."""
DESIGN_FILE = "design.json"
SHOWN_PROBLEMS = 5
"""How many problems of an invalid design the one-line error lists."""


class _Stop(Exception):
    """An expected failure of a command. Its text is the line printed after ``error:``."""


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command and return its exit code; ``argv`` defaults to the command line. See the module documentation."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")  # a character the console cannot show must not stop the command
    arguments = _parser().parse_args(argv)
    try:
        if arguments.command == "blocks":
            print(json.dumps(blocks_json(), indent=2) if arguments.json else blocks_text().rstrip("\n"))
            return PASSED
        return _check(Path(arguments.folder), as_json=arguments.json)
    except _Stop as stop:
        print(f"error: {_one_line(str(stop))}", file=sys.stderr)
        return ERROR
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return 130


def blocks_text() -> str:
    """Every block and every rule with its fields and one-line description, as text, from ``BLOCKS`` and ``RULES``."""
    lines = ["Blocks (a join adds material, a cut removes it; each part is its joins minus its cuts):", ""]
    width = max(len(field.name) for block in BLOCKS for field in block.fields)
    for block in BLOCKS:
        lines.append(f"{block.name} ({block.kind}): {block.description}")
        for block_field in block.fields:
            default = block_field.default
            need = "required" if block_field.required else f"default {default}" if default is not None else "optional"
            lines.append(f"  {block_field.name:<{width}}  {block_field.value}, {need}. {block_field.description}")
        lines.append("")
    lines += ["Rules (check applies every rule, in this order; each finding names its rule):", ""]
    width = max(len(field.name) for rule in RULES for field in rule.fields)
    for rule in RULES:
        lines.append(f"{rule.name} ({rule.applies}): {rule.description}")
        for rule_field in rule.fields:
            need = "required" if rule_field.required else "optional"
            lines.append(f"  {rule_field.name:<{width}}  {rule_field.value}, {need}. {rule_field.description}")
        lines.append("")
    return "\n".join(lines)


def blocks_json() -> dict[str, list[dict[str, Any]]]:
    """``BLOCKS`` and ``RULES`` as JSON data."""
    return {"blocks": [block.model_dump(mode="json") for block in BLOCKS], "rules": [rule.model_dump(mode="json") for rule in RULES]}


# -- check ------------------------------------------------------------------------------------------------------


def _check(folder: Path, *, as_json: bool) -> int:
    design = _load(folder)
    report = check_design(design)
    export = export_pack(report)
    lines = report_lines(export.findings)
    page = preview_html(design, lines[0], report.build.parts, export.parts, export.components)

    _remove(folder / REPORT_FILE)  # written again last, once everything else is in place
    written: list[str] = [REPORT_FILE]
    if export.stl_name is not None and export.stl is not None:
        _write(folder / export.stl_name, export.stl)
        written.append(export.stl_name)
    removed = [name for name in (STL_FILE, NOT_OK_FILE) if name != export.stl_name and _remove(folder / name)]
    _write(folder / PREVIEW_FILE, page.encode("utf-8"))
    written.append(PREVIEW_FILE)
    _write(folder / REPORT_FILE, "".join(f"{line}\n" for line in lines).encode("utf-8"))

    if as_json:
        print(json.dumps(report_json(design, report, export, written, removed), indent=2))
    else:
        print("\n".join(lines))
        done = f"Wrote {_listed(written)} in {folder}."
        print(f"{done} Removed the old {_listed(removed)}." if removed else done)
    return PASSED if export.ok else FAILED


def _load(folder: Path) -> Design:
    path = folder / DESIGN_FILE
    try:
        if not folder.is_dir():
            raise _Stop(f'"{folder}" is not a folder' if folder.exists() else f'the folder "{folder}" does not exist')
        if not path.is_file():
            raise _Stop(f'the folder "{folder}" has no {DESIGN_FILE}')
    except (OSError, ValueError) as error:
        raise _Stop(f'cannot open the folder "{folder}": {_reason(error)}') from None
    try:
        return load_design(path)
    except DesignError as error:
        raise _Stop(_invalid(path, error.problems)) from None


def _invalid(path: Path, problems: Sequence[Problem]) -> str:
    """One line for a design that cannot be loaded: the file, then its first problems with where they are."""
    if len(problems) == 1 and problems[0].code is ProblemCode.UNREADABLE_FILE:
        return problems[0].text
    count = len(problems)
    listed = "; ".join(f"{problem.path}: {problem.text}" if problem.path else problem.text for problem in problems[:SHOWN_PROBLEMS])
    more = f"; and {count - SHOWN_PROBLEMS} more" if count > SHOWN_PROBLEMS else ""
    return f"{path} is not a valid design ({count} problem{'' if count == 1 else 's'}): {listed}{more}"


def _write(path: Path, data: bytes) -> None:
    """Write ``data`` to a temporary file next to ``path``, then move it into place."""
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    except OSError as error:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)
        raise _Stop(f"cannot write {path}: {_reason(error)}") from None


def _remove(path: Path) -> bool:
    """Remove the file ``path``; whether it was there."""
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    except OSError as error:
        raise _Stop(f"cannot remove {path}: {_reason(error)}") from None
    return True


# -- text -------------------------------------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m shapein3d.parts",
        description="List the building blocks and rules of shapein3d.parts, or check the design in a pack folder.",
        epilog="Exit codes: 0 passes, 1 fails, 2 the folder or design is missing or invalid.",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")
    blocks = commands.add_parser("blocks", help="print every block and every rule, with its fields")
    blocks.add_argument("--json", action="store_true", help="print the same as JSON")
    check = commands.add_parser(
        "check",
        help="check <folder>/design.json; write report.txt, part.stl or part_NOT_OK.stl, and preview.html",
        description="Check <folder>/design.json and write report.txt, part.stl (or part_NOT_OK.stl) and preview.html.",
    )
    check.add_argument("folder", help="the pack folder that holds design.json")
    check.add_argument("--json", action="store_true", help="also print the report as JSON")
    return parser


def _listed(names: Sequence[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _reason(error: Exception) -> str:
    return (error.strerror if isinstance(error, OSError) else None) or str(error)


def _one_line(text: str) -> str:
    return " ".join(text.split())
