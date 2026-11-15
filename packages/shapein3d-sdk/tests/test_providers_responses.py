"""Tests for the provider response types and task-relative response validation."""

import json
import sys
import unittest
from pathlib import Path
from typing import Any

from pydantic import ValidationError as PydanticValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests is not a package

from fake_providers import detection, make_response, make_task  # noqa: E402
from shapein3d.contracts import ContractModel, ProducerInfo  # noqa: E402
from shapein3d.providers import (  # noqa: E402
    DetectionResponse,
    ProviderBox,
    ProviderCallError,
    ProviderDetection,
    ProviderErrorCode,
    ProviderLabel,
    validate_detection_response,
)

BOX = {"x_min": 0.1, "y_min": 0.2, "x_max": 0.6, "y_max": 0.9}
SECRET_LABEL = "SECRET-LABEL-FROM-MODEL"


def locations(error: PydanticValidationError) -> list[tuple[Any, ...]]:
    return [item["loc"] for item in error.errors()]


def response_data(*detections: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "provider": "fake-provider",
        "model": {"name": "fake-model", "version": "1"},
        "detections": list(detections),
    }
    data.update(overrides)
    return data


BAD_SCORES = (float("nan"), float("inf"), float("-inf"), -0.0001, 1.0001, -1, 2, 100, True, False, "0.5", "1", [0.5], b"0.5")


class ProviderBoxTests(unittest.TestCase):
    def test_a_valid_box(self) -> None:
        box = ProviderBox(**BOX)
        self.assertEqual((box.x_min, box.y_min, box.x_max, box.y_max), (0.1, 0.2, 0.6, 0.9))

    def test_the_whole_image_is_a_valid_box(self) -> None:
        box = ProviderBox(x_min=0, y_min=0, x_max=1, y_max=1)
        self.assertEqual((box.x_min, box.x_max), (0.0, 1.0))

    def test_a_tiny_box_is_valid(self) -> None:
        ProviderBox(x_min=0.5, y_min=0.5, x_max=0.5000001, y_max=0.5000001)

    def test_values_outside_zero_to_one_are_rejected_not_clamped(self) -> None:
        for name in ("x_min", "y_min", "x_max", "y_max"):
            for value in (-0.001, 1.001, -1, 2, 640, 1e9):
                with self.subTest(field=name, value=value):
                    data = {"x_min": 0.1, "y_min": 0.1, "x_max": 0.9, "y_max": 0.9, name: value}
                    with self.assertRaises(PydanticValidationError) as ctx:
                        ProviderBox(**data)
                    self.assertEqual(locations(ctx.exception), [(name,)])

    def test_non_finite_values_are_rejected(self) -> None:
        for name in ("x_min", "y_min", "x_max", "y_max"):
            for value in (float("nan"), float("inf"), float("-inf")):
                with self.subTest(field=name, value=value):
                    data = {"x_min": 0.1, "y_min": 0.1, "x_max": 0.9, "y_max": 0.9, name: value}
                    with self.assertRaises(PydanticValidationError):
                        ProviderBox(**data)

    def test_booleans_and_text_are_rejected(self) -> None:
        for name in ("x_min", "y_min", "x_max", "y_max"):
            for value in (True, False, "0.5", None, [0.5]):
                with self.subTest(field=name, value=value):
                    data = {"x_min": 0.1, "y_min": 0.1, "x_max": 0.9, "y_max": 0.9, name: value}
                    with self.assertRaises(PydanticValidationError):
                        ProviderBox(**data)

    def test_zero_or_negative_width_is_rejected(self) -> None:
        for x_min, x_max in ((0.5, 0.5), (0.6, 0.4), (1.0, 1.0), (0.0, 0.0)):
            with self.subTest(x_min=x_min, x_max=x_max):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ProviderBox(x_min=x_min, y_min=0.1, x_max=x_max, y_max=0.9)
                self.assertIn("x_min must be less than x_max", str(ctx.exception))

    def test_zero_or_negative_height_is_rejected(self) -> None:
        for y_min, y_max in ((0.5, 0.5), (0.6, 0.4), (1.0, 1.0), (0.0, 0.0)):
            with self.subTest(y_min=y_min, y_max=y_max):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ProviderBox(x_min=0.1, y_min=y_min, x_max=0.9, y_max=y_max)
                self.assertIn("y_min must be less than y_max", str(ctx.exception))

    def test_every_coordinate_is_required(self) -> None:
        for name in ("x_min", "y_min", "x_max", "y_max"):
            with self.subTest(field=name):
                data = dict(BOX)
                del data[name]
                with self.assertRaises(PydanticValidationError) as ctx:
                    ProviderBox(**data)
                self.assertEqual(ctx.exception.errors()[0]["type"], "missing")

    def test_extra_fields_are_rejected(self) -> None:
        for name in ("width", "height", "confidence", "unit", "label"):
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ProviderBox(**BOX, **{name: 1})
                self.assertEqual(ctx.exception.errors()[0]["type"], "extra_forbidden")

    def test_a_box_is_immutable_and_round_trips(self) -> None:
        box = ProviderBox(**BOX)
        with self.assertRaises(PydanticValidationError):
            box.x_min = 0.0  # type: ignore[misc]
        self.assertEqual(ProviderBox.model_validate_json(box.model_dump_json()), box)
        self.assertEqual(ProviderBox.model_validate(box.model_dump()), box)

    def test_the_box_description_names_the_convention(self) -> None:
        for name, field in ProviderBox.model_json_schema()["properties"].items():
            self.assertTrue(field.get("description"), name)
            self.assertEqual((field["minimum"], field["maximum"]), (0.0, 1.0))


