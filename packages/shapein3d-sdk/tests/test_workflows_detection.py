"""Tests for DetectionWorkflow: start() composes detect_image, resume() delegates to apply_reviews."""

import ast
import importlib.util
import inspect
import subprocess
import sys
import unittest
from datetime import timezone
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests is not a package

from fake_providers import ScriptedDetector  # noqa: E402
from shapein3d.checkpoints import CheckpointError, CheckpointErrorCode  # noqa: E402
from shapein3d.contracts import (  # noqa: E402
    AnalysisResult,
    AnalysisTask,
    Candidate,
    ConfidencePolicy,
    Detection,
    OperationKind,
    Review,
    ReviewDecision,
    WorkflowCheckpoint,
    effective_identity,
)
from shapein3d.intelligence import ImageLimits, IntelligenceError, IntelligenceErrorCode  # noqa: E402
from shapein3d.providers import ProviderCallError, ProviderErrorCode  # noqa: E402
from shapein3d.workflows import DetectionWorkflow  # noqa: E402
import shapein3d.workflows as workflows_package  # noqa: E402
import shapein3d.workflows.detection as detection_module  # noqa: E402
from test_intelligence_detection import (  # noqa: E402
    ORIGINAL,
    POLICY,
    RULE,
    TASK,
    T0,
    T1,
    Clock,
    Preparer,
    StoredReader,
    answer,
    found,
    make_media,
    prepared_for,
)

HAVE_PILLOW = importlib.util.find_spec("PIL") is not None
requires_pillow = unittest.skipUnless(HAVE_PILLOW, "Pillow (the images extra) is not installed")
TESTS = Path(__file__).resolve().parent


def build(
    detector: Any,
    *,
    reader: Any = None,
    policy: ConfidencePolicy = POLICY,
    preparer: Any = "default",
    **options: Any,
) -> DetectionWorkflow:
    return DetectionWorkflow(
        detector=detector,
        reader=reader if reader is not None else StoredReader(ORIGINAL),
        confidence_policy=policy,
        image_preparer=Preparer() if preparer == "default" else preparer,
        **options,
    )


def review(checkpoint: WorkflowCheckpoint, subject: Any, decision: str, request: Any = None, **extra: Any) -> Review:
    return Review(subject_id=subject, request_id=request, decision=decision, reviewer="user-1", **extra)


def needs_review() -> Any:
    """A response with a low detection score and two close candidates: two review requests."""
    return answer(found("bolt", confidence=0.1, identity=0.9, more=(("screw", 0.89),)))


