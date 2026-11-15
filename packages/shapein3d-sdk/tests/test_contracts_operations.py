"""Tests for the OperationKind, ImageRendition and Operation contracts."""

import ast
import copy
import json
import subprocess
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import ValidationError as PydanticValidationError

import shapein3d
import shapein3d.contracts as contracts
import shapein3d.contracts.operations as operations_module
import shapein3d.contracts.units as units_module
from shapein3d.contracts import (
    ConfidenceRule,
    ContractModel,
    ImageRendition,
    ImageSize,
    Operation,
    OperationKind,
    ProducerInfo,
)

POLICY = "oriented-png-rgb-white-v1"

OPERATION_ID = UUID("0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d")
MEDIA_ID = UUID("0f8fad5b-d9cb-469f-a165-70867728950e")
OTHER_MEDIA_ID = UUID("1a9fbe6c-eadc-4a7f-b276-81978839a61f")
OUTPUT_1 = UUID("5b1d2c3e-4f5a-4b6c-8d7e-9f0a1b2c3d4e")
OUTPUT_2 = UUID("6c2e3d4f-5a6b-4c7d-9e8f-0a1b2c3d4e5f")
OUTPUT_3 = UUID("7d3f4e5a-6b7c-4d8e-8f9a-1b2c3d4e5f6a")
SUBJECT_ID = UUID("8e4a5f6b-7c8d-4e9f-9a0b-2c3d4e5f6a7b")
REQUEST_ID = UUID("9f5b6a7c-8d9e-4fa0-8b1c-3d4e5f6a7b8c")

RENDITION_SHA = "3a7bd3e2360a3d29eea436fcfb7e44c735d117c42d1c1835420b6b9942dd4f1b"
TASK_SHA = "24b6c9477cfdeff7fc2e448a0ac424549f0be3005f2a3f2ca45da3514497819f"

START = datetime(2024, 5, 1, 12, 0, 0, tzinfo=timezone.utc)

PREVIOUS_EXPORTS_BEFORE_TASK_3 = 48
NEW_EXPORTS = {"ImageRendition", "Operation", "OperationKind"}


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


def rendition_input(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "media_id": MEDIA_ID,
        "sha256": RENDITION_SHA,
        "size": {"width_px": 3024, "height_px": 4032},
        "exif_orientation": 6,
        "alpha_composited": False,
        "policy": POLICY,
    }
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


def detection_input(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": OPERATION_ID,
        "kind": "detection",
        "producer": {"name": "shapein3d.intelligence.detect", "version": "0.1.0"},
        "provider": "acme-vision",
        "model": {"name": "acme-det", "version": "2.1.0"},
        "input_ids": (MEDIA_ID,),
        "output_ids": (OUTPUT_1, OUTPUT_2),
        "renditions": (rendition_input(),),
        "task_sha256": TASK_SHA,
        "confidence_rule": rule_input(),
    }
    data.update(overrides)
    return data


def review_input(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": OPERATION_ID,
        "kind": "review",
        "producer": {"name": "shapein3d.checkpoints.apply_reviews"},
        "input_ids": (SUBJECT_ID, REQUEST_ID),
        "output_ids": (OUTPUT_1,),
    }
    data.update(overrides)
    return data


def without(data: dict[str, Any], *names: str) -> dict[str, Any]:
    return {key: value for key, value in data.items() if key not in names}


class RejectionMixin(unittest.TestCase):
    def assert_rejected(
        self, model: type[ContractModel], data: dict[str, Any], *fragments: str
    ) -> PydanticValidationError:
        with self.assertRaises(PydanticValidationError) as ctx:
            model(**data)
        text = str(ctx.exception)
        for fragment in fragments:
            self.assertIn(fragment, text)
        return ctx.exception

    def assert_operation_rejected(self, data: dict[str, Any], *fragments: str) -> None:
        error = self.assert_rejected(Operation, data, *fragments)
        self.assertEqual(error_types(error), {"value_error"})


class OperationKindTests(unittest.TestCase):
    def test_has_exactly_the_two_approved_members(self) -> None:
        self.assertEqual(
            [(member.name, member.value) for member in OperationKind],
            [("DETECTION", "detection"), ("REVIEW", "review")],
        )
        self.assertEqual(len(OperationKind), 2)

    def test_is_a_string_enum_defined_in_units(self) -> None:
        self.assertTrue(issubclass(OperationKind, StrEnum))
        self.assertIs(OperationKind, units_module.OperationKind)
        self.assertEqual(OperationKind.__module__, "shapein3d.contracts.units")

    def test_members_behave_as_their_string_values(self) -> None:
        for value in ("detection", "review"):
            with self.subTest(value=value):
                member = OperationKind(value)
                self.assertEqual(member, value)
                self.assertEqual(str(member), value)

    def test_unknown_values_are_rejected(self) -> None:
        for value in ("approval", "identification", "user_input", "", "Detection", "REVIEW", " review", "review "):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    OperationKind(value)

    def test_every_member_has_a_docstring_after_it(self) -> None:
        source = Path(units_module.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        node = next(item for item in tree.body if isinstance(item, ast.ClassDef) and item.name == "OperationKind")
        self.assertIsNotNone(ast.get_docstring(node))
        documented = [
            index for index, statement in enumerate(node.body)
            if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant)
        ]  # fmt: skip
        self.assertEqual(len(documented), 3)  # the class docstring and one per member


