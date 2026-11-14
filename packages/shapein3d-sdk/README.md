# ShapeIn3D SDK

ShapeIn3D SDK is a Python library for AI-assisted 3D design. It is meant to be the shared engine behind ShapeIn3D applications such as PartScout and SpaceFit, and to be usable by any other Python application.

The SDK does not depend on any application. Applications depend on the SDK.

## Status

Early development (version 0.1.0).

Implemented:

- The SDK is an installable Python package.
- `shapein3d.core` provides:
  - An exception hierarchy with `ShapeIn3DError` as the base class.
  - Configuration management through the validated, immutable `ShapeIn3DConfig`.
  - A logging helper, `get_logger()`, that never configures the application's root logger.
- `shapein3d.contracts` provides validated data contracts for media inputs, targets and detections, reference-based measurements, and the `AnalysisResult` that combines them (described below).
- `shapein3d.ingestion` provides upload ingestion: it turns an uploaded binary stream into an `ImageInput`, `VideoInput` or `DocumentInput` (described below).

Not yet implemented:

- Fetching media from URLs, and the protection against server-side request forgery (SSRF) that fetching needs.
- Decoding images or videos, reading image sizes or video metadata, and extracting frames.
- Malware scanning.
- Contracts for model generation requests.
- All detection, calibration, measurement and geometry algorithms.

