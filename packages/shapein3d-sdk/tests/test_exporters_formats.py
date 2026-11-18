"""Round trips, golden bytes, determinism and unit handling of the mesh exporters."""

import hashlib
import json
import struct
import unittest

from executor_samples import HAS_ENGINES, bracket
from geometry_samples import TETRA_FACES, TETRA_VERTICES, mesh
from shapein3d.compiler import compile_geometry
from shapein3d.contracts import ExportFormat, LengthUnit
from shapein3d.exporters import ExportEncoding, ExportOptions, export_mesh
from shapein3d.executor import execute_plan
from shapein3d.geometry import (
    MeshFileFormat,
    convert_mesh_unit,
    read_mesh,
    tessellate_sphere,
)

TETRA = mesh(TETRA_VERTICES, TETRA_FACES)

GOLDEN_SHA256 = {
    ("STL", True): "d2536936eeb35717cd80ae19a76352dbd7aba9f1ea4d2e312b1995dd8fdff4db",
    ("STL", False): "805efd410e2119aa8196e969672c66c81a36e3f6b8cf57208de646dfeb4f5869",
    ("OBJ", False): "e6576e1a7d031197aa394082a331a617cc8e7418057ef6e9732411f26ed33b82",
    ("PLY", True): "1b832a5c4378a89b2310f74921a2234267ed9f0e35fff8659283ab89c845888f",
    ("PLY", False): "0168aa6964374b0b088df5d1af67fe48d244a1d78f5e805242f4f680b89c326a",
    ("GLB", False): "e60d2ebac899f23c72002d21aa0fca3e7c01fe54af0f4c2ee6f045389c34754a",
}
GOLDEN_OBJ = b"# ShapeIn3D OBJ unit=mm\nv 0.0 0.0 0.0\nv 1.0 0.0 0.0\nv 0.0 1.0 0.0\nv 0.0 0.0 1.0\nf 1 3 2\nf 1 2 4\nf 1 4 3\nf 2 3 4\n"
GOLDEN_PLY_ASCII = (
    b"ply\nformat ascii 1.0\ncomment ShapeIn3D PLY unit=mm\nelement vertex 4\nproperty double x\nproperty double y\n"
    b"property double z\nelement face 4\nproperty list uchar int vertex_indices\nend_header\n"
    b"0.0 0.0 0.0\n1.0 0.0 0.0\n0.0 1.0 0.0\n0.0 0.0 1.0\n3 0 2 1\n3 0 1 3\n3 0 3 2\n3 1 2 3\n"
)


def independent_glb(data: bytes) -> tuple[dict, list[tuple[float, float, float]], list[int]]:
    """A second, separate GLB parse for the tests: header, chunks, accessors by the book."""
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    assert (magic, version, length) == (b"glTF", 2, len(data))
    jlen, jtype = struct.unpack_from("<I4s", data, 12)
    assert jtype == b"JSON" and jlen % 4 == 0
    doc = json.loads(data[20 : 20 + jlen])
    start = 20 + jlen
    blen, btype = struct.unpack_from("<I4s", data, start)
    assert btype == b"BIN\x00"
    blob = data[start + 8 : start + 8 + blen]
    assert start + 8 + blen == len(data)
    pos = doc["accessors"][0]
    view = doc["bufferViews"][pos["bufferView"]]
    values = struct.unpack_from(f"<{3 * pos['count']}f", blob, view["byteOffset"])
    points = [values[i : i + 3] for i in range(0, len(values), 3)]
    idx = doc["accessors"][1]
    iview = doc["bufferViews"][idx["bufferView"]]
    indices = list(struct.unpack_from(f"<{idx['count']}I", blob, iview["byteOffset"]))
    return doc, points, indices


def faces_of(m):  # type: ignore[no-untyped-def]
    return [tuple((m.vertices[i].x, m.vertices[i].y, m.vertices[i].z) for i in f.indices) for f in m.faces]


def boolean_result():  # type: ignore[no-untyped-def]
    from shapein3d.geometry.adapters.trimesh_manifold import TrimeshManifoldKernel

    plan = compile_geometry(bracket()).plan_or_raise()
    return execute_plan(plan, kernels=[TrimeshManifoldKernel()]).raise_for_errors().output("part").mesh


