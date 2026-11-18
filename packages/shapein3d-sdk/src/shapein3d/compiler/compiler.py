"""``compile_geometry``: turn a geometry document into a validated, deterministic execution plan.

The pipeline
------------
1. **Read** the source: a ``GeometryDocument``, a mapping, or JSON text or bytes. JSON larger than
   ``max_serialized_bytes`` is rejected before it is parsed. The IR version is checked first, so a
   document written for another version is rejected as ``unsupported_version`` and is never
   reinterpreted. The document is then validated against the IR; every validation problem becomes
   a diagnostic with its location (``invalid_parameter``, ``unsupported_operation``,
   ``unsupported_coordinate_convention`` or ``invalid_ir``).
2. **Bound** the size: nodes, edges, outputs and inputs per Boolean node against ``CompilerLimits``,
   before any graph work.
3. **Check the structure**: duplicate node ids and output names, inputs that name no node
   (``missing_dependency``), outputs that select no node (``invalid_output_reference``), and
   parameters beyond the configured magnitudes.
4. **Order** the nodes with Kahn's algorithm, smallest id first among the ready nodes, and report
   each cycle once (``circular_dependency``), its members in data-flow order starting from the
   smallest id: each member is an input of the next, and the last of the first. Self-references
   are cycles of one node.
5. **Type-check** in that order: each node's result is ``solid`` (primitives), the declared
   representation (references) or its input's (transforms and placements); a Boolean needs inputs of one
   representation; an output's expected representation must match; a reference must use the
   document's unit. The dependency depth is checked against ``max_depth``.
6. **Select** the nodes the outputs depend on, build the steps and outputs, and compute the digest.

Every graph algorithm is iterative, so a deep chain cannot overflow the call stack, and every step
is counted against ``max_work``. All problems that can be found are reported together; a stage
that cannot run meaningfully after an earlier error (ordering a graph with duplicate ids, for
example) is skipped rather than guessed at.

The compiler executes nothing. It imports no geometry engine, evaluates no expression and reads
no file or network resource. The input is never changed.
"""

import heapq
import json
from collections.abc import Mapping
from typing import Any

from pydantic import Field
from pydantic import ValidationError as PydanticValidationError

from shapein3d.contracts import ContractModel, GeometryRepresentation
from shapein3d.compiler.diagnostics import (
    CompilerDiagnostic,
    DiagnosticCode,
    DiagnosticSeverity,
    GeometryCompilationError,
    diagnostic,
)
from shapein3d.compiler.ir import (
    OPERATIONS,
    SUPPORTED_IR_VERSIONS,
    BooleanNode,
    BoxNode,
    ConeNode,
    CylinderNode,
    GeometryDocument,
    GeometryRefNode,
    PlaceNode,
    RotateNode,
    ScaleNode,
    SphereNode,
    TranslateNode,
    TubeNode,
    node_inputs,
)
from shapein3d.compiler.limits import CompilerLimits
from shapein3d.compiler.plan import COMPILER_VERSION, ExecutionPlan, PlanOutput, PlanStep, plan_digest

_D = DiagnosticCode
_REP = GeometryRepresentation


class CompilationResult(ContractModel):
    """The outcome of ``compile_geometry``: a plan, or the errors that prevented one."""

    plan: ExecutionPlan | None = Field(default=None, description="The plan, when compilation succeeded.")
    diagnostics: tuple[CompilerDiagnostic, ...] = Field(default=(), description="Every error and warning, in the order found.")

    @property
    def succeeded(self) -> bool:
        """Whether a plan was produced (there is no error)."""
        return self.plan is not None

    @property
    def errors(self) -> tuple[CompilerDiagnostic, ...]:
        """The diagnostics of severity error."""
        return tuple(d for d in self.diagnostics if d.severity is DiagnosticSeverity.ERROR)

    @property
    def warnings(self) -> tuple[CompilerDiagnostic, ...]:
        """The diagnostics of severity warning."""
        return tuple(d for d in self.diagnostics if d.severity is DiagnosticSeverity.WARNING)

    def plan_or_raise(self) -> ExecutionPlan:
        """The plan.

        Raises:
            GeometryCompilationError: With every diagnostic, if compilation failed.
        """
        if self.plan is None:
            raise GeometryCompilationError(self.diagnostics)
        return self.plan


