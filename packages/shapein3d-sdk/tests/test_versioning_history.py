"""Tests for shapein3d.versioning: append_revisions and its errors."""

import ast
import hashlib
import inspect
import pickle
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import ValidationError

import shapein3d.versioning as versioning
import shapein3d.versioning.errors as errors_module
import shapein3d.versioning.history as history_module
from shapein3d.contracts import AssetHistory, AssetRef, AssetRevision, compute_revision_sha256
from shapein3d.core.exceptions import ShapeIn3DError
from shapein3d.versioning import VersioningError, VersioningErrorCode, append_revisions

Code = VersioningErrorCode


def uid(number: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{number:012x}")


ASSET, OTHER = uid(0xA1), uid(0xA2)
IDS = [uid(0xB0 + n) for n in range(1, 12)]
OPS = [uid(0xD0 + n) for n in range(1, 12)]


def digest(label: bytes) -> str:
    return hashlib.sha256(label).hexdigest()


def revision(
    index: int,
    *,
    asset: UUID = ASSET,
    kind: str = "generated",
    parent: UUID | None | str = "auto",
    sequence: int | None = None,
    content: bytes | None = None,
    **overrides: Any,
) -> AssetRevision:
    """Revision number ``index`` (1-based) of a normal chain."""
    data: dict[str, Any] = {
        "id": IDS[index - 1],
        "sequence": index if sequence is None else sequence,
        "metadata": {
            "asset_id": asset,
            "kind": kind,
            "media_type": "model/stl",
            "byte_size": 3,
            "digest": {"algorithm": "sha256", "value": digest(content if content is not None else bytes([index]))},
        },
        "parent_revision_id": (IDS[index - 2] if index > 1 else None) if parent == "auto" else parent,
        "operation_id": OPS[index - 1] if kind == "generated" else None,
    }
    data.update(overrides)
    return AssetRevision(**data)


def made(count: int) -> AssetHistory:
    return AssetHistory(asset_id=ASSET, sequence=count, revisions=tuple(revision(n) for n in range(1, count + 1)))


EMPTY = AssetHistory(asset_id=ASSET)


class Base(unittest.TestCase):
    def fails(self, code: VersioningErrorCode, history: AssetHistory, batch: Any, **kwargs: Any) -> VersioningError:
        snapshot = history.model_dump_json()
        with self.assertRaises(VersioningError) as context:
            append_revisions(history, batch, **kwargs)
        error = context.exception
        self.assertIs(error.code, code)
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)
        self.assertEqual(history.model_dump_json(), snapshot)
        return error


class AppendTests(Base):
    def test_the_first_revision_starts_a_history(self) -> None:
        first = revision(1)
        result = append_revisions(EMPTY, [first])
        self.assertEqual((result.sequence, result.asset_id), (1, ASSET))
        self.assertEqual(result.revisions, (first,))
        self.assertEqual(result.head, first)
        self.assertEqual((EMPTY.sequence, EMPTY.revisions), (0, ()))

    def test_several_revisions_in_one_batch(self) -> None:
        batch = [revision(n) for n in (1, 2, 3)]
        result = append_revisions(EMPTY, batch)
        self.assertEqual([r.sequence for r in result.revisions], [1, 2, 3])
        self.assertEqual(result.sequence, 3)

    def test_the_next_revision_extends_an_existing_history(self) -> None:
        existing = made(2)
        result = append_revisions(existing, [revision(3)])
        self.assertEqual(result.sequence, 3)
        self.assertEqual(result.revisions[:2], existing.revisions)
        self.assertEqual(existing.sequence, 2)
        self.assertEqual(len(existing.revisions), 2)

    def test_any_iterable_is_accepted_and_read_once(self) -> None:
        self.assertEqual(append_revisions(EMPTY, (revision(n) for n in (1, 2))).sequence, 2)
        self.assertEqual(append_revisions(EMPTY, iter([revision(1)])).sequence, 1)
        self.assertEqual(append_revisions(EMPTY, (revision(1),)).sequence, 1)

    def test_the_result_is_a_valid_history_that_round_trips(self) -> None:
        result = append_revisions(made(2), [revision(3)])
        self.assertEqual(AssetHistory.model_validate_json(result.model_dump_json()), result)

    def test_the_result_is_a_new_object_and_the_inputs_are_not_changed(self) -> None:
        existing = made(1)
        batch = [revision(2)]
        before = (existing.model_dump_json(), [r.model_dump_json() for r in batch])
        result = append_revisions(existing, batch)
        self.assertIsNot(result, existing)
        self.assertEqual((existing.model_dump_json(), [r.model_dump_json() for r in batch]), before)
        self.assertEqual(len(batch), 1)


