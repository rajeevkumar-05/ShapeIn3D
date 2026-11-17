"""Dimension and constraint verification: tolerance boundaries, units, classification, no false pass."""

import inspect
import unittest

from pydantic import ValidationError

from shapein3d.contracts import LengthUnit
from shapein3d.geometry import Mesh3D, TriangleFace, convert_mesh_unit, tessellate_box
from shapein3d.verification import (
    CheckCode,
    CheckStatus,
    FailureClass,
    NotRunReason,
    ScalarConstraint,
    Tolerance,
    VerificationOutcome,
    VerificationSpec,
    dimension_checks,
    verify_mesh,
)

EXACT = Tolerance(absolute=0.0, relative=0.0)


def constraint(expected: float, absolute: float = 0.0, relative: float = 0.0) -> ScalarConstraint:
    return ScalarConstraint(expected=expected, tolerance=Tolerance(absolute=absolute, relative=relative))


def spec(unit: LengthUnit = LengthUnit.MM, **fields: ScalarConstraint) -> VerificationSpec:
    return VerificationSpec(unit=unit, **fields)


def result(mesh: Mesh3D, verification_spec: VerificationSpec, code: CheckCode):  # type: ignore[no-untyped-def]
    found = verify_mesh(mesh, verification_spec).get(code)
    assert found is not None
    return found


BOX = tessellate_box(2, 4, 8)  # volume 64, area 112


class ToleranceBoundaryTests(unittest.TestCase):
    def test_exact_match_passes_and_any_difference_fails_with_zero_tolerance(self) -> None:
        self.assertEqual(result(BOX, spec(extent_x=constraint(2.0)), CheckCode.EXTENT_X).status, CheckStatus.PASSED)
        for expected in (2.0000001, 1.9999999):
            with self.subTest(expected=expected):
                self.assertEqual(result(BOX, spec(extent_x=constraint(expected)), CheckCode.EXTENT_X).status, CheckStatus.FAILED)

    def test_the_absolute_boundary_passes_and_beyond_it_fails(self) -> None:
        for expected, status in ((2.5, CheckStatus.PASSED), (1.5, CheckStatus.PASSED), (2.5000001, CheckStatus.FAILED), (1.4999999, CheckStatus.FAILED)):
            with self.subTest(expected=expected):
                self.assertEqual(result(BOX, spec(extent_x=constraint(expected, absolute=0.5)), CheckCode.EXTENT_X).status, status)

    def test_the_relative_boundary_is_taken_of_the_expected_value(self) -> None:
        # expected 4 and relative 0.5 allow exactly 2; the measured extent 2.0 is 2 away
        for relative, status in ((0.5, CheckStatus.PASSED), (0.4999999, CheckStatus.FAILED), (0.75, CheckStatus.PASSED)):
            with self.subTest(relative=relative):
                self.assertEqual(result(BOX, spec(extent_x=constraint(4.0, relative=relative)), CheckCode.EXTENT_X).status, status)

    def test_the_larger_of_the_two_tolerances_applies(self) -> None:
        loose = result(BOX, spec(extent_x=constraint(2.5, absolute=0.5, relative=0.01)), CheckCode.EXTENT_X)
        self.assertEqual(loose.status, CheckStatus.PASSED)
        self.assertEqual(loose.allowed_deviation, 0.5)

    def test_results_carry_expected_actual_and_allowed_deviation(self) -> None:
        found = result(BOX, spec(extent_y=constraint(4.5, absolute=1.0)), CheckCode.EXTENT_Y)
        self.assertEqual((found.expected, found.actual, found.allowed_deviation, found.unit), (4.5, 4.0, 1.0, LengthUnit.MM))
        self.assertIsNone(found.failure_class)

    def test_a_failure_is_an_execution_error(self) -> None:
        found = result(BOX, spec(extent_z=constraint(9.0)), CheckCode.EXTENT_Z)
        self.assertEqual((found.status, found.failure_class), (CheckStatus.FAILED, FailureClass.EXECUTION_ERROR))

    def test_tolerances_have_no_default_and_must_not_be_negative(self) -> None:
        with self.assertRaises(ValidationError):
            ScalarConstraint(expected=1.0)  # type: ignore[call-arg]
        with self.assertRaises(ValidationError):
            Tolerance(absolute=0.0)  # type: ignore[call-arg]
        with self.assertRaises(ValidationError):
            Tolerance(absolute=-1.0, relative=0.0)
        with self.assertRaises(ValidationError):
            Tolerance(absolute=0.0, relative=float("nan"))