class _Stop(Exception):
    """Compilation cannot continue; the diagnostics so far explain why."""


class _Session:
    def __init__(self, limits: CompilerLimits) -> None:
        self.limits = limits
        self.found: list[CompilerDiagnostic] = []
        self.work = 0
        self.depth: dict[str, int] = {}

    def add(self, code: DiagnosticCode, **context: object) -> None:
        self.found.append(diagnostic(code, **context))

    def limit(self, name: str, detail: str, **context: object) -> None:
        self.add(_D.RESOURCE_LIMIT_EXCEEDED, limit=name, detail=detail, **context)
        raise _Stop

    def spend(self, amount: int = 1) -> None:
        self.work += amount
        if self.work > self.limits.max_work:
            self.limit("max_work", f"more than {self.limits.max_work} graph steps")

    @property
    def has_errors(self) -> bool:
        return any(d.severity is DiagnosticSeverity.ERROR for d in self.found)

    def result(self, plan: ExecutionPlan | None = None) -> CompilationResult:
        found = self.found
        cap = self.limits.max_diagnostics
        if len(found) > cap:
            hidden = len(found) - cap
            errors_hidden = sum(1 for d in found[cap:] if d.severity is DiagnosticSeverity.ERROR)
            # Keep every error that fits first, so a truncated report never hides that it failed.
            ordered = [d for d in found if d.severity is DiagnosticSeverity.ERROR] + [d for d in found if d.severity is DiagnosticSeverity.WARNING]
            found = ordered[:cap] + [diagnostic(_D.TOO_MANY_DIAGNOSTICS, detail=f"{hidden} more ({errors_hidden} errors) not shown")]
        return CompilationResult(plan=plan, diagnostics=tuple(found))


# -- reading ---------------------------------------------------------------------------------


def _read(source: object, session: _Session) -> GeometryDocument:
    if isinstance(source, GeometryDocument):
        return GeometryDocument.model_validate(source)  # revalidates a document built without validation
    if isinstance(source, (str, bytes, bytearray)):
        raw = source.encode("utf-8") if isinstance(source, str) else bytes(source)
        if len(raw) > session.limits.max_serialized_bytes:
            session.limit("max_serialized_bytes", f"{len(raw)} bytes, more than {session.limits.max_serialized_bytes}")
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            session.add(_D.INVALID_JSON, detail=type(exc).__name__)
            raise _Stop from None
        if not isinstance(data, dict):
            session.add(_D.INVALID_JSON, detail="the top level is not an object")
            raise _Stop
        return _validate(data, session)
    if isinstance(source, Mapping):
        return _validate(source, session)
    raise AssertionError("unreachable: the source type is checked by compile_geometry")


def _validate(data: Mapping[str, Any], session: _Session) -> GeometryDocument:
    version = data.get("ir_version")
    if type(version) is not int or version not in SUPPORTED_IR_VERSIONS:  # rejects True and 1.0, which equal 1
        session.add(_D.UNSUPPORTED_VERSION, location=("ir_version",), detail=f"supported: {sorted(SUPPORTED_IR_VERSIONS)}")
        raise _Stop
    nodes = data.get("nodes")
    if isinstance(nodes, (list, tuple)) and len(nodes) > session.limits.max_nodes:
        session.limit("max_nodes", f"{len(nodes)} nodes, more than {session.limits.max_nodes}")
    try:
        return GeometryDocument.model_validate(data)
    except PydanticValidationError as exc:
        for error in exc.errors(include_url=False, include_input=False):
            _translate(error, data, session)
        raise _Stop from None


