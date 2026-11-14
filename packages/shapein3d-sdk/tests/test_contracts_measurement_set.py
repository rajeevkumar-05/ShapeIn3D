import json
import subprocess
import sys
import unittest
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError as PydanticValidationError

import shapein3d.contracts as contracts
from shapein3d.contracts import (
    A4_PAPER,
    ID1_CARD,
    ContractModel,
    MarkerReference,
    Measurement,
    MeasurementMethod,
    MeasurementSet,
    PlaneHomography,
    Point2D,
    RectangleReference,
    ReferenceKind,
    ReferenceObservation,
    UserInputProvenance,
)
from shapein3d.contracts._exact import quadrilateral_turn_direction

IMAGE_ID = UUID("0f8fad5b-d9cb-469f-a165-70867728950e")
OTHER_IMAGE_ID = UUID("1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d")
VIDEO_ID = UUID("2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6e")
TARGET_ID = UUID("7d9b3c1e-0a4f-4e8b-9c2d-1f6a5b4c3d2e")
IMAGE_SIZE = {"width_px": 620, "height_px": 600}

# A4 sheet seen front-on: plane (X, Y) in mm maps to image (2X + 10, 590 - 2Y).
FRONT_CORNERS = ((10.0, 590.0), (604.0, 590.0), (604.0, 170.0), (10.0, 170.0))
FRONT_H = ((0.5, 0.0, -5.0), (0.0, -0.5, 295.0), (0.0, 0.0, 1.0))

# The same sheet seen from its back face (or mirrored): image (604 - 2X, 590 - 2Y).
BACK_CORNERS = ((604.0, 590.0), (10.0, 590.0), (10.0, 170.0), (604.0, 170.0))
BACK_H = ((-0.5, 0.0, 302.0), (0.0, -0.5, 295.0), (0.0, 0.0, 1.0))

# Marker of side 50 mm centered at image (300, 300), scale 2 px/mm, front-on.
MARKER_CORNERS = ((250.0, 350.0), (350.0, 350.0), (350.0, 250.0), (250.0, 250.0))
MARKER_H = ((0.5, 0.0, -150.0), (0.0, -0.5, 150.0), (0.0, 0.0, 1.0))

MARKER = MarkerReference(
    id=UUID("4e6f8a0b-2c4d-4e6f-8a0b-2c4d6e8f0a1b"),
    kind="fiducial_marker",
    unit="mm",
    size_status="user_provided",
    dictionary="aruco_4x4_50",
    marker_id=7,
    side_length=50.0,
)


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


def integrity_issues(error: PydanticValidationError) -> list[dict[str, Any]]:
    """Return the issues of the single measurement_set_integrity error."""
    errors = error.errors()
    assert len(errors) == 1 and errors[0]["type"] == "measurement_set_integrity", errors
    return errors[0]["ctx"]["issues"]


def rules(error: PydanticValidationError) -> list[tuple[str, str, int]]:
    return [(issue["rule"], issue["collection"], issue["index"]) for issue in integrity_issues(error)]


def observation(
    reference_id: UUID = A4_PAPER.id,
    corners: tuple[tuple[float, float], ...] = FRONT_CORNERS,
    input_id: UUID = IMAGE_ID,
    frame_index: int | None = None,
    image_size: dict[str, int] | None = None,
    **overrides: Any,
) -> ReferenceObservation:
    return ReferenceObservation(
        reference_id=reference_id,
        media={"input_id": input_id, "frame_index": frame_index},
        image_size=image_size or IMAGE_SIZE,
        image_corners=[{"x": x, "y": y} for x, y in corners],
        **overrides,
    )


def homography(observation_id: UUID, matrix: Any = FRONT_H, **overrides: Any) -> PlaneHomography:
    return PlaneHomography(
        kind="plane_homography", observation_id=observation_id, image_to_plane=matrix, **overrides
    )


def scaled(matrix: Any, k: float) -> tuple[tuple[float, ...], ...]:
    return tuple(tuple(k * value for value in row) for row in matrix)


