"""Property 35: Mold & Magic imports only the allowed SDK names. Parsed with ``ast``, so files added later count too."""

from __future__ import annotations

import ast
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

STUDIO = Path(__file__).resolve().parents[1]
PARTS_NAMES = {"load_design", "build_design", "DesignError", "RULES", "Design", "BuildResult", "Problem"}
GEOMETRY_NAMES = {"measure_mesh"}


def sdk_violations(source: str) -> list[str]:
    """Every ``shapein3d`` import in ``source`` that is not one of the allowed names."""
    problems: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            problems += [f"import {a.name}" for a in node.names if a.name.split(".")[0] == "shapein3d"]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level or module.split(".")[0] != "shapein3d":
                continue
            allowed = {"shapein3d.parts": PARTS_NAMES, "shapein3d.geometry": GEOMETRY_NAMES}.get(module)
            if allowed is None:
                problems.append(f"from {module} import ...")
                continue
            for alias in node.names:
                if alias.name not in allowed or alias.name.startswith("_"):
                    problems.append(f"from {module} import {alias.name}")
    return problems


def studio_files() -> list[Path]:
    found = sorted(STUDIO.glob("studio_*.py"))
    main = STUDIO / "main.py"
    return [*found, main] if main.is_file() else found


def test_every_studio_file_imports_only_the_allowed_sdk_names() -> None:
    """**Property 35: Mold & Magic imports only the allowed SDK names**

    **Validates: Requirements 21.1, 22.13**
    """
    files = studio_files()
    assert len(files) >= 15
    for path in files:
        assert sdk_violations(path.read_text(encoding="utf-8")) == [], path.name


def test_the_files_do_use_the_sdk_through_the_allowed_names() -> None:
    """The check is not empty: the report module reads ``RULES`` and the worker imports the engine names."""
    assert sdk_violations((STUDIO / "studio_report.py").read_text(encoding="utf-8")) == []
    assert "from shapein3d.parts import RULES" in (STUDIO / "studio_report.py").read_text(encoding="utf-8")
    assert "measure_mesh" in (STUDIO / "studio_build_worker.py").read_text(encoding="utf-8")


_NAMES = st.sampled_from(sorted(PARTS_NAMES | GEOMETRY_NAMES | {"_report", "Check", "export_mesh", "compile_geometry"}))
_MODULES = st.sampled_from(
    ["shapein3d.parts", "shapein3d.geometry", "shapein3d.parts._report", "shapein3d._x", "shapein3d.exporters",
     "shapein3d", "os", "pathlib"]
)


@given(module=_MODULES, names=st.lists(_NAMES, min_size=1, max_size=3, unique=True))
def test_the_checker_flags_exactly_the_names_that_are_not_allowed(module: str, names: list[str]) -> None:
    """**Validates: Requirements 21.1, 22.13** (the checker itself)"""
    source = f"from {module} import {', '.join(names)}\n"
    got = sdk_violations(source)
    if module in ("os", "pathlib"):
        assert got == []
    elif module == "shapein3d.parts":
        assert len(got) == len([n for n in names if n not in PARTS_NAMES])
    elif module == "shapein3d.geometry":
        assert len(got) == len([n for n in names if n not in GEOMETRY_NAMES])
    else:
        assert got == [f"from {module} import ..."]


def test_plain_imports_of_the_sdk_are_flagged() -> None:
    assert sdk_violations("import shapein3d.parts\n") == ["import shapein3d.parts"]
    assert sdk_violations("def f():\n    from shapein3d.parts import _x\n") == ["from shapein3d.parts import _x"]
