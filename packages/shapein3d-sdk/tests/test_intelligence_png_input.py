"""Tests for the strict input-PNG scanner, the tRNS allow-list and the PLTE rules.

These cover bugfix.md 1.24, 1.26, 2.29 and 3.9. Every PNG here is built by
hand with ``struct`` and ``zlib``, so forms that Pillow cannot write are
covered too. Tests that call the scanner directly need no Pillow; tests that
call ``prepare_image`` or decode with Pillow are skipped without it.

Two kinds of test are kept apart on purpose:

- **Valid-PNG tests** use only IHDR combinations that the PNG specification
  allows (bit depths 1, 2, 4, 8 for palette and greyscale, 8 and 16 for the
  others) and valid pixel data. They are evidence of how real images behave.
- **Scanner-logic unit tests** (names start with ``test_scanner_logic_``) feed
  the scanner synthetic, invalid IHDRs to pin one rule of the SDK's own code.
  They say nothing about how Pillow or a valid image behaves.
"""

import ast
import hashlib
import importlib.util
import inspect
import io
import random
import struct
import textwrap
import tracemalloc
import unittest
import zlib
from typing import Any
from unittest import mock

import shapein3d.intelligence.images as images_module
from shapein3d.contracts import ImageInput
from shapein3d.intelligence import (
    ImageLimits,
    IntelligenceError,
    IntelligenceErrorCode,
    PreparedImage,
    prepare_image,
)

HAVE_PILLOW = importlib.util.find_spec("PIL") is not None
requires_pillow = unittest.skipUnless(HAVE_PILLOW, "Pillow (the images extra) is not installed")

if HAVE_PILLOW:
    from PIL import Image, ImageFile, PngImagePlugin

Code = IntelligenceErrorCode
MEDIA_ID = "00000000-0000-4000-8000-000000000011"
SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
DECODE_FAILED_MESSAGE = "The image could not be decoded."


# --- PNG builders --------------------------------------------------------------


def chunk(kind: bytes, body: bytes = b"", *, crc: int | None = None, length: int | None = None) -> bytes:
    """One chunk. ``crc`` and ``length`` override the correct values."""
    if crc is None:
        crc = zlib.crc32(kind + body)
    return struct.pack(">I", len(body) if length is None else length) + kind + body + struct.pack(">I", crc)


def bad_crc(kind: bytes, body: bytes = b"") -> bytes:
    return chunk(kind, body, crc=zlib.crc32(kind + body) ^ 0xFFFFFFFF)


def ihdr(width: int, height: int, depth: int, colour: int, interlace: int = 0) -> bytes:
    return chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, colour, 0, 0, interlace))


def flatten(pixel: Any) -> list[int]:
    return [pixel] if isinstance(pixel, int) else list(pixel)


def pack_row(row: list[Any], depth: int) -> bytes:
    samples = [sample for pixel in row for sample in flatten(pixel)]
    if depth == 8:
        return bytes(samples)
    if depth == 16:
        return b"".join(struct.pack(">H", sample) for sample in samples)
    out, accumulator, bits = bytearray(), 0, 0
    for sample in samples:
        accumulator, bits = (accumulator << depth) | sample, bits + depth
        if bits == 8:
            out.append(accumulator)
            accumulator, bits = 0, 0
    if bits:
        out.append(accumulator << (8 - bits))
    return bytes(out)


def raw_image(pixels: list[list[Any]], depth: int, interlace: bool = False) -> bytes:
    """Filter-type-0 scanlines, optionally in Adam7 order."""
    if not interlace:
        return b"".join(b"\x00" + pack_row(row, depth) for row in pixels)
    height, width = len(pixels), len(pixels[0])
    out = b""
    for x0, y0, dx, dy in ADAM7:
        rows = [[pixels[y][x] for x in range(x0, width, dx)] for y in range(y0, height, dy)]
        out += b"".join(b"\x00" + pack_row(row, depth) for row in rows if row)
    return out


def plte_body(entries: int) -> bytes:
    """A palette with distinct, non-white colours."""
    return b"".join(bytes(((i * 7) % 256, (i * 13) % 256, (i * 29 + 5) % 251)) for i in range(entries))


def palette_colour(index: int) -> tuple[int, int, int]:
    return ((index * 7) % 256, (index * 13) % 256, (index * 29 + 5) % 251)


def parts(
    pixels: list[list[Any]],
    depth: int,
    colour: int,
    *,
    plte: int | bytes | None = None,
    trns: bytes | None = None,
    interlace: bool = False,
) -> dict[str, bytes]:
    """The standard chunks of a PNG, so tests can reorder or damage them."""
    height, width = len(pixels), len(pixels[0])
    found = {
        "ihdr": ihdr(width, height, depth, colour, 1 if interlace else 0),
        "plte": b"",
        "trns": b"",
        "idat": chunk(b"IDAT", zlib.compress(raw_image(pixels, depth, interlace))),
        "iend": chunk(b"IEND"),
    }
    if plte is not None:
        found["plte"] = chunk(b"PLTE", plte if isinstance(plte, bytes) else plte_body(plte))
    if trns is not None:
        found["trns"] = chunk(b"tRNS", trns)
    return found


def build(pixels: list[list[Any]], depth: int, colour: int, **options: Any) -> bytes:
    found = parts(pixels, depth, colour, **options)
    return SIGNATURE + found["ihdr"] + found["plte"] + found["trns"] + found["idat"] + found["iend"]


def assemble(*chunks: bytes) -> bytes:
    return SIGNATURE + b"".join(chunks)


def grey16(value: int) -> bytes:
    return struct.pack(">H", value)


def rgb16(red: int, green: int, blue: int) -> bytes:
    return struct.pack(">HHH", red, green, blue)


def solid(width: int, height: int, value: Any) -> list[list[Any]]:
    return [[value] * width for _ in range(height)]


def valid_pixels(depth: int, colour: int, palette_entries: int = 2) -> list[list[Any]]:
    """A 4x2 image of valid samples for any valid colour type and bit depth."""
    top = (1 << depth) - 1
    if colour == 3:
        return [[(x + y) % palette_entries for x in range(4)] for y in range(2)]
    if colour == 0:
        return [[(x * 37 + y * 11) % (top + 1) for x in range(4)] for y in range(2)]
    channels = CHANNELS[colour]
    return [[tuple((x * 53 + y * 17 + c * 91) % (top + 1) for c in range(channels)) for x in range(4)] for y in range(2)]