def _translate(error: Any, data: Mapping[str, Any], session: _Session) -> None:
    """One Pydantic error as a diagnostic with a location, the node id and a short detail."""
    loc = tuple(error["loc"])
    kind = error["type"]
    detail = str(error["msg"])
    node_id = None
    if len(loc) >= 2 and loc[0] == "nodes" and isinstance(loc[1], int):
        raw_nodes = data.get("nodes")
        if isinstance(raw_nodes, (list, tuple)) and loc[1] < len(raw_nodes) and isinstance(raw_nodes[loc[1]], Mapping):
            candidate = raw_nodes[loc[1]].get("id")
            node_id = candidate if isinstance(candidate, str) and len(candidate) <= 64 else None
        if len(loc) >= 3 and loc[2] in OPERATIONS:
            loc = loc[:2] + loc[3:]  # drop the union tag Pydantic adds
        if kind == "union_tag_invalid":
            session.add(_D.UNSUPPORTED_OPERATION, node_id=node_id, location=loc + ("op",), detail=detail)
            return
        if kind == "union_tag_not_found":
            session.add(_D.INVALID_IR, node_id=node_id, location=loc + ("op",), detail=detail)
            return
        session.add(_D.INVALID_PARAMETER, node_id=node_id, location=loc, detail=detail)
        return
    if loc[:1] == ("coordinate_convention",):
        session.add(_D.UNSUPPORTED_COORDINATE_CONVENTION, location=loc, detail=detail)
        return
    session.add(_D.INVALID_IR, location=loc, detail=detail)


# -- structure ---------------------------------------------------------------------------------


def _bounds(document: GeometryDocument, session: _Session) -> None:
    limits = session.limits
    if len(document.nodes) > limits.max_nodes:
        session.limit("max_nodes", f"{len(document.nodes)} nodes, more than {limits.max_nodes}")
    if len(document.outputs) > limits.max_outputs:
        session.limit("max_outputs", f"{len(document.outputs)} outputs, more than {limits.max_outputs}")
    edges = 0
    for position, node in enumerate(document.nodes):
        count = len(node_inputs(node))
        if isinstance(node, BooleanNode) and count > limits.max_boolean_inputs:
            session.limit("max_boolean_inputs", f"{count} inputs, more than {limits.max_boolean_inputs}", node_id=node.id, location=("nodes", position, "inputs"))
        edges += count
    if edges > limits.max_edges:
        session.limit("max_edges", f"{edges} input references, more than {limits.max_edges}")


def _parameters(document: GeometryDocument, position: int, node: object, session: _Session) -> None:
    limits = session.limits
    where = ("nodes", position)

    def too_large(field: str, value: float, limit: str = "max_length", bound: float | None = None) -> None:
        bound = limits.max_length if bound is None else bound
        if abs(value) > bound:
            session.add(_D.INVALID_PARAMETER, node_id=node.id, location=where + (field,), limit=limit, detail=f"magnitude above {bound:g}")  # type: ignore[attr-defined]

    if isinstance(node, BoxNode):
        for field in ("size_x", "size_y", "size_z"):
            too_large(field, getattr(node, field))
    elif isinstance(node, SphereNode):
        too_large("radius", node.radius)
    elif isinstance(node, (CylinderNode, ConeNode)):
        too_large("radius", node.radius)
        too_large("height", node.height)
    elif isinstance(node, TubeNode):
        too_large("outer_radius", node.outer_radius)
        too_large("height", node.height)
    elif isinstance(node, TranslateNode):
        for axis in ("x", "y", "z"):
            too_large(f"offset.{axis}", getattr(node.offset, axis))
    elif isinstance(node, PlaceNode):
        for k, rule in enumerate(node.axes):
            if abs(rule.distance) > limits.max_length:
                session.add(_D.INVALID_PARAMETER, node_id=node.id, location=where + ("axes", k, "distance"), limit="max_length", detail=f"magnitude above {limits.max_length:g}")
    elif isinstance(node, ScaleNode):
        for field in ("factor_x", "factor_y", "factor_z"):
            value = abs(getattr(node, field))
            if value > limits.max_scale_factor:
                session.add(_D.INVALID_PARAMETER, node_id=node.id, location=where + (field,), limit="max_scale_factor", detail=f"magnitude above {limits.max_scale_factor:g}")
            elif value < limits.min_scale_factor:
                session.add(_D.INVALID_PARAMETER, node_id=node.id, location=where + (field,), limit="min_scale_factor", detail=f"magnitude below {limits.min_scale_factor:g}")
        if node.mirrors:
            session.add(_D.MIRRORING_TRANSFORM, node_id=node.id, location=where)
    elif isinstance(node, GeometryRefNode):
        if node.unit != document.unit:
            session.add(_D.UNIT_MISMATCH, node_id=node.id, location=where + ("unit",), detail=f"{node.unit.value} in a {document.unit.value} document")
        if not node.geometry.pinned:
            session.add(_D.UNPINNED_REFERENCE, node_id=node.id, location=where + ("geometry", "revision_id"))


