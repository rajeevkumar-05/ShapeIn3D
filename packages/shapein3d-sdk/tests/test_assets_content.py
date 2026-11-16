"""Tests for shapein3d.assets: content digests and verified reads of stored assets."""

import ast
import hashlib
import inspect
import pickle
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock
from uuid import UUID

from pydantic import ValidationError

import shapein3d.assets as assets
import shapein3d.assets.content as content_module
import shapein3d.assets.errors as errors_module
from shapein3d.assets import (
    AssetError,
    AssetErrorCode,
    AssetReader,
    compute_content_digest,
    read_verified_asset,
)
from shapein3d.contracts import AssetMetadata, ContentDigest
from shapein3d.core.exceptions import ShapeIn3DError

ASSET = UUID("00000000-0000-4000-8000-0000000000a1")
DATA = b"hello"
Code = AssetErrorCode


def metadata_for(data: bytes = DATA, **overrides: Any) -> AssetMetadata:
    values: dict[str, Any] = {
        "asset_id": ASSET,
        "kind": "source",
        "media_type": "application/octet-stream",
        "byte_size": len(data),
        "digest": {"algorithm": "sha256", "value": hashlib.sha256(data).hexdigest()},
    }
    values.update(overrides)
    return AssetMetadata(**values)


class FixedReader:
    def __init__(self, result: Any) -> None:
        self.result = result
        self.calls: list[tuple[AssetMetadata, int]] = []

    def read(self, metadata: AssetMetadata, max_bytes: int, /) -> bytes:
        self.calls.append((metadata, max_bytes))
        return self.result  # type: ignore[no-any-return]


class StoredReader:
    """Follows the documented contract: reads at most max_bytes + 1 bytes."""

    def __init__(self, stored: bytes) -> None:
        self.stored = stored

    def read(self, metadata: AssetMetadata, max_bytes: int, /) -> bytes:
        return self.stored[: max_bytes + 1]


class DigestTests(unittest.TestCase):
    def test_known_vectors(self) -> None:
        self.assertEqual(
            compute_content_digest(b"hello"),
            ContentDigest(algorithm="sha256", value="2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"),
        )
        self.assertEqual(
            compute_content_digest(b"").value,
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        )

    def test_the_digest_is_deterministic(self) -> None:
        payload = bytes(range(256)) * 100
        self.assertEqual(compute_content_digest(payload), compute_content_digest(bytes(payload)))
        self.assertEqual(compute_content_digest(payload).model_dump_json(), compute_content_digest(payload).model_dump_json())

    def test_different_content_gives_different_digests(self) -> None:
        self.assertNotEqual(compute_content_digest(b"a"), compute_content_digest(b"b"))
        self.assertNotEqual(compute_content_digest(b"a"), compute_content_digest(b"a\x00"))

    def test_only_bytes_are_accepted(self) -> None:
        for value in (bytearray(b"a"), memoryview(b"a"), "a", None, 5, ["a"]):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(TypeError):
                    compute_content_digest(value)  # type: ignore[arg-type]

    def test_a_bytes_subclass_is_rejected(self) -> None:
        class Tricky(bytes):
            pass

        with self.assertRaises(TypeError):
            compute_content_digest(Tricky(b"a"))

    def test_the_result_is_a_valid_immutable_contract(self) -> None:
        result = compute_content_digest(b"x")
        self.assertEqual(ContentDigest.model_validate(result), result)
        with self.assertRaises(ValidationError):
            result.value = "0" * 64  # type: ignore[misc]


