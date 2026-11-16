"""Tests for shapein3d.intelligence.media_access: MediaReader and byte verification.

Most tests need no Pillow and no storage: the reader is a small in-memory class
and the fixtures are a few bytes long. The tests that prepare a real PNG are
skipped when Pillow (the ``images`` extra) is not installed, and the import
tests run in subprocesses so that they see a fresh ``sys.modules``.
"""

import ast
import hashlib
import importlib.util
import inspect
import io
import struct
import subprocess
import sys
import typing
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Protocol
from unittest import mock

import shapein3d.intelligence as intelligence
import shapein3d.intelligence.images as images_module
import shapein3d.intelligence.media_access as media_access
from shapein3d.contracts import ImageInput, VideoInput
from shapein3d.intelligence import (
    ImageLimits,
    ImagePreparer,
    IntelligenceError,
    IntelligenceErrorCode,
    PreparedImage,
    prepare_image,
)
from shapein3d.intelligence.errors import _MESSAGES
from shapein3d.intelligence.media_access import MediaReader, read_verified_media

HAVE_PILLOW = importlib.util.find_spec("PIL") is not None
requires_pillow = unittest.skipUnless(HAVE_PILLOW, "Pillow (the images extra) is not installed")

SOURCE = Path(media_access.__file__ or "")
MEDIA_ID = "00000000-0000-4000-8000-000000000011"
Code = IntelligenceErrorCode
SECRET = b"SECRET-PAYLOAD"
SMALL = ImageLimits(max_bytes=10)


def run(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60)


