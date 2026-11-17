"""Mesh integrity checks.

``check_mesh_integrity`` reports whether a mesh is a usable closed solid. It runs the SDK's own
analyses (``analyze_integrity``, which includes ``validate_mesh`` and the exact self-intersection
analysis, and ``measure_mesh``, which uses ``mesh_signed_volume``) and turns their findings into
``CheckResult`` values with stable codes and fixed text. It never changes the mesh, repairs nothing, and
adds no work beyond those analyses: the linear ones scale with the size of the mesh, and the
self-intersection analysis is bounded by ``IntegrityLimits``.

No false pass
-------------
A check that cannot give an answer is ``not_run``, with a ``NotRunReason``, and never ``passed``:

- the self-intersection check is ``not_run`` when it is disabled, when the analysis hit a limit
  (``kernel_limit``) and found no crossing, and when the mesh has no faces;
- orientation and volume checks are ``not_run`` for a mesh that is not a consistently wound closed
  solid, because a volume means nothing then (the structural checks report the cause as failures);
- a number too large for a float is ``not_run`` (``kernel_limit``).

Checks in report order: valid_indices, non_empty, watertight, edge_manifold, vertex_manifold,
consistent_orientation, no_degenerate_faces, no_duplicate_faces, outward_orientation,
no_self_intersection, single_component, no_unreferenced_vertices, volume_sanity,
surface_area_sanity. ``single_component`` and ``no_unreferenced_vertices`` are advisory (``warning``);
touching (not crossing) faces are also a ``warning``.
"""

import math
from fractions import Fraction

from shapein3d.geometry import (
    AnalysisStatus,
    IntegrityCode,
    IntegrityLimits,
    IntegrityReport,
    Mesh3D,
    analyze_integrity,
    measure_mesh,
)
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

_EPS = 1e-9
"""Relative slack of the plausibility checks, so rounding never turns a good mesh into a failure."""

_PASSED = CheckStatus.PASSED
_FAILED = CheckStatus.FAILED
_NOT_RUN = CheckStatus.NOT_RUN
_EXEC = FailureClass.EXECUTION_ERROR
_LIMIT = FailureClass.KERNEL_LIMIT


def _count(report: IntegrityReport, *codes: IntegrityCode) -> int:
    return sum(issue.count for issue in report.issues if issue.code in codes)


def _verdict(code: CheckCode, count: int, *, advisory: bool = False) -> CheckResult:
    if not count:
        return check_result(code, _PASSED)
    if advisory:
        return check_result(code, CheckStatus.WARNING, count=count)
    return check_result(code, _FAILED, count=count, failure_class=_EXEC)


def _not_run(code: CheckCode, reason: NotRunReason, failure_class: FailureClass | None = None) -> CheckResult:
    return check_result(code, _NOT_RUN, reason=reason, failure_class=failure_class)


def _indices_are_valid(mesh: Mesh3D) -> bool:
    limit = mesh.vertex_count
    return all(0 <= index < limit for face in mesh.faces for index in face.indices)


def _self_intersection(report: IntegrityReport, enabled: bool) -> CheckResult:
    code = CheckCode.NO_SELF_INTERSECTION
    analysis = report.self_intersection
    if not enabled or analysis is None:
        return _not_run(code, NotRunReason.CHECK_DISABLED)
    bad = analysis.crossing_count + analysis.overlapping_count
    if bad:  # a violation found before a limit was hit is still a violation
        return check_result(code, _FAILED, count=bad, failure_class=_EXEC)
    if analysis.status == AnalysisStatus.INDETERMINATE:
        return _not_run(code, NotRunReason.ANALYSIS_LIMIT, _LIMIT)
    if analysis.touching_count:
        return check_result(code, CheckStatus.WARNING, count=analysis.touching_count)
    return check_result(code, _PASSED)


def _volume_and_area(mesh: Mesh3D, report: IntegrityReport, solid: bool, wound: bool) -> tuple[CheckResult, CheckResult]:
    measured = measure_mesh(mesh)
    area, volume = measured.surface_area, measured.signed_volume
    volume_code, area_code = CheckCode.VOLUME_SANITY, CheckCode.SURFACE_AREA_SANITY

    if not (solid and wound):
        reason = NotRunReason.NOT_CLOSED_SOLID if not solid else NotRunReason.INCONSISTENT_ORIENTATION
        volume_result = _not_run(volume_code, reason)
    elif volume is None:
        volume_result = _not_run(volume_code, NotRunReason.VALUE_OUT_OF_RANGE, _LIMIT)
    elif volume <= 0:
        volume_result = check_result(volume_code, _FAILED, failure_class=_EXEC)
    else:
        extents = measured.extents
        too_big = extents is not None and volume > extents.x * extents.y * extents.z * (1 + _EPS)
        volume_result = (
            check_result(volume_code, _FAILED, failure_class=_EXEC) if too_big else check_result(volume_code, _PASSED)
        )

    if area is None:
        area_result = _not_run(area_code, NotRunReason.VALUE_OUT_OF_RANGE, _LIMIT)
    elif area <= 0:
        area_result = check_result(area_code, _FAILED, failure_class=_EXEC)
    elif solid and wound and volume is not None and volume > 0:
        # isoperimetric inequality: area**3 >= 36 * pi * volume**2 for every closed solid
        lhs = Fraction(area) ** 3
        rhs = Fraction(36 * math.pi) * Fraction(volume) ** 2 * Fraction(1 - _EPS)
        area_result = (
            check_result(area_code, _FAILED, failure_class=_EXEC) if lhs < rhs else check_result(area_code, _PASSED)
        )
    else:
        area_result = check_result(area_code, _PASSED)
    return volume_result, area_result