class ImageRenditionTests(RejectionMixin):
    def test_valid_rendition(self) -> None:
        rendition = ImageRendition(**rendition_input())
        self.assertEqual(rendition.media_id, MEDIA_ID)
        self.assertEqual(rendition.sha256, RENDITION_SHA)
        self.assertEqual(rendition.size, ImageSize(width_px=3024, height_px=4032))
        self.assertEqual(rendition.exif_orientation, 6)
        self.assertIs(rendition.alpha_composited, False)
        self.assertEqual(rendition.policy, POLICY)

    def test_every_field_is_required(self) -> None:
        for name in rendition_input():
            with self.subTest(field=name):
                error = self.assert_rejected(ImageRendition, without(rendition_input(), name))
                self.assertEqual(error_types(error), {"missing"})

    def test_media_id_follows_the_uuid_convention(self) -> None:
        self.assertEqual(ImageRendition(**rendition_input(media_id=str(MEDIA_ID))).media_id, MEDIA_ID)
        for value in ("not-a-uuid", "", 123, None, b"x"):
            with self.subTest(value=value):
                self.assert_rejected(ImageRendition, rendition_input(media_id=value))

    def test_sha256_accepts_64_lowercase_hex_characters(self) -> None:
        for value in (RENDITION_SHA, "0" * 64, "f" * 64, "0123456789abcdef" * 4):
            with self.subTest(value=value):
                self.assertEqual(ImageRendition(**rendition_input(sha256=value)).sha256, value)

    def test_sha256_rejects_every_other_form(self) -> None:
        for value in (
            RENDITION_SHA[:63],
            RENDITION_SHA + "0",
            RENDITION_SHA.upper(),
            "A" + RENDITION_SHA[1:],
            "g" + RENDITION_SHA[1:],
            " " + RENDITION_SHA,
            RENDITION_SHA + " ",
            RENDITION_SHA + "\n",
            "sha256:" + RENDITION_SHA,
            "0x" + RENDITION_SHA[2:],
            "",
            None,
            0,
            b"a" * 64,
        ):
            with self.subTest(value=value):
                self.assert_rejected(ImageRendition, rendition_input(sha256=value))

    def test_size_reuses_the_image_size_contract(self) -> None:
        rendition = ImageRendition(**rendition_input(size=ImageSize(width_px=10, height_px=20)))
        self.assertIsInstance(rendition.size, ImageSize)
        self.assertIs(type(rendition).model_fields["size"].annotation, ImageSize)
        for value in ({"width_px": 0, "height_px": 5}, {"width_px": 5}, {"width_px": 5, "height_px": 5.5}, None, (5, 5), "5x5"):
            with self.subTest(value=value):
                self.assert_rejected(ImageRendition, rendition_input(size=value))

    def test_all_eight_orientations_are_accepted(self) -> None:
        for value in range(1, 9):
            with self.subTest(value=value):
                self.assertEqual(ImageRendition(**rendition_input(exif_orientation=value)).exif_orientation, value)

    def test_orientations_outside_1_to_8_are_rejected(self) -> None:
        for value, expected in ((0, "greater_than_equal"), (9, "less_than_equal"), (-1, "greater_than_equal"), (255, "less_than_equal")):
            with self.subTest(value=value):
                error = self.assert_rejected(ImageRendition, rendition_input(exif_orientation=value))
                self.assertEqual(error_types(error), {expected})

    def test_booleans_floats_and_other_types_are_not_orientations(self) -> None:
        for value in (True, False, 1.0, 6.0, 6.5, "6", None, [6]):
            with self.subTest(value=value):
                error = self.assert_rejected(ImageRendition, rendition_input(exif_orientation=value))
                self.assertEqual(error_types(error), {"int_type"})

    def test_json_floats_and_booleans_are_not_orientations(self) -> None:
        for text in ("6.0", "true", '"6"'):
            with self.subTest(text=text):
                data = json.dumps(rendition_input(media_id=str(MEDIA_ID))).replace('"exif_orientation": 6', f'"exif_orientation": {text}')
                with self.assertRaises(PydanticValidationError):
                    ImageRendition.model_validate_json(data)

    def test_alpha_composited_is_a_strict_boolean(self) -> None:
        for value in (True, False):
            with self.subTest(value=value):
                self.assertIs(ImageRendition(**rendition_input(alpha_composited=value)).alpha_composited, value)
        for value in (1, 0, 1.0, "true", "True", "yes", "", None, [True]):
            with self.subTest(value=value):
                error = self.assert_rejected(ImageRendition, rendition_input(alpha_composited=value))
                self.assertEqual(error_types(error), {"bool_type"})

    def test_json_alpha_must_be_a_boolean(self) -> None:
        with self.assertRaises(PydanticValidationError):
            ImageRendition.model_validate_json(json.dumps(rendition_input(media_id=str(MEDIA_ID), alpha_composited=1)))

    def test_only_the_approved_policy_is_accepted(self) -> None:
        self.assertEqual(ImageRendition(**rendition_input(policy="oriented-png-rgb-white-v1")).policy, POLICY)
        for value in (
            "oriented-png-rgb-white-v2",
            "oriented-png-rgb-black-v1",
            "Oriented-PNG-RGB-White-v1",
            "oriented-png-rgb-white-v1 ",
            " oriented-png-rgb-white-v1",
            "oriented-png-rgb-white-v1\n",
            "oriented-png-rgb-white",
            "",
            None,
            1,
        ):
            with self.subTest(value=value):
                error = self.assert_rejected(ImageRendition, rendition_input(policy=value))
                self.assertEqual(error_types(error), {"literal_error"})

    def test_unexpected_fields_are_rejected(self) -> None:
        for name in ("resized", "metadata", "media_type", "extra"):
            with self.subTest(name=name):
                error = self.assert_rejected(ImageRendition, rendition_input(**{name: 1}))
                self.assertEqual(error_types(error), {"extra_forbidden"})

    def test_is_a_frozen_hashable_contract(self) -> None:
        rendition = ImageRendition(**rendition_input())
        self.assertIsInstance(rendition, ContractModel)
        for name, value in (("exif_orientation", 1), ("policy", POLICY), ("alpha_composited", True)):
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError):
                    setattr(rendition, name, value)
        with self.assertRaises(PydanticValidationError):
            rendition.size.width_px = 1  # type: ignore[misc]
        self.assertEqual(hash(rendition), hash(ImageRendition(**rendition_input())))

    def test_changed_copy_is_rejected_when_validated_again(self) -> None:
        changed = ImageRendition(**rendition_input()).model_copy(update={"exif_orientation": 9})
        with self.assertRaises(PydanticValidationError):
            ImageRendition.model_validate(changed)

    def test_json_round_trip(self) -> None:
        for orientation in range(1, 9):
            for alpha in (False, True):
                rendition = ImageRendition(**rendition_input(exif_orientation=orientation, alpha_composited=alpha))
                with self.subTest(orientation=orientation, alpha=alpha):
                    restored = ImageRendition.model_validate_json(rendition.model_dump_json())
                    self.assertEqual(restored, rendition)
                    self.assertEqual(ImageRendition.model_validate(rendition.model_dump()), rendition)

    def test_serialized_form(self) -> None:
        dumped = json.loads(ImageRendition(**rendition_input()).model_dump_json())
        self.assertEqual(
            dumped,
            {
                "media_id": str(MEDIA_ID),
                "sha256": RENDITION_SHA,
                "size": {"width_px": 3024, "height_px": 4032},
                "exif_orientation": 6,
                "alpha_composited": False,
                "policy": POLICY,
            },
        )

    def test_policy_is_always_serialized(self) -> None:
        dumped = json.loads(ImageRendition(**rendition_input()).model_dump_json(exclude_defaults=True))
        self.assertEqual(dumped["policy"], POLICY)

    def test_json_schema(self) -> None:
        schema = ImageRendition.model_json_schema()
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(set(schema["required"]), set(rendition_input()))
        properties = schema["properties"]
        for name, field in properties.items():
            self.assertTrue(field.get("description"), name)
        self.assertEqual((properties["exif_orientation"]["minimum"], properties["exif_orientation"]["maximum"]), (1, 8))
        self.assertEqual(properties["policy"]["const"], POLICY)
        self.assertEqual(properties["sha256"]["pattern"], "^[0-9a-f]{64}$")


