import json
import subprocess
import sys
import unittest
from typing import Any
from uuid import UUID

from pydantic import ValidationError as PydanticValidationError

from shapein3d.contracts import (
    A4_PAPER,
    ContractModel,
    MediaRef,
    MeasurementSet,
    PlaneHomography,
    ProducerInfo,
    ReferenceObservation,
)
from shapein3d.contracts.analysis import AnalysisResult
from shapein3d.contracts.media import DocumentInput, ImageInput, UploadSource, UrlSource, VideoInput
from shapein3d.contracts.targets import BoundingBox, Detection, Target

RESULT_ID = UUID("8e4a5b6c-7d8e-4f9a-8b0c-1d2e3f4a5b6c")
IMAGE_ID = UUID("0f8fad5b-d9cb-469f-a165-70867728950e")
VIDEO_ID = UUID("1a9fbe6c-eadc-4a7f-b276-81978839a61f")
DOCUMENT_ID = UUID("2c0e1f2a-3b4c-4d5e-8f6a-7b8c9d0e1f2a")
TARGET_ID = UUID("5b1d2c3e-4f5a-4b6c-8d7e-9f0a1b2c3d4e")
HOLE_ID = UUID("6c2e3d4f-5a6b-4c7d-9e8f-0a1b2c3d4e5f")
OBSERVATION_ID = UUID("3c5e7a9b-1d3f-4b5c-8e7a-9b1d3f5c7e9a")
CALIBRATION_ID = UUID("6f1d3b5a-7c9e-4a2b-8d4f-0e6a8c2b4d6f")

IMAGE_SIZE = {"width_px": 620, "height_px": 600}
# A4 sheet seen front-on: plane (X, Y) in mm maps to image (2X + 10, 590 - 2Y).
FRONT_CORNERS = ((10.0, 590.0), (604.0, 590.0), (604.0, 170.0), (10.0, 170.0))
FRONT_H = ((0.5, 0.0, -5.0), (0.0, -0.5, 295.0), (0.0, 0.0, 1.0))
BOX = {"x_min": 120.0, "y_min": 80.5, "x_max": 480.0, "y_max": 410.25}

IMAGE: dict[str, Any] = {
    "kind": "image",
    "id": str(IMAGE_ID),
    "source": {"kind": "upload", "original_filename": "bracket.jpg"},
    "media_type": "image/jpeg",
    "image_size": IMAGE_SIZE,
}
VIDEO: dict[str, Any] = {
    "kind": "video",
    "id": str(VIDEO_ID),
    "source": {"kind": "url", "url": "https://example.com/turntable.mp4"},
    "media_type": "video/mp4",
    "frame_size": {"width_px": 1920, "height_px": 1080},
    "frame_count": 900,
    "frame_rate": 29.97,
}
DOCUMENT: dict[str, Any] = {
    "kind": "document",
    "id": str(DOCUMENT_ID),
    "source": {"kind": "url", "url": "https://example.com/datasheet.pdf"},
    "media_type": "application/pdf",
}
MEDIA_INPUTS = (IMAGE, VIDEO, DOCUMENT)
MEDIA_CLASSES = (ImageInput, VideoInput, DocumentInput)

TARGETS: tuple[dict[str, Any], ...] = (
    {"id": str(TARGET_ID), "label": "shelf bracket"},
    {"id": str(HOLE_ID), "label": "mounting hole", "parent_id": str(TARGET_ID)},
)
DETECTIONS: tuple[dict[str, Any], ...] = (
    {"target_id": str(TARGET_ID), "media": {"input_id": str(IMAGE_ID)}, "box": BOX, "confidence": 0.93},
    {"target_id": str(TARGET_ID), "media": {"input_id": str(VIDEO_ID), "frame_index": 120}},
)

MEASUREMENT_SET: dict[str, Any] = {
    "reference_definitions": [A4_PAPER.model_dump(mode="json")],
    "observations": [
        {
            "id": str(OBSERVATION_ID),
            "reference_id": str(A4_PAPER.id),
            "media": {"input_id": str(IMAGE_ID)},
            "image_size": IMAGE_SIZE,
            "image_corners": [{"x": x, "y": y} for x, y in FRONT_CORNERS],
        }
    ],
    "calibrations": [
        {
            "id": str(CALIBRATION_ID),
            "kind": "plane_homography",
            "observation_id": str(OBSERVATION_ID),
            "image_to_plane": [list(row) for row in FRONT_H],
        }
    ],
    "measurements": [
        {
            "id": "9f5b6c7d-8e9f-4a0b-9c1d-2e3f4a5b6c7d",
            "target_id": str(TARGET_ID),
            "dimension": "length",
            "value": 120.0,
            "unit": "mm",
            "status": "estimated",
            "provenance": {"method": "planar_reference", "calibration_ids": [str(CALIBRATION_ID)]},
        },
        {
            "id": "a06c7d8e-9f0a-4b1c-8d2e-3f4a5b6c7d8e",
            "target_id": str(HOLE_ID),
            "dimension": "diameter",
            "value": 6.0,
            "unit": "mm",
            "status": "nominal",
            "provenance": {"method": "specification", "input_id": str(DOCUMENT_ID)},
        },
    ],
}

COLLECTIONS = ("media_inputs", "targets", "detections")
EXPECTED_FIELDS = {
    "schema_version",
    "id",
    "media_inputs",
    "targets",
    "detections",
    "measurement_set",
    "producer",
    "operations",
    "candidates",
    "review_requests",
    "reviews",
}


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


