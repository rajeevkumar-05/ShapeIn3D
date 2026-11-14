import builtins
import hashlib
import io
import os
import tempfile
import traceback
import unittest
from typing import Any
from unittest import mock

from shapein3d.contracts import (
    AnalysisResult,
    DocumentInput,
    ImageInput,
    MediaKind,
    UploadSource,
    VideoInput,
)
from shapein3d.ingestion.errors import IngestionError, IngestionErrorCode
from shapein3d.ingestion.limits import IngestionLimits
from shapein3d.ingestion.sniff import SUPPORTED_MEDIA_TYPES
from shapein3d.ingestion import uploads
from shapein3d.ingestion.uploads import _ingest_stream, ingest_upload

# Leading bytes of each supported type.
HEADS: dict[str, bytes] = {
    "image/jpeg": b"\xff\xd8\xff\xe0\x00\x10JFIF\x00",
    "image/png": b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR",
    "image/webp": b"RIFF\x24\x00\x00\x00WEBPVP8 ",
    "video/mp4": b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00",
    "video/quicktime": b"\x00\x00\x00\x14ftypqt  \x20\x05\x03\x00",
    "application/pdf": b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n",
}
EXPECTED: dict[str, tuple[type, MediaKind]] = {
    "image/jpeg": (ImageInput, MediaKind.IMAGE),
    "image/png": (ImageInput, MediaKind.IMAGE),
    "image/webp": (ImageInput, MediaKind.IMAGE),
    "video/mp4": (VideoInput, MediaKind.VIDEO),
    "video/quicktime": (VideoInput, MediaKind.VIDEO),
    "application/pdf": (DocumentInput, MediaKind.DOCUMENT),
}
# Every byte value, so preservation is checked for all of them.
PAYLOAD = bytes(range(256)) * 9
LIMITS = IngestionLimits(max_bytes=1 << 20)
JPEG = b"\xff\xd8\xff"
# Exactly 12-byte heads, for boundaries around the detection head size.
WEBP_12 = HEADS["image/webp"][:12]
MP4_12 = HEADS["video/mp4"][:12]


class RecordingStream:
    """A non-seekable stream that records every read request.

    max_per_read limits how many bytes one read returns, to imitate short
    reads. seek and tell raise, as on a pipe or socket.
    """

    def __init__(self, data: bytes, max_per_read: int | None = None, events: list[str] | None = None) -> None:
        self._data = data
        self._position = 0
        self._max_per_read = max_per_read
        self.requests: list[int] = []
        self.returned_before: list[int] = []
        self.bytes_returned = 0
        self.events = events if events is not None else []

    def read(self, size: int) -> bytes:
        self.requests.append(size)
        self.returned_before.append(self.bytes_returned)
        self.events.append("read")
        count = size if self._max_per_read is None else min(size, self._max_per_read)
        chunk = self._data[self._position : self._position + count]
        self._position += len(chunk)
        self.bytes_returned += len(chunk)
        return chunk

    def seek(self, *args: Any) -> int:
        raise io.UnsupportedOperation("not seekable")

    def tell(self) -> int:
        raise io.UnsupportedOperation("not seekable")


class RecordingSink(io.BytesIO):
    """A BytesIO sink that records writes and flushes."""

    def __init__(self, events: list[str] | None = None) -> None:
        super().__init__()
        self.writes: list[int] = []
        self.flushes = 0
        self.events = events if events is not None else []

    def write(self, data: Any) -> int:
        self.writes.append(len(data))
        self.events.append("write")
        return super().write(data)

    def flush(self) -> None:
        self.flushes += 1
        self.events.append("flush")
        super().flush()


def upload(data: bytes, limits: IngestionLimits = LIMITS, **options: Any) -> tuple[Any, RecordingStream, RecordingSink]:
    stream = RecordingStream(data, max_per_read=options.pop("max_per_read", None))
    sink = RecordingSink()
    return ingest_upload(stream, sink, limits=limits, **options), stream, sink


class RejectionTestCase(unittest.TestCase):
    def assert_rejected(
        self, data: bytes, code: IngestionErrorCode, limits: IngestionLimits = LIMITS, **options: Any
    ) -> tuple[IngestionError, RecordingStream, RecordingSink]:
        stream = RecordingStream(data, max_per_read=options.pop("max_per_read", None))
        sink = RecordingSink()
        with self.assertRaises(IngestionError) as ctx:
            ingest_upload(stream, sink, limits=limits, **options)
        self.assertIs(ctx.exception.code, code)
        return ctx.exception, stream, sink


