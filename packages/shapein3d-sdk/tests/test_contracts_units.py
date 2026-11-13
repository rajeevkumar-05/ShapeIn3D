import unittest
from enum import StrEnum

from pydantic import ValidationError as PydanticValidationError

from shapein3d.contracts import (
    ContractModel,
    DimensionKind,
    ExportFormat,
    LengthUnit,
    MeasurementMethod,
    MeasurementStatus,
)

EXPECTED_VALUES: dict[type[StrEnum], list[str]] = {
    LengthUnit: ["mm", "cm", "m", "in", "ft"],
    MeasurementStatus: ["estimated", "user_provided", "verified"],
    MeasurementMethod: [
        "image_estimate",
        "image_scale_reference",
        "video_estimate",
        "user_input",
        "specification",
        "physical_measurement",
    ],
    DimensionKind: [
        "length",
        "width",
        "height",
        "diameter",
        "radius",
        "thickness",
        "depth",
    ],
    ExportFormat: ["STL", "OBJ", "GLB", "STEP"],
}


class UnitHolder(ContractModel):
    """Contract with one field per enum, used to check validation."""

    unit: LengthUnit
    status: MeasurementStatus
    method: MeasurementMethod
    dimension: DimensionKind
    export_format: ExportFormat


VALID_HOLDER = {
    "unit": "cm",
    "status": "estimated",
    "method": "image_estimate",
    "dimension": "height",
    "export_format": "STL",
}


class EnumValueTests(unittest.TestCase):
    def test_every_enum_has_exactly_the_expected_values(self) -> None:
        for enum_type, expected in EXPECTED_VALUES.items():
            with self.subTest(enum=enum_type.__name__):
                self.assertEqual([member.value for member in enum_type], expected)

    def test_every_enum_is_a_str_enum(self) -> None:
        for enum_type in EXPECTED_VALUES:
            with self.subTest(enum=enum_type.__name__):
                self.assertTrue(issubclass(enum_type, StrEnum))

    def test_members_behave_as_their_string_values(self) -> None:
        for enum_type, expected in EXPECTED_VALUES.items():
            for value in expected:
                with self.subTest(enum=enum_type.__name__, value=value):
                    member = enum_type(value)
                    self.assertEqual(member, value)
                    self.assertEqual(str(member), value)

    def test_unknown_values_are_rejected(self) -> None:
        for enum_type, value in (
            (LengthUnit, "inch"),
            (MeasurementStatus, "guessed"),
            (MeasurementMethod, "lidar"),
            (DimensionKind, "volume"),
            (ExportFormat, "FBX"),
        ):
            with self.subTest(enum=enum_type.__name__, value=value):
                with self.assertRaises(ValueError):
                    enum_type(value)


class EnumFieldTests(unittest.TestCase):
    def test_string_values_are_converted_to_members(self) -> None:
        holder = UnitHolder(**VALID_HOLDER)
        self.assertIs(holder.unit, LengthUnit.CM)
        self.assertIs(holder.status, MeasurementStatus.ESTIMATED)
        self.assertIs(holder.method, MeasurementMethod.IMAGE_ESTIMATE)
        self.assertIs(holder.dimension, DimensionKind.HEIGHT)
        self.assertIs(holder.export_format, ExportFormat.STL)

    def test_invalid_values_are_rejected_by_contracts(self) -> None:
        for field, value in (
            ("unit", "inch"),
            ("status", "guessed"),
            ("method", "lidar"),
            ("dimension", "volume"),
            ("export_format", "stl"),
        ):
            with self.subTest(field=field, value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    UnitHolder(**{**VALID_HOLDER, field: value})
                self.assertEqual(
                    {error["type"] for error in ctx.exception.errors()}, {"enum"}
                )

    def test_enums_serialize_to_their_values(self) -> None:
        holder = UnitHolder(**VALID_HOLDER)
        self.assertEqual(holder.model_dump(mode="json"), VALID_HOLDER)
        self.assertEqual(UnitHolder.model_validate_json(holder.model_dump_json()), holder)


if __name__ == "__main__":
    unittest.main()