# Pixels used by the transparency tests. No transparent pixel is white.
GREY1 = [[0, 1, 1, 0], [1, 0, 0, 1]]
GREY2 = [[0, 1, 2, 3], [2, 2, 1, 0]]
GREY4 = [[5, 0, 15, 5], [7, 5, 1, 2]]
GREY8 = [[5, 100, 5, 200], [0, 5, 254, 77]]
GREY16 = [[1000, 5, 1280, 0], [1000, 65535, 5, 0]]
RGB8 = [[(5, 6, 7), (200, 100, 50), (5, 6, 7), (0, 0, 0)], [(1, 2, 3), (5, 6, 7), (9, 8, 7), (255, 255, 254)]]
RGB16 = [
    [(1280, 1536, 1792), (5, 6, 7), (1000, 2000, 3000), (0, 0, 0)],
    [(5, 6, 7), (1280, 1536, 1792), (1000, 2000, 3000), (9, 9, 9)],
]


def media_for(data: bytes, media_type: str = "image/png") -> ImageInput:
    return ImageInput(
        kind="image",
        id=MEDIA_ID,
        source={"kind": "upload"},
        media_type=media_type,
        byte_size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
    )


# --- scanner unit tests (no Pillow) ---------------------------------------------


def walk(data: bytes) -> tuple[Any, int, int]:
    return images_module._png_structure_walk(data)


def positions(data: bytes, count: int) -> int:
    """The offset reached after ``count`` complete headers, read independently."""
    pos = 8
    for _ in range(count):
        (length,) = struct.unpack_from(">I", data, pos)
        pos += 12 + length
    return pos


class ScanCase(unittest.TestCase):
    def assert_counts(self, data: bytes, *, terminal: bool | None = None) -> Any:
        """Check the counting convention of bugfix.md 2.29 and return the scan."""
        scan, headers, entries = walk(data)
        bound = (len(data) - 8) // 12
        self.assertLessEqual(headers, bound)
        self.assertLessEqual(entries, bound + 1)
        self.assertIn(entries - headers, (0, 1))
        is_terminal = entries == headers + 1
        if is_terminal:
            self.assertIsNone(scan)
            self.assertLess(len(data) - positions(data, headers), 12)
        else:
            self.assertGreaterEqual(headers, 1)
            self.assertGreaterEqual(len(data) - positions(data, headers - 1), 12)
        if terminal is not None:
            self.assertIs(is_terminal, terminal)
        return scan

    def accepted(self, data: bytes) -> Any:
        scan = self.assert_counts(data, terminal=False)
        self.assertIsNotNone(scan)
        return scan

    def rejected(self, data: bytes, *, terminal: bool | None = None) -> None:
        scan = self.assert_counts(data, terminal=terminal)
        self.assertIsNone(scan)
        self.assertIsNone(images_module._png_structure_scan(data))


