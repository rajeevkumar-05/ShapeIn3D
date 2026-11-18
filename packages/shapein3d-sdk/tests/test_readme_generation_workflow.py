"""The README section "Generation workflow" must describe the code accurately."""

import re
import unittest
from pathlib import Path
from typing import Any

from shapein3d.workflows import GenerationFailureCode, GenerationResult, GenerationStage

README = Path(__file__).resolve().parent.parent / "README.md"
TITLE = "## Generation workflow"


def section() -> str:
    text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index("\n" + TITLE + "\n")
    return text[start : text.index("\n## ", start + 1)]


class ReadmeGenerationWorkflowTests(unittest.TestCase):
    def test_the_example_runs(self) -> None:
        blocks = re.findall(r"```python\n(.*?)```", section(), flags=re.DOTALL)
        self.assertEqual(len(blocks), 1)
        namespace: dict[str, Any] = {"__name__": "readme_generation_example"}
        exec(compile(blocks[0], "README generation block", "exec"), namespace)
        self.assertIsInstance(namespace["result"], GenerationResult)
        self.assertTrue(namespace["result"].ok)

    def test_the_code_table_matches_the_code(self) -> None:
        rows = re.findall(r"^\| `(compile|execute|verify|export)` \| (.*) \|$", section(), flags=re.MULTILINE)
        self.assertEqual([stage for stage, _ in rows], [stage.value for stage in GenerationStage])
        documented = [code for _, codes in rows for code in re.findall(r"`([a-z_]+)`", codes)]
        self.assertEqual(documented, [code.value for code in GenerationFailureCode])


if __name__ == "__main__":
    unittest.main()
