"""The SDK documentation is correct by construction (M018): code runs, imports are public, links resolve.

- Every Python block of the guides under ``docs/sdk/guides/`` runs, each in a fresh namespace, in the environment
  under test (CI runs it with no extra, so the guides need only the base installation).
- Every ``from shapein3d... import`` in the guides, the READMEs and the examples names a public, inventoried name.
- Every relative link (and ``#anchor``) in the READMEs and ``docs/sdk`` resolves, using GitHub's heading anchors.
- The generated reference has exactly one entry per inventoried name, and the names whose source has no docstring
  are a reviewed list.
- The examples added for the guides run and print what they claim; every example script is run by some test and
  listed in ``docs/sdk/examples.md`` with the extra it needs; every ``shapein3d-sdk[extra]`` mentioned exists.
"""

from __future__ import annotations

import ast
import contextlib
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import ModuleType

PACKAGE_DIR = Path(__file__).resolve().parent.parent
REPO = PACKAGE_DIR.parent.parent
DOCS = REPO / "docs" / "sdk"
GUIDES = sorted((DOCS / "guides").glob("*.md"))
EXAMPLE_SOURCES = sorted((REPO / "examples").glob("*/*.py"))  # every script, helper modules included
EXAMPLES = [p for p in EXAMPLE_SOURCES if not p.name.startswith("_")]  # runnable examples; `_name.py` is a helper
SNAPSHOT = json.loads((PACKAGE_DIR / "tests" / "fixtures" / "public_api.json").read_text(encoding="utf-8"))
READMES = [REPO / "README.md", PACKAGE_DIR / "README.md"]
GUIDE_NAMES = ("geometry", "transformations", "assemblies", "verification", "exporting", "error-handling")

# Public names whose source has no docstring (for a constant: no string literal after its assignment). The reference
# says so instead of inventing a description. Adding a name here is a reviewed decision; prefer adding a docstring.
UNDESCRIBED: set[str] = set()


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("public_api", PACKAGE_DIR / "scripts" / "public_api.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def python_blocks(path: Path) -> list[str]:
    return re.findall(r"^```python\n(.*?)^```", read(path), flags=re.DOTALL | re.MULTILINE)


def public_imports(source: str) -> list[tuple[str, str]]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "shapein3d":
            found += [(node.module, alias.name) for alias in node.names]
        if isinstance(node, ast.Import):
            found += [(alias.name, "") for alias in node.names if alias.name.split(".")[0] == "shapein3d"]
    return found


def github_anchors(path: Path) -> set[str]:
    """The heading anchors GitHub generates for a Markdown file (code blocks excluded, duplicates numbered)."""
    text = re.sub(r"^```.*?^```", "", read(path), flags=re.DOTALL | re.MULTILINE)
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    for heading in re.findall(r"^#{1,6} +(.+?) *#*$", text, flags=re.MULTILINE):
        heading = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)
        slug = re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")
        n = counts.get(slug, 0)
        counts[slug] = n + 1
        anchors.add(slug if n == 0 else f"{slug}-{n}")
    return anchors


def links(path: Path) -> list[str]:
    text = re.sub(r"^```.*?^```", "", read(path), flags=re.DOTALL | re.MULTILINE)
    return re.findall(r"\]\(([^)\s]+)\)", text)


class GuideTests(unittest.TestCase):
    def test_the_guides_exist(self) -> None:
        self.assertEqual(sorted(p.stem for p in GUIDES), sorted(GUIDE_NAMES))

    def test_every_guide_block_runs(self) -> None:
        for guide in GUIDES:
            blocks = python_blocks(guide)
            self.assertGreater(len(blocks), 0, guide.name)
            for index, block in enumerate(blocks):
                with self.subTest(guide=guide.name, block=index), contextlib.redirect_stdout(io.StringIO()):
                    exec(compile(block, f"{guide.name} block {index}", "exec"), {"__name__": "guide"})  # noqa: S102


class PublicImportTests(unittest.TestCase):
    def sources(self) -> list[tuple[str, str]]:
        sources = []
        for path in [*READMES, *GUIDES, *sorted(DOCS.glob("*.md"))]:
            sources += [(f"{path.relative_to(REPO)} block {i}", block) for i, block in enumerate(python_blocks(path))]
        sources += [(str(path.relative_to(REPO)), read(path)) for path in EXAMPLE_SOURCES]
        return sources

    def test_documentation_imports_only_public_names(self) -> None:
        sources = self.sources()
        self.assertGreater(len(sources), 50)
        for where, source in sources:
            for module, name in public_imports(source):
                with self.subTest(where=where, module=module, name=name):
                    self.assertIn(module, SNAPSHOT, "imports a module that is not a public package")
                    if name:
                        self.assertIn(name, SNAPSHOT[module], "imports a name that is not in the package's __all__")


class LinkTests(unittest.TestCase):
    def files(self) -> list[Path]:
        return [*READMES, *sorted(DOCS.rglob("*.md"))]

    def test_relative_links_and_anchors_resolve(self) -> None:
        anchors: dict[Path, set[str]] = {}
        checked = 0
        for path in self.files():
            for target in links(path):
                if re.match(r"^[a-z]+:", target):
                    continue  # http(s), mailto: not checked offline
                file_part, _, fragment = target.partition("#")
                resolved = (path.parent / file_part).resolve() if file_part else path
                with self.subTest(file=str(path.relative_to(REPO)), link=target):
                    self.assertTrue(resolved.exists(), f"{target} does not exist")
                    if fragment and resolved.suffix == ".md":
                        if resolved not in anchors:
                            anchors[resolved] = github_anchors(resolved)
                        self.assertIn(fragment, anchors[resolved], f"no heading for #{fragment} in {resolved.name}")
                checked += 1
        self.assertGreater(checked, 1000)


class ReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.script = load_script()

    def test_one_entry_per_inventoried_name(self) -> None:
        for package, names in SNAPSHOT.items():
            page = DOCS / "reference" / f"{package}.md"
            headings = re.findall(r"^### `([^`]+)`$", read(page), flags=re.MULTILINE)
            with self.subTest(package=package):
                self.assertEqual(headings, names)

    def test_the_index_lists_every_package_and_name(self) -> None:
        index = read(DOCS / "PUBLIC_API.md")
        for package, names in SNAPSHOT.items():
            self.assertIn(f"(reference/{package}.md)", index)
            for name in names:
                self.assertIn(f"(reference/{package}.md#{name.lower()})", index)

    def test_only_reviewed_names_lack_a_description(self) -> None:
        coverage = self.script.coverage(self.script.collect())
        undescribed = {name for name, record in coverage.items() if not record["described"]}
        self.assertEqual(undescribed, UNDESCRIBED)

    def test_every_name_has_one_category_with_documentation(self) -> None:
        coverage = self.script.coverage(self.script.collect())
        keys = {key for key, *_rest in self.script.CATEGORIES}
        self.assertEqual({record["category"] for record in coverage.values()} - keys, set())

    def test_an_unresolvable_name_fails_clearly(self) -> None:
        with self.assertRaisesRegex(self.script.GenerationError, "does not define"):
            self.script.pages({"shapein3d.core": ["no_such_name"]})

    def test_generation_is_deterministic(self) -> None:
        inventory = {"shapein3d.exporters": SNAPSHOT["shapein3d.exporters"], "shapein3d.core": SNAPSHOT["shapein3d.core"]}
        self.assertEqual(self.script.pages(inventory), self.script.pages(inventory))


class ExampleTests(unittest.TestCase):
    def run_example(self, relative: str, *args: str) -> str:
        with tempfile.TemporaryDirectory() as directory:
            completed = subprocess.run(
                [sys.executable, str(REPO / "examples" / relative), *args],
                cwd=directory,
                capture_output=True,
                text=True,
                timeout=300,
            )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        return completed.stdout

    def test_geometry_basics(self) -> None:
        out = self.run_example("geometry-basics/create_and_measure.py")
        for name in ("box", "sphere", "cylinder", "cone", "tube"):
            self.assertRegex(out, rf"(?m)^{name} +\d+ vertices +\d+ faces")
        self.assertIn("box          8 vertices   12 faces  bounds (-20, -10, -5) to (20, 10, 5) mm  volume 8000.000", out)
        self.assertIn("box in cm: volume 8.0 cm^3", out)

    def test_transformations(self) -> None:
        out = self.run_example("transformations/transform_parts.py")
        self.assertIn("top    x -300..300  y -200..200  z 700..720 mm", out)
        self.assertIn("turn then move: (-100.000000, 300.000000)  move then turn: (-200.000000, 400.000000)", out)
        self.assertIn("mirrored top: volume 4800000.0 mm^3", out)

    def test_exporting(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            out = self.run_example("exporting/export_formats.py", directory)
            written = sorted(p.name for p in Path(directory).iterdir())
        self.assertEqual(written, ["bracket-ascii.stl", "bracket.glb", "bracket.obj", "bracket.ply", "bracket.stl"])
        self.assertEqual(out.count("verified True"), 4)
        self.assertIn("STEP: refused with code unsupported_format", out)

    def test_every_example_is_run_by_a_test(self) -> None:
        tests = "\n".join(read(path) for path in sorted((PACKAGE_DIR / "tests").glob("test_*.py")))
        for example in EXAMPLES:
            with self.subTest(example=example.name):
                self.assertIn(example.name, tests)

    def test_the_examples_page_lists_every_example_and_its_extra(self) -> None:
        rows = {line for line in read(DOCS / "examples.md").splitlines() if line.startswith("| [`")}
        for example in EXAMPLES:
            relative = example.relative_to(REPO / "examples").as_posix()
            (row,) = [r for r in rows if f"[`{relative}`]" in r] or [""]
            with self.subTest(example=relative):
                self.assertTrue(row, "not listed in docs/sdk/examples.md")
                source = read(example)
                # An example uses the optional engine when it imports it; a docstring may also mention the extra
                # only to explain a limitation (for example, that holes would need a Boolean).
                uses_engine = "TrimeshManifoldKernel" in source or "shapein3d.geometry.adapters" in source
                self.assertEqual("geometry-mesh" in row, uses_engine, "the table and the example's use of the engine differ")
                if uses_engine:
                    self.assertIn("geometry-mesh", ast.get_docstring(ast.parse(source)) or "", "uses the optional engine without saying so")

    def test_every_mentioned_extra_exists(self) -> None:
        extras = set(tomllib.loads(read(PACKAGE_DIR / "pyproject.toml"))["project"]["optional-dependencies"])
        for path in [*READMES, *sorted(DOCS.rglob("*.md")), *EXAMPLES]:
            for extra_list in re.findall(r"shapein3d-sdk\[([^\]]+)\]", read(path)):
                with self.subTest(file=path.name, extras=extra_list):
                    self.assertLessEqual(set(e.strip() for e in extra_list.split(",")), extras)


if __name__ == "__main__":
    unittest.main()
