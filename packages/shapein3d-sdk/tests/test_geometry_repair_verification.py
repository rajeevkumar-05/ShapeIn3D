"""Tests of ``run_mesh_repair``'s independent checks and of ``assess_mesh_repair`` (M008-T04).

Fake kernels return deliberately wrong results, so each check is seen to fail when it should and a
failed repair is never reported as success. Pure Python.
"""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from geometry_samples import icosphere
from repair_samples import (
    bowtie_cone,
    cube,
    fin,
    grid_sheet,
    inverted,
    merged,
    mesh,
    rebuilt,
    soup,
    subdivided_box,
    touching_nested_cubes,
    translated,
    two_cubes_sharing_a_vertex,
    with_extra_vertices,
    with_flipped,
    without,
)
from shapein3d.geometry import (
    DeterministicRepairKernel,
    GeometryKernelError,
    GeometryKernelErrorCode,
    IntegrityLimits,
    KernelCapability,
    KernelInfo,
    Mesh3D,
    MeshRepairAction,
    MeshRepairAssessment,
    MeshRepairChanges,
    MeshRepairOutcome,
    MeshRepairRequest,
    MeshRepairResult,
    MeshRepairVerificationPolicy,
    RepairActionReport,
    RepairActionStatus,
    RepairCheck,
    RepairRefusal,
    RepairSafety,
    RepairWarning,
    TolerancePolicy,
    assess_mesh_repair,
    run_mesh_repair,
)
from shapein3d.geometry.repair import CHECK_HINTS, REPAIR_POSTCONDITIONS
from shapein3d.geometry.simplification import mesh_digest

A = MeshRepairAction
Code = GeometryKernelErrorCode
KERNEL = DeterministicRepairKernel()
QUICK = MeshRepairVerificationPolicy(measure_surface_deviation=False)


class FakeKernel:
    """A repair kernel that returns whatever it is told to, and counts its calls."""

    def __init__(self, produce: Any) -> None:
        self.produce = produce
        self.calls = 0

    @property
    def info(self) -> KernelInfo:
        return KernelInfo(kernel_id="fake-repair", version="0", capabilities=(KernelCapability.MESH_REPAIR,))

    def repair_mesh(self, request: MeshRepairRequest, /) -> MeshRepairResult:
        self.calls += 1
        return self.produce(request)


def honest(output: Mesh3D, applied: tuple[MeshRepairAction, ...], **changes: Any):  # type: ignore[no-untyped-def]
    return lambda r: MeshRepairResult(mesh=output, applied_actions=applied, changes=MeshRepairChanges(**changes) if changes else None)


