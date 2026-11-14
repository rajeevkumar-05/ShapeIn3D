import unittest

from shapein3d.contracts import DocumentInput, ImageInput, VideoInput
from shapein3d.ingestion.sniff import SNIFF_BYTES, SUPPORTED_MEDIA_TYPES, detect_media_type

# Each supported type with the shortest head that identifies it.
MINIMAL_HEADS: dict[str, bytes] = {
    "image/jpeg": b"\xff\xd8\xff",
    "image/png": b"\x89PNG\r\n\x1a\n",
    "application/pdf": b"%PDF-",
    "image/webp": b"RIFF\x24\x00\x00\x00WEBP",
    "video/mp4": b"\x00\x00\x00\x18ftypisom",
    "video/quicktime": b"\x00\x00\x00\x14ftypqt  ",
}
MINIMUM_LENGTHS = {
    "image/jpeg": 3,
    "image/png": 8,
    "application/pdf": 5,
    "image/webp": 12,
    "video/mp4": 12,
    "video/quicktime": 12,
}
CONTRACTS = {"image": ImageInput, "video": VideoInput, "application": DocumentInput}


def ftyp(brand: bytes) -> bytes:
    return b"\x00\x00\x00\x18ftyp" + brand


class SignatureTests(unittest.TestCase):
    def test_every_signature_at_its_minimum_length(self) -> None:
        self.assertEqual(set(MINIMAL_HEADS), SUPPORTED_MEDIA_TYPES)
        for media_type, head in MINIMAL_HEADS.items():
            with self.subTest(media_type=media_type):
                self.assertEqual(len(head), MINIMUM_LENGTHS[media_type])
                self.assertEqual(detect_media_type(head), media_type)

    def test_signatures_with_trailing_data(self) -> None:
        for media_type, head in MINIMAL_HEADS.items():
            for trailing in (b"\x00", b"\xff" * 4, bytes(range(256)) * 40):
                with self.subTest(media_type=media_type, trailing=len(trailing)):
                    self.assertEqual(detect_media_type(head + trailing), media_type)

    def test_signatures_one_byte_short_are_not_detected(self) -> None:
        for media_type, head in MINIMAL_HEADS.items():
            with self.subTest(media_type=media_type):
                self.assertIsNone(detect_media_type(head[:-1]))

    def test_every_prefix_shorter_than_the_signature_is_not_detected(self) -> None:
        for media_type, head in MINIMAL_HEADS.items():
            for length in range(len(head)):
                with self.subTest(media_type=media_type, length=length):
                    self.assertIsNone(detect_media_type(head[:length]))

    def test_short_signatures_do_not_wait_for_twelve_bytes(self) -> None:
        self.assertEqual(SNIFF_BYTES, max(MINIMUM_LENGTHS.values()))
        self.assertEqual(detect_media_type(b"\xff\xd8\xff"), "image/jpeg")
        self.assertEqual(detect_media_type(b"%PDF-"), "application/pdf")
        self.assertIsNone(detect_media_type(b"\x89PNG\r\n\x1a"))
        self.assertIsNone(detect_media_type(MINIMAL_HEADS["image/webp"][:11]))
        self.assertIsNone(detect_media_type(MINIMAL_HEADS["video/mp4"][:11]))

    def test_every_mp4_brand(self) -> None:
        for brand in (b"isom", b"iso2", b"mp41", b"mp42", b"avc1"):
            with self.subTest(brand=brand):
                self.assertEqual(detect_media_type(ftyp(brand)), "video/mp4")

    def test_only_the_leading_bytes_are_examined(self) -> None:
        # A signature later in the content is not a match.
        for head in MINIMAL_HEADS.values():
            with self.subTest(head=head):
                self.assertIsNone(detect_media_type(b"\x00" + head))


