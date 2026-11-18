"""Workflows: pipelines that combine the other layers.

- ``DetectionWorkflow``: detect objects in one image (``start``) and record
  people's reviews of the result (``resume``). ``start`` calls the provider once;
  ``resume`` never does. The application stores the checkpoints.

- ``GeometryGenerationWorkflow``: compile a geometry document, execute the plan, verify every output and
  optionally export each one. Failures are returned as structured results and nothing is exported after one.

- ``generate_from_instructions``: parse plain-text instructions with the local, rule-based parser of
  ``shapein3d.instructions`` and run ``GeometryGenerationWorkflow`` on the result. No AI service is used.

See ``shapein3d.workflows.detection``, ``shapein3d.workflows.generation`` and ``shapein3d.workflows.instructions``.
"""

from shapein3d.workflows.detection import DetectionWorkflow
from shapein3d.workflows.generation import (
    GeneratedOutput,
    GenerationFailure,
    GenerationFailureCode,
    GenerationResult,
    GenerationStage,
    GeometryGenerationWorkflow,
)
from shapein3d.workflows.instructions import InstructionGenerationResult, generate_from_instructions

__all__ = [
    "DetectionWorkflow",
    "GeneratedOutput",
    "GenerationFailure",
    "GenerationFailureCode",
    "GenerationResult",
    "GenerationStage",
    "GeometryGenerationWorkflow",
    "InstructionGenerationResult",
    "generate_from_instructions",
]