def integrity_checks(
    mesh: Mesh3D, *, limits: IntegrityLimits | None = None, check_self_intersection: bool = True
) -> tuple[CheckResult, ...]:
    """The integrity ``CheckResult`` values of ``mesh``, in report order. ``check_mesh_integrity`` wraps them."""
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    if limits is not None and not isinstance(limits, IntegrityLimits):
        raise TypeError(f"limits must be an IntegrityLimits, not {type(limits).__name__}")
    if not isinstance(check_self_intersection, bool):
        raise TypeError("check_self_intersection must be a bool")

    indices = (
        check_result(CheckCode.VALID_INDICES, _PASSED)
        if _indices_are_valid(mesh)
        else check_result(CheckCode.VALID_INDICES, _FAILED, failure_class=_EXEC)
    )
    if mesh.face_count == 0:
        empty = check_result(CheckCode.NON_EMPTY, _FAILED, failure_class=_EXEC)
        rest = tuple(
            _not_run(code, NotRunReason.EMPTY_MESH)
            for code in (
                CheckCode.WATERTIGHT,
                CheckCode.EDGE_MANIFOLD,
                CheckCode.VERTEX_MANIFOLD,
                CheckCode.CONSISTENT_ORIENTATION,
                CheckCode.NO_DEGENERATE_FACES,
                CheckCode.NO_DUPLICATE_FACES,
                CheckCode.OUTWARD_ORIENTATION,
                CheckCode.NO_SELF_INTERSECTION,
                CheckCode.SINGLE_COMPONENT,
                CheckCode.NO_UNREFERENCED_VERTICES,
                CheckCode.VOLUME_SANITY,
                CheckCode.SURFACE_AREA_SANITY,
            )
        )
        return (indices, empty, *rest)

    report = analyze_integrity(mesh, limits=limits, check_self_intersection=check_self_intersection)
    topology = report.topology
    closed = topology.is_closed
    solid = topology.is_watertight
    wound = topology.is_consistently_oriented

    if not solid:
        outward = _not_run(CheckCode.OUTWARD_ORIENTATION, NotRunReason.NOT_CLOSED_SOLID)
    elif not wound:
        outward = _not_run(CheckCode.OUTWARD_ORIENTATION, NotRunReason.INCONSISTENT_ORIENTATION)
    else:
        outward = _verdict(CheckCode.OUTWARD_ORIENTATION, _count(report, IntegrityCode.NEGATIVE_VOLUME, IntegrityCode.ZERO_VOLUME))
    volume_result, area_result = _volume_and_area(mesh, report, solid, wound)

    return (
        indices,
        check_result(CheckCode.NON_EMPTY, _PASSED),
        _verdict(CheckCode.WATERTIGHT, 0 if closed else max(topology.boundary_edge_count, 1)),
        _verdict(CheckCode.EDGE_MANIFOLD, topology.non_manifold_edge_count),
        _verdict(CheckCode.VERTEX_MANIFOLD, _count(report, IntegrityCode.NON_MANIFOLD_VERTEX)),
        _verdict(CheckCode.CONSISTENT_ORIENTATION, topology.inconsistent_edge_count),
        _verdict(CheckCode.NO_DEGENERATE_FACES, _count(report, IntegrityCode.DEGENERATE_TRIANGLE)),
        _verdict(
            CheckCode.NO_DUPLICATE_FACES, _count(report, IntegrityCode.DUPLICATE_FACE, IntegrityCode.REVERSED_DUPLICATE_FACE)
        ),
        outward,
        _self_intersection(report, check_self_intersection),
        _verdict(CheckCode.SINGLE_COMPONENT, 1 if topology.component_count > 1 else 0, advisory=True),
        _verdict(
            CheckCode.NO_UNREFERENCED_VERTICES, _count(report, IntegrityCode.UNREFERENCED_VERTEX), advisory=True
        ),
        volume_result,
        area_result,
    )


def check_mesh_integrity(
    mesh: Mesh3D, *, limits: IntegrityLimits | None = None, check_self_intersection: bool = True
) -> VerificationReport:
    """Check whether ``mesh`` is a sound closed solid. The mesh is not changed.

    Args:
        mesh: The mesh to inspect.
        limits: Bounds for the self-intersection analysis. The default is ``IntegrityLimits()``.
        check_self_intersection: Whether to run the (costly) self-intersection analysis. If false the
            check is ``not_run``, so the report cannot be 'verified'.

    Raises:
        TypeError: If an argument has the wrong type.
    """
    return make_report(mesh, integrity_checks(mesh, limits=limits, check_self_intersection=check_self_intersection))