class VerificationTests(unittest.TestCase):
    def assertCheck(self, check: RepairCheck, kernel: Any, request: MeshRepairRequest, policy: MeshRepairVerificationPolicy = QUICK) -> None:
        with self.assertRaises(GeometryKernelError) as caught:
            run_mesh_repair(kernel, request, policy=policy)
        expected = Code.RESOURCE_LIMIT_EXCEEDED if check is RepairCheck.MEASUREMENT_INCOMPLETE else Code.INVALID_KERNEL_RESULT
        self.assertIs(caught.exception.code, expected)
        self.assertEqual(caught.exception.hint, CHECK_HINTS[check])

    def test_a_record_that_hides_a_moved_coordinate_is_caught(self) -> None:
        c = cube()
        moved = rebuilt(c, vertices=[(v.x + (0.5 if i == 7 else 0.0), v.y, v.z) for i, v in enumerate(c.vertices)])
        kernel = FakeKernel(honest(moved, (A.FIX_WINDING,), vertex_origin=tuple(range(8)), face_origin=tuple(range(12)),
                                   actions=(RepairActionReport(action=A.FIX_WINDING),)))
        self.assertCheck(RepairCheck.CHANGES_INCONSISTENT, kernel, MeshRepairRequest(mesh=c, actions=(A.FIX_WINDING,)))

    def test_a_record_that_hides_a_flip_or_a_removed_face_is_caught(self) -> None:
        c = cube()
        flipped = with_flipped(c, {3})
        unreported_flip = FakeKernel(honest(flipped, (A.FIX_WINDING,), vertex_origin=tuple(range(8)), face_origin=tuple(range(12)),
                                            actions=(RepairActionReport(action=A.FIX_WINDING, faces_flipped=1),)))
        self.assertCheck(RepairCheck.CHANGES_INCONSISTENT, unreported_flip, MeshRepairRequest(mesh=c, actions=(A.FIX_WINDING,)))
        missing = without(c, {0})
        unreported_removal = FakeKernel(honest(missing, (A.REMOVE_DUPLICATE_FACES,), vertex_origin=tuple(range(8)), face_origin=tuple(range(1, 12)),
                                               actions=(RepairActionReport(action=A.REMOVE_DUPLICATE_FACES),)))
        self.assertCheck(RepairCheck.CHANGES_INCONSISTENT, unreported_removal, MeshRepairRequest(mesh=c, actions=(A.REMOVE_DUPLICATE_FACES,)))
        added_without_fill = FakeKernel(honest(c, (A.FIX_WINDING,), vertex_origin=tuple(range(8)), face_origin=(None,) + tuple(range(1, 12)),
                                               removed_faces=(0,), actions=(RepairActionReport(action=A.FIX_WINDING, faces_removed=1, faces_added=1),)))
        self.assertCheck(RepairCheck.CHANGES_INCONSISTENT, added_without_fill, MeshRepairRequest(mesh=c, actions=(A.FIX_WINDING,)))

    def test_an_action_that_did_not_do_its_job_is_caught(self) -> None:
        broken = with_flipped(cube(), {0})
        lazy = FakeKernel(lambda r: MeshRepairResult(mesh=r.mesh, applied_actions=()))
        self.assertCheck(RepairCheck.ACTION_POSTCONDITION, lazy, MeshRepairRequest(mesh=broken, actions=(A.FIX_WINDING,)))
        holed = without(cube(), {0})
        self.assertCheck(RepairCheck.ACTION_POSTCONDITION, lazy, MeshRepairRequest(mesh=holed, actions=(A.FILL_HOLES,)))
        self.assertCheck(RepairCheck.ACTION_POSTCONDITION, lazy, MeshRepairRequest(mesh=inverted(cube()), actions=(A.ORIENT_OUTWARD,)))
        self.assertCheck(RepairCheck.ACTION_POSTCONDITION, lazy, MeshRepairRequest(mesh=soup(cube()), actions=(A.MERGE_COINCIDENT_VERTICES,)))
        self.assertEqual(set(REPAIR_POSTCONDITIONS), set(MeshRepairAction))

    def test_a_result_with_new_defects_is_caught(self) -> None:
        c = cube()
        worse = FakeKernel(lambda r: MeshRepairResult(mesh=merged(r.mesh, fin()), applied_actions=()))
        self.assertCheck(RepairCheck.DEFECT_INCREASED, worse, MeshRepairRequest(mesh=c, actions=(A.REMOVE_DUPLICATE_FACES,)))

    def test_new_self_crossings_are_caught_when_checked(self) -> None:
        c = cube()
        crossing = FakeKernel(lambda r: MeshRepairResult(mesh=merged(r.mesh, translated(cube(), 0.5, 0.5, 0.5)), applied_actions=()))
        request = MeshRepairRequest(mesh=c, actions=(A.REMOVE_DUPLICATE_FACES,))
        self.assertCheck(RepairCheck.SELF_CROSSING_INCREASED, crossing, request, MeshRepairVerificationPolicy(measure_surface_deviation=False, check_self_intersection=True))
        limited = MeshRepairVerificationPolicy(measure_surface_deviation=False, check_self_intersection=True, integrity_limits=IntegrityLimits(max_faces=5))
        self.assertCheck(RepairCheck.MEASUREMENT_INCOMPLETE, KERNEL, request, limited)

    def test_thresholds(self) -> None:
        box = subdivided_box(2)
        corner = {i for i, f in enumerate(box.faces) if any(box.vertices[v].to_tuple() == (0.0, 0.0, 0.0) for v in f.indices)}
        request = MeshRepairRequest(mesh=without(box, corner), actions=(A.FILL_HOLES,), max_hole_boundary_edges=12)
        self.assertCheck(RepairCheck.SURFACE_DEVIATION_EXCEEDED, KERNEL, request, MeshRepairVerificationPolicy(max_surface_deviation=1e-6))
        self.assertCheck(RepairCheck.MEASUREMENT_INCOMPLETE, KERNEL, request, MeshRepairVerificationPolicy(max_surface_deviation=1.0, max_point_triangle_tests=10))
        closed = MeshRepairRequest(mesh=inverted(cube()), actions=(A.ORIENT_OUTWARD,))
        self.assertCheck(RepairCheck.VOLUME_CHANGE_EXCEEDED, KERNEL, closed, MeshRepairVerificationPolicy(max_relative_volume_change=0.5))
        with self.assertRaises(ValidationError):
            MeshRepairVerificationPolicy(measure_surface_deviation=False, max_surface_deviation=1.0)

    def test_kernel_failures_keep_their_codes_and_nothing_is_returned(self) -> None:
        def explode(r: MeshRepairRequest) -> MeshRepairResult:
            raise MemoryError

        with self.assertRaises(GeometryKernelError) as caught:
            run_mesh_repair(FakeKernel(explode), MeshRepairRequest(mesh=cube(), actions=(A.FIX_WINDING,)))
        self.assertIs(caught.exception.code, Code.RESOURCE_LIMIT_EXCEEDED)
        claims_more = FakeKernel(lambda r: MeshRepairResult(mesh=r.mesh, applied_actions=(A.FIX_WINDING, A.FILL_HOLES)))
        with self.assertRaises(GeometryKernelError) as caught:
            run_mesh_repair(claims_more, MeshRepairRequest(mesh=cube(), actions=(A.FIX_WINDING,)))
        self.assertIs(caught.exception.code, Code.INVALID_KERNEL_RESULT)

    def test_a_kernel_without_a_record_is_still_checked(self) -> None:
        holed = without(cube(), {0})
        filler = FakeKernel(lambda r: MeshRepairResult(mesh=cube(), applied_actions=(A.FILL_HOLES,)))
        outcome = run_mesh_repair(filler, MeshRepairRequest(mesh=holed, actions=(A.FILL_HOLES,)), policy=QUICK)
        self.assertIsNone(outcome.changes)
        self.assertEqual(outcome.kernel.kernel_id, "fake-repair")

    def test_the_outcome_records_provenance_and_is_reproducible(self) -> None:
        m = with_extra_vertices(soup(cube()), [(5, 5, 5)])
        request = MeshRepairRequest(mesh=m, actions=(A.MERGE_COINCIDENT_VERTICES, A.REMOVE_UNREFERENCED_VERTICES))
        outcome = run_mesh_repair(KERNEL, request)
        self.assertEqual(outcome.input_digest, mesh_digest(m))
        self.assertEqual(outcome.output_digest, mesh_digest(outcome.mesh))
        self.assertEqual(outcome.kernel, KERNEL.info)
        self.assertEqual(outcome.requested_actions, request.actions)
        self.assertEqual(MeshRepairOutcome.model_validate_json(outcome.model_dump_json()), outcome)
        self.assertEqual(run_mesh_repair(KERNEL, request), outcome)
        self.assertEqual(outcome.integrity_before.topology.component_count, 12)
        self.assertEqual(outcome.remaining_defects, ())
        self.assertIn(RepairWarning.SELF_INTERSECTION_NOT_CHECKED, outcome.warnings)
        self.assertLess(outcome.comparison.surface_deviation.hausdorff_estimate, 1e-14)  # type: ignore[union-attr,operator]  # rounding of the area samples

    def test_the_outcome_does_not_depend_on_the_hash_seed(self) -> None:
        script = (
            "import sys\nsys.path.insert(0, 'tests')\n"
            "from repair_samples import soup, with_flipped, merged, translated, cube, without\n"
            "from shapein3d.geometry import DeterministicRepairKernel, MeshRepairRequest, run_mesh_repair\n"
            "m = merged(soup(with_flipped(cube(), {1})), translated(without(cube(), {4}), 3, 0, 0))\n"
            "o = run_mesh_repair(DeterministicRepairKernel(), MeshRepairRequest(mesh=m, actions=('merge_coincident_vertices', 'fix_winding', 'fill_holes', 'orient_outward')))\n"
            "print(o.output_digest.value, len(o.model_dump_json()))\n"
        )
        root = Path(__file__).resolve().parent.parent
        outputs = set()
        for seed in ("0", "1", "4242"):
            result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=300, cwd=root, env=dict(os.environ, PYTHONHASHSEED=seed))
            self.assertEqual(result.returncode, 0, result.stderr)
            outputs.add(result.stdout.strip())
        self.assertEqual(len(outputs), 1)

    def test_it_runs_in_the_base_installation_with_the_engines_blocked(self) -> None:
        script = (
            "import sys, importlib.abc\n"
            "class Block(importlib.abc.MetaPathFinder):\n"
            "    def find_spec(self, name, path, target=None):\n"
            "        if name.split('.')[0] in {'numpy', 'trimesh', 'manifold3d', 'scipy', 'PIL', 'networkx'}:\n"
            "            raise ImportError('blocked: ' + name)\n"
            "sys.meta_path.insert(0, Block())\n"
            "sys.path.insert(0, 'tests')\n"
            "from repair_samples import soup, cube\n"
            "from shapein3d.geometry import DeterministicRepairKernel, MeshRepairRequest, run_mesh_repair, assess_mesh_repair\n"
            "assess_mesh_repair(soup(cube()))\n"
            "o = run_mesh_repair(DeterministicRepairKernel(), MeshRepairRequest(mesh=soup(cube()), actions=('merge_coincident_vertices',)))\n"
            "assert o.mesh.vertex_count == 8\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in {'numpy', 'trimesh', 'manifold3d', 'scipy', 'PIL', 'networkx'})\n"
            "assert not loaded, loaded\n"
            "print('ok')\n"
        )
        root = Path(__file__).resolve().parent.parent
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=300, cwd=root)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_argument_types(self) -> None:
        with self.assertRaises(TypeError):
            run_mesh_repair(KERNEL, "request")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            run_mesh_repair(KERNEL, MeshRepairRequest(mesh=cube(), actions=(A.FIX_WINDING,)), policy="strict")  # type: ignore[arg-type]
        self.assertEqual(set(CHECK_HINTS), set(RepairCheck))
        for hint in CHECK_HINTS.values():
            self.assertNotRegex(hint, r"\d")


