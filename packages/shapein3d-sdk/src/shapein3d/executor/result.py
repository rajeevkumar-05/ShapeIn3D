"""The result of executing a plan: output meshes, provenance and diagnostics.

``ExecutionResult`` is all or nothing. A successful execution has ``outputs`` and ``provenance`` and no
diagnostics. A failed one has diagnostics and neither: no mesh of a step that finished before the failure
is returned. ``raise_for_errors`` turns a failure into ``PlanExecutionError``.

Provenance
----------
``ExecutionProvenance`` records what produced the outputs: the plan's digest, ``compiler_version``,
``ir_version``, the unit, the settings, the ``KernelInfo`` (id and version) of every kernel that ran, and one
``StepRecord`` per step with its operation, input step indices, the kernel it used, its vertex and face
counts, for a placement the translation it computed (``offset``) and, for a resolved reference, the
reference and the digest of the mesh the resolver returned. Each
output carries the digest of its mesh (``shapein3d.geometry.mesh_digest``). The same plan, kernels,
resolved geometry and settings give an identical result, so identical digests. Nothing in the result
depends on time, a path or a process.
"""

from typing import Self

from pydantic import Field, model_validator

from shapein3d.contracts import ContentDigest, ContractModel, GeometryRef, GeometryRepresentation, LengthUnit, Vector3D
from shapein3d.executor.diagnostics import ExecutionDiagnostic, PlanExecutionError
from shapein3d.executor.limits import ExecutionSettings
from shapein3d.geometry import KernelInfo, Mesh3D

EXECUTOR_VERSION = "1"
"""Version of the executor's behaviour: it changes whenever the same plan could execute to different meshes."""


class StepRecord(ContractModel):
    """What one step did."""

    index: int = Field(strict=True, ge=0, description="The step's index in the plan.")
    node_id: str = Field(description="The node the step executed.")
    op: str = Field(description="The operation, for example 'box' or 'boolean'.")
    operation: str | None = Field(default=None, description="For a Boolean, 'union', 'difference' or 'intersection'.")
    inputs: tuple[int, ...] = Field(default=(), description="Indices of the steps whose results it consumed, in order.")
    kernel_id: str | None = Field(default=None, description="The kernel that ran it, or None for built-in tessellation and resolution.")
    vertex_count: int = Field(strict=True, ge=0, description="Vertices of the step's result.")
    face_count: int = Field(strict=True, ge=0, description="Faces of the step's result.")
    geometry: GeometryRef | None = Field(default=None, description="For a geometry_ref step, the reference that was resolved.")
    resolved_digest: ContentDigest | None = Field(default=None, description="For a geometry_ref step, the digest of the resolved mesh.")
    offset: Vector3D | None = Field(default=None, description="For a place step, the translation it applied, in the plan's unit.")


class ExecutionProvenance(ContractModel):
    """What produced the outputs. See the module documentation."""

    executor_version: str = Field(description="EXECUTOR_VERSION.")
    plan_digest: ContentDigest = Field(description="The digest of the executed plan.")
    compiler_version: str = Field(description="The compiler version of the plan.")
    ir_version: int = Field(strict=True, description="The IR version of the plan.")
    unit: LengthUnit = Field(description="The unit of every mesh.")
    settings: ExecutionSettings = Field(description="The settings the plan was executed with.")
    kernels: tuple[KernelInfo, ...] = Field(default=(), description="Every kernel that ran, sorted by kernel_id.")
    steps: tuple[StepRecord, ...] = Field(description="One record per step, in plan order.")


class ExecutionOutput(ContractModel):
    """One named result of the plan."""

    name: str = Field(description="The output's name in the plan.")
    node_id: str = Field(description="The node it selects.")
    step: int = Field(strict=True, ge=0, description="The step that produced it.")
    representation: GeometryRepresentation = Field(description="The representation the plan declares for it.")
    mesh: Mesh3D = Field(description="The mesh, in the plan's unit.")
    digest: ContentDigest = Field(description="SHA-256 of the canonical encoding of the mesh.")


class ExecutionResult(ContractModel):
    """The outcome of ``execute_plan``. See the module documentation."""

    outputs: tuple[ExecutionOutput, ...] = Field(default=(), description="The outputs, sorted by name. Empty on failure.")
    provenance: ExecutionProvenance | None = Field(default=None, description="What produced the outputs. None on failure.")
    diagnostics: tuple[ExecutionDiagnostic, ...] = Field(default=(), description="Why execution failed. Empty on success.")

    @model_validator(mode="after")
    def _all_or_nothing(self) -> Self:
        if self.diagnostics:
            if self.outputs or self.provenance is not None:
                raise ValueError("a failed execution has no outputs and no provenance")
        elif not self.outputs or self.provenance is None:
            raise ValueError("a successful execution has outputs and provenance")
        return self

    @property
    def ok(self) -> bool:
        """Whether the execution succeeded."""
        return not self.diagnostics

    def output(self, name: str) -> ExecutionOutput | None:
        """The output called ``name``, or None."""
        return next((o for o in self.outputs if o.name == name), None)

    def raise_for_errors(self) -> Self:
        """Return the result if it succeeded.

        Raises:
            PlanExecutionError: With the diagnostics, if it failed.
        """
        if self.diagnostics:
            raise PlanExecutionError(self.diagnostics)
        return self