def result_input(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {"schema_version": 1}
    data.update(overrides)
    return data


def full_input(**overrides: Any) -> dict[str, Any]:
    """A realistic result in which every relationship resolves."""
    data = result_input(
        id=str(RESULT_ID),
        media_inputs=list(MEDIA_INPUTS),
        targets=list(TARGETS),
        detections=list(DETECTIONS),
        measurement_set=MEASUREMENT_SET,
        producer={"name": "shapein3d-pipeline", "version": "0.1.0"},
    )
    data.update(overrides)
    return data


def integrity_issues(error: PydanticValidationError) -> list[dict[str, Any]]:
    """Return the issues of the single analysis_result_integrity error."""
    errors = error.errors()
    assert len(errors) == 1 and errors[0]["type"] == "analysis_result_integrity", errors
    return errors[0]["ctx"]["issues"]


def rules(error: PydanticValidationError) -> list[tuple[str, str, int]]:
    return [(issue["rule"], issue["collection"], issue["index"]) for issue in integrity_issues(error)]


# Minimal fixtures for the cross-contract rules.


def uid(number: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{number:012d}")


A4_DUMP = A4_PAPER.model_dump(mode="json")
T1, T2, T3, T4 = uid(1), uid(2), uid(3), uid(4)
M1, M2, M3 = uid(11), uid(12), uid(13)
UNKNOWN = uid(999)
LOCATIONS = {
    "detections": "media",
    "measurement_set.observations": "media",
    "measurement_set.measurements": "provenance.media",
}


def image(media_id: UUID, **fields: Any) -> dict[str, Any]:
    return {"kind": "image", "id": str(media_id), "source": {"kind": "upload"}, **fields}


def video(media_id: UUID, **fields: Any) -> dict[str, Any]:
    return {"kind": "video", "id": str(media_id), "source": {"kind": "upload"}, **fields}


def document(media_id: UUID) -> dict[str, Any]:
    return {"kind": "document", "id": str(media_id), "source": {"kind": "upload"}}


def target(target_id: UUID, parent_id: UUID | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {"id": str(target_id), "label": f"target {target_id.int}"}
    if parent_id is not None:
        data["parent_id"] = str(parent_id)
    return data


def media_ref(input_id: UUID, frame_index: int | None = None) -> dict[str, Any]:
    return {"input_id": str(input_id), "frame_index": frame_index}


def detection(target_id: UUID, input_id: UUID, frame_index: int | None = None, **fields: Any) -> dict[str, Any]:
    return {"target_id": str(target_id), "media": media_ref(input_id, frame_index), **fields}


def observation(
    input_id: UUID, frame_index: int | None = None, image_size: dict[str, int] = IMAGE_SIZE, **fields: Any
) -> dict[str, Any]:
    return {
        "reference_id": str(A4_PAPER.id),
        "media": media_ref(input_id, frame_index),
        "image_size": image_size,
        "image_corners": [{"x": x, "y": y} for x, y in FRONT_CORNERS],
        **fields,
    }


def single_view(target_id: UUID, input_id: UUID, frame_index: int | None = None) -> dict[str, Any]:
    return {
        "target_id": str(target_id),
        "dimension": "height",
        "value": 30.0,
        "unit": "cm",
        "status": "estimated",
        "provenance": {"method": "single_view_estimate", "media": media_ref(input_id, frame_index)},
    }


def specification(target_id: UUID, input_id: UUID | None = None, **provenance: Any) -> dict[str, Any]:
    if input_id is not None:
        provenance["input_id"] = str(input_id)
    return {
        "target_id": str(target_id),
        "dimension": "diameter",
        "value": 6.0,
        "unit": "mm",
        "status": "nominal",
        "provenance": {"method": "specification", **provenance},
    }


def user_value(target_id: UUID, **fields: Any) -> dict[str, Any]:
    return {
        "target_id": str(target_id),
        "dimension": "width",
        "value": 10.0,
        "unit": "cm",
        "status": "user_provided",
        "provenance": {"method": "user_input"},
        **fields,
    }


def build(
    media: Any = (),
    targets: Any = (),
    detections: Any = (),
    observations: Any = (),
    measurements: Any = (),
    **fields: Any,
) -> dict[str, Any]:
    data = result_input(media_inputs=list(media), targets=list(targets), detections=list(detections), **fields)
    if observations or measurements:
        data["measurement_set"] = {
            "reference_definitions": [A4_DUMP] if observations else [],
            "observations": list(observations),
            "measurements": list(measurements),
        }
    return data


def with_ref(location: str, media: Any, input_id: UUID, frame_index: int | None = None) -> dict[str, Any]:
    """A result whose only MediaRef sits in the given location."""
    if location == "detections":
        return build(media=media, targets=[target(T1)], detections=[detection(T1, input_id, frame_index)])
    if location == "measurement_set.observations":
        return build(media=media, targets=[target(T1)], observations=[observation(input_id, frame_index)])
    return build(media=media, targets=[target(T1)], measurements=[single_view(T1, input_id, frame_index)])


class IntegrityTestCase(unittest.TestCase):
    def assert_valid(self, data: dict[str, Any]) -> AnalysisResult:
        return AnalysisResult(**data)

    def assert_issues(self, data: dict[str, Any], expected: list[tuple[str, str, int]]) -> list[dict[str, Any]]:
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**data)
        self.assertEqual(rules(ctx.exception), expected)
        return integrity_issues(ctx.exception)


class SchemaVersionTests(unittest.TestCase):
    def test_version_1_is_accepted(self) -> None:
        self.assertEqual(AnalysisResult(schema_version=1).schema_version, 1)
        self.assertEqual(AnalysisResult.model_validate_json('{"schema_version": 1}').schema_version, 1)

    def test_version_is_required(self) -> None:
        for data in ({}, {"id": str(RESULT_ID), "targets": list(TARGETS)}):
            with self.subTest(data=data):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisResult(**data)
                self.assertEqual(error_types(ctx.exception), {"missing"})
                self.assertEqual(ctx.exception.errors()[0]["loc"], ("schema_version",))

    def test_unsupported_versions_are_rejected(self) -> None:
        for value in (0, 2, -1, 10, None, "1", "v1", 1.5, 1.0, True, False, [1]):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisResult(schema_version=value)
                self.assertEqual(error_types(ctx.exception), {"literal_error"})
                self.assertEqual(ctx.exception.errors()[0]["loc"], ("schema_version",))

    def test_unsupported_versions_are_rejected_from_json(self) -> None:
        for literal in ("2", "0", "true", "1.0", '"1"', "null"):
            with self.subTest(literal=literal):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisResult.model_validate_json('{"schema_version": ' + literal + "}")
                self.assertEqual(error_types(ctx.exception), {"literal_error"})

    def test_version_is_always_serialized(self) -> None:
        result = AnalysisResult(schema_version=1)
        for dumped in (
            result.model_dump(mode="json"),
            result.model_dump(mode="json", exclude_defaults=True),
            result.model_dump(mode="json", exclude_unset=True),
            result.model_dump(mode="json", exclude_none=True),
        ):
            with self.subTest(dumped=dumped):
                self.assertEqual(dumped["schema_version"], 1)

    def test_version_is_the_first_serialized_field(self) -> None:
        self.assertEqual(next(iter(json.loads(AnalysisResult(schema_version=1).model_dump_json()))), "schema_version")


class DefaultTests(unittest.TestCase):
    def test_minimal_result(self) -> None:
        result = AnalysisResult(schema_version=1)
        self.assertIsInstance(result.id, UUID)
        for field in COLLECTIONS:
            with self.subTest(field=field):
                self.assertEqual(getattr(result, field), ())
        self.assertEqual(result.measurement_set, MeasurementSet())
        self.assertIsInstance(result.measurement_set, MeasurementSet)
        self.assertIsNone(result.producer)

    def test_identifier_is_generated_or_kept(self) -> None:
        first = AnalysisResult(schema_version=1)
        second = AnalysisResult(schema_version=1)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(AnalysisResult(**result_input(id=RESULT_ID)).id, RESULT_ID)
        self.assertEqual(AnalysisResult(**result_input(id=str(RESULT_ID))).id, RESULT_ID)
        with self.assertRaises(PydanticValidationError):
            AnalysisResult(**result_input(id="not-a-uuid"))

    def test_producer(self) -> None:
        result = AnalysisResult(**result_input(producer={"name": "pipeline", "version": "2"}))
        self.assertEqual(result.producer, ProducerInfo(name="pipeline", version="2"))
        self.assertEqual(
            AnalysisResult(**result_input(producer=ProducerInfo(name="pipeline"))).producer,
            ProducerInfo(name="pipeline"),
        )
        for producer in ({"name": " "}, {"version": "1"}, "pipeline", {"name": "p", "vendor": "x"}):
            with self.subTest(producer=producer):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisResult(**result_input(producer=producer))
                self.assertEqual(ctx.exception.errors()[0]["loc"][0], "producer")

    def test_exact_fields(self) -> None:
        self.assertEqual(set(AnalysisResult.model_fields), EXPECTED_FIELDS)

    def test_unknown_fields_are_rejected(self) -> None:
        for field, value in (
            ("created_at", "2024-05-01T12:00:00Z"),
            ("warnings", []),
            ("provider", "example-provider"),
            ("metadata", {}),
            ("version", 1),
            ("detection", {}),
            ("media", []),
        ):
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisResult(**result_input(**{field: value}))
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_measurement_set_fields_are_not_repeated_at_the_top_level(self) -> None:
        for field in ("reference_definitions", "observations", "calibrations", "measurements"):
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisResult(**result_input(**{field: []}))
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})


