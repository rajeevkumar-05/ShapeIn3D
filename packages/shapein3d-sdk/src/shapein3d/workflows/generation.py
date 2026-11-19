"""The geometry generation workflow: compile, execute, verify, optionally verify the assembly, and export.

``GeometryGenerationWorkflow.run`` joins functions that already exist and adds no geometry logic:

1. ``shapein3d.compiler.compile_geometry`` turns a document (JSON text, a mapping or a ``GeometryDocument``)
   into an ``ExecutionPlan``.
2. ``shapein3d.executor.execute_plan`` runs the plan with the kernels and the resolver the application
   supplied. It produces one mesh per named plan output.
3. ``shapein3d.verification.verify_mesh`` verifies **every** output. An output named in ``specs`` is also
   checked against its ``VerificationSpec`` (the mapping is by output name). Every output must be
   ``verified``: a ``failed`` or an ``incomplete`` report (a check that did not run) stops the workflow.
   Nothing but the computed mesh is given to verification, so no review decision can mark anything verified.
4. Only when ``assembly`` (an ``AssemblySpec``) is given: ``shapein3d.verification.verify_assembly`` checks
   the verified outputs, as named components, for interference. Its report is ``GenerationResult.assembly``.
   By default a ``failed`` report (interference, or touching under ``touching_is_failure``) stops the run
   with ``assembly_interference_failed`` and an ``incomplete`` one (an indeterminate or unanalysed pair) with
   ``assembly_verification_incomplete``, before anything is exported. A plan with a single output has no pair:
   the (empty) report is kept and nothing is blocked. With ``assembly_blocks_export=False`` the report is kept
   and the run continues to export. Without ``assembly`` this step does not exist. With ``AssemblySpec.clearance``
   the same call also checks each pair's exact minimum distance against the required clearance. A report with a
   failed interference check stops with ``assembly_interference_failed``, else one with a failed clearance check with
   ``assembly_clearance_failed``, else an incomplete one (an undetermined clearance included) with
   ``assembly_verification_incomplete``.
5. When ``export_format`` is set, ``shapein3d.exporters.export_mesh`` encodes every output. Only after all
   outputs are encoded are the bytes given to the application's sinks, one ``ExportSink`` per output from
   ``sink_factory``.

The workflow is synchronous, holds no state between calls, reads no file and uses no network. Compilation,
execution, verification and export problems are returned in a ``GenerationResult`` with a ``failure`` (the
stage, a stable code, a fixed message and the output concerned) and the diagnostics of the stage that failed;
they are not raised. A failure before the export stage produces no bytes and calls no sink. If a sink itself
fails during the last step, the SDK cannot undo what earlier sinks received: ``exports`` then lists the outputs
that were written. Programming errors (wrong argument types) raise ``TypeError``.

Provenance: ``plan`` and ``execution.provenance`` identify what produced the meshes; each ``GeneratedOutput``
carries the mesh digest, its ``VerificationReport`` and, if exported, the bytes with their ``ExportResult``.
The same document, kernels, resolved geometry and options give an identical result.
"""

from collections.abc import Callable, Iterable, Mapping
from enum import StrEnum
from types import MappingProxyType

from pydantic import Field

from shapein3d.compiler import CompilationResult, CompilerDiagnostic, CompilerLimits, ExecutionPlan, compile_geometry
from shapein3d.contracts import ContentDigest, ContractModel, ExportFormat
from shapein3d.executor import ExecutionLimits, ExecutionResult, ExecutionSettings, GeometryResolver, execute_plan
from shapein3d.exporters import (
    ExportedMesh,
    ExportLimits,
    ExportOptions,
    ExportSink,
    MeshExportError,
    MeshExportErrorCode,
    export_mesh,
)
from shapein3d.geometry import GeometryKernel, IntegrityLimits
from shapein3d.verification import (
    AssemblySpec,
    AssemblyVerificationReport,
    VerificationOutcome,
    VerificationReport,
    VerificationSpec,
    verify_assembly,
    verify_mesh,
)


class GenerationStage(StrEnum):
    """The step of the workflow that failed."""

    COMPILE = "compile"
    EXECUTE = "execute"
    VERIFY = "verify"
    EXPORT = "export"