class ConstraintTypeTests(unittest.TestCase):
    def test_extents_volume_area_and_counts_pass_and_fail(self) -> None:
        good = spec(
            extent_x=constraint(2.0, absolute=1e-9),
            extent_y=constraint(4.0, absolute=1e-9),
            extent_z=constraint(8.0, absolute=1e-9),
            volume=constraint(64.0, relative=1e-9),
            surface_area=constraint(112.0, relative=1e-9),
            vertex_count=constraint(8),
            face_count=constraint(12),
        )
        report = verify_mesh(BOX, good)
        self.assertTrue(report.verified, [c for c in report.checks if c.status != CheckStatus.PASSED])
        bad = {
            CheckCode.EXTENT_X: spec(extent_x=constraint(3.0)),
            CheckCode.EXTENT_Y: spec(extent_y=constraint(3.0)),
            CheckCode.EXTENT_Z: spec(extent_z=constraint(3.0)),
            CheckCode.VOLUME: spec(volume=constraint(60.0)),
            CheckCode.SURFACE_AREA: spec(surface_area=constraint(100.0)),
            CheckCode.VERTEX_COUNT: spec(vertex_count=constraint(9)),
            CheckCode.FACE_COUNT: spec(face_count=constraint(13)),
        }
        for code, wrong in bad.items():
            with self.subTest(code=code):
                report = verify_mesh(BOX, wrong)
                self.assertEqual(report.get(code).status, CheckStatus.FAILED)  # type: ignore[union-attr]
                self.assertFalse(report.verified)
                self.assertEqual(report.outcome, VerificationOutcome.FAILED)

    def test_counts_are_never_scaled_by_units(self) -> None:
        inches = convert_mesh_unit(BOX, LengthUnit.IN)
        found = result(inches, spec(LengthUnit.MM, face_count=constraint(12)), CheckCode.FACE_COUNT)
        self.assertEqual(found.status, CheckStatus.PASSED)
        self.assertIsNone(found.unit)

    def test_geometric_expectations_must_be_positive(self) -> None:
        for name in ("extent_x", "extent_y", "extent_z", "volume", "surface_area"):
            with self.subTest(name=name), self.assertRaises(ValidationError):
                spec(**{name: constraint(0.0)})
        spec(vertex_count=constraint(0))  # a count may be zero

    def test_the_unreferenced_vertex_does_not_stretch_the_extent(self) -> None:
        from shapein3d.contracts import Vector3D

        mesh = Mesh3D(
            vertices=(*BOX.vertices, Vector3D(x=100.0, y=0.0, z=0.0)),
            faces=BOX.faces,
            unit=BOX.unit,
            coordinate_convention=BOX.coordinate_convention,
        )
        self.assertEqual(result(mesh, spec(extent_x=constraint(2.0)), CheckCode.EXTENT_X).status, CheckStatus.PASSED)


class UnitTests(unittest.TestCase):
    def test_a_mesh_in_other_units_is_compared_in_the_spec_unit(self) -> None:
        inches = convert_mesh_unit(BOX, LengthUnit.IN)
        report = verify_mesh(
            inches,
            spec(
                LengthUnit.MM,
                extent_x=constraint(2.0, relative=1e-12),
                volume=constraint(64.0, relative=1e-12),
                surface_area=constraint(112.0, relative=1e-12),
            ),
        )
        self.assertTrue(report.verified, [c for c in report.checks if c.status != CheckStatus.PASSED])
        found = report.get(CheckCode.VOLUME)
        assert found is not None
        self.assertEqual(found.unit, LengthUnit.MM)
        self.assertAlmostEqual(found.actual, 64.0, places=9)  # type: ignore[arg-type]

    def test_a_unit_mismatch_cannot_pass_by_accident(self) -> None:
        # 2 in is not 2 mm
        inches = tessellate_box(2, 2, 2, unit=LengthUnit.IN)
        self.assertEqual(result(inches, spec(LengthUnit.MM, extent_x=constraint(2.0, absolute=0.1)), CheckCode.EXTENT_X).status, CheckStatus.FAILED)
        self.assertEqual(result(inches, spec(LengthUnit.IN, extent_x=constraint(2.0)), CheckCode.EXTENT_X).status, CheckStatus.PASSED)
        self.assertEqual(result(inches, spec(LengthUnit.MM, extent_x=constraint(50.8, absolute=1e-9)), CheckCode.EXTENT_X).status, CheckStatus.PASSED)
        self.assertEqual(result(inches, spec(LengthUnit.MM, volume=constraint(8 * 25.4**3, relative=1e-9)), CheckCode.VOLUME).status, CheckStatus.PASSED)
        self.assertEqual(result(inches, spec(LengthUnit.MM, volume=constraint(8.0, relative=1e-9)), CheckCode.VOLUME).status, CheckStatus.FAILED)