class SuccessTests(unittest.TestCase):
    def test_every_supported_type(self) -> None:
        self.assertEqual(set(HEADS), SUPPORTED_MEDIA_TYPES)
        for media_type, head in HEADS.items():
            data = head + PAYLOAD
            with self.subTest(media_type=media_type):
                media, _stream, sink = upload(data)
                input_class, kind = EXPECTED[media_type]
                self.assertIs(type(media), input_class)
                self.assertIs(media.kind, kind)
                self.assertEqual(media.media_type, media_type)
                self.assertEqual(media.byte_size, len(data))
                self.assertEqual(media.sha256, hashlib.sha256(data).hexdigest())
                self.assertEqual(sink.getvalue(), data)
                self.assertIsInstance(media.source, UploadSource)
                self.assertIsNone(media.source.original_filename)

    def test_metadata_fields_stay_none(self) -> None:
        for media_type, head in HEADS.items():
            media, _stream, _sink = upload(head + PAYLOAD)
            fields = set(type(media).model_fields) - {"id", "kind", "source", "media_type", "byte_size", "sha256"}
            with self.subTest(media_type=media_type):
                for field in fields:
                    self.assertIsNone(getattr(media, field), field)
        image, _, _ = upload(HEADS["image/png"])
        self.assertIsNone(image.image_size)
        video, _, _ = upload(HEADS["video/mp4"])
        self.assertEqual(
            (video.frame_size, video.frame_count, video.duration_seconds, video.frame_rate),
            (None, None, None, None),
        )

    def test_head_only_content(self) -> None:
        for media_type, head in HEADS.items():
            with self.subTest(media_type=media_type):
                media, _stream, sink = upload(head)
                self.assertEqual((media.media_type, media.byte_size), (media_type, len(head)))
                self.assertEqual(sink.getvalue(), head)

    def test_sink_is_flushed_once_after_the_last_write(self) -> None:
        events: list[str] = []
        stream = RecordingStream(HEADS["application/pdf"] + PAYLOAD, events=events)
        sink = RecordingSink(events=events)
        ingest_upload(stream, sink, limits=IngestionLimits(max_bytes=10_000, chunk_size=100))
        self.assertEqual(sink.flushes, 1)
        self.assertEqual(events[-1], "flush")

    def test_stream_and_sink_are_not_closed(self) -> None:
        stream = io.BytesIO(HEADS["image/png"] + PAYLOAD)
        sink = io.BytesIO()
        ingest_upload(stream, sink, limits=LIMITS)
        self.assertFalse(stream.closed)
        self.assertFalse(sink.closed)

    def test_ids_are_generated(self) -> None:
        first, _, _ = upload(HEADS["image/png"])
        second, _, _ = upload(HEADS["image/png"])
        self.assertNotEqual(first.id, second.id)

    def test_writes_start_at_the_current_sink_position(self) -> None:
        # The SDK does not inspect earlier contents; byte_size and sha256
        # describe only the bytes this ingestion writes.
        data = HEADS["image/jpeg"] + PAYLOAD
        sink = io.BytesIO()
        sink.write(b"PREFIX")
        media = ingest_upload(io.BytesIO(data), sink, limits=LIMITS)
        self.assertEqual(sink.getvalue(), b"PREFIX" + data)
        self.assertEqual(media.byte_size, len(data))
        self.assertEqual(media.sha256, hashlib.sha256(data).hexdigest())

    def test_result_is_accepted_inside_an_analysis_result(self) -> None:
        image, _, _ = upload(HEADS["image/jpeg"] + PAYLOAD, original_filename="bracket.jpg")
        video, _, _ = upload(HEADS["video/mp4"] + PAYLOAD)
        document, _, _ = upload(HEADS["application/pdf"] + PAYLOAD)
        result = AnalysisResult(
            schema_version=1,
            media_inputs=(image, video, document),
            targets=[{"id": "00000000-0000-4000-8000-000000000001", "label": "bracket"}],
            detections=[
                {"target_id": "00000000-0000-4000-8000-000000000001", "media": {"input_id": str(image.id)}}
            ],
        )
        self.assertEqual(result.media_inputs, (image, video, document))
        restored = AnalysisResult.model_validate_json(result.model_dump_json())
        self.assertEqual(restored, result)

    def test_pipeline_accepts_a_prepared_source(self) -> None:
        data = HEADS["image/webp"] + PAYLOAD
        source = UploadSource(kind="upload", original_filename="photo.webp")
        sink = io.BytesIO()
        media = _ingest_stream(io.BytesIO(data), sink, source, limits=LIMITS, expected_kind=None)
        # Contracts revalidate nested instances, so the source is an equal copy.
        self.assertEqual(media.source, source)
        self.assertEqual(media.sha256, hashlib.sha256(data).hexdigest())


class FilenameTests(RejectionTestCase):
    def test_none_stays_none(self) -> None:
        media, _, _ = upload(HEADS["image/png"], original_filename=None)
        self.assertIsNone(media.source.original_filename)

    def test_unicode_names_are_kept_exactly(self) -> None:
        for name in (
            "bracket.jpg",
            "Fotografía del soporte.JPG",
            "Fotografi\u0301a.jpg",  # decomposed, not NFC
            "部品の写真.png",
            "📷 shelf bracket (2).heic",
            "👨\u200d👩\u200d👧 family.jpg",
            "  spaces around  ",
            "no-extension",
        ):
            with self.subTest(name=name):
                media, _, _ = upload(HEADS["image/png"], original_filename=name)
                self.assertEqual(media.source.original_filename, name)

    def test_name_does_not_affect_the_media_type(self) -> None:
        media, _, _ = upload(HEADS["application/pdf"], original_filename="photo.jpg")
        self.assertEqual(media.media_type, "application/pdf")

    def test_invalid_names_are_rejected_before_reading(self) -> None:
        for name in ("a/b.jpg", "a\\b.jpg", "a\x00b.jpg", "a\nb.jpg", "a\u202egpj.exe", "a\u2028b", "", "   ", b"a.jpg", 42):
            with self.subTest(name=name):
                error, stream, sink = self.assert_rejected(
                    HEADS["image/jpeg"], IngestionErrorCode.INVALID_FILENAME, original_filename=name
                )
                self.assertEqual(stream.requests, [])
                self.assertEqual(sink.writes, [])
                if isinstance(name, str) and name.strip():
                    self.assertNotIn(name, str(error))
                    self.assertNotIn(name, repr(error))
                self.assertIsNone(error.__cause__)
                self.assertIsNone(error.__context__)


