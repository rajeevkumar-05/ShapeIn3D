import json
import math
import subprocess
import sys
import unittest
from fractions import Fraction
from typing import Any
from uuid import UUID

from pydantic import ValidationError as PydanticValidationError

import shapein3d.contracts as contracts
from shapein3d.contracts import CalibrationKind, PlaneHomography, ProducerInfo
from shapein3d.contracts._exact import determinant_3x3

HOMOGRAPHY_ID = UUID("6f1d3b5a-7c9e-4a2b-8d4f-0e6a8c2b4d6f")
OBSERVATION_ID = UUID("3c5e7a9b-1d3f-4b5c-8e7a-9b1d3f5c7e9a")

IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))

# A plausible image-to-plane homography: rotation, scale, translation and a
# perspective term, normalized so that m22 = 1.
PERSPECTIVE = (
    (0.1023, -0.0151, -38.71),
    (0.0087, -0.1342, 242.95),
    (0.00000312, -0.0000245, 1.0),
)


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


def scaled(matrix: tuple[tuple[float, ...], ...], k: float) -> tuple[tuple[float, ...], ...]:
    return tuple(tuple(k * value for value in row) for row in matrix)


def homography_input(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "kind": "plane_homography",
        "observation_id": OBSERVATION_ID,
        "image_to_plane": PERSPECTIVE,
    }
    data.update(overrides)
    return data


class ValidHomographyTests(unittest.TestCase):
    def test_perspective_homography(self) -> None:
        homography = PlaneHomography(**homography_input())
        self.assertIs(homography.kind, CalibrationKind.PLANE_HOMOGRAPHY)
        self.assertEqual(homography.observation_id, OBSERVATION_ID)
        self.assertEqual(homography.image_to_plane, PERSPECTIVE)
        self.assertIsNone(homography.producer)

    def test_identity(self) -> None:
        self.assertEqual(PlaneHomography(**homography_input(image_to_plane=IDENTITY)).image_to_plane, IDENTITY)

    def test_integer_entries_become_floats(self) -> None:
        homography = PlaneHomography(
            **homography_input(image_to_plane=((1, 0, 0), (0, 1, 0), (0, 0, 1)))
        )
        self.assertEqual(homography.image_to_plane, IDENTITY)
        self.assertTrue(all(isinstance(value, float) for row in homography.image_to_plane for value in row))

    def test_lists_become_tuples(self) -> None:
        homography = PlaneHomography(**homography_input(image_to_plane=[list(row) for row in PERSPECTIVE]))
        self.assertIsInstance(homography.image_to_plane, tuple)
        self.assertTrue(all(isinstance(row, tuple) for row in homography.image_to_plane))
        self.assertEqual(homography.image_to_plane, PERSPECTIVE)

    def test_identifier_is_generated_or_kept(self) -> None:
        first = PlaneHomography(**homography_input())
        second = PlaneHomography(**homography_input())
        self.assertIsInstance(first.id, UUID)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(PlaneHomography(**homography_input(id=HOMOGRAPHY_ID)).id, HOMOGRAPHY_ID)

    def test_producer(self) -> None:
        homography = PlaneHomography(
            **homography_input(producer={"name": "shapein3d-calibration", "version": "0.1.0"})
        )
        self.assertEqual(homography.producer, ProducerInfo(name="shapein3d-calibration", version="0.1.0"))

    def test_m22_of_zero_is_valid(self) -> None:
        # m22 = 1 is only a recommended convention; m22 = 0 is a valid mapping.
        # det = 1 * (0 - 7 * 0.002) + 5 * (0 - 0.001) = -0.019
        matrix = ((1.0, 0.0, 5.0), (0.0, 1.0, 7.0), (0.001, 0.002, 0.0))
        self.assertNotEqual(determinant_3x3(matrix), 0)
        self.assertEqual(PlaneHomography(**homography_input(image_to_plane=matrix)).image_to_plane[2][2], 0.0)


