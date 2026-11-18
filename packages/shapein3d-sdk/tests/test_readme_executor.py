"""The README section "Executing plans" must describe the code accurately."""

import re
import unittest
from pathlib import Path
from typing import Any

from shapein3d.compiler import OPERATIONS
from shapein3d.executor import CATALOG, OPERATION_TABLE, ExecutionLimits, ExecutionResult

README = Path(__file__).resolve().parent.parent / "README.md"
TITLE = "## Executing plans"


def section() -> str:
    text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index("\n" + TITLE + "\n")
    return text[start : text.index("\n## ", start + 1)]


class ReadmeExecutorTests(unittest.TestCase):
    def test_the_example_runs(self) -> None:
        blocks = re.findall(r"```python\n(.*?)```", section(), flags=re.DOTALL)
        self.assertEqual(len(blocks), 1)
        namespace: dict[str, Any] = {"__name__": "readme_executor_example"}
        exec(compile(blocks[0], "README executor block", "exec"), namespace)
        self.assertIsInstance(namespace["result"], ExecutionResult)
        self.assertTrue(namespace["result"].ok)

    def test_the_operation_table_matches_the_code(self) -> None:
        rows = re.findall(r"^\| `([a-z_]+)` \| `(_[a-z_]+)` \|", section(), flags=re.MULTILINE)
        self.assertEqual(tuple(op for op, _ in rows), OPERATIONS)
        for op, function in rows:
            self.assertEqual(OPERATION_TABLE[op].__name__, function)

    def test_the_diagnostic_table_is_the_catalog(self) -> None:
        table = section().split("### Diagnostics")[1].split("\n### ")[0]
        documented = re.findall(r"^\| `([a-z_]+)` \|", table, flags=re.MULTILINE)
        self.assertEqual(documented, [code.value for code in CATALOG])

    def test_the_limit_table_matches_the_defaults(self) -> None:
        table = section().split("### Limits")[1].split("\n### ")[0]
        documented: dict[str, int] = {}
        for names, defaults in re.findall(r"^\| ((?:`[a-z_]+`(?:, )?)+) \| ([0-9,\- ]+) \|", table, flags=re.MULTILINE):
            fields = re.findall(r"`([a-z_]+)`", names)
            values = [int(v.replace(",", "")) for v in defaults.split(", ")]
            self.assertEqual(len(fields), len(values), names)
            documented.update(zip(fields, values, strict=True))
        limits = ExecutionLimits()
        self.assertEqual(set(documented), set(ExecutionLimits.model_fields))
        for name, value in documented.items():
            with self.subTest(name=name):
                self.assertEqual(value, getattr(limits, name))

    def test_the_section_keeps_its_claims_honest(self) -> None:
        text = section()
        for needle in ("never an approximation", "no mesh of an earlier step is returned", "Not supported yet", "inscribed"):
            self.assertIn(needle, text)

    def test_the_section_is_placed_after_the_compiler(self) -> None:
        text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertLess(text.index("\n## Geometry compiler\n"), text.index("\n" + TITLE + "\n"))
        self.assertLess(text.index("\n" + TITLE + "\n"), text.index("\n## Installation\n"))


if __name__ == "__main__":
    unittest.main()
