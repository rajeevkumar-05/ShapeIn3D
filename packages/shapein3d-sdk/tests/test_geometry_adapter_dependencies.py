"""The optional-dependency architecture of the mesh adapter. Runs with or without the engines installed.

The engines (NumPy, Trimesh, Manifold3D) come from the optional ``geometry-mesh`` extra. These tests check
that they stay optional: nothing in the SDK imports them until a kernel is constructed, and a missing engine
is reported as ``kernel_unavailable`` with a hint. They use subprocesses and stand-in modules, so they do not
need the engines.
"""

import pickle
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

from shapein3d.geometry import GeometryKernelError, GeometryKernelErrorCode

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"
ENGINES = "{'numpy', 'trimesh', 'manifold3d'}"


def run(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=120)


# Replaces the engines with modules that cannot be imported, whatever is installed.
BLOCK = "import sys\nfor name in ('numpy', 'trimesh', 'manifold3d'):\n    sys.modules[name] = None\n"


class ExtraMetadataTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]

    def test_the_extra_exists_and_holds_exactly_the_engines(self) -> None:
        extra = self.project["optional-dependencies"]["geometry-mesh"]
        names = sorted(dep.split(">")[0].split("<")[0].split("=")[0].strip().lower() for dep in extra)
        self.assertEqual(names, ["manifold3d", "numpy", "trimesh"])

    def test_every_requirement_has_a_lower_and_an_upper_bound(self) -> None:
        for dep in self.project["optional-dependencies"]["geometry-mesh"]:
            with self.subTest(dep=dep):
                self.assertIn(">=", dep)
                self.assertIn("<", dep)

    def test_the_tested_minimum_versions_are_recorded(self) -> None:
        extra = {d.split(">")[0].lower(): d for d in self.project["optional-dependencies"]["geometry-mesh"]}
        self.assertTrue(extra["trimesh"].startswith("trimesh>=5.2.1"))
        self.assertTrue(extra["manifold3d"].startswith("manifold3d>=3.5.5"))

    def test_the_base_install_does_not_depend_on_the_engines(self) -> None:
        base = " ".join(self.project["dependencies"]).lower()
        for name in ("numpy", "trimesh", "manifold3d"):
            self.assertNotIn(name, base)
        self.assertEqual(self.project["dependencies"], ["pydantic>=2,<3", "idna>=3.19,<4"])

    def test_the_images_extra_is_unchanged(self) -> None:
        self.assertEqual(self.project["optional-dependencies"]["images"], ["Pillow>=13.0.0,<14.0.0"])

    def test_the_comment_records_the_verified_versions_and_licences(self) -> None:
        text = PYPROJECT.read_text(encoding="utf-8")
        for needle in ("2026-11-17", "Tested 5.2.1", "Tested 3.5.5", "Mesh64", "MIT", "Apache-2.0"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)