class StartTests(unittest.TestCase):
    def test_a_successful_start_gives_a_valid_first_checkpoint(self) -> None:
        detector = ScriptedDetector([needs_review()])
        media = make_media()
        checkpoint = build(detector, clock=Clock(T0, T1)).start(media, TASK)
        self.assertIsInstance(checkpoint, WorkflowCheckpoint)
        self.assertEqual(checkpoint.schema_version, 1)
        self.assertEqual((checkpoint.workflow_name, checkpoint.workflow_version), ("detection", 1))
        self.assertEqual(checkpoint.sequence, 0)
        self.assertEqual(checkpoint.status, "awaiting_review")
        self.assertEqual(checkpoint.task, TASK)
        self.assertEqual(checkpoint.confidence_policy, POLICY)
        self.assertEqual(checkpoint.analysis.media_inputs, (media,))
        self.assertEqual(detector.call_count, 1)
        WorkflowCheckpoint.model_validate_json(checkpoint.model_dump_json())

    def test_exactly_one_detection_operation_and_one_detect_step(self) -> None:
        checkpoint = build(ScriptedDetector([needs_review()])).start(make_media(), TASK)
        operations = checkpoint.analysis.operations
        self.assertEqual(len(operations), 1)
        self.assertIs(operations[0].kind, OperationKind.DETECTION)
        self.assertEqual(len(checkpoint.completed_steps), 1)
        step = checkpoint.completed_steps[0]
        self.assertEqual(step.name, "detect")
        self.assertEqual(step.operation_ids, (operations[0].id,))
        self.assertEqual(checkpoint.analysis.reviews, ())

    def test_pending_requests_and_status_come_from_the_analysis(self) -> None:
        checkpoint = build(ScriptedDetector([needs_review()])).start(make_media(), TASK)
        self.assertEqual(len(checkpoint.pending_review_requests), 2)
        self.assertEqual(checkpoint.pending_review_requests, checkpoint.analysis.review_requests)
        self.assertEqual(checkpoint.status, "awaiting_review")

    def test_a_confident_response_is_completed(self) -> None:
        checkpoint = build(ScriptedDetector([answer(found())])).start(make_media(), TASK)
        self.assertEqual(checkpoint.status, "completed")
        self.assertEqual(checkpoint.pending_review_requests, ())
        self.assertEqual(len(checkpoint.analysis.detections), 1)

    def test_zero_detections_gives_a_completed_checkpoint_without_invented_records(self) -> None:
        checkpoint = build(ScriptedDetector([answer()])).start(make_media(), TASK)
        analysis = checkpoint.analysis
        self.assertEqual((analysis.targets, analysis.detections, analysis.candidates, analysis.review_requests), ((), (), (), ()))
        self.assertEqual(checkpoint.status, "completed")
        self.assertEqual(len(analysis.operations), 1)
        self.assertEqual(checkpoint.completed_steps[0].operation_ids, (analysis.operations[0].id,))

    def test_no_matching_rule_asks_for_review(self) -> None:
        checkpoint = build(ScriptedDetector([answer(found())]), policy=ConfidencePolicy()).start(make_media(), TASK)
        self.assertEqual(checkpoint.status, "awaiting_review")
        self.assertIsNone(checkpoint.analysis.operations[0].confidence_rule)

    def test_the_operation_records_the_configured_policy_rule(self) -> None:
        checkpoint = build(ScriptedDetector([answer(found())])).start(make_media(), TASK)
        self.assertEqual(checkpoint.analysis.operations[0].confidence_rule, RULE)

    def test_each_start_makes_a_new_checkpoint_and_the_workflow_keeps_no_state(self) -> None:
        workflow = build(ScriptedDetector([answer(found()), answer(found())]))
        first = workflow.start(make_media(), TASK)
        second = workflow.start(make_media(), TASK)
        self.assertNotEqual(first.id, second.id)
        self.assertNotEqual(first.analysis.id, second.analysis.id)
        self.assertEqual((first.sequence, second.sequence), (0, 0))
        self.assertEqual(
            sorted(vars(workflow)),
            ["_clock", "_confidence_policy", "_detector", "_image_limits", "_image_preparer", "_reader"],
        )

    def test_the_clock_is_used_for_the_operation_times(self) -> None:
        clock = Clock(T0, T1)
        checkpoint = build(ScriptedDetector([answer()]), clock=clock).start(make_media(), TASK)
        operation = checkpoint.analysis.operations[0]
        self.assertEqual((operation.started_at, operation.completed_at), (T0, T1))
        self.assertEqual(clock.calls, 2)

    def test_the_default_clock_is_utc(self) -> None:
        checkpoint = build(ScriptedDetector([answer()])).start(make_media(), TASK)
        started = checkpoint.analysis.operations[0].started_at
        assert started is not None
        self.assertEqual(started.utcoffset(), timezone.utc.utcoffset(None))

    def test_a_naive_clock_is_rejected_without_a_checkpoint(self) -> None:
        from datetime import datetime

        detector = ScriptedDetector([answer()])
        with self.assertRaises(ValueError):
            build(detector, clock=Clock(datetime(2026, 1, 1), T1)).start(make_media(), TASK)
        self.assertEqual(detector.call_count, 0)

    def test_start_calls_detect_image_once_with_the_configuration(self) -> None:
        detector, reader, preparer = ScriptedDetector([answer()]), StoredReader(ORIGINAL), Preparer()
        limits, clock = ImageLimits(max_side=200), Clock(T0, T1)
        workflow = DetectionWorkflow(
            detector=detector,
            reader=reader,
            confidence_policy=POLICY,
            image_limits=limits,
            image_preparer=preparer,
            clock=clock,
        )
        media = make_media()
        with mock.patch.object(detection_module, "detect_image", wraps=detection_module.detect_image) as spy:
            workflow.start(media, TASK)
        spy.assert_called_once_with(
            media,
            TASK,
            detector=detector,
            reader=reader,
            confidence_policy=POLICY,
            image_preparer=preparer,
            image_limits=limits,
            clock=clock,
        )
        self.assertEqual(detector.call_count, 1)

    def test_the_default_clock_argument_is_not_passed_when_none_is_configured(self) -> None:
        workflow = build(ScriptedDetector([answer()]))
        with mock.patch.object(detection_module, "detect_image", wraps=detection_module.detect_image) as spy:
            workflow.start(make_media(), TASK)
        self.assertNotIn("clock", spy.call_args.kwargs)

    def test_the_checkpoint_holds_no_detector_reader_or_storage_objects(self) -> None:
        detector, reader = ScriptedDetector([answer(found())]), StoredReader(ORIGINAL)
        checkpoint = build(detector, reader=reader, preparer=Preparer()).start(make_media(), TASK)
        text = checkpoint.model_dump_json()
        for name in ("ScriptedDetector", "StoredReader", "Preparer", "Clock", "detector", "reader", "_image_preparer"):
            self.assertNotIn(name, text)
        self.assertEqual(
            set(checkpoint.model_dump()),
            {"schema_version", "id", "workflow_name", "workflow_version", "sequence", "status", "completed_steps", "task", "confidence_policy", "analysis"},
        )

    def test_the_original_bytes_are_not_stored(self) -> None:
        checkpoint = build(ScriptedDetector([answer(found())])).start(make_media(), TASK)
        self.assertNotIn(ORIGINAL.hex(), checkpoint.model_dump_json())
        self.assertNotIn("data", checkpoint.model_dump()["analysis"]["media_inputs"][0])

    def test_inputs_are_not_changed(self) -> None:
        media = make_media()
        task = AnalysisTask(instructions="Find bolts.", label_vocabulary=None, max_detections=4)
        before = (media.model_dump(), task.model_dump(), POLICY.model_dump())
        build(ScriptedDetector([answer(found())])).start(media, task)
        self.assertEqual((media.model_dump(), task.model_dump(), POLICY.model_dump()), before)


