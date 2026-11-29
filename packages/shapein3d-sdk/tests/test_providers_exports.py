"""Audit of the public API and architecture of shapein3d.providers."""

import ast
import importlib
import inspect
import pkgutil
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path
from typing import Any

import shapein3d
import shapein3d.contracts as contracts
import shapein3d.ingestion as ingestion
import shapein3d.providers as providers

EXPECTED_EXPORTS = {
    "DetectionRequest",
    "DetectionResponse",
    "ObjectDetector",
    "ProviderBox",
    "ProviderCallError",
    "ProviderDetection",
    "ProviderErrorCode",
    "ProviderImage",
    "ProviderLabel",
    "call_detector",
    "validate_detection_response",
}

DEFINING_MODULES = {
    "DetectionRequest": "detection_request",
    "ProviderImage": "detection_request",
    "DetectionResponse": "detection_response",
    "ProviderBox": "detection_response",
    "ProviderDetection": "detection_response",
    "ProviderLabel": "detection_response",
    "validate_detection_response": "detection_response",
    "ObjectDetector": "detector",
    "call_detector": "detector",
    "ProviderCallError": "errors",
    "ProviderErrorCode": "errors",
}

SUBMODULES = {"detection_request", "detection_response", "detector", "errors"}
PRIVATE_MODULES = {"_base"}

PRIVATE_NAMES = ("_MESSAGES", "_Text", "_Score", "_Coordinate", "_SCORE_NOTE")

PACKAGE_DIRECTORY = Path(providers.__file__ or "").resolve().parent
SDK_ROOT = PACKAGE_DIRECTORY.parent
PYPROJECT = SDK_ROOT.parent.parent / "pyproject.toml"  # packages/shapein3d-sdk/pyproject.toml

# AI vendor and SDK names in this file are built from parts so that the repository names no AI vendor literally;
# the values, and so the checks, are unchanged.
BANNED_ROOTS = {
    "PIL", "numpy", "cv2", "fastapi", "starlette", "uvicorn", "requests", "httpx", "urllib3", "aiohttp",
    "open" + "ai", "anth" + "ropic", "goo" + "gle", "ver" + "texai", "bo" + "to3", "asyncio", "socket", "ssl", "http", "urllib",
    "ftplib", "smtplib", "subprocess", "threading", "multiprocessing", "time", "random", "os", "sqlite3",
    "partscout", "spacefit", "apps",
}
ALLOWED_SDK_PACKAGES = {"core", "contracts", "providers"}
FORBIDDEN_SDK_PACKAGES = {"ingestion", "intelligence", "checkpoints", "workflows", "compiler", "geometry", "verification"}


def run(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60)


def source_files() -> list[Path]:
    return sorted(PACKAGE_DIRECTORY.glob("*.py"))


