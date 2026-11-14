"""Validated data contracts exchanged between ShapeIn3D modules and applications."""

from shapein3d.contracts._base import ContractModel
from shapein3d.contracts.analysis import AnalysisResult
from shapein3d.contracts.calibration import PlaneHomography
from shapein3d.contracts.common import ImageSize, MediaRef, Point2D, ProducerInfo
from shapein3d.contracts.measurement_set import MeasurementSet
from shapein3d.contracts.measurements import (
    Measurement,
    MeasurementInterval,
    MeasurementProvenance,
    PhysicalMeasurementProvenance,
    PlanarReferenceProvenance,
    SingleViewEstimateProvenance,
    SpecificationProvenance,
    UserInputProvenance,
)
from shapein3d.contracts.media import (
    DocumentInput,
    ImageInput,
    MediaInput,
    MediaSource,
    UploadSource,
    UrlSource,
    VideoInput,
)
from shapein3d.contracts.observations import ReferenceObservation
from shapein3d.contracts.references import (
    A4_PAPER,
    ID1_CARD,
    US_LETTER_PAPER,
    MarkerReference,
    RectangleReference,
    ReferenceDefinition,
)
from shapein3d.contracts.targets import BoundingBox, Detection, Target
from shapein3d.contracts.units import (
    CalibrationKind,
    DimensionKind,
    ExportFormat,
    LengthUnit,
    MarkerDictionary,
    MeasurementMethod,
    MeasurementStatus,
    MediaKind,
    MediaSourceKind,
    ReferenceKind,
    ReferenceSizeStatus,
)

__all__ = [
    "A4_PAPER",
    "AnalysisResult",
    "BoundingBox",
    "CalibrationKind",
    "ContractModel",
    "Detection",
    "DimensionKind",
    "DocumentInput",
    "ExportFormat",
    "ID1_CARD",
    "ImageInput",
    "ImageSize",
    "LengthUnit",
    "MarkerDictionary",
    "MarkerReference",
    "Measurement",
    "MeasurementInterval",
    "MeasurementMethod",
    "MeasurementProvenance",
    "MeasurementSet",
    "MeasurementStatus",
    "MediaInput",
    "MediaKind",
    "MediaRef",
    "MediaSource",
    "MediaSourceKind",
    "PhysicalMeasurementProvenance",
    "PlanarReferenceProvenance",
    "PlaneHomography",
    "Point2D",
    "ProducerInfo",
    "RectangleReference",
    "ReferenceDefinition",
    "ReferenceKind",
    "ReferenceObservation",
    "ReferenceSizeStatus",
    "SingleViewEstimateProvenance",
    "SpecificationProvenance",
    "Target",
    "US_LETTER_PAPER",
    "UploadSource",
    "UrlSource",
    "UserInputProvenance",
    "VideoInput",
]