class RoundTripTests(unittest.TestCase):
    def assert_round_trip(self, m, fmt: str, ascii: bool, tolerance: float) -> None:  # type: ignore[no-untyped-def]
        out = export_mesh(m, fmt, options=ExportOptions(ascii=ascii))
        self.assertTrue(out.result.verified)
        if fmt == "GLB":
            doc, points, indices = independent_glb(out.data)
            metres = convert_mesh_unit(m, LengthUnit.M)
            back = [tuple(points[i] for i in indices[k : k + 3]) for k in range(0, len(indices), 3)]
            self.assertEqual(len(back), len(m.faces))
            for want, got in zip(faces_of(metres), back):
                for a, b in zip(want, got):
                    self.assertTrue(all(abs(p - q) <= tolerance for p, q in zip(a, b)))
            return
        again = read_mesh(out.data, format=MeshFileFormat(fmt.lower()), unit=m.unit)
        self.assertEqual(len(again.faces), len(m.faces))
        for want, got in zip(faces_of(m), faces_of(again)):
            for a, b in zip(want, got):
                self.assertTrue(all(abs(p - q) <= tolerance for p, q in zip(a, b)), (fmt, a, b))

    def test_sphere_round_trips_in_every_format(self) -> None:
        sphere = tessellate_sphere(12.5)
        for fmt, ascii, tolerance in (
            ("STL", False, 1e-5 * 12.5),
            ("STL", True, 0.0),
            ("OBJ", False, 0.0),
            ("PLY", False, 0.0),
            ("PLY", True, 0.0),
            ("GLB", False, 1e-6 * 12.5 / 1000),
        ):
            with self.subTest(format=fmt, ascii=ascii):
                self.assert_round_trip(sphere, fmt, ascii, tolerance)

    @unittest.skipUnless(HAS_ENGINES, "needs the geometry-mesh extra")
    def test_boolean_result_round_trips_in_every_format(self) -> None:
        part = boolean_result()
        extent = max(abs(c) for v in part.vertices for c in (v.x, v.y, v.z))
        for fmt, ascii, tolerance in (
            ("STL", False, 1e-5 * extent),
            ("STL", True, 0.0),
            ("OBJ", False, 0.0),
            ("PLY", False, 0.0),
            ("GLB", False, 1e-6 * extent / 1000),
        ):
            with self.subTest(format=fmt, ascii=ascii):
                self.assert_round_trip(part, fmt, ascii, tolerance)

    def test_unused_vertices_are_kept_by_obj_ply_and_glb(self) -> None:
        extra = mesh(TETRA_VERTICES + ((5, 5, 5),), TETRA_FACES)
        for fmt in ("OBJ", "PLY", "GLB"):
            self.assertEqual(export_mesh(extra, fmt).result.vertex_count, 5)
        self.assertEqual(export_mesh(extra, "STL").result.vertex_count, 12)


class GoldenBytesTests(unittest.TestCase):
    def test_digests_are_fixed(self) -> None:
        for (fmt, ascii), digest in GOLDEN_SHA256.items():
            with self.subTest(format=fmt, ascii=ascii):
                out = export_mesh(TETRA, fmt, options=ExportOptions(ascii=ascii))
                self.assertEqual(out.result.sha256, digest)
                self.assertEqual(hashlib.sha256(out.data).hexdigest(), digest)

    def test_text_goldens(self) -> None:
        self.assertEqual(export_mesh(TETRA, "OBJ").data, GOLDEN_OBJ)
        self.assertEqual(export_mesh(TETRA, "PLY", options=ExportOptions(ascii=True)).data, GOLDEN_PLY_ASCII)

    def test_binary_stl_layout(self) -> None:
        data = export_mesh(TETRA, "STL").data
        self.assertEqual(len(data), 84 + 50 * 4)
        self.assertEqual(data[:80], b"ShapeIn3D STL unit=mm".ljust(80, b"\0"))
        self.assertEqual(struct.unpack_from("<I", data, 80), (4,))
        self.assertEqual(struct.unpack_from("<12fH", data, 84), (0, 0, -1, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0))

    def test_glb_structure(self) -> None:
        data = export_mesh(TETRA, "GLB").data
        doc, points, indices = independent_glb(data)
        self.assertEqual(doc["asset"]["version"], "2.0")
        self.assertEqual(len(points), 4)
        self.assertEqual(indices, [0, 2, 1, 0, 1, 3, 0, 3, 2, 1, 2, 3])
        self.assertEqual(doc["accessors"][0]["min"], [0.0, 0.0, 0.0])
        self.assertAlmostEqual(doc["accessors"][0]["max"][0], 0.001, places=9)
        self.assertEqual(len(data) % 4, 0)

    def test_output_is_deterministic_and_negative_zero_is_normalized(self) -> None:
        negative = mesh([(-0.0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)], TETRA_FACES)
        for fmt in ("STL", "OBJ", "PLY", "GLB"):
            for ascii in (False, True):
                with self.subTest(format=fmt, ascii=ascii):
                    options = ExportOptions(ascii=ascii)
                    first = export_mesh(TETRA, fmt, options=options)
                    self.assertEqual(first.data, export_mesh(TETRA, fmt, options=options).data)
                    self.assertEqual(first.data, export_mesh(negative, fmt, options=options).data)