class SingularityTests(unittest.TestCase):
    def test_singular_matrices_are_rejected(self) -> None:
        cases = {
            "all zero": ((0.0, 0.0, 0.0),) * 3,
            "zero third row": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 0.0)),
            "dependent rows": ((1.0, 2.0, 3.0), (2.0, 4.0, 6.0), (0.0, 0.0, 1.0)),
            "rank one": ((1.0, 2.0, 3.0), (2.0, 4.0, 6.0), (3.0, 6.0, 9.0)),
            "dependent columns": ((1.0, 2.0, 1.0), (0.0, 3.0, 0.0), (5.0, 7.0, 5.0)),
        }
        for name, matrix in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    PlaneHomography(**homography_input(image_to_plane=matrix))
                self.assertEqual(error_types(ctx.exception), {"value_error"})

    def test_exactly_singular_matrix_is_rejected_despite_rounding(self) -> None:
        # The second row is exactly twice the first, but plain floating-point
        # evaluation of the determinant does not give zero.
        matrix = ((0.1, 0.2, 0.3), (0.2, 0.4, 0.6), (0.1, 0.3, 0.2))
        (a, b, c), (d, e, f), (g, h, i) = matrix
        naive = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
        self.assertNotEqual(naive, 0.0)
        self.assertEqual(determinant_3x3(matrix), 0)
        with self.assertRaises(PydanticValidationError) as ctx:
            PlaneHomography(**homography_input(image_to_plane=matrix))
        self.assertEqual(error_types(ctx.exception), {"value_error"})

    def test_nearly_singular_matrix_is_accepted(self) -> None:
        # Exactly nonsingular but badly conditioned: conditioning is judged
        # by calibration code, not by this contract.
        matrix = ((1.0, 2.0, 3.0), (2.0, 4.0 + 1e-9, 6.0), (0.0, 0.0, 1.0))
        self.assertNotEqual(determinant_3x3(matrix), 0)
        self.assertEqual(PlaneHomography(**homography_input(image_to_plane=matrix)).image_to_plane, matrix)


class ScaleTests(unittest.TestCase):
    def test_scaled_matrices_are_accepted_and_stored_as_supplied(self) -> None:
        for k in (1e-9, 1e-3, 2.0, 1e3, 1e9, -1.0, -1e-6):
            matrix = scaled(PERSPECTIVE, k)
            with self.subTest(k=k):
                homography = PlaneHomography(**homography_input(image_to_plane=matrix))
                self.assertEqual(homography.image_to_plane, matrix)

    def test_very_small_scales_are_not_treated_as_singular(self) -> None:
        for k in (1e-12, 1e-100, 1e-150):
            with self.subTest(k=k):
                matrix = scaled(IDENTITY, k)
                self.assertEqual(determinant_3x3(matrix), Fraction(k) ** 3)
                PlaneHomography(**homography_input(image_to_plane=matrix))

    def test_subnormal_scale_is_not_treated_as_singular(self) -> None:
        tiny = math.ulp(0.0)
        matrix = scaled(IDENTITY, tiny)
        self.assertNotEqual(determinant_3x3(matrix), 0)
        PlaneHomography(**homography_input(image_to_plane=matrix))

    def test_very_large_scales_are_accepted(self) -> None:
        for k in (1e12, 1e100, 1e150):
            with self.subTest(k=k):
                matrix = scaled(PERSPECTIVE, k)
                self.assertNotEqual(determinant_3x3(matrix), 0)
                PlaneHomography(**homography_input(image_to_plane=matrix))

    def test_scaled_matrices_compare_unequal(self) -> None:
        # Same mapping, different stored entries: equality compares entries.
        original = PlaneHomography(**homography_input(id=HOMOGRAPHY_ID))
        doubled = PlaneHomography(
            **homography_input(id=HOMOGRAPHY_ID, image_to_plane=scaled(PERSPECTIVE, 2.0))
        )
        self.assertNotEqual(original, doubled)

    def test_entries_are_never_rescaled(self) -> None:
        matrix = scaled(PERSPECTIVE, 37.5)
        homography = PlaneHomography(**homography_input(image_to_plane=matrix))
        self.assertEqual(homography.image_to_plane[2][2], 37.5)


