"""The executor's closed operation table, static isolation and import behaviour (M009-T02)."""

import ast
import subprocess
import sys
import unittest
from pathlib import Path

from shapein3d.compiler import OPERATIONS
from shapein3d.executor import OPERATION_TABLE, REQUIRED_CAPABILITY

ROOT = Path(__file__).resolve().parent.parent
EXECUTOR = ROOT / "src" / "shapein3d" / "executor"
FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__", "open", "breakpoint", "input", "globals", "locals", "vars"}
FORBIDDEN_ATTRIBUTES = {"import_module", "system", "popen", "load_module", "exec_module"}
ALLOWED_SDK = {"shapein3d.core", "shapein3d.contracts", "shapein3d.compiler", "shapein3d.geometry", "shapein3d.assets"}


def run(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)


class OperationTableTests(unittest.TestCase):
    def test_the_table_is_exactly_the_ir_operations(self) -> None:
        self.assertEqual(set(OPERATION_TABLE), set(OPERATIONS))
        self.assertEqual(tuple(OPERATION_TABLE), OPERATIONS)
        self.assertEqual(set(REQUIRED_CAPABILITY), set(OPERATIONS))

    def test_the_table_is_read_only_and_holds_plain_functions(self) -> None:
        with self.assertRaises(TypeError):
            OPERATION_TABLE["box"] = lambda *a: None  # type: ignore[index]
        for name, handler in OPERATION_TABLE.items():
            with self.subTest(op=name):
                self.assertTrue(callable(handler))
                self.assertEqual(handler.__module__, "shapein3d.executor.operations")


class StaticIsolationTests(unittest.TestCase):
    def test_no_dynamic_code_and_only_allowed_imports(self) -> None:
        files = sorted(EXECUTOR.glob("*.py"))
        self.assertGreaterEqual(len(files), 7)
        for path in files:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                with self.subTest(file=path.name, line=getattr(node, "lineno", 0)):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                        self.assertNotIn(node.func.id, FORBIDDEN_CALLS)
                    if isinstance(node, ast.Attribute):
                        self.assertNotIn(node.attr, FORBIDDEN_ATTRIBUTES)
                    if isinstance(node, (ast.AsyncFunctionDef, ast.Await)):
                        self.fail("the executor is synchronous")
                    if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("shapein3d"):
                        top = ".".join(node.module.split(".")[:2])
                        self.assertTrue(top in ALLOWED_SDK or top == "shapein3d.executor", node.module)
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            self.assertFalse(alias.name.split(".")[0] in {"numpy", "trimesh", "manifold3d", "PIL", "os", "pathlib", "socket"})


class ImportTests(unittest.TestCase):
    def test_importing_the_executor_loads_no_engine(self) -> None:
        result = run(
            "import sys, shapein3d.executor\n"
            "banned = {'numpy', 'trimesh', 'manifold3d', 'PIL', 'scipy'}\n"
            "assert not banned & set(sys.modules), banned & set(sys.modules)\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_compiler_alone_still_loads_no_geometry_or_executor(self) -> None:
        result = run(
            "import sys, shapein3d.compiler\n"
            "assert not any(m.startswith(('shapein3d.geometry', 'shapein3d.executor')) for m in sys.modules)\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_primitives_and_transforms_run_with_the_engines_blocked(self) -> None:
        script = (
            "import sys\n"
            "for name in ('numpy', 'trimesh', 'manifold3d'):\n"
            "    sys.modules[name] = None\n"
            "from shapein3d.compiler import BoxNode, OutputSelection, GeometryDocument, TranslateNode, compile_geometry\n"
            "from shapein3d.contracts import Vector3D\n"
            "from shapein3d.executor import execute_plan\n"
            "doc = GeometryDocument.create(nodes=[BoxNode(id='b', size_x=1, size_y=2, size_z=3),"
            " TranslateNode(id='t', input='b', offset=Vector3D(x=1, y=0, z=0))], outputs=[OutputSelection(name='o', node='t')])\n"
            "result = execute_plan(compile_geometry(doc).plan_or_raise())\n"
            "assert result.ok and result.outputs[0].mesh.face_count == 12\n"
        )
        result = run(script)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
