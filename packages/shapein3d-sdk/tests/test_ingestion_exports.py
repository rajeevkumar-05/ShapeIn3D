"""Audit of the public API of shapein3d.ingestion."""

import hashlib
import inspect
import io
import subprocess
import sys
import unittest
from typing import Any

import shapein3d
import shapein3d.ingestion as ingestion
from shapein3d.contracts import MediaKind
from shapein3d.core.exceptions import ShapeIn3DError

EXPECTED_EXPORTS = {
    "IngestionError",
    "IngestionErrorCode",
    "IngestionLimits",
    "SNIFF_BYTES",
    "SUPPORTED_MEDIA_TYPES",
    "detect_media_type",
    "ingest_upload",
}

# Implementation details that must stay out of the public namespace.
PRIVATE_NAMES = (
    "_ingest_stream",
    "_read",
    "_write_all",
    "_flush",
    "_check_arguments",
    "_usable",
    "_ReadableBinary",
    "_WritableBinary",
    "_KINDS",
    "_MESSAGES",
    "_require_positive_int",
    "_require_media_types",
    "DEFAULT_CHUNK_SIZE",
)
SUBMODULES = ("errors", "limits", "sniff", "uploads")


def run(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60)


class ExportListTests(unittest.TestCase):
    def test_exact_public_api(self) -> None:
        self.assertEqual(set(ingestion.__all__), EXPECTED_EXPORTS)

    def test_all_is_sorted_without_duplicates(self) -> None:
        self.assertEqual(ingestion.__all__, sorted(ingestion.__all__))
        self.assertEqual(len(ingestion.__all__), len(set(ingestion.__all__)))

    def test_every_name_is_importable(self) -> None:
        namespace: dict[str, Any] = {}
        exec("from shapein3d.ingestion import *", namespace)
        namespace.pop("__builtins__")
        self.assertEqual(set(namespace), EXPECTED_EXPORTS)
        for name in ingestion.__all__:
            with self.subTest(name=name):
                self.assertIs(namespace[name], getattr(ingestion, name))

    def test_exports_are_the_defining_objects(self) -> None:
        from shapein3d.ingestion import errors, limits, sniff, uploads

        defining = {
            "IngestionError": errors,
            "IngestionErrorCode": errors,
            "IngestionLimits": limits,
            "SNIFF_BYTES": sniff,
            "SUPPORTED_MEDIA_TYPES": sniff,
            "detect_media_type": sniff,
            "ingest_upload": uploads,
        }
        self.assertEqual(set(defining), EXPECTED_EXPORTS)
        for name, module in defining.items():
            with self.subTest(name=name):
                self.assertIs(getattr(ingestion, name), getattr(module, name))

    def test_no_private_names_are_exported(self) -> None:
        for name in ingestion.__all__:
            with self.subTest(name=name):
                self.assertFalse(name.startswith("_"))
        for name in PRIVATE_NAMES:
            with self.subTest(helper=name):
                self.assertNotIn(name, ingestion.__all__)
                self.assertFalse(hasattr(ingestion, name))

    def test_namespace_holds_only_exports_and_submodules(self) -> None:
        public = {name for name in vars(ingestion) if not name.startswith("_")}
        self.assertEqual(public, EXPECTED_EXPORTS | set(SUBMODULES))

    def test_exported_values_have_the_documented_shape(self) -> None:
        self.assertEqual(ingestion.SNIFF_BYTES, 12)
        self.assertIsInstance(ingestion.SUPPORTED_MEDIA_TYPES, frozenset)
        self.assertEqual(len(ingestion.SUPPORTED_MEDIA_TYPES), 6)
        self.assertTrue(issubclass(ingestion.IngestionError, ShapeIn3DError))
        self.assertEqual(ingestion.IngestionError.__bases__, (ShapeIn3DError,))
        self.assertEqual(len(ingestion.IngestionErrorCode), 9)
        self.assertTrue(callable(ingestion.detect_media_type))

    def test_ingest_upload_signature_is_stable(self) -> None:
        parameters = inspect.signature(ingestion.ingest_upload).parameters
        self.assertEqual(list(parameters), ["stream", "sink", "limits", "original_filename", "expected_kind"])
        for name in ("stream", "sink"):
            self.assertIs(parameters[name].kind, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        for name in ("limits", "original_filename", "expected_kind"):
            self.assertIs(parameters[name].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertIs(parameters["limits"].default, inspect.Parameter.empty)
        self.assertIsNone(parameters["original_filename"].default)
        self.assertIsNone(parameters["expected_kind"].default)

    def test_root_package_does_not_re_export_ingestion(self) -> None:
        # Importing a subpackage makes it an attribute of its parent, so only
        # the exported names are checked, not the subpackage name itself.
        public = {name for name in vars(shapein3d) if not name.startswith("_")}
        self.assertFalse(public & EXPECTED_EXPORTS)
        self.assertEqual(shapein3d.__version__, "0.1.0")
        result = run(
            "import sys\n"
            "import shapein3d\n"
            "public = {n for n in vars(shapein3d) if not n.startswith('_')}\n"
            "assert public == set(), public\n"
            "assert not [m for m in sys.modules if m.startswith('shapein3d.')]\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class ImportBoundaryTests(unittest.TestCase):
    def test_root_core_and_contracts_do_not_import_ingestion(self) -> None:
        for module in ("shapein3d", "shapein3d.core", "shapein3d.contracts"):
            with self.subTest(module=module):
                result = run(
                    "import sys\n"
                    f"import {module}\n"
                    "loaded = sorted(m for m in sys.modules if m.startswith('shapein3d.ingestion'))\n"
                    "assert not loaded, loaded\n"
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_ingestion_loads_no_network_or_heavy_libraries(self) -> None:
        result = run(
            "import sys\n"
            "import shapein3d.ingestion\n"
            "banned = {'ssl', 'http', 'urllib3', 'requests', 'httpx', 'aiohttp', 'numpy', 'cv2', 'PIL',\n"
            "          'fastapi', 'starlette'}\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in banned\n"
            "                or m in {'urllib.request', 'http.client'})\n"
            "assert not loaded, loaded\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_every_module_imports_first_without_circular_imports(self) -> None:
        for module in ("shapein3d.ingestion", *(f"shapein3d.ingestion.{name}" for name in SUBMODULES)):
            with self.subTest(module=module):
                result = run(f"import {module}\nimport shapein3d.ingestion\nimport shapein3d.contracts\n")
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_importing_contracts_after_ingestion_changes_nothing(self) -> None:
        result = run(
            "import shapein3d.ingestion as i\n"
            "import shapein3d.contracts as c\n"
            "assert 'ingest_upload' not in c.__all__ and 'ImageInput' in c.__all__\n"
            "assert 'ImageInput' not in i.__all__\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class PackageUsageTests(unittest.TestCase):
    def test_upload_through_the_package_namespace_only(self) -> None:
        data = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 4
        sink = io.BytesIO()
        media = ingestion.ingest_upload(
            io.BytesIO(data),
            sink,
            limits=ingestion.IngestionLimits(max_bytes=10_000),
            original_filename="plan.png",
            expected_kind=MediaKind.IMAGE,
        )
        self.assertEqual(media.media_type, "image/png")
        self.assertEqual(media.byte_size, len(data))
        self.assertEqual(media.sha256, hashlib.sha256(data).hexdigest())
        self.assertEqual(media.source.original_filename, "plan.png")
        self.assertEqual(sink.getvalue(), data)

    def test_errors_are_catchable_through_the_package_namespace(self) -> None:
        with self.assertRaises(ingestion.IngestionError) as ctx:
            ingestion.ingest_upload(
                io.BytesIO(b"<svg/>"), io.BytesIO(), limits=ingestion.IngestionLimits(max_bytes=100)
            )
        self.assertIs(ctx.exception.code, ingestion.IngestionErrorCode.UNSUPPORTED_MEDIA_TYPE)
        self.assertIsInstance(ctx.exception, ShapeIn3DError)

    def test_detection_through_the_package_namespace(self) -> None:
        self.assertEqual(ingestion.detect_media_type(b"%PDF-1.7"), "application/pdf")
        self.assertIn("application/pdf", ingestion.SUPPORTED_MEDIA_TYPES)
        self.assertIsNone(ingestion.detect_media_type(b"<html>"))


if __name__ == "__main__":
    unittest.main()
