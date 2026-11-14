"""Media ingestion: turn untrusted uploads into validated media input contracts.

``ingest_upload`` reads an uploaded binary stream, detects its media type from
its leading bytes, enforces a size limit, copies the bytes into a sink the
application provides, and returns an ``ImageInput``, ``VideoInput`` or
``DocumentInput`` with the detected ``media_type``, the ``byte_size`` and the
``sha256`` of the copied bytes.

Detection identifies a likely media type from a file signature. It does not
prove that a file is complete, valid or safe to decode. Nothing here decodes
images or videos, fetches URLs or scans for malware; see
``shapein3d.ingestion.uploads`` for the stream, sink and failure rules.
"""

from shapein3d.ingestion.errors import IngestionError, IngestionErrorCode
from shapein3d.ingestion.limits import IngestionLimits
from shapein3d.ingestion.sniff import SNIFF_BYTES, SUPPORTED_MEDIA_TYPES, detect_media_type
from shapein3d.ingestion.uploads import ingest_upload

__all__ = [
    "IngestionError",
    "IngestionErrorCode",
    "IngestionLimits",
    "SNIFF_BYTES",
    "SUPPORTED_MEDIA_TYPES",
    "detect_media_type",
    "ingest_upload",
]
