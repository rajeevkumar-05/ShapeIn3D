"""Dimension and constraint verification, and ``verify_mesh``.

``verify_mesh(mesh, spec)`` runs the integrity checks of ``shapein3d.verification.checks`` and then
compares what the SDK measures on the mesh with a ``VerificationSpec``. It is the only entry point
that joins the two; it takes a ``Mesh3D`` and plain data, so any source of a mesh (the executor, a
file reader, a kernel) can feed it, and nothing here imports the compiler or the executor.

What is measured
----------------
- ``extent_x``, ``extent_y``, ``extent_z``: the axis-aligned bounding box of the vertices **that faces
  use** (an unreferenced vertex is reported by ``no_unreferenced_vertices`` but does not stretch the
  box), computed exactly.
- ``volume``: the enclosed volume of ``measure_mesh``, only for a closed, edge-manifold, consistently
  wound mesh with a positive volume.
- ``surface_area``: the sum of the triangle areas.
- ``vertex_count``, ``face_count``: the counts, never scaled.

Units
-----
Lengths, areas and volumes are converted from the mesh's unit to ``spec.unit`` by the exact factor of
``shapein3d.geometry.units`` (to the power 1, 2 or 3). The mesh is not converted or changed. The
reported ``expected``, ``actual`` and ``allowed_deviation`` are in ``spec.unit``.

Outcomes and classes
--------------------
A measured value outside the tolerance is ``failed`` with ``execution_error``: the mesh does not
meet the specification. A quantity that cannot be measured is ``not_run``: ``execution_error`` when
the mesh is not a closed solid (so it has no volume) or has no faces, ``kernel_limit`` when the value
does not fit a float. The ``specification_consistency`` check is added when the specification has
constraints that can contradict each other, and fails with ``specification_error`` when no mesh could
meet them all:

- with all three extents and a volume, the smallest allowed volume exceeds the volume of the box of
  the largest allowed extents;
- with a volume and a surface area, the largest allowed area is below the least area that encloses the
  smallest allowed volume (the isoperimetric inequality, area**3 >= 36 * pi * volume**2).

Dimension checks never make a mesh verified on their own: see the "verified" definition in
``shapein3d.verification.report``.
"""

import math
from fractions import Fraction

from shapein3d.contracts import LengthUnit
from shapein3d.geometry import IntegrityLimits, Mesh3D, measure_mesh, unit_factor
from shapein3d.verification.checks import integrity_checks
from shapein3d.verification.report import (
    CheckCode,
    CheckResult,
    CheckStatus,
    FailureClass,
    NotRunReason,
    VerificationReport,
    check_result,
    make_report,
)
from shapein3d.verification.spec import ScalarConstraint, VerificationSpec

_EXEC = FailureClass.EXECUTION_ERROR
_LIMIT = FailureClass.KERNEL_LIMIT


def _allowed(constraint: ScalarConstraint) -> Fraction:
    expected = Fraction(constraint.expected)
    return max(Fraction(constraint.tolerance.absolute), Fraction(constraint.tolerance.relative) * abs(expected))


def _compare(code: CheckCode, measured: Fraction, constraint: ScalarConstraint, unit: LengthUnit | None) -> CheckResult:
    expected = Fraction(constraint.expected)
    allowed = _allowed(constraint)
    try:
        values = {"expected": constraint.expected, "actual": float(measured), "allowed_deviation": float(allowed), "unit": unit}
    except OverflowError:
        return check_result(code, CheckStatus.NOT_RUN, reason=NotRunReason.VALUE_OUT_OF_RANGE, failure_class=_LIMIT)
    if abs(measured - expected) <= allowed:
        return check_result(code, CheckStatus.PASSED, **values)  # type: ignore[arg-type]
    return check_result(code, CheckStatus.FAILED, failure_class=_EXEC, **values)  # type: ignore[arg-type]


def _unmeasurable(code: CheckCode, reason: NotRunReason, failure_class: FailureClass) -> CheckResult:
    return check_result(code, CheckStatus.NOT_RUN, reason=reason, failure_class=failure_class)


def _referenced_extents(mesh: Mesh3D) -> tuple[Fraction, Fraction, Fraction] | None:
    used = sorted({index for face in mesh.faces for index in face.indices})
    if not used:
        return None
    points = [mesh.vertices[i] for i in used]
    spans = []
    for axis in ("x", "y", "z"):
        values = [getattr(p, axis) for p in points]
        spans.append(Fraction(max(values)) - Fraction(min(values)))
    return spans[0], spans[1], spans[2]