class OperationGeneralTests(RejectionMixin):
    def test_valid_detection_operation(self) -> None:
        operation = Operation(**detection_input())
        self.assertEqual(operation.id, OPERATION_ID)
        self.assertIs(operation.kind, OperationKind.DETECTION)
        self.assertEqual(operation.producer, ProducerInfo(name="shapein3d.intelligence.detect", version="0.1.0"))
        self.assertEqual(operation.provider, "acme-vision")
        self.assertEqual(operation.model, ProducerInfo(name="acme-det", version="2.1.0"))
        self.assertEqual(operation.input_ids, (MEDIA_ID,))
        self.assertEqual(operation.output_ids, (OUTPUT_1, OUTPUT_2))
        self.assertEqual(operation.renditions, (ImageRendition(**rendition_input()),))
        self.assertEqual(operation.task_sha256, TASK_SHA)
        self.assertEqual(operation.confidence_rule, ConfidenceRule(**rule_input()))
        self.assertIsNone(operation.started_at)
        self.assertIsNone(operation.completed_at)

    def test_valid_review_operation(self) -> None:
        operation = Operation(**review_input())
        self.assertIs(operation.kind, OperationKind.REVIEW)
        self.assertEqual(operation.input_ids, (SUBJECT_ID, REQUEST_ID))
        self.assertEqual(operation.output_ids, (OUTPUT_1,))
        self.assertIsNone(operation.provider)
        self.assertIsNone(operation.model)
        self.assertIsNone(operation.task_sha256)
        self.assertIsNone(operation.confidence_rule)
        self.assertEqual(operation.renditions, ())

    def test_id_is_generated_when_omitted_and_unique(self) -> None:
        first = Operation(**without(review_input(), "id"))
        second = Operation(**without(review_input(), "id"))
        self.assertIsInstance(first.id, UUID)
        self.assertNotEqual(first.id, second.id)
        self.assert_rejected(Operation, review_input(id=None))
        self.assert_rejected(Operation, review_input(id="not-a-uuid"))

    def test_required_fields(self) -> None:
        for name in ("kind", "producer", "input_ids"):
            with self.subTest(field=name):
                error = self.assert_rejected(Operation, without(review_input(), name))
                self.assertEqual(error_types(error), {"missing"})

    def test_optional_fields_default_to_none_or_empty(self) -> None:
        operation = Operation(kind="review", producer={"name": "x"}, input_ids=[SUBJECT_ID], output_ids=[OUTPUT_1])
        self.assertEqual(operation.renditions, ())
        for name in ("provider", "model", "task_sha256", "confidence_rule", "started_at", "completed_at"):
            self.assertIsNone(getattr(operation, name), name)
        self.assertEqual(Operation(**detection_input(output_ids=())).output_ids, ())
        self.assertEqual(Operation(**without(detection_input(), "output_ids")).output_ids, ())

    def test_kind_accepts_members_and_values_only(self) -> None:
        self.assertIs(Operation(**review_input(kind=OperationKind.REVIEW)).kind, OperationKind.REVIEW)
        self.assertIs(Operation(**review_input(kind="review")).kind, OperationKind.REVIEW)
        for value in ("approval", "Review", "", None, 1, True, ["review"]):
            with self.subTest(value=value):
                self.assert_rejected(Operation, review_input(kind=value))

    def test_kind_is_always_serialized(self) -> None:
        for operation in (Operation(**detection_input()), Operation(**review_input())):
            with self.subTest(kind=operation.kind):
                dumped = json.loads(operation.model_dump_json(exclude_defaults=True))
                self.assertEqual(dumped["kind"], operation.kind.value)
                self.assertIn("producer", dumped)
                self.assertIn("input_ids", dumped)

    def test_duplicate_input_ids_are_rejected(self) -> None:
        self.assert_operation_rejected(
            review_input(input_ids=(SUBJECT_ID, REQUEST_ID, SUBJECT_ID)), "input_ids must not contain duplicates"
        )
        self.assert_operation_rejected(
            detection_input(input_ids=(MEDIA_ID, MEDIA_ID)), "input_ids must not contain duplicates"
        )

    def test_duplicate_output_ids_are_rejected(self) -> None:
        self.assert_operation_rejected(
            review_input(output_ids=(OUTPUT_1, OUTPUT_2, OUTPUT_1)), "output_ids must not contain duplicates"
        )
        self.assert_operation_rejected(
            detection_input(output_ids=(OUTPUT_1, OUTPUT_1)), "output_ids must not contain duplicates"
        )

    def test_duplicates_are_detected_across_string_and_uuid_forms(self) -> None:
        self.assert_operation_rejected(
            review_input(input_ids=(SUBJECT_ID, str(SUBJECT_ID))), "input_ids must not contain duplicates"
        )

    def test_an_id_must_not_be_both_input_and_output(self) -> None:
        self.assert_operation_rejected(
            review_input(input_ids=(SUBJECT_ID, REQUEST_ID), output_ids=(OUTPUT_1, REQUEST_ID)),
            "both an input and an output",
            str(REQUEST_ID),
        )
        self.assert_operation_rejected(
            detection_input(output_ids=(MEDIA_ID,)), "both an input and an output"
        )

    def test_the_operations_own_id_is_not_allowed_in_inputs_or_outputs(self) -> None:
        self.assert_operation_rejected(
            review_input(input_ids=(OPERATION_ID, REQUEST_ID)), "operation's own id"
        )
        self.assert_operation_rejected(
            review_input(output_ids=(OUTPUT_1, OPERATION_ID)), "operation's own id"
        )
        self.assert_operation_rejected(
            detection_input(
                input_ids=(OPERATION_ID,), renditions=(rendition_input(media_id=OPERATION_ID),)
            ),
            "operation's own id",
        )
        self.assert_operation_rejected(
            detection_input(output_ids=(OPERATION_ID,)), "operation's own id"
        )

    def test_identifiers_are_not_checked_against_other_records(self) -> None:
        # Resolving identifiers is done by the contract that holds the records.
        operation = Operation(**review_input(input_ids=(UUID(int=1),), output_ids=(UUID(int=2),)))
        self.assertEqual(operation.input_ids, (UUID(int=1),))

    def test_id_tuples_accept_lists_and_strings_and_become_tuples(self) -> None:
        operation = Operation(**review_input(input_ids=[str(SUBJECT_ID)], output_ids=[str(OUTPUT_1)]))
        self.assertEqual(operation.input_ids, (SUBJECT_ID,))
        self.assertEqual(operation.output_ids, (OUTPUT_1,))
        self.assertIsInstance(operation.input_ids, tuple)
        self.assertIsInstance(operation.output_ids, tuple)

    def test_id_tuple_members_are_validated(self) -> None:
        for field in ("input_ids", "output_ids"):
            for members in (("not-a-uuid",), (123,), (None,), (b"x",), ("",), (SUBJECT_ID, "x")):
                with self.subTest(field=field, members=members):
                    other = {"output_ids": (OUTPUT_1,)} if field == "input_ids" else {}
                    self.assert_rejected(Operation, review_input(**{field: members}, **other))

    def test_id_tuples_are_not_plain_strings_or_none(self) -> None:
        for field in ("input_ids", "output_ids"):
            for value in (str(SUBJECT_ID), None, 5, {SUBJECT_ID: 1}):
                with self.subTest(field=field, value=value):
                    self.assert_rejected(Operation, review_input(**{field: value}))

    def test_task_sha256_follows_the_sha256_convention(self) -> None:
        for value in (TASK_SHA.upper(), TASK_SHA[:63], TASK_SHA + "0", "g" * 64, "", " " + TASK_SHA, 5, b"a" * 64):
            with self.subTest(value=value):
                self.assert_rejected(Operation, detection_input(task_sha256=value))
        self.assertEqual(Operation(**detection_input(task_sha256="0" * 64)).task_sha256, "0" * 64)

    def test_provider_and_model_fields_are_strict(self) -> None:
        self.assertEqual(Operation(**detection_input(provider="  acme  ")).provider, "acme")
        for value in ("", "   ", 5, b"acme", ["acme"]):
            with self.subTest(provider=value):
                self.assert_rejected(Operation, detection_input(provider=value))
        for value in ({"name": ""}, {"name": "x", "extra": 1}, {}, "acme-det", 5):
            with self.subTest(model=value):
                self.assert_rejected(Operation, detection_input(model=value))
        for value in ({}, {"name": " "}, "x", None, 5):
            with self.subTest(producer=value):
                self.assert_rejected(Operation, detection_input(producer=value))

    def test_renditions_are_a_tuple_of_image_renditions(self) -> None:
        operation = Operation(**detection_input(renditions=[rendition_input()]))
        self.assertIsInstance(operation.renditions, tuple)
        self.assertIsInstance(operation.renditions[0], ImageRendition)
        for value in ("x", None, 5, ({"media_id": MEDIA_ID},), (None,), (rendition_input(policy="other"),)):
            with self.subTest(value=value):
                self.assert_rejected(Operation, detection_input(renditions=value))

    def test_confidence_rule_is_a_valid_rule_or_none(self) -> None:
        self.assertIsNone(Operation(**detection_input(confidence_rule=None)).confidence_rule)
        for value in ("rule", 5, {}, rule_input(min_detection_confidence=2), without(rule_input(), "model_version")):
            with self.subTest(value=value):
                self.assert_rejected(Operation, detection_input(confidence_rule=value))

    def test_unexpected_fields_are_rejected(self) -> None:
        for name in ("status", "actor", "notes", "output", "inputs"):
            with self.subTest(name=name):
                error = self.assert_rejected(Operation, review_input(**{name: 1}))
                self.assertEqual(error_types(error), {"extra_forbidden"})


