"""Tests for TriangleFace and Mesh3D: structural validation, bounds, serialization and metadata."""

import json
import math
import random
import unittest
from uuid import uuid4

from pydantic import ValidationError

from geometry_samples import CONVENTION, F, V, cube, face_normal, icosphere, mesh, signed_volume, tetrahedron, translated
from shapein3d.contracts import (
    BoundingBox3D,
    GeometryMetadata,
    GeometryRef,
    GeometryRepresentation,
    LengthUnit,
    Vector3D,
)
from shapein3d.geometry import COORDINATE_CONVENTION, Mesh3D, MeshVertex, TriangleFace


class TriangleFaceTests(unittest.TestCase):
    def test_valid_face(self) -> None:
        face = F(0, 1, 2)
        self.assertEqual(face.indices, (0, 1, 2))
        self.assertEqual((face.v0, face.v1, face.v2), (0, 1, 2))

    def test_field_order_and_serialization(self) -> None:
        self.assertEqual(list(TriangleFace.model_fields), ["v0", "v1", "v2"])
        self.assertEqual(F(3, 1, 2).model_dump_json(), '{"v0":3,"v1":1,"v2":2}')
        self.assertEqual(TriangleFace.model_validate_json('{"v0":3,"v1":1,"v2":2}'), F(3, 1, 2))

    def test_negative_indices_are_rejected(self) -> None:
        for args in ((-1, 1, 2), (0, -1, 2), (0, 1, -5)):
            with self.subTest(args=args):
                with self.assertRaises(ValidationError):
                    F(*args)

    def test_booleans_are_rejected_even_though_they_are_ints(self) -> None:
        for bad in (True, False):
            for field in ("v0", "v1", "v2"):
                values = {"v0": 5, "v1": 6, "v2": 7, field: bad}
                with self.subTest(field=field, bad=bad):
                    with self.assertRaises(ValidationError):
                        TriangleFace(**values)

    def test_other_non_integers_are_rejected(self) -> None:
        for bad in (1.0, 1.5, "1", None, [1], b"1", math.nan, 1j):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    TriangleFace(v0=bad, v1=5, v2=6)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            TriangleFace.model_validate_json('{"v0":1.0,"v1":2,"v2":3}')

    def test_repeated_indices_are_rejected_in_every_position(self) -> None:
        for args in ((1, 1, 2), (1, 2, 1), (2, 1, 1), (4, 4, 4)):
            with self.subTest(args=args):
                with self.assertRaisesRegex(ValidationError, "distinct"):
                    F(*args)

    def test_missing_and_unknown_fields_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            TriangleFace(v0=0, v1=1)  # type: ignore[call-arg]
        with self.assertRaises(ValidationError):
            TriangleFace(v0=0, v1=1, v2=2, v3=3)  # type: ignore[call-arg]

    def test_flipped_reverses_the_winding_and_is_an_involution(self) -> None:
        face = F(0, 1, 2)
        self.assertEqual(face.flipped(), F(0, 2, 1))
        self.assertEqual(face.flipped().flipped(), face)
        self.assertNotEqual(face.flipped(), face)

    def test_is_frozen_and_hashable(self) -> None:
        face = F(0, 1, 2)
        with self.assertRaises(ValidationError):
            face.v0 = 5  # type: ignore[misc]
        self.assertEqual(len({face, F(0, 1, 2), F(0, 2, 1)}), 2)

    def test_very_large_indices_are_valid_faces(self) -> None:
        self.assertEqual(F(10**12, 10**12 + 1, 10**12 + 2).indices[0], 10**12)


