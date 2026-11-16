"""The code example and the claims in the README section "Meshes and geometry kernels" must hold."""

import re
import unittest
from pathlib import Path
from typing import Any

import shapein3d.geometry as geometry
import shapein3d.geometry.kernel as kernel_module

README = Path(__file__).resolve().parent.parent / "README.md"
TITLE = "## Meshes and geometry kernels"


def section() -> str:
    text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index(TITLE)
    return text[start : text.index("\n## ", start + 1)]


class ReadmeMeshTests(unittest.TestCase):
    def test_the_example_runs(self) -> None:
        blocks = re.findall(r"```python\n(.*?)```", section(), flags=re.DOTALL)
        self.assertEqual(len(blocks), 1)
        namespace: dict[str, Any] = {"__name__": "readme_mesh_example"}
        exec(compile(blocks[0], "README mesh block", "exec"), namespace)

    def test_the_capability_table_matches_the_code(self) -> None:
        text = section()
        for capability in kernel_module.KernelCapability:
            self.assertIn(f"`{capability.value}`", text, capability)
        for name in ("MeshTransformKernel", "MeshBooleanKernel", "MeshSimplificationKernel", "MeshRepairKernel"):
            self.assertIn(f"`{name}`", text)
            self.assertTrue(hasattr(geometry, name))
        for method in ("transform_mesh", "boolean_mesh", "simplify_mesh", "repair_mesh"):
            self.assertIn(f"`{method}`", text)

    def test_the_error_code_table_matches_the_code(self) -> None:
        text = section()
        for code in geometry.GeometryKernelErrorCode:
            self.assertIn(f"`{code.value}`", text, code)

    def test_the_issue_codes_documented_for_validation_exist(self) -> None:
        text = section()
        for code in ("empty_mesh", "unreferenced_vertex", "degenerate_triangle", "duplicate_face", "reversed_duplicate_face"):
            self.assertIn(f"`{code}`", text)
            self.assertIn(code, [c.value for c in geometry.MeshIssueCode])

    def test_the_readme_does_not_claim_unimplemented_functionality(self) -> None:
        text = section()
        self.assertIn("no kernel and no geometry algorithm", text)
        self.assertIn("Declared, not implemented", text)
        self.assertIn("The SDK's one adapter is described in", text)
        self.assertNotIn("No adapter exists yet", text)
        self.assertNotIn("The SDK ships no kernel", text)
        for claim in ("supports mesh Booleans", "reads STEP", "implements mesh Boolean"):
            self.assertNotIn(claim, text)


if __name__ == "__main__":
    unittest.main()