class StartFailureTests(unittest.TestCase):
    def test_a_provider_failure_propagates_and_is_not_retried(self) -> None:
        original = RuntimeError("provider text")
        detector = ScriptedDetector([original, answer(found())], repeat_last=True)
        workflow = build(detector)
        with self.assertRaises(ProviderCallError) as context:
            workflow.start(make_media(), TASK)
        self.assertIs(context.exception.code, ProviderErrorCode.PROVIDER_FAILED)
        self.assertIs(context.exception.__cause__, original)
        self.assertEqual(detector.call_count, 1)

    def test_a_provider_call_error_passes_through_unchanged(self) -> None:
        error = ProviderCallError(ProviderErrorCode.INVALID_PROVIDER_RESPONSE)
        with self.assertRaises(ProviderCallError) as context:
            build(ScriptedDetector([error])).start(make_media(), TASK)
        self.assertIs(context.exception, error)

    def test_an_invalid_response_makes_no_checkpoint(self) -> None:
        task = AnalysisTask(instructions="x", label_vocabulary=("nut",), max_detections=1)
        with self.assertRaises(ProviderCallError) as context:
            build(ScriptedDetector([answer(found())])).start(make_media(), task)
        self.assertIs(context.exception.code, ProviderErrorCode.INVALID_PROVIDER_RESPONSE)

    def test_a_failure_leaves_the_workflow_usable_and_stateless(self) -> None:
        detector = ScriptedDetector([RuntimeError("x"), answer(found())])
        workflow = build(detector)
        with self.assertRaises(ProviderCallError):
            workflow.start(make_media(), TASK)
        checkpoint = workflow.start(make_media(), TASK)
        self.assertEqual(checkpoint.sequence, 0)
        self.assertEqual(len(checkpoint.analysis.operations), 1)
        self.assertEqual(detector.call_count, 2)

    def test_a_media_verification_failure_does_not_call_the_provider(self) -> None:
        detector = ScriptedDetector([answer()])
        with self.assertRaises(IntelligenceError) as context:
            build(detector, reader=StoredReader(ORIGINAL + b"x")).start(make_media(), TASK)
        self.assertIs(context.exception.code, IntelligenceErrorCode.IMAGE_INTEGRITY_MISMATCH)
        self.assertEqual(detector.call_count, 0)

    def test_an_image_preparation_failure_does_not_call_the_provider(self) -> None:
        error = IntelligenceError(IntelligenceErrorCode.IMAGE_DECODE_FAILED)
        detector = ScriptedDetector([answer()])
        with self.assertRaises(IntelligenceError) as context:
            build(detector, preparer=Preparer(error=error)).start(make_media(), TASK)
        self.assertIs(context.exception, error)
        self.assertEqual(detector.call_count, 0)

    def test_a_custom_preparer_is_checked_against_the_limits(self) -> None:
        media = make_media()
        detector = ScriptedDetector([answer()])
        workflow = build(detector, preparer=Preparer(prepared_for(media, 64, 32)), image_limits=ImageLimits(max_side=16))
        with self.assertRaises(IntelligenceError) as context:
            workflow.start(media, TASK)
        self.assertIs(context.exception.code, IntelligenceErrorCode.IMAGE_TOO_LARGE)
        self.assertEqual(detector.call_count, 0)

    def test_invalid_inputs(self) -> None:
        workflow = build(ScriptedDetector([answer()], repeat_last=True))
        with self.assertRaises(TypeError):
            workflow.start("media", TASK)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            workflow.start(make_media(), "task")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            workflow.start(make_media())  # type: ignore[call-arg]
        with self.assertRaises(TypeError):
            workflow.start(TASK, make_media())  # type: ignore[arg-type]

    def test_constructor_arguments_are_checked(self) -> None:
        good: dict[str, Any] = {
            "detector": ScriptedDetector([]),
            "reader": StoredReader(ORIGINAL),
            "confidence_policy": POLICY,
        }
        bad: list[tuple[str, Any]] = [
            ("detector", object()),
            ("reader", object()),
            ("confidence_policy", {}),
            ("confidence_policy", None),
            ("image_limits", {"max_side": 1}),
            ("image_preparer", object()),
            ("clock", 5),
        ]
        for name, value in bad:
            with self.subTest(name=name):
                with self.assertRaises(TypeError):
                    DetectionWorkflow(**{**good, name: value})
        with self.assertRaises(TypeError):
            DetectionWorkflow(good["detector"], good["reader"], POLICY)  # type: ignore[misc]
        with self.assertRaises(TypeError):
            DetectionWorkflow(detector=good["detector"], reader=good["reader"])  # type: ignore[call-arg]
        DetectionWorkflow(**good)


