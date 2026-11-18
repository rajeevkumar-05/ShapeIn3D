"""The PLY reader."""

import struct
import unittest

from geometry_format_samples import ply_ascii, ply_binary
from geometry_samples import cube, mesh, tetrahedron
from shapein3d.contracts import LengthUnit
from shapein3d.geometry import (
    MeshFileFormat,
    MeshReadError,
    MeshReadErrorCode,
    MeshReadLimits,
    TessellationSettings,
    mesh_signed_volume,
    read_mesh,
    read_ply,
    tessellate_sphere,
)

Code = MeshReadErrorCode


def code_of(data: bytes, **kwargs) -> Code:  # type: ignore[no-untyped-def]
    kwargs.setdefault("unit", "mm")
    with unittest.TestCase().assertRaises(MeshReadError) as caught:
        read_ply(data, **kwargs)
    return caught.exception.code


def ascii_ply(vertex_rows: str, face_rows: str, nv: int, nf: int, extra_header: str = "") -> bytes:
    return (
        f"ply\nformat ascii 1.0\ncomment c\nelement vertex {nv}\nproperty float x\nproperty float y\nproperty float z\n"
        f"{extra_header}element face {nf}\nproperty list uchar int vertex_indices\nend_header\n{vertex_rows}{face_rows}"
    ).encode()


TRI = "0 0 0\n1 0 0\n0 1 0\n"


