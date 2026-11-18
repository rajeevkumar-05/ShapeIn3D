"""Assembly interference verification (``verify_assembly``) and its workflow integration (M014-T01)."""

import re
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from shapein3d.contracts import ExportFormat, LengthUnit, Vector3D
from shapein3d.geometry import InterferenceKind, InterferenceLimits, InterferenceReason, Mesh3D, tessellate_box
from shapein3d.instructions import parse_instructions
from shapein3d.verification import (
    AssemblySpec,
    CheckCode,
    CheckStatus,
    FailureClass,
    NotRunReason,
    VerificationOutcome,
    verify_assembly,
)
from shapein3d.workflows import (
    GenerationFailureCode,
    GenerationStage,
    GeometryGenerationWorkflow,
    generate_from_instructions,
)

K = InterferenceKind


def box(sx: float, sy: float, sz: float, at: tuple[float, float, float] = (0.0, 0.0, 0.0), unit: LengthUnit = LengthUnit.MM) -> Mesh3D:
    mesh = tessellate_box(sx, sy, sz, unit=unit)
    return mesh.model_copy(update={"vertices": tuple(Vector3D(x=v.x + at[0], y=v.y + at[1], z=v.z + at[2]) for v in mesh.vertices)})


# base [-1, 1]^3; lid rests on it; spacer is far away; peg pokes into base; shell surrounds base.
BASE = box(2, 2, 2)
LID = box(2, 2, 1, (0, 0, 1.5))
SPACER = box(1, 1, 1, (10, 0, 0))
PEG = box(0.5, 0.5, 1, (0, 0, 1))
SHELL = box(6, 6, 6)


def kinds(report) -> dict[tuple[str, str], tuple[str, str]]:  # type: ignore[no-untyped-def]
    return {(p.first, p.second): (p.kind.value, p.check.status.value) for p in report.pairs}


