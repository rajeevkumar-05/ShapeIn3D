"""Tests of deterministic compilation, the plan contract, limits and versioning (M009-T01)."""

import hashlib
import json
import os
import pickle
import random
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from pydantic import BaseModel, ValidationError

from compiler_samples import V, box, branching, bracket, chain, document, move
from shapein3d.compiler import (
    CATALOG,
    COMPILER_VERSION,
    BooleanNode,
    CompilationResult,
    CompilerDiagnostic,
    CompilerLimits,
    DiagnosticCode,
    DiagnosticSeverity,
    ExecutionPlan,
    GeometryCompilationError,
    GeometryDocument,
    OutputSelection,
    PlanStep,
    SourceAnnotation,
    canonical_plan_json,
    compile_geometry,
)
from shapein3d.compiler import compiler as compiler_module
from shapein3d.contracts import ContentDigest
from shapein3d.core.exceptions import ShapeIn3DError, ValidationError as SdkValidationError

D = DiagnosticCode
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "compiler_v1"
BRACKET_DIGEST = "a8134326f5b09481fc1fd4bb20ff6d279447adb3627906c46a2936c7d5cd9694"
"""The pinned plan digest of the bracket document. Changing it is a deliberate compiler change."""


def shuffled(doc: GeometryDocument, seed: int) -> GeometryDocument:
    nodes, outputs = list(doc.nodes), list(doc.outputs)
    rng = random.Random(seed)
    rng.shuffle(nodes)
    rng.shuffle(outputs)
    return doc.model_copy(update={"nodes": tuple(nodes), "outputs": tuple(outputs)})


class DeterminismTests(unittest.TestCase):
    def test_the_digest_is_pinned(self) -> None:
        plan = compile_geometry(bracket()).plan_or_raise()
        self.assertEqual(plan.digest, ContentDigest(algorithm="sha256", value=BRACKET_DIGEST))
        self.assertEqual(hashlib.sha256(canonical_plan_json(plan)).hexdigest(), BRACKET_DIGEST)

    def test_the_canonical_form(self) -> None:
        canonical = json.loads(canonical_plan_json(compile_geometry(chain(2)).plan_or_raise()))
        self.assertEqual(sorted(canonical), ["compiler_version", "coordinate_convention", "digest_version", "ir_version", "outputs", "steps", "unit"])
        self.assertEqual(canonical["steps"][1], {
            "index": 1, "inputs": [0], "representation": "solid",
            "node": {"id": "n1", "op": "translate", "input": "n0", "offset": {"x": 1.0, "y": 0.0, "z": 0.0}},
        })
        self.assertEqual(canonical["outputs"], [{"name": "out", "step": 1, "representation": "solid"}])
        raw = canonical_plan_json(compile_geometry(chain(2)).plan_or_raise())
        self.assertNotIn(b" ", raw)

    def test_repeated_compilation_gives_equal_plans(self) -> None:
        first = compile_geometry(branching())
        for _ in range(3):
            self.assertEqual(compile_geometry(branching()), first)
        self.assertEqual(compile_geometry(branching().model_dump_json()), first)
        self.assertEqual(compile_geometry(json.loads(branching().model_dump_json())), first)

    def test_node_and_output_order_do_not_matter(self) -> None:
        for doc in (bracket(), branching(), chain(30)):
            reference = compile_geometry(doc).plan_or_raise()
            for seed in range(8):
                with self.subTest(seed=seed):
                    plan = compile_geometry(shuffled(doc, seed)).plan_or_raise()
                    self.assertEqual(plan.digest, reference.digest)
                    self.assertEqual(plan.steps, reference.steps)

    def test_annotations_names_and_unused_nodes_do_not_change_the_digest(self) -> None:
        reference = compile_geometry(chain(3)).plan_or_raise().digest
        annotated = chain(3).model_copy(update={"name": "renamed", "nodes": tuple(n.model_copy(update={"annotation": SourceAnnotation(label="x")}) for n in chain(3).nodes)})
        self.assertEqual(compile_geometry(annotated).plan_or_raise().digest, reference)
        extra = chain(3).model_copy(update={"nodes": chain(3).nodes + (box("zz_unused"),)})
        plan = compile_geometry(extra).plan_or_raise()
        self.assertEqual(plan.digest, reference)
        self.assertEqual(plan.unused_nodes, ("zz_unused",))

    def test_every_meaningful_change_changes_the_digest(self) -> None:
        base = document([box("a"), box("b"), BooleanNode(id="d", operation="difference", inputs=("a", "b"))], [("o", "d")])
        variants = [
            document([box("a"), box("b"), BooleanNode(id="d", operation="difference", inputs=("b", "a"))], [("o", "d")]),
            document([box("a"), box("b"), BooleanNode(id="d", operation="union", inputs=("a", "b"))], [("o", "d")]),
            document([box("a", 11), box("b"), BooleanNode(id="d", operation="difference", inputs=("a", "b"))], [("o", "d")]),
            document([box("a"), box("c"), BooleanNode(id="d", operation="difference", inputs=("a", "c"))], [("o", "d")]),
            document([box("a"), box("b"), BooleanNode(id="d", operation="difference", inputs=("a", "b"))], [("result", "d")]),
            document([box("a"), box("b"), BooleanNode(id="d", operation="difference", inputs=("a", "b"))], [("o", "d")], unit="cm"),
        ]
        digests = {compile_geometry(d).plan_or_raise().digest.value for d in [base, *variants]}
        self.assertEqual(len(digests), 1 + len(variants))

    def test_the_digest_does_not_depend_on_the_hash_seed(self) -> None:
        script = (
            "import sys\nsys.path.insert(0, 'tests')\n"
            "from compiler_samples import branching\nfrom shapein3d.compiler import compile_geometry\n"
            "print(compile_geometry(branching()).plan_or_raise().digest.value)\n"
        )
        root = Path(__file__).resolve().parent.parent
        outputs = set()
        for seed in ("0", "1", "987"):
            result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120, cwd=root, env=dict(os.environ, PYTHONHASHSEED=seed))
            self.assertEqual(result.returncode, 0, result.stderr)
            outputs.add(result.stdout.strip())
        self.assertEqual(outputs, {compile_geometry(branching()).plan_or_raise().digest.value})

    def test_the_input_is_never_changed(self) -> None:
        doc = bracket()
        before = doc.model_dump_json()
        data = json.loads(before)
        snapshot = json.dumps(data, sort_keys=True)
        compile_geometry(doc)
        compile_geometry(data)
        self.assertEqual(doc.model_dump_json(), before)
        self.assertEqual(json.dumps(data, sort_keys=True), snapshot)
        self.assertIsNotNone(doc.nodes[0].annotation)  # the plan drops annotations; the document keeps them


