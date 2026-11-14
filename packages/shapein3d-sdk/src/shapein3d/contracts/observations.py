"""Reference observation contracts: where a known reference appears in an image.

A ReferenceDefinition describes a reference's known physical geometry. A
ReferenceObservation records the image coordinates of that reference's
corners in one image or video frame. The observation refers to its
definition by identifier only. MeasurementSet checks that the definition
exists; the contract that holds media inputs checks that the media input
exists.

Corner correspondence
---------------------
``image_corners[i]`` is the observed image position of the definition's
physical corner ``i``, in the order documented in
``shapein3d.contracts.references``:

- RectangleReference (L = long_side, S = short_side): (0, 0), (L, 0),
  (L, S), (0, S).
- MarkerReference: bottom-left, bottom-right, top-right, top-left, on the
  outer black border, relative to the marker's bit-pattern orientation.

The points are SDK image coordinates (see ``shapein3d.contracts.common``),
in which y increases downward, while the physical corners are in the
reference's own plane frame. The two sequences therefore need not have the
same winding direction in their respective coordinate systems, and either
image winding is accepted. Points are never reordered: the producer is
responsible for supplying them in correspondence order.

Validation is structural and exact. The four points must form a strictly
convex quadrilateral in the given order, which rules out duplicate points,
three collinear consecutive corners, concave shapes and self-intersecting
orders. Points may lie outside the image described by ``image_size``, for
example when a detector extrapolates a corner beyond the frame. Detection
quality and calibration are judged elsewhere.
"""

from typing import Annotated
from uuid import UUID

from pydantic import Field, field_validator

from shapein3d.contracts._base import (
    _CONFIDENCE_DESCRIPTION,
    Confidence,
    ContractModel,
    Identifier,
)
from shapein3d.contracts._exact import quadrilateral_turn_direction
from shapein3d.contracts.common import ImageSize, MediaRef, Point2D, ProducerInfo

_Corners = tuple[Point2D, Point2D, Point2D, Point2D]


class ReferenceObservation(ContractModel):
    """The four observed image corners of one reference in one image or frame.

    ``image_corners[i]`` corresponds to physical corner ``i`` of the
    referenced definition; see the module documentation for the corner
    order of each reference kind. ``image_size`` is the size of the source
    image the coordinates refer to.

    ``corner_uncertainty_px`` is a conservative bound, in SDK image
    pixels, on how far each of the four reported corners may be from its
    true position. One value applies to all four corners. It is not a
    standard deviation unless the producer explicitly defines it that way.
    It covers corner localization only, not misidentifying the reference
    or lens distortion. Zero is valid for exact synthetic geometry;
    ordinary detections report a positive bound, or None when the producer
    cannot give a defensible bound.

    ``confidence`` is the producer's score that the observation is the
    referenced object, such as the right marker ID or a real card rather
    than a look-alike; it says nothing about how precisely the corners are
    located.
    """

    id: Identifier
    reference_id: UUID = Field(
        description="Identifier of the ReferenceDefinition being observed."
    )
    media: MediaRef = Field(
        description="Image or video frame in which the reference was observed."
    )
    image_size: ImageSize = Field(
        description=(
            "Size of the source image, after orientation metadata is applied, "
            "that the corner coordinates refer to."
        )
    )
    image_corners: _Corners = Field(
        description=(
            "Observed image positions of the reference's four physical corners, "
            "in SDK image coordinates (pixels, origin at the top-left image "
            "corner, y increasing downward). image_corners[i] corresponds to "
            "physical corner i of the reference definition: for a rectangle "
            "(0, 0), (L, 0), (L, S), (0, S); for a marker bottom-left, "
            "bottom-right, top-right, top-left. Must form a strictly convex "
            "quadrilateral in this order; either winding direction is accepted "
            "and points are never reordered. Points may lie outside the image."
        )
    )
    corner_uncertainty_px: Annotated[float, Field(strict=True, ge=0.0)] | None = Field(
        default=None,
        description=(
            "Conservative bound, in SDK image pixels, on how far each of the "
            "four reported corners may be from its true position. Applies to "
            "all four corners. Not a standard deviation unless the producer "
            "explicitly defines it that way. Covers corner localization only, "
            "not reference misidentification or lens distortion. Zero is valid "
            "for exact synthetic geometry; None means no defensible bound is "
            "available."
        ),
    )
    confidence: Confidence | None = Field(default=None, description=_CONFIDENCE_DESCRIPTION)
    producer: ProducerInfo | None = Field(
        default=None, description="Detector or other producer of the observation."
    )

    @field_validator("image_corners")
    @classmethod
    def _require_strictly_convex(cls, corners: _Corners) -> _Corners:
        points = [(corner.x, corner.y) for corner in corners]
        if quadrilateral_turn_direction(points) is None:
            raise ValueError(
                "image_corners must form a strictly convex quadrilateral in the "
                "given order: distinct points, no three consecutive corners "
                "collinear, not concave and not self-intersecting"
            )
        return corners
