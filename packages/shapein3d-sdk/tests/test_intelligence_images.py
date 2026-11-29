"""Tests for the image preparation types: ImageLimits, PreparedImage and ImagePreparer.

These tests need no Pillow. PNG bytes are built with the standard library, and
the import tests run in subprocesses so that they see a fresh ``sys.modules``.
"""

import ast
import dataclasses
import hashlib
import inspect
import json
import random
import struct
import subprocess
import sys
import tomllib
import typing
import unittest
import zlib
from pathlib import Path
from typing import Any, Protocol

from pydantic import ValidationError as PydanticValidationError

import shapein3d.intelligence.images as images_module
from shapein3d.contracts import ContractModel, ImageInput, ImageRendition
from shapein3d.core.exceptions import ConfigurationError
from shapein3d.intelligence.images import (
    DEFAULT_MAX_BYTES,
    DEFAULT_MAX_PIXELS,
    DEFAULT_MAX_SIDE,
    PILLOW_DEFAULT_MAX_IMAGE_PIXELS,
    ImageLimits,
    ImagePreparer,
    PreparedImage,
)

SOURCE = Path(images_module.__file__ or "")
PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"
POLICY = "oriented-png-rgb-white-v1"
MEDIA_ID = "00000000-0000-4000-8000-000000000011"


def run(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60)


def png(width: int, height: int, rgb: tuple[int, int, int] = (255, 0, 0)) -> bytes:
    """A valid 8-bit RGB PNG, built without Pillow."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + bytes(rgb) * width
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b"")


def rendition(data: bytes, width: int, height: int, **overrides: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "media_id": MEDIA_ID,
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": {"width_px": width, "height_px": height},
        "exif_orientation": 1,
        "alpha_composited": False,
        "policy": POLICY,
    }
    value.update(overrides)
    return value


def prepared(width: int = 4, height: int = 3) -> PreparedImage:
    data = png(width, height)
    return PreparedImage(data=data, rendition=rendition(data, width, height))


def build_chunk(kind: bytes, body: bytes = b"", *, crc: int | None = None) -> bytes:
    if crc is None:
        crc = zlib.crc32(kind + body)
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)


def policy_png(width: int, height: int, *, depth: int = 8, colour: int = 2, compression: int = 0, flt: int = 0,
               interlace: int = 0, before_idat: bytes = b"", after_idat: bytes = b"", end: bytes | None = None,
               idat_parts: int = 1) -> bytes:
    """A PNG built from chunks, so each policy rule can be broken on its own."""
    header = struct.pack(">IIBBBBB", width, height, depth, colour, compression, flt, interlace)
    row = b"\x00" + b"\x10\x20\x30" * width
    compressed = zlib.compress(row * height)
    step = max(1, len(compressed) // idat_parts)
    pieces = [compressed[i : i + step] for i in range(0, len(compressed), step)]
    idat = b"".join(build_chunk(b"IDAT", piece) for piece in pieces)
    return (
        b"\x89PNG\r\n\x1a\n" + build_chunk(b"IHDR", header) + before_idat + idat + after_idat
        + (build_chunk(b"IEND") if end is None else end)
    )


MSG_SIGNATURE = "data must be a PNG image"
MSG_STRUCTURE = "data must be a complete PNG with valid chunk lengths and checksums"
MSG_LAYOUT = "data must hold only a PNG header and image data, in that order"
MSG_END = "data must finish with one empty end marker and nothing after it"
MSG_PIXEL_FORMAT = (
    "data must be a truecolour PNG with eight bits per channel and standard compression and filtering"
)
MSG_SIZE = "the PNG size does not equal rendition.size"
MSG_DIGEST = "the SHA-256 of data does not equal rendition.sha256"
POLICY_MESSAGES = {MSG_SIGNATURE, MSG_STRUCTURE, MSG_LAYOUT, MSG_END, MSG_PIXEL_FORMAT, MSG_SIZE, MSG_DIGEST}


def messages(error: PydanticValidationError) -> list[str]:
    """The fixed messages of a model-validator failure, without Pydantic's prefix."""
    found = []
    for entry in error.errors(include_input=False, include_url=False):
        message = entry["msg"]
        found.append(message.removeprefix("Value error, "))
    return found


def error_text(error: PydanticValidationError) -> str:
    """``str(error)`` without Pydantic's own lines: the URL line, which carries its
    version, and the "1 validation error for PreparedImage" count line."""
    lines = str(error).split("\n")
    return "\n".join(
        line for line in lines if "errors.pydantic.dev" not in line and "validation error" not in line
    )


# --- ImageLimits -----------------------------------------------------------