def _structure(document: GeometryDocument, session: _Session) -> dict[str, int] | None:
    """Check ids, references and parameters. Return the position of each id, or None if ids repeat."""
    positions: dict[str, int] = {}
    duplicates: dict[str, list[int]] = {}
    for position, node in enumerate(document.nodes):
        session.spend()
        if node.id in positions:
            duplicates.setdefault(node.id, [positions[node.id]]).append(position)
        else:
            positions[node.id] = position
    for node_id, where in duplicates.items():
        session.add(_D.DUPLICATE_NODE_ID, node_id=node_id, location=("nodes", where[1], "id"), detail=f"at positions {where}")
    seen_names: dict[str, int] = {}
    for position, output in enumerate(document.outputs):
        if output.name in seen_names:
            session.add(_D.DUPLICATE_OUTPUT_NAME, location=("outputs", position, "name"), detail=f"also at position {seen_names[output.name]}")
        else:
            seen_names[output.name] = position
        if output.node not in positions:
            session.add(_D.INVALID_OUTPUT_REFERENCE, location=("outputs", position, "node"), related_nodes=(output.node,))
    for position, node in enumerate(document.nodes):
        inputs = node_inputs(node)
        field = "inputs" if isinstance(node, BooleanNode) else "input"
        for k, target in enumerate(inputs):
            session.spend()
            if target not in positions:
                if field == "inputs":
                    location: tuple[str | int, ...] = ("nodes", position, field, k)
                else:
                    location = ("nodes", position, "reference" if k == 1 else field)  # a place node's second input
                session.add(_D.MISSING_DEPENDENCY, node_id=node.id, location=location, related_nodes=(target,))
        if len(set(inputs)) < len(inputs):
            session.add(_D.REPEATED_INPUT, node_id=node.id, location=("nodes", position, field))
        _parameters(document, position, node, session)
    return None if duplicates else positions


# -- ordering ------------------------------------------------------------------------------------


def _order(document: GeometryDocument, positions: dict[str, int], session: _Session) -> list[str] | None:
    """Kahn's algorithm with the smallest ready id first. Report every cycle; None if there is one."""
    nodes = {node.id: node for node in document.nodes}
    consumers: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    waiting: dict[str, int] = {}
    for node_id, node in nodes.items():
        inputs = [i for i in dict.fromkeys(node_inputs(node)) if i in nodes]
        waiting[node_id] = len(inputs)
        for i in inputs:
            consumers[i].append(node_id)
    ready = [node_id for node_id, count in waiting.items() if count == 0]
    heapq.heapify(ready)
    order: list[str] = []
    while ready:
        node_id = heapq.heappop(ready)
        session.spend()
        order.append(node_id)
        for consumer in consumers[node_id]:
            session.spend()
            waiting[consumer] -= 1
            if waiting[consumer] == 0:
                heapq.heappush(ready, consumer)
    if len(order) == len(nodes):
        return order
    left = sorted(set(nodes) - set(order))
    for cycle in _cycles(nodes, left, session):
        first = cycle[0]
        session.add(_D.CIRCULAR_DEPENDENCY, node_id=first, location=("nodes", positions[first]), related_nodes=tuple(cycle))
    return None