class AssessmentTests(unittest.TestCase):
    def test_a_preview_changes_nothing(self) -> None:
        m = with_extra_vertices(soup(with_flipped(cube(), {2})), [(4, 4, 4)])
        before = m.model_dump_json()
        assessment = assess_mesh_repair(m, tolerance=TolerancePolicy(coincident_vertex_ratio=1e-6), max_hole_boundary_edges=8)
        self.assertEqual(m.model_dump_json(), before)
        self.assertEqual(assess_mesh_repair(m, tolerance=TolerancePolicy(coincident_vertex_ratio=1e-6), max_hole_boundary_edges=8), assessment)
        self.assertEqual(MeshRepairAssessment.model_validate_json(assessment.model_dump_json()), assessment)

    def test_statuses_for_a_soup(self) -> None:
        assessment = assess_mesh_repair(soup(cube()))
        status = {a.action: a.status for a in assessment.actions}
        self.assertEqual([a.action for a in assessment.actions], list(MeshRepairAction))
        self.assertIs(status[A.MERGE_COINCIDENT_VERTICES], RepairActionStatus.APPLICABLE)
        self.assertIs(status[A.MERGE_NEAR_COINCIDENT_VERTICES], RepairActionStatus.NEEDS_PARAMETERS)
        self.assertIs(status[A.REMOVE_DUPLICATE_FACES], RepairActionStatus.NOT_NEEDED)
        fill = assessment.get(A.FILL_HOLES)
        self.assertIs(fill.status, RepairActionStatus.REFUSED)
        self.assertIs(fill.refusal, RepairRefusal.HOLE_CONFLICTS)
        self.assertIs(fill.error_code, Code.AMBIGUOUS_OPERATION)
        self.assertEqual(assessment.conservative_actions, (A.MERGE_COINCIDENT_VERTICES,))
        self.assertEqual(assessment.get(A.MERGE_COINCIDENT_VERTICES).report.vertices_merged, 28)  # type: ignore[union-attr]

    def test_conservative_and_authorization_required_proposals_are_separate(self) -> None:
        m = with_extra_vertices(inverted(without(cube(), {0})), [(7, 7, 7)])
        assessment = assess_mesh_repair(m)
        self.assertEqual(assessment.conservative_actions, (A.REMOVE_UNREFERENCED_VERTICES,))
        self.assertEqual(assessment.authorization_required_actions, (A.FILL_HOLES,))
        for a in assessment.actions:
            self.assertIs(a.safety, RepairSafety.CONSERVATIVE if a.action in (A.REMOVE_UNREFERENCED_VERTICES, A.REMOVE_DUPLICATE_FACES, A.MERGE_COINCIDENT_VERTICES, A.FIX_WINDING) else RepairSafety.AUTHORIZATION_REQUIRED)
        # orient_outward alone sees an open mesh, so it would do nothing; combined with fill_holes it would
        self.assertIs(assessment.get(A.ORIENT_OUTWARD).status, RepairActionStatus.NOT_NEEDED)
        combined = run_mesh_repair(KERNEL, MeshRepairRequest(mesh=m, actions=(A.FILL_HOLES, A.ORIENT_OUTWARD, A.REMOVE_UNREFERENCED_VERTICES)))
        self.assertEqual(combined.mesh.vertices, cube().vertices)
        self.assertEqual(combined.applied_actions, (A.FILL_HOLES, A.ORIENT_OUTWARD, A.REMOVE_UNREFERENCED_VERTICES))
        self.assertEqual(combined.comparison.output.signed_volume, 1.0)

    def test_unrepairable_defects_are_listed(self) -> None:
        assessment = assess_mesh_repair(merged(fin(), translated(cube(), 3, 0, 0), translated(cube(), 3.5, 0.5, 0.5)), check_self_intersection=True)
        self.assertIn("non_manifold_edge", assessment.unrepairable_defects)
        self.assertIn("self_intersection_crossing", assessment.unrepairable_defects)
        defect = next(d for d in assessment.defects if d.code == "non_manifold_edge")
        self.assertEqual(defect.actions, ())
        self.assertFalse(defect.repairable)

    def test_refusals_and_ambiguity_are_reported(self) -> None:
        self.assertIs(assess_mesh_repair(touching_nested_cubes()).get(A.ORIENT_OUTWARD).refusal, RepairRefusal.NESTING_UNRESOLVED)
        bowtie = assess_mesh_repair(bowtie_cone(), max_hole_boundary_edges=4).get(A.FILL_HOLES)
        self.assertIs(bowtie.refusal, RepairRefusal.HOLE_NOT_TRIANGULABLE)
        sheet = assess_mesh_repair(grid_sheet(2)).get(A.FILL_HOLES)
        self.assertIs(sheet.status, RepairActionStatus.NOT_NEEDED)
        self.assertEqual(sheet.skips[0].reason, "hole_above_limit")
        pinch = assess_mesh_repair(two_cubes_sharing_a_vertex())
        self.assertIn(A.SPLIT_NON_MANIFOLD_VERTICES, pinch.authorization_required_actions)
        self.assertIs(assess_mesh_repair(cube(), kernel=DeterministicRepairKernel(max_faces=5)).get(A.FIX_WINDING).error_code, Code.RESOURCE_LIMIT_EXCEEDED)

    def test_argument_types(self) -> None:
        with self.assertRaises(TypeError):
            assess_mesh_repair("mesh")  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            assess_mesh_repair(cube(), max_hole_boundary_edges=2)


class SizeTests(unittest.TestCase):
    def test_a_larger_soup_is_repaired_within_its_budget(self) -> None:
        s = soup(icosphere(3))
        outcome = run_mesh_repair(KERNEL, MeshRepairRequest(mesh=s, actions=(A.MERGE_COINCIDENT_VERTICES, A.FIX_WINDING, A.ORIENT_OUTWARD)), policy=QUICK)
        self.assertTrue(outcome.comparison.output.topology.is_watertight)
        self.assertEqual(outcome.mesh.vertex_count, icosphere(3).vertex_count)
        self.assertGreater(outcome.comparison.output.signed_volume, 0)  # type: ignore[operator]
        self.assertEqual(mesh([v.to_tuple() for v in outcome.mesh.vertices], [f.indices for f in outcome.mesh.faces]), outcome.mesh)


if __name__ == "__main__":
    unittest.main()