def planar_measurement(*calibration_ids: UUID, **overrides: Any) -> Measurement:
    data: dict[str, Any] = {
        "target_id": TARGET_ID,
        "dimension": "length",
        "value": 120.0,
        "unit": "mm",
        "status": "estimated",
        "provenance": {"method": "planar_reference", "calibration_ids": list(calibration_ids)},
    }
    data.update(overrides)
    return Measurement(**data)


def measurement(provenance: dict[str, Any], status: str, **overrides: Any) -> Measurement:
    data: dict[str, Any] = {
        "target_id": TARGET_ID,
        "dimension": "width",
        "value": 80.0,
        "unit": "cm",
        "status": status,
        "provenance": provenance,
    }
    data.update(overrides)
    return Measurement(**data)


def valid_set() -> MeasurementSet:
    a4_view = observation()
    h = homography(a4_view.id)
    return MeasurementSet(
        reference_definitions=(A4_PAPER,),
        observations=(a4_view,),
        calibrations=(h,),
        measurements=(planar_measurement(h.id),),
    )


class ValidSetTests(unittest.TestCase):
    def test_empty_set(self) -> None:
        empty = MeasurementSet()
        for field in ("reference_definitions", "observations", "calibrations", "measurements"):
            with self.subTest(field=field):
                self.assertEqual(getattr(empty, field), ())

    def test_simple_planar_set(self) -> None:
        measurement_set = valid_set()
        self.assertEqual(len(measurement_set.calibrations), 1)
        self.assertIs(measurement_set.measurements[0].method, MeasurementMethod.PLANAR_REFERENCE)

    def test_every_provenance_type(self) -> None:
        view = observation()
        h = homography(view.id)
        measurements = (
            measurement(
                {"method": "single_view_estimate", "media": {"input_id": str(IMAGE_ID)}}, "estimated"
            ),
            planar_measurement(h.id),
            measurement({"method": "user_input"}, "user_provided"),
            measurement({"method": "physical_measurement", "instrument": "tape"}, "verified"),
            measurement({"method": "specification", "citation": "Datasheet"}, "nominal"),
        )
        measurement_set = MeasurementSet(
            reference_definitions=(A4_PAPER,), observations=(view,), calibrations=(h,), measurements=measurements
        )
        self.assertEqual(
            [m.method.value for m in measurement_set.measurements],
            ["single_view_estimate", "planar_reference", "user_input", "physical_measurement", "specification"],
        )

    def test_measurements_without_references(self) -> None:
        user_only = MeasurementSet(measurements=(measurement({"method": "user_input"}, "user_provided"),))
        self.assertEqual(user_only.reference_definitions, ())

    def test_many_references_observations_and_calibrations(self) -> None:
        a4_image = observation()
        a4_other_image = observation(input_id=OTHER_IMAGE_ID)
        a4_frame_0 = observation(input_id=VIDEO_ID, frame_index=0)
        a4_frame_30 = observation(input_id=VIDEO_ID, frame_index=30)
        a4_same_frame_again = observation(
            input_id=VIDEO_ID, frame_index=30, producer={"name": "second-detector"}
        )
        marker_view = observation(reference_id=MARKER.id, corners=MARKER_CORNERS)
        h1 = homography(a4_image.id, producer={"name": "fit-a"})
        h2 = homography(a4_image.id, scaled(FRONT_H, -2.0), producer={"name": "fit-b"})
        h3 = homography(a4_frame_30.id)
        h4 = homography(marker_view.id, MARKER_H)
        measurement_set = MeasurementSet(
            reference_definitions=(A4_PAPER, MARKER),
            observations=(a4_image, a4_other_image, a4_frame_0, a4_frame_30, a4_same_frame_again, marker_view),
            calibrations=(h1, h2, h3, h4),
            measurements=(planar_measurement(h1.id, h3.id, h4.id), planar_measurement(h2.id)),
        )
        self.assertEqual(len(measurement_set.observations), 6)

    def test_two_definitions_of_the_same_marker_id(self) -> None:
        larger_print = MARKER.model_copy(update={"id": uuid4(), "side_length": 100.0})
        larger_print = MarkerReference.model_validate(larger_print.model_dump())
        measurement_set = MeasurementSet(reference_definitions=(MARKER, larger_print))
        self.assertEqual(len(measurement_set.reference_definitions), 2)

    def test_unused_entities_are_valid(self) -> None:
        view = observation()
        measurement_set = MeasurementSet(
            reference_definitions=(A4_PAPER, ID1_CARD, MARKER),
            observations=(view,),
            calibrations=(homography(view.id),),
        )
        self.assertEqual(len(measurement_set.reference_definitions), 3)

    def test_preset_definition_with_several_observations(self) -> None:
        views = (observation(), observation(input_id=OTHER_IMAGE_ID))
        measurement_set = MeasurementSet(reference_definitions=(A4_PAPER,), observations=views)
        self.assertEqual(measurement_set.reference_definitions[0], A4_PAPER)

    def test_target_id_may_equal_a_set_id(self) -> None:
        # Measuring a printed marker to verify its size targets that reference.
        verified_size = measurement(
            {"method": "physical_measurement"}, "verified", target_id=MARKER.id, value=5.0
        )
        measurement_set = MeasurementSet(reference_definitions=(MARKER,), measurements=(verified_size,))
        self.assertEqual(measurement_set.measurements[0].target_id, MARKER.id)

    def test_planar_height_measurement_is_not_restricted(self) -> None:
        view = observation()
        h = homography(view.id)
        height = planar_measurement(h.id, dimension="height")
        self.assertEqual(
            MeasurementSet(
                reference_definitions=(A4_PAPER,), observations=(view,), calibrations=(h,), measurements=(height,)
            ).measurements[0].dimension.value,
            "height",
        )

    def test_same_input_with_and_without_frame_index_is_accepted(self) -> None:
        # Deferred to the contract that knows the input type (S4).
        views = (observation(), observation(frame_index=3))
        self.assertEqual(len(MeasurementSet(reference_definitions=(A4_PAPER,), observations=views).observations), 2)

    def test_lists_become_tuples(self) -> None:
        view = observation()
        measurement_set = MeasurementSet(reference_definitions=[A4_PAPER], observations=[view])
        self.assertIsInstance(measurement_set.reference_definitions, tuple)
        self.assertIsInstance(measurement_set.observations, tuple)


