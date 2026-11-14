import json
import math
import subprocess
import sys
import unittest

from pydantic import ValidationError as PydanticValidationError

from shapein3d.contracts import ContractModel, LengthUnit


class SampleContract(ContractModel):
    """Minimal contract used to exercise the base configuration."""

    name: str
    size: float
    unit: LengthUnit = LengthUnit.MM
    tags: tuple[str, ...] = ()


def error_types(error: PydanticValidationError) -> set[str]:
    """Return the Pydantic error type codes contained in error."""
    return {item["type"] for item in error.errors()}


class ConfigurationTests(unittest.TestCase):
    def test_base_config_values(self) -> None:
        config = ContractModel.model_config
        self.assertIs(config["frozen"], True)
        self.assertEqual(config["extra"], "forbid")
        self.assertIs(config["allow_inf_nan"], False)

    def test_subclasses_inherit_config(self) -> None:
        config = SampleContract.model_config
        self.assertIs(config["frozen"], True)
        self.assertEqual(config["extra"], "forbid")
        self.assertIs(config["allow_inf_nan"], False)


class ConstructionTests(unittest.TestCase):
    def test_valid_construction(self) -> None:
        sample = SampleContract(name="leg", size=12.5, tags=("wood",))
        self.assertEqual(sample.name, "leg")
        self.assertEqual(sample.size, 12.5)
        self.assertIs(sample.unit, LengthUnit.MM)
        self.assertEqual(sample.tags, ("wood",))

    def test_normal_validation_still_applies(self) -> None:
        # Default (lax) mode still converts compatible input.
        self.assertEqual(SampleContract(name="leg", size="5").size, 5.0)
        with self.assertRaises(PydanticValidationError) as ctx:
            SampleContract(name="leg", size="not a number")
        self.assertIn("float_parsing", error_types(ctx.exception))

    def test_missing_required_field_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            SampleContract(name="leg")  # type: ignore[call-arg]
        self.assertIn("missing", error_types(ctx.exception))


class UnknownFieldTests(unittest.TestCase):
    def test_unknown_field_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            SampleContract(name="leg", size=1.0, colour="red")  # type: ignore[call-arg]
        self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_unknown_field_in_json_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            SampleContract.model_validate_json('{"name": "leg", "size": 1, "siz": 2}')
        self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})


class ImmutabilityTests(unittest.TestCase):
    def test_fields_cannot_be_reassigned(self) -> None:
        sample = SampleContract(name="leg", size=1.0)
        with self.assertRaises(PydanticValidationError) as ctx:
            sample.size = 2.0  # type: ignore[misc]
        self.assertEqual(error_types(ctx.exception), {"frozen_instance"})
        self.assertEqual(sample.size, 1.0)

    def test_fields_cannot_be_deleted(self) -> None:
        sample = SampleContract(name="leg", size=1.0)
        with self.assertRaises((PydanticValidationError, AttributeError, TypeError)):
            del sample.size  # type: ignore[misc]
        self.assertEqual(sample.size, 1.0)

    def test_model_copy_leaves_original_unchanged(self) -> None:
        sample = SampleContract(name="leg", size=1.0)
        changed = sample.model_copy(update={"size": 2.0})
        self.assertEqual(changed.size, 2.0)
        self.assertEqual(sample.size, 1.0)

    def test_instances_are_hashable_and_comparable(self) -> None:
        first = SampleContract(name="leg", size=1.0, tags=("a",))
        second = SampleContract(name="leg", size=1.0, tags=("a",))
        self.assertEqual(first, second)
        self.assertEqual(hash(first), hash(second))

    def test_instances_with_mutable_values_are_not_hashable(self) -> None:
        class ListContract(ContractModel):
            items: list[str]

        class DictContract(ContractModel):
            data: dict[str, int]

        for instance in (ListContract(items=["a"]), DictContract(data={"a": 1})):
            with self.subTest(contract=type(instance).__name__):
                with self.assertRaises(TypeError):
                    hash(instance)


class NonFiniteNumberTests(unittest.TestCase):
    def test_python_nan_and_infinity_are_rejected(self) -> None:
        for value in (math.nan, math.inf, -math.inf):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    SampleContract(name="leg", size=value)
                self.assertEqual(error_types(ctx.exception), {"finite_number"})

    def test_string_nan_and_infinity_are_rejected(self) -> None:
        for value in ("nan", "NaN", "inf", "-inf", "Infinity"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError):
                    SampleContract(name="leg", size=value)

    def test_json_nan_and_infinity_are_rejected(self) -> None:
        for literal in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(literal=literal):
                with self.assertRaises(PydanticValidationError):
                    SampleContract.model_validate_json(
                        f'{{"name": "leg", "size": {literal}}}'
                    )


class SerializationTests(unittest.TestCase):
    def test_model_dump_json(self) -> None:
        sample = SampleContract(name="leg", size=12.5, unit=LengthUnit.CM, tags=("a", "b"))
        self.assertEqual(
            json.loads(sample.model_dump_json()),
            {"name": "leg", "size": 12.5, "unit": "cm", "tags": ["a", "b"]},
        )

    def test_json_round_trip(self) -> None:
        sample = SampleContract(name="leg", size=12.5, unit=LengthUnit.IN, tags=("a",))
        restored = SampleContract.model_validate_json(sample.model_dump_json())
        self.assertEqual(restored, sample)
        self.assertIs(restored.unit, LengthUnit.IN)
        self.assertIsInstance(restored.tags, tuple)


class JsonSchemaTests(unittest.TestCase):
    def test_schema_generation(self) -> None:
        schema = SampleContract.model_json_schema()
        self.assertEqual(schema["type"], "object")
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(set(schema["properties"]), {"name", "size", "unit", "tags"})
        self.assertEqual(set(schema["required"]), {"name", "size"})
        # The schema must itself be valid JSON.
        json.dumps(schema)

    def test_schema_lists_enum_values(self) -> None:
        schema = SampleContract.model_json_schema()
        self.assertEqual(
            schema["$defs"]["LengthUnit"]["enum"], ["mm", "cm", "m", "in", "ft"]
        )


class LayerIsolationTests(unittest.TestCase):
    def _run(self, script: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_core_does_not_import_pydantic(self) -> None:
        result = self._run(
            "import sys\n"
            "import shapein3d.core\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] == 'pydantic')\n"
            "assert not loaded, loaded\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_contracts_do_not_import_fastapi(self) -> None:
        result = self._run(
            "import sys\n"
            "import shapein3d.contracts\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in {'fastapi', 'starlette'})\n"
            "assert not loaded, loaded\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
