"""Pre-existing geometry documents compile to the plans they compiled to before cone and tube existed.

The digests were computed on ``main`` at e3940f1, before ``ConeNode`` and ``TubeNode`` were added, and
are identical on the branch that adds them. A change to any of them means a stored plan or cached
mesh of an existing document would no longer match. The sphere's mesh is not pinned: it depends on
the platform's ``sin`` and ``cos``.
"""

import unittest

from shapein3d.compiler import GeometryDocument, compile_geometry
from shapein3d.executor import execute_plan

PLAN_DIGESTS = {
    "box": "5c60af6447d2319fd0685151a68c27539047f7727839b17176923d88e9cd81e1",
    "sphere": "52ad5bad53c2145f68ffd7a0640d0f33543709d8167f33925429426e484411bd",
    "cylinder": "1f82dfd7f1f924290a0376d7eb360f564d65c8b873a61900209d05956816a840",
    "chain": "64f5cc0dfa05db42956d917ea782895a57cc3ba4ffd81c408afbb3344eaf36b6",
    "boolean": "b7fdc46e80e7887e8aaf61bf08555644c08708b63cbffad595974b792e39dc1d",
    "reference": "89cbdf9c50119c7fbb621e73e870a61edce0375f480dd17116451ea4f100890f",
}
BOX_MESH_DIGEST = "4300287eabdc63c1e0518c2c3ae2fcb39d588138ae6f49da7471138af7b98f5d"

NODES: dict[str, list[dict[str, object]]] = {
    "box": [{"id": "b", "op": "box", "size_x": 60, "size_y": 40, "size_z": 8}],
    "sphere": [{"id": "s", "op": "sphere", "radius": 12.5}],
    "cylinder": [{"id": "c", "op": "cylinder", "radius": 3, "height": 40}],
    "chain": [
        {"id": "a", "op": "box", "size_x": 10, "size_y": 20, "size_z": 30},
        {"id": "t", "op": "translate", "input": "a", "offset": {"x": 1.5, "y": -2, "z": 4}},
        {"id": "r", "op": "rotate", "input": "t", "axis": {"x": 1, "y": 2, "z": 3}, "angle": 0.7},
        {"id": "k", "op": "scale", "input": "r", "factor_x": 2, "factor_y": 0.5, "factor_z": -1},
    ],
    "boolean": [
        {"id": "block", "op": "box", "size_x": 20, "size_y": 20, "size_z": 10},
        {"id": "bore", "op": "cylinder", "radius": 3, "height": 30},
        {"id": "part", "op": "boolean", "operation": "difference", "inputs": ["block", "bore"]},
    ],
    "reference": [
        {
            "id": "ref", "op": "geometry_ref", "representation": "mesh", "unit": "mm",
            "geometry": {"asset_id": "00000000-0000-4000-8000-000000000001", "revision_id": "00000000-0000-4000-8000-000000000002"},
        },
    ],
}  # fmt: skip


def document(name: str) -> dict[str, object]:
    nodes = NODES[name]
    return {
        "ir_version": 1,
        "coordinate_convention": "shapein3d_rh_z_up_v1",
        "nodes": nodes,
        "outputs": [{"name": "out", "node": nodes[-1]["id"]}],
    }


class PreExistingDocumentTests(unittest.TestCase):
    def test_plan_digests_are_unchanged(self) -> None:
        self.assertEqual(set(NODES), set(PLAN_DIGESTS))
        for name, expected in PLAN_DIGESTS.items():
            with self.subTest(document=name):
                result = compile_geometry(document(name))
                self.assertTrue(result.succeeded, [d.code.value for d in result.errors])
                self.assertEqual(result.plan_or_raise().digest.value, expected)

    def test_the_chain_still_warns_about_mirroring(self) -> None:
        self.assertEqual([d.code.value for d in compile_geometry(document("chain")).diagnostics], ["mirroring_transform"])

    def test_a_validated_document_compiles_to_the_same_plan(self) -> None:
        for name, expected in PLAN_DIGESTS.items():
            with self.subTest(document=name):
                parsed = GeometryDocument.model_validate(document(name))
                self.assertEqual(compile_geometry(parsed).plan_or_raise().digest.value, expected)

    def test_box_mesh_is_unchanged(self) -> None:
        plan = compile_geometry(document("box")).plan_or_raise()
        (output,) = execute_plan(plan).raise_for_errors().outputs
        self.assertEqual(output.digest.value, BOX_MESH_DIGEST)


if __name__ == "__main__":
    unittest.main()