class OperationTimestampTests(RejectionMixin):
    def test_aware_datetimes_are_accepted_and_keep_their_zone(self) -> None:
        zone = timezone(timedelta(hours=5, minutes=30))
        local = datetime(2024, 5, 1, 17, 30, tzinfo=zone)
        operation = Operation(**review_input(started_at=START, completed_at=local))
        self.assertEqual(operation.started_at, START)
        self.assertEqual(operation.completed_at, local)
        self.assertEqual(operation.completed_at.utcoffset() if operation.completed_at else None, timedelta(hours=5, minutes=30))

    def test_iso_strings_with_a_zone_are_accepted(self) -> None:
        operation = Operation(
            **review_input(started_at="2024-05-01T12:00:00Z", completed_at="2024-05-01T17:30:00+05:30")
        )
        self.assertEqual(operation.started_at, START)
        self.assertEqual(operation.completed_at, START)

    def test_naive_values_are_rejected(self) -> None:
        for value in (
            datetime(2024, 5, 1, 12, 0, 0),
            "2024-05-01T12:00:00",
            "2024-05-01 12:00:00",
            "2024-05-01",
        ):
            for field in ("started_at", "completed_at"):
                with self.subTest(field=field, value=value):
                    self.assert_rejected(Operation, review_input(**{field: value}))

    def test_other_value_types_are_rejected(self) -> None:
        for value in (1714564800, 1714564800.0, "1714564800", True, False, 0, date(2024, 5, 1), "", "now", [START], b"2024"):
            for field in ("started_at", "completed_at"):
                with self.subTest(field=field, value=value):
                    self.assert_rejected(Operation, review_input(**{field: value}))

    def test_json_round_trip_keeps_aware_times_and_offsets(self) -> None:
        zone = timezone(timedelta(hours=-7))
        operation = Operation(
            **review_input(started_at=datetime(2024, 5, 1, 5, 0, tzinfo=zone), completed_at=datetime(2024, 5, 1, 5, 0, 1, 250000, tzinfo=zone))
        )
        restored = Operation.model_validate_json(operation.model_dump_json())
        self.assertEqual(restored, operation)
        self.assertEqual(restored.started_at.utcoffset() if restored.started_at else None, timedelta(hours=-7))

    def test_completed_before_started_is_rejected(self) -> None:
        self.assert_operation_rejected(
            review_input(started_at=START, completed_at=START - timedelta(microseconds=1)),
            "completed_at",
            "earlier than started_at",
        )

    def test_equal_and_later_times_are_accepted(self) -> None:
        for completed in (START, START + timedelta(microseconds=1), START + timedelta(hours=3)):
            with self.subTest(completed=completed):
                self.assertEqual(Operation(**review_input(started_at=START, completed_at=completed)).completed_at, completed)

    def test_ordering_compares_instants_across_time_zones(self) -> None:
        zone = timezone(timedelta(hours=5, minutes=30))
        self.assert_operation_rejected(
            review_input(started_at=START, completed_at=datetime(2024, 5, 1, 17, 29, 59, tzinfo=zone)),
            "earlier than started_at",
        )
        equal = Operation(**review_input(started_at=START, completed_at=datetime(2024, 5, 1, 17, 30, tzinfo=zone)))
        self.assertIsNotNone(equal.completed_at)

    def test_either_or_both_times_may_be_absent(self) -> None:
        only_start = Operation(**review_input(started_at=START))
        only_end = Operation(**review_input(completed_at=START))
        neither = Operation(**review_input())
        self.assertEqual((only_start.started_at, only_start.completed_at), (START, None))
        self.assertEqual((only_end.started_at, only_end.completed_at), (None, START))
        self.assertEqual((neither.started_at, neither.completed_at), (None, None))
        # A completion time alone is never "earlier" than an absent start.
        far_past = datetime(1970, 1, 1, tzinfo=timezone.utc)
        self.assertEqual(Operation(**review_input(completed_at=far_past)).completed_at, far_past)

    def test_explicit_none_is_accepted(self) -> None:
        operation = Operation(**review_input(started_at=None, completed_at=None))
        self.assertEqual((operation.started_at, operation.completed_at), (None, None))