class PlanContractTests(unittest.TestCase):
    def test_the_plan_describes_the_compilation(self) -> None:
        plan = compile_geometry(bracket()).plan_or_raise()
        self.assertEqual((plan.compiler_version, plan.ir_version, plan.coordinate_convention, plan.unit.value), (COMPILER_VERSION, 1, "shapein3d_rh_z_up_v1", "mm"))
        # Kahn's order, smallest ready id first: bore < bore_tilted < bracket < plate < plate_on_floor
        self.assertEqual([s.node_id for s in plan.steps], ["bore", "bore_tilted", "plate", "plate_on_floor", "bracket"])
        self.assertEqual([s.op for s in plan.steps], ["cylinder", "rotate", "box", "translate", "boolean"])
        self.assertTrue(all(s.node.annotation is None for s in plan.steps))
        self.assertEqual(plan.output("part").node_id, "bracket")  # type: ignore[union-attr]
        self.assertIsNone(plan.output("missing"))
        self.assertIsNone(plan.step_for("missing"))
        with self.assertRaises(KeyError):
            plan.dependencies("missing")

    def test_the_plan_is_immutable_data_only(self) -> None:
        plan = compile_geometry(bracket()).plan_or_raise()
        with self.assertRaises(ValidationError):
            plan.unit = "cm"  # type: ignore[misc,assignment]
        pending: list[object] = [plan]
        while pending:
            value = pending.pop()
            self.assertFalse(callable(value) and not isinstance(value, type), value)
            if isinstance(value, (tuple, list)):
                pending.extend(value)
            elif isinstance(value, BaseModel):
                # model_fields is read from the class: reading it from an instance is deprecated in Pydantic 2.11.
                pending.extend(getattr(value, name) for name in type(value).model_fields)
        self.assertEqual(ExecutionPlan.model_validate_json(plan.model_dump_json()), plan)

    def test_a_plan_whose_digest_or_content_was_changed_is_rejected(self) -> None:
        plan = compile_geometry(bracket()).plan_or_raise()
        data = json.loads(plan.model_dump_json())
        tampered = json.loads(json.dumps(data))
        box_step = next(s for s in tampered["steps"] if s["node"]["op"] == "box")
        box_step["node"]["size_x"] = 61.0  # a valid value, so only the digest check can catch it
        with self.assertRaisesRegex(ValidationError, "digest"):
            ExecutionPlan.model_validate(tampered)
        bad_digest = json.loads(json.dumps(data))
        bad_digest["digest"]["value"] = "0" * 64
        with self.assertRaisesRegex(ValidationError, "digest"):
            ExecutionPlan.model_validate(bad_digest)
        reordered = json.loads(json.dumps(data))
        reordered["steps"][0], reordered["steps"][1] = reordered["steps"][1], reordered["steps"][0]
        with self.assertRaises(ValidationError):
            ExecutionPlan.model_validate(reordered)
        forward = json.loads(json.dumps(data))
        forward["steps"][4]["inputs"] = [4, 3]
        with self.assertRaises(ValidationError):
            ExecutionPlan.model_validate(forward)

    def test_unsupported_future_versions_are_rejected_not_reinterpreted(self) -> None:
        data = json.loads(compile_geometry(bracket()).plan_or_raise().model_dump_json())
        for field, value in (("compiler_version", "2"), ("ir_version", 2), ("ir_version", True)):
            changed = dict(data, **{field: value})
            with self.subTest(field=field, value=value), self.assertRaises(ValidationError):
                ExecutionPlan.model_validate(changed)
        source = json.loads(bracket().model_dump_json())
        for version in (2, 0, "1", None, True, 1.0):
            with self.subTest(version=version):
                result = compile_geometry(dict(source, ir_version=version))
                self.assertEqual([d.code for d in result.diagnostics], [D.UNSUPPORTED_VERSION])
        without = {k: v for k, v in source.items() if k != "ir_version"}
        self.assertEqual([d.code for d in compile_geometry(without).diagnostics], [D.UNSUPPORTED_VERSION])

    def test_a_plan_cannot_carry_errors(self) -> None:
        plan = compile_geometry(document([box("a"), box("b")], [("o", "a")])).plan_or_raise()
        error = CompilerDiagnostic(**{**compile_geometry(document([box("a")], [("o", "x")])).errors[0].model_dump()})
        with self.assertRaisesRegex(ValidationError, "cannot hold errors"):
            ExecutionPlan.model_validate({**plan.model_dump(), "diagnostics": [error.model_dump()]})

    def test_steps_must_be_annotation_free(self) -> None:
        plan = compile_geometry(chain(1)).plan_or_raise()
        data = plan.model_dump()
        data["steps"][0]["node"]["annotation"] = {"label": "x"}
        with self.assertRaises(ValidationError):
            ExecutionPlan.model_validate(data)
        self.assertIsInstance(plan.steps[0], PlanStep)


