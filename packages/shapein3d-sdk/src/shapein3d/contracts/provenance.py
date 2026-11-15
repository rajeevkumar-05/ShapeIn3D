"""Provenance queries: which operation produced a record, and where it came from.

An AnalysisResult can hold Operations. Each operation names the records it
read (``input_ids``) and the records it produced (``output_ids``). The
functions here answer questions about a result from those links. They are
pure: they read the result and never change it, and they do no input or
output.

The functions rely on the integrity rules of AnalysisResult: at most one
operation produces a record (A11), and provenance has no cycles (A12). They
do not check that ``record_id`` names a record in the result. An identifier
that no operation produced simply has no producing operation, so asking
about an unknown identifier is not an error.

Scope
-----
Provenance means the links recorded by operations. Other links in a result
are not followed: a measurement's ``MediaRef``, an observation's media, or a
detection's ``media`` are not operation provenance, so ``trace_sources`` does
not use them. Records that have no producing operation, such as records that
were created before operations existed, have no traceable source.

Extending
---------
``_upstream_ids`` is the one place that says which identifiers a record
depends on. Today that is the inputs of its producing operation and, for a
candidate, its evidence detections. Later record types add their own links
there, and ``trace_sources`` follows them without further change. AnalysisResult
rule A12 checks the same links for cycles.
"""

from collections.abc import Hashable, Mapping, Sequence
from typing import TYPE_CHECKING, TypeVar
from uuid import UUID

from shapein3d.contracts.operations import Operation
from shapein3d.contracts.units import RecordOrigin

if TYPE_CHECKING:
    from shapein3d.contracts.analysis import AnalysisResult

_Node = TypeVar("_Node", bound=Hashable)

_UNVISITED = 0
_ON_PATH = 1
_DONE = 2


def _find_cycles(
    dependencies: Mapping[_Node, Sequence[_Node]], order: Sequence[_Node]
) -> list[tuple[_Node, ...]]:
    """Find the cycles of a directed graph, without recursion.

    ``dependencies`` maps each node to the nodes it depends on. ``order``
    lists every node of the graph once and fixes the order in which nodes are
    visited, so the result is deterministic. A node missing from ``order`` is
    still visited when another node reaches it, but a cycle that no listed
    node can reach is not found.

    The search is a depth-first traversal with an explicit stack, so deep
    graphs cannot overflow the call stack, and it visits every node and edge
    once. Every edge that leads back to a node on the current path closes one
    cycle, and that cycle is returned as the nodes from the first node on the
    path to the last, in dependency order. A self-dependency is a cycle of one
    node. Each cycle is returned once. A graph with several overlapping cycles
    can have more cycles than there are back edges, and only one cycle per
    back edge is reported.
    """
    state: dict[_Node, int] = {}
    cycles: list[tuple[_Node, ...]] = []
    for start in order:
        if state.get(start, _UNVISITED) != _UNVISITED:
            continue
        state[start] = _ON_PATH
        path: list[_Node] = [start]
        position: dict[_Node, int] = {start: 0}
        stack = [iter(dependencies.get(start, ()))]
        while stack:
            for successor in stack[-1]:
                status = state.get(successor, _UNVISITED)
                if status == _UNVISITED:
                    state[successor] = _ON_PATH
                    position[successor] = len(path)
                    path.append(successor)
                    stack.append(iter(dependencies.get(successor, ())))
                    break
                if status == _ON_PATH:
                    cycles.append(tuple(path[position[successor] :]))
            else:
                stack.pop()
                finished = path.pop()
                del position[finished]
                state[finished] = _DONE
    return cycles


def _require_arguments(result: object, record_id: object) -> None:
    from shapein3d.contracts.analysis import AnalysisResult

    if not isinstance(result, AnalysisResult):
        raise TypeError(f"result must be an AnalysisResult, got {type(result).__name__}")
    if not isinstance(record_id, UUID):
        raise TypeError(f"record_id must be a UUID, got {type(record_id).__name__}")


