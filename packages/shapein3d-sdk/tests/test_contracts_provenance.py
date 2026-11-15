"""Tests for the provenance queries and the cycle finder."""

import ast
import inspect
import itertools
import subprocess
import sys
import unittest
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import UUID

import shapein3d
import shapein3d.contracts as contracts
import shapein3d.contracts.provenance as provenance_module
import shapein3d.contracts.units as units_module
from pydantic import ValidationError as PydanticValidationError

from shapein3d.contracts import (
    AnalysisResult,
    Candidate,
    RecordOrigin,
    producing_operation,
    record_origin,
    trace_sources,
)
from shapein3d.contracts.provenance import _find_cycles

POLICY = "oriented-png-rgb-white-v1"
SIZE = {"width_px": 620, "height_px": 600}


def uid(number: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{number:012d}")


T1, T2, T3 = uid(1), uid(2), uid(3)
M1, M2, M3 = uid(11), uid(12), uid(13)
D1, D2, D3, D4, D5 = uid(21), uid(22), uid(23), uid(24), uid(25)
O1, O2, O3, O4 = uid(31), uid(32), uid(33), uid(34)
R1, R2, R3, R4 = uid(41), uid(42), uid(43), uid(44)
UNKNOWN = uid(999)


def image(media_id: UUID) -> dict[str, Any]:
    return {"kind": "image", "id": str(media_id), "source": {"kind": "upload"}, "image_size": SIZE}


def document(media_id: UUID) -> dict[str, Any]:
    return {"kind": "document", "id": str(media_id), "source": {"kind": "upload"}}


def target(target_id: UUID) -> dict[str, Any]:
    return {"id": str(target_id), "label": f"target {target_id.int}"}


def detection(detection_id: UUID, target_id: UUID, media_id: UUID) -> dict[str, Any]:
    return {"id": str(detection_id), "target_id": str(target_id), "media": {"input_id": str(media_id)}}


def detect_op(input_id: UUID, outputs: tuple[UUID, ...], op_id: UUID) -> dict[str, Any]:
    return {
        "id": str(op_id),
        "kind": "detection",
        "producer": {"name": "shapein3d.intelligence.detect"},
        "provider": "fixture-provider",
        "model": {"name": "fixture-model"},
        "input_ids": [str(input_id)],
        "output_ids": [str(item) for item in outputs],
        "renditions": [
            {
                "media_id": str(input_id),
                "sha256": "ab" * 32,
                "size": SIZE,
                "exif_orientation": 1,
                "alpha_composited": False,
                "policy": POLICY,
            }
        ],
        "task_sha256": "cd" * 32,
    }


def review_op(inputs: tuple[UUID, ...], outputs: tuple[UUID, ...], op_id: UUID) -> dict[str, Any]:
    return {
        "id": str(op_id),
        "kind": "review",
        "producer": {"name": "shapein3d.checkpoints.apply_reviews"},
        "input_ids": [str(item) for item in inputs],
        "output_ids": [str(item) for item in outputs],
    }


def review(review_id: UUID, subject: UUID, replacement: UUID | None = None, decision: str = "rejected") -> dict[str, Any]:
    """A review of ``subject``; with ``replacement`` it rejects and replaces it."""
    data: dict[str, Any] = {"id": str(review_id), "subject_id": str(subject), "decision": decision, "reviewer": "user-1"}
    if replacement is not None:
        data["replacement_id"] = str(replacement)
    return data


def sample() -> AnalysisResult:
    """Two images. M1 gives T1 and D1, and review R1 replaces D1 with D2.
    T2 is a legacy target that no operation produced."""
    return AnalysisResult(
        schema_version=1,
        media_inputs=[image(M1), image(M2), document(M3)],
        targets=[target(T1), target(T2)],
        detections=[detection(D1, T1, M1), detection(D2, T1, M1)],
        operations=[detect_op(M1, (T1, D1), O1), review_op((D1,), (D2, R1), O2)],
        reviews=[review(R1, D1, D2)],
    )


class ProducingOperationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.result = sample()

    def test_finds_the_operation_that_produced_a_record(self) -> None:
        detection_op, review = self.result.operations
        self.assertIs(producing_operation(self.result, T1), detection_op)
        self.assertIs(producing_operation(self.result, D1), detection_op)
        self.assertIs(producing_operation(self.result, D2), review)

    def test_if_validation_was_bypassed_the_first_producer_is_returned(self) -> None:
        # A validated result has at most one producer, so this cannot happen
        # there. The choice is fixed so that the result is deterministic and
        # agrees with trace_sources, which also follows the first producer.
        bypassed = AnalysisResult.model_construct(
            schema_version=1,
            media_inputs=(),
            operations=(_plain_review((D1,), (D3,), O1), _plain_review((D2,), (D3,), O2)),
        )
        self.assertEqual(producing_operation(bypassed, D3), bypassed.operations[0])
        self.assertIs(producing_operation(bypassed, D3), bypassed.operations[0])

    def test_returns_none_for_a_record_without_a_producer(self) -> None:
        for record_id in (T2, M1, M2, M3):
            with self.subTest(record_id=record_id):
                self.assertIsNone(producing_operation(self.result, record_id))

    def test_returns_none_for_unknown_ids_and_for_operation_ids(self) -> None:
        for record_id in (UNKNOWN, O1, O2, self.result.operations[0].id):
            with self.subTest(record_id=record_id):
                self.assertIsNone(producing_operation(self.result, record_id))

    def test_an_input_is_not_a_product(self) -> None:
        self.assertIsNone(producing_operation(self.result, M1))
        self.assertEqual(self.result.operations[1].input_ids, (D1,))
        self.assertEqual(producing_operation(self.result, D1), self.result.operations[0])

    def test_a_result_without_operations_has_no_producers(self) -> None:
        empty = AnalysisResult(schema_version=1, targets=[target(T1)])
        self.assertIsNone(producing_operation(empty, T1))

    def test_arguments_are_checked(self) -> None:
        for result in (None, {}, "result", self.result.model_dump_json()):
            with self.subTest(result=type(result).__name__):
                with self.assertRaises(TypeError):
                    producing_operation(result, T1)  # type: ignore[arg-type]
        for record_id in (str(T1), 1, None, b"x"):
            with self.subTest(record_id=record_id):
                with self.assertRaises(TypeError):
                    producing_operation(self.result, record_id)  # type: ignore[arg-type]

    def test_does_not_change_the_result(self) -> None:
        before = self.result.model_dump_json()
        operations = self.result.operations
        producing_operation(self.result, T1)
        producing_operation(self.result, UNKNOWN)
        self.assertEqual(self.result.model_dump_json(), before)
        self.assertIs(self.result.operations, operations)


class RecordOriginTests(unittest.TestCase):
    def setUp(self) -> None:
        self.result = sample()

    def test_enum_has_exactly_three_members_in_units(self) -> None:
        self.assertTrue(issubclass(RecordOrigin, StrEnum))
        self.assertIs(RecordOrigin, units_module.RecordOrigin)
        self.assertEqual(
            [(member.name, member.value) for member in RecordOrigin],
            [("MACHINE", "machine"), ("HUMAN", "human"), ("UNATTRIBUTED", "unattributed")],
        )

    def test_a_record_from_a_detection_operation_is_machine(self) -> None:
        for record_id in (T1, D1):
            with self.subTest(record_id=record_id):
                self.assertIs(record_origin(self.result, record_id), RecordOrigin.MACHINE)

    def test_a_record_from_a_review_operation_is_human(self) -> None:
        self.assertIs(record_origin(self.result, D2), RecordOrigin.HUMAN)

    def test_a_record_without_a_producer_is_unattributed_not_human(self) -> None:
        for record_id in (T2, M1, M3, UNKNOWN, O1):
            with self.subTest(record_id=record_id):
                origin = record_origin(self.result, record_id)
                self.assertIs(origin, RecordOrigin.UNATTRIBUTED)
                self.assertIsNot(origin, RecordOrigin.HUMAN)

    def test_the_origin_follows_the_producing_operations_kind(self) -> None:
        for record_id in (T1, D1, D2, T2):
            operation = producing_operation(self.result, record_id)
            expected = (
                RecordOrigin.UNATTRIBUTED
                if operation is None
                else RecordOrigin.MACHINE
                if operation.is_machine_generated
                else RecordOrigin.HUMAN
            )
            with self.subTest(record_id=record_id):
                self.assertIs(record_origin(self.result, record_id), expected)

    def test_legacy_results_are_entirely_unattributed(self) -> None:
        legacy = AnalysisResult(schema_version=1, targets=[target(T1)], media_inputs=[image(M1)])
        self.assertIs(record_origin(legacy, T1), RecordOrigin.UNATTRIBUTED)
        self.assertIs(record_origin(legacy, M1), RecordOrigin.UNATTRIBUTED)

    def test_arguments_are_checked_and_the_result_is_unchanged(self) -> None:
        with self.assertRaises(TypeError):
            record_origin(None, T1)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            record_origin(self.result, str(T1))  # type: ignore[arg-type]
        before = self.result.model_dump_json()
        record_origin(self.result, D2)
        self.assertEqual(self.result.model_dump_json(), before)


class TraceSourcesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.result = sample()

    def test_a_media_input_traces_to_itself(self) -> None:
        for media_id in (M1, M2, M3):
            with self.subTest(media_id=media_id):
                self.assertEqual(trace_sources(self.result, media_id), (media_id,))

    def test_records_from_a_detection_operation_trace_to_its_input_image(self) -> None:
        self.assertEqual(trace_sources(self.result, T1), (M1,))
        self.assertEqual(trace_sources(self.result, D1), (M1,))

    def test_a_record_from_a_review_traces_through_the_reviewed_record(self) -> None:
        self.assertEqual(trace_sources(self.result, D2), (M1,))

    def test_records_without_a_traceable_source_return_an_empty_tuple(self) -> None:
        for record_id in (T2, UNKNOWN, O1, O2):
            with self.subTest(record_id=record_id):
                self.assertEqual(trace_sources(self.result, record_id), ())

    def test_a_chain_that_ends_at_a_record_without_a_producer_has_no_source(self) -> None:
        legacy_detection = AnalysisResult(
            schema_version=1,
            media_inputs=[image(M1)],
            targets=[target(T1)],
            detections=[detection(D1, T1, M1), detection(D2, T1, M1)],
            operations=[review_op((D1,), (D2, R1), O1)],
            reviews=[review(R1, D1, D2)],
        )
        self.assertEqual(trace_sources(legacy_detection, D2), ())
        self.assertEqual(trace_sources(legacy_detection, D1), ())

    def build_two_image_result(self, media_order: tuple[dict[str, Any], dict[str, Any]], review_inputs: tuple[UUID, UUID]) -> AnalysisResult:
        """O3 replaces D1 with D3 and confirms D2, so D3 traces to both images."""
        return AnalysisResult(
            schema_version=1,
            media_inputs=list(media_order),
            targets=[target(T1), target(T2)],
            detections=[detection(D1, T1, M1), detection(D2, T2, M2), detection(D3, T1, M1)],
            operations=[
                detect_op(M1, (T1, D1), O1),
                detect_op(M2, (T2, D2), O2),
                review_op(review_inputs, (D3, R1, R2), O3),
            ],
            reviews=[review(R1, D1, D3), review(R2, D2, None, "confirmed")],
        )

    def test_several_sources_are_returned_in_media_input_order(self) -> None:
        forward = self.build_two_image_result((image(M1), image(M2)), (D1, D2))
        self.assertEqual(trace_sources(forward, D3), (M1, M2))
        reversed_media = self.build_two_image_result((image(M2), image(M1)), (D1, D2))
        self.assertEqual(trace_sources(reversed_media, D3), (M2, M1))

    def test_the_order_does_not_depend_on_the_order_of_operation_inputs(self) -> None:
        for review_inputs in itertools.permutations((D1, D2)):
            with self.subTest(review_inputs=review_inputs):
                result = self.build_two_image_result((image(M1), image(M2)), review_inputs)
                self.assertEqual(trace_sources(result, D3), (M1, M2))

    def test_several_paths_to_one_source_give_one_entry(self) -> None:
        result = AnalysisResult(
            schema_version=1,
            media_inputs=[image(M1)],
            targets=[target(T1)],
            detections=[detection(D1, T1, M1), detection(D2, T1, M1), detection(D3, T1, M1), detection(D4, T1, M1)],
            operations=[
                detect_op(M1, (T1, D1, D4), O1),
                review_op((D1,), (D2, R1), O2),
                review_op((D2, D4), (D3, R2, R3), O3),
            ],
            reviews=[review(R1, D1, D2), review(R2, D2, D3), review(R3, D4, None, "confirmed")],
        )
        # D3 reaches M1 through D2 -> O2 -> D1 -> O1 and through D4 -> O1.
        self.assertEqual(trace_sources(result, D3), (M1,))

    def test_a_source_is_returned_once_when_several_operations_read_it(self) -> None:
        result = AnalysisResult(
            schema_version=1,
            media_inputs=[image(M1)],
            targets=[target(T1), target(T2)],
            detections=[detection(D1, T1, M1), detection(D2, T2, M1), detection(D3, T1, M1)],
            operations=[detect_op(M1, (T1, D1), O1), detect_op(M1, (T2, D2), O2), review_op((D1, D2), (D3, R1, R2), O3)],
            reviews=[review(R1, D1, D3), review(R2, D2, None, "confirmed")],
        )
        found = trace_sources(result, D3)
        self.assertEqual(found, (M1,))
        self.assertEqual(len(found), len(set(found)))

    def test_only_media_input_ids_are_returned(self) -> None:
        found = trace_sources(self.result, D2)
        self.assertTrue(set(found) <= {media.id for media in self.result.media_inputs})
        self.assertIsInstance(found, tuple)

    def test_a_long_chain_is_traced_without_recursion(self) -> None:
        length = 3000
        self.assertGreater(length, sys.getrecursionlimit())
        ids = [uid(10_000 + number) for number in range(length + 1)]
        result = AnalysisResult(
            schema_version=1,
            media_inputs=[image(M1)],
            targets=[target(T1)],
            detections=[detection(item, T1, M1) for item in ids],
            operations=[detect_op(M1, (T1, ids[0]), O1)]
            + [review_op((ids[number],), (ids[number + 1], uid(30_000 + number)), uid(20_000 + number)) for number in range(length)],
            reviews=[review(uid(30_000 + number), ids[number], ids[number + 1]) for number in range(length)],
        )
        self.assertEqual(trace_sources(result, ids[-1]), (M1,))
        self.assertEqual(trace_sources(result, ids[0]), (M1,))

    def test_it_terminates_even_if_provenance_were_cyclic(self) -> None:
        # Validation rejects cycles, so this result is built without it.
        cyclic = AnalysisResult.model_construct(
            schema_version=1,
            media_inputs=(),
            operations=(
                _plain_review((D1,), (D2,), O1),
                _plain_review((D2,), (D1,), O2),
            ),
        )
        self.assertEqual(trace_sources(cyclic, D1), ())

    def test_a_repeated_media_input_id_is_returned_once(self) -> None:
        # Validation forbids repeated ids, so this result is built without it.
        repeated = AnalysisResult.model_construct(
            schema_version=1,
            media_inputs=(
                AnalysisResult(schema_version=1, media_inputs=[image(M1)]).media_inputs[0],
                AnalysisResult(schema_version=1, media_inputs=[image(M1)]).media_inputs[0],
            ),
            operations=(),
        )
        self.assertEqual(trace_sources(repeated, M1), (M1,))

    def test_arguments_are_checked(self) -> None:
        with self.assertRaises(TypeError):
            trace_sources("result", T1)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            trace_sources(self.result, str(T1))  # type: ignore[arg-type]

    def test_repeated_calls_are_equal_and_do_not_change_the_result(self) -> None:
        before = self.result.model_dump_json()
        first = [trace_sources(self.result, item) for item in (T1, D1, D2, M1, T2, UNKNOWN)]
        second = [trace_sources(self.result, item) for item in (T1, D1, D2, M1, T2, UNKNOWN)]
        self.assertEqual(first, second)
        self.assertEqual(self.result.model_dump_json(), before)

    def test_measurement_and_detection_media_links_are_not_provenance(self) -> None:
        # D1 names M1 through its MediaRef, but a record with no producing
        # operation has no traceable source.
        legacy = AnalysisResult(
            schema_version=1, media_inputs=[image(M1)], targets=[target(T1)], detections=[detection(D1, T1, M1)]
        )
        self.assertEqual(trace_sources(legacy, D1), ())

    def test_the_upstream_links_have_a_single_extension_point(self) -> None:
        source = inspect.getsource(provenance_module.trace_sources)
        self.assertIn("_upstream_ids", source)
        self.assertNotIn("input_ids", source)


def _plain_review(inputs: tuple[UUID, ...], outputs: tuple[UUID, ...], op_id: UUID) -> Any:
    from shapein3d.contracts import Operation

    return Operation(**review_op(inputs, outputs, op_id))


class FindCyclesTests(unittest.TestCase):
    def test_empty_and_acyclic_graphs_have_no_cycles(self) -> None:
        self.assertEqual(_find_cycles({}, []), [])
        self.assertEqual(_find_cycles({"a": ["b"], "b": ["c"], "c": []}, ["a", "b", "c"]), [])
        diamond = {"a": ["b", "c"], "b": ["d"], "c": ["d"], "d": []}
        self.assertEqual(_find_cycles(diamond, ["a", "b", "c", "d"]), [])

    def test_a_self_dependency_is_a_cycle_of_one(self) -> None:
        self.assertEqual(_find_cycles({"a": ["a"]}, ["a"]), [("a",)])

    def test_a_two_node_cycle(self) -> None:
        self.assertEqual(_find_cycles({"a": ["b"], "b": ["a"]}, ["a", "b"]), [("a", "b")])

    def test_a_longer_cycle_is_returned_in_dependency_order(self) -> None:
        graph = {"a": ["b"], "b": ["c"], "c": ["d"], "d": ["a"]}
        self.assertEqual(_find_cycles(graph, ["a", "b", "c", "d"]), [("a", "b", "c", "d")])

    def test_only_the_cycle_is_returned_not_the_path_that_leads_to_it(self) -> None:
        graph = {"a": ["b"], "b": ["c"], "c": ["d"], "d": ["c"]}
        self.assertEqual(_find_cycles(graph, ["a", "b", "c", "d"]), [("c", "d")])

    def test_independent_cycles_are_reported_in_visiting_order(self) -> None:
        graph = {"a": ["b"], "b": ["a"], "x": ["y", ], "y": ["z"], "z": ["x"]}
        self.assertEqual(_find_cycles(graph, ["a", "b", "x", "y", "z"]), [("a", "b"), ("x", "y", "z")])
        self.assertEqual(_find_cycles(graph, ["x", "y", "z", "a", "b"]), [("x", "y", "z"), ("a", "b")])

    def test_each_closing_link_is_reported_once(self) -> None:
        graph = {"a": ["b"], "b": ["a", "c"], "c": ["b"]}
        self.assertEqual(_find_cycles(graph, ["a", "b", "c"]), [("a", "b"), ("b", "c")])

    def test_the_result_is_repeatable(self) -> None:
        graph = {"a": ["b", "c"], "b": ["a"], "c": ["a"]}
        runs = {tuple(_find_cycles(graph, ["a", "b", "c"])) for _ in range(5)}
        self.assertEqual(len(runs), 1)

    def test_a_node_reachable_but_not_listed_is_still_followed(self) -> None:
        self.assertEqual(_find_cycles({"a": ["b"], "b": ["a"]}, ["a"]), [("a", "b")])

    def test_nodes_may_be_any_hashable_value(self) -> None:
        graph = {("r", 1): [("o", 0)], ("o", 0): [("r", 1)]}
        self.assertEqual(_find_cycles(graph, [("r", 1), ("o", 0)]), [(("r", 1), ("o", 0))])
        uuids = {M1: [M2], M2: [M1]}
        self.assertEqual(_find_cycles(uuids, [M1, M2]), [(M1, M2)])

    def test_missing_dependency_entries_mean_no_dependencies(self) -> None:
        self.assertEqual(_find_cycles({"a": ["b"]}, ["a", "b"]), [])

    def test_a_very_deep_chain_does_not_overflow_the_stack(self) -> None:
        size = 200_000
        self.assertGreater(size, sys.getrecursionlimit() * 100)
        graph = {number: [number + 1] for number in range(size)}
        self.assertEqual(_find_cycles(graph, list(range(size + 1))), [])

    def test_a_very_large_ring_is_found_without_recursion(self) -> None:
        size = 200_000
        graph = {number: [(number + 1) % size] for number in range(size)}
        found = _find_cycles(graph, list(range(size)))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0], tuple(range(size)))

    def test_work_grows_linearly(self) -> None:
        # A complete bipartite layer has many edges; each is looked at once.
        width = 300
        graph: dict[Any, list[Any]] = {("top", i): [("bottom", j) for j in range(width)] for i in range(width)}
        self.assertEqual(_find_cycles(graph, list(graph)), [])

    def test_the_finder_does_not_call_itself(self) -> None:
        tree = ast.parse(Path(provenance_module.__file__).read_text(encoding="utf-8"))
        node = next(item for item in ast.walk(tree) if isinstance(item, ast.FunctionDef) and item.name == "_find_cycles")
        calls = {call.func.id for call in ast.walk(node) if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)}
        self.assertNotIn("_find_cycles", calls)