class DiagnosticsTests(unittest.TestCase):
    def test_codes_follow_the_catalog(self) -> None:
        self.assertEqual(set(CATALOG), set(DiagnosticCode))
        for code, (category, severity, message) in CATALOG.items():
            self.assertTrue(message.endswith("."), code)
            with self.assertRaises(ValidationError):
                other = DiagnosticSeverity.WARNING if severity is DiagnosticSeverity.ERROR else DiagnosticSeverity.ERROR
                CompilerDiagnostic(code=code, category=category, severity=other, message=message)
        errors = {c for c, (_, s, _) in CATALOG.items() if s is DiagnosticSeverity.ERROR}
        self.assertLessEqual({D.MISSING_DEPENDENCY, D.CIRCULAR_DEPENDENCY, D.TYPE_MISMATCH, D.INVALID_PARAMETER, D.UNSUPPORTED_OPERATION, D.RESOURCE_LIMIT_EXCEEDED, D.COMPILATION_FAILURE, D.INVALID_IR}, errors)

    def test_the_exception_form(self) -> None:
        result = compile_geometry(document([box("a")], [("o", "x")]))
        with self.assertRaises(GeometryCompilationError) as caught:
            result.plan_or_raise()
        error = caught.exception
        self.assertIsInstance(error, SdkValidationError)
        self.assertIsInstance(error, ShapeIn3DError)
        self.assertEqual(error.diagnostics, result.diagnostics)
        self.assertEqual(str(error), "The geometry document could not be compiled: 1 error(s).")
        self.assertEqual(pickle.loads(pickle.dumps(error)).diagnostics, error.diagnostics)
        self.assertEqual(CompilationResult.model_validate_json(result.model_dump_json()), result)

    def test_an_internal_failure_is_a_diagnostic_without_a_traceback(self) -> None:
        with mock.patch.object(compiler_module, "_types", side_effect=RuntimeError("secret internal state")):
            result = compile_geometry(bracket())
        (error,) = result.errors
        self.assertIs(error.code, D.COMPILATION_FAILURE)
        self.assertEqual(error.detail, "RuntimeError")
        self.assertNotIn("secret", result.model_dump_json())

    def test_normal_documents_never_reach_the_failure_path(self) -> None:
        rng = random.Random(9009)
        for case in range(60):
            nodes = [box(f"b{i}", rng.uniform(0.1, 10), 1, 1) for i in range(rng.randrange(1, 4))]
            for i in range(rng.randrange(0, 12)):
                ids = [n.id for n in nodes] + ["ghost"]
                kind = rng.random()
                if kind < 0.4:
                    nodes.append(move(f"t{i}", rng.choice(ids), x=rng.uniform(-5, 5)))
                elif kind < 0.7:
                    nodes.append(BooleanNode(id=f"u{i}", operation=rng.choice(("union", "difference", "intersection")), inputs=tuple(rng.choice(ids + [f"u{i}"]) for _ in range(rng.randrange(2, 4)))))
                else:
                    nodes.append(box(f"b{i}x" if rng.random() < 0.9 else nodes[0].id))
            doc = document(nodes, [("o", rng.choice([n.id for n in nodes]))])
            with self.subTest(case=case):
                result = compile_geometry(doc)
                self.assertNotIn(D.COMPILATION_FAILURE, [d.code for d in result.diagnostics])
                self.assertEqual(result.succeeded, not result.errors)
                if result.succeeded:
                    for step in result.plan.steps:  # type: ignore[union-attr]
                        self.assertTrue(all(i < step.index for i in step.inputs))

    def test_the_diagnostic_count_is_bounded_and_errors_come_first(self) -> None:
        nodes = [box("a")] + [move(f"m{i}", f"ghost{i}") for i in range(30)] + [box(f"z{i}") for i in range(5)]
        result = compile_geometry(document(nodes, [("o", "a")]), limits=CompilerLimits(max_diagnostics=10))
        self.assertEqual(len(result.diagnostics), 11)
        self.assertEqual(result.diagnostics[-1].code, D.TOO_MANY_DIAGNOSTICS)
        self.assertTrue(all(d.severity is DiagnosticSeverity.ERROR for d in result.diagnostics[:10]))
        self.assertFalse(result.succeeded)


