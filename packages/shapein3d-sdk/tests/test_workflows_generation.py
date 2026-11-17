"""Tests for GeometryGenerationWorkflow: compile, execute, verify and export joined end to end."""

import ast
import importlib.util
import inspect
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests is not a package

from compiler_samples import bracket  # noqa: E402
from executor_samples import HAS_ENGINES  # noqa: E402
from shapein3d.compiler import BoxNode, GeometryDocument, OutputSelection  # noqa: E402
from shapein3d.contracts import AnalysisResult, ExportFormat, LengthUnit  # noqa: E402
from shapein3d.executor import ExecutionCode  # noqa: E402
from shapein3d.exporters import MeshExportErrorCode  # noqa: E402
from shapein3d.geometry import mesh_signed_volume, read_mesh  # noqa: E402
from shapein3d.geometry.formats import MeshFileFormat  # noqa: E402
from shapein3d.verification import (  # noqa: E402
    CheckStatus,
    ScalarConstraint,
    Tolerance,
    VerificationOutcome,
    VerificationSpec,
)
from shapein3d.workflows import (  # noqa: E402
    DetectionWorkflow,
    GenerationFailureCode,
    GenerationStage,
    GeometryGenerationWorkflow,
)
from shapein3d.workflows import generation as generation_module  # noqa: E402

def box_document(**sizes: float) -> GeometryDocument:
    size = {"size_x": 10.0, "size_y": 20.0, "size_z": 30.0, **sizes}
    return GeometryDocument.create(
        nodes=[BoxNode(id="b", **size)], outputs=[OutputSelection(name="out", node="b", representation="solid")]
    )


def exact(value: float) -> ScalarConstraint:
    return ScalarConstraint(expected=value, tolerance=Tolerance(absolute=1e-6, relative=0))


class Sink:
    def __init__(self, fail: bool = False) -> None:
        self.parts: list[bytes] = []
        self.fail = fail

    def write(self, data: bytes) -> None:
        if self.fail:
            raise RuntimeError("secret detail")
        self.parts.append(data)


class Sinks:
    def __init__(self, failing: str | None = None) -> None:
        self.by_name: dict[str, Sink] = {}
        self.failing = failing

    def __call__(self, name: str) -> Sink:
        return self.by_name.setdefault(name, Sink(fail=name == self.failing))


class SuccessTests(unittest.TestCase):
    def test_a_document_becomes_verified_stl_bytes(self) -> None:
        sinks = Sinks()
        workflow = GeometryGenerationWorkflow(export_format=ExportFormat.STL, sink_factory=sinks)
        result = workflow.run(box_document())
        self.assertTrue(result.ok, result.failure)
        self.assertIsNone(result.failure)
        output = result.output("out")
        assert output is not None and output.export is not None
        self.assertEqual(output.verification.outcome, VerificationOutcome.VERIFIED)
        self.assertEqual(output.verification.mesh_digest, output.mesh_digest)
        self.assertEqual(sinks.by_name["out"].parts, [output.export.data])
        mesh = read_mesh(output.export.data, format=MeshFileFormat.STL, unit=LengthUnit.MM)
        self.assertAlmostEqual(mesh_signed_volume(mesh), 10 * 20 * 30, places=3)
        assert result.plan is not None and result.execution is not None and result.execution.provenance is not None
        self.assertEqual(result.execution.provenance.plan_digest, result.plan.digest)

    def test_without_an_export_format_nothing_is_exported(self) -> None:
        result = GeometryGenerationWorkflow().run(box_document())
        self.assertTrue(result.ok)
        self.assertIsNone(result.outputs[0].export)

    def test_json_text_and_mapping_sources(self) -> None:
        document = box_document().model_dump(mode="json")
        workflow = GeometryGenerationWorkflow(export_format=ExportFormat.OBJ)
        from_text = workflow.run(json.dumps(document))
        self.assertTrue(from_text.ok, from_text.failure)
        self.assertEqual(from_text, workflow.run(document))

    def test_every_output_is_verified_and_exported_with_its_own_spec(self) -> None:
        document = GeometryDocument.create(
            nodes=[BoxNode(id="a", size_x=10, size_y=10, size_z=10), BoxNode(id="b", size_x=20, size_y=20, size_z=20)],
            outputs=[OutputSelection(name="small", node="a"), OutputSelection(name="large", node="b")],
        )
        specs = {"large": VerificationSpec(unit=LengthUnit.MM, volume=exact(8000))}
        sinks = Sinks()
        result = GeometryGenerationWorkflow(specs=specs, export_format=ExportFormat.PLY, sink_factory=sinks).run(document)
        self.assertTrue(result.ok, result.failure)
        self.assertEqual([o.name for o in result.outputs], ["large", "small"])
        self.assertEqual(sorted(sinks.by_name), ["large", "small"])
        large, small = result.output("large"), result.output("small")
        assert large is not None and small is not None
        self.assertGreater(len(large.verification.checks), len(small.verification.checks))
        self.assertTrue(large.verification.verified and small.verification.verified)

    def test_determinism(self) -> None:
        workflow = GeometryGenerationWorkflow(export_format=ExportFormat.GLB)
        first, second = workflow.run(box_document()), workflow.run(box_document())
        self.assertEqual(first, second)
        self.assertEqual(first.model_dump(), second.model_dump())

    @unittest.skipUnless(HAS_ENGINES, "needs the geometry-mesh extra")
    def test_spec_json_with_a_boolean_to_stl_bytes(self) -> None:
        from shapein3d.geometry.adapters.trimesh_manifold import TrimeshManifoldKernel

        specs = {"part": VerificationSpec(unit=LengthUnit.MM, extent_x=exact(60), extent_y=exact(40), extent_z=exact(8))}
        workflow = GeometryGenerationWorkflow(
            kernels=[TrimeshManifoldKernel()], specs=specs, export_format=ExportFormat.STL, sink_factory=Sinks()
        )
        result = workflow.run(json.dumps(bracket().model_dump(mode="json")))
        self.assertTrue(result.ok, result.failure)
        output = result.output("part")
        assert output is not None and output.export is not None
        self.assertTrue(output.verification.verified)
        mesh = read_mesh(output.export.data, format=MeshFileFormat.STL, unit=LengthUnit.MM)
        self.assertLess(mesh_signed_volume(mesh), 60 * 40 * 8)
        self.assertEqual(workflow.run(json.dumps(bracket().model_dump(mode="json"))), result)