class DetectionOperationTests(RejectionMixin):
    def test_provider_model_and_task_hash_are_required(self) -> None:
        for name in ("provider", "model", "task_sha256"):
            with self.subTest(field=name, how="None"):
                self.assert_operation_rejected(detection_input(**{name: None}), f"{name} is required")
            with self.subTest(field=name, how="omitted"):
                self.assert_operation_rejected(without(detection_input(), name), f"{name} is required")

    def test_exactly_one_input_is_required(self) -> None:
        self.assert_operation_rejected(
            detection_input(input_ids=(), renditions=(rendition_input(),)), "exactly one input id, got 0"
        )
        self.assert_operation_rejected(
            detection_input(input_ids=(MEDIA_ID, OTHER_MEDIA_ID)), "exactly one input id, got 2"
        )
        self.assert_operation_rejected(
            detection_input(input_ids=(MEDIA_ID, OTHER_MEDIA_ID, SUBJECT_ID)), "exactly one input id, got 3"
        )

    def test_exactly_one_rendition_is_required(self) -> None:
        self.assert_operation_rejected(detection_input(renditions=()), "exactly one rendition, got 0")
        self.assert_operation_rejected(without(detection_input(), "renditions"), "exactly one rendition, got 0")
        two = (rendition_input(), rendition_input(sha256="1" * 64))
        self.assert_operation_rejected(detection_input(renditions=two), "exactly one rendition, got 2")
        same = (rendition_input(), rendition_input())
        self.assert_operation_rejected(detection_input(renditions=same), "exactly one rendition, got 2")

    def test_rendition_media_id_must_equal_the_input_id(self) -> None:
        self.assert_operation_rejected(
            detection_input(renditions=(rendition_input(media_id=OTHER_MEDIA_ID),)),
            "media_id",
            str(OTHER_MEDIA_ID),
            str(MEDIA_ID),
        )
        self.assertEqual(
            Operation(**detection_input(input_ids=(OTHER_MEDIA_ID,), renditions=(rendition_input(media_id=OTHER_MEDIA_ID),))).input_ids,
            (OTHER_MEDIA_ID,),
        )

    def test_empty_outputs_are_accepted(self) -> None:
        operation = Operation(**detection_input(output_ids=()))
        self.assertEqual(operation.output_ids, ())
        self.assertIs(operation.kind, OperationKind.DETECTION)
        restored = Operation.model_validate_json(operation.model_dump_json())
        self.assertEqual(restored, operation)

    def test_confidence_rule_may_be_none(self) -> None:
        operation = Operation(**detection_input(confidence_rule=None))
        self.assertIsNone(operation.confidence_rule)
        self.assertIsNone(Operation(**without(detection_input(), "confidence_rule")).confidence_rule)

    def test_a_valid_confidence_rule_is_accepted_and_kept_exactly(self) -> None:
        rule = ConfidenceRule(**rule_input(model_version=None, min_detection_confidence=0.1))
        operation = Operation(**detection_input(confidence_rule=rule))
        self.assertEqual(operation.confidence_rule, rule)
        self.assertIsNone(operation.confidence_rule.model_version if operation.confidence_rule else "x")
        self.assertEqual(operation.confidence_rule.min_detection_confidence if operation.confidence_rule else None, 0.1)

    def test_rendition_with_alpha_and_other_orientations(self) -> None:
        rendition = rendition_input(exif_orientation=8, alpha_composited=True)
        operation = Operation(**detection_input(renditions=(rendition,)))
        self.assertEqual(operation.renditions[0].exif_orientation, 8)
        self.assertIs(operation.renditions[0].alpha_composited, True)

    def test_timestamps_work_on_a_detection_operation(self) -> None:
        operation = Operation(**detection_input(started_at=START, completed_at=START + timedelta(seconds=2)))
        self.assertEqual(operation.completed_at, START + timedelta(seconds=2))

    def test_a_changed_copy_is_rejected_when_validated_again(self) -> None:
        operation = Operation(**detection_input())
        for update in ({"provider": None}, {"input_ids": ()}, {"renditions": ()}, {"task_sha256": None}):
            with self.subTest(update=update):
                with self.assertRaises(PydanticValidationError):
                    Operation.model_validate(operation.model_copy(update=update))

    def test_json_round_trip(self) -> None:
        operation = Operation(**detection_input(started_at=START, completed_at=START + timedelta(seconds=2)))
        restored = Operation.model_validate_json(operation.model_dump_json())
        self.assertEqual(restored, operation)
        self.assertEqual(Operation.model_validate(operation.model_dump()), operation)
        self.assertEqual(Operation.model_validate(operation.model_dump(mode="json")), operation)
        self.assertIsInstance(restored.input_ids, tuple)
        self.assertIsInstance(restored.renditions, tuple)