class PublicExportTests(unittest.TestCase):
    NEW = {"producing_operation", "record_origin", "trace_sources", "RecordOrigin"}

    def test_the_functions_and_the_enum_are_exported(self) -> None:
        for name in self.NEW:
            with self.subTest(name=name):
                self.assertIn(name, contracts.__all__)
                self.assertTrue(hasattr(contracts, name))
        self.assertIs(contracts.producing_operation, provenance_module.producing_operation)
        self.assertIs(contracts.record_origin, provenance_module.record_origin)
        self.assertIs(contracts.trace_sources, provenance_module.trace_sources)

    def test_earlier_exports_are_preserved(self) -> None:
        for name in (
            "AnalysisResult", "Operation", "OperationKind", "ImageRendition", "AnalysisTask",
            "ConfidencePolicy", "ConfidenceRule", "compute_task_sha256", "ContractModel", "Target", "Detection",
        ):  # fmt: skip
            with self.subTest(name=name):
                self.assertIn(name, contracts.__all__)
        self.assertEqual(contracts.__all__, sorted(contracts.__all__))
        self.assertEqual(len(contracts.__all__), len(set(contracts.__all__)))

    def test_private_helpers_are_not_exposed_and_the_root_is_unchanged(self) -> None:
        for name in ("_find_cycles", "_upstream_ids", "_require_arguments"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(contracts, name))
                self.assertNotIn(name, contracts.__all__)
        for name in self.NEW:
            self.assertFalse(hasattr(shapein3d, name))

    def test_signatures(self) -> None:
        for function in (producing_operation, record_origin, trace_sources):
            with self.subTest(function=function.__name__):
                parameters = list(inspect.signature(function).parameters)
                self.assertEqual(parameters, ["result", "record_id"])
                self.assertTrue(inspect.getdoc(function))

    def test_importing_the_module_first_works_and_loads_no_other_sdk_package(self) -> None:
        script = (
            "import sys\n"
            "import shapein3d.contracts.provenance\n"
            "import shapein3d.contracts\n"
            "banned = ('shapein3d.core', 'shapein3d.ingestion', 'shapein3d.intelligence',\n"
            "          'shapein3d.providers', 'shapein3d.checkpoints', 'shapein3d.workflows')\n"
            "heavy = {'PIL', 'numpy', 'cv2', 'fastapi', 'starlette', 'requests', 'httpx', 'aiohttp', 'urllib3'}\n"
            "loaded = sorted(m for m in sys.modules if m.startswith(banned) or m.split('.')[0] in heavy)\n"
            "assert not loaded, loaded\n"
        )
        result = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_analysis_can_be_imported_first(self) -> None:
        result = subprocess.run(
            [sys.executable, "-B", "-c", "import shapein3d.contracts.analysis\nimport shapein3d.contracts.provenance\n"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


def candidate(candidate_id: UUID, target_id: UUID, label: str, rank: int | None, evidence: tuple[UUID, ...]) -> dict[str, Any]:
    return {"id": str(candidate_id), "target_id": str(target_id), "label": label, "rank": rank, "evidence_ids": [str(item) for item in evidence]}


class CandidateProvenanceTests(unittest.TestCase):
    """Candidates are traced through their operation and through their evidence.

    M1 gives T1, D1 and the machine candidate C1. M2 gives T2, D2 and the
    machine candidate C2. Review O3 replaces D1 with D5 and confirms D2, so D5
    traces to M1 and M2. Review O4 rejects C1 and replaces it with the human
    candidate H, which cites D1 and D5. Its operation input C1 reaches only M1,
    so H reaches M2 only through its evidence D5. Review O7 rejects C2 and
    replaces it with the human candidate H4, which has no evidence. D9 is a
    legacy detection with no producer.
    """

    T1, T2 = uid(601), uid(602)
    D1, D2, D5, D9 = uid(611), uid(612), uid(615), uid(619)
    C1, C2, H, H4 = uid(621), uid(626), uid(622), uid(625)
    O1, O2, O3, O4, O7 = uid(631), uid(632), uid(633), uid(634), uid(637)
    R3A, R3B, R4, R7 = uid(641), uid(642), uid(643), uid(644)
    T1_LABEL = f"target {uid(601).int}"  # the labels that target() gives these targets
    T2_LABEL = f"target {uid(602).int}"

    def build(self, media_order: tuple[UUID, UUID] = (M1, M2), **changes: Any) -> AnalysisResult:
        data: dict[str, Any] = {
            "schema_version": 1,
            "media_inputs": [image(item) for item in media_order],
            "targets": [target(self.T1), target(self.T2)],
            "detections": [
                detection(self.D1, self.T1, M1),
                detection(self.D2, self.T2, M2),
                detection(self.D5, self.T1, M1),
                detection(self.D9, self.T1, M1),
            ],
            "candidates": [
                candidate(self.C1, self.T1, self.T1_LABEL, 1, (self.D1,)),
                candidate(self.C2, self.T2, self.T2_LABEL, 1, (self.D2,)),
                candidate(self.H, self.T1, "M6 bolt", None, (self.D1, self.D5)),
                candidate(self.H4, self.T2, "M12 bolt", None, ()),
            ],
            "operations": [
                detect_op(M1, (self.T1, self.D1, self.C1), self.O1),
                detect_op(M2, (self.T2, self.D2, self.C2), self.O2),
                review_op((self.D1, self.D2), (self.D5, self.R3A, self.R3B), self.O3),
                review_op((self.C1,), (self.H, self.R4), self.O4),
                review_op((self.C2,), (self.H4, self.R7), self.O7),
            ],
            "reviews": [
                review(self.R3A, self.D1, self.D5),
                review(self.R3B, self.D2, None, "confirmed"),
                review(self.R4, self.C1, self.H),
                review(self.R7, self.C2, self.H4),
            ],
        }
        data.update(changes)
        return AnalysisResult(**data)

    def unvalidated(self) -> AnalysisResult:
        """Candidates without producers, which validation would reject (rule A11).

        X cites D1, which O1 produced from M1. Y cites nothing. In a validated
        result every candidate has a producer, so these cases exist only to pin
        the behaviour of trace_sources itself.
        """
        from shapein3d.contracts import Operation

        x, y = uid(681), uid(682)
        media = AnalysisResult(schema_version=1, media_inputs=[image(M1)]).media_inputs
        return AnalysisResult.model_construct(
            schema_version=1,
            media_inputs=media,
            candidates=(
                Candidate(id=x, target_id=self.T1, label="x", evidence_ids=(self.D1,)),
                Candidate(id=y, target_id=self.T1, label="y"),
            ),
            operations=(Operation(**detect_op(M1, (self.T1, self.D1), self.O1)),),
        )

    def test_the_scenario_is_valid(self) -> None:
        result = self.build()
        self.assertEqual(len(result.candidates), 4)
        self.assertEqual(len(result.reviews), 4)

    def test_a_candidates_producer_is_discoverable(self) -> None:
        result = self.build()
        self.assertEqual(producing_operation(result, self.C1), result.operations[0])
        self.assertEqual(producing_operation(result, self.H), result.operations[3])
        self.assertEqual(producing_operation(result, self.H4), result.operations[4])

    def test_candidate_origin_follows_the_producing_operation(self) -> None:
        result = self.build()
        for machine in (self.C1, self.C2):
            with self.subTest(candidate=machine):
                self.assertIs(record_origin(result, machine), RecordOrigin.MACHINE)
        for human in (self.H, self.H4):
            with self.subTest(candidate=human):
                self.assertIs(record_origin(result, human), RecordOrigin.HUMAN)

    def test_a_candidate_traces_through_its_operation_and_its_evidence(self) -> None:
        result = self.build()
        # Its operation input C1 leads to M1, and its evidence D1 also leads to M1.
        # Its evidence D5 leads to M1 and M2 through a review and two detection operations.
        self.assertEqual(trace_sources(result, self.H), (M1, M2))

    def test_the_evidence_path_reaches_a_source_the_operation_path_does_not(self) -> None:
        result = self.build()
        self.assertEqual(trace_sources(result, self.C1), (M1,))  # H's only operation input
        self.assertIn(M2, trace_sources(result, self.H))

    def test_the_evidence_path_alone_reaches_its_source(self) -> None:
        self.assertEqual(trace_sources(self.unvalidated(), uid(681)), (M1,))

    def test_a_candidate_without_any_traceable_path_has_no_source(self) -> None:
        self.assertEqual(trace_sources(self.unvalidated(), uid(682)), ())

    def test_the_operation_input_path_alone_reaches_its_source(self) -> None:
        # H4 has no evidence, so its only route to M2 is the input C2 of its operation.
        result = self.build()
        self.assertEqual(result.candidates[3].evidence_ids, ())
        self.assertEqual(trace_sources(result, self.H4), (M2,))
        self.assertEqual(trace_sources(result, self.C2), (M2,))

    def test_an_evidence_detection_traces_to_its_source_media(self) -> None:
        result = self.build()
        self.assertEqual(trace_sources(result, self.D1), (M1,))
        self.assertEqual(trace_sources(result, self.D5), (M1, M2))
        self.assertEqual(trace_sources(result, self.D9), ())

    def test_several_paths_to_one_source_give_one_entry(self) -> None:
        result = self.build()
        found = trace_sources(result, self.C1)
        self.assertEqual(found, (M1,))
        self.assertEqual(len(found), len(set(found)))
        # H reaches M1 three ways (C1, D1 and D5) and returns it once.
        self.assertEqual(trace_sources(result, self.H).count(M1), 1)

    def test_several_evidence_detections_give_unique_sources_in_media_order(self) -> None:
        self.assertEqual(trace_sources(self.build((M1, M2)), self.H), (M1, M2))
        self.assertEqual(trace_sources(self.build((M2, M1)), self.H), (M2, M1))

    def test_the_result_is_deterministic(self) -> None:
        result = self.build()
        runs = {trace_sources(result, self.H) for _ in range(5)}
        self.assertEqual(runs, {(M1, M2)})

    def test_unknown_evidence_is_rejected_by_validation(self) -> None:
        bad = candidate(self.H, self.T1, "M6 bolt", None, (UNKNOWN,))
        with self.assertRaises(PydanticValidationError) as ctx:
            self.build(
                candidates=[candidate(self.C1, self.T1, self.T1_LABEL, 1, (self.D1,)), bad],
                operations=[
                    detect_op(M1, (self.T1, self.D1, self.C1), self.O1),
                    review_op((self.C1,), (self.H, self.R4), self.O4),
                ],
                reviews=[review(self.R4, self.C1, self.H)],
                detections=[detection(self.D1, self.T1, M1)],
                targets=[target(self.T1)],
            )
        issues = ctx.exception.errors()[0]["ctx"]["issues"]
        self.assertEqual([(item["rule"], item["collection"], item["field"]) for item in issues], [("A13", "candidates", "evidence_ids[0]")])

    def test_cyclic_evidence_is_rejected_by_validation(self) -> None:
        # H cites D5 as evidence, and D5 was produced by O3, which reads H.
        with self.assertRaises(PydanticValidationError) as ctx:
            self.build(
                candidates=[candidate(self.C1, self.T1, self.T1_LABEL, 1, (self.D1,)), candidate(self.H, self.T1, "M6 bolt", None, (self.D5,))],
                detections=[detection(self.D1, self.T1, M1), detection(self.D5, self.T1, M1)],
                targets=[target(self.T1)],
                operations=[
                    detect_op(M1, (self.T1, self.D1, self.C1), self.O1),
                    review_op((self.C1,), (self.H, self.R4), self.O4),
                    review_op((self.H, self.D1), (self.D5, self.R3A, self.R3B), self.O3),
                ],
                reviews=[review(self.R4, self.C1, self.H), review(self.R3A, self.H), review(self.R3B, self.D1, self.D5)],
            )
        issues = ctx.exception.errors()[0]["ctx"]["issues"]
        self.assertEqual([item["rule"] for item in issues], ["A12"])

    def test_traversal_terminates_on_a_malformed_cyclic_result(self) -> None:
        # Validation rejects this result, so it is built without it. The
        # candidate cites D, and a review of the candidate wrote D.
        x, d = uid(701), uid(702)
        cyclic = AnalysisResult.model_construct(
            schema_version=1,
            media_inputs=(),
            candidates=(Candidate(id=x, target_id=T1, label="x", evidence_ids=(d,)),),
            operations=(_plain_review((x,), (d,), O1),),
        )
        self.assertEqual(trace_sources(cyclic, x), ())
        self.assertEqual(trace_sources(cyclic, d), ())

    def test_a_long_evidence_chain_is_traced_without_recursion(self) -> None:
        # Detections d0 .. d{n-1} form a chain of replacements. The human
        # candidate H cites only the last one, so its evidence leads back
        # through every step of the chain.
        length = 2500
        self.assertGreater(length, sys.getrecursionlimit())
        detections = [uid(10_000 + number) for number in range(length)]
        reviews = [uid(20_000 + number) for number in range(length - 1)]
        human, human_review = uid(30_000), uid(30_001)
        result = AnalysisResult(
            schema_version=1,
            media_inputs=[image(M1)],
            targets=[target(T1)],
            detections=[detection(item, T1, M1) for item in detections],
            candidates=[
                candidate(self.C1, T1, f"target {T1.int}", 1, (detections[0],)),
                candidate(human, T1, "x", None, (detections[-1],)),
            ],
            operations=[detect_op(M1, (T1, detections[0], self.C1), O1)]
            + [review_op((detections[number],), (detections[number + 1], reviews[number]), uid(40_000 + number)) for number in range(length - 1)]
            + [review_op((self.C1,), (human, human_review), uid(50_000))],
            reviews=[review(reviews[number], detections[number], detections[number + 1]) for number in range(length - 1)]
            + [review(human_review, self.C1, human)],
        )
        self.assertEqual(trace_sources(result, human), (M1,))
        self.assertEqual(trace_sources(result, detections[-1]), (M1,))

    def test_queries_do_not_change_the_result(self) -> None:
        result = self.build()
        before = result.model_dump_json()
        candidates_before = result.candidates
        for record_id in (self.C1, self.C2, self.H, self.H4, self.D5, UNKNOWN):
            producing_operation(result, record_id)
            record_origin(result, record_id)
            trace_sources(result, record_id)
        self.assertEqual(result.model_dump_json(), before)
        self.assertIs(result.candidates, candidates_before)

    def test_origin_and_producer_queries_have_no_new_semantics(self) -> None:
        result = self.build()
        self.assertIsNone(producing_operation(result, UNKNOWN))
        self.assertIs(record_origin(result, UNKNOWN), RecordOrigin.UNATTRIBUTED)
        self.assertIsNone(producing_operation(result, M1))

if __name__ == "__main__":
    unittest.main()
