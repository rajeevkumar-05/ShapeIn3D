import hashlib
import json
import socket
import subprocess
import sys
import typing
import unittest
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any
from unittest import mock
from uuid import UUID

from pydantic import AnyHttpUrl, TypeAdapter
from pydantic import ValidationError as PydanticValidationError

import shapein3d.contracts as contracts
import shapein3d.contracts.media as media
from shapein3d.contracts import ImageSize
from shapein3d.contracts.media import (
    DocumentInput,
    ImageInput,
    MediaInput,
    MediaSource,
    UploadSource,
    UrlSource,
    VideoInput,
    _MediaInputBase,
)
from shapein3d.contracts.units import MediaKind, MediaSourceKind

INPUT_ID = UUID("7d2c4e6a-8b1f-4c3d-9e5a-6f7b8c9d0e1f")
DIGEST = hashlib.sha256(b"shapein3d media input").hexdigest()
RETRIEVED_AT = datetime(2024, 5, 1, 12, 0, tzinfo=UTC)

UPLOAD: dict[str, Any] = {"kind": "upload", "original_filename": "bracket.jpg"}
URL: dict[str, Any] = {"kind": "url", "url": "https://example.com/products/bracket"}
SOURCES: dict[str, dict[str, Any]] = {"upload": UPLOAD, "url": URL}
SOURCE_CLASSES: dict[str, type] = {"upload": UploadSource, "url": UrlSource}

INPUT_CLASSES: dict[MediaKind, type[_MediaInputBase]] = {
    MediaKind.IMAGE: ImageInput,
    MediaKind.VIDEO: VideoInput,
    MediaKind.DOCUMENT: DocumentInput,
}
MEDIA_TYPES: dict[MediaKind, str] = {
    MediaKind.IMAGE: "image/jpeg",
    MediaKind.VIDEO: "video/mp4",
    MediaKind.DOCUMENT: "application/pdf",
}
SHARED_FIELDS = {"id", "kind", "source", "media_type", "byte_size", "sha256"}
VIDEO_FIELDS = {"frame_size", "frame_count", "duration_seconds", "frame_rate"}
EXPECTED_FIELDS: dict[type, set[str]] = {
    UploadSource: {"kind", "original_filename"},
    UrlSource: {"kind", "url", "retrieved_at"},
    ImageInput: SHARED_FIELDS | {"image_size"},
    VideoInput: SHARED_FIELDS | VIDEO_FIELDS,
    DocumentInput: SHARED_FIELDS,
}

MEDIA_ADAPTER: TypeAdapter[Any] = TypeAdapter(MediaInput)
SOURCE_ADAPTER: TypeAdapter[Any] = TypeAdapter(MediaSource)


def error_types(error: PydanticValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


def media_input(kind: MediaKind, **overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {"kind": kind.value, "source": UPLOAD}
    data.update(overrides)
    return data


def full_input(kind: MediaKind, source: dict[str, Any]) -> dict[str, Any]:
    data = media_input(
        kind,
        id=str(INPUT_ID),
        source=source,
        media_type=MEDIA_TYPES[kind],
        byte_size=482_133,
        sha256=DIGEST,
    )
    if kind is MediaKind.IMAGE:
        data["image_size"] = {"width_px": 4032, "height_px": 3024}
    if kind is MediaKind.VIDEO:
        data.update(
            frame_size={"width_px": 1920, "height_px": 1080},
            frame_count=900,
            duration_seconds=30.03,
            frame_rate=29.97,
        )
    return data


def url_source(url: str, **overrides: Any) -> UrlSource:
    return UrlSource(kind="url", url=url, **overrides)


class UploadSourceTests(unittest.TestCase):
    def test_minimal_upload(self) -> None:
        source = UploadSource(kind="upload")
        self.assertIs(source.kind, MediaSourceKind.UPLOAD)
        self.assertIsNone(source.original_filename)

    def assert_filename_rejected(self, name: str, expected_type: str = "value_error") -> str:
        with self.assertRaises(PydanticValidationError) as ctx:
            UploadSource(kind="upload", original_filename=name)
        self.assertEqual(error_types(ctx.exception), {expected_type})
        self.assertEqual(ctx.exception.errors()[0]["loc"], ("original_filename",))
        return ctx.exception.errors()[0]["msg"]

    def test_unicode_filenames_are_accepted(self) -> None:
        for name in (
            "bracket.jpg",
            "Fotografía del soporte.JPG",
            "部品の写真.png",
            "схема крепления.pdf",
            "صورة الحامل.png",
            "תמונה של המתלה.png",
            "photo-صورة-2024.jpg",
            "\u0646\u0627\u0645\u0647\u200c\u0627\u06cc.pdf",  # Persian, needs ZWNJ
            "📷 shelf bracket (2).heic",
            "👨\u200d👩\u200d👧 family.jpg",
            "🏳️\u200d🌈 flag.png",
            "archive.v2.final.tar.gz",
            ".hidden",
        ):
            with self.subTest(name=name):
                self.assertEqual(UploadSource(kind="upload", original_filename=name).original_filename, name)

    def test_filename_is_stored_exactly_as_reported(self) -> None:
        for name in (
            " bracket.jpg",
            "bracket.jpg ",
            "  two  spaces  .jpg  ",
            "\u00a0bracket.jpg\u3000",
            "Fotografi\u0301a.jpg",  # decomposed, not NFC
            "\ufb01le.pdf",  # ligature, not NFKC
            "BRACKET.JPG",
        ):
            with self.subTest(name=name):
                source = UploadSource(kind="upload", original_filename=name)
                self.assertEqual(source.original_filename, name)
                restored = UploadSource.model_validate_json(source.model_dump_json())
                self.assertEqual(restored.original_filename, name)

    def test_path_separators_are_rejected(self) -> None:
        for name in (
            "photos/bracket.jpg",
            "../bracket.jpg",
            "/etc/passwd",
            "/",
            "C:\\Users\\me\\bracket.jpg",
            "..\\bracket.jpg",
            "\\",
        ):
            with self.subTest(name=name):
                self.assert_filename_rejected(name)

    def test_control_characters_are_rejected(self) -> None:
        for name, code_point in (
            ("bracket\n.jpg", "U+000A"),
            ("bracket.jpg\n", "U+000A"),
            ("bracket\r.jpg", "U+000D"),
            ("bracket.jpg\r\n", "U+000D"),
            ("\tbracket.jpg", "U+0009"),
            ("bracket\t.jpg", "U+0009"),
            ("bracket.jpg\x00.png", "U+0000"),
            ("\x00", "U+0000"),
            ("bracket\x01.jpg", "U+0001"),
            ("\x1b[31mred.jpg", "U+001B"),
            ("bracket\x1f.jpg", "U+001F"),
            ("bracket\x7f.jpg", "U+007F"),
            ("bracket\x80.jpg", "U+0080"),
            ("bracket\x85.jpg", "U+0085"),
            ("bracket\x9f.jpg", "U+009F"),
        ):
            with self.subTest(name=name):
                self.assertIn(code_point, self.assert_filename_rejected(name))

    def test_bidirectional_formatting_characters_are_rejected(self) -> None:
        # The twelve characters with the Unicode Bidi_Control property.
        bidi_controls = {
            "\u061c": "ARABIC LETTER MARK",
            "\u200e": "LEFT-TO-RIGHT MARK",
            "\u200f": "RIGHT-TO-LEFT MARK",
            "\u202a": "LEFT-TO-RIGHT EMBEDDING",
            "\u202b": "RIGHT-TO-LEFT EMBEDDING",
            "\u202c": "POP DIRECTIONAL FORMATTING",
            "\u202d": "LEFT-TO-RIGHT OVERRIDE",
            "\u202e": "RIGHT-TO-LEFT OVERRIDE",
            "\u2066": "LEFT-TO-RIGHT ISOLATE",
            "\u2067": "RIGHT-TO-LEFT ISOLATE",
            "\u2068": "FIRST STRONG ISOLATE",
            "\u2069": "POP DIRECTIONAL ISOLATE",
        }
        for character, name in bidi_controls.items():
            with self.subTest(character=f"U+{ord(character):04X}"):
                message = self.assert_filename_rejected(f"photo{character}.jpg")
                self.assertIn(f"U+{ord(character):04X} {name}", message)

    def test_right_to_left_override_spoof_is_rejected(self) -> None:
        # Displays as "invoiceexe.jpg" although the name ends in ".exe".
        message = self.assert_filename_rejected("invoice\u202egpj.exe")
        self.assertIn("U+202E RIGHT-TO-LEFT OVERRIDE", message)

    def test_line_and_paragraph_separators_are_rejected(self) -> None:
        for name, expected in (
            ("bracket\u2028.jpg", "U+2028 LINE SEPARATOR"),
            ("bracket.jpg\u2028", "U+2028 LINE SEPARATOR"),
            ("bracket\u2029.jpg", "U+2029 PARAGRAPH SEPARATOR"),
        ):
            with self.subTest(name=ascii(name)):
                self.assertIn(expected, self.assert_filename_rejected(name))

    def test_other_invisible_characters_are_kept(self) -> None:
        # Joiners, variation selectors and spaces are not bidi controls or
        # line separators, and emoji and several scripts need them.
        for name in (
            "a\u200db.jpg",
            "a\u200cb.jpg",
            "\u2764\ufe0f.png",
            "\u00a0nbsp\u2003em space.jpg",
        ):
            with self.subTest(name=ascii(name)):
                self.assertEqual(UploadSource(kind="upload", original_filename=name).original_filename, name)

    def test_blank_filenames_are_rejected(self) -> None:
        self.assert_filename_rejected("", "string_too_short")
        for name in (" ", "   ", "\u00a0", "\u3000", " \u2003 "):
            with self.subTest(name=name):
                self.assertIn("blank", self.assert_filename_rejected(name))

    def test_non_string_filenames_are_rejected(self) -> None:
        for name in (b"bracket.jpg", 42):
            with self.subTest(name=name):
                with self.assertRaises(PydanticValidationError) as ctx:
                    UploadSource(kind="upload", original_filename=name)
                self.assertEqual(error_types(ctx.exception), {"string_type"})

    def test_kind_must_be_upload(self) -> None:
        for kind in ("url", "UPLOAD", "file", ""):
            with self.subTest(kind=kind):
                with self.assertRaises(PydanticValidationError) as ctx:
                    UploadSource(kind=kind)
                self.assertEqual(error_types(ctx.exception), {"literal_error"})
        with self.assertRaises(PydanticValidationError) as ctx:
            UploadSource()  # type: ignore[call-arg]
        self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_storage_and_content_fields_are_rejected(self) -> None:
        for field, value in (
            ("url", "https://example.com/a.jpg"),
            ("path", "/tmp/a.jpg"),
            ("storage_key", "uploads/a.jpg"),
            ("bucket", "shapein3d-uploads"),
            ("content", "AAAA"),
            ("media_type", "image/jpeg"),
        ):
            with self.subTest(field=field):
                with self.assertRaises(PydanticValidationError) as ctx:
                    UploadSource(kind="upload", **{field: value})
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})