class ResultAndUnitTests(unittest.TestCase):
    def test_result_describes_the_bytes(self) -> None:
        out = export_mesh(TETRA, ExportFormat.OBJ)
        r = out.result
        self.assertEqual((r.format, r.encoding, r.byte_size), (ExportFormat.OBJ, ExportEncoding.ASCII, len(GOLDEN_OBJ)))
        self.assertEqual((r.vertex_count, r.face_count, r.verified), (4, 4, True))
        self.assertEqual((r.source_unit, r.unit), (LengthUnit.MM, LengthUnit.MM))
        self.assertIn("stores no unit", r.unit_note)
        self.assertIn("mm", r.unit_note)

    def test_other_formats_keep_the_unit_unless_asked(self) -> None:
        inches = mesh(TETRA_VERTICES, TETRA_FACES, unit="in")
        self.assertEqual(export_mesh(inches, "OBJ").data.splitlines()[0], b"# ShapeIn3D OBJ unit=in")
        out = export_mesh(inches, "OBJ", options=ExportOptions(unit=LengthUnit.MM))
        self.assertEqual(out.result.unit, LengthUnit.MM)
        self.assertEqual(out.result.source_unit, LengthUnit.IN)
        again = read_mesh(out.data, format=MeshFileFormat.OBJ, unit=LengthUnit.MM)
        self.assertEqual(again.vertices[1].x, 25.4)

    def test_glb_is_metres_with_the_original_unit_recorded(self) -> None:
        inches = mesh(TETRA_VERTICES, TETRA_FACES, unit="in")
        out = export_mesh(inches, "GLB")
        doc, points, _ = independent_glb(out.data)
        self.assertEqual(out.result.unit, LengthUnit.M)
        self.assertEqual(out.result.source_unit, LengthUnit.IN)
        self.assertAlmostEqual(points[1][0], 0.0254, places=9)
        self.assertEqual(
            doc["asset"]["extras"]["shapein3d"],
            {
                "axes_converted": False,
                "coordinate_convention": "shapein3d_rh_z_up_v1",
                "scale_to_metres": [127, 5000],
                "source_unit": "in",
                "unit": "m",
            },
        )
        self.assertIn("converted to metres", out.result.unit_note)

    def test_glb_of_a_mesh_in_metres_is_not_scaled(self) -> None:
        metres = mesh(TETRA_VERTICES, TETRA_FACES, unit="m")
        out = export_mesh(metres, "GLB")
        _, points, _ = independent_glb(out.data)
        self.assertEqual(points[1], (1.0, 0.0, 0.0))
        self.assertIn("already in metres", out.result.unit_note)

    def test_ascii_stl_and_ply_readback(self) -> None:
        self.assertTrue(export_mesh(TETRA, "STL", options=ExportOptions(ascii=True)).data.startswith(b"solid "))
        self.assertEqual(export_mesh(TETRA, "STL").result.encoding, ExportEncoding.BINARY)
        self.assertEqual(export_mesh(TETRA, "PLY", options=ExportOptions(ascii=True)).result.encoding, ExportEncoding.ASCII)

    def test_the_contract_enum_contains_ply(self) -> None:
        self.assertEqual(ExportFormat("PLY"), ExportFormat.PLY)


if __name__ == "__main__":
    unittest.main()