class AssemblyTests(unittest.TestCase):
    def test_two_components(self) -> None:
        report = verify_assembly({"lid": LID, "base": BASE})
        self.assertEqual(report.components, ("base", "lid"))
        (pair,) = report.pairs
        self.assertEqual((pair.first, pair.second, pair.kind), ("base", "lid", K.TOUCHING))
        self.assertEqual((pair.check.code, pair.check.status, pair.check.severity.value), (CheckCode.ASSEMBLY_INTERFERENCE, CheckStatus.WARNING, "error"))
        self.assertGreater(pair.check.count, 0)
        self.assertEqual(report.outcome, VerificationOutcome.VERIFIED)  # touching is advisory
        self.assertEqual(report.touching, (pair,))

    def test_all_pairs_are_checked_in_name_order(self) -> None:
        components = {"spacer": SPACER, "peg": PEG, "base": BASE, "lid": LID}
        report = verify_assembly(components)
        self.assertEqual([(p.first, p.second) for p in report.pairs], [
            ("base", "lid"), ("base", "peg"), ("base", "spacer"), ("lid", "peg"), ("lid", "spacer"), ("peg", "spacer"),
        ])  # fmt: skip
        self.assertEqual(kinds(report), {
            ("base", "lid"): ("touching", "warning"), ("base", "peg"): ("intersecting", "failed"),
            ("base", "spacer"): ("separate", "passed"), ("lid", "peg"): ("intersecting", "failed"),
            ("lid", "spacer"): ("separate", "passed"), ("peg", "spacer"): ("separate", "passed"),
        })  # fmt: skip
        self.assertEqual(report.outcome, VerificationOutcome.FAILED)
        self.assertEqual({p.check.failure_class for p in report.failed}, {FailureClass.EXECUTION_ERROR})
        reordered = verify_assembly(list(reversed(list(components.items()))))
        self.assertEqual(reordered, report)

    def test_containment_fails_in_both_directions(self) -> None:
        report = verify_assembly({"base": BASE, "shell": SHELL, "core": box(0.5, 0.5, 0.5)})
        self.assertEqual(kinds(report), {
            ("base", "core"): ("contains", "failed"), ("base", "shell"): ("contained", "failed"), ("core", "shell"): ("contained", "failed"),
        })  # fmt: skip

    def test_explicit_pairs(self) -> None:
        components = {"base": BASE, "lid": LID, "peg": PEG, "spacer": SPACER}
        report = verify_assembly(components, AssemblySpec(pairs=(("spacer", "base"), ("lid", "base"))))
        self.assertEqual([(p.first, p.second) for p in report.pairs], [("base", "lid"), ("base", "spacer")])
        self.assertTrue(report.verified)
        self.assertIsNone(report.pair("lid", "peg"))
        self.assertEqual(report.pair("spacer", "base"), report.pairs[1])

    def test_invalid_specifications_and_components(self) -> None:
        with self.assertRaises(ValidationError):
            AssemblySpec(pairs=(("a", "a"),))
        with self.assertRaises(ValidationError):
            AssemblySpec(pairs=(("a", "b"), ("b", "a")))
        with self.assertRaises(ValidationError):
            AssemblySpec(pairs=(("a", ""),))
        with self.assertRaises(ValidationError):
            AssemblySpec(pairs=(("a", "b", "c"),))  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            verify_assembly({"base": BASE}, AssemblySpec(pairs=(("base", "missing"),)))
        with self.assertRaises(ValueError):
            verify_assembly([("base", BASE), ("base", LID)])
        with self.assertRaises(ValueError):
            verify_assembly({"": BASE})
        with self.assertRaises(TypeError):
            verify_assembly({"base": "mesh"})  # type: ignore[dict-item]
        with self.assertRaises(TypeError):
            verify_assembly({"base": BASE}, spec={})  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            verify_assembly(["base"])  # type: ignore[list-item]

    def test_touching_policy(self) -> None:
        strict = verify_assembly({"base": BASE, "lid": LID}, AssemblySpec(touching_is_failure=True))
        self.assertEqual(kinds(strict), {("base", "lid"): ("touching", "failed")})
        self.assertEqual((strict.outcome, strict.touching_is_failure), (VerificationOutcome.FAILED, True))

    def test_unit_mismatch_and_indeterminate_pairs(self) -> None:
        report = verify_assembly({"base": BASE, "inch": box(1, 1, 1, (5, 0, 0), unit=LengthUnit.IN), "lid": LID})
        mismatched = report.pair("base", "inch")
        assert mismatched is not None
        self.assertEqual((mismatched.kind, mismatched.reason), (K.INDETERMINATE, InterferenceReason.UNIT_MISMATCH))
        self.assertEqual((mismatched.check.status, mismatched.check.reason), (CheckStatus.NOT_RUN, NotRunReason.INTERFERENCE_INDETERMINATE))
        self.assertIsNone(mismatched.check.failure_class)
        self.assertEqual(report.outcome, VerificationOutcome.INCOMPLETE)

    def test_pair_limit(self) -> None:
        components = {name: box(1, 1, 1, (3 * k, 0, 0)) for k, name in enumerate("abcd")}
        report = verify_assembly(components, AssemblySpec(limits=InterferenceLimits(max_pairs=4)))
        self.assertEqual((report.analysed_pair_count, report.unanalysed_pair_count), (4, 2))
        skipped = [p for p in report.pairs if p.analysis is None]
        self.assertEqual([(p.first, p.second) for p in skipped], [("b", "d"), ("c", "d")])
        self.assertTrue(all(p.check.reason is NotRunReason.PAIR_LIMIT and p.reason is InterferenceReason.PAIR_LIMIT for p in skipped))
        self.assertEqual(report.outcome, VerificationOutcome.INCOMPLETE)

    def test_shared_work_budget(self) -> None:
        single = verify_assembly({"base": BASE, "lid": LID}).pairs[0].analysis
        assert single is not None
        budget = InterferenceLimits(max_pair_tests=single.candidate_pair_count + 1)
        report = verify_assembly({"base": BASE, "lid": LID, "top": box(2, 2, 1, (0, 0, 2.5))}, AssemblySpec(limits=budget))
        self.assertEqual(report.pair("base", "lid").kind, K.TOUCHING)  # type: ignore[union-attr]
        late = report.pair("lid", "top")
        assert late is not None
        self.assertEqual((late.kind, late.reason, late.check.failure_class), (K.INDETERMINATE, InterferenceReason.WORK_BUDGET, FailureClass.KERNEL_LIMIT))
        self.assertEqual(report.outcome, VerificationOutcome.INCOMPLETE)

    def test_mixed_results_and_empty_assemblies(self) -> None:
        report = verify_assembly({"base": BASE, "lid": LID, "peg": PEG, "spacer": SPACER, "inch": box(1, 1, 1, (20, 0, 0), unit=LengthUnit.IN)})
        statuses = {p.check.status for p in report.pairs}
        self.assertEqual(statuses, {CheckStatus.PASSED, CheckStatus.WARNING, CheckStatus.FAILED, CheckStatus.NOT_RUN})
        self.assertEqual(report.outcome, VerificationOutcome.FAILED)  # a failure outranks an incomplete pair
        for components in ({}, {"base": BASE}):
            with self.subTest(components=list(components)):
                lonely = verify_assembly(components)
                self.assertEqual((lonely.pairs, lonely.outcome), ((), VerificationOutcome.INCOMPLETE))