class UrlAcceptanceTests(unittest.TestCase):
    def test_http_and_https_urls_are_accepted(self) -> None:
        for url in (
            "http://example.com/bracket.jpg",
            "https://example.com/bracket.jpg",
            "https://cdn.example.com:8443/images/bracket.jpg?size=large&v=2",
            "https://example.com/datasheet.pdf#page=3",
            "https://[2001:db8::1]/bracket.jpg",
        ):
            with self.subTest(url=url):
                source = url_source(url)
                self.assertIs(source.kind, MediaSourceKind.URL)
                self.assertEqual(source.url, url)
                self.assertIsNone(source.retrieved_at)

    def test_url_is_stored_exactly_as_supplied(self) -> None:
        for url in (
            "https://Example.COM/Path/",
            "https://example.com",
            "HTTPS://EXAMPLE.COM/A",
            "https://example.com:443/x",
            "http://example.com:80",
            "https://example.com/a/../b/./c",
            "https://example.com/a%7eb?q=%41&empty=#Frag",
            "https://例え.jp/パス?名前=値",
        ):
            with self.subTest(url=url):
                source = url_source(url)
                self.assertIs(type(source.url), str)
                self.assertEqual(source.url, url)
                self.assertEqual(json.loads(source.model_dump_json())["url"], url)
                self.assertEqual(UrlSource.model_validate_json(source.model_dump_json()).url, url)

    def test_host_casing_and_missing_trailing_slash_are_preserved(self) -> None:
        source = url_source("https://Example.COM")
        self.assertEqual(source.url, "https://Example.COM")
        self.assertNotEqual(source, url_source("https://example.com/"))
        # Pydantic's parser would normalize the same text.
        self.assertEqual(str(TypeAdapter(AnyHttpUrl).validate_python(source.url)), "https://example.com/")

    def test_private_loopback_and_link_local_addresses_are_accepted(self) -> None:
        for url in (
            "http://127.0.0.1:8080/camera.jpg",
            "http://localhost/camera.jpg",
            "https://10.0.0.1/a.jpg",
            "http://172.16.0.5/a.jpg",
            "http://192.168.1.20/snapshot",
            "http://169.254.169.254/latest/meta-data/",
            "http://0.0.0.0/",
            "http://[::1]/a.jpg",
            "http://[fd00::1]/a.jpg",
            "http://[FD00::1]/a.jpg",
            "http://[fe80::1]/a.jpg",
            "http://[0:0:0:0:0:0:0:1]/a.jpg",
            "http://[::ffff:127.0.0.1]/a.jpg",
        ):
            with self.subTest(url=url):
                self.assertEqual(url_source(url).url, url)

    def test_internationalized_domain_names_are_accepted(self) -> None:
        for url in (
            "https://münchen.de/",
            "https://München.DE/",  # only ASCII letters differ in case
            "https://éxample.com/",  # precomposed (NFC)
            "https://例え.jp/パス",
            "https://пример.рф/",
            "https://straße.de/",
            "https://ς.gr/",
            "https://العربية.com/",
            "https://\u0646\u0627\u0645\u0647\u200c\u0627\u06cc.com/",  # Persian, needs ZWNJ
            "https://\u0915\u094d\u200d\u0937.com/",  # Devanagari, needs ZWJ
        ):
            with self.subTest(url=url):
                source = url_source(url)
                self.assertEqual(source.url, url)
                self.assertEqual(UrlSource.model_validate_json(source.model_dump_json()).url, url)

    def test_upper_and_mixed_case_internationalized_names_are_accepted(self) -> None:
        # Each group names one host in different letter cases. Every form is
        # accepted and stored exactly as written.
        groups = (
            ("münchen.de", "MÜNCHEN.de", "MÜNCHEN.DE", "München.de", "mÜnchen.de", "XN--MNCHEN-3YA.de"),
            ("пример.рф", "ПРИМЕР.РФ", "Пример.Рф", "xn--e1afmkfd.xn--p1ai"),
            ("σασ.gr", "ΣΑΣ.gr", "Σασ.gr"),  # each capital sigma lowercases to σ
            # At the end of the host, str.lower() would turn the last Σ into
            # final ς, a different host; IDNA maps every Σ to σ.
            ("example.σασ", "example.ΣΑΣ"),
            ("straße.de", "STRAẞE.de"),  # U+1E9E LATIN CAPITAL LETTER SHARP S
            ("éxample.com", "ÉXAMPLE.COM", "Éxample.com"),
            ("i\u0307stanbul.tr", "\u0130STANBUL.tr"),  # U+0130 lowercases to i + U+0307
        )
        for forms in groups:
            used = {TypeAdapter(AnyHttpUrl).validate_python(f"https://{form}/").host for form in forms}
            self.assertEqual(len(used), 1, (forms, used))
            for form in forms:
                url = f"https://{form}/a?b=1"
                with self.subTest(url=url):
                    source = url_source(url)
                    self.assertEqual(source.url, url)
                    self.assertEqual(UrlSource.model_validate_json(source.model_dump_json()).url, url)

    def test_cherokee_case_forms_are_accepted(self) -> None:
        # IDNA maps lowercase Cherokee letters to uppercase, the reverse of
        # other scripts, so every form below names the host xn--58dcd.com.
        forms = (
            "\u13a0\u13a1\u13a2.com",  # uppercase, the IDNA2008 form
            "\uab70\uab71\uab72.com",  # lowercase
            "\u13a0\uab71\u13a2.com",  # mixed
            "xn--58dcd.com",
        )
        used = {TypeAdapter(AnyHttpUrl).validate_python(f"https://{form}/").host for form in forms}
        self.assertEqual(used, {"xn--58dcd.com"})
        for form in forms:
            url = f"https://{form}/"
            with self.subTest(url=ascii(url)):
                self.assertEqual(url_source(url).url, url)
        # U+13F8 CHEROKEE SMALL LETTER YE and its capital U+13F0.
        for url in ("https://\u13f0.com/", "https://\u13f8.com/"):
            with self.subTest(url=ascii(url)):
                self.assertEqual(url_source(url).url, url)

    def test_context_dependent_characters_in_valid_contexts_are_accepted(self) -> None:
        for host in (
            "l\u00b7l.cat",  # MIDDLE DOT between two l (Catalan)
            "\u0375\u03b1.gr",  # GREEK LOWER NUMERAL SIGN before a Greek letter
            "\u05d0\u05f3.com",  # HEBREW PUNCTUATION GERESH after a Hebrew letter
            "\u30a2\u30fb\u30a4.jp",  # KATAKANA MIDDLE DOT among Katakana
            "\u0639\u0631\u0628\u064a\u0661\u0662.com",  # Arabic-Indic digits only
            "\u0646\u0627\u0645\u0647\u200c\u0627\u06cc.com",  # ZWNJ in Persian
            "\u0915\u094d\u200d\u0937.com",  # ZWJ after a Devanagari virama
        ):
            url = f"https://{host}/"
            with self.subTest(url=ascii(url)):
                self.assertEqual(url_source(url).url, url)

    def test_punycode_domain_names_are_accepted(self) -> None:
        for url in (
            "https://xn--mnchen-3ya.de/",
            "https://XN--MNCHEN-3YA.DE/",
            "https://xn--r8jz45g.jp/",
            "https://xn--e1afmkfd.xn--p1ai/",
            "https://xn--strae-oqa.de/",
            "https://xn--mgba3gch31f060k.com/",  # the Persian name above
        ):
            with self.subTest(url=url):
                self.assertEqual(url_source(url).url, url)

    def test_valid_host_forms_are_accepted(self) -> None:
        for url in (
            "https://example.com./a.jpg",
            "https://a-b.example.com/",
            "https://a--b.example.com/",  # hyphens in positions 2 and 3
            "https://a-b-c.com/",
            "https://1password.com/",
            "https://123.example/",
            "http://intranet:8080/",
            "https://" + "a" * 63 + ".com/",
            "https://" + ".".join(["a" * 63] * 3) + "." + "a" * 61 + "/",
        ):
            with self.subTest(url=url):
                self.assertEqual(url_source(url).url, url)

    def test_valid_percent_escapes_are_accepted(self) -> None:
        for url in (
            "https://example.com/a%20b",
            "https://example.com/%E3%83%91%E3%82%B9",
            "https://example.com/a%7eb%7Ec",
            "https://example.com/?q=%41%42&r=%2F",
            "https://example.com/#%20frag",
            "https://example.com/100%25",
        ):
            with self.subTest(url=url):
                self.assertEqual(url_source(url).url, url)

    def test_percent_encoded_forms_of_disallowed_characters_are_accepted(self) -> None:
        for url in (
            "https://example.com/a%22b%3Cc%3Ed",
            "https://example.com/%5B1%5D%5E%60",
            "https://example.com/%7Ba%7Cb%7D",
            "https://example.com/?q=%22quoted%22&ids%5B%5D=1&filter=a%7Cb",
            "https://example.com/?q=%3cscript%3e",
            "https://example.com/#a%23b",
        ):
            with self.subTest(url=url):
                self.assertEqual(url_source(url).url, url)

    def test_characters_rfc_3986_allows_are_accepted(self) -> None:
        for url in (
            "https://example.com/a-b_c.d~e",
            "https://example.com/it's/(draft)/*/!/$/&/+/,/;/=/:/@",
            "https://example.com/path;v=1/file.jpg?a=1&b=2;c=3",
            "https://example.com/?redirect=/a/b?c=d&e=f:g@h",
            "https://example.com/#section/2?x=y:z@w",
            "https://example.com/?",
            "https://example.com/#",
            "https://example.com/パス?名前=値#節",
        ):
            with self.subTest(url=url):
                self.assertEqual(url_source(url).url, url)

    def test_at_sign_after_the_host_is_allowed(self) -> None:
        for url in (
            "https://medium.com/@maker/shelf-bracket",
            "https://example.com/?contact=a@example.com",
            "https://example.com?next=@home",
            "https://example.com/#@top",
        ):
            with self.subTest(url=url):
                self.assertEqual(url_source(url).url, url)

    def test_validation_does_not_use_the_network(self) -> None:
        urls = (
            "https://example.com/bracket.jpg",
            "https://münchen.de/",
            "http://127.0.0.1/",
            "http://[::1]/",
            "https://unresolvable.invalid/",
        )
        with (
            mock.patch.object(socket, "getaddrinfo", side_effect=AssertionError("DNS lookup")),
            mock.patch.object(socket, "gethostbyname", side_effect=AssertionError("DNS lookup")),
            mock.patch.object(socket.socket, "connect", side_effect=AssertionError("connect")),
        ):
            sources = [url_source(url) for url in urls]
            with self.assertRaises(PydanticValidationError):
                url_source("https://example..com/")
        self.assertEqual([source.url for source in sources], list(urls))