class ReviewOperationTests(RejectionMixin):
    def test_machine_fields_must_be_absent(self) -> None:
        cases = {
            "provider": "acme-vision",
            "model": {"name": "acme-det"},
            "task_sha256": TASK_SHA,
            "confidence_rule": rule_input(),
        }
        for name, value in cases.items():
            with self.subTest(field=name):
                self.assert_operation_rejected(review_input(**{name: value}), f"{name} must be None")

    def test_renditions_must_be_empty(self) -> None:
        self.assert_operation_rejected(
            review_input(renditions=(rendition_input(media_id=SUBJECT_ID),)), "renditions must be empty"
        )

    def test_at_least_one_input_is_required(self) -> None:
        self.assert_operation_rejected(review_input(input_ids=()), "at least one input id")

    def test_at_least_one_output_is_required(self) -> None:
        self.assert_operation_rejected(review_input(output_ids=()), "at least one output id")
        self.assert_operation_rejected(without(review_input(), "output_ids"), "at least one output id")

    def test_many_inputs_and_outputs_are_accepted(self) -> None:
        operation = Operation(
            **review_input(
                input_ids=(SUBJECT_ID, REQUEST_ID, MEDIA_ID, OTHER_MEDIA_ID),
                output_ids=(OUTPUT_1, OUTPUT_2, OUTPUT_3),
            )
        )
        self.assertEqual(len(operation.input_ids), 4)
        self.assertEqual(len(operation.output_ids), 3)

    def test_producer_is_still_required_and_timestamps_are_allowed(self) -> None:
        operation = Operation(**review_input(started_at=START, completed_at=START))
        self.assertEqual(operation.producer.name, "shapein3d.checkpoints.apply_reviews")
        self.assertIsNone(operation.producer.version)

    def test_a_changed_copy_is_rejected_when_validated_again(self) -> None:
        operation = Operation(**review_input())
        for update in ({"provider": "x"}, {"input_ids": ()}, {"output_ids": ()}, {"task_sha256": TASK_SHA}):
            with self.subTest(update=update):
                with self.assertRaises(PydanticValidationError):
                    Operation.model_validate(operation.model_copy(update=update))

    def test_json_round_trip(self) -> None:
        operation = Operation(**review_input(started_at=START))
        restored = Operation.model_validate_json(operation.model_dump_json())
        self.assertEqual(restored, operation)
        self.assertEqual(restored.input_ids, (SUBJECT_ID, REQUEST_ID))