def media_for(data: bytes, **overrides: Any) -> ImageInput:
    values: dict[str, Any] = {
        "kind": "image",
        "id": MEDIA_ID,
        "source": {"kind": "upload", "original_filename": "SECRET-NAME.png"},
        "media_type": "image/png",
        "byte_size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    values.update(overrides)
    return ImageInput(**values)


def png(width: int, height: int) -> bytes:
    """A valid 8-bit RGB PNG, built without Pillow."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + b"\xff\x00\x00" * width
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(row * height))
        + chunk(b"IEND", b"")
    )


class FixedReader:
    """A reader that returns a fixed value and records every call."""

    def __init__(self, result: Any) -> None:
        self.result = result
        self.calls: list[tuple[Any, Any]] = []

    def read(self, media: ImageInput, max_bytes: int, /) -> bytes:
        self.calls.append((media, max_bytes))
        return self.result  # type: ignore[no-any-return]


class StoredReader:
    """The application example from the architecture: a read capped at max_bytes + 1."""

    def __init__(self, stored: bytes) -> None:
        self.stored = stored
        self.limits: list[int] = []

    def read(self, media: ImageInput, max_bytes: int, /) -> bytes:
        self.limits.append(max_bytes)
        return self.stored[: max_bytes + 1]


class RaisingReader:
    def __init__(self, error: BaseException) -> None:
        self.error = error
        self.calls = 0

    def read(self, media: ImageInput, max_bytes: int, /) -> bytes:
        self.calls += 1
        raise self.error


class CaseBase(unittest.TestCase):
    def fails(self, code: IntelligenceErrorCode, media: Any, reader: Any, **kwargs: Any) -> IntelligenceError:
        with self.assertRaises(IntelligenceError) as ctx:
            read_verified_media(media, reader, **kwargs)
        error = ctx.exception
        self.assertIs(error.code, code)
        self.assertEqual(str(error), _MESSAGES[code])
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)
        return error


class ProtocolTests(unittest.TestCase):
    def test_the_signature_is_exact(self) -> None:
        signature = inspect.signature(MediaReader.read)
        self.assertEqual(list(signature.parameters), ["self", "media", "max_bytes"])
        self.assertIs(signature.parameters["media"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertIs(signature.parameters["max_bytes"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertIs(signature.parameters["media"].annotation, ImageInput)
        self.assertIs(signature.parameters["max_bytes"].annotation, int)
        self.assertIs(signature.return_annotation, bytes)

    def test_it_is_a_runtime_checkable_protocol(self) -> None:
        self.assertIn(Protocol, MediaReader.__bases__)
        self.assertTrue(isinstance(FixedReader(b""), MediaReader))
        self.assertTrue(isinstance(StoredReader(b""), MediaReader))

    def test_an_object_without_read_does_not_satisfy_it(self) -> None:
        class Other:
            def fetch(self, media: ImageInput, max_bytes: int, /) -> bytes:
                return b""

        for value in (Other(), object(), None, 5, "read"):
            with self.subTest(value=type(value).__name__):
                self.assertFalse(isinstance(value, MediaReader))

    def test_it_is_synchronous_and_has_only_read(self) -> None:
        self.assertFalse(inspect.iscoroutinefunction(MediaReader.read))
        public = {name for name in vars(MediaReader) if not name.startswith("_")}
        self.assertEqual(public, {"read"})

    def test_a_conforming_reader_cannot_be_called_with_keywords(self) -> None:
        reader = FixedReader(b"abc")
        media = media_for(b"abc")
        with self.assertRaises(TypeError):
            reader.read(media=media, max_bytes=3)  # type: ignore[call-arg]
        self.assertEqual(reader.calls, [])

    def test_the_protocol_is_documented_as_application_owned(self) -> None:
        doc = inspect.getdoc(MediaReader) or ""
        for needle in ("application", "max_bytes + 1", "thread-safe", "never opens or closes"):
            with self.subTest(needle=needle):
                self.assertIn(needle, doc)


class VerifiedReadTests(CaseBase):
    def test_valid_bytes_are_returned_unchanged(self) -> None:
        data = b"abc"
        reader = FixedReader(data)
        result = read_verified_media(media_for(data), reader)
        self.assertIs(result, data)
        self.assertIs(type(result), bytes)

    def test_the_reader_is_called_once_with_the_media_and_the_configured_limit(self) -> None:
        data = b"abc"
        media = media_for(data)
        reader = FixedReader(data)
        read_verified_media(media, reader)
        self.assertEqual(len(reader.calls), 1)
        passed_media, max_bytes = reader.calls[0]
        self.assertEqual(passed_media, media)
        self.assertIs(type(max_bytes), int)
        self.assertEqual(max_bytes, 25 * 1024 * 1024)
        self.assertEqual(max_bytes, ImageLimits().max_bytes)

    def test_custom_limits_are_honoured_and_the_sdk_adds_no_extra_byte(self) -> None:
        data = b"abc"
        for max_bytes in (3, 10, 4096):
            with self.subTest(max_bytes=max_bytes):
                reader = FixedReader(data)
                read_verified_media(media_for(data), reader, limits=ImageLimits(max_bytes=max_bytes))
                self.assertEqual([call[1] for call in reader.calls], [max_bytes])

    def test_the_application_example_reader_works(self) -> None:
        data = b"0123456789"
        reader = StoredReader(data)
        self.assertEqual(read_verified_media(media_for(data), reader, limits=SMALL), data)
        # The application, not the SDK, asks its storage for one byte more.
        self.assertEqual(reader.limits, [10])

    def test_the_original_digest_is_checked_not_a_derived_one(self) -> None:
        data = b"abc"
        media = media_for(data, sha256=hashlib.sha256(b"abd").hexdigest())
        self.fails(Code.IMAGE_INTEGRITY_MISMATCH, media, FixedReader(data))

    def test_media_type_is_not_required_here(self) -> None:
        data = b"abc"
        reader = FixedReader(data)
        self.assertIs(read_verified_media(media_for(data, media_type=None), reader), data)

    def test_image_size_is_not_checked_here(self) -> None:
        data = b"abc"
        media = media_for(data, image_size={"width_px": 5, "height_px": 5})
        self.assertIs(read_verified_media(media, FixedReader(data)), data)


class UnverifiableMediaTests(CaseBase):
    def test_missing_byte_size_sha256_or_both(self) -> None:
        data = b"abc"
        cases = {
            "byte_size": {"byte_size": None},
            "sha256": {"sha256": None},
            "both": {"byte_size": None, "sha256": None},
        }
        for name, overrides in cases.items():
            with self.subTest(missing=name):
                reader = FixedReader(data)
                self.fails(Code.IMAGE_UNVERIFIED, media_for(data, **overrides), reader)
                self.assertEqual(reader.calls, [])

    def test_the_message_is_the_existing_fixed_text(self) -> None:
        error = self.fails(Code.IMAGE_UNVERIFIED, media_for(b"abc", sha256=None), FixedReader(b"abc"))
        self.assertEqual(
            str(error),
            "The image cannot be verified: its media type, byte size or digest is missing.",
        )

    def test_a_missing_value_is_reported_before_the_reader_could_fail(self) -> None:
        reader = RaisingReader(OSError("storage down"))
        self.fails(Code.IMAGE_UNVERIFIED, media_for(b"abc", byte_size=None), reader)
        self.assertEqual(reader.calls, 0)


class IntegrityTests(CaseBase):
    def test_a_length_mismatch_either_way(self) -> None:
        data = b"abcd"
        for declared in (3, 5, 1, 4000):
            with self.subTest(byte_size=declared):
                media = media_for(data, byte_size=declared)
                self.fails(Code.IMAGE_INTEGRITY_MISMATCH, media, FixedReader(data))

    def test_a_digest_mismatch_with_the_right_length(self) -> None:
        data = b"abcd"
        media = media_for(data, sha256=hashlib.sha256(b"abce").hexdigest())
        self.assertEqual(media.byte_size, len(data))
        self.fails(Code.IMAGE_INTEGRITY_MISMATCH, media, FixedReader(data))

    def test_different_bytes_with_the_same_length(self) -> None:
        media = media_for(b"abcd")
        self.fails(Code.IMAGE_INTEGRITY_MISMATCH, media, FixedReader(b"abce"))

    def test_the_length_is_reported_before_the_digest_is_computed(self) -> None:
        data = b"abcd"
        media = media_for(data, byte_size=3)
        with mock.patch.object(media_access, "hashlib") as fake:
            self.fails(Code.IMAGE_INTEGRITY_MISMATCH, media, FixedReader(data))
        fake.sha256.assert_not_called()

    def test_an_empty_result_does_not_match_a_positive_byte_size(self) -> None:
        self.fails(Code.IMAGE_INTEGRITY_MISMATCH, media_for(b"abc"), FixedReader(b""))


class SizeBoundaryTests(CaseBase):
    def test_exactly_max_bytes_is_accepted(self) -> None:
        data = b"0123456789"
        self.assertIs(read_verified_media(media_for(data), FixedReader(data), limits=SMALL), data)

    def test_max_bytes_plus_one_is_rejected_even_when_the_metadata_describes_it(self) -> None:
        data = b"0123456789A"  # 11 bytes, the over-limit sentinel
        media = media_for(data)
        self.assertEqual(media.byte_size, 11)
        self.assertEqual(media.sha256, hashlib.sha256(data).hexdigest())
        self.fails(Code.IMAGE_TOO_LARGE, media, FixedReader(data), limits=SMALL)

    def test_longer_results_are_rejected(self) -> None:
        for size in (12, 100, 1_000_000):
            with self.subTest(size=size):
                data = b"x" * size
                self.fails(Code.IMAGE_TOO_LARGE, media_for(data), FixedReader(data), limits=SMALL)

    def test_over_limit_data_is_not_hashed(self) -> None:
        data = b"0123456789A"
        with mock.patch.object(media_access, "hashlib") as fake:
            self.fails(Code.IMAGE_TOO_LARGE, media_for(data), FixedReader(data), limits=SMALL)
        fake.sha256.assert_not_called()

    def test_over_limit_is_reported_before_an_integrity_mismatch(self) -> None:
        data = b"0123456789A"
        wrong = media_for(b"zzz")
        self.fails(Code.IMAGE_TOO_LARGE, wrong, FixedReader(data), limits=SMALL)

    def test_the_application_example_reader_with_a_longer_stored_object(self) -> None:
        stored = b"0123456789ABCDEF"
        # Declared metadata describes the full stored object, so only the size check can stop it.
        media = media_for(stored)
        reader = StoredReader(stored)
        self.fails(Code.IMAGE_TOO_LARGE, media, reader, limits=SMALL)
        self.assertEqual(reader.limits, [10])

    def test_the_default_limit_is_used_when_none_is_given(self) -> None:
        data = b"x" * (ImageLimits().max_bytes + 1)
        self.fails(Code.IMAGE_TOO_LARGE, media_for(data), FixedReader(data))
        self.fails(Code.IMAGE_TOO_LARGE, media_for(data), FixedReader(data), limits=None)


class ReaderFailureTests(CaseBase):
    def test_reader_exceptions_propagate_unchanged(self) -> None:
        class StorageError(Exception):
            pass

        errors = [StorageError("boom"), OSError("disk"), KeyError("missing"), MemoryError(), RuntimeError()]
        for error in errors:
            with self.subTest(error=type(error).__name__):
                reader = RaisingReader(error)
                with self.assertRaises(type(error)) as ctx:
                    read_verified_media(media_for(b"abc"), reader)
                self.assertIs(ctx.exception, error)
                self.assertNotIsInstance(ctx.exception, IntelligenceError)
                self.assertEqual(reader.calls, 1)

    def test_a_reader_exception_is_not_given_a_cause(self) -> None:
        error = OSError("disk")
        with self.assertRaises(OSError) as ctx:
            read_verified_media(media_for(b"abc"), RaisingReader(error))
        self.assertIsNone(ctx.exception.__cause__)


class NonBytesResultTests(unittest.TestCase):
    def test_anything_but_bytes_is_a_type_error(self) -> None:
        results: list[Any] = [
            bytearray(SECRET),
            memoryview(SECRET),
            SECRET.decode(),
            None,
            [SECRET],
            type("Bytes", (bytes,), {})(SECRET),
        ]
        for result in results:
            with self.subTest(result=type(result).__name__):
                reader = FixedReader(result)
                with self.assertRaises(TypeError) as ctx:
                    read_verified_media(media_for(SECRET), reader)
                self.assertNotIn("SECRET", str(ctx.exception))
                self.assertEqual(len(reader.calls), 1)

    def test_a_stream_is_neither_read_nor_closed(self) -> None:
        stream = io.BytesIO(SECRET)
        stream.seek(3)
        with self.assertRaises(TypeError) as ctx:
            read_verified_media(media_for(SECRET), FixedReader(stream))
        self.assertFalse(stream.closed)
        self.assertEqual(stream.tell(), 3)
        self.assertNotIn("SECRET", str(ctx.exception))

    def test_a_stream_like_object_is_not_touched(self) -> None:
        class Spy:
            touched: list[str] = []

            def __getattribute__(self, name: str) -> Any:
                if not name.startswith("__"):
                    Spy.touched.append(name)
                return object.__getattribute__(self, name)

        with self.assertRaises(TypeError):
            read_verified_media(media_for(b"abc"), FixedReader(Spy()))
        self.assertEqual(Spy.touched, [])


class ArgumentTypeTests(CaseBase):
    def test_media_must_be_an_image_input(self) -> None:
        reader = FixedReader(b"abc")
        video = VideoInput(
            kind="video",
            id=MEDIA_ID,
            source={"kind": "upload", "original_filename": "a.mp4"},
            media_type="video/mp4",
            byte_size=3,
            sha256=hashlib.sha256(b"abc").hexdigest(),
        )
        for value in (media_for(b"abc").model_dump(), video, None, b"abc", "id"):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(TypeError):
                    read_verified_media(value, reader)  # type: ignore[arg-type]
        self.assertEqual(reader.calls, [])

    def test_media_changed_without_validation_is_a_type_error(self) -> None:
        reader = FixedReader(b"abc")
        broken = media_for(b"abc").model_copy(update={"byte_size": -5})
        with self.assertRaises(TypeError) as ctx:
            read_verified_media(broken, reader)
        self.assertNotIn("SECRET-NAME", str(ctx.exception))
        self.assertEqual(reader.calls, [])

    def test_reader_must_have_a_callable_read(self) -> None:
        class NotCallable:
            read = 5

        media = media_for(b"abc")
        for value in (object(), None, b"abc", NotCallable(), {"read": print}):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(TypeError):
                    read_verified_media(media, value)  # type: ignore[arg-type]

    def test_limits_must_be_none_or_image_limits(self) -> None:
        reader = FixedReader(b"abc")
        for value in (10, {"max_bytes": 10}, "limits", object(), 0.5):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(TypeError):
                    read_verified_media(media_for(b"abc"), reader, limits=value)  # type: ignore[arg-type]
        self.assertEqual(reader.calls, [])

    def test_type_errors_come_before_every_other_check(self) -> None:
        reader = FixedReader(b"abc")
        unverifiable = media_for(b"abc", sha256=None)
        with self.assertRaises(TypeError):
            read_verified_media(unverifiable, reader, limits=5)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            read_verified_media(unverifiable, object())  # type: ignore[arg-type]
        self.assertEqual(reader.calls, [])

    def test_type_error_messages_carry_no_input_values(self) -> None:
        with self.assertRaises(TypeError) as ctx:
            read_verified_media(media_for(SECRET), object(), limits=None)  # type: ignore[arg-type]
        self.assertNotIn("SECRET", str(ctx.exception))

    def test_media_and_reader_are_positional_only_and_limits_keyword_only(self) -> None:
        parameters = inspect.signature(read_verified_media).parameters
        self.assertEqual(list(parameters), ["media", "reader", "limits"])
        self.assertIs(parameters["media"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertIs(parameters["reader"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertIs(parameters["limits"].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertIsNone(parameters["limits"].default)
        self.assertFalse(inspect.iscoroutinefunction(read_verified_media))
        media = media_for(b"abc")
        with self.assertRaises(TypeError):
            read_verified_media(media=media, reader=FixedReader(b"abc"))  # type: ignore[call-arg]
        with self.assertRaises(TypeError):
            read_verified_media(media, FixedReader(b"abc"), ImageLimits())  # type: ignore[misc]


class GetattrReader:
    """A reader that provides ``read`` only through ``__getattr__`` and counts its calls."""

    def __init__(self, result: Any) -> None:
        self.result = result
        self.calls: list[tuple[Any, Any]] = []

    def __getattr__(self, name: str) -> Any:
        if name != "read":
            raise AttributeError(name)

        def read(media: ImageInput, max_bytes: int, /) -> Any:
            self.calls.append((media, max_bytes))
            return self.result

        return read


class ReaderValidationTests(CaseBase):
    """The reader is accepted when its ``read`` attribute is callable, however it is provided.

    A runtime-checkable Protocol looks attributes up statically, so ``Mock``,
    ``MagicMock`` and readers that provide ``read`` through ``__getattr__``
    fail ``isinstance(x, MediaReader)`` although their ``read`` is callable.
    """

    MESSAGE = "reader must have a callable read method"

    def assert_single_call(self, read: Any, media: ImageInput) -> None:
        read.assert_called_once()
        self.assertEqual(len(read.call_args.args), 2)
        self.assertEqual(read.call_args.args[0], media)
        self.assertEqual(read.call_args.args[1], ImageLimits().max_bytes)
        self.assertEqual(read.call_args.kwargs, {})

    def test_a_mock_reader_is_accepted(self) -> None:
        data = b"abc"
        media = media_for(data)
        reader = mock.Mock()
        reader.read.return_value = data
        self.assertIs(read_verified_media(media, reader), data)
        self.assert_single_call(reader.read, media)

    def test_a_magicmock_reader_is_accepted(self) -> None:
        data = b"abc"
        media = media_for(data)
        reader = mock.MagicMock()
        reader.read.return_value = data
        self.assertIs(read_verified_media(media, reader), data)
        self.assert_single_call(reader.read, media)

    def test_a_mock_reader_gets_the_configured_limit(self) -> None:
        data = b"0123456789"
        reader = mock.Mock()
        reader.read.return_value = data
        self.assertIs(read_verified_media(media_for(data), reader, limits=SMALL), data)
        self.assertEqual(reader.read.call_args.args[1], 10)

    def test_a_reader_providing_read_through_getattr_is_accepted(self) -> None:
        data = b"abc"
        media = media_for(data)
        reader = GetattrReader(data)
        self.assertIs(read_verified_media(media, reader), data)
        self.assertEqual(len(reader.calls), 1)
        passed_media, max_bytes = reader.calls[0]
        self.assertEqual(passed_media, media)
        self.assertEqual(max_bytes, ImageLimits().max_bytes)

    def test_isinstance_with_the_protocol_cannot_see_these_readers(self) -> None:
        # This documents why read_verified_media does not use isinstance: these
        # tests would fail under that check.
        self.assertFalse(isinstance(GetattrReader(b""), MediaReader))
        self.assertFalse(isinstance(mock.Mock(), MediaReader))
        self.assertTrue(callable(GetattrReader(b"").read))
        self.assertTrue(callable(mock.Mock().read))

    def test_a_failing_getattr_that_is_not_attribute_error_propagates_unchanged(self) -> None:
        error = RuntimeError("lookup failed")

        class Broken:
            def __getattr__(self, name: str) -> Any:
                raise error

        with self.assertRaises(RuntimeError) as ctx:
            read_verified_media(media_for(b"abc"), Broken())  # type: ignore[arg-type]
        self.assertIs(ctx.exception, error)

    def test_objects_without_a_callable_read_are_rejected(self) -> None:
        class ClassAttribute:
            read = 5

        class NoneRead:
            def __init__(self) -> None:
                self.read = None

        unrelated = mock.Mock(spec=["fetch"])
        values: dict[str, Any] = {
            "object": object(),
            "None": None,
            "bytes": b"abc",
            "dict": {"read": print},
            "int": 5,
            "class attribute 5": ClassAttribute(),
            "read is None": NoneRead(),
            "mock without read": unrelated,
        }
        media = media_for(SECRET)
        for name, value in values.items():
            with self.subTest(value=name):
                with self.assertRaises(TypeError) as ctx:
                    read_verified_media(media, value)
                self.assertEqual(str(ctx.exception), self.MESSAGE)
                self.assertNotIn("SECRET", str(ctx.exception))
        unrelated.fetch.assert_not_called()

    def test_a_mock_whose_read_is_not_callable_is_rejected(self) -> None:
        reader = mock.Mock()
        reader.read = 5
        with self.assertRaises(TypeError) as ctx:
            read_verified_media(media_for(b"abc"), reader)
        self.assertEqual(str(ctx.exception), self.MESSAGE)

    def test_the_reader_is_checked_after_the_media_and_before_the_limits(self) -> None:
        with self.assertRaises(TypeError) as ctx:
            read_verified_media(media_for(b"abc"), object(), limits=5)  # type: ignore[arg-type]
        self.assertEqual(str(ctx.exception), self.MESSAGE)
        with self.assertRaises(TypeError) as ctx:
            read_verified_media(b"abc", object())  # type: ignore[arg-type]
        self.assertIn("media must be an ImageInput", str(ctx.exception))


class TruncatingReaderTests(CaseBase):
    """A reader that treats ``max_bytes`` as the final cap instead of adding one byte."""

    class Truncating:
        def __init__(self, stored: bytes) -> None:
            self.stored = stored
            self.limits: list[int] = []

        def read(self, media: ImageInput, max_bytes: int, /) -> bytes:
            self.limits.append(max_bytes)
            return self.stored[:max_bytes]

    def test_an_oversize_object_is_still_rejected_with_the_less_specific_code(self) -> None:
        stored = b"0123456789ABCDEFGHIJ"  # 20 bytes, metadata describes the whole object
        media = media_for(stored)
        self.assertEqual(media.byte_size, 20)
        reader = self.Truncating(stored)
        # The reader returns exactly max_bytes (10) bytes, so the size check cannot
        # fire; the object is rejected as an integrity mismatch instead of image_too_large.
        self.fails(Code.IMAGE_INTEGRITY_MISMATCH, media, reader, limits=SMALL)
        self.assertEqual(reader.limits, [10])

    def test_acceptance_requires_the_length_to_equal_byte_size_and_not_exceed_max_bytes(self) -> None:
        stored = b"0123456789ABCDEFGHIJ"
        truncated = stored[:10]
        # Metadata that describes the truncated bytes themselves is accepted: both
        # len(data) == byte_size and len(data) <= max_bytes hold.
        reader = self.Truncating(stored)
        self.assertEqual(read_verified_media(media_for(truncated), reader, limits=SMALL), truncated)
        self.assertEqual(reader.limits, [10])


class OrderTests(CaseBase):
    def test_unverifiable_media_beats_a_reader_that_would_return_too_much(self) -> None:
        data = b"x" * 20
        reader = FixedReader(data)
        self.fails(Code.IMAGE_UNVERIFIED, media_for(data, sha256=None), reader, limits=SMALL)
        self.assertEqual(reader.calls, [])

    def test_length_mismatch_and_digest_mismatch_both_report_integrity(self) -> None:
        data = b"abcd"
        media = media_for(data, byte_size=3, sha256=hashlib.sha256(b"zzzz").hexdigest())
        with mock.patch.object(media_access, "hashlib") as fake:
            self.fails(Code.IMAGE_INTEGRITY_MISMATCH, media, FixedReader(data))
        fake.sha256.assert_not_called()


class MessageTests(unittest.TestCase):
    def test_the_codes_and_messages_used_are_the_existing_ones(self) -> None:
        self.assertEqual(
            str(IntelligenceError(Code.IMAGE_UNVERIFIED)),
            "The image cannot be verified: its media type, byte size or digest is missing.",
        )
        self.assertEqual(str(IntelligenceError(Code.IMAGE_INTEGRITY_MISMATCH)), "The image bytes do not match the media input.")
        self.assertEqual(str(IntelligenceError(Code.IMAGE_TOO_LARGE)), "The image exceeds the image limits.")

    def test_there_are_still_exactly_nine_codes(self) -> None:
        self.assertEqual(
            [member.value for member in IntelligenceErrorCode],
            [
                "image_support_unavailable",
                "image_settings_unsafe",
                "image_unverified",
                "image_integrity_mismatch",
                "image_too_large",
                "unsupported_image_format",
                "image_format_mismatch",
                "image_multi_frame",
                "image_decode_failed",
            ],
        )
        self.assertEqual(len(_MESSAGES), 9)


class VerifyBeforePrepareTests(CaseBase):
    @staticmethod
    def compose(
        preparer: ImagePreparer, media: ImageInput, reader: Any, limits: ImageLimits | None = None
    ) -> PreparedImage:
        return preparer.prepare(media, read_verified_media(media, reader, limits=limits))

    def test_a_failed_verification_never_reaches_the_preparer(self) -> None:
        data = b"abcd"
        cases = {
            "unverified": (media_for(data, sha256=None), data),
            "length": (media_for(data, byte_size=3), data),
            "digest": (media_for(data), b"abce"),
            "too large": (media_for(b"x" * 11), b"x" * 11),
        }
        for name, (media, returned) in cases.items():
            with self.subTest(case=name):
                preparer = mock.Mock(spec=["prepare"])
                preparer.prepare.side_effect = AssertionError("prepared unverified bytes")
                with mock.patch.object(images_module, "_import_pillow") as pillow:
                    with self.assertRaises(IntelligenceError):
                        self.compose(preparer, media, FixedReader(returned), SMALL)
                preparer.prepare.assert_not_called()
                pillow.assert_not_called()

    def test_verified_bytes_are_handed_to_the_preparer(self) -> None:
        data = b"abcd"
        media = media_for(data)
        sentinel = object()
        preparer = mock.Mock(spec=["prepare"])
        preparer.prepare.return_value = sentinel
        result = self.compose(preparer, media, FixedReader(data))  # type: ignore[arg-type]
        self.assertIs(result, sentinel)
        (passed_media, passed_data), kwargs = preparer.prepare.call_args
        self.assertEqual(passed_media, media)
        self.assertIs(passed_data, data)
        self.assertEqual(kwargs, {})

    def test_verification_decodes_nothing(self) -> None:
        data = b"not an image at all"
        with mock.patch.object(images_module, "_import_pillow", side_effect=AssertionError("decoded")):
            self.assertIs(read_verified_media(media_for(data), FixedReader(data)), data)

    @requires_pillow
    def test_a_png_is_prepared_end_to_end_and_the_digests_stay_distinct(self) -> None:
        data = png(4, 3)
        media = media_for(data)
        prepared = prepare_image(media, read_verified_media(media, FixedReader(data)))
        self.assertEqual(media.sha256, hashlib.sha256(data).hexdigest())
        self.assertEqual(prepared.rendition.sha256, hashlib.sha256(prepared.data).hexdigest())
        self.assertNotEqual(prepared.rendition.sha256, media.sha256)

    @requires_pillow
    def test_pillow_is_not_touched_when_verification_fails(self) -> None:
        data = png(4, 3)
        media = media_for(data, sha256="0" * 64)
        with mock.patch.object(images_module, "_import_pillow", side_effect=AssertionError("decoded")):
            self.fails(Code.IMAGE_INTEGRITY_MISMATCH, media, FixedReader(data))


class NoStreamTests(unittest.TestCase):
    def test_the_sdk_calls_nothing_but_read_on_the_reader(self) -> None:
        class Strict:
            """Only ``read``; any other attribute access raises AttributeError."""

            __slots__ = ("seen",)

            def __init__(self) -> None:
                self.seen: list[Any] = []

            def read(self, media: ImageInput, max_bytes: int, /) -> bytes:
                self.seen.append(max_bytes)
                return b"abc"

        strict = Strict()
        self.assertEqual(read_verified_media(media_for(b"abc"), strict), b"abc")
        self.assertEqual(strict.seen, [25 * 1024 * 1024])

    # Operations that would open, close, stream or otherwise drive a stream.
    STREAM_OPERATIONS = frozenset(
        {
            "open", "close", "seek", "tell", "readinto", "read1", "readline", "readlines",
            "write", "flush", "__enter__", "__exit__",
        }
    )
    ANCHOR = "    data = reader.read(media, limits.max_bytes)\n"

    @classmethod
    def source_violations(cls, text: str) -> list[str]:
        """Return how ``text`` breaks the rule that only ``reader.read`` is invoked.

        The reader may be used in exactly these ways inside ``read_verified_media``:
        as the object of ``reader.read(...)``, and as the first argument of
        ``getattr(reader, "read", None)``. Everything else (closing, seeking,
        entering, iterating, passing the reader on) is a violation. The bytes it
        returns may only be measured, typed and hashed.
        """
        tree = ast.parse(text)
        parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
        problems: list[str] = []
        read_calls = 0

        def is_name(node: ast.AST, name: str) -> bool:
            return isinstance(node, ast.Name) and node.id == name

        for node in ast.walk(tree):
            if isinstance(node, (ast.With, ast.AsyncWith, ast.AsyncFunctionDef, ast.Await)):
                problems.append(f"{type(node).__name__} at line {node.lineno}")
            if isinstance(node, (ast.Try, ast.ExceptHandler)):
                problems.append(f"{type(node).__name__} at line {node.lineno} could swallow reader exceptions")
            if isinstance(node, ast.Attribute) and node.attr in cls.STREAM_OPERATIONS:
                problems.append(f"attribute {node.attr} at line {node.lineno}")
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name) and func.id in cls.STREAM_OPERATIONS:
                    problems.append(f"call {func.id} at line {node.lineno}")
                if isinstance(func, ast.Attribute):
                    if is_name(func.value, "data"):
                        problems.append(f"method call on data at line {node.lineno}")
                    if func.attr == "read":
                        read_calls += 1
                        if not is_name(func.value, "reader"):
                            problems.append(f".read call on something other than reader at line {node.lineno}")
        if read_calls != 1:
            problems.append(f"expected exactly one .read call, found {read_calls}")

        functions = [
            node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "read_verified_media"
        ]
        if len(functions) != 1:
            return [*problems, "read_verified_media not found exactly once"]
        for node in ast.walk(functions[0]):
            if not isinstance(node, ast.Name):
                continue
            parent = parents[node]
            if node.id == "reader":
                allowed = False
                if isinstance(node.ctx, ast.Load):
                    if isinstance(parent, ast.Attribute) and parent.attr == "read":
                        call = parents[parent]
                        allowed = isinstance(call, ast.Call) and call.func is parent
                    elif isinstance(parent, ast.Call) and is_name(parent.func, "getattr"):
                        args = parent.args
                        allowed = (
                            len(args) >= 2
                            and args[0] is node
                            and isinstance(args[1], ast.Constant)
                            and args[1].value == "read"
                        )
                if not allowed:
                    problems.append(f"reader used other than as reader.read(...) at line {node.lineno}")
            elif node.id == "data":
                allowed = isinstance(node.ctx, ast.Store) or isinstance(parent, ast.Return)
                if isinstance(parent, ast.Call) and node in parent.args:
                    func = parent.func
                    allowed = (isinstance(func, ast.Name) and func.id in {"len", "type"}) or (
                        isinstance(func, ast.Attribute) and func.attr == "sha256" and is_name(func.value, "hashlib")
                    )
                if not allowed:
                    problems.append(f"data used other than for len/type/sha256 at line {node.lineno}")
        return problems

    def test_only_reader_read_is_called_in_the_source(self) -> None:
        # The architecture requirement: the SDK invokes only the reader's ``read``
        # operation and never opens, closes or streams anything. Looking up the
        # ``read`` attribute with getattr to validate the reader is allowed.
        self.assertEqual(self.source_violations(SOURCE.read_text(encoding="utf-8")), [])

    def test_the_source_check_catches_stream_operations_on_the_reader_and_the_data(self) -> None:
        text = SOURCE.read_text(encoding="utf-8")
        self.assertIn(self.ANCHOR, text)
        mutations = {
            "reader.close()": self.ANCHOR + "    reader.close()\n",
            "reader.seek(0)": self.ANCHOR + "    reader.seek(0)\n",
            "reader passed on": self.ANCHOR + "    helper(reader)\n",
            "reader aliased": self.ANCHOR + "    other = reader\n",
            "reader iterated": self.ANCHOR + "    list(reader)\n",
            "reader.__enter__()": self.ANCHOR + "    reader.__enter__()\n",
            "getattr other attribute": self.ANCHOR + '    getattr(reader, "close")()\n',
            "with reader": "    with reader:\n        data = reader.read(media, limits.max_bytes)\n",
            "data.close()": self.ANCHOR + "    data.close()\n",
            "data passed on": self.ANCHOR + "    helper(data)\n",
            "swallowed reader exception": (
                "    try:\n        data = reader.read(media, limits.max_bytes)\n"
                "    except OSError:\n        data = b''\n"
            ),
        }
        for name, replacement in mutations.items():
            with self.subTest(mutation=name):
                self.assertNotEqual(self.source_violations(text.replace(self.ANCHOR, replacement)), [])

    def test_the_source_check_accepts_the_getattr_validation(self) -> None:
        text = SOURCE.read_text(encoding="utf-8")
        self.assertIn('getattr(reader, "read", None)', text)
        self.assertEqual(self.source_violations(text), [])

    def test_the_source_has_no_forbidden_text_or_syntax(self) -> None:
        text = SOURCE.read_text(encoding="utf-8")
        for needle in ("open(", "threading", "subprocess", "environ", "getenv", "logging", "warnings"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, text)
        tree = ast.parse(text)
        for node in ast.walk(tree):
            self.assertNotIsInstance(node, (ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith, ast.Global))

    def test_the_module_keeps_no_state(self) -> None:
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    self.assertIsInstance(target, ast.Name)
                    self.assertTrue(typing.cast(ast.Name, target).id.isupper() or typing.cast(ast.Name, target).id == "__all__")

    def test_several_threads_get_correct_results(self) -> None:
        payloads = [bytes([index]) * (index + 1) for index in range(1, 9)]

        class SafeReader:
            def read(self, media: ImageInput, max_bytes: int, /) -> bytes:
                for payload in payloads:
                    if hashlib.sha256(payload).hexdigest() == media.sha256:
                        return payload
                return b""

        reader = SafeReader()

        def work(payload: bytes) -> list[bytes]:
            return [read_verified_media(media_for(payload), reader) for _ in range(20)]

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(work, payloads))
        for payload, outcome in zip(payloads, results, strict=True):
            self.assertEqual(outcome, [payload] * 20)


class ImportBoundaryTests(unittest.TestCase):
    ALLOWED = {
        "hashlib",
        "typing",
        "shapein3d.contracts",
        "shapein3d.intelligence.errors",
        "shapein3d.intelligence.images",
    }

    def imported(self) -> set[str]:
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0)
                found.add(node.module or "")
        return found

    def test_the_module_imports_only_what_is_allowed(self) -> None:
        self.assertLessEqual(self.imported(), self.ALLOWED)

    def test_it_imports_no_forbidden_packages(self) -> None:
        banned = (
            "PIL", "io", "os", "pathlib", "shutil", "tempfile", "socket", "subprocess", "threading",
            "asyncio", "logging", "warnings", "shapein3d.ingestion", "shapein3d.checkpoints",
            "shapein3d.workflows", "shapein3d.providers", "partscout", "spacefit", "apps",
        )
        for name in self.imported():
            for prefix in banned:
                with self.subTest(module=name, banned=prefix):
                    self.assertFalse(name == prefix or name.startswith(prefix + "."))

    def test_importing_the_module_does_not_import_pillow(self) -> None:
        result = run(
            "import sys\n"
            "import shapein3d.intelligence.media_access as m\n"
            "loaded = sorted(n for n in sys.modules if n == 'PIL' or n.startswith('PIL.'))\n"
            "assert not loaded, loaded\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_reading_and_verifying_works_when_pillow_cannot_be_imported(self) -> None:
        result = run(
            "import hashlib, sys\n"
            "sys.modules['PIL'] = None  # makes any 'import PIL' raise ImportError\n"
            "from shapein3d.contracts import ImageInput\n"
            "from shapein3d.intelligence.media_access import read_verified_media\n"
            "data = b'abc'\n"
            "media = ImageInput(kind='image', id='00000000-0000-4000-8000-000000000011',\n"
            "    source={'kind': 'upload', 'original_filename': 'a.png'}, media_type='image/png',\n"
            "    byte_size=3, sha256=hashlib.sha256(data).hexdigest())\n"
            "class R:\n"
            "    def read(self, media, max_bytes, /):\n"
            "        return data\n"
            "assert read_verified_media(media, R()) is data\n"
            "loaded = sorted(n for n in sys.modules if (n == 'PIL' or n.startswith('PIL.')) and sys.modules[n] is not None)\n"
            "assert not loaded, loaded\n"
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class PackageExportTests(unittest.TestCase):
    def test_the_names_are_exported_from_the_package(self) -> None:
        self.assertIs(intelligence.MediaReader, MediaReader)
        self.assertIs(intelligence.read_verified_media, read_verified_media)
        self.assertIn("MediaReader", intelligence.__all__)
        self.assertIn("read_verified_media", intelligence.__all__)

    def test_the_checkpoint_module_still_has_no_media_reader(self) -> None:
        import shapein3d.contracts.checkpoint as checkpoint_module

        self.assertFalse(hasattr(checkpoint_module, "MediaReader"))


if __name__ == "__main__":
    unittest.main()
