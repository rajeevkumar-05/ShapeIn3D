"""The README section "Geometry compiler" must describe the code accurately. Pure Python."""

import re
import unittest
from pathlib import Path
from typing import Any

from shapein3d.compiler import CATALOG, OPERATIONS, CompilerLimits, ExecutionPlan, compile_geometry

README = Path(__file__).resolve().parent.parent / "README.md"
TITLE = "## Geometry compiler"


def section() -> str:
    text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index("\n" + TITLE + "\n")
    return text[start : text.index("\n## ", start + 1)]


class ReadmeCompilerTests(unittest.TestCase):
    def test_the_example_runs(self) -> None:
        blocks = re.findall(r"```python\n(.*?)```", section(), flags=re.DOTALL)
        self.assertEqual(len(blocks), 1)
        namespace: dict[str, Any] = {"__name__": "readme_compiler_example"}
        exec(compile(blocks[0], "README compiler block", "exec"), namespace)
        self.assertIsInstance(namespace["plan"], ExecutionPlan)
        self.assertEqual(namespace["plan"], compile_geometry(namespace["document"]).plan_or_raise())

    def test_the_operation_table_matches_the_ir(self) -> None:
        rows = re.findall(r"^\| `([a-z_]+)` \| `([A-Za-z]+)` \|", section(), flags=re.MULTILINE)
        self.assertEqual(tuple(op for op, _ in rows), OPERATIONS)

    def test_the_diagnostic_table_is_the_catalog(self) -> None:
        documented: dict[str, tuple[str, str]] = {}
        for match in re.finditer(r"^\| (`[a-z_]+`(?:, `[a-z_]+`)*) \| `([a-z_]+)` \| (error|warning) \|$", section(), flags=re.MULTILINE):
            for code in re.findall(r"`([a-z_]+)`", match.group(1)):
                documented[code] = (match.group(2), match.group(3))
        expected = {code.value: (category.value, severity.value) for code, (category, severity, _) in CATALOG.items()}
        self.assertEqual(documented, expected)

    def test_the_limit_table_matches_the_defaults(self) -> None:
        table = section().split("### Limits")[1].split("\n### ")[0]
        documented: dict[str, float] = {}
        for names, defaults in re.findall(r"^\| ((?:`[a-z_]+`(?:, )?)+) \| ([0-9e.,+\- ]+) \|", table, flags=re.MULTILINE):
            fields = re.findall(r"`([a-z_]+)`", names)
            values = [v.strip() for v in defaults.split(", ")] if len(fields) > 1 else [defaults.strip()]
            self.assertEqual(len(fields), len(values), names)
            for field, value in zip(fields, values, strict=True):
                documented[field] = float(value.replace(",", ""))
        limits = CompilerLimits()
        self.assertEqual(set(documented), set(CompilerLimits.model_fields))
        for name, value in documented.items():
            with self.subTest(name=name):
                self.assertEqual(value, getattr(limits, name))

    def test_the_section_keeps_its_claims_honest(self) -> None:
        text = section()
        for needle in ("does not execute it", "cannot produce a finished 3D model yet", "does not detect semantic equivalence", "Not supported yet"):
            self.assertIn(needle, text)
        for claim in ("renders the model", "generates meshes", "executes the plan", "semantically equivalent graphs have the same digest"):
            self.assertNotIn(claim, text)

    def test_the_section_is_placed_after_mesh_repair(self) -> None:
        text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertLess(text.index("\n## Mesh repair\n"), text.index("\n" + TITLE + "\n"))
        self.assertLess(text.index("\n" + TITLE + "\n"), text.index("\n## Installation\n"))


if __name__ == "__main__":
    unittest.main()
