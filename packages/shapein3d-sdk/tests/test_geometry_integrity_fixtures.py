"""Golden serialization fixtures for the integrity contracts introduced in M008-T01.

The files in ``fixtures/integrity_v1`` fix the serialized form of ``IntegrityReport``,
``OperationReadinessReport`` and ``SelfIntersectionAnalysis``: field names, field order, enum spelling and
number formatting. They were written once by the M008-T01 implementation with ``model_dump_json(indent=2)``,
reviewed by hand and committed. These tests never write them. If one has to change, the serialized form
changed, which is a compatibility decision and not a test update.

Each file's SHA-256, after line endings are normalized to LF, is pinned below.
"""

import hashlib
import json
import unittest
from pathlib import Path

from geometry_integrity_cases import CASES
from pydantic import ValidationError
from shapein3d.geometry import IntegrityReport, OperationReadinessReport, SelfIntersectionAnalysis

DIRECTORY = Path(__file__).resolve().parent / "fixtures" / "integrity_v1"

PINNED_SHA256 = {
    "integrity_report_cube.json": "1e551adf063c588796d7222bfef7cbfd5f8059589af2ed30cfe523a79a93660d",
    "integrity_report_open_cube.json": "6ff118b49f88e7c3513bcf2922c4c2100e480e4fe85d12d5a3405061d7f98198",
    "integrity_report_two_cubes_with_tolerance.json": "27edbddb09453e9895f60a10330628b9ded280bd9ee3961d5d6b04f3483d7a4e",
    "readiness_open_cube_boolean_operand.json": "7f7a4ed6a88ba1afe5a068696533062590a80018fd5da845a52b859c82b42c75",
    "self_intersection_piercing_triangles.json": "61ca443ae29c5f4cfc40f59b06f2e2a9f00960e6663da0564d24fa90af4fac39",
}


def fixture_bytes(name: str) -> bytes:
    return (DIRECTORY / name).read_bytes().replace(b"\r\n", b"\n")


class FixtureFileTests(unittest.TestCase):
    def test_the_directory_holds_exactly_the_expected_files(self) -> None:
        self.assertEqual(sorted(p.name for p in DIRECTORY.iterdir()), sorted(CASES))
        self.assertEqual(set(PINNED_SHA256), set(CASES))

    def test_files_match_their_pinned_hashes(self) -> None:
        for name, digest in PINNED_SHA256.items():
            with self.subTest(fixture=name):
                self.assertEqual(hashlib.sha256(fixture_bytes(name)).hexdigest(), digest)


class FixtureContractTests(unittest.TestCase):
    def test_each_fixture_loads_to_what_the_code_computes_today(self) -> None:
        for name, (model, computed) in CASES.items():
            with self.subTest(fixture=name):
                self.assertEqual(model.model_validate_json(fixture_bytes(name)), computed)

    def test_each_result_serializes_to_exactly_the_fixture(self) -> None:
        for name, (_, computed) in CASES.items():
            with self.subTest(fixture=name):
                self.assertEqual((computed.model_dump_json(indent=2) + "\n").encode(), fixture_bytes(name))

    def test_compact_serialization_is_the_same_document_and_round_trips(self) -> None:
        for name, (model, computed) in CASES.items():
            with self.subTest(fixture=name):
                self.assertEqual(json.loads(computed.model_dump_json()), json.loads(fixture_bytes(name)))
                self.assertEqual(model.model_validate_json(computed.model_dump_json()), computed)


class FixtureContentTests(unittest.TestCase):
    def test_field_order_is_stable(self) -> None:
        report = json.loads(fixture_bytes("integrity_report_cube.json"))
        self.assertEqual(list(report), ["topology", "issues", "signed_volume", "self_intersection", "tolerance"])
        self.assertEqual(list(json.loads(fixture_bytes("readiness_open_cube_boolean_operand.json"))), ["profile", "status", "requirements"])
        self.assertEqual(list(json.loads(fixture_bytes("self_intersection_piercing_triangles.json")))[:3], ["status", "reason", "face_count"])

    def test_a_clean_cube_has_no_issues_and_an_open_cube_is_information_only(self) -> None:
        self.assertEqual(json.loads(fixture_bytes("integrity_report_cube.json"))["issues"], [])
        severities = {i["severity"] for i in json.loads(fixture_bytes("integrity_report_open_cube.json"))["issues"]}
        self.assertEqual(severities, {"info"})

    def test_the_readiness_fixture_records_why_the_mesh_is_not_ready(self) -> None:
        data = json.loads(fixture_bytes("readiness_open_cube_boolean_operand.json"))
        self.assertEqual(data["status"], "not_ready")
        self.assertEqual({r["requirement"] for r in data["requirements"] if r["status"] == "violated"}, {"closed_surface", "positive_volume"})

    def test_no_fixture_contains_a_path_url_or_file_name(self) -> None:
        for name in CASES:
            text = fixture_bytes(name).decode()
            for marker in ("http", "file:", "\\\\", ".stl", ".step", ".glb", ".obj", "/home", "C:"):
                with self.subTest(fixture=name, marker=marker):
                    self.assertNotIn(marker, text)


class FixtureTamperingTests(unittest.TestCase):
    def test_changed_documents_are_rejected(self) -> None:
        report = json.loads(fixture_bytes("integrity_report_open_cube.json"))
        readiness = json.loads(fixture_bytes("readiness_open_cube_boolean_operand.json"))
        analysis = json.loads(fixture_bytes("self_intersection_piercing_triangles.json"))
        wrong_severity = json.loads(json.dumps(report))
        wrong_severity["issues"][0]["severity"] = "error"  # open_boundary is an information, not an error
        wrong_level = json.loads(json.dumps(report))
        wrong_level["issues"][0]["level"] = "geometric"
        unknown_code = json.loads(json.dumps(report))
        unknown_code["issues"][0]["code"] = "needs_repair"
        cases = [
            (IntegrityReport, wrong_severity),
            (IntegrityReport, wrong_level),
            (IntegrityReport, unknown_code),
            (IntegrityReport, {**report, "is_valid": True}),
            (IntegrityReport, {**report, "tolerance": {"thin_triangle_ratio": 0.0, "coincident_vertex_ratio": None}}),
            (OperationReadinessReport, {**readiness, "profile": "weld_everything"}),
            (OperationReadinessReport, {**readiness, "status": "valid"}),
            (SelfIntersectionAnalysis, {**analysis, "status": "unknown"}),
            (SelfIntersectionAnalysis, {**analysis, "crossing_count": -1}),
            (SelfIntersectionAnalysis, {**analysis, "reason": "too_slow"}),
        ]
        for model, document in cases:
            with self.subTest(model=model.__name__, document=str(document)[:60]):
                with self.assertRaises(ValidationError):
                    model.model_validate_json(json.dumps(document))


if __name__ == "__main__":
    unittest.main()