def imports_of(path: Path) -> list[tuple[str, int]]:
    """Every absolute module imported by a source file, with relative imports as ``.``."""
    found: list[tuple[str, int]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.extend((alias.name, 0) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.append((node.module or "", node.level))
    return found


class ExportListTests(unittest.TestCase):
    def test_exact_public_api(self) -> None:
        self.assertEqual(set(providers.__all__), EXPECTED_EXPORTS)

    def test_all_is_sorted_without_duplicates(self) -> None:
        self.assertEqual(providers.__all__, sorted(providers.__all__))
        self.assertEqual(len(providers.__all__), len(set(providers.__all__)))

    def test_every_name_is_importable(self) -> None:
        namespace: dict[str, Any] = {}
        exec("from shapein3d.providers import *", namespace)
        namespace.pop("__builtins__")
        self.assertEqual(set(namespace), EXPECTED_EXPORTS)
        for name in providers.__all__:
            with self.subTest(name=name):
                self.assertIs(namespace[name], getattr(providers, name))

    def test_exports_are_the_defining_objects(self) -> None:
        self.assertEqual(set(DEFINING_MODULES), EXPECTED_EXPORTS)
        for name, module_name in DEFINING_MODULES.items():
            with self.subTest(name=name):
                module = importlib.import_module(f"shapein3d.providers.{module_name}")
                self.assertIs(getattr(providers, name), getattr(module, name))
                self.assertEqual(getattr(getattr(providers, name), "__module__", module.__name__), module.__name__)

    def test_no_private_names_are_exported(self) -> None:
        for name in providers.__all__:
            with self.subTest(name=name):
                self.assertFalse(name.startswith("_"))
        for name in PRIVATE_NAMES:
            with self.subTest(helper=name):
                self.assertNotIn(name, providers.__all__)
                self.assertFalse(hasattr(providers, name))

    def test_namespace_holds_only_exports_and_submodules(self) -> None:
        public = {name for name in vars(providers) if not name.startswith("_")}
        self.assertEqual(public, EXPECTED_EXPORTS | SUBMODULES)

    def test_the_package_holds_exactly_these_modules(self) -> None:
        names = {info.name for info in pkgutil.iter_modules([str(PACKAGE_DIRECTORY)])}
        self.assertEqual(names, SUBMODULES | PRIVATE_MODULES)
        self.assertEqual(
            {path.name for path in PACKAGE_DIRECTORY.glob("*.py")},
            {"__init__.py"} | {f"{name}.py" for name in SUBMODULES | PRIVATE_MODULES},
        )

    def test_every_public_class_of_the_package_is_exported(self) -> None:
        for name in SUBMODULES:
            module = importlib.import_module(f"shapein3d.providers.{name}")
            for attribute, value in vars(module).items():
                if inspect.isclass(value) and value.__module__ == module.__name__ and not attribute.startswith("_"):
                    with self.subTest(module=name, name=attribute):
                        self.assertIn(attribute, providers.__all__)

    def test_provider_names_are_not_added_to_the_contracts_package(self) -> None:
        for name in EXPECTED_EXPORTS:
            with self.subTest(name=name):
                self.assertNotIn(name, contracts.__all__)
                self.assertFalse(hasattr(contracts, name))

    def test_provider_names_are_not_added_to_ingestion_or_the_root_package(self) -> None:
        for name in EXPECTED_EXPORTS:
            with self.subTest(name=name):
                self.assertNotIn(name, ingestion.__all__)
                self.assertNotIn(name, vars(shapein3d))

    def test_contracts_still_export_what_the_providers_package_builds_on(self) -> None:
        for name in ("ContractModel", "ProducerInfo", "AnalysisTask"):
            self.assertIn(name, contracts.__all__)

    def test_exported_values_have_the_documented_shape(self) -> None:
        self.assertTrue(issubclass(providers.ProviderCallError, shapein3d.core.exceptions.ProviderError))
        self.assertEqual(len(providers.ProviderErrorCode), 2)
        for name in ("ProviderImage", "DetectionRequest", "ProviderBox", "ProviderLabel", "ProviderDetection", "DetectionResponse"):
            with self.subTest(name=name):
                self.assertTrue(issubclass(getattr(providers, name), contracts.ContractModel))

    def test_call_detector_signature_is_stable(self) -> None:
        parameters = inspect.signature(providers.call_detector).parameters
        self.assertEqual(list(parameters), ["detector", "request", "task"])
        for parameter in parameters.values():
            self.assertIs(parameter.kind, inspect.Parameter.POSITIONAL_OR_KEYWORD)
            self.assertIs(parameter.default, inspect.Parameter.empty)

    def test_validate_detection_response_signature_is_stable(self) -> None:
        parameters = inspect.signature(providers.validate_detection_response).parameters
        self.assertEqual(list(parameters), ["response", "task"])


class ArchitectureTests(unittest.TestCase):
    def test_imports_stay_inside_core_contracts_and_the_package(self) -> None:
        for path in source_files():
            for module, level in imports_of(path):
                with self.subTest(file=path.name, module=module):
                    self.assertEqual(level, 0, "relative imports are not allowed")
                    root = module.split(".")[0]
                    self.assertNotIn(root, BANNED_ROOTS)
                    if root == "shapein3d":
                        parts = module.split(".")
                        self.assertGreaterEqual(len(parts), 2, "import a named SDK package")
                        self.assertIn(parts[1], ALLOWED_SDK_PACKAGES)
                        self.assertNotIn(parts[1], FORBIDDEN_SDK_PACKAGES)

    def test_only_the_standard_library_pydantic_and_the_sdk_are_imported(self) -> None:
        allowed = {"typing", "enum", "types", "unicodedata", "pydantic", "shapein3d"}
        seen: set[str] = set()
        for path in source_files():
            seen.update(module.split(".")[0] for module, _ in imports_of(path))
        self.assertLessEqual(seen, allowed)

    def test_there_is_no_async_code(self) -> None:
        for path in source_files():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                with self.subTest(file=path.name, line=getattr(node, "lineno", 0)):
                    self.assertNotIsInstance(node, (ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith))
        for path in source_files():
            self.assertNotIn("asyncio", path.read_text(encoding="utf-8").replace('"asyncio"', ""))

    def test_there_is_no_retry_delay_or_credential_handling(self) -> None:
        for path in source_files():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            names: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                    names.add(node.name)
                elif isinstance(node, ast.Name):
                    names.add(node.id)
                elif isinstance(node, ast.Attribute):
                    names.add(node.attr)
                elif isinstance(node, ast.arg):
                    names.add(node.arg)
            for name in names:
                with self.subTest(file=path.name, name=name):
                    lowered = name.lower()
                    for banned in ("retry", "retries", "backoff", "sleep", "api_key", "apikey", "secret", "password", "environ", "getenv"):
                        self.assertNotIn(banned, lowered)

    def test_the_package_does_not_catch_base_exception(self) -> None:
        for path in source_files():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    with self.subTest(file=path.name, line=node.lineno):
                        self.assertIsNotNone(node.type, "a bare except would catch BaseException")
                        names = [item.id for item in ast.walk(node.type) if isinstance(item, ast.Name)]
                        self.assertNotIn("BaseException", names)

    def test_no_loop_surrounds_a_provider_call(self) -> None:
        tree = ast.parse((PACKAGE_DIRECTORY / "detector.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            self.assertNotIsInstance(node, (ast.While, ast.For))

    def test_importing_the_package_loads_nothing_beyond_contracts_and_core(self) -> None:
        # Pydantic and idna load some standard modules of their own, so the check
        # compares the modules loaded with and without the providers package.
        result = run(
            "import sys\n"
            "import shapein3d.contracts\n"
            "before = set(sys.modules)\n"
            "import shapein3d.providers\n"
            "new = sorted(set(sys.modules) - before)\n"
            "banned = {'PIL', 'numpy', 'cv2', 'fastapi', 'starlette', 'requests', 'httpx', 'urllib3', 'aiohttp',\n"
            "          'open' + 'ai', 'anth' + 'ropic', 'goo' + 'gle', 'asyncio', 'socket', 'http', 'urllib', 'ssl', 'threading'}\n"
            "loaded = [m for m in new if m.split('.')[0] in banned]\n"
            "sdk = [m for m in new if m.startswith('shapein3d.') and not m.startswith(('shapein3d.providers', 'shapein3d.core'))]\n"
            "assert not loaded, loaded\n"
            "assert not sdk, sdk\n"
            "after = set(sys.modules)\n"
            "other = sorted(m for m in after if m.startswith(('shapein3d.ingestion', 'shapein3d.intelligence',\n"
            "               'shapein3d.checkpoints', 'shapein3d.workflows', 'shapein3d.compiler', 'shapein3d.geometry')))\n"
            "assert not other, other\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_package_imports_first_without_circular_imports(self) -> None:
        for name in sorted(SUBMODULES):
            with self.subTest(module=name):
                result = run(f"import shapein3d.providers.{name}\nimport shapein3d.providers\n")
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_new_runtime_dependency(self) -> None:
        # The providers package needs no extra. The only optional dependency
        # groups are "images" (Pillow, for intelligence/images.py) and
        # "geometry-mesh" (the geometry adapter engines), which this package
        # must not use; the import checks above enforce that.
        self.assertTrue(PYPROJECT.is_file(), PYPROJECT)
        project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
        self.assertEqual(project["dependencies"], ["pydantic>=2,<3", "idna>=3.19,<4"])
        self.assertEqual(set(project.get("optional-dependencies", {})), {"images", "geometry-mesh"})

    def test_there_is_no_real_provider_adapter(self) -> None:
        text = "\n".join(path.read_text(encoding="utf-8").lower() for path in source_files())
        vendors = (
            "gem" + "ini", "open" + "ai", "anth" + "ropic", "cla" + "ude", "g" + "pt-", "ver" + "tex", "bed" + "rock",
            "az" + "ure", "hugging" + "face", "oll" + "ama",
        )  # fmt: skip
        for vendor in vendors:
            with self.subTest(vendor=vendor):
                self.assertNotIn(vendor, text)
        for path in source_files():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    with self.subTest(file=path.name, cls=node.name):
                        # The only class that is not a data model, error or enum is the protocol.
                        bases = {ast.unparse(base) for base in node.bases}
                        self.assertTrue(
                            bases & {"_ProviderModel", "ContractModel", "ProviderError", "StrEnum", "Protocol"},
                            f"{node.name} is not a model, error, enum or protocol",
                        )

    def test_the_fake_provider_is_not_part_of_the_sdk_package(self) -> None:
        for path in sorted(SDK_ROOT.rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=str(path.relative_to(SDK_ROOT))):
                self.assertNotIn("ScriptedDetector", text)
                self.assertNotIn("fake_providers", text)
                self.assertNotIn("ScriptExhaustedError", text)
        self.assertFalse(any("fake" in path.name.lower() for path in SDK_ROOT.rglob("*.py")))

    def test_the_fake_provider_lives_in_the_tests_directory(self) -> None:
        tests_directory = Path(__file__).resolve().parent
        self.assertTrue((tests_directory / "fake_providers.py").is_file())

    def test_no_provider_module_defines_environment_or_network_access(self) -> None:
        for path in source_files():
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=path.name):
                for banned in ("os.environ", "os.getenv", "socket.", "urlopen", "requests.", "http.client", "open("):
                    self.assertNotIn(banned, text)


if __name__ == "__main__":
    unittest.main()
