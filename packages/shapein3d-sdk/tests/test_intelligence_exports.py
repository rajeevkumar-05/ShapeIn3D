"""Audit of the public API of shapein3d.intelligence and of IntelligenceError."""

import copy
import importlib
import inspect
import pickle
import pkgutil
import unittest
from pathlib import Path
from typing import Any

import shapein3d
import shapein3d.contracts as contracts
import shapein3d.intelligence as intelligence
import shapein3d.providers as providers
from shapein3d.core.exceptions import ShapeIn3DError
from shapein3d.intelligence import IntelligenceError, IntelligenceErrorCode

EXPECTED_EXPORTS = {
    "ImageLimits",
    "ImagePreparer",
    "IntelligenceError",
    "IntelligenceErrorCode",
    "MediaReader",
    "NormalizedDetections",
    "PreparedImage",
    "detect_image",
    "normalize_detection_response",
    "prepare_image",
    "read_verified_media",
}

DEFINING_MODULES = {
    "ImageLimits": "images",
    "ImagePreparer": "images",
    "PreparedImage": "images",
    "prepare_image": "images",
    "MediaReader": "media_access",
    "read_verified_media": "media_access",
    "NormalizedDetections": "normalization",
    "detect_image": "detection",
    "normalize_detection_response": "normalization",
    "IntelligenceError": "errors",
    "IntelligenceErrorCode": "errors",
}

SUBMODULES = {"detection", "errors", "images", "media_access", "normalization"}

PRIVATE_NAMES = (
    "_import_pillow", "_render", "_orientation", "_size_problem", "_header_problem",
    "_webp_canvas_size", "_is_webp", "_revalidated", "_MESSAGES", "_RENDITION_POLICY",
    "_png_structure_scan", "_png_structure_walk", "_trns_accepted", "_png_problem", "_policy_png_problem",
    "_pillow_version_supported", "_capabilities_present", "_pillow_bomb_problem", "_detected_format",
    "_valid_orientation", "_exif_orientation_value", "_TRNS_ALLOWED", "_PLTE_OPTIONAL", "_PLTE_REQUIRED",
)

EXPECTED_CODES = [
    ("IMAGE_SUPPORT_UNAVAILABLE", "image_support_unavailable"),
    ("IMAGE_SETTINGS_UNSAFE", "image_settings_unsafe"),
    ("IMAGE_UNVERIFIED", "image_unverified"),
    ("IMAGE_INTEGRITY_MISMATCH", "image_integrity_mismatch"),
    ("IMAGE_TOO_LARGE", "image_too_large"),
    ("UNSUPPORTED_IMAGE_FORMAT", "unsupported_image_format"),
    ("IMAGE_FORMAT_MISMATCH", "image_format_mismatch"),
    ("IMAGE_MULTI_FRAME", "image_multi_frame"),
    ("IMAGE_DECODE_FAILED", "image_decode_failed"),
]