class ScannerStructureTests(ScanCase):
    def setUp(self) -> None:
        self.grey = parts(GREY8, 8, 0)
        self.base = build(GREY8, 8, 0)

    def test_a_valid_png_is_accepted_with_its_fields(self) -> None:
        scan = self.accepted(self.base)
        self.assertEqual((scan.width, scan.height, scan.depth, scan.colour), (4, 2, 8, 0))
        self.assertIsNone(scan.plte_entries)
        self.assertIsNone(scan.trns)
        palette = build(valid_pixels(8, 3, 3), 8, 3, plte=3, trns=b"\x00\x40")
        scan = self.accepted(palette)
        self.assertEqual(scan.plte_entries, 3)
        offset, length = scan.trns
        self.assertEqual((palette[offset : offset + length], length), (b"\x00\x40", 2))

    def test_a_missing_or_truncated_end_is_rejected_by_the_terminal_check(self) -> None:
        g = self.grey
        self.rejected(assemble(g["ihdr"], g["idat"]), terminal=True)  # no bytes after the last IDAT
        for size in (1, 4, 8, 11):
            with self.subTest(partial_header=size):
                self.rejected(assemble(g["ihdr"], g["idat"]) + g["iend"][:size], terminal=True)
        self.rejected(SIGNATURE, terminal=True)

    def test_chunk_lengths_must_fit(self) -> None:
        g = self.grey
        for where in ("before", "after"):
            for length in (2**31, 2**32 - 1):
                with self.subTest(where=where, length=length):
                    huge = struct.pack(">I", length) + b"tEXt" + b"x" * 20
                    data = assemble(g["ihdr"], huge, g["idat"], g["iend"]) if where == "before" else assemble(g["ihdr"], g["idat"], huge, g["iend"])
                    self.rejected(data, terminal=False)
            with self.subTest(where=where, past_end=True):
                past = struct.pack(">I", 1000) + b"tEXt" + b"x" * 20
                data = assemble(g["ihdr"], past) + g["idat"] + g["iend"] if where == "before" else assemble(g["ihdr"], g["idat"], past)
                self.rejected(data, terminal=False)

    def test_an_iend_whose_length_runs_past_the_data_is_rejected(self) -> None:
        g = self.grey
        start = assemble(g["ihdr"], g["idat"])
        self.rejected(start + struct.pack(">I", 50) + b"IEND", terminal=True)  # 8 bytes present
        self.rejected(start + struct.pack(">I", 50) + b"IEND" + b"\x00" * 4, terminal=False)  # 12 present
        self.rejected(start + struct.pack(">I", 50) + b"IEND" + b"\x00" * 32, terminal=False)  # 40 present

    def test_a_non_empty_iend_is_rejected_whatever_its_crc(self) -> None:
        g = self.grey
        for length in (1, 3):
            body = b"\x00" * length
            for name, end in (("valid crc", chunk(b"IEND", body)), ("invalid crc", bad_crc(b"IEND", body))):
                for trailer in (b"", b"trailing!"):
                    with self.subTest(length=length, crc=name, trailer=bool(trailer)):
                        self.rejected(assemble(g["ihdr"], g["idat"], end) + trailer, terminal=False)

    def test_chunk_types_must_be_four_ascii_letters(self) -> None:
        g = self.grey
        for kind in (b"tE1t", b"tE\x00t", b"tE_t", b"t\xc3\xa9t"):
            for where in ("before", "after"):
                with self.subTest(kind=kind, where=where):
                    odd = chunk(kind, b"x")
                    order = (g["ihdr"], odd, g["idat"], g["iend"]) if where == "before" else (g["ihdr"], g["idat"], odd, g["iend"])
                    self.rejected(assemble(*order), terminal=False)

    def test_ihdr_must_come_first_once_with_length_13_and_a_valid_crc(self) -> None:
        g = self.grey
        text = chunk(b"tEXt", b"a\x00b")
        self.rejected(assemble(text, g["ihdr"], g["idat"], g["iend"]))
        self.rejected(assemble(g["ihdr"], g["ihdr"], g["idat"], g["iend"]))
        long_header = chunk(b"IHDR", struct.pack(">IIBBBBBB", 4, 2, 8, 0, 0, 0, 0, 0))
        self.rejected(assemble(long_header, g["idat"], g["iend"]))
        self.rejected(assemble(bad_crc(b"IHDR", g["ihdr"][8:21]), g["idat"], g["iend"]))
        self.rejected(assemble(g["idat"], g["iend"]))

    def test_bad_crcs_in_plte_and_trns_are_rejected(self) -> None:
        p = parts(valid_pixels(8, 3), 8, 3, plte=2, trns=b"\x00")
        self.rejected(assemble(p["ihdr"], bad_crc(b"PLTE", plte_body(2)), p["trns"], p["idat"], p["iend"]))
        self.rejected(assemble(p["ihdr"], p["plte"], bad_crc(b"tRNS", b"\x00"), p["idat"], p["iend"]))

    def test_other_crcs_and_bytes_after_an_empty_iend_are_not_checked(self) -> None:
        g = self.grey
        idat_body = g["idat"][8:-4]
        self.accepted(assemble(g["ihdr"], g["idat"], bad_crc(b"IEND")))
        self.accepted(assemble(g["ihdr"], bad_crc(b"IDAT", idat_body), g["iend"]))
        self.accepted(assemble(g["ihdr"], bad_crc(b"tEXt", b"a\x00b"), g["idat"], g["iend"]))
        self.accepted(assemble(g["ihdr"], g["idat"], bad_crc(b"tEXt", b"a\x00b"), g["iend"]))
        self.accepted(self.base + b"garbage after the end")
        self.accepted(self.base + chunk(b"tEXt", b"a\x00b"))
        self.accepted(self.base + struct.pack(">I", 2**32 - 1) + b"tE1t")  # never read

    def test_split_idat_and_ancillary_chunks_are_accepted(self) -> None:
        g = self.grey
        body = g["idat"][8:-4]
        split = chunk(b"IDAT", body[:5]) + chunk(b"IDAT", body[5:])
        self.accepted(assemble(g["ihdr"], chunk(b"tEXt", b"a\x00b"), split, chunk(b"zTXt", b"k\x00\x00"), g["iend"]))
        # IDAT continuity is left to Pillow.
        self.accepted(assemble(g["ihdr"], chunk(b"IDAT", body[:5]), chunk(b"tEXt", b"a\x00b"), chunk(b"IDAT", body[5:]), g["iend"]))

    def test_at_least_one_idat_is_required(self) -> None:
        self.rejected(assemble(self.grey["ihdr"], self.grey["iend"]))

    def test_plte_position_and_count(self) -> None:
        p = parts(valid_pixels(8, 3), 8, 3, plte=2, trns=b"\x00")
        self.rejected(assemble(p["ihdr"], p["plte"], p["plte"], p["idat"], p["iend"]))  # duplicate
        self.rejected(assemble(p["ihdr"], p["plte"], p["idat"], p["plte"], p["iend"]))  # second after IDAT
        self.rejected(assemble(p["ihdr"], p["trns"], p["plte"], p["idat"], p["iend"]))  # after tRNS
        rgb = parts(valid_pixels(8, 2), 8, 2, plte=2, trns=rgb16(1, 2, 3))
        self.rejected(assemble(rgb["ihdr"], rgb["idat"], rgb["plte"], rgb["iend"]))  # only PLTE after IDAT
        self.rejected(assemble(rgb["ihdr"], rgb["trns"], rgb["plte"], rgb["idat"], rgb["iend"]))  # after tRNS

    def test_plte_lengths(self) -> None:
        for colour, depth in ((2, 8), (3, 8), (6, 8), (2, 16), (6, 16)):
            p = parts(valid_pixels(depth, colour), depth, colour)
            for name, body in (("len0", b""), ("len7", b"\x01" * 7), ("257 entries", plte_body(257))):
                with self.subTest(colour=colour, depth=depth, plte=name):
                    self.rejected(assemble(p["ihdr"], chunk(b"PLTE", body), p["idat"], p["iend"]))
            for entries in (1, 2, 255, 256):
                with self.subTest(colour=colour, depth=depth, entries=entries):
                    if colour == 3 and entries < 2:
                        continue  # valid_pixels uses indices 0 and 1
                    scan = self.accepted(assemble(p["ihdr"], chunk(b"PLTE", plte_body(entries)), p["idat"], p["iend"]))
                    self.assertEqual(scan.plte_entries, entries)

    def test_plte_presence_by_colour_type(self) -> None:
        for colour, depth in ((0, 8), (0, 16), (2, 8), (2, 16), (3, 8), (4, 8), (4, 16), (6, 8), (6, 16)):
            p = parts(valid_pixels(depth, colour), depth, colour)
            with_plte = assemble(p["ihdr"], chunk(b"PLTE", plte_body(2)), p["idat"], p["iend"])
            without = assemble(p["ihdr"], p["idat"], p["iend"])
            with self.subTest(colour=colour, depth=depth):
                if colour in (0, 4):
                    self.rejected(with_plte)
                    self.accepted(without)
                elif colour in (2, 6):
                    self.accepted(with_plte)
                    self.accepted(without)
                else:
                    self.accepted(with_plte)
                    self.rejected(without)

    def test_palette_entries_are_limited_by_the_bit_depth(self) -> None:
        for depth in (1, 2, 4, 8):
            p = parts(valid_pixels(depth, 3), depth, 3)
            exact = assemble(p["ihdr"], chunk(b"PLTE", plte_body(2**depth)), p["idat"], p["iend"])
            over = assemble(p["ihdr"], chunk(b"PLTE", plte_body(2**depth + 1)), p["idat"], p["iend"])
            missing = assemble(p["ihdr"], p["idat"], p["iend"])
            with self.subTest(depth=depth):
                self.assertEqual(self.accepted(exact).plte_entries, 2**depth)
                self.rejected(over)
                self.rejected(missing)
        p = parts(valid_pixels(1, 3), 1, 3)
        self.rejected(assemble(p["ihdr"], chunk(b"PLTE", plte_body(4)), p["idat"], p["iend"]))

    def test_scanner_logic_plte_in_an_invalid_colour_type_is_rejected(self) -> None:
        # Scanner-logic unit test: colour type 5 is not a valid PNG. Pillow
        # rejects such an IHDR itself; this pins only the fail-closed rule.
        g = self.grey
        invalid = ihdr(4, 2, 8, 5)
        self.rejected(assemble(invalid, chunk(b"PLTE", plte_body(2)), g["idat"], g["iend"]))
        self.accepted(assemble(invalid, g["idat"], g["iend"]))  # left to Pillow

    def test_scanner_logic_the_bit_depth_rule_applies_only_to_colour_type_3(self) -> None:
        # Scanner-logic unit test with INVALID IHDRs: colour types 2 and 6 allow
        # only bit depths 8 and 16, where 2**depth >= 256, so no valid image can
        # show whether the rule is applied. Bit depth 1 makes the difference
        # visible in the SDK's own logic. This is not evidence about Pillow.
        g = self.grey
        for colour in (2, 6):
            with self.subTest(colour=colour):
                data = assemble(ihdr(4, 2, 1, colour), chunk(b"PLTE", plte_body(4)), g["idat"], g["iend"])
                self.assertEqual(self.accepted(data).plte_entries, 4)
        self.rejected(assemble(ihdr(4, 2, 1, 3), chunk(b"PLTE", plte_body(4)), g["idat"], g["iend"]))

    def test_trns_position_count_and_length(self) -> None:
        g = parts(GREY8, 8, 0, trns=grey16(5))
        self.accepted(assemble(g["ihdr"], g["trns"], g["idat"], g["iend"]))
        self.rejected(assemble(g["ihdr"], g["trns"], g["trns"], g["idat"], g["iend"]))
        self.rejected(assemble(g["ihdr"], g["idat"], g["trns"], g["iend"]))
        p = parts(valid_pixels(8, 3), 8, 3, plte=256)
        self.rejected(assemble(p["ihdr"], p["plte"], chunk(b"tRNS", b"\x80" * 257), p["idat"], p["iend"]))
        scan = self.accepted(assemble(p["ihdr"], p["plte"], chunk(b"tRNS", b"\x80" * 256), p["idat"], p["iend"]))
        self.assertEqual(scan.trns[1], 256)

    def test_a_two_frame_apng_is_structurally_valid(self) -> None:
        g = self.grey
        actl = chunk(b"acTL", struct.pack(">II", 2, 0))
        fctl = chunk(b"fcTL", struct.pack(">IIIIIHHBB", 0, 4, 2, 0, 0, 1, 1, 0, 0))
        fdat = chunk(b"fdAT", struct.pack(">I", 2) + g["idat"][8:-4])
        self.accepted(assemble(g["ihdr"], actl, fctl, g["idat"], fdat, g["iend"]))