class MeshConstructionTests(unittest.TestCase):
    def test_a_valid_tetrahedron(self) -> None:
        m = tetrahedron()
        self.assertEqual((m.vertex_count, m.face_count), (4, 4))
        self.assertIs(m.unit, LengthUnit.MM)
        self.assertEqual(m.coordinate_convention, CONVENTION)
        self.assertFalse(m.is_empty)

    def test_multiple_triangles_and_shared_vertices(self) -> None:
        m = mesh([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [(0, 1, 2), (0, 2, 3)])
        self.assertEqual(m.face_count, 2)
        self.assertEqual(m.faces[1].indices, (0, 2, 3))

    def test_the_vertex_alias_is_the_vector_type(self) -> None:
        self.assertIs(MeshVertex, Vector3D)
        self.assertIsInstance(tetrahedron().vertices[0], MeshVertex)

    def test_an_empty_mesh_is_valid(self) -> None:
        m = mesh([])
        self.assertTrue(m.is_empty)
        self.assertEqual((m.vertex_count, m.face_count), (0, 0))
        self.assertIsNone(m.bounds)

    def test_a_single_vertex_is_valid(self) -> None:
        m = mesh([(1, 2, 3)])
        self.assertFalse(m.is_empty)
        self.assertEqual(m.face_count, 0)
        self.assertEqual(m.bounds, BoundingBox3D(min_corner=V(1, 2, 3), max_corner=V(1, 2, 3), unit="mm"))

    def test_faces_are_optional_and_default_to_empty(self) -> None:
        m = Mesh3D(vertices=(V(0, 0, 0),), unit="mm", coordinate_convention=CONVENTION)
        self.assertEqual(m.faces, ())

    def test_faces_without_vertices_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValidationError, "has 0 vertices"):
            mesh([], [(0, 1, 2)])

    def test_negative_and_mixed_coordinates(self) -> None:
        m = mesh([(-5, -4, -3), (5, 4, 3), (-1, 0, 7)], [(0, 1, 2)])
        self.assertEqual(m.bounds, BoundingBox3D(min_corner=V(-5, -4, -3), max_corner=V(5, 4, 7), unit="mm"))

    def test_very_large_and_very_small_coordinates(self) -> None:
        big = 1.7976931348623157e308
        tiny = 5e-324
        m = mesh([(big, -big, 0), (tiny, tiny, tiny), (-tiny, 1e-300, 1e300)], [(0, 1, 2)])
        self.assertEqual(m.vertices[1].to_tuple(), (tiny, tiny, tiny))
        bounds = m.bounds
        assert bounds is not None
        self.assertEqual(bounds.min_corner.to_tuple(), (-tiny, -big, 0.0))
        self.assertEqual(bounds.max_corner.to_tuple(), (big, 1e-300, 1e300))
        self.assertEqual(Mesh3D.model_validate_json(m.model_dump_json()), m)

    def test_vertices_may_repeat_and_may_be_unused(self) -> None:
        mesh([(0, 0, 0), (0, 0, 0), (0, 0, 0)], [(0, 1, 2)])  # coincident vertices are allowed
        mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (9, 9, 9)], [(0, 1, 2)])  # an unused vertex is allowed

    def test_vertex_inputs_accept_dicts_and_lists(self) -> None:
        m = Mesh3D(
            vertices=[{"x": 0, "y": 0, "z": 0}, {"x": 1, "y": 0, "z": 0}, {"x": 0, "y": 1, "z": 0}],  # type: ignore[arg-type]
            faces=[{"v0": 0, "v1": 1, "v2": 2}],  # type: ignore[arg-type]
            unit="m",
            coordinate_convention=CONVENTION,
        )
        self.assertIsInstance(m.vertices, tuple)
        self.assertIsInstance(m.faces, tuple)
        self.assertIsInstance(m.vertices[0], Vector3D)


class IndexValidationTests(unittest.TestCase):
    def test_an_index_equal_to_the_vertex_count_is_invalid(self) -> None:
        with self.assertRaisesRegex(ValidationError, r"faces\[0\] refers to vertex 3, but the mesh has 3 vertices"):
            mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 3)])

    def test_the_highest_valid_index_is_accepted(self) -> None:
        mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])

    def test_any_position_and_any_face_can_be_out_of_range(self) -> None:
        verts = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)]
        for bad_face in ((0, 1, 4), (0, 4, 1), (4, 0, 1), (100, 200, 300)):
            with self.subTest(face=bad_face):
                with self.assertRaises(ValidationError):
                    mesh(verts, [(0, 1, 2), bad_face])
        with self.assertRaisesRegex(ValidationError, r"faces\[2\]"):
            mesh(verts, [(0, 1, 2), (1, 2, 3), (0, 3, 9)])

    def test_the_error_does_not_dump_the_whole_mesh(self) -> None:
        big = [(float(i), 0.0, 0.0) for i in range(500)]
        try:
            mesh(big, [(0, 1, 500)])
        except ValidationError as exc:
            self.assertLess(len(str(exc)), 2000)
        else:  # pragma: no cover
            self.fail("expected a ValidationError")

    def test_a_mesh_built_without_validation_is_caught_on_reuse(self) -> None:
        bad = Mesh3D.model_construct(
            vertices=(V(0, 0, 0),), faces=(F(0, 1, 2),), unit=LengthUnit.MM, coordinate_convention=CONVENTION
        )
        with self.assertRaises(ValidationError):
            Mesh3D.model_validate(bad)


