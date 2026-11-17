"""Mutated and hostile input to the readers, and invalid transforms (edge cases for the geometry layer)."""

import random
import time
import unittest

from geometry_format_samples import obj_text, ply_ascii, ply_binary, stl_ascii, stl_binary
from geometry_samples import cube, tetrahedron
from pydantic import ValidationError
from shapein3d.contracts import Transform3D
from shapein3d.geometry import (
    DeterministicTransformKernel,
    Mesh3D,
    MeshFileFormat,
    MeshReadError,
    MeshReadErrorCode,
    MeshReadLimits,
    MeshTransformRequest,
    apply_mesh_transform,
    read_mesh,
)

SAMPLES = {
    MeshFileFormat.STL: (stl_binary(cube()), stl_ascii(cube())),
    MeshFileFormat.OBJ: (obj_text(cube()),),
    MeshFileFormat.PLY: (ply_ascii(cube()), ply_binary(cube())),
}
SMALL = MeshReadLimits(max_input_bytes=100_000, max_vertices=1000, max_faces=1000, max_polygon_vertices=16)


class FuzzTests(unittest.TestCase):
    def test_mutations_only_raise_mesh_read_error_or_return_a_mesh(self) -> None:
        rng = random.Random(20240607)
        for fmt, samples in SAMPLES.items():
            for sample in samples:
                for _ in range(400):
                    data = bytearray(sample)
                    for _ in range(rng.randint(1, 4)):
                        kind = rng.randrange(3)
                        at = rng.randrange(len(data))
                        if kind == 0:
                            data[at] = rng.randrange(256)
                        elif kind == 1:
                            del data[at : at + rng.randint(1, 20)]
                        else:
                            data[at:at] = bytes(rng.randrange(256) for _ in range(rng.randint(1, 8)))
                    if not data:
                        continue
                    try:
                        result = read_mesh(bytes(data), format=fmt, unit="mm", limits=SMALL)
                    except MeshReadError as error:
                        self.assertIsInstance(error.code, MeshReadErrorCode)
                        self.assertEqual(len(error.args), 1)
                    else:
                        self.assertIsInstance(result, Mesh3D)

    def test_every_prefix_of_every_sample_is_handled(self) -> None:
        for fmt, samples in SAMPLES.items():
            for sample in samples:
                for cut in range(0, len(sample), 7):
                    try:
                        read_mesh(sample[:cut], format=fmt, unit="mm", limits=SMALL)
                    except MeshReadError:
                        pass

    def test_propertyless_binary_ply_element_is_bounded(self) -> None:
        sample = ply_binary(cube())
        marker = b"end_header\n"
        head, body = sample.split(marker, 1)
        junk = b"element junk 999999999999999\n"
        for text in (head + junk + marker + body, head.replace(b"element face", junk + b"element face") + marker + body):
            start = time.monotonic()
            mesh = read_mesh(text, format=MeshFileFormat.PLY, unit="mm", limits=MeshReadLimits())
            self.assertLess(time.monotonic() - start, 2.0)
            self.assertEqual(mesh.face_count, cube().face_count)

    def test_random_bytes_and_wrong_format(self) -> None:
        rng = random.Random(1)
        for fmt in (MeshFileFormat.STL, MeshFileFormat.PLY):  # OBJ ignores lines it does not know
            for size in (1, 5, 84, 1000):
                with self.assertRaises(MeshReadError):
                    read_mesh(bytes(rng.randrange(256) for _ in range(size)) + b"\xff", format=fmt, unit="mm", limits=SMALL)
        with self.assertRaises(MeshReadError):
            read_mesh(obj_text(cube()), format=MeshFileFormat.PLY, unit="mm")

    def test_codes_are_stable_values(self) -> None:
        self.assertEqual(
            sorted(code.value for code in MeshReadErrorCode),
            sorted([
                "invalid_unit", "empty_input", "input_too_large", "truncated_data", "malformed_data",
                "unsupported_variant", "too_many_vertices", "too_many_faces", "polygon_too_large",
                "non_finite_coordinate", "invalid_index", "degenerate_face",
            ]),
        )  # fmt: skip

    def test_error_is_picklable_and_fixed_text(self) -> None:
        import pickle

        for code in MeshReadErrorCode:
            error = MeshReadError(code)
            again = pickle.loads(pickle.dumps(error))
            self.assertEqual((again.code, str(again)), (code, str(error)))
            self.assertTrue(str(error).endswith("."))

    def test_limits_are_validated(self) -> None:
        for bad in ({"max_input_bytes": 0}, {"max_faces": -1}, {"max_polygon_vertices": 2}, {"max_vertices": 10**12}):
            with self.assertRaises(ValidationError):
                MeshReadLimits(**bad)


class InvalidTransformTests(unittest.TestCase):
    def test_invalid_transforms_cannot_be_constructed(self) -> None:
        rows = [[1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, 1.0, 0], [0, 0, 0, 1.0]]
        singular = [row[:] for row in rows]
        singular[2][2] = 0.0
        nan = [row[:] for row in rows]
        nan[0][3] = float("nan")
        projective = [row[:] for row in rows]
        projective[3][0] = 0.5
        for name, matrix in {"singular": singular, "nan": nan, "projective": projective}.items():
            with self.subTest(name), self.assertRaises(ValueError):
                Transform3D(matrix=matrix)
        with self.assertRaises(ValueError):
            Transform3D.from_scale(0, 1, 1)

    def test_transform_overflow_and_empty_inputs_are_handled(self) -> None:
        kernel = DeterministicTransformKernel()
        self.assertEqual(apply_mesh_transform(kernel, MeshTransformRequest(mesh=tetrahedron(), transform=Transform3D.identity())), tetrahedron())
        self.assertTrue(apply_mesh_transform(kernel, MeshTransformRequest(mesh=Mesh3D(vertices=(), faces=(), unit="mm", coordinate_convention="shapein3d_rh_z_up_v1"), transform=Transform3D.from_scale(2, 2, 2))).is_empty)


if __name__ == "__main__":
    unittest.main()
