import json
import math
import subprocess
import sys
import unittest
from typing import Any
from uuid import UUID

from pydantic import ValidationError as PydanticValidationError

import shapein3d.contracts as contracts
from shapein3d.contracts import (
    A4_PAPER,
    ImageSize,
    MarkerReference,
    MediaRef,
    Point2D,
    ProducerInfo,
    ReferenceObservation,
)
from shapein3d.contracts._base import _CONFIDENCE_DESCRIPTION

MEDIA_ID = UUID("0f8fad5b-d9cb-469f-a165-70867728950e")
OBSERVATION_ID = UUID("3c5e7a9b-1d3f-4b5c-8e7a-9b1d3f5c7e9a")
IMAGE_SIZE = {"width_px": 3024, "height_px": 2016}

MARKER = MarkerReference(
    kind="fiducial_marker",
    unit="mm",
    size_status="user_provided",
    dictionary="aruco_4x4_50",
    marker_id=7,
    side_length=50.0,
)

# A4 sheet seen at an angle: corner 0 (0, 0) bottom-left, corner 1 (L, 0)
# bottom-right, corner 2 (L, S) top-right, corner 3 (0, S) top-left.
RECTANGLE_CORNERS = ((412.5, 1810.25), (2650.0, 1702.75), (2380.5, 410.0), (630.0, 470.5))

# Marker seen front-on: bottom-left, bottom-right, top-right, top-left.
MARKER_CORNERS = ((100.0, 300.0), (300.0, 300.0), (300.0, 100.0), (100.0, 100.0))


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


def points(raw: tuple[tuple[float, float], ...]) -> list[dict[str, float]]:
    return [{"x": x, "y": y} for x, y in raw]


def observation_input(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "reference_id": A4_PAPER.id,
        "media": {"input_id": str(MEDIA_ID)},
        "image_size": dict(IMAGE_SIZE),
        "image_corners": points(RECTANGLE_CORNERS),
    }
    data.update(overrides)
    return data


def corner_tuples(observation: ReferenceObservation) -> tuple[tuple[float, float], ...]:
    return tuple((corner.x, corner.y) for corner in observation.image_corners)


class ValidObservationTests(unittest.TestCase):
    def test_rectangle_observation(self) -> None:
        observation = ReferenceObservation(**observation_input())
        self.assertEqual(observation.reference_id, A4_PAPER.id)
        self.assertEqual(observation.media, MediaRef(input_id=MEDIA_ID))
        self.assertEqual(observation.image_size, ImageSize(width_px=3024, height_px=2016))
        self.assertEqual(corner_tuples(observation), RECTANGLE_CORNERS)

    def test_marker_observation(self) -> None:
        observation = ReferenceObservation(
            **observation_input(reference_id=MARKER.id, image_corners=points(MARKER_CORNERS))
        )
        self.assertEqual(observation.reference_id, MARKER.id)
        self.assertEqual(corner_tuples(observation), MARKER_CORNERS)

    def test_model_instances_are_accepted(self) -> None:
        corners = tuple(Point2D(x=x, y=y) for x, y in RECTANGLE_CORNERS)
        size = ImageSize(width_px=640, height_px=480)
        observation = ReferenceObservation(
            **observation_input(image_corners=corners, image_size=size)
        )
        self.assertEqual(observation.image_corners, corners)
        self.assertEqual(observation.image_size, size)

    def test_identifier_is_generated_or_kept(self) -> None:
        first = ReferenceObservation(**observation_input())
        second = ReferenceObservation(**observation_input())
        self.assertIsInstance(first.id, UUID)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(ReferenceObservation(**observation_input(id=OBSERVATION_ID)).id, OBSERVATION_ID)

    def test_optional_fields_default_to_none(self) -> None:
        observation = ReferenceObservation(**observation_input())
        self.assertIsNone(observation.corner_uncertainty_px)
        self.assertIsNone(observation.confidence)
        self.assertIsNone(observation.producer)

    def test_confidence_and_producer(self) -> None:
        observation = ReferenceObservation(
            **observation_input(
                confidence=0.97,
                producer={"name": "aruco-adapter", "version": "0.1.0"},
            )
        )
        self.assertEqual(observation.confidence, 0.97)
        self.assertEqual(observation.producer, ProducerInfo(name="aruco-adapter", version="0.1.0"))

    def test_confidence_boundaries(self) -> None:
        for confidence in (0.0, 1.0, 0, 1):
            with self.subTest(confidence=confidence):
                self.assertEqual(
                    ReferenceObservation(**observation_input(confidence=confidence)).confidence,
                    float(confidence),
                )

    def test_video_frame(self) -> None:
        observation = ReferenceObservation(
            **observation_input(media={"input_id": str(MEDIA_ID), "frame_index": 120})
        )
        self.assertEqual(observation.media.frame_index, 120)

    def test_json_round_trip(self) -> None:
        original = ReferenceObservation(
            **observation_input(
                id=OBSERVATION_ID,
                media={"input_id": str(MEDIA_ID), "frame_index": 3},
                corner_uncertainty_px=1.5,
                confidence=0.5,
                producer={"name": "corner-detector"},
            )
        )
        restored = ReferenceObservation.model_validate_json(original.model_dump_json())
        self.assertEqual(restored, original)
        self.assertEqual(corner_tuples(restored), RECTANGLE_CORNERS)

    def test_observations_are_hashable(self) -> None:
        data = observation_input(id=OBSERVATION_ID)
        self.assertEqual(hash(ReferenceObservation(**data)), hash(ReferenceObservation(**data)))