class ContentTests(RejectionTestCase):
    def test_empty_input(self) -> None:
        _error, stream, sink = self.assert_rejected(b"", IngestionErrorCode.EMPTY_CONTENT)
        self.assertEqual(sink.writes, [])
        self.assertEqual(stream.bytes_returned, 0)

    def test_unsupported_media_types(self) -> None:
        for data in (
            b"<svg xmlns='http://www.w3.org/2000/svg'/>",
            b"<!DOCTYPE html><html></html>",
            b"plain text upload",
            b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00",
            b"GIF89a\x01\x00\x01\x00",
            b"\x00",
            b"\xff\xd8",  # truncated JPEG signature
        ):
            with self.subTest(data=data[:12]):
                _error, _stream, sink = self.assert_rejected(data, IngestionErrorCode.UNSUPPORTED_MEDIA_TYPE)
                self.assertEqual(sink.writes, [])

    def test_allowed_media_types_restrict_supported_types(self) -> None:
        limits = IngestionLimits(max_bytes=1 << 20, allowed_media_types=frozenset({"image/png", "application/pdf"}))
        for media_type, head in HEADS.items():
            with self.subTest(media_type=media_type):
                if media_type in limits.allowed_media_types:
                    media, _, _ = upload(head + PAYLOAD, limits=limits)
                    self.assertEqual(media.media_type, media_type)
                else:
                    _error, _stream, sink = self.assert_rejected(
                        head + PAYLOAD, IngestionErrorCode.UNSUPPORTED_MEDIA_TYPE, limits=limits
                    )
                    self.assertEqual(sink.writes, [])

    def test_expected_kind_matches(self) -> None:
        for media_type, head in HEADS.items():
            _input_class, kind = EXPECTED[media_type]
            with self.subTest(media_type=media_type):
                media, _, _ = upload(head, expected_kind=kind)
                self.assertIs(media.kind, kind)

    def test_expected_kind_mismatches(self) -> None:
        for media_type, head in HEADS.items():
            _input_class, kind = EXPECTED[media_type]
            for other in MediaKind:
                if other is kind:
                    continue
                with self.subTest(media_type=media_type, expected=other.value):
                    _error, _stream, sink = self.assert_rejected(
                        head + PAYLOAD, IngestionErrorCode.MEDIA_KIND_MISMATCH, expected_kind=other
                    )
                    self.assertEqual(sink.writes, [])

    def test_unsupported_type_is_reported_before_kind(self) -> None:
        self.assert_rejected(b"<svg/>", IngestionErrorCode.UNSUPPORTED_MEDIA_TYPE, expected_kind=MediaKind.IMAGE)


class StreamTests(RejectionTestCase):
    def test_non_seekable_stream(self) -> None:
        data = HEADS["video/quicktime"] + PAYLOAD
        media, stream, sink = upload(data)
        self.assertEqual(sink.getvalue(), data)
        self.assertEqual(media.byte_size, len(data))
        with self.assertRaises(io.UnsupportedOperation):
            stream.seek(0)

    def test_short_reads(self) -> None:
        for media_type, head in HEADS.items():
            data = head + PAYLOAD[:500]
            for max_per_read in (1, 2, 5, 11):
                with self.subTest(media_type=media_type, max_per_read=max_per_read):
                    media, _stream, sink = upload(data, max_per_read=max_per_read)
                    self.assertEqual(sink.getvalue(), data)
                    self.assertEqual(media.sha256, hashlib.sha256(data).hexdigest())

    def test_no_write_before_the_head_is_validated(self) -> None:
        events: list[str] = []
        stream = RecordingStream(HEADS["image/png"] + PAYLOAD, max_per_read=1, events=events)
        sink = RecordingSink(events=events)
        ingest_upload(stream, sink, limits=LIMITS)
        first_write = events.index("write")
        self.assertEqual(events[:first_write], ["read"] * 12)
        self.assertEqual(sum(stream.requests[:first_write]), sum(range(1, 13)))
        self.assertEqual(sink.writes[0], 12)

    def test_head_requests_never_exceed_the_head_size(self) -> None:
        stream = RecordingStream(HEADS["image/jpeg"] + PAYLOAD, max_per_read=4)
        sink = RecordingSink()
        ingest_upload(stream, sink, limits=LIMITS)
        self.assertEqual(stream.requests[:3], [12, 8, 4])

    def test_invalid_read_results_are_rejected(self) -> None:
        class BadStream:
            def __init__(self, result: Any) -> None:
                self.result = result

            def read(self, size: int) -> Any:
                return self.result

        for result in ("text", bytearray(b"\xff\xd8\xff"), memoryview(b"\xff\xd8\xff"), None, b"x" * 13):
            with self.subTest(result=type(result).__name__):
                sink = RecordingSink()
                with self.assertRaises(IngestionError) as ctx:
                    ingest_upload(BadStream(result), sink, limits=LIMITS)
                self.assertIs(ctx.exception.code, IngestionErrorCode.INVALID_STREAM)
                self.assertEqual(sink.writes, [])

    def test_stream_preconditions(self) -> None:
        class NoRead:
            pass

        closed = io.BytesIO(HEADS["image/png"])
        closed.close()
        for stream in (NoRead(), closed, io.BufferedWriter(io.BytesIO())):
            with self.subTest(stream=type(stream).__name__):
                with self.assertRaises(IngestionError) as ctx:
                    ingest_upload(stream, RecordingSink(), limits=LIMITS)  # type: ignore[arg-type]
                self.assertIs(ctx.exception.code, IngestionErrorCode.INVALID_STREAM)

    def test_sink_preconditions(self) -> None:
        class NoFlush:
            def write(self, data: bytes) -> int:
                return len(data)

        class NoWrite:
            def flush(self) -> None:
                pass

        closed = io.BytesIO()
        closed.close()
        read_only = io.BufferedReader(io.BytesIO(b""))
        for sink in (NoFlush(), NoWrite(), closed, read_only):
            with self.subTest(sink=type(sink).__name__):
                stream = RecordingStream(HEADS["image/png"])
                with self.assertRaises(IngestionError) as ctx:
                    ingest_upload(stream, sink, limits=LIMITS)  # type: ignore[arg-type]
                self.assertIs(ctx.exception.code, IngestionErrorCode.INVALID_STREAM)
                self.assertEqual(stream.requests, [])