class DuplicateIdTests(unittest.TestCase):
    def test_duplicates_within_each_collection(self) -> None:
        view = observation()
        h = homography(view.id)
        m = planar_measurement(h.id)
        cases = {
            "reference_definitions": dict(reference_definitions=(A4_PAPER, A4_PAPER)),
            "observations": dict(reference_definitions=(A4_PAPER,), observations=(view, view)),
            "calibrations": dict(reference_definitions=(A4_PAPER,), observations=(view,), calibrations=(h, h)),
            "measurements": dict(
                reference_definitions=(A4_PAPER,), observations=(view,), calibrations=(h,), measurements=(m, m)
            ),
        }
        for collection, kwargs in cases.items():
            with self.subTest(collection=collection):
                with self.assertRaises(PydanticValidationError) as ctx:
                    MeasurementSet(**kwargs)
                self.assertEqual(rules(ctx.exception), [("R1", collection, 1)])

    def test_duplicates_across_collections(self) -> None:
        shared = uuid4()
        definition = RectangleReference(
            id=shared, kind="rectangle", unit="mm", size_status="verified", long_side=100.0, short_side=50.0
        )
        view = observation(reference_id=shared, id=shared)
        with self.assertRaises(PydanticValidationError) as ctx:
            MeasurementSet(reference_definitions=(definition,), observations=(view,))
        issues = integrity_issues(ctx.exception)
        self.assertEqual([(i["rule"], i["collection"], i["index"]) for i in issues], [("R1", "observations", 0)])
        self.assertIn("reference_definitions[0]", issues[0]["detail"])

    def test_every_pair_of_collection_types(self) -> None:
        view = observation()
        h = homography(view.id)
        m = planar_measurement(h.id)
        entities = {
            "reference_definitions": A4_PAPER,
            "observations": view,
            "calibrations": h,
            "measurements": m,
        }
        order = list(entities)
        for first in order:
            for second in order[order.index(first) + 1 :]:
                copy = entities[second].model_copy(update={"id": entities[first].id})
                kwargs = {
                    "reference_definitions": (A4_PAPER,),
                    "observations": (view,),
                    "calibrations": (h,),
                    "measurements": (m,),
                }
                kwargs[second] = (*kwargs[second], copy)
                with self.subTest(first=first, second=second):
                    with self.assertRaises(PydanticValidationError) as ctx:
                        MeasurementSet(**kwargs)
                    self.assertIn(("R1", second, 1), rules(ctx.exception))

    def test_duplicate_observation_id_skips_geometry_checks(self) -> None:
        view = observation()
        other = observation(input_id=OTHER_IMAGE_ID, id=view.id)
        h = homography(view.id, scaled(BACK_H, 1.0))  # would fail R6 against view
        with self.assertRaises(PydanticValidationError) as ctx:
            MeasurementSet(reference_definitions=(A4_PAPER,), observations=(view, other), calibrations=(h,))
        self.assertEqual(rules(ctx.exception), [("R1", "observations", 1)])