class AppendOnlyTests(Base):
    def test_every_step_keeps_the_earlier_revisions_as_a_prefix(self) -> None:
        current = EMPTY
        for number in range(1, 8):
            newer = append_revisions(current, [revision(number)])
            self.assertEqual(newer.revisions[: len(current.revisions)], current.revisions)
            self.assertEqual(newer.revisions[-1].sequence, number)
            current = newer
        self.assertEqual([r.sequence for r in current.revisions], list(range(1, 8)))

    def test_a_recorded_revision_cannot_be_replaced(self) -> None:
        existing = made(2)
        replacement = revision(2, content=b"rewritten history")
        self.fails(Code.REVISION_CONFLICT, existing, [replacement])
        different_id = revision(2, content=b"rewritten history").model_copy(update={"id": uid(0xEE)})
        self.fails(Code.STALE_REVISION, existing, [AssetRevision.model_validate(different_id.model_dump())])

    def test_a_recorded_revision_cannot_be_reordered_or_dropped(self) -> None:
        existing = made(3)
        self.fails(Code.REVISION_CONFLICT, existing, [revision(1, content=b"changed")])
        # Replaying earlier revisions that are identical changes nothing.
        self.assertIs(append_revisions(existing, [revision(3), revision(1), revision(2)]), existing)

    def test_the_revision_tuple_cannot_be_changed_in_place(self) -> None:
        result = append_revisions(EMPTY, [revision(1)])
        with self.assertRaises(AttributeError):
            result.revisions.append(revision(2))  # type: ignore[attr-defined]
        with self.assertRaises(ValidationError):
            result.revisions = ()  # type: ignore[misc]

    def test_repeated_calls_do_not_duplicate_records(self) -> None:
        result = append_revisions(EMPTY, [revision(1), revision(2)])
        for _ in range(3):
            result = append_revisions(result, [revision(1), revision(2)])
        self.assertEqual((result.sequence, len(result.revisions)), (2, 2))


class ReplayTests(Base):
    def test_a_replay_of_recorded_revisions_returns_the_same_object(self) -> None:
        existing = made(3)
        self.assertIs(append_revisions(existing, [revision(3)]), existing)
        self.assertIs(append_revisions(existing, [revision(1), revision(2), revision(3)]), existing)

    def test_an_empty_batch_changes_nothing(self) -> None:
        existing = made(2)
        self.assertIs(append_revisions(existing, []), existing)
        self.assertIs(append_revisions(existing, ()), existing)
        self.assertIs(append_revisions(EMPTY, []), EMPTY)

    def test_a_replay_with_a_stale_expected_sequence_is_not_an_error(self) -> None:
        existing = made(3)
        self.assertIs(append_revisions(existing, [revision(2)], expected_sequence=1), existing)

    def test_a_mixed_batch_appends_only_the_new_revisions(self) -> None:
        existing = made(2)
        result = append_revisions(existing, [revision(2), revision(3)])
        self.assertEqual([r.sequence for r in result.revisions], [1, 2, 3])
        self.assertEqual(result.revisions[:2], existing.revisions)

    def test_an_identical_revision_twice_in_one_batch_is_applied_once(self) -> None:
        result = append_revisions(EMPTY, [revision(1), revision(1)])
        self.assertEqual((result.sequence, len(result.revisions)), (1, 1))

    def test_the_same_id_with_other_content_conflicts(self) -> None:
        existing = made(2)
        changes: list[dict[str, Any]] = [
            {"change_summary": "edited"},
            {"producer": {"name": "other"}},
            {"created_at": "2026-01-01T00:00:00Z"},
            {"derived_from": (AssetRef(asset_id=OTHER, revision_id=uid(0xC1)),)},
            {"operation_id": uid(0xEF)},
        ]
        for change in changes:
            with self.subTest(change=list(change)):
                self.fails(Code.REVISION_CONFLICT, existing, [revision(2, **change)])

    def test_the_same_id_with_different_content_twice_in_a_batch_conflicts(self) -> None:
        self.fails(Code.REVISION_CONFLICT, EMPTY, [revision(1), revision(1, content=b"other")])


