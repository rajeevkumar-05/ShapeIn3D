"""``execute_plan``: run a compiled ``ExecutionPlan`` and return meshes.

The executor is the first consumer of the compiler's plan. It depends on ``shapein3d.compiler`` (for the
plan types), ``shapein3d.geometry`` (meshes, kernels, tessellation and checks), ``shapein3d.contracts``
and ``shapein3d.core``. The compiler stays pure and imports no geometry. The executor reads no file or
network, imports no engine and evaluates no expression: see ``shapein3d.executor.operations``.

Procedure
---------
1. *Preflight*, before any geometry is built: the plan is not longer than ``max_steps``, tessellation
   settings are within the limits, every operation is in the closed table, every needed kernel capability is
   supplied and a resolver is present if the plan has a ``geometry_ref``. All problems found are reported.
2. *Steps* run in plan order, each on the results of its input steps. After each step the result is
   checked: it must not be empty; a step that produces a ``solid`` must have no zero-area triangle and be a
   closed, edge-manifold, consistently wound mesh of positive volume.
3. *Outputs* are the plan's outputs with the digest of their meshes, plus provenance.

The first failure ends the run with one diagnostic, and the result holds no mesh: there is no partial
result. A transform uses the first supplied kernel that declares ``mesh_transform`` or, without one,
the built-in ``DeterministicTransformKernel``, so primitives and transforms need no optional engine. A
Boolean needs a supplied ``mesh_boolean`` kernel, for example ``TrimeshManifoldKernel``; without one the
step fails with ``kernel_unavailable``.
"""

from collections.abc import Iterable

from shapein3d.compiler import ExecutionPlan, PlanStep
from shapein3d.executor._context import Failure, Outcome, Run
from shapein3d.executor.diagnostics import ExecutionCode, ExecutionDiagnostic, diagnostic
from shapein3d.executor.limits import ExecutionLimits, ExecutionSettings
from shapein3d.executor.operations import OPERATION_TABLE, REQUIRED_CAPABILITY, solid_problem
from shapein3d.executor.resolver import GeometryResolver
from shapein3d.executor.result import (
    EXECUTOR_VERSION,
    ExecutionOutput,
    ExecutionProvenance,
    ExecutionResult,
    StepRecord,
)
from shapein3d.geometry import DeterministicTransformKernel, GeometryKernel, KernelInfo, Mesh3D, mesh_digest


def execute_plan(
    plan: ExecutionPlan,
    *,
    kernels: Iterable[GeometryKernel] = (),
    geometry_resolver: GeometryResolver | None = None,
    settings: ExecutionSettings | None = None,
    limits: ExecutionLimits | None = None,
) -> ExecutionResult:
    """Execute ``plan``. See the module documentation.

    Args:
        plan: A plan from ``compile_geometry``.
        kernels: Geometry kernels, tried in order for each capability. The built-in transform kernel is
            always available after them.
        geometry_resolver: Supplies the meshes of ``geometry_ref`` nodes. Needed only if the plan has one.
        settings: Tessellation resolution and Boolean operand strictness. Default: ``ExecutionSettings()``.
        limits: Bounds on size and work. Default: ``ExecutionLimits()``.

    Returns:
        An ``ExecutionResult``: outputs and provenance on success, diagnostics and nothing else on failure.

    Raises:
        TypeError: If an argument has the wrong type (a programming error, not an execution failure).
    """
    if not isinstance(plan, ExecutionPlan):
        raise TypeError(f"plan must be an ExecutionPlan, not {type(plan).__name__}")
    if settings is not None and not isinstance(settings, ExecutionSettings):
        raise TypeError("settings must be an ExecutionSettings or None")
    if limits is not None and not isinstance(limits, ExecutionLimits):
        raise TypeError("limits must be an ExecutionLimits or None")
    if geometry_resolver is not None and not callable(getattr(geometry_resolver, "resolve", None)):
        raise TypeError("geometry_resolver must have a callable resolve method")
    settings, limits = settings or ExecutionSettings(), limits or ExecutionLimits()

    supplied: list[tuple[KernelInfo, GeometryKernel]] = []
    unreadable = False
    for kernel in kernels:
        try:
            info = kernel.info
        except AttributeError:
            raise TypeError("a kernel must have an info property") from None
        except Exception:
            unreadable = True
            continue
        if not isinstance(info, KernelInfo):
            raise TypeError("kernel.info must be a KernelInfo")
        supplied.append((info, kernel))
    builtin = DeterministicTransformKernel()
    supplied.append((builtin.info, builtin))
    run = Run(tuple(supplied), geometry_resolver, plan.unit, settings, limits)

    problems = _preflight(plan, run)
    if unreadable:
        problems.insert(0, diagnostic(ExecutionCode.KERNEL_UNAVAILABLE))
    if problems:
        return ExecutionResult(diagnostics=tuple(problems))
    return _run(plan, run)


