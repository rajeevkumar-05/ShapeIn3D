"""The closed table of operations the executor can run.

``OPERATION_TABLE`` maps each IR operation (``shapein3d.compiler.OPERATIONS``) to one fixed function in
this module. The executor looks an operation up in this table and nowhere else: no name is turned into
code, nothing is evaluated, imported or looked up dynamically, and a plan operation without an entry is
``unknown_operation`` before any geometry is built. A test asserts that the table's keys are exactly
``OPERATIONS``, so a new IR operation cannot be added to the compiler without an executor decision.

Semantics
---------
``box``, ``sphere``, ``cylinder``, ``cone`` and ``tube`` tessellate with the execution settings (``shapein3d.geometry.primitives``).
``translate``, ``rotate`` and ``scale`` build a ``Transform3D`` from the node (the matrix convention of
``shapein3d.contracts``) and apply it through a ``mesh_transform`` kernel: the first supplied kernel that
declares it, otherwise the built-in ``DeterministicTransformKernel``. ``place`` reads the bounds of its
two input meshes, computes the translation with ``placement_translation`` and applies it to the first input
the same way; the second input is left as it is. ``geometry_ref`` calls the
application's resolver. ``boolean`` folds left to right, ``((a op b) op c) ...``, so a difference is the
first input minus all the others; it needs a supplied ``mesh_boolean`` kernel, and without one it is
``kernel_unavailable``. A Boolean is never approximated by anything else. Every operand is checked with
``check_operation_readiness`` before the kernel runs, and a kernel failure is reported with its code.
"""

from collections.abc import Callable, Mapping
from types import MappingProxyType

from pydantic import ValidationError

from shapein3d.compiler import (
    BooleanNode,
    BoxNode,
    ConeNode,
    CylinderNode,
    GeometryRefNode,
    PlaceNode,
    PlanStep,
    RotateNode,
    ScaleNode,
    SphereNode,
    TranslateNode,
    TubeNode,
)
from shapein3d.contracts import Transform3D
from shapein3d.executor._context import Failure, Outcome, Run
from shapein3d.executor.diagnostics import ExecutionCode
from shapein3d.executor.placement import placement_translation
from shapein3d.geometry import (
    GeometryKernelError,
    KernelCapability,
    Mesh3D,
    MeshBooleanOperation,
    MeshBooleanRequest,
    MeshIssueCode,
    MeshTransformRequest,
    ReadinessProfile,
    ReadinessStatus,
    apply_mesh_boolean,
    apply_mesh_transform,
    box_size,
    check_operation_readiness,
    cone_size,
    cylinder_size,
    mesh_digest,
    sphere_size,
    tessellate_box,
    tessellate_cone,
    tessellate_cylinder,
    tessellate_sphere,
    tessellate_tube,
    tube_size,
    validate_mesh,
)

Handler = Callable[[Run, PlanStep, tuple[Mesh3D, ...]], Outcome]


def solid_problem(mesh: Mesh3D) -> ExecutionCode | None:
    """Why ``mesh`` is not a valid closed solid, or None. Order: empty, degenerate, not closed or wound."""
    if mesh.is_empty:
        return ExecutionCode.EMPTY_RESULT
    if validate_mesh(mesh).has(MeshIssueCode.DEGENERATE_TRIANGLE):
        return ExecutionCode.DEGENERATE_RESULT
    report = check_operation_readiness(mesh, ReadinessProfile.MESH_BOOLEAN_RESULT, check_self_intersection=False)
    return None if report.status is ReadinessStatus.READY else ExecutionCode.NOT_A_SOLID


def _primitive(run: Run, size: tuple[int, int], build: Callable[[], Mesh3D]) -> Outcome:
    run.check_size(*size, work=size[0] + size[1])  # before any geometry is built
    mesh = build()
    run.commit(mesh, mesh.vertex_count + mesh.face_count)
    return Outcome(mesh)