class ScannerTruncationTests(ScanCase):
    def small_pngs(self) -> list[bytes]:
        return [
            build(GREY8, 8, 0),
            build(valid_pixels(8, 3, 3), 8, 3, plte=3, trns=b"\x00\x40")[:-12]
            + chunk(b"tEXt", b"key\x00value")
            + chunk(b"IEND"),
        ]

    def test_every_truncation_of_a_small_png_is_rejected(self) -> None:
        for data in self.small_pngs():
            self.accepted(data)
            for size in range(8, len(data)):
                with self.subTest(length=len(data), cut=size):
                    self.rejected(data[:size])

    def test_every_truncation_inside_the_last_chunk_is_a_terminal_rejection(self) -> None:
        data = build(GREY8, 8, 0)
        start = len(data) - 12
        for size in range(start, len(data)):
            with self.subTest(cut=size):
                self.rejected(data[:size], terminal=True)

    def test_seeded_random_inputs_never_raise_and_keep_the_bounds(self) -> None:
        seed = 20240601
        rng = random.Random(seed)
        kinds = (b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND", b"tEXt", b"tE1t", b"zz\x00z")
        lengths = (0, 1, 2, 3, 6, 13, 768, 769, 1000, 2**31 - 1, 2**31, 2**32 - 1)
        valid = [build(GREY8, 8, 0), build(valid_pixels(8, 3, 3), 8, 3, plte=3, trns=b"\x00\x40")]
        for case in range(3000):
            if case % 3 == 0:
                source = rng.choice(valid)
                data = source[: rng.randrange(8, len(source))]
                expect_rejected = True
            else:
                pieces = [SIGNATURE]
                if rng.random() < 0.7:
                    pieces.append(ihdr(rng.randrange(1, 9), rng.randrange(1, 9), rng.choice((1, 2, 4, 8, 16)), rng.choice((0, 2, 3, 4, 5, 6))))
                for _ in range(rng.randrange(0, 8)):
                    kind = rng.choice(kinds)
                    if rng.random() < 0.15:
                        pieces.append(struct.pack(">I", rng.choice(lengths)) + kind + bytes(rng.randrange(256) for _ in range(rng.randrange(0, 16))))
                    else:
                        body = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 20)))
                        pieces.append(chunk(kind, body) if rng.random() < 0.8 else bad_crc(kind, body))
                data = b"".join(pieces)
                if rng.random() < 0.3:
                    data = data[: rng.randrange(8, len(data) + 1)]
                expect_rejected = False
            with self.subTest(seed=seed, case=case):
                scan = self.assert_counts(data)
                if expect_rejected:
                    self.assertIsNone(scan)


class ScannerResourceTests(unittest.TestCase):
    def measure(self, data: bytes) -> tuple[Any, int]:
        images_module._png_structure_scan(data[:64])  # warm up
        tracemalloc.start()
        try:
            base = tracemalloc.get_traced_memory()[0]
            scan = images_module._png_structure_scan(data)
            peak = tracemalloc.get_traced_memory()[1] - base
        finally:
            tracemalloc.stop()
        return scan, peak

    def test_a_25_mib_single_idat_png_needs_constant_memory(self) -> None:
        g = parts(GREY8, 8, 0)
        size = 25 * 1024 * 1024
        filler = random.Random(3).randbytes(size - 8 - 25 - 12 - 12)
        data = SIGNATURE + g["ihdr"] + chunk(b"IDAT", filler) + g["iend"]
        self.assertEqual(len(data), size)
        scan, peak = self.measure(data)
        self.assertIsNotNone(scan)
        self.assertLess(peak, 64 * 1024)

    def test_a_many_chunk_png_needs_constant_memory(self) -> None:
        g = parts(GREY8, 8, 0)
        empty = chunk(b"tEXt")
        count = (4 * 1024 * 1024) // 12
        data = SIGNATURE + g["ihdr"] + empty * count + g["idat"] + g["iend"]
        scan, peak = self.measure(data)
        self.assertIsNotNone(scan)
        self.assertLess(peak, 64 * 1024)
        _, headers, entries = images_module._png_structure_walk(data)
        self.assertEqual((headers, entries), (count + 3, count + 3))