class UnitAndConventionTests(unittest.TestCase):
    def test_the_unit_is_required_and_has_no_default(self) -> None:
        self.assertTrue(Mesh3D.model_fields["unit"].is_required())
        with self.assertRaises(ValidationError):
            Mesh3D(vertices=(), coordinate_convention=CONVENTION)  # type: ignore[call-arg]

    def test_invalid_units_are_rejected(self) -> None:
        for bad in ("yards", "MM", "", None, 1, True):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    Mesh3D(vertices=(), unit=bad, coordinate_convention=CONVENTION)  # type: ignore[arg-type]

    def test_every_length_unit_is_accepted_and_kept(self) -> None:
        for unit in LengthUnit:
            self.assertIs(tetrahedron(unit.value).unit, unit)

    def test_the_coordinate_convention_is_required(self) -> None:
        self.assertTrue(Mesh3D.model_fields["coordinate_convention"].is_required())
        with self.assertRaises(ValidationError):
            Mesh3D(vertices=(), unit="mm")  # type: ignore[call-arg]

    def test_invalid_conventions_are_rejected(self) -> None:
        for bad in ("y_up", "right_z_mm", "SHAPEIN3D_RH_Z_UP_V1", "shapein3d_rh_z_up_v2", "", None, 1):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    Mesh3D(vertices=(), unit="mm", coordinate_convention=bad)  # type: ignore[arg-type]

    def test_the_convention_matches_the_geometry_metadata_contract(self) -> None:
        self.assertEqual(COORDINATE_CONVENTION, CONVENTION)
        literal = GeometryMetadata.model_fields["coordinate_convention"].annotation
        self.assertEqual(literal.__args__, (COORDINATE_CONVENTION,))  # type: ignore[union-attr]
        self.assertEqual(Mesh3D.model_fields["coordinate_convention"].annotation.__args__, (COORDINATE_CONVENTION,))  # type: ignore[union-attr]

    def test_units_are_never_converted(self) -> None:
        m = mesh([(1000, 0, 0)], unit="m")
        self.assertEqual(m.vertices[0].x, 1000.0)
        bounds = m.bounds
        assert bounds is not None
        self.assertIs(bounds.unit, LengthUnit.M)


class NonFiniteAndTypeTests(unittest.TestCase):
    def test_non_finite_coordinates_are_rejected(self) -> None:
        for bad in (math.nan, math.inf, -math.inf):
            for axis in "xyz":
                with self.subTest(bad=bad, axis=axis):
                    with self.assertRaises(ValidationError):
                        Mesh3D(
                            vertices=({"x": 0, "y": 0, "z": 0, axis: bad},),  # type: ignore[arg-type,dict-item]
                            unit="mm",
                            coordinate_convention=CONVENTION,
                        )

    def test_non_finite_values_in_json_are_rejected(self) -> None:
        text = '{"vertices":[{"x":NaN,"y":0,"z":0}],"faces":[],"unit":"mm","coordinate_convention":"%s"}' % CONVENTION
        with self.assertRaises(ValidationError):
            Mesh3D.model_validate_json(text)

    def test_wrong_vertex_and_face_types_are_rejected(self) -> None:
        for vertices in (((0, 0, 0),), ("a",), (None,), (True,)):
            with self.subTest(vertices=vertices):
                with self.assertRaises(ValidationError):
                    Mesh3D(vertices=vertices, unit="mm", coordinate_convention=CONVENTION)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            Mesh3D(vertices=(V(0, 0, 0),) * 3, faces=((0, 1, 2),), unit="mm", coordinate_convention=CONVENTION)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            Mesh3D(vertices=V(0, 0, 0), unit="mm", coordinate_convention=CONVENTION)  # type: ignore[arg-type]

    def test_unknown_fields_are_rejected(self) -> None:
        for extra in ("bounds", "name", "path", "digest", "normals", "indices"):
            with self.subTest(extra=extra):
                with self.assertRaises(ValidationError):
                    Mesh3D(vertices=(), unit="mm", coordinate_convention=CONVENTION, **{extra: 1})  # type: ignore[arg-type]


