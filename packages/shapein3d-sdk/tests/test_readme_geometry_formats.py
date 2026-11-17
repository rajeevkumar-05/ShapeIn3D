"""The README sections "Measurements" and "Reading mesh files" must describe the code accurately."""

import re
import unittest
from pathlib import Path
from typing import Any

from shapein3d.geometry import MeshReadErrorCode, MeshReadLimits

README = Path(__file__).resolve().parent.parent / "README.md"


def section(title: str) -> str:
    text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index("\n## " + title + "\n")
    return text[start : text.index("\n## ", start + 1)]


class ReadmeGeometryFormatsTests(unittest.TestCase):
    def run_example(self, title: str) -> dict[str, Any]:
        blocks = re.findall(r"```python\n(.*?)```", section(title), flags=re.DOTALL)
        self.assertEqual(len(blocks), 1)
        namespace: dict[str, Any] = {"__name__": "readme_example"}
        exec(compile(blocks[0], f"README {title} block", "exec"), namespace)
        return namespace

    def test_the_measurements_example_runs(self) -> None:
        self.assertEqual(self.run_example("Measurements")["measurements"].signed_volume, 30000.0)

    def test_the_reading_example_runs(self) -> None:
        self.assertEqual(self.run_example("Reading mesh files")["code"], MeshReadErrorCode.MALFORMED_DATA)

    def test_the_error_code_table_is_the_enum(self) -> None:
        table = section("Reading mesh files").split("| `MeshReadErrorCode` |")[1]
        documented = re.findall(r"^\| `([a-z_]+)` \|", table, flags=re.MULTILINE)
        self.assertEqual(documented, [code.value for code in MeshReadErrorCode])

    def test_the_documented_default_limits_are_the_defaults(self) -> None:
        limits = MeshReadLimits()
        text = section("Reading mesh files")
        self.assertIn(f"`max_input_bytes` {limits.max_input_bytes // (1024 * 1024)} MiB", text)
        self.assertIn(f"`max_vertices` {limits.max_vertices:,}", text)
        self.assertIn(f"`max_faces` {limits.max_faces:,}", text)
        self.assertIn(f"`max_polygon_vertices` {limits.max_polygon_vertices} by default", text)

    def test_the_measurement_fields_are_documented(self) -> None:
        from shapein3d.geometry import MeshMeasurements

        text = section("Measurements")
        for name in MeshMeasurements.model_fields:
            if name not in ("unit", "vertex_count", "face_count"):
                self.assertIn(f"`{name}`", text, name)


if __name__ == "__main__":
    unittest.main()
