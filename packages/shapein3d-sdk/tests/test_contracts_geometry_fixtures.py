"""Golden serialization fixtures for the 3D value contracts introduced in M007-T01.

The files in ``fixtures/geometry_v1`` fix the serialized form of each new public
contract: field names, field order, number formatting and enum spelling. They
were written once by the M007-T01 implementation with
``model_dump_json(indent=2)``, reviewed by hand, and committed. These tests
never write them. If a fixture has to change, the serialized form changed, which
is a compatibility decision, not a test update.

Each file's SHA-256, after line endings are normalized to LF so that a Windows
checkout with ``core.autocrlf`` does not matter, is pinned below. Changing a
fixture fails ``FixtureFileTests`` on purpose.

The transform fixture uses exact integer matrix entries, so it does not depend
on the platform's sine and cosine.
"""

import hashlib
import json
import unittest
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ValidationError

from shapein3d.contracts import (
    BoundingBox3D,
    GeometryMetadata,
    GeometryRef,
    Transform3D,
    Vector3D,
)

FIXTURE_DIRECTORY = Path(__file__).resolve().parent / "fixtures" / "geometry_v1"
ASSET_ID = UUID("0d0c2f6e-0a4b-4f6e-9a55-6f2f3c0b6a11")
REVISION_ID = UUID("7b1f3d2a-5c4e-4b8a-8d9f-1a2b3c4d5e6f")

BOX = BoundingBox3D(min_corner=Vector3D(x=-10.5, y=0, z=2.25), max_corner=Vector3D(x=10.5, y=20, z=40), unit="mm")

EXPECTED: dict[str, tuple[type[BaseModel], BaseModel]] = {
    "vector3d.json": (Vector3D, Vector3D(x=1.5, y=-2.0, z=1000.25)),
    "transform3d.json": (
        Transform3D,
        Transform3D(matrix=((0, -1, 0, 10), (1, 0, 0, 20), (0, 0, 1, 30), (0, 0, 0, 1))),
    ),
    "bounding_box3d.json": (BoundingBox3D, BOX),
    "geometry_ref_pinned.json": (GeometryRef, GeometryRef(asset_id=ASSET_ID, revision_id=REVISION_ID)),
    "geometry_ref_unpinned.json": (GeometryRef, GeometryRef(asset_id=ASSET_ID)),
    "geometry_metadata_mesh.json": (
        GeometryMetadata,
        GeometryMetadata(
            geometry=GeometryRef(asset_id=ASSET_ID, revision_id=REVISION_ID),
            representation="mesh",
            unit="mm",
            coordinate_convention="shapein3d_rh_z_up_v1",
            bounds=BOX,
            vertex_count=8,
            face_count=12,
        ),
    ),
    "geometry_metadata_solid.json": (
        GeometryMetadata,
        GeometryMetadata(
            geometry=GeometryRef(asset_id=ASSET_ID),
            representation="solid",
            unit="m",
            coordinate_convention="shapein3d_rh_z_up_v1",
        ),
    ),
}

PINNED_SHA256 = {
    "vector3d.json": "a589ed75ab8ba9ccd2459b6716108e2c99022010f149f36b0f9d08112b464a38",
    "transform3d.json": "57b57e1502228625fa4b92fd6b79599e6f5c6acdd17c3c3e2b8f9a9410252da4",
    "bounding_box3d.json": "dbf0583471504ea9d5e3234344f5b7613533ff228a5be4484f36a467f9d1d1a4",
    "geometry_ref_pinned.json": "4d35ec98adc2bacd43e5dd5b2b312eaa14adf38ef7d3d35467456d4f813be964",
    "geometry_ref_unpinned.json": "3d6e768727c6c555838c71436543e1302033b6449aaad34828dcd2716a9953b3",
    "geometry_metadata_mesh.json": "a2eab15e76c6c6eeff2cde8b87ffcb95e8cf8a9e0ead397f7b5aca0fb1414a89",
    "geometry_metadata_solid.json": "ffdf2f86f5325389be47c22e89941a5953ad55276296a7f488c02bf93a706d74",
}


def fixture_bytes(name: str) -> bytes:
    """The file's bytes with line endings normalized to LF."""
    return (FIXTURE_DIRECTORY / name).read_bytes().replace(b"\r\n", b"\n")


class FixtureFileTests(unittest.TestCase):
    def test_the_directory_holds_exactly_the_expected_files(self) -> None:
        self.assertEqual(sorted(p.name for p in FIXTURE_DIRECTORY.iterdir()), sorted(EXPECTED))
        self.assertEqual(set(PINNED_SHA256), set(EXPECTED))

    def test_files_match_their_pinned_hashes(self) -> None:
        for name, digest in PINNED_SHA256.items():
            with self.subTest(fixture=name):
                self.assertEqual(hashlib.sha256(fixture_bytes(name)).hexdigest(), digest)