class ArgumentTests(unittest.TestCase):
    def test_limits_must_be_ingestion_limits(self) -> None:
        for limits in (None, 1000, {"max_bytes": 1000}):
            with self.subTest(limits=limits):
                stream = RecordingStream(HEADS["image/png"])
                with self.assertRaises(TypeError):
                    ingest_upload(stream, RecordingSink(), limits=limits)  # type: ignore[arg-type]
                self.assertEqual(stream.requests, [])

    def test_expected_kind_must_be_a_media_kind(self) -> None:
        for kind in ("image", 1, MediaKind):
            with self.subTest(kind=kind):
                stream = RecordingStream(HEADS["image/png"])
                with self.assertRaises(TypeError):
                    ingest_upload(stream, RecordingSink(), limits=LIMITS, expected_kind=kind)  # type: ignore[arg-type]
                self.assertEqual(stream.requests, [])

    def test_options_are_keyword_only(self) -> None:
        with self.assertRaises(TypeError):
            ingest_upload(io.BytesIO(HEADS["image/png"]), io.BytesIO(), LIMITS)  # type: ignore[misc]


class SizeLimitTests(RejectionTestCase):
    def check_boundary(self, max_bytes: int, data: bytes, accepted: bool, chunk_size: int = 64 * 1024) -> None:
        limits = IngestionLimits(max_bytes=max_bytes, chunk_size=chunk_size)
        if accepted:
            media, stream, sink = upload(data, limits=limits)
            self.assertEqual(sink.getvalue(), data)
            self.assertEqual(media.byte_size, len(data))
        else:
            _error, stream, sink = self.assert_rejected(data, IngestionErrorCode.TOO_LARGE, limits=limits)
        self.assertLessEqual(stream.bytes_returned, max_bytes + 1)
        self.assertLessEqual(len(sink.getvalue()), max_bytes)
        # Every request stays within the remaining allowance plus one byte.
        for request, before in zip(stream.requests, stream.returned_before):
            self.assertLessEqual(request, max_bytes - before + 1)

    def test_max_bytes_1(self) -> None:
        limits = IngestionLimits(max_bytes=1)
        _error, stream, sink = self.assert_rejected(b"\xff", IngestionErrorCode.UNSUPPORTED_MEDIA_TYPE, limits=limits)
        self.assertEqual(stream.requests[0], 2)
        _error, stream, sink = self.assert_rejected(JPEG + PAYLOAD, IngestionErrorCode.TOO_LARGE, limits=limits)
        self.assertEqual(stream.bytes_returned, 2)
        self.assertEqual(sink.writes, [])

    def test_max_bytes_3(self) -> None:
        self.check_boundary(3, JPEG, accepted=True)
        self.check_boundary(3, JPEG + b"\x00", accepted=False)
        _error, stream, sink = self.assert_rejected(JPEG + PAYLOAD, IngestionErrorCode.TOO_LARGE, limits=IngestionLimits(max_bytes=3))
        self.assertEqual(stream.bytes_returned, 4)
        self.assertEqual(sink.writes, [])

    def test_max_bytes_5(self) -> None:
        self.check_boundary(5, b"%PDF-", accepted=True)
        _error, stream, sink = self.assert_rejected(
            HEADS["image/png"], IngestionErrorCode.TOO_LARGE, limits=IngestionLimits(max_bytes=5)
        )
        self.assertEqual(stream.bytes_returned, 6)
        self.assertEqual(sink.writes, [])

    def test_max_bytes_11(self) -> None:
        self.check_boundary(11, JPEG + PAYLOAD[:8], accepted=True)
        _error, stream, sink = self.assert_rejected(
            JPEG + PAYLOAD[:9], IngestionErrorCode.TOO_LARGE, limits=IngestionLimits(max_bytes=11)
        )
        self.assertEqual(stream.bytes_returned, 12)
        self.assertEqual(sink.writes, [])

    def test_max_bytes_12(self) -> None:
        self.check_boundary(12, WEBP_12, accepted=True)
        self.check_boundary(12, MP4_12, accepted=True)
        self.check_boundary(12, WEBP_12 + b"\x00", accepted=False)

    def test_max_bytes_13(self) -> None:
        self.check_boundary(13, MP4_12 + b"\x00", accepted=True)
        self.check_boundary(13, MP4_12 + b"\x00\x00", accepted=False)

    def test_too_large_is_reported_before_the_type(self) -> None:
        self.assert_rejected(b"<svg/>", IngestionErrorCode.TOO_LARGE, limits=IngestionLimits(max_bytes=3))

    def test_many_chunks_at_the_limit(self) -> None:
        data = HEADS["application/pdf"] + PAYLOAD
        for chunk_size in (1, 7, 64, 4096):
            with self.subTest(chunk_size=chunk_size):
                self.check_boundary(len(data), data, accepted=True, chunk_size=chunk_size)
                self.check_boundary(len(data) - 1, data, accepted=False, chunk_size=chunk_size)

    def test_oversized_upload_never_writes_past_the_limit(self) -> None:
        data = HEADS["video/mp4"] + PAYLOAD * 4
        for max_bytes in (12, 13, 100, 1000, len(data) - 1):
            with self.subTest(max_bytes=max_bytes):
                limits = IngestionLimits(max_bytes=max_bytes, chunk_size=97)
                _error, stream, sink = self.assert_rejected(data, IngestionErrorCode.TOO_LARGE, limits=limits)
                self.assertEqual(stream.bytes_returned, max_bytes + 1)
                self.assertEqual(sink.getvalue(), data[: len(sink.getvalue())])
                self.assertLessEqual(len(sink.getvalue()), max_bytes)

    def test_chunk_size_larger_than_max_bytes(self) -> None:
        png = HEADS["image/png"]
        self.check_boundary(50, png + PAYLOAD[: 50 - len(png)], accepted=True, chunk_size=1 << 20)
        self.check_boundary(50, png + PAYLOAD[: 51 - len(png)], accepted=False, chunk_size=1 << 20)

    def test_declared_length_is_ignored(self) -> None:
        # A stream that claims a small length is still limited by what it returns.
        class LyingStream(RecordingStream):
            content_length = 10

        stream = LyingStream(HEADS["image/png"] + PAYLOAD)
        with self.assertRaises(IngestionError) as ctx:
            ingest_upload(stream, RecordingSink(), limits=IngestionLimits(max_bytes=100))
        self.assertIs(ctx.exception.code, IngestionErrorCode.TOO_LARGE)
        self.assertEqual(stream.bytes_returned, 101)


