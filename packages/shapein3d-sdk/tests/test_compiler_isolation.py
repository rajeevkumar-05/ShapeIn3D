"""Security and isolation of the geometry compiler (M009-T01).

The compiler reads data and writes data. These tests check, statically and at run time, that it
evaluates nothing, imports nothing dynamically, opens no file or socket, and loads neither the
geometry package nor any optional engine. ``test_import_boundaries`` already limits the compiler
to ``shapein3d.core`` and ``shapein3d.contracts``.
"""

import ast
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from pydantic import ValidationError

from compiler_samples import bracket, document
from shapein3d.compiler import SourceAnnotation, compile_geometry

ROOT = Path(__file__).resolve().parent.parent
COMPILER = ROOT / "src" / "shapein3d" / "compiler"

ALLOWED_MODULES = {
    "hashlib", "heapq", "json", "collections.abc", "enum", "types", "typing",
    "pydantic", "shapein3d.contracts", "shapein3d.core.exceptions",
    "shapein3d.compiler", "shapein3d.compiler.compiler", "shapein3d.compiler.diagnostics",
    "shapein3d.compiler.ir", "shapein3d.compiler.limits", "shapein3d.compiler.plan",
}
"""Every module the compiler may import. Anything else is a new dependency and must be justified."""

FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__", "open", "breakpoint", "input", "globals", "locals", "vars"}
FORBIDDEN_ATTRIBUTES = {"import_module", "system", "popen", "load_module", "exec_module"}


def sources() -> list[Path]:
    files = sorted(COMPILER.glob("*.py"))
    assert files, "compiler sources not found"
    return files


class StaticIsolationTests(unittest.TestCase):
    def test_only_the_listed_modules_are_imported(self) -> None:
        for path in sources():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    self.assertEqual(node.level, 0, path.name)
                    names = [node.module or ""]
                else:
                    continue
                for name in names:
                    with self.subTest(file=path.name, module=name):
                        self.assertIn(name, ALLOWED_MODULES)

    def test_no_evaluation_dynamic_import_or_process_access(self) -> None:
        for path in sources():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, FORBIDDEN_CALLS, f"{path.name}:{node.lineno}")
                if isinstance(node, ast.Attribute):
                    self.assertNotIn(node.attr, FORBIDDEN_ATTRIBUTES, f"{path.name}:{node.lineno}")
                if isinstance(node, (ast.AsyncFunctionDef, ast.Await)):
                    self.fail(f"{path.name}:{node.lineno} is asynchronous")


class RuntimeIsolationTests(unittest.TestCase):
    def test_text_in_a_document_is_never_executed(self) -> None:
        payload = "__import__('os').system('echo pwned')"
        doc = bracket()
        doc = doc.model_copy(update={"name": payload, "nodes": (doc.nodes[0].model_copy(update={"annotation": SourceAnnotation(label=payload, source=payload)}),) + doc.nodes[1:]})
        with mock.patch("os.system", side_effect=AssertionError("executed")), mock.patch("builtins.eval", side_effect=AssertionError("evaluated")), mock.patch("builtins.exec", side_effect=AssertionError("executed")):
            self.assertTrue(compile_geometry(doc).succeeded)
            data = json.loads(doc.model_dump_json())
            data["nodes"][0]["op"] = payload
            self.assertEqual([d.code.value for d in compile_geometry(data).errors], ["unsupported_operation"])

    def test_no_file_or_network_access_during_compilation(self) -> None:
        with mock.patch("socket.socket", side_effect=AssertionError("network")), mock.patch("builtins.open", side_effect=AssertionError("file")):
            self.assertTrue(compile_geometry(bracket().model_dump_json()).succeeded)

    def test_the_compiler_loads_neither_geometry_nor_any_optional_library(self) -> None:
        script = (
            "import sys, importlib.abc\n"
            "BLOCKED = {'numpy', 'trimesh', 'manifold3d', 'scipy', 'PIL', 'networkx', 'requests', 'httpx', 'urllib3'}\n"
            "class Block(importlib.abc.MetaPathFinder):\n"
            "    def find_spec(self, name, path, target=None):\n"
            "        if name.split('.')[0] in BLOCKED:\n"
            "            raise ImportError('blocked: ' + name)\n"
            "sys.meta_path.insert(0, Block())\n"
            "import shapein3d.compiler as c\n"
            "doc = c.GeometryDocument.create(nodes=[c.BoxNode(id='a', size_x=1, size_y=1, size_z=1)], outputs=[c.OutputSelection(name='o', node='a')])\n"
            "assert c.compile_geometry(doc).succeeded\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in BLOCKED)\n"
            "assert not loaded, loaded\n"
            "sdk = sorted({m.split('.')[1] for m in sys.modules if m.startswith('shapein3d.')})\n"
            "assert set(sdk) <= {'compiler', 'contracts', 'core'}, sdk\n"
            "print('ok')\n"
        )
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120, cwd=ROOT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "ok")

    def test_documents_hold_no_code_objects(self) -> None:
        with self.assertRaises(ValidationError):
            document([lambda: None], [("o", "a")])  # type: ignore[list-item]


if __name__ == "__main__":
    unittest.main()