class ScannerSourceTests(unittest.TestCase):
    """Static checks that the scanner copies no chunk body."""

    def functions(self) -> dict[str, ast.FunctionDef]:
        tree = ast.parse(textwrap.dedent(inspect.getsource(images_module)))
        return {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}

    def test_the_scanner_only_slices_the_four_byte_type(self) -> None:
        found = self.functions()
        for name in ("_png_structure_walk", "_png_structure_scan", "_crc_ok", "_trns_accepted"):
            with self.subTest(function=name):
                self.assertIn(name, found)
                for node in ast.walk(found[name]):
                    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == "data":
                        self.assertIsInstance(node.slice, ast.Slice)
                        self.assertEqual(ast.unparse(node.slice), "pos + 4:pos + 8")
                    if isinstance(node, ast.Call):
                        func = node.func
                        if isinstance(func, ast.Name):
                            self.assertNotIn(func.id, {"bytes", "bytearray"})
                        if isinstance(func, ast.Attribute):
                            self.assertNotIn(func.attr, {"tobytes", "decompress", "decompressobj", "copy"})
        walker = ast.unparse(found["_png_structure_walk"])
        self.assertIn("memoryview(data)", walker)
        self.assertNotIn("zlib.decompress", ast.unparse(found["_png_structure_walk"]))

    def test_the_allow_list_constants(self) -> None:
        self.assertEqual(images_module._TRNS_ALLOWED, frozenset({(0, 1), (0, 8), (2, 8), (3, 1), (3, 2), (3, 4), (3, 8)}))
        self.assertEqual(images_module._PLTE_OPTIONAL, frozenset({2, 6}))
        self.assertEqual(images_module._PLTE_REQUIRED, frozenset({3}))


class TrnsAllowListTests(ScanCase):
    def verdict(self, data: bytes) -> bool:
        scan = images_module._png_structure_scan(data)
        self.assertIsNotNone(scan)
        return images_module._trns_accepted(data, scan)

    def test_every_row_of_the_allow_list(self) -> None:
        cases = (
            ("grey 1 key 0", build(GREY1, 1, 0, trns=grey16(0)), True),
            ("grey 1 key 1", build(GREY1, 1, 0, trns=grey16(1)), True),
            ("grey 1 key 2", build(GREY1, 1, 0, trns=grey16(2)), False),
            ("grey 2", build(GREY2, 2, 0, trns=grey16(2)), False),
            ("grey 4", build(GREY4, 4, 0, trns=grey16(5)), False),
            ("grey 8 key 255", build(GREY8, 8, 0, trns=grey16(255)), True),
            ("grey 8 key 256", build(GREY8, 8, 0, trns=grey16(256)), False),
            ("grey 8 key 261", build(GREY8, 8, 0, trns=grey16(261)), False),
            ("grey 8 length 4", build(GREY8, 8, 0, trns=grey16(5) + b"\x00\x00"), False),
            ("grey 8 length 1", build(GREY8, 8, 0, trns=b"\x05"), False),
            ("grey 16", build(GREY16, 16, 0, trns=grey16(5)), False),
            ("rgb 8 key 255", build(RGB8, 8, 2, trns=rgb16(255, 255, 255)), True),
            ("rgb 8 key (256, 0, 0)", build(RGB8, 8, 2, trns=rgb16(256, 0, 0)), False),
            ("rgb 8 key (261, 6, 7)", build(RGB8, 8, 2, trns=rgb16(261, 6, 7)), False),
            ("rgb 8 length 4", build(RGB8, 8, 2, trns=b"\x00\x05\x00\x06"), False),
            ("rgb 16", build(RGB16, 16, 2, trns=rgb16(5, 6, 7)), False),
            ("grey alpha 8", build(valid_pixels(8, 4), 8, 4, trns=grey16(5)), False),
            ("rgb alpha 8", build(valid_pixels(8, 6), 8, 6, trns=rgb16(5, 6, 7)), False),
            ("grey alpha 16", build(valid_pixels(16, 4), 16, 4, trns=grey16(5)), False),
            ("rgb alpha 16", build(valid_pixels(16, 6), 16, 6, trns=rgb16(5, 6, 7)), False),
        )
        for depth in (1, 2, 4, 8):
            entries = min(4, 2**depth)
            pixels = valid_pixels(depth, 3, entries)
            cases += (
                (f"palette {depth} one entry", build(pixels, depth, 3, plte=entries, trns=b"\x00"), True),
                (f"palette {depth} full table", build(pixels, depth, 3, plte=entries, trns=b"\x40" * entries), True),
            )
        for name, data, expected in cases:
            with self.subTest(case=name):
                self.assertIs(self.verdict(data), expected)

    def test_palette_trns_longer_than_the_palette_is_not_accepted(self) -> None:
        # Structurally valid (a tRNS of at most 256 bytes after PLTE); the
        # allow-list rejects it because it is longer than the palette.
        p = parts(valid_pixels(8, 3, 2), 8, 3, plte=2)
        data = assemble(p["ihdr"], p["plte"], chunk(b"tRNS", b"\x00\x40\x80"), p["idat"], p["iend"])
        self.assertFalse(self.verdict(data))
        exact = assemble(p["ihdr"], p["plte"], chunk(b"tRNS", b"\x00\x40"), p["idat"], p["iend"])
        self.assertTrue(self.verdict(exact))

    def test_no_trns_is_accepted(self) -> None:
        data = build(GREY8, 8, 0)
        self.assertTrue(self.verdict(data))


# --- prepare_image with hand-built PNGs -------------------------------------------


@requires_pillow
class PngPrepareCase(unittest.TestCase):
    def prepare(self, data: bytes, media_type: str = "image/png") -> PreparedImage:
        return prepare_image(media_for(data, media_type), data)

    def fails(self, code: IntelligenceErrorCode, data: bytes, media_type: str = "image/png") -> IntelligenceError:
        with self.assertRaises(IntelligenceError) as ctx:
            self.prepare(data, media_type)
        error = ctx.exception
        self.assertIs(error.code, code, f"expected {code.value}, got {error.code.value}")
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)
        return error

    def rejected_without_load(self, data: bytes) -> None:
        with (
            mock.patch.object(ImageFile.ImageFile, "load", autospec=True, side_effect=ImageFile.ImageFile.load) as load,
            mock.patch.object(PngImagePlugin.PngImageFile, "load_prepare", autospec=True, side_effect=PngImagePlugin.PngImageFile.load_prepare) as prepare,
        ):
            error = self.fails(Code.IMAGE_DECODE_FAILED, data)
        self.assertEqual(str(error), DECODE_FAILED_MESSAGE)
        load.assert_not_called()
        prepare.assert_not_called()

    def output(self, result: PreparedImage) -> list[tuple[int, int, int]]:
        image = Image.open(io.BytesIO(result.data))
        image.load()
        self.assertEqual(image.mode, "RGB")
        raw = image.tobytes()
        return [tuple(raw[i : i + 3]) for i in range(0, len(raw), 3)]  # type: ignore[misc]


