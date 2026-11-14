"""Units and fixed vocabularies shared by ShapeIn3D contracts.

Each type is a StrEnum, so every member is also a plain string equal to
its value. Members serialize to that string in JSON, and contract fields
accept either the member or its string value.
"""

from enum import StrEnum


class LengthUnit(StrEnum):
    """Unit of length."""

    MM = "mm"
    CM = "cm"
    M = "m"
    IN = "in"
    FT = "ft"


class MeasurementStatus(StrEnum):
    """How far a measurement value can be trusted."""

    ESTIMATED = "estimated"
    """Inferred by analysis, for example from an image. Not ground truth."""

    USER_PROVIDED = "user_provided"
    """Stated by a user and not independently checked."""

    VERIFIED = "verified"
    """Confirmed against a reliable source, such as a physical measurement."""


class MeasurementMethod(StrEnum):
    """How a measurement value was obtained."""

    IMAGE_ESTIMATE = "image_estimate"
    """Estimated from an image without an object of known size."""

    IMAGE_SCALE_REFERENCE = "image_scale_reference"
    """Estimated from an image that includes an object of known size."""

    VIDEO_ESTIMATE = "video_estimate"
    """Estimated from video frames."""

    USER_INPUT = "user_input"
    """Entered by a user."""

    SPECIFICATION = "specification"
    """Taken from a published specification, such as a product listing."""

    PHYSICAL_MEASUREMENT = "physical_measurement"
    """Measured on the real object with a measuring tool."""


class DimensionKind(StrEnum):
    """Which physical dimension a measurement describes.

    Convention: ``height`` is the vertical extent. ``length`` and ``width``
    are horizontal extents.
    """

    LENGTH = "length"
    WIDTH = "width"
    HEIGHT = "height"
    DIAMETER = "diameter"
    RADIUS = "radius"
    THICKNESS = "thickness"
    DEPTH = "depth"


class ExportFormat(StrEnum):
    """3D file format that a generated model can be exported to."""

    STL = "STL"
    OBJ = "OBJ"
    GLB = "GLB"
    STEP = "STEP"
