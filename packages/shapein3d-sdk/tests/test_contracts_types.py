import math
import unittest
from uuid import UUID

from pydantic import Field
from pydantic import ValidationError as PydanticValidationError

from shapein3d.contracts import ContractModel
from shapein3d.contracts._base import (
    _CONFIDENCE_DESCRIPTION,
    Confidence,
    Identifier,
    NonEmptyStr,
)

FIXED_ID = UUID("12345678-1234-5678-1234-567812345678")


class TypeHolder(ContractModel):
    """Contract that uses each shared field type once."""

    id: Identifier
    confidence: Confidence | None = Field(
        default=None, description=_CONFIDENCE_DESCRIPTION
    )
    label: NonEmptyStr = "default"


class RequiredConfidenceHolder(ContractModel):
    """Contract with a required confidence field and no extra description."""

    confidence: Confidence


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


class IdentifierTests(unittest.TestCase):
    def test_generated_when_omitted(self) -> None:
        holder = TypeHolder()
        self.assertIsInstance(holder.id, UUID)

    def test_generated_ids_are_unique(self) -> None:
        self.assertNotEqual(TypeHolder().id, TypeHolder().id)

    def test_explicit_id_is_kept(self) -> None:
        self.assertEqual(TypeHolder(id=FIXED_ID).id, FIXED_ID)

    def test_string_id_is_parsed(self) -> None:
        self.assertEqual(TypeHolder(id=str(FIXED_ID)).id, FIXED_ID)

    def test_invalid_id_is_rejected(self) -> None:
        for value in ("not-a-uuid", "", 123):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    TypeHolder(id=value)

    def test_json_round_trip_keeps_id(self) -> None:
        holder = TypeHolder(id=FIXED_ID)
        restored = TypeHolder.model_validate_json(holder.model_dump_json())
        self.assertEqual(restored.id, FIXED_ID)

    def test_schema(self) -> None:
        schema = TypeHolder.model_json_schema()["properties"]["id"]
        self.assertEqual(schema["format"], "uuid")
        self.assertIn("generated", schema["description"])
        self.assertNotIn("id", TypeHolder.model_json_schema().get("required", []))


class ConfidenceTests(unittest.TestCase):
    def test_boundaries_are_accepted(self) -> None:
        for value in (0.0, 0.5, 1.0, 0, 1):
            with self.subTest(value=value):
                self.assertEqual(TypeHolder(confidence=value).confidence, float(value))

    def test_out_of_range_is_rejected(self) -> None:
        for value, expected in ((-0.01, "greater_than_equal"), (1.01, "less_than_equal")):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    TypeHolder(confidence=value)
                self.assertEqual(error_types(ctx.exception), {expected})

    def test_non_finite_is_rejected(self) -> None:
        for value in (math.nan, math.inf, -math.inf):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    TypeHolder(confidence=value)

    def test_booleans_and_strings_are_rejected(self) -> None:
        for value in (True, False, "0.5"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    TypeHolder(confidence=value)
                self.assertEqual(error_types(ctx.exception), {"float_type"})

    def test_json_booleans_are_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError):
            TypeHolder.model_validate_json('{"confidence": true}')

    def test_none_is_allowed_when_optional(self) -> None:
        self.assertIsNone(TypeHolder(confidence=None).confidence)

    def test_description_documents_semantics(self) -> None:
        self.assertIn("not necessarily a calibrated probability", _CONFIDENCE_DESCRIPTION)
        self.assertIn("must not be assumed comparable", _CONFIDENCE_DESCRIPTION)
        self.assertIn("accuracy or uncertainty", _CONFIDENCE_DESCRIPTION)

    def test_optional_field_has_field_level_description(self) -> None:
        field = TypeHolder.model_json_schema()["properties"]["confidence"]
        self.assertEqual(field["description"], _CONFIDENCE_DESCRIPTION)
        number = next(item for item in field["anyOf"] if item.get("type") == "number")
        self.assertEqual((number["minimum"], number["maximum"]), (0.0, 1.0))

    def test_required_field_has_field_level_description(self) -> None:
        field = RequiredConfidenceHolder.model_json_schema()["properties"]["confidence"]
        self.assertEqual(field["description"], _CONFIDENCE_DESCRIPTION)
        self.assertEqual((field["minimum"], field["maximum"]), (0.0, 1.0))


class NonEmptyStrTests(unittest.TestCase):
    def test_surrounding_whitespace_is_removed(self) -> None:
        self.assertEqual(TypeHolder(label="  card  ").label, "card")

    def test_inner_whitespace_is_kept(self) -> None:
        self.assertEqual(TypeHolder(label="ID-1 card").label, "ID-1 card")

    def test_empty_and_blank_are_rejected(self) -> None:
        for value in ("", "   ", "\t\n"):
            with self.subTest(value=repr(value)):
                with self.assertRaises(PydanticValidationError) as ctx:
                    TypeHolder(label=value)
                self.assertEqual(error_types(ctx.exception), {"string_too_short"})

    def test_non_strings_are_rejected(self) -> None:
        for value in (123, None, ["card"]):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    TypeHolder(label=value)

    def test_valid_bytes_are_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            TypeHolder(label=b"card")
        self.assertEqual(error_types(ctx.exception), {"string_type"})

    def test_invalid_utf8_bytes_are_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError):
            TypeHolder(label=b"\xff\xfe")

    def test_json_string_is_trimmed(self) -> None:
        self.assertEqual(TypeHolder.model_validate_json('{"label": "  card "}').label, "card")


class PrivacyTests(unittest.TestCase):
    def test_shared_types_are_not_exported(self) -> None:
        import shapein3d.contracts as contracts

        for name in ("Identifier", "Confidence", "NonEmptyStr"):
            with self.subTest(name=name):
                self.assertNotIn(name, contracts.__all__)


if __name__ == "__main__":
    unittest.main()
