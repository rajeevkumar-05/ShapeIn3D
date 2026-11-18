"""The README section "Exporting meshes" must describe the code accurately."""

import re
import unittest
from pathlib import Path
from typing import Any

from shapein3d.contracts import ExportFormat
from shapein3d.exporters import MeshExportErrorCode
from shapein3d.exporters.export import SUPPORTED_FORMATS

README = Path(__file__).resolve().parent.parent / "README.md"
TITLE = "## Exporting meshes"


def section() -> str:
    text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index("\n" + TITLE + "\n")
    return text[start : text.index("\n## ", start + 1)]


class ReadmeExportersTests(unittest.TestCase):
    def test_the_example_runs(self) -> None:
        blocks = re.findall(r"```python\n(.*?)```", section(), flags=re.DOTALL)
        self.assertEqual(len(blocks), 1)
        namespace: dict[str, Any] = {"__name__": "readme_exporters_example"}
        exec(compile(blocks[0], "README exporters block", "exec"), namespace)
        self.assertTrue(namespace["result"].verified)

    def test_the_format_table_lists_every_supported_format(self) -> None:
        table = section().split("### Formats")[1].split("\n### ")[0]
        rows = re.findall(r"^\| `([A-Z]+)` \|", table, flags=re.MULTILINE)
        self.assertEqual(rows, [f.value for f in SUPPORTED_FORMATS])

    def test_every_error_code_the_section_names_exists(self) -> None:
        named = set(re.findall(r"`([a-z_]+)`", section())) & {c.value for c in MeshExportErrorCode}
        for code in ("empty_mesh", "invalid_mesh", "too_many_vertices", "too_many_faces", "output_too_large",
                     "value_out_of_range", "verification_failed", "sink_failed", "unsupported_format"):
            self.assertIn(code, named)

    def test_the_claims_stay_honest(self) -> None:
        text = section()
        for needle in ("opens no file", "metres", "axes_converted", "`STEP`", "unsupported_format"):
            self.assertIn(needle, text)
        self.assertIn(ExportFormat.STEP, ExportFormat)

    def test_the_section_is_placed_after_verification(self) -> None:
        text = README.read_text(encoding="utf-8")
        self.assertLess(text.index("\n## Verification\n"), text.index("\n" + TITLE + "\n"))
        self.assertLess(text.index("\n" + TITLE + "\n"), text.index("\n## Installation\n"))


if __name__ == "__main__":
    unittest.main()