class GenerationFailureCode(StrEnum):
    """Why the workflow stopped. The values are stable identifiers."""

    COMPILATION_FAILED = "compilation_failed"
    EXECUTION_FAILED = "execution_failed"
    UNKNOWN_SPEC_OUTPUT = "unknown_spec_output"
    VERIFICATION_FAILED = "verification_failed"
    VERIFICATION_INCOMPLETE = "verification_incomplete"
    ASSEMBLY_INTERFERENCE_FAILED = "assembly_interference_failed"
    ASSEMBLY_CLEARANCE_FAILED = "assembly_clearance_failed"
    ASSEMBLY_VERIFICATION_INCOMPLETE = "assembly_verification_incomplete"
    EXPORT_FAILED = "export_failed"


_MESSAGES = MappingProxyType(
    {
        GenerationFailureCode.COMPILATION_FAILED: "The geometry document did not compile; see the compiler diagnostics.",
        GenerationFailureCode.EXECUTION_FAILED: "The plan did not execute; see the execution diagnostics.",
        GenerationFailureCode.UNKNOWN_SPEC_OUTPUT: "A verification specification names an output that the plan does not have.",
        GenerationFailureCode.VERIFICATION_FAILED: "An output failed verification; nothing was exported.",
        GenerationFailureCode.VERIFICATION_INCOMPLETE: "An output could not be fully verified; nothing was exported.",
        GenerationFailureCode.ASSEMBLY_INTERFERENCE_FAILED: "Assembly components interfere; nothing was exported. See the assembly report.",
        GenerationFailureCode.ASSEMBLY_VERIFICATION_INCOMPLETE: (
            "Assembly interference could not be verified for every pair; nothing was exported. See the assembly report."
        ),
        GenerationFailureCode.ASSEMBLY_CLEARANCE_FAILED: (
            "Assembly components are closer than the required clearance; nothing was exported. See the assembly report."
        ),
        GenerationFailureCode.EXPORT_FAILED: "An output could not be exported; see export_code.",
    }
)
"""Fixed message for each code. None of them contains a value from the input."""


class GenerationFailure(ContractModel):
    """Why a run stopped."""

    stage: GenerationStage = Field(description="The stage that failed.")
    code: GenerationFailureCode = Field(description="Which failure it is.")
    message: str = Field(description="Fixed text for the code.")
    output: str | None = Field(default=None, description="The plan output concerned, when there is one.")
    export_code: MeshExportErrorCode | None = Field(default=None, description="For an export failure, the exporter's code.")


class GeneratedOutput(ContractModel):
    """One plan output with its verification and, when requested, its exported bytes."""

    name: str = Field(description="The output's name in the plan.")
    mesh_digest: ContentDigest = Field(description="SHA-256 of the canonical encoding of the output's mesh.")
    verification: VerificationReport = Field(description="The report for this output.")
    export: ExportedMesh | None = Field(default=None, description="The encoded output, when an export format was requested.")


class GenerationResult(ContractModel):
    """The outcome of ``GeometryGenerationWorkflow.run``. See the module documentation."""

    failure: GenerationFailure | None = Field(default=None, description="Why the run stopped. None on success.")
    plan: ExecutionPlan | None = Field(default=None, description="The compiled plan, when compilation succeeded.")
    compiler_diagnostics: tuple[CompilerDiagnostic, ...] = Field(default=(), description="Compiler errors and warnings.")
    execution: ExecutionResult | None = Field(default=None, description="The execution, when it ran (its diagnostics say why it failed).")
    outputs: tuple[GeneratedOutput, ...] = Field(
        default=(), description="Verified outputs, sorted by name. On a verification failure: every output with its report, none exported."
    )
    assembly: AssemblyVerificationReport | None = Field(
        default=None, description="The assembly interference report, when an AssemblySpec was given and the outputs were verified."
    )

    @property
    def ok(self) -> bool:
        """Whether every stage succeeded."""
        return self.failure is None

    def output(self, name: str) -> GeneratedOutput | None:
        """The output called ``name``, or None."""
        return next((o for o in self.outputs if o.name == name), None)


def _fail(
    stage: GenerationStage, code: GenerationFailureCode, output: str | None = None, export_code: MeshExportErrorCode | None = None
) -> GenerationFailure:
    return GenerationFailure(stage=stage, code=code, message=_MESSAGES[code], output=output, export_code=export_code)