class MachineGeneratedPropertyTests(RejectionMixin):
    def test_detection_is_machine_generated(self) -> None:
        self.assertIs(Operation(**detection_input()).is_machine_generated, True)

    def test_review_is_not_machine_generated(self) -> None:
        self.assertIs(Operation(**review_input()).is_machine_generated, False)

    def test_value_is_true_exactly_for_detection(self) -> None:
        for kind in OperationKind:
            data = detection_input() if kind is OperationKind.DETECTION else review_input()
            with self.subTest(kind=kind):
                self.assertIs(Operation(**data).is_machine_generated, kind is OperationKind.DETECTION)

    def test_it_is_a_read_only_property_not_a_field(self) -> None:
        self.assertIsInstance(Operation.__dict__["is_machine_generated"], property)
        self.assertIsNone(Operation.__dict__["is_machine_generated"].fset)
        self.assertNotIn("is_machine_generated", Operation.model_fields)
        self.assertNotIn("is_machine_generated", Operation.model_json_schema()["properties"])

    def test_it_is_not_serialized(self) -> None:
        for data in (detection_input(), review_input()):
            operation = Operation(**data)
            with self.subTest(kind=operation.kind):
                self.assertNotIn("is_machine_generated", operation.model_dump())
                self.assertNotIn("is_machine_generated", json.loads(operation.model_dump_json()))

    def test_it_cannot_be_supplied(self) -> None:
        for data in (detection_input(), review_input()):
            for value in (True, False):
                with self.subTest(kind=data["kind"], value=value):
                    error = self.assert_rejected(Operation, {**data, "is_machine_generated": value})
                    self.assertEqual(error_types(error), {"extra_forbidden"})

    def test_it_cannot_be_assigned(self) -> None:
        for data in (detection_input(), review_input()):
            operation = Operation(**data)
            expected = operation.is_machine_generated
            with self.subTest(kind=operation.kind):
                with self.assertRaises((PydanticValidationError, AttributeError)):
                    operation.is_machine_generated = not expected  # type: ignore[misc]
                with self.assertRaises((PydanticValidationError, AttributeError)):
                    del operation.is_machine_generated
                self.assertIs(operation.is_machine_generated, expected)

    def test_it_cannot_be_overridden_by_a_copy_update(self) -> None:
        detection = Operation(**detection_input())
        copied = detection.model_copy(update={"is_machine_generated": False})
        self.assertIs(copied.is_machine_generated, True)

    def test_it_follows_kind_and_nothing_else(self) -> None:
        detection = Operation(**detection_input())
        self.assertIs(detection.model_copy(update={"kind": OperationKind.REVIEW}).is_machine_generated, False)
        review = Operation(**review_input())
        self.assertIs(review.model_copy(update={"kind": OperationKind.DETECTION}).is_machine_generated, True)

    def test_it_survives_a_round_trip(self) -> None:
        for data in (detection_input(), review_input()):
            operation = Operation(**data)
            restored = Operation.model_validate_json(operation.model_dump_json())
            with self.subTest(kind=operation.kind):
                self.assertIs(restored.is_machine_generated, operation.is_machine_generated)