class MediaInputParsingTests(unittest.TestCase):
    def test_each_kind_selects_its_class(self) -> None:
        for parse in (
            lambda: AnalysisResult(**result_input(media_inputs=list(MEDIA_INPUTS))),
            lambda: AnalysisResult.model_validate_json(json.dumps(result_input(media_inputs=list(MEDIA_INPUTS)))),
        ):
            result = parse()
            self.assertIsInstance(result.media_inputs, tuple)
            self.assertEqual([type(media) for media in result.media_inputs], list(MEDIA_CLASSES))
            self.assertEqual([media.id for media in result.media_inputs], [IMAGE_ID, VIDEO_ID, DOCUMENT_ID])

    def test_nested_media_details_are_parsed(self) -> None:
        image, video, document = AnalysisResult(**result_input(media_inputs=list(MEDIA_INPUTS))).media_inputs
        self.assertIsInstance(image.source, UploadSource)
        self.assertEqual(image.image_size.width_px, 620)
        self.assertIsInstance(video.source, UrlSource)
        self.assertEqual((video.frame_count, video.frame_rate), (900, 29.97))
        self.assertEqual(document.source.url, "https://example.com/datasheet.pdf")

    def test_instances_are_accepted(self) -> None:
        instances = tuple(cls(**data) for cls, data in zip(MEDIA_CLASSES, MEDIA_INPUTS))
        result = AnalysisResult(**result_input(media_inputs=instances))
        self.assertEqual(result.media_inputs, instances)

    def test_invalid_media_inputs_are_rejected(self) -> None:
        cases = (
            ({**IMAGE, "kind": "audio"}, {"union_tag_invalid"}, ("media_inputs", 0)),
            (
                {key: value for key, value in IMAGE.items() if key != "kind"},
                {"union_tag_not_found"},
                ("media_inputs", 0),
            ),
            ({**IMAGE, "frame_count": 10}, {"extra_forbidden"}, ("media_inputs", 0, "image", "frame_count")),
            (
                {**DOCUMENT, "image_size": IMAGE_SIZE},
                {"extra_forbidden"},
                ("media_inputs", 0, "document", "image_size"),
            ),
            ({**IMAGE, "media_type": "video/mp4"}, {"value_error"}, ("media_inputs", 0, "image", "media_type")),
            (
                {**VIDEO, "source": {"kind": "url", "url": "https://u:p@example.com/a.mp4"}},
                {"value_error"},
                ("media_inputs", 0, "video", "source", "url", "url"),
            ),
        )
        for media, expected, location in cases:
            with self.subTest(location=location, expected=expected):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisResult(**result_input(media_inputs=[media]))
                self.assertEqual(error_types(ctx.exception), expected)
                self.assertEqual(ctx.exception.errors()[0]["loc"], location)