class ReadPlyTests(unittest.TestCase):
    def test_round_trip_ascii_and_binary(self) -> None:
        for source in (tetrahedron(), cube()):
            self.assertEqual(read_ply(ply_ascii(source), unit="mm"), source)
            self.assertEqual(read_ply(ply_binary(source), unit="mm"), source)
        self.assertEqual(read_ply(ply_binary(cube()), unit=LengthUnit.FT).unit, LengthUnit.FT)

    def test_dispatch(self) -> None:
        for fmt, data in (("ply", ply_ascii(cube())),):
            self.assertEqual(read_mesh(data, format=fmt, unit="mm"), cube())
        self.assertEqual(read_mesh(ply_ascii(cube()), format=MeshFileFormat.PLY, unit="mm"), cube())
        with self.assertRaises(ValueError):
            read_mesh(b"x", format="glb", unit="mm")  # type: ignore[arg-type]

    def test_polygons_are_fanned(self) -> None:
        data = ascii_ply("0 0 0\n1 0 0\n1 1 0\n0 1 0\n", "4 0 1 2 3\n", 4, 1)
        self.assertEqual([f.indices for f in read_ply(data, unit="mm").faces], [(0, 1, 2), (0, 2, 3)])

    def test_extra_properties_elements_and_crlf(self) -> None:
        data = (
            "ply\r\nformat ascii 1.0\r\nobj_info x\r\nelement vertex 3\r\nproperty float x\r\nproperty float y\r\n"
            "property float z\r\nproperty uchar red\r\nproperty float nx\r\nelement face 1\r\n"
            "property uchar flag\r\nproperty list uchar uint vertex_index\r\nelement edge 1\r\n"
            "property int a\r\nproperty int b\r\nend_header\r\n"
            "0 0 0 255 0.5\r\n1 0 0 1 0.5\r\n0 1 0 2 0.5\r\n7 3 0 1 2\r\n0 1\r\n"
        ).encode()
        got = read_ply(data, unit="mm")
        self.assertEqual((got.vertex_count, got.face_count), (3, 1))

    def test_binary_with_extra_fields_and_skipped_element(self) -> None:
        header = (
            "ply\nformat binary_little_endian 1.0\nelement vertex 3\nproperty float x\nproperty uchar r\n"
            "property float y\nproperty float z\nelement edge 2\nproperty int a\nproperty list uchar int b\n"
            "element face 1\nproperty list uchar int vertex_indices\nend_header\n"
        ).encode()
        body = b"".join(struct.pack("<fBff", x, 9, y, z) for x, y, z in ((0, 0, 0), (1, 0, 0), (0, 1, 0)))
        body += struct.pack("<ibii", 1, 2, 5, 6) + struct.pack("<iB", 2, 0)
        body += struct.pack("<B3i", 3, 0, 1, 2)
        got = read_ply(header + body, unit="mm")
        self.assertEqual((got.vertex_count, got.face_count), (3, 1))
        self.assertEqual(got.vertices[1].x, 1.0)

    def test_no_face_element_gives_vertices_only(self) -> None:
        data = b"ply\nformat ascii 1.0\nelement vertex 1\nproperty float x\nproperty float y\nproperty float z\nend_header\n1 2 3\n"
        self.assertEqual(read_ply(data, unit="mm").face_count, 0)

    def test_empty_mesh(self) -> None:
        self.assertTrue(read_ply(ply_ascii(mesh([])), unit="mm").is_empty)
        self.assertTrue(read_ply(ply_binary(mesh([])), unit="mm").is_empty)

    def test_unsupported(self) -> None:
        big = ply_ascii(cube()).replace(b"format ascii", b"format binary_big_endian")
        self.assertEqual(code_of(big), Code.UNSUPPORTED_VARIANT)
        listed = ply_ascii(cube()).replace(b"property float z", b"property float z\nproperty list uchar int w")
        self.assertEqual(code_of(listed), Code.UNSUPPORTED_VARIANT)
        self.assertEqual(code_of(ply_ascii(cube()).replace(b"ascii 1.0", b"ebcdic 1.0")), Code.MALFORMED_DATA)

    def test_malformed_headers(self) -> None:
        good = ply_ascii(tetrahedron())
        for name, data in {
            "no magic": b"plx\n" + good[4:],
            "unknown header line": good.replace(b"element vertex", b"colour red\nelement vertex", 1),
            "bad version": good.replace(b"1.0", b"2.0", 1),
            "no format": good.replace(b"format ascii 1.0\n", b""),
            "bad type": good.replace(b"float x", b"quad x", 1),
            "negative count": good.replace(b"element vertex 4", b"element vertex -4"),
            "text count": good.replace(b"element vertex 4", b"element vertex four"),
            "float list index": good.replace(b"uchar int", b"uchar float"),
            "duplicate element": good.replace(b"element face", b"element vertex", 1),
            "no x": good.replace(b"property float x", b"property float q", 1),
            "no vertex element": b"ply\nformat ascii 1.0\nend_header\n",
            "no list property": good.replace(b"property list uchar int vertex_indices", b"property int vertex_indices"),
            "end_header glued": good.replace(b"end_header\n", b"end_header 1\n"),
            "property before element": b"ply\nformat ascii 1.0\nproperty float x\nend_header\n",
        }.items():
            with self.subTest(name):
                self.assertEqual(code_of(data), Code.MALFORMED_DATA)

    def test_header_without_end_is_truncated(self) -> None:
        self.assertEqual(code_of(b"ply\nformat ascii 1.0\nelement vertex 3\n"), Code.TRUNCATED_DATA)
        self.assertEqual(code_of(b"ply\n" + b"comment " + b"x" * 70_000 + b"\n"), Code.MALFORMED_DATA)

    def test_malformed_bodies(self) -> None:
        for name, data in {
            "bad float": ascii_ply("0 0 0\n1 0 0\n0 x 0\n", "3 0 1 2\n", 3, 1),
            "short vertex row": ascii_ply("0 0 0\n1 0\n0 1 0\n", "3 0 1 2\n", 3, 1),
            "long vertex row": ascii_ply("0 0 0\n1 0 0 4\n0 1 0\n", "3 0 1 2\n", 3, 1),
            "face too short": ascii_ply(TRI, "3 0 1\n", 3, 1),
            "face length lies": ascii_ply(TRI, "4 0 1 2\n", 3, 1),
            "two-index face": ascii_ply(TRI, "2 0 1\n", 3, 1),
            "negative list length": ascii_ply(TRI, "-3 0 1 2\n", 3, 1),
            "uchar out of range": ascii_ply(TRI, "300 0 1 2\n", 3, 1),
        }.items():
            with self.subTest(name):
                self.assertEqual(code_of(data), Code.MALFORMED_DATA)

    def test_invalid_indices_and_degenerate_faces(self) -> None:
        self.assertEqual(code_of(ascii_ply(TRI, "3 0 1 3\n", 3, 1)), Code.INVALID_INDEX)
        self.assertEqual(code_of(ascii_ply(TRI, "3 0 1 -1\n", 3, 1)), Code.INVALID_INDEX)
        self.assertEqual(code_of(ascii_ply(TRI, "3 0 1 1\n", 3, 1)), Code.DEGENERATE_FACE)

    def test_non_finite(self) -> None:
        for token in ("nan", "inf", "-inf", "1e999"):
            self.assertEqual(code_of(ascii_ply(f"0 0 0\n1 0 0\n0 {token} 0\n", "3 0 1 2\n", 3, 1)), Code.NON_FINITE_COORDINATE)
        data = ply_binary(tetrahedron())
        nan = struct.pack("<d", float("nan"))
        start = data.index(b"end_header\n") + len(b"end_header\n")
        self.assertEqual(code_of(data[:start] + nan + data[start + 8 :]), Code.NON_FINITE_COORDINATE)

    def test_truncated(self) -> None:
        for source in (ply_ascii(cube()), ply_binary(cube())):
            start = source.index(b"end_header\n") + 11
            for cut in range(start, len(source) - 1, max(1, (len(source) - start) // 9)):
                with self.subTest(cut=cut, size=len(source)):
                    self.assertIn(code_of(source[:cut]), (Code.TRUNCATED_DATA, Code.MALFORMED_DATA))
        self.assertEqual(code_of(ply_binary(cube())[:-1]), Code.TRUNCATED_DATA)
        self.assertEqual(code_of(ply_ascii(cube())[:-8].rsplit(b"\n", 3)[0] + b"\n"), Code.TRUNCATED_DATA)

    def test_declared_counts_are_checked_before_allocation(self) -> None:
        huge = ply_binary(tetrahedron()).replace(b"element vertex 4", b"element vertex 99999999")
        self.assertEqual(code_of(huge), Code.TOO_MANY_VERTICES)
        limits = MeshReadLimits(max_vertices=100_000_000, max_faces=100_000_000)
        self.assertEqual(code_of(huge, limits=limits), Code.TRUNCATED_DATA)
        hugef = ply_binary(tetrahedron()).replace(b"element face 4", b"element face 99999999")
        self.assertEqual(code_of(hugef), Code.TOO_MANY_FACES)
        self.assertEqual(code_of(hugef, limits=limits), Code.TRUNCATED_DATA)
        skipped = ply_binary(tetrahedron()).replace(b"end_header", b"element edge 4000000000\nproperty int a\nend_header")
        self.assertEqual(code_of(skipped), Code.TRUNCATED_DATA)

    def test_limits(self) -> None:
        data = ply_ascii(cube())
        self.assertEqual(code_of(data, limits=MeshReadLimits(max_input_bytes=20)), Code.INPUT_TOO_LARGE)
        self.assertEqual(code_of(data, limits=MeshReadLimits(max_vertices=7)), Code.TOO_MANY_VERTICES)
        self.assertEqual(code_of(data, limits=MeshReadLimits(max_faces=11)), Code.TOO_MANY_FACES)
        quad = ascii_ply("0 0 0\n1 0 0\n1 1 0\n0 1 0\n", "4 0 1 2 3\n", 4, 1)
        self.assertEqual(code_of(quad, limits=MeshReadLimits(max_polygon_vertices=3)), Code.POLYGON_TOO_LARGE)
        self.assertEqual(code_of(quad, limits=MeshReadLimits(max_faces=1)), Code.TOO_MANY_FACES)

    def test_binary_polygon_limit_is_checked_before_reading_items(self) -> None:
        header = b"ply\nformat binary_little_endian 1.0\nelement vertex 3\nproperty float x\nproperty float y\nproperty float z\nelement face 1\nproperty list uint uint vertex_indices\nend_header\n"
        body = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0) + struct.pack("<I", 0xFFFFFFFF)
        self.assertEqual(code_of(header + body), Code.POLYGON_TOO_LARGE)

    def test_empty_unit_types(self) -> None:
        self.assertEqual(code_of(b""), Code.EMPTY_INPUT)
        self.assertEqual(code_of(ply_ascii(cube()), unit="x"), Code.INVALID_UNIT)
        with self.assertRaises(TypeError):
            read_ply("ply", unit="mm")  # type: ignore[arg-type]

    def test_error_messages_hold_no_input(self) -> None:
        with self.assertRaises(MeshReadError) as caught:
            read_ply(b"ply\nformat SECRETFORMAT 1.0\nend_header\n", unit="mm")
        self.assertNotIn("SECRET", str(caught.exception))

    def test_large_mesh_performance(self) -> None:
        sphere = tessellate_sphere(1.0, TessellationSettings(sphere_rings=200, sphere_sectors=400))
        self.assertEqual(read_ply(ply_binary(sphere), unit="mm"), sphere)
        small = tessellate_sphere(1.0, TessellationSettings(sphere_rings=60, sphere_sectors=120))
        self.assertEqual(read_ply(ply_ascii(small), unit="mm"), small)
        self.assertGreater(mesh_signed_volume(small), 0)


if __name__ == "__main__":
    unittest.main()
