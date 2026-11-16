"""Golden serialization fixtures for the mesh and kernel contracts introduced in M007-T02.

The files in ``fixtures/mesh_v1`` fix the serialized form of ``Mesh3D``, ``KernelInfo`` and two
operation requests: field names, field order, number formatting and enum spelling. They were
written once by the M007-T02 implementation with ``model_dump_json(indent=2)``, reviewed by hand and
committed. These tests never write them. If one has to change, the serialized form changed, which is
a compatibility decision and not a test update.

Each file's SHA-256, after line endings are normalized to LF so that a Windows checkout with
``core.autocrlf`` does not matter, is pinned below. Changing a fixture fails ``FixtureFileTests`` on
purpose.
"""

import hashlib
import json
import unittest
from pathlib import Path

from pydantic import BaseModel, ValidationError

from geometry_samples import mesh, tetrahedron, translated
from shapein3d.contracts import Transform3D
from shapein3d.geometry import (
    KernelCapability,
    KernelInfo,
    Mesh3D,
    MeshBooleanRequest,
    MeshTransformRequest,
)

FIXTURE_DIRECTORY = Path(__file__).resolve().parent / "fixtures" / "mesh_v1"

EXPECTED: dict[str, tuple[type[BaseModel], BaseModel]] = {
    "mesh_tetrahedron.json": (Mesh3D, tetrahedron()),
    "mesh_empty.json": (Mesh3D, mesh([], unit="m")),
    "kernel_info.json": (
        KernelInfo,
        KernelInfo(
            kernel_id="example-kernel",
            version="1.2.3",
            capabilities=(KernelCapability.MESH_REPAIR, KernelCapability.MESH_BOOLEAN, KernelCapability.STEP_IMPORT),
        ),
    ),
    "mesh_boolean_request.json": (
        MeshBooleanRequest,
        MeshBooleanRequest(operation="difference", left=tetrahedron(), right=translated(tetrahedron(), 0.5, 0.25, 0)),
    ),
    "mesh_transform_request.json": (
        MeshTransformRequest,
        MeshTransformRequest(
            mesh=mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)], "cm"),
            transform=Transform3D(matrix=((0, -1, 0, 10), (1, 0, 0, 20), (0, 0, 1, 30), (0, 0, 0, 1))),
        ),
    ),
}

PINNED_SHA256 = {
    "mesh_tetrahedron.json": "49a9981365f5fe5a2181a45ed46368fff3749f0065559793b001f3dd939da812",
    "mesh_empty.json": "d7176f343d2101fe0f087991ad38b48bc9425548cf524108a132b1be2cf0e292",
    "kernel_info.json": "fac53ee0fffd68209bef37d1b5a19f22cb7f81307f07a79903f613e1a3a7f9c7",
    "mesh_boolean_request.json": "9e666ea223b63c7b6fa1807dd199ef00e8bb550ef31f8af90ba984a7fb9d6150",
    "mesh_transform_request.json": "c601a5b0b83860208f5d276b4ea3cb21d1b3270f7250fcbc66bba66e35f35614",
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
                self.assertEqual((expected.model_dump_json(indent=2) + "\n").encode(), fixture_bytes(name))

    def test_compact_serialization_is_the_same_document_and_round_trips(self) -> None:
        for name, (model, expected) in EXPECTED.items():
            with self.subTest(fixture=name):
                self.assertEqual(json.loads(expected.model_dump_json()), json.loads(fixture_bytes(name)))
                self.assertEqual(model.model_validate_json(expected.model_dump_json()), expected)


class FixtureContentTests(unittest.TestCase):
    def test_the_mesh_names_its_unit_and_convention_and_lists_faces_as_index_triples(self) -> None:
        data = json.loads(fixture_bytes("mesh_tetrahedron.json"))
        self.assertEqual(list(data), ["vertices", "faces", "unit", "coordinate_convention"])
        self.assertEqual((data["unit"], data["coordinate_convention"]), ("mm", "shapein3d_rh_z_up_v1"))
        self.assertEqual(data["faces"][0], {"v0": 0, "v1": 2, "v2": 1})
        self.assertEqual(len(data["vertices"]), 4)
        self.assertNotIn("bounds", data)

    def test_the_empty_mesh_is_explicit_about_its_unit(self) -> None:
        data = json.loads(fixture_bytes("mesh_empty.json"))
        self.assertEqual(data, {"vertices": [], "faces": [], "unit": "m", "coordinate_convention": "shapein3d_rh_z_up_v1"})

    def test_kernel_capabilities_are_stored_in_the_declared_order_of_the_enum(self) -> None:
        data = json.loads(fixture_bytes("kernel_info.json"))
        self.assertEqual(data["capabilities"], ["mesh_boolean", "mesh_repair", "step_import"])

    def test_no_fixture_contains_a_path_url_or_file_name(self) -> None:
        for name in EXPECTED:
            text = fixture_bytes(name).decode()
            with self.subTest(fixture=name):
                for marker in ("http", "file:", "\\\\", ".stl", ".step", ".glb", ".obj", "/home", "C:"):
                    self.assertNotIn(marker, text)


class FixtureTamperingTests(unittest.TestCase):
    def test_changed_documents_are_rejected(self) -> None:
        mesh_doc = json.loads(fixture_bytes("mesh_tetrahedron.json"))
        request = json.loads(fixture_bytes("mesh_boolean_request.json"))
        info = json.loads(fixture_bytes("kernel_info.json"))
        out_of_range = json.loads(json.dumps(mesh_doc))
        out_of_range["faces"][0]["v0"] = 4
        repeated = json.loads(json.dumps(mesh_doc))
        repeated["faces"][0]["v1"] = repeated["faces"][0]["v0"]
        boolean_index = json.loads(json.dumps(mesh_doc))
        boolean_index["faces"][1]["v2"] = True
        cases = [
            (Mesh3D, out_of_range),
            (Mesh3D, repeated),
            (Mesh3D, boolean_index),
            (Mesh3D, {**mesh_doc, "unit": "parsec"}),
            (Mesh3D, {**mesh_doc, "coordinate_convention": "y_up"}),
            (Mesh3D, {k: v for k, v in mesh_doc.items() if k != "unit"}),
            (Mesh3D, {**mesh_doc, "bounds": {}}),
            (MeshBooleanRequest, {**request, "right": {**request["right"], "unit": "m"}}),
            (MeshBooleanRequest, {**request, "operation": "xor"}),
            (KernelInfo, {**info, "kernel_id": "Not Valid"}),
            (KernelInfo, {**info, "capabilities": ["mesh_boolean", "mesh_boolean"]}),
            (KernelInfo, {**info, "capabilities": ["mesh_magic"]}),
        ]
        for model, document in cases:
            with self.subTest(model=model.__name__, document=str(document)[:70]):
                with self.assertRaises(ValidationError):
                    model.model_validate_json(json.dumps(document))


if __name__ == "__main__":
    unittest.main()