class StaleAndSequenceTests(Base):
    def new_id(self, revision_item: AssetRevision, number: int) -> AssetRevision:
        return AssetRevision.model_validate({**revision_item.model_dump(), "id": uid(number)})

    def test_another_writer_took_the_position(self) -> None:
        existing = made(2)
        competing = self.new_id(revision(2, content=b"competitor"), 0xF2)
        self.fails(Code.STALE_REVISION, existing, [competing])

    def test_a_first_revision_on_a_non_empty_history_is_stale(self) -> None:
        competing = self.new_id(revision(1, content=b"competitor"), 0xF1)
        self.fails(Code.STALE_REVISION, made(2), [competing])

    def test_two_revisions_for_one_position_in_a_batch(self) -> None:
        first = revision(1)
        competing = self.new_id(revision(1, content=b"competitor"), 0xF1)
        self.fails(Code.STALE_REVISION, EMPTY, [first, competing])

    def test_a_revision_that_skips_ahead(self) -> None:
        skipping = revision(3, parent=IDS[1], sequence=3)
        self.fails(Code.SEQUENCE_CONFLICT, made(1), [skipping])
        self.fails(Code.SEQUENCE_CONFLICT, EMPTY, [revision(2, sequence=2)])

    def test_a_gap_inside_a_batch(self) -> None:
        self.fails(Code.SEQUENCE_CONFLICT, EMPTY, [revision(1), revision(3, sequence=3)])

    def test_expected_sequence_must_match_for_new_revisions(self) -> None:
        existing = made(2)
        for expected in (0, 1, 3, 100):
            with self.subTest(expected=expected):
                self.fails(Code.SEQUENCE_CONFLICT, existing, [revision(3)], expected_sequence=expected)
        self.assertEqual(append_revisions(existing, [revision(3)], expected_sequence=2).sequence, 3)
        self.assertEqual(append_revisions(EMPTY, [revision(1)], expected_sequence=0).sequence, 1)
        self.assertEqual(append_revisions(existing, [revision(3)], expected_sequence=None).sequence, 3)

    def test_a_stale_writer_sees_a_sequence_conflict_not_a_stale_revision(self) -> None:
        # The caller read the history at sequence 1, another writer appended revision 2,
        # and the caller now sends its own revision 2 with expected_sequence=1.
        current = made(2)
        mine = self.new_id(revision(2, content=b"mine"), 0xF2)
        self.fails(Code.SEQUENCE_CONFLICT, current, [mine], expected_sequence=1)

    def test_the_stale_writer_can_retry_on_top_of_the_new_head(self) -> None:
        current = made(2)
        retry = revision(3)
        self.assertEqual(append_revisions(current, [retry], expected_sequence=current.sequence).sequence, 3)

    def test_a_conflict_is_reported_before_a_sequence_problem(self) -> None:
        existing = made(2)
        self.fails(Code.REVISION_CONFLICT, existing, [revision(1, content=b"x"), revision(9, sequence=9)], expected_sequence=0)

    def test_expected_sequence_must_be_a_non_negative_plain_int(self) -> None:
        for value in (True, False, 1.0, "1", [1]):
            with self.subTest(value=value):
                with self.assertRaises(TypeError):
                    append_revisions(EMPTY, [revision(1)], expected_sequence=value)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            append_revisions(EMPTY, [revision(1)], expected_sequence=-1)

    def test_expected_sequence_is_keyword_only(self) -> None:
        with self.assertRaises(TypeError):
            append_revisions(EMPTY, [revision(1)], 0)  # type: ignore[misc]


class InvalidBatchTests(Base):
    def test_a_revision_of_another_asset(self) -> None:
        self.fails(Code.INVALID_REVISION_BATCH, EMPTY, [revision(1, asset=OTHER)])
        self.fails(Code.INVALID_REVISION_BATCH, made(1), [revision(2, asset=OTHER)])
        # The asset is checked before the position, so another asset's revision is never reported as stale.
        foreign = AssetRevision.model_validate({**revision(1, asset=OTHER).model_dump(), "id": uid(0xF9)})
        self.fails(Code.INVALID_REVISION_BATCH, made(2), [foreign])
        self.fails(Code.INVALID_REVISION_BATCH, EMPTY, [revision(5, asset=OTHER, sequence=5)])

    def test_a_revision_that_does_not_follow_the_head(self) -> None:
        existing = made(2)
        forked = revision(3, parent=IDS[0])
        self.fails(Code.INVALID_REVISION_BATCH, existing, [forked])
        unknown = revision(3, parent=uid(0xFF))
        self.fails(Code.INVALID_REVISION_BATCH, existing, [unknown])

    def test_a_change_of_asset_kind(self) -> None:
        first = AssetHistory(
            asset_id=ASSET,
            sequence=1,
            revisions=(revision(1, kind="source"),),
        )
        self.fails(Code.INVALID_REVISION_BATCH, first, [revision(2, kind="generated")])

    def test_a_repeated_operation_id(self) -> None:
        self.fails(Code.INVALID_REVISION_BATCH, made(1), [revision(2, operation_id=OPS[0])])

    def test_the_failure_leaves_nothing_appended(self) -> None:
        existing = made(2)
        good = revision(3)
        bad = revision(4, parent=IDS[0])
        self.fails(Code.INVALID_REVISION_BATCH, existing, [good, bad])
        self.assertEqual(existing.sequence, 2)
        self.assertEqual(len(existing.revisions), 2)

    def test_a_valid_revision_with_a_failing_one_appends_neither(self) -> None:
        self.fails(Code.INVALID_REVISION_BATCH, EMPTY, [revision(1), revision(2, asset=OTHER)])
        self.fails(Code.SEQUENCE_CONFLICT, EMPTY, [revision(1), revision(5, sequence=5)])

    def test_a_failed_call_after_a_successful_one_does_not_change_the_earlier_result(self) -> None:
        first = append_revisions(EMPTY, [revision(1)])
        self.fails(Code.STALE_REVISION, first, [AssetRevision.model_validate({**revision(1, content=b"x").model_dump(), "id": uid(0xF1)})])
        self.assertEqual((first.sequence, len(first.revisions)), (1, 1))


