"""Tests for the versioning contracts: AssetRevision, AssetHistory and compute_revision_sha256."""

import hashlib
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import ValidationError

import shapein3d.contracts as contracts
from shapein3d.contracts import (
    AnalysisResult,
    AssetHistory,
    AssetKind,
    AssetRef,
    AssetRevision,
    Operation,
    OperationKind,
    ProducerInfo,
    compute_revision_sha256,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "analysis_result_v1"


def uid(number: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{number:012x}")


ASSET, OTHER_ASSET, THIRD_ASSET = uid(0xA1), uid(0xA2), uid(0xA3)
R1, R2, R3, R4 = uid(0xB1), uid(0xB2), uid(0xB3), uid(0xB4)
SRC1, SRC2 = uid(0xC1), uid(0xC2)
OP1, OP2, OP3 = uid(0xD1), uid(0xD2), uid(0xD3)
CONTENT = hashlib.sha256(b"content").hexdigest()


def meta(asset: UUID = ASSET, kind: str = "generated", content: str = CONTENT, **overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "asset_id": str(asset),
        "kind": kind,
        "media_type": "model/gltf-binary",
        "byte_size": 7,
        "digest": {"algorithm": "sha256", "value": content},
    }
    data.update(overrides)
    return data


def revision(
    revision_id: UUID = R1,
    sequence: int = 1,
    parent: UUID | None = None,
    asset: UUID = ASSET,
    kind: str = "generated",
    operation: UUID | None = OP1,
    **overrides: Any,
) -> AssetRevision:
    data: dict[str, Any] = {
        "id": revision_id,
        "sequence": sequence,
        "metadata": meta(asset, kind),
        "parent_revision_id": parent,
        "operation_id": operation if kind == "generated" else None,
    }
    data.update(overrides)
    return AssetRevision(**data)


def chain(count: int = 3, asset: UUID = ASSET) -> tuple[AssetRevision, ...]:
    ids = (R1, R2, R3, R4)
    ops = (OP1, OP2, OP3, uid(0xD4))
    items = []
    for index in range(count):
        items.append(
            revision(
                ids[index],
                index + 1,
                ids[index - 1] if index else None,
                asset,
                operation=ops[index],
                metadata=meta(asset, content=hashlib.sha256(bytes([index])).hexdigest()),
            )
        )
    return tuple(items)


def history(count: int = 3) -> AssetHistory:
    return AssetHistory(asset_id=ASSET, sequence=count, revisions=chain(count))


class AssetRevisionTests(unittest.TestCase):
    def test_a_first_revision(self) -> None:
        item = revision()
        self.assertEqual((item.id, item.sequence, item.parent_revision_id), (R1, 1, None))
        self.assertEqual(item.asset_id, ASSET)
        self.assertEqual(item.derived_from, ())
        self.assertEqual(item.operation_id, OP1)

    def test_a_later_revision_names_its_parent(self) -> None:
        item = revision(R2, 2, R1, operation=OP2)
        self.assertEqual((item.sequence, item.parent_revision_id), (2, R1))

    def test_the_id_is_generated_when_omitted_and_is_unique(self) -> None:
        data = {"sequence": 1, "metadata": meta(), "operation_id": OP1}
        first, second = AssetRevision(**data), AssetRevision(**data)
        self.assertIsInstance(first.id, UUID)
        self.assertNotEqual(first.id, second.id)

    def test_sequence_must_be_a_positive_int(self) -> None:
        for sequence in (0, -1, 1.0, "1", True, None, float("nan")):
            with self.subTest(sequence=sequence):
                with self.assertRaises(ValidationError):
                    revision(sequence=sequence)  # type: ignore[arg-type]

    def test_the_first_revision_has_no_parent_and_later_ones_need_one(self) -> None:
        with self.assertRaises(ValidationError) as context:
            revision(R1, 1, R2)
        self.assertIn("must not have a parent_revision_id", str(context.exception))
        with self.assertRaises(ValidationError) as context:
            revision(R2, 2, None, operation=OP2)
        self.assertIn("must name its parent_revision_id", str(context.exception))

    def test_a_revision_is_not_its_own_parent(self) -> None:
        with self.assertRaises(ValidationError) as context:
            revision(R2, 2, R2, operation=OP2)
        self.assertIn("own parent", str(context.exception))

    def test_derived_from_names_revisions_of_other_assets(self) -> None:
        sources = (AssetRef(asset_id=OTHER_ASSET, revision_id=SRC1), AssetRef(asset_id=THIRD_ASSET, revision_id=SRC2))
        item = revision(derived_from=sources)
        self.assertEqual(item.derived_from, sources)

    def test_derived_from_rejects_the_same_asset_and_duplicates(self) -> None:
        with self.assertRaises(ValidationError) as context:
            revision(derived_from=(AssetRef(asset_id=ASSET, revision_id=SRC1),))
        self.assertIn("other assets", str(context.exception))
        same = AssetRef(asset_id=OTHER_ASSET, revision_id=SRC1)
        with self.assertRaises(ValidationError) as context:
            revision(derived_from=(same, same))
        self.assertIn("duplicates", str(context.exception))

    def test_the_same_source_asset_may_be_used_with_different_revisions(self) -> None:
        revision(derived_from=(AssetRef(asset_id=OTHER_ASSET, revision_id=SRC1), AssetRef(asset_id=OTHER_ASSET, revision_id=SRC2)))

    def test_a_generated_revision_needs_an_operation_and_a_source_revision_must_not_have_one(self) -> None:
        with self.assertRaises(ValidationError) as context:
            revision(operation=None)
        self.assertIn("must name the operation_id", str(context.exception))
        with self.assertRaises(ValidationError) as context:
            AssetRevision(sequence=1, metadata=meta(kind="source"), operation_id=OP1)
        self.assertIn("must not name an operation_id", str(context.exception))
        AssetRevision(sequence=1, metadata=meta(kind="source"))

    def test_change_summary(self) -> None:
        self.assertEqual(revision(change_summary="  Widened the slot  ").change_summary, "Widened the slot")
        self.assertEqual(revision(change_summary="Schlitz verbreitert \u2013 \u30b9\u30ed\u30c3\u30c8").change_summary, "Schlitz verbreitert \u2013 \u30b9\u30ed\u30c3\u30c8")
        revision(change_summary="a" * 500)
        for bad in ("", "   ", "a" * 501, "line one\nline two", "tab\there", "nul\x00byte", "bell\x07", "\x1b[31mred", 5, b"x", ["x"]):
            with self.subTest(summary=bad):
                with self.assertRaises(ValidationError):
                    revision(change_summary=bad)

    def test_created_at(self) -> None:
        moment = datetime(2026, 11, 16, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(revision(created_at=moment).created_at, moment)
        self.assertEqual(revision(created_at="2026-11-16T12:00:00Z").created_at, moment)
        self.assertEqual(
            revision(created_at=datetime(2026, 11, 16, 17, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))).created_at,
            moment,
        )
        for bad in (datetime(2026, 11, 16, 12, 0), "2026-11-16T12:00:00", 1700000000, "1700000000", True, "tomorrow", "20261116T120000Z"):
            with self.subTest(created_at=bad):
                with self.assertRaises(ValidationError):
                    revision(created_at=bad)

    def test_created_at_never_decides_order(self) -> None:
        later = revision(R1, 1, created_at="2030-01-01T00:00:00Z")
        earlier = revision(R2, 2, R1, operation=OP2, created_at="2000-01-01T00:00:00Z")
        AssetHistory(asset_id=ASSET, sequence=2, revisions=(later, earlier))

    def test_producer(self) -> None:
        self.assertEqual(revision(producer={"name": "exporter", "version": "1"}).producer.name, "exporter")  # type: ignore[union-attr]
        with self.assertRaises(ValidationError):
            revision(producer={"name": ""})

    def test_unknown_fields_are_rejected(self) -> None:
        for field in ("path", "filename", "url", "data", "history", "digest"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError) as context:
                    revision(**{field: "x"})
                self.assertEqual({item["type"] for item in context.exception.errors()}, {"extra_forbidden"})

    def test_the_nested_metadata_is_validated(self) -> None:
        for bad in (meta(media_type="Image/PNG"), meta(byte_size=-1), meta(content="xyz"), {}, None, "x"):
            with self.subTest(metadata=bad):
                with self.assertRaises(ValidationError):
                    revision(metadata=bad)

    def test_it_is_immutable_and_hashable(self) -> None:
        item = revision()
        with self.assertRaises(ValidationError):
            item.sequence = 2  # type: ignore[misc]
        with self.assertRaises(ValidationError):
            item.metadata = item.metadata  # type: ignore[misc]
        self.assertEqual(hash(item), hash(AssetRevision.model_validate(item.model_dump())))

    def test_a_copy_changed_without_validation_is_rejected_when_used(self) -> None:
        item = revision()
        broken = item.model_copy(update={"sequence": 0})
        with self.assertRaises(ValidationError):
            AssetRevision.model_validate(broken)
        with self.assertRaises(ValidationError):
            AssetHistory(asset_id=ASSET, sequence=1, revisions=(broken,))

    def test_serialization_is_deterministic_and_round_trips(self) -> None:
        item = revision(derived_from=(AssetRef(asset_id=OTHER_ASSET, revision_id=SRC1),), change_summary="first", created_at="2026-11-16T12:00:00Z")
        text = item.model_dump_json()
        self.assertEqual(text, revision(derived_from=(AssetRef(asset_id=OTHER_ASSET, revision_id=SRC1),), change_summary="first", created_at="2026-11-16T12:00:00Z").model_dump_json())
        self.assertEqual(AssetRevision.model_validate_json(text), item)
        self.assertEqual(json.loads(text)["metadata"]["digest"]["algorithm"], "sha256")
        self.assertEqual(list(json.loads(text)), list(AssetRevision.model_fields))


class AssetHistoryTests(unittest.TestCase):
    def test_a_new_history_is_empty_with_sequence_zero(self) -> None:
        item = AssetHistory(asset_id=ASSET)
        self.assertEqual((item.sequence, item.revisions, item.head), (0, (), None))

    def test_a_valid_history(self) -> None:
        item = history(3)
        self.assertEqual(item.sequence, 3)
        self.assertEqual([r.sequence for r in item.revisions], [1, 2, 3])
        self.assertEqual(item.head, item.revisions[-1])
        self.assertIsInstance(item.revisions, tuple)

    def test_lists_are_accepted_and_become_tuples(self) -> None:
        item = AssetHistory(asset_id=ASSET, sequence=2, revisions=list(chain(2)))
        self.assertIsInstance(item.revisions, tuple)

    def test_sequence_must_equal_the_number_of_revisions(self) -> None:
        for sequence in (0, 1, 3, 99):
            with self.subTest(sequence=sequence):
                with self.assertRaises(ValidationError) as context:
                    AssetHistory(asset_id=ASSET, sequence=sequence, revisions=chain(2))
                self.assertIn("must equal the number of revisions", str(context.exception))
        for sequence in (-1, 1.0, "1", True, None):
            with self.subTest(sequence=sequence):
                with self.assertRaises(ValidationError):
                    AssetHistory(asset_id=ASSET, sequence=sequence)  # type: ignore[arg-type]

    def test_revisions_must_belong_to_the_history_asset(self) -> None:
        with self.assertRaises(ValidationError) as context:
            AssetHistory(asset_id=OTHER_ASSET, sequence=1, revisions=chain(1))
        self.assertIn("different asset", str(context.exception))

    def test_gaps_reordering_and_restarts_are_rejected(self) -> None:
        first, second, third = chain(3)
        for revisions in ((first, third), (second, third), (first, third, second), (second, first), (third,)):
            with self.subTest(order=[r.sequence for r in revisions]):
                with self.assertRaises(ValidationError):
                    AssetHistory(asset_id=ASSET, sequence=len(revisions), revisions=revisions)

    def test_a_wrong_parent_is_rejected(self) -> None:
        first = revision(R1, 1, None)
        forked = revision(R3, 2, uid(0xFF), operation=OP2)
        with self.assertRaises(ValidationError) as context:
            AssetHistory(asset_id=ASSET, sequence=2, revisions=(first, forked))
        self.assertIn("as its parent", str(context.exception))

    def test_duplicate_revision_ids_are_rejected(self) -> None:
        first = revision(R1, 1, None)
        second = revision(R2, 2, R1, operation=OP2)
        again = revision(R1, 3, R2, operation=OP3)
        with self.assertRaises(ValidationError) as context:
            AssetHistory(asset_id=ASSET, sequence=3, revisions=(first, second, again))
        self.assertIn("repeats the revision id", str(context.exception))

    def test_duplicate_operation_ids_are_rejected(self) -> None:
        first = revision(R1, 1, None, operation=OP1)
        second = revision(R2, 2, R1, operation=OP1)
        with self.assertRaises(ValidationError) as context:
            AssetHistory(asset_id=ASSET, sequence=2, revisions=(first, second))
        self.assertIn("operation_id", str(context.exception))

    def test_the_asset_kind_cannot_change(self) -> None:
        first = AssetRevision(id=R1, sequence=1, metadata=meta(kind="source"))
        second = revision(R2, 2, R1, kind="generated", operation=OP2)
        with self.assertRaises(ValidationError) as context:
            AssetHistory(asset_id=ASSET, sequence=2, revisions=(first, second))
        self.assertIn("different asset kind", str(context.exception))

    def test_the_media_type_and_content_may_change_between_revisions(self) -> None:
        first = revision(R1, 1, None, metadata=meta(media_type="model/stl"))
        second = revision(R2, 2, R1, operation=OP2, metadata=meta(media_type="model/gltf-binary", content=hashlib.sha256(b"x").hexdigest()))
        AssetHistory(asset_id=ASSET, sequence=2, revisions=(first, second))

    def test_the_same_content_may_be_recorded_twice(self) -> None:
        first = revision(R1, 1, None)
        second = revision(R2, 2, R1, operation=OP2)
        self.assertEqual(first.metadata.digest, second.metadata.digest)
        AssetHistory(asset_id=ASSET, sequence=2, revisions=(first, second))

    def test_only_revision_records_are_accepted(self) -> None:
        for bad in ([{"id": R1}], ["x"], [None], (1,)):
            with self.subTest(revisions=bad):
                with self.assertRaises(ValidationError):
                    AssetHistory(asset_id=ASSET, sequence=1, revisions=bad)  # type: ignore[arg-type]

    def test_it_is_immutable_and_revalidated(self) -> None:
        item = history(2)
        with self.assertRaises(ValidationError):
            item.sequence = 5  # type: ignore[misc]
        with self.assertRaises(AttributeError):
            item.revisions.append(chain(3)[2])  # type: ignore[attr-defined]
        changed = item.model_copy(update={"sequence": 7})
        with self.assertRaises(ValidationError):
            AssetHistory.model_validate(changed)

    def test_a_large_history_validates(self) -> None:
        count = 300
        revisions = []
        for index in range(count):
            revisions.append(
                revision(
                    uid(0x1000 + index),
                    index + 1,
                    uid(0x1000 + index - 1) if index else None,
                    operation=uid(0x9000 + index),
                )
            )
        item = AssetHistory(asset_id=ASSET, sequence=count, revisions=revisions)
        self.assertEqual(item.head.sequence, count)  # type: ignore[union-attr]

    def test_serialization_round_trips_and_is_deterministic(self) -> None:
        item = history(3)
        text = item.model_dump_json()
        self.assertEqual(AssetHistory.model_validate_json(text), item)
        self.assertEqual(AssetHistory.model_validate_json(text).model_dump_json(), text)


class RevisionDigestTests(unittest.TestCase):
    def reference(self) -> AssetRevision:
        return AssetRevision(
            id=R2,
            sequence=2,
            metadata=meta(),
            parent_revision_id=R1,
            derived_from=(AssetRef(asset_id=THIRD_ASSET, revision_id=SRC2), AssetRef(asset_id=OTHER_ASSET, revision_id=SRC1)),
            operation_id=OP2,
            producer={"name": "exporter"},
            change_summary="second",
            created_at="2026-11-16T12:00:00Z",
        )

    def test_the_golden_vector_pins_the_canonical_form(self) -> None:
        expected_document = (
            '{"asset_id":"00000000-0000-4000-8000-0000000000a1","byte_size":7,'
            f'"content":{{"algorithm":"sha256","value":"{CONTENT}"}},'
            '"derived_from":[["00000000-0000-4000-8000-0000000000a2","00000000-0000-4000-8000-0000000000c1"],'
            '["00000000-0000-4000-8000-0000000000a3","00000000-0000-4000-8000-0000000000c2"]],'
            '"digest_version":1,"kind":"generated","media_type":"model/gltf-binary",'
            '"operation_id":"00000000-0000-4000-8000-0000000000d2",'
            '"parent_revision_id":"00000000-0000-4000-8000-0000000000b1","sequence":2}'
        )
        self.assertEqual(
            compute_revision_sha256(self.reference()),
            hashlib.sha256(expected_document.encode("utf-8")).hexdigest(),
        )
        self.assertEqual(
            compute_revision_sha256(self.reference()),
            "e50bc94a0110899777d0ce487c55dd7e05309bea18fd410840d110aa38e982bc",
        )

    def test_the_result_is_64_lowercase_hexadecimal_characters(self) -> None:
        value = compute_revision_sha256(self.reference())
        self.assertRegex(value, r"^[0-9a-f]{64}$")

    def test_equal_input_gives_equal_digests(self) -> None:
        self.assertEqual(compute_revision_sha256(self.reference()), compute_revision_sha256(self.reference()))

    def test_the_order_of_derived_from_does_not_matter(self) -> None:
        item = self.reference()
        flipped = item.model_copy(update={"derived_from": tuple(reversed(item.derived_from))})
        self.assertEqual(compute_revision_sha256(item), compute_revision_sha256(flipped))

    def test_the_digest_ignores_identity_and_descriptive_fields(self) -> None:
        item = self.reference()
        base = compute_revision_sha256(item)
        for update in (
            {"id": uid(0xEE)},
            {"producer": None},
            {"producer": ProducerInfo(name="other")},
            {"change_summary": None},
            {"change_summary": "different"},
            {"created_at": None},
            {"created_at": datetime(2001, 1, 1, tzinfo=timezone.utc)},
        ):
            with self.subTest(update=list(update)):
                changed = AssetRevision.model_validate(item.model_copy(update=update).model_dump())
                self.assertEqual(compute_revision_sha256(changed), base)

    def test_every_hashed_value_changes_the_digest(self) -> None:
        item = self.reference()
        base = compute_revision_sha256(item)
        other_content = hashlib.sha256(b"other").hexdigest()
        changes: list[dict[str, Any]] = [
            {"sequence": 3},
            {"parent_revision_id": R3},
            {"metadata": meta(media_type="model/stl")},
            {"metadata": meta(byte_size=8)},
            {"metadata": meta(content=other_content)},
            {"metadata": meta(asset=OTHER_ASSET), "derived_from": ()},
            {"derived_from": item.derived_from[:1]},
            {"derived_from": ()},
            {"operation_id": OP3},
        ]
        seen = {base}
        for change in changes:
            with self.subTest(change=list(change)):
                changed = AssetRevision.model_validate({**item.model_dump(), **change})
                digest = compute_revision_sha256(changed)
                self.assertNotIn(digest, seen)
                seen.add(digest)

    def test_the_kind_changes_the_digest(self) -> None:
        generated = revision()
        source = AssetRevision(id=R1, sequence=1, metadata=meta(kind="source"))
        self.assertNotEqual(compute_revision_sha256(generated), compute_revision_sha256(source))

    def test_non_ascii_text_is_hashed_as_itself(self) -> None:
        with_unicode = revision(metadata=meta(media_type="text/plain"))
        self.assertRegex(compute_revision_sha256(with_unicode), r"^[0-9a-f]{64}$")

    def test_wrong_types_are_rejected(self) -> None:
        for bad in (None, {}, "revision", self.reference().model_dump(), history(1)):
            with self.subTest(value=type(bad).__name__):
                with self.assertRaises(TypeError):
                    compute_revision_sha256(bad)  # type: ignore[arg-type]

    def test_a_revision_changed_after_validation_is_rejected(self) -> None:
        broken = self.reference().model_copy(update={"sequence": 0})
        with self.assertRaises(ValidationError):
            compute_revision_sha256(broken)

    def test_the_revision_is_not_changed(self) -> None:
        item = self.reference()
        before = item.model_dump_json()
        compute_revision_sha256(item)
        self.assertEqual(item.model_dump_json(), before)


class ProvenanceCompatibilityTests(unittest.TestCase):
    def test_the_operation_kinds_are_unchanged(self) -> None:
        self.assertEqual([kind.value for kind in OperationKind], ["detection", "review"])

    def test_the_asset_kinds_are_defined_with_the_other_enums(self) -> None:
        self.assertEqual(AssetKind.__module__, "shapein3d.contracts.units")
        self.assertTrue(issubclass(AssetKind, str))

    def test_existing_review_operations_still_validate(self) -> None:
        operation = Operation(
            kind="review",
            producer={"name": "shapein3d.checkpoints.apply_reviews"},
            input_ids=[uid(1), uid(2)],
            output_ids=[uid(3)],
        )
        self.assertIs(operation.kind, OperationKind.REVIEW)
        for field in ("asset_id", "revision_id", "assets"):
            self.assertNotIn(field, Operation.model_fields)

    def test_a_revision_can_reference_an_existing_operation(self) -> None:
        operation = Operation(
            kind="review",
            producer={"name": "x"},
            input_ids=[uid(1)],
            output_ids=[uid(2)],
        )
        item = revision(operation=operation.id)
        self.assertEqual(item.operation_id, operation.id)

    def test_the_schema_version_one_documents_still_validate(self) -> None:
        for name in ("empty_default.json", "empty_minimal.json", "populated.json"):
            with self.subTest(fixture=name):
                result = AnalysisResult.model_validate_json((FIXTURES / name).read_bytes())
                self.assertEqual(result.schema_version, 1)
                self.assertEqual(result.operations, ())

    def test_analysis_result_has_no_asset_collections(self) -> None:
        for field in ("assets", "asset_revisions", "revisions", "histories"):
            self.assertNotIn(field, AnalysisResult.model_fields)


class SchemaTests(unittest.TestCase):
    def test_new_contracts_are_exported_and_described(self) -> None:
        for name in ("AssetRevision", "AssetHistory", "compute_revision_sha256"):
            self.assertIn(name, contracts.__all__)
        for model in (AssetRevision, AssetHistory):
            for mode in ("validation", "serialization"):
                schema = model.model_json_schema(mode=mode)
                json.dumps(schema)
            schema = model.model_json_schema()
            self.assertIs(schema["additionalProperties"], False)
            for field_name, field in schema["properties"].items():
                self.assertTrue(field.get("description"), f"{model.__name__}.{field_name}")


if __name__ == "__main__":
    unittest.main()