class MissingLinkTests(unittest.TestCase):
    def test_missing_reference_definition(self) -> None:
        view = observation(reference_id=MARKER.id)
        with self.assertRaises(PydanticValidationError) as ctx:
            MeasurementSet(reference_definitions=(A4_PAPER,), observations=(view,))
        issue = integrity_issues(ctx.exception)[0]
        self.assertEqual(
            (issue["rule"], issue["collection"], issue["index"], issue["id"], issue["field"], issue["value"]),
            ("R2", "observations", 0, str(view.id), "reference_id", str(MARKER.id)),
        )

    def test_missing_observation(self) -> None:
        missing = uuid4()
        h = homography(missing)
        with self.assertRaises(PydanticValidationError) as ctx:
            MeasurementSet(calibrations=(h,))
        issues = integrity_issues(ctx.exception)
        self.assertEqual(len(issues), 1)
        self.assertEqual(
            (issues[0]["rule"], issues[0]["field"], issues[0]["value"]),
            ("R3", "observation_id", str(missing)),
        )

    def test_missing_calibrations(self) -> None:
        view = observation()
        h = homography(view.id)
        first_missing, second_missing = uuid4(), uuid4()
        m = planar_measurement(first_missing, h.id, second_missing)
        with self.assertRaises(PydanticValidationError) as ctx:
            MeasurementSet(reference_definitions=(A4_PAPER,), observations=(view,), calibrations=(h,), measurements=(m,))
        issues = integrity_issues(ctx.exception)
        self.assertEqual([i["rule"] for i in issues], ["R7", "R7"])
        self.assertEqual([i["value"] for i in issues], [str(first_missing), str(second_missing)])
        self.assertEqual(issues[0]["field"], "provenance.calibration_ids")

    def test_homography_is_still_checked_when_reference_is_missing(self) -> None:
        view = observation(reference_id=MARKER.id)
        h = homography(view.id, BACK_H)  # wrong correspondence for view
        with self.assertRaises(PydanticValidationError) as ctx:
            MeasurementSet(observations=(view,), calibrations=(h,))
        self.assertEqual(rules(ctx.exception), [("R2", "observations", 0), ("R6", "calibrations", 0)])


