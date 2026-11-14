import json
import math
import subprocess
import sys
import unittest
from uuid import UUID

from pydantic import ValidationError as PydanticValidationError

import shapein3d.contracts as contracts
from shapein3d.contracts import ImageSize, MediaRef, Point2D, ProducerInfo

INPUT_ID = UUID("0f8fad5b-d9cb-469f-a165-70867728950e")


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


class MediaRefTests(unittest.TestCase):
    def test_still_image_reference(self) -> None:
        ref = MediaRef(input_id=INPUT_ID)
        self.assertEqual(ref.input_id, INPUT_ID)
        self.assertIsNone(ref.frame_index)

    def test_video_frame_reference(self) -> None:
        self.assertEqual(MediaRef(input_id=INPUT_ID, frame_index=0).frame_index, 0)
        self.assertEqual(MediaRef(input_id=INPUT_ID, frame_index=1200).frame_index, 1200)

    def test_input_id_is_required(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            MediaRef()  # type: ignore[call-arg]
        self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_invalid_input_id_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError):
            MediaRef(input_id="not-a-uuid")

    def test_invalid_frame_index_is_rejected(self) -> None:
        for value in (-1, 1.5, 2.0, "3", True):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    MediaRef(input_id=INPUT_ID, frame_index=value)

    def test_json_round_trip(self) -> None:
        ref = MediaRef(input_id=INPUT_ID, frame_index=7)
        self.assertEqual(
            json.loads(ref.model_dump_json()),
            {"input_id": str(INPUT_ID), "frame_index": 7},
        )
        self.assertEqual(MediaRef.model_validate_json(ref.model_dump_json()), ref)

    def test_frozen(self) -> None:
        ref = MediaRef(input_id=INPUT_ID)
        with self.assertRaises(PydanticValidationError):
            ref.frame_index = 3  # type: ignore[misc]


class ImageSizeTests(unittest.TestCase):
    def test_valid_size(self) -> None:
        size = ImageSize(width_px=4032, height_px=3024)
        self.assertEqual((size.width_px, size.height_px), (4032, 3024))

    def test_smallest_size(self) -> None:
        self.assertEqual(ImageSize(width_px=1, height_px=1).width_px, 1)

    def test_invalid_dimensions_are_rejected(self) -> None:
        for value in (0, -1, 10.5, 10.0, "10", True, math.nan):
            for field in ("width_px", "height_px"):
                values = {"width_px": 640, "height_px": 480, field: value}
                with self.subTest(field=field, value=value):
                    with self.assertRaises(PydanticValidationError):
                        ImageSize(**values)

    def test_json_round_trip(self) -> None:
        size = ImageSize(width_px=1920, height_px=1080)
        self.assertEqual(ImageSize.model_validate_json(size.model_dump_json()), size)


class Point2DTests(unittest.TestCase):
    def test_valid_points(self) -> None:
        point = Point2D(x=10.25, y=-3.5)
        self.assertEqual((point.x, point.y), (10.25, -3.5))

    def test_integers_become_floats(self) -> None:
        point = Point2D(x=3, y=4)
        self.assertIsInstance(point.x, float)
        self.assertEqual((point.x, point.y), (3.0, 4.0))

    def test_points_outside_any_image_are_allowed(self) -> None:
        self.assertEqual(Point2D(x=-50.0, y=1e6).y, 1e6)

    def test_non_finite_values_are_rejected(self) -> None:
        for value in (math.nan, math.inf, -math.inf):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    Point2D(x=value, y=0.0)
                self.assertEqual(error_types(ctx.exception), {"finite_number"})

    def test_booleans_and_strings_are_rejected(self) -> None:
        for value in (True, "1.5"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    Point2D(x=value, y=0.0)

    def test_json_round_trip(self) -> None:
        point = Point2D(x=0.5, y=0.5)
        self.assertEqual(Point2D.model_validate_json(point.model_dump_json()), point)

    def test_hashable_and_comparable(self) -> None:
        self.assertEqual(hash(Point2D(x=1.0, y=2.0)), hash(Point2D(x=1.0, y=2.0)))


class ProducerInfoTests(unittest.TestCase):
    def test_name_only(self) -> None:
        producer = ProducerInfo(name="corner-detector")
        self.assertEqual(producer.name, "corner-detector")
        self.assertIsNone(producer.version)

    def test_name_and_version_are_stripped(self) -> None:
        producer = ProducerInfo(name="  aruco-adapter ", version=" 4.10.0 ")
        self.assertEqual((producer.name, producer.version), ("aruco-adapter", "4.10.0"))

    def test_blank_values_are_rejected(self) -> None:
        for values in ({"name": ""}, {"name": "   "}, {"name": "x", "version": "  "}):
            with self.subTest(values=values):
                with self.assertRaises(PydanticValidationError):
                    ProducerInfo(**values)

    def test_name_is_required(self) -> None:
        with self.assertRaises(PydanticValidationError):
            ProducerInfo()  # type: ignore[call-arg]


class SchemaTests(unittest.TestCase):
    MODELS = (MediaRef, ImageSize, Point2D, ProducerInfo)

    def test_every_field_has_a_description(self) -> None:
        for model in self.MODELS:
            schema = model.model_json_schema()
            self.assertIs(schema["additionalProperties"], False)
            for name, field in schema["properties"].items():
                with self.subTest(model=model.__name__, field=name):
                    self.assertTrue(field.get("description"))

    def test_constraints_appear_in_schema(self) -> None:
        size = ImageSize.model_json_schema()["properties"]
        self.assertEqual(size["width_px"]["exclusiveMinimum"], 0)
        frame = MediaRef.model_json_schema()["properties"]["frame_index"]
        integer = next(item for item in frame["anyOf"] if item.get("type") == "integer")
        self.assertEqual(integer["minimum"], 0)
        self.assertEqual(
            set(MediaRef.model_json_schema()["required"]), {"input_id"}
        )


class MediaRefDocumentationTests(unittest.TestCase):
    def test_media_ref_describes_images_and_video_frames_only(self) -> None:
        schema = MediaRef.model_json_schema()
        texts = [schema["description"], *(field["description"] for field in schema["properties"].values())]
        for text in texts:
            with self.subTest(text=text[:40]):
                self.assertNotIn("web page", text)
        self.assertIn("image or a video", schema["properties"]["input_id"]["description"])
        self.assertIn("Documents are not referenced", schema["description"])


class ExportTests(unittest.TestCase):
    def test_common_types_are_exported(self) -> None:
        for name in ("MediaRef", "ImageSize", "Point2D", "ProducerInfo"):
            with self.subTest(name=name):
                self.assertIn(name, contracts.__all__)
                self.assertTrue(hasattr(contracts, name))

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
