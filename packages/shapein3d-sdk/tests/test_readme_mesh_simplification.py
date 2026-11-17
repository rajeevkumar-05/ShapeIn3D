"""The README section "Mesh simplification" must describe the code accurately. Pure Python."""

import re
import unittest
from pathlib import Path
from typing import Any

from shapein3d.geometry import (
    GeometryKernelErrorCode,
    MeshSimplificationRequest,
    QuadricSimplificationKernel,
    SimplificationAlgorithm,
    SimplificationConstraint,
    SimplificationQualityPolicy,
)
from shapein3d.geometry.simplification import deviation, kernel

README = Path(__file__).resolve().parent.parent / "README.md"
TITLE = "## Mesh simplification"


def section() -> str:
    text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index(TITLE)
    return text[start : text.index("\n## ", start + 1)]


class ReadmeSimplificationTests(unittest.TestCase):
    def test_the_example_runs(self) -> None:
        blocks = re.findall(r"```python\n(.*?)```", section(), flags=re.DOTALL)
        self.assertEqual(len(blocks), 1)
        namespace: dict[str, Any] = {"__name__": "readme_simplification_example"}
        exec(compile(blocks[0], "README simplification block", "exec"), namespace)
        self.assertIsInstance(namespace["kernel"], QuadricSimplificationKernel)

    def test_every_request_field_is_documented(self) -> None:
        text = section()
        for name in MeshSimplificationRequest.model_fields:
            if name != "mesh":
                self.assertIn(f"| `{name}` |", text)
        for algorithm in SimplificationAlgorithm:
            self.assertIn(f"`{algorithm.value}`", text)

    def test_every_constraint_and_policy_field_is_documented(self) -> None:
        text = section()
        for constraint in SimplificationConstraint:
            self.assertIn(f"`{constraint.value}`", text)
        for name in SimplificationQualityPolicy.model_fields:
            self.assertIn(f"`{name}`", text)

    def test_the_documented_defaults_and_identifiers_match_the_code(self) -> None:
        text = section()
        self.assertIn(f"`{kernel.KERNEL_ID}`", text)
        self.assertIn(f"{kernel.DEFAULT_MAX_VERTICES:,}", text)
        self.assertIn(f"{kernel.DEFAULT_MAX_FACES:,}", text)
        self.assertIn(f"`work_budget_per_face` (default {kernel.DEFAULT_WORK_BUDGET_PER_FACE})", text)
        self.assertIn(f"{deviation.DEFAULT_SURFACE_SAMPLES:,} area samples", text)
        self.assertIn(f"{deviation.DEFAULT_MAX_POINT_TRIANGLE_TESTS:,}", text)
        self.assertIn(f"{kernel.ERROR_CHECK_SAMPLES:,}", text)
        self.assertIn(f"{kernel.ERROR_MARGIN:g} times", text)
        self.assertIn(f"{kernel.ERROR_ATTEMPTS} attempts", text)

    def test_the_error_codes_exist(self) -> None:
        codes = set(re.findall(r"^\| `([a-z_]+)` \|", section().split("### Errors")[1].split("\n### ")[0], flags=re.MULTILINE))
        self.assertTrue(codes)
        self.assertLessEqual(codes, {c.value for c in GeometryKernelErrorCode})

    def test_the_section_keeps_its_claims_honest(self) -> None:
        text = section()
        for needle in ("lower bound", "not a proof", "Guaranteed", "Measured", "Best effort", "not prevented", "slower"):
            self.assertIn(needle, text)
        for claim in ("perfect", "guarantees the surface", "industrial-grade simplifier", "exact Hausdorff distance is"):
            self.assertNotIn(claim, text)

    def test_the_section_comes_after_the_adapter(self) -> None:
        text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertLess(text.index("\n## Mesh geometry engine adapter\n"), text.index(TITLE))
        self.assertLess(text.index(TITLE), text.index("\n## Installation\n"))  # not the adapter's "### Installation"


if __name__ == "__main__":
    unittest.main()