class ExampleTests(unittest.TestCase):
    EXAMPLE = Path(__file__).resolve().parents[3] / "examples" / "assembly-verification" / "verify_assembly.py"

    def run_example(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-W", "error", str(self.EXAMPLE), *arguments], capture_output=True, text=True, timeout=300, check=False)

    def test_the_built_in_assembly(self) -> None:
        completed = self.run_example()
        self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)  # the bracket interferes
        self.assertRegex(completed.stdout, r"bracket / shelf\s+intersecting\s+failed")
        self.assertRegex(completed.stdout, r"drawer / shelf\s+touching\s+warning")
        self.assertRegex(completed.stdout, r"drawer / knob\s+separate\s+passed")
        self.assertIn("assembly: failed (6 pairs analysed, 0 not analysed)", completed.stdout)

    def test_touching_policy_and_rejected_text(self) -> None:
        text = "a 40 x 40 x 5 mm plate named base. a 10 mm cube named cap. center cap on base."
        self.assertEqual(self.run_example(text).returncode, 0)
        strict = self.run_example(text, "--strict-touching")
        self.assertEqual(strict.returncode, 1)
        self.assertRegex(strict.stdout, r"base / cap\s+touching\s+failed")
        self.assertIn("unsupported_relationship", self.run_example("a 10 mm cube named p1. a 2 mm cube named q1. place q1 inside p1").stdout)


class ReadmeTests(unittest.TestCase):
    """The README section "Assembly interference": its example runs and its tables match the code."""

    @staticmethod
    def section() -> str:
        text = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8").replace("\r\n", "\n")
        start = text.index("\n## Assembly interference\n")
        return text[start : text.index("\n## ", start + 1)]

    def test_the_example_runs(self) -> None:
        (block,) = re.findall(r"```python\n(.*?)```", self.section(), flags=re.DOTALL)
        namespace: dict[str, Any] = {"__name__": "readme_assembly_example"}
        exec(compile(block, "README assembly interference block", "exec"), namespace)
        self.assertEqual(namespace["report"].outcome, VerificationOutcome.FAILED)

    def test_the_tables_name_the_code(self) -> None:
        text = self.section()
        kinds_table = text.split("### Kinds")[1].split("\n### ")[0]
        self.assertEqual(re.findall(r"^\| `([a-z_]+)` \|", kinds_table, flags=re.MULTILINE), [k.value for k in InterferenceKind])
        for reason in InterferenceReason:
            if reason not in (InterferenceReason.EMPTY_MESH, InterferenceReason.WORK_BUDGET, InterferenceReason.MEMORY_BUDGET, InterferenceReason.NUMERIC_RANGE, InterferenceReason.FACE_LIMIT):
                self.assertIn(f"`{reason.value}`", text, reason)
        limits = InterferenceLimits()
        for name in InterferenceLimits.model_fields:
            self.assertIn(f"`{name}`", text)
            self.assertIn(f"{getattr(limits, name):,}", text, name)


TEXT = (
    "a 100 x 60 x 10 mm plate named base. a cylinder with radius 5 mm and height 30 mm named post. "
    "place post on top of base centered. a 20 mm cube named spacer. place spacer 5 mm to the right of base."
)
CLASH = TEXT + " a 10 mm cube named lid. place lid on top of base. move lid down 2 mm."


class _Sink:
    def __init__(self, log: list[str], name: str) -> None:
        self.log, self.name = log, name

    def write(self, data: bytes) -> None:
        self.log.append(self.name)


