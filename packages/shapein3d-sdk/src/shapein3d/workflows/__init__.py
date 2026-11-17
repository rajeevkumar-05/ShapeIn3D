"""Workflows: pipelines that combine the other layers.

- ``DetectionWorkflow``: detect objects in one image (``start``) and record
  people's reviews of the result (``resume``). ``start`` calls the provider once;
  ``resume`` never does. The application stores the checkpoints.

- ``GeometryGenerationWorkflow``: compile a geometry document, execute the plan, verify every output and
  optionally export each one. Failures are returned as structured results and nothing is exported after one.

See ``shapein3d.workflows.detection`` and ``shapein3d.workflows.generation``.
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

__all__ = [
    "DetectionWorkflow",
    "GeneratedOutput",
    "GenerationFailure",
    "GenerationFailureCode",
    "GenerationResult",
    "GenerationStage",
    "GeometryGenerationWorkflow",
]