class TargetAndDetectionParsingTests(unittest.TestCase):
    def test_targets_and_detections_are_parsed(self) -> None:
        result = AnalysisResult(
            **result_input(media_inputs=list(MEDIA_INPUTS), targets=list(TARGETS), detections=list(DETECTIONS))
        )
        self.assertIsInstance(result.targets, tuple)
        self.assertIsInstance(result.detections, tuple)
        bracket, hole = result.targets
        self.assertEqual((bracket.id, bracket.label, bracket.parent_id), (TARGET_ID, "shelf bracket", None))
        self.assertEqual((hole.id, hole.parent_id), (HOLE_ID, TARGET_ID))
        image_detection, frame_detection = result.detections
        self.assertIsInstance(image_detection, Detection)
        self.assertEqual(image_detection.box, BoundingBox(**BOX))
        self.assertEqual(frame_detection.media, MediaRef(input_id=VIDEO_ID, frame_index=120))
        self.assertIsNone(frame_detection.box)

    def test_instances_are_accepted(self) -> None:
        target = Target(label="bracket")
        detection = Detection(target_id=target.id, media=MediaRef(input_id=IMAGE_ID))
        result = AnalysisResult(**result_input(media_inputs=[IMAGE], targets=(target,), detections=(detection,)))
        self.assertEqual((result.targets, result.detections), ((target,), (detection,)))

    def test_invalid_entries_are_rejected(self) -> None:
        cases = (
            ("targets", {"label": "  "}, ("targets", 0, "label")),
            ("targets", {"label": "bracket", "parent_id": "nope"}, ("targets", 0, "parent_id")),
            ("detections", {**DETECTIONS[0], "box": {**BOX, "x_max": 0.0}}, ("detections", 0, "box")),
            (
                "detections",
                {**DETECTIONS[0], "media": {"input_id": str(IMAGE_ID), "frame_index": -1}},
                ("detections", 0, "media", "frame_index"),
            ),
            ("detections", {**DETECTIONS[0], "label": "bracket"}, ("detections", 0, "label")),
        )
        for field, entry, location in cases:
            with self.subTest(location=location):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisResult(**result_input(**{field: [entry]}))
                self.assertEqual(ctx.exception.errors()[0]["loc"], location)

    def test_errors_in_several_collections_are_all_reported(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(
                **result_input(
                    media_inputs=[{**IMAGE, "kind": "audio"}],
                    targets=[{"label": ""}],
                    detections=[{"media": {"input_id": str(IMAGE_ID)}}],
                )
            )
        self.assertEqual(
            {error["loc"][0] for error in ctx.exception.errors()}, {"media_inputs", "targets", "detections"}
        )


class MeasurementSetIntegrationTests(unittest.TestCase):
    def test_measurement_set_is_parsed(self) -> None:
        result = AnalysisResult(**full_input())
        measurement_set = result.measurement_set
        self.assertIsInstance(measurement_set, MeasurementSet)
        self.assertEqual(measurement_set.reference_definitions, (A4_PAPER,))
        self.assertIsInstance(measurement_set.observations[0], ReferenceObservation)
        self.assertIsInstance(measurement_set.calibrations[0], PlaneHomography)
        self.assertEqual([m.method.value for m in measurement_set.measurements], ["planar_reference", "specification"])
        self.assertEqual(measurement_set, MeasurementSet.model_validate(MEASUREMENT_SET))

    def test_instance_is_accepted(self) -> None:
        measurement_set = MeasurementSet.model_validate(MEASUREMENT_SET)
        result = AnalysisResult(**full_input(measurement_set=measurement_set))
        self.assertEqual(result.measurement_set, measurement_set)

    def test_measurement_set_rules_still_apply(self) -> None:
        dangling = {**MEASUREMENT_SET, "reference_definitions": []}
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**result_input(measurement_set=dangling))
        errors = ctx.exception.errors()
        self.assertEqual([error["type"] for error in errors], ["measurement_set_integrity"])
        self.assertEqual(errors[0]["loc"], ("measurement_set",))
        self.assertEqual([issue["rule"] for issue in errors[0]["ctx"]["issues"]], ["R2"])

    def test_invalid_measurement_is_located_inside_the_set(self) -> None:
        measurements = [{**MEASUREMENT_SET["measurements"][0], "value": -1.0}]
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**result_input(measurement_set={**MEASUREMENT_SET, "measurements": measurements}))
        self.assertEqual(ctx.exception.errors()[0]["loc"][:3], ("measurement_set", "measurements", 0))

    def test_measurement_set_must_be_an_object(self) -> None:
        for value in (None, [], "empty"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisResult(**result_input(measurement_set=value))
                self.assertEqual(ctx.exception.errors()[0]["loc"][0], "measurement_set")


class SerializationTests(unittest.TestCase):
    def test_serialized_form(self) -> None:
        result = AnalysisResult(**full_input())
        data = json.loads(result.model_dump_json())
        self.assertEqual(
            list(data),
            ["schema_version", "id", "media_inputs", "targets", "detections", "measurement_set", "producer", "operations", "candidates", "review_requests", "reviews"],
        )
        self.assertEqual((data["schema_version"], data["id"]), (1, str(RESULT_ID)))
        self.assertEqual([media["kind"] for media in data["media_inputs"]], ["image", "video", "document"])
        self.assertEqual(
            data["media_inputs"][1]["source"],
            {"kind": "url", "url": "https://example.com/turntable.mp4", "retrieved_at": None},
        )
        self.assertEqual([target["label"] for target in data["targets"]], ["shelf bracket", "mounting hole"])
        self.assertEqual(data["detections"][0]["box"], BOX)
        self.assertEqual(
            set(data["measurement_set"]),
            {"reference_definitions", "observations", "calibrations", "measurements"},
        )
        self.assertEqual(data["producer"], {"name": "shapein3d-pipeline", "version": "0.1.0"})

    def test_minimal_serialized_form(self) -> None:
        result = AnalysisResult(**result_input(id=RESULT_ID))
        self.assertEqual(
            json.loads(result.model_dump_json()),
            {
                "schema_version": 1,
                "id": str(RESULT_ID),
                "media_inputs": [],
                "targets": [],
                "detections": [],
                "measurement_set": {
                    "reference_definitions": [],
                    "observations": [],
                    "calibrations": [],
                    "measurements": [],
                },
                "producer": None,
                "operations": [],
                "candidates": [],
                "review_requests": [],
                "reviews": [],
            },
        )

    def test_json_round_trips(self) -> None:
        for original in (AnalysisResult(schema_version=1), AnalysisResult(**full_input())):
            with self.subTest(media_inputs=len(original.media_inputs)):
                restored = AnalysisResult.model_validate_json(original.model_dump_json())
                self.assertEqual(restored, original)
                self.assertEqual([type(m) for m in restored.media_inputs], [type(m) for m in original.media_inputs])
                self.assertEqual(AnalysisResult.model_validate(original.model_dump()), original)
                self.assertEqual(AnalysisResult.model_validate(original.model_dump(mode="json")), original)

    def test_exclude_defaults_round_trip(self) -> None:
        minimal = AnalysisResult(**result_input(id=RESULT_ID))
        dumped = minimal.model_dump(mode="json", exclude_defaults=True)
        self.assertEqual(dumped, {"schema_version": 1, "id": str(RESULT_ID)})
        self.assertEqual(AnalysisResult.model_validate(dumped), minimal)
        full = AnalysisResult(**full_input())
        self.assertEqual(AnalysisResult.model_validate(full.model_dump(mode="json", exclude_defaults=True)), full)


class SchemaTests(unittest.TestCase):
    def test_closed_schema_with_descriptions(self) -> None:
        schema = AnalysisResult.model_json_schema()
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(schema["required"], ["schema_version"])
        self.assertEqual(set(schema["properties"]), EXPECTED_FIELDS)
        for field_name, field in schema["properties"].items():
            with self.subTest(field=field_name):
                self.assertTrue(field.get("description"))

    def test_schema_version_is_the_constant_1(self) -> None:
        version = AnalysisResult.model_json_schema()["properties"]["schema_version"]
        self.assertEqual((version["const"], version["type"]), (1, "integer"))
        self.assertNotIn("default", version)

    def test_media_inputs_use_the_kind_discriminator(self) -> None:
        items = AnalysisResult.model_json_schema()["properties"]["media_inputs"]["items"]
        self.assertEqual(items["discriminator"]["propertyName"], "kind")
        self.assertEqual(set(items["discriminator"]["mapping"]), {"image", "video", "document"})

    def test_nested_contracts_are_defined(self) -> None:
        definitions = AnalysisResult.model_json_schema()["$defs"]
        for name in (
            "ImageInput",
            "VideoInput",
            "DocumentInput",
            "UploadSource",
            "UrlSource",
            "Target",
            "Detection",
            "BoundingBox",
            "MediaRef",
            "MeasurementSet",
            "Measurement",
            "ProducerInfo",
        ):
            with self.subTest(name=name):
                self.assertIn(name, definitions)

    def test_serialization_schema_is_generated(self) -> None:
        schema = AnalysisResult.model_json_schema(mode="serialization")
        self.assertIn("schema_version", schema["required"])
        json.dumps(schema)


class ImmutabilityTests(unittest.TestCase):
    def test_fields_cannot_be_reassigned(self) -> None:
        result = AnalysisResult(**full_input())
        for model, field, value in (
            (result, "schema_version", 1),
            (result, "media_inputs", ()),
            (result, "targets", ()),
            (result, "measurement_set", MeasurementSet()),
            (result, "producer", None),
            (result.media_inputs[0], "media_type", "image/png"),
            (result.targets[0], "label", "other"),
            (result.detections[0], "confidence", 0.1),
            (result.measurement_set, "measurements", ()),
        ):
            with self.subTest(model=type(model).__name__, field=field):
                with self.assertRaises(PydanticValidationError):
                    setattr(model, field, value)

    def test_collections_are_tuples(self) -> None:
        result = AnalysisResult(**full_input())
        for field in COLLECTIONS:
            with self.subTest(field=field):
                collection = getattr(result, field)
                self.assertIsInstance(collection, tuple)
                with self.assertRaises(TypeError):
                    collection[0] = None  # type: ignore[index]

    def test_results_are_hashable(self) -> None:
        data = AnalysisResult(**full_input()).model_dump(mode="json")
        self.assertEqual(hash(AnalysisResult.model_validate(data)), hash(AnalysisResult.model_validate(data)))

    def test_model_copy_itself_does_not_validate(self) -> None:
        copy = AnalysisResult(schema_version=1).model_copy(update={"schema_version": 2})
        self.assertEqual(copy.schema_version, 2)

    def test_invalid_copies_are_rejected_when_validated_again(self) -> None:
        result = AnalysisResult(**full_input())
        for name, update in (
            ("unsupported version", {"schema_version": 2}),
            ("boolean version", {"schema_version": True}),
            ("blank target label", {"targets": ({"label": ""},)}),
            ("media input of unknown kind", {"media_inputs": ({**IMAGE, "kind": "audio"},)}),
            ("box that is not an object", {"detections": ({**DETECTIONS[0], "box": [1, 2, 3, 4]},)}),
        ):
            with self.subTest(case=name):
                with self.assertRaises(PydanticValidationError):
                    AnalysisResult.model_validate(result.model_copy(update=update))

    def test_invalid_nested_copies_are_rejected(self) -> None:
        image = ImageInput(**IMAGE)
        target = Target(**TARGETS[0])
        detection = Detection(**DETECTIONS[0])
        measurement_set = MeasurementSet.model_validate(MEASUREMENT_SET)
        cases = {
            "media type family": dict(media_inputs=(image.model_copy(update={"media_type": "video/mp4"}),)),
            "url with credentials": dict(
                media_inputs=(
                    VideoInput(**VIDEO).model_copy(
                        update={"source": UrlSource(**VIDEO["source"]).model_copy(update={"url": "https://u:p@x.com/"})}
                    ),
                )
            ),
            "blank target label": dict(targets=(target.model_copy(update={"label": " "}),)),
            "reversed detection box": dict(
                detections=(detection.model_copy(update={"box": detection.box.model_copy(update={"x_max": 0.0})}),)
            ),
            "invalid measurement": dict(
                measurement_set=measurement_set.model_copy(
                    update={"measurements": (measurement_set.measurements[0].model_copy(update={"value": -1.0}),)}
                )
            ),
            "broken measurement set links": dict(
                measurement_set=measurement_set.model_copy(update={"reference_definitions": ()})
            ),
        }
        for name, overrides in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(PydanticValidationError):
                    AnalysisResult(**result_input(**overrides))

    def test_invalid_result_copy_is_rejected_inside_another_contract(self) -> None:
        class ResultEnvelope(ContractModel):
            result: AnalysisResult

        valid = AnalysisResult(**full_input())
        self.assertEqual(ResultEnvelope(result=valid).result, valid)
        for update in ({"schema_version": 2}, {"producer": ProducerInfo(name="p").model_copy(update={"name": ""})}):
            with self.subTest(update=update):
                with self.assertRaises(PydanticValidationError):
                    ResultEnvelope(result=valid.model_copy(update=update))


class ExistingContractTests(unittest.TestCase):
    def test_nested_instances_are_not_mutated(self) -> None:
        media = tuple(cls(**data) for cls, data in zip(MEDIA_CLASSES, MEDIA_INPUTS))
        targets = tuple(Target(**data) for data in TARGETS)
        detection = Detection(**DETECTIONS[0])
        measurement_set = MeasurementSet.model_validate(MEASUREMENT_SET)
        producer = ProducerInfo(name="pipeline")
        originals = (*media, *targets, detection, measurement_set, producer)
        before = [model.model_dump(mode="json") for model in originals]
        result = AnalysisResult(
            **result_input(
                media_inputs=media,
                targets=targets,
                detections=(detection,),
                measurement_set=measurement_set,
                producer=producer,
            )
        )
        self.assertEqual([model.model_dump(mode="json") for model in originals], before)
        self.assertEqual(
            (*result.media_inputs, *result.targets, result.detections[0], result.measurement_set, result.producer),
            originals,
        )

    def test_failed_validation_does_not_mutate_instances(self) -> None:
        media = ImageInput(**IMAGE)
        orphan = Detection(target_id=UNKNOWN, media=MediaRef(input_id=IMAGE_ID))
        child = Target(id=T1, label="hole", parent_id=UNKNOWN)
        before = [model.model_dump(mode="json") for model in (media, orphan, child)]
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**result_input(media_inputs=(media,), targets=(child,), detections=(orphan,)))
        self.assertEqual(rules(ctx.exception), [("A8", "detections", 0), ("A9", "targets", 0)])
        self.assertEqual([model.model_dump(mode="json") for model in (media, orphan, child)], before)

    def test_input_data_is_not_mutated(self) -> None:
        data = full_input()
        snapshot = json.dumps(data, sort_keys=True)
        AnalysisResult(**data)
        AnalysisResult.model_validate(data)
        self.assertEqual(json.dumps(data, sort_keys=True), snapshot)

    def test_existing_contract_fields_are_unchanged(self) -> None:
        self.assertEqual(
            set(MeasurementSet.model_fields),
            {"reference_definitions", "observations", "calibrations", "measurements"},
        )
        self.assertEqual(set(MediaRef.model_fields), {"input_id", "frame_index"})
        self.assertEqual(set(Target.model_fields), {"id", "label", "description", "parent_id"})
        self.assertEqual(set(Detection.model_fields), {"id", "target_id", "media", "box", "confidence", "producer"})
        self.assertEqual(MeasurementSet(), MeasurementSet.model_validate({}))


