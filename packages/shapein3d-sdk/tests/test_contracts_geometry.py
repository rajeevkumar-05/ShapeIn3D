"""Tests for GeometryRef, GeometryMetadata and GeometryRepresentation."""

import json
import unittest
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import ValidationError

from shapein3d.contracts import (
    AssetMetadata,
    AssetRef,
    BoundingBox3D,
    GeometryMetadata,
    GeometryRef,
    GeometryRepresentation,
    LengthUnit,
    Vector3D,
)

ASSET_ID = UUID("0d0c2f6e-0a4b-4f6e-9a55-6f2f3c0b6a11")
REVISION_ID = UUID("7b1f3d2a-5c4e-4b8a-8d9f-1a2b3c4d5e6f")
CONVENTION = "shapein3d_rh_z_up_v1"


def make_box(unit: str = "mm") -> BoundingBox3D:
    return BoundingBox3D(min_corner=Vector3D(x=0, y=0, z=0), max_corner=Vector3D(x=10, y=20, z=30), unit=unit)


def make_metadata(**overrides: object) -> GeometryMetadata:
    fields: dict[str, object] = {
        "geometry": GeometryRef(asset_id=ASSET_ID, revision_id=REVISION_ID),
        "representation": "mesh",
        "unit": "mm",
        "coordinate_convention": CONVENTION,
    }
    fields.update(overrides)
    return GeometryMetadata(**fields)  # type: ignore[arg-type]


class RepresentationEnumTests(unittest.TestCase):
    def test_members(self) -> None:
        self.assertTrue(issubclass(GeometryRepresentation, StrEnum))
        self.assertEqual([(m.name, m.value) for m in GeometryRepresentation], [("MESH", "mesh"), ("SOLID", "solid")])

    def test_unknown_values_are_rejected(self) -> None:
        for bad in ("point_cloud", "MESH", "", None, 1):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    make_metadata(representation=bad)


class GeometryRefTests(unittest.TestCase):
    def test_pinned_and_unpinned_references(self) -> None:
        pinned = GeometryRef(asset_id=ASSET_ID, revision_id=REVISION_ID)
        loose = GeometryRef(asset_id=ASSET_ID)
        self.assertTrue(pinned.pinned)
        self.assertFalse(loose.pinned)
        self.assertIsNone(loose.revision_id)

    def test_the_asset_id_is_required(self) -> None:
        with self.assertRaises(ValidationError):
            GeometryRef(revision_id=REVISION_ID)  # type: ignore[call-arg]
        with self.assertRaises(ValidationError):
            GeometryRef(asset_id=None)  # type: ignore[arg-type]

    def test_only_identifiers_are_accepted(self) -> None:
        bad_values = (
            "C:\\models\\bracket.stl",
            "/home/user/bracket.stl",
            "../bracket.stl",
            "https://example.com/bracket.stl",
            "file:///tmp/bracket.stl",
            "bracket.stl",
            "",
            b"\x00\x01solid",
            12345,
            {"path": "x"},
            ["a"],
        )
        for bad in bad_values:
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    GeometryRef(asset_id=bad)  # type: ignore[arg-type]
                with self.assertRaises(ValidationError):
                    GeometryRef(asset_id=ASSET_ID, revision_id=bad)  # type: ignore[arg-type]

    def test_path_url_and_content_fields_do_not_exist(self) -> None:
        self.assertEqual(sorted(GeometryRef.model_fields), ["asset_id", "revision_id"])
        for extra in ("path", "url", "uri", "filename", "bytes", "data", "content"):
            with self.subTest(extra=extra):
                with self.assertRaises(ValidationError):
                    GeometryRef(asset_id=ASSET_ID, **{extra: "x"})  # type: ignore[arg-type]

    def test_converts_to_and_from_an_asset_ref(self) -> None:
        asset_ref = AssetRef(asset_id=ASSET_ID, revision_id=REVISION_ID)
        geometry_ref = GeometryRef.from_asset_ref(asset_ref)
        self.assertEqual(geometry_ref, GeometryRef(asset_id=ASSET_ID, revision_id=REVISION_ID))
        self.assertEqual(geometry_ref.to_asset_ref(), asset_ref)
        self.assertTrue(geometry_ref.pinned)

    def test_an_unpinned_reference_cannot_become_an_asset_ref(self) -> None:
        with self.assertRaisesRegex(ValueError, "unpinned"):
            GeometryRef(asset_id=ASSET_ID).to_asset_ref()

    def test_conversion_requires_the_right_types(self) -> None:
        with self.assertRaises(TypeError):
            GeometryRef.from_asset_ref(GeometryRef(asset_id=ASSET_ID, revision_id=REVISION_ID))  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            GeometryRef.from_asset_ref({"asset_id": ASSET_ID, "revision_id": REVISION_ID})  # type: ignore[arg-type]

    def test_reuses_the_m006_identity_types(self) -> None:
        for name in ("asset_id", "revision_id"):
            geometry_annotation = GeometryRef.model_fields[name].annotation
            asset_annotation = AssetRef.model_fields[name].annotation
            self.assertTrue(geometry_annotation in (UUID, UUID | None))
            self.assertIs(asset_annotation, UUID)

    def test_round_trips_and_is_frozen_and_hashable(self) -> None:
        ref = GeometryRef(asset_id=ASSET_ID, revision_id=REVISION_ID)
        self.assertEqual(
            ref.model_dump_json(),
            '{"asset_id":"0d0c2f6e-0a4b-4f6e-9a55-6f2f3c0b6a11","revision_id":"7b1f3d2a-5c4e-4b8a-8d9f-1a2b3c4d5e6f"}',
        )
        self.assertEqual(GeometryRef.model_validate_json(ref.model_dump_json()), ref)
        loose = GeometryRef(asset_id=uuid4())
        self.assertEqual(json.loads(loose.model_dump_json())["revision_id"], None)
        self.assertEqual(GeometryRef.model_validate_json(loose.model_dump_json()), loose)
        with self.assertRaises(ValidationError):
            ref.revision_id = None  # type: ignore[misc]
        self.assertEqual(len({ref, GeometryRef(asset_id=ASSET_ID, revision_id=REVISION_ID)}), 1)


