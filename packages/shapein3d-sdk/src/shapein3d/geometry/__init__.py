"""Geometry: the SDK's mesh representation and the protocols that geometry kernels implement.

This package defines what geometry *is* to the SDK and how an engine plugs in. It
does not contain an engine.

- ``Mesh3D``, ``TriangleFace`` and ``MeshVertex``: an immutable, dependency-free
  triangle mesh with an explicit unit and coordinate convention.
- ``validate_mesh`` and ``validate_against_metadata``: reported, never repaired,
  quality checks. ``analyze_topology`` and ``MeshTopology``: how faces connect.
- ``analyze_integrity``, ``check_operation_readiness`` and ``analyze_self_intersections``:
  structural, topological and geometric findings, and whether a mesh suits an operation
  (see ``shapein3d.geometry.integrity``). ``mesh_signed_volume``: a volume the SDK computes itself.
- ``analyze_interference`` and ``locate_point`` (``shapein3d.geometry.interference``): exact interference
  between two meshes (separate, touching, intersecting, contains, contained or indeterminate) and exact
  point-in-solid location, under deterministic ``InterferenceLimits``.
- ``minimum_distance`` and ``ClearanceSession`` (``shapein3d.geometry.distance``): the exact minimum distance between
  the surfaces of two meshes as squared-distance bounds (``DistanceAnalysis``), under deterministic ``ClearanceLimits``.
- ``GeometryKernel`` and the per-operation protocols: how an engine describes
  itself (``KernelInfo``, ``KernelCapability``) and what it can do.
- The request and result contracts in ``operations`` and the guarded calls
  ``apply_mesh_transform``, ``apply_mesh_boolean``, ``apply_mesh_simplification``
  and ``apply_mesh_repair``.
- ``GeometryKernelError`` and ``GeometryKernelErrorCode``: the safe failures.
- Mesh simplification (``shapein3d.geometry.simplification``): ``QuadricSimplificationKernel``,
  the SDK's one built-in kernel (pure Python), ``run_mesh_simplification``, which validates and
  assesses the output of any simplification kernel, and the independent quality measurements
  ``assess_simplification`` and ``measure_surface_deviation``.
- Mesh repair (``shapein3d.geometry.repair``): ``DeterministicRepairKernel``, a pure-Python,
  coordinate-preserving repair kernel, ``assess_mesh_repair``, a preview that changes nothing, and
  ``run_mesh_repair``, which audits, validates and compares the output of any repair kernel.

- Primitives and transforms (``shapein3d.geometry.primitives``, ``transform_kernel``, ``digest``):
  ``tessellate_box``, ``tessellate_sphere``, ``tessellate_cylinder``, ``tessellate_cone`` and ``tessellate_tube`` with an explicit
  ``TessellationSettings``, ``DeterministicTransformKernel`` (pure-Python ``mesh_transform``) and
  ``mesh_digest``, a SHA-256 over a canonical mesh encoding.

- Measurements, units and readers (``measurements``, ``units``, ``merge``, ``formats``): ``measure_mesh`` returns
  ``MeshMeasurements`` (area, volume, centroid, extents), ``convert_mesh_unit`` is the one explicit unit
  conversion, ``merge_meshes`` combines components, and ``read_stl``, ``read_obj``, ``read_ply`` and ``read_mesh``
  parse untrusted bytes under ``MeshReadLimits`` and fail with ``MeshReadError`` and a stable ``MeshReadErrorCode``.

Apart from ``QuadricSimplificationKernel`` and ``DeterministicRepairKernel``, no kernel is part of
this package, and nothing here computes a Boolean, opens a file (the readers take bytes) or imports a geometry library.
Nothing repairs a mesh unless a repair action is explicitly requested. The optional
adapter in ``shapein3d.geometry.adapters`` implements the protocols with third-party engines; an
application can supply its own. The integrity analyses, the simplification and the repair are pure Python.
The package depends only on ``shapein3d.core``, ``shapein3d.contracts`` and the standard library
(plus Pydantic through the contracts), and it is synchronous. See each module for the rules.
"""