def expected_alpha(pixels: list[list[Any]], colour: int, trns: bytes) -> list[int]:
    out = []
    for row in pixels:
        for pixel in row:
            if colour == 3:
                out.append(trns[pixel] if pixel < len(trns) else 255)
            elif colour == 0:
                out.append(0 if pixel == struct.unpack(">H", trns)[0] else 255)
            else:
                out.append(0 if tuple(pixel) == struct.unpack(">HHH", trns) else 255)
    return out


def opaque_rgb(pixel: Any, depth: int, colour: int) -> tuple[int, int, int]:
    if colour == 3:
        return palette_colour(pixel)
    if colour == 0:
        value = 255 if (depth == 1 and pixel) else pixel
        return (value, value, value)
    return tuple(pixel)  # type: ignore[return-value]


def over_white(rgb: tuple[int, int, int], alpha: int) -> tuple[int, ...]:
    return tuple(round(channel * alpha / 255 + 255 * (255 - alpha) / 255) for channel in rgb)


def accepted_forms() -> list[tuple[str, list[list[Any]], int, int, int | None, bytes]]:
    """(name, pixels, depth, colour, palette entries, tRNS body) for every accepted form."""
    forms: list[tuple[str, list[list[Any]], int, int, int | None, bytes]] = [
        ("grey 1 key 0", GREY1, 1, 0, None, grey16(0)),
        ("grey 1 key 1", GREY1, 1, 0, None, grey16(1)),
        ("grey 1 key 0 unmatched", solid(4, 2, 1), 1, 0, None, grey16(0)),
        ("grey 8 key 5", GREY8, 8, 0, None, grey16(5)),
        ("grey 8 key 9 unmatched", GREY8, 8, 0, None, grey16(9)),
        ("rgb 8 key (5, 6, 7)", RGB8, 8, 2, None, rgb16(5, 6, 7)),
        ("rgb 8 key (9, 9, 9) unmatched", RGB8, 8, 2, None, rgb16(9, 9, 9)),
    ]
    for depth in (1, 2, 4, 8):
        entries = min(4, 2**depth)
        used = [[(x + y) % entries for x in range(4)] for y in range(2)]
        only_zero = solid(4, 2, 0)
        no_zero = [[1 + (x + y) % (entries - 1) for x in range(4)] for y in range(2)]
        forms += [
            (f"palette {depth} int form used", used, depth, 3, entries, b"\xff\x00"),
            (f"palette {depth} int form unused", only_zero, depth, 3, entries, b"\xff\x00"),
            (f"palette {depth} bytes form used", used, depth, 3, entries, b"\x40\xff"),
            (f"palette {depth} bytes form unused", no_zero, depth, 3, entries, b"\x40\xff"),
            (f"palette {depth} short table used", used, depth, 3, entries, b"\x00\x40"),
        ]
    return forms


class AcceptedTransparencyTests(PngPrepareCase):
    def check(self, name: str, pixels: list[list[Any]], depth: int, colour: int, entries: int | None, trns: bytes, interlace: bool = False) -> None:
        data = build(pixels, depth, colour, plte=entries, trns=trns, interlace=interlace)
        alpha = expected_alpha(pixels, colour, trns)
        # Revalidation of the allow-list: Pillow applies this form pixel-correctly.
        decoded = PngImagePlugin.PngImageFile(io.BytesIO(data)).convert("RGBA")
        self.assertEqual(list(decoded.getchannel("A").tobytes()), alpha, name)
        result = self.prepare(data)
        self.assertIs(result.rendition.alpha_composited, min(alpha) < 255, name)
        flat = [pixel for row in pixels for pixel in row]
        for index, (actual, a) in enumerate(zip(self.output(result), alpha)):
            expected = over_white(opaque_rgb(flat[index], depth, colour), a)
            self.assertTrue(all(abs(p - q) <= 1 for p, q in zip(actual, expected)), (name, index, actual, expected))
            if a == 255:
                self.assertEqual(actual, opaque_rgb(flat[index], depth, colour), (name, index))

    def test_each_accepted_form_is_applied_pixel_correctly(self) -> None:
        for name, pixels, depth, colour, entries, trns in accepted_forms():
            with self.subTest(form=name):
                self.check(name, pixels, depth, colour, entries, trns)

    def test_accepted_forms_in_interlaced_images(self) -> None:
        big_grey1 = [[(x * y + x) % 2 for x in range(11)] for y in range(9)]
        big_grey8 = [[(x * 7 + y * 3) % 12 for x in range(11)] for y in range(9)]
        big_rgb = [[(5, 6, 7) if (x + y) % 3 == 0 else (x, y, 9) for x in range(11)] for y in range(9)]
        cases: list[tuple[str, list[list[Any]], int, int, int | None, bytes]] = [
            ("grey 1 key 1", big_grey1, 1, 0, None, grey16(1)),
            ("grey 8 key 5", big_grey8, 8, 0, None, grey16(5)),
            ("rgb 8 key (5, 6, 7)", big_rgb, 8, 2, None, rgb16(5, 6, 7)),
        ]
        for depth in (1, 2, 4, 8):
            entries = min(4, 2**depth)
            pixels = [[(x + 2 * y) % entries for x in range(11)] for y in range(9)]
            cases.append((f"palette {depth} short table", pixels, depth, 3, entries, b"\x00\x40"))
        for name, pixels, depth, colour, entries, trns in cases:
            with self.subTest(form=name):
                self.check(name, pixels, depth, colour, entries, trns, interlace=True)

    def test_an_all_opaque_palette_table_is_not_composited(self) -> None:
        data = build(valid_pixels(8, 3), 8, 3, plte=2, trns=b"\xff\xff")
        self.assertFalse(self.prepare(data).rendition.alpha_composited)


