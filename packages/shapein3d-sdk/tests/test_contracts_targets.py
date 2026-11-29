import ast
import inspect
import json
import math
import subprocess
import sys
import unittest
from typing import Any
from uuid import UUID

from pydantic import ValidationError as PydanticValidationError

from shapein3d.contracts import MediaRef, ProducerInfo
from shapein3d.contracts._base import _CONFIDENCE_DESCRIPTION
from shapein3d.contracts.targets import BoundingBox, Detection, Target

TARGET_ID = UUID("5b1d2c3e-4f5a-4b6c-8d7e-9f0a1b2c3d4e")
PARENT_ID = UUID("6c2e3d4f-5a6b-4c7d-9e8f-0a1b2c3d4e5f")
DETECTION_ID = UUID("7d3f4e5a-6b7c-4d8e-8f9a-1b2c3d4e5f6a")
MEDIA_ID = UUID("0f8fad5b-d9cb-469f-a165-70867728950e")
VIDEO_ID = UUID("1a9fbe6c-eadc-4a7f-b276-81978839a61f")

BOX = {"x_min": 412.0, "y_min": 180.5, "x_max": 1630.0, "y_max": 1204.25}
COORDINATES = ("x_min", "y_min", "x_max", "y_max")


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


def box_input(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = dict(BOX)
    data.update(overrides)
    return data


def target_input(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {"label": "shelf bracket"}
    data.update(overrides)
    return data


def detection_input(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {"target_id": TARGET_ID, "media": {"input_id": str(MEDIA_ID)}}
    data.update(overrides)
    return data


def coordinates(box: BoundingBox) -> tuple[float, float, float, float]:
    return (box.x_min, box.y_min, box.x_max, box.y_max)


class BoundingBoxTests(unittest.TestCase):
    def assert_box_rejected(self, data: dict[str, Any], expected_type: str) -> PydanticValidationError:
        with self.assertRaises(PydanticValidationError) as ctx:
            BoundingBox(**data)
        self.assertEqual(error_types(ctx.exception), {expected_type})
        return ctx.exception

    def test_valid_box(self) -> None:
        box = BoundingBox(**BOX)
        self.assertEqual(coordinates(box), (412.0, 180.5, 1630.0, 1204.25))

    def test_integers_become_floats(self) -> None:
        box = BoundingBox(x_min=0, y_min=0, x_max=640, y_max=480)
        self.assertEqual(coordinates(box), (0.0, 0.0, 640.0, 480.0))
        for value in coordinates(box):
            self.assertIs(type(value), float)

    def test_single_pixel_box(self) -> None:
        # Pixel (i, j) covers [i, i + 1] x [j, j + 1] in SDK image coordinates.
        box = BoundingBox(x_min=12, y_min=7, x_max=13, y_max=8)
        self.assertEqual((box.x_max - box.x_min, box.y_max - box.y_min), (1.0, 1.0))

    def test_tiny_positive_sizes_are_accepted(self) -> None:
        for x_max, y_max in ((math.ulp(0.0), math.ulp(0.0)), (1e-9, 1e-300), (0.5, 0.25)):
            with self.subTest(x_max=x_max, y_max=y_max):
                box = BoundingBox(x_min=0.0, y_min=0.0, x_max=x_max, y_max=y_max)
                self.assertEqual(coordinates(box), (0.0, 0.0, x_max, y_max))

    def test_negative_and_out_of_image_coordinates_are_accepted(self) -> None:
        for values in (
            (-50.5, -20.0, 100.0, 80.0),  # extends past the top-left corner
            (-100.0, -90.0, -10.0, -5.0),  # entirely above and left of the image
            (3000.0, 2000.0, 5000.0, 4000.0),  # beyond a 3024 x 2016 image
            (-1e6, -1e6, 1e6, 1e6),
            (-1e308, -1e308, 1e308, 1e308),
        ):
            with self.subTest(values=values):
                box = BoundingBox(**dict(zip(COORDINATES, values)))
                self.assertEqual(coordinates(box), values)

    def test_reversed_boxes_are_rejected(self) -> None:
        for values, axis in (
            ((100.0, 10.0, 50.0, 80.0), "x_min"),
            ((10.0, 100.0, 50.0, 80.0), "y_min"),
            ((100.0, 100.0, 50.0, 80.0), "x_min"),
            ((-5.0, 0.0, -10.0, 10.0), "x_min"),
        ):
            with self.subTest(values=values):
                error = self.assert_box_rejected(dict(zip(COORDINATES, values)), "value_error")
                self.assertIn(f"{axis} (", error.errors()[0]["msg"])

    def test_zero_width_and_zero_height_boxes_are_rejected(self) -> None:
        for name, values in {
            "zero width": (50.0, 10.0, 50.0, 80.0),
            "zero height": (10.0, 50.0, 80.0, 50.0),
            "single point": (50.0, 50.0, 50.0, 50.0),
            "signed zeros": (-0.0, 0.0, 0.0, 1.0),
        }.items():
            with self.subTest(case=name):
                self.assert_box_rejected(dict(zip(COORDINATES, values)), "value_error")

    def test_booleans_and_strings_are_rejected(self) -> None:
        for field in COORDINATES:
            for value in (True, False, "100.0", None):
                with self.subTest(field=field, value=value):
                    self.assert_box_rejected(box_input(**{field: value}), "float_type")

    def test_non_finite_values_are_rejected(self) -> None:
        for field in COORDINATES:
            for value in (math.nan, math.inf, -math.inf):
                with self.subTest(field=field, value=value):
                    self.assert_box_rejected(box_input(**{field: value}), "finite_number")

    def test_non_finite_json_values_are_rejected(self) -> None:
        for literal in ("NaN", "Infinity", "-Infinity", "1e999", '"inf"'):
            text = json.dumps(BOX).replace("1630.0", literal)
            with self.subTest(literal=literal):
                with self.assertRaises(PydanticValidationError):
                    BoundingBox.model_validate_json(text)

    def test_required_fields(self) -> None:
        for field in COORDINATES:
            data = box_input()
            del data[field]
            with self.subTest(field=field):
                self.assert_box_rejected(data, "missing")

    def test_unknown_fields_are_rejected(self) -> None:
        for field, value in (
            ("width", 100.0),
            ("height", 100.0),
            ("x", 10.0),
            ("rotation", 0.0),
            ("label", "bracket"),
            ("confidence", 0.9),
            ("image_size", {"width_px": 640, "height_px": 480}),
        ):
            with self.subTest(field=field):
                self.assert_box_rejected(box_input(**{field: value}), "extra_forbidden")


class TargetTests(unittest.TestCase):
    def test_minimal_target(self) -> None:
        target = Target(label="shelf bracket")
        self.assertEqual(target.label, "shelf bracket")
        self.assertIsInstance(target.id, UUID)
        self.assertIsNone(target.description)
        self.assertIsNone(target.parent_id)

    def test_identifier_is_generated_or_kept(self) -> None:
        first = Target(**target_input())
        second = Target(**target_input())
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(Target(**target_input(id=TARGET_ID)).id, TARGET_ID)
        self.assertEqual(Target(**target_input(id=str(TARGET_ID))).id, TARGET_ID)

    def test_component_with_parent(self) -> None:
        bracket = Target(id=PARENT_ID, label="shelf bracket")
        hole = Target(
            label="mounting hole",
            description="Countersunk hole nearest the wall plate.",
            parent_id=bracket.id,
        )
        self.assertEqual(hole.parent_id, PARENT_ID)
        self.assertEqual(Target(**target_input(parent_id=str(PARENT_ID))).parent_id, PARENT_ID)
        self.assertEqual(hole.description, "Countersunk hole nearest the wall plate.")

    def test_parent_links_are_not_checked_here(self) -> None:
        # Parent existence and cycles, including a target that is its own
        # parent, are checked by the contract that holds the targets.
        self.assertEqual(Target(**target_input(id=TARGET_ID, parent_id=TARGET_ID)).parent_id, TARGET_ID)
        self.assertEqual(Target(**target_input(parent_id=PARENT_ID)).parent_id, PARENT_ID)

    def test_label_is_required(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            Target()  # type: ignore[call-arg]
        self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_text_follows_non_empty_string_rules(self) -> None:
        target = Target(label="  shelf bracket \n", description="\t steel, 3 mm ")
        self.assertEqual(target.label, "shelf bracket")
        self.assertEqual(target.description, "steel, 3 mm")
        self.assertEqual(Target(label="Halterung für Regal").label, "Halterung für Regal")
        self.assertEqual(Target(label="棚受け").label, "棚受け")

    def test_blank_text_is_rejected(self) -> None:
        for field in ("label", "description"):
            for value in ("", "   ", "\t\n"):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(PydanticValidationError) as ctx:
                        Target(**target_input(**{field: value}))
                    self.assertEqual(error_types(ctx.exception), {"string_too_short"})

    def test_non_string_text_is_rejected(self) -> None:
        for field in ("label", "description"):
            for value in (b"shelf bracket", 42):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(PydanticValidationError) as ctx:
                        Target(**target_input(**{field: value}))
                    self.assertEqual(error_types(ctx.exception), {"string_type"})

    def test_invalid_uuids_are_rejected(self) -> None:
        for overrides in ({"id": "123"}, {"parent_id": "not-a-uuid"}, {"parent_id": 7}):
            with self.subTest(overrides=overrides):
                with self.assertRaises(PydanticValidationError):
                    Target(**target_input(**overrides))

    def test_unknown_fields_are_rejected(self) -> None:
        for field, value in (
            ("name", "bracket"),
            ("kind", "component"),
            ("children", []),
            ("parent", {"label": "bracket"}),
            ("dimensions", {"width": 10}),
            ("box", dict(BOX)),
            ("confidence", 0.9),
        ):
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    Target(**target_input(**{field: value}))
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})


class DetectionTests(unittest.TestCase):
    def test_minimal_detection(self) -> None:
        detection = Detection(**detection_input())
        self.assertIsInstance(detection.id, UUID)
        self.assertEqual(detection.target_id, TARGET_ID)
        self.assertEqual(detection.media, MediaRef(input_id=MEDIA_ID))
        self.assertIsNone(detection.box)
        self.assertIsNone(detection.confidence)
        self.assertIsNone(detection.producer)

    def test_full_detection(self) -> None:
        detection = Detection(
            **detection_input(
                id=DETECTION_ID,
                box=dict(BOX),
                confidence=0.91,
                producer={"name": "example-detector", "version": "1.2.0"},
            )
        )
        self.assertEqual(detection.id, DETECTION_ID)
        self.assertEqual(detection.box, BoundingBox(**BOX))
        self.assertEqual(detection.confidence, 0.91)
        self.assertEqual(detection.producer, ProducerInfo(name="example-detector", version="1.2.0"))

    def test_identifiers_are_generated_and_distinct(self) -> None:
        first = Detection(**detection_input())
        second = Detection(**detection_input())
        self.assertNotEqual(first.id, second.id)

    def test_required_fields(self) -> None:
        for field in ("target_id", "media"):
            data = detection_input()
            del data[field]
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    Detection(**data)
                self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_media_ref_integration(self) -> None:
        still = Detection(**detection_input(media=MediaRef(input_id=MEDIA_ID)))
        self.assertIsNone(still.media.frame_index)
        frame = Detection(**detection_input(media={"input_id": str(VIDEO_ID), "frame_index": 240}))
        self.assertEqual(frame.media, MediaRef(input_id=VIDEO_ID, frame_index=240))
        first_frame = Detection(**detection_input(media={"input_id": str(VIDEO_ID), "frame_index": 0}))
        self.assertEqual(first_frame.media.frame_index, 0)

    def test_invalid_media_refs_are_rejected(self) -> None:
        for media, location in (
            ({"input_id": "not-a-uuid"}, ("media", "input_id")),
            ({"input_id": str(MEDIA_ID), "frame_index": -1}, ("media", "frame_index")),
            ({"input_id": str(MEDIA_ID), "frame_index": True}, ("media", "frame_index")),
            ({"input_id": str(MEDIA_ID), "frame_index": 1.5}, ("media", "frame_index")),
            ({"input_id": str(MEDIA_ID), "frame_index": "3"}, ("media", "frame_index")),
            ({"frame_index": 3}, ("media", "input_id")),
            ({"input_id": str(MEDIA_ID), "kind": "image"}, ("media", "kind")),
            (str(MEDIA_ID), ("media",)),
        ):
            with self.subTest(media=media):
                with self.assertRaises(PydanticValidationError) as ctx:
                    Detection(**detection_input(media=media))
                self.assertEqual(ctx.exception.errors()[0]["loc"][: len(location)], location)

    def test_box_integration(self) -> None:
        self.assertEqual(Detection(**detection_input(box=BoundingBox(**BOX))).box, BoundingBox(**BOX))
        outside = {"x_min": -40.0, "y_min": 1900.0, "x_max": 3100.0, "y_max": 2200.0}
        self.assertEqual(Detection(**detection_input(box=outside)).box, BoundingBox(**outside))

    def test_invalid_boxes_are_rejected(self) -> None:
        for box, expected in (
            (box_input(x_max=100.0), "value_error"),  # x_max < x_min
            (box_input(y_max=180.5), "value_error"),  # zero height
            (box_input(x_min=math.nan), "finite_number"),
            (box_input(y_min=True), "float_type"),
            (box_input(width=10.0), "extra_forbidden"),
            ([412.0, 180.5, 1630.0, 1204.25], "model_type"),
        ):
            with self.subTest(box=box):
                with self.assertRaises(PydanticValidationError) as ctx:
                    Detection(**detection_input(box=box))
                self.assertEqual(error_types(ctx.exception), {expected})
                self.assertEqual(ctx.exception.errors()[0]["loc"][0], "box")

    def test_confidence(self) -> None:
        for value in (0, 1, 0.0, 0.5, 1.0):
            with self.subTest(value=value):
                confidence = Detection(**detection_input(confidence=value)).confidence
                self.assertEqual(confidence, float(value))
        for value in (-0.01, 1.01, True, "0.9", math.nan, math.inf):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    Detection(**detection_input(confidence=value))

    def test_producer(self) -> None:
        self.assertEqual(
            Detection(**detection_input(producer=ProducerInfo(name="detector"))).producer,
            ProducerInfo(name="detector"),
        )
        for producer in ({"name": "  "}, {"version": "1.0"}, {"name": "detector", "model": "x"}):
            with self.subTest(producer=producer):
                with self.assertRaises(PydanticValidationError):
                    Detection(**detection_input(producer=producer))

    def test_several_detections_of_one_target(self) -> None:
        detections = [
            Detection(**detection_input(media={"input_id": str(MEDIA_ID)}, box=dict(BOX))),
            Detection(**detection_input(media={"input_id": str(VIDEO_ID), "frame_index": 0})),
            Detection(**detection_input(media={"input_id": str(VIDEO_ID), "frame_index": 30}, box=dict(BOX))),
            # Two appearances in the same frame, for example on both sides of an occluder.
            Detection(
                **detection_input(
                    media={"input_id": str(VIDEO_ID), "frame_index": 30},
                    box=box_input(x_min=1700.0, x_max=1900.0),
                )
            ),
        ]
        self.assertEqual({detection.target_id for detection in detections}, {TARGET_ID})
        self.assertEqual(len({detection.id for detection in detections}), len(detections))

    def test_target_and_media_data_are_not_repeated(self) -> None:
        for field, value in (
            ("target", {"label": "shelf bracket"}),
            ("label", "shelf bracket"),
            ("target_label", "shelf bracket"),
            ("parent_id", str(PARENT_ID)),
            ("input_id", str(MEDIA_ID)),
            ("frame_index", 3),
            ("image_size", {"width_px": 3024, "height_px": 2016}),
            ("media_type", "image/jpeg"),
            ("source", {"kind": "upload"}),
        ):
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    Detection(**detection_input(**{field: value}))
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_invalid_uuids_are_rejected(self) -> None:
        for overrides in ({"id": "123"}, {"target_id": "not-a-uuid"}, {"target_id": None}):
            with self.subTest(overrides=overrides):
                with self.assertRaises(PydanticValidationError):
                    Detection(**detection_input(**overrides))


class SerializationTests(unittest.TestCase):
    def test_serialized_forms(self) -> None:
        detection = Detection(
            **detection_input(
                id=DETECTION_ID,
                media={"input_id": str(VIDEO_ID), "frame_index": 12},
                box=dict(BOX),
                confidence=0.75,
                producer={"name": "tracker"},
            )
        )
        self.assertEqual(
            json.loads(detection.model_dump_json()),
            {
                "id": str(DETECTION_ID),
                "target_id": str(TARGET_ID),
                "media": {"input_id": str(VIDEO_ID), "frame_index": 12},
                "box": BOX,
                "confidence": 0.75,
                "producer": {"name": "tracker", "version": None},
            },
        )
        target = Target(id=TARGET_ID, label="mounting hole", parent_id=PARENT_ID)
        self.assertEqual(
            json.loads(target.model_dump_json()),
            {
                "id": str(TARGET_ID),
                "label": "mounting hole",
                "description": None,
                "parent_id": str(PARENT_ID),
            },
        )

    def test_json_round_trips(self) -> None:
        cases = (
            BoundingBox(**BOX),
            BoundingBox(x_min=-1e308, y_min=-0.5, x_max=math.ulp(0.0), y_max=1e308),
            Target(label="shelf bracket"),
            Target(id=TARGET_ID, label="hole", description="Ø 6 mm", parent_id=PARENT_ID),
            Detection(**detection_input()),
            Detection(
                **detection_input(
                    media={"input_id": str(VIDEO_ID), "frame_index": 7},
                    box=dict(BOX),
                    confidence=1,
                    producer={"name": "detector", "version": "2"},
                )
            ),
        )
        for original in cases:
            with self.subTest(model=type(original).__name__):
                restored = type(original).model_validate_json(original.model_dump_json())
                self.assertEqual(restored, original)
                self.assertEqual(type(original).model_validate(original.model_dump()), original)

    def test_exclude_defaults_round_trip(self) -> None:
        for original in (Target(label="bracket"), Detection(**detection_input())):
            with self.subTest(model=type(original).__name__):
                dumped = original.model_dump(mode="json", exclude_defaults=True)
                self.assertIn("id", dumped)
                self.assertEqual(type(original).model_validate(dumped), original)

    def test_closed_schemas_with_descriptions(self) -> None:
        for model, required in (
            (BoundingBox, set(COORDINATES)),
            (Target, {"label"}),
            (Detection, {"target_id", "media"}),
        ):
            schema = model.model_json_schema()
            with self.subTest(model=model.__name__):
                self.assertIs(schema["additionalProperties"], False)
                self.assertEqual(set(schema["required"]), required)
                for field_name, field in schema["properties"].items():
                    self.assertTrue(field.get("description"), field_name)

    def test_box_schema_uses_numbers(self) -> None:
        properties = BoundingBox.model_json_schema()["properties"]
        for field in COORDINATES:
            with self.subTest(field=field):
                self.assertEqual(properties[field]["type"], "number")

    def test_confidence_description_is_at_field_level(self) -> None:
        field = Detection.model_json_schema()["properties"]["confidence"]
        self.assertEqual(field["description"], _CONFIDENCE_DESCRIPTION)


class ImmutabilityTests(unittest.TestCase):
    def test_fields_cannot_be_reassigned(self) -> None:
        detection = Detection(**detection_input(box=dict(BOX), producer={"name": "detector"}))
        target = Target(**target_input())
        for model, field, value in (
            (detection, "target_id", PARENT_ID),
            (detection, "box", None),
            (detection, "confidence", 0.5),
            (detection.box, "x_min", 0.0),
            (detection.media, "frame_index", 1),
            (detection.producer, "name", "other"),
            (target, "label", "other"),
            (target, "parent_id", PARENT_ID),
        ):
            with self.subTest(model=type(model).__name__, field=field):
                with self.assertRaises(PydanticValidationError):
                    setattr(model, field, value)

    def test_models_are_hashable(self) -> None:
        for model, data in (
            (BoundingBox, BOX),
            (Target, target_input(id=TARGET_ID, parent_id=PARENT_ID)),
            (Detection, detection_input(id=DETECTION_ID, box=dict(BOX), producer={"name": "d"})),
        ):
            with self.subTest(model=model.__name__):
                self.assertEqual(hash(model(**data)), hash(model(**data)))

    def test_model_copy_itself_does_not_validate(self) -> None:
        box = BoundingBox(**BOX).model_copy(update={"x_max": 0.0})
        self.assertEqual(box.x_max, 0.0)

    def test_invalid_nested_copies_are_rejected(self) -> None:
        box = BoundingBox(**BOX)
        media = MediaRef(input_id=MEDIA_ID)
        producer = ProducerInfo(name="detector")
        cases = {
            "reversed box": dict(box=box.model_copy(update={"x_max": 0.0})),
            "zero-height box": dict(box=box.model_copy(update={"y_max": box.y_min})),
            "non-finite box": dict(box=box.model_copy(update={"y_min": math.nan})),
            "boolean box coordinate": dict(box=box.model_copy(update={"x_min": True})),
            "negative frame index": dict(media=media.model_copy(update={"frame_index": -1})),
            "blank producer name": dict(producer=producer.model_copy(update={"name": " "})),
        }
        for name, overrides in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(PydanticValidationError):
                    Detection(**detection_input(**overrides))

    def test_invalid_copies_are_rejected_when_validated_again(self) -> None:
        target = Target(**target_input())
        detection = Detection(**detection_input())
        for model, copy in (
            (Target, target.model_copy(update={"label": ""})),
            (Target, target.model_copy(update={"parent_id": "not-a-uuid"})),
            (Detection, detection.model_copy(update={"confidence": 1.5})),
            (Detection, detection.model_copy(update={"target_id": None})),
        ):
            with self.subTest(model=model.__name__):
                with self.assertRaises(PydanticValidationError):
                    model.model_validate(copy)


class ModuleBoundaryTests(unittest.TestCase):
    def test_targets_module_imports_only_foundation_modules(self) -> None:
        # Importing any contracts submodule runs the package __init__, which
        # loads every contract, so the module's own imports are checked
        # statically instead.
        import shapein3d.contracts.targets as targets

        tree = ast.parse(inspect.getsource(targets))
        imported = {
            node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module
        } | {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        self.assertEqual(
            imported,
            {"typing", "uuid", "pydantic", "shapein3d.contracts._base", "shapein3d.contracts.common"},
        )

    def test_targets_module_loads_no_heavy_libraries(self) -> None:
        script = (
            "import sys\n"
            "import shapein3d.contracts.targets\n"
            "banned = {'numpy', 'cv2', 'fastapi', 'starlette'}\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in banned)\n"
            "assert not loaded, loaded\n"
        )
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
