"""Tests for the analysis task, confidence rule and confidence policy contracts."""

import hashlib
import inspect
import json
import math
import os
import re
import subprocess
import sys
import unicodedata
import unittest
from typing import Any
from unittest import mock

from pydantic import ValidationError as PydanticValidationError

import shapein3d
import shapein3d.contracts as contracts
import shapein3d.contracts.tasks as tasks_module
from shapein3d.contracts import (
    AnalysisTask,
    ConfidencePolicy,
    ConfidenceRule,
    ContractModel,
    compute_task_sha256,
)
from shapein3d.contracts._base import _CONFIDENCE_DESCRIPTION
from shapein3d.contracts.tasks import _canonical_task_json

POLICY_ID = "oriented-png-rgb-white-v1"
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")

PREVIOUS_EXPORTS = {
    "A4_PAPER", "AnalysisResult", "BoundingBox", "CalibrationKind", "ContractModel",
    "Detection", "DimensionKind", "DocumentInput", "ExportFormat", "ID1_CARD",
    "ImageInput", "ImageSize", "LengthUnit", "MarkerDictionary", "MarkerReference",
    "Measurement", "MeasurementInterval", "MeasurementMethod", "MeasurementProvenance",
    "MeasurementSet", "MeasurementStatus", "MediaInput", "MediaKind", "MediaRef",
    "MediaSource", "MediaSourceKind", "PhysicalMeasurementProvenance",
    "PlanarReferenceProvenance", "PlaneHomography", "Point2D", "ProducerInfo",
    "RectangleReference", "ReferenceDefinition", "ReferenceKind", "ReferenceObservation",
    "ReferenceSizeStatus", "SingleViewEstimateProvenance", "SpecificationProvenance",
    "Target", "US_LETTER_PAPER", "UploadSource", "UrlSource", "UserInputProvenance",
    "VideoInput",
}  # fmt: skip
NEW_EXPORTS = {"AnalysisTask", "ConfidencePolicy", "ConfidenceRule", "compute_task_sha256"}


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