def _cycles(nodes: Mapping[str, object], left: list[str], session: _Session) -> list[list[str]]:
    """Each cycle among ``left`` once, starting at its smallest id. Iterative depth-first search."""
    remaining = set(left)
    state: dict[str, int] = {}
    cycles: list[list[str]] = []
    for start in left:
        if state.get(start):
            continue
        path = [start]
        on_path = {start: 0}
        state[start] = 1
        stack = [iter(sorted(i for i in dict.fromkeys(node_inputs(nodes[start])) if i in remaining))]
        while stack:
            advanced = False
            for successor in stack[-1]:
                session.spend()
                if successor in on_path:
                    cycle = path[on_path[successor]:][::-1]  # the search follows inputs; report in data-flow order
                    smallest = cycle.index(min(cycle))
                    rotated = cycle[smallest:] + cycle[:smallest]
                    if rotated not in cycles:
                        cycles.append(rotated)
                elif not state.get(successor):
                    state[successor] = 1
                    on_path[successor] = len(path)
                    path.append(successor)
                    stack.append(iter(sorted(i for i in dict.fromkeys(node_inputs(nodes[successor])) if i in remaining)))
                    advanced = True
                    break
            if not advanced:
                stack.pop()
                del on_path[path.pop()]
    return sorted(cycles)


# -- types and plan ----------------------------------------------------------------------------------


def _types(document: GeometryDocument, order: list[str], positions: dict[str, int], session: _Session) -> dict[str, GeometryRepresentation | None]:
    nodes = {node.id: node for node in document.nodes}
    kind: dict[str, GeometryRepresentation | None] = {}
    depth: dict[str, int] = {}
    for node_id in order:
        node = nodes[node_id]
        inputs = node_inputs(node)
        session.spend(1 + len(inputs))
        depth[node_id] = 1 + max((depth[i] for i in inputs), default=0)
        if depth[node_id] > session.limits.max_depth:
            session.limit("max_depth", f"a dependency chain of more than {session.limits.max_depth} nodes", node_id=node_id, location=("nodes", positions[node_id]))
        if isinstance(node, (BoxNode, SphereNode, CylinderNode, ConeNode, TubeNode)):
            kind[node_id] = _REP.SOLID
        elif isinstance(node, GeometryRefNode):
            kind[node_id] = node.representation
        elif isinstance(node, (TranslateNode, RotateNode, ScaleNode, PlaceNode)):
            kind[node_id] = kind[node.input]  # a placement only reads the reference's bounds
        else:
            assert isinstance(node, BooleanNode)
            found = [kind[i] for i in inputs]
            if any(k is None for k in found):
                kind[node_id] = None  # an earlier mismatch; reported there
            elif len(set(found)) > 1:
                kind[node_id] = None
                session.add(
                    _D.TYPE_MISMATCH, node_id=node_id, location=("nodes", positions[node_id], "inputs"), related_nodes=tuple(inputs),
                    detail="the inputs mix " + " and ".join(sorted({k.value for k in found if k is not None})) + " geometry; nothing is converted implicitly",
                )
            else:
                kind[node_id] = found[0]
    session.depth = depth
    for position, output in enumerate(document.outputs):
        actual = kind.get(output.node)
        if output.representation is not None and actual is not None and actual != output.representation:
            session.add(
                _D.TYPE_MISMATCH, node_id=output.node, location=("outputs", position, "representation"),
                detail=f"the output expects {output.representation.value} but the node produces {actual.value}",
            )
    return kind


