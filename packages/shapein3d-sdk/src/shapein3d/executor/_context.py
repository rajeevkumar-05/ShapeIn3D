"""Internal state of one execution: kernels, limits, counters and the internal failure type."""

from dataclasses import dataclass, field

from shapein3d.contracts import ContentDigest, GeometryRef, LengthUnit, Vector3D
from shapein3d.executor.diagnostics import ExecutionCode
from shapein3d.executor.limits import ExecutionLimits, ExecutionSettings
from shapein3d.executor.resolver import GeometryResolver
from shapein3d.geometry import GeometryKernel, KernelCapability, KernelInfo, Mesh3D


class Failure(Exception):
    """An internal, expected failure of one step. Becomes an ``ExecutionDiagnostic``."""

    def __init__(self, code: ExecutionCode, *, cause: str | None = None, limit: str | None = None) -> None:
        super().__init__(code.value)
        self.code = code
        self.cause = cause
        self.limit = limit


@dataclass(frozen=True)
class Outcome:
    """What a step handler produced."""

    mesh: Mesh3D
    kernel: KernelInfo | None = None
    operation: str | None = None
    geometry: GeometryRef | None = None
    resolved_digest: ContentDigest | None = None
    offset: Vector3D | None = None


@dataclass
class Run:
    """The kernels, limits and counters of one execution."""

    kernels: tuple[tuple[KernelInfo, GeometryKernel], ...]
    resolver: GeometryResolver | None
    unit: LengthUnit
    settings: ExecutionSettings
    limits: ExecutionLimits
    vertices: int = 0
    faces: int = 0
    work: int = 0
    used: dict[str, KernelInfo] = field(default_factory=dict)

    def kernel_for(self, capability: KernelCapability) -> tuple[KernelInfo, GeometryKernel] | None:
        """The first supplied kernel that declares ``capability``."""
        return next(((info, kernel) for info, kernel in self.kernels if info.supports(capability)), None)

    def require_kernel(self, capability: KernelCapability) -> tuple[KernelInfo, GeometryKernel]:
        found = self.kernel_for(capability)
        if found is None:
            raise Failure(ExecutionCode.KERNEL_UNAVAILABLE)
        self.used[found[0].kernel_id] = found[0]
        return found

    def check_size(self, vertices: int, faces: int, work: int = 0) -> None:
        """Raise ``resource_limit_exceeded`` if a mesh of this size, or this work, would exceed a limit."""
        limits = self.limits
        for name, value, bound in (
            ("max_vertices_per_step", vertices, limits.max_vertices_per_step),
            ("max_faces_per_step", faces, limits.max_faces_per_step),
            ("max_total_vertices", self.vertices + vertices, limits.max_total_vertices),
            ("max_total_faces", self.faces + faces, limits.max_total_faces),
            ("max_total_work", self.work + work, limits.max_total_work),
        ):
            if value > bound:
                raise Failure(ExecutionCode.RESOURCE_LIMIT_EXCEEDED, limit=name)

    def commit(self, mesh: Mesh3D, work: int) -> None:
        """Count a finished step's mesh and the work it took."""
        self.vertices += mesh.vertex_count
        self.faces += mesh.face_count
        self.work += work
