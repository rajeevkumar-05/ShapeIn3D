"""Tests for the asset contracts: ContentDigest, AssetRef and AssetMetadata."""

import hashlib
import json
import unittest
from typing import Any
from uuid import UUID

from pydantic import ValidationError

import shapein3d.contracts as contracts
from shapein3d.contracts import AssetKind, AssetMetadata, AssetRef, ContentDigest

ASSET = UUID("00000000-0000-4000-8000-0000000000a1")
REVISION = UUID("00000000-0000-4000-8000-0000000000b1")
HELLO = hashlib.sha256(b"hello").hexdigest()
EMPTY = hashlib.sha256(b"").hexdigest()


def digest(value: str = HELLO, algorithm: str = "sha256") -> dict[str, Any]:
    return {"algorithm": algorithm, "value": value}


def metadata(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "asset_id": str(ASSET),
        "kind": "source",
        "media_type": "image/png",
        "byte_size": 5,
        "digest": digest(),
    }
    data.update(overrides)
    return data


def error_types(error: ValidationError) -> set[str]:
    return {item["type"] for item in error.errors()}


class ContentDigestTests(unittest.TestCase):
    def test_a_valid_digest(self) -> None:
        item = ContentDigest(**digest())
        self.assertEqual((item.algorithm, item.value), ("sha256", HELLO))

    def test_known_sha256_values_are_accepted(self) -> None:
        self.assertEqual(HELLO, "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824")
        self.assertEqual(EMPTY, "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
        for value in (HELLO, EMPTY, "0" * 64, "f" * 64):
            with self.subTest(value=value):
                ContentDigest(**digest(value))

    def test_malformed_values_are_rejected(self) -> None:
        bad = (
            HELLO.upper(),
            HELLO[:-1],
            HELLO + "0",
            " " + HELLO,
            HELLO + "\n",
            HELLO[:-1] + "g",
            HELLO[:-1] + "\u0661",  # an Arabic-Indic digit is not a hexadecimal digit here
            "",
            "sha256:" + HELLO,
            "0x" + HELLO[:62],
            HELLO[:32] + "\x00" + HELLO[33:],
            None,
            123,
            True,
            b"00" * 32,
            [HELLO],
        )
        for value in bad:
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    ContentDigest(algorithm="sha256", value=value)  # type: ignore[arg-type]

    def test_only_sha256_is_accepted(self) -> None:
        for algorithm in ("md5", "sha1", "SHA256", "sha-256", "sha512", "", None, 256):
            with self.subTest(algorithm=algorithm):
                with self.assertRaises(ValidationError):
                    ContentDigest(algorithm=algorithm, value=HELLO)  # type: ignore[arg-type]

    def test_both_fields_are_required(self) -> None:
        for missing in ("algorithm", "value"):
            data = digest()
            del data[missing]
            with self.subTest(missing=missing):
                with self.assertRaises(ValidationError) as context:
                    ContentDigest(**data)
                self.assertEqual(error_types(context.exception), {"missing"})

    def test_a_long_hostile_value_is_rejected_without_work(self) -> None:
        with self.assertRaises(ValidationError):
            ContentDigest(algorithm="sha256", value="a" * 1_000_000)

    def test_it_is_immutable_hashable_and_forbids_extra_fields(self) -> None:
        item = ContentDigest(**digest())
        with self.assertRaises(ValidationError):
            item.value = EMPTY  # type: ignore[misc]
        self.assertEqual(hash(item), hash(ContentDigest(**digest())))
        with self.assertRaises(ValidationError):
            ContentDigest(**digest(), path="/tmp/a")  # type: ignore[call-arg]

    def test_serialization_is_deterministic_and_round_trips(self) -> None:
        item = ContentDigest(**digest())
        self.assertEqual(item.model_dump_json(), f'{{"algorithm":"sha256","value":"{HELLO}"}}')
        self.assertEqual(ContentDigest.model_validate_json(item.model_dump_json()), item)
        self.assertEqual(ContentDigest.model_validate_json(item.model_dump_json()).model_dump_json(), item.model_dump_json())


class AssetRefTests(unittest.TestCase):
    def test_a_reference_names_an_asset_and_a_revision(self) -> None:
        reference = AssetRef(asset_id=ASSET, revision_id=REVISION)
        self.assertEqual((reference.asset_id, reference.revision_id), (ASSET, REVISION))

    def test_strings_become_uuids(self) -> None:
        self.assertEqual(AssetRef(asset_id=str(ASSET), revision_id=str(REVISION)), AssetRef(asset_id=ASSET, revision_id=REVISION))

    def test_both_identifiers_are_required(self) -> None:
        for missing in ("asset_id", "revision_id"):
            data: dict[str, Any] = {"asset_id": ASSET, "revision_id": REVISION}
            del data[missing]
            with self.subTest(missing=missing):
                with self.assertRaises(ValidationError):
                    AssetRef(**data)

    def test_malformed_identifiers_are_rejected(self) -> None:
        for value in ("not-a-uuid", "", None, 5, True, "../etc/passwd", "a" * 1000, "00000000-0000-4000-8000-00000000000g"):
            for field in ("asset_id", "revision_id"):
                with self.subTest(field=field, value=value):
                    data: dict[str, Any] = {"asset_id": ASSET, "revision_id": REVISION}
                    data[field] = value
                    with self.assertRaises(ValidationError):
                        AssetRef(**data)

    def test_it_is_immutable_and_forbids_extra_fields(self) -> None:
        reference = AssetRef(asset_id=ASSET, revision_id=REVISION)
        with self.assertRaises(ValidationError):
            reference.asset_id = REVISION  # type: ignore[misc]
        with self.assertRaises(ValidationError):
            AssetRef(asset_id=ASSET, revision_id=REVISION, url="https://example.com/a")  # type: ignore[call-arg]

    def test_serialization_is_deterministic(self) -> None:
        reference = AssetRef(asset_id=ASSET, revision_id=REVISION)
        self.assertEqual(
            reference.model_dump_json(),
            '{"asset_id":"00000000-0000-4000-8000-0000000000a1","revision_id":"00000000-0000-4000-8000-0000000000b1"}',
        )


class AssetMetadataTests(unittest.TestCase):
    def test_valid_metadata(self) -> None:
        item = AssetMetadata(**metadata())
        self.assertEqual(item.asset_id, ASSET)
        self.assertIs(item.kind, AssetKind.SOURCE)
        self.assertEqual((item.media_type, item.byte_size), ("image/png", 5))
        self.assertEqual(item.digest, ContentDigest(**digest()))

    def test_both_kinds_are_accepted(self) -> None:
        for kind in ("source", "generated", AssetKind.SOURCE, AssetKind.GENERATED):
            with self.subTest(kind=kind):
                AssetMetadata(**metadata(kind=kind))

    def test_the_kind_vocabulary_is_closed(self) -> None:
        self.assertEqual([member.value for member in AssetKind], ["source", "generated"])
        for kind in ("Source", "SOURCE", "model", "", None, 1, True):
            with self.subTest(kind=kind):
                with self.assertRaises(ValidationError):
                    AssetMetadata(**metadata(kind=kind))

    def test_media_types_in_canonical_form_are_accepted(self) -> None:
        for media_type in (
            "image/png",
            "application/octet-stream",
            "model/gltf-binary",
            "application/vnd.ms-excel",
            "text/x-c++src",
            "application/ld+json",
        ):
            with self.subTest(media_type=media_type):
                AssetMetadata(**metadata(media_type=media_type))

    def test_other_media_types_are_rejected(self) -> None:
        bad = (
            "Image/PNG",
            "IMAGE/png",
            "image/png; charset=utf-8",
            "image/png;",
            "image",
            "/png",
            "image/",
            "image/png/extra",
            " image/png",
            "image/png ",
            "image/ png",
            "",
            "image\x00/png",
            "image/png\n",
            "\u0456mage/png",  # Cyrillic i
            "a" * 200 + "/png",
            "../image/png",
            None,
            5,
            b"image/png",
        )
        for media_type in bad:
            with self.subTest(media_type=media_type):
                with self.assertRaises(ValidationError):
                    AssetMetadata(**metadata(media_type=media_type))

    def test_byte_size_must_be_a_non_negative_int(self) -> None:
        for size in (0, 1, 2**40):
            with self.subTest(size=size):
                self.assertEqual(AssetMetadata(**metadata(byte_size=size)).byte_size, size)
        for size in (-1, 1.5, 5.0, "5", True, False, None, float("nan"), float("inf")):
            with self.subTest(size=size):
                with self.assertRaises(ValidationError):
                    AssetMetadata(**metadata(byte_size=size))

    def test_the_asset_identity_is_required_and_is_not_a_name_or_path(self) -> None:
        data = metadata()
        del data["asset_id"]
        with self.assertRaises(ValidationError):
            AssetMetadata(**data)
        for value in ("bracket.stl", "C:\\models\\bracket.stl", "/var/data/a", "https://example.com/a", "", None):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    AssetMetadata(**metadata(asset_id=value))

    def test_it_has_no_field_for_names_paths_urls_or_bytes(self) -> None:
        self.assertEqual(
            set(AssetMetadata.model_fields), {"asset_id", "kind", "media_type", "byte_size", "digest"}
        )
        for field in ("filename", "path", "url", "data", "content", "storage_path"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError) as context:
                    AssetMetadata(**metadata(), **{field: "x"})
                self.assertEqual(error_types(context.exception), {"extra_forbidden"})

    def test_a_nested_digest_is_validated(self) -> None:
        for bad in (digest("xyz"), digest(algorithm="md5"), None, "sha256:" + HELLO, {}):
            with self.subTest(digest=bad):
                with self.assertRaises(ValidationError):
                    AssetMetadata(**metadata(digest=bad))

    def test_it_is_immutable_and_hashable(self) -> None:
        item = AssetMetadata(**metadata())
        with self.assertRaises(ValidationError):
            item.byte_size = 6  # type: ignore[misc]
        self.assertEqual(hash(item), hash(AssetMetadata(**metadata())))

    def test_a_copy_changed_without_validation_is_rejected_when_used(self) -> None:
        item = AssetMetadata(**metadata())
        broken = item.model_copy(update={"byte_size": -1})
        with self.assertRaises(ValidationError):
            AssetMetadata.model_validate(broken)

    def test_serialization_is_deterministic_and_round_trips(self) -> None:
        item = AssetMetadata(**metadata())
        expected = (
            '{"asset_id":"00000000-0000-4000-8000-0000000000a1","kind":"source","media_type":"image/png",'
            f'"byte_size":5,"digest":{{"algorithm":"sha256","value":"{HELLO}"}}}}'
        )
        self.assertEqual(item.model_dump_json(), expected)
        again = AssetMetadata.model_validate_json(expected)
        self.assertEqual(again, item)
        self.assertEqual(again.model_dump_json(), expected)
        self.assertEqual(json.loads(expected), item.model_dump(mode="json"))

    def test_field_order_in_input_does_not_change_the_result(self) -> None:
        forward = AssetMetadata(**metadata())
        backward = AssetMetadata(**dict(reversed(list(metadata().items()))))
        self.assertEqual(forward, backward)
        self.assertEqual(forward.model_dump_json(), backward.model_dump_json())


class SchemaTests(unittest.TestCase):
    def test_new_contracts_are_exported_and_described(self) -> None:
        for name in ("ContentDigest", "AssetRef", "AssetMetadata", "AssetKind"):
            self.assertIn(name, contracts.__all__)
        for model in (ContentDigest, AssetRef, AssetMetadata):
            schema = model.model_json_schema()
            self.assertIs(schema["additionalProperties"], False)
            for field_name, field in schema["properties"].items():
                self.assertTrue(field.get("description"), f"{model.__name__}.{field_name}")


if __name__ == "__main__":
    unittest.main()