def producing_operation(result: "AnalysisResult", record_id: UUID) -> Operation | None:
    """Return the operation that produced a record, or None.

    The operation is the one whose ``output_ids`` contain ``record_id``. A
    validated AnalysisResult has at most one. If a result was built without
    validation and several operations list the record, the first one in
    ``result.operations`` is returned, as ``trace_sources`` also does. None
    means no operation produced the record, which includes identifiers that are
    not in the result and records that were created without an operation.

    Raises:
        TypeError: If ``result`` is not an AnalysisResult or ``record_id`` is
            not a UUID. A string identifier is not converted.
    """
    _require_arguments(result, record_id)
    for operation in result.operations:
        if record_id in operation.output_ids:
            return operation
    return None


def record_origin(result: "AnalysisResult", record_id: UUID) -> RecordOrigin:
    """Return who produced a record, as recorded by its producing operation.

    - ``RecordOrigin.MACHINE``: a detection operation produced it.
    - ``RecordOrigin.HUMAN``: a review operation produced it.
    - ``RecordOrigin.UNATTRIBUTED``: no operation produced it. This is not a
      claim about who made the record, and it is never read as human origin.

    Raises:
        TypeError: As for ``producing_operation``.
    """
    operation = producing_operation(result, record_id)
    if operation is None:
        return RecordOrigin.UNATTRIBUTED
    return RecordOrigin.MACHINE if operation.is_machine_generated else RecordOrigin.HUMAN


def _upstream_ids(
    producers: Mapping[UUID, Operation],
    evidence: Mapping[UUID, tuple[UUID, ...]],
    record_id: UUID,
) -> tuple[UUID, ...]:
    """Return the identifiers a record directly depends on.

    Today these are the inputs of the operation that produced it and, for a
    candidate, the detections named by its ``evidence_ids``. This is the single
    place to add other kinds of links.
    """
    operation = producers.get(record_id)
    inputs = operation.input_ids if operation is not None else ()
    return inputs + evidence.get(record_id, ())


def trace_sources(result: "AnalysisResult", record_id: UUID) -> tuple[UUID, ...]:
    """Return the media inputs a record was derived from.

    The record is followed back through the operations that produced it,
    through each operation's inputs, until media inputs are reached. A
    candidate is also followed through its evidence detections. A media input
    traces to itself. Only identifiers of ``result.media_inputs`` are
    returned. The result:

    - has no duplicates, however many paths lead to the same media input;
    - is in the order of ``result.media_inputs``, so it does not depend on the
      order in which paths are followed;
    - is empty when no media input can be reached, for example for a record
      with no producing operation, a record that is not in the result, or an
      operation identifier.

    The traversal uses an explicit stack and visits each identifier once, so
    it is safe on large graphs, and it terminates even on a result whose
    provenance has a cycle.

    Raises:
        TypeError: As for ``producing_operation``.
    """
    _require_arguments(result, record_id)
    producers: dict[UUID, Operation] = {}
    for operation in result.operations:
        for output_id in operation.output_ids:
            producers.setdefault(output_id, operation)
    evidence: dict[UUID, tuple[UUID, ...]] = {}
    for candidate in result.candidates:
        evidence.setdefault(candidate.id, candidate.evidence_ids)
    media_ids = {media.id for media in result.media_inputs}
    reached: set[UUID] = set()
    visited: set[UUID] = set()
    pending = [record_id]
    while pending:
        current = pending.pop()
        if current in visited:
            continue
        visited.add(current)
        if current in media_ids:
            reached.add(current)
            continue
        pending.extend(_upstream_ids(producers, evidence, current))
    # dict.fromkeys keeps the order of media_inputs and drops repeated ids.
    return tuple(dict.fromkeys(media.id for media in result.media_inputs if media.id in reached))
