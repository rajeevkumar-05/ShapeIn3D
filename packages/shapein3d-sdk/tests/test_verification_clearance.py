"""Clearance requirements and their assembly verification (M014-T02, tasks 3 and 4).

Expected distances are derived by hand from boxes with exactly representable coordinates. The M014-T01 compatibility
promise is checked against serializations stored from the M014-T01 sources (``fixtures/assembly_v1``, written by
``assembly_compat_cases`` at commit 1049ce2).
"""

import inspect
import json
import subprocess
import sys
import unittest
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from unittest import mock

import assembly_compat_cases as compat
from pydantic import ValidationError
from shapein3d import verification
from shapein3d.contracts import LengthUnit, Vector3D
from shapein3d.geometry import (
    ClearanceLimits,
    InterferenceKind,
    InterferenceLimits,
    InterferenceReason,
    Mesh3D,
    TessellationSettings,
    TriangleFace,
    tessellate_box,
    tessellate_sphere,
    unit_factor,
)
from shapein3d.geometry import distance as distance_module
from shapein3d.verification import (
    AssemblyPairResult,
    AssemblySpec,
    AssemblyVerificationReport,
    CheckCode,
    CheckStatus,
    ClearanceMeasurement,
    ClearanceOutcome,
    ClearanceOverride,
    ClearanceRequirement,
    FailureClass,
    NotRunReason,
    VerificationOutcome,
    verify_assembly,
)
from shapein3d.verification.clearance import decide, required_squared

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "assembly_v1"
MM, CM, IN, M, FT = LengthUnit.MM, LengthUnit.CM, LengthUnit.IN, LengthUnit.M, LengthUnit.FT
K = InterferenceKind
OUT = ClearanceOutcome


def box(sx: float, sy: float, sz: float, at: tuple[float, float, float] = (0.0, 0.0, 0.0), unit: LengthUnit = MM) -> Mesh3D:
    m = tessellate_box(sx, sy, sz, unit=unit)
    return m.model_copy(update={"vertices": tuple(Vector3D(x=v.x + at[0], y=v.y + at[1], z=v.z + at[2]) for v in m.vertices)})


def open_box(sx: float, at: tuple[float, float, float]) -> Mesh3D:
    m = box(sx, sx, sx, at)
    return Mesh3D(vertices=m.vertices, faces=m.faces[:-2], unit=m.unit, coordinate_convention=m.coordinate_convention)


def without_messages(data: object) -> object:
    """``data`` without the computed ``message`` of every ``CheckResult`` (output only, never accepted as input)."""
    if isinstance(data, dict):
        return {k: without_messages(v) for k, v in data.items() if k != "message"}
    if isinstance(data, (list, tuple)):
        return [without_messages(v) for v in data]
    return data


def requirement(minimum: object = "2", unit: LengthUnit = MM, **options: object) -> ClearanceRequirement:
    return ClearanceRequirement(minimum=minimum, unit=unit, **options)  # type: ignore[arg-type]


def pair_result(
    a: Mesh3D, b: Mesh3D, minimum: object = "2", unit: LengthUnit = MM, *, touching_is_failure: bool = False, limits: ClearanceLimits | None = None
) -> AssemblyPairResult:
    req = requirement(minimum, unit, limits=limits or ClearanceLimits())
    report = verify_assembly({"a": a, "b": b}, AssemblySpec(clearance=req, touching_is_failure=touching_is_failure))
    return report.pairs[0]


