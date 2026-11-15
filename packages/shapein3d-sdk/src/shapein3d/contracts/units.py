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

    NOMINAL = "nominal"
    """The intended or published size, such as a manufacturer's
    specification. Not observed or measured on this particular item."""


class MeasurementMethod(StrEnum):
    """How a measurement value was obtained.

    Methods describe the measurement technique, not the medium. Whether a
    still image or a video frame was used is recorded with the
    measurement's evidence.
    """

    SINGLE_VIEW_ESTIMATE = "single_view_estimate"
    """Estimated from one image or video frame without a reference of known
    size. Scale comes from prior knowledge, so results are rough."""

    PLANAR_REFERENCE = "planar_reference"
    """Measured on the plane of a reference of known size, such as a card,
    sheet of paper or fiducial marker, seen in the same image or frame.
    Valid only for features that lie on that plane."""

    USER_INPUT = "user_input"
    """Stated by a user, without information about how it was obtained."""

    PHYSICAL_MEASUREMENT = "physical_measurement"
    """Measured on the real object with a measuring instrument."""

    SPECIFICATION = "specification"
    """Taken from a published specification, such as a manufacturer's
    datasheet or a product listing."""


class DimensionKind(StrEnum):
    """Which physical dimension of a target a measurement describes.

    The names are semantic, not tied to a coordinate axis. Common
    combinations are length x width x height for boxes, width x depth x
    height for furniture, length x width x thickness for flat parts, and
    diameter with depth for holes. Contracts do not require any particular
    combination of dimensions. The appropriate combination depends on the
    target and its application.
    """

    LENGTH = "length"
    """Overall extent along the target's main or longest direction."""

    WIDTH = "width"
    """Overall extent across the target."""

    HEIGHT = "height"
    """Overall vertical extent, when the target has a natural upright or
    resting orientation."""

    DIAMETER = "diameter"
    """Diameter of a circular target or circular cross-section."""

    RADIUS = "radius"
    """Radius of a circular target or circular cross-section."""

    THICKNESS = "thickness"
    """Extent through the thinnest direction of a plate, wall or sheet."""

    DEPTH = "depth"
    """Extent inward from the target's front, face or opening."""


class ExportFormat(StrEnum):
    """3D file format that a generated model can be exported to."""

    STL = "STL"
    OBJ = "OBJ"
    GLB = "GLB"
    STEP = "STEP"


class ReferenceKind(StrEnum):
    """Which kind of physical reference a definition describes."""

    RECTANGLE = "rectangle"
    """A flat rectangle of known size, such as paper, a card or a plate."""

    FIDUCIAL_MARKER = "fiducial_marker"
    """One square fiducial marker, such as an ArUco or AprilTag marker."""


class ReferenceSizeStatus(StrEnum):
    """Where the stated size of a physical reference came from.

    A reference size is a premise for measuring other things, so there is
    no ``estimated`` value: values guessed without a reference are recorded
    as single-view estimates instead.
    """

    NOMINAL = "nominal"
    """Published by a standard or manufacturer. Not measured on this item."""

    USER_PROVIDED = "user_provided"
    """Entered by a user and not independently checked."""

    VERIFIED = "verified"
    """Measured on this physical item."""


class MarkerDictionary(StrEnum):
    """Fiducial marker dictionary, named independently of any library.

    Adapters map these names to library-specific constants. Only
    dictionaries whose reported corners lie on the marker's outer black
    border are included, so ``side_length`` means the same thing for all.
    """

    ARUCO_4X4_50 = "aruco_4x4_50"
    ARUCO_5X5_100 = "aruco_5x5_100"
    ARUCO_6X6_250 = "aruco_6x6_250"
    ARUCO_ORIGINAL = "aruco_original"
    APRILTAG_36H11 = "apriltag_36h11"


class CalibrationKind(StrEnum):
    """Which kind of calibration result a contract describes."""

    PLANE_HOMOGRAPHY = "plane_homography"
    """A projective mapping between an image and one reference plane."""


class MediaKind(StrEnum):
    """Which kind of media an input contains."""

    IMAGE = "image"
    """A still image, such as a photo or a scan."""

    VIDEO = "video"
    """A video recording, made of a sequence of frames."""

    DOCUMENT = "document"
    """A document, such as a technical drawing or a datasheet."""


class MediaSourceKind(StrEnum):
    """Where the content of a media input comes from."""

    UPLOAD = "upload"
    """Content sent directly to ShapeIn3D, such as an uploaded file."""

    URL = "url"
    """Content available at a URL."""


class OperationKind(StrEnum):
    """Which kind of processing step an operation records."""

    DETECTION = "detection"
    """A machine step that looks for targets in one image."""

    REVIEW = "review"
    """A human step that confirms or rejects earlier results."""


class RecordOrigin(StrEnum):
    """Who produced a record, as recorded by the operation that produced it."""

    MACHINE = "machine"
    """Produced by a detection operation."""

    HUMAN = "human"
    """Produced by a review operation."""

    UNATTRIBUTED = "unattributed"
    """No operation produced the record, so its origin is not recorded.

    This says nothing about who made it. Records created before operations
    existed are unattributed, and are not assumed to be human or machine."""