class ValidResultTests(IntegrityTestCase):
    def test_empty_result(self) -> None:
        result = self.assert_valid(result_input())
        self.assertEqual(result.measurement_set, MeasurementSet())

    def test_realistic_result_with_every_relationship(self) -> None:
        self.assert_valid(full_input())

    def test_integrated_example(self) -> None:
        # A bracket photographed once and filmed on a turntable, with a
        # datasheet. Every rule A1 to A9 has something to check here.
        frame_view = {
            **observation(VIDEO_ID, 120, {"width_px": 1920, "height_px": 1080}),
            "id": "b17d8e9f-0a1b-4c2d-9e3f-4a5b6c7d8e9f",
        }
        measurement_set = {
            **MEASUREMENT_SET,
            "observations": [*MEASUREMENT_SET["observations"], frame_view],
            "measurements": [
                *MEASUREMENT_SET["measurements"],
                single_view(TARGET_ID, VIDEO_ID, 899),
                specification(HOLE_ID, citation="Bracket datasheet, table 2", product_identifier="SB-40"),
                user_value(T1),
            ],
        }
        result = self.assert_valid(
            full_input(
                targets=[*TARGETS, target(T1, HOLE_ID), target(T2, T1)],
                detections=[
                    *DETECTIONS,
                    detection(HOLE_ID, IMAGE_ID, box=BOX),
                    detection(T1, VIDEO_ID, 0),
                    detection(T2, VIDEO_ID, 899),
                ],
                measurement_set=measurement_set,
            )
        )
        self.assertEqual(len(result.measurement_set.measurements), 5)
        restored = AnalysisResult.model_validate_json(result.model_dump_json())
        self.assertEqual(restored, result)


class A1DuplicateIdTests(IntegrityTestCase):
    def test_duplicates_within_each_top_level_collection(self) -> None:
        cases = {
            "media_inputs": build(media=[image(M1), video(M1)]),
            "targets": build(targets=[target(T1), target(T1)]),
            "detections": build(
                media=[image(M1)],
                targets=[target(T1)],
                detections=[detection(T1, M1, id=str(uid(50))), detection(T1, M1, id=str(uid(50)))],
            ),
        }
        for collection, data in cases.items():
            with self.subTest(collection=collection):
                issues = self.assert_issues(data, [("A1", collection, 1)])
                self.assertEqual(issues[0]["field"], "id")
                self.assertIn(f"{collection}[0]", issues[0]["detail"])

    def test_duplicates_across_top_level_collections(self) -> None:
        cases = (
            (build(media=[image(T1)], targets=[target(T1)]), ("A1", "targets", 0), "media_inputs[0]"),
            (
                build(media=[image(M1)], targets=[target(T1)], detections=[detection(T1, M1, id=str(T1))]),
                ("A1", "detections", 0),
                "targets[0]",
            ),
            (
                build(media=[image(M1)], targets=[target(T1)], detections=[detection(T1, M1, id=str(M1))]),
                ("A1", "detections", 0),
                "media_inputs[0]",
            ),
        )
        for data, expected, first_use in cases:
            with self.subTest(expected=expected, first_use=first_use):
                issues = self.assert_issues(data, [expected])
                self.assertIn(f"already used by {first_use}", issues[0]["detail"])

    def test_duplicates_between_top_level_and_measurement_set_collections(self) -> None:
        for collection, entity_id in (
            ("measurement_set.reference_definitions", A4_PAPER.id),
            ("measurement_set.observations", OBSERVATION_ID),
            ("measurement_set.calibrations", CALIBRATION_ID),
            ("measurement_set.measurements", UUID(MEASUREMENT_SET["measurements"][0]["id"])),
        ):
            with self.subTest(collection=collection):
                data = full_input(targets=[*TARGETS, {"id": str(entity_id), "label": "duplicate"}])
                issues = self.assert_issues(data, [("A1", collection, 0)])
                self.assertEqual((issues[0]["id"], issues[0]["value"]), (str(entity_id), str(entity_id)))
                self.assertIn("already used by targets[2]", issues[0]["detail"])

    def test_every_repeat_is_reported(self) -> None:
        issues = self.assert_issues(
            build(media=[image(M1), image(M1), document(M1)]),
            [("A1", "media_inputs", 1), ("A1", "media_inputs", 2)],
        )
        self.assertTrue(all("media_inputs[0]" in issue["detail"] for issue in issues))

    def test_duplicates_inside_the_measurement_set_remain_measurement_set_errors(self) -> None:
        repeated = {**observation(M1), "id": str(uid(60))}
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**build(media=[image(M1)], observations=[repeated, repeated]))
        errors = ctx.exception.errors()
        self.assertEqual([error["type"] for error in errors], ["measurement_set_integrity"])
        self.assertEqual([issue["rule"] for issue in errors[0]["ctx"]["issues"]], ["R1"])

    def test_references_to_a_duplicated_media_input_are_not_reported_again(self) -> None:
        # The reference is ambiguous; A1 reports the cause, and A4 is not
        # checked against either input.
        data = build(media=[image(M1), video(M1)], targets=[target(T1)], detections=[detection(T1, M1, 3)])
        self.assert_issues(data, [("A1", "media_inputs", 1)])