class FixtureContractTests(unittest.TestCase):
    def test_each_fixture_loads_to_the_expected_contract(self) -> None:
        for name, (model, expected) in EXPECTED.items():
            with self.subTest(fixture=name):
                self.assertEqual(model.model_validate_json(fixture_bytes(name)), expected)

    def test_each_contract_serializes_to_exactly_the_fixture(self) -> None:
        for name, (_, expected) in EXPECTED.items():
            with self.subTest(fixture=name):
                self.assertEqual(
                    (expected.model_dump_json(indent=2) + "\n").encode(),
                    fixture_bytes(name),
                )

    def test_compact_serialization_is_the_same_document(self) -> None:
        for name, (model, expected) in EXPECTED.items():
            with self.subTest(fixture=name):
                self.assertEqual(json.loads(expected.model_dump_json()), json.loads(fixture_bytes(name)))
                self.assertEqual(model.model_validate_json(expected.model_dump_json()), expected)

    def test_reserialization_is_stable(self) -> None:
        for name, (model, _) in EXPECTED.items():
            with self.subTest(fixture=name):
                loaded = model.model_validate_json(fixture_bytes(name))
                self.assertEqual((loaded.model_dump_json(indent=2) + "\n").encode(), fixture_bytes(name))


class FixtureContentTests(unittest.TestCase):
    """Spot checks of the written documents, independent of the models."""

    def test_vector(self) -> None:
        self.assertEqual(json.loads(fixture_bytes("vector3d.json")), {"x": 1.5, "y": -2.0, "z": 1000.25})

    def test_transform_is_a_row_major_quarter_turn_about_z_with_the_translation_in_the_last_column(self) -> None:
        data = json.loads(fixture_bytes("transform3d.json"))
        self.assertEqual(list(data), ["matrix"])
        self.assertEqual(
            data["matrix"],
            [[0.0, -1.0, 0.0, 10.0], [1.0, 0.0, 0.0, 20.0], [0.0, 0.0, 1.0, 30.0], [0.0, 0.0, 0.0, 1.0]],
        )
        transform = Transform3D.model_validate(data)
        self.assertEqual(transform.transform_point(Vector3D.unit_x()), Vector3D(x=10, y=21, z=30))
        self.assertEqual(transform.transform_direction(Vector3D.unit_x()), Vector3D.unit_y())
        self.assertEqual(transform.translation, Vector3D(x=10, y=20, z=30))

    def test_box_names_its_unit(self) -> None:
        data = json.loads(fixture_bytes("bounding_box3d.json"))
        self.assertEqual(list(data), ["min_corner", "max_corner", "unit"])
        self.assertEqual(data["unit"], "mm")

    def test_metadata_names_unit_and_convention(self) -> None:
        mesh = json.loads(fixture_bytes("geometry_metadata_mesh.json"))
        solid = json.loads(fixture_bytes("geometry_metadata_solid.json"))
        self.assertEqual((mesh["unit"], mesh["coordinate_convention"]), ("mm", "shapein3d_rh_z_up_v1"))
        self.assertEqual((solid["unit"], solid["coordinate_convention"]), ("m", "shapein3d_rh_z_up_v1"))
        self.assertIsNone(solid["bounds"])
        self.assertIsNone(solid["vertex_count"])
        self.assertIsNone(solid["geometry"]["revision_id"])

    def test_no_fixture_contains_a_path_url_or_bytes(self) -> None:
        for name in EXPECTED:
            text = fixture_bytes(name).decode()
            with self.subTest(fixture=name):
                for marker in ("http", "file:", "\\\\", ".stl", ".step", ".glb", "/home", "C:"):
                    self.assertNotIn(marker, text)


class FixtureTamperingTests(unittest.TestCase):
    def test_changed_documents_are_rejected(self) -> None:
        mesh = json.loads(fixture_bytes("geometry_metadata_mesh.json"))
        transform = json.loads(fixture_bytes("transform3d.json"))
        box = json.loads(fixture_bytes("bounding_box3d.json"))
        cases = [
            (GeometryMetadata, {**mesh, "unit": "furlong"}),
            (GeometryMetadata, {**mesh, "coordinate_convention": "y_up"}),
            (GeometryMetadata, {**mesh, "extra": 1}),
            (GeometryMetadata, {**mesh, "bounds": {**mesh["bounds"], "unit": "m"}}),
            (Transform3D, {"matrix": [*transform["matrix"][:3], [0.0, 0.0, 0.0, 2.0]]}),
            (Transform3D, {"matrix": [[0.0] * 4, *transform["matrix"][1:]]}),
            (Transform3D, {"matrix": transform["matrix"][:3]}),
            (BoundingBox3D, {**box, "min_corner": {"x": 99.0, "y": 0.0, "z": 0.0}}),
            (BoundingBox3D, {k: v for k, v in box.items() if k != "unit"}),
            (GeometryRef, {"asset_id": "bracket.stl"}),
        ]
        for model, document in cases:
            with self.subTest(model=model.__name__, document=str(document)[:80]):
                with self.assertRaises(ValidationError):
                    model.model_validate_json(json.dumps(document))


if __name__ == "__main__":
    unittest.main()
