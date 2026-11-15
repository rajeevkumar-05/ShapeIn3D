"""The provider boundary: how the SDK asks an external model to find objects.

This package defines provider-neutral data and one interface. It does not
contain a provider. Applications supply adapters that satisfy
``ObjectDetector`` and keep their own credentials and settings.

- ``ProviderImage`` and ``DetectionRequest``: what a provider is given, the
  prepared image and the task text, and nothing that identifies the source.
- ``DetectionResponse``, ``ProviderDetection``, ``ProviderLabel`` and
  ``ProviderBox``: what a provider returns, with normalized boxes and the
  provider and model identity.
- ``ObjectDetector``: the synchronous protocol an adapter implements.
- ``ProviderCallError`` and ``ProviderErrorCode``: the safe failures,
  ``provider_failed`` and ``invalid_provider_response``.
- ``validate_detection_response`` and ``call_detector``: whole-response
  validation against an ``AnalysisTask``, and the one guarded call. The SDK
  never retries.

The package depends only on ``shapein3d.core``, ``shapein3d.contracts`` and the
standard library, and it is synchronous. See each module for the rules.
"""

from shapein3d.providers.detection_request import DetectionRequest, ProviderImage
from shapein3d.providers.detection_response import (
    DetectionResponse,
    ProviderBox,
    ProviderDetection,
    ProviderLabel,
    validate_detection_response,
)
from shapein3d.providers.detector import ObjectDetector, call_detector
from shapein3d.providers.errors import ProviderCallError, ProviderErrorCode

__all__ = [
    "DetectionRequest",
    "DetectionResponse",
    "ObjectDetector",
    "ProviderBox",
    "ProviderCallError",
    "ProviderDetection",
    "ProviderErrorCode",
    "ProviderImage",
    "ProviderLabel",
    "call_detector",
    "validate_detection_response",
]