def _box(run: Run, step: PlanStep, inputs: tuple[Mesh3D, ...]) -> Outcome:
    node = step.node
    assert isinstance(node, BoxNode)  # OPERATION_TABLE sends each op only to its own handler
    return _primitive(run, box_size(), lambda: tessellate_box(node.size_x, node.size_y, node.size_z, unit=run.unit))


def _sphere(run: Run, step: PlanStep, inputs: tuple[Mesh3D, ...]) -> Outcome:
    node, tess = step.node, run.settings.tessellation
    assert isinstance(node, SphereNode)
    return _primitive(run, sphere_size(tess), lambda: tessellate_sphere(node.radius, tess, unit=run.unit))


def _cylinder(run: Run, step: PlanStep, inputs: tuple[Mesh3D, ...]) -> Outcome:
    node, tess = step.node, run.settings.tessellation
    assert isinstance(node, CylinderNode)
    return _primitive(run, cylinder_size(tess), lambda: tessellate_cylinder(node.radius, node.height, tess, unit=run.unit))


def _cone(run: Run, step: PlanStep, inputs: tuple[Mesh3D, ...]) -> Outcome:
    node, tess = step.node, run.settings.tessellation
    assert isinstance(node, ConeNode)
    return _primitive(run, cone_size(tess), lambda: tessellate_cone(node.radius, node.height, tess, unit=run.unit))


def _tube(run: Run, step: PlanStep, inputs: tuple[Mesh3D, ...]) -> Outcome:
    node, tess = step.node, run.settings.tessellation
    assert isinstance(node, TubeNode)
    return _primitive(
        run, tube_size(tess), lambda: tessellate_tube(node.outer_radius, node.inner_radius, node.height, tess, unit=run.unit)
    )


def _transform(run: Run, step: PlanStep, inputs: tuple[Mesh3D, ...]) -> Outcome:
    node = step.node
    try:
        if isinstance(node, TranslateNode):
            transform = Transform3D.from_translation(node.offset)
        elif isinstance(node, RotateNode):
            transform = Transform3D.from_axis_angle(node.axis, node.angle)
        else:
            assert isinstance(node, ScaleNode)
            transform = Transform3D.from_scale(node.factor_x, node.factor_y, node.factor_z)
    except (ValueError, TypeError, ValidationError):
        raise Failure(ExecutionCode.INVALID_PARAMETER) from None
    (mesh,) = inputs
    return _apply_transform(run, mesh, transform)


def _place(run: Run, step: PlanStep, inputs: tuple[Mesh3D, ...]) -> Outcome:
    node = step.node
    assert isinstance(node, PlaceNode)
    mesh, reference = inputs
    subject_bounds, reference_bounds = mesh.bounds, reference.bounds
    if subject_bounds is None or reference_bounds is None:  # an empty step result fails before this
        raise Failure(ExecutionCode.EMPTY_RESULT)
    try:
        offset = placement_translation(node, subject_bounds, reference_bounds)
        transform = Transform3D.from_translation(offset)
    except (ValueError, TypeError, ValidationError):
        raise Failure(ExecutionCode.INVALID_PARAMETER) from None
    moved = _apply_transform(run, mesh, transform)
    return Outcome(moved.mesh, kernel=moved.kernel, offset=offset)


def _apply_transform(run: Run, mesh: Mesh3D, transform: Transform3D) -> Outcome:
    size = mesh.vertex_count + mesh.face_count
    run.check_size(mesh.vertex_count, mesh.face_count, work=2 * size)  # same size as the input
    info, kernel = run.require_kernel(KernelCapability.MESH_TRANSFORM)
    try:
        result = apply_mesh_transform(kernel, MeshTransformRequest(mesh=mesh, transform=transform))  # type: ignore[arg-type]
    except GeometryKernelError as error:
        raise Failure(ExecutionCode(error.code.value), cause=error.code.value) from None
    run.commit(result, 2 * size)
    return Outcome(result, kernel=info)