class ResumeTests(unittest.TestCase):
    def started(self) -> tuple[WorkflowCheckpoint, ScriptedDetector]:
        detector = ScriptedDetector([needs_review()])
        return build(detector).start(make_media(), TASK), detector

    def ids(self, checkpoint: WorkflowCheckpoint) -> dict[str, Any]:
        detection = checkpoint.analysis.detections[0]
        first, second = checkpoint.analysis.candidates
        by_reason = {request.reasons[0].value: request for request in checkpoint.analysis.review_requests}
        return {
            "detection": detection,
            "first": first,
            "second": second,
            "detection_request": by_reason["low_detection_confidence"],
            "identity_request": by_reason["ambiguous_candidates"],
        }

    def test_reviews_move_the_checkpoint_forward(self) -> None:
        checkpoint, detector = self.started()
        ids = self.ids(checkpoint)
        reviews = [review(checkpoint, ids["detection"].id, "confirmed", ids["detection_request"].id)]
        updated = DetectionWorkflow.resume(checkpoint, reviews)
        self.assertEqual(updated.sequence, 1)
        self.assertEqual(updated.status, "awaiting_review")
        self.assertEqual([request.id for request in updated.pending_review_requests], [ids["identity_request"].id])
        self.assertEqual([step.name for step in updated.completed_steps], ["detect", "review"])
        self.assertEqual(updated.completed_steps[0], checkpoint.completed_steps[0])
        self.assertEqual(updated.analysis.operations[0], checkpoint.analysis.operations[0])
        self.assertEqual(detector.call_count, 1)

    def test_resolving_every_request_completes_the_checkpoint(self) -> None:
        checkpoint, _ = self.started()
        ids = self.ids(checkpoint)
        reviews = [
            review(checkpoint, ids["detection"].id, "confirmed", ids["detection_request"].id),
            review(checkpoint, ids["first"].id, "confirmed", ids["identity_request"].id),
            review(checkpoint, ids["second"].id, "rejected", ids["identity_request"].id),
        ]
        updated = DetectionWorkflow.resume(checkpoint, reviews)
        self.assertEqual(updated.status, "completed")
        self.assertEqual(updated.pending_review_requests, ())
        self.assertEqual(len(updated.analysis.operations), 2)
        self.assertEqual(effective_identity(updated.analysis, ids["first"].target_id).label, "bolt")

    def test_a_replacement_changes_the_identity_and_is_appended(self) -> None:
        checkpoint, _ = self.started()
        ids = self.ids(checkpoint)
        target = ids["first"].target_id
        hook = Candidate(target_id=target, label="hook")
        reviews = [
            review(checkpoint, ids["first"].id, "rejected", ids["identity_request"].id, replacement_id=hook.id),
            review(checkpoint, ids["second"].id, "rejected", ids["identity_request"].id),
        ]
        updated = DetectionWorkflow.resume(checkpoint, reviews, replacements=[hook])
        self.assertEqual(updated.analysis.candidates[:2], checkpoint.analysis.candidates)
        self.assertEqual(updated.analysis.candidates[-1], hook)
        self.assertEqual(effective_identity(updated.analysis, target).label, "hook")

    def test_a_detection_replacement(self) -> None:
        checkpoint, _ = self.started()
        ids = self.ids(checkpoint)
        original = ids["detection"]
        moved = Detection(target_id=original.target_id, media=original.media)
        reviews = [review(checkpoint, original.id, "rejected", ids["detection_request"].id, replacement_id=moved.id)]
        updated = DetectionWorkflow.resume(checkpoint, reviews, [moved])
        self.assertEqual([item.id for item in updated.analysis.detections], [original.id, moved.id])

    def test_history_is_append_only(self) -> None:
        checkpoint, _ = self.started()
        ids = self.ids(checkpoint)
        first = DetectionWorkflow.resume(checkpoint, [review(checkpoint, ids["detection"].id, "confirmed", ids["detection_request"].id)])
        second = DetectionWorkflow.resume(first, [review(first, ids["first"].id, "confirmed")])
        for older, newer in ((checkpoint, first), (first, second)):
            for name in ("targets", "detections", "candidates", "review_requests", "operations", "reviews"):
                before, after = getattr(older.analysis, name), getattr(newer.analysis, name)
                self.assertEqual(after[: len(before)], before, name)
            self.assertEqual(newer.completed_steps[: len(older.completed_steps)], older.completed_steps)
        self.assertEqual((first.sequence, second.sequence), (1, 2))

    def test_an_identical_replay_is_a_no_op_that_returns_the_same_object(self) -> None:
        checkpoint, _ = self.started()
        ids = self.ids(checkpoint)
        batch = [review(checkpoint, ids["detection"].id, "confirmed", ids["detection_request"].id)]
        updated = DetectionWorkflow.resume(checkpoint, batch)
        again = DetectionWorkflow.resume(updated, batch)
        self.assertIs(again, updated)
        self.assertEqual(again.sequence, 1)
        self.assertIs(DetectionWorkflow.resume(checkpoint, []), checkpoint)
        self.assertEqual(checkpoint.sequence, 0)

    def test_conflicting_and_invalid_batches_are_rejected_atomically(self) -> None:
        checkpoint, _ = self.started()
        ids = self.ids(checkpoint)
        updated = DetectionWorkflow.resume(
            checkpoint, [r1 := review(checkpoint, ids["detection"].id, "confirmed", ids["detection_request"].id)]
        )
        snapshot = updated.model_dump_json()
        cases = [
            (CheckpointErrorCode.REVIEW_CONFLICT, [r1.model_copy(update={"decision": ReviewDecision.REJECTED})]),
            (
                CheckpointErrorCode.REQUEST_ALREADY_RESOLVED,
                [review(updated, ids["detection"].id, "rejected", ids["detection_request"].id)],
            ),
            (
                CheckpointErrorCode.INVALID_REVIEW_BATCH,
                [review(updated, ids["first"].id, "confirmed", ids["identity_request"].id), review(updated, ids["detection"].id, "confirmed", ids["identity_request"].id)],
            ),
            (
                CheckpointErrorCode.IDENTITY_CONFLICT,
                [review(updated, ids["first"].id, "confirmed", ids["identity_request"].id), review(updated, ids["second"].id, "confirmed", ids["identity_request"].id)],
            ),
        ]
        for code, batch in cases:
            with self.subTest(code=code):
                with self.assertRaises(CheckpointError) as context:
                    DetectionWorkflow.resume(updated, batch)
                self.assertIs(context.exception.code, code)
                self.assertEqual(updated.model_dump_json(), snapshot)
        self.assertEqual(updated.sequence, 1)

    def test_a_missing_replacement_is_rejected(self) -> None:
        checkpoint, _ = self.started()
        ids = self.ids(checkpoint)
        reviews = [review(checkpoint, ids["first"].id, "rejected", ids["identity_request"].id, replacement_id=Candidate(target_id=ids["first"].target_id, label="x").id)]
        with self.assertRaises(CheckpointError) as context:
            DetectionWorkflow.resume(checkpoint, reviews)
        self.assertIs(context.exception.code, CheckpointErrorCode.INVALID_REVIEW_BATCH)

    def test_an_incompatible_checkpoint_is_rejected(self) -> None:
        checkpoint, _ = self.started()
        for update in ({"workflow_name": "measurement"}, {"workflow_version": 2}):
            with self.subTest(update=update):
                other = checkpoint.model_copy(update=update)
                with self.assertRaises(CheckpointError) as context:
                    DetectionWorkflow.resume(other, [])
                self.assertIs(context.exception.code, CheckpointErrorCode.CHECKPOINT_INCOMPATIBLE)

    def test_resume_needs_no_workflow_instance_and_never_calls_the_detector(self) -> None:
        detector = ScriptedDetector([needs_review()], repeat_last=True)
        workflow = build(detector)
        checkpoint = workflow.start(make_media(), TASK)
        ids = self.ids(checkpoint)
        batch = [review(checkpoint, ids["detection"].id, "confirmed", ids["detection_request"].id)]
        calls = detector.call_count
        for resume in (DetectionWorkflow.resume, workflow.resume):
            resume(checkpoint, batch)
        self.assertEqual(detector.call_count, calls)
        reader = StoredReader(ORIGINAL)
        DetectionWorkflow.resume(checkpoint, batch)
        self.assertEqual(reader.limits, [])

    def test_resume_delegates_to_apply_reviews_and_returns_its_result(self) -> None:
        sentinel = object()
        checkpoint, _ = self.started()
        with mock.patch.object(detection_module, "apply_reviews", return_value=sentinel) as spy:
            result = DetectionWorkflow.resume(checkpoint, ["r"], replacements=["p"])  # type: ignore[arg-type]
        self.assertIs(result, sentinel)
        spy.assert_called_once_with(checkpoint, ["r"], replacements=["p"])

    def test_argument_types_are_checked_by_apply_reviews(self) -> None:
        checkpoint, _ = self.started()
        with self.assertRaises(TypeError):
            DetectionWorkflow.resume("checkpoint", [])  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            DetectionWorkflow.resume(checkpoint, "reviews")  # type: ignore[arg-type]

    def test_a_checkpoint_survives_storage_between_start_and_resume(self) -> None:
        checkpoint, _ = self.started()
        ids = self.ids(checkpoint)
        stored = checkpoint.model_dump_json()
        loaded = WorkflowCheckpoint.model_validate_json(stored)
        updated = DetectionWorkflow.resume(loaded, [review(loaded, ids["detection"].id, "confirmed", ids["detection_request"].id)])
        self.assertEqual(updated.sequence, 1)
        self.assertEqual(updated.id, checkpoint.id)