class ImportIsolationTests(unittest.TestCase):
    def test_importing_the_adapter_package_loads_no_engine(self) -> None:
        result = run(
            "import sys\n"
            "import shapein3d, shapein3d.contracts, shapein3d.geometry, shapein3d.geometry.adapters\n"
            "import shapein3d.geometry.adapters.trimesh_manifold\n"
            f"loaded = sorted(m for m in sys.modules if m.split('.')[0] in {ENGINES})\n"
            "assert not loaded, loaded\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_base_packages_load_no_engine_and_not_the_adapters(self) -> None:
        result = run(
            "import sys\n"
            "import shapein3d, shapein3d.contracts, shapein3d.geometry\n"
            "assert 'shapein3d.geometry.adapters' not in sys.modules\n"
            f"loaded = sorted(m for m in sys.modules if m.split('.')[0] in {ENGINES})\n"
            "assert not loaded, loaded\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_geometry_package_does_not_export_the_adapter(self) -> None:
        import shapein3d.geometry as geometry

        self.assertNotIn("TrimeshManifoldKernel", geometry.__all__)

    def test_the_adapter_package_exports_one_kernel(self) -> None:
        result = run(
            "import shapein3d.geometry.adapters as a\n"
            "assert a.__all__ == ['TrimeshManifoldKernel'], a.__all__\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_contracts_package_never_imports_the_adapters(self) -> None:
        result = run(
            "import sys\nimport shapein3d.contracts\n"
            "assert not [m for m in sys.modules if m.startswith('shapein3d.geometry')]\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class MissingEngineTests(unittest.TestCase):
    def test_constructing_the_kernel_without_the_engines_is_kernel_unavailable_with_a_hint(self) -> None:
        result = run(
            BLOCK
            + "from shapein3d.geometry import GeometryKernelError, GeometryKernelErrorCode\n"
            "from shapein3d.geometry.adapters import TrimeshManifoldKernel\n"
            "try:\n"
            "    TrimeshManifoldKernel()\n"
            "except GeometryKernelError as e:\n"
            "    assert e.code is GeometryKernelErrorCode.KERNEL_UNAVAILABLE, e.code\n"
            "    assert 'geometry-mesh' in str(e), str(e)\n"
            "    assert 'pip install' in str(e), str(e)\n"
            "    assert isinstance(e.__cause__, ImportError), repr(e.__cause__)\n"
            "    print('OK')\n"
            "else:\n"
            "    raise SystemExit('no error')\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OK", result.stdout)

    def test_each_missing_engine_alone_is_reported(self) -> None:
        for missing in ("numpy", "trimesh", "manifold3d"):
            with self.subTest(missing=missing):
                result = run(
                    f"import sys\nsys.modules[{missing!r}] = None\n"
                    "from shapein3d.geometry import GeometryKernelError, GeometryKernelErrorCode\n"
                    "from shapein3d.geometry.adapters import TrimeshManifoldKernel\n"
                    "try:\n"
                    "    TrimeshManifoldKernel()\n"
                    "except GeometryKernelError as e:\n"
                    "    assert e.code is GeometryKernelErrorCode.KERNEL_UNAVAILABLE\n"
                    "else:\n"
                    "    raise SystemExit('no error')\n"
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_too_old_manifold3d_is_unavailable_with_an_upgrade_hint(self) -> None:
        result = run(
            "import sys, types\n"
            "for name in ('numpy', 'trimesh', 'manifold3d'):\n"
            "    sys.modules[name] = types.ModuleType(name)  # no Mesh64 on manifold3d\n"
            "from shapein3d.geometry import GeometryKernelError, GeometryKernelErrorCode\n"
            "from shapein3d.geometry.adapters import TrimeshManifoldKernel\n"
            "try:\n"
            "    TrimeshManifoldKernel()\n"
            "except GeometryKernelError as e:\n"
            "    assert e.code is GeometryKernelErrorCode.KERNEL_UNAVAILABLE\n"
            "    assert 'too old' in str(e) and 'geometry-mesh' in str(e), str(e)\n"
            "else:\n"
            "    raise SystemExit('no error')\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_sdk_never_installs_anything_at_runtime(self) -> None:
        result = run(
            BLOCK
            + "import subprocess, sys\n"
            "calls = []\n"
            "orig = subprocess.Popen.__init__\n"
            "def spy(self, *a, **k):\n"
            "    calls.append(a)\n"
            "    return orig(self, *a, **k)\n"
            "subprocess.Popen.__init__ = spy\n"
            "from shapein3d.geometry.adapters import TrimeshManifoldKernel\n"
            "try:\n"
            "    TrimeshManifoldKernel()\n"
            "except Exception:\n"
            "    pass\n"
            "assert not calls, calls\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_other_base_functionality_still_works_without_the_engines(self) -> None:
        result = run(
            BLOCK
            + "from shapein3d.contracts import Vector3D\n"
            "from shapein3d.geometry import Mesh3D, TriangleFace, analyze_topology, validate_mesh\n"
            "m = Mesh3D(vertices=(Vector3D(x=0,y=0,z=0), Vector3D(x=1,y=0,z=0), Vector3D(x=0,y=1,z=0)),\n"
            "           faces=(TriangleFace(v0=0, v1=1, v2=2),), unit='mm', coordinate_convention='shapein3d_rh_z_up_v1')\n"
            "assert validate_mesh(m).ok and analyze_topology(m).boundary_edge_count == 3\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class ErrorHintTests(unittest.TestCase):
    def test_a_hint_is_added_to_the_fixed_message(self) -> None:
        plain = GeometryKernelError(GeometryKernelErrorCode.KERNEL_UNAVAILABLE)
        hinted = GeometryKernelError(GeometryKernelErrorCode.KERNEL_UNAVAILABLE, hint="Do the thing.")
        self.assertEqual(str(hinted), str(plain) + " Do the thing.")
        self.assertEqual(hinted.hint, "Do the thing.")
        self.assertIsNone(plain.hint)

    def test_the_hint_must_be_a_string(self) -> None:
        for bad in (5, b"x", ["x"]):
            with self.assertRaises(TypeError):
                GeometryKernelError(GeometryKernelErrorCode.KERNEL_UNAVAILABLE, hint=bad)  # type: ignore[arg-type]

    def test_an_empty_hint_changes_nothing(self) -> None:
        self.assertEqual(
            str(GeometryKernelError(GeometryKernelErrorCode.KERNEL_UNAVAILABLE, hint="")),
            str(GeometryKernelError(GeometryKernelErrorCode.KERNEL_UNAVAILABLE)),
        )

    def test_errors_with_hints_survive_pickling(self) -> None:
        error = GeometryKernelError(GeometryKernelErrorCode.KERNEL_UNAVAILABLE, hint="Install it.")
        copy = pickle.loads(pickle.dumps(error))
        self.assertIs(copy.code, GeometryKernelErrorCode.KERNEL_UNAVAILABLE)
        self.assertEqual(copy.hint, "Install it.")
        self.assertEqual(str(copy), str(error))


if __name__ == "__main__":
    unittest.main()
