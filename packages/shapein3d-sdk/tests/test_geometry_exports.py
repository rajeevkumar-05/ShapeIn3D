"""Public API, import boundaries and integration of the geometry package."""

import importlib
import inspect
import subprocess
import sys
import unittest
from uuid import uuid4

import shapein3d.contracts as contracts
import shapein3d.geometry as geometry
from geometry_samples import tetrahedron
from shapein3d.assets import compute_content_digest, read_verified_asset
from shapein3d.contracts import (
    AssetMetadata,
    AssetRef,
    ContractModel,
    GeometryMetadata,
    GeometryRef,
    GeometryRepresentation,
    LengthUnit,
)
from shapein3d.geometry import Mesh3D, validate_against_metadata

EXPECTED_EXPORTS = {
    "COORDINATE_CONVENTION",
    "RESERVED_CAPABILITIES",
    "GeometryKernel",
    "GeometryKernelError",
    "GeometryKernelErrorCode",
    "KernelCapability",
    "KernelInfo",
    "Mesh3D",
    "MeshBooleanKernel",
    "MeshBooleanOperation",
    "MeshBooleanRequest",
    "MeshIssue",
    "MeshIssueCode",
    "MeshRepairAction",
    "MeshRepairKernel",
    "MeshRepairRequest",
    "MeshRepairResult",
    "MeshSimplificationKernel",
    "MeshSimplificationRequest",
    "MeshTopology",
    "MeshTransformKernel",
    "MeshTransformRequest",
    "MeshValidationReport",
    "MeshVertex",
    "TriangleFace",
    "analyze_topology",
    "apply_mesh_boolean",
    "apply_mesh_repair",
    "apply_mesh_simplification",
    "apply_mesh_transform",
    "validate_against_metadata",
    "validate_mesh",
}
"""The public API as of M007-T02. Every name must still be exported: removing one would break compatibility."""

INTEGRITY_EXPORTS = {
    "AnalysisStatus",
    "IndeterminateReason",
    "IntegrityCode",
    "IntegrityIssue",
    "IntegrityLevel",
    "IntegrityLimits",
    "IntegrityReport",
    "IntegritySeverity",
    "OperationReadinessReport",
    "ReadinessProfile",
    "ReadinessRequirement",
    "ReadinessStatus",
    "RequirementResult",
    "RequirementStatus",
    "SelfIntersectionAnalysis",
    "TolerancePolicy",
    "analyze_integrity",
    "analyze_self_intersections",
    "check_operation_readiness",
    "mesh_signed_volume",
    "mesh_volume_sign",
    "non_manifold_vertices",
}
"""Names added by M008-T01 (geometry integrity). They are additions only."""

SIMPLIFICATION_EXPORTS = {
    "MeshSimplificationResult",
    "QuadricSimplificationKernel",
    "SimplificationAlgorithm",
    "SimplificationConstraint",
    "SimplificationConstraintResult",
    "SimplificationQualityPolicy",
    "SimplificationQualityReport",
    "SurfaceDeviation",
    "assess_simplification",
    "measure_surface_deviation",
    "run_mesh_simplification",
}
"""Names added by M008-T03 (mesh simplification). They are additions only."""

REPAIR_EXPORTS = {
    "DeterministicRepairKernel",
    "MeshRepairAssessment",
    "MeshRepairChanges",
    "MeshRepairOutcome",
    "MeshRepairVerificationPolicy",
    "RepairActionAssessment",
    "RepairActionReport",
    "RepairActionStatus",
    "RepairCheck",
    "RepairRefusal",
    "RepairSafety",
    "RepairSkip",
    "RepairSkipReason",
    "RepairWarning",
    "assess_mesh_repair",
    "run_mesh_repair",
}
"""Names added by M008-T04 (mesh repair). They are additions only."""