from shapein3d.geometry.digest import canonical_mesh_bytes, mesh_digest
from shapein3d.geometry.primitives import (
    MAX_CYLINDER_SEGMENTS,
    MAX_SPHERE_RINGS,
    MAX_SPHERE_SECTORS,
    TessellationSettings,
    box_size,
    cone_size,
    cylinder_size,
    sphere_size,
    tessellate_box,
    tessellate_cone,
    tessellate_cylinder,
    tessellate_sphere,
    tessellate_tube,
    tube_size,
)
from shapein3d.geometry.transform_kernel import DeterministicTransformKernel
from shapein3d.geometry.errors import GeometryKernelError, GeometryKernelErrorCode
from shapein3d.geometry.integrity import (
    IntegrityCode,
    IntegrityIssue,
    IntegrityLevel,
    IntegrityReport,
    IntegritySeverity,
    OperationReadinessReport,
    ReadinessProfile,
    ReadinessRequirement,
    ReadinessStatus,
    RequirementResult,
    RequirementStatus,
    TolerancePolicy,
    analyze_integrity,
    check_operation_readiness,
    non_manifold_vertices,
)
from shapein3d.geometry.intersections import (
    AnalysisStatus,
    IndeterminateReason,
    IntegrityLimits,
    SelfIntersectionAnalysis,
    analyze_self_intersections,
)
from shapein3d.geometry.interference import (
    INTERFERING_KINDS,
    SOLID_REQUIREMENTS,
    InterferenceAnalysis,
    InterferenceKind,
    InterferenceLimits,
    InterferenceReason,
    InterferenceSession,
    PointLocation,
    analyze_interference,
    locate_point,
)
from shapein3d.geometry.distance import ClearanceLimits, ClearanceSession, DistanceAnalysis, minimum_distance
from shapein3d.geometry.formats import (
    MeshFileFormat,
    MeshReadError,
    MeshReadErrorCode,
    MeshReadLimits,
    read_mesh,
    read_obj,
    read_ply,
    read_stl,
)
from shapein3d.geometry.measure import mesh_signed_volume, mesh_volume_sign
from shapein3d.geometry.measurements import MeshMeasurements, measure_mesh
from shapein3d.geometry.merge import merge_meshes
from shapein3d.geometry.units import (
    MILLIMETRES_PER_UNIT,
    convert_length,
    convert_mesh_unit,
    unit_factor,
    values_close,
)
from shapein3d.geometry.kernel import (
    RESERVED_CAPABILITIES,
    GeometryKernel,
    KernelCapability,
    KernelInfo,
    MeshBooleanKernel,
    MeshRepairKernel,
    MeshSimplificationKernel,
    MeshTransformKernel,
    apply_mesh_boolean,
    apply_mesh_repair,
    apply_mesh_simplification,
    apply_mesh_transform,
)
from shapein3d.geometry.mesh import COORDINATE_CONVENTION, Mesh3D, MeshVertex, TriangleFace
from shapein3d.geometry.operations import (
    MeshBooleanOperation,
    MeshBooleanRequest,
    MeshRepairAction,
    MeshRepairChanges,
    MeshRepairRequest,
    MeshRepairResult,
    MeshSimplificationRequest,
    MeshTransformRequest,
    RepairActionReport,
    RepairSkip,
    RepairSkipReason,
    SimplificationAlgorithm,
)
from shapein3d.geometry.repair import (
    DeterministicRepairKernel,
    MeshRepairAssessment,
    MeshRepairOutcome,
    MeshRepairVerificationPolicy,
    RepairActionAssessment,
    RepairActionStatus,
    RepairCheck,
    RepairRefusal,
    RepairSafety,
    RepairWarning,
    assess_mesh_repair,
    run_mesh_repair,
)
from shapein3d.geometry.simplification import (
    MeshSimplificationResult,
    QuadricSimplificationKernel,
    SimplificationConstraint,
    SimplificationConstraintResult,
    SimplificationQualityPolicy,
    SimplificationQualityReport,
    SurfaceDeviation,
    assess_simplification,
    measure_surface_deviation,
    run_mesh_simplification,
)
from shapein3d.geometry.topology import MeshTopology, analyze_topology
from shapein3d.geometry.validation import (
    MeshIssue,
    MeshIssueCode,
    MeshValidationReport,
    validate_against_metadata,
    validate_mesh,
)