class ExportListTests(unittest.TestCase):
    def test_exact_public_api(self) -> None:
        self.assertEqual(set(intelligence.__all__), EXPECTED_EXPORTS)

    def test_all_is_sorted_without_duplicates(self) -> None:
        self.assertEqual(intelligence.__all__, sorted(intelligence.__all__))
        self.assertEqual(len(intelligence.__all__), len(set(intelligence.__all__)))

    def test_every_name_is_importable(self) -> None:
        namespace: dict[str, Any] = {}
        exec("from shapein3d.intelligence import *", namespace)
        namespace.pop("__builtins__")
        self.assertEqual(set(namespace), EXPECTED_EXPORTS)

    def test_exports_are_the_defining_objects(self) -> None:
        self.assertEqual(set(DEFINING_MODULES), EXPECTED_EXPORTS)
        for name, module_name in DEFINING_MODULES.items():
            with self.subTest(name=name):
                module = importlib.import_module(f"shapein3d.intelligence.{module_name}")
                self.assertIs(getattr(intelligence, name), getattr(module, name))

    def test_namespace_holds_only_exports_and_submodules(self) -> None:
        public = {name for name in vars(intelligence) if not name.startswith("_")}
        self.assertEqual(public, EXPECTED_EXPORTS | SUBMODULES)
        directory = Path(intelligence.__file__ or "").resolve().parent
        self.assertEqual({info.name for info in pkgutil.iter_modules([str(directory)])}, SUBMODULES)

    def test_no_private_names_are_exported(self) -> None:
        for name in PRIVATE_NAMES:
            with self.subTest(name=name):
                self.assertNotIn(name, intelligence.__all__)
                self.assertFalse(hasattr(intelligence, name))

    def test_names_are_not_added_to_other_packages(self) -> None:
        for name in EXPECTED_EXPORTS:
            with self.subTest(name=name):
                self.assertNotIn(name, contracts.__all__)
                self.assertNotIn(name, providers.__all__)
                self.assertNotIn(name, vars(shapein3d))

    def test_prepare_image_signature_is_stable(self) -> None:
        parameters = inspect.signature(intelligence.prepare_image).parameters
        self.assertEqual(list(parameters), ["media", "data", "limits"])
        self.assertIs(parameters["media"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertIs(parameters["data"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertIs(parameters["limits"].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertIsNone(parameters["limits"].default)
        self.assertFalse(inspect.iscoroutinefunction(intelligence.prepare_image))

    def test_read_verified_media_signature_is_stable(self) -> None:
        parameters = inspect.signature(intelligence.read_verified_media).parameters
        self.assertEqual(list(parameters), ["media", "reader", "limits"])
        self.assertIs(parameters["media"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertIs(parameters["reader"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertIs(parameters["limits"].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertIsNone(parameters["limits"].default)
        self.assertFalse(inspect.iscoroutinefunction(intelligence.read_verified_media))

    def test_media_reader_signature_is_stable(self) -> None:
        parameters = inspect.signature(intelligence.MediaReader.read).parameters
        self.assertEqual(list(parameters), ["self", "media", "max_bytes"])
        self.assertIs(parameters["media"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertIs(parameters["max_bytes"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertFalse(inspect.iscoroutinefunction(intelligence.MediaReader.read))


class IntelligenceErrorTests(unittest.TestCase):
    def test_the_codes(self) -> None:
        self.assertEqual([(member.name, member.value) for member in IntelligenceErrorCode], EXPECTED_CODES)

    def test_the_codes_named_by_the_architecture_exist(self) -> None:
        self.assertEqual(IntelligenceErrorCode("image_too_large"), IntelligenceErrorCode.IMAGE_TOO_LARGE)
        self.assertEqual(IntelligenceErrorCode("image_decode_failed"), IntelligenceErrorCode.IMAGE_DECODE_FAILED)

    def test_every_code_has_a_fixed_message(self) -> None:
        messages = set()
        for code in IntelligenceErrorCode:
            with self.subTest(code=code.value):
                error = IntelligenceError(code)
                self.assertIs(error.code, code)
                self.assertTrue(str(error))
                self.assertEqual(error.args, (str(error),))
                messages.add(str(error))
        self.assertEqual(len(messages), len(IntelligenceErrorCode))

    def test_the_unavailable_message_names_the_extra(self) -> None:
        self.assertIn("shapein3d-sdk[images]", str(IntelligenceError(IntelligenceErrorCode.IMAGE_SUPPORT_UNAVAILABLE)))

    def test_a_code_value_is_accepted_and_an_unknown_code_is_rejected(self) -> None:
        self.assertIs(IntelligenceError("image_too_large").code, IntelligenceErrorCode.IMAGE_TOO_LARGE)  # type: ignore[arg-type]
        for value in ("provider_failed", "", None, 1):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    IntelligenceError(value)  # type: ignore[arg-type]

    def test_a_message_cannot_be_supplied(self) -> None:
        with self.assertRaises(TypeError):
            IntelligenceError(IntelligenceErrorCode.IMAGE_TOO_LARGE, "custom")  # type: ignore[call-arg]

    def test_it_belongs_to_the_sdk_hierarchy(self) -> None:
        self.assertEqual(IntelligenceError.__bases__, (ShapeIn3DError,))

    def test_it_pickles_and_copies_with_its_code(self) -> None:
        for code in IntelligenceErrorCode:
            error = IntelligenceError(code)
            for clone in (pickle.loads(pickle.dumps(error)), copy.copy(error), copy.deepcopy(error)):
                with self.subTest(code=code.value):
                    self.assertIs(clone.code, code)
                    self.assertEqual(str(clone), str(error))


if __name__ == "__main__":
    unittest.main()
