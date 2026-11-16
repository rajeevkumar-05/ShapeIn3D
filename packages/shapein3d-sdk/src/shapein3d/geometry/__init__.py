"""Geometry: the SDK's mesh representation and the protocols that geometry kernels implement.

This package defines what geometry *is* to the SDK and how an engine plugs in. It
does not contain an engine.

- ``Mesh3D``, ``TriangleFace`` and ``MeshVertex``: an immutable, dependency-free
  triangle mesh with an explicit unit and coordinate convention.
- ``validate_mesh`` and ``validate_against_metadata``: reported, never repaired,
  quality checks. ``analyze_topology`` and ``MeshTopology``: how faces connect.
- ``GeometryKernel`` and the per-operation protocols: how an engine describes
  itself (``KernelInfo``, ``KernelCapability``) and what it can do.
- The request and result contracts in ``operations`` and the guarded calls
  ``apply_mesh_transform``, ``apply_mesh_boolean``, ``apply_mesh_simplification``
  and ``apply_mesh_repair``.
- ``GeometryKernelError`` and ``GeometryKernelErrorCode``: the safe failures.

No kernel ships with the SDK, so nothing here computes a Boolean, simplifies or
repairs a mesh, reads a file or imports a geometry library. An adapter for a
third-party library implements the protocols and is supplied by an application or
a later task. The package depends only on ``shapein3d.core``,
``shapein3d.contracts`` and the standard library (plus Pydantic through the
contracts), and it is synchronous. See each module for the rules.
"""

from shapein3d.geometry.errors import GeometryKernelError, GeometryKernelErrorCode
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
    "COORDINATE_CONVENTION",
    "GeometryKernel",
    "GeometryKernelError",
    "GeometryKernelErrorCode",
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
    "RESERVED_CAPABILITIES",
    "TriangleFace",
    "analyze_topology",
    "apply_mesh_boolean",
    "apply_mesh_repair",
    "apply_mesh_simplification",
    "apply_mesh_transform",
    "validate_against_metadata",
    "validate_mesh",
]
