import json
import math
import typing
import unittest
from typing import Any
from uuid import UUID

from pydantic import TypeAdapter
from pydantic import ValidationError as PydanticValidationError

import shapein3d.contracts as contracts
from shapein3d.contracts import (
    DimensionKind,
    LengthUnit,
    MediaRef,
    Measurement,
    MeasurementInterval,
    MeasurementMethod,
    MeasurementProvenance,
    MeasurementStatus,
    PhysicalMeasurementProvenance,
    PlanarReferenceProvenance,
    ProducerInfo,
    SingleViewEstimateProvenance,
    SpecificationProvenance,
    UserInputProvenance,
)
from shapein3d.contracts._base import _CONFIDENCE_DESCRIPTION

TARGET_ID = UUID("7d9b3c1e-0a4f-4e8b-9c2d-1f6a5b4c3d2e")
MEDIA_ID = UUID("0f8fad5b-d9cb-469f-a165-70867728950e")
DOCUMENT_ID = UUID("9b2c4d6e-8f0a-4b1c-9d3e-5f7a9b1c3d5e")
CALIBRATION_ID = UUID("1c3e5a7b-9d1f-4a3c-8e5b-7d9f1a3c5e7b")
OTHER_CALIBRATION_ID = UUID("2d4f6b8c-0e2a-4b4d-9f6c-8e0a2b4d6f8c")
MEASUREMENT_ID = UUID("5e7a9c1d-3f5b-4c7e-a9d1-3f5b7d9e1a3c")

PROVENANCE_CLASSES: dict[MeasurementMethod, type] = {
    MeasurementMethod.SINGLE_VIEW_ESTIMATE: SingleViewEstimateProvenance,
    MeasurementMethod.PLANAR_REFERENCE: PlanarReferenceProvenance,
    MeasurementMethod.USER_INPUT: UserInputProvenance,
    MeasurementMethod.PHYSICAL_MEASUREMENT: PhysicalMeasurementProvenance,
    MeasurementMethod.SPECIFICATION: SpecificationProvenance,
}

# Minimal valid provenance input for each method, as plain JSON-style data.
PROVENANCE_INPUTS: dict[MeasurementMethod, dict[str, Any]] = {
    MeasurementMethod.SINGLE_VIEW_ESTIMATE: {
        "method": "single_view_estimate",
        "media": {"input_id": str(MEDIA_ID)},
    },
    MeasurementMethod.PLANAR_REFERENCE: {
        "method": "planar_reference",
        "calibration_ids": [str(CALIBRATION_ID)],
    },
    MeasurementMethod.USER_INPUT: {"method": "user_input"},
    MeasurementMethod.PHYSICAL_MEASUREMENT: {"method": "physical_measurement"},
    MeasurementMethod.SPECIFICATION: {"method": "specification", "citation": "Datasheet"},
}

# The approved status rules, stated independently of the implementation.
ALLOWED_STATUSES: dict[MeasurementMethod, set[MeasurementStatus]] = {
    MeasurementMethod.SINGLE_VIEW_ESTIMATE: {MeasurementStatus.ESTIMATED},
    MeasurementMethod.PLANAR_REFERENCE: {MeasurementStatus.ESTIMATED},
    MeasurementMethod.USER_INPUT: {MeasurementStatus.USER_PROVIDED},
    MeasurementMethod.PHYSICAL_MEASUREMENT: {
        MeasurementStatus.USER_PROVIDED,
        MeasurementStatus.VERIFIED,
    },
    MeasurementMethod.SPECIFICATION: {MeasurementStatus.NOMINAL},
}

PROVENANCE_ADAPTER: TypeAdapter[Any] = TypeAdapter(MeasurementProvenance)


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


def measurement_input(
    method: MeasurementMethod = MeasurementMethod.SINGLE_VIEW_ESTIMATE,
    **overrides: Any,
) -> dict[str, Any]:
    """Return valid Measurement input for method, with overrides applied."""
    data: dict[str, Any] = {
        "id": MEASUREMENT_ID,
        "target_id": TARGET_ID,
        "dimension": "length",
        "value": 82.0,
        "unit": "cm",
        "status": next(iter(sorted(ALLOWED_STATUSES[method]))).value,
        "provenance": dict(PROVENANCE_INPUTS[method]),
    }
    data.update(overrides)
    return data


