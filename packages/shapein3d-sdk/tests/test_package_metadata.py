"""Package metadata and versioning (M017, docs/development/RELEASING.md).

``pyproject.toml`` is checked as data: one version source, accurate description, the Python requirement and
classifiers, the base dependencies, the extras, the project URLs, and the Apache-2.0 licence, which must match the
repository's ``LICENSE`` file.
"""

import ast
import re
import tomllib
import unittest
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent.parent
REPOSITORY = PACKAGE_DIR.parent.parent
PYPROJECT = tomllib.loads((PACKAGE_DIR / "pyproject.toml").read_text(encoding="utf-8"))
PROJECT = PYPROJECT["project"]
INIT = PACKAGE_DIR / "src" / "shapein3d" / "__init__.py"
VERSION = re.compile(r"^\d+\.\d+\.\d+(\.dev\d+|(a|b|rc)\d+)?$")
"""A PEP 440 release, pre-release or development version without local or epoch parts."""


def source_version() -> str:
    for node in ast.parse(INIT.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and [t.id for t in node.targets if isinstance(t, ast.Name)] == ["__version__"]:
            assert isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
            return node.value.value
    raise AssertionError("__version__ not found")


class VersionTests(unittest.TestCase):
    def test_the_version_has_one_source(self) -> None:
        self.assertNotIn("version", PROJECT)
        self.assertEqual(PROJECT["dynamic"], ["version"])
        self.assertEqual(PYPROJECT["tool"]["hatch"]["version"]["path"], "src/shapein3d/__init__.py")

    def test_the_version_is_valid_and_matches_the_package(self) -> None:
        import shapein3d

        self.assertRegex(source_version(), VERSION)
        self.assertEqual(shapein3d.__version__, source_version())

    def test_maturity_is_not_overstated(self) -> None:
        major = int(source_version().split(".")[0])
        classifiers = PROJECT["classifiers"]
        if major == 0:
            self.assertIn("Development Status :: 3 - Alpha", classifiers)
            self.assertFalse(any(c.startswith("Development Status :: 5") or c.startswith("Development Status :: 6") for c in classifiers))


class MetadataTests(unittest.TestCase):
    def test_identity_and_description(self) -> None:
        self.assertEqual(PROJECT["name"], "shapein3d-sdk")
        self.assertEqual(PROJECT["readme"], "README.md")
        description = PROJECT["description"]
        self.assertIn("local-first", description.lower())
        self.assertNotRegex(description, r"(?i)ai-powered|ai-assisted")  # AI is optional (ADR-003)

    def test_python_requirement_and_classifiers_agree(self) -> None:
        self.assertEqual(PROJECT["requires-python"], ">=3.12")
        self.assertIn("Programming Language :: Python :: 3.12", PROJECT["classifiers"])
        self.assertIn("Typing :: Typed", PROJECT["classifiers"])
        self.assertTrue((PACKAGE_DIR / "src" / "shapein3d" / "py.typed").is_file())

    def test_base_dependencies_are_minimal(self) -> None:
        names = sorted(re.split(r"[<>=!~ \[]", requirement, maxsplit=1)[0].lower() for requirement in PROJECT["dependencies"])
        self.assertEqual(names, ["idna", "pydantic"])

    def test_extras_hold_the_optional_libraries_and_no_tools(self) -> None:
        extras = PROJECT["optional-dependencies"]
        self.assertEqual(sorted(extras), ["geometry-mesh", "images"])
        names = {re.split(r"[<>=!~ \[]", r, maxsplit=1)[0].lower() for group in extras.values() for r in group}
        self.assertEqual(names, {"pillow", "trimesh", "manifold3d", "numpy"})
        self.assertFalse(names & {"pytest", "build", "ruff", "mypy", "hatchling"})

    def test_project_urls_point_at_the_repository(self) -> None:
        urls = PROJECT["urls"]
        self.assertEqual(sorted(urls), ["Documentation", "Homepage", "Issues", "Repository"])
        for url in urls.values():
            self.assertTrue(url.startswith("https://github.com/rajeevkumar-05/ShapeIn3D"), url)

    def test_the_licence_is_apache_2_0_as_in_the_licence_file(self) -> None:
        # The repository's LICENSE file holds the Apache License 2.0 text, and the package declares the same licence as
        # an SPDX expression (PEP 639), which replaces "License ::" classifiers. If the licence ever changes, update
        # LICENSE, pyproject.toml and this test together.
        text = (REPOSITORY / "LICENSE").read_text(encoding="utf-8")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        self.assertEqual(lines[:2], ["Apache License", "Version 2.0, January 2004"])
        self.assertEqual(PROJECT["license"], "Apache-2.0")
        self.assertFalse(any(c.startswith("License ::") for c in PROJECT["classifiers"]))

    def test_the_wheel_ships_the_package_only(self) -> None:
        self.assertEqual(PYPROJECT["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"], ["src/shapein3d"])
        self.assertEqual(PYPROJECT["build-system"]["build-backend"], "hatchling.build")


if __name__ == "__main__":
    unittest.main()
