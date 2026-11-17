"""The README section "Verification" must describe the code accurately."""

import re
import unittest
from pathlib import Path
from typing import Any

from shapein3d.verification import CheckCode, FailureClass, NotRunReason, VerificationOutcome, VerificationReport
from shapein3d.verification.checks import integrity_checks
from shapein3d.geometry import tessellate_box

README = Path(__file__).resolve().parent.parent / "README.md"
TITLE = "## Verification"


def section() -> str:
    text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index("\n" + TITLE + "\n")
    return text[start : text.index("\n## ", start + 1)]


class ReadmeVerificationTests(unittest.TestCase):
    def test_the_example_runs(self) -> None:
        blocks = re.findall(r"```python\n(.*?)```", section(), flags=re.DOTALL)
        self.assertEqual(len(blocks), 1)
        namespace: dict[str, Any] = {"__name__": "readme_verification_example"}
        exec(compile(blocks[0], "README verification block", "exec"), namespace)
        self.assertIsInstance(namespace["report"], VerificationReport)
        self.assertEqual(namespace["report"].outcome, VerificationOutcome.VERIFIED)

    def test_the_check_table_lists_the_integrity_checks_in_report_order(self) -> None:
        table = section().split("### Checks")[1].split("\n### ")[0]
        rows = re.findall(r"^\| `([a-z_]+)` \| [^|]+ \| (yes|no) \|", table, flags=re.MULTILINE)
        produced = integrity_checks(tessellate_box(1, 1, 1))
        self.assertEqual([code for code, _ in rows], [c.code.value for c in produced])
        for code, advisory in rows:
            result = next(c for c in produced if c.code.value == code)
            self.assertEqual(advisory == "yes", result.severity.value == "warning", code)

    def test_every_dimension_code_is_named(self) -> None:
        text = section()
        for code in CheckCode:
            self.assertIn(f"`{code.value}`", text, code.value)

    def test_the_named_enumerations_exist(self) -> None:
        text = section()
        for value in [*(c.value for c in FailureClass)]:
            self.assertIn(f"`{value}`", text)
        self.assertIn("NotRunReason", text)
        self.assertTrue(NotRunReason.CHECK_DISABLED)

    def test_the_section_keeps_its_claims_honest(self) -> None:
        text = section()
        for needle in ("never reported as passed", "No review decision", "`incomplete`", "boundary passes"):
            self.assertIn(needle, text)

    def test_the_section_is_placed_after_the_executor(self) -> None:
        text = README.read_text(encoding="utf-8")
        self.assertLess(text.index("\n## Executing plans\n"), text.index("\n" + TITLE + "\n"))
        self.assertLess(text.index("\n" + TITLE + "\n"), text.index("\n## Installation\n"))


if __name__ == "__main__":
    unittest.main()