def _preflight(plan: ExecutionPlan, run: Run) -> list[ExecutionDiagnostic]:
    problems: list[ExecutionDiagnostic] = []
    limits, tess = run.limits, run.settings.tessellation
    if len(plan.steps) > limits.max_steps:
        problems.append(diagnostic(ExecutionCode.RESOURCE_LIMIT_EXCEEDED, limit="max_steps"))
    ops = {step.op for step in plan.steps}
    for op, name, value, bound in (
        ("sphere", "max_sphere_rings", tess.sphere_rings, limits.max_sphere_rings),
        ("sphere", "max_sphere_sectors", tess.sphere_sectors, limits.max_sphere_sectors),
        ("cylinder", "max_cylinder_segments", tess.cylinder_segments, limits.max_cylinder_segments),
    ):
        if op in ops and value > bound:
            problems.append(diagnostic(ExecutionCode.RESOURCE_LIMIT_EXCEEDED, limit=name))
    reported: set[object] = set()
    for step in plan.steps:
        where = {"step": step.index, "node_id": step.node_id, "op": step.op}
        if step.op not in OPERATION_TABLE:
            problems.append(diagnostic(ExecutionCode.UNKNOWN_OPERATION, **where))
            continue
        capability = REQUIRED_CAPABILITY[step.op]
        if capability is not None and capability not in reported and run.kernel_for(capability) is None:
            reported.add(capability)
            problems.append(diagnostic(ExecutionCode.KERNEL_UNAVAILABLE, **where))
        if step.op == "geometry_ref" and run.resolver is None and "resolver" not in reported:
            reported.add("resolver")
            problems.append(diagnostic(ExecutionCode.GEOMETRY_RESOLVER_MISSING, **where))
    return problems


def _run(plan: ExecutionPlan, run: Run) -> ExecutionResult:
    meshes: list[Mesh3D] = []
    records: list[StepRecord] = []
    for step in plan.steps:
        try:
            outcome = OPERATION_TABLE[step.op](run, step, tuple(meshes[i] for i in step.inputs))
            _check_result(outcome, step.representation.value == "solid")
        except Failure as failure:
            return _failed(failure, step)
        except MemoryError:
            return _failed(Failure(ExecutionCode.RESOURCE_LIMIT_EXCEEDED), step)
        except Exception:  # an unexpected defect: reported without its message, never a partial result
            return _failed(Failure(ExecutionCode.EXECUTION_FAILURE), step)
        meshes.append(outcome.mesh)
        records.append(
            StepRecord(
                index=step.index,
                node_id=step.node_id,
                op=step.op,
                operation=outcome.operation,
                inputs=step.inputs,
                kernel_id=outcome.kernel.kernel_id if outcome.kernel else None,
                vertex_count=outcome.mesh.vertex_count,
                face_count=outcome.mesh.face_count,
                geometry=outcome.geometry,
                resolved_digest=outcome.resolved_digest,
                offset=outcome.offset,
            )
        )
    outputs = tuple(
        ExecutionOutput(
            name=o.name, node_id=o.node_id, step=o.step, representation=o.representation,
            mesh=meshes[o.step], digest=mesh_digest(meshes[o.step]),
        )
        for o in plan.outputs
    )  # fmt: skip
    provenance = ExecutionProvenance(
        executor_version=EXECUTOR_VERSION,
        plan_digest=plan.digest,
        compiler_version=plan.compiler_version,
        ir_version=plan.ir_version,
        unit=plan.unit,
        settings=run.settings,
        kernels=tuple(sorted(run.used.values(), key=lambda info: info.kernel_id)),
        steps=tuple(records),
    )
    return ExecutionResult(outputs=outputs, provenance=provenance)


def _failed(failure: Failure, step: PlanStep) -> ExecutionResult:
    error = diagnostic(
        failure.code, step=step.index, node_id=step.node_id, op=step.op, cause=failure.cause, limit=failure.limit
    )
    return ExecutionResult(diagnostics=(error,))


def _check_result(outcome: Outcome, solid: bool) -> None:
    problem = solid_problem(outcome.mesh) if solid else (ExecutionCode.EMPTY_RESULT if outcome.mesh.is_empty else None)
    if problem is not None:
        raise Failure(problem)
