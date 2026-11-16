"""The README section "Geometry integrity" must describe the code accurately. Pure Python."""

import re
import unittest
from pathlib import Path
from typing import Any

from shapein3d.geometry import (
    IndeterminateReason,
    IntegrityLimits,
    ReadinessProfile,
    ReadinessRequirement,
    TolerancePolicy,
)
from shapein3d.geometry.integrity import CATALOG, PROFILE_REQUIREMENTS

README = Path(__file__).resolve().parent.parent / "README.md"
TITLE = "## Geometry integrity"


def section() -> str:
    text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index(TITLE)
    return text[start : text.index("\n## ", start + 1)]


class ReadmeIntegrityTests(unittest.TestCase):
    def test_the_example_runs(self) -> None:
        blocks = re.findall(r"```python\n(.*?)```", section(), flags=re.DOTALL)
        self.assertEqual(len(blocks), 1)
        namespace: dict[str, Any] = {"__name__": "readme_integrity_example"}
        exec(compile(blocks[0], "README integrity block", "exec"), namespace)

    def test_the_findings_table_is_the_catalog(self) -> None:
        documented: dict[str, tuple[str, str]] = {}
        for match in re.finditer(r"^\| (.+?) \| (structural|topological|geometric) \| (info|warning|error) \|", section(), flags=re.MULTILINE):
            for code in re.findall(r"`([a-z_]+)`", match.group(1)):
                documented[code] = (match.group(2), match.group(3))
        expected = {code.value: (level.value, severity.value) for code, (level, severity) in CATALOG.items()}
        self.assertEqual(documented, expected)

    def test_the_readiness_table_names_every_profile_and_requirement(self) -> None:
        text = section()
        for profile in ReadinessProfile:
            self.assertIn(f"| `{profile.value}` |", text)
        # every requirement used by a profile is described in words in that profile's row
        words = {
            ReadinessRequirement.NO_DEGENERATE_TRIANGLES: "zero-area triangle",
            ReadinessRequirement.NO_DUPLICATE_FACES: "duplicate face",
            ReadinessRequirement.CLOSED_SURFACE: "closed surface",
            ReadinessRequirement.EDGE_MANIFOLD: "edge-manifold",
            ReadinessRequirement.CONSISTENT_ORIENTATION: "consistent orientation",
            ReadinessRequirement.POSITIVE_VOLUME: "positive volume",
            ReadinessRequirement.NO_SELF_CROSSING: "crossing",
        }
        self.assertEqual(set(words), set(ReadinessRequirement))
        for profile, requirements in PROFILE_REQUIREMENTS.items():
            row = next(line for line in text.splitlines() if line.startswith(f"| `{profile.value}` |"))
            for requirement in requirements:
                with self.subTest(profile=profile.value, requirement=requirement.value):
                    self.assertIn(words[requirement], row)
            if not requirements:
                self.assertIn("None", row)

    def test_the_limits_and_reasons_match_the_code(self) -> None:
        text = section()
        limits = IntegrityLimits()
        for name in ("max_faces", "max_pair_tests", "max_bbox_checks", "max_grid_entries", "max_vertex_checks"):
            self.assertIn(f"`{name}`", text)
            self.assertIn(name, IntegrityLimits.model_fields)
        self.assertIn(f"{limits.max_faces:,} faces", text)
        self.assertIn(f"{limits.max_pair_tests:,} pairs", text)
        for reason in IndeterminateReason:
            self.assertIn(f"`{reason.value}`", text)

    def test_the_tolerance_ranges_match_the_code(self) -> None:
        text = section()
        self.assertIsNone(TolerancePolicy().thin_triangle_ratio)
        self.assertIsNone(TolerancePolicy().coincident_vertex_ratio)
        self.assertIn("| 1e-12 to 0.5 |", text)
        self.assertIn("| 1e-12 to 0.1 |", text)
        TolerancePolicy(thin_triangle_ratio=1e-12)
        TolerancePolicy(thin_triangle_ratio=0.5)
        TolerancePolicy(coincident_vertex_ratio=0.1)

    def test_the_section_keeps_its_claims_honest(self) -> None:
        text = section()
        for needle in (
            "no single `is_valid` flag",
            "no tolerance",
            "never reports \"no intersections\"",
            "Not implemented",
            "This is not an industrial-grade geometry validator",
            "Limited",
        ):
            self.assertIn(needle, text)
        for claim in ("guarantees", "industrial-grade geometry validator is", "proves the result", "repairs"):
            self.assertNotIn(claim, text.replace("nothing repairs", ""))

    def test_the_unchanged_mesh_section_still_exists(self) -> None:
        text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertLess(text.index("## Meshes and geometry kernels"), text.index(TITLE))
        self.assertLess(text.index(TITLE), text.index("## Mesh geometry engine adapter"))


if __name__ == "__main__":
    unittest.main()