class RejectedTransparencyTests(PngPrepareCase):
    def test_each_rejected_form_fails_before_load(self) -> None:
        palette = parts(valid_pixels(8, 3), 8, 3, plte=2, trns=b"\x00")
        grey = parts(GREY8, 8, 0, trns=grey16(5))
        cases = {
            "grey 2 key 2": build(GREY2, 2, 0, trns=grey16(2)),
            "grey 4 key 5": build(GREY4, 4, 0, trns=grey16(5)),
            "grey 16 key 5": build(GREY16, 16, 0, trns=grey16(5)),
            "grey 16 key 1000": build(GREY16, 16, 0, trns=grey16(1000)),
            "grey 16 key 1280": build(GREY16, 16, 0, trns=grey16(1280)),
            "rgb 16 key (5, 6, 7)": build(RGB16, 16, 2, trns=rgb16(5, 6, 7)),
            "rgb 16 key (1000, 2000, 3000)": build(RGB16, 16, 2, trns=rgb16(1000, 2000, 3000)),
            "rgb 16 key (1280, 1536, 1792)": build(RGB16, 16, 2, trns=rgb16(1280, 1536, 1792)),
            "grey 1 key 2": build(GREY1, 1, 0, trns=grey16(2)),
            "grey 8 key 261": build(GREY8, 8, 0, trns=grey16(261)),
            "rgb 8 key (261, 6, 7)": build(RGB8, 8, 2, trns=rgb16(261, 6, 7)),
            "grey 8 length 4": build(GREY8, 8, 0, trns=grey16(5) + b"\x00\x00"),
            "grey 8 length 1": build(GREY8, 8, 0, trns=b"\x05"),
            "duplicate trns": assemble(grey["ihdr"], chunk(b"tRNS", grey16(5)), chunk(b"tRNS", grey16(128)), grey["idat"], grey["iend"]),
            "grey 8 trns after idat": assemble(grey["ihdr"], grey["idat"], grey["trns"], grey["iend"]),
            "palette trns after idat": assemble(palette["ihdr"], palette["plte"], palette["idat"], palette["trns"], palette["iend"]),
            "palette trns before plte": assemble(palette["ihdr"], palette["trns"], palette["plte"], palette["idat"], palette["iend"]),
            "palette trns longer than plte": assemble(palette["ihdr"], palette["plte"], chunk(b"tRNS", b"\x00\x40\x80"), palette["idat"], palette["iend"]),
            "grey alpha with trns": build(valid_pixels(8, 4), 8, 4, trns=grey16(5)),
            "rgb alpha with trns": build(valid_pixels(8, 6), 8, 6, trns=rgb16(5, 6, 7)),
        }
        for name, data in cases.items():
            with self.subTest(form=name):
                self.rejected_without_load(data)


class StructuralDefectTests(PngPrepareCase):
    """Defects the unfixed SDK prepared; each is an intended compatibility change (3.9)."""

    def test_each_structural_defect_fails_before_load(self) -> None:
        g = parts(GREY8, 8, 0)
        p = parts(valid_pixels(8, 3), 8, 3, plte=2, trns=b"\x00")
        rgb = parts(valid_pixels(8, 2), 8, 2, plte=2, trns=rgb16(1, 2, 3))
        head = assemble(g["ihdr"], g["idat"])
        cases: dict[str, bytes] = {
            "missing iend": head,
            "iend length past the data, 8 bytes present": head + struct.pack(">I", 50) + b"IEND",
            "iend length past the data, 12 bytes present": head + struct.pack(">I", 50) + b"IEND" + b"\x00" * 4,
            "iend length past the data, 40 bytes present": head + struct.pack(">I", 50) + b"IEND" + b"\x00" * 32,
            "type tE1t before idat": assemble(g["ihdr"], chunk(b"tE1t", b"x"), g["idat"], g["iend"]),
            "type tE1t after idat": assemble(g["ihdr"], g["idat"], chunk(b"tE1t", b"x"), g["iend"]),
            "type with nul after idat": assemble(g["ihdr"], g["idat"], chunk(b"tE\x00t", b"x"), g["iend"]),
            "ihdr not first": assemble(chunk(b"tEXt", b"a\x00b"), g["ihdr"], g["idat"], g["iend"]),
            "duplicate ihdr": assemble(g["ihdr"], g["ihdr"], g["idat"], g["iend"]),
            "ihdr length 14": assemble(chunk(b"IHDR", struct.pack(">IIBBBBBB", 4, 2, 8, 0, 0, 0, 0, 0)), g["idat"], g["iend"]),
            "duplicate plte": assemble(p["ihdr"], p["plte"], p["plte"], p["idat"], p["iend"]),
            "palette plte after idat": assemble(p["ihdr"], p["plte"], p["idat"], p["plte"], p["iend"]),
            "rgb plte after idat": assemble(rgb["ihdr"], rgb["idat"], rgb["plte"], rgb["iend"]),
            "palette plte after trns": assemble(p["ihdr"], p["trns"], p["plte"], p["idat"], p["iend"]),
            "rgb plte after trns": assemble(rgb["ihdr"], rgb["trns"], rgb["plte"], rgb["idat"], rgb["iend"]),
            "palette plte length 7": assemble(p["ihdr"], chunk(b"PLTE", b"\x01" * 7), p["idat"], p["iend"]),
            "palette plte length 0": assemble(p["ihdr"], chunk(b"PLTE"), p["idat"], p["iend"]),
            "1-bit palette with 4 entries": build(valid_pixels(1, 3), 1, 3, plte=4),
            "palette trns longer than plte": assemble(p["ihdr"], p["plte"], chunk(b"tRNS", b"\x00\x40\x80"), p["idat"], p["iend"]),
            "duplicate trns": assemble(p["ihdr"], p["plte"], p["trns"], p["trns"], p["idat"], p["iend"]),
            "trns after idat": assemble(p["ihdr"], p["plte"], p["idat"], p["trns"], p["iend"]),
        }
        for size in (1, 4, 8, 11):
            cases[f"iend replaced by a {size}-byte partial header"] = head + g["iend"][:size]
        for length in (1, 3):
            body = b"\x00" * length
            cases[f"iend length {length}, valid crc"] = head + chunk(b"IEND", body)
            cases[f"iend length {length}, invalid crc"] = head + bad_crc(b"IEND", body)
            cases[f"iend length {length}, then bytes"] = head + chunk(b"IEND", body) + b"trailer"
        for depth in (1, 2, 4):
            cases[f"palette {depth} with {2**depth + 1} entries"] = build(valid_pixels(depth, 3), depth, 3, plte=2**depth + 1)
        for colour in (0, 4):
            for depth in (8, 16):
                cases[f"plte in colour type {colour} depth {depth}"] = build(valid_pixels(depth, colour), depth, colour, plte=2)
        for colour in (2, 6):
            for depth in (8, 16):
                q = parts(valid_pixels(depth, colour), depth, colour)
                for name, body in (("length 0", b""), ("length 7", b"\x01" * 7), ("257 entries", plte_body(257))):
                    cases[f"colour type {colour} depth {depth} plte {name}"] = assemble(q["ihdr"], chunk(b"PLTE", body), q["idat"], q["iend"])
        for name, data in cases.items():
            with self.subTest(defect=name):
                self.rejected_without_load(data)

    def test_palette_images_with_exactly_two_to_the_depth_entries_are_prepared(self) -> None:
        for depth in (1, 2, 4, 8):
            with self.subTest(depth=depth):
                pixels = valid_pixels(depth, 3, min(4, 2**depth))
                result = self.prepare(build(pixels, depth, 3, plte=2**depth))
                self.assertEqual(self.output(result)[:2], [palette_colour(pixels[0][0]), palette_colour(pixels[0][1])])

    def test_palette_images_without_plte_still_fail(self) -> None:
        for depth in (1, 2, 4, 8):
            with self.subTest(depth=depth):
                self.rejected_without_load(build(valid_pixels(depth, 3), depth, 3))

    def test_plte_presence_by_colour_type_with_valid_ihdrs(self) -> None:
        for colour, depth in ((0, 8), (0, 16), (2, 8), (2, 16), (3, 8), (4, 8), (4, 16), (6, 8), (6, 16)):
            pixels = valid_pixels(depth, colour)
            with_plte = build(pixels, depth, colour, plte=2)
            without = build(pixels, depth, colour)
            with self.subTest(colour=colour, depth=depth):
                if colour in (0, 4):
                    self.rejected_without_load(with_plte)
                    self.assertIsInstance(self.prepare(without), PreparedImage)
                elif colour in (2, 6):
                    self.assertEqual(self.prepare(with_plte).data, self.prepare(without).data)
                else:
                    self.assertIsInstance(self.prepare(with_plte), PreparedImage)
                    self.rejected_without_load(without)

    def test_truecolour_suggested_palettes_are_prepared(self) -> None:
        for colour in (2, 6):
            for depth in (8, 16):
                pixels = valid_pixels(depth, colour)
                reference = self.prepare(build(pixels, depth, colour)).data
                for entries in (1, 2, 255, 256):
                    with self.subTest(colour=colour, depth=depth, entries=entries):
                        self.assertEqual(self.prepare(build(pixels, depth, colour, plte=entries)).data, reference)

    def test_tolerated_structure_is_still_prepared_unchanged(self) -> None:
        g = parts(GREY8, 8, 0)
        body = g["idat"][8:-4]
        reference = self.prepare(build(GREY8, 8, 0)).data
        cases = {
            "garbage after iend": build(GREY8, 8, 0) + b"garbage",
            "valid-looking chunk after iend": build(GREY8, 8, 0) + chunk(b"tEXt", b"a\x00b"),
            "empty iend with a bad crc": assemble(g["ihdr"], g["idat"], bad_crc(b"IEND")),
            "bad crc in idat": assemble(g["ihdr"], bad_crc(b"IDAT", body), g["iend"]),
            "bad crc in an ancillary chunk after idat": assemble(g["ihdr"], g["idat"], bad_crc(b"tEXt", b"a\x00b"), g["iend"]),
            "split consecutive idat": assemble(g["ihdr"], chunk(b"IDAT", body[:4]), chunk(b"IDAT", body[4:]), g["iend"]),
        }
        for name, data in cases.items():
            with self.subTest(case=name):
                self.assertEqual(self.prepare(data).data, reference)

    def test_defects_pillow_already_rejects_still_fail(self) -> None:
        g = parts(GREY8, 8, 0)
        body = g["idat"][8:-4]
        p = parts(valid_pixels(8, 3), 8, 3)
        cases = {
            "bad crc in an ancillary chunk before idat": assemble(g["ihdr"], bad_crc(b"tEXt", b"a\x00b"), g["idat"], g["iend"]),
            "idat chunks that are not consecutive": assemble(g["ihdr"], chunk(b"IDAT", body[:4]), chunk(b"tEXt", b"a\x00b"), chunk(b"IDAT", body[4:]), g["iend"]),
            "palette with 257 entries": assemble(p["ihdr"], chunk(b"PLTE", plte_body(257)), p["idat"], p["iend"]),
            "no idat": assemble(g["ihdr"], g["iend"]),
            "length above 2**31 - 1": assemble(g["ihdr"], struct.pack(">I", 2**31) + b"tEXt" + b"x" * 8, g["idat"], g["iend"]),
            "invalid colour type 5": assemble(ihdr(4, 2, 8, 5), g["idat"], g["iend"]),
            "invalid colour type 5 with plte": assemble(ihdr(4, 2, 8, 5), chunk(b"PLTE", plte_body(2)), g["idat"], g["iend"]),
        }
        for name, data in cases.items():
            with self.subTest(case=name):
                self.fails(Code.IMAGE_DECODE_FAILED, data)

    def test_an_apng_is_multi_frame_even_with_a_defect_or_an_unaccepted_trns(self) -> None:
        frames = [Image.new("L", (4, 2), value) for value in (10, 200)]
        buffer = io.BytesIO()
        frames[0].save(buffer, "PNG", save_all=True, append_images=frames[1:])
        apng = buffer.getvalue()
        self.fails(Code.IMAGE_MULTI_FRAME, apng)
        without_end = apng[:-12]
        self.fails(Code.IMAGE_MULTI_FRAME, without_end)
        header_end = 8 + 25
        with_trns = apng[:header_end] + chunk(b"tRNS", grey16(261)) + apng[header_end:]
        self.fails(Code.IMAGE_MULTI_FRAME, with_trns)