class A2MediaRefTests(IntegrityTestCase):
    def test_unresolved_media_refs_in_every_location(self) -> None:
        for location, path in LOCATIONS.items():
            with self.subTest(location=location):
                issues = self.assert_issues(with_ref(location, [image(M1)], UNKNOWN), [("A2", location, 0)])
                self.assertEqual((issues[0]["field"], issues[0]["value"]), (f"{path}.input_id", str(UNKNOWN)))
                self.assertIn("does not name a media input", issues[0]["detail"])

    def test_media_ref_to_another_kind_of_entity_is_unresolved(self) -> None:
        data = build(media=[image(M1)], targets=[target(T1)], detections=[detection(T1, T1)])
        self.assert_issues(data, [("A2", "detections", 0)])

    def test_resolved_media_refs_are_accepted(self) -> None:
        for location in LOCATIONS:
            with self.subTest(location=location):
                self.assert_valid(with_ref(location, [image(M1), video(M2)], M1))
                self.assert_valid(with_ref(location, [image(M1), video(M2)], M2, 5))


class A3SpecificationTests(IntegrityTestCase):
    def test_unresolved_specification_input_is_rejected(self) -> None:
        for extra in ({}, {"citation": "Datasheet"}):
            with self.subTest(extra=extra):
                data = build(targets=[target(T1)], measurements=[specification(T1, UNKNOWN, **extra)])
                issues = self.assert_issues(data, [("A3", "measurement_set.measurements", 0)])
                self.assertEqual(
                    (issues[0]["field"], issues[0]["value"]), ("provenance.input_id", str(UNKNOWN))
                )

    def test_resolved_specification_inputs_are_accepted(self) -> None:
        for media in ([document(M1)], [image(M1)], [video(M1)]):
            with self.subTest(kind=media[0]["kind"]):
                self.assert_valid(build(media=media, targets=[target(T1)], measurements=[specification(T1, M1)]))

    def test_specifications_without_input_id_need_no_media(self) -> None:
        for provenance in (
            {"citation": "Datasheet SB-40, table 2"},
            {"citation": "Catalogue", "product_identifier": "608-2RS"},
        ):
            with self.subTest(provenance=provenance):
                self.assert_valid(build(targets=[target(T1)], measurements=[specification(T1, **provenance)]))


class A4MediaKindTests(IntegrityTestCase):
    def test_image_refs_must_not_have_a_frame_index(self) -> None:
        for location, path in LOCATIONS.items():
            with self.subTest(location=location):
                self.assert_valid(with_ref(location, [image(M1)], M1))
                issues = self.assert_issues(with_ref(location, [image(M1)], M1, 0), [("A4", location, 0)])
                self.assertEqual((issues[0]["field"], issues[0]["value"]), (f"{path}.frame_index", 0))

    def test_video_refs_need_a_frame_index(self) -> None:
        for location, path in LOCATIONS.items():
            with self.subTest(location=location):
                self.assert_valid(with_ref(location, [video(M1)], M1, 0))
                issues = self.assert_issues(with_ref(location, [video(M1)], M1), [("A4", location, 0)])
                self.assertEqual((issues[0]["field"], issues[0]["value"]), (f"{path}.frame_index", None))

    def test_documents_cannot_be_referenced(self) -> None:
        for location, path in LOCATIONS.items():
            for frame_index in (None, 0):
                with self.subTest(location=location, frame_index=frame_index):
                    issues = self.assert_issues(
                        with_ref(location, [document(M1)], M1, frame_index), [("A4", location, 0)]
                    )
                    self.assertEqual(issues[0]["field"], f"{path}.input_id")
                    self.assertIn("document", issues[0]["detail"])

    def test_later_checks_are_skipped_after_a_kind_mismatch(self) -> None:
        # A frame of a still image with a wrong size: only A4 is reported.
        data = build(
            media=[image(M1, image_size={"width_px": 10, "height_px": 10})],
            observations=[observation(M1, 3)],
        )
        self.assert_issues(data, [("A4", "measurement_set.observations", 0)])


class A5FrameBoundsTests(IntegrityTestCase):
    def test_frames_within_a_known_frame_count(self) -> None:
        for location in LOCATIONS:
            for frame_index in (0, 899):
                with self.subTest(location=location, frame_index=frame_index):
                    self.assert_valid(with_ref(location, [video(M1, frame_count=900)], M1, frame_index))

    def test_frames_beyond_a_known_frame_count(self) -> None:
        for location, path in LOCATIONS.items():
            for frame_index in (900, 10_000):
                with self.subTest(location=location, frame_index=frame_index):
                    issues = self.assert_issues(
                        with_ref(location, [video(M1, frame_count=900)], M1, frame_index), [("A5", location, 0)]
                    )
                    self.assertEqual(issues[0]["field"], f"{path}.frame_index")
                    self.assertEqual(issues[0]["value"], {"frame_index": frame_index, "frame_count": 900})

    def test_single_frame_video(self) -> None:
        self.assert_valid(with_ref("detections", [video(M1, frame_count=1)], M1, 0))
        self.assert_issues(with_ref("detections", [video(M1, frame_count=1)], M1, 1), [("A5", "detections", 0)])

    def test_unknown_frame_count_allows_any_frame(self) -> None:
        for location in LOCATIONS:
            with self.subTest(location=location):
                self.assert_valid(with_ref(location, [video(M1, duration_seconds=2.0, frame_rate=30.0)], M1, 10**9))

    def test_size_is_not_compared_for_a_missing_frame(self) -> None:
        data = build(
            media=[video(M1, frame_count=10, frame_size={"width_px": 10, "height_px": 10})],
            observations=[observation(M1, 10)],
        )
        self.assert_issues(data, [("A5", "measurement_set.observations", 0)])