class WorkflowTests(unittest.TestCase):
    def run_text(self, text: str, **options: object):  # type: ignore[no-untyped-def]
        log: list[str] = []
        workflow = GeometryGenerationWorkflow(export_format=ExportFormat.STL, sink_factory=lambda name: _Sink(log, name), **options)  # type: ignore[arg-type]
        result = generate_from_instructions(text, workflow=workflow)
        assert result.generation is not None, result.interpretation.diagnostics
        return result.generation, log

    def test_disabled_by_default_and_unchanged(self) -> None:
        plain, log = self.run_text(CLASH)
        self.assertTrue(plain.ok)
        self.assertIsNone(plain.assembly)
        self.assertEqual(sorted(log), ["base", "lid", "post", "spacer"])
        document = parse_instructions(CLASH).document_or_raise()
        again = GeometryGenerationWorkflow().run(document)
        self.assertIsNone(again.assembly)
        self.assertEqual([o.mesh_digest for o in again.outputs], [o.mesh_digest for o in plain.outputs])

    def test_a_clean_assembly_is_exported_with_its_report(self) -> None:
        result, log = self.run_text(TEXT, assembly=AssemblySpec())
        self.assertTrue(result.ok, result.failure)
        assert result.assembly is not None
        self.assertEqual(result.assembly.outcome, VerificationOutcome.VERIFIED)
        self.assertEqual(kinds(result.assembly)[("base", "post")], ("touching", "warning"))
        self.assertEqual(sorted(log), ["base", "post", "spacer"])
        self.assertTrue(all(o.export is not None for o in result.outputs))

    def test_interference_blocks_every_export(self) -> None:
        result, log = self.run_text(CLASH, assembly=AssemblySpec())
        assert result.failure is not None and result.assembly is not None
        self.assertEqual((result.failure.stage, result.failure.code), (GenerationStage.VERIFY, GenerationFailureCode.ASSEMBLY_INTERFERENCE_FAILED))
        self.assertEqual(log, [])
        self.assertTrue(all(o.export is None and o.verification.verified for o in result.outputs))
        self.assertEqual(kinds(result.assembly)[("base", "lid")], ("intersecting", "failed"))

    def test_an_incomplete_assembly_blocks_export(self) -> None:
        tight = AssemblySpec(limits=InterferenceLimits(max_pair_tests=1))
        result, log = self.run_text(TEXT, assembly=tight)
        assert result.failure is not None
        self.assertEqual(result.failure.code, GenerationFailureCode.ASSEMBLY_VERIFICATION_INCOMPLETE)
        self.assertEqual(log, [])

    def test_strict_touching_blocks_export(self) -> None:
        result, log = self.run_text(TEXT, assembly=AssemblySpec(touching_is_failure=True))
        assert result.failure is not None
        self.assertEqual(result.failure.code, GenerationFailureCode.ASSEMBLY_INTERFERENCE_FAILED)
        self.assertEqual(log, [])

    def test_report_only_exports_and_keeps_the_report(self) -> None:
        result, log = self.run_text(CLASH, assembly=AssemblySpec(), assembly_blocks_export=False)
        self.assertTrue(result.ok)
        assert result.assembly is not None
        self.assertEqual(result.assembly.outcome, VerificationOutcome.FAILED)
        self.assertEqual(sorted(log), ["base", "lid", "post", "spacer"])

    def test_assembly_runs_after_output_verification(self) -> None:
        # check_self_intersection=False makes every output 'incomplete': the run stops there, with no assembly report.
        result, log = self.run_text(CLASH, assembly=AssemblySpec(), check_self_intersection=False)
        assert result.failure is not None
        self.assertEqual(result.failure.code, GenerationFailureCode.VERIFICATION_INCOMPLETE)
        self.assertIsNone(result.assembly)
        self.assertEqual(log, [])

    def test_pairs_must_name_plan_outputs(self) -> None:
        result, log = self.run_text(TEXT, assembly=AssemblySpec(pairs=(("base", "ghost"),)))
        assert result.failure is not None
        self.assertEqual((result.failure.code, result.failure.output), (GenerationFailureCode.UNKNOWN_SPEC_OUTPUT, "ghost"))
        self.assertIsNone(result.execution)
        explicit, _ = self.run_text(CLASH, assembly=AssemblySpec(pairs=(("base", "post"), ("spacer", "base"))))
        self.assertTrue(explicit.ok)

    def test_a_single_output_has_nothing_to_block(self) -> None:
        result, log = self.run_text("a 20 mm cube named solo.", assembly=AssemblySpec())
        self.assertTrue(result.ok, result.failure)
        assert result.assembly is not None
        self.assertEqual((result.assembly.pairs, result.assembly.outcome), ((), VerificationOutcome.INCOMPLETE))
        self.assertEqual(log, ["solo"])

    def test_argument_types(self) -> None:
        with self.assertRaises(TypeError):
            GeometryGenerationWorkflow(assembly={"pairs": None})  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            GeometryGenerationWorkflow(assembly=AssemblySpec(), assembly_blocks_export="no")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