class ImageLimitsTests(unittest.TestCase):
    def test_the_defaults(self) -> None:
        limits = ImageLimits()
        self.assertEqual(limits.max_bytes, 25 * 1024 * 1024)
        self.assertEqual(limits.max_pixels, 40_000_000)
        self.assertEqual(limits.max_side, 12_000)
        self.assertEqual(
            (DEFAULT_MAX_BYTES, DEFAULT_MAX_PIXELS, DEFAULT_MAX_SIDE), (26_214_400, 40_000_000, 12_000)
        )

    def test_the_fields_are_exactly_the_three_limits(self) -> None:
        self.assertEqual([item.name for item in dataclasses.fields(ImageLimits)], ["max_bytes", "max_pixels", "max_side"])

    def test_stricter_limits_are_accepted(self) -> None:
        limits = ImageLimits(max_bytes=1, max_pixels=1, max_side=1)
        self.assertEqual((limits.max_bytes, limits.max_pixels, limits.max_side), (1, 1, 1))
        limits = ImageLimits(max_bytes=5 * 1024 * 1024)
        self.assertEqual((limits.max_pixels, limits.max_side), (DEFAULT_MAX_PIXELS, DEFAULT_MAX_SIDE))

    def test_large_byte_and_side_limits_are_accepted(self) -> None:
        limits = ImageLimits(max_bytes=10**12, max_side=10**9)
        self.assertEqual((limits.max_bytes, limits.max_side), (10**12, 10**9))

    def test_non_positive_limits_are_rejected(self) -> None:
        for name in ("max_bytes", "max_pixels", "max_side"):
            for value in (0, -1, -10**9):
                with self.subTest(field=name, value=value):
                    with self.assertRaises(ConfigurationError) as ctx:
                        ImageLimits(**{name: value})
                    self.assertIn(name, str(ctx.exception))
                    self.assertIn("positive", str(ctx.exception))

    def test_booleans_are_rejected(self) -> None:
        for name in ("max_bytes", "max_pixels", "max_side"):
            for value in (True, False):
                with self.subTest(field=name, value=value):
                    with self.assertRaises(ConfigurationError) as ctx:
                        ImageLimits(**{name: value})
                    self.assertIn("must be an int", str(ctx.exception))

    def test_floats_and_other_types_are_rejected(self) -> None:
        for name in ("max_bytes", "max_pixels", "max_side"):
            for value in (1.0, 1000.0, 1.5, float("inf"), float("nan"), "1000", None, [1], b"1"):
                with self.subTest(field=name, value=repr(value)):
                    with self.assertRaises(ConfigurationError):
                        ImageLimits(**{name: value})

    def test_int_subclasses_are_rejected(self) -> None:
        class Count(int):
            pass

        with self.assertRaises(ConfigurationError):
            ImageLimits(max_side=Count(5))

    def test_the_pixel_limit_cannot_exceed_pillows_default(self) -> None:
        self.assertEqual(PILLOW_DEFAULT_MAX_IMAGE_PIXELS, 89_478_485)
        self.assertEqual(ImageLimits(max_pixels=89_478_485).max_pixels, 89_478_485)
        for value in (89_478_486, 2 * 89_478_485, 10**12):
            with self.subTest(value=value):
                with self.assertRaises(ConfigurationError) as ctx:
                    ImageLimits(max_pixels=value)
                self.assertIn("89,478,485", str(ctx.exception))

    def test_the_default_is_below_pillows_default(self) -> None:
        self.assertLess(DEFAULT_MAX_PIXELS, PILLOW_DEFAULT_MAX_IMAGE_PIXELS)

    def test_the_bound_does_not_read_pillows_mutable_global(self) -> None:
        # The bound is a constant of this module: changing PIL's global, if PIL
        # is installed, must change nothing. (prepare_image reads the global at
        # call time, bugfix.md 2.7; the ImageLimits bound never does, 2.11.)
        init_source = ast.unparse(
            next(
                node
                for node in ast.walk(ast.parse(SOURCE.read_text(encoding="utf-8")))
                if isinstance(node, ast.FunctionDef) and node.name == "__post_init__"
            )
        )
        self.assertIn("PILLOW_DEFAULT_MAX_IMAGE_PIXELS", init_source)
        self.assertNotIn("MAX_IMAGE_PIXELS'", init_source)
        self.assertNotIn('"MAX_IMAGE_PIXELS"', init_source)
        result = run(
            "import importlib.util, sys\n"
            "if importlib.util.find_spec('PIL') is None:\n"
            "    print('no-pil'); sys.exit(0)\n"
            "from PIL import Image\n"
            "Image.MAX_IMAGE_PIXELS = 10**12\n"
            "from shapein3d.core.exceptions import ConfigurationError\n"
            "from shapein3d.intelligence.images import ImageLimits\n"
            "try:\n"
            "    ImageLimits(max_pixels=10**11)\n"
            "except ConfigurationError:\n"
            "    print('rejected')\n"
            "else:\n"
            "    print('accepted'); sys.exit(1)\n"
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_the_sdk_never_sets_pillows_limit(self) -> None:
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    with self.subTest(line=node.lineno):
                        self.assertFalse(isinstance(target, ast.Attribute) and target.attr == "MAX_IMAGE_PIXELS")

    def test_limits_are_keyword_only(self) -> None:
        with self.assertRaises(TypeError):
            ImageLimits(1, 2, 3)  # type: ignore[misc]

    def test_unknown_fields_are_rejected(self) -> None:
        for name in ("max_width", "max_height", "max_frames", "formats", "timeout", "extra"):
            with self.subTest(field=name):
                with self.assertRaises(TypeError):
                    ImageLimits(**{name: 1})  # type: ignore[arg-type]

    def test_limits_are_immutable(self) -> None:
        limits = ImageLimits()
        for name in ("max_bytes", "max_pixels", "max_side"):
            with self.subTest(field=name):
                with self.assertRaises(dataclasses.FrozenInstanceError):
                    setattr(limits, name, 1)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            limits.max_frames = 1  # type: ignore[attr-defined]

    def test_equal_limits_are_equal_and_hashable(self) -> None:
        self.assertEqual(ImageLimits(), ImageLimits())
        self.assertEqual(hash(ImageLimits(max_side=10)), hash(ImageLimits(max_side=10)))
        self.assertNotEqual(ImageLimits(), ImageLimits(max_side=10))

    def test_replace_validates_again(self) -> None:
        with self.assertRaises(ConfigurationError):
            dataclasses.replace(ImageLimits(), max_pixels=0)

    def test_the_error_is_a_configuration_error(self) -> None:
        with self.assertRaises(ConfigurationError):
            ImageLimits(max_bytes=0)


# --- PreparedImage -----------------------------------------------------------


class PreparedImageTests(unittest.TestCase):
    def test_a_valid_prepared_image(self) -> None:
        data = png(4, 3)
        item = PreparedImage(data=data, rendition=rendition(data, 4, 3))
        self.assertEqual(item.data, data)
        self.assertIs(type(item.data), bytes)
        self.assertIsInstance(item.rendition, ImageRendition)
        self.assertEqual(item.rendition.sha256, hashlib.sha256(data).hexdigest())

    def test_it_is_a_frozen_contract_with_exactly_two_fields(self) -> None:
        self.assertTrue(issubclass(PreparedImage, ContractModel))
        self.assertEqual(list(PreparedImage.model_fields), ["data", "rendition"])
        config = PreparedImage.model_config
        self.assertIs(config["frozen"], True)
        self.assertEqual(config["extra"], "forbid")
        self.assertIs(config["hide_input_in_errors"], True)

    def test_the_rendition_is_the_existing_contract(self) -> None:
        self.assertIs(PreparedImage.model_fields["rendition"].annotation, ImageRendition)

    def test_a_rendition_instance_is_accepted(self) -> None:
        data = png(2, 2)
        item = PreparedImage(data=data, rendition=ImageRendition(**rendition(data, 2, 2)))
        self.assertEqual(item.rendition.size.width_px, 2)

    def test_a_bytearray_is_copied_into_bytes(self) -> None:
        data = bytearray(png(2, 2))
        item = PreparedImage(data=data, rendition=rendition(bytes(data), 2, 2))
        data[-1] ^= 0xFF
        self.assertIs(type(item.data), bytes)
        self.assertEqual(hashlib.sha256(item.data).hexdigest(), item.rendition.sha256)

    def test_the_digest_must_match_the_bytes(self) -> None:
        data = png(4, 3)
        other = png(4, 3, (0, 0, 255))
        with self.assertRaises(PydanticValidationError) as ctx:
            PreparedImage(data=data, rendition=rendition(other, 4, 3))
        self.assertIn("SHA-256", str(ctx.exception))

    def test_one_changed_byte_is_caught(self) -> None:
        data = png(4, 3)
        changed = data[:-5] + bytes([data[-5] ^ 1]) + data[-4:]
        with self.assertRaises(PydanticValidationError):
            PreparedImage(data=changed, rendition=rendition(data, 4, 3))

    def test_the_size_must_match_the_png_header(self) -> None:
        # Replaces the test that expected "4x3" in the message (bugfix.md 3.15,
        # Decision 1): the same rejection, with a fixed message (2.21).
        data = png(4, 3)
        for width, height in ((3, 4), (4, 4), (1, 1), (400, 300), (7, 9)):
            with self.subTest(size=(width, height)):
                with self.assertRaises(PydanticValidationError) as ctx:
                    PreparedImage(data=data, rendition=rendition(data, width, height))
                self.assertEqual(messages(ctx.exception), [MSG_SIZE])
                text = error_text(ctx.exception)
                for value in ("4x3", f"{width}x{height}", "4 x 3"):
                    self.assertNotIn(value, text)
                for number in {"4", "3", str(width), str(height)}:
                    self.assertNotRegex(text, rf"\b{number}\b")

    def test_data_must_be_a_png(self) -> None:
        cases = {
            "jpeg": b"\xff\xd8\xff\xe0" + b"\x00" * 60,
            "webp": b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 40,
            "text": b"not an image at all",
            "truncated signature": b"\x89PNG\r\n",
        }
        for name, data in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    PreparedImage(data=data, rendition=rendition(data, 4, 3))
                self.assertIn("PNG", str(ctx.exception))

    def test_a_corrupted_signature_is_rejected_even_with_a_valid_header(self) -> None:
        data = png(4, 3)
        for position in range(8):
            with self.subTest(byte=position):
                changed = data[:position] + bytes([data[position] ^ 0x20]) + data[position + 1 :]
                with self.assertRaises(PydanticValidationError) as ctx:
                    PreparedImage(data=changed, rendition=rendition(changed, 4, 3))
                self.assertIn("data must be a PNG image", str(ctx.exception))

    def test_a_png_without_a_complete_header_is_rejected(self) -> None:
        data = png(4, 3)
        for cut in (8, 12, 20, 23):
            with self.subTest(cut=cut):
                short = data[:cut]
                with self.assertRaises(PydanticValidationError):
                    PreparedImage(data=short, rendition=rendition(short, 4, 3))

    def test_the_first_chunk_must_be_ihdr(self) -> None:
        # Replaces the test that expected "IHDR" in the message (bugfix.md 3.15,
        # Decision 1): the same rejection, with a fixed message (2.21).
        data = png(4, 3)
        header = data[8:33]
        cases = {
            "type": data[:8] + build_chunk(b"IDAT", header[8:21]) + data[33:],
            "length": data[:8] + build_chunk(b"IHDR", header[8:21] + b"\x00") + data[33:],
            "text first": data[:8] + build_chunk(b"tEXt", b"a\x00b") + data[8:],
        }
        for name, changed in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    PreparedImage(data=changed, rendition=rendition(changed, 4, 3))
                self.assertEqual(messages(ctx.exception), [MSG_LAYOUT])
                text = error_text(ctx.exception)
                for kind in ("IHDR", "IDAT", "IEND", "tEXt"):
                    self.assertNotIn(kind, text)
        # A raw wrong length that breaks the chunk boundaries is a structure error.
        wrong_length = data[:8] + struct.pack(">I", 14) + data[12:]
        with self.assertRaises(PydanticValidationError) as ctx:
            PreparedImage(data=wrong_length, rendition=rendition(wrong_length, 4, 3))
        self.assertIn(messages(ctx.exception)[0], {MSG_STRUCTURE, MSG_LAYOUT})
        self.assertNotIn("IHDR", error_text(ctx.exception))

    def test_data_must_be_bytes(self) -> None:
        for value in ("text", 5, None, [1, 2], memoryview(png(2, 2)), True):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(PydanticValidationError):
                    PreparedImage(data=value, rendition=rendition(png(2, 2), 2, 2))

    def test_empty_data_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError):
            PreparedImage(data=b"", rendition=rendition(b"", 2, 2))

    def test_an_invalid_rendition_is_rejected(self) -> None:
        data = png(2, 2)
        cases = (
            {"policy": "other-policy"},
            {"exif_orientation": 9},
            {"sha256": "AB" * 32},
            {"size": {"width_px": 0, "height_px": 2}},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(PydanticValidationError):
                    PreparedImage(data=data, rendition=rendition(data, 2, 2, **overrides))

    def test_both_fields_are_required(self) -> None:
        data = png(2, 2)
        with self.assertRaises(PydanticValidationError):
            PreparedImage(rendition=rendition(data, 2, 2))  # type: ignore[call-arg]
        with self.assertRaises(PydanticValidationError):
            PreparedImage(data=data)  # type: ignore[call-arg]

    def test_unrelated_fields_are_rejected(self) -> None:
        data = png(2, 2)
        for name in ("filename", "path", "source_url", "media_type", "api_key", "metadata", "exif", "media"):
            with self.subTest(field=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    PreparedImage(data=data, rendition=rendition(data, 2, 2), **{name: "x"})
                self.assertEqual(ctx.exception.errors()[0]["type"], "extra_forbidden")

    def test_it_is_immutable(self) -> None:
        item = prepared()
        with self.assertRaises(PydanticValidationError):
            item.data = png(1, 1)  # type: ignore[misc]
        with self.assertRaises(PydanticValidationError):
            item.rendition = item.rendition  # type: ignore[misc]

    def test_a_copy_that_skips_validation_is_caught_when_used_again(self) -> None:
        item = prepared()
        broken = item.model_copy(update={"data": png(4, 3, (0, 255, 0))})
        with self.assertRaises(PydanticValidationError):
            PreparedImage.model_validate(broken)

    def test_the_bytes_never_appear_in_repr_or_serialized_output(self) -> None:
        item = prepared()
        self.assertNotIn("PNG", repr(item))
        self.assertNotIn("IHDR", repr(item))
        self.assertNotIn("data=", repr(item))
        self.assertEqual(set(item.model_dump()), {"rendition"})
        self.assertEqual(set(json.loads(item.model_dump_json())), {"rendition"})

    def test_it_cannot_be_rebuilt_from_its_serialized_form(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            PreparedImage.model_validate_json(prepared().model_dump_json())
        self.assertEqual(ctx.exception.errors()[0]["type"], "missing")

    def test_the_rendition_still_round_trips(self) -> None:
        item = prepared()
        self.assertEqual(ImageRendition.model_validate_json(item.rendition.model_dump_json()), item.rendition)

    def test_validation_error_text_does_not_repeat_the_bytes(self) -> None:
        secret = png(2, 2) + b"SECRET-TRAILER"
        with self.assertRaises(PydanticValidationError) as ctx:
            PreparedImage(data=secret, rendition=rendition(secret, 3, 3))
        self.assertNotIn("SECRET-TRAILER", str(ctx.exception))
        for entry in ctx.exception.errors(include_input=False):
            self.assertNotIn("input", entry)
        with self.assertRaises(PydanticValidationError) as ctx:
            PreparedImage(data="SECRET-TEXT", rendition=rendition(b"x", 2, 2))
        self.assertNotIn("SECRET-TEXT", str(ctx.exception))

    def test_equal_values_are_equal(self) -> None:
        self.assertEqual(prepared(), prepared())
        self.assertNotEqual(prepared(4, 3), prepared(3, 4))


class PreparedImagePolicyTests(unittest.TestCase):
    """bugfix.md 2.20, 2.21 (L6/Q3, Decision 5): only a policy PNG is accepted."""

    def rejects(self, data: bytes, expected: str, width: int = 4, height: int = 3) -> PydanticValidationError:
        with self.assertRaises(PydanticValidationError) as ctx:
            PreparedImage(data=data, rendition=rendition(data, width, height))
        self.assertEqual(messages(ctx.exception), [expected])
        return ctx.exception

    def test_a_policy_png_is_accepted(self) -> None:
        for data in (policy_png(4, 3), policy_png(4, 3, interlace=1), policy_png(40, 30, idat_parts=3)):
            with self.subTest(length=len(data)):
                self.assertEqual(PreparedImage(data=data, rendition=rendition(data, *self.size(data))).data, data)

    @staticmethod
    def size(data: bytes) -> tuple[int, int]:
        return struct.unpack(">II", data[16:24])

    def test_pixel_format_rules(self) -> None:
        cases = {
            "bit depth 16": {"depth": 16},
            "colour type 0": {"colour": 0},
            "colour type 3": {"colour": 3},
            "colour type 4": {"colour": 4},
            "colour type 6": {"colour": 6},
            "compression 1": {"compression": 1},
            "filter 1": {"flt": 1},
        }
        for name, options in cases.items():
            with self.subTest(case=name):
                self.rejects(policy_png(4, 3, **options), MSG_PIXEL_FORMAT)

    def test_only_ihdr_idat_and_iend_are_allowed(self) -> None:
        extra = {
            "tEXt": build_chunk(b"tEXt", b"a\x00b"),
            "iCCP": build_chunk(b"iCCP", b"p\x00\x00x"),
            "eXIf": build_chunk(b"eXIf", b"MM\x00\x2a"),
            "PLTE": build_chunk(b"PLTE", b"\x00\x00\x00"),
            "zTXt": build_chunk(b"zTXt", b"k\x00\x00"),
            "IHDR": build_chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 3, 8, 2, 0, 0, 0)),
        }
        for name, chunk in extra.items():
            for where in ("before_idat", "after_idat"):
                with self.subTest(chunk=name, where=where):
                    self.rejects(policy_png(4, 3, **{where: chunk}), MSG_LAYOUT)
        no_idat = b"\x89PNG\r\n\x1a\n" + policy_png(4, 3)[8:33] + build_chunk(b"IEND")
        self.rejects(no_idat, MSG_LAYOUT)

    def test_the_end_rules(self) -> None:
        self.rejects(policy_png(4, 3, end=b""), MSG_END)  # no IEND
        self.rejects(policy_png(4, 3, end=build_chunk(b"IEND") * 2), MSG_END)
        self.rejects(policy_png(4, 3) + b"x", MSG_END)
        self.rejects(policy_png(4, 3) + build_chunk(b"IDAT", b"x"), MSG_END)
        self.rejects(policy_png(4, 3, end=build_chunk(b"IEND", b"\x00\x00\x00")), MSG_END)  # non-empty, valid CRC
        self.rejects(policy_png(4, 3, end=build_chunk(b"IEND", crc=0)), MSG_STRUCTURE)  # invalid CRC
        self.rejects(policy_png(4, 3)[:-1], MSG_STRUCTURE)  # truncated IEND

    def test_every_crc_and_length_is_checked(self) -> None:
        data = bytearray(policy_png(4, 3, idat_parts=2))
        position, crcs = 8, []
        while position < len(data):
            (length,) = struct.unpack_from(">I", data, position)
            crcs.append(position + 8 + length)
            position += 12 + length
        self.assertEqual(len(crcs), 4)
        for offset in crcs:
            with self.subTest(crc_at=offset):
                changed = bytearray(data)
                changed[offset] ^= 0x01
                self.rejects(bytes(changed), MSG_STRUCTURE)
        too_long = bytes(data[:33]) + struct.pack(">I", 10_000) + bytes(data[37:])
        self.rejects(too_long, MSG_STRUCTURE)
        huge = bytes(data[:33]) + struct.pack(">I", 2**31) + bytes(data[37:])
        self.rejects(huge, MSG_STRUCTURE)

    def test_size_and_digest_come_after_the_structure(self) -> None:
        data = policy_png(4, 3)
        self.rejects(data, MSG_SIZE, 7, 9)
        with self.assertRaises(PydanticValidationError) as ctx:
            PreparedImage(data=data, rendition=rendition(policy_png(4, 3, interlace=1), 4, 3))
        self.assertEqual(messages(ctx.exception), [MSG_DIGEST])

    def test_messages_never_contain_input_values(self) -> None:
        # bugfix.md 2.21: one case per failure category.
        data = policy_png(4, 3)
        cases = {
            "signature": (b"GIF89a" + data[6:], MSG_SIGNATURE),
            "structure": (data[:-1], MSG_STRUCTURE),
            "layout": (policy_png(4, 3, before_idat=build_chunk(b"tEXt", b"SECRET\x00x")), MSG_LAYOUT),
            "end": (data + b"SECRET-TRAILER", MSG_END),
            "pixel format": (policy_png(4, 3, colour=6), MSG_PIXEL_FORMAT),
            "size": (data, MSG_SIZE),
        }
        for name, (value, expected) in cases.items():
            with self.subTest(case=name):
                error = self.rejects(value, expected, 7, 9)
                text = error_text(error)
                for secret in ("4x3", "7x9", "SECRET", "IHDR", "IDAT", "IEND", "tEXt", hashlib.sha256(value).hexdigest()[:16]):
                    self.assertNotIn(secret, text)
                for number in ("4", "3", "7", "9"):
                    self.assertNotRegex(text, rf"\b{number}\b")
                for entry in error.errors(include_input=False):
                    self.assertNotIn("input", entry)
        digest = hashlib.sha256(data).hexdigest()
        with self.assertRaises(PydanticValidationError) as ctx:
            PreparedImage(data=data, rendition=rendition(policy_png(4, 3, interlace=1), 4, 3))
        text = error_text(ctx.exception)
        for secret in (digest, digest[:16], hashlib.sha256(policy_png(4, 3, interlace=1)).hexdigest()[:16]):
            self.assertNotIn(secret, text)

    def test_seeded_random_mutations_are_rejected_with_a_fixed_message(self) -> None:
        seed = 4242
        rng = random.Random(seed)
        base = policy_png(5, 4, idat_parts=2)
        for case in range(400):
            data = bytearray(base)
            kind = rng.randrange(7)
            if kind == 0:  # flip a CRC byte
                position, crcs = 8, []
                while position < len(data):
                    (length,) = struct.unpack_from(">I", data, position)
                    crcs.append(position + 8 + length)
                    position += 12 + length
                data[rng.choice(crcs) + rng.randrange(4)] ^= 1 << rng.randrange(8)
            elif kind == 1:  # IHDR depth or colour type
                data[24 + rng.randrange(2)] = rng.choice([value for value in (0, 1, 2, 3, 4, 6, 16) if value != data[24]])
                body = bytes(data[12:29])
                data[29:33] = struct.pack(">I", zlib.crc32(body))
            elif kind == 2:  # an ancillary chunk with a valid CRC
                name = rng.choice((b"tEXt", b"gAMA", b"pHYs", b"sRGB", b"PLTE", b"tRNS"))
                data[33:33] = build_chunk(name, rng.randbytes(rng.randrange(0, 9)))
            elif kind == 3:  # duplicate a chunk
                data[8:8] = data[8:33] if rng.random() < 0.5 else b""
                if bytes(data) == base:
                    data = bytearray(base[:-12] + base[-12:] * 2)
            elif kind == 4:  # IEND with a body and a valid CRC
                data[-12:] = build_chunk(b"IEND", rng.randbytes(rng.randrange(1, 5)))
            elif kind == 5:  # trailing bytes
                data += rng.randbytes(rng.randrange(1, 20))
            else:  # truncation
                data = data[: rng.randrange(8, len(data))]
            value = bytes(data)
            if value == base:
                continue
            with self.subTest(seed=seed, case=case, kind=kind):
                with self.assertRaises(PydanticValidationError) as ctx:
                    PreparedImage(data=value, rendition=rendition(value, 5, 4))
                self.assertTrue(set(messages(ctx.exception)) <= POLICY_MESSAGES, messages(ctx.exception))

    def test_seeded_random_policy_pngs_are_accepted(self) -> None:
        seed = 77
        rng = random.Random(seed)
        for case in range(60):
            width, height = rng.randrange(1, 65), rng.randrange(1, 65)
            data = policy_png(width, height, interlace=rng.randrange(2), idat_parts=rng.randrange(1, 4))
            with self.subTest(seed=seed, case=case, size=(width, height)):
                self.assertEqual(PreparedImage(data=data, rendition=rendition(data, width, height)).data, data)


# --- ImagePreparer ----------------------------------------------------------


class FixedPreparer:
    """An ordinary class that satisfies ImagePreparer structurally."""

    def __init__(self, result: PreparedImage) -> None:
        self.result = result
        self.calls: list[tuple[ImageInput, bytes]] = []

    def prepare(self, media: ImageInput, data: bytes, /) -> PreparedImage:
        self.calls.append((media, data))
        return self.result


class ImagePreparerTests(unittest.TestCase):
    def media(self) -> ImageInput:
        return ImageInput(kind="image", id=MEDIA_ID, source={"kind": "upload"})

    def test_it_is_a_runtime_checkable_protocol(self) -> None:
        self.assertIn(Protocol, ImagePreparer.__mro__)
        self.assertTrue(getattr(ImagePreparer, "_is_protocol", False))
        self.assertTrue(getattr(ImagePreparer, "_is_runtime_protocol", False))
        with self.assertRaises(TypeError):
            ImagePreparer()  # type: ignore[misc]

    def test_it_has_exactly_one_public_method(self) -> None:
        self.assertEqual({name for name in vars(ImagePreparer) if not name.startswith("_")}, {"prepare"})
        members = {name for name in dir(ImagePreparer) if not name.startswith("_")}
        for banned in ("start", "stop", "close", "open", "save", "load", "store", "fetch", "detect", "prepare_async"):
            self.assertNotIn(banned, members)

    def test_both_arguments_are_positional_only(self) -> None:
        parameters = inspect.signature(ImagePreparer.prepare).parameters
        self.assertEqual(list(parameters), ["self", "media", "data"])
        for name in ("media", "data"):
            self.assertIs(parameters[name].kind, inspect.Parameter.POSITIONAL_ONLY)
            self.assertIs(parameters[name].default, inspect.Parameter.empty)

    def test_the_declared_types(self) -> None:
        hints = typing.get_type_hints(ImagePreparer.prepare)
        self.assertIs(hints["media"], ImageInput)
        self.assertIs(hints["data"], bytes)
        self.assertIs(hints["return"], PreparedImage)

    def test_it_is_synchronous(self) -> None:
        for check in (inspect.iscoroutinefunction, inspect.isasyncgenfunction, inspect.isgeneratorfunction):
            self.assertFalse(check(ImagePreparer.prepare))

    def test_an_ordinary_class_satisfies_it_without_inheriting(self) -> None:
        preparer = FixedPreparer(prepared())
        self.assertIsInstance(preparer, ImagePreparer)
        self.assertTrue(issubclass(FixedPreparer, ImagePreparer))
        self.assertNotIn(ImagePreparer, FixedPreparer.__mro__)

    def test_an_application_preparer_returns_a_prepared_image(self) -> None:
        result = prepared()
        preparer = FixedPreparer(result)
        media = self.media()
        self.assertIs(preparer.prepare(media, b"raw-upload"), result)
        self.assertEqual(preparer.calls, [(media, b"raw-upload")])
        with self.assertRaises(TypeError):
            preparer.prepare(media=media, data=b"x")  # type: ignore[call-arg]

    def test_objects_without_prepare_do_not_satisfy_it(self) -> None:
        class Other:
            def run(self, media: ImageInput, data: bytes, /) -> PreparedImage:
                return prepared()

        for candidate in (Other(), object(), None, "prepare", 5):
            with self.subTest(candidate=type(candidate).__name__):
                self.assertNotIsInstance(candidate, ImagePreparer)


# --- packaging and import boundaries ---------------------------------------


class OptionalPillowTests(unittest.TestCase):
    def test_importing_the_sdk_and_the_module_does_not_import_pillow(self) -> None:
        for target in ("shapein3d", "shapein3d.intelligence", "shapein3d.intelligence.images"):
            with self.subTest(module=target):
                result = run(
                    "import sys\n"
                    f"import {target}\n"
                    "loaded = sorted(m for m in sys.modules if m == 'PIL' or m.startswith('PIL.'))\n"
                    "assert not loaded, loaded\n"
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_using_the_types_does_not_import_pillow(self) -> None:
        result = run(
            "import sys\n"
            "from shapein3d.intelligence.images import ImageLimits, PreparedImage, ImagePreparer\n"
            "ImageLimits(); ImageLimits(max_pixels=1)\n"
            "isinstance(object(), ImagePreparer)\n"
            "PreparedImage.model_json_schema()\n"
            "loaded = sorted(m for m in sys.modules if m == 'PIL' or m.startswith('PIL.'))\n"
            "assert not loaded, loaded\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_module_works_when_pillow_cannot_be_imported(self) -> None:
        result = run(
            "import sys\n"
            "sys.modules['PIL'] = None  # makes any 'import PIL' raise ImportError\n"
            "from shapein3d.intelligence.images import ImageLimits, PreparedImage, ImagePreparer\n"
            "ImageLimits()\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_module_imports_only_the_standard_library_pydantic_and_the_sdk(self) -> None:
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        inside_functions = {
            id(child)
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            for child in ast.walk(node)
            if child is not node
        }
        module_level: set[str] = set()
        in_functions: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                if isinstance(node, ast.ImportFrom):
                    self.assertEqual(node.level, 0)
                    names = [node.module or ""]
                else:
                    names = [alias.name for alias in node.names]
                target = in_functions if id(node) in inside_functions else module_level
                target.update(name.split(".")[0] for name in names)
        self.assertLessEqual(
            module_level,
            # zlib is the standard library's, for the chunk CRCs (bugfix.md 2.20, 2.29).
            {"hashlib", "io", "re", "struct", "zlib", "dataclasses", "types", "typing", "pydantic", "shapein3d"},
        )
        self.assertEqual(in_functions, {"PIL"})
        sdk = {
            node.module.split(".")[1]
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("shapein3d.")
        }
        self.assertLessEqual(sdk, {"contracts", "core", "intelligence"})

    def test_there_is_no_async_code(self) -> None:
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            self.assertNotIsInstance(node, (ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith))

    def test_pillow_is_an_optional_images_extra_only(self) -> None:
        project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
        self.assertEqual(project["dependencies"], ["pydantic>=2,<3", "idna>=3.19,<4"])
        extras = project["optional-dependencies"]
        self.assertEqual(set(extras), {"images", "geometry-mesh"})  # geometry-mesh is covered by test_geometry_adapter_dependencies
        self.assertEqual(extras["images"], ["Pillow>=13.0.0,<14.0.0"])
        for dependency in project["dependencies"]:
            self.assertNotIn("pillow", dependency.lower())

    def test_the_dependency_comment_records_the_research(self) -> None:
        text = PYPROJECT.read_text(encoding="utf-8")
        for needle in (
            "Pillow>=13.0.0,<14.0.0", "2026-11-15", "Python 3.12", "<14.0.0",
            "GHSA-5x8w-8jj5-q52h", "GHSA-78g4-xqwv-q3g8", "GHSA-wqgw-9xfh-qf2g",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_no_heavy_or_vendor_dependency_is_declared(self) -> None:
        text = PYPROJECT.read_text(encoding="utf-8").lower()
        # AI vendor names are built from parts so that the repository names no AI vendor literally.
        for banned in ("opencv", "fastapi", "imagemagick", "wand", "open" + "ai", "anth" + "ropic", "goo" + "gle-genai"):
            with self.subTest(dependency=banned):
                self.assertNotIn(banned, text)

    def test_numpy_is_declared_only_in_the_optional_geometry_extra(self) -> None:
        project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
        extras = project["optional-dependencies"]
        declared_in_base = " ".join(project["dependencies"]).lower() + " " + " ".join(extras["images"]).lower()
        self.assertNotIn("numpy", declared_in_base)
        self.assertTrue(any(d.lower().startswith("numpy") for d in extras["geometry-mesh"]))


if __name__ == "__main__":
    unittest.main()