class ImageSizeTests(unittest.TestCase):
    def test_image_size_is_required(self) -> None:
        data = observation_input()
        del data["image_size"]
        with self.assertRaises(PydanticValidationError) as ctx:
            ReferenceObservation(**data)
        self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_invalid_image_size_is_rejected(self) -> None:
        cases = (
            {"width_px": 0, "height_px": 480},
            {"width_px": 640, "height_px": -1},
            {"width_px": 640.0, "height_px": 480},
            {"width_px": True, "height_px": 480},
            {"width_px": 640},
            {"width_px": 640, "height_px": 480, "depth_px": 3},
        )
        for size in cases:
            with self.subTest(size=size):
                with self.assertRaises(PydanticValidationError):
                    ReferenceObservation(**observation_input(image_size=size))

    def test_image_size_json_round_trip(self) -> None:
        observation = ReferenceObservation(**observation_input(id=OBSERVATION_ID))
        data = json.loads(observation.model_dump_json())
        self.assertEqual(data["image_size"], IMAGE_SIZE)
        restored = ReferenceObservation.model_validate_json(observation.model_dump_json())
        self.assertEqual(restored.image_size, ImageSize(**IMAGE_SIZE))

    def test_corners_outside_the_image_size_are_accepted(self) -> None:
        corners = ((-120.5, 2100.0), (3200.0, 2080.0), (3100.0, -60.0), (-40.0, -15.0))
        observation = ReferenceObservation(
            **observation_input(image_corners=points(corners), image_size=IMAGE_SIZE)
        )
        self.assertEqual(corner_tuples(observation), corners)


