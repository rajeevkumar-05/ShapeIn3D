"""Refusals, limits, sink failures and malformed input of the mesh exporters."""

import unittest
from unittest import mock

from geometry_samples import TETRA_FACES, TETRA_VERTICES, mesh
from shapein3d.contracts import ExportFormat, LengthUnit
from shapein3d.core.exceptions import ExportError
from shapein3d.exporters import (
    ExportLimits,
    ExportOptions,
    ExportSink,
    MeshExportError,
    MeshExportErrorCode as Code,
    export_mesh,
    export_mesh_to_sink,
)
from shapein3d.exporters import export as export_module
from shapein3d.exporters.glb import parse_glb
from shapein3d.exporters.errors import _MESSAGES

TETRA = mesh(TETRA_VERTICES, TETRA_FACES)
ALL = ("STL", "OBJ", "PLY", "GLB")


class Collector:
    def __init__(self) -> None:
        self.writes: list[bytes] = []

    def write(self, data: bytes) -> None:
        self.writes.append(data)


class Failing:
    def write(self, data: bytes) -> None:
        raise OSError("disk /secret/path is full")


def code_of(call) -> Code:  # type: ignore[no-untyped-def]
    with unittest.TestCase().assertRaises(MeshExportError) as caught:
        call()
    return caught.exception.code


class ErrorContractTests(unittest.TestCase):
    def test_every_code_has_a_fixed_message_and_is_an_export_error(self) -> None:
        self.assertEqual(set(_MESSAGES), set(Code))
        for code in Code:
            error = MeshExportError(code)
            self.assertIsInstance(error, ExportError)
            self.assertEqual(str(error), _MESSAGES[code])
            self.assertEqual(error.code, code)

    def test_errors_can_be_pickled(self) -> None:
        import pickle

        error = pickle.loads(pickle.dumps(MeshExportError(Code.SINK_FAILED)))
        self.assertEqual(error.code, Code.SINK_FAILED)


class RefusalTests(unittest.TestCase):
    def test_wrong_types(self) -> None:
        with self.assertRaises(TypeError):
            export_mesh("mesh", "STL")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            export_mesh(TETRA, "STL", options={})  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            export_mesh(TETRA, "STL", limits=3)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            export_mesh_to_sink(TETRA, "STL", object())  # type: ignore[arg-type]

    def test_unsupported_formats(self) -> None:
        for fmt in (ExportFormat.STEP, "FBX", None):
            with self.subTest(fmt=fmt):
                self.assertEqual(code_of(lambda: export_mesh(TETRA, fmt)), Code.UNSUPPORTED_FORMAT)  # type: ignore[arg-type]

    def test_glb_accepts_only_metres_as_a_unit_option(self) -> None:
        self.assertEqual(code_of(lambda: export_mesh(TETRA, "GLB", options=ExportOptions(unit=LengthUnit.CM))), Code.INVALID_UNIT)
        export_mesh(TETRA, "GLB", options=ExportOptions(unit=LengthUnit.M))

    def test_empty_meshes_are_refused_unless_allowed(self) -> None:
        for empty in (mesh([], []), mesh(TETRA_VERTICES, [])):
            for fmt in ALL:
                with self.subTest(fmt=fmt, vertices=len(empty.vertices)):
                    self.assertEqual(code_of(lambda: export_mesh(empty, fmt)), Code.EMPTY_MESH)
                    out = export_mesh(empty, fmt, options=ExportOptions(allow_empty=True))
                    self.assertEqual(out.result.face_count, 0)
                    self.assertTrue(out.result.verified)

    def test_invalid_meshes_are_refused_unless_allowed(self) -> None:
        degenerate = mesh([(0, 0, 0), (1, 0, 0), (2, 0, 0)], [(0, 1, 2)])
        duplicate = mesh(TETRA_VERTICES, TETRA_FACES + ((0, 2, 1),))
        for bad in (degenerate, duplicate):
            for fmt in ALL:
                with self.subTest(fmt=fmt):
                    self.assertEqual(code_of(lambda: export_mesh(bad, fmt)), Code.INVALID_MESH)
        # A degenerate triangle has zero area; OBJ, PLY and ASCII STL keep it, so it can be exported on request.
        out = export_mesh(degenerate, "OBJ", options=ExportOptions(allow_invalid=True))
        self.assertEqual(out.result.face_count, 1)

    def test_a_coordinate_beyond_float32_is_out_of_range(self) -> None:
        huge = mesh([(0, 0, 0), (1e300, 0, 0), (0, 1e300, 0)], [(0, 1, 2)])
        self.assertEqual(code_of(lambda: export_mesh(huge, "STL")), Code.VALUE_OUT_OF_RANGE)
        self.assertEqual(code_of(lambda: export_mesh(huge, "GLB")), Code.VALUE_OUT_OF_RANGE)
        export_mesh(huge, "OBJ")
        export_mesh(huge, "PLY")

    def test_a_unit_conversion_out_of_range_is_reported(self) -> None:
        huge = mesh([(0, 0, 0), (1.7e308, 0, 0), (0, 1, 0)], [(0, 1, 2)], unit="ft")
        self.assertEqual(code_of(lambda: export_mesh(huge, "OBJ", options=ExportOptions(unit=LengthUnit.MM))), Code.VALUE_OUT_OF_RANGE)

    def test_points_that_collapse_in_float32_fail_verification(self) -> None:
        close = mesh([(0, 0, 0), (1, 0, 0), (1 + 1e-12, 0, 0), (0, 1, 0)], [(0, 1, 3), (1, 2, 3)])
        self.assertEqual(code_of(lambda: export_mesh(close, "STL")), Code.VERIFICATION_FAILED)
        # Verification is the guard. Without it the lossy bytes would be returned; text keeps them apart.
        self.assertTrue(export_mesh(close, "STL", options=ExportOptions(ascii=True)).result.verified)