Apart from the media inputs that upload ingestion creates, nothing in the SDK produces contract data yet. Every module listed under [Module organization](#module-organization) other than `core`, `contracts` and `ingestion` is still empty scaffolding.

## Contracts

All contracts are importable from `shapein3d.contracts` and derive from `ContractModel`, a Pydantic v2 base class:

- Instances are immutable and reject unknown fields, NaN and infinity. Numeric fields are strict, so booleans and numeric strings are rejected.
- A contract instance placed inside another contract is validated again. `model_copy(update=...)` does not validate by itself; the copy is checked when it is used.
- Collections are tuples. Discriminator fields (`kind`, `method`) are required and always serialized.
- Integrity problems that involve several records are reported together in one structured, JSON-serializable error.

| Module | Contracts |
|---|---|
| `units` | Enums: `LengthUnit`, `DimensionKind`, `MeasurementStatus`, `MeasurementMethod`, `ExportFormat`, `ReferenceKind`, `ReferenceSizeStatus`, `MarkerDictionary`, `CalibrationKind`, `MediaKind`, `MediaSourceKind` |
| `common` | `MediaRef`, `ImageSize`, `Point2D`, `ProducerInfo` |
| `media` | `ImageInput`, `VideoInput`, `DocumentInput` (union `MediaInput`); `UploadSource`, `UrlSource` (union `MediaSource`) |
| `targets` | `Target`, `Detection`, `BoundingBox` |
| `measurements` | `Measurement`, `MeasurementInterval`, five provenance classes (union `MeasurementProvenance`) |
| `references` | `RectangleReference`, `MarkerReference` (union `ReferenceDefinition`); presets `A4_PAPER`, `US_LETTER_PAPER`, `ID1_CARD` |
| `observations` | `ReferenceObservation` |
| `calibration` | `PlaneHomography` |
| `measurement_set` | `MeasurementSet` |
| `analysis` | `AnalysisResult` |

Image coordinates have their origin at the top-left corner of the top-left pixel, x to the right and y downward, measured after orientation metadata is applied. Physical coordinates use each reference's own plane frame and unit.

### Media inputs

A media input is an image, a video or a document, selected by its `kind`. It records what ingestion established about the content: its source, and optionally its media type, size in bytes, SHA-256 digest, and image or video metadata. Contracts never hold file bytes, storage paths or provider details.

- `UploadSource` keeps the client's original filename as untrusted display text, exactly as reported. Path separators, control characters, bidirectional formatting characters and line separators are rejected.
- `UrlSource` accepts absolute `http` and `https` URLs and stores them exactly as supplied, without normalization. It rejects credentials, malformed percent escapes, raw characters that RFC 3986 requires to be encoded, and invalid hosts. `retrieved_at` must carry a time zone.
- `media_type` is lowercase `type/subtype` without parameters, and its top-level type must match the input kind (`image/*`, `video/*`, or `application/*` and `text/*` for documents).
- Video frame count, duration and frame rate are not checked against each other, so variable-frame-rate video is supported.

Hostnames are validated with the `idna` package. The host is mapped with UTS #46, the mapping may change only letter case, and the result must be valid under IDNA2008 (RFC 5891 to 5893), which rejects reserved hyphen positions, context rule violations, and symbols and emoji. The ASCII host from `idna` must also equal the host Pydantic's WHATWG URL parser derives, so both parsers agree on which host a stored URL names. IPv4 addresses must be in dotted-decimal form.

### Targets and detections

- A `Target` is a physical object or component, with a label and an optional `parent_id` naming the target it belongs to.
- A `Detection` is one appearance of a target in one image or video frame, with an optional `BoundingBox`, confidence and producer. A target can have any number of detections.
- A `BoundingBox` must have positive width and height. It is not limited to the image: boxes may extend past the frame or have negative coordinates.

### Reference-based measurement

| Contract | Purpose |
|---|---|
| `Measurement`, `MeasurementInterval` | One value for one dimension of one target, with an optional uncertainty interval and a producer-reported confidence. Confidence is not accuracy, and an interval's `coverage` is optional and never assumed. |
| Measurement provenance | One class per method, which fixes the statuses a value may claim: `single_view_estimate` and `planar_reference` are `estimated`, `user_input` is `user_provided`, `physical_measurement` is `user_provided` or `verified`, and `specification` is `nominal`. |
| `RectangleReference`, `MarkerReference` | Physical references of known size: rectangles, and ArUco or AprilTag 36h11 markers. The presets are nominal; their tolerances are not stated. |
| `ReferenceObservation` | The four image corners of one reference in one image or video frame, in the reference's documented corner order. |
| `PlaneHomography` | A fitted 3x3 matrix mapping image coordinates to the reference plane. Only exact nonsingularity is checked. |
| `MeasurementSet` | References, observations, homographies and measurements, with their links validated together (rules R1 to R8). Problems are reported in one `measurement_set_integrity` error. |

### AnalysisResult

`AnalysisResult` holds the media inputs, targets, detections and measurement set of one analysis, with an optional producer. `schema_version` is required and must be `1`.

Its cross-contract rules check that:

- A1: identifiers are unique across all seven collections, including those inside the measurement set.
- A2, A3: every `MediaRef` and every specification `input_id` names a media input.
- A4, A5: a `MediaRef` names an image without a frame index, or a video frame that exists when the frame count is known.
- A6: an observation's image size matches the image or frame size, when that is known.
- A7, A8: every measurement and detection names a target.
- A9: every parent link names another target, and parent links form no cycles.

All problems are reported together in one `analysis_result_integrity` error, sorted by rule, collection and index, with the same issue structure as `measurement_set_integrity`. Nested contracts are validated first: an invalid nested contract, including a `MeasurementSet` that breaks its own rules, is reported as that contract's error before these rules run.

### Boundaries

- Contract validation never fetches URLs, resolves host names or opens connections. Private, loopback and link-local addresses are accepted; protection against server-side request forgery belongs to URL ingestion, which is not implemented yet and must check every address it connects to.
- `MediaRef` refers to images and video frames only. Documents are referenced by identifier, for example from specification provenance, but not through `MediaRef`.
- Bounding boxes are not checked against image or frame bounds at the contract layer.
- A plane homography is valid only for points on the reference's plane. Reference and measurement validation does not reconstruct 3D geometry, heights or camera pose.
- A homography does not establish measurement accuracy. Planar-reference measurements are always `estimated`, and contracts never upgrade a measurement's status.
- Numerical conditioning, fit residuals and measurement uncertainty are left to future calibration code.

## Ingestion

`shapein3d.ingestion` turns an uploaded binary stream into a media input contract. `ingest_upload()` reads the upload, detects its media type from its leading bytes, enforces a size limit, copies the bytes into a writable sink that your application provides, and returns an `ImageInput`, `VideoInput` or `DocumentInput` with an `UploadSource`. It uses only the standard library and the SDK's existing dependencies.

### Supported media types

| Media type | Result | Detected from |
|---|---|---|
| `image/jpeg` | `ImageInput` | `FF D8 FF` |
| `image/png` | `ImageInput` | the 8-byte PNG signature |
| `image/webp` | `ImageInput` | `RIFF` and `WEBP` |
| `video/mp4` | `VideoInput` | `ftyp` with brand `isom`, `iso2`, `mp41`, `mp42` or `avc1` |
| `video/quicktime` | `VideoInput` | `ftyp` with brand `qt  ` |
| `application/pdf` | `DocumentInput` | `%PDF-` |

Anything else is rejected, including SVG, HEIC, AVIF, WebM, M4A, 3GP, HTML and plain text. The list is available as `SUPPORTED_MEDIA_TYPES`, and `detect_media_type(head)` exposes the detection on its own. The type comes only from the bytes: a client's Content-Type header, file extension and reported length are never used.

### Usage

```python
from shapein3d.contracts import MediaKind
from shapein3d.ingestion import IngestionError, IngestionLimits, ingest_upload

limits = IngestionLimits(max_bytes=25 * 1024 * 1024)

# The sink must be empty, writable, binary and positioned where the content
# should start. Your application owns both the stream and the sink.
with open(staging_path, "xb") as sink:
    try:
        media = ingest_upload(
            request_stream,                    # any binary stream; may be non-seekable
            sink,
            limits=limits,
            original_filename=reported_name,   # untrusted; None if not reported
            expected_kind=MediaKind.IMAGE,     # optional
        )
        failed = False
    except IngestionError as error:
        failed = True
        log.info("upload rejected: %s", error.code)

if failed:
    discard(staging_path)                      # your cleanup
else:
    commit(staging_path, media)                # your storage
```

`media.media_type`, `media.byte_size` and `media.sha256` are set from the bytes that were copied. `image_size` and the video fields (`frame_size`, `frame_count`, `duration_seconds`, `frame_rate`) are `None`, because nothing is decoded.

### Limits

`IngestionLimits` is a frozen dataclass. Invalid values raise `ConfigurationError`.

| Field | Meaning |
|---|---|
| `max_bytes` | Required. The largest accepted upload, in bytes. A positive `int`; booleans are rejected. Values below 12 are allowed. |
| `allowed_media_types` | A non-empty `frozenset` of types from `SUPPORTED_MEDIA_TYPES`. Defaults to all of them. |
| `chunk_size` | Bytes requested per read, 64 KiB by default. It controls memory use, not the size limit. |

The limit applies from the first byte read, including the bytes read to detect the type. No read asks for more than the remaining allowance plus one byte, so at most one byte beyond the limit is read before the upload is rejected as `too_large`. Bytes that would exceed the limit are never written, so the sink never receives more than `max_bytes` bytes.

### Stream, sink and results

- **Sink:** you provide an empty, writable, binary sink positioned at the intended write location. The SDK writes from the current position and does not inspect or guarantee what the sink held before; there is no check that it is empty.
- **Ownership:** the SDK never closes, seeks, tells, truncates or rewinds the stream or the sink, and creates no files. Your application owns persistent storage, file lifecycle and retention.
- **Flushing:** the sink is flushed once, after all bytes have been copied successfully.
- **`byte_size` and `sha256`:** they describe only the bytes this call wrote to the sink. The digest is updated for a chunk only after all of that chunk has been written.
- **Non-seekable streams:** supported. The stream only needs `read(size)` returning `bytes`; short reads are fine.
- **Partial writes:** if `write()` accepts fewer bytes than offered, the rest is written again. Each call must return a plain `int` from 1 to the number of bytes still to write.
- **Order of checks:** the file name, a non-empty upload, whether the first bytes fit `max_bytes`, the media type and `expected_kind` are all checked before the first byte is written. A rejected upload of the wrong type therefore leaves the sink untouched. An upload that turns out to be too large further in is rejected as `too_large` after a prefix has been written, which is why failed sinks must be discarded.

### File names and `expected_kind`

- `original_filename` is untrusted display text. A valid name is stored exactly as given; `None` stays `None`; the SDK never invents or derives a name. It is never used to decide the media type. A name the contract rejects, such as one containing a slash, a control character or a bidirectional override, raises `invalid_filename` before anything is read.
- `expected_kind` is `None` (accept any allowed kind) or a `MediaKind`. If the detected kind differs, ingestion fails with `media_kind_mismatch` before anything is written.
- A `limits` that is not an `IngestionLimits`, or an `expected_kind` that is not a `MediaKind`, is a programming error and raises `TypeError`.

### Errors

Every ingestion failure raises `IngestionError`, which derives directly from `ShapeIn3DError`. Branch on its `code`, an `IngestionErrorCode`; the message is fixed text for the code. Messages never contain file names, content, URLs or Pydantic validation input, and the Pydantic errors behind `invalid_filename` and `invalid_media_input` are not kept as the cause or context.

| Code | Meaning |
|---|---|
| `invalid_filename` | The reported file name is not a valid display name. |
| `empty_content` | The stream had no bytes. |
| `too_large` | The content exceeds `max_bytes`. |
| `unsupported_media_type` | The type could not be detected, or is not in `allowed_media_types`. |
| `media_kind_mismatch` | The detected kind differs from `expected_kind`. |
| `invalid_stream` | The stream or sink does not behave as a binary stream: a missing method, a closed object, a read that does not return `bytes` or returns too many, an invalid `write()` result, or `ValueError` or `TypeError` from the stream or sink (for example a text-mode file). |
| `read_failed` | Reading from the stream raised `OSError`. |
| `write_failed` | Writing to or flushing the sink raised `OSError`. |
| `invalid_media_input` | The result failed contract validation. This indicates an SDK bug. |

When ingestion wraps an exception from your stream or sink, the original is kept as `__cause__`. Other exceptions, such as `RuntimeError` or `KeyboardInterrupt`, propagate unchanged.

### Failure cleanup

After any `IngestionError`, the sink's contents are undefined: it can hold a prefix of the upload, never more than `max_bytes`. **Your application must discard them.** The recommended pattern is to write into a temporary location you control and move it into place only after `ingest_upload()` returns. Neither the stream nor the sink is closed, so closing them remains your responsibility.

### Security limits

Ingestion reduces risk but does not make an upload safe.

- **Detection is not validation.** A matching signature identifies a likely media type. It does not prove that the file is complete, well formed or safe to decode: it may be truncated, corrupt, deliberately malformed, or valid in two formats at once. A 3-byte file starting `FF D8 FF` is accepted as `image/jpeg`. An MP4 brand does not prove the file contains a video track.
- **Nothing is decoded.** The SDK does not decode images or videos, validate their structure, or defend against decompression bombs. Do not hand an accepted upload to a decoder without those protections.
- **No malware scanning.**
- **No URL fetching.** `UrlSource` can be described by the contracts, but nothing fetches URLs yet, and SSRF protection does not exist yet.
- **No identity checks.** Duplicate detection, quotas, authentication, retention and storage policy belong to your application. The SHA-256 digest is provided to support them.

## Installation

From the repository root, inside the project virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pip install -e .\packages\shapein3d-sdk
```

The SDK requires Python 3.12 or later. Its runtime dependencies are Pydantic v2 (`pydantic>=2,<3`) and idna (`idna>=3.19,<4`), which pip installs automatically. Both are used by the `contracts` layer, and so by `ingestion`, which builds contracts; `core` uses the standard library and imports neither. `ingestion` adds no dependencies of its own.

## Module organization

The public import namespace is `shapein3d`. Source code lives under `src/shapein3d/`.

| Module | Responsibility |
|---|---|
| `core` | Shared foundations: errors, configuration, logging (implemented) |
| `contracts` | Data structures exchanged between modules (implemented) |
| `ingestion` | Turning uploaded media into media input contracts (upload ingestion implemented; URL fetching, image decoding and video probing are not) |
| `intelligence` | Analysis of inputs and design intent |
| `providers` | Adapters for external services such as AI models |
| `compiler` | Translating analyzed intent into parametric model definitions |
| `geometry` | Creating and measuring 3D geometry |
| `verification` | Checking generated geometry against requirements |
| `checkpoints` | Saving and resuming intermediate pipeline state |
| `workflows` | End-to-end pipelines that combine the modules above |
| `assets` | Managing generated files and artifacts |
| `versioning` | Tracking revisions of models and designs |
| `exporters` | Writing results to standard 3D file formats |