PRIMITIVE_EXPORTS = {
    "DeterministicTransformKernel",
    "MAX_CYLINDER_SEGMENTS",
    "MAX_SPHERE_RINGS",
    "MAX_SPHERE_SECTORS",
    "TessellationSettings",
    "box_size",
    "canonical_mesh_bytes",
    "cylinder_size",
    "mesh_digest",
    "sphere_size",
    "tessellate_box",
    "tessellate_cylinder",
    "tessellate_sphere",
    # Added by the local-first milestone: cone and tube (hollow cylinder) primitives.
    "cone_size",
    "tessellate_cone",
    "tessellate_tube",
    "tube_size",
}
"""Names added by M009-T02 (primitive tessellation, built-in transform kernel, mesh digest) and the local-first milestone. Additions only."""

INTERFERENCE_EXPORTS = {
    "INTERFERING_KINDS",
    "InterferenceAnalysis",
    "InterferenceKind",
    "InterferenceLimits",
    "InterferenceReason",
    "InterferenceSession",
    "PointLocation",
    "SOLID_REQUIREMENTS",
    "analyze_interference",
    "locate_point",
}
"""Exact interference and point location, added by M014-T01 (additive)."""

DISTANCE_EXPORTS = {
    "ClearanceLimits",
    "ClearanceSession",
    "DistanceAnalysis",
    "minimum_distance",
}
"""Exact minimum distance between meshes, added by M014-T02 (additive)."""

READER_EXPORTS = {
    "MILLIMETRES_PER_UNIT",
    "MeshFileFormat",
    "MeshMeasurements",
    "MeshReadError",
    "MeshReadErrorCode",
    "MeshReadLimits",
    "convert_length",
    "convert_mesh_unit",
    "measure_mesh",
    "merge_meshes",
    "read_mesh",
    "read_obj",
    "read_ply",
    "read_stl",
    "unit_factor",
    "values_close",
}
"""Names added by M008 geometry completion (measurements, unit conversion, merge, mesh readers). Additions only."""

BANNED = "{'numpy', 'scipy', 'trimesh', 'manifold3d', 'OCP', 'cadquery', 'build123d', 'pythonocc', 'PIL', 'networkx'}"


def run(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)