class UrlRejectionTests(unittest.TestCase):
    def assert_url_rejected(self, url: Any, expected_type: str = "value_error") -> str:
        with self.assertRaises(PydanticValidationError) as ctx:
            url_source(url)
        self.assertEqual(error_types(ctx.exception), {expected_type})
        self.assertEqual(ctx.exception.errors()[0]["loc"], ("url",))
        return ctx.exception.errors()[0]["msg"]

    def test_other_schemes_are_rejected(self) -> None:
        for url in (
            "ftp://example.com/a.jpg",
            "file:///C:/photos/a.jpg",
            "data:image/png;base64,AAAA",
            "javascript:alert(1)",
            "ws://example.com/socket",
            "httpx://example.com/",
            "mailto:maker@example.com",
            "s3://bucket/key.jpg",
        ):
            with self.subTest(url=url):
                self.assert_url_rejected(url)

    def test_relative_urls_are_rejected(self) -> None:
        for url in (
            "/images/a.jpg",
            "images/a.jpg",
            "./a.jpg",
            "example.com/a.jpg",
            "www.example.com",
            "//example.com/a.jpg",
            "?q=1",
            "#fragment",
        ):
            with self.subTest(url=url):
                self.assert_url_rejected(url)

    def test_blank_urls_are_rejected(self) -> None:
        for url in ("", " ", "\t", "\n"):
            with self.subTest(url=url):
                self.assert_url_rejected(url)

    def test_malformed_urls_are_rejected(self) -> None:
        for url in (
            "http://",
            "https://",
            "https://?q=1",
            "https://#fragment",
            "http:///example.com",
            "http:example.com",
            "http:/example.com",
            "http://:80/",
            "https://example.com:99999/",
            "https://example.com:port/",
            "https://exam<ple.com/",
            "https://[::1/",
        ):
            with self.subTest(url=url):
                self.assert_url_rejected(url)

    def test_whitespace_and_control_characters_are_rejected(self) -> None:
        # Pydantic's parser silently strips or encodes these.
        for url in (
            " https://example.com/",
            "https://example.com/ ",
            "https://example.com/a b",
            "https://exa\nmple.com/",
            "https://example.com\t/",
            "https://example.com/\x00",
            "https://example.com/\x7f",
            "https://example.com/\x85",
            "https://example.com/\u3000",
        ):
            with self.subTest(url=url):
                self.assert_url_rejected(url)

    def test_backslashes_are_rejected(self) -> None:
        for url in (
            "http:\\\\example.com\\a.jpg",
            "https://example.com\\a.jpg",
            "https:/\\example.com/",
            "https://example.com/a?b=\\",
        ):
            with self.subTest(url=url):
                self.assert_url_rejected(url)

    def test_malformed_percent_escapes_are_rejected(self) -> None:
        # Pydantic's parser accepts all of these except the last.
        for url in (
            "https://example.com/%zz",
            "https://example.com/a%zzb",
            "https://example.com/%",
            "https://example.com/a%",
            "https://example.com/%4",
            "https://example.com/%4g",
            "https://example.com/%g4",
            "https://example.com/%%41",
            "https://example.com/%%",
            "https://example.com/100%",
            "https://example.com/?discount=50%off",
            "https://example.com/?q=%zz",
            "https://example.com/#%zz",
            "https://ex%zzample.com/",
        ):
            with self.subTest(url=url):
                self.assert_url_rejected(url)

    def test_raw_characters_rfc_3986_disallows_are_rejected(self) -> None:
        # Pydantic's parser accepts all of these, percent-encoding some.
        for character in '"<>[]^`{|}':
            for url in (
                f"https://example.com/a{character}b",
                f"https://example.com/?q={character}",
                f"https://example.com/#{character}",
            ):
                with self.subTest(url=url):
                    message = self.assert_url_rejected(url)
                    self.assertIn(f"%{ord(character):02X}", message)

    def test_html_injection_characters_are_rejected(self) -> None:
        for url in (
            'https://example.com/"><script>alert(1)</script>',
            "https://example.com/?q=<img src=x>",
            'https://example.com/a.jpg"onerror="alert(1)',
        ):
            with self.subTest(url=url):
                self.assert_url_rejected(url)

    def test_second_number_sign_is_rejected(self) -> None:
        for url in ("https://example.com/#a#b", "https://example.com/##", "https://example.com/?q=1#a#"):
            with self.subTest(url=url):
                self.assertIn("%23", self.assert_url_rejected(url))

    def test_invalid_domain_names_are_rejected(self) -> None:
        for host in (
            "example..com",
            ".example.com",
            "example.com..",
            ".",
            "..",
            "-example.com",
            "example-.com",
            "a.-b.com",
            "exa!mple.com",
            "a$b.com",
            "a&b.com",
            "a(b).com",
            "a~b.com",
            "a*b.com",
            "a+b.com",
            "a,b.com",
            "a;b.com",
            "a=b.com",
            "a'b.com",
            'a"b.com',
            "a`b.com",
            "a{b}.com",
            "a|b.com",
            "a^b.com",
            "a" * 64 + ".com",
            ".".join(["a" * 63] * 3) + "." + "a" * 62,
            "xn--zz.com",
            "xn--.com",
        ):
            with self.subTest(host=host):
                self.assert_url_rejected(f"https://{host}/")

    def test_underscores_in_host_labels_are_rejected(self) -> None:
        # Pydantic's parser accepts all of these.
        for host in ("exa_mple.com", "_dmarc.example.com", "a_b.example.com", "example_.com", "_"):
            with self.subTest(host=host):
                message = self.assert_url_rejected(f"https://{host}/")
                self.assertIn("not a valid domain name (uts46_std3)", message)

    def test_hosts_changed_by_idna_processing_are_rejected(self) -> None:
        # Pydantic's parser accepts each of these and silently uses a
        # different host name, shown on the right.
        for host, used in (
            ("mu\u0308nchen.de", "münchen.de"),  # decomposed accent
            ("MU\u0308NCHEN.de", "münchen.de"),  # decomposed accent, capitals
            ("例え。jp", "例え.jp"),  # U+3002 IDEOGRAPHIC FULL STOP
            ("例え．jp", "例え.jp"),  # U+FF0E FULLWIDTH FULL STOP
            ("ｅｘａｍｐｌｅ.com", "example.com"),  # full-width letters
            ("ＭＵＮＣＨＥＮ.de", "munchen.de"),  # full-width capitals
            ("\u212a.com", "k.com"),  # KELVIN SIGN, lowercases to k
            ("\u212b.se", "\u00e5.se"),  # ANGSTROM SIGN, lowercases to å
            ("\u2126.gr", "\u03c9.gr"),  # OHM SIGN, lowercases to ω
            ("\u01c5.com", "d\u017e.com"),  # titlecase digraph Dž
            ("\u2460.com", "1.com"),  # CIRCLED DIGIT ONE
            ("\u00bd.com", "1\u20442.com"),  # VULGAR FRACTION ONE HALF
            ("\ufb01le.com", "file.com"),  # LATIN SMALL LIGATURE FI
            ("exa\u034fmple.com", "example.com"),  # COMBINING GRAPHEME JOINER
            ("\u2603\ufe0f.net", "\u2603.net"),  # VARIATION SELECTOR-16
        ):
            with self.subTest(host=ascii(host)):
                message = self.assert_url_rejected(f"https://{host}/")
                self.assertIn("other than letter case", message)
                self.assertIn(repr(used), message)

    def test_reserved_hyphen_positions_are_rejected(self) -> None:
        # Hyphens in both the third and fourth positions (RFC 5891 section
        # 4.2.3.1). Pydantic's parser accepts all of these.
        for host in (
            "ab--cd.com",
            "ex--ample.com",
            "ab--.com",
            "mü--x.de",
            "xn--m--x-0ra.de",  # Punycode form of mü--x
            "日本--語.jp",
        ):
            with self.subTest(host=host):
                message = self.assert_url_rejected(f"https://{host}/")
                self.assertIn("(hyphen_3_4)", message)

    def test_leading_and_trailing_hyphens_are_rejected(self) -> None:
        for host in (
            "-example.com",
            "example-.com",
            "a.-b.com",
            "-münchen.de",
            "münchen-.de",
            "xn---mnchen-o2a.de",  # Punycode form of -münchen
            "xn--mnchen--n2a.de",  # Punycode form of münchen-
        ):
            with self.subTest(host=host):
                message = self.assert_url_rejected(f"https://{host}/")
                self.assertIn("(hyphen_start_end)", message)

    def test_context_dependent_characters_out_of_context_are_rejected(self) -> None:
        # IDNA2008 CONTEXTO rules (RFC 5892 appendix A). Pydantic's parser
        # accepts these six, so the idna check is what rejects them.
        for host in (
            "a\u00b7b.com",  # MIDDLE DOT not between two l
            "\u00b7a.com",
            "l\u00b7.cat",
            "\u03b1\u0375.gr",  # GREEK LOWER NUMERAL SIGN not before Greek
            "a\u30fb.com",  # KATAKANA MIDDLE DOT without Japanese script
            "\u30fb.jp",
        ):
            with self.subTest(host=ascii(host)):
                self.assertIn("(contexto)", self.assert_url_rejected(f"https://{host}/"))
        # Pydantic's parser already rejects these two.
        for host in (
            "a\u05f3.com",  # HEBREW PUNCTUATION GERESH not after Hebrew
            "\u0639\u0631\u0628\u064a\u0661\u06f2.com",  # two kinds of Arabic-Indic digits
        ):
            with self.subTest(host=ascii(host)):
                self.assert_url_rejected(f"https://{host}/")

    def test_symbols_and_emoji_are_rejected(self) -> None:
        # Pydantic's parser accepts all of these; IDNA2008 disallows them.
        for host in (
            "\u2603.net",
            "\u2665.com",
            "i\u2764.ws",
            "\U0001f4a9.la",
            "\u2605.com",
            "a\u2211b.com",
            "\u00a9.com",
            "xn--ls8h.la",  # Punycode form of 💩.la
            "xn--n3h.net",  # Punycode form of ☃.net
        ):
            with self.subTest(host=ascii(host)):
                message = self.assert_url_rejected(f"https://{host}/")
                self.assertIn("not a valid domain name under IDNA2008 (disallowed_codepoint)", message)

    def test_hosts_only_one_parser_accepts_are_rejected(self) -> None:
        for host in (
            "\u05d0\u05d1.1a.com",  # IDNA2008 accepts; WHATWG domain-wide bidi rule rejects
            "\u10a0\u10a1.ge",  # Georgian Asomtavruli capitals: idna maps them, WHATWG rejects
        ):
            with self.subTest(host=ascii(host)):
                self.assert_url_rejected(f"https://{host}/")

    def test_parser_disagreement_is_rejected(self) -> None:
        with mock.patch.object(media.idna, "encode", return_value=b"other.example"):
            message = self.assert_url_rejected("https://example.com/")
        self.assertIn("interpreted differently", message)

    def test_percent_encoded_hosts_are_rejected(self) -> None:
        # Pydantic's parser decodes these to example.com.
        for url in ("https://ex%61mple.com/", "https://%65xample.com/", "https://example%2Ecom/"):
            with self.subTest(url=url):
                self.assert_url_rejected(url)

    def test_invisible_characters_in_hosts_are_rejected(self) -> None:
        # Pydantic's parser silently deletes the first four and rejects the
        # rest, including joiners outside the contexts IDNA allows.
        for host in (
            "exa\u00admple.com",
            "a\u200bb.com",
            "\ufeffexample.com",
            "exa\u2060mple.com",
            "exa\u202emple.com",
            "a\u200cb.com",
            "a\u200db.com",
        ):
            with self.subTest(host=ascii(host)):
                self.assert_url_rejected(f"https://{host}/")

    def test_non_canonical_ipv4_hosts_are_rejected(self) -> None:
        # Pydantic's parser converts the shorthand, hexadecimal, octal,
        # single-number, trailing-dot and full-width forms to dotted decimal.
        for host in (
            "0x7f.1",
            "0x7f.0.0.1",
            "0x7F000001",
            "127.1",
            "2130706433",
            "010.0.0.1",
            "0177.0.0.1",
            "127.0.0.1.",
            "\uff11\uff12\uff17.0.0.1",
            "256.0.0.1",
            "1.2.3.4.5",
            "example.123",
        ):
            with self.subTest(host=host):
                self.assert_url_rejected(f"http://{host}/")

    def test_invalid_ipv6_hosts_are_rejected(self) -> None:
        for host in ("[::1%25eth0]", "[v1.x]", "[1:2:3:4:5:6:7:8:9]", "[::g]", "[]", "[::1]x"):
            with self.subTest(host=host):
                self.assert_url_rejected(f"http://{host}/")

    def test_embedded_credentials_are_rejected(self) -> None:
        for url in (
            "https://user:pass@example.com/a.jpg",
            "https://user@example.com/a.jpg",
            "https://:pass@example.com/a.jpg",
            "https://@example.com/a.jpg",
            "https://:@example.com/a.jpg",
            "https://user%40corp:pass@example.com/",
            "https://example.com@evil.example/",
            "http://admin:admin@127.0.0.1/",
        ):
            with self.subTest(url=url):
                self.assert_url_rejected(url)

    def test_url_must_be_a_string(self) -> None:
        parsed = TypeAdapter(AnyHttpUrl).validate_python("https://example.com/")
        for value in (b"https://example.com/", parsed, 42):
            with self.subTest(value=value):
                self.assert_url_rejected(value, "string_type")

    def test_url_is_required(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            UrlSource(kind="url")  # type: ignore[call-arg]
        self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_kind_must_be_url(self) -> None:
        for kind in ("upload", "URL", "uri", ""):
            with self.subTest(kind=kind):
                with self.assertRaises(PydanticValidationError) as ctx:
                    UrlSource(kind=kind, url="https://example.com/")
                self.assertEqual(error_types(ctx.exception), {"literal_error"})


class RetrievedAtTests(unittest.TestCase):
    def assert_retrieved_at_rejected(self, value: Any, expected_type: str = "value_error") -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            url_source("https://example.com/", retrieved_at=value)
        self.assertEqual(error_types(ctx.exception), {expected_type})
        self.assertEqual(ctx.exception.errors()[0]["loc"], ("retrieved_at",))

    def assert_json_retrieved_at_rejected(self, literal: str, expected_type: str = "value_error") -> None:
        text = '{"kind": "url", "url": "https://example.com/", "retrieved_at": ' + literal + "}"
        with self.assertRaises(PydanticValidationError) as ctx:
            UrlSource.model_validate_json(text)
        self.assertEqual(error_types(ctx.exception), {expected_type})

    def test_aware_datetime_objects_are_accepted_unchanged(self) -> None:
        for tzinfo in (UTC, timezone(timedelta(hours=5, minutes=30)), timezone(timedelta(hours=-3), "BRT")):
            value = datetime(2024, 5, 1, 9, 15, tzinfo=tzinfo)
            with self.subTest(tzinfo=str(tzinfo)):
                retrieved_at = url_source("https://example.com/", retrieved_at=value).retrieved_at
                self.assertEqual(retrieved_at, value)
                self.assertIs(retrieved_at.tzinfo, tzinfo)
                self.assertEqual(retrieved_at.hour, 9)

    def test_iso_8601_strings_are_accepted(self) -> None:
        for value, offset in (
            ("2024-05-01T12:00:00Z", timedelta(0)),
            ("2024-05-01T12:00Z", timedelta(0)),
            ("2024-05-01T12:00:00+00:00", timedelta(0)),
            ("2024-05-01T12:00:00-00:00", timedelta(0)),
            ("2024-05-01T17:30:00+05:30", timedelta(hours=5, minutes=30)),
            ("2024-05-01T09:00:00.250-03:00", timedelta(hours=-3)),
        ):
            with self.subTest(value=value):
                retrieved_at = url_source("https://example.com/", retrieved_at=value).retrieved_at
                self.assertEqual(retrieved_at.replace(microsecond=0), RETRIEVED_AT)
                self.assertEqual(retrieved_at.utcoffset(), offset)

    def test_iso_8601_strings_are_accepted_from_json(self) -> None:
        text = '{"kind": "url", "url": "https://example.com/", "retrieved_at": "2024-05-01T17:30:00+05:30"}'
        retrieved_at = UrlSource.model_validate_json(text).retrieved_at
        self.assertEqual(retrieved_at, RETRIEVED_AT)
        self.assertEqual(retrieved_at.utcoffset(), timedelta(hours=5, minutes=30))

    def test_offset_survives_json_round_trip(self) -> None:
        source = url_source("https://example.com/", retrieved_at="2024-05-01T17:30:00+05:30")
        self.assertEqual(json.loads(source.model_dump_json())["retrieved_at"], "2024-05-01T17:30:00+05:30")
        restored = UrlSource.model_validate_json(source.model_dump_json())
        self.assertEqual(restored.retrieved_at, source.retrieved_at)
        self.assertEqual(restored.retrieved_at.utcoffset(), timedelta(hours=5, minutes=30))

    def test_naive_datetimes_are_rejected(self) -> None:
        for value in (datetime(2024, 5, 1, 12, 0), "2024-05-01T12:00:00", "2024-05-01"):
            with self.subTest(value=value):
                self.assert_retrieved_at_rejected(value, "timezone_aware")
        self.assert_json_retrieved_at_rejected('"2024-05-01T12:00:00"', "timezone_aware")

    def test_unix_timestamps_are_rejected(self) -> None:
        # Pydantic's datetime parsing would read all of these as Unix timestamps.
        for value in (
            1714564800,
            1714564800.5,
            0,
            -1,
            Decimal("1714564800"),
            "1714564800",
            "1714564800.5",
            "0",
            "-1",
        ):
            with self.subTest(value=value):
                self.assert_retrieved_at_rejected(value)
        for literal in ("1714564800", "1714564800.5", '"1714564800"'):
            with self.subTest(json=literal):
                self.assert_json_retrieved_at_rejected(literal)

    def test_booleans_are_rejected(self) -> None:
        for value in (True, False):
            with self.subTest(value=value):
                self.assert_retrieved_at_rejected(value)
        for literal in ("true", "false"):
            with self.subTest(json=literal):
                self.assert_json_retrieved_at_rejected(literal)

    def test_other_types_and_strings_are_rejected(self) -> None:
        for value in (
            date(2024, 5, 1),
            time(12, 0, tzinfo=UTC),
            b"2024-05-01T12:00:00Z",
            "",
            "yesterday",
            "2024",
            " 2024-05-01T12:00:00Z",
            "May 1, 2024 12:00 UTC",
            ["2024-05-01T12:00:00Z"],
        ):
            with self.subTest(value=value):
                self.assert_retrieved_at_rejected(value)

    def test_fractions_finer_than_microseconds_are_truncated(self) -> None:
        retrieved_at = url_source("https://example.com/", retrieved_at="2024-05-01T12:00:00.1234567Z").retrieved_at
        self.assertEqual(retrieved_at.microsecond, 123456)

    def test_basic_week_and_ordinal_formats_are_rejected(self) -> None:
        for value in (
            "20240501T120000Z",
            "20240501T120000+0530",
            "2024-W18-3T12:00:00Z",
            "2024W183T120000Z",
            "2024-122T12:00:00Z",
            "2024122T120000Z",
        ):
            with self.subTest(value=value):
                self.assert_retrieved_at_rejected(value)

    def test_invalid_iso_8601_values_are_rejected(self) -> None:
        for value in (
            "2024-13-01T12:00:00Z",
            "2024-05-01T25:00:00Z",
            "2024-02-30T12:00:00Z",
            "2024-05-01T12Z",
            "2024-05-01T12:00:00+05",
            "2024-05-01T12:00:00 Z",
            "2024-05-01T12:00:00UTC",
        ):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    url_source("https://example.com/", retrieved_at=value)
                self.assertEqual(ctx.exception.errors()[0]["loc"], ("retrieved_at",))


class MediaSourceUnionTests(unittest.TestCase):
    def test_each_kind_selects_its_class(self) -> None:
        for kind, data in SOURCES.items():
            with self.subTest(kind=kind):
                parsed = SOURCE_ADAPTER.validate_python(data)
                self.assertIs(type(parsed), SOURCE_CLASSES[kind])
                self.assertIs(type(SOURCE_ADAPTER.validate_json(json.dumps(data))), SOURCE_CLASSES[kind])

    def test_every_source_kind_has_exactly_one_class(self) -> None:
        union, _discriminator = typing.get_args(MediaSource)
        handled = [
            kind
            for source_class in typing.get_args(union)
            for kind in typing.get_args(source_class.model_fields["kind"].annotation)
        ]
        self.assertEqual(sorted(handled), sorted(MediaSourceKind))

    def test_unknown_kind_is_rejected(self) -> None:
        for kind in ("file", "UPLOAD", "Url", ""):
            with self.subTest(kind=kind):
                with self.assertRaises(PydanticValidationError) as ctx:
                    SOURCE_ADAPTER.validate_python({"kind": kind, "url": "https://example.com/"})
                self.assertEqual(error_types(ctx.exception), {"union_tag_invalid"})

    def test_missing_kind_is_rejected(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            SOURCE_ADAPTER.validate_python({"url": "https://example.com/"})
        self.assertEqual(error_types(ctx.exception), {"union_tag_not_found"})

    def test_fields_of_the_other_source_are_rejected(self) -> None:
        for data in (
            {"kind": "upload", "url": "https://example.com/"},
            {"kind": "upload", "retrieved_at": "2024-05-01T12:00:00Z"},
            {"kind": "url", "url": "https://example.com/", "original_filename": "a.jpg"},
        ):
            with self.subTest(data=data):
                with self.assertRaises(PydanticValidationError) as ctx:
                    SOURCE_ADAPTER.validate_python(data)
                self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})


