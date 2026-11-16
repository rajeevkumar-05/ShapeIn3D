"""Audit of the public API of shapein3d.contracts."""

import enum
import importlib
import inspect
import json
import pkgutil
import subprocess
import sys
import typing
import unittest
from typing import Any
from uuid import UUID

from pydantic import BaseModel, TypeAdapter

import shapein3d
import shapein3d.contracts as contracts
from shapein3d.contracts import ContractModel

EXPECTED_EXPORTS = {
    # Base and shared types
    "ContractModel",
    "ImageSize",
    "MediaRef",
    "Point2D",
    "ProducerInfo",
    # Enums
    "CalibrationKind",
    "DimensionKind",
    "ExportFormat",
    "LengthUnit",
    "MarkerDictionary",
    "MeasurementMethod",
    "MeasurementStatus",
    "MediaKind",
    "MediaSourceKind",
    "OperationKind",
    "AssetKind",
    "RecordOrigin",
    "ReviewReason",
    "ReviewDecision",
    "IdentityStatus",
    "ReferenceKind",
    "ReferenceSizeStatus",
    # Measurements
    "Measurement",
    "MeasurementInterval",
    "MeasurementProvenance",
    "PhysicalMeasurementProvenance",
    "PlanarReferenceProvenance",
    "SingleViewEstimateProvenance",
    "SpecificationProvenance",
    "UserInputProvenance",
    # References, observations and calibration
    "A4_PAPER",
    "ID1_CARD",
    "US_LETTER_PAPER",
    "MarkerReference",
    "RectangleReference",
    "ReferenceDefinition",
    "ReferenceObservation",
    "PlaneHomography",
    "MeasurementSet",
    # Media
    "MediaInput",
    "MediaSource",
    "UploadSource",
    "UrlSource",
    "ImageInput",
    "VideoInput",
    "DocumentInput",
    # Targets
    "BoundingBox",
    "Target",
    "Detection",
    # Analysis
    "AnalysisResult",
    # Candidates
    "Candidate",
    # Operations
    "ImageRendition",
    "Operation",
    # Reviews
    "Review",
    "ReviewRequest",
    # Provenance queries and effective identity
    "EffectiveIdentity",
    "effective_identity",
    "producing_operation",
    "record_origin",
    "trace_sources",
    # Tasks and confidence policy
    "AnalysisTask",
    "ConfidencePolicy",
    "ConfidenceRule",
    "compute_task_sha256",
    # Workflow checkpoints
    "CompletedStep",
    "WorkflowCheckpoint",
    # Assets and versioning
    "AssetHistory",
    "AssetMetadata",
    "AssetRef",
    "AssetRevision",
    "ContentDigest",
    "compute_revision_sha256",
    # 3D geometry values
    "BoundingBox3D",
    "GeometryMetadata",
    "GeometryRef",
    "GeometryRepresentation",
    "Transform3D",
    "Vector3D",
}

UNIONS = {
    "MediaInput": ("kind", {"image": "ImageInput", "video": "VideoInput", "document": "DocumentInput"}),
    "MediaSource": ("kind", {"upload": "UploadSource", "url": "UrlSource"}),
    "ReferenceDefinition": (
        "kind",
        {"rectangle": "RectangleReference", "fiducial_marker": "MarkerReference"},
    ),
    "MeasurementProvenance": (
        "method",
        {
            "single_view_estimate": "SingleViewEstimateProvenance",
            "planar_reference": "PlanarReferenceProvenance",
            "user_input": "UserInputProvenance",
            "physical_measurement": "PhysicalMeasurementProvenance",
            "specification": "SpecificationProvenance",
        },
    ),
}

PRIVATE_HELPERS = (
    "Identifier",
    "Confidence",
    "NonEmptyStr",
    "Matrix3x3",
    "Matrix4x4",
    "_MediaInputBase",
    "_ReferenceBase",
    "_ProvenanceBase",
    "_check_http_url",
    "_check_domain_name",
    "_issue",
    "_index_by_id",
    "_pending_review_requests",
    "idna",
)