# Step 3: partial writes, failure mapping, privacy and ownership.

DATA = HEADS["application/pdf"] + PAYLOAD
SMALL_CHUNKS = IngestionLimits(max_bytes=1 << 20, chunk_size=97)


class PartialSink:
    """A sink that accepts at most a scripted number of bytes per write.

    accept(len) returns how many bytes to take. Every argument passed to
    write is recorded. Forbidden calls (seek, tell, truncate, close) are
    recorded instead of performed.
    """

    def __init__(self, accept: Any) -> None:
        self.buffer = bytearray()
        self.accept = accept
        self.calls: list[bytes] = []
        self.flushes = 0
        self.forbidden: list[str] = []
        self.closed = False

    def write(self, data: Any) -> Any:
        self.calls.append(data)
        if len(self.calls) > 50_000:
            raise AssertionError("the write loop did not stop")
        result = self.accept(len(data))
        if type(result) is int and 0 < result <= len(data):
            self.buffer += data[:result]
        return result

    def flush(self) -> None:
        self.flushes += 1

    def writable(self) -> bool:
        return True

    def seek(self, *args: Any) -> None:
        self.forbidden.append("seek")

    def tell(self) -> None:
        self.forbidden.append("tell")

    def truncate(self, *args: Any) -> None:
        self.forbidden.append("truncate")

    def close(self) -> None:
        self.forbidden.append("close")


class StrictStream(RecordingStream):
    """A recording stream that records forbidden calls and can fail on a read."""

    def __init__(self, data: bytes, fail_on_read: int | None = None, error: BaseException | None = None, **options: Any) -> None:
        super().__init__(data, **options)
        self.fail_on_read = fail_on_read
        self.error = error
        self.forbidden: list[str] = []
        self.closed = False

    def read(self, size: int) -> bytes:
        if self.fail_on_read is not None and len(self.requests) + 1 == self.fail_on_read:
            self.requests.append(size)
            raise self.error  # type: ignore[misc]
        return super().read(size)

    def readable(self) -> bool:
        return True

    def seek(self, *args: Any) -> int:
        self.forbidden.append("seek")
        return 0

    def tell(self) -> int:
        self.forbidden.append("tell")
        return 0

    def truncate(self, *args: Any) -> None:
        self.forbidden.append("truncate")

    def close(self) -> None:
        self.forbidden.append("close")


class FailingSink(PartialSink):
    """A sink that raises error on a chosen write call, or on flush."""

    def __init__(self, error: BaseException, fail_on_write: int | None = None, fail_on_flush: bool = False) -> None:
        super().__init__(lambda size: size)
        self.error = error
        self.fail_on_write = fail_on_write
        self.fail_on_flush = fail_on_flush

    def write(self, data: Any) -> Any:
        if self.fail_on_write is not None and len(self.calls) + 1 == self.fail_on_write:
            self.calls.append(data)
            raise self.error
        return super().write(data)

    def flush(self) -> None:
        if self.fail_on_flush:
            raise self.error
        super().flush()


def cycle(*sizes: int) -> Any:
    """accept() that takes the sizes in turn, capped at the bytes offered."""
    state = {"call": 0}

    def accept(size: int) -> int:
        value = sizes[state["call"] % len(sizes)]
        state["call"] += 1
        return min(value, size)

    return accept


