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
rule A12 checks the same links for cycles. Review requests and reviews need no
links of their own: a request depends on the inputs of the detection operation
that produced it, and a review on the inputs of its review operation, which are
exactly its subject and the request it cites.

Effective identity
------------------
``effective_identity`` answers "what is this target now?" from its candidates
and their reviews. It reads only candidates, reviews, review requests and
operations. It never reads or changes a measurement, and it never uses
``Target.label``, which stays the provisional label a detection operation gave.
"""

from collections.abc import Hashable, Mapping, Sequence
from typing import TYPE_CHECKING, Self, TypeVar
from uuid import UUID

from pydantic import Field, model_validator

from shapein3d.contracts._base import ContractModel, NonEmptyStr
from shapein3d.contracts.candidates import Candidate
from shapein3d.contracts.operations import Operation
from shapein3d.contracts.units import IdentityStatus, RecordOrigin, ReviewDecision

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


def _require_arguments(result: object, record_id: object, name: str = "record_id") -> None:
    from shapein3d.contracts.analysis import AnalysisResult

    if not isinstance(result, AnalysisResult):
        raise TypeError(f"result must be an AnalysisResult, got {type(result).__name__}")
    if not isinstance(record_id, UUID):
        raise TypeError(f"{name} must be a UUID, got {type(record_id).__name__}")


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


class EffectiveIdentity(ContractModel):
    """The current answer to "what is this target?", from ``effective_identity``.

    ``status`` says where the answer comes from. ``candidate_id`` and ``label``
    name the chosen candidate, and are both None exactly when the status is
    ``unresolved``. ``alternatives`` are the other eligible machine candidates
    of the target, in rank order, never including the chosen candidate or a
    rejected one. ``pending_request_ids`` are the target's review requests that
    are not yet resolved, in collection order.

    A ``human_provided`` identity is a person's statement about what the target
    is. It is not a verified measurement and says nothing about its size.
    """

    target_id: UUID = Field(description="Identifier of the Target the answer is about.")
    status: IdentityStatus = Field(
        description=(
            "Where the answer comes from: human_provided, machine_confirmed, "
            "machine_unconfirmed or unresolved."
        )
    )
    candidate_id: UUID | None = Field(
        default=None,
        description="Identifier of the chosen candidate. None when the identity is unresolved.",
    )
    label: NonEmptyStr | None = Field(
        default=None,
        description=(
            "Label of the chosen candidate. None when the identity is unresolved; "
            "Target.label is never used in its place."
        ),
    )
    alternatives: tuple[Candidate, ...] = Field(
        default=(),
        description=(
            "The other eligible machine candidates of the target, in rank order. "
            "Never includes the chosen candidate or a rejected candidate."
        ),
    )
    pending_request_ids: tuple[UUID, ...] = Field(
        default=(),
        description=(
            "Identifiers of the target's review requests that are not yet resolved, "
            "in collection order."
        ),
    )

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        unresolved = self.status is IdentityStatus.UNRESOLVED
        if unresolved and (self.candidate_id is not None or self.label is not None):
            raise ValueError("an unresolved identity has no candidate_id and no label")
        if not unresolved and (self.candidate_id is None or self.label is None):
            raise ValueError(
                f"a {self.status.value} identity needs a candidate_id and a label"
            )
        alternative_ids = [candidate.id for candidate in self.alternatives]
        if len(set(alternative_ids)) != len(alternative_ids):
            raise ValueError("alternatives must not contain the same candidate twice")
        if self.candidate_id is not None and self.candidate_id in alternative_ids:
            raise ValueError("the chosen candidate must not also be an alternative")
        if any(candidate.target_id != self.target_id for candidate in self.alternatives):
            raise ValueError("every alternative must be a candidate of target_id")
        if len(set(self.pending_request_ids)) != len(self.pending_request_ids):
            raise ValueError("pending_request_ids must not contain duplicates")
        return self


def effective_identity(result: "AnalysisResult", target_id: UUID) -> EffectiveIdentity:
    """Return the current identity of a target, from its candidates and reviews.

    The latest review of a candidate is its last review in ``result.reviews``;
    ``reviewed_at`` is never used. A candidate whose latest review is
    ``rejected`` is not eligible, and it stays in the result. The first rule
    that matches decides the status:

    1. ``human_provided``: a candidate that a review operation produced is
       eligible, so a person supplied it and has not rejected it.
    2. ``machine_confirmed``: a candidate that a detection operation produced
       has ``confirmed`` as its latest review.
    3. ``machine_unconfirmed``: a machine candidate is eligible. The one with
       the lowest rank is chosen, and among equal ranks from different
       operations the first in collection order.
    4. ``unresolved``: no candidate is eligible. ``candidate_id`` and ``label``
       are None; ``Target.label`` is not used as an answer.

    A validated result has at most one candidate that meets rule 1 or rule 2
    (AnalysisResult rule A14). If it was built without validation and has
    several, the first in collection order is chosen.

    ``alternatives`` are the eligible machine candidates other than the chosen
    one, in rank order. ``pending_request_ids`` are the target's review
    requests for which some subject has no review that cites the request.

    A target that is not in the result, or that has no candidates, is
    ``unresolved``. The function reads the result and never changes it.

    Raises:
        TypeError: If ``result`` is not an AnalysisResult or ``target_id`` is
            not a UUID. A string identifier is not converted.
    """
    _require_arguments(result, target_id, "target_id")
    latest: dict[UUID, ReviewDecision] = {}
    for review in result.reviews:
        latest[review.subject_id] = review.decision

    human: list[Candidate] = []
    confirmed: list[Candidate] = []
    eligible_machine: list[Candidate] = []
    for candidate in result.candidates:
        if candidate.target_id != target_id:
            continue
        decision = latest.get(candidate.id)
        if decision is ReviewDecision.REJECTED:
            continue
        origin = record_origin(result, candidate.id)
        if origin is RecordOrigin.HUMAN:
            human.append(candidate)
        elif origin is RecordOrigin.MACHINE:
            eligible_machine.append(candidate)
            if decision is ReviewDecision.CONFIRMED:
                confirmed.append(candidate)

    # sorted() is stable, so equal ranks keep collection order. A machine
    # candidate always has a rank in a validated result (A13).
    ranked = sorted(
        eligible_machine,
        key=lambda item: item.rank if item.rank is not None else float("inf"),
    )
    if human:
        status, chosen = IdentityStatus.HUMAN_PROVIDED, human[0]
    elif confirmed:
        status, chosen = IdentityStatus.MACHINE_CONFIRMED, confirmed[0]
    elif ranked:
        status, chosen = IdentityStatus.MACHINE_UNCONFIRMED, ranked[0]
    else:
        status, chosen = IdentityStatus.UNRESOLVED, None

    answered: set[tuple[UUID, UUID]] = {
        (review.request_id, review.subject_id)
        for review in result.reviews
        if review.request_id is not None
    }
    pending = tuple(
        request.id
        for request in result.review_requests
        if request.target_id == target_id
        and any((request.id, subject_id) not in answered for subject_id in request.subject_ids)
    )
    return EffectiveIdentity(
        target_id=target_id,
        status=status,
        candidate_id=chosen.id if chosen is not None else None,
        label=chosen.label if chosen is not None else None,
        alternatives=tuple(item for item in ranked if chosen is None or item.id != chosen.id),
        pending_request_ids=tuple(dict.fromkeys(pending)),
    )
