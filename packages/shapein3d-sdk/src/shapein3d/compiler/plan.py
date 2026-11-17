"""The execution plan: what a compiled geometry document asks an executor to do, in order.

An ``ExecutionPlan`` is an immutable list of ``PlanStep`` values in a deterministic topological
order, the outputs that select steps, the warnings of the compilation and a digest. It contains
only data: IR nodes, step indices and enum values. It holds no Python function, no source code and
no engine object, and producing it executes no geometry. Executing a plan belongs to a later
geometry backend.

Steps
-----
Step ``i`` is the node ``nodes[i]`` of the document with its annotation removed. ``inputs`` are the
indices of the steps whose results it consumes, in the node's order; every input index is smaller
than ``i``, so running the steps in order always has every input ready. ``representation`` is the
kind of geometry the step produces, as the type checker resolved it.

Only nodes that some output depends on become steps. Their order is Kahn's algorithm with the
smallest node id first among the nodes that are ready, so it depends only on the graph and the ids,
not on the order in which the document lists its nodes, and unused nodes do not change it.

Digest
------
``digest`` is the SHA-256 of ``canonical_plan_json(plan)``: JSON with sorted keys, the separators
``,`` and ``:``, non-ASCII characters as themselves and NaN disallowed, of exactly these members::

    digest_version          1
    compiler_version        COMPILER_VERSION
    ir_version              the document's IR version
    coordinate_convention   "shapein3d_rh_z_up_v1"
    unit                    the document's unit
    steps                   for each step: index, node (all fields except the annotation),
                            inputs (step indices) and representation
    outputs                 for each output, sorted by name: name, step and representation

It does not include annotations, the document's name, the warnings, the unused nodes, or the order
in which the document lists nodes or outputs. Two documents with the same nodes (same ids and
parameters) and the same outputs therefore have the same digest. Renaming a node, changing any
parameter, the unit, the order of a node's inputs or the compiler version changes it. Equivalent
graphs with different ids have different digests: the compiler does not detect semantic
equivalence. ``ExecutionPlan`` recomputes the digest when it is built, so a plan whose digest does
not match its content cannot exist.
"""

import hashlib
import json
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator

from shapein3d.contracts import ContentDigest, ContractModel, GeometryRepresentation, LengthUnit
from shapein3d.compiler.diagnostics import CompilerDiagnostic, DiagnosticSeverity
from shapein3d.compiler.ir import GeometryNode, NodeId, node_inputs, reject_bool_version

COMPILER_VERSION: Literal["1"] = "1"
"""Version of the compiler's behaviour: it changes whenever the same document could compile to a different plan."""

PLAN_DIGEST_VERSION = 1
"""Version of the digest's canonical form."""


class PlanStep(ContractModel):
    """One operation of the plan."""

    index: int = Field(strict=True, ge=0, description="Position in the plan. Equal to the step's index in ExecutionPlan.steps.")
    node: GeometryNode = Field(description="The IR node, without its annotation. Its id is the step's node identity.")
    inputs: tuple[int, ...] = Field(default=(), description="Indices of the steps whose results this step consumes, in the node's order.")
    representation: GeometryRepresentation = Field(description="The kind of geometry the step produces, as type-checked.")
    depth: int = Field(strict=True, ge=1, description="Number of steps on the longest dependency chain ending here, this step included.")

    @property
    def node_id(self) -> str:
        """The id of the node this step executes."""
        return self.node.id

    @property
    def op(self) -> str:
        """The node's operation, for example 'box' or 'boolean'."""
        return self.node.op


class PlanOutput(ContractModel):
    """A named result: which step produces it."""

    name: NodeId = Field(description="The output's name.")
    node_id: NodeId = Field(description="The node the output selects.")
    step: int = Field(strict=True, ge=0, description="The index of the step that produces it.")
    representation: GeometryRepresentation = Field(description="The kind of geometry it is.")