class PartialWriteTests(unittest.TestCase):
    def ingest(self, sink: PartialSink, data: bytes = DATA, limits: IngestionLimits = SMALL_CHUNKS) -> Any:
        return ingest_upload(StrictStream(data), sink, limits=limits)

    def assert_copied(self, sink: PartialSink, media: Any, data: bytes = DATA) -> None:
        self.assertEqual(bytes(sink.buffer), data)
        self.assertEqual(media.byte_size, len(data))
        self.assertEqual(media.sha256, hashlib.sha256(data).hexdigest())
        self.assertEqual(sink.flushes, 1)
        self.assertTrue(all(type(call) is bytes for call in sink.calls), "write received non-bytes")

    def test_one_byte_per_write(self) -> None:
        sink = PartialSink(lambda size: 1)
        media = self.ingest(sink)
        self.assert_copied(sink, media)
        self.assertEqual(len(sink.calls), len(DATA))

    def test_writes_accepting_all_but_one_byte(self) -> None:
        sink = PartialSink(lambda size: max(size - 1, 1))
        media = self.ingest(sink)
        self.assert_copied(sink, media)
        # Each chunk takes two writes: n - 1 bytes, then the last byte.
        self.assertGreater(len(sink.calls), len(DATA) // 97)

    def test_several_partial_writes_before_a_chunk_completes(self) -> None:
        sink = PartialSink(cycle(3, 1, 5, 2))
        media = self.ingest(sink)
        self.assert_copied(sink, media)

    def test_remaining_bytes_are_passed_as_exact_slices(self) -> None:
        sink = PartialSink(cycle(5, 4))
        media = self.ingest(sink, data=JPEG + b"abcdefghij", limits=LIMITS)
        self.assert_copied(sink, media, data=JPEG + b"abcdefghij")
        head = JPEG + b"abcdefghi"
        self.assertEqual(sink.calls[:3], [head, head[5:], head[9:]])

    def test_partial_writes_with_a_large_chunk(self) -> None:
        data = HEADS["video/mp4"] + PAYLOAD * 8
        sink = PartialSink(cycle(1000, 1, 4096))
        media = self.ingest(sink, data=data, limits=IngestionLimits(max_bytes=1 << 20, chunk_size=1 << 16))
        self.assert_copied(sink, media, data=data)

    def test_zero_byte_writes_fail_instead_of_retrying_forever(self) -> None:
        # A sink that keeps reporting 0 must be rejected on its first call.
        sink = PartialSink(lambda size: 0)
        with self.assertRaises(IngestionError) as ctx:
            self.ingest(sink)
        self.assertIs(ctx.exception.code, IngestionErrorCode.INVALID_STREAM)
        self.assertEqual(len(sink.calls), 1)
    def test_invalid_write_results(self) -> None:
        for result_of in (
            lambda size: 0,
            lambda size: None,
            lambda size: True,
            lambda size: False,
            lambda size: -1,
            lambda size: size + 1,
            lambda size: float(size),
            lambda size: str(size),
        ):
            for after_partial in (False, True):
                calls = {"count": 0}

                def accept(size: int, result_of: Any = result_of, after_partial: bool = after_partial) -> Any:
                    calls["count"] += 1
                    if after_partial and calls["count"] == 1:
                        return 1
                    return result_of(size)

                sink = PartialSink(accept)
                with self.subTest(result=repr(result_of(4)), after_partial=after_partial):
                    with self.assertRaises(IngestionError) as ctx:
                        self.ingest(sink)
                    self.assertIs(ctx.exception.code, IngestionErrorCode.INVALID_STREAM)
                    self.assertEqual(sink.flushes, 0)
                    self.assertLessEqual(len(sink.buffer), len(DATA))
                    self.assertEqual(bytes(sink.buffer), DATA[: len(sink.buffer)])


    def test_chunks_are_hashed_only_after_they_are_fully_written(self) -> None:
        # Record every digest update next to the bytes the sink has accepted,
        # with a sink that writes chunks in pieces and fails part-way through.
        updates: list[tuple[int, int]] = []
        real_sha256 = hashlib.sha256

        class RecordingDigest:
            def __init__(self) -> None:
                self._digest = real_sha256()

            def update(self, data: bytes) -> None:
                updates.append((len(data), len(sink.buffer)))
                self._digest.update(data)

            def hexdigest(self) -> str:
                return self._digest.hexdigest()

        calls = {"count": 0}

        def accept(size: int) -> int:
            calls["count"] += 1
            if calls["count"] == 9:
                raise OSError("disk full")
            return min(size, 30)

        sink = PartialSink(accept)
        with mock.patch.object(uploads.hashlib, "sha256", RecordingDigest):
            with self.assertRaises(IngestionError) as ctx:
                self.ingest(sink)
        self.assertIs(ctx.exception.code, IngestionErrorCode.WRITE_FAILED)
        hashed = 0
        for length, accepted in updates:
            hashed += length
            # When a chunk is hashed, the sink already holds all of it.
            self.assertEqual(accepted, hashed)
        # The chunk being written when the sink failed was never hashed.
        self.assertLess(hashed, len(sink.buffer) + 1)
        self.assertGreater(len(sink.buffer) - hashed, 0)

class ExceptionMappingTests(unittest.TestCase):
    def assert_wrapped(self, code: IngestionErrorCode, stream: Any, sink: Any, cause: BaseException) -> IngestionError:
        with self.assertRaises(IngestionError) as ctx:
            ingest_upload(stream, sink, limits=SMALL_CHUNKS)
        self.assertIs(ctx.exception.code, code)
        self.assertIs(ctx.exception.__cause__, cause)
        self.assertNotIn(str(cause), str(ctx.exception))
        return ctx.exception

    def test_os_error_while_reading(self) -> None:
        # Read 1 is the head; reads 2 and 3 are chunks; each is written before the next read.
        for fail_on_read, writes in ((1, 0), (4, 3)):
            cause = OSError("connection reset by peer")
            stream = StrictStream(DATA, fail_on_read=fail_on_read, error=cause)
            sink = PartialSink(lambda size: size)
            with self.subTest(fail_on_read=fail_on_read):
                self.assert_wrapped(IngestionErrorCode.READ_FAILED, stream, sink, cause)
                self.assertEqual(len(sink.calls), writes)
                self.assertEqual(sink.flushes, 0)

    def test_os_error_while_writing(self) -> None:
        for fail_on_write in (1, 3):
            cause = OSError(28, "No space left on device")
            sink = FailingSink(cause, fail_on_write=fail_on_write)
            with self.subTest(fail_on_write=fail_on_write):
                self.assert_wrapped(IngestionErrorCode.WRITE_FAILED, StrictStream(DATA), sink, cause)
                self.assertEqual(bytes(sink.buffer), DATA[: len(sink.buffer)])
                self.assertEqual(sink.flushes, 0)

    def test_os_error_while_flushing(self) -> None:
        cause = OSError(5, "Input/output error")
        sink = FailingSink(cause, fail_on_flush=True)
        self.assert_wrapped(IngestionErrorCode.WRITE_FAILED, StrictStream(DATA), sink, cause)
        self.assertEqual(bytes(sink.buffer), DATA)

    def test_os_error_subclasses_are_mapped(self) -> None:
        for cause in (ConnectionResetError("reset"), TimeoutError("timed out"), BlockingIOError("would block")):
            with self.subTest(cause=type(cause).__name__):
                stream = StrictStream(DATA, fail_on_read=2, error=cause)
                self.assert_wrapped(IngestionErrorCode.READ_FAILED, stream, PartialSink(lambda size: size), cause)

    def test_value_and_type_errors_become_invalid_stream(self) -> None:
        for error_type in (ValueError, TypeError):
            for operation in ("first read", "later read", "first write", "later write", "flush"):
                cause = error_type(f"{operation} failed")
                if operation == "first read":
                    stream, sink = StrictStream(DATA, fail_on_read=1, error=cause), PartialSink(lambda size: size)
                elif operation == "later read":
                    stream, sink = StrictStream(DATA, fail_on_read=3, error=cause), PartialSink(lambda size: size)
                elif operation == "first write":
                    stream, sink = StrictStream(DATA), FailingSink(cause, fail_on_write=1)
                elif operation == "later write":
                    stream, sink = StrictStream(DATA), FailingSink(cause, fail_on_write=4)
                else:
                    stream, sink = StrictStream(DATA), FailingSink(cause, fail_on_flush=True)
                with self.subTest(error=error_type.__name__, operation=operation):
                    self.assert_wrapped(IngestionErrorCode.INVALID_STREAM, stream, sink, cause)

    def test_real_closed_and_text_mode_objects(self) -> None:
        # A sink closed during ingestion raises ValueError from write.
        sink = io.BytesIO()

        class ClosingStream(StrictStream):
            def read(self, size: int) -> bytes:
                if len(self.requests) == 2:
                    sink.close()
                return super().read(size)

        with self.assertRaises(IngestionError) as ctx:
            ingest_upload(ClosingStream(DATA), sink, limits=SMALL_CHUNKS)
        self.assertIs(ctx.exception.code, IngestionErrorCode.INVALID_STREAM)
        self.assertIsInstance(ctx.exception.__cause__, ValueError)

        # A text-mode sink raises TypeError when given bytes.
        with self.assertRaises(IngestionError) as ctx:
            ingest_upload(StrictStream(DATA), io.StringIO(), limits=SMALL_CHUNKS)
        self.assertIs(ctx.exception.code, IngestionErrorCode.INVALID_STREAM)
        self.assertIsInstance(ctx.exception.__cause__, TypeError)

        # A text-mode input stream returns str, which is rejected.
        with self.assertRaises(IngestionError) as ctx:
            ingest_upload(io.StringIO("%PDF-1.7"), io.BytesIO(), limits=SMALL_CHUNKS)
        self.assertIs(ctx.exception.code, IngestionErrorCode.INVALID_STREAM)

    def test_unexpected_exceptions_propagate_unchanged(self) -> None:
        for error_type in (RuntimeError, KeyboardInterrupt, LookupError, AttributeError):
            for operation in ("read", "write", "flush"):
                cause = error_type(f"{operation} bug")
                if operation == "read":
                    stream, sink = StrictStream(DATA, fail_on_read=2, error=cause), PartialSink(lambda size: size)
                elif operation == "write":
                    stream, sink = StrictStream(DATA), FailingSink(cause, fail_on_write=2)
                else:
                    stream, sink = StrictStream(DATA), FailingSink(cause, fail_on_flush=True)
                with self.subTest(error=error_type.__name__, operation=operation):
                    with self.assertRaises(error_type) as ctx:
                        ingest_upload(stream, sink, limits=SMALL_CHUNKS)
                    self.assertIs(ctx.exception, cause)
                    self.assertNotIsInstance(ctx.exception, IngestionError)


class PrivacyTests(unittest.TestCase):
    SECRET = "secret-customer-name\u202egpj.exe"

    def formatted(self, error: BaseException) -> str:
        return "".join(traceback.format_exception(error))

    def test_filename_errors_carry_no_name_or_pydantic_error(self) -> None:
        for name in (self.SECRET, "private/path/report.pdf", "line\nbreak.jpg", "C:\\Users\\me\\photo.jpg"):
            with self.subTest(name=ascii(name)):
                with self.assertRaises(IngestionError) as ctx:
                    ingest_upload(StrictStream(DATA), PartialSink(lambda size: size), limits=LIMITS, original_filename=name)
                error = ctx.exception
                self.assertIs(error.code, IngestionErrorCode.INVALID_FILENAME)
                self.assertIsNone(error.__cause__)
                self.assertIsNone(error.__context__)
                text = self.formatted(error)
                for fragment in ("secret", "private", "Users", "ValidationError", "pydantic", "input_value"):
                    self.assertNotIn(fragment, text)

    def test_contract_failures_carry_no_pydantic_error(self) -> None:
        # Pair the image type with the video contract, so building the
        # result fails validation, as an internal SDK bug would.
        broken = {**uploads._KINDS, "application": (MediaKind.DOCUMENT, VideoInput)}
        sink = PartialSink(lambda size: size)
        with mock.patch.object(uploads, "_KINDS", broken):
            with self.assertRaises(IngestionError) as ctx:
                ingest_upload(StrictStream(DATA), sink, limits=LIMITS, original_filename="customer-file.pdf")
        error = ctx.exception
        self.assertIs(error.code, IngestionErrorCode.INVALID_MEDIA_INPUT)
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)
        text = self.formatted(error)
        for fragment in ("customer-file", "ValidationError", "pydantic", "input_value", "document"):
            self.assertNotIn(fragment, text)

    def test_wrapped_errors_have_fixed_messages(self) -> None:
        cause = OSError("/srv/uploads/customer-file.pdf: disk full")
        with self.assertRaises(IngestionError) as ctx:
            ingest_upload(StrictStream(DATA), FailingSink(cause, fail_on_write=1), limits=LIMITS, original_filename="customer-file.pdf")
        self.assertEqual(str(ctx.exception), str(IngestionError(IngestionErrorCode.WRITE_FAILED)))
        self.assertNotIn("customer-file", str(ctx.exception))
        self.assertNotIn("customer-file", repr(ctx.exception))