class ShapeAndNumberTests(unittest.TestCase):
    def test_wrong_shapes_are_rejected(self) -> None:
        cases = {
            "empty": (),
            "two rows": IDENTITY[:2],
            "four rows": IDENTITY + ((0.0, 0.0, 1.0),),
            "row of two": ((1.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
            "row of four": ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
            "flat list of nine": tuple(value for row in IDENTITY for value in row),
        }
        for name, matrix in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(PydanticValidationError):
                    PlaneHomography(**homography_input(image_to_plane=matrix))

    def test_non_finite_entries_are_rejected(self) -> None:
        for value in (math.nan, math.inf, -math.inf):
            for row, col in ((0, 0), (1, 2), (2, 1)):
                matrix = [list(r) for r in PERSPECTIVE]
                matrix[row][col] = value
                with self.subTest(value=value, row=row, col=col):
                    with self.assertRaises(PydanticValidationError) as ctx:
                        PlaneHomography(**homography_input(image_to_plane=matrix))
                    self.assertEqual(error_types(ctx.exception), {"finite_number"})

    def test_non_finite_entries_in_json_are_rejected(self) -> None:
        for literal in ("NaN", "Infinity", "-Infinity"):
            text = (
                '{"kind": "plane_homography", '
                f'"observation_id": "{OBSERVATION_ID}", '
                f'"image_to_plane": [[1, 0, 0], [0, {literal}, 0], [0, 0, 1]]}}'
            )
            with self.subTest(literal=literal):
                with self.assertRaises(PydanticValidationError):
                    PlaneHomography.model_validate_json(text)

    def test_booleans_and_strings_are_rejected(self) -> None:
        for value in (True, False, "1.0"):
            matrix = [list(r) for r in IDENTITY]
            matrix[1][1] = value
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    PlaneHomography(**homography_input(image_to_plane=matrix))
                self.assertEqual(error_types(ctx.exception), {"float_type"})


class FieldTests(unittest.TestCase):
    def test_required_fields(self) -> None:
        for field in ("kind", "observation_id", "image_to_plane"):
            data = homography_input()
            del data[field]
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    PlaneHomography(**data)
                self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_kind_discriminator(self) -> None:
        self.assertIs(
            PlaneHomography(**homography_input(kind=CalibrationKind.PLANE_HOMOGRAPHY)).kind,
            CalibrationKind.PLANE_HOMOGRAPHY,
        )
        for kind in ("camera_intrinsics", "rectangle", "PLANE_HOMOGRAPHY", ""):
            with self.subTest(kind=kind):
                with self.assertRaises(PydanticValidationError) as ctx:
                    PlaneHomography(**homography_input(kind=kind))
                self.assertEqual(error_types(ctx.exception), {"literal_error"})

    def test_kind_survives_exclude_defaults(self) -> None:
        homography = PlaneHomography(**homography_input())
        dumped = homography.model_dump(mode="json", exclude_defaults=True)
        self.assertEqual(dumped["kind"], "plane_homography")
        self.assertEqual(PlaneHomography.model_validate(dumped), homography)

    def test_invalid_uuids_are_rejected(self) -> None:
        for overrides in ({"observation_id": "not-a-uuid"}, {"id": "123"}):
            with self.subTest(overrides=overrides):
                with self.assertRaises(PydanticValidationError):
                    PlaneHomography(**homography_input(**overrides))

    def test_unknown_fields_are_rejected(self) -> None:
        for field, value in (
            ("reference_id", str(OBSERVATION_ID)),
            ("unit", "mm"),
            ("plane_to_image", IDENTITY),
            ("rms_residual", 0.1),
            ("confidence", 0.9),
            ("camera_intrinsics_id", str(OBSERVATION_ID)),
        ):
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    PlaneHomography(**homography_input(**{field: value}))
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})


