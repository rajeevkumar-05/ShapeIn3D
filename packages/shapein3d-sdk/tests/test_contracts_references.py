import json
import math
import subprocess
import sys
import typing
import unittest
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import TypeAdapter
from pydantic import ValidationError as PydanticValidationError

import shapein3d.contracts as contracts
from shapein3d.contracts import (
    A4_PAPER,
    ID1_CARD,
    US_LETTER_PAPER,
    LengthUnit,
    MarkerDictionary,
    MarkerReference,
    RectangleReference,
    ReferenceDefinition,
    ReferenceKind,
    ReferenceSizeStatus,
)
from shapein3d.contracts.references import _MARKER_DICTIONARY_SIZES, _ReferenceBase

REFERENCE_ADAPTER: TypeAdapter[Any] = TypeAdapter(ReferenceDefinition)

# Dictionary sizes stated independently of the implementation.
# Source: OpenCV 4.13 documentation, cv::aruco::PredefinedDictionaryType.
EXPECTED_DICTIONARY_SIZES = {
    MarkerDictionary.ARUCO_4X4_50: 50,
    MarkerDictionary.ARUCO_5X5_100: 100,
    MarkerDictionary.ARUCO_6X6_250: 250,
    MarkerDictionary.ARUCO_ORIGINAL: 1024,
    MarkerDictionary.APRILTAG_36H11: 587,
}

EXPECTED_PRESET_IDS = {
    "A4_PAPER": UUID("41ac579f-789e-5a3b-bffb-eb3bc4cca2eb"),
    "US_LETTER_PAPER": UUID("51496c47-8ace-5693-82db-b44fff7caef7"),
    "ID1_CARD": UUID("efa0b38d-97f9-5bf7-aa8a-9a099e2bb447"),
}

PRESETS = {"A4_PAPER": A4_PAPER, "US_LETTER_PAPER": US_LETTER_PAPER, "ID1_CARD": ID1_CARD}


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


def rectangle_input(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "kind": "rectangle",
        "unit": "mm",
        "size_status": "verified",
        "long_side": 200.0,
        "short_side": 150.0,
    }
    data.update(overrides)
    return data


def marker_input(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "kind": "fiducial_marker",
        "unit": "mm",
        "size_status": "user_provided",
        "dictionary": "aruco_4x4_50",
        "marker_id": 7,
        "side_length": 50.0,
    }
    data.update(overrides)
    return data


class RectangleReferenceTests(unittest.TestCase):
    def test_valid_rectangle(self) -> None:
        rectangle = RectangleReference(**rectangle_input(name="Calibration plate", corner_radius=0.0))
        self.assertEqual((rectangle.long_side, rectangle.short_side), (200.0, 150.0))
        self.assertIs(rectangle.kind, ReferenceKind.RECTANGLE)
        self.assertEqual(rectangle.corner_radius, 0.0)

    def test_square_is_valid(self) -> None:
        square = RectangleReference(**rectangle_input(long_side=100.0, short_side=100.0))
        self.assertEqual(square.long_side, square.short_side)

    def test_integer_sides_become_floats(self) -> None:
        rectangle = RectangleReference(**rectangle_input(long_side=200, short_side=150))
        self.assertIsInstance(rectangle.long_side, float)

    def test_long_side_shorter_than_short_side_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            RectangleReference(**rectangle_input(long_side=150.0, short_side=200.0))
        self.assertEqual(error_types(ctx.exception), {"value_error"})

    def test_invalid_side_values_are_rejected(self) -> None:
        for field in ("long_side", "short_side"):
            for value in (0.0, -1.0, math.nan, math.inf, -math.inf, True, "297"):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(PydanticValidationError):
                        RectangleReference(**rectangle_input(**{field: value}))

    def test_valid_corner_radii(self) -> None:
        for radius in (None, 0.0, 3.18, 74.99):
            with self.subTest(radius=radius):
                self.assertEqual(
                    RectangleReference(**rectangle_input(corner_radius=radius)).corner_radius,
                    radius,
                )

    def test_invalid_corner_radii(self) -> None:
        for radius in (75.0, 80.0, -0.1, math.nan, True, "3"):
            with self.subTest(radius=radius):
                with self.assertRaises(PydanticValidationError):
                    RectangleReference(**rectangle_input(corner_radius=radius))

    def test_tolerance_boundary(self) -> None:
        self.assertEqual(RectangleReference(**rectangle_input(tolerance=149.99)).tolerance, 149.99)
        for tolerance in (150.0, 151.0):
            with self.subTest(tolerance=tolerance):
                with self.assertRaises(PydanticValidationError) as ctx:
                    RectangleReference(**rectangle_input(tolerance=tolerance))
                self.assertEqual(error_types(ctx.exception), {"value_error"})


