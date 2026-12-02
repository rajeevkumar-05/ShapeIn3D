"""What BenchKeeper's Python files import (Requirements 16.1, 16.2, 16.8, 19.10).

Parsed with ``ast`` over every BenchKeeper Python file, the tests included, so files added later count too:

* from ``shapein3d`` only the names in ``shapein3d.parts.__all__`` and ``shapein3d.geometry.measure_mesh``;
* no module whose name starts with ``_``;
* nothing from ``my_apps/MoldAndMagic`` (no ``studio_*`` module, no ``my_apps`` import);
* no AI vendor or model name in any BenchKeeper code file.
"""

from __future__ import annotations

import ast
import importlib
import re
from pathlib import Path

import pytest
from conftest import WORKSHOP_DIR

PARTS_MODULE = "shapein3d.parts"
GEOMETRY_MODULE = "shapein3d.geometry"
GEOMETRY_NAMES = frozenset({"measure_mesh"})
SKIPPED_FOLDERS = {"__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache", ".hypothesis"}
CODE_SUFFIXES = {".py", ".js", ".mjs", ".html", ".css"}

# Written with one letter in brackets, so that this file does not contain the names it looks for.
VENDOR_NAMES = re.compile(
    r"\b(?:anthrop[i]c|cl[a]ude|s[o]nnet|[o]pus|h[a]iku|[o]penai|chat[g]pt|[g]pt-?[0-9]|[g]emini|[c]opilot|[c]odex|"
    r"[l]lama|[m]istral|[d]eepseek|[w]indsurf|[b]ard)\b",
    re.IGNORECASE,
)


def parts_names() -> frozenset[str]:
    module = importlib.import_module(PARTS_MODULE)
    return frozenset(module.__all__)


def workshop_files(suffixes: set[str]) -> list[Path]:
    found = [
        path
        for path in WORKSHOP_DIR.rglob("*")
        if path.is_file()
        and path.suffix in suffixes
        and not SKIPPED_FOLDERS.intersection(path.relative_to(WORKSHOP_DIR).parts)
    ]
    return sorted(found)


def _bad_module(module: str) -> str | None:
    """Why a module name is refused, or None."""
    parts = module.split(".")
    if any(part.startswith("_") and part != "__future__" for part in parts):
        return "a module whose name starts with _"
    if parts[0].lower().startswith("studio") or "my_apps" in parts:
        return "something from my_apps/MoldAndMagic"
    return None


def import_violations(source: str, allowed_parts: frozenset[str]) -> list[str]:
    """Every import in ``source`` that breaks a rule above, as a short line."""
    problems: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                reason = _bad_module(alias.name)
                if reason is None and alias.name.split(".")[0] == "shapein3d":
                    reason = "an SDK module imported as a whole"
                if reason is not None:
                    problems.append(f"import {alias.name}: {reason}")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            reason = _bad_module(module) if module else None
            if reason is not None:
                problems.append(f"from {module} import ...: {reason}")
                continue
            if module.split(".")[0] != "shapein3d":
                if module == "" and any(_bad_module(alias.name) for alias in node.names):
                    problems.append(f"from {'.' * node.level} import {[a.name for a in node.names]}: a refused module")
                continue
            allowed = {PARTS_MODULE: allowed_parts, GEOMETRY_MODULE: GEOMETRY_NAMES}.get(module)
            if allowed is None:
                problems.append(f"from {module} import ...: not an allowed SDK module")
                continue
            for alias in node.names:
                if alias.name not in allowed or alias.name.startswith("_"):
                    problems.append(f"from {module} import {alias.name}: not an allowed name")
        elif isinstance(node, ast.Call):
            callee = node.func
            name = callee.attr if isinstance(callee, ast.Attribute) else getattr(callee, "id", "")
            if name in ("import_module", "__import__") and node.args:
                first = node.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    reason = _bad_module(first.value)
                    if reason is None and first.value.split(".")[0] == "shapein3d":
                        reason = "an SDK module imported by name"
                    if reason is not None:
                        problems.append(f"{name}({first.value!r}): {reason}")
    return problems


def test_the_scan_covers_the_workshops_python_files() -> None:
    names = {path.name for path in workshop_files({".py"})}
    assert {"main.py", "workshop_server.py", "workshop_launcher.py", "conftest.py", "test_workshop_imports.py"} <= names


def test_every_workshop_python_file_imports_only_what_is_allowed() -> None:
    allowed = parts_names()
    assert allowed, "shapein3d.parts.__all__ is empty"
    for path in workshop_files({".py"}):
        found = import_violations(path.read_text(encoding="utf-8"), allowed)
        assert found == [], f"{path.relative_to(WORKSHOP_DIR)}: {found}"


def test_no_workshop_code_file_names_an_ai_vendor_or_model() -> None:
    for path in workshop_files(CODE_SUFFIXES):
        text = path.read_text(encoding="utf-8")
        match = VENDOR_NAMES.search(text)
        assert match is None, f"{path.relative_to(WORKSHOP_DIR)} names {match.group(0) if match else ''}"


# --- The checker itself ----------------------------------------------------------------------------------------------

PARTS = frozenset({"load_design", "build_design", "RULES"})


@pytest.mark.parametrize(
    "source",
    [
        "from shapein3d.parts import load_design, RULES\n",
        "from shapein3d.geometry import measure_mesh\n",
        "from __future__ import annotations\nimport os\nfrom pathlib import Path\n",
        "from workshop_files import atomic_write\n",
        "import importlib\nimportlib.import_module(name)\n",
    ],
)
def test_the_checker_accepts_the_allowed_imports(source: str) -> None:
    assert import_violations(source, PARTS) == []


@pytest.mark.parametrize(
    "source",
    [
        "from shapein3d.parts import Other\n",
        "from shapein3d.parts import *\n",
        "from shapein3d.parts import _private\n",
        "from shapein3d.parts._report import x\n",
        "from shapein3d.geometry import Mesh3D\n",
        "from shapein3d.compiler import BoxNode\n",
        "import shapein3d.parts\n",
        "import shapein3d\n",
        "import _thread\n",
        "from os import _exit\nfrom _io import x\n",
        "import studio_files\n",
        "from studio_paths import StudioPaths\n",
        "from my_apps.MoldAndMagic import studio_files\n",
        "import my_apps.MoldAndMagic.main\n",
        "from my_apps import MoldAndMagic\n",
        "import importlib\nimportlib.import_module('studio_app')\n",
        "import importlib\nimportlib.import_module('shapein3d.exporters')\n",
    ],
)
def test_the_checker_flags_what_is_not_allowed(source: str) -> None:
    assert import_violations(source, PARTS) != []


def test_the_vendor_pattern_finds_names_and_leaves_ordinary_words() -> None:
    for text in ("Anthrop" + "ic", "a Cla" + "ude model", "Open" + "AI", "GP" + "T-4", "Gem" + "ini"):
        assert VENDOR_NAMES.search(text), text
    for text in ("Kiro", "the cursor", "gptx", "magnum", "a haikus"):
        assert VENDOR_NAMES.search(text) is None, text
