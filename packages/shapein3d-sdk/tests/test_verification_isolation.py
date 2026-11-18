"""The verification package reads meshes and writes reports: no compiler, no executor, no I/O, no evaluation."""

import ast
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERIFICATION = ROOT / "src" / "shapein3d" / "verification"
FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__", "open", "breakpoint", "input", "globals", "locals", "vars"}
FORBIDDEN_ATTRIBUTES = {"import_module", "system", "popen", "load_module", "exec_module"}


def sources() -> list[Path]:
    files = sorted(VERIFICATION.glob("*.py"))
    assert files, "verification sources not found"
    return files


class VerificationIsolationTests(unittest.TestCase):
    def test_no_source_imports_the_compiler_or_the_executor(self) -> None:
        for path in sources():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                for name in names:
                    with self.subTest(file=path.name, module=name):
                        self.assertNotIn(name.split(".")[:2], (["shapein3d", "compiler"], ["shapein3d", "executor"]))

    def test_importing_verification_loads_neither_the_compiler_nor_the_executor_nor_an_engine(self) -> None:
        code = (
            "import sys, shapein3d.verification\n"
            "bad = [m for m in sys.modules if m.split('.')[:2] in (['shapein3d','compiler'], ['shapein3d','executor'])"
            " or m.split('.')[0] in ('numpy','trimesh','manifold3d','PIL')]\n"
            "print(','.join(sorted(bad)))\n"
        )
        done = subprocess.run([sys.executable, "-W", "error", "-c", code], capture_output=True, text=True, check=True)
        self.assertEqual(done.stdout.strip(), "")

    def test_no_dynamic_code_and_no_file_access(self) -> None:
        for path in sources():
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    with self.subTest(file=path.name, call=node.func.id):
                        self.assertNotIn(node.func.id, FORBIDDEN_CALLS)
                if isinstance(node, ast.Attribute):
                    with self.subTest(file=path.name, attribute=node.attr):
                        self.assertNotIn(node.attr, FORBIDDEN_ATTRIBUTES)

    def test_the_package_is_synchronous(self) -> None:
        for path in sources():
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                self.assertNotIsInstance(node, (ast.AsyncFunctionDef, ast.Await))


if __name__ == "__main__":
    unittest.main()