class GeometryMetadataTests(unittest.TestCase):
    def test_minimal_metadata(self) -> None:
        m = make_metadata()
        self.assertIs(m.representation, GeometryRepresentation.MESH)
        self.assertIs(m.unit, LengthUnit.MM)
        self.assertEqual(m.coordinate_convention, CONVENTION)
        self.assertIsNone(m.bounds)
        self.assertIsNone(m.vertex_count)
        self.assertIsNone(m.face_count)

    def test_a_complete_mesh(self) -> None:
        m = make_metadata(bounds=make_box(), vertex_count=8, face_count=12)
        self.assertEqual((m.vertex_count, m.face_count), (8, 12))
        self.assertEqual(m.bounds, make_box())

    def test_a_solid_without_mesh_counts(self) -> None:
        m = make_metadata(representation="solid", bounds=make_box("cm"), unit="cm")
        self.assertIs(m.representation, GeometryRepresentation.SOLID)

    def test_mesh_counts_are_not_allowed_for_a_solid(self) -> None:
        for field in ("vertex_count", "face_count"):
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValidationError, "mesh"):
                    make_metadata(representation="solid", **{field: 5})
        with self.assertRaises(ValidationError):
            make_metadata(representation="solid", vertex_count=0, face_count=0)

    def test_required_fields(self) -> None:
        for name in ("geometry", "representation", "unit", "coordinate_convention"):
            fields = {
                "geometry": GeometryRef(asset_id=ASSET_ID),
                "representation": "mesh",
                "unit": "mm",
                "coordinate_convention": CONVENTION,
            }
            del fields[name]
            with self.subTest(missing=name):
                with self.assertRaises(ValidationError):
                    GeometryMetadata(**fields)  # type: ignore[arg-type]

    def test_the_unit_has_no_default(self) -> None:
        self.assertTrue(GeometryMetadata.model_fields["unit"].is_required())
        self.assertTrue(BoundingBox3D.model_fields["unit"].is_required())

    def test_the_convention_must_be_the_supported_identifier(self) -> None:
        for bad in ("shapein3d_rh_z_up_v2", "y_up", "", None, "SHAPEIN3D_RH_Z_UP_V1"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    make_metadata(coordinate_convention=bad)

    def test_bounds_must_use_the_metadata_unit(self) -> None:
        with self.assertRaisesRegex(ValidationError, "never converted"):
            make_metadata(unit="mm", bounds=make_box("m"))
        self.assertEqual(make_metadata(unit="m", bounds=make_box("m")).unit, LengthUnit.M)

    def test_counts_must_be_non_negative_strict_integers(self) -> None:
        for field in ("vertex_count", "face_count"):
            for bad in (-1, 1.5, "3", True, []):
                with self.subTest(field=field, bad=bad):
                    with self.assertRaises(ValidationError):
                        make_metadata(**{field: bad})
        self.assertEqual(make_metadata(vertex_count=0).vertex_count, 0)

    def test_faces_need_enough_vertices(self) -> None:
        with self.assertRaisesRegex(ValidationError, "at least 3 vertices"):
            make_metadata(vertex_count=2, face_count=1)
        with self.assertRaises(ValidationError):
            make_metadata(vertex_count=0, face_count=1)
        make_metadata(vertex_count=3, face_count=1)
        make_metadata(vertex_count=2, face_count=0)
        make_metadata(vertex_count=2)
        make_metadata(face_count=1)

    def test_an_empty_mesh_has_no_bounds(self) -> None:
        make_metadata(vertex_count=0, face_count=0)
        with self.assertRaisesRegex(ValidationError, "no vertices"):
            make_metadata(vertex_count=0, bounds=make_box())

    def test_unknown_fields_are_rejected(self) -> None:
        for extra in ("name", "path", "digest", "byte_size", "media_type", "triangles"):
            with self.subTest(extra=extra):
                with self.assertRaises(ValidationError):
                    make_metadata(**{extra: 1})

    def test_nested_models_are_revalidated(self) -> None:
        bad_box = BoundingBox3D.model_construct(
            min_corner=Vector3D(x=2, y=0, z=0), max_corner=Vector3D(x=1, y=1, z=1), unit=LengthUnit.MM
        )
        with self.assertRaises(ValidationError):
            make_metadata(bounds=bad_box)

    def test_json_round_trip_is_deterministic(self) -> None:
        m = make_metadata(bounds=make_box(), vertex_count=8, face_count=12)
        text = m.model_dump_json()
        self.assertEqual(GeometryMetadata.model_validate_json(text), m)
        self.assertEqual(text, m.model_dump_json())
        data = json.loads(text)
        self.assertEqual(data["representation"], "mesh")
        self.assertEqual(data["unit"], "mm")
        self.assertEqual(data["coordinate_convention"], CONVENTION)
        self.assertEqual(data["geometry"]["asset_id"], str(ASSET_ID))
        self.assertEqual(list(data), ["geometry", "representation", "unit", "coordinate_convention", "bounds", "vertex_count", "face_count"])

    def test_json_with_an_inconsistent_combination_is_rejected(self) -> None:
        data = json.loads(make_metadata(bounds=make_box()).model_dump_json())
        data["representation"] = "solid"
        data["vertex_count"] = 8
        with self.assertRaises(ValidationError):
            GeometryMetadata.model_validate_json(json.dumps(data))


class RelationToAssetContractsTests(unittest.TestCase):
    """GeometryMetadata describes the geometry; AssetMetadata describes the stored asset."""

    def test_the_two_metadata_contracts_share_no_storage_fields(self) -> None:
        asset_fields = set(AssetMetadata.model_fields)
        geometry_fields = set(GeometryMetadata.model_fields)
        self.assertEqual(asset_fields & geometry_fields, set())
        for storage_field in ("byte_size", "digest", "media_type"):
            self.assertIn(storage_field, asset_fields)
            self.assertNotIn(storage_field, geometry_fields)

    def test_geometry_metadata_reaches_the_asset_through_its_reference(self) -> None:
        m = make_metadata()
        asset_ref = m.geometry.to_asset_ref()
        self.assertEqual(asset_ref.asset_id, ASSET_ID)
        self.assertEqual(asset_ref.revision_id, REVISION_ID)


if __name__ == "__main__":
    unittest.main()