class OwnershipTests(unittest.TestCase):
    def scenarios(self) -> list[tuple[str, StrictStream, PartialSink, IngestionErrorCode | None]]:
        return [
            ("success", StrictStream(DATA), PartialSink(cycle(7, 1)), None),
            ("empty", StrictStream(b""), PartialSink(lambda size: size), IngestionErrorCode.EMPTY_CONTENT),
            ("unsupported", StrictStream(b"<svg/>"), PartialSink(lambda size: size), IngestionErrorCode.UNSUPPORTED_MEDIA_TYPE),
            (
                "read failure",
                StrictStream(DATA, fail_on_read=3, error=OSError("reset")),
                PartialSink(lambda size: size),
                IngestionErrorCode.READ_FAILED,
            ),
            ("write failure", StrictStream(DATA), FailingSink(OSError("full"), fail_on_write=2), IngestionErrorCode.WRITE_FAILED),
            ("flush failure", StrictStream(DATA), FailingSink(OSError("io"), fail_on_flush=True), IngestionErrorCode.WRITE_FAILED),
            ("bad write result", StrictStream(DATA), PartialSink(lambda size: 0), IngestionErrorCode.INVALID_STREAM),
        ]

    def test_stream_and_sink_are_never_closed_sought_or_truncated(self) -> None:
        for name, stream, sink, code in self.scenarios():
            with self.subTest(scenario=name):
                if code is None:
                    ingest_upload(stream, sink, limits=SMALL_CHUNKS)
                else:
                    with self.assertRaises(IngestionError) as ctx:
                        ingest_upload(stream, sink, limits=SMALL_CHUNKS)
                    self.assertIs(ctx.exception.code, code)
                self.assertEqual(stream.forbidden, [])
                self.assertEqual(sink.forbidden, [])
                self.assertFalse(stream.closed)
                self.assertFalse(sink.closed)

    def test_real_io_objects_stay_open(self) -> None:
        for data, should_fail in ((DATA, False), (b"<svg/>", True), (DATA, True)):
            stream = io.BytesIO(data)
            sink = io.BytesIO()
            limits = IngestionLimits(max_bytes=100) if should_fail and data is DATA else SMALL_CHUNKS
            with self.subTest(should_fail=should_fail, length=len(data)):
                if should_fail:
                    with self.assertRaises(IngestionError):
                        ingest_upload(stream, sink, limits=limits)
                else:
                    ingest_upload(stream, sink, limits=limits)
                self.assertFalse(stream.closed)
                self.assertFalse(sink.closed)

    def test_flush_happens_only_after_successful_copying(self) -> None:
        for name, stream, sink, code in self.scenarios():
            with self.subTest(scenario=name):
                try:
                    ingest_upload(stream, sink, limits=SMALL_CHUNKS)
                except IngestionError:
                    pass
                self.assertEqual(sink.flushes, 1 if code is None else 0)

    def test_no_flush_when_the_limit_is_exceeded_mid_stream(self) -> None:
        for accept in (lambda size: size, cycle(3, 1)):
            sink = PartialSink(accept)
            with self.subTest():
                with self.assertRaises(IngestionError) as ctx:
                    ingest_upload(StrictStream(DATA), sink, limits=IngestionLimits(max_bytes=500, chunk_size=97))
                self.assertIs(ctx.exception.code, IngestionErrorCode.TOO_LARGE)
                self.assertGreater(len(sink.buffer), 0)
                self.assertEqual(sink.flushes, 0)
    def test_sink_never_exceeds_max_bytes(self) -> None:
        for max_bytes in (3, 12, 13, 500, len(DATA) - 1):
            for accept in (lambda size: size, lambda size: 1, cycle(3, 1, 5)):
                sink = PartialSink(accept)
                with self.subTest(max_bytes=max_bytes):
                    with self.assertRaises(IngestionError) as ctx:
                        ingest_upload(StrictStream(DATA), sink, limits=IngestionLimits(max_bytes=max_bytes, chunk_size=97))
                    self.assertIs(ctx.exception.code, IngestionErrorCode.TOO_LARGE)
                    self.assertLessEqual(len(sink.buffer), max_bytes)
                    self.assertEqual(bytes(sink.buffer), DATA[: len(sink.buffer)])

    def test_caller_can_discard_partial_output(self) -> None:
        # The application owns the sink, so it decides how to discard it.
        sink = io.BytesIO()
        stream = StrictStream(DATA, fail_on_read=5, error=OSError("reset"))
        with self.assertRaises(IngestionError) as ctx:
            ingest_upload(stream, sink, limits=SMALL_CHUNKS)
        self.assertIs(ctx.exception.code, IngestionErrorCode.READ_FAILED)
        self.assertGreater(len(sink.getvalue()), 0)
        self.assertEqual(sink.getvalue(), DATA[: len(sink.getvalue())])
        sink.seek(0)
        sink.truncate()
        self.assertEqual(sink.getvalue(), b"")

    def test_no_files_are_created(self) -> None:
        def forbidden(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("ingestion opened a file")

        with (
            mock.patch.object(builtins, "open", forbidden),
            mock.patch.object(io, "open", forbidden),
            mock.patch.object(os, "open", forbidden),
            mock.patch.object(tempfile, "mkstemp", forbidden),
            mock.patch.object(tempfile, "mkdtemp", forbidden),
            mock.patch.object(tempfile, "NamedTemporaryFile", forbidden),
            mock.patch.object(tempfile, "TemporaryFile", forbidden),
            mock.patch.object(tempfile, "SpooledTemporaryFile", forbidden),
        ):
            for name, stream, sink, code in self.scenarios():
                with self.subTest(scenario=name):
                    try:
                        ingest_upload(stream, sink, limits=SMALL_CHUNKS)
                    except IngestionError as error:
                        self.assertIs(error.code, code)


if __name__ == "__main__":
    unittest.main()