class FailureTests(unittest.TestCase):
    def assert_nothing_exported(self, result, sinks: Sinks) -> None:  # type: ignore[no-untyped-def]
        self.assertFalse(result.ok)
        self.assertEqual(sinks.by_name, {})
        self.assertTrue(all(o.export is None for o in result.outputs))

    def test_a_compilation_failure_stops_before_execution(self) -> None:
        sinks = Sinks()
        result = GeometryGenerationWorkflow(export_format=ExportFormat.STL, sink_factory=sinks).run('{"nodes": []}')
        assert result.failure is not None
        self.assertEqual((result.failure.stage, result.failure.code), (GenerationStage.COMPILE, GenerationFailureCode.COMPILATION_FAILED))
        self.assertTrue(result.compiler_diagnostics)
        self.assertIsNone(result.plan)
        self.assertIsNone(result.execution)
        self.assert_nothing_exported(result, sinks)

    def test_an_execution_failure_carries_the_diagnostics(self) -> None:
        document = bracket()
        sinks = Sinks()
        result = GeometryGenerationWorkflow(export_format=ExportFormat.STL, sink_factory=sinks).run(document)  # no Boolean kernel
        assert result.failure is not None and result.execution is not None
        self.assertEqual((result.failure.stage, result.failure.code), (GenerationStage.EXECUTE, GenerationFailureCode.EXECUTION_FAILED))
        self.assertEqual(result.execution.diagnostics[0].code, ExecutionCode.KERNEL_UNAVAILABLE)
        self.assertIsNotNone(result.plan)
        self.assert_nothing_exported(result, sinks)

    def test_a_failed_specification_stops_every_export(self) -> None:
        document = GeometryDocument.create(
            nodes=[BoxNode(id="a", size_x=10, size_y=10, size_z=10), BoxNode(id="b", size_x=20, size_y=20, size_z=20)],
            outputs=[OutputSelection(name="a", node="a"), OutputSelection(name="b", node="b")],
        )
        sinks = Sinks()
        specs = {"b": VerificationSpec(unit=LengthUnit.MM, volume=exact(1))}
        result = GeometryGenerationWorkflow(specs=specs, export_format=ExportFormat.STL, sink_factory=sinks).run(document)
        assert result.failure is not None
        self.assertEqual((result.failure.stage, result.failure.code, result.failure.output), (GenerationStage.VERIFY, GenerationFailureCode.VERIFICATION_FAILED, "b"))
        self.assertEqual({o.name for o in result.outputs}, {"a", "b"})  # reports of every output are returned
        failed = result.output("b")
        assert failed is not None
        self.assertTrue(failed.verification.failed)
        self.assert_nothing_exported(result, sinks)

    def test_an_incomplete_verification_is_not_verified(self) -> None:
        sinks = Sinks()
        workflow = GeometryGenerationWorkflow(check_self_intersection=False, export_format=ExportFormat.STL, sink_factory=sinks)
        result = workflow.run(box_document())
        assert result.failure is not None
        self.assertEqual(result.failure.code, GenerationFailureCode.VERIFICATION_INCOMPLETE)
        self.assertTrue(result.outputs[0].verification.not_run)
        self.assertIs(result.outputs[0].verification.not_run[0].status, CheckStatus.NOT_RUN)
        self.assert_nothing_exported(result, sinks)

    def test_a_spec_for_an_unknown_output_fails_before_execution(self) -> None:
        specs = {"nope": VerificationSpec(unit=LengthUnit.MM, volume=exact(1))}
        result = GeometryGenerationWorkflow(specs=specs).run(box_document())
        assert result.failure is not None
        self.assertEqual((result.failure.code, result.failure.output), (GenerationFailureCode.UNKNOWN_SPEC_OUTPUT, "nope"))
        self.assertIsNone(result.execution)

    def test_an_export_failure_calls_no_sink(self) -> None:
        from shapein3d.exporters import ExportLimits

        sinks = Sinks()
        workflow = GeometryGenerationWorkflow(export_format=ExportFormat.STL, sink_factory=sinks, export_limits=ExportLimits(max_faces=3))
        result = workflow.run(box_document())
        assert result.failure is not None
        self.assertEqual((result.failure.stage, result.failure.export_code), (GenerationStage.EXPORT, MeshExportErrorCode.TOO_MANY_FACES))
        self.assert_nothing_exported(result, sinks)

    def test_a_failing_sink_is_reported_with_a_fixed_message(self) -> None:
        result = GeometryGenerationWorkflow(export_format=ExportFormat.STL, sink_factory=Sinks(failing="out")).run(box_document())
        assert result.failure is not None
        self.assertEqual(result.failure.export_code, MeshExportErrorCode.SINK_FAILED)
        self.assertNotIn("secret", result.model_dump_json())
        self.assertTrue(all(o.export is None for o in result.outputs))

    def test_the_workflow_is_reusable_after_a_failure(self) -> None:
        workflow = GeometryGenerationWorkflow(export_format=ExportFormat.STL)
        self.assertFalse(workflow.run("{}").ok)
        self.assertTrue(workflow.run(box_document()).ok)

    def test_argument_types(self) -> None:
        for kwargs in (
            {"export_format": "stl"},
            {"sink_factory": Sinks()},
            {"export_format": ExportFormat.STL, "sink_factory": 3},
            {"specs": {"a": 1}},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(TypeError):
                GeometryGenerationWorkflow(**kwargs)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            GeometryGenerationWorkflow().run(3)


class CoexistenceTests(unittest.TestCase):
    def test_detection_and_generation_do_not_know_each_other(self) -> None:
        detection_source = Path(inspect.getsourcefile(DetectionWorkflow) or "").read_text(encoding="utf-8")
        generation_source = Path(generation_module.__file__ or "").read_text(encoding="utf-8")
        self.assertNotIn("shapein3d.workflows.generation", detection_source)
        self.assertNotIn("shapein3d.workflows.detection", generation_source)
        self.assertNotIn("shapein3d.intelligence", generation_source)
        self.assertNotIn("shapein3d.checkpoints", generation_source)

    def test_an_application_can_use_a_detection_result_and_a_generation_result_together(self) -> None:
        from fake_providers import ScriptedDetector
        from test_workflows_detection import build, needs_review
        from test_intelligence_detection import TASK, T0, T1, Clock, make_media

        checkpoint = build(ScriptedDetector([needs_review()]), clock=Clock(T0, T1)).start(make_media(), TASK)
        analysis = checkpoint.analysis
        self.assertIsInstance(analysis, AnalysisResult)
        generated = GeometryGenerationWorkflow(export_format=ExportFormat.STL).run(box_document())
        self.assertTrue(generated.ok)
        # Both results are independent immutable values the application may store side by side.
        record = {"analysis": analysis.model_dump(mode="json"), "plan_digest": generated.plan.digest if generated.plan else None}
        self.assertEqual(set(record), {"analysis", "plan_digest"})


class SourceTests(unittest.TestCase):
    def test_generation_is_synchronous_and_imports_only_allowed_packages(self) -> None:
        tree = ast.parse(Path(generation_module.__file__ or "").read_text(encoding="utf-8"))
        sdk: set[str] = set()
        for node in ast.walk(tree):
            self.assertNotIsInstance(node, (ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith))
            if isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0)
                if (node.module or "").startswith("shapein3d."):
                    sdk.add(node.module.split(".")[1])  # type: ignore[union-attr]
        self.assertLessEqual(sdk, {"compiler", "contracts", "executor", "exporters", "geometry", "verification"})

    def test_importing_workflows_loads_no_engine(self) -> None:
        import subprocess

        script = (
            "import sys\nimport shapein3d.workflows\n"
            "assert not [m for m in sys.modules if m.split('.')[0] in ('numpy', 'trimesh', 'manifold3d', 'PIL', 'asyncio')]\n"
        )
        run = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_the_helper_module_is_importable(self) -> None:
        self.assertIsNotNone(importlib.util.find_spec("shapein3d.workflows.generation"))


if __name__ == "__main__":
    unittest.main()
