"""The README section "Mesh repair" must describe the code accurately. Pure Python."""

import re
import unittest
from pathlib import Path
from typing import Any

from shapein3d.geometry import (
    DeterministicRepairKernel,
    GeometryKernelErrorCode,
    MeshRepairAction,
    MeshRepairVerificationPolicy,
    RepairCheck,
    RepairRefusal,
    RepairSkipReason,
    RepairWarning,
)
from shapein3d.geometry.operations import MAX_HOLE_BOUNDARY_EDGES, REPAIR_EXECUTION_ORDER
from shapein3d.geometry.repair import ACTION_SAFETY, RepairActionStatus
from shapein3d.geometry.repair import kernel as kernel_module

README = Path(__file__).resolve().parent.parent / "README.md"
TITLE = "## Mesh repair"


def section() -> str:
    text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index("\n" + TITLE + "\n")
    return text[start : text.index("\n## ", start + 1)]


class ReadmeRepairTests(unittest.TestCase):
    def test_the_example_runs(self) -> None:
        blocks = re.findall(r"```python\n(.*?)```", section(), flags=re.DOTALL)
        self.assertEqual(len(blocks), 1)
        namespace: dict[str, Any] = {"__name__": "readme_repair_example"}
        exec(compile(blocks[0], "README repair block", "exec"), namespace)
        self.assertIsInstance(namespace["kernel"], DeterministicRepairKernel)

    def test_the_action_table_matches_the_code_in_execution_order(self) -> None:
        rows = re.findall(r"^\| `([a-z_]+)` \| (conservative|authorization required) \|", section(), flags=re.MULTILINE)
        self.assertEqual([MeshRepairAction(name) for name, _ in rows], list(REPAIR_EXECUTION_ORDER))
        for name, safety in rows:
            self.assertEqual(ACTION_SAFETY[MeshRepairAction(name)].value, safety.replace(" ", "_"))

    def test_every_refusal_check_warning_skip_and_status_is_named(self) -> None:
        text = section()
        for values in (RepairRefusal, RepairCheck, RepairWarning, RepairSkipReason, RepairActionStatus):
            for value in values:
                self.assertIn(f"`{value.value}`", text, value)
        for name in MeshRepairVerificationPolicy.model_fields:
            self.assertIn(f"`{name}`", text)

    def test_the_error_codes_exist(self) -> None:
        errors = section().split("### Errors")[1].split("\n### ")[0]
        codes = set(re.findall(r"^\| `([a-z_]+)` \|", errors, flags=re.MULTILINE))
        self.assertIn("ambiguous_operation", codes)
        self.assertLessEqual(codes, {c.value for c in GeometryKernelErrorCode})

    def test_the_documented_defaults_match_the_code(self) -> None:
        text = section()
        self.assertIn(f"`{kernel_module.KERNEL_ID}`", text)
        for value in (kernel_module.DEFAULT_MAX_VERTICES, kernel_module.DEFAULT_MAX_FACES, kernel_module.DEFAULT_WORK_BUDGET, MAX_HOLE_BOUNDARY_EDGES):
            self.assertIn(f"{value:,}", text)
        self.assertIn(f"({kernel_module.DEFAULT_MAX_HOLE_BOUNDARY_EDGES} when not given", text)

    def test_the_section_keeps_its_claims_honest(self) -> None:
        text = section()
        for needle in ("not a universal mesh repair", "does not make it the shape that was intended", "Not repaired by any action", "lower bound", "refused rather than"):
            self.assertIn(needle, text)
        for claim in ("repairs any mesh", "guarantees the intended", "resolves self-intersections", "universal repair"):
            self.assertNotIn(claim, text)

    def test_the_section_is_placed_after_simplification(self) -> None:
        text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertLess(text.index("\n## Mesh simplification\n"), text.index("\n" + TITLE + "\n"))
        self.assertLess(text.index("\n" + TITLE + "\n"), text.index("\n## Installation\n"))


if __name__ == "__main__":
    unittest.main()