def contract_modules() -> list[Any]:
    return [
        importlib.import_module(f"shapein3d.contracts.{info.name}")
        for info in pkgutil.iter_modules(contracts.__path__)
    ]


def exported_models() -> list[type[ContractModel]]:
    return [
        obj
        for name in contracts.__all__
        if inspect.isclass(obj := getattr(contracts, name)) and issubclass(obj, BaseModel)
    ]


def run(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)


class ExportListTests(unittest.TestCase):
    def test_exact_public_api(self) -> None:
        self.assertEqual(set(contracts.__all__), EXPECTED_EXPORTS)

    def test_all_is_sorted_without_duplicates(self) -> None:
        self.assertEqual(contracts.__all__, sorted(contracts.__all__))
        self.assertEqual(len(contracts.__all__), len(set(contracts.__all__)))

    def test_every_name_is_importable(self) -> None:
        namespace: dict[str, Any] = {}
        exec("from shapein3d.contracts import *", namespace)
        namespace.pop("__builtins__")
        self.assertEqual(set(namespace), EXPECTED_EXPORTS)
        for name in contracts.__all__:
            with self.subTest(name=name):
                self.assertIs(namespace[name], getattr(contracts, name))

    def test_exports_are_the_defining_objects(self) -> None:
        defined: dict[str, Any] = {}
        for module in contract_modules():
            for name, obj in vars(module).items():
                if name in EXPECTED_EXPORTS and name not in defined:
                    if getattr(obj, "__module__", module.__name__) == module.__name__ or not inspect.isclass(obj):
                        defined[name] = obj
        for name in contracts.__all__:
            with self.subTest(name=name):
                self.assertIs(getattr(contracts, name), defined[name])

    def test_no_private_names_are_exported(self) -> None:
        for name in contracts.__all__:
            with self.subTest(name=name):
                self.assertFalse(name.startswith("_"))
        for name in PRIVATE_HELPERS:
            with self.subTest(helper=name):
                self.assertNotIn(name, contracts.__all__)
                self.assertFalse(hasattr(contracts, name))

    def test_every_public_contract_class_is_exported(self) -> None:
        for module in contract_modules():
            for name, obj in vars(module).items():
                if (
                    inspect.isclass(obj)
                    and obj.__module__ == module.__name__
                    and not name.startswith("_")
                    and issubclass(obj, (BaseModel, enum.Enum))
                ):
                    with self.subTest(module=module.__name__, name=name):
                        self.assertIn(name, contracts.__all__)

    def test_root_package_does_not_re_export_contracts(self) -> None:
        public = {name for name in vars(shapein3d) if not name.startswith("_")}
        self.assertFalse(public & EXPECTED_EXPORTS)
        self.assertEqual(shapein3d.__version__, "0.1.0")


class EnumTests(unittest.TestCase):
    def test_enums_are_defined_once_in_units(self) -> None:
        definitions: dict[str, list[str]] = {}
        for module in contract_modules():
            for name, obj in vars(module).items():
                if inspect.isclass(obj) and issubclass(obj, enum.Enum) and obj.__module__ == module.__name__:
                    definitions.setdefault(name, []).append(module.__name__)
        self.assertTrue(definitions)
        for name, modules in definitions.items():
            with self.subTest(enum=name):
                self.assertEqual(modules, ["shapein3d.contracts.units"])
                self.assertIs(getattr(contracts, name), getattr(importlib.import_module(modules[0]), name))

    def test_exported_enums_are_str_enums(self) -> None:
        for name in contracts.__all__:
            obj = getattr(contracts, name)
            if inspect.isclass(obj) and issubclass(obj, enum.Enum):
                with self.subTest(enum=name):
                    self.assertTrue(issubclass(obj, enum.StrEnum))


