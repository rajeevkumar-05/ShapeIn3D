"""The README section "Text instructions": its example runs and its tables match the code."""

import re
import unittest
from pathlib import Path
from typing import Any

from shapein3d.instructions import CATEGORIES, SHAPES, InstructionErrorCode

README = Path(__file__).resolve().parent.parent / "README.md"
TITLE = "## Text instructions"


def section() -> str:
    text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index("\n" + TITLE + "\n")
    return text[start : text.index("\n## ", start + 1)]


class ReadmeInstructionTests(unittest.TestCase):
    def test_the_example_runs(self) -> None:
        blocks = re.findall(r"```python\n(.*?)```", section(), flags=re.DOTALL)
        self.assertEqual(len(blocks), 1)
        namespace: dict[str, Any] = {"__name__": "readme_instructions_example"}
        exec(compile(blocks[0], "README instructions block", "exec"), namespace)
        self.assertTrue(namespace["generated"].ok)

    def test_the_shape_table_is_the_vocabulary(self) -> None:
        rows = re.findall(r"^\| `([a-z]+)` \| ", section().split("### Vocabulary")[1].split("| Action |")[0], flags=re.MULTILINE)
        self.assertEqual(tuple(rows), tuple(SHAPES))

    def test_the_diagnostic_table_lists_every_code_in_its_category(self) -> None:
        table = section().split("### Diagnostics")[1].split("\n### ")[0]
        documented: dict[str, str] = {}
        for category, codes in re.findall(r"^\| `([a-z]+)` \| ((?:`[a-z_]+`(?:, )?)+) \|", table, flags=re.MULTILINE):
            for code in re.findall(r"`([a-z_]+)`", codes):
                documented[code] = category
        self.assertEqual(documented, {code.value: CATEGORIES[code].value for code in InstructionErrorCode})


if __name__ == "__main__":
    unittest.main()
