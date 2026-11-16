"""Tests for prepare_image: verification, formats, limits, Pillow safety, EXIF,
transparency, metadata and output.

These tests need Pillow (the ``images`` extra). They are skipped when it is not
installed, and the import tests in this file run in subprocesses with Pillow
blocked, so that absence is tested even when Pillow is installed.
"""

import ast
import builtins
import contextlib
import hashlib
import importlib.util
import io
import math
import random
import struct
import subprocess
import sys
import textwrap
import unittest
import warnings
import zlib
from pathlib import Path
from typing import Any
from unittest import mock

from shapein3d.contracts import ImageInput, ImageRendition
from shapein3d.intelligence import (
    ImageLimits,
    IntelligenceError,
    IntelligenceErrorCode,
    PreparedImage,
    prepare_image,
)
import shapein3d.intelligence.images as images_module

HAVE_PILLOW = importlib.util.find_spec("PIL") is not None
requires_pillow = unittest.skipUnless(HAVE_PILLOW, "Pillow (the images extra) is not installed")

if HAVE_PILLOW:
    from PIL import (
        BmpImagePlugin,
        GifImagePlugin,
        Image,
        ImageFile,
        ImageOps,
        Jpeg2KImagePlugin,
        JpegImagePlugin,
        PngImagePlugin,
        TiffImagePlugin,
        WebPImagePlugin,
        features,
    )

SOURCE = Path(images_module.__file__ or "")
MEDIA_ID = "00000000-0000-4000-8000-000000000011"
OTHER_ID = "00000000-0000-4000-8000-000000000012"
POLICY = "oriented-png-rgb-white-v1"
Code = IntelligenceErrorCode
SUPPORT_MESSAGE = (
    "Image preparation needs a final release of Pillow >=13.0.0,<14.0.0 with support for "
    "the image's format and PNG output; install shapein3d-sdk[images]."
)
SETTINGS_MESSAGE = (
    "Image preparation refuses to run while Pillow accepts truncated images or MAX_IMAGE_PIXELS is invalid."
)


class CoreProxy:
    """Stands in for ``PIL.Image.core`` with some attributes hidden, or every read failing.

    Tests install it with ``mock.patch.object(Image, "core", ...)``, which puts
    the real module back afterwards. Pillow itself is never modified.
    """

    def __init__(self, real: Any, hidden: set[str] = frozenset(), fail: BaseException | None = None) -> None:  # type: ignore[assignment]
        self._real = real
        self._hidden = frozenset(hidden)
        self._fail = fail

    def __getattr__(self, name: str) -> Any:
        if self._fail is not None:
            raise self._fail
        if name in self._hidden:
            raise AttributeError(name)
        return getattr(self._real, name)

    def __dir__(self) -> list[str]:
        return [name for name in dir(self._real) if name not in self._hidden]


class InvalidCount(int):
    """An int subclass; not a valid MAX_IMAGE_PIXELS."""

# A 3x2 image whose six pixels all differ, so every transform is visible.
ASYMMETRIC = (
    ((255, 0, 0), (0, 255, 0), (0, 0, 255)),
    ((255, 255, 0), (0, 255, 255), (255, 0, 255)),
)


# --- helpers -----------------------------------------------------------------


def media_for(data: bytes, media_type: str | None = "image/png", **overrides: Any) -> ImageInput:
    values: dict[str, Any] = {
        "kind": "image",
        "id": MEDIA_ID,
        "source": {"kind": "upload", "original_filename": "SECRET-NAME.png"},
        "media_type": media_type,
        "byte_size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    values.update(overrides)
    return ImageInput(**values)


def encode(image: Any, fmt: str, **options: Any) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, fmt, **options)
    return buffer.getvalue()


def asymmetric(mode: str = "RGB") -> Any:
    image = Image.new("RGB", (3, 2))
    for y, row in enumerate(ASYMMETRIC):
        for x, color in enumerate(row):
            image.putpixel((x, y), color)
    return image.convert(mode)


def blocks(block: int = 16) -> Any:
    """The asymmetric 3x2 pattern scaled up, for lossy formats."""
    return asymmetric().resize((3 * block, 2 * block), Image.Resampling.NEAREST)


def pixels(image: Any) -> list[list[tuple[int, ...]]]:
    width, height = image.size
    return [[image.getpixel((x, y)) for x in range(width)] for y in range(height)]


def opened(data: bytes) -> Any:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def png_chunks(data: bytes) -> list[bytes]:
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    position, types = 8, []
    while position < len(data):
        (length,) = struct.unpack(">I", data[position : position + 4])
        types.append(data[position + 4 : position + 8])
        position += 12 + length
    return types