class HomographyConsistencyTests(unittest.TestCase):
    def check(self, corners: Any, matrix: Any) -> MeasurementSet:
        view = observation(corners=corners)
        return MeasurementSet(
            reference_definitions=(A4_PAPER,), observations=(view,), calibrations=(homography(view.id, matrix),)
        )

    def test_correct_front_and_back_views_are_accepted(self) -> None:
        for name, corners, matrix in (("front", FRONT_CORNERS, FRONT_H), ("back", BACK_CORNERS, BACK_H)):
            with self.subTest(view=name):
                self.check(corners, matrix)

    def test_positive_and_negative_scales_are_accepted(self) -> None:
        for k in (1.0, 3.5, -1.0, -0.25):
            for name, corners, matrix in (("front", FRONT_CORNERS, FRONT_H), ("back", BACK_CORNERS, BACK_H)):
                with self.subTest(view=name, k=k):
                    self.check(corners, scaled(matrix, k))

    def test_extreme_scales_are_accepted(self) -> None:
        for k in (1e-150, 1e-100, 1e100, 1e150, -1e-150, -1e150):
            with self.subTest(k=k):
                self.check(FRONT_CORNERS, scaled(FRONT_H, k))

    def test_perspective_homography_is_accepted(self) -> None:
        perspective = ((0.5, 0.0, -5.0), (0.0, -0.5, 295.0), (0.0001, 0.0, 1.0))
        self.check(FRONT_CORNERS, perspective)

    def test_wrong_corner_correspondence_is_rejected(self) -> None:
        for name, corners, matrix in (("front corners, back fit", FRONT_CORNERS, BACK_H), ("back corners, front fit", BACK_CORNERS, FRONT_H)):
            for k in (1.0, -1.0):
                with self.subTest(case=name, k=k):
                    with self.assertRaises(PydanticValidationError) as ctx:
                        self.check(corners, scaled(matrix, k))
                    issue = integrity_issues(ctx.exception)[0]
                    self.assertEqual(issue["rule"], "R6")
                    self.assertEqual(set(issue["value"]), {"det_sign", "w_sign", "image_turn"})

    def test_w_zero_at_corners_is_rejected(self) -> None:
        # w = x - 10 is zero at corners 0 and 3 (x = 10).
        matrix = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, -10.0))
        with self.assertRaises(PydanticValidationError) as ctx:
            self.check(FRONT_CORNERS, matrix)
        issues = integrity_issues(ctx.exception)
        self.assertEqual([(i["rule"], i["value"]) for i in issues], [("R4", [0, 3])])

    def test_w_sign_change_is_rejected(self) -> None:
        # w = x - 300 is negative at x = 10 and positive at x = 604.
        matrix = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, -300.0))
        with self.assertRaises(PydanticValidationError) as ctx:
            self.check(FRONT_CORNERS, matrix)
        issues = integrity_issues(ctx.exception)
        self.assertEqual([(i["rule"], i["value"]) for i in issues], [("R5", [-1, 1, 1, -1])])

    def test_every_reference_kind_lists_plane_corners_counterclockwise(self) -> None:
        # R6 relies on this documented convention. A new reference kind must
        # be added here, with its documented corner order, before R6 applies.
        L, S, s = 297.0, 210.0, 50.0
        documented = {
            ReferenceKind.RECTANGLE: ((0.0, 0.0), (L, 0.0), (L, S), (0.0, S)),
            ReferenceKind.FIDUCIAL_MARKER: ((-s / 2, -s / 2), (s / 2, -s / 2), (s / 2, s / 2), (-s / 2, s / 2)),
        }
        self.assertEqual(set(documented), set(ReferenceKind))
        for kind, corners in documented.items():
            with self.subTest(kind=kind.value):
                self.assertEqual(quadrilateral_turn_direction(corners), 1)

    def test_marker_homography(self) -> None:
        view = observation(reference_id=MARKER.id, corners=MARKER_CORNERS)
        MeasurementSet(reference_definitions=(MARKER,), observations=(view,), calibrations=(homography(view.id, MARKER_H),))


class ImageSizeConsistencyTests(unittest.TestCase):
    def test_conflicting_sizes_for_the_same_image(self) -> None:
        first = observation()
        second = observation(reference_id=MARKER.id, corners=MARKER_CORNERS, image_size={"width_px": 640, "height_px": 600})
        with self.assertRaises(PydanticValidationError) as ctx:
            MeasurementSet(reference_definitions=(A4_PAPER, MARKER), observations=(first, second))
        issue = integrity_issues(ctx.exception)[0]
        self.assertEqual((issue["rule"], issue["collection"], issue["index"]), ("R8", "observations", 1))
        self.assertEqual(issue["value"]["first_index"], 0)
        self.assertEqual(issue["value"]["conflicts_with"], IMAGE_SIZE)

    def test_conflicting_sizes_for_the_same_frame(self) -> None:
        views = (
            observation(input_id=VIDEO_ID, frame_index=5),
            observation(input_id=VIDEO_ID, frame_index=5, image_size={"width_px": 1920, "height_px": 1080}),
        )
        with self.assertRaises(PydanticValidationError) as ctx:
            MeasurementSet(reference_definitions=(A4_PAPER,), observations=views)
        self.assertEqual(rules(ctx.exception), [("R8", "observations", 1)])

    def test_different_sizes_for_different_frames_or_inputs(self) -> None:
        other_size = {"width_px": 1920, "height_px": 1080}
        views = (
            observation(input_id=VIDEO_ID, frame_index=5),
            observation(input_id=VIDEO_ID, frame_index=6, image_size=other_size),
            observation(input_id=OTHER_IMAGE_ID, image_size=other_size),
        )
        MeasurementSet(reference_definitions=(A4_PAPER,), observations=views)

    def test_same_size_for_the_same_image(self) -> None:
        views = (observation(), observation(reference_id=MARKER.id, corners=MARKER_CORNERS))
        MeasurementSet(reference_definitions=(A4_PAPER, MARKER), observations=views)