class GeometryGenerationWorkflow:
    """Generate verified geometry from a document. The constructor only checks types; nothing is called.

    Args:
        kernels: Geometry kernels for ``execute_plan`` (a Boolean needs one with ``mesh_boolean``).
        geometry_resolver: Supplies the meshes of stored-geometry references.
        specs: Verification specifications by plan output name. Outputs without one get integrity checks only.
        export_format: Export every output in this format; None to verify only.
        sink_factory: Called with an output name to get the ``ExportSink`` for it. None: bytes stay in the result.
        compiler_limits, settings, execution_limits, integrity_limits, export_options, export_limits: Passed to the
            function of the same stage.
        check_self_intersection: Passed to ``verify_mesh``. If false no output can be ``verified``, so a run
            fails with ``verification_incomplete``.
        assembly: Check the outputs for interference with ``verify_assembly`` before export. None (the default):
            no assembly check, and the workflow behaves exactly as without this option. A clearance override for a
            pair outside explicit ``pairs`` raises ``ValueError`` here; one naming an unknown output gives
            ``unknown_spec_output``, like ``pairs``.
        assembly_blocks_export: Whether a failed or incomplete assembly report stops the run before export
            (default). False: report only; the report is kept and the outputs are exported.

    Raises:
        TypeError: If an argument has the wrong type (``specs``, ``export_format``, ``sink_factory``, ``assembly``,
            ``assembly_blocks_export``), or ``sink_factory`` is given without ``export_format``.
        ValueError: If ``assembly.clearance`` has an override for a pair that is not in an explicit
            ``assembly.pairs`` (the rule of ``verify_assembly``, applied here before anything runs).
    """

    def __init__(
        self,
        *,
        kernels: Iterable[GeometryKernel] = (),
        geometry_resolver: GeometryResolver | None = None,
        specs: Mapping[str, VerificationSpec] | None = None,
        export_format: ExportFormat | None = None,
        sink_factory: Callable[[str], ExportSink] | None = None,
        compiler_limits: CompilerLimits | None = None,
        settings: ExecutionSettings | None = None,
        execution_limits: ExecutionLimits | None = None,
        integrity_limits: IntegrityLimits | None = None,
        check_self_intersection: bool = True,
        export_options: ExportOptions | None = None,
        export_limits: ExportLimits | None = None,
        assembly: AssemblySpec | None = None,
        assembly_blocks_export: bool = True,
    ) -> None:
        if assembly is not None and not isinstance(assembly, AssemblySpec):
            raise TypeError(f"assembly must be an AssemblySpec, not {type(assembly).__name__}")
        if not isinstance(assembly_blocks_export, bool):
            raise TypeError("assembly_blocks_export must be a bool")
        if assembly is not None and assembly.clearance is not None and assembly.pairs is not None:
            excluded = [o.pair for o in assembly.clearance.overrides if o.pair not in set(assembly.pairs)]
            if excluded:  # the same rule verify_assembly applies, before anything runs
                raise ValueError(f"the clearance overrides name pairs that are not checked: {excluded}")
        self._assembly = assembly
        self._assembly_blocks_export = assembly_blocks_export
        specs = {} if specs is None else dict(specs)
        for name, spec in specs.items():
            if not isinstance(name, str) or not isinstance(spec, VerificationSpec):
                raise TypeError("specs must map output names to VerificationSpec values")
        if export_format is not None and not isinstance(export_format, ExportFormat):
            raise TypeError(f"export_format must be an ExportFormat, not {type(export_format).__name__}")
        if sink_factory is not None and not callable(sink_factory):
            raise TypeError("sink_factory must be callable")
        if sink_factory is not None and export_format is None:
            raise TypeError("sink_factory needs an export_format")
        self._kernels = tuple(kernels)
        self._resolver = geometry_resolver
        self._specs = specs
        self._format = export_format
        self._sink_factory = sink_factory
        self._compiler_limits = compiler_limits
        self._settings = settings
        self._execution_limits = execution_limits
        self._integrity_limits = integrity_limits
        self._check_self_intersection = check_self_intersection
        self._export_options = export_options
        self._export_limits = export_limits

    def run(self, source: object) -> GenerationResult:
        """Compile, execute, verify and optionally export ``source``. See the module documentation.

        Args:
            source: A ``GeometryDocument``, a mapping with the same structure, or its JSON as text or bytes.

        Raises:
            TypeError: If ``source`` has the wrong type, or an argument given to the constructor was rejected
                later by the stage it was passed to.
        """
        compiled: CompilationResult = compile_geometry(source, limits=self._compiler_limits)
        plan = compiled.plan
        if plan is None:
            return GenerationResult(
                failure=_fail(GenerationStage.COMPILE, GenerationFailureCode.COMPILATION_FAILED),
                compiler_diagnostics=compiled.diagnostics,
            )
        named = set(self._specs)
        if self._assembly is not None and self._assembly.pairs is not None:
            named |= {n for pair in self._assembly.pairs for n in pair}
        if self._assembly is not None and self._assembly.clearance is not None:
            named |= {n for override in self._assembly.clearance.overrides for n in override.pair}
        unknown = sorted(named - {o.name for o in plan.outputs})
        if unknown:
            return GenerationResult(
                failure=_fail(GenerationStage.VERIFY, GenerationFailureCode.UNKNOWN_SPEC_OUTPUT, unknown[0]),
                plan=plan,
                compiler_diagnostics=compiled.diagnostics,
            )
        execution = execute_plan(
            plan,
            kernels=self._kernels,
            geometry_resolver=self._resolver,
            settings=self._settings,
            limits=self._execution_limits,
        )
        if not execution.ok:
            return GenerationResult(
                failure=_fail(GenerationStage.EXECUTE, GenerationFailureCode.EXECUTION_FAILED),
                plan=plan,
                compiler_diagnostics=compiled.diagnostics,
                execution=execution,
            )
        reports = [
            (
                output,
                verify_mesh(
                    output.mesh,
                    self._specs.get(output.name),
                    limits=self._integrity_limits,
                    check_self_intersection=self._check_self_intersection,
                ),
            )
            for output in execution.outputs
        ]
        outputs = [GeneratedOutput(name=o.name, mesh_digest=o.digest, verification=r) for o, r in reports]
        failure: GenerationFailure | None = None
        for generated in outputs:
            if generated.verification.failed:
                failure = _fail(GenerationStage.VERIFY, GenerationFailureCode.VERIFICATION_FAILED, generated.name)
                break
        else:
            for generated in outputs:
                if not generated.verification.verified:
                    failure = _fail(GenerationStage.VERIFY, GenerationFailureCode.VERIFICATION_INCOMPLETE, generated.name)
                    break

        assembly: AssemblyVerificationReport | None = None
        if failure is None and self._assembly is not None:
            assembly = verify_assembly(
                [(o.name, o.mesh) for o in execution.outputs], self._assembly, integrity_limits=self._integrity_limits
            )
            if self._assembly_blocks_export and assembly.failed:
                failure = _fail(GenerationStage.VERIFY, GenerationFailureCode.ASSEMBLY_INTERFERENCE_FAILED)
            elif self._assembly_blocks_export and assembly.clearance_failed:
                # Interference takes precedence; a clearance violation is its own finding.
                failure = _fail(GenerationStage.VERIFY, GenerationFailureCode.ASSEMBLY_CLEARANCE_FAILED)
            elif self._assembly_blocks_export and assembly.outcome is VerificationOutcome.INCOMPLETE and assembly.pairs:
                # A plan with one output has no pair: nothing can interfere, so there is nothing to block.
                failure = _fail(GenerationStage.VERIFY, GenerationFailureCode.ASSEMBLY_VERIFICATION_INCOMPLETE)

        def result(done: list[GeneratedOutput], failure: GenerationFailure | None) -> GenerationResult:
            return GenerationResult(
                failure=failure,
                plan=plan,
                compiler_diagnostics=compiled.diagnostics,
                execution=execution,
                outputs=tuple(done),
                assembly=assembly,
            )

        if failure is not None or self._format is None:
            return result(outputs, failure)

        encoded: list[ExportedMesh] = []
        for output in execution.outputs:
            try:
                encoded.append(export_mesh(output.mesh, self._format, options=self._export_options, limits=self._export_limits))
            except MeshExportError as error:
                failed = _fail(GenerationStage.EXPORT, GenerationFailureCode.EXPORT_FAILED, output.name, error.code)
                return result(outputs, failed)
        exported = [g.model_copy(update={"export": e}) for g, e in zip(outputs, encoded, strict=True)]
        if self._sink_factory is not None:
            for position, generated in enumerate(exported):
                try:
                    self._sink_factory(generated.name).write(generated.export.data)  # type: ignore[union-attr]
                except Exception:
                    failed = _fail(
                        GenerationStage.EXPORT, GenerationFailureCode.EXPORT_FAILED, generated.name, MeshExportErrorCode.SINK_FAILED
                    )
                    # Outputs before this one were written; the others are returned verified but not exported.
                    written = exported[:position] + [g for g in outputs[position:]]
                    return result(written, failed)
        return result(exported, None)