class CrossCheckTests(PngPrepareCase):
    def test_a_scanner_and_pillow_disagreement_fails(self) -> None:
        data = build(GREY8, 8, 0, trns=grey16(5))
        real = images_module._png_structure_scan

        def hide_trns(value: bytes) -> Any:
            scan = real(value)
            return None if scan is None else scan._replace(trns=None)

        with mock.patch.object(images_module, "_png_structure_scan", side_effect=hide_trns):
            self.fails(Code.IMAGE_DECODE_FAILED, data)
        plain = build(GREY8, 8, 0)

        def invent_trns(value: bytes) -> Any:
            scan = real(value)
            return None if scan is None else scan._replace(trns=(8, 2))

        with mock.patch.object(images_module, "_trns_accepted", return_value=True):
            with mock.patch.object(images_module, "_png_structure_scan", side_effect=invent_trns):
                self.fails(Code.IMAGE_DECODE_FAILED, plain)

    def test_transparency_info_on_a_jpeg_or_webp_fails(self) -> None:
        from PIL import JpegImagePlugin, WebPImagePlugin

        buffer = io.BytesIO()
        Image.new("RGB", (8, 8), (10, 20, 30)).save(buffer, "JPEG")
        jpeg = buffer.getvalue()
        buffer = io.BytesIO()
        Image.new("RGB", (8, 8), (10, 20, 30)).save(buffer, "WEBP", lossless=True)
        webp = buffer.getvalue()
        for plugin, data, media_type in (
            (JpegImagePlugin.JpegImageFile, jpeg, "image/jpeg"),
            (WebPImagePlugin.WebPImageFile, webp, "image/webp"),
        ):
            original = plugin._open

            def tagged_open(self: Any, original: Any = original) -> None:
                original(self)
                self.info["transparency"] = 0

            with self.subTest(plugin=plugin.__name__):
                with mock.patch.object(plugin, "_open", tagged_open):
                    self.fails(Code.IMAGE_DECODE_FAILED, data, media_type)
                self.assertIsInstance(self.prepare(data, media_type), PreparedImage)


if __name__ == "__main__":
    unittest.main()