class ExecutionPlan(ContractModel):
    """A validated, ordered, digest-identified plan. See the module documentation."""

    compiler_version: Literal["1"] = Field(description="The compiler version that produced the plan. Other values are rejected.")
    ir_version: Literal[1] = Field(description="The IR version of the source document.")
    coordinate_convention: Literal["shapein3d_rh_z_up_v1"] = Field(description="The coordinate convention of every step.")
    unit: LengthUnit = Field(description="The unit of every length in the plan.")
    steps: tuple[PlanStep, ...] = Field(min_length=1, description="The steps, in execution order.")
    outputs: tuple[PlanOutput, ...] = Field(min_length=1, description="The outputs, sorted by name.")
    unused_nodes: tuple[NodeId, ...] = Field(default=(), description="Ids of document nodes that no output uses, sorted. Not compiled.")
    diagnostics: tuple[CompilerDiagnostic, ...] = Field(default=(), description="The warnings of the compilation. A plan never has errors.")
    digest: ContentDigest = Field(description="SHA-256 of canonical_plan_json(plan). Checked when the plan is built.")

    @field_validator("ir_version", mode="before")
    @classmethod
    def _version_is_an_integer(cls, value: object) -> object:
        return reject_bool_version(value)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        ids: dict[str, int] = {}
        for position, step in enumerate(self.steps):
            if step.index != position:
                raise ValueError("step indices must equal their positions")
            if step.node.id in ids:
                raise ValueError("a node can be one step only")
            ids[step.node.id] = position
            if any(i >= position for i in step.inputs):
                raise ValueError("a step can only consume earlier steps")
            if tuple(self.steps[i].node.id for i in step.inputs) != node_inputs(step.node):
                raise ValueError("a step's inputs must be the steps of its node's inputs, in order")
            if step.node.annotation is not None:
                raise ValueError("plan steps carry no annotations")
        names = [o.name for o in self.outputs]
        if names != sorted(set(names)):
            raise ValueError("outputs must have distinct names, sorted")
        for output in self.outputs:
            if ids.get(output.node_id) != output.step or self.steps[output.step].representation != output.representation:
                raise ValueError("an output must name the step of its node and that step's representation")
        if any(d.severity is DiagnosticSeverity.ERROR for d in self.diagnostics):
            raise ValueError("a plan cannot hold errors")
        if list(self.unused_nodes) != sorted(set(self.unused_nodes)) or set(self.unused_nodes) & set(ids):
            raise ValueError("unused_nodes must be sorted ids that are not steps")
        expected = hashlib.sha256(canonical_plan_json(self)).hexdigest()
        if self.digest != ContentDigest(algorithm="sha256", value=expected):
            raise ValueError("the digest does not match the plan's content")
        return self

    def step_for(self, node_id: str) -> PlanStep | None:
        """The step that executes ``node_id``, or None if the node is not in the plan."""
        return next((s for s in self.steps if s.node.id == node_id), None)

    def output(self, name: str) -> PlanOutput | None:
        """The output called ``name``, or None."""
        return next((o for o in self.outputs if o.name == name), None)

    def dependencies(self, node_id: str) -> tuple[str, ...]:
        """Ids of every step the node depends on, directly or indirectly, in plan order."""
        step = self.step_for(node_id)
        if step is None:
            raise KeyError(node_id)
        needed: set[int] = set()
        pending = list(step.inputs)
        while pending:
            index = pending.pop()
            if index not in needed:
                needed.add(index)
                pending.extend(self.steps[index].inputs)
        return tuple(self.steps[i].node.id for i in sorted(needed))


def _canonical_members(
    compiler_version: str, ir_version: int, convention: str, unit: str, steps: tuple[PlanStep, ...], outputs: tuple[PlanOutput, ...]
) -> dict[str, object]:
    return {
        "digest_version": PLAN_DIGEST_VERSION,
        "compiler_version": compiler_version,
        "ir_version": ir_version,
        "coordinate_convention": convention,
        "unit": unit,
        "steps": [
            {
                "index": s.index,
                "node": s.node.model_dump(mode="json", exclude={"annotation"}),
                "inputs": list(s.inputs),
                "representation": s.representation.value,
            }
            for s in steps
        ],
        "outputs": [{"name": o.name, "step": o.step, "representation": o.representation.value} for o in sorted(outputs, key=lambda o: o.name)],
    }


def _dumps(members: dict[str, object]) -> bytes:
    return json.dumps(members, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def canonical_plan_json(plan: ExecutionPlan) -> bytes:
    """The canonical bytes the plan's digest is computed from. See the module documentation."""
    return _dumps(
        _canonical_members(plan.compiler_version, plan.ir_version, plan.coordinate_convention, plan.unit.value, plan.steps, plan.outputs)
    )


def plan_digest(
    *, ir_version: int, unit: LengthUnit, steps: tuple[PlanStep, ...], outputs: tuple[PlanOutput, ...]
) -> ContentDigest:
    """The digest a plan with this content has. Used by the compiler to build a plan."""
    members = _canonical_members(COMPILER_VERSION, ir_version, "shapein3d_rh_z_up_v1", unit.value, steps, outputs)
    return ContentDigest(algorithm="sha256", value=hashlib.sha256(_dumps(members)).hexdigest())
