"""Intelligence: analysis of inputs, starting with image preparation.

- ``prepare_image``: turn an uploaded JPEG, PNG or WebP image into the PNG
  rendition a provider is given, with Pillow, in this process.
- ``ImageLimits``: the byte, side and pixel limits checked before decoding.
- ``PreparedImage``: the PNG bytes and the ``ImageRendition`` describing them.
- ``ImagePreparer``: the synchronous protocol for an application's own
  preparer, for example one that decodes in an isolated worker.
- ``IntelligenceError`` and ``IntelligenceErrorCode``: the safe failures.

Pillow is optional (the ``images`` extra) and is imported only when an image is
prepared, so importing this package never imports it. See
``shapein3d.intelligence.images`` for the preparation steps and their limits.
"""

from shapein3d.intelligence.errors import IntelligenceError, IntelligenceErrorCode
from shapein3d.intelligence.images import (
    ImageLimits,
    ImagePreparer,
    PreparedImage,
    prepare_image,
)

__all__ = [
    "ImageLimits",
    "ImagePreparer",
    "IntelligenceError",
    "IntelligenceErrorCode",
    "PreparedImage",
    "prepare_image",
]