class CornerUncertaintyTests(unittest.TestCase):
    def test_valid_values(self) -> None:
        for value in (None, 0.0, 0, 0.25, 2.0, 15.0):
            with self.subTest(value=value):
                observation = ReferenceObservation(**observation_input(corner_uncertainty_px=value))
                self.assertEqual(observation.corner_uncertainty_px, value)

    def test_integer_becomes_float(self) -> None:
        observation = ReferenceObservation(**observation_input(corner_uncertainty_px=2))
        self.assertIsInstance(observation.corner_uncertainty_px, float)

    def test_negative_value_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            ReferenceObservation(**observation_input(corner_uncertainty_px=-0.01))
        self.assertEqual(error_types(ctx.exception), {"greater_than_equal"})

    def test_non_finite_values_are_rejected(self) -> None:
        for value in (math.nan, math.inf, -math.inf):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    ReferenceObservation(**observation_input(corner_uncertainty_px=value))

    def test_boolean_and_string_values_are_rejected(self) -> None:
        for value in (True, "1.5"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ReferenceObservation(**observation_input(corner_uncertainty_px=value))
                self.assertEqual(error_types(ctx.exception), {"float_type"})

    def test_none_stays_none_through_json(self) -> None:
        observation = ReferenceObservation(**observation_input())
        self.assertIsNone(json.loads(observation.model_dump_json())["corner_uncertainty_px"])
        restored = ReferenceObservation.model_validate_json(observation.model_dump_json())
        self.assertIsNone(restored.corner_uncertainty_px)

    def test_schema_documents_the_bound(self) -> None:
        field = ReferenceObservation.model_json_schema()["properties"]["corner_uncertainty_px"]
        number = next(item for item in field["anyOf"] if item.get("type") == "number")
        self.assertEqual(number["minimum"], 0.0)
        for phrase in (
            "Conservative bound",
            "SDK image pixels",
            "all four corners",
            "Not a standard deviation unless the producer explicitly defines it",
            "not reference misidentification or lens distortion",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, field["description"])


class CornerValidationTests(unittest.TestCase):
    def test_fewer_than_four_points_are_rejected(self) -> None:
        for count in (0, 1, 3):
            with self.subTest(count=count):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ReferenceObservation(
                        **observation_input(image_corners=points(RECTANGLE_CORNERS[:count]))
                    )
                self.assertIn("missing", error_types(ctx.exception))

    def test_more_than_four_points_are_rejected(self) -> None:
        corners = points(RECTANGLE_CORNERS + ((1500.0, 1000.0),))
        with self.assertRaises(PydanticValidationError) as ctx:
            ReferenceObservation(**observation_input(image_corners=corners))
        self.assertEqual(error_types(ctx.exception), {"too_long"})

    def test_degenerate_or_misordered_corners_are_rejected(self) -> None:
        cases = {
            "duplicate point": ((0.0, 0.0), (10.0, 0.0), (10.0, 0.0), (0.0, 10.0)),
            "all points equal": ((5.0, 5.0),) * 4,
            "three consecutive collinear": ((0.0, 0.0), (10.0, 0.0), (20.0, 0.0), (0.0, 10.0)),
            "all collinear": ((0.0, 0.0), (1.0, 1.0), (2.0, 2.0), (3.0, 3.0)),
            "concave": ((0.0, 0.0), (20.0, 10.0), (0.0, 20.0), (5.0, 10.0)),
            "self-intersecting order": ((0.0, 0.0), (10.0, 10.0), (10.0, 0.0), (0.0, 10.0)),
        }
        for name, corners in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ReferenceObservation(**observation_input(image_corners=points(corners)))
                self.assertEqual(error_types(ctx.exception), {"value_error"})

    def test_strictly_convex_quadrilaterals_are_accepted(self) -> None:
        cases = {
            "perspective view": RECTANGLE_CORNERS,
            "front-on marker": MARKER_CORNERS,
            "trapezoid": ((100.0, 400.0), (500.0, 400.0), (420.0, 120.0), (180.0, 120.0)),
            "nearly degenerate sliver": ((0.0, 0.0), (1.0, 0.0), (2.0, 1e-12), (1.0, 1e-9)),
        }
        for name, corners in cases.items():
            with self.subTest(case=name):
                observation = ReferenceObservation(**observation_input(image_corners=points(corners)))
                self.assertEqual(corner_tuples(observation), corners)

    def test_both_winding_directions_are_accepted(self) -> None:
        for corners in (MARKER_CORNERS, MARKER_CORNERS[::-1]):
            with self.subTest(order=corners[0]):
                observation = ReferenceObservation(**observation_input(image_corners=points(corners)))
                self.assertEqual(corner_tuples(observation), corners)

    def test_coordinates_outside_the_image_are_accepted(self) -> None:
        corners = ((-120.5, 900.0), (2500.0, 880.0), (2400.0, -60.0), (-40.0, -15.0))
        observation = ReferenceObservation(**observation_input(image_corners=points(corners)))
        self.assertEqual(corner_tuples(observation), corners)


class NumericValidationTests(unittest.TestCase):
    def test_non_finite_coordinates_are_rejected(self) -> None:
        for value in (math.nan, math.inf, -math.inf):
            corners = points(RECTANGLE_CORNERS)
            corners[2] = {"x": value, "y": 410.0}
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ReferenceObservation(**observation_input(image_corners=corners))
                self.assertEqual(error_types(ctx.exception), {"finite_number"})

    def test_boolean_and_string_coordinates_are_rejected(self) -> None:
        for value in (True, "410.0"):
            corners = points(RECTANGLE_CORNERS)
            corners[2] = {"x": 2380.5, "y": value}
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ReferenceObservation(**observation_input(image_corners=corners))
                self.assertEqual(error_types(ctx.exception), {"float_type"})

    def test_invalid_confidence_is_rejected(self) -> None:
        for confidence in (-0.01, 1.01, True, "0.9", math.nan, math.inf):
            with self.subTest(confidence=confidence):
                with self.assertRaises(PydanticValidationError):
                    ReferenceObservation(**observation_input(confidence=confidence))

    def test_non_finite_coordinates_in_json_are_rejected(self) -> None:
        data = json.loads(ReferenceObservation(**observation_input()).model_dump_json())
        text = json.dumps(data).replace("2380.5", "NaN", 1)
        with self.assertRaises(PydanticValidationError):
            ReferenceObservation.model_validate_json(text)


class FieldValidationTests(unittest.TestCase):
    def test_required_fields(self) -> None:
        for field in ("reference_id", "media", "image_size", "image_corners"):
            data = observation_input()
            del data[field]
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ReferenceObservation(**data)
                self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_old_field_name_is_rejected(self) -> None:
        data = observation_input()
        data["corners"] = data.pop("image_corners")
        with self.assertRaises(PydanticValidationError) as ctx:
            ReferenceObservation(**data)
        self.assertEqual(error_types(ctx.exception), {"missing", "extra_forbidden"})

    def test_invalid_uuids_are_rejected(self) -> None:
        cases = (
            {"reference_id": "not-a-uuid"},
            {"id": "123"},
            {"media": {"input_id": "not-a-uuid"}},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(PydanticValidationError):
                    ReferenceObservation(**observation_input(**overrides))

    def test_unknown_fields_are_rejected(self) -> None:
        for field, value in (
            ("calibration_id", str(MEDIA_ID)),
            ("homography", [[1, 0, 0], [0, 1, 0], [0, 0, 1]]),
            ("long_side", 297.0),
            ("metadata", {"detector": "x"}),
        ):
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ReferenceObservation(**observation_input(**{field: value}))
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_unknown_point_fields_are_rejected(self) -> None:
        corners = points(RECTANGLE_CORNERS)
        corners[0] = {"x": 412.5, "y": 1810.25, "z": 0.0}
        with self.assertRaises(PydanticValidationError) as ctx:
            ReferenceObservation(**observation_input(image_corners=corners))
        self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_fields_cannot_be_reassigned(self) -> None:
        observation = ReferenceObservation(**observation_input())
        for target, field, value in (
            (observation, "image_corners", ()),
            (observation, "image_size", ImageSize(width_px=1, height_px=1)),
            (observation, "corner_uncertainty_px", 1.0),
            (observation, "reference_id", MEDIA_ID),
            (observation, "confidence", 0.5),
            (observation.image_corners[0], "x", 0.0),
            (observation.image_size, "width_px", 1),
            (observation.media, "frame_index", 1),
        ):
            with self.subTest(model=type(target).__name__, field=field):
                with self.assertRaises(PydanticValidationError):
                    setattr(target, field, value)

    def test_image_corners_are_an_immutable_tuple(self) -> None:
        observation = ReferenceObservation(**observation_input())
        self.assertIsInstance(observation.image_corners, tuple)
        with self.assertRaises(TypeError):
            observation.image_corners[0] = Point2D(x=0.0, y=0.0)  # type: ignore[index]


class CorrespondenceTests(unittest.TestCase):
    def test_supplied_order_is_preserved(self) -> None:
        observation = ReferenceObservation(**observation_input())
        self.assertEqual(corner_tuples(observation), RECTANGLE_CORNERS)

    def test_points_are_never_reordered(self) -> None:
        # Every rotation of a valid order is valid and kept exactly as given,
        # because the model cannot know which corner the producer meant first.
        for start in range(4):
            rotated = RECTANGLE_CORNERS[start:] + RECTANGLE_CORNERS[:start]
            with self.subTest(start=start):
                observation = ReferenceObservation(**observation_input(image_corners=points(rotated)))
                self.assertEqual(corner_tuples(observation), rotated)

    def test_corner_order_is_documented_in_the_schema(self) -> None:
        schema = ReferenceObservation.model_json_schema()["properties"]["image_corners"]
        description = schema["description"]
        for phrase in (
            "image_corners[i] corresponds to physical corner i",
            "(0, 0), (L, 0), (L, S), (0, S)",
            "bottom-left, bottom-right, top-right, top-left",
            "y increasing downward",
            "never reordered",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, description)


class SerializationTests(unittest.TestCase):
    def test_serialized_form_keeps_corner_order(self) -> None:
        observation = ReferenceObservation(
            **observation_input(id=OBSERVATION_ID, corner_uncertainty_px=0.0)
        )
        data = json.loads(observation.model_dump_json())
        self.assertEqual(
            data,
            {
                "id": str(OBSERVATION_ID),
                "reference_id": str(A4_PAPER.id),
                "media": {"input_id": str(MEDIA_ID), "frame_index": None},
                "image_size": IMAGE_SIZE,
                "image_corners": points(RECTANGLE_CORNERS),
                "corner_uncertainty_px": 0.0,
                "confidence": None,
                "producer": None,
            },
        )

    def test_schema_describes_every_field(self) -> None:
        schema = ReferenceObservation.model_json_schema()
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(
            set(schema["required"]), {"reference_id", "media", "image_size", "image_corners"}
        )
        self.assertNotIn("corners", schema["properties"])
        for field_name, field in schema["properties"].items():
            with self.subTest(field=field_name):
                self.assertTrue(field.get("description"))

    def test_image_corners_schema_requires_exactly_four_points(self) -> None:
        corners = ReferenceObservation.model_json_schema()["properties"]["image_corners"]
        self.assertEqual((corners["minItems"], corners["maxItems"]), (4, 4))
        self.assertEqual(len(corners["prefixItems"]), 4)

    def test_confidence_description_is_at_field_level(self) -> None:
        field = ReferenceObservation.model_json_schema()["properties"]["confidence"]
        self.assertEqual(field["description"], _CONFIDENCE_DESCRIPTION)


class ExportTests(unittest.TestCase):
    def test_reference_observation_is_exported(self) -> None:
        self.assertIn("ReferenceObservation", contracts.__all__)
        self.assertIs(contracts.ReferenceObservation, ReferenceObservation)

    def test_private_alias_is_not_exported(self) -> None:
        self.assertNotIn("_Corners", contracts.__all__)
        self.assertNotIn("Corners", contracts.__all__)

    def test_contracts_do_not_import_numeric_or_cv_libraries(self) -> None:
        script = (
            "import sys\n"
            "import shapein3d.contracts\n"
            "banned = {'numpy', 'cv2', 'fastapi', 'starlette'}\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in banned)\n"
            "assert not loaded, loaded\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, text=True, timeout=60
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