class ExportTests(unittest.TestCase):
    def test_exact_public_api(self) -> None:
        self.assertEqual(set(geometry.__all__), EXPECTED_EXPORTS | INTEGRITY_EXPORTS | SIMPLIFICATION_EXPORTS | REPAIR_EXPORTS | PRIMITIVE_EXPORTS | READER_EXPORTS | INTERFERENCE_EXPORTS | DISTANCE_EXPORTS)
        self.assertEqual(EXPECTED_EXPORTS & INTEGRITY_EXPORTS, set())
        self.assertEqual((EXPECTED_EXPORTS | INTEGRITY_EXPORTS) & SIMPLIFICATION_EXPORTS, set())
        self.assertEqual((EXPECTED_EXPORTS | INTEGRITY_EXPORTS | SIMPLIFICATION_EXPORTS) & REPAIR_EXPORTS, set())
        self.assertEqual((EXPECTED_EXPORTS | INTEGRITY_EXPORTS | SIMPLIFICATION_EXPORTS | REPAIR_EXPORTS) & PRIMITIVE_EXPORTS, set())
        self.assertEqual((EXPECTED_EXPORTS | INTEGRITY_EXPORTS | SIMPLIFICATION_EXPORTS | REPAIR_EXPORTS | PRIMITIVE_EXPORTS) & READER_EXPORTS, set())
        self.assertEqual((EXPECTED_EXPORTS | INTEGRITY_EXPORTS | SIMPLIFICATION_EXPORTS | REPAIR_EXPORTS | PRIMITIVE_EXPORTS | READER_EXPORTS) & INTERFERENCE_EXPORTS, set())
        self.assertEqual((EXPECTED_EXPORTS | INTEGRITY_EXPORTS | SIMPLIFICATION_EXPORTS | REPAIR_EXPORTS | PRIMITIVE_EXPORTS | READER_EXPORTS | INTERFERENCE_EXPORTS) & DISTANCE_EXPORTS, set())

    def test_all_is_sorted_without_duplicates(self) -> None:
        self.assertEqual(geometry.__all__, sorted(geometry.__all__))
        self.assertEqual(len(geometry.__all__), len(set(geometry.__all__)))

    def test_every_name_is_importable(self) -> None:
        namespace: dict[str, object] = {}
        exec("from shapein3d.geometry import *", namespace)
        namespace.pop("__builtins__")
        self.assertEqual(set(namespace), EXPECTED_EXPORTS | INTEGRITY_EXPORTS | SIMPLIFICATION_EXPORTS | REPAIR_EXPORTS | PRIMITIVE_EXPORTS | READER_EXPORTS | INTERFERENCE_EXPORTS | DISTANCE_EXPORTS)

    def test_no_private_names_are_exported(self) -> None:
        for name in geometry.__all__:
            self.assertFalse(name.startswith("_"), name)

    def test_models_follow_the_contract_conventions(self) -> None:
        for name in geometry.__all__:
            obj = getattr(geometry, name)
            if inspect.isclass(obj) and issubclass(obj, ContractModel):
                config = obj.model_config
                with self.subTest(model=name):
                    self.assertIs(config["frozen"], True)
                    self.assertEqual(config["extra"], "forbid")
                    self.assertIs(config["allow_inf_nan"], False)
                    self.assertEqual(config["revalidate_instances"], "always")

    def test_protocols_are_runtime_checkable_and_public(self) -> None:
        for name in ("GeometryKernel", "MeshTransformKernel", "MeshBooleanKernel", "MeshSimplificationKernel", "MeshRepairKernel"):
            protocol = getattr(geometry, name)
            self.assertTrue(getattr(protocol, "_is_runtime_protocol", False), name)
            self.assertTrue(getattr(protocol, "_is_protocol", False), name)

    def test_the_contracts_package_exports_are_not_changed_by_geometry(self) -> None:
        for name in ("Mesh3D", "TriangleFace", "KernelInfo", "MeshTopology"):
            self.assertNotIn(name, contracts.__all__)
            self.assertFalse(hasattr(contracts, name))