def _needed(document: GeometryDocument, session: _Session) -> set[str]:
    nodes = {node.id: node for node in document.nodes}
    needed: set[str] = set()
    pending = [o.node for o in document.outputs]
    while pending:
        node_id = pending.pop()
        session.spend()
        if node_id not in needed:
            needed.add(node_id)
            pending.extend(node_inputs(nodes[node_id]))
    return needed


def _plan(document: GeometryDocument, order: list[str], kind: dict[str, GeometryRepresentation | None], session: _Session) -> ExecutionPlan:
    nodes = {node.id: node for node in document.nodes}
    needed = _needed(document, session)
    for node_id in sorted(set(nodes) - needed):
        session.add(_D.UNUSED_NODE, node_id=node_id)
    index: dict[str, int] = {}
    steps: list[PlanStep] = []
    depth = session.depth
    for node_id in order:
        if node_id not in needed:
            continue
        node = nodes[node_id]
        representation = kind[node_id]
        assert representation is not None
        index[node_id] = len(steps)
        steps.append(
            PlanStep(
                index=len(steps),
                node=node.model_copy(update={"annotation": None}),
                inputs=tuple(index[i] for i in node_inputs(node)),
                representation=representation,
                depth=depth[node_id],
            )
        )
    outputs = tuple(
        sorted(
            (PlanOutput(name=o.name, node_id=o.node, step=index[o.node], representation=steps[index[o.node]].representation) for o in document.outputs),
            key=lambda o: o.name,
        )
    )
    step_tuple = tuple(steps)
    warnings = tuple(d for d in session.result().diagnostics if d.severity is DiagnosticSeverity.WARNING)
    return ExecutionPlan(
        compiler_version=COMPILER_VERSION,
        ir_version=document.ir_version,
        coordinate_convention=document.coordinate_convention,
        unit=document.unit,
        steps=step_tuple,
        outputs=outputs,
        unused_nodes=tuple(sorted(set(nodes) - needed)),
        diagnostics=warnings,
        digest=plan_digest(ir_version=document.ir_version, unit=document.unit, steps=step_tuple, outputs=outputs),
    )


def compile_geometry(source: object, *, limits: CompilerLimits | None = None) -> CompilationResult:
    """Compile a geometry document into an execution plan. See the module documentation.

    Args:
        source: A ``GeometryDocument``, a mapping with the same structure, or its JSON as text or bytes.
        limits: The bounds of the compilation. The default is ``CompilerLimits()``.

    Returns:
        A ``CompilationResult``: the plan and its warnings, or no plan and every error found.
        Invalid documents are reported in the result, never raised; use ``plan_or_raise``.

    Raises:
        TypeError: If ``source`` or ``limits`` has the wrong type (a programming error).
    """
    limits = CompilerLimits() if limits is None else limits
    if not isinstance(limits, CompilerLimits):
        raise TypeError(f"limits must be a CompilerLimits, not {type(limits).__name__}")
    if not isinstance(source, (GeometryDocument, str, bytes, bytearray, Mapping)):
        raise TypeError(f"source must be a GeometryDocument, a mapping or JSON text, not {type(source).__name__}")
    session = _Session(limits)
    try:
        document = _read(source, session)
        _bounds(document, session)
        positions = _structure(document, session)
        if positions is None or any(d.code in (_D.MISSING_DEPENDENCY, _D.INVALID_OUTPUT_REFERENCE) for d in session.found):
            return session.result()
        order = _order(document, positions, session)
        if order is None:
            return session.result()
        kind = _types(document, order, positions, session)
        if session.has_errors:
            return session.result()
        plan = _plan(document, order, kind, session)
    except _Stop:
        return session.result()
    except Exception as exc:  # a defect in the compiler: reported, never a traceback in the result
        session.add(_D.COMPILATION_FAILURE, detail=type(exc).__name__)
        return session.result()
    return session.result(plan)