class ResourceLimitTests(unittest.TestCase):
    def assertLimit(self, name: str, source: object, limits: CompilerLimits) -> None:
        result = compile_geometry(source, limits=limits)
        self.assertFalse(result.succeeded)
        self.assertIn((D.RESOURCE_LIMIT_EXCEEDED, name), [(d.code, d.limit) for d in result.errors])

    def test_each_limit(self) -> None:
        self.assertLimit("max_nodes", chain(11), CompilerLimits(max_nodes=10))
        self.assertLimit("max_nodes", json.loads(chain(11).model_dump_json()), CompilerLimits(max_nodes=10))
        self.assertLimit("max_edges", chain(11), CompilerLimits(max_edges=9))
        self.assertLimit("max_outputs", document([box("a")], [(f"o{i}", "a") for i in range(3)]), CompilerLimits(max_outputs=2))
        wide = document([box(f"b{i}") for i in range(5)] + [BooleanNode(id="u", operation="union", inputs=tuple(f"b{i}" for i in range(5)))], [("o", "u")])
        self.assertLimit("max_boolean_inputs", wide, CompilerLimits(max_boolean_inputs=4))
        self.assertLimit("max_depth", chain(20), CompilerLimits(max_depth=19))
        self.assertTrue(compile_geometry(chain(20), limits=CompilerLimits(max_depth=20)).succeeded)
        self.assertLimit("max_work", chain(50), CompilerLimits(max_work=40))
        self.assertLimit("max_serialized_bytes", chain(3).model_dump_json(), CompilerLimits(max_serialized_bytes=100))

    def test_a_deep_graph_compiles_without_recursion(self) -> None:
        deep = chain(5000)
        plan = compile_geometry(deep, limits=CompilerLimits(max_depth=5000)).plan_or_raise()
        self.assertEqual(len(plan.steps), 5000)
        self.assertEqual(plan.steps[-1].depth, 5000)
        self.assertEqual(plan.dependencies("n4999")[:2], ("n0", "n1"))
        long_cycle = deep.model_copy(update={"nodes": (move("n0", "n4999"),) + deep.nodes[1:]})
        (error,) = compile_geometry(long_cycle, limits=CompilerLimits(max_depth=5000)).errors
        self.assertEqual(len(error.related_nodes), 5000)

    def test_hostile_json(self) -> None:
        nested = "[" * 100_000 + "]" * 100_000
        self.assertEqual([d.code for d in compile_geometry(nested).diagnostics], [D.INVALID_JSON])
        self.assertEqual([d.code for d in compile_geometry("[1, 2]").diagnostics], [D.INVALID_JSON])
        self.assertEqual([d.code for d in compile_geometry(b"\xff\xfe").diagnostics], [D.INVALID_JSON])
        self.assertEqual([d.code for d in compile_geometry('{"ir_version": 1, "coordinate_convention": "shapein3d_rh_z_up_v1", "nodes": [], "outputs": [], "x": NaN}').diagnostics][:1], [D.INVALID_IR])

    def test_limits_are_validated(self) -> None:
        for field, bad in (("max_nodes", 0), ("max_depth", 0), ("max_length", 0.0), ("max_boolean_inputs", 1), ("max_work", True)):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                CompilerLimits(**{field: bad})  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            compile_geometry(bracket(), limits="strict")  # type: ignore[arg-type]
        for bad in (None, 3, [bracket()], object()):
            with self.subTest(bad=bad), self.assertRaises(TypeError):
                compile_geometry(bad)