class ImmutabilityTests(unittest.TestCase):
    def test_fields_cannot_be_reassigned(self) -> None:
        homography = PlaneHomography(**homography_input(producer={"name": "calibration"}))
        for target, field, value in (
            (homography, "image_to_plane", IDENTITY),
            (homography, "observation_id", HOMOGRAPHY_ID),
            (homography, "kind", "plane_homography"),
            (homography.producer, "name", "other"),
        ):
            with self.subTest(model=type(target).__name__, field=field):
                with self.assertRaises(PydanticValidationError):
                    setattr(target, field, value)

    def test_matrix_is_an_immutable_tuple_of_tuples(self) -> None:
        homography = PlaneHomography(**homography_input())
        with self.assertRaises(TypeError):
            homography.image_to_plane[0] = (1.0, 0.0, 0.0)  # type: ignore[index]
        with self.assertRaises(TypeError):
            homography.image_to_plane[0][0] = 1.0  # type: ignore[index]

    def test_homographies_are_hashable(self) -> None:
        data = homography_input(id=HOMOGRAPHY_ID)
        self.assertEqual(hash(PlaneHomography(**data)), hash(PlaneHomography(**data)))


class SerializationTests(unittest.TestCase):
    def test_json_round_trip_preserves_every_entry(self) -> None:
        original = PlaneHomography(
            **homography_input(id=HOMOGRAPHY_ID, producer={"name": "shapein3d-calibration"})
        )
        restored = PlaneHomography.model_validate_json(original.model_dump_json())
        self.assertEqual(restored, original)
        self.assertEqual(restored.image_to_plane, PERSPECTIVE)

    def test_extreme_scales_round_trip_exactly(self) -> None:
        for k in (1e-150, math.ulp(0.0), 1e150):
            original = PlaneHomography(**homography_input(image_to_plane=scaled(IDENTITY, k)))
            with self.subTest(k=k):
                self.assertEqual(
                    PlaneHomography.model_validate_json(original.model_dump_json()), original
                )

    def test_serialized_form(self) -> None:
        homography = PlaneHomography(**homography_input(id=HOMOGRAPHY_ID))
        self.assertEqual(
            json.loads(homography.model_dump_json()),
            {
                "id": str(HOMOGRAPHY_ID),
                "kind": "plane_homography",
                "observation_id": str(OBSERVATION_ID),
                "image_to_plane": [list(row) for row in PERSPECTIVE],
                "producer": None,
            },
        )


class SchemaTests(unittest.TestCase):
    def test_closed_schema_with_descriptions(self) -> None:
        schema = PlaneHomography.model_json_schema()
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(set(schema["required"]), {"kind", "observation_id", "image_to_plane"})
        for field_name, field in schema["properties"].items():
            with self.subTest(field=field_name):
                self.assertTrue(field.get("description"))

    def test_matrix_schema_is_three_by_three(self) -> None:
        matrix = PlaneHomography.model_json_schema()["properties"]["image_to_plane"]
        self.assertEqual((matrix["minItems"], matrix["maxItems"]), (3, 3))
        self.assertEqual(len(matrix["prefixItems"]), 3)
        for row in matrix["prefixItems"]:
            self.assertEqual((row["minItems"], row["maxItems"]), (3, 3))
            self.assertEqual([item["type"] for item in row["prefixItems"]], ["number"] * 3)

    def test_kind_schema(self) -> None:
        kind = PlaneHomography.model_json_schema()["properties"]["kind"]
        self.assertEqual(kind["const"], "plane_homography")

    def test_matrix_description_states_the_semantics(self) -> None:
        description = PlaneHomography.model_json_schema()["properties"]["image_to_plane"]["description"]
        for phrase in (
            "(u, v, w) = matrix @ (x, y, 1)",
            "plane point (u / w, v / w)",
            "Valid only for points on that plane",
            "Defined up to a nonzero scale factor",
            "m22 = 1 is the recommended, unenforced normalization",
            "numerical conditioning is not checked",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, description)


class ExportTests(unittest.TestCase):
    def test_public_names_are_exported(self) -> None:
        for name in ("PlaneHomography", "CalibrationKind"):
            with self.subTest(name=name):
                self.assertIn(name, contracts.__all__)
                self.assertTrue(hasattr(contracts, name))

    def test_matrix_type_is_not_exported(self) -> None:
        for name in ("Matrix3x3", "_Row", "_Entry"):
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
