"""``run_mesh_simplification``: simplify through any kernel, then validate and assess the result.

``apply_mesh_simplification`` (in ``shapein3d.geometry.kernel``) is the guarded call: it checks the
capability, maps failures and checks the cheap postconditions. ``run_mesh_simplification`` builds
on it for callers who want a result they can rely on:

1. it rejects a request and policy that contradict each other, before the kernel runs
   (``ValueError``);
2. it calls the kernel once, through ``apply_mesh_simplification``;
3. it assesses the output with ``assess_simplification``, using only SDK code;
4. it raises ``GeometryKernelError`` if a constraint is violated (``invalid_kernel_result``) or
   could not be verified within its limits (``resource_limit_exceeded``), with a fixed hint naming
   the constraint. A result that fails is never returned;
5. it returns a ``MeshSimplificationResult``: the mesh, the kernel's identity, the parameters, the
   policy, the digests of the input and output and the quality report.

Nothing is repaired, welded or dropped, and the input mesh is never changed. The result holds no
time stamps or timings, so the same request, kernel and policy give an equal result.
"""

from types import MappingProxyType

from pydantic import Field

from shapein3d.contracts import ContentDigest, ContractModel
from shapein3d.geometry.errors import GeometryKernelError, GeometryKernelErrorCode
from shapein3d.geometry.integrity import RequirementStatus
from shapein3d.geometry.kernel import KernelInfo, MeshSimplificationKernel, apply_mesh_simplification
from shapein3d.geometry.mesh import Mesh3D
from shapein3d.geometry.operations import MeshSimplificationRequest, SimplificationAlgorithm
from shapein3d.geometry.simplification.quality import (
    SimplificationConstraint,
    SimplificationQualityPolicy,
    SimplificationQualityReport,
    assess_simplification,
    check_policy_compatibility,
    mesh_digest,
)

_C = SimplificationConstraint
VIOLATION_HINTS = MappingProxyType(
    {
        _C.OUTPUT_STRUCTURE: "The simplified mesh failed the structural checks.",
        _C.TOPOLOGY_PRESERVED: "The simplified mesh does not have the topology of the input.",
        _C.BOUNDARY_PRESERVED: "The simplified mesh does not keep the boundary of the input.",
        _C.FEATURES_PRESERVED: "The simplified mesh does not keep the feature edges of the input.",
        _C.MAX_ERROR: "The measured surface deviation exceeds the requested max_error.",
        _C.TARGET_FACE_COUNT: "The simplified mesh has more faces than the target.",
        _C.MAX_SURFACE_DEVIATION: "The measured surface deviation exceeds the allowed maximum.",
        _C.MAX_RELATIVE_SURFACE_DEVIATION: "The measured relative surface deviation exceeds the allowed maximum.",
        _C.MAX_RELATIVE_VOLUME_CHANGE: "The volume of the simplified mesh changed more than allowed.",
        _C.NO_SELF_CROSSING: "The simplified mesh has crossing or overlapping triangles.",
    }
)
"""Fixed hint for a violated constraint. None contains request data."""

UNVERIFIED_HINT = "A required quality measurement reached its limits before it could be completed."


class SimplificationParameters(ContractModel):
    """The settings of a ``MeshSimplificationRequest`` without its mesh, for the record."""

    target_face_count: int | None = Field(default=None, description="As requested.")
    target_reduction_ratio: float | None = Field(default=None, description="As requested.")
    max_error: float | None = Field(default=None, description="As requested.")
    algorithm: SimplificationAlgorithm = Field(description="As requested.")
    preserve_boundary: bool = Field(description="As requested.")
    feature_angle_degrees: float | None = Field(default=None, description="As requested.")
    preserve_topology: bool = Field(description="As requested.")

    @classmethod
    def from_request(cls, request: MeshSimplificationRequest) -> "SimplificationParameters":
        """Copy the settings of ``request``."""
        return cls(**request.model_dump(exclude={"mesh"}))


class MeshSimplificationResult(ContractModel):
    """A simplified mesh that passed every applicable check, with how it was made and measured."""

    mesh: Mesh3D = Field(description="The simplified mesh, in the input's unit and convention.")
    kernel: KernelInfo = Field(description="The kernel that produced it.")
    parameters: SimplificationParameters = Field(description="The request's settings.")
    policy: SimplificationQualityPolicy = Field(description="The quality policy it was checked against.")
    input_digest: ContentDigest = Field(description="mesh_digest of the input mesh.")
    output_digest: ContentDigest = Field(description="mesh_digest of the simplified mesh.")
    quality: SimplificationQualityReport = Field(description="Measurements and constraint results.")


def run_mesh_simplification(
    kernel: MeshSimplificationKernel,
    request: MeshSimplificationRequest,
    *,
    policy: SimplificationQualityPolicy | None = None,
) -> MeshSimplificationResult:
    """Simplify ``request.mesh`` with ``kernel`` and return it only if it passes. See the module documentation.

    Args:
        kernel: Any kernel that declares ``mesh_simplification``.
        request: What to simplify and how.
        policy: What to measure and which thresholds to enforce. The default measures the surface
            deviation and enforces only the request's own constraints.

    Raises:
        GeometryKernelError: From the kernel (see ``apply_mesh_simplification``), or
            ``invalid_kernel_result`` when a constraint is violated, or ``resource_limit_exceeded`` when a
            required measurement did not finish.
        TypeError: If an argument has the wrong type.
        ValueError: If the request and policy contradict each other.
    """
    policy = SimplificationQualityPolicy() if policy is None else policy
    check_policy_compatibility(request, policy)
    simplified = apply_mesh_simplification(kernel, request)
    quality = assess_simplification(request, simplified, policy=policy)
    for result in quality.constraints:
        if result.status == RequirementStatus.VIOLATED:
            raise GeometryKernelError(GeometryKernelErrorCode.INVALID_KERNEL_RESULT, hint=VIOLATION_HINTS[result.constraint])
    if quality.unverified:
        raise GeometryKernelError(GeometryKernelErrorCode.RESOURCE_LIMIT_EXCEEDED, hint=UNVERIFIED_HINT)
    return MeshSimplificationResult(
        mesh=simplified,
        kernel=kernel.info,
        parameters=SimplificationParameters.from_request(request),
        policy=policy,
        input_digest=mesh_digest(request.mesh),
        output_digest=mesh_digest(simplified),
        quality=quality,
    )