class UnionTests(unittest.TestCase):
    def test_discriminated_unions_select_their_classes(self) -> None:
        for union_name, (field, mapping) in UNIONS.items():
            union = getattr(contracts, union_name)
            members, discriminator = typing.get_args(union)
            with self.subTest(union=union_name):
                self.assertEqual(discriminator.discriminator, field)
                self.assertEqual(
                    {cls.__name__ for cls in typing.get_args(members)}, set(mapping.values())
                )
                schema = TypeAdapter(union).json_schema()
                self.assertEqual(schema["discriminator"]["propertyName"], field)
                self.assertEqual(set(schema["discriminator"]["mapping"]), set(mapping))
                for tag, class_name in mapping.items():
                    member = getattr(contracts, class_name)
                    self.assertEqual(
                        typing.get_args(member.model_fields[field].annotation)[0].value, tag
                    )


class ModelConventionTests(unittest.TestCase):
    def test_models_share_the_contract_configuration(self) -> None:
        for model in exported_models():
            with self.subTest(model=model.__name__):
                self.assertTrue(issubclass(model, ContractModel))
                config = model.model_config
                self.assertIs(config["frozen"], True)
                self.assertEqual(config["extra"], "forbid")
                self.assertIs(config["allow_inf_nan"], False)
                self.assertEqual(config["revalidate_instances"], "always")

    def test_defaults_are_immutable_or_freshly_created(self) -> None:
        immutable = (type(None), bool, int, float, str, UUID, tuple, frozenset, enum.Enum, ContractModel)
        for model in exported_models():
            for name, field in model.model_fields.items():
                with self.subTest(model=model.__name__, field=name):
                    if field.default_factory is not None:
                        first, second = field.default_factory(), field.default_factory()
                        self.assertIsInstance(first, immutable)
                        if isinstance(first, UUID):
                            self.assertNotEqual(first, second)
                        if isinstance(first, ContractModel):
                            self.assertIsNot(first, second)
                    elif not field.is_required():
                        self.assertIsInstance(field.default, immutable)
                        if isinstance(field.default, tuple):
                            self.assertEqual(field.default, ())

    def test_json_schemas_are_generated(self) -> None:
        for model in exported_models():
            for mode in ("validation", "serialization"):
                with self.subTest(model=model.__name__, mode=mode):
                    schema = model.model_json_schema(mode=mode)
                    json.dumps(schema)
                    if mode == "validation":
                        self.assertIs(schema["additionalProperties"], False)
                        for field_name, field in schema["properties"].items():
                            self.assertTrue(field.get("description"), field_name)

    def test_presets_are_valid_frozen_contracts(self) -> None:
        for name in ("A4_PAPER", "US_LETTER_PAPER", "ID1_CARD"):
            preset = getattr(contracts, name)
            with self.subTest(preset=name):
                self.assertIsInstance(preset, contracts.RectangleReference)
                self.assertEqual(type(preset).model_validate_json(preset.model_dump_json()), preset)


class ImportBoundaryTests(unittest.TestCase):
    def test_root_package_loads_no_dependencies(self) -> None:
        result = run(
            "import sys\n"
            "import shapein3d\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in {'pydantic', 'idna'}\n"
            "                or m.startswith('shapein3d.'))\n"
            "assert not loaded, loaded\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_core_loads_no_contract_dependencies(self) -> None:
        result = run(
            "import sys\n"
            "import shapein3d.core\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in {'pydantic', 'idna'}\n"
            "                or m.startswith('shapein3d.contracts'))\n"
            "assert not loaded, loaded\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_contracts_load_no_heavy_or_network_libraries(self) -> None:
        result = run(
            "import sys\n"
            "import shapein3d.contracts\n"
            "banned = {'numpy', 'cv2', 'fastapi', 'starlette', 'requests', 'httpx', 'urllib3', 'aiohttp'}\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in banned\n"
            "                or m in {'urllib.request', 'http.client', 'shapein3d.core'})\n"
            "assert not loaded, loaded\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_every_module_imports_first_without_circular_imports(self) -> None:
        for info in pkgutil.iter_modules(contracts.__path__):
            with self.subTest(module=info.name):
                result = run(f"import shapein3d.contracts.{info.name}\nimport shapein3d.contracts\n")
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
