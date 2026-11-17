"""The STL reader: binary and ASCII, limits, malformed input."""

import struct
import unittest

from geometry_format_samples import stl_ascii, stl_binary
from geometry_samples import cube, mesh, tetrahedron
from shapein3d.contracts import LengthUnit
from shapein3d.geometry import (
    Mesh3D,
    MeshReadError,
    MeshReadErrorCode,
    MeshReadLimits,
    analyze_topology,
    mesh_signed_volume,
    read_stl,
    tessellate_sphere,
    TessellationSettings,
)

Code = MeshReadErrorCode


def code_of(data, **kwargs) -> Code:  # type: ignore[no-untyped-def]
    kwargs.setdefault("unit", "mm")
    with unittest.TestCase().assertRaises(MeshReadError) as caught:
        read_stl(data, **kwargs)
    return caught.exception.code


def one_facet(*vertices: tuple[float, float, float]) -> bytes:
    return stl_binary(Mesh3D(vertices=(), faces=(), unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")).replace(
        struct.pack("<I", 0), struct.pack("<I", 1), 1
    ) + struct.pack("<12fH", 0, 0, 0, *[c for v in vertices for c in v], 0)


class ReadStlTests(unittest.TestCase):
    def test_binary_round_trips_and_welds_vertices(self) -> None:
        for source in (tetrahedron(), cube(), tessellate_sphere(2.0, TessellationSettings(sphere_rings=8, sphere_sectors=12))):
            got = read_stl(stl_binary(source), unit="cm")
            self.assertEqual(got.unit, LengthUnit.CM)
            self.assertEqual(got.face_count, source.face_count)
            self.assertEqual(got.vertex_count, source.vertex_count)
            self.assertTrue(analyze_topology(got).is_watertight)
            self.assertAlmostEqual(mesh_signed_volume(got), mesh_signed_volume(source), places=5)

    def test_ascii_round_trips(self) -> None:
        got = read_stl(stl_ascii(cube()), unit=LengthUnit.M)
        self.assertEqual((got.vertex_count, got.face_count), (8, 12))
        self.assertEqual(mesh_signed_volume(got), 1.0)
        self.assertEqual(read_stl(stl_ascii(cube()).replace(b"\n", b"\r\n"), unit="mm"), got.model_copy(update={"unit": "mm"}))

    def test_binary_and_ascii_agree(self) -> None:
        self.assertEqual(read_stl(stl_binary(cube()), unit="mm"), read_stl(stl_ascii(cube()), unit="mm"))

    def test_binary_file_whose_header_starts_with_solid(self) -> None:
        got = read_stl(stl_binary(cube(), header=b"solid exported by something"), unit="mm")
        self.assertEqual(got.face_count, 12)

    def test_winding_is_kept(self) -> None:
        got = read_stl(stl_binary(cube()), unit="mm")
        self.assertGreater(mesh_signed_volume(got), 0)

    def test_header_only_is_an_empty_mesh(self) -> None:
        got = read_stl(stl_binary(mesh([])), unit="mm")
        self.assertTrue(got.is_empty)
        self.assertTrue(read_stl(b"solid x\nendsolid x\n", unit="mm").is_empty)

    def test_bytes_like_inputs(self) -> None:
        data = stl_binary(cube())
        self.assertEqual(read_stl(bytearray(data), unit="mm"), read_stl(memoryview(data), unit="mm"))

    def test_negative_zero_is_zero(self) -> None:
        got = read_stl(stl_ascii(mesh([(-0.0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])), unit="mm")
        self.assertEqual(repr(got.vertices[0].x), "0.0")

    def test_empty_and_wrong_types(self) -> None:
        self.assertEqual(code_of(b""), Code.EMPTY_INPUT)
        for bad in ("solid", None, 5, [1]):
            with self.assertRaises(TypeError):
                read_stl(bad, unit="mm")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            read_stl(b"x", unit="mm", limits={})  # type: ignore[arg-type]

    def test_unit_is_required_and_checked(self) -> None:
        with self.assertRaises(TypeError):
            read_stl(stl_binary(cube()))  # type: ignore[call-arg]
        self.assertEqual(code_of(stl_binary(cube()), unit="parsec"), Code.INVALID_UNIT)
        self.assertEqual(code_of(stl_binary(cube()), unit=None), Code.INVALID_UNIT)

    def test_truncated_binary(self) -> None:
        data = stl_binary(cube())
        for cut in (10, 83, 84, 100, len(data) - 1, len(data) - 50):
            with self.subTest(cut=cut):
                self.assertIn(code_of(data[:cut]), (Code.TRUNCATED_DATA, Code.MALFORMED_DATA))
        self.assertEqual(code_of(data[:-1]), Code.TRUNCATED_DATA)
        self.assertEqual(code_of(data + b"\0"), Code.MALFORMED_DATA)

    def test_huge_declared_count_is_rejected_before_any_work(self) -> None:
        data = bytearray(stl_binary(tetrahedron()))
        data[80:84] = struct.pack("<I", 0xFFFFFFFF)
        self.assertEqual(code_of(bytes(data)), Code.TOO_MANY_FACES)
        data[80:84] = struct.pack("<I", 1_000_000)  # within the limit but far more than the data holds
        self.assertEqual(code_of(bytes(data)), Code.TRUNCATED_DATA)

    def test_limits(self) -> None:
        data = stl_binary(cube())
        self.assertEqual(code_of(data, limits=MeshReadLimits(max_input_bytes=len(data) - 1)), Code.INPUT_TOO_LARGE)
        self.assertEqual(code_of(data, limits=MeshReadLimits(max_faces=11)), Code.TOO_MANY_FACES)
        self.assertEqual(code_of(stl_ascii(cube()), limits=MeshReadLimits(max_faces=11)), Code.TOO_MANY_FACES)
        self.assertEqual(code_of(data, limits=MeshReadLimits(max_vertices=7)), Code.TOO_MANY_VERTICES)
        self.assertEqual(code_of(stl_ascii(cube()), limits=MeshReadLimits(max_vertices=7)), Code.TOO_MANY_VERTICES)
        self.assertEqual(read_stl(data, unit="mm", limits=MeshReadLimits(max_faces=12, max_vertices=8)).face_count, 12)

    def test_non_finite_coordinates(self) -> None:
        for value in (float("nan"), float("inf"), float("-inf")):
            self.assertEqual(code_of(one_facet((0, 0, 0), (1, 0, 0), (0, value, 1))), Code.NON_FINITE_COORDINATE)
        for token in (b"nan", b"inf", b"-Infinity", b"NaN", b"1e999"):
            data = b"solid x\nfacet normal 0 0 0\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 " + token + b" 0\nendloop\nendfacet\nendsolid x\n"
            self.assertEqual(code_of(data), Code.NON_FINITE_COORDINATE, token)

    def test_degenerate_facets(self) -> None:
        self.assertEqual(code_of(one_facet((0, 0, 0), (1, 0, 0), (1, 0, 0))), Code.DEGENERATE_FACE)
        # collinear but distinct vertices are readable; validate_mesh is the place that reports them
        got = read_stl(one_facet((0, 0, 0), (1, 0, 0), (2, 0, 0)), unit="mm")
        self.assertEqual(got.face_count, 1)

    def test_non_manifold_input_is_read_as_is(self) -> None:
        fin = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)], [(0, 1, 2), (0, 3, 1), (0, 1, 4)])
        got = read_stl(stl_binary(fin), unit="mm")
        self.assertFalse(analyze_topology(got).is_edge_manifold)

    def test_malformed_ascii(self) -> None:
        good = stl_ascii(tetrahedron())
        cases = {
            "garbage": b"x" * 80 + struct.pack("<I", 0) + b"extra",
            "vertex outside facet": b"solid x\nvertex 0 0 0\nendsolid\n",
            "bad number": good.replace(b"vertex 0.0 0.0 0.0", b"vertex 0.0 abc 0.0", 1),
            "underscore number": good.replace(b"vertex 0.0 0.0 0.0", b"vertex 0_0 0.0 0.0", 1),
            "two coordinates": good.replace(b"vertex 0.0 0.0 0.0", b"vertex 0.0 0.0", 1),
            "too many vertices in facet": good.replace(b"  endloop", b"    vertex 1 1 1\n  endloop", 1),
            "endfacet early": good.replace(b"  endloop", b"endfacet", 1),
            "text after endsolid": good + b"facet normal 0 0 0\n",
        }
        for name, data in cases.items():
            with self.subTest(name):
                self.assertEqual(code_of(data), Code.MALFORMED_DATA)

    def test_truncated_ascii(self) -> None:
        good = stl_ascii(tetrahedron())
        self.assertEqual(code_of(good[: good.rindex(b"endsolid")]), Code.TRUNCATED_DATA)
        self.assertEqual(code_of(good[: good.index(b"endfacet")]), Code.TRUNCATED_DATA)
        self.assertEqual(code_of(b"solid"), Code.TRUNCATED_DATA)

    def test_short_non_stl_input(self) -> None:
        self.assertEqual(code_of(b"abc"), Code.TRUNCATED_DATA)

    def test_errors_never_contain_input_values(self) -> None:
        secret = b"SECRET-TOKEN-12345"
        data = b"solid " + secret + b"\nfacet normal 0 0 0\nouter loop\nvertex " + secret + b" 0 0\n"
        with self.assertRaises(MeshReadError) as caught:
            read_stl(data, unit="mm")
        self.assertNotIn("SECRET", str(caught.exception))
        self.assertNotIn("SECRET", repr(caught.exception))
        self.assertEqual(str(caught.exception), "The mesh file is not valid for its format.")

    def test_large_mesh_performance(self) -> None:
        sphere = tessellate_sphere(1.0, TessellationSettings(sphere_rings=200, sphere_sectors=400))
        data = stl_binary(sphere)
        got = read_stl(data, unit="mm")
        self.assertEqual(got.face_count, sphere.face_count)
        self.assertEqual(got.vertex_count, sphere.vertex_count)
        self.assertGreater(got.face_count, 150_000)


if __name__ == "__main__":
    unittest.main()