class MarkerReferenceTests(unittest.TestCase):
    def test_valid_marker(self) -> None:
        marker = MarkerReference(**marker_input())
        self.assertIs(marker.dictionary, MarkerDictionary.ARUCO_4X4_50)
        self.assertEqual((marker.marker_id, marker.side_length), (7, 50.0))
        self.assertIs(marker.kind, ReferenceKind.FIDUCIAL_MARKER)

    def test_every_dictionary_accepts_its_minimum_and_maximum_ids(self) -> None:
        for dictionary, size in EXPECTED_DICTIONARY_SIZES.items():
            for marker_id in (0, size - 1):
                with self.subTest(dictionary=dictionary.value, marker_id=marker_id):
                    marker = MarkerReference(
                        **marker_input(dictionary=dictionary.value, marker_id=marker_id)
                    )
                    self.assertEqual(marker.marker_id, marker_id)

    def test_every_dictionary_rejects_the_first_id_past_its_range(self) -> None:
        for dictionary, size in EXPECTED_DICTIONARY_SIZES.items():
            with self.subTest(dictionary=dictionary.value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    MarkerReference(**marker_input(dictionary=dictionary.value, marker_id=size))
                self.assertEqual(error_types(ctx.exception), {"value_error"})

    def test_invalid_marker_ids_are_rejected(self) -> None:
        for marker_id in (-1, True, 7.0, 7.5, "7", math.nan):
            with self.subTest(marker_id=marker_id):
                with self.assertRaises(PydanticValidationError):
                    MarkerReference(**marker_input(marker_id=marker_id))

    def test_invalid_side_length_is_rejected(self) -> None:
        for value in (0.0, -5.0, math.nan, math.inf, True, "50"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    MarkerReference(**marker_input(side_length=value))

    def test_unknown_dictionary_is_rejected(self) -> None:
        for dictionary in ("DICT_4X4_50", "aruco_7x7_1000", "apriltag_16h5"):
            with self.subTest(dictionary=dictionary):
                with self.assertRaises(PydanticValidationError):
                    MarkerReference(**marker_input(dictionary=dictionary))

    def test_tolerance_boundary(self) -> None:
        self.assertEqual(MarkerReference(**marker_input(tolerance=0.5)).tolerance, 0.5)
        with self.assertRaises(PydanticValidationError):
            MarkerReference(**marker_input(tolerance=50.0))

    def test_dictionary_size_mapping_is_consistent(self) -> None:
        self.assertEqual(dict(_MARKER_DICTIONARY_SIZES), EXPECTED_DICTIONARY_SIZES)
        self.assertEqual(set(_MARKER_DICTIONARY_SIZES), set(MarkerDictionary))

    def test_dictionary_size_mapping_is_read_only(self) -> None:
        with self.assertRaises(TypeError):
            _MARKER_DICTIONARY_SIZES[MarkerDictionary.ARUCO_4X4_50] = 1000  # type: ignore[index]


class SharedValidationTests(unittest.TestCase):
    def test_kind_is_required(self) -> None:
        for model, data in ((RectangleReference, rectangle_input()), (MarkerReference, marker_input())):
            data = {key: value for key, value in data.items() if key != "kind"}
            with self.subTest(model=model.__name__):
                with self.assertRaises(PydanticValidationError) as ctx:
                    model(**data)
                self.assertIn("missing", error_types(ctx.exception))

    def test_kind_must_match_the_class(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            RectangleReference(**rectangle_input(kind="fiducial_marker"))
        self.assertEqual(error_types(ctx.exception), {"literal_error"})

    def test_required_fields(self) -> None:
        cases = (
            (RectangleReference, rectangle_input(), ("unit", "size_status", "long_side", "short_side")),
            (MarkerReference, marker_input(), ("unit", "size_status", "dictionary", "marker_id", "side_length")),
        )
        for model, valid, fields in cases:
            for field in fields:
                data = {key: value for key, value in valid.items() if key != field}
                with self.subTest(model=model.__name__, field=field):
                    with self.assertRaises(PydanticValidationError) as ctx:
                        model(**data)
                    self.assertIn("missing", error_types(ctx.exception))

    def test_identifier_is_generated_when_omitted(self) -> None:
        first = RectangleReference(**rectangle_input())
        second = RectangleReference(**rectangle_input())
        self.assertIsInstance(first.id, UUID)
        self.assertNotEqual(first.id, second.id)

    def test_blank_text_is_rejected(self) -> None:
        for field in ("name", "specification"):
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError):
                    RectangleReference(**rectangle_input(**{field: "   "}))

    def test_nominal_requires_specification(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            RectangleReference(**rectangle_input(size_status="nominal"))
        self.assertEqual(error_types(ctx.exception), {"value_error"})
        with self.assertRaises(PydanticValidationError):
            MarkerReference(**marker_input(size_status="nominal"))

    def test_nominal_with_specification_is_valid(self) -> None:
        plate = RectangleReference(
            **rectangle_input(
                size_status="nominal",
                specification="Manufacturer datasheet, CP-200",
                tolerance=0.1,
            )
        )
        self.assertIs(plate.size_status, ReferenceSizeStatus.NOMINAL)

    def test_user_provided_without_specification_is_valid(self) -> None:
        marker = MarkerReference(**marker_input(size_status="user_provided"))
        self.assertIsNone(marker.specification)

    def test_verified_without_tolerance_is_valid(self) -> None:
        rectangle = RectangleReference(**rectangle_input(size_status="verified"))
        self.assertIsNone(rectangle.tolerance)

    def test_estimated_is_not_a_reference_size_status(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            RectangleReference(**rectangle_input(size_status="estimated"))
        self.assertEqual(error_types(ctx.exception), {"enum"})

    def test_tolerance_values(self) -> None:
        self.assertEqual(RectangleReference(**rectangle_input(tolerance=0.0)).tolerance, 0.0)
        for tolerance in (-0.01, math.nan, math.inf, True, "0.5"):
            with self.subTest(tolerance=tolerance):
                with self.assertRaises(PydanticValidationError):
                    RectangleReference(**rectangle_input(tolerance=tolerance))

    def test_unknown_fields_are_rejected(self) -> None:
        for model, data in (
            (RectangleReference, rectangle_input(width=10.0)),
            (MarkerReference, marker_input(thickness=0.1)),
        ):
            with self.subTest(model=model.__name__):
                with self.assertRaises(PydanticValidationError) as ctx:
                    model(**data)
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_every_unit_is_accepted(self) -> None:
        for unit in LengthUnit:
            with self.subTest(unit=unit.value):
                self.assertIs(RectangleReference(**rectangle_input(unit=unit.value)).unit, unit)


class PrivateBaseTests(unittest.TestCase):
    def test_direct_construction_is_a_validation_error(self) -> None:
        cases = (
            {"unit": "mm", "size_status": "verified"},
            {"unit": "mm", "size_status": "verified", "tolerance": 0.1},
            {},
        )
        for data in cases:
            with self.subTest(data=data):
                with self.assertRaises(PydanticValidationError) as ctx:
                    _ReferenceBase(**data)
                self.assertEqual(error_types(ctx.exception), {"value_error"})
                self.assertIn("cannot be constructed directly", str(ctx.exception))

    def test_direct_json_validation_is_a_validation_error(self) -> None:
        with self.assertRaises(PydanticValidationError):
            _ReferenceBase.model_validate_json('{"unit": "mm", "size_status": "verified", "tolerance": 0.1}')

    def test_concrete_classes_are_unaffected(self) -> None:
        self.assertEqual(RectangleReference(**rectangle_input(tolerance=0.1)).tolerance, 0.1)
        self.assertEqual(MarkerReference(**marker_input(tolerance=0.1)).tolerance, 0.1)


class ReferenceUnionTests(unittest.TestCase):
    def test_every_kind_has_exactly_one_class(self) -> None:
        union, _discriminator = typing.get_args(ReferenceDefinition)
        handled = []
        for reference_class in typing.get_args(union):
            handled.extend(typing.get_args(reference_class.model_fields["kind"].annotation))
        self.assertEqual(sorted(handled), sorted(ReferenceKind))
        self.assertEqual(len(handled), len(set(handled)))

    def test_kind_selects_the_class(self) -> None:
        for data, expected in ((rectangle_input(), RectangleReference), (marker_input(), MarkerReference)):
            with self.subTest(kind=data["kind"]):
                self.assertIs(type(REFERENCE_ADAPTER.validate_python(data)), expected)
                self.assertIs(type(REFERENCE_ADAPTER.validate_json(json.dumps(data))), expected)

    def test_invalid_kind_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            REFERENCE_ADAPTER.validate_python(rectangle_input(kind="ruler"))
        self.assertEqual(error_types(ctx.exception), {"union_tag_invalid"})

    def test_missing_kind_is_rejected(self) -> None:
        data = {key: value for key, value in rectangle_input().items() if key != "kind"}
        with self.assertRaises(PydanticValidationError) as ctx:
            REFERENCE_ADAPTER.validate_python(data)
        self.assertEqual(error_types(ctx.exception), {"union_tag_not_found"})

    def test_fields_of_the_other_class_are_rejected(self) -> None:
        cases = (
            rectangle_input(dictionary="aruco_4x4_50"),
            marker_input(long_side=50.0),
            marker_input(corner_radius=1.0),
        )
        for data in cases:
            with self.subTest(kind=data["kind"]):
                with self.assertRaises(PydanticValidationError) as ctx:
                    REFERENCE_ADAPTER.validate_python(data)
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_json_round_trip(self) -> None:
        for reference in (
            RectangleReference(**rectangle_input(name="Notebook cover", tolerance=0.5)),
            MarkerReference(**marker_input(dictionary="apriltag_36h11", marker_id=12)),
        ):
            with self.subTest(kind=reference.kind.value):
                restored = REFERENCE_ADAPTER.validate_json(reference.model_dump_json())
                self.assertEqual(restored, reference)
                self.assertIs(type(restored), type(reference))

    def test_kind_survives_exclude_defaults(self) -> None:
        reference = MarkerReference(**marker_input())
        dumped = reference.model_dump(mode="json", exclude_defaults=True)
        self.assertEqual(dumped["kind"], "fiducial_marker")
        self.assertEqual(REFERENCE_ADAPTER.validate_python(dumped), reference)


class PresetTests(unittest.TestCase):
    def test_a4_paper(self) -> None:
        self.assertEqual((A4_PAPER.long_side, A4_PAPER.short_side), (297.0, 210.0))
        self.assertIs(A4_PAPER.unit, LengthUnit.MM)
        self.assertEqual(A4_PAPER.specification, "ISO 216 A4")
        self.assertIsNone(A4_PAPER.corner_radius)

    def test_us_letter_paper(self) -> None:
        self.assertEqual((US_LETTER_PAPER.long_side, US_LETTER_PAPER.short_side), (11.0, 8.5))
        self.assertIs(US_LETTER_PAPER.unit, LengthUnit.IN)
        self.assertEqual(US_LETTER_PAPER.specification, "ANSI/ASME Y14.1 ANSI A (US Letter)")
        self.assertIsNone(US_LETTER_PAPER.corner_radius)

    def test_id1_card(self) -> None:
        self.assertEqual((ID1_CARD.long_side, ID1_CARD.short_side), (85.6, 53.98))
        self.assertEqual(ID1_CARD.corner_radius, 3.18)
        self.assertIs(ID1_CARD.unit, LengthUnit.MM)
        self.assertEqual(ID1_CARD.specification, "ISO/IEC 7810 ID-1")

    def test_presets_are_nominal_rectangles_without_stated_tolerance(self) -> None:
        for name, preset in PRESETS.items():
            with self.subTest(preset=name):
                self.assertIsInstance(preset, RectangleReference)
                self.assertIs(preset.size_status, ReferenceSizeStatus.NOMINAL)
                self.assertIsNone(preset.tolerance)
                self.assertIsNotNone(preset.name)

    def test_fixed_identifiers(self) -> None:
        namespace = uuid5(NAMESPACE_URL, "urn:shapein3d:reference-presets")
        keys = {"A4_PAPER": "a4_paper", "US_LETTER_PAPER": "us_letter_paper", "ID1_CARD": "id1_card"}
        for name, preset in PRESETS.items():
            with self.subTest(preset=name):
                self.assertEqual(preset.id, EXPECTED_PRESET_IDS[name])
                self.assertEqual(preset.id, uuid5(namespace, keys[name]))

    def test_identifiers_are_stable_across_processes(self) -> None:
        script = (
            "from shapein3d.contracts import A4_PAPER, US_LETTER_PAPER, ID1_CARD\n"
            "print(A4_PAPER.id, US_LETTER_PAPER.id, ID1_CARD.id)\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, text=True, timeout=60
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.split(),
            [str(EXPECTED_PRESET_IDS[name]) for name in ("A4_PAPER", "US_LETTER_PAPER", "ID1_CARD")],
        )

    def test_presets_are_immutable(self) -> None:
        for name, preset in PRESETS.items():
            with self.subTest(preset=name):
                with self.assertRaises(PydanticValidationError):
                    preset.long_side = 1.0  # type: ignore[misc]

    def test_presets_survive_json_round_trip(self) -> None:
        for name, preset in PRESETS.items():
            with self.subTest(preset=name):
                restored = REFERENCE_ADAPTER.validate_json(preset.model_dump_json())
                self.assertEqual(restored, preset)

    def test_modified_preset_data_with_reserved_id_is_rejected(self) -> None:
        changes = (
            ("A4_PAPER", {"long_side": 298.0}),
            ("US_LETTER_PAPER", {"size_status": "verified"}),
            ("ID1_CARD", {"tolerance": 0.13}),
            ("ID1_CARD", {"name": "My card"}),
        )
        for name, change in changes:
            data = {**json.loads(PRESETS[name].model_dump_json()), **change}
            with self.subTest(preset=name, change=change):
                with self.assertRaises(PydanticValidationError) as ctx:
                    REFERENCE_ADAPTER.validate_python(data)
                self.assertEqual(error_types(ctx.exception), {"value_error"})

    def test_reserved_id_cannot_be_used_for_a_marker(self) -> None:
        with self.assertRaises(PydanticValidationError):
            MarkerReference(**marker_input(id=str(EXPECTED_PRESET_IDS["A4_PAPER"])))

    def test_custom_reference_with_preset_dimensions_is_accepted(self) -> None:
        data = json.loads(A4_PAPER.model_dump_json())
        del data["id"]
        custom = REFERENCE_ADAPTER.validate_python(data)
        self.assertNotEqual(custom.id, A4_PAPER.id)
        self.assertEqual(custom.long_side, A4_PAPER.long_side)

    def test_model_copy_is_not_validated(self) -> None:
        # Documented limitation: model_copy(update=...) skips validation, so
        # a modified copy keeps the reserved id until it is validated again.
        copy = A4_PAPER.model_copy(update={"long_side": 300.0})
        self.assertEqual(copy.id, A4_PAPER.id)
        with self.assertRaises(PydanticValidationError):
            REFERENCE_ADAPTER.validate_json(copy.model_dump_json())


class SchemaTests(unittest.TestCase):
    def test_discriminator_mapping(self) -> None:
        schema = REFERENCE_ADAPTER.json_schema()
        self.assertEqual(schema["discriminator"]["propertyName"], "kind")
        self.assertEqual(
            set(schema["discriminator"]["mapping"]), {kind.value for kind in ReferenceKind}
        )

    def test_closed_schemas_with_descriptions(self) -> None:
        for model in (RectangleReference, MarkerReference):
            schema = model.model_json_schema()
            with self.subTest(model=model.__name__):
                self.assertIs(schema["additionalProperties"], False)
            for field_name, field in schema["properties"].items():
                with self.subTest(model=model.__name__, field=field_name):
                    self.assertTrue(field.get("description"))

    def test_numeric_constraints(self) -> None:
        rectangle = RectangleReference.model_json_schema()["properties"]
        self.assertEqual(rectangle["long_side"]["exclusiveMinimum"], 0.0)
        self.assertEqual(rectangle["short_side"]["exclusiveMinimum"], 0.0)
        radius = next(item for item in rectangle["corner_radius"]["anyOf"] if item.get("type") == "number")
        self.assertEqual(radius["minimum"], 0.0)
        tolerance = next(item for item in rectangle["tolerance"]["anyOf"] if item.get("type") == "number")
        self.assertEqual(tolerance["minimum"], 0.0)
        marker = MarkerReference.model_json_schema()["properties"]
        self.assertEqual(marker["marker_id"]["minimum"], 0)
        self.assertEqual(marker["side_length"]["exclusiveMinimum"], 0.0)


class ExportTests(unittest.TestCase):
    PUBLIC = (
        "ReferenceKind",
        "ReferenceSizeStatus",
        "MarkerDictionary",
        "RectangleReference",
        "MarkerReference",
        "ReferenceDefinition",
        "A4_PAPER",
        "US_LETTER_PAPER",
        "ID1_CARD",
    )

    def test_public_names_are_exported(self) -> None:
        for name in self.PUBLIC:
            with self.subTest(name=name):
                self.assertIn(name, contracts.__all__)
                self.assertTrue(hasattr(contracts, name))

    def test_private_helpers_are_not_exported(self) -> None:
        for name in ("_ReferenceBase", "_MARKER_DICTIONARY_SIZES", "_PRESETS_BY_ID", "_PRESET_NAMESPACE"):
            with self.subTest(name=name):
                self.assertNotIn(name, contracts.__all__)


if __name__ == "__main__":
    unittest.main()