@requires_pillow
class DefaultPreparationTests(unittest.TestCase):
    def test_the_default_preparer_runs_the_whole_workflow(self) -> None:
        detector = ScriptedDetector([needs_review()])
        workflow = DetectionWorkflow(
            detector=detector,
            reader=StoredReader(ORIGINAL),
            confidence_policy=POLICY,
            clock=Clock(T0, T1),
        )
        checkpoint = workflow.start(make_media(), TASK)
        request = detector.last_request
        assert request is not None
        self.assertTrue(request.image.data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual((request.image.width_px, request.image.height_px), (64, 32))
        self.assertEqual(checkpoint.status, "awaiting_review")
        rendition = checkpoint.analysis.operations[0].renditions[0]
        self.assertEqual((rendition.size.width_px, rendition.size.height_px), (64, 32))
        AnalysisResult.model_validate(checkpoint.analysis)


class PackageTests(unittest.TestCase):
    def test_public_api(self) -> None:
        self.assertIn("DetectionWorkflow", workflows_package.__all__)
        self.assertIs(workflows_package.DetectionWorkflow, detection_module.DetectionWorkflow)
        namespace: dict[str, Any] = {}
        exec("from shapein3d.workflows import *", namespace)
        namespace.pop("__builtins__")
        self.assertEqual(set(namespace), set(workflows_package.__all__))

    def test_signatures(self) -> None:
        init = inspect.signature(DetectionWorkflow.__init__).parameters
        self.assertEqual(
            list(init), ["self", "detector", "reader", "confidence_policy", "image_limits", "image_preparer", "clock"]
        )
        for name in list(init)[1:]:
            self.assertIs(init[name].kind, inspect.Parameter.KEYWORD_ONLY, name)
        for name in ("image_limits", "image_preparer", "clock"):
            self.assertIsNone(init[name].default)
        resume = inspect.signature(DetectionWorkflow.resume).parameters
        self.assertEqual(list(resume), ["checkpoint", "reviews", "replacements"])
        self.assertIsInstance(inspect.getattr_static(DetectionWorkflow, "resume"), staticmethod)
        for function in (DetectionWorkflow.start, DetectionWorkflow.resume):
            self.assertFalse(inspect.iscoroutinefunction(function))

    def test_the_package_holds_only_its_modules(self) -> None:
        directory = Path(workflows_package.__file__ or "").resolve().parent
        self.assertEqual({path.stem for path in directory.glob("*.py")}, {"__init__", "detection", "generation", "instructions"})

    def test_sources_are_synchronous_and_import_only_allowed_packages(self) -> None:
        directory = Path(workflows_package.__file__ or "").resolve().parent
        # The import rules of generation.py are checked in test_workflows_generation.py.
        for path in [directory / "detection.py"]:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            imported: set[str] = set()
            for node in ast.walk(tree):
                self.assertNotIsInstance(node, (ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith), path.name)
                if isinstance(node, ast.Import):
                    imported.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    self.assertEqual(node.level, 0, path.name)
                    imported.add(node.module or "")
            sdk = {name.split(".")[1] for name in imported if name.startswith("shapein3d.")}
            self.assertLessEqual(sdk, {"checkpoints", "contracts", "intelligence", "providers", "workflows"}, path.name)
            self.assertNotIn("ingestion", sdk)
            top = {name.split(".")[0] for name in imported}
            self.assertLessEqual(top, {"collections", "datetime", "typing", "shapein3d"}, path.name)
            names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
            attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
            for banned in ("open", "environ", "getenv", "sleep", "Thread", "subprocess", "asyncio", "logging", "warnings", "prepare_image", "call_detector", "normalize_detection_response"):
                self.assertNotIn(banned, names | attributes, path.name)

    def test_importing_the_workflow_does_not_need_or_load_pillow_or_ingestion(self) -> None:
        script = (
            "import sys\n"
            "sys.modules['PIL'] = None\n"
            "from shapein3d.workflows import DetectionWorkflow\n"
            "import shapein3d.contracts, shapein3d.providers, shapein3d.intelligence, shapein3d.checkpoints\n"
            "loaded = sorted(m for m in sys.modules if m.startswith(('shapein3d.ingestion', 'PIL.')) or m == 'asyncio')\n"
            "assert not loaded, loaded\n"
        )
        run = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_the_workflow_runs_without_pillow_with_a_custom_preparer(self) -> None:
        script = (
            "import sys\n"
            "sys.modules['PIL'] = None\n"
            f"sys.path.insert(0, {str(TESTS)!r})\n"
            "from fake_providers import ScriptedDetector\n"
            "from test_intelligence_detection import *\n"
            "from shapein3d.workflows import DetectionWorkflow\n"
            "from shapein3d.contracts import Review\n"
            "detector = ScriptedDetector([answer(found(confidence=0.1))])\n"
            "workflow = DetectionWorkflow(detector=detector, reader=StoredReader(ORIGINAL), confidence_policy=POLICY, image_preparer=Preparer())\n"
            "checkpoint = workflow.start(make_media(), TASK)\n"
            "assert checkpoint.status == 'awaiting_review' and checkpoint.sequence == 0\n"
            "request = checkpoint.pending_review_requests[0]\n"
            "detection = checkpoint.analysis.detections[0]\n"
            "updated = DetectionWorkflow.resume(checkpoint, [Review(subject_id=detection.id, request_id=request.id, decision='confirmed', reviewer='u')])\n"
            "assert updated.status == 'completed' and updated.sequence == 1 and detector.call_count == 1\n"
            "assert 'PIL.Image' not in sys.modules\n"
        )
        run = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_the_exports_of_other_packages_are_unchanged(self) -> None:
        import shapein3d.checkpoints as checkpoints
        import shapein3d.contracts as contracts
        import shapein3d.intelligence as intelligence
        import shapein3d.providers as providers

        for module in (checkpoints, contracts, intelligence, providers):
            self.assertNotIn("DetectionWorkflow", module.__all__)


if __name__ == "__main__":
    unittest.main()
