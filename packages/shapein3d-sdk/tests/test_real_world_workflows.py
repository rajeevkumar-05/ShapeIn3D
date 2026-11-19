"""End-to-end tests of the real-world workflow examples (M019, docs/sdk/REAL_WORLD_WORKFLOWS.md).

Each workflow is tested as a whole: the parts it builds, the transforms it applies, the assembly checks, the
deliberately wrong variants, the exported files and their independent validation, and its reproducibility (pinned
digests of the assembled geometry and of the compiled plan; the drawings in ``docs/sdk/images/real-world-workflows``
are regenerated and compared). The examples need only the base installation and no network.
"""

from __future__ import annotations

import importlib
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
WORKFLOWS = REPO / "examples" / "real-world-workflows"
IMAGES = REPO / "docs" / "sdk" / "images" / "real-world-workflows"
sys.path.insert(0, str(WORKFLOWS))

from shapein3d.compiler import compile_geometry  # noqa: E402
from shapein3d.contracts import ExportFormat  # noqa: E402
from shapein3d.geometry import InterferenceKind, merge_meshes, mesh_digest  # noqa: E402
from shapein3d.verification import ClearanceOutcome, VerificationOutcome  # noqa: E402

tools = importlib.import_module("_workflow_tools")
mounting = importlib.import_module("electronics_mounting")
enclosure = importlib.import_module("panel_enclosure")
frame = importlib.import_module("shelf_frame")

# Pinned on Windows (Python 3.12) and expected on every platform: boxes and translations are exact, and curved
# coordinates and rotations use the SDK's correctly rounded sine and cosine (ADR-007). A change is a bug to find.
DIGEST_MOUNTING = "7d4087690d72b4949085dc37a05e78009ee83aeb957695c48f26959bc27bc45d"
DIGEST_ENCLOSURE = "a71ac9ea93818785fa4c95217291f57453c3c78a3c880c9f00f25be38295ad4a"
DIGEST_FRAME = "2d3faf3a168cbc4775f59b936dec62d88425bf73b024bd9fc072846e867d8815"
PLAN_FRAME = "811e0a0432e6dc6595d513feea458e1d3b2bccfbaf6fc0061b629572e9fbf20e"


def kinds(report) -> dict[tuple[str, str], InterferenceKind]:  # noqa: ANN001
    return {(p.first, p.second): p.kind for p in report.pairs}


class MountingWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.design = mounting.MountingDesign()
        cls.parts = mounting.build(cls.design)
        cls.result = mounting.check(cls.design, cls.parts)

    def test_parts_and_positions(self) -> None:
        self.assertEqual(sorted(self.parts), sorted(["base_plate", "board", "cover", *mounting.COMPONENTS, *(f"standoff_{i}" for i in range(1, 5))]))
        board = self.parts["board"].bounds
        assert board is not None
        for i in range(1, 5):
            standoff = self.parts[f"standoff_{i}"].bounds
            assert standoff is not None
            self.assertEqual(standoff.min_corner.z, self.design.plate_thickness)
            self.assertEqual(standoff.max_corner.z, board.min_corner.z)  # the same float: an exact contact
        self.assertEqual(mesh_digest(merge_meshes(list(self.parts.values()))).value, DIGEST_MOUNTING)

    def test_the_turned_connector_has_the_expected_footprint(self) -> None:
        self.assertEqual(mounting.connector_footprint(self.design, self.parts), (10.0, 20.0))
        connector = self.parts["connector_j1"].bounds
        assert connector is not None
        self.assertAlmostEqual(connector.max_corner.x, 106.0, delta=1e-9)  # 4 mm in from the board edge at x = 110

    def test_the_nominal_design_verifies_with_only_the_designed_contacts(self) -> None:
        self.assertTrue(self.result.verified)
        self.assertEqual(len(self.result.interference.pairs), 45)
        touching = {pair for pair, kind in kinds(self.result.interference).items() if kind is InterferenceKind.TOUCHING}
        self.assertEqual(touching, set(self.result.designed_contacts))
        self.assertEqual(len(touching), 11)
        self.assertEqual({kind for pair, kind in kinds(self.result.interference).items() if pair not in touching}, {InterferenceKind.SEPARATE})
        for name in ("board", "base_plate"):
            self.assertEqual(len(self.result.part_reports[name].checks), 14 + 3)  # integrity plus three extents

    def test_keepout_distances_are_exact(self) -> None:
        squared = {(p.first, p.second): p.clearance.distance.exact_squared_distance for p in self.result.clearance.pairs}  # type: ignore[union-attr]
        self.assertEqual(squared[("cover", "heatsink_u1")], (16, 1))  # 4 mm under the cover; 3 mm required
        self.assertEqual(squared[("connector_j1", "heatsink_u1")], (36, 1))  # 6 mm; 2 mm required
        self.assertEqual(squared[("capacitor_c1", "heatsink_u1")], (400, 1))

    def test_a_capacitor_too_tall_for_the_cover_is_detected(self) -> None:
        variant = replace(self.design, capacitor_height=25.0)
        wrong = mounting.check(variant, mounting.build(variant))
        self.assertFalse(wrong.verified)
        self.assertEqual(wrong.interference.outcome, VerificationOutcome.FAILED)
        bad = {pair: kind for pair, kind in kinds(wrong.interference).items() if kind not in (InterferenceKind.SEPARATE, InterferenceKind.TOUCHING)}
        self.assertEqual(bad, {("capacitor_c1", "cover"): InterferenceKind.INTERSECTING})
        self.assertIn("  interference capacitor_c1 / cover: intersecting", mounting.describe(wrong))

    def test_a_cover_too_low_is_a_clearance_violation_without_interference(self) -> None:
        variant = replace(self.design, cover_gap_above_board=22.0)
        wrong = mounting.check(variant, mounting.build(variant))
        self.assertTrue(wrong.interference.verified)
        outcomes = {(p.first, p.second): p.clearance.outcome for p in wrong.clearance.pairs}  # type: ignore[union-attr]
        self.assertEqual([pair for pair, o in outcomes.items() if o is ClearanceOutcome.VIOLATED], [("cover", "heatsink_u1")])
        self.assertFalse(wrong.verified)

    def test_parameters_are_validated(self) -> None:
        with self.assertRaisesRegex(tools.WorkflowInputError, "board_thickness"):
            mounting.build(replace(self.design, board_thickness=-1.6))
        with self.assertRaises(tools.WorkflowInputError):
            mounting.build(replace(self.design, board_length=130.0))

    def test_every_exported_file_is_validated(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            artifacts = mounting.export(self.parts, Path(directory))
            self.assertEqual(len(artifacts), 4 * len(self.parts))
            for artifact in artifacts:
                self.assertTrue(artifact.path.is_file() and artifact.path.stat().st_size == artifact.byte_size > 0)
                self.assertTrue(artifact.exporter_verified)
            self.assertEqual({a.format for a in artifacts}, set(mounting.FORMATS))
            # The validation is not vacuous: a damaged or wrong file is rejected.
            stl = next(a for a in artifacts if a.format is ExportFormat.STL and a.path.stem == "board")
            stl.path.write_bytes(stl.path.read_bytes()[:-10])
            with self.assertRaises(tools.ArtifactError):
                tools.validate_file(stl.path, ExportFormat.STL, self.parts["board"])
            obj = next(a for a in artifacts if a.format is ExportFormat.OBJ and a.path.stem == "cover")
            with self.assertRaisesRegex(tools.ArtifactError, "bounds"):
                tools.validate_file(obj.path, ExportFormat.OBJ, self.parts["base_plate"])
            glb = next(a for a in artifacts if a.format is ExportFormat.GLB)
            glb.path.write_bytes(b"glTF" + glb.path.read_bytes()[4:12] + b"\0" * 8)
            with self.assertRaises(tools.ArtifactError):
                tools.validate_file(glb.path, ExportFormat.GLB, self.parts["board"])
            with self.assertRaisesRegex(tools.ArtifactError, "no file"):
                tools.validate_file(Path(directory) / "missing.stl", ExportFormat.STL, self.parts["board"])


class EnclosureWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.design = enclosure.EnclosureDesign()
        cls.parts = enclosure.build(cls.design)
        cls.result = enclosure.check(cls.design, cls.parts)

    def test_panels_match_the_cut_list_and_the_envelope(self) -> None:
        self.assertTrue(self.result.verified)
        self.assertEqual({c.status.value for c in self.result.envelope_checks}, {"passed"})
        volumes = [r.get(enclosure.CheckCode.VOLUME).actual for r in self.result.panel_reports.values()]  # type: ignore[union-attr]
        self.assertEqual(sum(volumes), 2 * 160 * 110 * 3 + 2 * 160 * 3 * 64 + 2 * 3 * 104 * 64)
        self.assertEqual(mesh_digest(merge_meshes(list(self.parts.values()))).value, DIGEST_ENCLOSURE)

    def test_only_the_seams_and_seats_touch(self) -> None:
        touching = {pair for pair, kind in kinds(self.result.interference).items() if kind is InterferenceKind.TOUCHING}
        self.assertEqual(touching, {tuple(sorted(p)) for p in enclosure.SEAMS + enclosure.SEATS})
        self.assertEqual(enclosure.free_space(self.result), 7.0)  # the block to the pack: 25 - 18 mm

    def test_a_longer_pack_collides_with_the_terminal_block(self) -> None:
        variant = replace(self.design, pack_length=130.0)
        wrong = enclosure.check(variant, enclosure.build(variant))
        self.assertFalse(wrong.verified)
        bad = {pair: kind for pair, kind in kinds(wrong.interference).items() if kind not in (InterferenceKind.SEPARATE, InterferenceKind.TOUCHING)}
        self.assertEqual(bad, {("battery_pack", "terminal_block"): InterferenceKind.INTERSECTING})

    def test_a_pack_larger_than_the_box_is_rejected_before_modelling(self) -> None:
        with self.assertRaisesRegex(tools.WorkflowInputError, "larger than the inside"):
            enclosure.build(replace(self.design, pack_height=70.0))

    def test_exports(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            artifacts = enclosure.export(self.parts, Path(directory))
            self.assertEqual(sorted(a.path.name for a in artifacts), sorted([*(f"{p}.stl" for p in enclosure.PANELS), "enclosure.glb", "enclosure.ply"]))
            self.assertTrue(all(a.path.stat().st_size > 0 for a in artifacts))


class FrameWorkflowTests(unittest.TestCase):
    def test_the_plan_is_reproducible(self) -> None:
        first = compile_geometry(frame.document(frame.FrameDesign())).plan_or_raise()
        second = compile_geometry(frame.document(frame.FrameDesign()).model_dump_json()).plan_or_raise()
        self.assertEqual(first.digest.value, PLAN_FRAME)
        self.assertEqual(second.digest.value, PLAN_FRAME)

    def test_the_nominal_frame_is_generated_checked_and_written(self) -> None:
        design = frame.FrameDesign()
        with tempfile.TemporaryDirectory() as directory:
            result = frame.generate(design, Path(directory))
            self.assertIsNone(result.failure)
            parts = frame.meshes(result)
            self.assertEqual(mesh_digest(merge_meshes(list(parts.values()))).value, DIGEST_FRAME)
            assert result.assembly is not None
            self.assertTrue(result.assembly.verified)
            touching = {pair for pair, kind in kinds(result.assembly).items() if kind is InterferenceKind.TOUCHING}
            self.assertEqual(len(touching), 16)  # 4 posts on the plinth, 2 x 4 shelf ends, 4 posts under the top
            for name, mesh in parts.items():
                frame.validate_file(Path(directory) / f"{name}.stl", ExportFormat.STL, mesh)
            top = parts["top"].bounds
            assert top is not None
            self.assertEqual((top.min_corner.z, top.max_corner.z), (840.0, 858.0))
            heights = frame.usable_height(design, parts)
            self.assertTrue(heights.verified)
            self.assertEqual([p.clearance.distance.exact_squared_distance for p in heights.pairs], [(250**2, 1), (252**2, 1), (262**2, 1)])  # type: ignore[union-attr]

    def test_shelves_too_long_stop_the_workflow_and_write_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = frame.generate(replace(frame.FrameDesign(), shelf_length=410.0), Path(directory) / "out")
            self.assertIsNotNone(result.failure)
            assert result.failure is not None
            self.assertEqual(result.failure.code.value, "assembly_interference_failed")
            self.assertFalse((Path(directory) / "out").exists())
            assert result.assembly is not None
            self.assertEqual(sum(1 for k in kinds(result.assembly).values() if k is InterferenceKind.INTERSECTING), 8)

    def test_a_too_small_shelf_gap_is_rejected(self) -> None:
        with self.assertRaises(tools.WorkflowInputError):
            frame.document(replace(frame.FrameDesign(), upper_shelf_gap=200.0))


class ExampleRunTests(unittest.TestCase):
    """Each script runs as a user would run it, and its drawings equal the committed ones."""

    def run_script(self, script: str, out: Path) -> str:
        completed = subprocess.run([sys.executable, str(WORKFLOWS / script), str(out)], capture_output=True, text=True, timeout=600, cwd=out.parent)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        return completed.stdout

    def check_drawings(self, out: Path) -> None:
        drawings = sorted(out.glob("*.svg"))
        self.assertGreater(len(drawings), 0)
        for drawing in drawings:
            with self.subTest(drawing=drawing.name):
                committed = IMAGES / drawing.name
                self.assertTrue(committed.is_file(), f"{drawing.name} is not committed under docs/sdk/images/real-world-workflows")
                self.assertEqual(drawing.read_text(encoding="utf-8"), committed.read_text(encoding="utf-8").replace("\r\n", "\n"))

    def test_electronics_mounting(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "out"
            stdout = self.run_script("electronics_mounting.py", out)
            self.assertIn("outcome verified", stdout)
            self.assertIn("variant 'capacitor too tall (25 mm can)': FAILED, not exported", stdout)
            self.assertIn("clearance cover / heatsink_u1: violated (required 3 mm; measured 2.000 mm)", stdout)
            self.assertEqual(len(list((out / "parts").iterdir())), 40)
            self.check_drawings(out)

    def test_panel_enclosure(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "out"
            stdout = self.run_script("panel_enclosure.py", out)
            self.assertIn("panel material: 207.0 cm^3", stdout)
            self.assertIn("STEP export of the floor panel: refused (unsupported_format)", stdout)
            self.assertIn("interference battery_pack / terminal_block: intersecting", stdout)
            self.check_drawings(out)

    def test_shelf_frame(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "out"
            stdout = self.run_script("shelf_frame.py", out)
            self.assertIn(f"digest {PLAN_FRAME[:16]}", stdout)
            self.assertIn("FAILED at verify (assembly_interference_failed); files written: 0", stdout)
            self.check_drawings(out)


if __name__ == "__main__":
    unittest.main()