class ImportBoundaryTests(unittest.TestCase):
    def test_contracts_never_import_geometry(self) -> None:
        result = run(
            "import sys\nimport shapein3d.contracts\n"
            "assert not [m for m in sys.modules if m.startswith('shapein3d.geometry')], 'geometry imported by contracts'\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_importing_geometry_loads_no_geometry_engine_or_heavy_library(self) -> None:
        result = run(
            "import sys\nimport shapein3d.geometry\nimport shapein3d\n"
            f"banned = {BANNED}\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in banned)\n"
            "assert not loaded, loaded\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_root_package_does_not_import_geometry(self) -> None:
        result = run("import sys\nimport shapein3d\nassert 'shapein3d.geometry' not in sys.modules\n")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_kernel_can_be_written_and_used_with_only_the_sdk(self) -> None:
        script = (
            "import sys\n"
            "from shapein3d.geometry import *\n"
            "from shapein3d.contracts import Vector3D\n"
            "class Tiny:\n"
            "    @property\n"
            "    def info(self):\n"
            "        return KernelInfo(kernel_id='tiny', capabilities=(KernelCapability.MESH_BOOLEAN,))\n"
            "    def boolean_mesh(self, request, /):\n"
            "        return request.left\n"
            "m = Mesh3D(vertices=(Vector3D(x=0, y=0, z=0),), unit='mm', coordinate_convention='shapein3d_rh_z_up_v1')\n"
            "assert isinstance(Tiny(), MeshBooleanKernel)\n"
            "assert apply_mesh_boolean(Tiny(), MeshBooleanRequest(operation='union', left=m, right=m)) is not None\n"
            "try:\n"
            "    apply_mesh_repair(Tiny(), MeshRepairRequest(mesh=m, actions=('fix_winding',)))\n"
            "except GeometryKernelError as e:\n"
            "    assert e.code is GeometryKernelErrorCode.UNSUPPORTED_OPERATION\n"
            "else:\n"
            "    raise SystemExit('no error')\n"
            f"banned = {BANNED}\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in banned)\n"
            "assert not loaded, loaded\n"
        )
        result = run(script)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_every_geometry_module_imports_first_without_circular_imports(self) -> None:
        for module in ("errors", "mesh", "validation", "topology", "operations", "kernel"):
            with self.subTest(module=module):
                result = run(f"import shapein3d.geometry.{module}\nimport shapein3d.geometry\n")
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_sdk_declares_no_geometry_dependency(self) -> None:
        import tomllib
        from pathlib import Path

        pyproject = tomllib.loads((Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8"))
        project = pyproject["project"]
        # The base install and the "images" extra declare no geometry engine. Engines are allowed only in
        # the optional "geometry-mesh" extra (added in M007-T03), which test_geometry_adapter_dependencies checks.
        extras = project.get("optional-dependencies", {})
        declared = " ".join(project["dependencies"]) + " " + " ".join(extras.get("images", []))
        for name in ("numpy", "scipy", "trimesh", "manifold3d", "cadquery", "build123d", "ocp", "networkx"):
            self.assertNotIn(name, declared.lower(), name)
        self.assertEqual(set(extras) - {"images"}, {"geometry-mesh"})


class AssetIntegrationTests(unittest.TestCase):
    """A mesh is data; an application stores bytes under an asset and refers to it with the M006 identifiers."""

    class MemoryStore:
        def __init__(self, data: bytes) -> None:
            self.data = data

        def read(self, metadata: AssetMetadata, max_bytes: int, /) -> bytes:
            return self.data

    def test_a_mesh_travels_through_asset_metadata_and_a_geometry_reference(self) -> None:
        original = tetrahedron("cm")
        payload = original.model_dump_json().encode()
        asset_id, revision_id = uuid4(), uuid4()
        asset_metadata = AssetMetadata(
            asset_id=asset_id,
            kind="generated",
            media_type="application/octet-stream",
            byte_size=len(payload),
            digest=compute_content_digest(payload),
        )
        reference = GeometryRef.from_asset_ref(AssetRef(asset_id=asset_id, revision_id=revision_id))
        geometry_metadata = original.to_geometry_metadata(reference)

        stored = read_verified_asset(asset_metadata, self.MemoryStore(payload))
        restored = Mesh3D.model_validate_json(stored)

        self.assertEqual(restored, original)
        self.assertTrue(validate_against_metadata(restored, geometry_metadata).ok)
        self.assertEqual(geometry_metadata.geometry.asset_id, asset_metadata.asset_id)
        self.assertIs(geometry_metadata.representation, GeometryRepresentation.MESH)
        self.assertIs(geometry_metadata.unit, LengthUnit.CM)

    def test_geometry_metadata_and_asset_metadata_stay_separate_contracts(self) -> None:
        self.assertEqual(set(AssetMetadata.model_fields) & set(GeometryMetadata.model_fields), set())

    def test_the_mesh_has_no_asset_identity_of_its_own(self) -> None:
        self.assertEqual(set(Mesh3D.model_fields), {"vertices", "faces", "unit", "coordinate_convention"})

    def test_existing_contract_modules_do_not_import_the_geometry_package(self) -> None:
        for name in ("assets", "versioning", "spatial", "geometry"):
            module = importlib.import_module(f"shapein3d.contracts.{name}")
            source = inspect.getsource(module)
            self.assertNotIn("shapein3d.geometry", source.replace("shapein3d.contracts.geometry", ""), name)


if __name__ == "__main__":
    unittest.main()
