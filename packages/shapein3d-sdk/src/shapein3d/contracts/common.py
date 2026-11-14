"""Small contract types shared by several ShapeIn3D contracts.

Image coordinate convention
---------------------------
Image coordinates are continuous. The origin (0, 0) is the top-left corner
of the top-left pixel, x increases to the right and y increases downward.
Pixel (i, j) has its center at (i + 0.5, j + 0.5), so an image of width W
and height H covers [0, W] x [0, H]. Coordinates refer to the image after
any orientation metadata (such as EXIF orientation) has been applied.

This convention does not follow any particular computer-vision library.
Adapters for such libraries convert their output to it; for example,
OpenCV places pixel centers at whole numbers, so x_sdk = x_cv + 0.5 and
y_sdk = y_cv + 0.5.
"""

from typing import Annotated
from uuid import UUID

from pydantic import Field

from shapein3d.contracts._base import ContractModel, NonEmptyStr


class MediaRef(ContractModel):
    """Pointer to one image input, or to one frame of a video input.

    A MediaRef names an image, with ``frame_index`` None, or a frame of a
    video, with ``frame_index`` set. Documents are not referenced through a
    MediaRef. Only the identifier is stored: whether the input exists, is an
    image or a video, and has the referenced frame is checked by the
    contract that holds the media inputs (AnalysisResult rules A2, A4 and
    A5).
    """

    input_id: UUID = Field(
        description="Identifier of the media input: an image or a video."
    )
    frame_index: Annotated[int, Field(strict=True, ge=0)] | None = Field(
        default=None,
        description=(
            "Zero-based index of the frame within a video input. Required for "
            "videos and None for images."
        ),
    )


class ImageSize(ContractModel):
    """Size in pixels of an image, after orientation metadata is applied."""

    width_px: int = Field(
        strict=True, gt=0, description="Image width in pixels."
    )
    height_px: int = Field(
        strict=True, gt=0, description="Image height in pixels."
    )


class Point2D(ContractModel):
    """A point in a two-dimensional coordinate system.

    The coordinate system and unit are defined by the field that holds the
    point, for example SDK image coordinates in pixels. Points are not
    restricted to any range: a detector may extrapolate a corner that lies
    outside the image.
    """

    x: float = Field(strict=True, description="Horizontal coordinate.")
    y: float = Field(strict=True, description="Vertical coordinate.")


class ProducerInfo(ContractModel):
    """The software, model or service that produced a result."""

    name: NonEmptyStr = Field(
        description="Name of the producer, for example a detector or model name."
    )
    version: NonEmptyStr | None = Field(
        default=None, description="Version of the producer, if known."
    )
