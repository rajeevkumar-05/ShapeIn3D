"""Intelligence: analysis of inputs, starting with image preparation.

- ``prepare_image``: turn an uploaded JPEG, PNG or WebP image into the PNG
  rendition a provider is given, with Pillow, in this process.
- ``ImageLimits``: the byte, side and pixel limits checked before decoding.
- ``PreparedImage``: the PNG bytes and the ``ImageRendition`` describing them.
- ``ImagePreparer``: the synchronous protocol for an application's own
  preparer, for example one that decodes in an isolated worker.
- ``MediaReader``: the synchronous protocol for an application's own reader of
  stored media. The application owns storage.
- ``read_verified_media``: read the original bytes of an image through a
  ``MediaReader`` and verify their size and SHA-256, before anything is decoded.
- ``normalize_detection_response``: convert a provider's ``DetectionResponse`` into
  targets, detections, candidates, review requests and one detection operation,
  returned as ``NormalizedDetections``, applying the confidence policy.
- ``detect_image``: the whole pipeline in one call. It reads and verifies the media,
  prepares the image, calls a detector once, normalizes the response and returns a
  validated ``AnalysisResult``, with an injectable clock for the operation's times.
- ``IntelligenceError`` and ``IntelligenceErrorCode``: the safe failures.

Pillow is optional (the ``images`` extra) and is imported only when an image is
prepared, so importing this package never imports it. See
``shapein3d.intelligence.images`` for the preparation steps and their limits.
"""

from shapein3d.intelligence.detection import detect_image
from shapein3d.intelligence.errors import IntelligenceError, IntelligenceErrorCode
from shapein3d.intelligence.images import (
    ImageLimits,
    ImagePreparer,
    PreparedImage,
    prepare_image,
)
from shapein3d.intelligence.media_access import MediaReader, read_verified_media
from shapein3d.intelligence.normalization import NormalizedDetections, normalize_detection_response

__all__ = [
    "ImageLimits",
    "ImagePreparer",
    "IntelligenceError",
    "IntelligenceErrorCode",
    "MediaReader",
    "NormalizedDetections",
    "PreparedImage",
    "detect_image",
    "normalize_detection_response",
    "prepare_image",
    "read_verified_media",
]