def moved(m: Mesh3D, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> Mesh3D:
    return m.model_copy(update={"vertices": tuple(Vector3D(x=v.x + x, y=v.y + y, z=v.z + z) for v in m.vertices)})


SPHERE = tessellate_sphere(1.0, TessellationSettings(sphere_rings=8, sphere_sectors=16))
NEAR = moved(SPHERE, 2.5, 0.25)
"""SPHERE and NEAR: d2 = 0.2906991...; a search stopped after one exact test proves only L2 = 1/4 (the box bound)."""


def triangle_at(x: float) -> Mesh3D:
    return Mesh3D(
        vertices=(Vector3D(x=x, y=0.0, z=0.0), Vector3D(x=x, y=1.0, z=0.0), Vector3D(x=x, y=0.0, z=1.0)),
        faces=(TriangleFace(v0=0, v1=1, v2=2),),
        unit=MM,
        coordinate_convention="shapein3d_rh_z_up_v1",
    )


# -- task 3: requirement values ----------------------------------------------------------------------------


class RequirementValueTests(unittest.TestCase):
    def test_accepted_inputs(self) -> None:
        for value, expected in (
            (Decimal("0.2"), Decimal("0.2")),
            ("0.2", Decimal("0.2")),
            (2, Decimal(2)),
            (0, Decimal(0)),
            ("1E+2", Decimal(100)),
            ("2.000000000000000000001", Decimal("2.000000000000000000001")),
            (Decimal("-0"), Decimal(0)),
        ):
            with self.subTest(value=value):
                req = requirement(value)
                self.assertIsInstance(req.minimum, Decimal)
                self.assertEqual(req.minimum, expected)
                self.assertFalse(req.minimum.is_signed())

    def test_rejected_inputs(self) -> None:
        for value in (
            0.2, 2.0, True, False, -1, "-0.1", Decimal("-1"), "nan", "NaN", "inf", "-Infinity", Decimal("NaN"), Decimal("sNaN"),
            Decimal("Infinity"), "abc", "", None, [1], {"value": 1}, Fraction(1, 5), "1" * 101, "1E+101", "1E-101",
        ):  # fmt: skip
            with self.subTest(value=value), self.assertRaises(ValidationError):
                requirement(value)
            with self.subTest(override=value), self.assertRaises(ValidationError):
                ClearanceOverride(pair=("a", "b"), minimum=value)  # type: ignore[arg-type]

    def test_unit_is_required_and_validated(self) -> None:
        with self.assertRaises(ValidationError):
            ClearanceRequirement(minimum="1")  # type: ignore[call-arg]
        for unit in ("furlong", "", None, 1):
            with self.subTest(unit=unit), self.assertRaises(ValidationError):
                ClearanceRequirement(minimum="1", unit=unit)  # type: ignore[arg-type]
        self.assertEqual(ClearanceRequirement(minimum="1", unit="in").unit, IN)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            ClearanceRequirement(minimum="1", unit=MM, tolerance="0.1")  # type: ignore[call-arg]

    def test_json_keeps_the_decimal_string(self) -> None:
        req = requirement(Decimal("0.2"), CM, overrides=(ClearanceOverride(pair=("b", "a"), minimum="0.25"),))
        text = req.model_dump_json()
        data = json.loads(text)
        self.assertEqual((data["minimum"], data["overrides"][0]["minimum"]), ("0.2", "0.25"))
        self.assertEqual(req.model_dump(mode="json")["minimum"], "0.2")
        self.assertIsInstance(req.model_dump()["minimum"], Decimal)
        again = ClearanceRequirement.model_validate_json(text)
        self.assertEqual(again, req)
        self.assertEqual(str(again.minimum), "0.2")
        self.assertEqual(ClearanceRequirement.model_validate(req.model_dump()), req)
        self.assertEqual(requirement("0.20").model_dump(mode="json")["minimum"], "0.20")  # the written digits are kept

    def test_json_numbers_are_rejected_as_floats(self) -> None:
        with self.assertRaises(ValidationError):
            ClearanceRequirement.model_validate_json('{"minimum": 0.2, "unit": "mm"}')
        self.assertEqual(ClearanceRequirement.model_validate_json('{"minimum": 2, "unit": "mm"}').minimum, Decimal(2))

    def test_limits_default_and_validation(self) -> None:
        self.assertEqual(requirement().limits, ClearanceLimits())
        with self.assertRaises(ValidationError):
            requirement(limits={"max_faces": 0})


class UnitConversionTests(unittest.TestCase):
    def test_exact_examples(self) -> None:
        self.assertEqual(required_squared(Decimal("0.2"), CM, MM), (4, 1))  # exactly 2 mm
        self.assertEqual(required_squared(Decimal("1"), IN, MM), (127**2, 5**2))  # 127/5 mm
        self.assertEqual(required_squared(Decimal("2"), MM, CM), (1, 25))  # 0.2 cm
        self.assertEqual(required_squared(Decimal("1"), FT, IN), (144, 1))
        self.assertEqual(required_squared(Decimal("0.001"), M, MM), (1, 1))
        self.assertEqual(required_squared(Decimal(0), IN, MM), (0, 1))

    def test_equivalent_values_in_different_units(self) -> None:
        self.assertEqual(required_squared(Decimal("25.4"), MM, MM), required_squared(Decimal("1"), IN, MM))
        self.assertEqual(required_squared(Decimal("2.54"), CM, IN), required_squared(Decimal("1"), IN, IN))
        for value, unit in ((Decimal("0.3"), CM), (Decimal("7.25"), IN), (Decimal("0.0125"), M)):
            there = Fraction(required_squared(value, unit, MM)[0], required_squared(value, unit, MM)[1])
            back = there * unit_factor(MM, unit) ** 2
            self.assertEqual(back, Fraction(value) ** 2)

    def test_a_float_would_not_be_exact(self) -> None:
        self.assertNotEqual(Fraction(0.2) * unit_factor(CM, MM), 2)  # why floats are rejected
        self.assertEqual(Fraction(Decimal("0.2")) * unit_factor(CM, MM), 2)


# -- task 3: overrides -------------------------------------------------------------------------------------


class OverrideTests(unittest.TestCase):
    def test_pairs_are_normalized_and_sorted(self) -> None:
        req = requirement(overrides=[ClearanceOverride(pair=("z", "b"), minimum=1), ClearanceOverride(pair=["c", "a"], minimum="3")])
        self.assertEqual([o.pair for o in req.overrides], [("a", "c"), ("b", "z")])

    def test_precedence(self) -> None:
        req = requirement("2", overrides=[ClearanceOverride(pair=("a", "b"), minimum="5")])
        self.assertEqual(req.minimum_for("b", "a"), (Decimal("5"), True))
        self.assertEqual(req.minimum_for("a", "c"), (Decimal("2"), False))

    def test_invalid_overrides(self) -> None:
        for pair in (("a", "a"), ("", "b"), ("a" * 201, "b"), ("a",), ("a", "b", "c"), "ab", ("a", 1)):
            with self.subTest(pair=pair), self.assertRaises(ValidationError):
                ClearanceOverride(pair=pair, minimum=1)  # type: ignore[arg-type]
        for minimums in (("1", "1"), ("1", "2")):
            with self.subTest(minimums=minimums), self.assertRaises(ValidationError):
                requirement(overrides=[ClearanceOverride(pair=("a", "b"), minimum=minimums[0]), ClearanceOverride(pair=("b", "a"), minimum=minimums[1])])

    def test_unknown_components_and_excluded_pairs(self) -> None:
        parts = {"a": box(1, 1, 1), "b": box(1, 1, 1, (3, 0, 0)), "c": box(1, 1, 1, (6, 0, 0))}
        with self.assertRaisesRegex(ValueError, "do not exist"):
            verify_assembly(parts, AssemblySpec(clearance=requirement(overrides=[ClearanceOverride(pair=("a", "x"), minimum=1)])))
        spec = AssemblySpec(pairs=(("a", "b"),), clearance=requirement(overrides=[ClearanceOverride(pair=("a", "c"), minimum=1)]))
        with self.assertRaisesRegex(ValueError, "not checked"):
            verify_assembly(parts, spec)
        listed = AssemblySpec(pairs=(("b", "a"),), clearance=requirement(overrides=[ClearanceOverride(pair=("b", "a"), minimum="2.5")]))
        result = verify_assembly(parts, listed).pairs[0]
        self.assertEqual((result.clearance.required, result.clearance.overridden), (Decimal("2.5"), True))  # type: ignore[union-attr]


# -- task 3: decision rules --------------------------------------------------------------------------------


class DecisionTests(unittest.TestCase):
    def distance(self, lower: tuple[int, int], upper: tuple[int, int] | None, complete: bool) -> object:
        a, b = box(1, 1, 1), box(1, 1, 1, (3, 0, 0))
        full = distance_module.minimum_distance(a, b)
        if complete:
            return full
        return full.model_copy(update={"status": "indeterminate", "reason": InterferenceReason.WORK_BUDGET, "exact_squared_distance": None,
                                       "approximate_distance": None, "lower_squared_distance": lower, "upper_squared_distance": upper,
                                       "closest_faces": None if upper is None else full.closest_faces})  # fmt: skip

    def test_every_row_of_the_table(self) -> None:
        exact4 = distance_module.minimum_distance(box(1, 1, 1), box(1, 1, 1, (3, 0, 0)))  # d2 = 4
        partial = self.distance((1, 1), (9, 1), complete=False)  # 1 <= d2 <= 9
        for kind in (K.INTERSECTING, K.CONTAINS, K.CONTAINED):
            for r2 in ((0, 1), (4, 1), None):
                self.assertIs(decide(kind, exact4, r2), OUT.VIOLATED)
                self.assertIs(decide(kind, None, r2), OUT.VIOLATED)
        self.assertIs(decide(K.TOUCHING, None, (0, 1)), OUT.SATISFIED)
        self.assertIs(decide(K.TOUCHING, None, (1, 10**30)), OUT.VIOLATED)
        self.assertIs(decide(K.SEPARATE, exact4, (4, 1)), OUT.SATISFIED)  # equality satisfies
        self.assertIs(decide(K.SEPARATE, exact4, (4 * 10**42 + 1, 10**42)), OUT.VIOLATED)
        self.assertIs(decide(K.SEPARATE, exact4, (0, 1)), OUT.SATISFIED)
        self.assertIs(decide(K.SEPARATE, partial, (1, 1)), OUT.SATISFIED)  # L2 >= R2 proven without the exact value
        self.assertIs(decide(K.SEPARATE, partial, (10, 1)), OUT.VIOLATED)  # U2 < R2 proven
        self.assertIs(decide(K.SEPARATE, partial, (9, 1)), OUT.UNDETERMINED)
        self.assertIs(decide(K.SEPARATE, partial, (2, 1)), OUT.UNDETERMINED)
        self.assertIs(decide(K.SEPARATE, None, (4, 1)), OUT.UNDETERMINED)
        self.assertIs(decide(K.INDETERMINATE, exact4, (4, 1)), OUT.UNDETERMINED)  # never satisfied
        self.assertIs(decide(K.INDETERMINATE, exact4, (0, 1)), OUT.UNDETERMINED)
        self.assertIs(decide(K.INDETERMINATE, exact4, (5, 1)), OUT.VIOLATED)
        self.assertIs(decide(K.INDETERMINATE, None, (5, 1)), OUT.UNDETERMINED)
        self.assertIs(decide(K.SEPARATE, exact4, None), OUT.UNDETERMINED)  # different units
        no_upper = self.distance((1, 1), None, complete=False)
        self.assertIs(decide(K.SEPARATE, no_upper, (10**9, 1)), OUT.UNDETERMINED)

    def test_the_measurement_model_enforces_the_decision(self) -> None:
        with self.assertRaises(ValidationError):
            ClearanceMeasurement(required="1", unit=MM, overridden=False, required_squared=(1, 1), basis=K.TOUCHING, distance=None, outcome=OUT.SATISFIED)
        ok = ClearanceMeasurement(required="0", unit=MM, overridden=False, required_squared=(0, 1), basis=K.TOUCHING, distance=None, outcome=OUT.SATISFIED)
        self.assertEqual(ClearanceMeasurement.model_validate_json(ok.model_dump_json()), ok)
        with self.assertRaises(ValidationError):
            ClearanceMeasurement(required=0.0, unit=MM, overridden=False, required_squared=(0, 1), basis=K.TOUCHING, distance=None, outcome=OUT.SATISFIED)


# -- task 4: pair verification -----------------------------------------------------------------------------


class PairTests(unittest.TestCase):
    def check(self, result: AssemblyPairResult, outcome: ClearanceOutcome, status: CheckStatus) -> None:
        assert result.clearance is not None and result.clearance_check is not None
        self.assertIs(result.clearance.outcome, outcome)
        self.assertIs(result.clearance_check.status, status)
        self.assertIs(result.clearance_check.code, CheckCode.ASSEMBLY_CLEARANCE)
        self.assertIs(result.check.code, CheckCode.ASSEMBLY_INTERFERENCE)

    def test_separate_compliant_and_violating(self) -> None:
        a, b = box(1, 1, 1), box(1, 1, 1, (4, 0, 0))  # faces 3 mm apart
        self.check(pair_result(a, b, "2"), OUT.SATISFIED, CheckStatus.PASSED)
        violated = pair_result(a, b, "4")
        self.check(violated, OUT.VIOLATED, CheckStatus.FAILED)
        self.assertEqual((violated.clearance_check.failure_class, violated.check.status), (FailureClass.EXECUTION_ERROR, CheckStatus.PASSED))  # type: ignore[union-attr]
        self.assertEqual(violated.clearance.distance.exact_squared_distance, (9, 1))  # type: ignore[union-attr]
        self.assertEqual(violated.clearance.required_squared, (16, 1))  # type: ignore[union-attr]

    def test_threshold_equality_and_the_smallest_excess(self) -> None:
        a, b = box(2, 2, 2), box(2, 2, 2, (4, 0, 0))  # facing faces exactly 2 mm apart
        self.check(pair_result(a, b, "2"), OUT.SATISFIED, CheckStatus.PASSED)
        self.check(pair_result(a, b, "0.2", CM), OUT.SATISFIED, CheckStatus.PASSED)
        self.check(pair_result(a, b, "2.000000000000000000001"), OUT.VIOLATED, CheckStatus.FAILED)
        self.check(pair_result(a, b, "1.999999999999999999999"), OUT.SATISFIED, CheckStatus.PASSED)
        self.check(pair_result(a, b, "0"), OUT.SATISFIED, CheckStatus.PASSED)

    def test_irrational_distance_is_compared_exactly(self) -> None:
        a, b = box(1, 1, 1), box(1, 1, 1, (1.5, 1.5, 1.5))  # corner to corner: d = sqrt(3) / 2
        self.check(pair_result(a, b, "0.8660254037844386"), OUT.SATISFIED, CheckStatus.PASSED)  # below sqrt(0.75)
        self.check(pair_result(a, b, "0.8660254037844387"), OUT.VIOLATED, CheckStatus.FAILED)  # above sqrt(0.75)

    def test_touching(self) -> None:
        a, b = box(1, 1, 1), box(1, 1, 1, (1, 0, 0))
        zero = pair_result(a, b, "0")
        self.check(zero, OUT.SATISFIED, CheckStatus.PASSED)
        self.assertEqual((zero.kind, zero.check.status, zero.clearance.distance), (K.TOUCHING, CheckStatus.WARNING, None))  # type: ignore[union-attr]
        self.check(pair_result(a, b, "0.001"), OUT.VIOLATED, CheckStatus.FAILED)
        strict = pair_result(a, b, "0", touching_is_failure=True)  # the touching policy applies to interference only
        self.check(strict, OUT.SATISFIED, CheckStatus.PASSED)
        self.assertIs(strict.check.status, CheckStatus.FAILED)

    def test_intersecting_with_zero_clearance(self) -> None:
        result = pair_result(box(1, 1, 1), box(1, 1, 1, (0.5, 0, 0)), "0")
        self.check(result, OUT.VIOLATED, CheckStatus.FAILED)
        self.assertEqual((result.kind, result.clearance.distance), (K.INTERSECTING, None))  # type: ignore[union-attr]

    def test_contains_and_contained(self) -> None:
        big, small = box(6, 6, 6), box(1, 1, 1)
        contains = pair_result(big, small, "0")
        self.assertIs(contains.kind, K.CONTAINS)
        self.check(contains, OUT.VIOLATED, CheckStatus.FAILED)
        self.assertEqual(contains.clearance.distance.exact_squared_distance, (25, 4))  # type: ignore[union-attr]  # informational
        report = verify_assembly({"inner": small, "outer": big}, AssemblySpec(clearance=requirement("0")))
        self.assertIs(report.pairs[0].kind, K.CONTAINED)
        self.check(report.pairs[0], OUT.VIOLATED, CheckStatus.FAILED)

    def test_indeterminate_interference(self) -> None:
        # An open box inside a closed one: the surfaces are 0.5 apart, but containment cannot be decided.
        a, b = box(2, 2, 2), open_box(1, (0, 0, 0))
        undecided = pair_result(a, b, "0.25")
        self.assertIs(undecided.kind, K.INDETERMINATE)
        self.check(undecided, OUT.UNDETERMINED, CheckStatus.NOT_RUN)
        self.assertEqual((undecided.clearance_check.reason, undecided.clearance_check.failure_class), (NotRunReason.CLEARANCE_UNDETERMINED, None))  # type: ignore[union-attr]
        self.assertEqual(undecided.clearance.distance.exact_squared_distance, (1, 4))  # type: ignore[union-attr]
        self.check(pair_result(a, b, "0"), OUT.UNDETERMINED, CheckStatus.NOT_RUN)  # even R = 0 is not proven
        self.check(pair_result(a, b, "0.6"), OUT.VIOLATED, CheckStatus.FAILED)  # U2 < R2 is proven anyway

    def test_unit_mismatch(self) -> None:
        result = pair_result(box(1, 1, 1), box(1, 1, 1, (5, 0, 0), CM), "1")
        self.check(result, OUT.UNDETERMINED, CheckStatus.NOT_RUN)
        self.assertEqual((result.clearance.required_squared, result.clearance.distance), (None, None))  # type: ignore[union-attr]
        self.assertEqual(result.clearance_check.failure_class, None)  # type: ignore[union-attr]

    def test_indeterminate_distance_and_budget_exhaustion(self) -> None:
        # R = 0.52: R2 = 0.2704 lies between the partial L2 = 0.25 and d2 = 0.2907.
        self.check(pair_result(SPHERE, NEAR, "0.52"), OUT.SATISFIED, CheckStatus.PASSED)
        stopped = pair_result(SPHERE, NEAR, "0.52", limits=ClearanceLimits(max_exact_tests=1))
        self.check(stopped, OUT.UNDETERMINED, CheckStatus.NOT_RUN)
        self.assertEqual((stopped.clearance_check.reason, stopped.clearance_check.failure_class), (NotRunReason.CLEARANCE_UNDETERMINED, FailureClass.KERNEL_LIMIT))  # type: ignore[union-attr]
        distance = stopped.clearance.distance  # type: ignore[union-attr]
        assert distance is not None
        self.assertEqual((distance.status.value, distance.reason, distance.exact_squared_distance), ("indeterminate", InterferenceReason.WORK_BUDGET, None))
        self.assertEqual((distance.lower_squared_distance, distance.upper_squared_distance), ((1, 4), None))  # bounds kept
        # Incomplete searches still prove what their bounds prove.
        self.check(pair_result(SPHERE, NEAR, "0.5", limits=ClearanceLimits(max_exact_tests=1)), OUT.SATISFIED, CheckStatus.PASSED)  # L2 >= 1/4
        violated = pair_result(SPHERE, NEAR, "0.55", limits=ClearanceLimits(max_exact_tests=50))  # U2 = d2 < 0.3025
        self.check(violated, OUT.VIOLATED, CheckStatus.FAILED)
        self.assertEqual(violated.clearance.distance.status.value, "indeterminate")  # type: ignore[union-attr]
        a, b = box(1, 1, 1), box(1, 1, 1, (4, 0, 0))  # d2 = 9; the root boxes' bound is 9 as well
        self.check(pair_result(a, b, "3", limits=ClearanceLimits(max_queue_entries=1)), OUT.SATISFIED, CheckStatus.PASSED)
        numeric = pair_result(triangle_at(5e-324), triangle_at(1e300), "1")
        self.check(numeric, OUT.UNDETERMINED, CheckStatus.NOT_RUN)
        self.assertIs(numeric.clearance.distance.reason, InterferenceReason.NUMERIC_RANGE)  # type: ignore[union-attr]
        self.assertIs(numeric.clearance_check.failure_class, FailureClass.KERNEL_LIMIT)  # type: ignore[union-attr]

    def test_pair_limit(self) -> None:
        parts = {"a": box(1, 1, 1), "b": box(1, 1, 1, (3, 0, 0)), "c": box(1, 1, 1, (6, 0, 0))}
        report = verify_assembly(parts, AssemblySpec(limits=InterferenceLimits(max_pairs=1), clearance=requirement("1")))
        last = report.pairs[-1]
        self.check(last, OUT.UNDETERMINED, CheckStatus.NOT_RUN)
        self.assertEqual((last.clearance_check.reason, last.clearance_check.failure_class), (NotRunReason.PAIR_LIMIT, FailureClass.KERNEL_LIMIT))  # type: ignore[union-attr]
        self.assertIsNone(last.clearance.distance)  # type: ignore[union-attr]
        self.assertIs(report.outcome, VerificationOutcome.INCOMPLETE)


# -- task 4: reports ---------------------------------------------------------------------------------------


PARTS = {
    "base": box(2, 2, 2),
    "lid": box(2, 2, 1, (0, 0, 1.5)),  # touches base
    "right": box(1, 1, 1, (4, 0, 0)),  # 2.5 from base
    "far": box(1, 1, 1, (20, 0, 0)),
}


class ReportTests(unittest.TestCase):
    def test_all_pairs_in_deterministic_order_with_overrides(self) -> None:
        req = requirement(
            "0", overrides=[ClearanceOverride(pair=("right", "base"), minimum="2.5"), ClearanceOverride(pair=("far", "right"), minimum="20")]
        )
        report = verify_assembly(dict(reversed(list(PARTS.items()))), AssemblySpec(clearance=req))
        self.assertEqual([(p.first, p.second) for p in report.pairs], sorted((a, b) for a in PARTS for b in PARTS if a < b))
        outcomes = {(p.first, p.second): (p.clearance.outcome, p.clearance.overridden) for p in report.pairs}  # type: ignore[union-attr]
        self.assertEqual(outcomes[("base", "right")], (OUT.SATISFIED, True))  # exactly 2.5 apart
        self.assertEqual(outcomes[("far", "right")], (OUT.VIOLATED, True))  # 15 apart
        self.assertEqual(outcomes[("base", "lid")], (OUT.SATISFIED, False))  # touching, R = 0
        self.assertIs(report.outcome, VerificationOutcome.FAILED)
        self.assertEqual([(p.first, p.second) for p in report.clearance_failed], [("far", "right")])
        self.assertEqual(report.failed, ())  # the interference checks did not fail
        self.assertEqual(report.clearance, req)
        self.assertEqual(verify_assembly(PARTS, AssemblySpec(clearance=req)), report)  # input order and repetition change nothing

    def test_explicit_pairs(self) -> None:
        report = verify_assembly(PARTS, AssemblySpec(pairs=(("right", "base"), ("far", "base")), clearance=requirement("2")))
        self.assertEqual([(p.first, p.second) for p in report.pairs], [("base", "far"), ("base", "right")])
        self.assertTrue(all(p.clearance_check.status is CheckStatus.PASSED for p in report.pairs))  # type: ignore[union-attr]
        self.assertIs(report.outcome, VerificationOutcome.VERIFIED)

    def test_aggregation(self) -> None:
        apart = {"a": box(1, 1, 1), "b": box(1, 1, 1, (4, 0, 0)), "c": box(1, 1, 1, (0, 4, 0))}
        self.assertIs(verify_assembly(apart, AssemblySpec(clearance=requirement("3"))).outcome, VerificationOutcome.VERIFIED)
        self.assertIs(verify_assembly(apart, AssemblySpec(clearance=requirement("3.5"))).outcome, VerificationOutcome.FAILED)
        spheres = {"a": SPHERE, "b": NEAR}
        incomplete = verify_assembly(spheres, AssemblySpec(clearance=requirement("0.52", limits=ClearanceLimits(max_exact_tests=1))))
        self.assertIs(incomplete.outcome, VerificationOutcome.INCOMPLETE)
        self.assertEqual(len(incomplete.clearance_not_run), 1)
        self.assertEqual(incomplete.not_run, ())  # interference was decided for every pair
        self.assertIs(verify_assembly(spheres).outcome, VerificationOutcome.VERIFIED)  # without clearance, as in M014-T01
        self.assertIs(verify_assembly(apart).outcome, VerificationOutcome.VERIFIED)
        with_open = {"a": box(2, 2, 2), "b": open_box(1, (0, 0, 0))}
        self.assertIs(verify_assembly(with_open, AssemblySpec(clearance=requirement("0"))).outcome, VerificationOutcome.INCOMPLETE)
        # one pair violated, one undetermined: failed wins over not_run
        mixed = {"a": SPHERE, "b": NEAR, "c": box(0.5, 0.5, 0.5, (0, 0, 0))}  # c is inside a
        report = verify_assembly(mixed, AssemblySpec(clearance=requirement("0.52", limits=ClearanceLimits(max_exact_tests=1))))
        self.assertTrue(report.clearance_failed)
        self.assertTrue(report.clearance_not_run)
        self.assertIs(report.outcome, VerificationOutcome.FAILED)

    def test_no_pair(self) -> None:
        report = verify_assembly({"only": box(1, 1, 1)}, AssemblySpec(clearance=requirement("1")))
        self.assertEqual((report.pairs, report.outcome), ((), VerificationOutcome.INCOMPLETE))
        self.assertIsNotNone(report.clearance)

    def test_report_round_trip_with_clearance(self) -> None:
        report = verify_assembly(PARTS, AssemblySpec(clearance=requirement("0.25", CM)))
        text = report.model_dump_json()
        self.assertIn('"required":"0.25"', text)
        self.assertEqual(AssemblyVerificationReport.model_validate(without_messages(json.loads(text))), report)
        self.assertEqual(AssemblyVerificationReport.model_validate(without_messages(report.model_dump())), report)

    def test_report_consistency_is_validated(self) -> None:
        report = verify_assembly(PARTS, AssemblySpec(clearance=requirement("1")))
        data = report.model_dump()
        data["clearance"] = None
        with self.assertRaises(ValidationError):
            AssemblyVerificationReport.model_validate(data)
        pair = report.pairs[0].model_dump()
        pair["clearance_check"] = None
        with self.assertRaises(ValidationError):
            AssemblyPairResult.model_validate(pair)


class SessionTests(unittest.TestCase):
    def test_each_hierarchy_is_built_once_per_call(self) -> None:
        built: list[int] = []
        original = distance_module._MeshData.build

        def counting(self: distance_module._MeshData) -> None:
            built.append(id(self.mesh))
            original(self)

        apart = {"a": box(1, 1, 1), "b": box(1, 1, 1, (4, 0, 0)), "c": box(1, 1, 1, (0, 4, 0)), "d": box(1, 1, 1, (0, 0, 4))}
        with mock.patch.object(distance_module._MeshData, "build", counting):
            report = verify_assembly(apart, AssemblySpec(clearance=requirement("1")))
        self.assertEqual(len(report.pairs), 6)
        self.assertEqual(sorted(built), sorted(id(m) for m in apart.values()))

    def test_budgets_are_shared_in_pair_order(self) -> None:
        apart = {"a": box(1, 1, 1), "b": box(1, 1, 1, (4, 0, 0)), "c": box(1, 1, 1, (0, 4, 0))}
        full = verify_assembly(apart, AssemblySpec(clearance=requirement("1")))
        tests = [p.clearance.distance.exact_tests for p in full.pairs]  # type: ignore[union-attr]
        exactly = verify_assembly(apart, AssemblySpec(clearance=requirement("1", limits=ClearanceLimits(max_exact_tests=sum(tests)))))
        self.assertEqual(exactly, full.model_copy(update={"clearance": exactly.clearance}))
        short = verify_assembly(apart, AssemblySpec(clearance=requirement("1", limits=ClearanceLimits(max_exact_tests=sum(tests) - 1))))
        statuses = [p.clearance.distance.status.value for p in short.pairs]  # type: ignore[union-attr]
        self.assertEqual(statuses, ["complete", "complete", "indeterminate"])  # the last pair runs out
        for full_pair, short_pair in zip(full.pairs, short.pairs):
            d2 = Fraction(*full_pair.clearance.distance.exact_squared_distance)  # type: ignore[union-attr,misc]
            partial = short_pair.clearance.distance  # type: ignore[union-attr]
            self.assertLessEqual(Fraction(*partial.lower_squared_distance), d2)  # type: ignore[union-attr,misc]
            if partial.upper_squared_distance is not None:  # type: ignore[union-attr]
                self.assertLessEqual(d2, Fraction(*partial.upper_squared_distance))  # type: ignore[union-attr]

    def test_repeated_calls_are_identical_and_independent(self) -> None:
        spec = AssemblySpec(clearance=requirement("1"))
        first = verify_assembly(PARTS, spec)
        exhausted = verify_assembly(PARTS, AssemblySpec(clearance=requirement("1", limits=ClearanceLimits(max_exact_tests=1))))
        self.assertTrue(any(p.clearance.distance and not p.clearance.distance.is_complete for p in exhausted.pairs))  # type: ignore[union-attr]
        self.assertEqual(verify_assembly(PARTS, spec), first)  # nothing leaked from the exhausted call
        self.assertEqual(verify_assembly(PARTS, spec).model_dump_json(), first.model_dump_json())


# -- task 4: M014-T01 compatibility ------------------------------------------------------------------------


ENUM_ADDITIONS = {
    "CheckCode": {"assembly_clearance"},
    "NotRunReason": {"clearance_undetermined"},
    "GenerationFailureCode": {"assembly_clearance_failed"},  # placed before assembly_verification_incomplete (README table order)
}
"""Enumeration values added by M014-T02; every M014-T01 value is kept."""


class CompatibilityTests(unittest.TestCase):
    def test_fixture_set(self) -> None:
        self.assertEqual(sorted(p.stem for p in FIXTURES.glob("*.json")), sorted(compat.CASES))

    def test_serializations_are_byte_identical_to_m014_t01(self) -> None:
        for name, build in compat.CASES.items():
            stored = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
            self.assertEqual(stored["generated_from"], compat.COMMIT)
            now = compat.serializations(build())
            with self.subTest(case=name):
                self.assertEqual(now["model_dump_json"], stored["model_dump_json"])
                self.assertEqual(now["model_dump_repr"], stored["model_dump_repr"])
                self.assertEqual(now["model_dump_json_mode"], stored["model_dump_json_mode"])
                self.assertEqual(json.dumps(now["model_dump_json_mode"]), json.dumps(stored["model_dump_json_mode"]))  # key order too

    def test_m014_t01_json_validates_as_before(self) -> None:
        # What validated at M014-T01 validates to the same object; dumps holding a CheckResult carry its computed
        # 'message' and were never accepted back (unchanged). Without the messages they validate.
        types = {"spec": AssemblySpec, "report": AssemblyVerificationReport, "pair": AssemblyPairResult}
        for name, build in compat.CASES.items():
            stored = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
            model = types[name.split("_")[0]]
            with self.subTest(case=name):
                self.assertEqual(compat.serializations(build())["validates"], stored["validates"])
                if stored["validates"]:
                    loaded = model.model_validate_json(stored["model_dump_json"])
                else:
                    with self.assertRaises(ValidationError):
                        model.model_validate_json(stored["model_dump_json"])
                    loaded = model.model_validate(without_messages(json.loads(stored["model_dump_json"])))
                self.assertEqual(loaded, build())
                self.assertIsNone(loaded.clearance)

    def test_signatures_and_defaults_are_unchanged(self) -> None:
        self.assertEqual(list(inspect.signature(verify_assembly).parameters), ["components", "spec", "integrity_limits"])
        self.assertIsNone(AssemblySpec().clearance)
        self.assertNotIn("clearance", AssemblySpec().model_dump())
        from shapein3d.workflows.generation import GeometryGenerationWorkflow, GenerationResult

        self.assertNotIn("clearance", inspect.signature(GeometryGenerationWorkflow).parameters)
        self.assertNotIn("clearance", GenerationResult.model_fields)
        for model in (AssemblySpec, AssemblyPairResult, AssemblyVerificationReport):
            schema = model.model_json_schema()
            self.assertIn("clearance", schema["properties"])
            self.assertNotIn("clearance", schema.get("required", []))

    def test_generation_results_serialize_as_at_m014_t01(self) -> None:
        # Requirement 9.1 for GenerationResult: digests of model_dump() (repr), model_dump(mode="json") and
        # model_dump_json(), stored from the M014-T01 sources (1049ce2), with and without an assembly step.
        stored = json.loads((FIXTURES.parent / compat.GENERATION_FILE).read_text(encoding="utf-8"))
        self.assertEqual((stored["generated_from"], stored["text"]), (compat.COMMIT, compat.GENERATION_TEXT))
        self.assertEqual(set(stored["cases"]), set(compat.GENERATION_CASES))
        for name, build in compat.GENERATION_CASES.items():
            result = build()
            with self.subTest(case=name):
                self.assertEqual(compat.generation_record(result), stored["cases"][name])
                self.assertNotIn('"clearance', result.model_dump_json())
                # The accepted pre-existing limitation, recorded as observed at 1049ce2 and unchanged: the computed
                # CheckResult.message and VerificationReport.outcome are rejected on input. No round trip is claimed
                # for GenerationResult (GenerationFailure also has a real 'message' field).
                self.assertEqual(stored["cases"][name]["rejected_on_input"], ["message:extra_forbidden", "outcome:extra_forbidden"])
        with_assembly = compat.GENERATION_CASES["generation_with_assembly"]()
        self.assertEqual(with_assembly.failure.code.value, "assembly_interference_failed")  # type: ignore[attr-defined]

    def test_json_schemas_only_gain_optional_clearance_properties(self) -> None:
        # Requirement 9.2, in both modes, against the schemas stored from the M014-T01 sources (1049ce2). The
        # serialization mode is the one a wrap serializer can silently replace.
        stored = json.loads((FIXTURES.parent / compat.SCHEMA_FILE).read_text(encoding="utf-8"))
        self.assertEqual(stored["generated_from"], compat.COMMIT)
        added = {"AssemblySpec": {"clearance"}, "AssemblyPairResult": {"clearance", "clearance_check"}, "AssemblyVerificationReport": {"clearance"}}
        current = compat.schemas()
        self.assertEqual(set(current), set(stored["schemas"]))
        for key, old in stored["schemas"].items():
            new = current[key]
            with self.subTest(schema=key):
                self.assertEqual(old.get("type"), "object")
                self.assertEqual(new.get("type"), "object")
                self.assertGreater(len(old["properties"]), 0)
                # every definition, at the top and nested (GenerationResult holds the assembly models in $defs)
                old_defs = {"": old, **old.get("$defs", {})}
                new_defs = {"": new, **new.get("$defs", {})}
                for name, definition in old_defs.items():
                    target = new_defs.get(name)
                    self.assertIsNotNone(target, name)
                    assert target is not None
                    for field in ("type", "title", "additionalProperties", "required"):
                        self.assertEqual(target.get(field), definition.get(field), (name, field))
                    if "enum" in definition:  # enumerations keep every value and order and gain only the approved members
                        old_values, new_values = definition["enum"], target["enum"]
                        self.assertEqual(new_values[: len(old_values)] if name != "GenerationFailureCode" else [v for v in new_values if v in old_values], old_values, name)
                        self.assertEqual(set(new_values) - set(old_values), ENUM_ADDITIONS.get(name, set()), name)
                    old_props, new_props = definition.get("properties", {}), target.get("properties", {})
                    for prop, value in old_props.items():
                        self.assertEqual(new_props.get(prop), value, (name, prop))  # present and unchanged
                    model = name or key.split(".")[0]
                    self.assertEqual(set(new_props) - set(old_props), added.get(model, set()), name)
                    for prop in added.get(model, set()):
                        self.assertNotIn(prop, target.get("required", []))
                        self.assertIn({"type": "null"}, new_props[prop]["anyOf"])
        nested = current["GenerationResult.serialization"]["$defs"]  # type: ignore[index]
        for name in ("AssemblyVerificationReport", "AssemblyPairResult"):
            self.assertEqual(nested[name]["type"], "object")
            self.assertIn("clearance", nested[name]["properties"])

    def test_new_fields_are_omitted_only_when_none(self) -> None:
        report = verify_assembly(PARTS, AssemblySpec(clearance=requirement("1")))
        data = report.model_dump(mode="json")
        self.assertIn("clearance", data)
        self.assertTrue(all({"clearance", "clearance_check"} <= set(p) for p in data["pairs"]))
        self.assertIn('"clearance":', AssemblySpec(clearance=requirement("1")).model_dump_json())


# -- task 7: example and README ----------------------------------------------------------------------------


class ExampleTests(unittest.TestCase):
    EXAMPLE = Path(__file__).resolve().parents[3] / "examples" / "assembly-clearance" / "verify_clearance.py"

    def run_example(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-W", "error", str(self.EXAMPLE), *arguments], capture_output=True, text=True, timeout=300, check=False)

    def test_the_built_in_assembly(self) -> None:
        completed = self.run_example()
        self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
        out = completed.stdout
        self.assertRegex(out, r"board / housing\s+separate\s+required 2\.5\s+d2 4 \(~2 mm\)\s+violated\s+failed")
        self.assertRegex(out, r"board / cover\s+touching\s+required 2\.5\s+not measured\s+violated\s+failed")
        self.assertRegex(out, r"connector / housing\s+separate\s+required 1 \(override\)\s+d2 1 \(~1 mm\)\s+satisfied\s+passed")
        self.assertRegex(out, r"cover / housing\s+separate\s+required 2\.5\s+d2 16 \(~4 mm\)\s+satisfied\s+passed")
        self.assertIn("assembly: failed", out)
        self.assertIn("housing / connector undetermined (clearance_undetermined, numeric_range), L2 0", out)

    def test_options(self) -> None:
        zero = self.run_example("--minimum", "0")
        self.assertEqual(zero.returncode, 0, zero.stdout + zero.stderr)
        self.assertIn("assembly: verified", zero.stdout)
        inches = self.run_example("--unit", "in", "--minimum", "0.05", "--no-override")  # 1.27 mm
        self.assertRegex(inches.stdout, r"connector / housing\s+separate\s+required 0\.05\s+d2 1 \(~1 mm\)\s+violated")
        self.assertRegex(inches.stdout, r"board / housing\s+separate\s+required 0\.05\s+d2 4 \(~2 mm\)\s+satisfied")
        self.assertEqual(self.run_example("--minimum", "abc").returncode, 1)


class ReadmeTests(unittest.TestCase):
    """The README section "Assembly clearance": its example runs and it names the code."""

    @staticmethod
    def section() -> str:
        text = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8").replace("\r\n", "\n")
        start = text.index("\n## Assembly clearance\n")
        return text[start : text.index("\n## ", start + 1)]

    def test_the_example_runs(self) -> None:
        import re

        (block,) = re.findall(r"```python\n(.*?)```", self.section(), flags=re.DOTALL)
        namespace: dict[str, object] = {"__name__": "readme_assembly_clearance"}
        exec(compile(block, "README assembly clearance block", "exec"), namespace)
        self.assertIs(namespace["report"].outcome, VerificationOutcome.FAILED)  # type: ignore[attr-defined]

    def test_the_section_names_the_limits_codes_and_outcomes(self) -> None:
        text = self.section()
        limits = ClearanceLimits()
        for name in ClearanceLimits.model_fields:
            self.assertIn(f"`{name}`", text)
            self.assertIn(f"{getattr(limits, name):,}", text, name)
        for value in [*(o.value for o in ClearanceOutcome), "assembly_clearance", "clearance_undetermined", "assembly_clearance_failed", "kernel_limit"]:
            self.assertIn(f"`{value}`", text, value)

    def test_placed_after_assembly_interference(self) -> None:
        text = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
        self.assertLess(text.index("\n## Assembly interference"), text.index("\n## Assembly clearance"))
        self.assertLess(text.index("\n## Assembly clearance"), text.index("\n## Installation"))


# -- exports -----------------------------------------------------------------------------------------------

M014_T01_EXPORTS = {
    "AssemblyPairResult", "AssemblySpec", "AssemblyVerificationReport", "CHECK_LABELS", "CheckCode", "CheckResult", "CheckSeverity",
    "CheckStatus", "FailureClass", "NotRunReason", "ScalarConstraint", "Tolerance", "VerificationOutcome", "VerificationReport",
    "VerificationSpec", "check_mesh_integrity", "dimension_checks", "verify_assembly", "verify_mesh",
}  # fmt: skip
"""``shapein3d.verification.__all__`` at M014-T01 (1049ce2)."""
CLEARANCE_EXPORTS = {"ClearanceMeasurement", "ClearanceOutcome", "ClearanceOverride", "ClearanceRequirement"}
"""Added by M014-T02 (additive)."""


class ExportTests(unittest.TestCase):
    def test_inventory(self) -> None:
        self.assertEqual(set(verification.__all__), M014_T01_EXPORTS | CLEARANCE_EXPORTS)
        self.assertEqual(verification.__all__, sorted(verification.__all__))
        self.assertEqual(len(verification.__all__), len(set(verification.__all__)))
        for name in verification.__all__:
            self.assertTrue(hasattr(verification, name), name)

    def test_codes_and_labels(self) -> None:
        self.assertEqual(CheckCode.ASSEMBLY_CLEARANCE.value, "assembly_clearance")
        self.assertEqual(NotRunReason.CLEARANCE_UNDETERMINED.value, "clearance_undetermined")
        self.assertEqual(set(verification.CHECK_LABELS), set(CheckCode))

    def test_contract_conventions(self) -> None:
        for model in (ClearanceRequirement, ClearanceOverride, ClearanceMeasurement):
            self.assertIs(model.model_config["frozen"], True)
            self.assertEqual(model.model_config["extra"], "forbid")

    def test_base_import_loads_no_optional_library(self) -> None:
        script = (
            "import sys\nimport shapein3d.verification\n"
            "banned = {'numpy', 'scipy', 'trimesh', 'manifold3d', 'PIL', 'networkx'}\n"
            "print(sorted(banned & set(sys.modules)))\n"
        )
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "[]"), result.stderr)


if __name__ == "__main__":
    unittest.main()