class UnsupportedContentTests(unittest.TestCase):
    def test_empty_input(self) -> None:
        self.assertIsNone(detect_media_type(b""))

    def test_near_miss_signatures(self) -> None:
        for head in (
            b"\xff\xd8\xfe",  # JPEG with the wrong third byte
            b"\xff\xd9\xff",
            b"\x89PNG\r\n\x1a\x0b",  # PNG with the wrong last byte
            b"\x89png\r\n\x1a\n",
            b"%PDF",
            b"%pdf-1.7",
            b" %PDF-1.7",
            b"RIFF\x24\x00\x00\x00WAVE",  # RIFF audio, not WebP
            b"RIFF\x24\x00\x00\x00AVI ",
            b"RIFX\x24\x00\x00\x00WEBP",
            b"\x00\x00\x00\x18FTYPisom",
            b"\x00\x00\x00\x18ftyiisom",
            ftyp(b"ISOM"),
            ftyp(b"qt\x00\x00"),
            ftyp(b"qt "),  # 11 bytes
            ftyp(b"mp43"),
            b"\x00" * 12,
            b"\xff" * 12,
        ):
            with self.subTest(head=head):
                self.assertIsNone(detect_media_type(head))

    def test_unsupported_iso_bmff_brands(self) -> None:
        for brand, name in (
            (b"heic", "HEIC"),
            (b"heix", "HEIC"),
            (b"mif1", "HEIF"),
            (b"avif", "AVIF"),
            (b"avis", "AVIF sequence"),
            (b"M4A ", "M4A"),
            (b"M4V ", "M4V"),
            (b"3gp4", "3GP"),
            (b"3gp5", "3GP"),
            (b"3g2a", "3G2"),
            (b"crx ", "Canon raw"),
        ):
            with self.subTest(format=name):
                self.assertIsNone(detect_media_type(ftyp(brand) + b"\x00" * 16))

    def test_svg_html_and_text_are_rejected(self) -> None:
        for head in (
            b"<svg xmlns='http://www.w3.org/2000/svg'>",
            b"<?xml version='1.0'?><svg>",
            b"<!DOCTYPE html><html>",
            b"<html><body>",
            b"\xef\xbb\xbf<svg>",  # UTF-8 byte order mark
            b"Hello, world. Plain text.",
            b"GIF89a\x01\x00\x01\x00",
            b"\x1aE\xdf\xa3\x01\x00\x00\x00\x00\x00\x00\x1f",  # WebM / Matroska
            b"PK\x03\x04\x14\x00\x00\x00",  # ZIP, including office documents
        ):
            with self.subTest(head=head[:12]):
                self.assertIsNone(detect_media_type(head))

    def test_non_bytes_are_rejected(self) -> None:
        class Head(bytes):
            pass

        for value in (
            bytearray(b"\xff\xd8\xff"),
            Head(b"\xff\xd8\xff"),
            memoryview(b"\xff\xd8\xff"),
            "\xff\xd8\xff",
            None,
            [255, 216, 255],
        ):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(TypeError):
                    detect_media_type(value)  # type: ignore[arg-type]


class ContractCompatibilityTests(unittest.TestCase):
    def test_every_supported_type_is_accepted_by_its_contract(self) -> None:
        for media_type in sorted(SUPPORTED_MEDIA_TYPES):
            family = media_type.split("/", 1)[0]
            contract = CONTRACTS[family]
            kind = {"image": "image", "video": "video", "application": "document"}[family]
            with self.subTest(media_type=media_type):
                media = contract(kind=kind, source={"kind": "upload"}, media_type=media_type)
                self.assertEqual(media.media_type, media_type)

    def test_supported_types_belong_to_one_kind_only(self) -> None:
        for media_type in SUPPORTED_MEDIA_TYPES:
            accepting = []
            for contract, kind in ((ImageInput, "image"), (VideoInput, "video"), (DocumentInput, "document")):
                try:
                    contract(kind=kind, source={"kind": "upload"}, media_type=media_type)
                except ValueError:
                    continue
                accepting.append(kind)
            with self.subTest(media_type=media_type):
                self.assertEqual(len(accepting), 1, accepting)

    def test_supported_types_are_an_immutable_set_of_strings(self) -> None:
        self.assertIsInstance(SUPPORTED_MEDIA_TYPES, frozenset)
        self.assertTrue(all(type(media_type) is str for media_type in SUPPORTED_MEDIA_TYPES))


if __name__ == "__main__":
    unittest.main()
