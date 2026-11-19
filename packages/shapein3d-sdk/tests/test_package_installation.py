"""Distribution checks: the smoke script, the wheel inspection and the bracket example.

The full check (build the wheel, install it into fresh virtual environments with and without the
geometry-mesh extra) needs network access and takes seconds to minutes, so it only runs when
SHAPEIN3D_VERIFY_DISTRIBUTION=1 is set:

    SHAPEIN3D_VERIFY_DISTRIBUTION=1 python -m pytest tests/test_package_installation.py
"""

import importlib.util
import os
import subprocess
import sys
import io
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import ModuleType

PACKAGE_DIR = Path(__file__).resolve().parent.parent
SCRIPTS = PACKAGE_DIR / "scripts"
EXAMPLE = PACKAGE_DIR.parent.parent / "examples" / "parametric-model-generation" / "generate_bracket.py"


def load_script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def mesh_extra_installed() -> bool:
    return all(importlib.util.find_spec(name) is not None for name in ("numpy", "trimesh", "manifold3d"))


def run(command: list[str], cwd: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=600)


class SmokeScriptTests(unittest.TestCase):
    def test_smoke_script_passes_in_this_environment_from_outside_the_source_tree(self) -> None:
        mode = "mesh" if mesh_extra_installed() else "none"
        with tempfile.TemporaryDirectory() as outside:
            completed = run([sys.executable, str(SCRIPTS / "distribution_smoke.py"), mode], outside)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn(f"smoke ok ({mode})", completed.stdout)

    def test_smoke_script_rejects_bad_arguments(self) -> None:
        with tempfile.TemporaryDirectory() as outside:
            completed = run([sys.executable, str(SCRIPTS / "distribution_smoke.py"), "bogus"], outside)
        self.assertNotEqual(completed.returncode, 0)


class WheelInspectionTests(unittest.TestCase):
    """inspect_wheel on hand-made archives, so that no build or network is needed."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.verify = load_script("verify_distribution")

    def make_wheel(self, directory: str, extra: tuple[str, ...] = (), omit: tuple[str, ...] = ()) -> Path:
        names = set(self.verify.expected_source_files()) | {"shapein3d/py.typed", "shapein3d_sdk-0.1.0.dist-info/METADATA"}
        names |= set(extra)
        names -= set(omit)
        path = Path(directory) / "shapein3d_sdk-0.1.0-py3-none-any.whl"
        with zipfile.ZipFile(path, "w") as archive:
            for name in sorted(names):
                archive.writestr(name, "")
        return path

    def test_a_complete_wheel_has_no_problems(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(self.verify.inspect_wheel(self.make_wheel(directory)), [])

    def test_missing_subpackages_tests_and_caches_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            wheel = self.make_wheel(
                directory,
                extra=("tests/test_x.py", "shapein3d/core/__pycache__/x.pyc"),
                omit=("shapein3d/geometry/repair/__init__.py", "shapein3d/py.typed"),
            )
            problems = "\n".join(self.verify.inspect_wheel(wheel))
        self.assertIn("subpackage missing: shapein3d/geometry/repair", problems)
        self.assertIn("py.typed is missing", problems)
        self.assertIn("tests/test_x.py", problems)
        self.assertIn("__pycache__", problems)

    def make_sdist(self, directory: str, extra: tuple[str, ...] = (), omit: tuple[str, ...] = ()) -> Path:
        names = {f"src/{name}" for name in self.verify.expected_source_files()} | set(self.verify.SDIST_REQUIRED)
        names = (names | set(extra)) - set(omit)
        path = Path(directory) / "shapein3d_sdk-0.1.0.tar.gz"
        with tarfile.open(path, "w:gz") as archive:
            for name in sorted(names):
                info = tarfile.TarInfo(f"shapein3d_sdk-0.1.0/{name}")
                archive.addfile(info, io.BytesIO(b""))
        return path

    def test_a_complete_sdist_has_no_problems(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(self.verify.inspect_sdist(self.make_sdist(directory)), [])

    def test_missing_files_and_caches_in_an_sdist_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            sdist = self.make_sdist(
                directory,
                extra=("src/shapein3d/__pycache__/x.pyc", ".mypy_cache/x.json", "dist/old.whl"),
                omit=("README.md", "src/shapein3d/geometry/distance.py"),
            )
            problems = "\n".join(self.verify.inspect_sdist(sdist))
        for fragment in ("missing from the sdist: README.md", "source file missing from the sdist: src/shapein3d/geometry/distance.py",
                         "__pycache__", ".mypy_cache", "dist/old.whl"):
            self.assertIn(fragment, problems)

    def test_wheel_names_ignore_the_metadata_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            names = self.verify.wheel_names(self.make_wheel(directory))
        self.assertIn("shapein3d/py.typed", names)
        self.assertFalse(any(name.startswith("shapein3d_sdk-") for name in names))

    def test_source_tree_lists_every_documented_package(self) -> None:
        packages = {path.parent.name for path in (PACKAGE_DIR / "src" / "shapein3d").glob("*/__init__.py")}
        self.assertTrue(
            {"core", "contracts", "ingestion", "providers", "intelligence", "checkpoints", "workflows", "assets",
             "versioning", "geometry", "compiler", "executor", "verification", "exporters"} <= packages
        )


class ExampleTests(unittest.TestCase):
    def test_the_bracket_example_runs_and_writes_a_verified_stl(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            completed = run([sys.executable, str(EXAMPLE), directory], directory)
            if not mesh_extra_installed():
                self.assertEqual(completed.returncode, 2, completed.stdout + completed.stderr)
                self.assertIn("geometry-mesh extra not installed", completed.stdout)
                return
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertIn("verified: True", completed.stdout)
            data = (Path(directory) / "bracket.stl").read_bytes()
            self.assertGreater(len(data), 84)
            self.assertEqual(len(data), 84 + 50 * int.from_bytes(data[80:84], "little"))


@unittest.skipUnless(os.environ.get("SHAPEIN3D_VERIFY_DISTRIBUTION") == "1", "set SHAPEIN3D_VERIFY_DISTRIBUTION=1 (needs network)")
class FullDistributionTests(unittest.TestCase):
    def test_wheel_installs_and_passes_the_smoke_checks_with_and_without_the_extra(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            completed = run([sys.executable, str(SCRIPTS / "verify_distribution.py"), "--work-dir", directory], directory)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("smoke ok (none)", completed.stdout)
        self.assertIn("smoke ok (mesh)", completed.stdout)
        self.assertRegex(completed.stdout, r"installed shapein3d \S+ from .*site-packages")  # not the source tree
        self.assertIn("quickstart ok", completed.stdout)
        self.assertIn("sdist ok", completed.stdout)
        self.assertIn("distribution verified", completed.stdout)


if __name__ == "__main__":
    unittest.main()