class ErrorReportingTests(unittest.TestCase):
    def problem_set(self) -> PydanticValidationError:
        view = observation(reference_id=MARKER.id)
        resized = observation(image_size={"width_px": 1, "height_px": 1})
        h_missing = homography(uuid4())
        h_wrong = homography(view.id, BACK_H)
        m = planar_measurement(uuid4())
        with self.assertRaises(PydanticValidationError) as ctx:
            MeasurementSet(
                reference_definitions=(A4_PAPER, A4_PAPER),
                observations=(view, resized),
                calibrations=(h_missing, h_wrong),
                measurements=(m,),
            )
        return ctx.exception

    def test_all_issues_reported_in_deterministic_order(self) -> None:
        expected = [
            ("R1", "reference_definitions", 1),
            ("R2", "observations", 0),
            ("R3", "calibrations", 0),
            ("R6", "calibrations", 1),
            ("R7", "measurements", 0),
            ("R8", "observations", 1),
        ]
        self.assertEqual(rules(self.problem_set()), expected)
        self.assertEqual(rules(self.problem_set()), expected)

    def test_single_structured_error(self) -> None:
        error = self.problem_set()
        self.assertEqual(error_types(error), {"measurement_set_integrity"})
        details = error.errors()[0]
        self.assertEqual(details["ctx"]["count"], 6)
        self.assertIn("6 integrity issue(s)", details["msg"])
        for issue in details["ctx"]["issues"]:
            self.assertEqual(set(issue), {"rule", "collection", "index", "id", "field", "value", "detail"})
            self.assertTrue(issue["detail"])

    def test_error_is_json_serializable(self) -> None:
        error = self.problem_set()
        data = json.loads(error.json())
        self.assertEqual(data[0]["type"], "measurement_set_integrity")
        self.assertEqual(len(data[0]["ctx"]["issues"]), 6)


class NestedRevalidationTests(unittest.TestCase):
    """S9: instances changed with model_copy are validated when nested."""

    def test_contract_model_revalidates_instances(self) -> None:
        self.assertEqual(ContractModel.model_config["revalidate_instances"], "always")

    def test_model_copy_itself_does_not_validate(self) -> None:
        copy = valid_set().measurements[0].model_copy(update={"value": -1.0})
        self.assertEqual(copy.value, -1.0)

    def test_invalid_copies_are_rejected_inside_a_set(self) -> None:
        view = observation()
        h = homography(view.id)
        m = planar_measurement(h.id)
        cases = {
            "measurement value": dict(measurements=(m.model_copy(update={"value": -1.0}),)),
            "measurement status": dict(measurements=(m.model_copy(update={"status": "verified"}),)),
            "nested provenance": dict(
                measurements=(
                    measurement({"method": "user_input"}, "user_provided").model_copy(
                        update={"provenance": UserInputProvenance(method="user_input").model_copy(update={"note": " "})}
                    ),
                )
            ),
            "observation corners": dict(
                observations=(view.model_copy(update={"image_corners": view.image_corners[:1] * 4}),)
            ),
            "modified preset": dict(reference_definitions=(A4_PAPER.model_copy(update={"long_side": 300.0}),)),
            "singular homography": dict(
                calibrations=(h.model_copy(update={"image_to_plane": ((0.0, 0.0, 0.0),) * 3}),)
            ),
            "point coordinate": dict(
                observations=(
                    view.model_copy(
                        update={"image_corners": (Point2D(x=10.0, y=590.0).model_copy(update={"x": float("nan")}),) + view.image_corners[1:]}
                    ),
                )
            ),
        }
        for name, kwargs in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    MeasurementSet(**kwargs)
                self.assertNotIn("measurement_set_integrity", error_types(ctx.exception))

    def test_model_validate_rejects_an_invalid_copy(self) -> None:
        copy = valid_set().measurements[0].model_copy(update={"value": -1.0})
        with self.assertRaises(PydanticValidationError):
            Measurement.model_validate(copy)

    def test_valid_instances_are_kept_equal(self) -> None:
        view = observation()
        h = homography(view.id)
        m = planar_measurement(h.id)
        measurement_set = MeasurementSet(
            reference_definitions=(A4_PAPER,), observations=(view,), calibrations=(h,), measurements=(m,)
        )
        self.assertEqual(measurement_set.reference_definitions[0], A4_PAPER)
        self.assertEqual(measurement_set.observations[0], view)
        self.assertEqual(measurement_set.calibrations[0], h)
        self.assertEqual(measurement_set.measurements[0], m)
        self.assertEqual(measurement_set.measurements[0].id, m.id)