class ImmutabilityTests(unittest.TestCase):
    def test_fields_cannot_be_reassigned(self) -> None:
        m = tetrahedron()
        for name, value in (("unit", LengthUnit.M), ("vertices", ()), ("faces", ())):
            with self.subTest(name=name):
                with self.assertRaises(ValidationError):
                    setattr(m, name, value)

    def test_collections_are_tuples_that_cannot_be_changed(self) -> None:
        m = tetrahedron()
        self.assertIsInstance(m.vertices, tuple)
        self.assertIsInstance(m.faces, tuple)
        with self.assertRaises(TypeError):
            m.vertices[0] = V(9, 9, 9)  # type: ignore[index]
        with self.assertRaises(AttributeError):
            m.faces.append(F(0, 1, 2))  # type: ignore[attr-defined]

    def test_changing_the_input_list_afterwards_does_not_change_the_mesh(self) -> None:
        vertices = [V(0, 0, 0), V(1, 0, 0), V(0, 1, 0)]
        faces = [F(0, 1, 2)]
        m = Mesh3D(vertices=vertices, faces=faces, unit="mm", coordinate_convention=CONVENTION)  # type: ignore[arg-type]
        vertices.append(V(5, 5, 5))
        faces.append(F(0, 1, 3))
        self.assertEqual((m.vertex_count, m.face_count), (3, 1))

    def test_vertices_and_faces_are_immutable_values(self) -> None:
        m = tetrahedron()
        with self.assertRaises(ValidationError):
            m.vertices[0].x = 3.0  # type: ignore[misc]
        with self.assertRaises(ValidationError):
            m.faces[0].v0 = 3  # type: ignore[misc]


class EqualityAndHashTests(unittest.TestCase):
    def test_equal_meshes_are_equal_and_hash_alike(self) -> None:
        a, b = tetrahedron(), tetrahedron()
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(len({a, b}), 1)

    def test_any_difference_makes_meshes_unequal(self) -> None:
        base = tetrahedron()
        self.assertNotEqual(base, tetrahedron("cm"))
        self.assertNotEqual(base, translated(base, 0, 0, 1))
        self.assertNotEqual(base, Mesh3D(vertices=base.vertices, faces=base.faces[:3], unit="mm", coordinate_convention=CONVENTION))
        reordered = Mesh3D(vertices=base.vertices, faces=base.faces[::-1], unit="mm", coordinate_convention=CONVENTION)
        self.assertNotEqual(base, reordered)  # face order is part of the value
        flipped = Mesh3D(vertices=base.vertices, faces=tuple(f.flipped() for f in base.faces), unit="mm", coordinate_convention=CONVENTION)
        self.assertNotEqual(base, flipped)

    def test_negative_zero_does_not_change_equality_or_serialization(self) -> None:
        a = mesh([(0.0, 0.0, 0.0)])
        b = mesh([(-0.0, -0.0, -0.0)])
        self.assertEqual(a, b)
        self.assertEqual(a.model_dump_json(), b.model_dump_json())