class LimitTests(unittest.TestCase):
    def test_counts(self) -> None:
        self.assertEqual(code_of(lambda: export_mesh(TETRA, "OBJ", limits=ExportLimits(max_vertices=3))), Code.TOO_MANY_VERTICES)
        self.assertEqual(code_of(lambda: export_mesh(TETRA, "OBJ", limits=ExportLimits(max_faces=3))), Code.TOO_MANY_FACES)
        export_mesh(TETRA, "OBJ", limits=ExportLimits(max_vertices=4, max_faces=4))

    def test_output_size_is_checked_before_building_binary_output(self) -> None:
        for fmt, size in (("STL", 84 + 200), ("PLY", 350)):
            with self.subTest(fmt=fmt):
                export_mesh(TETRA, fmt, limits=ExportLimits(max_output_bytes=size))
                with mock.patch.object(export_module, "_verify", side_effect=AssertionError("built too late")):
                    self.assertEqual(
                        code_of(lambda: export_mesh(TETRA, fmt, limits=ExportLimits(max_output_bytes=size - 1))),
                        Code.OUTPUT_TOO_LARGE,
                    )

    def test_text_and_glb_size_limits(self) -> None:
        for fmt in ("OBJ", "GLB"):
            self.assertEqual(
                code_of(lambda: export_mesh(TETRA, fmt, limits=ExportLimits(max_output_bytes=100))), Code.OUTPUT_TOO_LARGE
            )
        ascii = ExportOptions(ascii=True)
        self.assertEqual(
            code_of(lambda: export_mesh(TETRA, "STL", options=ascii, limits=ExportLimits(max_output_bytes=658))),
            Code.OUTPUT_TOO_LARGE,
        )
        export_mesh(TETRA, "STL", options=ascii, limits=ExportLimits(max_output_bytes=659))

    def test_limit_values_are_validated(self) -> None:
        for kwargs in ({"max_vertices": -1}, {"max_output_bytes": 0}, {"max_faces": 1.5}, {"max_faces": 10**9}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                ExportLimits(**kwargs)


class SinkTests(unittest.TestCase):
    def test_the_sink_gets_the_bytes_once_and_the_result_is_returned(self) -> None:
        sink = Collector()
        self.assertIsInstance(sink, ExportSink)
        result = export_mesh_to_sink(TETRA, "OBJ", sink)
        self.assertEqual(sink.writes, [export_mesh(TETRA, "OBJ").data])
        self.assertEqual(result, export_mesh(TETRA, "OBJ").result)

    def test_a_failing_sink_gives_a_fixed_error_without_its_message(self) -> None:
        with self.assertRaises(MeshExportError) as caught:
            export_mesh_to_sink(TETRA, "STL", Failing())
        self.assertEqual(caught.exception.code, Code.SINK_FAILED)
        self.assertEqual(str(caught.exception), _MESSAGES[Code.SINK_FAILED])
        self.assertNotIn("secret", str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        self.assertTrue(caught.exception.__suppress_context__)

    def test_the_sink_is_not_called_when_a_check_fails(self) -> None:
        sink = Collector()
        for call in (
            lambda: export_mesh_to_sink(mesh([], []), "STL", sink),
            lambda: export_mesh_to_sink(TETRA, "STEP", sink),  # type: ignore[arg-type]
            lambda: export_mesh_to_sink(TETRA, "OBJ", sink, limits=ExportLimits(max_faces=1)),
        ):
            with self.assertRaises(MeshExportError):
                call()
        self.assertEqual(sink.writes, [])

    def test_an_object_without_write_is_a_type_error(self) -> None:
        with self.assertRaises(TypeError):
            export_mesh_to_sink(TETRA, "OBJ", lambda data: None)  # type: ignore[arg-type]


class MalformedGlbTests(unittest.TestCase):
    def test_the_verification_parser_rejects_damaged_output(self) -> None:
        good = export_mesh(TETRA, "GLB").data
        parse_glb(good)
        for name, data in {
            "empty": b"",
            "magic": b"xxxx" + good[4:],
            "truncated": good[:-4],
            "length": good + b"\0\0\0\0",
            "json": good[:20] + b"{" * 8 + good[28:],
        }.items():
            with self.subTest(name=name):
                self.assertEqual(code_of(lambda: parse_glb(data)), Code.VERIFICATION_FAILED)

    def test_verification_can_be_turned_off(self) -> None:
        out = export_mesh(TETRA, "OBJ", options=ExportOptions(verify=False))
        self.assertFalse(out.result.verified)
        with mock.patch.object(export_module, "_verify", side_effect=AssertionError("must not run")):
            export_mesh(TETRA, "OBJ", options=ExportOptions(verify=False))

    def test_a_verification_mismatch_is_reported(self) -> None:
        real = export_module.read_mesh

        def shifted(data, **kwargs):  # type: ignore[no-untyped-def]
            back = real(data, **kwargs)
            return mesh([(v.x + 1, v.y, v.z) for v in back.vertices], [f.indices for f in back.faces])

        with mock.patch.object(export_module, "read_mesh", shifted):
            self.assertEqual(code_of(lambda: export_mesh(TETRA, "OBJ")), Code.VERIFICATION_FAILED)


if __name__ == "__main__":
    unittest.main()