class MediaInputTests(unittest.TestCase):
    def test_minimal_inputs(self) -> None:
        for kind, input_class in INPUT_CLASSES.items():
            with self.subTest(kind=kind.value):
                media = input_class(**media_input(kind))
                self.assertIs(media.kind, kind)
                self.assertIsInstance(media.id, UUID)
                self.assertIsInstance(media.source, UploadSource)
                for field in set(input_class.model_fields) - {"id", "kind", "source"}:
                    self.assertIsNone(getattr(media, field), field)

    def test_every_kind_accepts_both_sources(self) -> None:
        for kind, input_class in INPUT_CLASSES.items():
            for source_kind, source in SOURCES.items():
                with self.subTest(kind=kind.value, source=source_kind):
                    media = input_class(**full_input(kind, source))
                    self.assertIs(type(media.source), SOURCE_CLASSES[source_kind])
                    self.assertIs(type(MEDIA_ADAPTER.validate_python(full_input(kind, source))), input_class)

    def test_full_image_input(self) -> None:
        image = ImageInput(**full_input(MediaKind.IMAGE, URL))
        self.assertEqual(image.id, INPUT_ID)
        self.assertEqual(image.source, UrlSource(**URL))
        self.assertEqual(image.media_type, "image/jpeg")
        self.assertEqual(image.byte_size, 482_133)
        self.assertEqual(image.sha256, DIGEST)
        self.assertEqual(image.image_size, ImageSize(width_px=4032, height_px=3024))

    def test_full_video_input(self) -> None:
        video = VideoInput(**full_input(MediaKind.VIDEO, UPLOAD))
        self.assertEqual(video.frame_size, ImageSize(width_px=1920, height_px=1080))
        self.assertEqual(video.frame_count, 900)
        self.assertEqual(video.duration_seconds, 30.03)
        self.assertEqual(video.frame_rate, 29.97)

    def test_document_from_a_web_page(self) -> None:
        document = DocumentInput(
            kind="document",
            source={"kind": "url", "url": "https://example.com/products/608-2rs"},
            media_type="text/html",
        )
        self.assertEqual(document.media_type, "text/html")

    def test_source_is_required(self) -> None:
        for kind, input_class in INPUT_CLASSES.items():
            with self.subTest(kind=kind.value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    input_class(kind=kind.value)
                self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_invalid_source_is_rejected(self) -> None:
        for source, expected in (
            ({"kind": "file", "path": "a.jpg"}, "union_tag_invalid"),
            ({"original_filename": "a.jpg"}, "union_tag_not_found"),
            ("https://example.com/a.jpg", "model_attributes_type"),
        ):
            with self.subTest(source=source):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ImageInput(**media_input(MediaKind.IMAGE, source=source))
                self.assertEqual(error_types(ctx.exception), {expected})

    def test_ids_are_generated_and_distinct(self) -> None:
        first = ImageInput(**media_input(MediaKind.IMAGE))
        second = ImageInput(**media_input(MediaKind.IMAGE))
        self.assertNotEqual(first.id, second.id)

    def test_filename_does_not_establish_the_media_type(self) -> None:
        image = ImageInput(
            **media_input(
                MediaKind.IMAGE,
                source={"kind": "upload", "original_filename": "datasheet.pdf"},
                media_type="image/png",
            )
        )
        self.assertEqual(image.media_type, "image/png")
        self.assertIsNone(ImageInput(**media_input(MediaKind.IMAGE)).media_type)

    def test_base_class_cannot_be_constructed(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            _MediaInputBase(source=UPLOAD)
        self.assertEqual(error_types(ctx.exception), {"value_error"})


class DiscriminatorTests(unittest.TestCase):
    def test_each_kind_selects_its_class(self) -> None:
        for kind, input_class in INPUT_CLASSES.items():
            with self.subTest(kind=kind.value):
                parsed = MEDIA_ADAPTER.validate_python(media_input(kind))
                self.assertIs(type(parsed), input_class)
                self.assertIs(parsed.kind, kind)
                from_json = MEDIA_ADAPTER.validate_json(json.dumps(media_input(kind)))
                self.assertIs(type(from_json), input_class)

    def test_every_media_kind_has_exactly_one_class(self) -> None:
        union, _discriminator = typing.get_args(MediaInput)
        handled = [
            kind
            for input_class in typing.get_args(union)
            for kind in typing.get_args(input_class.model_fields["kind"].annotation)
        ]
        self.assertEqual(sorted(handled), sorted(MediaKind))
        self.assertEqual(len(handled), len(set(handled)))

    def test_enum_members_are_accepted(self) -> None:
        for kind, input_class in INPUT_CLASSES.items():
            with self.subTest(kind=kind.value):
                self.assertIs(input_class(kind=kind, source=UPLOAD).kind, kind)

    def test_kind_is_required(self) -> None:
        for kind, input_class in INPUT_CLASSES.items():
            with self.subTest(kind=kind.value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    input_class(source=UPLOAD)
                self.assertEqual(error_types(ctx.exception), {"missing"})

    def test_kind_must_match_the_class(self) -> None:
        for kind, input_class in INPUT_CLASSES.items():
            for wrong in [*(other.value for other in MediaKind if other is not kind), kind.name, ""]:
                with self.subTest(kind=kind.value, wrong=wrong):
                    with self.assertRaises(PydanticValidationError) as ctx:
                        input_class(kind=wrong, source=UPLOAD)
                    self.assertEqual(error_types(ctx.exception), {"literal_error"})

    def test_unknown_kind_is_rejected_by_the_union(self) -> None:
        for kind in ("audio", "IMAGE", "Image", "web_page", ""):
            with self.subTest(kind=kind):
                with self.assertRaises(PydanticValidationError) as ctx:
                    MEDIA_ADAPTER.validate_python({"kind": kind, "source": UPLOAD})
                self.assertEqual(error_types(ctx.exception), {"union_tag_invalid"})

    def test_missing_kind_is_rejected_by_the_union(self) -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            MEDIA_ADAPTER.validate_python({"source": UPLOAD, "media_type": "image/png"})
        self.assertEqual(error_types(ctx.exception), {"union_tag_not_found"})

    def test_kind_survives_exclude_defaults(self) -> None:
        for kind, input_class in INPUT_CLASSES.items():
            with self.subTest(kind=kind.value):
                media = input_class(**media_input(kind, source={"kind": "upload"}))
                dumped = media.model_dump(mode="json", exclude_defaults=True)
                self.assertEqual(dumped["kind"], kind.value)
                self.assertEqual(dumped["source"], {"kind": "upload"})
                self.assertEqual(MEDIA_ADAPTER.validate_python(dumped), media)


class FieldInventoryTests(unittest.TestCase):
    def test_exact_fields(self) -> None:
        for model, fields in EXPECTED_FIELDS.items():
            with self.subTest(model=model.__name__):
                self.assertEqual(set(model.model_fields), fields)

    def test_allowed_media_type_families(self) -> None:
        self.assertEqual(ImageInput.allowed_media_type_families, {"image"})
        self.assertEqual(VideoInput.allowed_media_type_families, {"video"})
        self.assertEqual(DocumentInput.allowed_media_type_families, {"application", "text"})
        self.assertNotIn("allowed_media_type_families", ImageInput.model_fields)

    def test_storage_and_content_fields_are_rejected(self) -> None:
        for kind, input_class in INPUT_CLASSES.items():
            for field, value in (
                ("bytes", "AAAA"),
                ("content", "AAAA"),
                ("path", "/srv/uploads/a.jpg"),
                ("storage_key", "uploads/a.jpg"),
                ("bucket", "shapein3d-uploads"),
                ("declared_media_type", "image/png"),
                ("filename", "a.jpg"),
            ):
                with self.subTest(kind=kind.value, field=field):
                    with self.assertRaises(PydanticValidationError) as ctx:
                        input_class(**media_input(kind, **{field: value}))
                    self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})

    def test_fields_of_other_kinds_are_rejected(self) -> None:
        size = {"width_px": 640, "height_px": 480}
        cases = {
            MediaKind.IMAGE: {
                "frame_size": size,
                "frame_count": 10,
                "duration_seconds": 1.0,
                "frame_rate": 10.0,
            },
            MediaKind.VIDEO: {"image_size": size},
            MediaKind.DOCUMENT: {
                "image_size": size,
                "frame_size": size,
                "frame_count": 10,
                "duration_seconds": 1.0,
                "frame_rate": 10.0,
            },
        }
        for kind, fields in cases.items():
            for field, value in fields.items():
                with self.subTest(kind=kind.value, field=field):
                    for parse in (
                        lambda data: INPUT_CLASSES[kind](**data),
                        MEDIA_ADAPTER.validate_python,
                    ):
                        with self.assertRaises(PydanticValidationError) as ctx:
                            parse(media_input(kind, **{field: value}))
                        self.assertEqual(error_types(ctx.exception), {"extra_forbidden"})


class MediaTypeTests(unittest.TestCase):
    def assert_media_type_rejected(self, kind: MediaKind, value: Any, expected_type: str = "value_error") -> None:
        with self.assertRaises(PydanticValidationError) as ctx:
            INPUT_CLASSES[kind](**media_input(kind, media_type=value))
        self.assertEqual(error_types(ctx.exception), {expected_type})
        self.assertEqual(ctx.exception.errors()[0]["loc"], ("media_type",))

    def test_matching_media_types_are_accepted(self) -> None:
        cases = {
            MediaKind.IMAGE: (
                "image/jpeg",
                "image/png",
                "image/heic",
                "image/svg+xml",
                "image/vnd.microsoft.icon",
            ),
            MediaKind.VIDEO: ("video/mp4", "video/quicktime", "video/webm", "video/x-matroska"),
            MediaKind.DOCUMENT: (
                "application/pdf",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "application/xhtml+xml",
                "text/html",
                "text/plain",
                "text/csv",
                "text/markdown",
            ),
        }
        for kind, values in cases.items():
            for value in values:
                with self.subTest(kind=kind.value, media_type=value):
                    self.assertEqual(INPUT_CLASSES[kind](**media_input(kind, media_type=value)).media_type, value)

    def test_family_must_match_the_kind(self) -> None:
        cases = {
            MediaKind.IMAGE: ("video/mp4", "application/pdf", "text/plain", "audio/mpeg"),
            MediaKind.VIDEO: ("image/png", "application/mp4", "text/plain", "audio/mpeg"),
            MediaKind.DOCUMENT: (
                "image/png",
                "video/mp4",
                "audio/mpeg",
                "multipart/form-data",
                "font/woff2",
                "model/stl",
            ),
        }
        for kind, values in cases.items():
            for value in values:
                with self.subTest(kind=kind.value, media_type=value):
                    self.assert_media_type_rejected(kind, value)

    def test_uppercase_is_rejected(self) -> None:
        for kind, value in (
            (MediaKind.IMAGE, "Image/png"),
            (MediaKind.IMAGE, "image/PNG"),
            (MediaKind.IMAGE, "IMAGE/JPEG"),
            (MediaKind.VIDEO, "video/MP4"),
            (MediaKind.DOCUMENT, "Application/PDF"),
            (MediaKind.DOCUMENT, "text/HTML"),
        ):
            with self.subTest(media_type=value):
                self.assert_media_type_rejected(kind, value)

    def test_parameters_are_rejected(self) -> None:
        for kind, value in (
            (MediaKind.DOCUMENT, "text/html; charset=utf-8"),
            (MediaKind.DOCUMENT, "text/plain;charset=utf-8"),
            (MediaKind.IMAGE, "image/png;"),
            (MediaKind.VIDEO, 'video/mp4; codecs="avc1.42E01E"'),
        ):
            with self.subTest(media_type=value):
                self.assert_media_type_rejected(kind, value)

    def test_invalid_syntax_is_rejected(self) -> None:
        for value in (
            "",
            "image",
            "image/",
            "/png",
            "image//png",
            "image/png/extra",
            " image/png",
            "image/png ",
            "image /png",
            "image/png\n",
            "image/*",
            "*/*",
            "image/.png",
            "image/-png",
            "image/p@ng",
            "imagé/png",
            "image/" + "a" * 128,
        ):
            with self.subTest(media_type=value):
                self.assert_media_type_rejected(MediaKind.IMAGE, value)

    def test_longest_restricted_names_are_accepted(self) -> None:
        value = "image/" + "a" * 127
        self.assertEqual(ImageInput(**media_input(MediaKind.IMAGE, media_type=value)).media_type, value)

    def test_non_strings_are_rejected(self) -> None:
        for value in (b"image/png", 1):
            with self.subTest(media_type=value):
                self.assert_media_type_rejected(MediaKind.IMAGE, value, "string_type")


class ByteSizeTests(unittest.TestCase):
    def test_positive_integers_are_accepted(self) -> None:
        for value in (1, 482_133, 2**40):
            with self.subTest(value=value):
                byte_size = ImageInput(**media_input(MediaKind.IMAGE, byte_size=value)).byte_size
                self.assertEqual(byte_size, value)
                self.assertIs(type(byte_size), int)

    def test_zero_and_negative_values_are_rejected(self) -> None:
        for value in (0, -1):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ImageInput(**media_input(MediaKind.IMAGE, byte_size=value))
                self.assertEqual(error_types(ctx.exception), {"greater_than"})

    def test_non_integers_are_rejected(self) -> None:
        for value in (True, 1.0, 10.5, "10"):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    DocumentInput(**media_input(MediaKind.DOCUMENT, byte_size=value))
                self.assertEqual(error_types(ctx.exception), {"int_type"})


class Sha256Tests(unittest.TestCase):
    def test_lowercase_digest_is_accepted(self) -> None:
        for kind, input_class in INPUT_CLASSES.items():
            with self.subTest(kind=kind.value):
                self.assertEqual(input_class(**media_input(kind, sha256=DIGEST)).sha256, DIGEST)

    def test_invalid_digests_are_rejected(self) -> None:
        for value in (
            DIGEST.upper(),
            DIGEST[:-1] + "A",
            DIGEST[:-1],
            DIGEST + "0",
            "g" * 64,
            "sha256:" + DIGEST,
            DIGEST + "\n",
            " " + DIGEST,
            "",
        ):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ImageInput(**media_input(MediaKind.IMAGE, sha256=value))
                self.assertEqual(error_types(ctx.exception), {"string_pattern_mismatch"})

    def test_non_strings_are_rejected(self) -> None:
        for value in (bytes.fromhex(DIGEST), DIGEST.encode(), 0):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    ImageInput(**media_input(MediaKind.IMAGE, sha256=value))
                self.assertEqual(error_types(ctx.exception), {"string_type"})


class VideoMetadataTests(unittest.TestCase):
    def video(self, **overrides: Any) -> VideoInput:
        return VideoInput(**media_input(MediaKind.VIDEO, **overrides))

    def test_valid_values(self) -> None:
        video = self.video(frame_count=1, duration_seconds=0.04, frame_rate=30)
        self.assertEqual(video.frame_count, 1)
        self.assertEqual(video.duration_seconds, 0.04)
        self.assertEqual(video.frame_rate, 30.0)
        self.assertIs(type(video.frame_rate), float)

    def test_variable_frame_rate_metadata_is_accepted(self) -> None:
        for values in (
            {"frame_count": 1000, "duration_seconds": 40.0, "frame_rate": 30.0},
            {"frame_count": 1, "duration_seconds": 3600.0, "frame_rate": 240.0},
            {"frame_rate": 29.97},
            {"frame_count": 1798},
            {"duration_seconds": 59.94},
        ):
            with self.subTest(values=values):
                video = self.video(**values)
                for field, value in values.items():
                    self.assertEqual(getattr(video, field), value)

    def test_frame_count_rejects_invalid_values(self) -> None:
        for value, expected in (
            (0, "greater_than"),
            (-1, "greater_than"),
            (True, "int_type"),
            (False, "int_type"),
            (1.0, "int_type"),
            ("10", "int_type"),
        ):
            with self.subTest(value=value):
                with self.assertRaises(PydanticValidationError) as ctx:
                    self.video(frame_count=value)
                self.assertEqual(error_types(ctx.exception), {expected})

    def test_duration_and_frame_rate_reject_invalid_values(self) -> None:
        for field in ("duration_seconds", "frame_rate"):
            for value, expected in (
                (0, "greater_than"),
                (0.0, "greater_than"),
                (-0.0, "greater_than"),
                (-1.0, "greater_than"),
                (True, "float_type"),
                (False, "float_type"),
                ("30", "float_type"),
                (float("inf"), "finite_number"),
                (float("-inf"), "finite_number"),
                (float("nan"), "finite_number"),
            ):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(PydanticValidationError) as ctx:
                        self.video(**{field: value})
                    self.assertEqual(error_types(ctx.exception), {expected})

    def test_non_finite_json_values_are_rejected(self) -> None:
        for field in ("duration_seconds", "frame_rate"):
            for literal in ("NaN", "Infinity", "-Infinity", '"inf"', "1e999"):
                text = (
                    '{"kind": "video", "source": {"kind": "upload"}, '
                    f'"{field}": {literal}}}'
                )
                with self.subTest(field=field, literal=literal):
                    with self.assertRaises(PydanticValidationError):
                        VideoInput.model_validate_json(text)

    def test_frame_size_is_validated(self) -> None:
        self.assertEqual(self.video(frame_size={"width_px": 1080, "height_px": 1920}).frame_size.height_px, 1920)
        with self.assertRaises(PydanticValidationError) as ctx:
            self.video(frame_size={"width_px": 0, "height_px": 1080})
        self.assertEqual(error_types(ctx.exception), {"greater_than"})


class ImmutabilityTests(unittest.TestCase):
    def test_fields_cannot_be_reassigned(self) -> None:
        image = ImageInput(**full_input(MediaKind.IMAGE, URL))
        upload = UploadSource(**UPLOAD)
        for target, field, value in (
            (image, "media_type", "image/png"),
            (image, "source", upload),
            (image, "kind", "image"),
            (image, "image_size", None),
            (image.source, "url", "https://example.com/other"),
            (upload, "original_filename", "other.jpg"),
        ):
            with self.subTest(model=type(target).__name__, field=field):
                with self.assertRaises(PydanticValidationError):
                    setattr(target, field, value)

    def test_inputs_are_hashable(self) -> None:
        for kind in INPUT_CLASSES:
            for source in SOURCES.values():
                data = full_input(kind, {**source, "retrieved_at": RETRIEVED_AT} if source is URL else source)
                with self.subTest(kind=kind.value, source=source["kind"]):
                    first = MEDIA_ADAPTER.validate_python(data)
                    self.assertEqual(hash(first), hash(MEDIA_ADAPTER.validate_python(data)))

    def test_model_copy_itself_does_not_validate(self) -> None:
        source = UploadSource(**UPLOAD).model_copy(update={"original_filename": "a/b.jpg"})
        self.assertEqual(source.original_filename, "a/b.jpg")

    def test_invalid_nested_copies_are_rejected(self) -> None:
        upload = UploadSource(**UPLOAD)
        url = UrlSource(**URL)
        cases = {
            "filename with slash": dict(source=upload.model_copy(update={"original_filename": "a/b.jpg"})),
            "url with credentials": dict(source=url.model_copy(update={"url": "https://u:p@example.com/"})),
            "relative url": dict(source=url.model_copy(update={"url": "/a.jpg"})),
            "naive retrieved_at": dict(source=url.model_copy(update={"retrieved_at": datetime(2024, 5, 1)})),
            "timestamp retrieved_at": dict(source=url.model_copy(update={"retrieved_at": 1714564800})),
            "filename with newline": dict(source=upload.model_copy(update={"original_filename": "a\n.jpg"})),
            "bad percent escape": dict(source=url.model_copy(update={"url": "https://example.com/%zz"})),
            "empty host label": dict(source=url.model_copy(update={"url": "https://example..com/"})),
            "underscore in host": dict(source=url.model_copy(update={"url": "https://exa_mple.com/"})),
            "raw quote in path": dict(source=url.model_copy(update={"url": 'https://example.com/a"b'})),
            "mapped host": dict(source=url.model_copy(update={"url": "https://ｅｘａｍｐｌｅ.com/"})),
            "bidi override filename": dict(
                source=upload.model_copy(update={"original_filename": "a\u202egpj.exe"})
            ),
            "wrong source kind": dict(source=upload.model_copy(update={"kind": "url"})),
            "zero image width": dict(image_size=ImageSize(width_px=1, height_px=1).model_copy(update={"width_px": 0})),
        }
        for name, overrides in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(PydanticValidationError):
                    ImageInput(**media_input(MediaKind.IMAGE, **overrides))

    def test_invalid_input_copies_are_rejected_by_the_union(self) -> None:
        image = ImageInput(**full_input(MediaKind.IMAGE, UPLOAD))
        video = VideoInput(**full_input(MediaKind.VIDEO, UPLOAD))
        self.assertEqual(MEDIA_ADAPTER.validate_python(image.model_copy()), image)
        for name, copy in (
            ("media type family", image.model_copy(update={"media_type": "video/mp4"})),
            ("uppercase digest", image.model_copy(update={"sha256": DIGEST.upper()})),
            ("zero byte size", image.model_copy(update={"byte_size": 0})),
            ("boolean frame count", video.model_copy(update={"frame_count": True})),
            ("infinite frame rate", video.model_copy(update={"frame_rate": float("inf")})),
        ):
            with self.subTest(case=name):
                with self.assertRaises(PydanticValidationError):
                    MEDIA_ADAPTER.validate_python(copy)


class SerializationTests(unittest.TestCase):
    def test_json_round_trips(self) -> None:
        for kind, input_class in INPUT_CLASSES.items():
            for source_kind, source in SOURCES.items():
                if source_kind == "url":
                    source = {**source, "retrieved_at": "2024-05-01T12:00:00Z"}
                with self.subTest(kind=kind.value, source=source_kind):
                    original = input_class(**full_input(kind, source))
                    text = original.model_dump_json()
                    self.assertEqual(input_class.model_validate_json(text), original)
                    self.assertEqual(MEDIA_ADAPTER.validate_json(text), original)
                    self.assertEqual(MEDIA_ADAPTER.validate_python(original.model_dump()), original)

    def test_serialized_form(self) -> None:
        image = ImageInput(
            **full_input(
                MediaKind.IMAGE,
                {"kind": "url", "url": "https://Example.COM/Bracket", "retrieved_at": RETRIEVED_AT},
            )
        )
        self.assertEqual(
            json.loads(image.model_dump_json()),
            {
                "id": str(INPUT_ID),
                "source": {
                    "kind": "url",
                    "url": "https://Example.COM/Bracket",
                    "retrieved_at": "2024-05-01T12:00:00Z",
                },
                "media_type": "image/jpeg",
                "byte_size": 482_133,
                "sha256": DIGEST,
                "kind": "image",
                "image_size": {"width_px": 4032, "height_px": 3024},
            },
        )

    def test_upload_serialized_form(self) -> None:
        document = DocumentInput(kind="document", id=INPUT_ID, source={"kind": "upload", "original_filename": "部品.pdf"})
        self.assertEqual(
            json.loads(document.model_dump_json()),
            {
                "id": str(INPUT_ID),
                "source": {"kind": "upload", "original_filename": "部品.pdf"},
                "media_type": None,
                "byte_size": None,
                "sha256": None,
                "kind": "document",
            },
        )


class SchemaTests(unittest.TestCase):
    def test_closed_schemas_with_descriptions(self) -> None:
        for model in EXPECTED_FIELDS:
            schema = model.model_json_schema()
            with self.subTest(model=model.__name__):
                self.assertIs(schema["additionalProperties"], False)
                self.assertEqual(set(schema["properties"]), EXPECTED_FIELDS[model])
                for field_name, field in schema["properties"].items():
                    self.assertTrue(field.get("description"), field_name)

    def test_required_fields(self) -> None:
        for model, required in (
            (UploadSource, {"kind"}),
            (UrlSource, {"kind", "url"}),
            (ImageInput, {"kind", "source"}),
            (VideoInput, {"kind", "source"}),
            (DocumentInput, {"kind", "source"}),
        ):
            with self.subTest(model=model.__name__):
                self.assertEqual(set(model.model_json_schema()["required"]), required)

    def test_kind_constants(self) -> None:
        for model, value in (
            (UploadSource, "upload"),
            (UrlSource, "url"),
            (ImageInput, "image"),
            (VideoInput, "video"),
            (DocumentInput, "document"),
        ):
            with self.subTest(model=model.__name__):
                self.assertEqual(model.model_json_schema()["properties"]["kind"]["const"], value)

    def test_union_schemas_use_kind_discriminators(self) -> None:
        media = MEDIA_ADAPTER.json_schema()
        self.assertEqual(media["discriminator"]["propertyName"], "kind")
        self.assertEqual(set(media["discriminator"]["mapping"]), {"image", "video", "document"})
        source = ImageInput.model_json_schema()["properties"]["source"]
        self.assertEqual(source["discriminator"]["propertyName"], "kind")
        self.assertEqual(set(source["discriminator"]["mapping"]), {"upload", "url"})

    def test_sha256_schema_pattern(self) -> None:
        sha256 = ImageInput.model_json_schema()["properties"]["sha256"]
        self.assertEqual(sha256["anyOf"][0]["pattern"], "^[0-9a-f]{64}$")

    def test_descriptions_state_the_trust_rules(self) -> None:
        url = UrlSource.model_json_schema()["properties"]["url"]["description"]
        for phrase in ("stored exactly as supplied", "never normalized", "credentials", "server-side request forgery"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, url)
        filename = UploadSource.model_json_schema()["properties"]["original_filename"]["description"]
        for phrase in ("Untrusted", "never used as a storage path"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, filename)
        media_type = ImageInput.model_json_schema()["properties"]["media_type"]["description"]
        for phrase in ("established by ingestion", "not as declared by the client", "without parameters"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, media_type)


class ModuleBoundaryTests(unittest.TestCase):
    def test_private_helpers_are_not_exported(self) -> None:
        for name in ("_MediaInputBase", "_HTTP_URL", "_check_http_url", "_Sha256", "_MEDIA_TYPE"):
            with self.subTest(name=name):
                self.assertNotIn(name, contracts.__all__)
                self.assertFalse(hasattr(contracts, name))

    def test_media_module_does_not_import_heavy_or_network_libraries(self) -> None:
        script = (
            "import sys\n"
            "import shapein3d.contracts.media\n"
            "banned = {'numpy', 'cv2', 'fastapi', 'starlette', 'requests', 'httpx', 'urllib3', 'aiohttp'}\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in banned\n"
            "                or m in {'urllib.request', 'http.client'})\n"
            "assert not loaded, loaded\n"
        )
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