class GoldenFixtureTests(unittest.TestCase):
    PINNED = {
        "document_bracket.json": "48bea7107cc02cb7e5ca62ae174ebc01ebf063b9fff87a7bc5d29102216a65b6",
        "plan_bracket.json": "1682f8f7cf86a890a00dca1114e9318face144060b7f901ee1d7a4b54ce6ed66",
    }

    def read(self, name: str) -> bytes:
        return (FIXTURES / name).read_bytes().replace(b"\r\n", b"\n")

    def test_the_files_are_pinned(self) -> None:
        self.assertEqual(sorted(p.name for p in FIXTURES.iterdir()), sorted(self.PINNED))
        for name, digest in self.PINNED.items():
            with self.subTest(name=name):
                self.assertEqual(hashlib.sha256(self.read(name)).hexdigest(), digest)

    def test_the_current_code_reads_and_writes_them_exactly(self) -> None:
        document_bytes = self.read("document_bracket.json")
        doc = GeometryDocument.model_validate_json(document_bytes)
        self.assertEqual(doc, bracket())
        self.assertEqual((doc.model_dump_json(indent=2) + "\n").encode(), document_bytes)
        plan_bytes = self.read("plan_bracket.json")
        plan = ExecutionPlan.model_validate_json(plan_bytes)
        self.assertEqual(plan, compile_geometry(document_bytes).plan_or_raise())
        self.assertEqual((plan.model_dump_json(indent=2) + "\n").encode(), plan_bytes)
        self.assertEqual(plan.digest.value, BRACKET_DIGEST)


class OutputSelectionTests(unittest.TestCase):
    def test_outputs_are_sorted_by_name_in_the_plan(self) -> None:
        doc = document([box("a"), move("b", "a", z=1)], [("zeta", "a"), ("alpha", "b")])
        plan = compile_geometry(doc).plan_or_raise()
        self.assertEqual([o.name for o in plan.outputs], ["alpha", "zeta"])
        self.assertEqual(OutputSelection(name="x", node="a").representation, None)
        self.assertEqual(V(1, 2, 3).to_tuple(), (1.0, 2.0, 3.0))


if __name__ == "__main__":
    unittest.main()