def _specification_consistency(spec: VerificationSpec) -> CheckResult | None:
    extents = (spec.extent_x, spec.extent_y, spec.extent_z)
    contradictions = False
    constrained = False
    if spec.volume is not None and all(e is not None for e in extents):
        constrained = True
        box = Fraction(1)
        for extent in extents:
            assert extent is not None
            box *= Fraction(extent.expected) + _allowed(extent)
        if Fraction(spec.volume.expected) - _allowed(spec.volume) > box:
            contradictions = True
    if spec.volume is not None and spec.surface_area is not None:
        constrained = True
        volume_low = max(Fraction(spec.volume.expected) - _allowed(spec.volume), Fraction(0))
        area_high = Fraction(spec.surface_area.expected) + _allowed(spec.surface_area)
        if area_high**3 < Fraction(36 * math.pi) * volume_low**2 * Fraction(1 - 1e-9):
            contradictions = True
    if not constrained:
        return None
    code = CheckCode.SPECIFICATION_CONSISTENCY
    if contradictions:
        return check_result(code, CheckStatus.FAILED, failure_class=FailureClass.SPECIFICATION_ERROR)
    return check_result(code, CheckStatus.PASSED)


def dimension_checks(mesh: Mesh3D, spec: VerificationSpec) -> tuple[CheckResult, ...]:
    """The ``CheckResult`` values for the constraints of ``spec`` that are set. See the module documentation."""
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    if not isinstance(spec, VerificationSpec):
        raise TypeError(f"spec must be a VerificationSpec, not {type(spec).__name__}")
    factor = unit_factor(mesh.unit, spec.unit)
    results: list[CheckResult] = []

    consistency = _specification_consistency(spec)
    if consistency is not None:
        results.append(consistency)

    extent_constraints = (
        (CheckCode.EXTENT_X, spec.extent_x),
        (CheckCode.EXTENT_Y, spec.extent_y),
        (CheckCode.EXTENT_Z, spec.extent_z),
    )
    if any(c is not None for _, c in extent_constraints):
        spans = _referenced_extents(mesh)
        for axis, (code, constraint) in enumerate(extent_constraints):
            if constraint is None:
                continue
            if spans is None:
                results.append(_unmeasurable(code, NotRunReason.EMPTY_MESH, _EXEC))
            else:
                results.append(_compare(code, spans[axis] * factor, constraint, spec.unit))

    if spec.volume is not None or spec.surface_area is not None:
        measured = measure_mesh(mesh)
        if spec.volume is not None:
            volume = measured.signed_volume
            if mesh.face_count == 0:
                results.append(_unmeasurable(CheckCode.VOLUME, NotRunReason.EMPTY_MESH, _EXEC))
            elif not measured.volume_is_meaningful:
                results.append(_unmeasurable(CheckCode.VOLUME, NotRunReason.NOT_CLOSED_SOLID, _EXEC))
            elif volume is None:
                results.append(_unmeasurable(CheckCode.VOLUME, NotRunReason.VALUE_OUT_OF_RANGE, _LIMIT))
            else:
                results.append(_compare(CheckCode.VOLUME, Fraction(volume) * factor**3, spec.volume, spec.unit))
        if spec.surface_area is not None:
            if mesh.face_count == 0:
                results.append(_unmeasurable(CheckCode.SURFACE_AREA, NotRunReason.EMPTY_MESH, _EXEC))
            elif measured.surface_area is None:
                results.append(_unmeasurable(CheckCode.SURFACE_AREA, NotRunReason.VALUE_OUT_OF_RANGE, _LIMIT))
            else:
                results.append(
                    _compare(CheckCode.SURFACE_AREA, Fraction(measured.surface_area) * factor**2, spec.surface_area, spec.unit)
                )

    if spec.vertex_count is not None:
        results.append(_compare(CheckCode.VERTEX_COUNT, Fraction(mesh.vertex_count), spec.vertex_count, None))
    if spec.face_count is not None:
        results.append(_compare(CheckCode.FACE_COUNT, Fraction(mesh.face_count), spec.face_count, None))
    return tuple(results)


def verify_mesh(
    mesh: Mesh3D,
    spec: VerificationSpec | None = None,
    *,
    limits: IntegrityLimits | None = None,
    check_self_intersection: bool = True,
) -> VerificationReport:
    """Verify ``mesh``: integrity checks, then the constraints of ``spec`` if one is given.

    The result depends on the mesh and the arguments only. It is deterministic, nothing is
    changed, and no review decision or externally supplied status is accepted. Without ``spec``
    only the integrity of the mesh is verified.

    Args:
        mesh: The mesh to verify, from any source.
        spec: The plain-data specification, or None.
        limits: Bounds for the self-intersection analysis.
        check_self_intersection: Whether to run the self-intersection analysis. If false the report
            has a ``not_run`` check and so is never 'verified'.

    Raises:
        TypeError: If an argument has the wrong type.
    """
    if spec is not None and not isinstance(spec, VerificationSpec):
        raise TypeError(f"spec must be a VerificationSpec, not {type(spec).__name__}")
    checks = integrity_checks(mesh, limits=limits, check_self_intersection=check_self_intersection)
    if spec is not None:
        checks = (*checks, *dimension_checks(mesh, spec))
    return make_report(mesh, checks)