class MeasurementIntervalTests(unittest.TestCase):
    def test_valid_interval_without_coverage(self) -> None:
        interval = MeasurementInterval(lower=65.0, upper=100.0)
        self.assertEqual((interval.lower, interval.upper), (65.0, 100.0))
        self.assertIsNone(interval.coverage)

    def test_valid_interval_with_coverage(self) -> None:
        self.assertEqual(MeasurementInterval(lower=1.0, upper=2.0, coverage=0.95).coverage, 0.95)

    def test_zero_lower_bound_is_allowed(self) -> None:
        self.assertEqual(MeasurementInterval(lower=0.0, upper=0.5).lower, 0.0)

    def test_integer_bounds_become_floats(self) -> None:
        interval = MeasurementInterval(lower=1, upper=2)
        self.assertIsInstance(interval.lower, float)

    def test_bounds_must_be_ordered_strictly(self) -> None:
        for lower, upper in ((1.0, 1.0), (2.0, 1.0)):
            with self.subTest(lower=lower, upper=upper):
                with self.assertRaises(PydanticValidationError) as ctx:
                    MeasurementInterval(lower=lower, upper=upper)
                self.assertEqual(error_types(ctx.exception), {"value_error"})

    def test_negative_lower_bound_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            MeasurementInterval(lower=-0.1, upper=1.0)
        self.assertEqual(error_types(ctx.exception), {"greater_than_equal"})

    def test_invalid_coverage_is_rejected(self) -> None:
        for coverage in (0.0, 1.0, 1.5, -0.1, True, "0.95", math.nan):
            with self.subTest(coverage=coverage):
                with self.assertRaises(PydanticValidationError):
                    MeasurementInterval(lower=1.0, upper=2.0, coverage=coverage)

    def test_non_finite_and_non_numeric_bounds_are_rejected(self) -> None:
        for field in ("lower", "upper"):
            for value in (math.nan, math.inf, -math.inf, True, "1.0"):
                values = {"lower": 1.0, "upper": 2.0, field: value}
                with self.subTest(field=field, value=value):
                    with self.assertRaises(PydanticValidationError):
                        MeasurementInterval(**values)

    def test_interval_has_no_unit_field(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            MeasurementInterval(lower=1.0, upper=2.0, unit="mm")  # type: ignore[call-arg]
        self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_missing_coverage_stays_none_through_json(self) -> None:
        interval = MeasurementInterval(lower=1.0, upper=2.0)
        data = json.loads(interval.model_dump_json())
        self.assertIsNone(data["coverage"])
        self.assertIsNone(MeasurementInterval.model_validate_json(interval.model_dump_json()).coverage)


class ProvenanceClassTests(unittest.TestCase):
    def test_every_method_has_exactly_one_provenance_class(self) -> None:
        union, _discriminator = typing.get_args(MeasurementProvenance)
        handled = []
        for provenance_class in typing.get_args(union):
            method_type = provenance_class.model_fields["method"].annotation
            handled.extend(typing.get_args(method_type))
        self.assertEqual(sorted(handled), sorted(MeasurementMethod))
        self.assertEqual(len(handled), len(set(handled)))

    def test_allowed_statuses_match_approved_rules(self) -> None:
        for method, provenance_class in PROVENANCE_CLASSES.items():
            with self.subTest(method=method.value):
                self.assertEqual(set(provenance_class.allowed_statuses), ALLOWED_STATUSES[method])

    def test_method_is_required_in_every_class(self) -> None:
        for method, provenance_class in PROVENANCE_CLASSES.items():
            data = {key: value for key, value in PROVENANCE_INPUTS[method].items() if key != "method"}
            with self.subTest(method=method.value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    provenance_class(**data)
                self.assertIn("missing", error_types(ctx.exception))

    def test_method_must_match_the_class(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            UserInputProvenance(method="specification")
        self.assertEqual(error_types(ctx.exception), {"literal_error"})

    def test_optional_shared_fields(self) -> None:
        provenance = UserInputProvenance(
            method="user_input",
            producer=ProducerInfo(name="partscout-web"),
            note="  typed by the user  ",
        )
        self.assertEqual(provenance.producer.name, "partscout-web")
        self.assertEqual(provenance.note, "typed by the user")

    def test_blank_text_fields_are_rejected(self) -> None:
        cases = (
            (UserInputProvenance, {"method": "user_input", "note": "  "}),
            (PhysicalMeasurementProvenance, {"method": "physical_measurement", "instrument": ""}),
            (SpecificationProvenance, {"method": "specification", "citation": "   "}),
        )
        for provenance_class, data in cases:
            with self.subTest(provenance=provenance_class.__name__):
                with self.assertRaises(PydanticValidationError):
                    provenance_class(**data)

    def test_single_view_requires_media(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            SingleViewEstimateProvenance(method="single_view_estimate")
        self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_single_view_accepts_a_video_frame(self) -> None:
        provenance = SingleViewEstimateProvenance(
            method="single_view_estimate",
            media=MediaRef(input_id=MEDIA_ID, frame_index=42),
        )
        self.assertEqual(provenance.media.frame_index, 42)

    def test_planar_reference_requires_calibrations(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            PlanarReferenceProvenance(method="planar_reference", calibration_ids=())
        self.assertEqual(error_types(ctx.exception), {"too_short"})

    def test_planar_reference_rejects_duplicate_calibrations(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            PlanarReferenceProvenance(
                method="planar_reference",
                calibration_ids=(CALIBRATION_ID, CALIBRATION_ID),
            )
        self.assertEqual(error_types(ctx.exception), {"value_error"})

    def test_planar_reference_accepts_several_calibrations(self) -> None:
        provenance = PlanarReferenceProvenance(
            method="planar_reference",
            calibration_ids=[CALIBRATION_ID, OTHER_CALIBRATION_ID],
        )
        self.assertEqual(provenance.calibration_ids, (CALIBRATION_ID, OTHER_CALIBRATION_ID))
        self.assertIsInstance(provenance.calibration_ids, tuple)

    def test_physical_measurement_records_instrument(self) -> None:
        provenance = PhysicalMeasurementProvenance(
            method="physical_measurement", instrument="digital caliper, 0.01 mm"
        )
        self.assertEqual(provenance.instrument, "digital caliper, 0.01 mm")
        self.assertIsNone(PhysicalMeasurementProvenance(method="physical_measurement").instrument)

    def test_user_input_has_no_instrument(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            UserInputProvenance(method="user_input", instrument="ruler")  # type: ignore[call-arg]
        self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_specification_requires_input_id_or_citation(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            SpecificationProvenance(method="specification", product_identifier="608-2RS")
        self.assertEqual(error_types(ctx.exception), {"value_error"})
        with self.assertRaises(PydanticValidationError):
            SpecificationProvenance(method="specification")

    def test_specification_accepts_either_source(self) -> None:
        self.assertEqual(
            SpecificationProvenance(method="specification", input_id=DOCUMENT_ID).input_id,
            DOCUMENT_ID,
        )
        self.assertEqual(
            SpecificationProvenance(method="specification", citation="Datasheet").citation,
            "Datasheet",
        )


class ProvenanceUnionTests(unittest.TestCase):
    def test_each_method_selects_its_class(self) -> None:
        for method, data in PROVENANCE_INPUTS.items():
            with self.subTest(method=method.value):
                parsed = PROVENANCE_ADAPTER.validate_python(data)
                self.assertIs(type(parsed), PROVENANCE_CLASSES[method])
                self.assertIs(parsed.method, method)

    def test_each_method_selects_its_class_from_json(self) -> None:
        for method, data in PROVENANCE_INPUTS.items():
            with self.subTest(method=method.value):
                parsed = PROVENANCE_ADAPTER.validate_json(json.dumps(data))
                self.assertIs(type(parsed), PROVENANCE_CLASSES[method])

    def test_unknown_method_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            PROVENANCE_ADAPTER.validate_python({"method": "lidar"})
        self.assertEqual(error_types(ctx.exception), {"union_tag_invalid"})

    def test_missing_method_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            PROVENANCE_ADAPTER.validate_python({"media": {"input_id": str(MEDIA_ID)}})
        self.assertEqual(error_types(ctx.exception), {"union_tag_not_found"})

    def test_fields_of_another_method_are_rejected(self) -> None:
        cases = (
            {"method": "specification", "citation": "Datasheet", "media": {"input_id": str(MEDIA_ID)}},
            {"method": "single_view_estimate", "media": {"input_id": str(MEDIA_ID)}, "calibration_ids": [str(CALIBRATION_ID)]},
            {"method": "user_input", "instrument": "ruler"},
        )
        for data in cases:
            with self.subTest(method=data["method"]):
                with self.assertRaises(PydanticValidationError) as ctx:
                    PROVENANCE_ADAPTER.validate_python(data)
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})


class MeasurementConstructionTests(unittest.TestCase):
    def test_valid_measurement_for_every_method(self) -> None:
        for method in MeasurementMethod:
            with self.subTest(method=method.value):
                measurement = Measurement(**measurement_input(method))
                self.assertIs(type(measurement.provenance), PROVENANCE_CLASSES[method])

    def test_provenance_instance_is_accepted(self) -> None:
        provenance = UserInputProvenance(method="user_input")
        measurement = Measurement(
            **measurement_input(MeasurementMethod.USER_INPUT, provenance=provenance)
        )
        self.assertEqual(measurement.provenance, provenance)

    def test_identifier_is_generated_or_kept(self) -> None:
        data = measurement_input()
        del data["id"]
        first, second = Measurement(**data), Measurement(**data)
        self.assertIsInstance(first.id, UUID)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(Measurement(**measurement_input()).id, MEASUREMENT_ID)

    def test_required_fields(self) -> None:
        for field in ("target_id", "dimension", "value", "unit", "status", "provenance"):
            data = measurement_input()
            del data[field]
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    Measurement(**data)
                self.assertIn("missing", error_types(ctx.exception))

    def test_every_unit_and_dimension_is_accepted_unchanged(self) -> None:
        for unit in LengthUnit:
            for dimension in DimensionKind:
                with self.subTest(unit=unit.value, dimension=dimension.value):
                    measurement = Measurement(
                        **measurement_input(unit=unit.value, dimension=dimension.value, value=3.5)
                    )
                    self.assertIs(measurement.unit, unit)
                    self.assertIs(measurement.dimension, dimension)
                    self.assertEqual(measurement.value, 3.5)

    def test_unknown_unit_and_dimension_are_rejected(self) -> None:
        for field, value in (("unit", "inch"), ("dimension", "volume")):
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError):
                    Measurement(**measurement_input(**{field: value}))


class MeasurementValueTests(unittest.TestCase):
    def test_invalid_values_are_rejected(self) -> None:
        for value in (0.0, -1.0, math.nan, math.inf, -math.inf, True, "5"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    Measurement(**measurement_input(value=value))

    def test_integer_value_becomes_float(self) -> None:
        measurement = Measurement(**measurement_input(value=82))
        self.assertIsInstance(measurement.value, float)

    def test_value_must_lie_within_uncertainty(self) -> None:
        interval = {"lower": 65.0, "upper": 100.0}
        for value in (64.9, 100.1):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    Measurement(**measurement_input(value=value, uncertainty=interval))
                self.assertEqual(error_types(ctx.exception), {"value_error"})

    def test_value_at_interval_bounds_is_accepted(self) -> None:
        interval = {"lower": 65.0, "upper": 100.0}
        for value in (65.0, 100.0):
            with self.subTest(value=value):
                self.assertEqual(
                    Measurement(**measurement_input(value=value, uncertainty=interval)).value,
                    value,
                )

    def test_invalid_interval_is_rejected_inside_measurement(self) -> None:
        with self.assertRaises(PydanticValidationError):
            Measurement(**measurement_input(uncertainty={"lower": 90.0, "upper": 90.0}))


class MeasurementConfidenceTests(unittest.TestCase):
    def test_valid_confidence(self) -> None:
        for confidence in (0.0, 0.5, 1.0, None):
            with self.subTest(confidence=confidence):
                self.assertEqual(
                    Measurement(**measurement_input(confidence=confidence)).confidence,
                    confidence,
                )

    def test_invalid_confidence_is_rejected(self) -> None:
        for confidence in (-0.01, 1.01, True, "0.5", math.nan):
            with self.subTest(confidence=confidence):
                with self.assertRaises(PydanticValidationError):
                    Measurement(**measurement_input(confidence=confidence))

    def test_high_confidence_does_not_permit_a_stronger_status(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            Measurement(**measurement_input(status="verified", confidence=1.0))
        self.assertEqual(error_types(ctx.exception), {"value_error"})


class MeasurementStatusTests(unittest.TestCase):
    def test_every_method_and_status_combination(self) -> None:
        for method in MeasurementMethod:
            for status in MeasurementStatus:
                data = measurement_input(method, status=status.value)
                allowed = status in ALLOWED_STATUSES[method]
                with self.subTest(method=method.value, status=status.value, allowed=allowed):
                    if allowed:
                        self.assertIs(Measurement(**data).status, status)
                    else:
                        with self.assertRaises(PydanticValidationError) as ctx:
                            Measurement(**data)
                        self.assertEqual(error_types(ctx.exception), {"value_error"})


class MeasurementMethodPropertyTests(unittest.TestCase):
    def test_method_property_reads_provenance(self) -> None:
        for method in MeasurementMethod:
            with self.subTest(method=method.value):
                self.assertIs(Measurement(**measurement_input(method)).method, method)

    def test_method_is_not_serialized_as_a_measurement_field(self) -> None:
        measurement = Measurement(**measurement_input())
        self.assertNotIn("method", measurement.model_dump())
        self.assertNotIn("method", Measurement.model_json_schema()["properties"])

    def test_method_cannot_be_passed_to_measurement(self) -> None:
        # measurement_input() has its own "method" parameter, so the key is
        # added to the data directly.
        data = measurement_input()
        data["method"] = "single_view_estimate"
        with self.assertRaises(PydanticValidationError) as ctx:
            Measurement(**data)
        self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_method_survives_exclude_defaults(self) -> None:
        for method in MeasurementMethod:
            with self.subTest(method=method.value):
                dumped = Measurement(**measurement_input(method)).model_dump(
                    mode="json", exclude_defaults=True
                )
                self.assertEqual(dumped["provenance"]["method"], method.value)
                restored = Measurement.model_validate(dumped)
                self.assertIs(type(restored.provenance), PROVENANCE_CLASSES[method])


class MeasurementImmutabilityTests(unittest.TestCase):
    def test_fields_cannot_be_reassigned(self) -> None:
        measurement = Measurement(
            **measurement_input(uncertainty={"lower": 65.0, "upper": 100.0})
        )
        for target, field, value in (
            (measurement, "value", 1.0),
            (measurement.provenance, "note", "changed"),
            (measurement.uncertainty, "lower", 0.0),
        ):
            with self.subTest(model=type(target).__name__, field=field):
                with self.assertRaises(PydanticValidationError):
                    setattr(target, field, value)

    def test_measurements_are_hashable(self) -> None:
        data = measurement_input(
            MeasurementMethod.PLANAR_REFERENCE,
            uncertainty={"lower": 80.0, "upper": 84.0},
        )
        self.assertEqual(hash(Measurement(**data)), hash(Measurement(**data)))


class MeasurementSerializationTests(unittest.TestCase):
    def test_json_round_trip_for_every_method(self) -> None:
        for method in MeasurementMethod:
            original = Measurement(
                **measurement_input(
                    method,
                    uncertainty={"lower": 80.0, "upper": 84.0, "coverage": 0.9},
                    confidence=0.7,
                )
            )
            with self.subTest(method=method.value):
                restored = Measurement.model_validate_json(original.model_dump_json())
                self.assertEqual(restored, original)
                self.assertIs(type(restored.provenance), PROVENANCE_CLASSES[method])

    def test_serialized_form(self) -> None:
        measurement = Measurement(**measurement_input(MeasurementMethod.USER_INPUT))
        self.assertEqual(
            json.loads(measurement.model_dump_json()),
            {
                "id": str(MEASUREMENT_ID),
                "target_id": str(TARGET_ID),
                "dimension": "length",
                "value": 82.0,
                "unit": "cm",
                "status": "user_provided",
                "uncertainty": None,
                "confidence": None,
                "provenance": {"producer": None, "note": None, "method": "user_input"},
            },
        )


class MeasurementSchemaTests(unittest.TestCase):
    def test_provenance_is_a_discriminated_union(self) -> None:
        provenance = Measurement.model_json_schema()["properties"]["provenance"]
        self.assertEqual(provenance["discriminator"]["propertyName"], "method")
        self.assertEqual(
            set(provenance["discriminator"]["mapping"]),
            {method.value for method in MeasurementMethod},
        )
        self.assertEqual(len(provenance["oneOf"]), len(MeasurementMethod))

    def test_every_field_has_a_description(self) -> None:
        schema = Measurement.model_json_schema()
        models = {"Measurement": schema, **schema["$defs"]}
        for model_name, model_schema in models.items():
            for field_name, field in model_schema.get("properties", {}).items():
                with self.subTest(model=model_name, field=field_name):
                    self.assertTrue(field.get("description"))

    def test_confidence_description_is_at_field_level(self) -> None:
        field = Measurement.model_json_schema()["properties"]["confidence"]
        self.assertEqual(field["description"], _CONFIDENCE_DESCRIPTION)

    def test_closed_schemas(self) -> None:
        schema = Measurement.model_json_schema()
        self.assertIs(schema["additionalProperties"], False)
        for name, definition in schema["$defs"].items():
            if definition.get("type") == "object":
                with self.subTest(model=name):
                    self.assertIs(definition["additionalProperties"], False)


class RealisticExampleTests(unittest.TestCase):
    def test_estimated_length_from_an_image(self) -> None:
        measurement = Measurement.model_validate_json(
            json.dumps(
                {
                    "target_id": str(TARGET_ID),
                    "dimension": "length",
                    "value": 82.0,
                    "unit": "cm",
                    "status": "estimated",
                    "uncertainty": {"lower": 65.0, "upper": 100.0, "coverage": None},
                    "confidence": 0.8,
                    "provenance": {
                        "method": "single_view_estimate",
                        "media": {"input_id": str(MEDIA_ID), "frame_index": None},
                        "producer": {"name": "shapein3d-intelligence", "version": "0.1.0"},
                    },
                }
            )
        )
        self.assertIs(measurement.method, MeasurementMethod.SINGLE_VIEW_ESTIMATE)
        self.assertIsNone(measurement.uncertainty.coverage)

    def test_length_measured_with_a_ruler(self) -> None:
        measurement = Measurement.model_validate_json(
            json.dumps(
                {
                    "target_id": str(TARGET_ID),
                    "dimension": "length",
                    "value": 812.0,
                    "unit": "mm",
                    "status": "user_provided",
                    "uncertainty": {"lower": 811.0, "upper": 813.0, "coverage": None},
                    "provenance": {
                        "method": "physical_measurement",
                        "instrument": "steel ruler, 1 mm graduations",
                        "note": "measured along the top edge",
                    },
                }
            )
        )
        self.assertEqual(measurement.provenance.instrument, "steel ruler, 1 mm graduations")

    def test_nominal_diameter_from_a_specification(self) -> None:
        measurement = Measurement.model_validate_json(
            json.dumps(
                {
                    "target_id": str(TARGET_ID),
                    "dimension": "diameter",
                    "value": 22.0,
                    "unit": "mm",
                    "status": "nominal",
                    "uncertainty": {"lower": 21.99, "upper": 22.0, "coverage": None},
                    "provenance": {
                        "method": "specification",
                        "input_id": str(DOCUMENT_ID),
                        "citation": "Manufacturer datasheet, deep-groove ball bearing 608",
                        "product_identifier": "608-2RS",
                    },
                }
            )
        )
        self.assertIs(measurement.status, MeasurementStatus.NOMINAL)
        self.assertEqual(measurement.provenance.product_identifier, "608-2RS")


class ExportTests(unittest.TestCase):
    def test_measurement_contracts_are_exported(self) -> None:
        names = (
            "Measurement",
            "MeasurementInterval",
            "MeasurementProvenance",
            "SingleViewEstimateProvenance",
            "PlanarReferenceProvenance",
            "UserInputProvenance",
            "PhysicalMeasurementProvenance",
            "SpecificationProvenance",
        )
        for name in names:
            with self.subTest(name=name):
                self.assertIn(name, contracts.__all__)

    def test_provenance_base_is_private(self) -> None:
        self.assertNotIn("_ProvenanceBase", contracts.__all__)


if __name__ == "__main__":
    unittest.main()
