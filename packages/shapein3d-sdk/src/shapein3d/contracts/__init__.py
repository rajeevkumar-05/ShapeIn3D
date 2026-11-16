"""Validated data contracts exchanged between ShapeIn3D modules and applications."""

from shapein3d.contracts._base import ContractModel
from shapein3d.contracts.analysis import AnalysisResult
from shapein3d.contracts.assets import AssetMetadata, AssetRef, ContentDigest
from shapein3d.contracts.calibration import PlaneHomography
from shapein3d.contracts.candidates import Candidate
from shapein3d.contracts.checkpoint import CompletedStep, WorkflowCheckpoint
from shapein3d.contracts.common import ImageSize, MediaRef, Point2D, ProducerInfo
from shapein3d.contracts.geometry import GeometryMetadata, GeometryRef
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
from shapein3d.contracts.operations import ImageRendition, Operation
from shapein3d.contracts.provenance import (
    EffectiveIdentity,
    effective_identity,
    producing_operation,
    record_origin,
    trace_sources,
)
from shapein3d.contracts.references import (
    A4_PAPER,
    ID1_CARD,
    US_LETTER_PAPER,
    MarkerReference,
    RectangleReference,
    ReferenceDefinition,
)
from shapein3d.contracts.reviews import Review, ReviewRequest
from shapein3d.contracts.spatial import BoundingBox3D, Transform3D, Vector3D
from shapein3d.contracts.targets import BoundingBox, Detection, Target
from shapein3d.contracts.tasks import (
    AnalysisTask,
    ConfidencePolicy,
    ConfidenceRule,
    compute_task_sha256,
)
from shapein3d.contracts.units import (
    AssetKind,
    CalibrationKind,
    DimensionKind,
    ExportFormat,
    GeometryRepresentation,
    IdentityStatus,
    LengthUnit,
    MarkerDictionary,
    MeasurementMethod,
    MeasurementStatus,
    MediaKind,
    MediaSourceKind,
    OperationKind,
    RecordOrigin,
    ReferenceKind,
    ReferenceSizeStatus,
    ReviewDecision,
    ReviewReason,
)
from shapein3d.contracts.versioning import AssetHistory, AssetRevision, compute_revision_sha256

__all__ = [
    "A4_PAPER",
    "AnalysisResult",
    "AnalysisTask",
    "AssetHistory",
    "AssetKind",
    "AssetMetadata",
    "AssetRef",
    "AssetRevision",
    "BoundingBox",
    "BoundingBox3D",
    "CalibrationKind",
    "Candidate",
    "CompletedStep",
    "ConfidencePolicy",
    "ConfidenceRule",
    "ContentDigest",
    "ContractModel",
    "Detection",
    "DimensionKind",
    "DocumentInput",
    "EffectiveIdentity",
    "ExportFormat",
    "GeometryMetadata",
    "GeometryRef",
    "GeometryRepresentation",
    "ID1_CARD",
    "IdentityStatus",
    "ImageInput",
    "ImageRendition",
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
    "Operation",
    "OperationKind",
    "PhysicalMeasurementProvenance",
    "PlanarReferenceProvenance",
    "PlaneHomography",
    "Point2D",
    "ProducerInfo",
    "RecordOrigin",
    "RectangleReference",
    "ReferenceDefinition",
    "ReferenceKind",
    "ReferenceObservation",
    "ReferenceSizeStatus",
    "Review",
    "ReviewDecision",
    "ReviewReason",
    "ReviewRequest",
    "SingleViewEstimateProvenance",
    "SpecificationProvenance",
    "Target",
    "Transform3D",
    "US_LETTER_PAPER",
    "UploadSource",
    "UrlSource",
    "UserInputProvenance",
    "Vector3D",
    "VideoInput",
    "WorkflowCheckpoint",
    "compute_revision_sha256",
    "compute_task_sha256",
    "effective_identity",
    "producing_operation",
    "record_origin",
    "trace_sources",
]