__all__ = [
    "AnalysisStatus",
    "COORDINATE_CONVENTION",
    "ClearanceLimits",
    "ClearanceSession",
    "DeterministicRepairKernel",
    "DeterministicTransformKernel",
    "DistanceAnalysis",
    "GeometryKernel",
    "GeometryKernelError",
    "GeometryKernelErrorCode",
    "INTERFERING_KINDS",
    "IndeterminateReason",
    "IntegrityCode",
    "IntegrityIssue",
    "IntegrityLevel",
    "IntegrityLimits",
    "IntegrityReport",
    "IntegritySeverity",
    "InterferenceAnalysis",
    "InterferenceKind",
    "InterferenceLimits",
    "InterferenceReason",
    "InterferenceSession",
    "KernelCapability",
    "KernelInfo",
    "MAX_CYLINDER_SEGMENTS",
    "MAX_SPHERE_RINGS",
    "MAX_SPHERE_SECTORS",
    "MILLIMETRES_PER_UNIT",
    "Mesh3D",
    "MeshBooleanKernel",
    "MeshBooleanOperation",
    "MeshBooleanRequest",
    "MeshFileFormat",
    "MeshIssue",
    "MeshIssueCode",
    "MeshMeasurements",
    "MeshReadError",
    "MeshReadErrorCode",
    "MeshReadLimits",
    "MeshRepairAction",
    "MeshRepairAssessment",
    "MeshRepairChanges",
    "MeshRepairKernel",
    "MeshRepairOutcome",
    "MeshRepairRequest",
    "MeshRepairResult",
    "MeshRepairVerificationPolicy",
    "MeshSimplificationKernel",
    "MeshSimplificationRequest",
    "MeshSimplificationResult",
    "MeshTopology",
    "MeshTransformKernel",
    "MeshTransformRequest",
    "MeshValidationReport",
    "MeshVertex",
    "OperationReadinessReport",
    "PointLocation",
    "QuadricSimplificationKernel",
    "RESERVED_CAPABILITIES",
    "ReadinessProfile",
    "ReadinessRequirement",
    "ReadinessStatus",
    "RepairActionAssessment",
    "RepairActionReport",
    "RepairActionStatus",
    "RepairCheck",
    "RepairRefusal",
    "RepairSafety",
    "RepairSkip",
    "RepairSkipReason",
    "RepairWarning",
    "RequirementResult",
    "RequirementStatus",
    "SOLID_REQUIREMENTS",
    "SelfIntersectionAnalysis",
    "SimplificationAlgorithm",
    "SimplificationConstraint",
    "SimplificationConstraintResult",
    "SimplificationQualityPolicy",
    "SimplificationQualityReport",
    "SurfaceDeviation",
    "TessellationSettings",
    "TolerancePolicy",
    "TriangleFace",
    "analyze_integrity",
    "analyze_interference",
    "analyze_self_intersections",
    "analyze_topology",
    "apply_mesh_boolean",
    "apply_mesh_repair",
    "apply_mesh_simplification",
    "apply_mesh_transform",
    "assess_mesh_repair",
    "assess_simplification",
    "box_size",
    "canonical_mesh_bytes",
    "check_operation_readiness",
    "cone_size",
    "convert_length",
    "convert_mesh_unit",
    "cylinder_size",
    "locate_point",
    "measure_mesh",
    "measure_surface_deviation",
    "merge_meshes",
    "mesh_digest",
    "mesh_signed_volume",
    "mesh_volume_sign",
    "minimum_distance",
    "non_manifold_vertices",
    "read_mesh",
    "read_obj",
    "read_ply",
    "read_stl",
    "run_mesh_repair",
    "run_mesh_simplification",
    "sphere_size",
    "tessellate_box",
    "tessellate_cone",
    "tessellate_cylinder",
    "tessellate_sphere",
    "tessellate_tube",
    "tube_size",
    "unit_factor",
    "validate_against_metadata",
    "validate_mesh",
    "values_close",
]
