"""The CI gate scripts: the mypy baseline comparison and the skip check must reject what they claim to."""

import importlib.util
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import ModuleType

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TypeBaselineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.types = load("check_types")

    def test_entries_ignore_line_numbers_and_path_separators(self) -> None:
        found = self.types.entries(
            [
                'src\\shapein3d\\a.py:10: error: Missing named argument "id" for "X"  [call-arg]',
                'src/shapein3d/a.py:99: error: Missing named argument "id" for "X"  [call-arg]',
                "src/shapein3d/a.py:12: note: not an error",
                "Found 2 errors in 1 file",
            ]
        )
        self.assertEqual(found, Counter({'src/shapein3d/a.py: [call-arg] Missing named argument "id" for "X"': 2}))

    def test_a_new_occurrence_of_a_baseline_entry_is_new(self) -> None:
        baseline = Counter({"f.py: [misc] m": 1})
        current = Counter({"f.py: [misc] m": 2})
        self.assertEqual(current - baseline, Counter({"f.py: [misc] m": 1}))
        self.assertEqual(baseline - current, Counter())

    def test_the_committed_baseline_has_no_entries_for_the_m008_to_m011_packages(self) -> None:
        baseline = self.types.read_baseline()
        new_code = (
            "compiler/", "executor/", "exporters/", "verification/", "workflows/generation.py", "geometry/formats/",
            "instructions/", "workflows/instructions.py", "geometry/primitives.py",
        )
        self.assertEqual([entry for entry in baseline if any(f"src/shapein3d/{part}" in entry for part in new_code)], [])
        self.assertEqual([entry for entry in baseline if entry.startswith("scripts/")], [])


class SkipCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.skips = load("check_test_environment")

    def report(self, *cases: str) -> Path:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "junit.xml"
        path.write_text(f'<testsuites><testsuite>{"".join(cases)}</testsuite></testsuites>', encoding="utf-8")
        return path

    @staticmethod
    def case(name: str, inner: str = "") -> str:
        return f'<testcase classname="tests.t" name="{name}">{inner}</testcase>'

    def test_documented_skips_are_accepted_where_allowed(self) -> None:
        path = self.report(
            self.case("a"),
            self.case("b", '<skipped message="Pillow (the images extra) is not installed"/>'),
            self.case("c", '<skipped message="requires the optional geometry-mesh extra (numpy, trimesh, manifold3d)"/>'),
            self.case("d", '<skipped message="set SHAPEIN3D_VERIFY_DISTRIBUTION=1 (needs network)"/>'),
        )
        self.assertEqual(self.skips.check_report(path, "base", distribution=False), [])
        self.assertEqual(len(self.skips.check_report(path, "images", distribution=False)), 1)
        self.assertEqual(len(self.skips.check_report(path, "full", distribution=False)), 2)
        self.assertEqual(len(self.skips.check_report(path, "base", distribution=True)), 1)

    def test_undocumented_skips_failures_and_empty_reports_are_rejected(self) -> None:
        path = self.report(
            self.case("a", '<skipped message="flaky on CI"/>'),
            self.case("b", '<failure message="boom"/>'),
            self.case("c", '<error message="bad"/>'),
        )
        self.assertEqual(len(self.skips.check_report(path, "base", distribution=False)), 3)
        self.assertEqual(self.skips.check_report(self.report(), "base", distribution=False)[-1].endswith("no test cases"), True)


if __name__ == "__main__":
    unittest.main()
