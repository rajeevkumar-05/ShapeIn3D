"""The CI workflow keeps its platform coverage (M013, M016): Ubuntu, Windows and macOS.

The workflow is YAML, and no YAML library is a test dependency, so the checks read the job blocks as text. They guard
the parts that a later edit could silently drop: the test matrix on every system, the macOS jobs, the comparison of
every determinism report with Ubuntu's, and the distribution job on every system.
"""

import re
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "sdk-ci.yml"


def job(text: str, name: str) -> str:
    """The block of the top-level job ``name`` (from its key to the next job key)."""
    match = re.search(rf"^  {name}:\n(.*?)(?=^  [a-z_-]+:\n|\Z)", text, flags=re.MULTILINE | re.DOTALL)
    assert match is not None, f"job {name!r} not found"
    return match.group(1)


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = WORKFLOW.read_text(encoding="utf-8").replace("\r\n", "\n")

    def test_test_matrix_covers_every_system(self) -> None:
        tests = job(self.text, "tests")
        self.assertIn("os: [ubuntu-latest, windows-latest]", tests)
        self.assertIn("config: [base, images, full]", tests)
        mac = re.findall(r"- os: macos-latest\n\s+os-name: macOS\n\s+config: (\w+)\n\s+extras: (\S+)", tests)
        self.assertEqual(mac, [("base", '""'), ("full", '"[images,geometry-mesh]"')])
        # every test job runs the whole suite and checks its skips, on every system
        self.assertIn("python -W error::DeprecationWarning -m pytest -q -p no:cacheprovider", tests)
        self.assertIn("scripts/check_test_environment.py ${{ matrix.config }} --junit", tests)
        self.assertIn("if: matrix.config == 'full'", tests)  # the determinism report, also on macOS full
        self.assertIn("fail-fast: false", tests)

    def test_every_determinism_report_is_compared_with_ubuntu(self) -> None:
        determinism = job(self.text, "determinism")
        self.assertIn("name: Cross-platform determinism (Ubuntu, Windows and macOS)", determinism)
        self.assertIn("needs: tests", determinism)
        self.assertIn("set -o pipefail", determinism)
        self.assertIn("for other in windows-latest macos-latest; do", determinism)
        self.assertIn('"$RUNNER_TEMP/determinism/determinism-ubuntu-latest.json"', determinism)
        self.assertIn('"$RUNNER_TEMP/determinism/determinism-$other.json" | tee -a "$GITHUB_STEP_SUMMARY" || status=1', determinism)
        self.assertIn('exit "$status"', determinism)  # both comparisons run; either difference fails the job

    def test_distribution_runs_on_every_system(self) -> None:
        distribution = job(self.text, "distribution")
        self.assertIn("os: [ubuntu-latest, windows-latest, macos-latest]", distribution)
        self.assertEqual(re.findall(r"os-name: (\w+)", distribution), ["Ubuntu", "Windows", "macOS"])
        self.assertIn('SHAPEIN3D_VERIFY_DISTRIBUTION: "1"', distribution)

    def test_no_step_hides_a_failure(self) -> None:
        self.assertNotIn("continue-on-error", self.text)
        self.assertEqual(re.findall(r"python-version: (.+)", self.text), ["${{ env.PYTHON_VERSION }}"] * 4)
        self.assertIn('PYTHON_VERSION: "3.12"', self.text)


if __name__ == "__main__":
    unittest.main()