def png_header_only(width: int, height: int) -> bytes:
    """A PNG whose header gives this size and whose pixel data is missing."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"\x00")) + chunk(b"IEND", b"")


def webp_vp8x_header(width: int, height: int) -> bytes:
    """A WebP file whose extended header declares this canvas, with no image data."""
    body = b"\x00\x00\x00\x00" + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    chunk = b"VP8X" + struct.pack("<I", len(body)) + body
    return b"RIFF" + struct.pack("<I", 4 + len(chunk)) + b"WEBP" + chunk


def exif_bytes(orientation: Any) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = orientation
    return exif.tobytes()


def raw_exif(tag_type: int, count: int, value: bytes) -> bytes:
    """EXIF bytes with one orientation entry of any TIFF type."""
    ifd = struct.pack(">H", 1) + struct.pack(">HHI", 0x0112, tag_type, count) + value.ljust(4, b"\x00") + b"\x00" * 4
    return b"Exif\x00\x00MM\x00\x2a\x00\x00\x00\x08" + ifd


def rational_exif(tag_type: int, numerator: int, denominator: int) -> bytes:
    """EXIF bytes whose orientation is one RATIONAL (5) or SRATIONAL (10) value."""
    value = struct.pack(">II" if tag_type == 5 else ">ii", numerator, denominator)
    ifd = struct.pack(">H", 1) + struct.pack(">HHII", 0x0112, tag_type, 1, 26) + b"\x00" * 4
    return b"Exif\x00\x00MM\x00\x2a\x00\x00\x00\x08" + ifd + value


def run(script: str, *options: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B", *options, "-c", script], capture_output=True, text=True, timeout=120)


def hidden_webp_import(error: type[ImportError]) -> Any:
    """A context manager that makes ``import PIL._webp`` raise ``error``, then restores it."""
    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "PIL._webp":
            raise error("simulated: the WebP module cannot be loaded")
        return real_import(name, *args, **kwargs)

    class Hidden:
        def __enter__(self) -> None:
            self.saved = sys.modules.pop("PIL._webp", None)
            self.patch = mock.patch.object(builtins, "__import__", fake_import)
            self.patch.start()

        def __exit__(self, *exc: Any) -> None:
            self.patch.stop()
            if self.saved is not None:
                sys.modules["PIL._webp"] = self.saved

    return Hidden()


def constructions() -> Any:
    """Patch every plugin constructor so that a construction is recorded and refused."""
    return mock.patch.object(ImageFile.ImageFile, "__init__", side_effect=AssertionError("a decoder was constructed"))


class PrepareCase(unittest.TestCase):
    def prepare(self, data: bytes, media_type: str | None = "image/png", limits: ImageLimits | None = None, **overrides: Any) -> PreparedImage:
        return prepare_image(media_for(data, media_type, **overrides), data, limits=limits)

    def fails(self, code: IntelligenceErrorCode, data: bytes, media_type: str | None = "image/png", limits: ImageLimits | None = None, **overrides: Any) -> IntelligenceError:
        with self.assertRaises(IntelligenceError) as ctx:
            self.prepare(data, media_type, limits, **overrides)
        error = ctx.exception
        self.assertIs(error.code, code, f"expected {code.value}, got {error.code.value}")
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)
        return error


# --- input verification ----------------------------------------------------------


@requires_pillow
class InputVerificationTests(PrepareCase):
    def setUp(self) -> None:
        self.data = encode(asymmetric(), "PNG")

    def test_matching_size_and_digest_are_accepted(self) -> None:
        result = self.prepare(self.data)
        self.assertEqual((result.rendition.size.width_px, result.rendition.size.height_px), (3, 2))

    def test_a_wrong_byte_size_is_rejected(self) -> None:
        for size in (len(self.data) - 1, len(self.data) + 1, 1):
            with self.subTest(byte_size=size):
                self.fails(Code.IMAGE_INTEGRITY_MISMATCH, self.data, byte_size=size)

    def test_a_wrong_digest_is_rejected(self) -> None:
        for digest in ("0" * 64, hashlib.sha256(self.data + b"x").hexdigest()):
            with self.subTest(digest=digest[:8]):
                self.fails(Code.IMAGE_INTEGRITY_MISMATCH, self.data, sha256=digest)

    def test_changed_bytes_with_the_original_metadata_are_rejected(self) -> None:
        media = media_for(self.data)
        changed = self.data[:-1] + bytes([self.data[-1] ^ 1])
        with self.assertRaises(IntelligenceError) as ctx:
            prepare_image(media, changed)
        self.assertIs(ctx.exception.code, Code.IMAGE_INTEGRITY_MISMATCH)

    def test_missing_verification_metadata_is_rejected(self) -> None:
        for field in ("media_type", "byte_size", "sha256"):
            with self.subTest(missing=field):
                self.fails(Code.IMAGE_UNVERIFIED, self.data, **{field: None})
        self.fails(Code.IMAGE_UNVERIFIED, self.data, media_type=None, byte_size=None, sha256=None)

    def test_the_byte_limit_is_inclusive(self) -> None:
        exact = ImageLimits(max_bytes=len(self.data))
        self.assertIsInstance(self.prepare(self.data, limits=exact), PreparedImage)
        self.fails(Code.IMAGE_TOO_LARGE, self.data, limits=ImageLimits(max_bytes=len(self.data) - 1))

    def test_the_byte_limit_is_checked_before_anything_else(self) -> None:
        # Wrong digest, missing type and an unsupported format would all fail too.
        small = ImageLimits(max_bytes=10)
        self.fails(Code.IMAGE_TOO_LARGE, self.data, limits=small, sha256="0" * 64)
        self.fails(Code.IMAGE_TOO_LARGE, self.data, None, small)
        media = media_for(self.data)
        with mock.patch.object(images_module.hashlib, "sha256", side_effect=AssertionError("hashed")) as digest:
            with self.assertRaises(IntelligenceError) as ctx:
                prepare_image(media, self.data, limits=small)
        self.assertIs(ctx.exception.code, Code.IMAGE_TOO_LARGE)
        digest.assert_not_called()

    def test_the_default_byte_limit_is_25_mib(self) -> None:
        data = self.data + b"\x00" * (25 * 1024 * 1024 + 1 - len(self.data))
        self.fails(Code.IMAGE_TOO_LARGE, data)

    def test_a_known_image_size_must_match_the_result(self) -> None:
        self.assertIsInstance(self.prepare(self.data, image_size={"width_px": 3, "height_px": 2}), PreparedImage)
        self.fails(Code.IMAGE_INTEGRITY_MISMATCH, self.data, image_size={"width_px": 2, "height_px": 3})

    def test_a_known_image_size_is_the_oriented_size(self) -> None:
        data = encode(asymmetric(), "PNG", exif=exif_bytes(6))
        self.assertIsInstance(self.prepare(data, image_size={"width_px": 2, "height_px": 3}), PreparedImage)
        self.fails(Code.IMAGE_INTEGRITY_MISMATCH, data, image_size={"width_px": 3, "height_px": 2})

    def test_wrong_argument_types_are_programming_errors(self) -> None:
        media = media_for(self.data)
        for data in (bytearray(self.data), memoryview(self.data), self.data.decode("latin-1"), None, 5):
            with self.subTest(data=type(data).__name__):
                with self.assertRaises(TypeError):
                    prepare_image(media, data)  # type: ignore[arg-type]
        for value in ({"kind": "image"}, None, "media", media.model_dump()):
            with self.subTest(media=type(value).__name__):
                with self.assertRaises(TypeError):
                    prepare_image(value, self.data)  # type: ignore[arg-type]
        for limits in ({"max_bytes": 1}, 5, "limits"):
            with self.subTest(limits=type(limits).__name__):
                with self.assertRaises(TypeError):
                    prepare_image(media, self.data, limits=limits)  # type: ignore[arg-type]

    def test_a_video_or_document_is_not_an_image(self) -> None:
        from shapein3d.contracts import DocumentInput, VideoInput

        for media in (
            VideoInput(kind="video", id=MEDIA_ID, source={"kind": "upload"}),
            DocumentInput(kind="document", id=MEDIA_ID, source={"kind": "upload"}),
        ):
            with self.subTest(kind=media.kind):
                with self.assertRaises(TypeError):
                    prepare_image(media, self.data)  # type: ignore[arg-type]

    def test_the_arguments_are_positional_and_limits_keyword_only(self) -> None:
        media = media_for(self.data)
        with self.assertRaises(TypeError):
            prepare_image(media=media, data=self.data)  # type: ignore[call-arg]
        with self.assertRaises(TypeError):
            prepare_image(media, self.data, ImageLimits())  # type: ignore[misc]

    def test_a_media_input_changed_without_validation_is_rejected_without_its_values(self) -> None:
        media = media_for(self.data).model_copy(update={"byte_size": 0})
        with self.assertRaises(TypeError) as ctx:
            prepare_image(media, self.data)
        self.assertNotIn("SECRET-NAME", str(ctx.exception))
        self.assertIsNone(ctx.exception.__cause__)
        self.assertIsNone(ctx.exception.__context__)

    def test_errors_never_show_bytes_names_metadata_or_digests(self) -> None:
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", "SECRET-TEXT")
        data = encode(Image.effect_noise((64, 64), 60).convert("RGB"), "PNG", pnginfo=info)
        digest = hashlib.sha256(data).hexdigest()
        cases = (
            (Code.IMAGE_INTEGRITY_MISMATCH, data, {"byte_size": len(data) + 1}),
            (Code.IMAGE_INTEGRITY_MISMATCH, data, {"sha256": "0" * 64}),
            (Code.IMAGE_UNVERIFIED, data, {"sha256": None}),
            (Code.IMAGE_FORMAT_MISMATCH, data, {"media_type": "image/jpeg"}),
            (Code.IMAGE_DECODE_FAILED, data[: len(data) // 2], {}),
        )
        for code, value, overrides in cases:
            with self.subTest(code=code.value):
                media_type = overrides.pop("media_type", "image/png")
                error = self.fails(code, value, media_type, **overrides)
                for text in (str(error), repr(error), str(error.args)):
                    for secret in ("SECRET", digest, digest[:16], data[:16].hex(), "\\x89PNG", "IHDR"):
                        self.assertNotIn(secret, text)


# --- formats -------------------------------------------------------------------


@requires_pillow
class FormatTests(PrepareCase):
    def test_jpeg_png_and_webp_are_supported(self) -> None:
        cases = (
            ("image/jpeg", encode(blocks(), "JPEG", quality=95), (48, 32)),
            ("image/png", encode(asymmetric(), "PNG"), (3, 2)),
            ("image/webp", encode(blocks(), "WEBP", quality=95), (48, 32)),
            ("image/webp", encode(asymmetric(), "WEBP", lossless=True), (3, 2)),
        )
        for media_type, data, size in cases:
            with self.subTest(media_type=media_type, size=size):
                result = self.prepare(data, media_type)
                self.assertEqual((result.rendition.size.width_px, result.rendition.size.height_px), size)
                self.assertEqual(opened(result.data).format, "PNG")

    def test_other_media_types_are_unsupported_before_decoding(self) -> None:
        cases = {
            "image/gif": encode(asymmetric(), "GIF"),
            "image/bmp": encode(asymmetric(), "BMP"),
            "image/tiff": encode(asymmetric(), "TIFF"),
            "image/avif": b"\x00\x00\x00\x1cftypavif" + b"\x00" * 20,
            "image/svg+xml": b"<svg xmlns='http://www.w3.org/2000/svg'/>",
            "image/x-icon": b"\x00\x00\x01\x00" + b"\x00" * 20,
        }
        with (
            mock.patch.object(Image, "open", side_effect=AssertionError("Pillow opened it")) as opener,
            constructions() as constructor,
        ):
            for media_type, data in cases.items():
                with self.subTest(media_type=media_type):
                    self.fails(Code.UNSUPPORTED_IMAGE_FORMAT, data, media_type)
        opener.assert_not_called()
        constructor.assert_not_called()

    def test_a_supported_format_with_the_wrong_media_type_is_a_mismatch(self) -> None:
        png = encode(asymmetric(), "PNG")
        jpeg = encode(blocks(), "JPEG")
        webp = encode(asymmetric(), "WEBP", lossless=True)
        cases = (
            (png, "image/jpeg"), (png, "image/webp"),
            (jpeg, "image/png"), (jpeg, "image/webp"),
            (webp, "image/png"), (webp, "image/jpeg"),
        )
        for data, media_type in cases:
            with self.subTest(actual=opened(data).format, declared=media_type):
                self.fails(Code.IMAGE_FORMAT_MISMATCH, data, media_type)

    def test_only_the_detected_decoder_is_constructed(self) -> None:
        # Replaces the test that Image.open was given formats=("JPEG", "PNG",
        # "WEBP") (bugfix.md 3.15, Decision 1): Image.open and Image.init are
        # never called, and exactly one plugin of the detected format is built.
        cases = (
            (encode(blocks(), "JPEG"), "image/jpeg", JpegImagePlugin.JpegImageFile),
            (encode(asymmetric(), "PNG"), "image/png", PngImagePlugin.PngImageFile),
            (encode(asymmetric(), "WEBP", lossless=True), "image/webp", WebPImagePlugin.WebPImageFile),
        )
        original = ImageFile.ImageFile.__init__
        built: list[type] = []

        def recording_init(self: Any, *args: Any, **kwargs: Any) -> None:
            built.append(type(self))
            original(self, *args, **kwargs)

        for data, media_type, plugin in cases:
            with self.subTest(media_type=media_type):
                built.clear()
                with (
                    mock.patch.object(Image, "open", side_effect=AssertionError("Image.open")) as opener,
                    mock.patch.object(Image, "init", side_effect=AssertionError("Image.init")) as init,
                    mock.patch.object(ImageFile.ImageFile, "__init__", recording_init),
                ):
                    self.assertIsInstance(self.prepare(data, media_type), PreparedImage)
                opener.assert_not_called()
                init.assert_not_called()
                self.assertEqual(built, [plugin])
        # Data in any other format reaches no Pillow decoder at all.
        for data, media_type in ((encode(asymmetric(), "GIF"), "image/png"), (encode(asymmetric(), "BMP"), "image/jpeg")):
            with self.subTest(other=media_type):
                built.clear()
                with mock.patch.object(ImageFile.ImageFile, "__init__", recording_init):
                    self.fails(Code.IMAGE_DECODE_FAILED, data, media_type)
                self.assertEqual(built, [])

    def test_other_formats_declared_as_supported_never_reach_their_decoders(self) -> None:
        cases = (
            (encode(asymmetric(), "GIF"), "image/png", GifImagePlugin.GifImageFile),
            (encode(asymmetric(), "BMP"), "image/jpeg", BmpImagePlugin.BmpImageFile),
            (encode(asymmetric(), "TIFF"), "image/webp", TiffImagePlugin.TiffImageFile),
            (encode(asymmetric(), "JPEG2000"), "image/png", Jpeg2KImagePlugin.Jpeg2KImageFile),
        )
        for data, media_type, plugin in cases:
            with self.subTest(plugin=plugin.__name__):
                with mock.patch.object(plugin, "_open", side_effect=AssertionError("decoder reached")) as decoder:
                    self.fails(Code.IMAGE_DECODE_FAILED, data, media_type)
                decoder.assert_not_called()

    def test_a_flashpix_shaped_file_never_reaches_any_other_decoder(self) -> None:
        # OLE2 magic, the FlashPix container behind GHSA-5x8w-8jj5-q52h.
        data = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 504
        self.fails(Code.IMAGE_DECODE_FAILED, data, "image/jpeg")

    def test_an_animated_gif_is_rejected(self) -> None:
        frames = [Image.new("RGB", (4, 4), color) for color in ((255, 0, 0), (0, 255, 0))]
        data = encode(frames[0], "GIF", save_all=True, append_images=frames[1:])
        self.assertTrue(opened(data).is_animated)
        self.fails(Code.UNSUPPORTED_IMAGE_FORMAT, data, "image/gif")
        with mock.patch.object(GifImagePlugin.GifImageFile, "_open", side_effect=AssertionError("GIF decoder")) as decoder:
            self.fails(Code.IMAGE_DECODE_FAILED, data, "image/png")
        decoder.assert_not_called()

    def test_an_animated_webp_is_rejected(self) -> None:
        frames = [Image.new("RGB", (4, 4), color) for color in ((255, 0, 0), (0, 255, 0), (0, 0, 255))]
        data = encode(frames[0], "WEBP", save_all=True, append_images=frames[1:], lossless=True)
        self.assertEqual(Image.open(io.BytesIO(data)).n_frames, 3)
        self.fails(Code.IMAGE_MULTI_FRAME, data, "image/webp")

    def test_an_animated_png_is_rejected(self) -> None:
        frames = [Image.new("RGB", (4, 4), color) for color in ((255, 0, 0), (0, 255, 0))]
        data = encode(frames[0], "PNG", save_all=True, append_images=frames[1:])
        self.assertIn(b"acTL", data)
        self.fails(Code.IMAGE_MULTI_FRAME, data, "image/png")

    def test_a_multi_picture_jpeg_is_rejected(self) -> None:
        frames = [Image.new("RGB", (8, 8), color) for color in ((255, 0, 0), (0, 255, 0))]
        data = encode(frames[0], "MPO", save_all=True, append_images=frames[1:])
        self.assertEqual(Image.open(io.BytesIO(data)).format, "MPO")
        self.fails(Code.IMAGE_MULTI_FRAME, data, "image/jpeg")

    def test_the_format_is_read_from_the_bytes_not_the_file_name(self) -> None:
        data = encode(asymmetric(), "PNG")
        result = self.prepare(data, source={"kind": "upload", "original_filename": "photo.jpg"})
        self.assertIsInstance(result, PreparedImage)
        self.fails(Code.IMAGE_FORMAT_MISMATCH, data, "image/jpeg", source={"kind": "upload", "original_filename": "photo.png"})


# --- limits ---------------------------------------------------------------------


@requires_pillow
class LimitTests(PrepareCase):
    def test_the_side_limit_is_inclusive(self) -> None:
        limits = ImageLimits(max_side=10)
        self.assertIsInstance(self.prepare(encode(Image.new("RGB", (10, 4)), "PNG"), limits=limits), PreparedImage)
        self.assertIsInstance(self.prepare(encode(Image.new("RGB", (4, 10)), "PNG"), limits=limits), PreparedImage)
        self.fails(Code.IMAGE_TOO_LARGE, encode(Image.new("RGB", (11, 4)), "PNG"), limits=limits)
        self.fails(Code.IMAGE_TOO_LARGE, encode(Image.new("RGB", (4, 11)), "PNG"), limits=limits)

    def test_the_pixel_limit_is_inclusive(self) -> None:
        data = encode(Image.new("RGB", (10, 5)), "PNG")
        self.assertIsInstance(self.prepare(data, limits=ImageLimits(max_pixels=50)), PreparedImage)
        self.fails(Code.IMAGE_TOO_LARGE, data, limits=ImageLimits(max_pixels=49))

    def test_the_limits_apply_to_every_format(self) -> None:
        limits = ImageLimits(max_side=31)
        cases = (
            (encode(blocks(), "JPEG"), "image/jpeg"),
            (encode(blocks(), "PNG"), "image/png"),
            (encode(blocks(), "WEBP"), "image/webp"),
            (encode(blocks(), "WEBP", lossless=True), "image/webp"),
        )
        for data, media_type in cases:
            with self.subTest(media_type=media_type):
                self.fails(Code.IMAGE_TOO_LARGE, data, media_type, limits)

    def test_the_default_limits_are_checked_at_the_header(self) -> None:
        # These files declare their size but hold no pixel data: an image that
        # passes the header checks fails to decode, one that does not is too large.
        self.fails(Code.IMAGE_TOO_LARGE, png_header_only(12_001, 10))
        self.fails(Code.IMAGE_TOO_LARGE, png_header_only(10, 12_001))
        self.fails(Code.IMAGE_DECODE_FAILED, png_header_only(12_000, 10))
        self.fails(Code.IMAGE_TOO_LARGE, png_header_only(6_325, 6_325))  # 40,005,625 pixels
        self.fails(Code.IMAGE_DECODE_FAILED, png_header_only(6_324, 6_324))  # 39,992,976 pixels
        self.fails(Code.IMAGE_DECODE_FAILED, png_header_only(8_000, 5_000))  # exactly 40,000,000
        self.fails(Code.IMAGE_TOO_LARGE, png_header_only(8_000, 5_001))  # one row above

    def test_malformed_dimensions_are_rejected(self) -> None:
        for width, height in ((0, 10), (10, 0), (0, 0)):
            with self.subTest(size=(width, height)):
                self.fails(Code.IMAGE_DECODE_FAILED, png_header_only(width, height))
        vp8 = bytearray(encode(Image.new("RGB", (8, 8)), "WEBP", quality=80))
        self.assertEqual(bytes(vp8[12:16]), b"VP8 ")
        vp8[26:28] = b"\x00\x00"  # width 0
        self.fails(Code.IMAGE_DECODE_FAILED, bytes(vp8), "image/webp")

    def test_a_webp_header_is_checked_before_pillow_opens_the_file(self) -> None:
        with (
            mock.patch.object(Image, "open", side_effect=AssertionError("Pillow opened it")) as opener,
            constructions() as constructor,
        ):
            self.fails(Code.IMAGE_TOO_LARGE, webp_vp8x_header(16_384, 16_384), "image/webp")
            self.fails(Code.IMAGE_TOO_LARGE, webp_vp8x_header(12_001, 1), "image/webp")
            self.fails(Code.IMAGE_TOO_LARGE, webp_vp8x_header(16, 16), "image/webp", ImageLimits(max_pixels=255))
            bad = webp_vp8x_header(16, 16)
            self.fails(Code.IMAGE_DECODE_FAILED, bad[:12] + b"ABCD" + bad[16:], "image/webp")
            self.fails(Code.IMAGE_DECODE_FAILED, bad[:20], "image/webp")
            # A WebP declared as PNG is checked the same way.
            self.fails(Code.IMAGE_TOO_LARGE, webp_vp8x_header(16_384, 16_384), "image/png")
        opener.assert_not_called()
        constructor.assert_not_called()

    def test_the_size_check_rejects_invalid_sizes_itself(self) -> None:
        # Pillow refuses zero sizes too; this check does not rely on that.
        limits = ImageLimits()
        for size in ((0, 10), (10, 0), (0, 0), (-1, 10), (10, -5), (1.0, 2), (True, 2), (2,), "10x10", None):
            with self.subTest(size=size):
                self.assertIs(images_module._size_problem(size, limits), Code.IMAGE_DECODE_FAILED)
        self.assertIsNone(images_module._size_problem((1, 1), limits))
        self.assertIs(images_module._size_problem((12_001, 1), limits), Code.IMAGE_TOO_LARGE)

    def test_the_header_check_rejects_a_single_frame_format_variant(self) -> None:
        # Pillow's JPEG opener can return another format, such as MPO. A real MPO
        # always has several frames; this check does not rely on that.
        class Header:
            n_frames = 1
            is_animated = False
            size = (4, 4)

            def __init__(self, fmt: str) -> None:
                self.format = fmt

        limits = ImageLimits()
        for fmt in ("MPO", "GIF", "TIFF", "FPX", None):
            with self.subTest(format=fmt):
                self.assertIs(images_module._header_problem(Header(fmt), "JPEG", limits), Code.UNSUPPORTED_IMAGE_FORMAT)
        self.assertIs(images_module._header_problem(Header("PNG"), "JPEG", limits), Code.IMAGE_FORMAT_MISMATCH)
        self.assertIsNone(images_module._header_problem(Header("JPEG"), "JPEG", limits))
        many = Header("JPEG")
        many.n_frames = 2  # type: ignore[misc]
        self.assertIs(images_module._header_problem(many, "JPEG", limits), Code.IMAGE_MULTI_FRAME)

    def test_the_webp_header_reader_matches_pillow(self) -> None:
        cases = (
            encode(Image.new("RGB", (37, 21)), "WEBP", quality=80),
            encode(Image.new("RGB", (37, 21)), "WEBP", lossless=True),
            encode(Image.new("RGBA", (37, 21)), "WEBP", quality=80, exif=exif_bytes(1)),
        )
        for data in cases:
            with self.subTest(chunk=data[12:16]):
                self.assertEqual(images_module._webp_canvas_size(data), Image.open(io.BytesIO(data)).size)

    def test_rejected_images_are_never_fully_decoded(self) -> None:
        loads = [ImageFile.ImageFile.load, WebPImagePlugin.WebPImageFile.load]
        frames = [Image.new("RGB", (4, 4), color) for color in ((255, 0, 0), (0, 255, 0))]
        rejected = (
            (Code.IMAGE_TOO_LARGE, encode(Image.new("RGB", (11, 4)), "PNG"), "image/png", ImageLimits(max_side=10)),
            (Code.IMAGE_TOO_LARGE, encode(Image.new("RGB", (10, 5)), "PNG"), "image/png", ImageLimits(max_pixels=49)),
            (Code.IMAGE_TOO_LARGE, encode(blocks(), "JPEG"), "image/jpeg", ImageLimits(max_side=10)),
            (Code.IMAGE_TOO_LARGE, encode(blocks(), "WEBP"), "image/webp", ImageLimits(max_side=10)),
            (Code.IMAGE_TOO_LARGE, png_header_only(6_325, 6_325), "image/png", None),
            (Code.IMAGE_MULTI_FRAME, encode(frames[0], "WEBP", save_all=True, append_images=frames[1:]), "image/webp", None),
            (Code.IMAGE_MULTI_FRAME, encode(frames[0], "PNG", save_all=True, append_images=frames[1:]), "image/png", None),
            (Code.IMAGE_FORMAT_MISMATCH, encode(asymmetric(), "PNG"), "image/jpeg", None),
        )
        with (
            mock.patch.object(ImageFile.ImageFile, "load", autospec=True, side_effect=loads[0]) as base_load,
            mock.patch.object(WebPImagePlugin.WebPImageFile, "load", autospec=True, side_effect=loads[1]) as webp_load,
        ):
            for code, data, media_type, limits in rejected:
                with self.subTest(code=code.value, media_type=media_type):
                    self.fails(code, data, media_type, limits)
            self.assertEqual(base_load.call_count, 0)
            self.assertEqual(webp_load.call_count, 0)
            # The same instrumentation sees an accepted image being decoded.
            self.prepare(encode(asymmetric(), "PNG"))
            self.assertGreater(base_load.call_count, 0)


# --- Pillow safety and global state ---------------------------------------------


@requires_pillow
class PillowSafetyTests(PrepareCase):
    def test_a_decompression_bomb_error_is_image_too_large(self) -> None:
        # 400,000,000 pixels is more than twice Pillow's default limit, so
        # Image.open raises DecompressionBombError before the SDK's own check.
        data = png_header_only(20_000, 20_000)
        with self.assertRaises(Image.DecompressionBombError):
            Image.open(io.BytesIO(data))
        self.fails(Code.IMAGE_TOO_LARGE, data)

    def test_the_sdk_limits_hold_when_pillow_s_limit_is_disabled_or_raised(self) -> None:
        for value in (None, 10**12):
            with self.subTest(MAX_IMAGE_PIXELS=value):
                with mock.patch.object(Image, "MAX_IMAGE_PIXELS", value):
                    self.fails(Code.IMAGE_TOO_LARGE, png_header_only(20_000, 20_000))
                    self.fails(Code.IMAGE_TOO_LARGE, png_header_only(6_325, 6_325))
                    self.fails(Code.IMAGE_TOO_LARGE, encode(Image.new("RGB", (11, 4)), "PNG"), limits=ImageLimits(max_side=10))

    def test_a_pillow_bomb_error_below_the_sdk_limit_is_image_too_large(self) -> None:
        # An application that lowers Pillow's limit gets Pillow's stricter answer.
        data = encode(Image.new("RGB", (50, 50)), "PNG")  # 2,500 > 2 * 1,000
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 1_000):
            self.fails(Code.IMAGE_TOO_LARGE, data)
    def test_the_warning_band_is_image_too_large_in_every_format(self) -> None:
        # bugfix.md 2.1: with M = 1,000, 40x40 (1,600 pixels) is in Pillow's
        # warning band. It is rejected, and no DecompressionBombWarning appears.
        cases = (
            (encode(Image.new("RGB", (40, 40)), "JPEG"), "image/jpeg"),
            (encode(Image.new("RGB", (40, 40)), "PNG"), "image/png"),
            (encode(Image.new("RGB", (40, 40)), "WEBP", quality=80), "image/webp"),
            (encode(Image.new("RGB", (40, 40)), "WEBP", lossless=True), "image/webp"),
        )
        for data, media_type in cases:
            with self.subTest(media_type=media_type, chunk=data[12:16]):
                with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 1_000), warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always")
                    self.fails(Code.IMAGE_TOO_LARGE, data, media_type)
                self.assertEqual([w for w in caught if issubclass(w.category, Image.DecompressionBombWarning)], [])

    def test_the_webp_comparison_runs_before_the_decoder_is_built(self) -> None:
        data = encode(Image.new("RGB", (40, 40)), "WEBP", lossless=True)
        with (
            mock.patch.object(Image, "MAX_IMAGE_PIXELS", 1_000),
            mock.patch.object(WebPImagePlugin._webp, "WebPAnimDecoder", side_effect=AssertionError("decoder built")) as decoder,
            constructions() as constructor,
        ):
            self.fails(Code.IMAGE_TOO_LARGE, data, "image/webp")
        decoder.assert_not_called()
        constructor.assert_not_called()

    def test_pixels_equal_to_max_image_pixels_are_not_rejected(self) -> None:
        # bugfix.md 2.6: Pillow's strict "greater than".
        data = encode(Image.new("RGB", (40, 40)), "PNG")
        for media_type, value in (("image/png", data), ("image/webp", encode(Image.new("RGB", (40, 40)), "WEBP", lossless=True))):
            with self.subTest(media_type=media_type):
                with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 1_600):
                    self.assertEqual(self.prepare(value, media_type).rendition.size.width_px, 40)
                with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 1_599):
                    self.fails(Code.IMAGE_TOO_LARGE, value, media_type)

    def test_a_disabled_pillow_threshold_keeps_the_sdk_limits(self) -> None:
        # bugfix.md 2.5.
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", None):
            self.assertIsInstance(self.prepare(encode(Image.new("RGB", (40, 40)), "PNG")), PreparedImage)
            self.fails(Code.IMAGE_TOO_LARGE, png_header_only(6_325, 6_325))
            self.fails(Code.IMAGE_TOO_LARGE, encode(Image.new("RGB", (11, 4)), "PNG"), limits=ImageLimits(max_side=10))

    def test_an_invalid_max_image_pixels_is_image_settings_unsafe(self) -> None:
        # bugfix.md 2.4, 2.12: checked before any decoder is constructed.
        data = encode(Image.new("RGB", (40, 40)), "PNG")
        values = (
            1000.0, math.nan, math.inf, -math.inf, True, False, InvalidCount(1000), 0, -5, "1000", object(), [1000],
        )
        for value in values:
            with self.subTest(value=repr(value)):
                with mock.patch.object(Image, "MAX_IMAGE_PIXELS", value), constructions() as constructor:
                    error = self.fails(Code.IMAGE_SETTINGS_UNSAFE, data)
                constructor.assert_not_called()
                self.assertEqual(str(error), SETTINGS_MESSAGE)
                for text in (str(error), repr(error)):
                    if repr(value) not in SETTINGS_MESSAGE:
                        self.assertNotIn(repr(value), text)
        # An invalid value is reported whatever the image's size.
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", math.nan):
            self.fails(Code.IMAGE_SETTINGS_UNSAFE, encode(Image.new("RGB", (2, 2)), "PNG"))
            self.fails(Code.IMAGE_SETTINGS_UNSAFE, png_header_only(20_000, 20_000))

    def test_valid_max_image_pixels_values_never_trigger_the_settings_error(self) -> None:
        data = encode(Image.new("RGB", (40, 40)), "PNG")
        for value in (None, 1_600, 1_601, 10**12, 89_478_485):
            with self.subTest(value=value):
                with mock.patch.object(Image, "MAX_IMAGE_PIXELS", value):
                    self.assertIsInstance(self.prepare(data), PreparedImage)

    def test_bomb_handling_under_every_filter_state_in_a_fresh_process(self) -> None:
        # bugfix.md 2.3, 2.9: the result is the same under all four filter states,
        # nothing reaches stderr, and the process's settings are unchanged.
        script = textwrap.dedent(
            """
            import hashlib, io, sys, warnings
            from PIL import Image, ImageFile
            from shapein3d.contracts import ImageInput
            from shapein3d.intelligence import IntelligenceError, prepare_image

            def media(data, media_type):
                return ImageInput(kind="image", id="00000000-0000-4000-8000-000000000011",
                                  source={"kind": "upload"}, media_type=media_type,
                                  byte_size=len(data), sha256=hashlib.sha256(data).hexdigest())

            def attempt(data, media_type="image/png"):
                try:
                    prepare_image(media(data, media_type), data)
                    return "ok"
                except IntelligenceError as error:
                    assert error.__cause__ is None and error.__context__ is None
                    return error.code.value

            def encoded(size, fmt, **options):
                buffer = io.BytesIO(); Image.new("RGB", size).save(buffer, fmt, **options); return buffer.getvalue()

            warn_png, error_png, small_png = encoded((40, 40), "PNG"), encoded((50, 50), "PNG"), encoded((30, 30), "PNG")
            warn_jpeg, warn_webp = encoded((40, 40), "JPEG"), encoded((40, 40), "WEBP", lossless=True)
            Image.MAX_IMAGE_PIXELS = 1_000  # the application's choice
            for action in ("default", "always", "ignore", "error"):
                warnings.simplefilter(action, Image.DecompressionBombWarning)
                filters = list(warnings.filters)
                results = [attempt(warn_png), attempt(error_png), attempt(warn_jpeg, "image/jpeg"),
                           attempt(warn_webp, "image/webp"), attempt(small_png)]
                assert list(warnings.filters) == filters, action
                assert Image.MAX_IMAGE_PIXELS == 1_000, action
                assert ImageFile.LOAD_TRUNCATED_IMAGES is False, action
                print(action, " ".join(results), flush=True)
            """
        )
        result = run(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        lines = dict(line.split(" ", 1) for line in result.stdout.split("\n") if line)
        expected = "image_too_large image_too_large image_too_large image_too_large ok"
        self.assertEqual(lines, {action: expected for action in ("default", "always", "ignore", "error")})
    def test_corrupt_images_fail_to_decode(self) -> None:
        noise = Image.effect_noise((64, 64), 60).convert("RGB")
        for fmt, media_type in (("PNG", "image/png"), ("JPEG", "image/jpeg")):
            data = encode(noise, fmt)
            middle = len(data) // 2
            corrupt = data[:middle] + bytes(byte ^ 0xFF for byte in data[middle : middle + 64]) + data[middle + 64 :]
            with self.subTest(format=fmt):
                self.fails(Code.IMAGE_DECODE_FAILED, corrupt, media_type)
        for media_type, prefix in (("image/png", b"\x89PNG\r\n\x1a\n"), ("image/jpeg", b"\xff\xd8\xff"), ("image/webp", b"")):
            with self.subTest(garbage=media_type):
                self.fails(Code.IMAGE_DECODE_FAILED, prefix + bytes(range(256)) * 4, media_type)

    def test_truncated_images_fail_to_decode(self) -> None:
        noise = Image.effect_noise((64, 64), 60).convert("RGB")
        for fmt, media_type, options in (
            ("PNG", "image/png", {}),
            ("JPEG", "image/jpeg", {}),
            ("WEBP", "image/webp", {}),
            ("WEBP", "image/webp", {"lossless": True}),
        ):
            data = encode(noise, fmt, **options)
            for fraction in (0.25, 0.5, 0.9):
                cut = int(len(data) * fraction)
                with self.subTest(format=fmt, options=options, cut=cut):
                    self.fails(Code.IMAGE_DECODE_FAILED, data[:cut], media_type)

    def test_preparation_refuses_to_run_while_truncated_images_are_accepted(self) -> None:
        noise = Image.effect_noise((64, 64), 60).convert("RGB")
        data = encode(noise, "PNG")
        truncated = data[: len(data) // 2]
        with mock.patch.object(ImageFile, "LOAD_TRUNCATED_IMAGES", True):
            opened(truncated)  # what Pillow would silently accept
            self.fails(Code.IMAGE_SETTINGS_UNSAFE, truncated)
            self.fails(Code.IMAGE_SETTINGS_UNSAFE, data)
        self.assertIs(ImageFile.LOAD_TRUNCATED_IMAGES, False)

    def test_a_pillow_outside_the_supported_range_is_treated_as_missing(self) -> None:
        # bugfix.md 2.19 (L3, Decision 4). Replaces the test that accepted
        # 14.0.0.dev0 (3.15).
        import PIL

        data = encode(asymmetric(), "PNG")
        rejected = (
            "12.3.0", "11.1.0", "9.5.0", "13.0.0rc1", "13.0.0b1", "13.0.0a1", "13.0.0.dev0", "13.1.0rc1",
            "13.2.0b1", "13.1.0.dev0", "14.0.0.dev0", "14.0.0rc1", "14.0.0", "14.2.1", "13.0.0-1", "13.0.0post1",
            "v13.0.0", "0!13.0.0", " 13.0.0", "", "not-a-version", None, 13,
        )
        for version in rejected:
            with self.subTest(version=version):
                with mock.patch.object(PIL, "__version__", version), constructions() as constructor:
                    error = self.fails(Code.IMAGE_SUPPORT_UNAVAILABLE, data)
                constructor.assert_not_called()
                self.assertEqual(str(error), SUPPORT_MESSAGE)
        for version in ("13.0.0", "13.4.1", "13.0.1", "13.0.0.post1", "13.0.0+build.1"):
            with self.subTest(version=version):
                with mock.patch.object(PIL, "__version__", version):
                    self.assertIsInstance(self.prepare(data), PreparedImage)

    def test_global_settings_and_warning_state_are_unchanged(self) -> None:
        # bugfix.md 2.10: also with M lowered so that images are in the warning band.
        def state() -> tuple[Any, ...]:
            return (
                Image.MAX_IMAGE_PIXELS,
                ImageFile.LOAD_TRUNCATED_IMAGES,
                list(warnings.filters),
                warnings.showwarning,
                warnings.formatwarning,
                sys.stderr,
                Image.core,
            )

        before = state()
        frames = [Image.new("RGB", (4, 4), color) for color in ((255, 0, 0), (0, 255, 0))]
        calls = (
            lambda: self.prepare(encode(asymmetric(), "PNG")),
            lambda: self.prepare(encode(blocks(), "JPEG"), "image/jpeg"),
            lambda: self.prepare(encode(blocks(), "WEBP"), "image/webp"),
            lambda: self.prepare(encode(asymmetric("RGBA"), "PNG", exif=exif_bytes(6))),
            lambda: self.prepare(png_header_only(20_000, 20_000)),
            lambda: self.prepare(png_header_only(6_325, 6_325)),
            lambda: self.prepare(encode(frames[0], "PNG", save_all=True, append_images=frames[1:])),
            lambda: self.prepare(encode(asymmetric(), "PNG")[:40]),
            lambda: self.prepare(encode(asymmetric(), "GIF"), "image/gif"),
        )
        warning_band = (
            lambda: self.prepare(encode(Image.new("RGB", (40, 40)), "PNG")),
            lambda: self.prepare(encode(Image.new("RGB", (40, 40)), "JPEG"), "image/jpeg"),
            lambda: self.prepare(encode(Image.new("RGB", (40, 40)), "WEBP", lossless=True), "image/webp"),
        )
        for call in calls:
            try:
                call()
            except IntelligenceError:
                pass
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 1_000):
            lowered = state()
            for call in warning_band + calls:
                try:
                    call()
                except IntelligenceError:
                    pass
            self.assertEqual(state()[:3], lowered[:3])
            self.assertEqual(Image.MAX_IMAGE_PIXELS, 1_000)
        after = state()
        self.assertEqual(before[:3], after[:3])
        for old, new in zip(before[3:], after[3:]):
            self.assertIs(old, new)
        self.assertEqual(Image.MAX_IMAGE_PIXELS, 89_478_485)
        self.assertIs(ImageFile.LOAD_TRUNCATED_IMAGES, False)


def invalid_max_image_pixels() -> tuple[Any, ...]:
    """Every kind of invalid MAX_IMAGE_PIXELS that test_an_invalid_max_image_pixels_is_image_settings_unsafe uses."""
    return (1000.0, math.nan, math.inf, -math.inf, True, False, InvalidCount(1000), 0, -5, "1000", object(), [1000])


def crafted_jpeg(width: int, height: int) -> bytes:
    """A JPEG whose frame header declares this size and that holds no scan data."""
    app0 = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    components = b"\x01\x11\x00\x02\x11\x00\x03\x11\x00"
    sof = b"\x08" + struct.pack(">HH", height, width) + b"\x03" + components
    sos = b"\x03\x01\x00\x02\x00\x03\x00\x00\x3f\x00"
    return (
        b"\xff\xd8"
        + b"\xff\xe0" + struct.pack(">H", len(app0) + 2) + app0
        + b"\xff\xc0" + struct.pack(">H", len(sof) + 2) + sof
        + b"\xff\xda" + struct.pack(">H", len(sos) + 2) + sos
        + b"\xff\xd9"
    )


@requires_pillow
class ImageSpecificChecksComeLastTests(PrepareCase):
    """bugfix.md 2.4: the global-settings and capability checks come before any image-specific check.

    The WebP canvas pre-check is an image-specific check. It runs after the
    Pillow, ``LOAD_TRUNCATED_IMAGES`` and ``MAX_IMAGE_PIXELS`` checks, and still
    before any plugin is constructed or Pillow's WebP decoder is built.
    """

    def webp_cases(self) -> list[tuple[str, bytes, ImageLimits | None, Any]]:
        good = webp_vp8x_header(16, 16)
        return [
            ("canvas above every limit", webp_vp8x_header(20_000, 20_000), None, Code.IMAGE_TOO_LARGE),
            ("canvas above max_side only", webp_vp8x_header(12_001, 1), None, Code.IMAGE_TOO_LARGE),
            ("canvas above max_pixels only", good, ImageLimits(max_pixels=255), Code.IMAGE_TOO_LARGE),
            ("unknown first chunk", good[:12] + b"ABCD" + good[16:], None, Code.IMAGE_DECODE_FAILED),
            ("truncated header", good[:20], None, Code.IMAGE_DECODE_FAILED),
            ("no chunk at all", b"RIFF\x04\x00\x00\x00WEBP", None, Code.IMAGE_DECODE_FAILED),
        ]

    def settings_unsafe(self, data: bytes, media_type: str = "image/webp", limits: ImageLimits | None = None) -> None:
        with (
            constructions() as constructor,
            mock.patch.object(WebPImagePlugin._webp, "WebPAnimDecoder", side_effect=AssertionError("decoder built")) as decoder,
        ):
            error = self.fails(Code.IMAGE_SETTINGS_UNSAFE, data, media_type, limits)
        constructor.assert_not_called()
        decoder.assert_not_called()
        self.assertEqual(str(error), SETTINGS_MESSAGE)

    def test_an_invalid_max_image_pixels_beats_the_webp_canvas_check(self) -> None:
        for name, data, limits, _ in self.webp_cases():
            for value in invalid_max_image_pixels():
                with self.subTest(case=name, value=repr(value)):
                    with mock.patch.object(Image, "MAX_IMAGE_PIXELS", value):
                        self.settings_unsafe(data, limits=limits)

    def test_a_webp_canvas_check_still_runs_when_the_settings_are_valid(self) -> None:
        # The order changed, not the check: same codes, no plugin, no decoder.
        for name, data, limits, code in self.webp_cases():
            for value in ("default", None, 10**12):
                with self.subTest(case=name, max_image_pixels=value):
                    with (
                        mock.patch.object(Image, "open", side_effect=AssertionError("Pillow opened it")) as opener,
                        constructions() as constructor,
                        mock.patch.object(WebPImagePlugin._webp, "WebPAnimDecoder", side_effect=AssertionError("decoder built")) as decoder,
                    ):
                        if value == "default":
                            self.fails(code, data, "image/webp", limits)
                        else:
                            with mock.patch.object(Image, "MAX_IMAGE_PIXELS", value):
                                self.fails(code, data, "image/webp", limits)
                    opener.assert_not_called()
                    constructor.assert_not_called()
                    decoder.assert_not_called()

    def test_a_valid_webp_still_prepares_with_every_valid_setting(self) -> None:
        data = encode(asymmetric(), "WEBP", lossless=True)
        for value in ("default", None, 1_000_000, 6):
            with self.subTest(max_image_pixels=value):
                if value == "default":
                    result = self.prepare(data, "image/webp")
                else:
                    with mock.patch.object(Image, "MAX_IMAGE_PIXELS", value):
                        result = self.prepare(data, "image/webp")
                self.assertEqual((result.rendition.size.width_px, result.rendition.size.height_px), (3, 2))

    def test_a_missing_capability_beats_an_invalid_setting_and_an_oversized_canvas(self) -> None:
        data = webp_vp8x_header(20_000, 20_000)
        for value in (math.nan, 0, "1000"):
            with self.subTest(max_image_pixels=repr(value)):
                with mock.patch.object(Image, "MAX_IMAGE_PIXELS", value):
                    with hidden_webp_import(ModuleNotFoundError), constructions() as constructor:
                        error = self.fails(Code.IMAGE_SUPPORT_UNAVAILABLE, data, "image/webp")
                    constructor.assert_not_called()
                    self.assertEqual(str(error), SUPPORT_MESSAGE)
                    real = Image.core
                    with mock.patch.object(Image, "core", CoreProxy(real, {"zip_encoder"})), constructions() as constructor:
                        error = self.fails(Code.IMAGE_SUPPORT_UNAVAILABLE, data, "image/webp")
                    constructor.assert_not_called()
                    self.assertEqual(str(error), SUPPORT_MESSAGE)
        # Without an invalid setting, a missing capability still beats the canvas check.
        with hidden_webp_import(ModuleNotFoundError):
            error = self.fails(Code.IMAGE_SUPPORT_UNAVAILABLE, data, "image/webp")
        self.assertEqual(str(error), SUPPORT_MESSAGE)
        # ... and so does an unreadable header.
        with hidden_webp_import(ModuleNotFoundError):
            self.fails(Code.IMAGE_SUPPORT_UNAVAILABLE, b"RIFF\x04\x00\x00\x00WEBP", "image/webp")

    def test_truncated_image_loading_beats_an_invalid_setting_and_an_oversized_canvas(self) -> None:
        for name, data, limits, _ in self.webp_cases():
            for value in ("default", math.nan, None):
                with self.subTest(case=name, max_image_pixels=repr(value)):
                    with mock.patch.object(ImageFile, "LOAD_TRUNCATED_IMAGES", True):
                        if value == "default":
                            self.settings_unsafe(data, limits=limits)
                        else:
                            with mock.patch.object(Image, "MAX_IMAGE_PIXELS", value):
                                self.settings_unsafe(data, limits=limits)
                        self.assertIs(ImageFile.LOAD_TRUNCATED_IMAGES, True)
                    self.assertIs(ImageFile.LOAD_TRUNCATED_IMAGES, False)

    def test_other_formats_report_an_invalid_setting_before_their_size(self) -> None:
        cases = (
            ("PNG", png_header_only(20_000, 20_000), "image/png", None),
            ("PNG", png_header_only(6_325, 6_325), "image/png", None),
            ("JPEG", crafted_jpeg(20_000, 20_000), "image/jpeg", None),
            ("JPEG", encode(blocks(), "JPEG"), "image/jpeg", ImageLimits(max_side=10)),
        )
        for fmt, data, media_type, limits in cases:
            for value in (math.nan, 1000.0, True, 0, "1000"):
                with self.subTest(format=fmt, size=len(data), max_image_pixels=repr(value)):
                    with mock.patch.object(Image, "MAX_IMAGE_PIXELS", value):
                        self.settings_unsafe(data, media_type, limits)
            for value in ("default", None):
                with self.subTest(format=fmt, size=len(data), valid_max_image_pixels=value):
                    if value == "default":
                        self.fails(Code.IMAGE_TOO_LARGE, data, media_type, limits)
                    else:
                        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", value):
                            self.fails(Code.IMAGE_TOO_LARGE, data, media_type, limits)

    def test_checks_that_need_no_pillow_still_come_first(self) -> None:
        data = webp_vp8x_header(20_000, 20_000)
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", math.nan):
            self.fails(Code.UNSUPPORTED_IMAGE_FORMAT, data, "image/gif")
            self.fails(Code.IMAGE_INTEGRITY_MISMATCH, data, "image/webp", sha256="0" * 64)
            self.fails(Code.IMAGE_UNVERIFIED, data, "image/webp", byte_size=None)
            # The byte limit is checked before anything else, even before hashing.
            self.fails(Code.IMAGE_TOO_LARGE, data, "image/webp", ImageLimits(max_bytes=10))
            self.fails(Code.IMAGE_TOO_LARGE, data, "image/webp", ImageLimits(max_bytes=10), sha256="0" * 64)
            self.fails(Code.IMAGE_SETTINGS_UNSAFE, data, "image/webp")

    def test_the_canvas_reader_is_not_called_before_the_global_checks(self) -> None:
        real = images_module._webp_canvas_size
        data = webp_vp8x_header(20_000, 20_000)
        with mock.patch.object(images_module, "_webp_canvas_size", wraps=real) as reader:
            with mock.patch.object(Image, "MAX_IMAGE_PIXELS", math.nan):
                self.fails(Code.IMAGE_SETTINGS_UNSAFE, data, "image/webp")
            with mock.patch.object(ImageFile, "LOAD_TRUNCATED_IMAGES", True):
                self.fails(Code.IMAGE_SETTINGS_UNSAFE, data, "image/webp")
            with hidden_webp_import(ModuleNotFoundError):
                self.fails(Code.IMAGE_SUPPORT_UNAVAILABLE, data, "image/webp")
            with mock.patch.object(Image, "core", CoreProxy(Image.core, {"zip_encoder"})):
                self.fails(Code.IMAGE_SUPPORT_UNAVAILABLE, data, "image/webp")
            reader.assert_not_called()
            self.fails(Code.IMAGE_TOO_LARGE, data, "image/webp")
            reader.assert_called_once_with(data)

    def test_the_order_of_the_checks(self) -> None:
        names = ("_import_pillow", "_capabilities_present", "_valid_max_image_pixels", "_webp_canvas_size", "_detected_format")
        manager = mock.Mock()
        data = encode(asymmetric(), "WEBP", lossless=True)
        with contextlib.ExitStack() as stack:
            for name in names:
                patched = stack.enter_context(mock.patch.object(images_module, name, wraps=getattr(images_module, name)))
                manager.attach_mock(patched, name)
            self.assertIsInstance(self.prepare(data, "image/webp"), PreparedImage)
        called = [call[0] for call in manager.mock_calls]
        self.assertEqual(called, list(names))


class SourceRuleTests(unittest.TestCase):
    """Static checks of images.py; they need no Pillow."""

    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))

    def names(self) -> set[str]:
        found: set[str] = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Name):
                found.add(node.id)
            elif isinstance(node, ast.Attribute):
                found.add(node.attr)
            elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                found.add(node.name)
        return found

    def test_the_module_does_not_touch_the_warnings_machinery(self) -> None:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                self.assertNotIn("warnings", {alias.name.split(".")[0] for alias in node.names})
                self.assertNotIn("logging", {alias.name.split(".")[0] for alias in node.names})
            elif isinstance(node, ast.ImportFrom):
                self.assertNotIn((node.module or "").split(".")[0], {"warnings", "logging"})
        names = self.names()
        for banned in (
            "catch_warnings", "simplefilter", "filterwarnings", "resetwarnings", "showwarning",
            "formatwarning", "captureWarnings", "filters",
        ):
            with self.subTest(name=banned):
                self.assertNotIn(banned, names)

    def test_the_module_never_assigns_pillow_globals(self) -> None:
        # bugfix.md 2.11: assigning, deleting and setattr/delattr are banned;
        # reading MAX_IMAGE_PIXELS is allowed (and required by 2.4).
        def ends_in_core_or_features(node: ast.AST) -> bool:
            return isinstance(node, ast.Attribute) and (
                node.attr in {"core", "features"} or ends_in_core_or_features(node.value)
            ) or (isinstance(node, ast.Name) and node.id in {"core", "features"})

        for node in ast.walk(self.tree):
            targets: list[ast.AST] = []
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                targets = [node.target]
            elif isinstance(node, ast.Delete):
                targets = node.targets
            for target in targets:
                if isinstance(target, (ast.Attribute, ast.Subscript)):
                    with self.subTest(line=node.lineno):
                        if isinstance(target, ast.Attribute):
                            self.assertNotIn(
                                target.attr, {"MAX_IMAGE_PIXELS", "LOAD_TRUNCATED_IMAGES", "WARN_POSSIBLE_FORMATS", "core"}
                            )
                        self.assertFalse(ends_in_core_or_features(target.value), ast.unparse(target))
            if isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
                if name in {"setattr", "delattr"}:
                    self.fail(f"setattr/delattr at line {node.lineno}")
        self.assertIn('"MAX_IMAGE_PIXELS"', SOURCE.read_text(encoding="utf-8"))  # it is read

    def test_the_module_never_calls_image_open(self) -> None:
        # H1 regression: Pillow's Image.open runs the warning-band check.
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Attribute):
                with self.subTest(line=node.lineno):
                    self.assertNotIn(node.attr, {"open", "init", "preinit", "registered_extensions"})

    def test_sdk_logic_runs_outside_broad_handlers(self) -> None:
        # bugfix.md 2.27: a try with "except Exception" holds only Pillow calls.
        sdk_logic = {
            "_header_problem", "_size_problem", "_pillow_bomb_problem", "_png_problem", "_trns_accepted",
            "_png_structure_scan", "_png_structure_walk", "_valid_orientation", "_detected_format",
            "_pillow_version_supported", "_webp_canvas_size",
        }
        tables = {"_TRANSPOSE_BY_ORIENTATION", "_TRNS_ALLOWED", "_DECODER_ATTRIBUTE", "_FACTORY_BY_FORMAT"}
        broad = 0
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Try) and any(
                handler.type is not None and ast.unparse(handler.type) == "Exception" for handler in node.handlers
            ):
                broad += 1
                for statement in node.body:
                    for child in ast.walk(statement):
                        with self.subTest(line=child.lineno if hasattr(child, "lineno") else node.lineno):
                            if isinstance(child, ast.Call) and isinstance(child.func, ast.Name):
                                self.assertNotIn(child.func.id, sdk_logic)
                            if isinstance(child, ast.Name):
                                self.assertNotIn(child.id, tables)
        self.assertGreater(broad, 0)

    def test_the_module_has_no_bare_or_base_exception_handlers(self) -> None:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ExceptHandler):
                with self.subTest(line=node.lineno):
                    self.assertIsNotNone(node.type)
                    self.assertNotIn("BaseException", {n.id for n in ast.walk(node.type) if isinstance(n, ast.Name)})

    def test_every_broad_handler_lets_memory_errors_through(self) -> None:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Try):
                names = [
                    ast.unparse(handler.type) for handler in node.handlers if handler.type is not None
                ]
                if "Exception" in names:
                    with self.subTest(line=node.lineno):
                        self.assertIn("MemoryError", names)
                        self.assertLess(names.index("MemoryError"), names.index("Exception"))

    def test_no_error_is_raised_inside_an_except_block(self) -> None:
        # Raising there would attach the Pillow exception as __context__.
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ExceptHandler):
                for child in ast.walk(node):
                    if isinstance(child, ast.Raise):
                        with self.subTest(line=child.lineno):
                            self.assertIsNone(child.exc, "only a bare re-raise is allowed in a handler")

    def test_there_is_no_resizing_color_management_or_enhancement(self) -> None:
        names = self.names()
        for banned in ("resize", "thumbnail", "reduce", "draft", "ImageCms", "ImageEnhance", "ImageFilter", "quantize", "exif_transpose"):
            with self.subTest(name=banned):
                self.assertNotIn(banned, names)

    def test_there_is_no_network_storage_or_async_code(self) -> None:
        text = SOURCE.read_text(encoding="utf-8")
        for banned in ("socket", "urllib", "http.client", "requests", "open(", "os.environ", "subprocess", "threading", "asyncio"):
            with self.subTest(name=banned):
                self.assertNotIn(banned, text)
        for node in ast.walk(self.tree):
            self.assertNotIsInstance(node, (ast.AsyncFunctionDef, ast.Await))


# --- EXIF orientation --------------------------------------------------------------


def expected_orientation(source: tuple[tuple[tuple[int, int, int], ...], ...], orientation: int) -> list[list[tuple[int, int, int]]]:
    """The displayed pixels for an EXIF orientation, from the EXIF definition itself."""
    height, width = len(source), len(source[0])
    rules = {
        1: ((width, height), lambda x, y: (x, y)),
        2: ((width, height), lambda x, y: (width - 1 - x, y)),
        3: ((width, height), lambda x, y: (width - 1 - x, height - 1 - y)),
        4: ((width, height), lambda x, y: (x, height - 1 - y)),
        5: ((height, width), lambda x, y: (y, x)),
        6: ((height, width), lambda x, y: (y, height - 1 - x)),
        7: ((height, width), lambda x, y: (width - 1 - y, height - 1 - x)),
        8: ((height, width), lambda x, y: (width - 1 - y, x)),
    }
    (out_width, out_height), where = rules[orientation]
    rows = []
    for y in range(out_height):
        row = []
        for x in range(out_width):
            sx, sy = where(x, y)
            row.append(source[sy][sx])
        rows.append(row)
    return rows


@requires_pillow
class OrientationTests(PrepareCase):
    def test_all_eight_orientations_in_png(self) -> None:
        for orientation in range(1, 9):
            with self.subTest(orientation=orientation):
                data = encode(asymmetric(), "PNG", exif=exif_bytes(orientation))
                result = self.prepare(data)
                output = opened(result.data)
                oracle = ImageOps.exif_transpose(opened(data)).convert("RGB")
                self.assertEqual(pixels(output), pixels(oracle))
                self.assertEqual(pixels(output), expected_orientation(ASYMMETRIC, orientation))
                self.assertEqual(result.rendition.exif_orientation, orientation)
                swapped = orientation >= 5
                self.assertEqual(output.size, (2, 3) if swapped else (3, 2))
                self.assertEqual(
                    (result.rendition.size.width_px, result.rendition.size.height_px), output.size
                )

    def test_all_eight_orientations_in_lossless_webp(self) -> None:
        for orientation in range(1, 9):
            with self.subTest(orientation=orientation):
                data = encode(asymmetric(), "WEBP", lossless=True, exif=exif_bytes(orientation))
                result = self.prepare(data, "image/webp")
                self.assertEqual(pixels(opened(result.data)), expected_orientation(ASYMMETRIC, orientation))
                self.assertEqual(result.rendition.exif_orientation, orientation)

    def test_all_eight_orientations_in_jpeg(self) -> None:
        block = 16
        for orientation in range(1, 9):
            with self.subTest(orientation=orientation):
                data = encode(blocks(block), "JPEG", quality=95, exif=exif_bytes(orientation))
                result = self.prepare(data, "image/jpeg")
                output = opened(result.data)
                oracle = ImageOps.exif_transpose(opened(data)).convert("RGB")
                self.assertEqual(output.tobytes(), oracle.tobytes())
                expected = expected_orientation(ASYMMETRIC, orientation)
                for by, row in enumerate(expected):
                    for bx, color in enumerate(row):
                        actual = output.getpixel((bx * block + block // 2, by * block + block // 2))
                        self.assertTrue(all(abs(a - b) <= 24 for a, b in zip(actual, color)), (orientation, bx, by, actual, color))
                self.assertEqual(result.rendition.exif_orientation, orientation)

    def test_a_missing_orientation_means_1(self) -> None:
        exif = Image.Exif()
        exif[0x010E] = "no orientation here"
        for data in (encode(asymmetric(), "PNG"), encode(asymmetric(), "PNG", exif=exif.tobytes())):
            with self.subTest(has_exif=b"eXIf" in data):
                result = self.prepare(data)
                self.assertEqual(result.rendition.exif_orientation, 1)
                self.assertEqual(pixels(opened(result.data)), [list(row) for row in ASYMMETRIC])

    def test_invalid_orientations_mean_1(self) -> None:
        cases = {
            "zero": exif_bytes(0),
            "nine": exif_bytes(9),
            "large": exif_bytes(65_535),
            "ascii text": raw_exif(2, 2, b"6\x00"),
            "rational": raw_exif(5, 1, b""),
            "garbage exif": b"Exif\x00\x00" + b"\xff" * 40,
            "truncated exif": exif_bytes(6)[:12],
        }
        for name, exif in cases.items():
            with self.subTest(case=name):
                data = encode(asymmetric(), "PNG", exif=exif)
                result = self.prepare(data)
                self.assertEqual(result.rendition.exif_orientation, 1)
                self.assertEqual(pixels(opened(result.data)), [list(row) for row in ASYMMETRIC])

    def test_an_xmp_orientation_is_used_as_pillow_reads_it(self) -> None:
        info = PngImagePlugin.PngInfo()
        info.add_itxt(
            "XML:com.adobe.xmp",
            '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description xmlns:tiff="http://ns.adobe.com/tiff/1.0/" tiff:Orientation="6"/></rdf:RDF></x:xmpmeta>',
        )
        data = encode(asymmetric(), "PNG", pnginfo=info)
        result = self.prepare(data)
        self.assertEqual(result.rendition.exif_orientation, 6)
        self.assertEqual(pixels(opened(result.data)), pixels(ImageOps.exif_transpose(opened(data)).convert("RGB")))

    def test_a_rational_orientation_of_6_over_1_means_1(self) -> None:
        # bugfix.md 1.13, 2.18 (L2): Pillow reads RATIONAL 6/1 as an IFDRational
        # equal to 6, and exif_transpose would rotate it; the SDK does not.
        for tag_type in (5, 10):
            with self.subTest(tag_type=tag_type):
                data = encode(asymmetric(), "PNG", exif=rational_exif(tag_type, 6, 1))
                value = opened(data).getexif().get(0x0112)
                self.assertEqual(value, 6)
                self.assertIsNot(type(value), int)
                self.assertEqual(ImageOps.exif_transpose(opened(data)).size, (2, 3))
                result = self.prepare(data)
                self.assertEqual(result.rendition.exif_orientation, 1)
                self.assertEqual((result.rendition.size.width_px, result.rendition.size.height_px), (3, 2))
                self.assertEqual(pixels(opened(result.data)), [list(row) for row in ASYMMETRIC])

    def test_orientation_validation_is_strict(self) -> None:
        for value in (1, 2, 3, 4, 5, 6, 7, 8):
            self.assertEqual(images_module._valid_orientation(value), value)
        for value in (None, 0, 9, -1, True, 6.0, "6", InvalidCount(6), (6,)):
            with self.subTest(value=repr(value)):
                self.assertEqual(images_module._valid_orientation(value), 1)

    def test_orientation_applies_before_compositing(self) -> None:
        image = asymmetric("RGBA")
        image.putpixel((0, 0), (255, 0, 0, 0))  # top-left becomes transparent
        data = encode(image, "PNG", exif=exif_bytes(6))
        result = self.prepare(data)
        output = opened(result.data)
        self.assertEqual(output.size, (2, 3))
        self.assertEqual(output.getpixel((1, 0)), (255, 255, 255))  # the transparent pixel, rotated
        self.assertTrue(result.rendition.alpha_composited)


# --- transparency -----------------------------------------------------------------


@requires_pillow
class TransparencyTests(PrepareCase):
    @staticmethod
    def over_white(color: tuple[int, int, int], alpha: int) -> tuple[int, ...]:
        return tuple(round(channel * alpha / 255 + 255 * (255 - alpha) / 255) for channel in color)

    def assert_close(self, actual: tuple[int, ...], expected: tuple[int, ...]) -> None:
        self.assertTrue(all(abs(a - b) <= 1 for a, b in zip(actual, expected)), (actual, expected))

    def test_rgba_pixels_are_composited_over_white(self) -> None:
        image = Image.new("RGBA", (3, 1))
        image.putpixel((0, 0), (255, 0, 0, 0))  # fully transparent red
        image.putpixel((1, 0), (0, 0, 255, 128))  # half transparent blue
        image.putpixel((2, 0), (0, 255, 0, 255))  # opaque green
        result = self.prepare(encode(image, "PNG"))
        output = opened(result.data)
        self.assertEqual(output.mode, "RGB")
        self.assertEqual(output.getpixel((0, 0)), (255, 255, 255))
        self.assert_close(output.getpixel((1, 0)), self.over_white((0, 0, 255), 128))
        self.assertEqual(output.getpixel((2, 0)), (0, 255, 0))
        self.assertTrue(result.rendition.alpha_composited)

    def test_every_alpha_level_blends_with_white(self) -> None:
        image = Image.new("RGBA", (256, 1))
        for alpha in range(256):
            image.putpixel((alpha, 0), (10, 100, 200, alpha))
        output = opened(self.prepare(encode(image, "PNG")).data)
        for alpha in range(256):
            with self.subTest(alpha=alpha):
                self.assert_close(output.getpixel((alpha, 0)), self.over_white((10, 100, 200), alpha))

    def test_palette_transparency_is_composited_over_white(self) -> None:
        image = Image.new("P", (3, 1))
        image.putpalette([0, 0, 0, 255, 0, 0, 0, 0, 255] + [0] * (256 * 3 - 9))
        for x, index in enumerate((0, 1, 2)):
            image.putpixel((x, 0), index)
        data = encode(image, "PNG", transparency=0)
        self.assertIn(b"tRNS", data)
        result = self.prepare(data)
        output = opened(result.data)
        self.assertEqual([output.getpixel((x, 0)) for x in range(3)], [(255, 255, 255), (255, 0, 0), (0, 0, 255)])
        self.assertTrue(result.rendition.alpha_composited)

    def test_palette_entries_with_partial_alpha_are_blended(self) -> None:
        image = Image.new("P", (2, 1))
        image.putpalette([255, 0, 0, 0, 0, 255] + [0] * (256 * 3 - 6))
        image.putpixel((0, 0), 0)
        image.putpixel((1, 0), 1)
        data = encode(image, "PNG", transparency=bytes([64, 255]))
        output = opened(self.prepare(data).data)
        self.assert_close(output.getpixel((0, 0)), self.over_white((255, 0, 0), 64))
        self.assertEqual(output.getpixel((1, 0)), (0, 0, 255))

    def test_a_transparent_color_in_an_rgb_image_becomes_white(self) -> None:
        image = Image.new("RGB", (2, 1), (10, 20, 30))
        image.putpixel((1, 0), (200, 100, 50))
        data = encode(image, "PNG", transparency=(10, 20, 30))
        result = self.prepare(data)
        output = opened(result.data)
        self.assertEqual(output.getpixel((0, 0)), (255, 255, 255))
        self.assertEqual(output.getpixel((1, 0)), (200, 100, 50))
        self.assertTrue(result.rendition.alpha_composited)

    def test_grey_with_alpha_and_webp_with_alpha_are_composited(self) -> None:
        grey = Image.new("LA", (2, 1))
        grey.putpixel((0, 0), (0, 0))
        grey.putpixel((1, 0), (80, 255))
        output = opened(self.prepare(encode(grey, "PNG")).data)
        self.assertEqual([output.getpixel((x, 0)) for x in range(2)], [(255, 255, 255), (80, 80, 80)])

        rgba = Image.new("RGBA", (2, 1))
        rgba.putpixel((0, 0), (255, 0, 0, 0))
        rgba.putpixel((1, 0), (0, 0, 255, 255))
        result = self.prepare(encode(rgba, "WEBP", lossless=True, exact=True), "image/webp")
        output = opened(result.data)
        self.assertEqual([output.getpixel((x, 0)) for x in range(2)], [(255, 255, 255), (0, 0, 255)])
        self.assertTrue(result.rendition.alpha_composited)

    def test_images_without_transparency_are_not_composited(self) -> None:
        cases = (
            (encode(asymmetric(), "PNG"), "image/png"),
            (encode(asymmetric("L"), "PNG"), "image/png"),
            (encode(asymmetric("P"), "PNG"), "image/png"),
            (encode(blocks(), "JPEG"), "image/jpeg"),
            (encode(blocks(), "WEBP"), "image/webp"),
        )
        for data, media_type in cases:
            with self.subTest(mode=opened(data).mode, media_type=media_type):
                result = self.prepare(data, media_type)
                self.assertFalse(result.rendition.alpha_composited)
                self.assertEqual(opened(result.data).mode, "RGB")

    def test_an_opaque_image_with_an_alpha_channel_is_not_flagged(self) -> None:
        # Replaces the test that asserted True (bugfix.md 1.12, 2.17). The
        # pixels are the same either way.
        image = Image.new("RGBA", (2, 2), (5, 6, 7, 255))
        result = self.prepare(encode(image, "PNG"))
        self.assertFalse(result.rendition.alpha_composited)
        self.assertEqual(opened(result.data).getpixel((1, 1)), (5, 6, 7))
        self.assertEqual(result.data, self.prepare(encode(image.convert("RGB"), "PNG")).data)

    def test_transparency_metadata_that_no_pixel_uses_is_not_flagged(self) -> None:
        palette = Image.new("P", (2, 1))
        palette.putpalette([255, 0, 0, 0, 0, 255, 9, 9, 9] + [0] * (256 * 3 - 9))
        palette.putpixel((0, 0), 0)
        palette.putpixel((1, 0), 1)
        rgb = Image.new("RGB", (2, 1), (10, 20, 30))
        cases = {
            "palette, unused int entry": (encode(palette, "PNG", transparency=2), encode(palette, "PNG")),
            "palette, unused bytes entries": (encode(palette, "PNG", transparency=bytes([255, 255, 64])), encode(palette, "PNG")),
            "opaque grey with alpha": (encode(Image.new("LA", (2, 1), (80, 255)), "PNG"), encode(Image.new("L", (2, 1), 80), "PNG")),
            "unmatched rgb key": (encode(rgb, "PNG", transparency=(1, 2, 3)), encode(rgb, "PNG")),
            "opaque rgba webp": (encode(Image.new("RGBA", (2, 1), (1, 2, 3, 255)), "WEBP", lossless=True, exact=True), None),
        }
        for name, (data, plain) in cases.items():
            with self.subTest(case=name):
                media_type = "image/webp" if data.startswith(b"RIFF") else "image/png"
                result = self.prepare(data, media_type)
                self.assertFalse(result.rendition.alpha_composited)
                if plain is not None:
                    self.assertEqual(pixels(opened(result.data)), pixels(opened(self.prepare(plain).data)))

    def test_alpha_composited_is_true_when_one_pixel_is_not_opaque(self) -> None:
        for alpha in (0, 1, 128, 254):
            with self.subTest(alpha=alpha):
                image = Image.new("RGBA", (3, 3), (5, 6, 7, 255))
                image.putpixel((2, 2), (5, 6, 7, alpha))
                self.assertTrue(self.prepare(encode(image, "PNG")).rendition.alpha_composited)

    def test_the_output_never_has_an_alpha_channel(self) -> None:
        image = Image.new("RGBA", (2, 2), (0, 0, 0, 0))
        output = opened(self.prepare(encode(image, "PNG")).data)
        self.assertEqual(output.mode, "RGB")
        self.assertFalse(output.has_transparency_data)
        self.assertEqual(output.getpixel((0, 0)), (255, 255, 255))


# --- metadata ----------------------------------------------------------------------

SECRETS = ("SECRET-EXIF", "SECRET-GPS", "SECRET-XMP", "SECRET-ICC", "SECRET-TEXT", "SECRET-ZTXT", "SECRET-ITXT", "SECRET-COMMENT")
XMP = (
    '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
    '<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/" dc:title="SECRET-XMP"/></rdf:RDF></x:xmpmeta>'
)


def rich_exif() -> Any:
    exif = Image.Exif()
    exif[0x010E] = "SECRET-EXIF"
    gps = exif.get_ifd(0x8825)
    gps[1] = "N"
    gps[0x1D] = "SECRET-GPS"
    return exif


@requires_pillow
class MetadataTests(PrepareCase):
    def assert_clean(self, source: bytes, result: PreparedImage) -> None:
        present = [secret for secret in SECRETS if secret.encode() in source]
        self.assertGreaterEqual(len(present), 4, present)  # the input really carries metadata
        for secret in SECRETS:
            self.assertNotIn(secret.encode(), result.data)
        self.assertEqual(png_chunks(result.data), [b"IHDR", b"IDAT", b"IEND"])
        output = opened(result.data)
        self.assertEqual(output.info, {})
        self.assertEqual(dict(output.getexif()), {})
        self.assertIsNone(output.info.get("icc_profile"))
        self.assertEqual(output.mode, "RGB")

    def test_png_metadata_is_removed(self) -> None:
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", "SECRET-TEXT")
        info.add_text("Author", "SECRET-ZTXT", zip=True)
        info.add_itxt("Description", "SECRET-ITXT")
        info.add_itxt("XML:com.adobe.xmp", XMP)
        data = encode(asymmetric(), "PNG", pnginfo=info, exif=rich_exif(), icc_profile=b"SECRET-ICC" * 20, dpi=(300, 300))
        self.assertTrue({b"iCCP", b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"pHYs"} <= set(png_chunks(data)))
        self.assert_clean(data, self.prepare(data))

    def test_jpeg_metadata_is_removed(self) -> None:
        data = encode(
            blocks(), "JPEG", exif=rich_exif(), icc_profile=b"SECRET-ICC" * 20, xmp=XMP.encode(), comment=b"SECRET-COMMENT", dpi=(300, 300)
        )
        self.assert_clean(data, self.prepare(data, "image/jpeg"))

    def test_webp_metadata_is_removed(self) -> None:
        data = encode(blocks(), "WEBP", lossless=True, exif=rich_exif(), icc_profile=b"SECRET-ICC" * 20, xmp=XMP.encode())
        self.assert_clean(data, self.prepare(data, "image/webp"))

    def test_no_palette_or_gamma_is_carried_over(self) -> None:
        data = encode(asymmetric("P"), "PNG")
        self.assertIn(b"PLTE", data)
        result = self.prepare(data)
        self.assertEqual(png_chunks(result.data), [b"IHDR", b"IDAT", b"IEND"])
        self.assertEqual(pixels(opened(result.data)), [list(row) for row in ASYMMETRIC])


# --- output -------------------------------------------------------------------------


@requires_pillow
class OutputTests(PrepareCase):
    def test_the_output_is_an_rgb_png_of_the_rendition_size(self) -> None:
        result = self.prepare(encode(asymmetric(), "PNG"))
        self.assertTrue(result.data.startswith(b"\x89PNG\r\n\x1a\n"))
        _, kind, width, height = struct.unpack(">I4sII", result.data[8:24])
        self.assertEqual((kind, width, height), (b"IHDR", 3, 2))
        self.assertEqual(result.data[24:26], b"\x08\x02")  # 8-bit truecolour
        output = opened(result.data)
        self.assertEqual((output.format, output.mode, output.size), ("PNG", "RGB", (3, 2)))

    def test_the_digest_is_of_the_returned_bytes(self) -> None:
        result = self.prepare(encode(asymmetric(), "PNG"))
        self.assertEqual(result.rendition.sha256, hashlib.sha256(result.data).hexdigest())

    def test_the_rendition_metadata(self) -> None:
        # One pixel is half transparent, so alpha_composited is true by the
        # pixel rule of bugfix.md 2.16 (a fully opaque RGBA is now false, 2.17).
        image = asymmetric("RGBA")
        image.putpixel((1, 1), (0, 255, 255, 128))
        data = encode(image, "PNG", exif=exif_bytes(8))
        result = self.prepare(data)
        rendition = result.rendition
        self.assertIsInstance(rendition, ImageRendition)
        self.assertEqual(str(rendition.media_id), MEDIA_ID)
        self.assertEqual(rendition.policy, POLICY)
        self.assertEqual(rendition.exif_orientation, 8)
        self.assertIs(rendition.alpha_composited, True)
        self.assertEqual((rendition.size.width_px, rendition.size.height_px), (2, 3))
        self.assertNotEqual(rendition.sha256, hashlib.sha256(data).hexdigest())  # never the upload's digest
        self.assertEqual(set(rendition.model_dump()), {"media_id", "sha256", "size", "exif_orientation", "alpha_composited", "policy"})

    def test_lossless_input_keeps_every_pixel_and_is_not_resized(self) -> None:
        rng = random.Random(7)
        image = Image.new("RGB", (97, 61))
        image.frombytes(bytes(rng.randrange(256) for _ in range(97 * 61 * 3)))
        for fmt, media_type, options in (("PNG", "image/png", {}), ("WEBP", "image/webp", {"lossless": True})):
            with self.subTest(format=fmt):
                output = opened(self.prepare(encode(image, fmt, **options), media_type).data)
                self.assertEqual(output.size, (97, 61))
                self.assertEqual(output.tobytes(), image.tobytes())

    def test_a_wide_image_is_not_resized(self) -> None:
        result = self.prepare(encode(Image.new("RGB", (4_000, 3), (1, 2, 3)), "PNG"))
        self.assertEqual((result.rendition.size.width_px, result.rendition.size.height_px), (4_000, 3))

    def test_other_modes_become_rgb(self) -> None:
        cases = (
            (encode(asymmetric("1"), "PNG"), "image/png"),
            (encode(asymmetric("L"), "PNG"), "image/png"),
            (encode(Image.new("I;16", (3, 2), 1_000), "PNG"), "image/png"),
            (encode(blocks().convert("CMYK"), "JPEG"), "image/jpeg"),
            (encode(blocks().convert("L"), "JPEG"), "image/jpeg"),
        )
        for data, media_type in cases:
            with self.subTest(mode=opened(data).mode):
                output = opened(self.prepare(data, media_type).data)
                self.assertEqual(output.mode, "RGB")

    def test_the_output_is_deterministic(self) -> None:
        for data, media_type in (
            (encode(asymmetric("RGBA"), "PNG", exif=exif_bytes(6)), "image/png"),
            (encode(blocks(), "JPEG"), "image/jpeg"),
            (encode(blocks(), "WEBP"), "image/webp"),
        ):
            with self.subTest(media_type=media_type):
                first = self.prepare(data, media_type)
                second = self.prepare(data, media_type)
                self.assertEqual(first.data, second.data)
                self.assertEqual(first.rendition, second.rendition)
                self.assertEqual(first, second)
                other = self.prepare(data, media_type, id=OTHER_ID)
                self.assertEqual(other.data, first.data)
                self.assertEqual(str(other.rendition.media_id), OTHER_ID)

    def test_the_same_pixels_with_different_metadata_give_the_same_png(self) -> None:
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", "SECRET-TEXT")
        plain = self.prepare(encode(asymmetric(), "PNG"))
        tagged = self.prepare(encode(asymmetric(), "PNG", pnginfo=info, icc_profile=b"SECRET-ICC" * 20, exif=rich_exif()))
        self.assertEqual(plain.data, tagged.data)

    def test_the_result_is_a_valid_prepared_image(self) -> None:
        result = self.prepare(encode(asymmetric(), "PNG"))
        self.assertEqual(PreparedImage.model_validate(result), result)


# --- capabilities, messages, WebP coverage and handler scope ----------------------


@requires_pillow
class CapabilityTests(PrepareCase):
    """bugfix.md 2.13, 2.14 (Q2, Decision 2). Pillow is never modified."""

    def inputs(self) -> dict[str, tuple[bytes, str]]:
        return {
            "JPEG": (encode(blocks(), "JPEG"), "image/jpeg"),
            "PNG": (encode(asymmetric(), "PNG"), "image/png"),
            "WEBP": (encode(asymmetric(), "WEBP", lossless=True), "image/webp"),
        }

    def unavailable(self, data: bytes, media_type: str) -> None:
        with constructions() as constructor:
            error = self.fails(Code.IMAGE_SUPPORT_UNAVAILABLE, data, media_type)
        constructor.assert_not_called()
        self.assertEqual(str(error), SUPPORT_MESSAGE)

    def test_a_missing_decoder_for_the_selected_format(self) -> None:
        inputs = self.inputs()
        real = Image.core
        for fmt, name in (("JPEG", "jpeg_decoder"), ("PNG", "zip_decoder")):
            with self.subTest(format=fmt):
                with mock.patch.object(Image, "core", CoreProxy(real, {name})):
                    self.unavailable(*inputs[fmt])
        self.assertIs(Image.core, real)

    def test_a_missing_zlib_encoder_fails_every_format(self) -> None:
        real = Image.core
        for fmt, (data, media_type) in self.inputs().items():
            with self.subTest(format=fmt):
                with mock.patch.object(Image, "core", CoreProxy(real, {"zip_encoder"})):
                    self.assertFalse(features.check_codec("zlib"))
                    self.unavailable(data, media_type)
        self.assertIs(Image.core, real)

    def test_a_missing_webp_module(self) -> None:
        data, media_type = self.inputs()["WEBP"]
        with hidden_webp_import(ModuleNotFoundError):
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                self.unavailable(data, media_type)
        self.assertEqual([w for w in caught if issubclass(w.category, UserWarning)], [])
        # Another ImportError: Pillow warns under the application's filters, and
        # the SDK still reports image_support_unavailable.
        with hidden_webp_import(ImportError):
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                self.unavailable(data, media_type)
        self.assertEqual(len([w for w in caught if w.category is UserWarning]), 1)
        self.assertIn("PIL._webp", sys.modules)

    def test_a_webp_import_warning_raised_as_an_error_in_a_fresh_process(self) -> None:
        script = textwrap.dedent(
            """
            import builtins, hashlib, io, sys, warnings
            from PIL import Image
            from shapein3d.contracts import ImageInput
            from shapein3d.intelligence import IntelligenceError, prepare_image

            buffer = io.BytesIO(); Image.new("RGB", (4, 4)).save(buffer, "WEBP", lossless=True); data = buffer.getvalue()
            media = ImageInput(kind="image", id="00000000-0000-4000-8000-000000000011", source={"kind": "upload"},
                               media_type="image/webp", byte_size=len(data), sha256=hashlib.sha256(data).hexdigest())
            real_import = builtins.__import__
            def fake_import(name, *args, **kwargs):
                if name == "PIL._webp":
                    raise ImportError("simulated: the WebP module cannot be loaded")
                return real_import(name, *args, **kwargs)
            sys.modules.pop("PIL._webp", None)
            builtins.__import__ = fake_import
            filters = list(warnings.filters)
            try:
                prepare_image(media, data)
            except IntelligenceError as error:
                assert error.__cause__ is None and error.__context__ is None
                print(error.code.value)
            builtins.__import__ = real_import
            assert list(warnings.filters) == filters
            print("filters-unchanged")
            """
        )
        result = run(script, "-W", "error::UserWarning")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout.split(), ["image_support_unavailable", "filters-unchanged"])

    def test_a_capability_check_that_raises_is_unavailable(self) -> None:
        data, media_type = self.inputs()["PNG"]
        with mock.patch.object(Image, "core", CoreProxy(Image.core, fail=RuntimeError("probe"))):
            self.unavailable(data, media_type)
        with mock.patch.object(features, "check_codec", side_effect=RuntimeError("probe")):
            self.unavailable(data, media_type)
        with mock.patch.object(features, "check_codec", return_value="yes"):  # truthy but not True
            self.unavailable(data, media_type)
        with mock.patch.object(features, "check_module", side_effect=MemoryError):
            with self.assertRaises(MemoryError):
                self.prepare(*self.inputs()["WEBP"])

    def test_capabilities_the_format_does_not_need_change_nothing(self) -> None:
        inputs = self.inputs()
        expected = {fmt: self.prepare(data, media_type).data for fmt, (data, media_type) in inputs.items()}
        real = Image.core
        cases = (
            ("JPEG", {"zip_decoder", "jpeg_encoder"}, False),
            ("JPEG", {"jpeg_encoder"}, True),
            ("PNG", {"jpeg_decoder", "jpeg_encoder"}, True),
            ("WEBP", {"jpeg_decoder", "zip_decoder", "jpeg_encoder"}, False),
        )
        for fmt, hidden, no_webp in cases:
            with self.subTest(format=fmt, hidden=sorted(hidden), no_webp=no_webp):
                data, media_type = inputs[fmt]
                with mock.patch.object(Image, "core", CoreProxy(real, hidden)):
                    if no_webp:
                        with hidden_webp_import(ModuleNotFoundError):
                            result = self.prepare(data, media_type)
                    else:
                        result = self.prepare(data, media_type)
                self.assertEqual(result.data, expected[fmt])
        self.assertIs(Image.core, real)

    def test_the_capability_matrix(self) -> None:
        pillow = images_module._import_pillow()
        self.assertIsNotNone(pillow)
        for fmt in ("JPEG", "PNG", "WEBP"):
            self.assertIs(images_module._capabilities_present(pillow, fmt), True)


@requires_pillow
class MessageTests(PrepareCase):
    """bugfix.md 2.28: one fixed message per code, exactly."""

    def test_the_two_reworded_messages(self) -> None:
        from shapein3d.intelligence.errors import _MESSAGES

        self.assertEqual(_MESSAGES[Code.IMAGE_SUPPORT_UNAVAILABLE], SUPPORT_MESSAGE)
        self.assertEqual(_MESSAGES[Code.IMAGE_SETTINGS_UNSAFE], SETTINGS_MESSAGE)
        self.assertIn(">=13.0.0,<14.0.0", SUPPORT_MESSAGE)
        self.assertIn("shapein3d-sdk[images]", SUPPORT_MESSAGE)
        self.assertEqual(len(IntelligenceErrorCode), 9)

    def test_each_cause_of_image_settings_unsafe_has_the_message(self) -> None:
        data = encode(asymmetric(), "PNG")
        with mock.patch.object(ImageFile, "LOAD_TRUNCATED_IMAGES", True):
            for value in (None, 1_000_000):
                with self.subTest(truncated=True, max_image_pixels=value):
                    with mock.patch.object(Image, "MAX_IMAGE_PIXELS", value):
                        self.assertEqual(str(self.fails(Code.IMAGE_SETTINGS_UNSAFE, data)), SETTINGS_MESSAGE)
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 1000.0):
            error = self.fails(Code.IMAGE_SETTINGS_UNSAFE, data)
        self.assertEqual(str(error), SETTINGS_MESSAGE)
        self.assertNotIn("1000.0", str(error))


@requires_pillow
class WebPCoverageTests(PrepareCase):
    """bugfix.md 2.25, 2.26 (L10)."""

    def lossy(self) -> bytes:
        data = encode(Image.new("RGB", (37, 21), (90, 20, 200)), "WEBP", quality=80)
        self.assertEqual(data[12:16], b"VP8 ")
        return data

    def test_vp8_scale_bits_are_masked_like_pillow(self) -> None:
        data = bytearray(self.lossy())
        data[27] |= 0xC0
        data[29] |= 0xC0
        data = bytes(data)
        self.assertEqual(images_module._webp_canvas_size(data), (37, 21))
        self.assertEqual(WebPImagePlugin._get_size(data[:30]), (37, 21))

    def test_unknown_or_misplaced_first_chunks_never_reach_the_decoder(self) -> None:
        lossless = encode(asymmetric(), "WEBP", lossless=True)
        cases = {
            "VP8Y": lossless[:12] + b"VP8Y" + lossless[16:],
            "ALPH": lossless[:12] + b"ALPH" + lossless[16:],
            "ICCP": lossless[:12] + b"ICCP" + lossless[16:],
            "VP8L signature": lossless[:20] + b"\x2e" + lossless[21:],
        }
        with mock.patch.object(WebPImagePlugin._webp, "WebPAnimDecoder", side_effect=AssertionError("decoder")) as decoder:
            for name, data in cases.items():
                with self.subTest(case=name):
                    self.fails(Code.IMAGE_DECODE_FAILED, data, "image/webp")
        decoder.assert_not_called()

    def test_a_wrong_riff_size_or_canvas_never_exceeds_the_limits(self) -> None:
        lossless = encode(asymmetric(), "WEBP", lossless=True)
        for riff in (0, 4, len(lossless) * 10, 2**32 - 1):
            with self.subTest(riff_size=riff):
                data = lossless[:4] + struct.pack("<I", riff) + lossless[8:]
                try:
                    result = self.prepare(data, "image/webp")
                except IntelligenceError as error:
                    self.assertIn(error.code, {Code.IMAGE_DECODE_FAILED, Code.IMAGE_TOO_LARGE})
                else:
                    self.assertEqual((result.rendition.size.width_px, result.rendition.size.height_px), (3, 2))
        extended = encode(Image.new("RGBA", (37, 21), (1, 2, 3, 128)), "WEBP", quality=80, exif=exif_bytes(1))
        self.assertEqual(extended[12:16], b"VP8X")
        for width, height in ((64, 64), (10, 10)):
            with self.subTest(canvas=(width, height)):
                data = extended[:24] + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little") + extended[30:]
                self.fails(Code.IMAGE_DECODE_FAILED, data, "image/webp")

    def test_pillows_size_must_equal_the_sdk_canvas(self) -> None:
        data = encode(asymmetric(), "WEBP", lossless=True)
        real = images_module._webp_canvas_size

        def off_by_one(value: bytes) -> Any:
            size = real(value)
            return None if size is None else (size[0] + 1, size[1])

        with mock.patch.object(images_module, "_webp_canvas_size", side_effect=off_by_one):
            self.fails(Code.IMAGE_DECODE_FAILED, data, "image/webp")
        self.assertIsInstance(self.prepare(data, "image/webp"), PreparedImage)


@requires_pillow
class HandlerScopeTests(PrepareCase):
    """bugfix.md 2.27 (L5): an SDK bug is not reported as a corrupt image."""

    def test_an_sdk_logic_error_propagates(self) -> None:
        cases = {
            "_header_problem": (encode(asymmetric(), "PNG"), "image/png"),
            "_size_problem": (encode(asymmetric(), "PNG"), "image/png"),
            "_pillow_bomb_problem": (encode(asymmetric(), "PNG"), "image/png"),
            "_png_structure_scan": (encode(asymmetric(), "PNG"), "image/png"),
            "_png_problem": (encode(asymmetric(), "PNG"), "image/png"),
            "_trns_accepted": (encode(asymmetric(), "PNG"), "image/png"),
            "_valid_orientation": (encode(blocks(), "JPEG"), "image/jpeg"),
            "_detected_format": (encode(blocks(), "JPEG"), "image/jpeg"),
        }
        for name, (data, media_type) in cases.items():
            with self.subTest(function=name):
                with mock.patch.object(images_module, name, side_effect=RuntimeError("sdk-bug")):
                    with self.assertRaises(RuntimeError):
                        self.prepare(data, media_type)

    def test_the_bomb_backstop_maps_pillow_bomb_errors(self) -> None:
        data = encode(asymmetric(), "PNG")
        with mock.patch.object(PngImagePlugin.PngImageFile, "_open", side_effect=Image.DecompressionBombError("bomb")):
            self.fails(Code.IMAGE_TOO_LARGE, data)
        with mock.patch.object(PngImagePlugin.PngImageFile, "load_prepare", side_effect=Image.DecompressionBombWarning("bomb")):
            self.fails(Code.IMAGE_TOO_LARGE, data)
        with mock.patch.object(PngImagePlugin.PngImageFile, "load_prepare", side_effect=MemoryError):
            with self.assertRaises(MemoryError):
                self.prepare(data)


@requires_pillow
class UnitTests(unittest.TestCase):
    """Direct tests of the new private helpers."""

    def test_the_version_parser(self) -> None:
        accepted = ("13", "13.0", "13.0.0", "13.4.1", "13.1.0.1", "13.0.0.post1", "13.0.0+build.1", "13.0.0+local.1")
        rejected = (
            "12.3.0", "14.0.0", "14", "13.0.0rc1", "13.0.0b1", "13.0.0a1", "13.0.0.dev0", "13.1.0rc1", "13.1.0.dev0",
            "14.0.0.dev0", "14.0.0rc1", "13.0.0-rc1", "13.0.0c1", "13.0.0RC1", "13.0.0-1", "13.0.0post1",
            "13.0.0-post1", "13.0.0.post", "v13.0.0", " 13.0.0", "13.0.0\n", "013.0.0", "13.00.0", "1!13.0.0",
            "0!13.0.0", "13.0.0.post1.dev0", "\u0661\u0663.0.0", "13.0.0+", "13.0.0+Build", "", "not-a-version",
            b"13.0.0", 13, None,
        )
        for version in accepted:
            with self.subTest(version=version):
                self.assertIs(images_module._pillow_version_supported(version), True)
        for version in rejected:
            with self.subTest(version=repr(version)):
                self.assertIs(images_module._pillow_version_supported(version), False)

    def test_the_bomb_comparison(self) -> None:
        check = images_module._pillow_bomb_problem
        self.assertIsNone(check((40, 40), None))
        self.assertIsNone(check((40, 40), 1_600))
        self.assertIs(check((40, 40), 1_599), Code.IMAGE_TOO_LARGE)
        self.assertIs(check((0, 2), 1), Code.IMAGE_TOO_LARGE)  # max(1, 0) * max(1, 2) = 2
        self.assertIsNone(check((0, 0), 1))
        for size in ((1.0, 2), (True, 2), (2,), None, "10x10"):
            with self.subTest(size=size):
                self.assertIsNone(check(size, 1))

    def test_the_detected_format(self) -> None:
        detect = images_module._detected_format
        self.assertEqual(detect(encode(blocks(), "JPEG")), "JPEG")
        self.assertEqual(detect(encode(asymmetric(), "PNG")), "PNG")
        self.assertEqual(detect(encode(asymmetric(), "WEBP", lossless=True)), "WEBP")
        for data in (encode(asymmetric(), "GIF"), encode(asymmetric(), "BMP"), b"", b"\xff\xd8"):
            self.assertIsNone(detect(data))


# --- preservation ---------------------------------------------------------------


def random_image(rng: random.Random, mode: str, size: tuple[int, int]) -> Any:
    width, height = size
    if mode in ("RGB", "RGBA", "L", "LA"):
        image = Image.frombytes(mode, size, rng.randbytes(width * height * len(mode)))
        if "A" in mode:
            pixel = list(image.getpixel((0, 0)))
            pixel[-1] = rng.randrange(255)
            image.putpixel((0, 0), tuple(pixel))
        return image
    if mode == "P":
        image = Image.frombytes("P", size, bytes(rng.randrange(16) for _ in range(width * height)))
        image.putpalette(rng.randbytes(48))
        return image
    if mode == "1":
        return Image.frombytes("L", size, rng.randbytes(width * height)).convert("1", dither=Image.Dither.NONE)
    return Image.frombytes("I;16", size, rng.randbytes(width * height * 2))


def preservation_corpus() -> list[tuple[str, bytes, str, ImageLimits | None]]:
    """A seeded corpus of inputs outside the bug condition (design.md Preservation Checking)."""
    rng = random.Random(9001)
    cases: list[tuple[str, bytes, str, ImageLimits | None]] = []
    for mode in ("RGB", "RGBA", "L", "LA", "P", "1", "I;16"):
        for index in range(3):
            size = (rng.randrange(1, 25), rng.randrange(1, 25))
            image = random_image(rng, mode, size)
            cases.append((f"png {mode} {index}", encode(image, "PNG", exif=exif_bytes(rng.randrange(1, 9))), "image/png", None))
    for index in range(3):
        size = (rng.randrange(8, 41), rng.randrange(8, 41))
        image = random_image(rng, "RGB", size)
        options = {"quality": rng.randrange(50, 96), "exif": exif_bytes(rng.randrange(1, 9))}
        cases.append((f"jpeg rgb {index}", encode(image, "JPEG", **options), "image/jpeg", None))
    cases.append(("jpeg l", encode(random_image(rng, "L", (17, 9)), "JPEG"), "image/jpeg", None))
    cases.append(("jpeg cmyk", encode(random_image(rng, "RGB", (16, 16)).convert("CMYK"), "JPEG"), "image/jpeg", None))
    cases.append(("webp lossless", encode(random_image(rng, "RGB", (13, 7)), "WEBP", lossless=True, exif=exif_bytes(6)), "image/webp", None))
    cases.append(("webp lossy", encode(random_image(rng, "RGB", (32, 24)), "WEBP", quality=80), "image/webp", None))
    cases.append(("webp rgba", encode(random_image(rng, "RGBA", (9, 9)), "WEBP", lossless=True, exact=True), "image/webp", None))
    palette = random_image(rng, "P", (8, 6))
    palette.putpixel((0, 0), 3)
    cases.append(("png palette trns", encode(palette, "PNG", transparency=3), "image/png", None))
    cases.append(("png palette partial alpha", encode(palette, "PNG", transparency=bytes(range(0, 255, 16))), "image/png", None))
    keyed = random_image(rng, "RGB", (6, 5))
    keyed.putpixel((2, 2), (1, 2, 3))
    cases.append(("png rgb key", encode(keyed, "PNG", transparency=(1, 2, 3)), "image/png", None))
    grey = random_image(rng, "L", (6, 5))
    grey.putpixel((1, 1), 7)
    cases.append(("png grey key", encode(grey, "PNG", transparency=7), "image/png", None))
    noise = encode(random_image(rng, "RGB", (40, 40)), "PNG")
    frames = [Image.new("RGB", (4, 4), color) for color in ((255, 0, 0), (0, 255, 0))]
    cases += [
        ("truncated png", noise[: len(noise) // 2], "image/png", None),
        ("apng", encode(frames[0], "PNG", save_all=True, append_images=frames[1:]), "image/png", None),
        ("png declared jpeg", noise, "image/jpeg", None),
        ("over the side limit", noise, "image/png", ImageLimits(max_side=10)),
        ("gif declared png", encode(asymmetric(), "GIF"), "image/png", None),
        ("gif", encode(asymmetric(), "GIF"), "image/gif", None),
        ("webp header only", webp_vp8x_header(16_384, 16_384), "image/webp", None),
        ("bomb error band", png_header_only(20_000, 20_000), "image/png", None),
        ("garbage", b"\x89PNG\r\n\x1a\n" + bytes(range(256)), "image/png", None),
    ]
    return cases


def preservation_outcome(name: str, data: bytes, media_type: str, limits: ImageLimits | None) -> tuple[Any, ...]:
    try:
        result = prepare_image(media_for(data, media_type), data, limits=limits)
    except IntelligenceError as error:
        return ("error", error.code.value)
    rendition = result.rendition
    return (
        "ok",
        rendition.sha256,
        rendition.size.width_px,
        rendition.size.height_px,
        rendition.exif_orientation,
        rendition.alpha_composited,
    )


# Recorded on the UNFIXED code (Pillow 13.0.0 in the project venv) before the fix.
PRESERVATION_CODECS: tuple[Any, ...] = ('13.0.0', '1.3.1.zlib-ng', '8.0', '1.6.0')
PRESERVATION_EXPECTED: dict[str, tuple[Any, ...]] = {
    'png RGB 0': ('ok', '9a99266036b1b7ee15e9db702fab963de9a21280713dbdb910469e6aa4f8e474', 10, 2, 6, False),
    'png RGB 1': ('ok', '06373c05110f0025c96d907fb97ad5f3ff7b5e4e11bc5d4bba9bb48a20477844', 10, 19, 4, False),
    'png RGB 2': ('ok', '4735098cc650e263a5df4373db7d8575cd0944547ebf1340883630384681be58', 5, 23, 4, False),
    'png RGBA 0': ('ok', '857c40e8b530bd1e62a691dc530d7ba545edd34a727f57ba932991c1bb2f71b9', 14, 15, 2, True),
    'png RGBA 1': ('ok', '6255413f01bbf8ab536668533c4c2f064212db22917cb7a0c993ca906bc55d52', 9, 2, 1, True),
    'png RGBA 2': ('ok', 'f03c8eae80c7bedef13481003cae74ef94ecc1a911d040329e8ef58ef9775053', 21, 16, 6, True),
    'png L 0': ('ok', '46f8942e8c9ad7425cfb81574d5fd20c6e2963a5d7056ea47a2906949ff1a989', 19, 5, 7, False),
    'png L 1': ('ok', '02693f0f288ea8ef69029584dff5e9fb313718057808745118fa70443943a555', 5, 9, 1, False),
    'png L 2': ('ok', '017be8e6a6069a0616295d8b5a196ed0cedf46f4db0ddc8581fcda277e785bd9', 22, 14, 4, False),
    'png LA 0': ('ok', '75f949b07a26244e1832177bccfa7029c287e26de9574224514e0fdd60808071', 17, 2, 1, True),
    'png LA 1': ('ok', '98ac6d0f6208adcd7a2323cc49846a44577f731eb46f8124d198c2ab4f03ba9b', 20, 6, 6, True),
    'png LA 2': ('ok', '1740a6c767db9859d668367bdc6bfaa1d89d159ab4559e04b7e31f7795dcd304', 17, 4, 3, True),
    'png P 0': ('ok', '69e2895fc55b1fa05ea3e3f21ae56be6d004f6df64790fe7b5097a847fe375c3', 1, 2, 3, False),
    'png P 1': ('ok', 'ecd3c7dec0f2058cf34433c109922973a0bdea50e2d42ced4ef4ee6561605905', 16, 19, 7, False),
    'png P 2': ('ok', 'f804af3dc32eb781d40853366bfb1d376ec207c90b02b605b0a2e1e56c2efdf4', 5, 7, 8, False),
    'png 1 0': ('ok', '66c293f4bdc30b76ea76421b2beb18afa9408134a70bcc9fb52a3c7b289acc38', 11, 11, 1, False),
    'png 1 1': ('ok', '44c1df4d56c63290f4a073f99819709f07c7c449b80557888ccd5ead415f7528', 19, 22, 5, False),
    'png 1 2': ('ok', '23128a91ab26b3a927f3832d9ee8a36f5c3cd62b1b8bfdede40c9c70f3823b96', 7, 2, 1, False),
    'png I;16 0': ('ok', '7210d39da6c11007d4a5659e3426d7c7d9bc4f7cf1d8045ceb006c2f370db9e6', 10, 8, 2, False),
    'png I;16 1': ('ok', 'cb20549b6f1dcec268a25caab56511fffcb8b388033914958d5e30c83dae632a', 14, 4, 3, False),
    'png I;16 2': ('ok', '029fa28ebff9aa40b3f45f3a3b0c20e83993f4a5b7072a65e7a2d8cc19574874', 18, 14, 3, False),
    'jpeg rgb 0': ('ok', 'f16706a58859c7983ab1a59150f71bfd266cb96221850483e3409747f08811f8', 29, 32, 4, False),
    'jpeg rgb 1': ('ok', '65ce541c589744e0aa202c9815e7b288915ef6a1f3f1c9993a31d5412fade876', 39, 23, 1, False),
    'jpeg rgb 2': ('ok', '955545e75b9a3b8b6cd84c3319faf4aff00ebee84d1f1993a5bdae268ef46fde', 35, 26, 2, False),
    'jpeg l': ('ok', 'eca15ed112604dae507ab8b14405eca10c758c5794aa6d382d90743a058bb904', 17, 9, 1, False),
    'jpeg cmyk': ('ok', '0ba45d9ca864d6271eed2ac52d21b2940512a7e1c71e5c46cdbdba446e74af1c', 16, 16, 1, False),
    'webp lossless': ('ok', 'e5f96bca0310c98d7b6962f2987ca910714412ea3aa6475d12747ad2ce85ac5e', 7, 13, 6, False),
    'webp lossy': ('ok', '1377b139108c2308d1481f8966f67e897b988e495ce193539fe4b8b132a1f662', 32, 24, 1, False),
    'webp rgba': ('ok', '460cd5e65bee2e21b894ad0781ddf21c905a558c05146ed68b0614ed72a354ad', 9, 9, 1, True),
    'png palette trns': ('ok', '784377badd04cc3fb0fa1ff57539ac3ae28b0a05276e3543fb8c640c0b6953da', 8, 6, 1, True),
    'png palette partial alpha': ('ok', '904f930b537f897202c1ac04214cfe907bd5c56bc4be7c10ed3e363c7729ea44', 8, 6, 1, True),
    'png rgb key': ('ok', '80a6eb073f2f7d4c8327e0b3499125fa60927993aa603d660283030c7f65738b', 6, 5, 1, True),
    'png grey key': ('ok', '618c755ffc73c8a3e575c4a673b101bb9f86a2cca8d39b355f7c9d5070aa244c', 6, 5, 1, True),
    'truncated png': ('error', 'image_decode_failed'),
    'apng': ('error', 'image_multi_frame'),
    'png declared jpeg': ('error', 'image_format_mismatch'),
    'over the side limit': ('error', 'image_too_large'),
    'gif declared png': ('error', 'image_decode_failed'),
    'gif': ('error', 'unsupported_image_format'),
    'webp header only': ('error', 'image_too_large'),
    'bomb error band': ('error', 'image_too_large'),
    'garbage': ('error', 'image_decode_failed'),
}


def codec_versions() -> tuple[Any, ...]:
    import PIL

    return (PIL.__version__, features.version_codec("zlib"), features.version_codec("jpg"), features.version_module("webp"))


@requires_pillow
class PreservationTests(PrepareCase):
    def test_outputs_outside_the_bug_condition_are_unchanged(self) -> None:
        corpus = preservation_corpus()
        self.assertEqual(sorted(name for name, *_ in corpus), sorted(PRESERVATION_EXPECTED))
        for name, data, media_type, limits in corpus:
            with self.subTest(case=name):
                actual = preservation_outcome(name, data, media_type, limits)
                self.assert_preserved(actual, PRESERVATION_EXPECTED[name])
                if actual[0] == "ok":
                    result = prepare_image(media_for(data, media_type), data, limits=limits)
                    self.assertEqual(PreparedImage.model_validate(result), result)

    def assert_preserved(self, actual: tuple[Any, ...], expected: tuple[Any, ...]) -> None:
        if codec_versions() == PRESERVATION_CODECS or actual[0] == "error":
            self.assertEqual(actual, expected)
        else:  # other codec builds may encode differently; the rest must hold
            self.assertEqual((actual[0],) + actual[2:], (expected[0],) + expected[2:])

    def test_valid_m_values_give_the_same_outputs(self) -> None:
        for value in (None, 10**12, 89_478_485):
            with mock.patch.object(Image, "MAX_IMAGE_PIXELS", value):
                for name, data, media_type, limits in preservation_corpus():
                    with self.subTest(max_image_pixels=value, case=name):
                        self.assert_preserved(preservation_outcome(name, data, media_type, limits), PRESERVATION_EXPECTED[name])


# --- optional dependency ------------------------------------------------------------

BLOCK_PILLOW = "import sys\nsys.modules['PIL'] = None  # import PIL now raises ImportError\n"


class OptionalDependencyTests(unittest.TestCase):
    """Run with Pillow blocked in a fresh interpreter, whether or not it is installed."""

    def test_the_sdk_imports_without_pillow(self) -> None:
        for target in ("shapein3d", "shapein3d.intelligence", "shapein3d.intelligence.images", "shapein3d.contracts", "shapein3d.providers"):
            with self.subTest(module=target):
                result = run(BLOCK_PILLOW + f"import {target}\n")
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_preparing_without_pillow_raises_the_documented_error(self) -> None:
        script = BLOCK_PILLOW + textwrap.dedent(
            """
            import hashlib, struct, zlib
            from shapein3d.contracts import ImageInput
            from shapein3d.intelligence import IntelligenceError, IntelligenceErrorCode, ImageLimits, prepare_image

            def chunk(kind, body):
                return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
            data = (b"\\x89PNG\\r\\n\\x1a\\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
                    + chunk(b"IDAT", zlib.compress(b"\\x00\\xff\\x00\\x00")) + chunk(b"IEND", b""))
            def media(**overrides):
                values = dict(kind="image", id="00000000-0000-4000-8000-000000000011", source={"kind": "upload"},
                              media_type="image/png", byte_size=len(data), sha256=hashlib.sha256(data).hexdigest())
                values.update(overrides)
                return ImageInput(**values)
            try:
                prepare_image(media(), data)
            except IntelligenceError as error:
                assert error.code is IntelligenceErrorCode.IMAGE_SUPPORT_UNAVAILABLE, error.code
                assert error.__cause__ is None and error.__context__ is None
                assert "shapein3d-sdk[images]" in str(error), str(error)
                assert str(error) == ("Image preparation needs a final release of Pillow >=13.0.0,<14.0.0 with support "
                                      "for the image's format and PNG output; install shapein3d-sdk[images]."), str(error)
                print("unavailable")
            # Checks that need no Pillow still run first.
            for overrides, expected in (({"sha256": "0" * 64}, "image_integrity_mismatch"),
                                        ({"media_type": "image/gif"}, "unsupported_image_format"),
                                        ({"byte_size": None}, "image_unverified")):
                try:
                    prepare_image(media(**overrides), data)
                except IntelligenceError as error:
                    assert error.code.value == expected, (error.code, expected)
            try:
                prepare_image(media(), data, limits=ImageLimits(max_bytes=1))
            except IntelligenceError as error:
                assert error.code.value == "image_too_large"
            import sys
            assert sys.modules["PIL"] is None
            print("done")
            """
        )
        result = run(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ["unavailable", "done"])

    def test_a_webp_without_pillow_is_unavailable_whatever_its_header_says(self) -> None:
        # The WebP canvas check is image-specific, so it runs after the Pillow check.
        script = BLOCK_PILLOW + textwrap.dedent(
            """
            import hashlib, struct
            from shapein3d.contracts import ImageInput
            from shapein3d.intelligence import IntelligenceError, prepare_image

            def vp8x(width, height):
                body = b"\\x00\\x00\\x00\\x00" + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
                chunk = b"VP8X" + struct.pack("<I", len(body)) + body
                return b"RIFF" + struct.pack("<I", 4 + len(chunk)) + b"WEBP" + chunk
            for data in (vp8x(20000, 20000), vp8x(16, 16)[:20], b"RIFF\\x04\\x00\\x00\\x00WEBP"):
                media = ImageInput(kind="image", id="00000000-0000-4000-8000-000000000011", source={"kind": "upload"},
                                   media_type="image/webp", byte_size=len(data), sha256=hashlib.sha256(data).hexdigest())
                try:
                    prepare_image(media, data)
                except IntelligenceError as error:
                    print(error.code.value)
            """
        )
        result = run(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ["image_support_unavailable"] * 3)

    @requires_pillow
    def test_pillow_is_imported_only_when_an_image_is_prepared(self) -> None:
        script = textwrap.dedent(
            """
            import hashlib, io, sys
            import shapein3d.intelligence
            from shapein3d.intelligence import ImageLimits, PreparedImage, ImagePreparer, prepare_image
            from shapein3d.contracts import ImageInput
            assert not [m for m in sys.modules if m == "PIL" or m.startswith("PIL.")], "imported too early"
            ImageLimits()
            import struct, zlib
            def chunk(kind, body):
                return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
            data = (b"\\x89PNG\\r\\n\\x1a\\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
                    + chunk(b"IDAT", zlib.compress(b"\\x00\\xff\\x00\\x00")) + chunk(b"IEND", b""))
            media = ImageInput(kind="image", id="00000000-0000-4000-8000-000000000011", source={"kind": "upload"},
                               media_type="image/png", byte_size=len(data), sha256=hashlib.sha256(data).hexdigest())
            prepare_image(media, data)
            assert "PIL.Image" in sys.modules
            print("lazy")
            """
        )
        result = run(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "lazy")

    @requires_pillow
    def test_the_installed_pillow_is_13_0_0_or_later_and_below_14(self) -> None:
        import PIL

        major, minor, micro = (int(part) for part in PIL.__version__.split(".")[:3])
        self.assertGreaterEqual((major, minor, micro), (13, 0, 0))
        self.assertLess(major, 14)


if __name__ == "__main__":
    unittest.main()