def task_input(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {"instructions": "Identify mechanical fasteners.", "max_detections": 20}
    data.update(overrides)
    return data


def rule_input(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "provider": "acme-vision",
        "model_name": "acme-det",
        "model_version": "2.1.0",
        "min_detection_confidence": 0.5,
        "min_identity_confidence": 0.55,
        "ambiguity_margin": 0.15,
    }
    data.update(overrides)
    return data


def digest(task: AnalysisTask, **overrides: Any) -> str:
    arguments: dict[str, Any] = {
        "workflow_name": "detection",
        "workflow_version": 1,
        "rendition_policy": POLICY_ID,
    }
    arguments.update(overrides)
    return compute_task_sha256(task, **arguments)


def run(script: str, **environment: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, **environment)
    return subprocess.run(
        [sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60, env=env
    )


# Golden vectors. The canonical bytes were written by hand from the
# specification, and the digests were computed from those bytes with
# hashlib and, separately, with .NET's SHA-256. Nothing here is produced by
# the code under test.
VECTORS: list[dict[str, Any]] = [
    {
        "name": "open vocabulary",
        "task": task_input(),
        "workflow": ("detection", 1, "oriented-png-rgb-white-v1"),
        "canonical": (
            b'{"digest_version":1,"instructions":"Identify mechanical fasteners.",'
            b'"label_vocabulary":null,"max_detections":20,'
            b'"rendition_policy":"oriented-png-rgb-white-v1",'
            b'"workflow":{"name":"detection","version":1}}'
        ),
        "sha256": "24b6c9477cfdeff7fc2e448a0ac424549f0be3005f2a3f2ca45da3514497819f",
    },
    {
        "name": "vocabulary sorted by code point, case kept",
        "task": task_input(
            instructions="Find parts.", label_vocabulary=("Washer", "bolt", "Nut"), max_detections=5
        ),
        "workflow": ("detection", 1, "oriented-png-rgb-white-v1"),
        "canonical": (
            b'{"digest_version":1,"instructions":"Find parts.",'
            b'"label_vocabulary":["Nut","Washer","bolt"],"max_detections":5,'
            b'"rendition_policy":"oriented-png-rgb-white-v1",'
            b'"workflow":{"name":"detection","version":1}}'
        ),
        "sha256": "7bda171f66e99d029c01f987dcf1e4fd3c1e466ade2506730d67cd0cc1505c33",
    },
    {
        "name": "NFD text, mixed line endings, escapes and non-ASCII",
        "task": task_input(
            instructions='Cafe\u0301 \u2603 "x" a\\b\ttab\r\nline2\rline3\nline4',
            label_vocabulary=("e\u0301clair", "Zebra", "apple"),
            max_detections=100,
        ),
        "workflow": ("detection-v2", 12, "p"),
        "canonical": (
            b'{"digest_version":1,'
            b'"instructions":"Caf\xc3\xa9 \xe2\x98\x83 \\"x\\" a\\\\b\\ttab\\nline2\\nline3\\nline4",'
            b'"label_vocabulary":["Zebra","apple","\xc3\xa9clair"],"max_detections":100,'
            b'"rendition_policy":"p","workflow":{"name":"detection-v2","version":12}}'
        ),
        "sha256": "047a91b3140cd5a0cb9935f1bbefd92ee17cf600211a82720bca9f6f6b1de9b3",
    },
    {
        "name": "letter case differs from the second vector",
        "task": task_input(
            instructions="find parts.", label_vocabulary=("Washer", "bolt", "Nut"), max_detections=5
        ),
        "workflow": ("detection", 1, "oriented-png-rgb-white-v1"),
        "canonical": (
            b'{"digest_version":1,"instructions":"find parts.",'
            b'"label_vocabulary":["Nut","Washer","bolt"],"max_detections":5,'
            b'"rendition_policy":"oriented-png-rgb-white-v1",'
            b'"workflow":{"name":"detection","version":1}}'
        ),
        "sha256": "08d38c715638a0953f911b9c7c816f9764903542eddc048d2b7cf44d2a82761a",
    },
    {
        "name": "internal whitespace differs from the second vector",
        "task": task_input(
            instructions="Find  parts.", label_vocabulary=("Washer", "bolt", "Nut"), max_detections=5
        ),
        "workflow": ("detection", 1, "oriented-png-rgb-white-v1"),
        "canonical": (
            b'{"digest_version":1,"instructions":"Find  parts.",'
            b'"label_vocabulary":["Nut","Washer","bolt"],"max_detections":5,'
            b'"rendition_policy":"oriented-png-rgb-white-v1",'
            b'"workflow":{"name":"detection","version":1}}'
        ),
        "sha256": "38eb99b0768a5c5b69c6f1a5f7b165bce9132c59e391080f090dc39423a2247f",
    },
    {
        "name": "control characters: escaped U+001F, raw DEL and U+2028",
        "task": task_input(instructions="a\x1fb\x7fc\u2028d", max_detections=1),
        "workflow": ("w", 1, "p"),
        "canonical": (
            b'{"digest_version":1,"instructions":"a\\u001fb\x7fc\xe2\x80\xa8d",'
            b'"label_vocabulary":null,"max_detections":1,'
            b'"rendition_policy":"p","workflow":{"name":"w","version":1}}'
        ),
        "sha256": "1cef129d2f78b0e405e35c9c301f9ed93387730ca7eeda33054354f8a97897e4",
    },
]


def vector_digest(vector: dict[str, Any]) -> str:
    name, version, policy = vector["workflow"]
    return compute_task_sha256(
        AnalysisTask(**vector["task"]),
        workflow_name=name,
        workflow_version=version,
        rendition_policy=policy,
    )


def vector_canonical(vector: dict[str, Any]) -> bytes:
    name, version, policy = vector["workflow"]
    return _canonical_task_json(AnalysisTask(**vector["task"]), name, version, policy)


class AnalysisTaskInstructionsTests(unittest.TestCase):
    def test_valid_task(self) -> None:
        task = AnalysisTask(**task_input())
        self.assertEqual(task.instructions, "Identify mechanical fasteners.")
        self.assertIsNone(task.label_vocabulary)
        self.assertEqual(task.max_detections, 20)

    def test_instructions_are_required(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisTask(max_detections=1)  # type: ignore[call-arg]
        self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_empty_and_blank_instructions_are_rejected(self) -> None:
        for value in ("", " ", "   ", "\t\n", "\u00a0"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisTask(**task_input(instructions=value))
                self.assertEqual(error_types(ctx.exception), {"string_too_short"})

    def test_length_limit_is_4000_characters(self) -> None:
        self.assertEqual(len(AnalysisTask(**task_input(instructions="x" * 4000)).instructions), 4000)
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisTask(**task_input(instructions="x" * 4001))
        self.assertEqual(error_types(ctx.exception), {"string_too_long"})

    def test_length_counts_characters_not_bytes(self) -> None:
        self.assertEqual(len(AnalysisTask(**task_input(instructions="\U0001f600" * 4000)).instructions), 4000)
        self.assertEqual(len(AnalysisTask(**task_input(instructions="\u00e9" * 4000)).instructions), 4000)
        with self.assertRaises(PydanticValidationError):
            AnalysisTask(**task_input(instructions="\U0001f600" * 4001))

    def test_surrounding_whitespace_is_removed_before_the_length_check(self) -> None:
        task = AnalysisTask(**task_input(instructions="  " + "x" * 4000 + "\n "))
        self.assertEqual(task.instructions, "x" * 4000)

    def test_internal_whitespace_line_endings_and_case_are_kept(self) -> None:
        text = "Find  Bolts\tAND\r\nNuts\n\n  indented \rOK"
        self.assertEqual(AnalysisTask(**task_input(instructions="  " + text + "  ")).instructions, text)

    def test_text_is_not_normalized_in_storage(self) -> None:
        decomposed = "Cafe\u0301"
        task = AnalysisTask(**task_input(instructions=decomposed))
        self.assertEqual(task.instructions, decomposed)
        self.assertNotEqual(task.instructions, unicodedata.normalize("NFC", decomposed))

    def test_non_strings_are_rejected(self) -> None:
        for value in (None, 123, 1.5, True, b"bytes", ["a"]):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisTask(**task_input(instructions=value))
                self.assertEqual(error_types(ctx.exception), {"string_type"})

    def test_lone_surrogates_are_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError):
            AnalysisTask(**task_input(instructions="a\ud800b"))


class AnalysisTaskVocabularyTests(unittest.TestCase):
    def test_none_means_an_open_vocabulary_and_is_the_default(self) -> None:
        self.assertIsNone(AnalysisTask(**task_input()).label_vocabulary)
        self.assertIsNone(AnalysisTask(**task_input(label_vocabulary=None)).label_vocabulary)

    def test_valid_vocabulary_is_a_tuple_in_the_given_order(self) -> None:
        task = AnalysisTask(**task_input(label_vocabulary=["bolt", "Nut", "washer"]))
        self.assertEqual(task.label_vocabulary, ("bolt", "Nut", "washer"))
        self.assertIsInstance(task.label_vocabulary, tuple)

    def test_single_entry_is_valid(self) -> None:
        self.assertEqual(AnalysisTask(**task_input(label_vocabulary=("bolt",))).label_vocabulary, ("bolt",))

    def test_empty_vocabulary_is_rejected(self) -> None:
        for value in ((), []):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisTask(**task_input(label_vocabulary=value))
                self.assertEqual(error_types(ctx.exception), {"too_short"})

    def test_limit_is_200_entries(self) -> None:
        entries = tuple(f"label {index}" for index in range(201))
        self.assertEqual(len(AnalysisTask(**task_input(label_vocabulary=entries[:200])).label_vocabulary or ()), 200)
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisTask(**task_input(label_vocabulary=entries))
        self.assertEqual(error_types(ctx.exception), {"too_long"})

    def test_entries_are_stripped_and_must_not_be_blank(self) -> None:
        self.assertEqual(
            AnalysisTask(**task_input(label_vocabulary=("  bolt ", "\tnut\n"))).label_vocabulary,
            ("bolt", "nut"),
        )
        for entry in ("", "   "):
            with self.subTest(entry=entry):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisTask(**task_input(label_vocabulary=("bolt", entry)))
                self.assertEqual(error_types(ctx.exception), {"string_too_short"})

    def test_non_string_entries_and_plain_strings_are_rejected(self) -> None:
        for value in ((1,), (None,), ("bolt", 2.5), (b"bolt",), "bolt"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    AnalysisTask(**task_input(label_vocabulary=value))

    def test_exact_duplicates_are_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisTask(**task_input(label_vocabulary=("bolt", "nut", "bolt")))
        self.assertEqual(error_types(ctx.exception), {"value_error"})
        message = str(ctx.exception)
        self.assertIn("label_vocabulary[2] duplicates label_vocabulary[0]", message)

    def test_entries_that_differ_only_by_surrounding_whitespace_are_duplicates(self) -> None:
        with self.assertRaises(PydanticValidationError):
            AnalysisTask(**task_input(label_vocabulary=("bolt", " bolt ")))

    def test_unicode_equivalent_entries_are_duplicates(self) -> None:
        pairs = (
            ("\u00e9", "e\u0301"),  # e acute: precomposed and decomposed
            ("\u00c5", "A\u030a"),  # A ring: precomposed and decomposed
            ("\u212b", "\u00c5"),  # angstrom sign normalizes to A ring
            ("\u1e0b\u0323", "\u1e0d\u0307"),  # same marks in a different order
        )
        for first, second in pairs:
            for ordered in ((first, second), (second, first)):
                with self.subTest(entries=ordered):
                    with self.assertRaises(PydanticValidationError) as ctx:
                        AnalysisTask(**task_input(label_vocabulary=("other", *ordered)))
                    self.assertIn("NFC", str(ctx.exception))

    def test_stored_entries_are_not_rewritten_by_normalization(self) -> None:
        task = AnalysisTask(**task_input(label_vocabulary=("e\u0301clair", "\u00c5ngstr\u00f6m")))
        self.assertEqual(task.label_vocabulary, ("e\u0301clair", "\u00c5ngstr\u00f6m"))
        self.assertNotEqual(task.label_vocabulary[0] if task.label_vocabulary else "", "\u00e9clair")

    def test_case_differences_and_compatibility_forms_are_not_duplicates(self) -> None:
        # Uniqueness uses NFC, not NFKC and not case folding.
        for entries in (("Nut", "nut"), ("\ufb01", "fi"), ("\uff21", "A"), ("a b", "a  b")):
            with self.subTest(entries=entries):
                task = AnalysisTask(**task_input(label_vocabulary=entries))
                self.assertEqual(task.label_vocabulary, entries)


class AnalysisTaskMaxDetectionsTests(unittest.TestCase):
    def test_boundaries_are_accepted(self) -> None:
        for value in (1, 2, 50, 99, 100):
            with self.subTest(value=value):
                self.assertEqual(AnalysisTask(**task_input(max_detections=value)).max_detections, value)

    def test_out_of_range_is_rejected(self) -> None:
        for value, expected in ((0, "greater_than_equal"), (-1, "greater_than_equal"), (101, "less_than_equal"), (10**9, "less_than_equal")):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisTask(**task_input(max_detections=value))
                self.assertEqual(error_types(ctx.exception), {expected})

    def test_booleans_are_rejected(self) -> None:
        for value in (True, False):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisTask(**task_input(max_detections=value))
                self.assertEqual(error_types(ctx.exception), {"int_type"})

    def test_only_integers_are_accepted(self) -> None:
        for value in (5.0, 5.5, "5", None, math.nan, math.inf):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    AnalysisTask(**task_input(max_detections=value))

    def test_json_floats_and_booleans_are_rejected(self) -> None:
        for text in ('{"instructions":"a","max_detections":5.0}', '{"instructions":"a","max_detections":true}'):
            with self.subTest(text=text):
                with self.assertRaises(PydanticValidationError):
                    AnalysisTask.model_validate_json(text)

    def test_max_detections_is_required(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisTask(instructions="a")  # type: ignore[call-arg]
        self.assertEqual(error_types(ctx.exception), {"missing"})


class AnalysisTaskContractTests(unittest.TestCase):
    def test_is_a_frozen_contract_without_extra_fields(self) -> None:
        task = AnalysisTask(**task_input(label_vocabulary=("bolt",)))
        self.assertIsInstance(task, ContractModel)
        with self.assertRaises(PydanticValidationError):
            task.max_detections = 5  # type: ignore[misc]
        with self.assertRaises(PydanticValidationError):
            task.label_vocabulary = ("nut",)  # type: ignore[misc]
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisTask(**task_input(api_key="secret"))
        self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_equal_tasks_are_equal_and_hashable(self) -> None:
        first = AnalysisTask(**task_input(label_vocabulary=("a", "b")))
        second = AnalysisTask(**task_input(label_vocabulary=["a", "b"]))
        self.assertEqual(first, second)
        self.assertEqual(hash(first), hash(second))
        self.assertNotEqual(first, AnalysisTask(**task_input(label_vocabulary=("b", "a"))))

    def test_json_round_trip(self) -> None:
        for task in (
            AnalysisTask(**task_input()),
            AnalysisTask(**task_input(label_vocabulary=("bolt", "e\u0301clair"), instructions="a\r\nb \u2603")),
        ):
            with self.subTest(task=task):
                restored = AnalysisTask.model_validate_json(task.model_dump_json())
                self.assertEqual(restored, task)
                self.assertEqual(AnalysisTask.model_validate(task.model_dump()), task)
                self.assertIsInstance(restored.label_vocabulary, (tuple, type(None)))

    def test_changed_copy_is_rejected_when_validated_again(self) -> None:
        task = AnalysisTask(**task_input())
        changed = task.model_copy(update={"max_detections": 0})
        with self.assertRaises(PydanticValidationError):
            AnalysisTask.model_validate(changed)

    def test_json_schema(self) -> None:
        schema = AnalysisTask.model_json_schema()
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(set(schema["required"]), {"instructions", "max_detections"})
        properties = schema["properties"]
        for name, field in properties.items():
            self.assertTrue(field.get("description"), name)
        self.assertEqual(properties["instructions"]["maxLength"], 4000)
        self.assertEqual(properties["max_detections"]["minimum"], 1)
        self.assertEqual(properties["max_detections"]["maximum"], 100)
        array = next(item for item in properties["label_vocabulary"]["anyOf"] if item.get("type") == "array")
        self.assertEqual((array["minItems"], array["maxItems"]), (1, 200))
        self.assertIn("secrets", properties["instructions"]["description"])


class ConfidenceRuleTests(unittest.TestCase):
    def test_valid_rule(self) -> None:
        rule = ConfidenceRule(**rule_input())
        self.assertEqual(
            (rule.provider, rule.model_name, rule.model_version),
            ("acme-vision", "acme-det", "2.1.0"),
        )
        self.assertEqual(
            (rule.min_detection_confidence, rule.min_identity_confidence, rule.ambiguity_margin),
            (0.5, 0.55, 0.15),
        )

    def test_values_are_stored_exactly(self) -> None:
        for value in (0.1, 0.55, 0.123456789012345, 1e-300, 0.9999999999999999):
            with self.subTest(value=value):
                rule = ConfidenceRule(**rule_input(min_detection_confidence=value))
                self.assertEqual(rule.min_detection_confidence, value)
                self.assertEqual(ConfidenceRule.model_validate_json(rule.model_dump_json()), rule)

    def test_boundaries_are_accepted_for_every_threshold(self) -> None:
        for field in ("min_detection_confidence", "min_identity_confidence", "ambiguity_margin"):
            for value in (0.0, 1.0, 0, 1):
                with self.subTest(field=field, value=value):
                    rule = ConfidenceRule(**rule_input(**{field: value}))
                    self.assertEqual(getattr(rule, field), float(value))

    def test_out_of_range_is_rejected_for_every_threshold(self) -> None:
        for field in ("min_detection_confidence", "min_identity_confidence", "ambiguity_margin"):
            for value, expected in ((-0.01, "greater_than_equal"), (1.01, "less_than_equal"), (2, "less_than_equal"), (-1, "greater_than_equal")):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(PydanticValidationError) as ctx:
                        ConfidenceRule(**rule_input(**{field: value}))
                    self.assertEqual(error_types(ctx.exception), {expected})

    def test_non_finite_values_are_rejected(self) -> None:
        for field in ("min_detection_confidence", "min_identity_confidence", "ambiguity_margin"):
            for value in (math.nan, math.inf, -math.inf):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(PydanticValidationError):
                        ConfidenceRule(**rule_input(**{field: value}))

    def test_booleans_strings_and_none_are_rejected(self) -> None:
        for field in ("min_detection_confidence", "min_identity_confidence", "ambiguity_margin"):
            for value in (True, False, "0.5", None):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(PydanticValidationError):
                        ConfidenceRule(**rule_input(**{field: value}))

    def test_thresholds_are_required(self) -> None:
        for field in ("min_detection_confidence", "min_identity_confidence", "ambiguity_margin"):
            data = rule_input()
            del data[field]
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ConfidenceRule(**data)
                self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_model_version_is_required_but_may_be_none(self) -> None:
        self.assertIsNone(ConfidenceRule(**rule_input(model_version=None)).model_version)
        data = rule_input()
        del data["model_version"]
        with self.assertRaises(PydanticValidationError) as ctx:
            ConfidenceRule(**data)
        self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_blank_text_is_rejected_and_not_turned_into_none(self) -> None:
        for field in ("provider", "model_name", "model_version"):
            for value in ("", "  "):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(PydanticValidationError) as ctx:
                        ConfidenceRule(**rule_input(**{field: value}))
                    self.assertEqual(error_types(ctx.exception), {"string_too_short"})

    def test_text_fields_are_stripped_and_strict(self) -> None:
        rule = ConfidenceRule(**rule_input(provider=" acme ", model_name="\tdet\n", model_version=" 1 "))
        self.assertEqual((rule.provider, rule.model_name, rule.model_version), ("acme", "det", "1"))
        for field in ("provider", "model_name", "model_version"):
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError):
                    ConfidenceRule(**rule_input(**{field: 5}))

    def test_is_a_frozen_contract_without_extra_fields(self) -> None:
        rule = ConfidenceRule(**rule_input())
        self.assertIsInstance(rule, ContractModel)
        with self.assertRaises(PydanticValidationError):
            rule.ambiguity_margin = 0.0  # type: ignore[misc]
        for name in ("min_confidence", "wildcard", "api_key"):
            with self.subTest(name=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ConfidenceRule(**rule_input(**{name: 0.5}))
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_json_round_trip_keeps_a_none_version(self) -> None:
        for version in ("2.1.0", None):
            with self.subTest(version=version):
                rule = ConfidenceRule(**rule_input(model_version=version))
                dumped = json.loads(rule.model_dump_json())
                self.assertIn("model_version", dumped)
                self.assertEqual(dumped["model_version"], version)
                self.assertEqual(ConfidenceRule.model_validate_json(rule.model_dump_json()), rule)

    def test_json_schema_describes_thresholds_not_producer_scores(self) -> None:
        schema = ConfidenceRule.model_json_schema()
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(
            set(schema["required"]),
            {"provider", "model_name", "model_version", "min_detection_confidence",
             "min_identity_confidence", "ambiguity_margin"},
        )  # fmt: skip
        properties = schema["properties"]
        for name, field in properties.items():
            self.assertTrue(field.get("description"), name)
        for name in ("min_detection_confidence", "min_identity_confidence", "ambiguity_margin"):
            with self.subTest(field=name):
                field = properties[name]
                self.assertEqual((field["minimum"], field["maximum"]), (0.0, 1.0))
                self.assertNotEqual(field["description"], _CONFIDENCE_DESCRIPTION)
                self.assertIn("not a probability", field["description"])
                self.assertIn("never changes or rescales", field["description"])


class ConfidencePolicyTests(unittest.TestCase):
    def test_empty_policy_is_the_default_and_is_valid(self) -> None:
        self.assertEqual(ConfidencePolicy().rules, ())
        self.assertEqual(ConfidencePolicy(rules=()).rules, ())
        self.assertEqual(ConfidencePolicy(rules=[]).rules, ())

    def test_rules_are_kept_in_order_as_a_tuple(self) -> None:
        first = ConfidenceRule(**rule_input())
        second = ConfidenceRule(**rule_input(model_name="other"))
        policy = ConfidencePolicy(rules=[first, second])
        self.assertEqual(policy.rules, (first, second))
        self.assertIsInstance(policy.rules, tuple)

    def test_duplicate_exact_tuple_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            ConfidencePolicy(
                rules=(ConfidenceRule(**rule_input()), ConfidenceRule(**rule_input(model_name="x")),
                       ConfidenceRule(**rule_input()))
            )  # fmt: skip
        self.assertEqual(error_types(ctx.exception), {"value_error"})
        self.assertIn("rules[2] duplicates rules[0]", str(ctx.exception))

    def test_duplicate_is_rejected_even_when_thresholds_differ(self) -> None:
        with self.assertRaises(PydanticValidationError):
            ConfidencePolicy(
                rules=(ConfidenceRule(**rule_input()),
                       ConfidenceRule(**rule_input(min_detection_confidence=0.9)))
            )  # fmt: skip

    def test_duplicate_unversioned_rules_are_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError):
            ConfidencePolicy(
                rules=(ConfidenceRule(**rule_input(model_version=None)),
                       ConfidenceRule(**rule_input(model_version=None)))
            )  # fmt: skip

    def test_rules_that_differ_in_any_part_of_the_tuple_are_not_duplicates(self) -> None:
        variants = (
            rule_input(),
            rule_input(provider="other"),
            rule_input(model_name="other"),
            rule_input(model_version="2.1.1"),
            rule_input(model_version=None),
            rule_input(provider="Acme-Vision"),  # case-sensitive
            rule_input(model_version="2.1"),  # no prefix relation
        )
        policy = ConfidencePolicy(rules=tuple(ConfidenceRule(**data) for data in variants))
        self.assertEqual(len(policy.rules), len(variants))

    def test_none_version_and_a_version_are_different_tuples(self) -> None:
        policy = ConfidencePolicy(
            rules=(ConfidenceRule(**rule_input(model_version=None)), ConfidenceRule(**rule_input()))
        )
        self.assertEqual(len(policy.rules), 2)

    def test_non_rules_are_rejected(self) -> None:
        for value in (({"provider": "x"},), (None,), "rule", ConfidenceRule(**rule_input())):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    ConfidencePolicy(rules=value)  # type: ignore[arg-type]

    def test_is_a_frozen_contract_without_extra_fields(self) -> None:
        policy = ConfidencePolicy()
        self.assertIsInstance(policy, ContractModel)
        with self.assertRaises(PydanticValidationError):
            policy.rules = ()  # type: ignore[misc]
        with self.assertRaises(PydanticValidationError) as ctx:
            ConfidencePolicy(default_threshold=0.5)  # type: ignore[call-arg]
        self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_json_round_trip(self) -> None:
        policy = ConfidencePolicy(
            rules=(ConfidenceRule(**rule_input()), ConfidenceRule(**rule_input(model_version=None)))
        )
        restored = ConfidencePolicy.model_validate_json(policy.model_dump_json())
        self.assertEqual(restored, policy)
        self.assertEqual(ConfidencePolicy.model_validate_json(ConfidencePolicy().model_dump_json()), ConfidencePolicy())

    def test_json_with_duplicates_is_rejected(self) -> None:
        rule = ConfidenceRule(**rule_input()).model_dump(mode="json")
        with self.assertRaises(PydanticValidationError):
            ConfidencePolicy.model_validate_json(json.dumps({"rules": [rule, rule]}))

    def test_json_schema(self) -> None:
        schema = ConfidencePolicy.model_json_schema()
        self.assertIs(schema["additionalProperties"], False)
        self.assertNotIn("required", schema)
        self.assertTrue(schema["properties"]["rules"]["description"])

    def test_public_surface_is_only_rules_and_match(self) -> None:
        added = {name for name in dir(ConfidencePolicy) if not name.startswith("_")} - {
            name for name in dir(ContractModel) if not name.startswith("_")
        }
        self.assertLessEqual(added, {"rules", "match"})
        self.assertIn("match", added)


class ConfidencePolicyMatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.versioned = ConfidenceRule(**rule_input())
        self.unversioned = ConfidenceRule(**rule_input(model_name="local-det", model_version=None))
        self.policy = ConfidencePolicy(rules=(self.versioned, self.unversioned))

    def test_exact_match_returns_the_stored_rule(self) -> None:
        # A rule placed in a policy is validated again and copied, so the
        # policy holds an equal rule, not the original object.
        found = self.policy.match("acme-vision", "acme-det", "2.1.0")
        self.assertIs(found, self.policy.rules[0])
        self.assertEqual(found, self.versioned)
        self.assertEqual(found.min_detection_confidence if found else None, 0.5)

    def test_arguments_may_be_given_by_keyword(self) -> None:
        found = self.policy.match(provider="acme-vision", model_name="acme-det", model_version="2.1.0")
        self.assertIs(found, self.policy.rules[0])
        self.assertEqual(found, self.versioned)

    def test_none_version_matches_only_a_rule_with_none(self) -> None:
        found = self.policy.match("acme-vision", "local-det", None)
        self.assertIs(found, self.policy.rules[1])
        self.assertEqual(found, self.unversioned)
        self.assertIsNone(self.policy.match("acme-vision", "acme-det", None))

    def test_a_version_does_not_match_a_rule_with_none(self) -> None:
        self.assertIsNone(self.policy.match("acme-vision", "local-det", "1.0"))
        self.assertIsNone(self.policy.match("acme-vision", "local-det", "None"))
        self.assertIsNone(self.policy.match("acme-vision", "local-det", ""))

    def test_a_missing_version_is_not_a_wildcard_for_versioned_rules(self) -> None:
        self.assertIsNone(self.policy.match("acme-vision", "acme-det", None))

    def test_each_part_of_the_tuple_must_match(self) -> None:
        for arguments in (
            ("other", "acme-det", "2.1.0"),
            ("acme-vision", "other", "2.1.0"),
            ("acme-vision", "acme-det", "2.1.1"),
        ):
            with self.subTest(arguments=arguments):
                self.assertIsNone(self.policy.match(*arguments))

    def test_no_fallback_to_another_version_or_model(self) -> None:
        for version in ("2.1", "2", "2.1.0.1", "2.1.0 ", "v2.1.0", "latest", "3.0.0"):
            with self.subTest(version=version):
                self.assertIsNone(self.policy.match("acme-vision", "acme-det", version))
        self.assertIsNone(self.policy.match("acme-vision", "acme-det-2", "2.1.0"))
        self.assertIsNone(self.policy.match("acme", "acme-det", "2.1.0"))

    def test_no_wildcards_in_arguments_or_rules(self) -> None:
        for arguments in (("*", "acme-det", "2.1.0"), ("acme-vision", "*", "2.1.0"), ("acme-vision", "acme-det", "*"), ("", "", "")):
            with self.subTest(arguments=arguments):
                self.assertIsNone(self.policy.match(*arguments))
        star = ConfidenceRule(**rule_input(provider="*", model_name="*", model_version="*"))
        policy = ConfidencePolicy(rules=(star,))
        self.assertIsNone(policy.match("acme-vision", "acme-det", "2.1.0"))
        self.assertIs(policy.match("*", "*", "*"), policy.rules[0])
        self.assertEqual(policy.rules[0], star)

    def test_matching_is_case_sensitive(self) -> None:
        self.assertIsNone(self.policy.match("Acme-Vision", "acme-det", "2.1.0"))
        self.assertIsNone(self.policy.match("acme-vision", "ACME-DET", "2.1.0"))

    def test_arguments_are_compared_exactly_without_trimming(self) -> None:
        for arguments in (
            (" acme-vision", "acme-det", "2.1.0"),
            ("acme-vision", "acme-det ", "2.1.0"),
            ("acme-vision", "acme-det", "2.1.0\n"),
        ):
            with self.subTest(arguments=arguments):
                self.assertIsNone(self.policy.match(*arguments))

    def test_arguments_are_not_unicode_normalized(self) -> None:
        precomposed = ConfidenceRule(**rule_input(provider="caf\u00e9"))
        policy = ConfidencePolicy(rules=(precomposed,))
        self.assertIs(policy.match("caf\u00e9", "acme-det", "2.1.0"), policy.rules[0])
        self.assertEqual(policy.rules[0], precomposed)
        self.assertIsNone(policy.match("cafe\u0301", "acme-det", "2.1.0"))

    def test_empty_policy_matches_nothing(self) -> None:
        empty = ConfidencePolicy()
        self.assertIsNone(empty.match("acme-vision", "acme-det", "2.1.0"))
        self.assertIsNone(empty.match("acme-vision", "acme-det", None))

    def test_match_does_not_change_the_policy_or_the_rule(self) -> None:
        before = self.policy.model_dump_json()
        self.policy.match("acme-vision", "acme-det", "2.1.0")
        self.policy.match("x", "y", None)
        self.assertEqual(self.policy.model_dump_json(), before)

    def test_wrong_argument_types_are_errors_not_silent_misses(self) -> None:
        for arguments in (
            (None, "acme-det", "2.1.0"),
            ("acme-vision", None, "2.1.0"),
            ("acme-vision", "acme-det", 2),
            ("acme-vision", "acme-det", b"2.1.0"),
            (b"acme-vision", "acme-det", "2.1.0"),
        ):
            with self.subTest(arguments=arguments):
                with self.assertRaises(TypeError):
                    self.policy.match(*arguments)  # type: ignore[arg-type]

    def test_model_version_must_be_given(self) -> None:
        with self.assertRaises(TypeError):
            self.policy.match("acme-vision", "acme-det")  # type: ignore[call-arg]


class CanonicalFormTests(unittest.TestCase):
    def test_document_has_exactly_the_specified_members(self) -> None:
        canonical = _canonical_task_json(AnalysisTask(**task_input(label_vocabulary=("b", "a"))), "detection", 1, POLICY_ID)
        document = json.loads(canonical.decode("utf-8"))
        self.assertEqual(
            set(document),
            {"digest_version", "workflow", "rendition_policy", "instructions", "label_vocabulary", "max_detections"},
        )
        self.assertEqual(set(document["workflow"]), {"name", "version"})
        self.assertEqual(document["digest_version"], 1)
        self.assertEqual(document["label_vocabulary"], ["a", "b"])

    def test_serialization_has_sorted_keys_and_no_extra_whitespace(self) -> None:
        canonical = _canonical_task_json(AnalysisTask(**task_input()), "detection", 1, POLICY_ID).decode("utf-8")
        positions = [canonical.index(f'"{key}"') for key in (
            "digest_version", "instructions", "label_vocabulary", "max_detections", "rendition_policy", "workflow"
        )]  # fmt: skip
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn(", ", canonical)
        self.assertNotIn(": ", canonical)
        self.assertNotIn("\n", canonical)

    def test_non_ascii_text_is_written_as_utf8_not_escaped(self) -> None:
        canonical = _canonical_task_json(AnalysisTask(**task_input(instructions="\u00e9\u2603\U0001f600")), "w", 1, "p")
        self.assertIn("\u00e9\u2603\U0001f600".encode("utf-8"), canonical)
        self.assertNotIn(b"\\u", canonical)

    def test_digest_version_is_part_of_the_document(self) -> None:
        task = AnalysisTask(**task_input())
        original = digest(task)
        with mock.patch.object(tasks_module, "_DIGEST_VERSION", 2):
            changed = _canonical_task_json(task, "detection", 1, POLICY_ID)
            self.assertIn(b'"digest_version":2', changed)
            self.assertNotEqual(digest(task), original)
        self.assertEqual(digest(task), original)

    def test_excluded_values_are_not_inputs(self) -> None:
        parameters = inspect.signature(compute_task_sha256).parameters
        self.assertEqual(list(parameters), ["task", "workflow_name", "workflow_version", "rendition_policy"])
        self.assertIs(parameters["task"].kind, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        for name in ("workflow_name", "workflow_version", "rendition_policy"):
            self.assertIs(parameters[name].kind, inspect.Parameter.KEYWORD_ONLY)
            self.assertIs(parameters[name].default, inspect.Parameter.empty)


class GoldenVectorTests(unittest.TestCase):
    def test_vectors_are_internally_consistent(self) -> None:
        # The hardcoded digests must belong to the hardcoded canonical bytes.
        for vector in VECTORS:
            with self.subTest(vector=vector["name"]):
                self.assertEqual(hashlib.sha256(vector["canonical"]).hexdigest(), vector["sha256"])
                json.loads(vector["canonical"].decode("utf-8"))

    def test_canonical_bytes_match_the_golden_vectors(self) -> None:
        for vector in VECTORS:
            with self.subTest(vector=vector["name"]):
                self.assertEqual(vector_canonical(vector), vector["canonical"])

    def test_digests_match_the_golden_vectors(self) -> None:
        for vector in VECTORS:
            with self.subTest(vector=vector["name"]):
                self.assertEqual(vector_digest(vector), vector["sha256"])

    def test_all_vector_digests_are_distinct(self) -> None:
        self.assertEqual(len({vector["sha256"] for vector in VECTORS}), len(VECTORS))

    def test_digest_is_64_lowercase_hex_characters(self) -> None:
        for vector in VECTORS:
            with self.subTest(vector=vector["name"]):
                self.assertRegex(vector_digest(vector), SHA256_PATTERN)

    def test_digest_is_the_same_under_different_hash_seeds(self) -> None:
        script = (
            "from shapein3d.contracts import AnalysisTask, compute_task_sha256\n"
            "task = AnalysisTask(instructions='Find parts.', label_vocabulary=('Washer', 'bolt', 'Nut'), max_detections=5)\n"
            "print(compute_task_sha256(task, workflow_name='detection', workflow_version=1,"
            " rendition_policy='oriented-png-rgb-white-v1'))\n"
        )
        for seed in ("0", "1", "12345", "random"):
            with self.subTest(seed=seed):
                result = run(script, PYTHONHASHSEED=seed)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), VECTORS[1]["sha256"])


class EquivalenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = AnalysisTask(**task_input(instructions="Find parts.", label_vocabulary=("Washer", "bolt", "Nut"), max_detections=5))
        self.base_digest = digest(self.base)

    def test_vocabulary_order_does_not_matter(self) -> None:
        import itertools

        for order in itertools.permutations(("Washer", "bolt", "Nut")):
            with self.subTest(order=order):
                task = AnalysisTask(**task_input(instructions="Find parts.", label_vocabulary=order, max_detections=5))
                self.assertEqual(digest(task), self.base_digest)

    def test_line_endings_are_equivalent(self) -> None:
        digests = {
            digest(AnalysisTask(**task_input(instructions=f"line one{ending}line two{ending}line three")))
            for ending in ("\n", "\r\n", "\r")
        }
        self.assertEqual(len(digests), 1)
        mixed = digest(AnalysisTask(**task_input(instructions="line one\r\nline two\rline three")))
        self.assertEqual(digests, {mixed})

    def test_crlf_is_one_line_break_not_two(self) -> None:
        crlf = digest(AnalysisTask(**task_input(instructions="a\r\nb")))
        double = digest(AnalysisTask(**task_input(instructions="a\n\nb")))
        self.assertNotEqual(crlf, double)
        self.assertEqual(crlf, digest(AnalysisTask(**task_input(instructions="a\nb"))))

    def test_unicode_normalization_forms_of_instructions_are_equivalent(self) -> None:
        text = "Caf\u00e9 \u00c5ngstr\u00f6m \u1e0b\u0323"
        digests = {
            digest(AnalysisTask(**task_input(instructions=unicodedata.normalize(form, text))))
            for form in ("NFC", "NFD")
        }
        self.assertEqual(len(digests), 1)

    def test_unicode_normalization_forms_of_vocabulary_are_equivalent(self) -> None:
        digests = {
            digest(AnalysisTask(**task_input(label_vocabulary=(unicodedata.normalize(form, "\u00e9clair"), "zeta"))))
            for form in ("NFC", "NFD")
        }
        self.assertEqual(len(digests), 1)

    def test_normalization_does_not_change_the_stored_task(self) -> None:
        decomposed = AnalysisTask(**task_input(instructions="Cafe\u0301", label_vocabulary=("e\u0301clair", "Zeta")))
        composed = AnalysisTask(**task_input(instructions="Caf\u00e9", label_vocabulary=("\u00e9clair", "Zeta")))
        self.assertEqual(digest(decomposed), digest(composed))
        self.assertNotEqual(decomposed, composed)
        self.assertEqual(decomposed.instructions, "Cafe\u0301")
        self.assertEqual(decomposed.label_vocabulary, ("e\u0301clair", "Zeta"))

    def test_surrounding_whitespace_is_equivalent(self) -> None:
        padded = AnalysisTask(**task_input(instructions="  Find parts.\n", label_vocabulary=(" Washer", "bolt\t", "Nut"), max_detections=5))
        self.assertEqual(digest(padded), self.base_digest)

    def test_list_and_tuple_vocabularies_are_equivalent(self) -> None:
        task = AnalysisTask(**task_input(instructions="Find parts.", label_vocabulary=["Washer", "bolt", "Nut"], max_detections=5))
        self.assertEqual(digest(task), self.base_digest)

    def test_json_round_trip_keeps_the_digest(self) -> None:
        restored = AnalysisTask.model_validate_json(self.base.model_dump_json())
        self.assertEqual(digest(restored), self.base_digest)

    def test_digest_is_repeatable(self) -> None:
        self.assertEqual({digest(self.base) for _ in range(5)}, {self.base_digest})

    def test_letter_case_differs(self) -> None:
        for instructions in ("find parts.", "FIND PARTS.", "Find Parts."):
            with self.subTest(instructions=instructions):
                task = AnalysisTask(**task_input(instructions=instructions, label_vocabulary=("Washer", "bolt", "Nut"), max_detections=5))
                self.assertNotEqual(digest(task), self.base_digest)

    def test_vocabulary_case_differs(self) -> None:
        task = AnalysisTask(**task_input(instructions="Find parts.", label_vocabulary=("washer", "bolt", "Nut"), max_detections=5))
        self.assertNotEqual(digest(task), self.base_digest)

    def test_internal_whitespace_differs(self) -> None:
        for instructions in ("Find  parts.", "Find\tparts.", "Find\nparts.", "Find\u00a0parts.", "Findparts."):
            with self.subTest(instructions=instructions):
                task = AnalysisTask(**task_input(instructions=instructions, label_vocabulary=("Washer", "bolt", "Nut"), max_detections=5))
                self.assertNotEqual(digest(task), self.base_digest)

    def test_compatibility_forms_are_not_equivalent(self) -> None:
        # NFC is used, not NFKC: a ligature stays a ligature.
        ligature = digest(AnalysisTask(**task_input(instructions="\ufb01nd")))
        plain = digest(AnalysisTask(**task_input(instructions="find")))
        self.assertNotEqual(ligature, plain)

    def test_every_hashed_value_changes_the_digest(self) -> None:
        variants = {
            "instructions": digest(AnalysisTask(**task_input(instructions="Find part.", label_vocabulary=("Washer", "bolt", "Nut"), max_detections=5))),
            "extra label": digest(AnalysisTask(**task_input(instructions="Find parts.", label_vocabulary=("Washer", "bolt", "Nut", "Rivet"), max_detections=5))),
            "fewer labels": digest(AnalysisTask(**task_input(instructions="Find parts.", label_vocabulary=("Washer", "bolt"), max_detections=5))),
            "open vocabulary": digest(AnalysisTask(**task_input(instructions="Find parts.", max_detections=5))),
            "max_detections": digest(AnalysisTask(**task_input(instructions="Find parts.", label_vocabulary=("Washer", "bolt", "Nut"), max_detections=6))),
            "workflow name": digest(self.base, workflow_name="detection2"),
            "workflow version": digest(self.base, workflow_version=2),
            "rendition policy": digest(self.base, rendition_policy="other-policy"),
        }
        for name, value in variants.items():
            with self.subTest(changed=name):
                self.assertNotEqual(value, self.base_digest)
        self.assertEqual(len(set(variants.values())), len(variants))

    def test_none_and_empty_looking_vocabularies_differ(self) -> None:
        open_vocabulary = digest(AnalysisTask(**task_input()))
        one_label = digest(AnalysisTask(**task_input(label_vocabulary=("null",))))
        self.assertNotEqual(open_vocabulary, one_label)


class ComputeTaskDigestTests(unittest.TestCase):
    def test_digest_does_not_modify_the_task(self) -> None:
        vocabulary = ("Washer", "bolt", "e\u0301clair", "Nut")
        task = AnalysisTask(**task_input(instructions="Cafe\u0301\r\nparts", label_vocabulary=vocabulary, max_detections=5))
        before_json = task.model_dump_json()
        before_fields = (task.instructions, task.label_vocabulary, task.max_detections)
        stored_vocabulary = task.label_vocabulary
        digest(task)
        compute_task_sha256(task, workflow_name="x", workflow_version=3, rendition_policy="y")
        self.assertEqual(task.model_dump_json(), before_json)
        self.assertEqual((task.instructions, task.label_vocabulary, task.max_detections), before_fields)
        self.assertIs(task.label_vocabulary, stored_vocabulary)
        self.assertEqual(task.label_vocabulary, vocabulary)  # still in the given, unsorted order
        self.assertEqual(task.instructions, "Cafe\u0301\r\nparts")

    def test_arguments_after_the_task_are_keyword_only(self) -> None:
        task = AnalysisTask(**task_input())
        with self.assertRaises(TypeError):
            compute_task_sha256(task, "detection", 1, POLICY_ID)  # type: ignore[misc]
        with self.assertRaises(TypeError):
            compute_task_sha256(task, workflow_name="detection", workflow_version=1)  # type: ignore[call-arg]

    def test_task_must_be_an_analysis_task(self) -> None:
        for value in (None, {"instructions": "a", "max_detections": 1}, "a", AnalysisTask(**task_input()).model_dump_json()):
            with self.subTest(value=value):
                with self.assertRaises(TypeError):
                    digest(value)  # type: ignore[arg-type]

    def test_a_task_changed_after_validation_has_no_digest(self) -> None:
        changed = AnalysisTask(**task_input()).model_copy(update={"max_detections": 0})
        with self.assertRaises(PydanticValidationError):
            digest(changed)

    def test_workflow_name_must_be_non_blank_text(self) -> None:
        task = AnalysisTask(**task_input())
        for value in ("", " ", "\t\n"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    digest(task, workflow_name=value)
        for value in (None, 1, b"detection"):
            with self.subTest(value=value):
                with self.assertRaises(TypeError):
                    digest(task, workflow_name=value)

    def test_rendition_policy_must_be_non_blank_text(self) -> None:
        task = AnalysisTask(**task_input())
        for value in ("", "  "):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    digest(task, rendition_policy=value)
        for value in (None, 1, b"p"):
            with self.subTest(value=value):
                with self.assertRaises(TypeError):
                    digest(task, rendition_policy=value)

    def test_lone_surrogates_in_identifiers_are_rejected(self) -> None:
        task = AnalysisTask(**task_input())
        with self.assertRaises(ValueError):
            digest(task, workflow_name="a\ud800")
        with self.assertRaises(ValueError):
            digest(task, rendition_policy="\udfff")

    def test_workflow_version_must_be_an_int_of_at_least_one(self) -> None:
        task = AnalysisTask(**task_input())
        for value in (0, -1, -100):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    digest(task, workflow_version=value)
        for value in (True, False, 1.0, "1", None, 1.5):
            with self.subTest(value=value):
                with self.assertRaises(TypeError):
                    digest(task, workflow_version=value)

    def test_large_workflow_version_is_accepted(self) -> None:
        self.assertRegex(digest(AnalysisTask(**task_input()), workflow_version=10**12), SHA256_PATTERN)

    def test_digest_is_a_plain_lowercase_str(self) -> None:
        result = digest(AnalysisTask(**task_input()))
        self.assertIs(type(result), str)
        self.assertEqual(result, result.lower())
        self.assertEqual(len(result), 64)


class PublicExportTests(unittest.TestCase):
    def test_new_names_are_exported(self) -> None:
        for name in NEW_EXPORTS:
            with self.subTest(name=name):
                self.assertIn(name, contracts.__all__)
                self.assertTrue(hasattr(contracts, name))

    def test_exports_are_the_defining_objects(self) -> None:
        for name in NEW_EXPORTS:
            with self.subTest(name=name):
                self.assertIs(getattr(contracts, name), getattr(tasks_module, name))

    def test_every_previous_export_is_preserved(self) -> None:
        self.assertEqual(len(PREVIOUS_EXPORTS), 44)
        self.assertLessEqual(PREVIOUS_EXPORTS, set(contracts.__all__))

    def test_the_four_approved_names_are_new_relative_to_the_previous_exports(self) -> None:
        # The exact total is pinned by EXPECTED_EXPORTS in test_contracts_exports.py,
        # so later tasks can add exports without changing this test.
        self.assertFalse(NEW_EXPORTS & PREVIOUS_EXPORTS)
        self.assertLessEqual(NEW_EXPORTS, set(contracts.__all__) - PREVIOUS_EXPORTS)

    def test_all_is_sorted_without_duplicates(self) -> None:
        self.assertEqual(contracts.__all__, sorted(contracts.__all__))
        self.assertEqual(len(contracts.__all__), len(set(contracts.__all__)))

    def test_star_import_provides_the_new_names(self) -> None:
        namespace: dict[str, Any] = {}
        exec("from shapein3d.contracts import *", namespace)
        for name in NEW_EXPORTS:
            self.assertIs(namespace[name], getattr(tasks_module, name))

    def test_private_helpers_are_not_exposed(self) -> None:
        for name in ("_canonical_task_json", "_require_text", "_nfc", "_DIGEST_VERSION", "_Vocabulary", "_THRESHOLD_NOTE"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(contracts, name))
                self.assertNotIn(name, contracts.__all__)
        self.assertTrue(all(not name.startswith("_") for name in contracts.__all__))

    def test_root_package_does_not_export_them(self) -> None:
        for name in NEW_EXPORTS:
            self.assertFalse(hasattr(shapein3d, name))
        self.assertEqual({name for name in vars(shapein3d) if not name.startswith("_")} & NEW_EXPORTS, set())

    def test_module_imports_only_contract_foundations(self) -> None:
        result = run(
            "import sys\n"
            "import shapein3d.contracts.tasks\n"
            "banned = ('shapein3d.core', 'shapein3d.ingestion', 'shapein3d.intelligence',\n"
            "          'shapein3d.providers', 'shapein3d.checkpoints', 'shapein3d.workflows')\n"
            "loaded = sorted(m for m in sys.modules if m.startswith(banned) or m.split('.')[0] == 'PIL')\n"
            "assert not loaded, loaded\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_module_can_be_imported_first(self) -> None:
        result = run("import shapein3d.contracts.tasks\nimport shapein3d.contracts\n")
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
