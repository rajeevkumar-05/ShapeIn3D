import unittest
from enum import StrEnum

from pydantic import ValidationError as PydanticValidationError

from shapein3d.contracts import (
    CalibrationKind,
    ContractModel,
    DimensionKind,
    ExportFormat,
    LengthUnit,
    MarkerDictionary,
    MeasurementMethod,
    MeasurementStatus,
    ReferenceKind,
    ReferenceSizeStatus,
)
from shapein3d.contracts.units import MediaKind, MediaSourceKind

EXPECTED_VALUES: dict[type[StrEnum], list[str]] = {
    LengthUnit: ["mm", "cm", "m", "in", "ft"],
    MeasurementStatus: ["estimated", "user_provided", "verified", "nominal"],
    MeasurementMethod: [
        "single_view_estimate",
        "planar_reference",
        "user_input",
        "physical_measurement",
        "specification",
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
    ExportFormat: ["STL", "OBJ", "GLB", "PLY", "STEP"],
    ReferenceKind: ["rectangle", "fiducial_marker"],
    ReferenceSizeStatus: ["nominal", "user_provided", "verified"],
    MarkerDictionary: [
        "aruco_4x4_50",
        "aruco_5x5_100",
        "aruco_6x6_250",
        "aruco_original",
        "apriltag_36h11",
    ],
    CalibrationKind: ["plane_homography"],
    MediaKind: ["image", "video", "document"],
    MediaSourceKind: ["upload", "url"],
}

# Member names and values of the media enums, in definition order.
MEDIA_ENUM_MEMBERS: dict[type[StrEnum], list[tuple[str, str]]] = {
    MediaKind: [("IMAGE", "image"), ("VIDEO", "video"), ("DOCUMENT", "document")],
    MediaSourceKind: [("UPLOAD", "upload"), ("URL", "url")],
}

# MeasurementMethod values replaced in Task 004B. They must no longer parse.
REMOVED_METHOD_VALUES = ("image_estimate", "image_scale_reference", "video_estimate")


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
    "method": "single_view_estimate",
    "dimension": "height",
    "export_format": "STL",
}


class MediaHolder(ContractModel):
    """Contract with one field per media enum, used to check validation."""

    kind: MediaKind
    source: MediaSourceKind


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

    def test_removed_method_values_are_rejected(self) -> None:
        for value in REMOVED_METHOD_VALUES:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    MeasurementMethod(value)


class NominalStatusTests(unittest.TestCase):
    def test_nominal_member(self) -> None:
        self.assertIs(MeasurementStatus("nominal"), MeasurementStatus.NOMINAL)
        self.assertEqual(MeasurementStatus.NOMINAL, "nominal")

    def test_nominal_is_distinct_from_other_statuses(self) -> None:
        others = set(MeasurementStatus) - {MeasurementStatus.NOMINAL}
        self.assertNotIn(MeasurementStatus.NOMINAL, others)
        self.assertEqual(len(others), 3)

    def test_nominal_in_contract_field_and_json(self) -> None:
        holder = UnitHolder(**{**VALID_HOLDER, "status": "nominal"})
        self.assertIs(holder.status, MeasurementStatus.NOMINAL)
        self.assertEqual(holder.model_dump(mode="json")["status"], "nominal")
        restored = UnitHolder.model_validate_json(holder.model_dump_json())
        self.assertIs(restored.status, MeasurementStatus.NOMINAL)

    def test_schema_lists_nominal(self) -> None:
        schema = UnitHolder.model_json_schema()
        self.assertEqual(
            schema["$defs"]["MeasurementStatus"]["enum"],
            ["estimated", "user_provided", "verified", "nominal"],
        )


class EnumFieldTests(unittest.TestCase):
    def test_string_values_are_converted_to_members(self) -> None:
        holder = UnitHolder(**VALID_HOLDER)
        self.assertIs(holder.unit, LengthUnit.CM)
        self.assertIs(holder.status, MeasurementStatus.ESTIMATED)
        self.assertIs(holder.method, MeasurementMethod.SINGLE_VIEW_ESTIMATE)
        self.assertIs(holder.dimension, DimensionKind.HEIGHT)
        self.assertIs(holder.export_format, ExportFormat.STL)

    def test_every_method_is_accepted_by_contracts(self) -> None:
        for method in MeasurementMethod:
            with self.subTest(method=method.value):
                holder = UnitHolder(**{**VALID_HOLDER, "method": method.value})
                self.assertIs(holder.method, method)

    def test_invalid_values_are_rejected_by_contracts(self) -> None:
        for field, value in (
            ("unit", "inch"),
            ("status", "guessed"),
            ("method", "lidar"),
            ("method", "image_estimate"),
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


class MediaEnumTests(unittest.TestCase):
    def test_members_have_exact_names_and_values(self) -> None:
        for enum_type, expected in MEDIA_ENUM_MEMBERS.items():
            with self.subTest(enum=enum_type.__name__):
                self.assertEqual(
                    [(member.name, member.value) for member in enum_type], expected
                )

    def test_no_additional_members_or_aliases(self) -> None:
        for enum_type, expected in MEDIA_ENUM_MEMBERS.items():
            with self.subTest(enum=enum_type.__name__):
                # __members__ also lists aliases, which iteration skips.
                self.assertEqual(
                    list(enum_type.__members__), [name for name, _ in expected]
                )
                self.assertEqual(len(enum_type), len(expected))

    def test_members_are_strings(self) -> None:
        for enum_type, expected in MEDIA_ENUM_MEMBERS.items():
            for name, value in expected:
                with self.subTest(enum=enum_type.__name__, name=name):
                    member = enum_type[name]
                    self.assertIsInstance(member, str)
                    self.assertIs(enum_type(value), member)
                    self.assertEqual(member, value)
                    self.assertEqual(f"{member}", value)

    def test_unknown_values_are_rejected(self) -> None:
        for enum_type, value in (
            (MediaKind, "audio"),
            (MediaKind, "model"),
            (MediaKind, "IMAGE"),
            (MediaKind, "Image"),
            (MediaKind, ""),
            (MediaSourceKind, "file"),
            (MediaSourceKind, "uri"),
            (MediaSourceKind, "URL"),
            (MediaSourceKind, ""),
        ):
            with self.subTest(enum=enum_type.__name__, value=value):
                with self.assertRaises(ValueError):
                    enum_type(value)

    def test_contract_fields_accept_values_and_serialize_to_them(self) -> None:
        holder = MediaHolder(kind="document", source="url")
        self.assertIs(holder.kind, MediaKind.DOCUMENT)
        self.assertIs(holder.source, MediaSourceKind.URL)
        self.assertEqual(
            holder.model_dump(mode="json"), {"kind": "document", "source": "url"}
        )
        self.assertEqual(MediaHolder.model_validate_json(holder.model_dump_json()), holder)
        for field, value in (("kind", "audio"), ("source", "file")):
            with self.subTest(field=field, value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    MediaHolder(**{"kind": "image", "source": "upload", field: value})
                self.assertEqual(
                    {error["type"] for error in ctx.exception.errors()}, {"enum"}
                )


if __name__ == "__main__":
    unittest.main()