class A6ImageSizeTests(IntegrityTestCase):
    OTHER_SIZE = {"width_px": 600, "height_px": 620}  # IMAGE_SIZE rotated

    def test_matching_sizes_are_accepted(self) -> None:
        self.assert_valid(build(media=[image(M1, image_size=IMAGE_SIZE)], observations=[observation(M1)]))
        self.assert_valid(build(media=[video(M1, frame_size=IMAGE_SIZE)], observations=[observation(M1, 7)]))

    def test_mismatching_image_size_is_rejected(self) -> None:
        for size in (self.OTHER_SIZE, {"width_px": 621, "height_px": 600}, {"width_px": 1240, "height_px": 1200}):
            with self.subTest(size=size):
                issues = self.assert_issues(
                    build(media=[image(M1, image_size=size)], observations=[observation(M1)]),
                    [("A6", "measurement_set.observations", 0)],
                )
                self.assertEqual(issues[0]["field"], "image_size")
                self.assertEqual(issues[0]["value"], {"image_size": IMAGE_SIZE, "media_size": size, "media_index": 0})
                media_size = f"{size['width_px']}x{size['height_px']}"
                self.assertIn(
                    f"image_size 620x600 differs from image_size {media_size} of media_inputs[0]",
                    issues[0]["detail"],
                )

    def test_mismatching_frame_size_is_rejected(self) -> None:
        issues = self.assert_issues(
            build(media=[document(M2), video(M1, frame_size=self.OTHER_SIZE)], observations=[observation(M1, 7)]),
            [("A6", "measurement_set.observations", 0)],
        )
        self.assertEqual(issues[0]["value"]["media_index"], 1)
        self.assertIn("frame_size 600x620 of media_inputs[1]", issues[0]["detail"])

    def test_unknown_sizes_are_accepted(self) -> None:
        self.assert_valid(build(media=[image(M1)], observations=[observation(M1)]))
        self.assert_valid(build(media=[video(M1, frame_count=100)], observations=[observation(M1, 7)]))

    def test_only_observations_report_a_size(self) -> None:
        sized = image(M1, image_size={"width_px": 10, "height_px": 10})
        self.assert_valid(with_ref("detections", [sized], M1))
        self.assert_valid(with_ref("measurement_set.measurements", [sized], M1))


class A7MeasurementTargetTests(IntegrityTestCase):
    def test_unresolved_measurement_target_is_rejected(self) -> None:
        for unknown in (UNKNOWN, M1):  # M1 is a media input, not a target
            with self.subTest(target_id=unknown):
                data = build(
                    media=[image(M1)],
                    targets=[target(T1)],
                    measurements=[user_value(T1), user_value(unknown), user_value(T1)],
                )
                issues = self.assert_issues(data, [("A7", "measurement_set.measurements", 1)])
                self.assertEqual((issues[0]["field"], issues[0]["value"]), ("target_id", str(unknown)))

    def test_every_measurement_kind_is_checked(self) -> None:
        data = build(
            media=[image(M1), document(M2)],
            measurements=[single_view(UNKNOWN, M1), specification(UNKNOWN, M2), user_value(UNKNOWN)],
        )
        self.assert_issues(data, [("A7", "measurement_set.measurements", index) for index in range(3)])


class A8DetectionTargetTests(IntegrityTestCase):
    def test_unresolved_detection_target_is_rejected(self) -> None:
        for unknown in (UNKNOWN, M1):
            with self.subTest(target_id=unknown):
                data = build(
                    media=[image(M1)],
                    targets=[target(T1)],
                    detections=[detection(T1, M1), detection(unknown, M1)],
                )
                issues = self.assert_issues(data, [("A8", "detections", 1)])
                self.assertEqual((issues[0]["field"], issues[0]["value"]), ("target_id", str(unknown)))

    def test_several_detections_of_one_target_are_accepted(self) -> None:
        self.assert_valid(
            build(
                media=[image(M1), video(M2, frame_count=10)],
                targets=[target(T1)],
                detections=[detection(T1, M1), detection(T1, M2, 0), detection(T1, M2, 9), detection(T1, M2, 9)],
            )
        )


class A9ParentTests(IntegrityTestCase):
    def test_valid_hierarchies(self) -> None:
        self.assert_valid(
            build(
                targets=[
                    target(T3, T2),  # children may come before their parents
                    target(T1),
                    target(T2, T1),
                    target(T4, T1),
                    target(uid(5)),
                    target(uid(6), uid(5)),
                ]
            )
        )

    def test_missing_parent(self) -> None:
        issues = self.assert_issues(build(targets=[target(T1), target(T2, UNKNOWN)]), [("A9", "targets", 1)])
        self.assertEqual((issues[0]["field"], issues[0]["value"]), ("parent_id", str(UNKNOWN)))
        self.assertIn("does not name a target", issues[0]["detail"])

    def test_parent_must_be_a_target(self) -> None:
        self.assert_issues(build(media=[image(M1)], targets=[target(T1, M1)]), [("A9", "targets", 0)])

    def test_self_parent(self) -> None:
        issues = self.assert_issues(build(targets=[target(T2), target(T1, T1)]), [("A9", "targets", 1)])
        self.assertIn("is its own parent", issues[0]["detail"])
        self.assertEqual(issues[0]["value"], str(T1))

    def test_direct_cycle_is_reported_once(self) -> None:
        issues = self.assert_issues(build(targets=[target(T1, T2), target(T2, T1)]), [("A9", "targets", 0)])
        self.assertEqual(issues[0]["value"], [str(T1), str(T2)])
        self.assertIn("cycle of 2 targets: targets[0] -> targets[1] -> targets[0]", issues[0]["detail"])

    def test_longer_cycle_starts_at_its_first_target(self) -> None:
        # T1 -> T2 -> T3 -> T1, listed as T3, T1, T2.
        issues = self.assert_issues(
            build(targets=[target(T3, T1), target(T1, T2), target(T2, T3)]), [("A9", "targets", 0)]
        )
        self.assertEqual(issues[0]["value"], [str(T3), str(T1), str(T2)])
        self.assertIn("targets[0] -> targets[1] -> targets[2] -> targets[0]", issues[0]["detail"])

    def test_branch_into_a_cycle_reports_only_the_cycle(self) -> None:
        targets = [target(T4, T1), target(uid(5), T4), target(T1, T2), target(T2, T1)]
        issues = self.assert_issues(build(targets=targets), [("A9", "targets", 2)])
        self.assertEqual(issues[0]["value"], [str(T1), str(T2)])

    def test_cycle_entered_from_a_branch_is_reported_at_its_first_target(self) -> None:
        # The walk from targets[0] enters the cycle T1 -> T2 -> T3 at T3
        # (targets[3]); the issue still belongs to T1, the cycle's first target.
        targets = [target(T4, T3), target(T1, T2), target(T2, T3), target(T3, T1)]
        issues = self.assert_issues(build(targets=targets), [("A9", "targets", 1)])
        self.assertEqual(issues[0]["value"], [str(T1), str(T2), str(T3)])
        self.assertIn("targets[1] -> targets[2] -> targets[3] -> targets[1]", issues[0]["detail"])

    def test_separate_cycles_are_reported_separately(self) -> None:
        targets = [target(T1, T2), target(T2, T1), target(T3, T4), target(T4, T3), target(uid(5), uid(5))]
        self.assert_issues(build(targets=targets), [("A9", "targets", 0), ("A9", "targets", 2), ("A9", "targets", 4)])

    def test_deep_hierarchies_need_no_recursion(self) -> None:
        depth = sys.getrecursionlimit() * 5
        chain = [target(uid(100)), *(target(uid(100 + n), uid(99 + n)) for n in range(1, depth))]
        self.assert_valid(build(targets=chain))
        cycle = [target(uid(100), uid(99 + depth)), *chain[1:]]
        issues = self.assert_issues(build(targets=cycle), [("A9", "targets", 0)])
        self.assertEqual(len(issues[0]["value"]), depth)

    def test_links_through_a_duplicated_target_are_not_followed(self) -> None:
        data = build(targets=[target(T1, T2), target(T2), target(T2, T1)])
        self.assert_issues(data, [("A1", "targets", 2)])