class OperationContractTests(unittest.TestCase):
    def test_is_a_frozen_hashable_contract(self) -> None:
        operation = Operation(**detection_input())
        self.assertIsInstance(operation, ContractModel)
        for name, value in (("kind", OperationKind.REVIEW), ("provider", "x"), ("input_ids", ()), ("output_ids", ())):
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError):
                    setattr(operation, name, value)
        self.assertEqual(hash(operation), hash(Operation(**detection_input())))
        self.assertEqual(operation, Operation(**detection_input()))
        self.assertNotEqual(operation, Operation(**detection_input(output_ids=(OUTPUT_2, OUTPUT_1))))

    def test_collections_are_immutable_tuples(self) -> None:
        operation = Operation(**detection_input())
        for value in (operation.input_ids, operation.output_ids, operation.renditions):
            self.assertIsInstance(value, tuple)
        with self.assertRaises(AttributeError):
            operation.input_ids.append(OUTPUT_3)  # type: ignore[attr-defined]

    def test_copy_does_not_share_or_change_the_original(self) -> None:
        operation = Operation(**detection_input())
        clone = copy.deepcopy(operation)
        self.assertEqual(clone, operation)
        self.assertEqual(operation.input_ids, (MEDIA_ID,))

    def test_serialized_detection_form(self) -> None:
        dumped = json.loads(Operation(**detection_input(started_at=START, completed_at=START)).model_dump_json())
        self.assertEqual(
            set(dumped),
            {"id", "kind", "producer", "provider", "model", "input_ids", "output_ids", "renditions",
             "task_sha256", "confidence_rule", "started_at", "completed_at"},
        )  # fmt: skip
        self.assertEqual(dumped["kind"], "detection")
        self.assertEqual(dumped["input_ids"], [str(MEDIA_ID)])
        self.assertEqual(dumped["started_at"], "2024-05-01T12:00:00Z")
        self.assertEqual(dumped["renditions"][0]["policy"], POLICY)

    def test_json_schema(self) -> None:
        schema = Operation.model_json_schema()
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(set(schema["required"]), {"kind", "producer", "input_ids"})
        for name, field in schema["properties"].items():
            self.assertTrue(field.get("description"), name)
        self.assertEqual(set(schema["properties"]), set(detection_input()) | {"started_at", "completed_at"})


class PublicExportTests(unittest.TestCase):
    def test_new_names_are_exported_and_are_the_defining_objects(self) -> None:
        expected = {
            "ImageRendition": operations_module.ImageRendition,
            "Operation": operations_module.Operation,
            "OperationKind": units_module.OperationKind,
        }
        for name, obj in expected.items():
            with self.subTest(name=name):
                self.assertIn(name, contracts.__all__)
                self.assertIs(getattr(contracts, name), obj)

    def test_total_exports_and_ordering(self) -> None:
        # The exact set is pinned by EXPECTED_EXPORTS in test_contracts_exports.py,
        # so later tasks can add exports without changing this test.
        self.assertGreaterEqual(len(contracts.__all__), PREVIOUS_EXPORTS_BEFORE_TASK_3 + len(NEW_EXPORTS))
        self.assertEqual(contracts.__all__, sorted(contracts.__all__))
        self.assertEqual(len(contracts.__all__), len(set(contracts.__all__)))

    def test_task_2_exports_are_preserved(self) -> None:
        for name in ("AnalysisTask", "ConfidencePolicy", "ConfidenceRule", "compute_task_sha256"):
            with self.subTest(name=name):
                self.assertIn(name, contracts.__all__)

    def test_private_names_are_not_exposed_and_root_is_unchanged(self) -> None:
        for name in ("_Sha256", "_ISO_DATE_PREFIX"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(contracts, name))
        for name in NEW_EXPORTS:
            self.assertFalse(hasattr(shapein3d, name))


class ArchitectureTests(unittest.TestCase):
    def test_module_imports_only_stdlib_pydantic_and_contract_modules(self) -> None:
        tree = ast.parse(Path(operations_module.__file__).read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, "relative import")
                imported.add(node.module or "")
        for name in imported:
            with self.subTest(module=name):
                top = name.split(".")[0]
                if top == "shapein3d":
                    self.assertTrue(name.startswith("shapein3d.contracts."), name)
                else:
                    self.assertIn(top, {"datetime", "typing", "uuid", "pydantic"})
        self.assertFalse(any(isinstance(node, (ast.AsyncFunctionDef, ast.Await)) for node in ast.walk(tree)))

    def test_importing_the_module_loads_no_other_sdk_package_or_image_library(self) -> None:
        script = (
            "import sys\n"
            "import shapein3d.contracts.operations\n"
            "banned = ('shapein3d.core', 'shapein3d.ingestion', 'shapein3d.intelligence',\n"
            "          'shapein3d.providers', 'shapein3d.checkpoints', 'shapein3d.workflows')\n"
            "heavy = {'PIL', 'numpy', 'cv2', 'fastapi', 'starlette', 'requests', 'httpx', 'aiohttp', 'urllib3'}\n"
            "loaded = sorted(m for m in sys.modules if m.startswith(banned) or m.split('.')[0] in heavy)\n"
            "assert not loaded, loaded\n"
        )
        result = subprocess.run(
            [sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_module_can_be_imported_first(self) -> None:
        result = subprocess.run(
            [sys.executable, "-B", "-c", "import shapein3d.contracts.operations\nimport shapein3d.contracts\n"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