class ImmutabilityAndOrderTests(unittest.TestCase):
    def test_fields_cannot_be_reassigned(self) -> None:
        measurement_set = valid_set()
        for field in ("reference_definitions", "observations", "calibrations", "measurements"):
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError):
                    setattr(measurement_set, field, ())

    def test_collections_are_immutable_tuples(self) -> None:
        measurement_set = valid_set()
        with self.assertRaises(TypeError):
            measurement_set.observations[0] = observation()  # type: ignore[index]

    def test_sets_are_hashable(self) -> None:
        measurement_set = valid_set()
        self.assertEqual(hash(measurement_set), hash(MeasurementSet.model_validate_json(measurement_set.model_dump_json())))

    def test_collection_order_affects_equality(self) -> None:
        first, second = observation(), observation(input_id=OTHER_IMAGE_ID)
        forward = MeasurementSet(reference_definitions=(A4_PAPER,), observations=(first, second))
        backward = MeasurementSet(reference_definitions=(A4_PAPER,), observations=(second, first))
        self.assertNotEqual(forward, backward)

    def test_unknown_fields_are_rejected(self) -> None:
        for field, value in (("id", str(uuid4())), ("schema_version", "1"), ("media", []), ("targets", [])):
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    MeasurementSet(**{field: value})
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})


class SerializationTests(unittest.TestCase):
    def test_json_round_trip_of_a_full_set(self) -> None:
        a4_view = observation()
        marker_view = observation(reference_id=MARKER.id, corners=MARKER_CORNERS, input_id=OTHER_IMAGE_ID)
        h1, h2 = homography(a4_view.id), homography(marker_view.id, MARKER_H)
        original = MeasurementSet(
            reference_definitions=(A4_PAPER, MARKER),
            observations=(a4_view, marker_view),
            calibrations=(h1, h2),
            measurements=(
                planar_measurement(h1.id, h2.id),
                measurement({"method": "specification", "citation": "Datasheet"}, "nominal"),
            ),
        )
        restored = MeasurementSet.model_validate_json(original.model_dump_json())
        self.assertEqual(restored, original)
        self.assertIs(type(restored.reference_definitions[1]), MarkerReference)
        self.assertEqual(
            [type(m.provenance).__name__ for m in restored.measurements],
            ["PlanarReferenceProvenance", "SpecificationProvenance"],
        )

    def test_schema(self) -> None:
        schema = MeasurementSet.model_json_schema()
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(
            set(schema["properties"]), {"reference_definitions", "observations", "calibrations", "measurements"}
        )
        self.assertNotIn("required", schema)
        for field_name, field in schema["properties"].items():
            with self.subTest(field=field_name):
                self.assertTrue(field.get("description"))
                self.assertEqual(field["type"], "array")
                self.assertEqual(field["default"], [])


class ExportTests(unittest.TestCase):
    def test_measurement_set_is_exported(self) -> None:
        self.assertIn("MeasurementSet", contracts.__all__)
        self.assertIs(contracts.MeasurementSet, MeasurementSet)

    def test_private_helpers_are_not_exported(self) -> None:
        for name in ("_issue", "_index_by_id", "_COLLECTION_ORDER"):
            with self.subTest(name=name):
                self.assertNotIn(name, contracts.__all__)
                self.assertFalse(hasattr(contracts, name))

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
