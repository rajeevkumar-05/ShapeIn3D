"""``generate_from_instructions``: plain-text instructions to verified geometry, entirely on this machine.

It joins two existing steps and adds no rule of its own:

1. ``shapein3d.instructions.parse_instructions`` turns the text into a validated ``GeometryDocument``
   with the fixed, rule-based vocabulary of that module.
2. ``GeometryGenerationWorkflow.run`` compiles, executes, verifies and optionally exports it.

Nothing here calls a network service or an AI model, reads a file or needs credentials. A Boolean needs a
``mesh_boolean`` kernel, as everywhere in the SDK: pass ``GeometryGenerationWorkflow(kernels=[...])``, for
example the optional local ``TrimeshManifoldKernel`` (the ``geometry-mesh`` extra). Without one, a
Boolean fails with the structured ``kernel_unavailable`` diagnostic; every other instruction runs in pure
Python.
"""

from pydantic import Field

from shapein3d.contracts import ContractModel, LengthUnit
from shapein3d.instructions import InstructionLimits, InstructionParseResult, parse_instructions
from shapein3d.workflows.generation import GenerationResult, GeometryGenerationWorkflow


class InstructionGenerationResult(ContractModel):
    """The interpretation of the text and, when it was valid, the generation result."""

    interpretation: InstructionParseResult = Field(description="What the parser understood, and its diagnostics.")
    generation: GenerationResult | None = Field(default=None, description="The workflow's result; None if the text was rejected.")

    @property
    def ok(self) -> bool:
        """Whether the text was valid and every generation stage succeeded."""
        return self.generation is not None and self.generation.ok


def generate_from_instructions(
    text: str,
    *,
    workflow: GeometryGenerationWorkflow | None = None,
    default_unit: LengthUnit | str | None = None,
    limits: InstructionLimits | None = None,
) -> InstructionGenerationResult:
    """Parse ``text`` and, if it is valid, generate the geometry it describes.

    Args:
        text: The instructions (see ``shapein3d.instructions.parser`` for the vocabulary).
        workflow: The generation workflow to run, with its kernels, specifications and export settings.
            None: ``GeometryGenerationWorkflow()``, which verifies without exporting and has no Boolean kernel.
        default_unit: Passed to ``parse_instructions``.
        limits: Passed to ``parse_instructions``.

    Raises:
        TypeError: If an argument has the wrong type.
        ValueError: If ``default_unit`` is not a length unit.
    """
    if workflow is not None and not isinstance(workflow, GeometryGenerationWorkflow):
        raise TypeError(f"workflow must be a GeometryGenerationWorkflow, not {type(workflow).__name__}")
    interpretation = parse_instructions(text, default_unit=default_unit, limits=limits)
    if interpretation.document is None:
        return InstructionGenerationResult(interpretation=interpretation)
    runner = workflow if workflow is not None else GeometryGenerationWorkflow()
    return InstructionGenerationResult(interpretation=interpretation, generation=runner.run(interpretation.document))