class NotRunTests(unittest.TestCase):
    def open_mesh(self) -> Mesh3D:
        return Mesh3D(
            vertices=BOX.vertices,
            faces=BOX.faces[1:],
            unit=BOX.unit,
            coordinate_convention=BOX.coordinate_convention,
        )

    def test_a_volume_constraint_on_an_open_mesh_is_not_run_never_passed(self) -> None:
        found = result(self.open_mesh(), spec(volume=constraint(64.0, relative=1.0)), CheckCode.VOLUME)
        self.assertEqual(found.status, CheckStatus.NOT_RUN)
        self.assertEqual(found.reason, NotRunReason.NOT_CLOSED_SOLID)
        self.assertEqual(found.failure_class, FailureClass.EXECUTION_ERROR)

    def test_an_empty_mesh_cannot_meet_dimensions(self) -> None:
        empty = Mesh3D(vertices=(), faces=(), unit=LengthUnit.MM, coordinate_convention="shapein3d_rh_z_up_v1")
        report = verify_mesh(
            empty,
            spec(extent_x=constraint(1.0, relative=1.0), volume=constraint(1.0, relative=1.0), surface_area=constraint(1.0, relative=1.0)),
        )
        for code in (CheckCode.EXTENT_X, CheckCode.VOLUME, CheckCode.SURFACE_AREA):
            self.assertEqual(report.get(code).status, CheckStatus.NOT_RUN)  # type: ignore[union-attr]
            self.assertEqual(report.get(code).reason, NotRunReason.EMPTY_MESH)  # type: ignore[union-attr]
        self.assertFalse(report.verified)

    def test_a_value_beyond_float_range_is_a_kernel_limit(self) -> None:
        huge = convert_mesh_unit(tessellate_box(1e300, 1e300, 1e300), LengthUnit.MM)
        found = result(huge, spec(volume=constraint(1.0, relative=1.0)), CheckCode.VOLUME)
        self.assertEqual(found.status, CheckStatus.NOT_RUN)
        self.assertEqual(found.failure_class, FailureClass.KERNEL_LIMIT)

    def test_disabling_self_intersection_keeps_a_matching_mesh_unverified(self) -> None:
        report = verify_mesh(BOX, spec(extent_x=constraint(2.0)), check_self_intersection=False)
        self.assertEqual(report.get(CheckCode.EXTENT_X).status, CheckStatus.PASSED)  # type: ignore[union-attr]
        self.assertEqual(report.outcome, VerificationOutcome.INCOMPLETE)


