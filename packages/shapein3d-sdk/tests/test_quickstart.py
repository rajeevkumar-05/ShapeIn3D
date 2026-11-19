"""The Quickstart (M017): the example runs with the base installation, and the README shows exactly its code.

The installed-package run (a fresh environment with the built wheel, ``python -I``, outside the source tree) is part of
``scripts/verify_distribution.py``; this test runs the same example against the environment under test.
"""

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent.parent
EXAMPLE = PACKAGE_DIR.parent.parent / "examples" / "quickstart" / "quickstart.py"
README = PACKAGE_DIR / "README.md"


def section() -> str:
    text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index("\n## Quickstart\n")
    return text[start : text.index("\n## ", start + 1)]


class QuickstartTests(unittest.TestCase):
    def test_the_example_runs_and_prints_the_documented_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            completed = subprocess.run(
                [sys.executable, "-W", "error", str(EXAMPLE), str(Path(directory) / "out")],
                capture_output=True, text=True, timeout=300, cwd=directory, check=False,
            )  # fmt: skip
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            documented = re.search(r"```text\n(.*?)```", section(), flags=re.DOTALL)
            assert documented is not None
            expected = [line.replace("quickstart-out/", "") for line in documented.group(1).splitlines()]
            got = [re.sub(r"\S*[\\/](plate|pin)\.stl", r"\1.stl", line) for line in completed.stdout.splitlines()]
            self.assertEqual(got, expected)
            for name in ("plate", "pin"):
                data = (Path(directory) / "out" / f"{name}.stl").read_bytes()
                self.assertEqual(len(data), 84 + 50 * int.from_bytes(data[80:84], "little"))  # binary STL framing

    def test_the_readme_shows_the_example_code(self) -> None:
        (block,) = re.findall(r"```python\n(.*?)```", section(), flags=re.DOTALL)
        code = EXAMPLE.read_text(encoding="utf-8").replace("\r\n", "\n").split('"""', 2)[2].lstrip("\n")
        self.assertEqual(block, code)

    def test_the_section_comes_before_the_reference_sections(self) -> None:
        text = README.read_text(encoding="utf-8")
        self.assertLess(text.index("\n## Status\n"), text.index("\n## Quickstart\n"))
        self.assertLess(text.index("\n## Quickstart\n"), text.index("\n## Contracts\n"))
        self.assertIn("not published on PyPI", section())


if __name__ == "__main__":
    unittest.main()