class ErrorReportingTests(IntegrityTestCase):
    def problem_data(self) -> dict[str, Any]:
        def numbered(entries: list[dict[str, Any]], first: int) -> list[dict[str, Any]]:
            # Explicit IDs, so that validating the same data twice gives the same issues.
            return [{**entry, "id": str(uid(first + n))} for n, entry in enumerate(entries)]

        return build(
            media=[image(M1, image_size={"width_px": 10, "height_px": 10}), video(M2, frame_count=5), image(M1)],
            targets=[target(T1), target(T2, T3), target(T3, T2), target(T4, UNKNOWN), target(M2)],
            detections=numbered(
                [detection(UNKNOWN, M1), detection(T1, M3), detection(T1, M2), detection(T1, M2, 5)], 200
            ),
            observations=numbered([observation(M2, 1), observation(M3)], 300),
            measurements=numbered([single_view(UNKNOWN, M2, 0), specification(T1, UNKNOWN), user_value(T1)], 400),
        )

    def problem_error(self) -> PydanticValidationError:
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**self.problem_data())
        return ctx.exception

    EXPECTED = [
        ("A1", "media_inputs", 2),
        ("A1", "targets", 4),
        ("A2", "detections", 1),
        ("A2", "measurement_set.observations", 1),
        ("A3", "measurement_set.measurements", 1),
        ("A4", "detections", 2),
        ("A5", "detections", 3),
        ("A7", "measurement_set.measurements", 0),
        ("A8", "detections", 0),
        ("A9", "targets", 1),
        ("A9", "targets", 3),
    ]

    def test_all_issues_reported_together_in_order(self) -> None:
        self.assertEqual(rules(self.problem_error()), self.EXPECTED)

    def test_ordering_is_deterministic(self) -> None:
        first = integrity_issues(self.problem_error())
        second = integrity_issues(self.problem_error())
        self.assertEqual(json.dumps(first), json.dumps(second))
        order = [(int(i["rule"][1:]), i["collection"], i["index"]) for i in first]
        collections = [
            "media_inputs",
            "targets",
            "detections",
            "measurement_set.reference_definitions",
            "measurement_set.observations",
            "measurement_set.calibrations",
            "measurement_set.measurements",
            "operations",
            "candidates",
            "review_requests",
            "reviews",
        ]
        self.assertEqual(order, sorted(order, key=lambda key: (key[0], collections.index(key[1]), key[2])))

    def test_single_structured_error(self) -> None:
        error = self.problem_error()
        self.assertEqual(error_types(error), {"analysis_result_integrity"})
        details = error.errors()[0]
        self.assertEqual(details["loc"], ())
        self.assertEqual(details["ctx"]["count"], len(self.EXPECTED))
        self.assertIn(f"{len(self.EXPECTED)} integrity issue(s)", details["msg"])
        for issue in details["ctx"]["issues"]:
            self.assertEqual(set(issue), {"rule", "collection", "index", "id", "field", "value", "detail"})
            self.assertIsInstance(issue["id"], str)
            UUID(issue["id"])
            self.assertTrue(issue["detail"])

    def test_error_is_json_serializable(self) -> None:
        error = self.problem_error()
        data = json.loads(error.json())
        self.assertEqual(data[0]["type"], "analysis_result_integrity")
        self.assertEqual(len(data[0]["ctx"]["issues"]), len(self.EXPECTED))

        def plain(value: Any) -> bool:
            if isinstance(value, dict):
                return all(isinstance(key, str) and plain(item) for key, item in value.items())
            if isinstance(value, list):
                return all(plain(item) for item in value)
            return value is None or isinstance(value, (str, int, float, bool))

        self.assertTrue(plain(error.errors()[0]["ctx"]))
        self.assertEqual(json.loads(json.dumps(error.errors()[0]["ctx"]["issues"])), integrity_issues(error))


class MeasurementSetErrorTests(unittest.TestCase):
    def test_measurement_set_errors_come_first_and_are_unchanged(self) -> None:
        dangling = {**MEASUREMENT_SET, "reference_definitions": []}
        with self.assertRaises(PydanticValidationError) as direct:
            MeasurementSet.model_validate(dangling)
        # The result also breaks A7 and A8, which are not checked while the
        # nested measurement set is invalid.
        with self.assertRaises(PydanticValidationError) as nested:
            AnalysisResult(**result_input(measurement_set=dangling, detections=[detection(UNKNOWN, UNKNOWN)]))
        errors = nested.exception.errors()
        self.assertEqual([error["type"] for error in errors], ["measurement_set_integrity"])
        self.assertEqual(errors[0]["loc"], ("measurement_set",))
        self.assertEqual(errors[0]["ctx"], direct.exception.errors()[0]["ctx"])

    def test_invalid_nested_entries_come_first(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            AnalysisResult(**result_input(targets=[{"label": ""}], detections=[detection(UNKNOWN, UNKNOWN)]))
        self.assertEqual(error_types(ctx.exception), {"string_too_short"})


class IntegrityRevalidationTests(unittest.TestCase):
    def test_copy_that_breaks_a_rule_is_rejected_when_validated_again(self) -> None:
        result = AnalysisResult(**full_input())
        for update, expected in (
            ({"targets": ()}, {"A7", "A8"}),
            ({"media_inputs": ()}, {"A2", "A3"}),
            ({"detections": (*result.detections, result.detections[0])}, {"A1"}),
        ):
            with self.subTest(update=sorted(update)):
                copy = result.model_copy(update=update)
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisResult.model_validate(copy)
                self.assertEqual({issue["rule"] for issue in integrity_issues(ctx.exception)}, expected)

    def test_copy_that_breaks_a_rule_is_rejected_inside_another_contract(self) -> None:
        class ResultEnvelope(ContractModel):
            result: AnalysisResult

        copy = AnalysisResult(**full_input()).model_copy(update={"targets": ()})
        with self.assertRaises(PydanticValidationError) as ctx:
            ResultEnvelope(result=copy)
        self.assertEqual(ctx.exception.errors()[0]["type"], "analysis_result_integrity")
        self.assertEqual(ctx.exception.errors()[0]["loc"], ("result",))

    def test_changed_nested_copies_are_checked_against_the_rest(self) -> None:
        result = AnalysisResult(**full_input())
        image_input, video_input, _document = result.media_inputs
        cases = (
            (
                {"detections": (result.detections[0].model_copy(update={"target_id": UNKNOWN}),)},
                [("A8", "detections", 0)],
            ),
            (
                {"media_inputs": (image_input.model_copy(update={"id": UNKNOWN}), video_input, _document)},
                [("A2", "detections", 0), ("A2", "measurement_set.observations", 0)],
            ),
            (
                {
                    "detections": (
                        result.detections[1].model_copy(
                            update={"media": result.detections[1].media.model_copy(update={"frame_index": 900})}
                        ),
                    )
                },
                [("A5", "detections", 0)],
            ),
            (
                {"targets": (result.targets[0].model_copy(update={"parent_id": HOLE_ID}), result.targets[1])},
                [("A9", "targets", 0)],
            ),
        )
        for update, expected in cases:
            with self.subTest(expected=expected):
                with self.assertRaises(PydanticValidationError) as ctx:
                    AnalysisResult(**full_input(**update))
                self.assertEqual(rules(ctx.exception), expected)


class ModuleBoundaryTests(unittest.TestCase):
    def test_analysis_module_loads_no_heavy_or_network_libraries(self) -> None:
        script = (
            "import sys\n"
            "import shapein3d.contracts.analysis\n"
            "banned = {'numpy', 'cv2', 'fastapi', 'starlette', 'requests', 'httpx', 'urllib3', 'aiohttp'}\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in banned\n"
            "                or m in {'urllib.request', 'http.client'})\n"
            "assert not loaded, loaded\n"
        )
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
