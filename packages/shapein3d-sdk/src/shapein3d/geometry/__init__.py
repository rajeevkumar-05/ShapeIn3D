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
- ``GeometryKernel`` and the per-operation protocols: how an engine describes
  itself (``KernelInfo``, ``KernelCapability``) and what it can do.
- The request and result contracts in ``operations`` and the guarded calls
  ``apply_mesh_transform``, ``apply_mesh_boolean``, ``apply_mesh_simplification``
  and ``apply_mesh_repair``.
- ``GeometryKernelError`` and ``GeometryKernelErrorCode``: the safe failures.

No kernel is part of this package, and nothing here computes a Boolean, simplifies or
repairs a mesh, reads a file or imports a geometry library. The optional adapter in
``shapein3d.geometry.adapters`` implements the protocols with third-party engines; an
application can supply its own. The integrity analyses are pure Python. The package depends only on ``shapein3d.core``,
``shapein3d.contracts`` and the standard library (plus Pydantic through the
contracts), and it is synchronous. See each module for the rules.
"""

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
from shapein3d.geometry.measure import mesh_signed_volume, mesh_volume_sign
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
    MeshRepairRequest,
    MeshRepairResult,
    MeshSimplificationRequest,
    MeshTransformRequest,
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
    "GeometryKernel",
    "GeometryKernelError",
    "GeometryKernelErrorCode",
    "IndeterminateReason",
    "IntegrityCode",
    "IntegrityIssue",
    "IntegrityLevel",
    "IntegrityLimits",
    "IntegrityReport",
    "IntegritySeverity",
    "KernelCapability",
    "KernelInfo",
    "Mesh3D",
    "MeshBooleanKernel",
    "MeshBooleanOperation",
    "MeshBooleanRequest",
    "MeshIssue",
    "MeshIssueCode",
    "MeshRepairAction",
    "MeshRepairKernel",
    "MeshRepairRequest",
    "MeshRepairResult",
    "MeshSimplificationKernel",
    "MeshSimplificationRequest",
    "MeshTopology",
    "MeshTransformKernel",
    "MeshTransformRequest",
    "MeshValidationReport",
    "MeshVertex",
    "OperationReadinessReport",
    "RESERVED_CAPABILITIES",
    "ReadinessProfile",
    "ReadinessRequirement",
    "ReadinessStatus",
    "RequirementResult",
    "RequirementStatus",
    "SelfIntersectionAnalysis",
    "TolerancePolicy",
    "TriangleFace",
    "analyze_integrity",
    "analyze_self_intersections",
    "analyze_topology",
    "apply_mesh_boolean",
    "apply_mesh_repair",
    "apply_mesh_simplification",
    "apply_mesh_transform",
    "check_operation_readiness",
    "mesh_signed_volume",
    "mesh_volume_sign",
    "non_manifold_vertices",
    "validate_against_metadata",
    "validate_mesh",
]
