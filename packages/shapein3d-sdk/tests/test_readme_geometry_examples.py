"""The code examples in the README section "3D geometry values" must run, and the convention must be documented.

The examples contain their own assertions, so executing them checks the documented behaviour.
"""

import re
import unittest
from pathlib import Path
from typing import Any

import shapein3d.contracts.spatial as spatial

SDK_ROOT = Path(__file__).resolve().parent.parent
README = SDK_ROOT / "README.md"
SECTION_TITLE = "## 3D geometry values"


def read_section() -> str:
    text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index(SECTION_TITLE)
    end = text.index("\n## ", start + 1)
    return text[start:end]


def python_blocks(section: str) -> list[str]:
    return re.findall(r"```python\n(.*?)```", section, flags=re.DOTALL)


class ReadmeExampleTests(unittest.TestCase):
    def test_the_section_has_the_documented_examples(self) -> None:
        blocks = python_blocks(read_section())
        self.assertEqual(len(blocks), 2)
        joined = "\n".join(blocks)
        for marker in (
            "# 1. A vector",
            "# 2. Create and compose transforms",
            "# 3. Transform a point",
            "# 4. A bounding box",
            "# 5. Dimensions and volume",
            "# 6. Reference a geometry asset",
        ):
            self.assertIn(marker, joined)

    def test_every_example_runs_in_a_fresh_namespace(self) -> None:
        for index, block in enumerate(python_blocks(read_section()), start=1):
            with self.subTest(block=index):
                namespace: dict[str, Any] = {"__name__": f"readme_example_{index}"}
                exec(compile(block, f"README block {index}", "exec"), namespace)

    def test_the_examples_import_only_the_public_contracts_module(self) -> None:
        for block in python_blocks(read_section()):
            imports = re.findall(r"^(?:from|import) ([\w.]+)", block, flags=re.MULTILINE)
            self.assertTrue(set(imports) <= {"math", "uuid", "shapein3d.contracts"}, imports)


class ConventionDocumentationTests(unittest.TestCase):
    """The convention must be stated explicitly, in the README and in the contract module."""

    REQUIRED_PHRASES = (
        "Right-handed",
        "+Z up",
        "+X right",
        "+Y forward",
        "Millimetres",
        "Radians",
        "Column vectors",
        "last column",
        "row-major",
        "applies `b` **first**",
        "Local to world",
        "(x, y, z, 1)",
        "(x, y, z, 0)",
        "separate system",
        "glTF/GLB",
        "STEP",
    )

    def test_the_readme_states_the_convention(self) -> None:
        section = read_section().replace("**+Z up**", "+Z up").replace("**", "").replace("+Z **up**", "+Z up")
        lowered = section.lower()
        for phrase in self.REQUIRED_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase.replace("**", "").lower(), lowered)

    def test_the_contract_module_states_the_convention(self) -> None:
        doc = spatial.__doc__ or ""
        for phrase in (
            "Right-handed",
            "+Z is up",
            "Millimetres",
            "Radians",
            "Column vectors",
            "last column",
            "row-major",
            "applies ``b`` first",
            "Local to world",
            "Adapters",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase.lower(), doc.lower().replace("**", ""))


if __name__ == "__main__":
    unittest.main()
