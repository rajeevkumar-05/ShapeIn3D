"""Target and detection contracts: the objects an analysis is about and where they appear.

A Target is one physical object or component, such as a shelf bracket or
one of its holes. It describes what the thing is, not where it appears.
Components point to the target they belong to through ``parent_id``.

A Detection records one appearance of a target in one image or video
frame: which target, which media, and optionally where in the image. A
target can have any number of detections, for example one per photo or
per tracked video frame. A detection refers to its target and media by
identifier only and repeats none of their data.

Checks that need other records are not made here. Whether every
``parent_id`` and ``target_id`` names an existing target, whether parent
links form a cycle (including a target that is its own parent), and
whether the referenced media and frame exist are checked by the
higher-level contract that holds the targets, detections and media
inputs. Whether a box lies inside the image needs the image size and is
not checked by these models either.

Bounding boxes
--------------
A BoundingBox is an axis-aligned rectangle in SDK image coordinates (see
``shapein3d.contracts.common``): continuous pixel coordinates with the
origin at the top-left corner of the top-left pixel, x increasing to the
right and y increasing downward, after orientation metadata is applied.
The box covers x_min <= x <= x_max and y_min <= y <= y_max, so a box around
pixel (i, j) alone is (i, j, i + 1, j + 1). It must have positive width
and height. Coordinates are not limited to the image: a detector may
report a box that extends past the frame, and negative coordinates are
valid.

Adapter note: an integer rectangle given as its first pixel and a size,
such as OpenCV's ``cv::Rect`` (x, y, width, height), converts to (x, y,
x + width, y + height). Inclusive last-pixel indices (x_min, y_min,
x_max, y_max) convert to (x_min, y_min, x_max + 1, y_max + 1). Continuous
coordinates in a convention with pixel centers at whole numbers need 0.5
added to every coordinate, as for points.
"""

from typing import Self
from uuid import UUID

from pydantic import Field, model_validator

from shapein3d.contracts._base import (
    _CONFIDENCE_DESCRIPTION,
    Confidence,
    ContractModel,
    Identifier,
    NonEmptyStr,
)
from shapein3d.contracts.common import MediaRef, ProducerInfo


class BoundingBox(ContractModel):
    """An axis-aligned rectangle in SDK image coordinates, in pixels.

    See the module documentation for the coordinate convention. The box
    must have positive width and height; it may extend beyond the image.
    """

    x_min: float = Field(
        strict=True,
        description=(
            "Left edge, in SDK image pixels (x increases to the right). Less than x_max."
        ),
    )
    y_min: float = Field(
        strict=True,
        description="Top edge, in SDK image pixels (y increases downward). Less than y_max.",
    )
    x_max: float = Field(
        strict=True, description="Right edge, in SDK image pixels. Greater than x_min."
    )
    y_max: float = Field(
        strict=True, description="Bottom edge, in SDK image pixels. Greater than y_min."
    )

    @model_validator(mode="after")
    def _require_positive_size(self) -> Self:
        if not self.x_min < self.x_max:
            raise ValueError(
                f"x_min ({self.x_min}) must be less than x_max ({self.x_max})"
            )
        if not self.y_min < self.y_max:
            raise ValueError(
                f"y_min ({self.y_min}) must be less than y_max ({self.y_max})"
            )
        return self


class Target(ContractModel):
    """One physical object or component that an analysis is about.

    ``parent_id`` makes this target a component of another target, for
    example a hole of a bracket. Whether the parent exists, and whether the
    parent links form a cycle, is checked by the contract that holds the
    targets.
    """

    id: Identifier
    label: NonEmptyStr = Field(
        description=(
            "Short human-readable name of the object or component, for example "
            "'shelf bracket' or 'mounting hole'."
        )
    )
    description: NonEmptyStr | None = Field(
        default=None, description="Longer human-readable description of the target."
    )
    parent_id: UUID | None = Field(
        default=None,
        description=(
            "Identifier of the target this target is a component of. None for "
            "a top-level target."
        ),
    )


class Detection(ContractModel):
    """One appearance of a target in one image or video frame.

    The detection refers to its target and media by identifier only.
    ``box`` is None when the producer reports that the target appears in
    the media but not where, for example an image classifier.
    ``confidence`` is the producer's score that the detection shows the
    referenced target; it says nothing about how precisely the box fits.
    """

    id: Identifier
    target_id: UUID = Field(description="Identifier of the Target that appears.")
    media: MediaRef = Field(
        description="Image, or frame of a video, in which the target appears."
    )
    box: BoundingBox | None = Field(
        default=None,
        description=(
            "Where the target appears, in SDK image coordinates of the media. "
            "May extend beyond the image. None when the location is not reported."
        ),
    )
    confidence: Confidence | None = Field(default=None, description=_CONFIDENCE_DESCRIPTION)
    producer: ProducerInfo | None = Field(
        default=None, description="Detector or other producer of the detection."
    )
