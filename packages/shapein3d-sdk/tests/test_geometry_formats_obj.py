"""The OBJ reader."""

import unittest

from geometry_format_samples import obj_text
from geometry_samples import cube, mesh, tetrahedron
from shapein3d.contracts import LengthUnit
from shapein3d.geometry import (
    MeshReadError,
    MeshReadErrorCode,
    MeshReadLimits,
    TessellationSettings,
    mesh_signed_volume,
    read_obj,
    tessellate_sphere,
)

Code = MeshReadErrorCode
SQUARE = b"v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n"


def code_of(data: bytes, **kwargs) -> Code:  # type: ignore[no-untyped-def]
    kwargs.setdefault("unit", "mm")
    with unittest.TestCase().assertRaises(MeshReadError) as caught:
        read_obj(data, **kwargs)
    return caught.exception.code


class ReadObjTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        for source in (tetrahedron(), cube()):
            self.assertEqual(read_obj(obj_text(source), unit="mm"), source)
        got = read_obj(obj_text(cube()), unit=LengthUnit.IN)
        self.assertEqual(got.unit, LengthUnit.IN)
        self.assertEqual(mesh_signed_volume(got), 1.0)

    def test_quad_is_fan_triangulated_keeping_winding(self) -> None:
        got = read_obj(SQUARE + b"f 1 2 3 4\n", unit="mm")
        self.assertEqual([f.indices for f in got.faces], [(0, 1, 2), (0, 2, 3)])

    def test_polygon_fan(self) -> None:
        pentagon = b"v 0 0 0\nv 2 0 0\nv 3 1 0\nv 1 2 0\nv -1 1 0\nf 1 2 3 4 5\n"
        self.assertEqual([f.indices for f in read_obj(pentagon, unit="mm").faces], [(0, 1, 2), (0, 2, 3), (0, 3, 4)])

    def test_negative_indices_are_relative_to_the_vertices_so_far(self) -> None:
        got = read_obj(SQUARE + b"f -4 -3 -2\nv 5 5 5\nf -1 -2 -3\n", unit="mm")
        self.assertEqual([f.indices for f in got.faces], [(0, 1, 2), (4, 3, 2)])

    def test_slash_forms_and_other_directives(self) -> None:
        text = (
            b"# comment\nmtllib a.mtl\no part\ng g1\ns off\nvt 0 0\nvn 0 0 1\nusemtl m\n"
            + SQUARE + b"v 9 9 9 1.0\nv 8 8 8 0.5 0.5 0.5\nl 1 2\np 1\n"
            + b"f 1/1/1 2/2/1 3/3/1\nf 1//1 3//1 4//1\n"
        )
        got = read_obj(text, unit="mm")
        self.assertEqual((got.vertex_count, got.face_count), (6, 2))
        self.assertEqual(got.vertices[4].x, 9.0)

    def test_crlf_and_no_trailing_newline(self) -> None:
        got = read_obj(b"v 0 0 0\r\nv 1 0 0\r\nv 0 1 0\r\nf 1 2 3", unit="mm")
        self.assertEqual(got.face_count, 1)

    def test_vertices_only_and_comment_only(self) -> None:
        self.assertEqual(read_obj(b"v 1 2 3\n", unit="mm").face_count, 0)
        self.assertTrue(read_obj(b"# nothing\n", unit="mm").is_empty)

    def test_scientific_notation(self) -> None:
        got = read_obj(b"v 1e-3 -2.5E+2 .5\nv 1. 0 0\nv 0 1 0\nf 1 2 3\n", unit="mm")
        self.assertEqual((got.vertices[0].x, got.vertices[0].y, got.vertices[0].z), (0.001, -250.0, 0.5))

    def test_invalid_indices(self) -> None:
        for face in (b"f 0 1 2", b"f 1 2 4", b"f -4 1 2", b"f 1 2 99999999999999", b"f -1 -2 -9"):
            with self.subTest(face):
                self.assertEqual(code_of(b"v 0 0 0\nv 1 0 0\nv 0 1 0\n" + face + b"\n"), Code.INVALID_INDEX)
        self.assertEqual(code_of(b"v 0 0 0\nf 1 1 " + b"9" * 20 + b"\n"), Code.MALFORMED_DATA)

    def test_malformed(self) -> None:
        base = b"v 0 0 0\nv 1 0 0\nv 0 1 0\n"
        for name, data in {
            "vertex with two numbers": b"v 1 2\n",
            "vertex text": b"v 1 2 x\n",
            "face with two vertices": base + b"f 1 2\n",
            "face with text": base + b"f 1 2 a\n",
            "empty index": base + b"f 1 2 /1\n",
            "float index": base + b"f 1 2 3.0\n",
            "underscore": b"v 1_0 0 0\n",
        }.items():
            with self.subTest(name):
                self.assertEqual(code_of(data), Code.MALFORMED_DATA)

    def test_non_finite(self) -> None:
        for token in (b"nan", b"inf", b"-inf", b"1e999", b"Infinity"):
            self.assertEqual(code_of(b"v " + token + b" 0 0\n"), Code.NON_FINITE_COORDINATE, token)

    def test_degenerate_face(self) -> None:
        base = b"v 0 0 0\nv 1 0 0\nv 0 1 0\n"
        self.assertEqual(code_of(base + b"f 1 1 2\n"), Code.DEGENERATE_FACE)
        self.assertEqual(code_of(base + b"f 1 2 -3\n"), Code.DEGENERATE_FACE)

    def test_zero_area_triangle_with_distinct_indices_is_read(self) -> None:
        self.assertEqual(read_obj(b"v 0 0 0\nv 1 0 0\nv 2 0 0\nf 1 2 3\n", unit="mm").face_count, 1)

    def test_limits(self) -> None:
        data = obj_text(cube())
        self.assertEqual(code_of(data, limits=MeshReadLimits(max_input_bytes=10)), Code.INPUT_TOO_LARGE)
        self.assertEqual(code_of(data, limits=MeshReadLimits(max_vertices=7)), Code.TOO_MANY_VERTICES)
        self.assertEqual(code_of(data, limits=MeshReadLimits(max_faces=11)), Code.TOO_MANY_FACES)
        self.assertEqual(code_of(SQUARE + b"f 1 2 3 4\n", limits=MeshReadLimits(max_faces=1)), Code.TOO_MANY_FACES)
        self.assertEqual(code_of(SQUARE + b"f 1 2 3 4\n", limits=MeshReadLimits(max_polygon_vertices=3)), Code.POLYGON_TOO_LARGE)
        self.assertEqual(read_obj(data, unit="mm", limits=MeshReadLimits(max_vertices=8, max_faces=12)).face_count, 12)

    def test_huge_polygon_is_rejected_by_token_count_not_allocation(self) -> None:
        line = b"f " + b" ".join(b"1" for _ in range(100_000)) + b"\n"
        self.assertEqual(code_of(b"v 0 0 0\n" + line), Code.POLYGON_TOO_LARGE)

    def test_empty_unit_and_types(self) -> None:
        self.assertEqual(code_of(b""), Code.EMPTY_INPUT)
        self.assertEqual(code_of(SQUARE, unit="x"), Code.INVALID_UNIT)
        with self.assertRaises(TypeError):
            read_obj("v 0 0 0", unit="mm")  # type: ignore[arg-type]

    def test_error_messages_hold_no_input(self) -> None:
        with self.assertRaises(MeshReadError) as caught:
            read_obj(b"v SECRET 0 0\n", unit="mm")
        self.assertNotIn("SECRET", str(caught.exception))

    def test_large_mesh_performance(self) -> None:
        sphere = tessellate_sphere(1.0, TessellationSettings(sphere_rings=200, sphere_sectors=400))
        got = read_obj(obj_text(sphere), unit="mm")
        self.assertEqual(got, sphere)


if __name__ == "__main__":
    unittest.main()