class SpecificationConsistencyTests(unittest.TestCase):
    def test_a_volume_larger_than_the_box_is_a_specification_error(self) -> None:
        contradictory = spec(
            extent_x=constraint(2.0), extent_y=constraint(2.0), extent_z=constraint(2.0), volume=constraint(9.0)
        )
        report = verify_mesh(tessellate_box(2, 2, 2), contradictory)
        found = report.get(CheckCode.SPECIFICATION_CONSISTENCY)
        assert found is not None
        self.assertEqual((found.status, found.failure_class), (CheckStatus.FAILED, FailureClass.SPECIFICATION_ERROR))
        self.assertIn(FailureClass.SPECIFICATION_ERROR, report.failure_classes)
        self.assertFalse(report.verified)

    def test_tolerance_can_make_a_volume_reachable(self) -> None:
        roomy = spec(extent_x=constraint(2.0, absolute=1.0), extent_y=constraint(2.0), extent_z=constraint(2.0), volume=constraint(12.0))
        self.assertEqual(result(tessellate_box(2, 2, 2), roomy, CheckCode.SPECIFICATION_CONSISTENCY).status, CheckStatus.PASSED)

    def test_an_area_too_small_for_the_volume_is_a_specification_error(self) -> None:
        # the smallest surface enclosing volume 1000 is a sphere: 36*pi*1e6 ** (1/3) is about 483.6
        impossible = spec(volume=constraint(1000.0), surface_area=constraint(100.0))
        self.assertEqual(result(BOX, impossible, CheckCode.SPECIFICATION_CONSISTENCY).failure_class, FailureClass.SPECIFICATION_ERROR)
        possible = spec(volume=constraint(1000.0), surface_area=constraint(600.0))
        self.assertEqual(result(BOX, possible, CheckCode.SPECIFICATION_CONSISTENCY).status, CheckStatus.PASSED)

    def test_the_check_is_absent_when_nothing_can_contradict(self) -> None:
        self.assertIsNone(verify_mesh(BOX, spec(extent_x=constraint(2.0))).get(CheckCode.SPECIFICATION_CONSISTENCY))


class NoFalsePassTests(unittest.TestCase):
    def test_verify_mesh_accepts_no_review_or_status_input(self) -> None:
        parameters = set(inspect.signature(verify_mesh).parameters)
        self.assertEqual(parameters, {"mesh", "spec", "limits", "check_self_intersection"})
        for forbidden in ("review", "approved", "status", "verified", "measurement_status"):
            self.assertNotIn(forbidden, parameters)
        for model in (VerificationSpec, ScalarConstraint, Tolerance):
            for name in model.model_fields:
                self.assertNotIn("review", name)
                self.assertNotIn("verified", name)

    def test_dimensions_matching_a_broken_mesh_do_not_verify_it(self) -> None:
        open_mesh = Mesh3D(vertices=BOX.vertices, faces=BOX.faces[1:], unit=BOX.unit, coordinate_convention=BOX.coordinate_convention)
        report = verify_mesh(open_mesh, spec(extent_x=constraint(2.0), extent_y=constraint(4.0), extent_z=constraint(8.0)))
        self.assertEqual(report.get(CheckCode.EXTENT_X).status, CheckStatus.PASSED)  # type: ignore[union-attr]
        self.assertFalse(report.verified)

    def test_a_report_without_a_spec_verifies_integrity_only(self) -> None:
        report = verify_mesh(BOX)
        self.assertTrue(report.verified)
        self.assertEqual({c.code for c in report.checks} & {CheckCode.EXTENT_X, CheckCode.VOLUME}, set())

    def test_the_outcome_is_computed_and_cannot_be_supplied(self) -> None:
        report = verify_mesh(BOX)
        self.assertNotIn("outcome", type(report).model_fields)
        self.assertEqual(report.model_dump()["outcome"], "verified")
        with self.assertRaises(ValidationError):
            type(report).model_validate({**report.model_dump(), "checks": ()} | {"outcome": "verified"})

    def test_reports_are_deterministic(self) -> None:
        full = spec(extent_x=constraint(2.0), volume=constraint(64.0, relative=1e-9), face_count=constraint(12))
        self.assertEqual(verify_mesh(BOX, full).model_dump_json(), verify_mesh(BOX, full).model_dump_json())
        self.assertEqual(verify_mesh(BOX, full).mesh_digest, verify_mesh(tessellate_box(2, 4, 8), full).mesh_digest)

    def test_wrong_argument_types_are_rejected(self) -> None:
        with self.assertRaises(TypeError):
            verify_mesh(BOX, {"unit": "mm"})  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            dimension_checks("mesh", spec())  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            dimension_checks(BOX, None)  # type: ignore[arg-type]

    def test_a_face_index_beyond_the_vertices_cannot_be_built(self) -> None:
        with self.assertRaises(ValidationError):
            Mesh3D(
                vertices=BOX.vertices[:3],
                faces=(TriangleFace(v0=0, v1=1, v2=5),),
                unit=LengthUnit.MM,
                coordinate_convention="shapein3d_rh_z_up_v1",
            )


if __name__ == "__main__":
    unittest.main()