class ReadVerifiedAssetTests(unittest.TestCase):
    def assert_fails(self, code: AssetErrorCode, metadata: Any, reader: Any, **kwargs: Any) -> AssetError:
        with self.assertRaises(AssetError) as context:
            read_verified_asset(metadata, reader, **kwargs)
        error = context.exception
        self.assertIs(error.code, code)
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)
        return error

    def test_verified_bytes_are_returned_unchanged(self) -> None:
        reader = FixedReader(DATA)
        result = read_verified_asset(metadata_for(), reader)
        self.assertIs(result, DATA)
        self.assertEqual(type(result), bytes)

    def test_the_reader_is_called_once_with_the_metadata_and_the_declared_size(self) -> None:
        metadata = metadata_for()
        reader = FixedReader(DATA)
        read_verified_asset(metadata, reader)
        self.assertEqual(len(reader.calls), 1)
        passed, limit = reader.calls[0]
        self.assertEqual(passed, metadata)
        self.assertEqual(limit, len(DATA))
        self.assertIs(type(limit), int)

    def test_a_reader_that_follows_the_contract_works(self) -> None:
        self.assertEqual(read_verified_asset(metadata_for(), StoredReader(DATA)), DATA)

    def test_an_empty_asset_is_verified(self) -> None:
        self.assertEqual(read_verified_asset(metadata_for(b""), FixedReader(b"")), b"")

    def test_a_larger_asset_is_verified(self) -> None:
        payload = bytes(range(256)) * 4096
        self.assertEqual(read_verified_asset(metadata_for(payload), StoredReader(payload)), payload)

    def test_a_shorter_result_is_a_mismatch(self) -> None:
        self.assert_fails(Code.ASSET_INTEGRITY_MISMATCH, metadata_for(), FixedReader(DATA[:-1]))
        self.assert_fails(Code.ASSET_INTEGRITY_MISMATCH, metadata_for(), FixedReader(b""))

    def test_a_longer_result_is_a_mismatch_and_is_not_hashed(self) -> None:
        metadata = metadata_for()  # built before patching: it hashes too
        with mock.patch.object(content_module.hashlib, "sha256", side_effect=AssertionError("hashed")) as spy:
            self.assert_fails(Code.ASSET_INTEGRITY_MISMATCH, metadata, FixedReader(DATA + b"x"))
            self.assert_fails(Code.ASSET_INTEGRITY_MISMATCH, metadata, FixedReader(DATA * 1000))
        spy.assert_not_called()

    def test_the_right_length_with_the_wrong_digest_is_a_mismatch(self) -> None:
        self.assert_fails(Code.ASSET_INTEGRITY_MISMATCH, metadata_for(), FixedReader(b"HELLO"))
        self.assert_fails(Code.ASSET_INTEGRITY_MISMATCH, metadata_for(), FixedReader(b"hellp"))

    def test_a_wrong_declared_size_is_a_mismatch(self) -> None:
        self.assert_fails(Code.ASSET_INTEGRITY_MISMATCH, metadata_for(byte_size=6), FixedReader(DATA))
        self.assert_fails(Code.ASSET_INTEGRITY_MISMATCH, metadata_for(byte_size=4), FixedReader(DATA))

    def test_a_result_that_is_not_bytes_is_a_type_error(self) -> None:
        for value in (bytearray(DATA), memoryview(DATA), "hello", None, 5, [104]):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(TypeError):
                    read_verified_asset(metadata_for(), FixedReader(value))

    def test_reader_exceptions_propagate_unchanged(self) -> None:
        class Failing:
            def __init__(self, error: BaseException) -> None:
                self.error = error

            def read(self, metadata: AssetMetadata, max_bytes: int, /) -> bytes:
                raise self.error

        for error in (OSError("disk"), KeyError("missing"), RuntimeError("boom")):
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(type(error)) as context:
                    read_verified_asset(metadata_for(), Failing(error))
                self.assertIs(context.exception, error)

    def test_the_size_limit_refuses_before_reading(self) -> None:
        reader = FixedReader(DATA)
        self.assert_fails(Code.ASSET_TOO_LARGE, metadata_for(), reader, max_bytes=4)
        self.assertEqual(reader.calls, [])

    def test_a_size_at_the_limit_is_read(self) -> None:
        self.assertEqual(read_verified_asset(metadata_for(), FixedReader(DATA), max_bytes=5), DATA)
        self.assertEqual(read_verified_asset(metadata_for(), FixedReader(DATA), max_bytes=10**9), DATA)

    def test_the_limit_is_checked_before_the_mismatch(self) -> None:
        self.assert_fails(Code.ASSET_TOO_LARGE, metadata_for(byte_size=10**12), FixedReader(DATA), max_bytes=1000)

    def test_an_invalid_limit_is_rejected(self) -> None:
        for value in (True, False, 1.5, "5", [5]):
            with self.subTest(max_bytes=value):
                with self.assertRaises(TypeError):
                    read_verified_asset(metadata_for(), FixedReader(DATA), max_bytes=value)  # type: ignore[arg-type]
        for value in (0, -1):
            with self.subTest(max_bytes=value):
                with self.assertRaises(ValueError):
                    read_verified_asset(metadata_for(), FixedReader(DATA), max_bytes=value)

    def test_metadata_of_the_wrong_type_is_rejected_without_calling_the_reader(self) -> None:
        reader = FixedReader(DATA)
        for value in (None, {}, metadata_for().model_dump(), "metadata", b"x"):
            with self.subTest(value=type(value).__name__):
                with self.assertRaises(TypeError):
                    read_verified_asset(value, reader)  # type: ignore[arg-type]
        self.assertEqual(reader.calls, [])

    def test_metadata_changed_after_validation_is_a_type_error_without_a_validation_error_attached(self) -> None:
        broken = metadata_for().model_copy(update={"byte_size": -1})
        reader = FixedReader(DATA)
        with self.assertRaises(TypeError) as context:
            read_verified_asset(broken, reader)
        self.assertIsNone(context.exception.__cause__)
        self.assertIsNone(context.exception.__context__)
        self.assertEqual(reader.calls, [])

    def test_a_reader_without_read_is_rejected(self) -> None:
        for reader in (object(), None, "reader", {"read": 1}, type("R", (), {"read": 5})()):
            with self.subTest(reader=type(reader).__name__):
                with self.assertRaises(TypeError):
                    read_verified_asset(metadata_for(), reader)  # type: ignore[arg-type]

    def test_mocks_and_dynamic_readers_are_accepted(self) -> None:
        mocked = mock.Mock()
        mocked.read.return_value = DATA
        self.assertEqual(read_verified_asset(metadata_for(), mocked), DATA)

        class Dynamic:
            def __getattr__(self, name: str) -> Any:
                if name == "read":
                    return lambda metadata, max_bytes: DATA
                raise AttributeError(name)

        self.assertEqual(read_verified_asset(metadata_for(), Dynamic()), DATA)

    def test_arguments_are_positional_and_keyword_only_as_documented(self) -> None:
        parameters = inspect.signature(read_verified_asset).parameters
        self.assertEqual(list(parameters), ["metadata", "reader", "max_bytes"])
        self.assertIs(parameters["metadata"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertIs(parameters["reader"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertIs(parameters["max_bytes"].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertIsNone(parameters["max_bytes"].default)
        self.assertFalse(inspect.iscoroutinefunction(read_verified_asset))
        with self.assertRaises(TypeError):
            read_verified_asset(metadata=metadata_for(), reader=FixedReader(DATA))  # type: ignore[call-arg]

    def test_the_metadata_is_not_changed(self) -> None:
        metadata = metadata_for()
        before = metadata.model_dump_json()
        read_verified_asset(metadata, FixedReader(DATA))
        self.assertEqual(metadata.model_dump_json(), before)


class ErrorTests(unittest.TestCase):
    def test_the_codes(self) -> None:
        self.assertEqual(
            [(member.name, member.value) for member in AssetErrorCode],
            [("ASSET_TOO_LARGE", "asset_too_large"), ("ASSET_INTEGRITY_MISMATCH", "asset_integrity_mismatch")],
        )

    def test_messages_are_fixed_distinct_and_hold_no_values(self) -> None:
        messages = set()
        for code in AssetErrorCode:
            error = AssetError(code)
            self.assertIs(error.code, code)
            self.assertEqual(error.args, (str(error),))
            messages.add(str(error))
        self.assertEqual(len(messages), len(AssetErrorCode))
        with self.assertRaises(AssetError) as context:
            read_verified_asset(metadata_for(), FixedReader(b"xxxxx"))
        text = str(context.exception)
        for value in (hashlib.sha256(DATA).hexdigest(), str(ASSET), "5", "hello"):
            self.assertNotIn(value, text)

    def test_codes_are_validated_and_messages_cannot_be_supplied(self) -> None:
        self.assertIs(AssetError("asset_too_large").code, AssetErrorCode.ASSET_TOO_LARGE)  # type: ignore[arg-type]
        for value in ("image_too_large", "", None, 3):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    AssetError(value)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            AssetError(AssetErrorCode.ASSET_TOO_LARGE, "custom")  # type: ignore[call-arg]

    def test_it_belongs_to_the_sdk_hierarchy_and_pickles(self) -> None:
        self.assertEqual(AssetError.__bases__, (ShapeIn3DError,))
        for code in AssetErrorCode:
            clone = pickle.loads(pickle.dumps(AssetError(code)))
            self.assertIs(clone.code, code)


class PackageTests(unittest.TestCase):
    def test_public_api(self) -> None:
        self.assertEqual(
            assets.__all__,
            ["AssetError", "AssetErrorCode", "AssetReader", "compute_content_digest", "read_verified_asset"],
        )
        self.assertIs(assets.read_verified_asset, content_module.read_verified_asset)
        self.assertIs(assets.AssetError, errors_module.AssetError)
        namespace: dict[str, Any] = {}
        exec("from shapein3d.assets import *", namespace)
        namespace.pop("__builtins__")
        self.assertEqual(set(namespace), set(assets.__all__))

    def test_the_reader_protocol(self) -> None:
        parameters = inspect.signature(AssetReader.read).parameters
        self.assertEqual(list(parameters), ["self", "metadata", "max_bytes"])
        self.assertIs(parameters["metadata"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertIs(parameters["max_bytes"].kind, inspect.Parameter.POSITIONAL_ONLY)
        self.assertFalse(inspect.iscoroutinefunction(AssetReader.read))
        self.assertIsInstance(StoredReader(b""), AssetReader)

    def test_the_package_holds_only_its_modules(self) -> None:
        directory = Path(assets.__file__ or "").resolve().parent
        self.assertEqual({path.stem for path in directory.glob("*.py")}, {"__init__", "content", "errors"})

    def test_sources_are_synchronous_and_use_no_storage_network_or_environment(self) -> None:
        directory = Path(assets.__file__ or "").resolve().parent
        allowed_top = {"enum", "hashlib", "types", "typing", "pydantic", "shapein3d"}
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
            self.assertLessEqual(sdk, {"core", "contracts", "assets"}, path.name)
            names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
            attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
            for banned in ("open", "Path", "environ", "getenv", "socket", "subprocess", "asyncio", "storage_dir", "logging", "warnings", "datetime", "time"):
                self.assertNotIn(banned, names | attributes, path.name)

    def test_importing_the_package_needs_no_optional_dependency_or_other_sdk_layer(self) -> None:
        script = (
            "import sys\n"
            "for name in ('PIL', 'numpy', 'trimesh', 'cadquery', 'OCP'):\n"
            "    sys.modules[name] = None\n"
            "import shapein3d.assets\n"
            "banned = ('shapein3d.providers', 'shapein3d.intelligence', 'shapein3d.ingestion', 'shapein3d.checkpoints',\n"
            "          'shapein3d.workflows', 'shapein3d.versioning', 'shapein3d.geometry', 'shapein3d.compiler')\n"
            "loaded = sorted(m for m in sys.modules if m.startswith(banned) or m == 'asyncio')\n"
            "assert not loaded, loaded\n"
        )
        run = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_asset_exports_are_not_added_to_other_packages(self) -> None:
        import shapein3d.checkpoints as checkpoints
        import shapein3d.contracts as contracts
        import shapein3d.intelligence as intelligence

        for name in assets.__all__:
            for module in (contracts, intelligence, checkpoints):
                self.assertNotIn(name, module.__all__)


if __name__ == "__main__":
    unittest.main()