class ArgumentTests(Base):
    def test_the_history_must_be_an_asset_history(self) -> None:
        for value in (None, {}, "history", made(1).model_dump(), [revision(1)]):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(TypeError):
                    append_revisions(value, [revision(1)])  # type: ignore[arg-type]

    def test_the_batch_must_be_a_collection_of_revisions(self) -> None:
        cases: list[Any] = [
            revision(1),
            "revision",
            b"revision",
            bytearray(b"x"),
            {"id": IDS[0]},
            {IDS[0]: revision(1)},
            None,
            5,
            ["x"],
            [None],
            [revision(1).model_dump()],
            [made(1)],
            [revision(1), 3],
            "",
            b"",
            {},
        ]
        for value in cases:
            with self.subTest(value=repr(value)[:40]):
                with self.assertRaises(TypeError):
                    append_revisions(EMPTY, value)

    def test_a_history_changed_without_validation_is_rejected(self) -> None:
        broken = made(2).model_copy(update={"sequence": 7})
        with self.assertRaises(ValidationError):
            append_revisions(broken, [revision(3)])

    def test_a_revision_changed_without_validation_is_rejected(self) -> None:
        broken = revision(1).model_copy(update={"sequence": 0})
        with self.assertRaises(VersioningError) as context:
            append_revisions(EMPTY, [broken])
        self.assertIs(context.exception.code, Code.INVALID_REVISION_BATCH)
        self.assertIsNone(context.exception.__cause__)
        self.assertIsNone(context.exception.__context__)

    def test_hostile_input_is_rejected_cheaply(self) -> None:
        huge = AssetRevision.model_validate({**revision(1).model_dump(), "change_summary": "a" * 500})
        self.assertEqual(append_revisions(EMPTY, [huge]).sequence, 1)
        with self.assertRaises(ValidationError):
            AssetRevision.model_validate({**revision(1).model_dump(), "change_summary": "a" * 1_000_000})


class ErrorTests(unittest.TestCase):
    def test_the_codes(self) -> None:
        self.assertEqual(
            [(member.name, member.value) for member in VersioningErrorCode],
            [
                ("REVISION_CONFLICT", "revision_conflict"),
                ("STALE_REVISION", "stale_revision"),
                ("SEQUENCE_CONFLICT", "sequence_conflict"),
                ("INVALID_REVISION_BATCH", "invalid_revision_batch"),
            ],
        )

    def test_messages_are_fixed_distinct_and_hold_no_values(self) -> None:
        messages = set()
        for code in VersioningErrorCode:
            error = VersioningError(code)
            self.assertIs(error.code, code)
            self.assertEqual(error.args, (str(error),))
            messages.add(str(error))
        self.assertEqual(len(messages), len(VersioningErrorCode))
        with self.assertRaises(VersioningError) as context:
            append_revisions(made(1), [revision(1, change_summary="SECRET-SUMMARY")])
        text = str(context.exception)
        for value in ("SECRET-SUMMARY", str(IDS[0]), str(ASSET)):
            self.assertNotIn(value, text)

    def test_codes_are_validated_and_messages_cannot_be_supplied(self) -> None:
        self.assertIs(VersioningError("stale_revision").code, VersioningErrorCode.STALE_REVISION)  # type: ignore[arg-type]
        for value in ("review_conflict", "", None, 3):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    VersioningError(value)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            VersioningError(VersioningErrorCode.STALE_REVISION, "custom")  # type: ignore[call-arg]

    def test_it_belongs_to_the_sdk_hierarchy_and_pickles(self) -> None:
        self.assertEqual(VersioningError.__bases__, (ShapeIn3DError,))
        for code in VersioningErrorCode:
            clone = pickle.loads(pickle.dumps(VersioningError(code)))
            self.assertIs(clone.code, code)


