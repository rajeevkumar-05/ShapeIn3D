import dataclasses
import unittest
from typing import Any

from shapein3d.core.exceptions import ConfigurationError
from shapein3d.ingestion.limits import DEFAULT_CHUNK_SIZE, IngestionLimits
from shapein3d.ingestion.sniff import SUPPORTED_MEDIA_TYPES

INVALID_INTEGERS: tuple[Any, ...] = (0, -1, -65536, True, False, 1.0, 10.5, "10", None, b"10")


class DefaultTests(unittest.TestCase):
    def test_defaults(self) -> None:
        limits = IngestionLimits(max_bytes=25 * 1024 * 1024)
        self.assertEqual(limits.max_bytes, 25 * 1024 * 1024)
        self.assertIs(limits.allowed_media_types, SUPPORTED_MEDIA_TYPES)
        self.assertEqual(limits.chunk_size, 64 * 1024)
        self.assertEqual(DEFAULT_CHUNK_SIZE, 65536)

    def test_max_bytes_is_required(self) -> None:
        with self.assertRaises(TypeError):
            IngestionLimits()  # type: ignore[call-arg]

    def test_explicit_values(self) -> None:
        limits = IngestionLimits(
            max_bytes=1000,
            allowed_media_types=frozenset({"image/png", "image/jpeg"}),
            chunk_size=512,
        )
        self.assertEqual(limits.allowed_media_types, {"image/png", "image/jpeg"})
        self.assertEqual(limits.chunk_size, 512)

    def test_small_max_bytes_are_accepted(self) -> None:
        for value in (1, 3, 11, 12):
            with self.subTest(max_bytes=value):
                self.assertEqual(IngestionLimits(max_bytes=value).max_bytes, value)

    def test_chunk_size_may_exceed_max_bytes(self) -> None:
        limits = IngestionLimits(max_bytes=3, chunk_size=1)
        self.assertEqual((limits.max_bytes, limits.chunk_size), (3, 1))
        self.assertEqual(IngestionLimits(max_bytes=3, chunk_size=1 << 20).chunk_size, 1 << 20)

    def test_every_single_supported_type_is_accepted(self) -> None:
        for media_type in SUPPORTED_MEDIA_TYPES:
            with self.subTest(media_type=media_type):
                limits = IngestionLimits(max_bytes=10, allowed_media_types=frozenset({media_type}))
                self.assertEqual(limits.allowed_media_types, {media_type})


class InvalidValueTests(unittest.TestCase):
    def assert_rejected(self, **values: Any) -> str:
        with self.assertRaises(ConfigurationError) as ctx:
            IngestionLimits(**{"max_bytes": 100, **values})
        return str(ctx.exception)

    def test_invalid_max_bytes(self) -> None:
        for value in INVALID_INTEGERS:
            with self.subTest(value=value):
                self.assertIn("max_bytes", self.assert_rejected(max_bytes=value))

    def test_invalid_chunk_size(self) -> None:
        for value in INVALID_INTEGERS:
            with self.subTest(value=value):
                self.assertIn("chunk_size", self.assert_rejected(chunk_size=value))

    def test_int_subclasses_are_rejected(self) -> None:
        class Size(int):
            pass

        self.assert_rejected(max_bytes=Size(100))
        self.assert_rejected(chunk_size=Size(100))

    def test_empty_media_types(self) -> None:
        self.assertIn("must not be empty", self.assert_rejected(allowed_media_types=frozenset()))

    def test_media_type_containers_other_than_frozenset(self) -> None:
        for value in (
            {"image/png"},
            ["image/png"],
            ("image/png",),
            "image/png",
            {"image/png": True},
            None,
            set(),
        ):
            with self.subTest(value=value):
                message = self.assert_rejected(allowed_media_types=value)
                self.assertIn("frozenset", message)

    def test_unsupported_media_types(self) -> None:
        for value in (
            frozenset({"image/svg+xml"}),
            frozenset({"image/png", "image/heic"}),
            frozenset({"IMAGE/PNG"}),
            frozenset({"image/png "}),
            frozenset({"image/png; charset=binary"}),
            frozenset({"text/html"}),
            frozenset({""}),
        ):
            with self.subTest(value=value):
                self.assertIn("unsupported media types", self.assert_rejected(allowed_media_types=value))

    def test_non_string_media_types(self) -> None:
        class MediaType(str):
            pass

        for value in (
            frozenset({b"image/png"}),
            frozenset({1}),
            frozenset({None}),
            frozenset({MediaType("image/png")}),
        ):
            with self.subTest(value=value):
                self.assert_rejected(allowed_media_types=value)

    def test_unsupported_types_are_named_in_a_stable_order(self) -> None:
        message = self.assert_rejected(allowed_media_types=frozenset({"text/html", "image/gif", "image/png"}))
        self.assertIn("'image/gif', 'text/html'", message)


class ImmutabilityTests(unittest.TestCase):
    def test_fields_cannot_be_reassigned(self) -> None:
        limits = IngestionLimits(max_bytes=100)
        for field in ("max_bytes", "allowed_media_types", "chunk_size"):
            with self.subTest(field=field):
                with self.assertRaises(dataclasses.FrozenInstanceError):
                    setattr(limits, field, 1)

    def test_equal_limits_compare_and_hash_equal(self) -> None:
        first = IngestionLimits(max_bytes=100, allowed_media_types=frozenset({"image/png"}))
        second = IngestionLimits(max_bytes=100, allowed_media_types=frozenset({"image/png"}))
        self.assertEqual(first, second)
        self.assertEqual(hash(first), hash(second))

    def test_replace_validates_again(self) -> None:
        limits = IngestionLimits(max_bytes=100)
        self.assertEqual(dataclasses.replace(limits, max_bytes=5).max_bytes, 5)
        with self.assertRaises(ConfigurationError):
            dataclasses.replace(limits, max_bytes=0)


if __name__ == "__main__":
    unittest.main()