class WindingTests(unittest.TestCase):
    """The documented winding: counterclockwise seen from outside, so normals point outward."""

    def test_every_tetrahedron_face_normal_points_away_from_the_centre(self) -> None:
        m = tetrahedron()
        centre = (0.25, 0.25, 0.25)
        for i, f in enumerate(m.faces):
            a = m.vertices[f.v0].to_tuple()
            normal = face_normal(m, i)
            outward = sum(n * (p - c) for n, p, c in zip(normal, a, centre, strict=True))
            self.assertGreater(outward, 0, f"face {i}")

    def test_outward_winding_gives_positive_volume_and_flipping_negates_it(self) -> None:
        for m, expected in ((tetrahedron(), 1 / 6), (cube(), 1.0)):
            self.assertAlmostEqual(signed_volume(m), expected, places=12)
            flipped = Mesh3D(vertices=m.vertices, faces=tuple(f.flipped() for f in m.faces), unit="mm", coordinate_convention=CONVENTION)
            self.assertAlmostEqual(signed_volume(flipped), -expected, places=12)

    def test_the_documented_axes_are_right_handed(self) -> None:
        # The bottom face of the tetrahedron lies in z = 0 and faces down (-Z); the face on x + y + z = 1 faces up and out.
        m = tetrahedron()
        self.assertEqual(face_normal(m, 0), (0.0, 0.0, -1.0))
        self.assertEqual(face_normal(m, 3), (1.0, 1.0, 1.0))

    def test_a_sphere_has_positive_volume_close_to_the_analytic_value(self) -> None:
        sphere = icosphere(2, radius=10.0)
        self.assertGreater(signed_volume(sphere), 0)
        self.assertAlmostEqual(signed_volume(sphere) / (4 / 3 * math.pi * 1000), 1.0, delta=0.05)


class BoundsTests(unittest.TestCase):
    def test_bounds_are_derived_from_the_vertices(self) -> None:
        m = tetrahedron()
        self.assertEqual(m.bounds, BoundingBox3D(min_corner=V(0, 0, 0), max_corner=V(1, 1, 1), unit="mm"))

    def test_bounds_use_the_mesh_unit(self) -> None:
        bounds = tetrahedron("in").bounds
        assert bounds is not None
        self.assertIs(bounds.unit, LengthUnit.IN)

    def test_bounds_include_vertices_that_no_face_uses(self) -> None:
        m = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (50, 60, 70)], [(0, 1, 2)])
        bounds = m.bounds
        assert bounds is not None
        self.assertEqual(bounds.max_corner, V(50, 60, 70))

    def test_bounds_agree_with_the_vertices_for_random_meshes(self) -> None:
        rng = random.Random(1)
        for _ in range(100):
            n = rng.randint(1, 40)
            pts = [(rng.uniform(-1e3, 1e3), rng.uniform(-1e3, 1e3), rng.uniform(-1e3, 1e3)) for _ in range(n)]
            m = mesh(pts)
            bounds = m.bounds
            assert bounds is not None
            for axis in range(3):
                self.assertEqual(bounds.min_corner.to_tuple()[axis], min(p[axis] for p in pts))
                self.assertEqual(bounds.max_corner.to_tuple()[axis], max(p[axis] for p in pts))
            self.assertTrue(all(bounds.contains_point(v) for v in m.vertices))

    def test_bounds_are_not_a_stored_field_and_are_not_serialized(self) -> None:
        self.assertNotIn("bounds", Mesh3D.model_fields)
        self.assertNotIn("bounds", json.loads(tetrahedron().model_dump_json()))

    def test_bounds_move_with_the_vertices(self) -> None:
        m = translated(tetrahedron(), 10, 20, 30)
        bounds = m.bounds
        assert bounds is not None
        self.assertEqual(bounds.min_corner, V(10, 20, 30))