class ProviderLabelTests(unittest.TestCase):
    def test_a_label_without_a_score(self) -> None:
        item = ProviderLabel(label="M6 hex bolt")
        self.assertEqual(item.label, "M6 hex bolt")
        self.assertIsNone(item.confidence)

    def test_a_label_with_an_identity_confidence(self) -> None:
        for value in (0, 1, 0.0, 1.0, 0.5, 1e-9):
            with self.subTest(value=value):
                self.assertEqual(ProviderLabel(label="x", confidence=value).confidence, value)

    def test_invalid_scores_are_rejected_not_repaired(self) -> None:
        for value in BAD_SCORES:
            with self.subTest(value=repr(value)):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ProviderLabel(label="x", confidence=value)
                self.assertEqual(locations(ctx.exception)[0][0], "confidence")

    def test_an_empty_label_is_rejected(self) -> None:
        for value in ("", "  ", "\n", None, 5, True, b"x", ["x"]):
            with self.subTest(value=repr(value)):
                with self.assertRaises(PydanticValidationError):
                    ProviderLabel(label=value)

    def test_the_label_is_stored_without_surrounding_whitespace_and_otherwise_as_given(self) -> None:
        self.assertEqual(ProviderLabel(label="  M6 Hex Bolt ").label, "M6 Hex Bolt")

    def test_extra_fields_and_immutability(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            ProviderLabel(label="x", rank=1)
        self.assertEqual(ctx.exception.errors()[0]["type"], "extra_forbidden")
        item = ProviderLabel(label="x")
        with self.assertRaises(PydanticValidationError):
            item.label = "y"  # type: ignore[misc]

    def test_the_label_is_required(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            ProviderLabel()  # type: ignore[call-arg]
        self.assertEqual(ctx.exception.errors()[0]["type"], "missing")


class ProviderDetectionTests(unittest.TestCase):
    def test_a_detection_with_everything(self) -> None:
        item = ProviderDetection(
            box=BOX, confidence=0.9, labels=[{"label": "bracket", "confidence": 0.7}, {"label": "hinge", "confidence": 0.2}]
        )
        self.assertIsInstance(item.box, ProviderBox)
        self.assertEqual(item.confidence, 0.9)
        self.assertEqual([entry.label for entry in item.labels], ["bracket", "hinge"])
        self.assertEqual([entry.confidence for entry in item.labels], [0.7, 0.2])

    def test_the_two_scores_are_independent(self) -> None:
        item = ProviderDetection(confidence=0.1, labels=[{"label": "x", "confidence": 0.99}])
        self.assertEqual((item.confidence, item.labels[0].confidence), (0.1, 0.99))
        item = ProviderDetection(labels=[{"label": "x", "confidence": 0.3}])
        self.assertIsNone(item.confidence)

    def test_a_detection_needs_only_a_label(self) -> None:
        item = ProviderDetection(labels=[{"label": "x"}])
        self.assertIsNone(item.box)
        self.assertIsNone(item.confidence)
        self.assertIsNone(item.labels[0].confidence)

    def test_labels_become_an_immutable_tuple_in_order(self) -> None:
        item = ProviderDetection(labels=[{"label": "b"}, {"label": "a"}, {"label": "c"}])
        self.assertIsInstance(item.labels, tuple)
        self.assertEqual([entry.label for entry in item.labels], ["b", "a", "c"])
        self.assertFalse(hasattr(item.labels, "append"))

    def test_missing_or_empty_labels_are_rejected(self) -> None:
        for value in ([], (), None, "bracket", {"label": "x"}, 5):
            with self.subTest(value=repr(value)):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ProviderDetection(labels=value)
                self.assertEqual(locations(ctx.exception)[0][0], "labels")
        with self.assertRaises(PydanticValidationError) as ctx:
            ProviderDetection()  # type: ignore[call-arg]
        self.assertEqual(ctx.exception.errors()[0]["type"], "missing")

    def test_duplicate_labels_are_rejected(self) -> None:
        for labels in (
            ["a", "a"],
            ["a", "b", "a"],
            ["a", " a "],
            ["\u00e9", "e\u0301"],  # the same text in NFC and NFD
        ):
            with self.subTest(labels=labels):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ProviderDetection(labels=[{"label": entry} for entry in labels])
                self.assertIn("duplicates", str(ctx.exception))

    def test_a_duplicate_label_is_rejected_even_with_different_scores(self) -> None:
        with self.assertRaises(PydanticValidationError):
            ProviderDetection(labels=[{"label": "a", "confidence": 0.9}, {"label": "a", "confidence": 0.1}])

    def test_labels_that_differ_only_in_case_are_different(self) -> None:
        item = ProviderDetection(labels=[{"label": "Bolt"}, {"label": "bolt"}])
        self.assertEqual(len(item.labels), 2)

    def test_the_duplicate_message_does_not_repeat_the_label(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            ProviderDetection(labels=[{"label": SECRET_LABEL}, {"label": SECRET_LABEL}])
        self.assertNotIn(SECRET_LABEL, ctx.exception.errors()[0]["msg"])

    def test_invalid_detection_confidence_is_rejected(self) -> None:
        for value in BAD_SCORES:
            with self.subTest(value=repr(value)):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ProviderDetection(confidence=value, labels=[{"label": "x"}])
                self.assertEqual(locations(ctx.exception)[0][0], "confidence")

    def test_an_invalid_nested_box_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            ProviderDetection(box={"x_min": 0.5, "y_min": 0.1, "x_max": 0.5, "y_max": 0.9}, labels=[{"label": "x"}])
        self.assertEqual(locations(ctx.exception)[0][0], "box")

    def test_a_box_in_pixels_is_rejected_not_rescaled(self) -> None:
        with self.assertRaises(PydanticValidationError):
            ProviderDetection(box={"x_min": 10, "y_min": 20, "x_max": 300, "y_max": 400}, labels=[{"label": "x"}])

    def test_an_invalid_nested_label_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            ProviderDetection(labels=[{"label": "ok"}, {"label": "bad", "confidence": 1.5}])
        self.assertEqual(locations(ctx.exception)[0][:3], ("labels", 1, "confidence"))

    def test_unexpected_fields_are_rejected(self) -> None:
        for name in ("id", "target_id", "detection_id", "candidate_id", "operation_id", "status", "review", "media", "raw", "producer"):
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ProviderDetection(labels=[{"label": "x"}], **{name: "x"})
                self.assertEqual(ctx.exception.errors()[0]["type"], "extra_forbidden")

    def test_immutability_and_round_trip(self) -> None:
        item = ProviderDetection(box=BOX, confidence=0.5, labels=[{"label": "a", "confidence": 0.5}])
        with self.assertRaises(PydanticValidationError):
            item.confidence = 0.1  # type: ignore[misc]
        with self.assertRaises(PydanticValidationError):
            item.labels = ()  # type: ignore[misc]
        self.assertEqual(ProviderDetection.model_validate_json(item.model_dump_json()), item)


class DetectionResponseTests(unittest.TestCase):
    def test_a_valid_response(self) -> None:
        response = DetectionResponse(
            **response_data(
                {"box": BOX, "confidence": 0.8, "labels": [{"label": "bracket", "confidence": 0.6}]},
                {"labels": [{"label": "washer"}]},
            )
        )
        self.assertEqual(response.provider, "fake-provider")
        self.assertEqual(response.model, ProducerInfo(name="fake-model", version="1"))
        self.assertEqual(len(response.detections), 2)
        self.assertIsInstance(response.detections, tuple)

    def test_zero_detections_is_valid(self) -> None:
        for value in ([], ()):
            with self.subTest(value=value):
                response = DetectionResponse(**response_data(detections=value))
                self.assertEqual(response.detections, ())

    def test_the_detections_field_is_required(self) -> None:
        data = response_data()
        del data["detections"]
        with self.assertRaises(PydanticValidationError) as ctx:
            DetectionResponse(**data)
        self.assertEqual([(item["type"], item["loc"]) for item in ctx.exception.errors()], [("missing", ("detections",))])

    def test_detections_must_be_a_sequence(self) -> None:
        for value in (None, "none", 5, {"labels": [{"label": "x"}]}):
            with self.subTest(value=repr(value)):
                with self.assertRaises(PydanticValidationError):
                    DetectionResponse(**response_data(detections=value))

    def test_the_provider_is_required_and_nonempty(self) -> None:
        data = response_data()
        del data["provider"]
        with self.assertRaises(PydanticValidationError) as ctx:
            DetectionResponse(**data)
        self.assertEqual([(item["type"], item["loc"]) for item in ctx.exception.errors()], [("missing", ("provider",))])
        for value in ("", "   ", None, 5, True, b"p"):
            with self.subTest(value=repr(value)):
                with self.assertRaises(PydanticValidationError) as ctx:
                    DetectionResponse(**response_data(provider=value))
                self.assertEqual(locations(ctx.exception), [("provider",)])

    def test_the_model_identity_is_required(self) -> None:
        data = response_data()
        del data["model"]
        with self.assertRaises(PydanticValidationError) as ctx:
            DetectionResponse(**data)
        self.assertEqual([(item["type"], item["loc"]) for item in ctx.exception.errors()], [("missing", ("model",))])

    def test_the_model_name_is_required_and_nonempty(self) -> None:
        for model in ({}, {"version": "1"}, {"name": ""}, {"name": "  ", "version": "1"}, {"name": None}, None, "fake-model", 5):
            with self.subTest(model=repr(model)):
                with self.assertRaises(PydanticValidationError) as ctx:
                    DetectionResponse(**response_data(model=model))
                self.assertEqual(locations(ctx.exception)[0][0], "model")

    def test_the_model_version_is_optional(self) -> None:
        for model, expected in (
            ({"name": "m"}, None),
            ({"name": "m", "version": None}, None),
            ({"name": "m", "version": "2024-06"}, "2024-06"),
            ({"name": "m", "version": " 3 "}, "3"),
        ):
            with self.subTest(model=model):
                self.assertEqual(DetectionResponse(**response_data(model=model)).model.version, expected)

    def test_a_blank_model_version_is_rejected_not_turned_into_none(self) -> None:
        for version in ("", "  ", 3, True):
            with self.subTest(version=version):
                with self.assertRaises(PydanticValidationError):
                    DetectionResponse(**response_data(model={"name": "m", "version": version}))

    def test_a_missing_version_and_an_explicit_none_are_the_same_exact_value(self) -> None:
        implicit = DetectionResponse(**response_data(model={"name": "m"}))
        explicit = DetectionResponse(**response_data(model={"name": "m", "version": None}))
        self.assertEqual(implicit, explicit)
        self.assertIsNone(json.loads(implicit.model_dump_json())["model"]["version"])

    def test_a_model_instance_is_accepted(self) -> None:
        response = DetectionResponse(**response_data(model=ProducerInfo(name="m", version=None)))
        self.assertEqual(response.model.name, "m")

    def test_unexpected_provider_fields_are_rejected(self) -> None:
        names = (
            "id", "operation_id", "target_id", "candidates", "reviews", "status", "usage", "tokens",
            "raw", "raw_response", "request_id", "model_version", "api_key", "latency_ms",
        )
        for name in names:
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    DetectionResponse(**response_data(**{name: "x"}))
                self.assertEqual(ctx.exception.errors()[0]["type"], "extra_forbidden")

    def test_unexpected_nested_fields_are_rejected(self) -> None:
        for model in ({"name": "m", "vendor": "v"},):
            with self.assertRaises(PydanticValidationError):
                DetectionResponse(**response_data(model=model))
        with self.assertRaises(PydanticValidationError):
            DetectionResponse(**response_data({"labels": [{"label": "x"}], "id": "d1"}))
        with self.assertRaises(PydanticValidationError):
            DetectionResponse(**response_data({"labels": [{"label": "x", "id": "c1"}]}))

    def test_one_invalid_detection_rejects_the_whole_response(self) -> None:
        good = {"labels": [{"label": "bracket"}]}
        cases = {
            "no labels": {"labels": []},
            "duplicate labels": {"labels": [{"label": "a"}, {"label": "a"}]},
            "bad score": {"confidence": 1.5, "labels": [{"label": "a"}]},
            "bad box": {"box": {"x_min": 0.9, "y_min": 0.1, "x_max": 0.1, "y_max": 0.9}, "labels": [{"label": "a"}]},
            "bool score": {"confidence": True, "labels": [{"label": "a"}]},
        }
        for name, bad in cases.items():
            for position in (0, 1, 2):
                with self.subTest(case=name, position=position):
                    detections = [good, good]
                    detections.insert(position, bad)
                    with self.assertRaises(PydanticValidationError) as ctx:
                        DetectionResponse(**response_data(*detections))
                    self.assertEqual(locations(ctx.exception)[0][:2], ("detections", position))

    def test_every_problem_is_reported_not_only_the_first(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            DetectionResponse(**response_data({"labels": []}, {"labels": [{"label": "x", "confidence": 2}]}))
        self.assertEqual({loc[1] for loc in locations(ctx.exception)}, {0, 1})

    def test_the_response_is_immutable(self) -> None:
        response = DetectionResponse(**response_data({"labels": [{"label": "a"}]}))
        for name, value in (("provider", "x"), ("model", ProducerInfo(name="m")), ("detections", ())):
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError):
                    setattr(response, name, value)
        self.assertFalse(hasattr(response.detections, "append"))
        self.assertFalse(hasattr(response.detections[0].labels, "append"))

    def test_the_response_is_a_contract_without_sdk_identifiers(self) -> None:
        self.assertTrue(issubclass(DetectionResponse, ContractModel))
        forbidden = {"id", "target_id", "detection_id", "candidate_id", "operation_id", "media", "producer", "status", "reviews"}
        for model in (DetectionResponse, ProviderDetection, ProviderLabel, ProviderBox):
            with self.subTest(model=model.__name__):
                self.assertFalse(forbidden & set(model.model_fields))

    def test_the_response_fields(self) -> None:
        self.assertEqual(list(DetectionResponse.model_fields), ["provider", "model", "detections"])
        self.assertEqual(list(ProviderDetection.model_fields), ["box", "confidence", "labels"])
        self.assertEqual(list(ProviderLabel.model_fields), ["label", "confidence"])
        self.assertEqual(list(ProviderBox.model_fields), ["x_min", "y_min", "x_max", "y_max"])

    def test_json_round_trip(self) -> None:
        response = DetectionResponse(
            **response_data(
                {"box": BOX, "confidence": 0.8, "labels": [{"label": "bracket", "confidence": 0.6}, {"label": "hinge"}]},
                {"labels": [{"label": "washer"}]},
                model={"name": "m"},
            )
        )
        text = response.model_dump_json()
        self.assertEqual(DetectionResponse.model_validate_json(text), response)
        self.assertEqual(DetectionResponse.model_validate(response.model_dump(mode="json")), response)
        self.assertEqual(DetectionResponse.model_validate(response.model_dump()), response)
        self.assertEqual(DetectionResponse.model_validate_json(DetectionResponse.model_validate_json(text).model_dump_json()), response)

    def test_a_json_document_with_bad_values_is_rejected(self) -> None:
        for text in (
            '{"provider": "p", "model": {"name": "m"}, "detections": [{"labels": [{"label": "x", "confidence": true}]}]}',
            '{"provider": "p", "model": {"name": "m"}, "detections": [{"labels": [{"label": "x", "confidence": NaN}]}]}',
            '{"provider": "p", "model": {"name": "m"}, "detections": [{"labels": [{"label": "x", "confidence": 1e999}]}]}',
            '{"provider": "p", "model": {"name": "m"}, "detections": [{"labels": [{"label": "x", "confidence": "0.5"}]}]}',
            '{"provider": "p", "model": {"name": "m"}}',
            '{"provider": "p", "detections": []}',
            '{"model": {"name": "m"}, "detections": []}',
        ):
            with self.subTest(text=text[:70]):
                with self.assertRaises(PydanticValidationError):
                    DetectionResponse.model_validate_json(text)

    def test_validation_error_text_does_not_repeat_the_provider_payload(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            DetectionResponse(
                **response_data(
                    {"labels": [{"label": SECRET_LABEL, "confidence": 9}, {"label": SECRET_LABEL}], "confidence": "SECRET-SCORE"},
                    provider="SECRET-PROVIDER",
                    model={"name": "SECRET-MODEL", "version": 5},
                )
            )
        for text in (str(ctx.exception), repr(ctx.exception)):
            for secret in (SECRET_LABEL, "SECRET-SCORE", "SECRET-PROVIDER", "SECRET-MODEL"):
                self.assertNotIn(secret, text)
        for item in ctx.exception.errors(include_input=False):
            self.assertNotIn("input", item)

    def test_the_json_schema_describes_every_field(self) -> None:
        for model in (DetectionResponse, ProviderDetection, ProviderLabel, ProviderBox):
            with self.subTest(model=model.__name__):
                schema = model.model_json_schema()
                self.assertIs(schema["additionalProperties"], False)
                for name, field in schema["properties"].items():
                    self.assertTrue(field.get("description") or "$ref" in field or "allOf" in field, name)

    def test_the_two_scores_are_described_as_different_things(self) -> None:
        detection_text = ProviderDetection.model_fields["confidence"].description or ""
        label_text = ProviderLabel.model_fields["confidence"].description or ""
        self.assertIn("Detection confidence", detection_text)
        self.assertIn("Identity confidence", label_text)


class TaskRelativeValidationTests(unittest.TestCase):
    def invalid(self, response: Any, task: Any) -> ProviderCallError:
        with self.assertRaises(ProviderCallError) as ctx:
            validate_detection_response(response, task)
        self.assertIs(ctx.exception.code, ProviderErrorCode.INVALID_PROVIDER_RESPONSE)
        return ctx.exception

    def test_a_response_inside_the_vocabulary_is_accepted(self) -> None:
        response = make_response(detection("bracket", "hinge"), detection("washer"))
        task = make_task(label_vocabulary=("bracket", "hinge", "washer", "screw"))
        self.assertEqual(validate_detection_response(response, task), response)

    def test_a_label_outside_the_vocabulary_is_rejected(self) -> None:
        task = make_task(label_vocabulary=("bracket", "hinge"))
        self.invalid(make_response(detection("bracket", "gear")), task)
        self.invalid(make_response(detection("bracket"), detection("hinge", "gear")), task)

    def test_every_label_of_every_detection_is_checked(self) -> None:
        task = make_task(label_vocabulary=("a", "b", "c"))
        self.invalid(make_response(detection("a"), detection("b"), detection("c", "z")), task)
        self.invalid(make_response(detection("z", "a")), task)

    def test_vocabulary_matching_is_exact(self) -> None:
        task = make_task(label_vocabulary=("Bracket", "caf\u00e9"))
        for label in ("bracket", "BRACKET", "Bracket ", "cafe\u0301"):
            with self.subTest(label=label):
                if label == "Bracket ":
                    validate_detection_response(make_response(detection(label)), task)  # whitespace is stripped on input
                else:
                    self.invalid(make_response(detection(label)), task)

    def test_an_open_vocabulary_accepts_any_label(self) -> None:
        task = make_task(label_vocabulary=None)
        response = make_response(detection("anything at all"), detection("something else", "and more"))
        self.assertEqual(validate_detection_response(response, task), response)

    def test_more_detections_than_the_maximum_are_rejected(self) -> None:
        task = make_task(max_detections=2)
        self.invalid(make_response(detection("a"), detection("b"), detection("c")), task)

    def test_exactly_the_maximum_is_accepted(self) -> None:
        for count in (1, 2, 5):
            with self.subTest(count=count):
                task = make_task(max_detections=count)
                response = make_response(*[detection(f"l{index}") for index in range(count)])
                self.assertEqual(len(validate_detection_response(response, task).detections), count)

    def test_fewer_than_the_maximum_and_none_are_accepted(self) -> None:
        task = make_task(max_detections=3)
        validate_detection_response(make_response(detection("a")), task)
        self.assertEqual(validate_detection_response(make_response(), task).detections, ())

    def test_zero_detections_pass_even_with_a_vocabulary(self) -> None:
        self.assertEqual(validate_detection_response(make_response(), make_task(label_vocabulary=("a",))).detections, ())

    def test_the_limit_and_the_vocabulary_are_both_enforced(self) -> None:
        task = make_task(label_vocabulary=("a",), max_detections=1)
        validate_detection_response(make_response(detection("a")), task)
        self.invalid(make_response(detection("a"), detection("a")), task)
        self.invalid(make_response(detection("b")), task)

    def test_nothing_is_partly_accepted(self) -> None:
        # One bad detection among good ones fails the call; no response is returned.
        task = make_task(label_vocabulary=("a", "b"))
        response = make_response(detection("a"), detection("b"), detection("zzz"))
        with self.assertRaises(ProviderCallError):
            validate_detection_response(response, task)
        self.assertEqual(len(response.detections), 3)

    def test_a_response_that_fails_its_own_rules_is_rejected_as_a_whole(self) -> None:
        # The response is validated when it is built, so no instance holds a bad detection.
        with self.assertRaises(PydanticValidationError):
            make_response(detection("a"), {"labels": []}, detection("b"))
        with self.assertRaises(PydanticValidationError):
            make_response(detection("a"), detection("b", confidence=1.5))

    def test_an_instance_changed_without_validation_is_rejected(self) -> None:
        response = make_response(detection("a"))
        broken = response.model_copy(update={"provider": ""})
        self.invalid(broken, make_task())
        broken_detection = response.detections[0].model_copy(update={"labels": ()})
        self.invalid(response.model_copy(update={"detections": (broken_detection,)}), make_task())

    def test_a_value_that_is_not_a_response_is_rejected(self) -> None:
        for value in (None, {}, {"provider": "p"}, "text", 5, [], make_response().model_dump(), object()):
            with self.subTest(value=type(value).__name__):
                self.invalid(value, make_task())

    def test_the_task_must_be_an_analysis_task(self) -> None:
        for value in (None, {"instructions": "x", "max_detections": 1}, "task", 5):
            with self.subTest(value=repr(value)):
                with self.assertRaises(TypeError):
                    validate_detection_response(make_response(), value)  # type: ignore[arg-type]

    def test_the_accepted_response_is_returned_unchanged(self) -> None:
        response = make_response(detection("a", confidence=0.0, box=BOX), detection("b", "c"), version=None)
        task = make_task(label_vocabulary=("a", "b", "c"))
        checked = validate_detection_response(response, task)
        self.assertEqual(checked, response)
        self.assertEqual(checked.model_dump_json(), response.model_dump_json())
        self.assertEqual(checked.model.version, None)

    def test_values_are_never_rounded_or_clamped(self) -> None:
        response = make_response(detection("a", confidence=0.123456789012345, box={"x_min": 1e-12, "y_min": 0.0, "x_max": 1.0, "y_max": 0.999999999999}))
        checked = validate_detection_response(response, make_task())
        self.assertEqual(checked.detections[0].confidence, 0.123456789012345)
        self.assertEqual(checked.detections[0].box.x_min, 1e-12)  # type: ignore[union-attr]
        self.assertEqual(checked.detections[0].box.y_max, 0.999999999999)  # type: ignore[union-attr]

    def test_the_error_exposes_nothing_from_the_response(self) -> None:
        task = make_task(label_vocabulary=("bracket",))
        error = self.invalid(make_response(detection(SECRET_LABEL), provider="SECRET-PROVIDER"), task)
        self.assertEqual(str(error), "The provider returned a response that is not valid.")
        self.assertEqual(error.args, ("The provider returned a response that is not valid.",))
        self.assertNotIn(SECRET_LABEL, repr(error))
        self.assertNotIn("SECRET-PROVIDER", repr(error))

    def test_a_validation_failure_has_no_cause_and_no_context(self) -> None:
        # model_copy skips validation, so the response is rejected by the
        # revalidation inside validate_detection_response.
        broken = make_response(detection("a", SECRET_LABEL)).model_copy(update={"provider": ""})
        with self.assertRaises(ProviderCallError) as ctx:
            validate_detection_response(broken, make_task())
        self.assertIsNone(ctx.exception.__cause__)
        self.assertIsNone(ctx.exception.__context__)
        self.assertNotIn("pydantic", repr(ctx.exception).lower())

    def test_validation_does_not_change_the_task_or_the_input(self) -> None:
        task = make_task(label_vocabulary=("a", "b"), max_detections=3)
        response = make_response(detection("a"))
        before = (task.model_dump_json(), response.model_dump_json())
        validate_detection_response(response, task)
        self.assertEqual((task.model_dump_json(), response.model_dump_json()), before)

    def test_the_checks_are_reusable_with_any_task(self) -> None:
        response = make_response(detection("a"), detection("b"))
        validate_detection_response(response, make_task(max_detections=2))
        self.invalid(response, make_task(max_detections=1))
        validate_detection_response(response, make_task(label_vocabulary=("a", "b")))
        self.invalid(response, make_task(label_vocabulary=("a",)))


if __name__ == "__main__":
    unittest.main()