class ProvenanceTests(unittest.TestCase):
    def test_a_generated_revision_keeps_its_operation_and_sources(self) -> None:
        source = AssetRef(asset_id=OTHER, revision_id=uid(0xC1))
        item = revision(1, derived_from=(source,))
        result = append_revisions(EMPTY, [item])
        self.assertEqual(result.revisions[0].operation_id, OPS[0])
        self.assertEqual(result.revisions[0].derived_from, (source,))

    def test_the_revision_digest_survives_appending(self) -> None:
        item = revision(1)
        result = append_revisions(EMPTY, [item])
        self.assertEqual(compute_revision_sha256(result.revisions[0]), compute_revision_sha256(item))


class PackageTests(unittest.TestCase):
    def test_public_api(self) -> None:
        self.assertEqual(versioning.__all__, ["VersioningError", "VersioningErrorCode", "append_revisions"])
        self.assertIs(versioning.append_revisions, history_module.append_revisions)
        self.assertIs(versioning.VersioningError, errors_module.VersioningError)
        namespace: dict[str, Any] = {}
        exec("from shapein3d.versioning import *", namespace)
        namespace.pop("__builtins__")
        self.assertEqual(set(namespace), set(versioning.__all__))

    def test_signature(self) -> None:
        parameters = inspect.signature(append_revisions).parameters
        self.assertEqual(list(parameters), ["history", "revisions", "expected_sequence"])
        self.assertIs(parameters["expected_sequence"].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertIsNone(parameters["expected_sequence"].default)
        self.assertFalse(inspect.iscoroutinefunction(append_revisions))

    def test_the_package_holds_only_its_modules(self) -> None:
        directory = Path(versioning.__file__ or "").resolve().parent
        self.assertEqual({path.stem for path in directory.glob("*.py")}, {"__init__", "errors", "history"})

    def test_sources_are_synchronous_and_use_no_storage_clock_or_network(self) -> None:
        directory = Path(versioning.__file__ or "").resolve().parent
        allowed_top = {"collections", "enum", "types", "typing", "uuid", "pydantic", "shapein3d"}
        for path in directory.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            imported: set[str] = set()
            for node in ast.walk(tree):
                self.assertNotIsInstance(node, (ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith), path.name)
                if isinstance(node, ast.Import):
                    imported.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    self.assertEqual(node.level, 0, path.name)
                    imported.add(node.module or "")
            self.assertLessEqual({name.split(".")[0] for name in imported}, allowed_top, path.name)
            sdk = {name.split(".")[1] for name in imported if name.startswith("shapein3d.")}
            self.assertLessEqual(sdk, {"core", "contracts", "versioning"}, path.name)
            names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
            attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
            for banned in ("open", "Path", "environ", "getenv", "socket", "subprocess", "asyncio", "datetime", "time", "logging", "warnings", "hashlib"):
                self.assertNotIn(banned, names | attributes, path.name)

    def test_importing_needs_no_optional_dependency_or_other_sdk_layer(self) -> None:
        script = (
            "import sys\n"
            "for name in ('PIL', 'numpy', 'trimesh', 'cadquery', 'OCP'):\n"
            "    sys.modules[name] = None\n"
            "import shapein3d.versioning\n"
            "banned = ('shapein3d.providers', 'shapein3d.intelligence', 'shapein3d.ingestion', 'shapein3d.checkpoints',\n"
            "          'shapein3d.workflows', 'shapein3d.assets', 'shapein3d.geometry', 'shapein3d.compiler')\n"
            "loaded = sorted(m for m in sys.modules if m.startswith(banned) or m == 'asyncio')\n"
            "assert not loaded, loaded\n"
        )
        run = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_exports_are_not_added_to_other_packages(self) -> None:
        import shapein3d.assets as assets
        import shapein3d.checkpoints as checkpoints
        import shapein3d.contracts as contracts

        for name in versioning.__all__:
            for module in (contracts, assets, checkpoints):
                self.assertNotIn(name, module.__all__)


if __name__ == "__main__":
    unittest.main()