class SerializationTests(unittest.TestCase):
    def test_json_is_deterministic_and_has_a_fixed_field_order(self) -> None:
        m = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)], "cm")
        expected = (
            '{"vertices":[{"x":0.0,"y":0.0,"z":0.0},{"x":1.0,"y":0.0,"z":0.0},{"x":0.0,"y":1.0,"z":0.0}],'
            '"faces":[{"v0":0,"v1":1,"v2":2}],"unit":"cm","coordinate_convention":"shapein3d_rh_z_up_v1"}'
        )
        self.assertEqual(m.model_dump_json(), expected)
        self.assertEqual(m.model_dump_json(), m.model_dump_json())
        self.assertEqual(list(Mesh3D.model_fields), ["vertices", "faces", "unit", "coordinate_convention"])

    def test_round_trips_are_exact(self) -> None:
        for m in (tetrahedron(), cube("m"), icosphere(2, 3.7), mesh([]), mesh([(1, 2, 3)])):
            with self.subTest(vertices=m.vertex_count):
                self.assertEqual(Mesh3D.model_validate_json(m.model_dump_json()), m)
                self.assertEqual(Mesh3D.model_validate(m.model_dump()), m)
                self.assertEqual(Mesh3D.model_validate(m.model_dump(mode="json")), m)

    def test_the_order_of_vertices_and_faces_is_preserved(self) -> None:
        m = icosphere(1)
        again = Mesh3D.model_validate_json(m.model_dump_json())
        self.assertEqual(again.vertices, m.vertices)
        self.assertEqual(again.faces, m.faces)

    def test_json_with_an_invalid_index_is_rejected(self) -> None:
        data = json.loads(tetrahedron().model_dump_json())
        data["faces"][0]["v2"] = 4
        with self.assertRaises(ValidationError):
            Mesh3D.model_validate_json(json.dumps(data))
        data["faces"][0]["v2"] = True
        with self.assertRaises(ValidationError):
            Mesh3D.model_validate_json(json.dumps(data))

    def test_random_meshes_round_trip_and_random_corruption_is_caught(self) -> None:
        rng = random.Random(2)
        for _ in range(60):
            n = rng.randint(3, 30)
            pts = [(rng.uniform(-100, 100), rng.uniform(-100, 100), rng.uniform(-100, 100)) for _ in range(n)]
            faces = []
            for _ in range(rng.randint(0, 40)):
                faces.append(tuple(rng.sample(range(n), 3)))
            m = mesh(pts, faces, rng.choice([u.value for u in LengthUnit]))
            self.assertEqual(Mesh3D.model_validate_json(m.model_dump_json()), m)
            if faces:
                data = json.loads(m.model_dump_json())
                data["faces"][rng.randrange(len(faces))][rng.choice(["v0", "v1", "v2"])] = n + rng.randint(0, 5)
                with self.assertRaises(ValidationError):
                    Mesh3D.model_validate_json(json.dumps(data))

    def test_the_json_schema_describes_every_field(self) -> None:
        for model in (Mesh3D, TriangleFace):
            schema = model.model_json_schema()
            self.assertFalse(schema["additionalProperties"])
            for name, field in schema["properties"].items():
                self.assertTrue(field.get("description"), f"{model.__name__}.{name}")


class GeometryMetadataIntegrationTests(unittest.TestCase):
    def test_a_mesh_describes_itself_for_a_geometry_reference(self) -> None:
        ref = GeometryRef(asset_id=uuid4(), revision_id=uuid4())
        m = tetrahedron("cm")
        metadata = m.to_geometry_metadata(ref)
        self.assertEqual(metadata.geometry, ref)
        self.assertIs(metadata.representation, GeometryRepresentation.MESH)
        self.assertIs(metadata.unit, LengthUnit.CM)
        self.assertEqual(metadata.coordinate_convention, CONVENTION)
        self.assertEqual(metadata.bounds, m.bounds)
        self.assertEqual((metadata.vertex_count, metadata.face_count), (4, 4))
        self.assertEqual(GeometryMetadata.model_validate_json(metadata.model_dump_json()), metadata)

    def test_an_empty_mesh_has_metadata_without_bounds(self) -> None:
        metadata = mesh([]).to_geometry_metadata(GeometryRef(asset_id=uuid4()))
        self.assertIsNone(metadata.bounds)
        self.assertEqual((metadata.vertex_count, metadata.face_count), (0, 0))

    def test_a_single_vertex_mesh_has_metadata(self) -> None:
        metadata = mesh([(1, 2, 3)]).to_geometry_metadata(GeometryRef(asset_id=uuid4()))
        self.assertEqual((metadata.vertex_count, metadata.face_count), (1, 0))

    def test_the_reference_must_be_a_geometry_reference(self) -> None:
        with self.assertRaises(TypeError):
            tetrahedron().to_geometry_metadata(uuid4())  # type: ignore[arg-type]

    def test_a_mesh_carries_no_asset_identity_or_storage_information(self) -> None:
        for name in ("asset_id", "revision_id", "path", "url", "uri", "digest", "byte_size", "media_type", "id"):
            self.assertNotIn(name, Mesh3D.model_fields)


if __name__ == "__main__":
    unittest.main()
