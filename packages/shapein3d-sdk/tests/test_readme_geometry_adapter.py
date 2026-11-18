"""The README section "Mesh geometry engine adapter" must describe the code accurately.

The example needs the optional ``geometry-mesh`` extra and is skipped without it. The claims that
hold without the engines always run.
"""

import importlib.util
import re
import unittest
from pathlib import Path
from typing import Any

from shapein3d import geometry
from shapein3d.geometry.adapters import TrimeshManifoldKernel

README = Path(__file__).resolve().parent.parent / "README.md"
TITLE = "## Mesh geometry engine adapter"
ENGINES_INSTALLED = all(importlib.util.find_spec(name) is not None for name in ("numpy", "trimesh", "manifold3d"))


def section() -> str:
    text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index(TITLE)
    return text[start : text.index("\n## ", start + 1)]


class ReadmeAdapterClaimsTests(unittest.TestCase):
    def test_the_section_names_the_extra_the_kernel_and_the_limits(self) -> None:
        text = section()
        for needle in (
            "geometry-mesh",
            "TrimeshManifoldKernel",
            "trimesh-manifold3d",
            "kernel_unavailable",
            "shapein3d_rh_z_up_v1",
            "Mesh64",
            "max_vertices",
            "max_faces",
            "Not implemented",
            "not implemented",
        ):
            self.assertIn(needle, text)
        for claim in ("implements mesh_simplification", "repairs meshes", "Process isolation is implemented"):
            self.assertNotIn(claim, text)

    def test_every_error_code_in_the_table_exists(self) -> None:
        codes = {m.group(1) for m in re.finditer(r"^\| `([a-z_]+)` \|", section().split("### Errors and limits")[1], flags=re.MULTILINE)}
        self.assertEqual(codes, {"kernel_unavailable", "invalid_geometry_input", "invalid_kernel_result", "resource_limit_exceeded", "kernel_execution_failed"})
        self.assertTrue(codes <= {c.value for c in geometry.GeometryKernelErrorCode})

    def test_the_documented_defaults_match_the_code(self) -> None:
        from shapein3d.geometry.adapters import trimesh_manifold

        text = section()
        self.assertIn(f"{trimesh_manifold.DEFAULT_MAX_VERTICES:,}", text)
        self.assertIn(f"{trimesh_manifold.DEFAULT_MAX_FACES:,}", text)
        self.assertEqual(trimesh_manifold.KERNEL_ID, "trimesh-manifold3d")

    def test_the_declared_ranges_match_pyproject(self) -> None:
        pyproject = (README.parent / "pyproject.toml").read_text(encoding="utf-8")
        text = section()
        for requirement in ("trimesh>=5.2.1,<6", "manifold3d>=3.5.5,<4", "numpy>=1.26,<3"):
            self.assertIn(f'"{requirement}"', pyproject)
            name = re.match(r"[a-z0-9]+", requirement).group(0)  # type: ignore[union-attr]
            self.assertIn(f"| `{name}` | `{requirement[len(name):]}` |", text)


@unittest.skipUnless(ENGINES_INSTALLED, "needs the optional geometry-mesh extra (NumPy, Trimesh, Manifold3D)")
class ReadmeAdapterExampleTests(unittest.TestCase):
    def test_the_example_runs_and_the_volumes_are_as_documented(self) -> None:
        blocks = re.findall(r"```python\n(.*?)```", section(), flags=re.DOTALL)
        self.assertEqual(len(blocks), 1)
        namespace: dict[str, Any] = {"__name__": "readme_adapter_example"}
        exec(compile(blocks[0], "README adapter block", "exec"), namespace)
        self.assertIsInstance(namespace["kernel"], TrimeshManifoldKernel)
        import numpy
        import trimesh

        def volume(mesh: Any) -> float:
            vertices = numpy.array([[v.x, v.y, v.z] for v in mesh.vertices])
            faces = numpy.array([[f.v0, f.v1, f.v2] for f in mesh.faces])
            return float(trimesh.Trimesh(vertices=vertices, faces=faces, process=False).volume)

        self.assertAlmostEqual(volume(namespace["union"]), 1.875, places=9)
        self.assertAlmostEqual(volume(namespace["intersection"]), 0.125, places=9)
        text = section()
        for documented in ("1.875", "0.875", "0.125"):
            self.assertIn(documented, text)


if __name__ == "__main__":
    unittest.main()
