"""Workflows: pipelines that combine the other layers.

- ``DetectionWorkflow``: detect objects in one image (``start``) and record
  people's reviews of the result (``resume``). ``start`` calls the provider once;
  ``resume`` never does. The application stores the checkpoints.

See ``shapein3d.workflows.detection``.
"""

from shapein3d.workflows.detection import DetectionWorkflow

__all__ = [
    "DetectionWorkflow",
]