def _geometry_ref(run: Run, step: PlanStep, inputs: tuple[Mesh3D, ...]) -> Outcome:
    node = step.node
    assert isinstance(node, GeometryRefNode)
    if run.resolver is None:
        raise Failure(ExecutionCode.GEOMETRY_RESOLVER_MISSING)
    try:
        mesh = run.resolver.resolve(node.geometry)
    except Exception:  # the application's code: report it without its message
        raise Failure(ExecutionCode.GEOMETRY_RESOLUTION_FAILED) from None
    if not isinstance(mesh, Mesh3D):
        raise Failure(ExecutionCode.INVALID_RESOLVED_GEOMETRY)
    if mesh.unit != node.unit or mesh.unit != run.unit:
        raise Failure(ExecutionCode.UNIT_MISMATCH)
    size = mesh.vertex_count + mesh.face_count
    run.check_size(mesh.vertex_count, mesh.face_count, work=size)
    if step.representation.value == "solid" and solid_problem(mesh) is not None:
        raise Failure(ExecutionCode.REPRESENTATION_MISMATCH)
    run.commit(mesh, size)
    return Outcome(mesh, geometry=node.geometry, resolved_digest=mesh_digest(mesh))


def _operand_check(run: Run, mesh: Mesh3D) -> None:
    report = check_operation_readiness(
        mesh, ReadinessProfile.MESH_BOOLEAN_OPERAND, check_self_intersection=run.settings.check_self_intersection
    )
    if report.status is ReadinessStatus.NOT_READY:
        raise Failure(ExecutionCode.OPERAND_NOT_READY)
    if report.status is ReadinessStatus.INDETERMINATE:
        raise Failure(ExecutionCode.OPERAND_UNVERIFIED)


def _boolean(run: Run, step: PlanStep, inputs: tuple[Mesh3D, ...]) -> Outcome:
    node = step.node
    assert isinstance(node, BooleanNode)
    operation = MeshBooleanOperation(node.operation.value)
    info, kernel = run.require_kernel(KernelCapability.MESH_BOOLEAN)
    accumulated = inputs[0]
    work = 0
    for operand in inputs[1:]:
        size = accumulated.vertex_count + accumulated.face_count + operand.vertex_count + operand.face_count
        run.check_size(0, 0, work=work + size)
        _operand_check(run, accumulated)
        _operand_check(run, operand)
        try:
            accumulated = apply_mesh_boolean(
                kernel, MeshBooleanRequest(operation=operation, left=accumulated, right=operand)  # type: ignore[arg-type]
            )
        except GeometryKernelError as error:
            raise Failure(ExecutionCode(error.code.value), cause=error.code.value) from None
        run.check_size(accumulated.vertex_count, accumulated.face_count, work=work + size)
        work += size + accumulated.vertex_count + accumulated.face_count
    run.commit(accumulated, work)
    return Outcome(accumulated, kernel=info, operation=operation.value)


OPERATION_TABLE: Mapping[str, Handler] = MappingProxyType(
    {
        "box": _box,
        "sphere": _sphere,
        "cylinder": _cylinder,
        "cone": _cone,
        "tube": _tube,
        "geometry_ref": _geometry_ref,
        "translate": _transform,
        "rotate": _transform,
        "scale": _transform,
        "boolean": _boolean,
        "place": _place,
    }
)
"""Every operation the executor runs, and the one function that runs it. Keys equal ``compiler.OPERATIONS``."""

REQUIRED_CAPABILITY: Mapping[str, KernelCapability | None] = MappingProxyType(
    {
        "box": None,
        "sphere": None,
        "cylinder": None,
        "cone": None,
        "tube": None,
        "geometry_ref": None,
        "translate": KernelCapability.MESH_TRANSFORM,
        "rotate": KernelCapability.MESH_TRANSFORM,
        "scale": KernelCapability.MESH_TRANSFORM,
        "boolean": KernelCapability.MESH_BOOLEAN,
        "place": KernelCapability.MESH_TRANSFORM,
    }
)
"""The kernel capability each operation needs, checked before any geometry is built."""
