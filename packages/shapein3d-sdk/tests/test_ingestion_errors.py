import pickle
import subprocess
import sys
import unittest
from enum import StrEnum

from shapein3d.core.exceptions import ShapeIn3DError, ValidationError
from shapein3d.ingestion.errors import IngestionError, IngestionErrorCode

EXPECTED_CODES = [
    "invalid_filename",
    "empty_content",
    "unsupported_media_type",
    "media_kind_mismatch",
    "too_large",
    "invalid_stream",
    "read_failed",
    "write_failed",
    "invalid_media_input",
]


def run(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60)


class ErrorCodeTests(unittest.TestCase):
    def test_codes_are_stable(self) -> None:
        self.assertTrue(issubclass(IngestionErrorCode, StrEnum))
        self.assertEqual([code.value for code in IngestionErrorCode], EXPECTED_CODES)
        self.assertEqual(
            [code.name for code in IngestionErrorCode], [value.upper() for value in EXPECTED_CODES]
        )

    def test_codes_are_their_string_values(self) -> None:
        for code in IngestionErrorCode:
            with self.subTest(code=code.value):
                self.assertEqual(code, code.value)
                self.assertEqual(str(code), code.value)


class IngestionErrorTests(unittest.TestCase):
    def test_inherits_directly_from_shapein3d_error(self) -> None:
        self.assertEqual(IngestionError.__bases__, (ShapeIn3DError,))
        self.assertFalse(issubclass(IngestionError, ValidationError))
        self.assertTrue(issubclass(IngestionError, Exception))

    def test_every_code_has_a_fixed_message(self) -> None:
        messages = set()
        for code in IngestionErrorCode:
            with self.subTest(code=code.value):
                error = IngestionError(code)
                self.assertIs(error.code, code)
                message = str(error)
                self.assertTrue(message.endswith("."))
                self.assertEqual(str(IngestionError(code)), message)
                self.assertEqual(error.args, (message,))
                messages.add(message)
        self.assertEqual(len(messages), len(IngestionErrorCode))

    def test_string_values_are_accepted(self) -> None:
        error = IngestionError("too_large")  # type: ignore[arg-type]
        self.assertIs(error.code, IngestionErrorCode.TOO_LARGE)

    def test_unknown_codes_are_rejected(self) -> None:
        for value in ("unknown", "TOO_LARGE", "", None, 1):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    IngestionError(value)  # type: ignore[arg-type]

    def test_messages_contain_no_input_values(self) -> None:
        # Messages come from a fixed table, so nothing about the input can
        # appear in them, whatever caused the error.
        secret = "https://user:secret@example.com/évil\u202e.jpg"
        for code in IngestionErrorCode:
            try:
                try:
                    raise ValueError(secret)
                except ValueError as exc:
                    raise IngestionError(code) from exc
            except IngestionError as error:
                with self.subTest(code=code.value):
                    for text in (str(error), repr(error)):
                        for fragment in ("secret", "example.com", "user", ".jpg", "\u202e"):
                            self.assertNotIn(fragment, text)
                    self.assertTrue(str(error).isascii())

    def test_exception_chaining_is_preserved(self) -> None:
        cause = OSError("disk full")
        try:
            try:
                raise cause
            except OSError as exc:
                raise IngestionError(IngestionErrorCode.WRITE_FAILED) from exc
        except IngestionError as error:
            self.assertIs(error.__cause__, cause)
            self.assertTrue(error.__suppress_context__)
            self.assertNotIn("disk full", str(error))

    def test_catchable_as_shapein3d_error(self) -> None:
        with self.assertRaises(ShapeIn3DError) as ctx:
            raise IngestionError(IngestionErrorCode.EMPTY_CONTENT)
        self.assertEqual(ctx.exception.code, "empty_content")

    def test_pickle_round_trip_keeps_the_code(self) -> None:
        for code in IngestionErrorCode:
            with self.subTest(code=code.value):
                restored = pickle.loads(pickle.dumps(IngestionError(code)))
                self.assertIsInstance(restored, IngestionError)
                self.assertIs(restored.code, code)
                self.assertEqual(str(restored), str(IngestionError(code)))


class ImportIsolationTests(unittest.TestCase):
    def test_core_and_contracts_do_not_import_ingestion(self) -> None:
        for module in ("shapein3d", "shapein3d.core", "shapein3d.contracts"):
            with self.subTest(module=module):
                result = run(
                    "import sys\n"
                    f"import {module}\n"
                    "loaded = sorted(m for m in sys.modules if m.startswith('shapein3d.ingestion'))\n"
                    "assert not loaded, loaded\n"
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_foundation_modules_import_no_contracts_or_third_party_libraries(self) -> None:
        # Importing any shapein3d.ingestion submodule runs the package
        # __init__, which loads uploads and therefore the contracts. The
        # foundation modules' own imports are checked statically instead.
        import ast
        import inspect

        import shapein3d.ingestion.errors as errors
        import shapein3d.ingestion.limits as limits
        import shapein3d.ingestion.sniff as sniff

        allowed = {
            "errors": {"enum", "types", "shapein3d.core.exceptions"},
            "limits": {"dataclasses", "shapein3d.core.exceptions", "shapein3d.ingestion.sniff"},
            "sniff": set(),
        }
        for name, module in (("errors", errors), ("limits", limits), ("sniff", sniff)):
            tree = ast.parse(inspect.getsource(module))
            imported = {
                node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module
            } | {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
            with self.subTest(module=name):
                self.assertEqual(imported, allowed[name])

    def test_each_ingestion_module_imports_first_without_circular_imports(self) -> None:
        for module in ("errors", "limits", "sniff"):
            with self.subTest(module=module):
                result = run(f"import shapein3d.ingestion.{module}\nimport shapein3d.ingestion\n")
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
