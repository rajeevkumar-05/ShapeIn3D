"""Tests of mesh repair (M008-T04): the request contract and ``DeterministicRepairKernel``.

Pure Python. Each defective fixture is a known-good mesh with a stated change (``repair_samples``),
so a correct repair is known exactly. Results are checked with SDK analyses, and every successful
call goes through ``run_mesh_repair``, which audits the kernel's own record of its changes.
"""

import json
import random
from collections import Counter
import unittest

from pydantic import ValidationError

from geometry_samples import icosphere
from repair_samples import (
    bowtie_cone,
    cube,
    cube_with_hole_through_a_vertex,
    fin,
    grid_sheet,
    hollow_cube,
    inverted,
    jittered_soup,
    merged,
    mesh,
    mobius_strip,
    parallel_sheets,
    rebuilt,
    soup,
    subdivided_box,
    tetrahedron,
    thin_plate,
    three_level_nest,
    touching_nested_cubes,
    translated,
    two_cubes_sharing_a_vertex,
    two_cubes_sharing_an_edge,
    with_extra_vertices,
    with_flipped,
    without,
)
from shapein3d.geometry import (
    DeterministicRepairKernel,
    GeometryKernel,
    GeometryKernelError,
    GeometryKernelErrorCode,
    KernelCapability,
    Mesh3D,
    MeshBooleanKernel,
    MeshRepairAction,
    MeshRepairChanges,
    MeshRepairKernel,
    MeshRepairRequest,
    MeshRepairResult,
    MeshSimplificationKernel,
    MeshTransformKernel,
    RepairRefusal,
    RepairSkipReason,
    TolerancePolicy,
    analyze_integrity,
    analyze_topology,
    apply_mesh_repair,
    mesh_signed_volume,
    run_mesh_repair,
    validate_mesh,
)
from shapein3d.geometry.operations import REPAIR_EXECUTION_ORDER
from shapein3d.geometry.repair import ACTION_SAFETY, CONSERVATIVE_ACTIONS, REFUSAL_CODES, REFUSAL_HINTS, RepairSafety

A = MeshRepairAction
Code = GeometryKernelErrorCode
KERNEL = DeterministicRepairKernel()


def request(m: Mesh3D, *actions: str, **parameters: object) -> MeshRepairRequest:
    return MeshRepairRequest(mesh=m, actions=actions, **parameters)  # type: ignore[arg-type]


def repair(m: Mesh3D, *actions: str, **parameters: object):  # type: ignore[no-untyped-def]
    return run_mesh_repair(KERNEL, request(m, *actions, **parameters))


class RefusalAssertions(unittest.TestCase):
    def assertRefused(self, reason: RepairRefusal, m: Mesh3D, *actions: str, kernel: DeterministicRepairKernel = KERNEL, **parameters: object) -> None:
        with self.assertRaises(GeometryKernelError) as caught:
            apply_mesh_repair(kernel, request(m, *actions, **parameters))
        self.assertIs(caught.exception.code, REFUSAL_CODES[reason])
        self.assertEqual(caught.exception.hint, REFUSAL_HINTS[reason])


# -- the contracts ---------------------------------------------------------------------------


class RequestContractTests(unittest.TestCase):
    def test_a_request_and_result_written_before_m008_t04_still_validate(self) -> None:
        data = {"mesh": json.loads(cube().model_dump_json()), "actions": ["fix_winding", "fill_holes"]}
        old = MeshRepairRequest.model_validate_json(json.dumps(data))
        self.assertIsNone(old.tolerance)
        self.assertIsNone(old.max_hole_boundary_edges)
        result = MeshRepairResult.model_validate_json(json.dumps({"mesh": data["mesh"], "applied_actions": []}))
        self.assertIsNone(result.changes)

    def test_serialization_is_pinned_and_round_trips(self) -> None:
        r = MeshRepairRequest(
            mesh=tetrahedron(), actions=(A.MERGE_NEAR_COINCIDENT_VERTICES, A.FILL_HOLES),
            tolerance=TolerancePolicy(coincident_vertex_ratio=1e-6), max_hole_boundary_edges=12,
        )
        data = json.loads(r.model_dump_json())
        self.assertEqual(list(data), ["mesh", "actions", "tolerance", "max_hole_boundary_edges"])
        self.assertEqual(data["tolerance"], {"thin_triangle_ratio": None, "coincident_vertex_ratio": 1e-6})
        self.assertEqual(MeshRepairRequest.model_validate_json(r.model_dump_json()), r)

    def test_parameters_are_required_by_and_only_allowed_with_their_action(self) -> None:
        with self.assertRaisesRegex(ValidationError, "needs tolerance"):
            request(cube(), "merge_near_coincident_vertices")
        with self.assertRaisesRegex(ValidationError, "needs tolerance"):
            request(cube(), "merge_near_coincident_vertices", tolerance=TolerancePolicy(thin_triangle_ratio=0.1))
        with self.assertRaisesRegex(ValidationError, "only used by merge_near"):
            request(cube(), "merge_coincident_vertices", tolerance=TolerancePolicy(coincident_vertex_ratio=0.01))
        with self.assertRaisesRegex(ValidationError, "only used by fill_holes"):
            request(cube(), "fix_winding", max_hole_boundary_edges=8)
        for bad in (2, 0, 1001, True, 4.0, "8"):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                request(cube(), "fill_holes", max_hole_boundary_edges=bad)

    def test_actions_that_undo_each_other_are_rejected(self) -> None:
        for weld in ("merge_coincident_vertices", "merge_near_coincident_vertices"):
            extra = {"tolerance": TolerancePolicy(coincident_vertex_ratio=0.01)} if "near" in weld else {}
            with self.subTest(weld=weld), self.assertRaisesRegex(ValidationError, "undo each other"):
                request(cube(), weld, "split_non_manifold_vertices", **extra)

    def test_changes_must_describe_the_result_mesh(self) -> None:
        good = MeshRepairChanges(vertex_origin=tuple(range(8)), face_origin=tuple(range(12)))
        MeshRepairResult(mesh=cube(), applied_actions=(), changes=good)
        with self.assertRaisesRegex(ValidationError, "one origin"):
            MeshRepairResult(mesh=cube(), applied_actions=(), changes=MeshRepairChanges(vertex_origin=(0,), face_origin=()))
        with self.assertRaisesRegex(ValidationError, "exactly once"):
            MeshRepairResult(mesh=cube(), applied_actions=(A.FIX_WINDING,), changes=good)
        for bad in (
            {"removed_faces": (3, 1)},
            {"merged_vertices": ((2, 2),)},
            {"face_origin": tuple([0] * 12)},
            {"flipped_faces": (12,)},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                MeshRepairChanges(**{"vertex_origin": tuple(range(8)), "face_origin": tuple(range(12)), **bad})  # type: ignore[arg-type]

    def test_invalid_face_references_cannot_reach_a_repair(self) -> None:
        # Mesh3D refuses them at construction, so no repair request can carry them.
        with self.assertRaises(ValidationError):
            mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 3)])

    def test_the_safety_table(self) -> None:
        self.assertEqual(set(ACTION_SAFETY), set(MeshRepairAction))
        self.assertEqual(
            set(CONSERVATIVE_ACTIONS),
            {A.REMOVE_UNREFERENCED_VERTICES, A.REMOVE_DUPLICATE_FACES, A.MERGE_COINCIDENT_VERTICES, A.FIX_WINDING},
        )
        for action in (A.MERGE_NEAR_COINCIDENT_VERTICES, A.FILL_HOLES, A.ORIENT_OUTWARD, A.SPLIT_NON_MANIFOLD_VERTICES, A.REMOVE_DEGENERATE_FACES, A.REMOVE_REVERSED_DUPLICATE_FACES):
            self.assertIs(ACTION_SAFETY[action], RepairSafety.AUTHORIZATION_REQUIRED)
        self.assertEqual(set(REPAIR_EXECUTION_ORDER), set(MeshRepairAction))
        self.assertEqual(set(REFUSAL_CODES), set(RepairRefusal))
        self.assertEqual(set(REFUSAL_HINTS), set(RepairRefusal))
        for hint in REFUSAL_HINTS.values():
            self.assertTrue(hint.endswith("."))
            self.assertNotRegex(hint, r"\d")


class KernelDescriptionTests(unittest.TestCase):
    def test_it_declares_exactly_mesh_repair(self) -> None:
        self.assertEqual(KERNEL.info.kernel_id, "shapein3d-repair")
        self.assertEqual(KERNEL.info.capabilities, (KernelCapability.MESH_REPAIR,))
        self.assertIsInstance(KERNEL, GeometryKernel)
        self.assertIsInstance(KERNEL, MeshRepairKernel)
        for other in (MeshTransformKernel, MeshBooleanKernel, MeshSimplificationKernel):
            self.assertNotIsInstance(KERNEL, other)

    def test_limits_must_be_positive_integers(self) -> None:
        for name in ("max_vertices", "max_faces", "work_budget"):
            for bad in (0, -1, True, 1.5, "10", None):
                with self.subTest(name=name, bad=bad), self.assertRaises(ValueError):
                    DeterministicRepairKernel(**{name: bad})  # type: ignore[arg-type]

    def test_a_direct_call_needs_a_request(self) -> None:
        with self.assertRaises(TypeError):
            KERNEL.repair_mesh(cube())  # type: ignore[arg-type]


# -- structural cleanup --------------------------------------------------------------------------


class StructuralCleanupTests(RefusalAssertions):
    def test_unreferenced_vertices_are_removed_and_reported(self) -> None:
        m = with_extra_vertices(cube(), [(5.0, 5.0, 5.0), (-1.0, 2.0, 3.0)])
        outcome = repair(m, "remove_unreferenced_vertices")
        self.assertEqual(outcome.mesh, cube())
        self.assertEqual(outcome.changes.removed_vertices, (8, 9))  # type: ignore[union-attr]
        self.assertEqual(outcome.changes.actions[0].vertices_removed, 2)  # type: ignore[union-attr]
        self.assertFalse(validate_mesh(outcome.mesh).has("unreferenced_vertex"))  # type: ignore[arg-type]

    def test_isolated_vertices_in_the_middle_are_removed_and_indices_stay_valid(self) -> None:
        c = cube()
        vertices = [c.vertices[0].to_tuple(), (9.0, 9.0, 9.0)] + [v.to_tuple() for v in c.vertices[1:]]
        faces = [tuple(i if i == 0 else i + 1 for i in f.indices) for f in c.faces]
        outcome = repair(mesh(vertices, faces), "remove_unreferenced_vertices")
        self.assertEqual(outcome.mesh, c)
        self.assertEqual(outcome.changes.vertex_origin, (0, 2, 3, 4, 5, 6, 7, 8))  # type: ignore[union-attr]

    def test_duplicate_faces_are_removed_and_rotations_count(self) -> None:
        c = cube()
        a, b, cc = c.faces[3].indices
        m = rebuilt(c, faces=[f.indices for f in c.faces] + [c.faces[0].indices, (b, cc, a)])
        outcome = repair(m, "remove_duplicate_faces")
        self.assertEqual(outcome.mesh, c)
        self.assertEqual(outcome.changes.removed_faces, (12, 13))  # type: ignore[union-attr]

    def test_reversed_duplicates_need_their_own_action_and_the_earliest_is_kept(self) -> None:
        c = cube()
        m = rebuilt(c, faces=[f.indices for f in c.faces] + [c.faces[5].flipped().indices])
        self.assertEqual(repair(m, "remove_duplicate_faces").applied_actions, ())
        outcome = repair(m, "remove_reversed_duplicate_faces")
        self.assertEqual(outcome.mesh, c)
        self.assertEqual(outcome.changes.removed_faces, (12,))  # type: ignore[union-attr]

    def test_degenerate_triangles_are_removed_only_when_authorized(self) -> None:
        sheet = grid_sheet(2)
        m = rebuilt(sheet, vertices=[v.to_tuple() for v in sheet.vertices] + [(0.25, 0.0, 0.0)], faces=[f.indices for f in sheet.faces] + [(0, 1, 9)])
        self.assertEqual(repair(m, "remove_duplicate_faces", "remove_unreferenced_vertices").mesh.face_count, 9)
        outcome = repair(m, "remove_degenerate_faces", "remove_unreferenced_vertices")
        self.assertEqual(outcome.mesh, sheet)
        self.assertEqual(outcome.changes.removed_faces, (8,))  # type: ignore[union-attr]
        self.assertEqual(outcome.changes.removed_vertices, (9,))  # type: ignore[union-attr]

    def test_unaffected_geometry_is_kept_exactly(self) -> None:
        sphere = icosphere(2)
        m = with_extra_vertices(rebuilt(sphere, faces=[f.indices for f in sphere.faces] + [sphere.faces[7].indices]), [(3.0, 3.0, 3.0)])
        outcome = repair(m, "remove_duplicate_faces", "remove_unreferenced_vertices")
        self.assertEqual(outcome.mesh, sphere)
        self.assertEqual(outcome.comparison.max_bounds_change, 0.0)
        self.assertNotIn("bounds_changed", outcome.warnings)


# -- welding --------------------------------------------------------------------------------------


class WeldingTests(RefusalAssertions):
    def test_exact_welding_of_a_triangle_soup(self) -> None:
        s = soup(cube())
        self.assertFalse(analyze_topology(s).is_watertight)
        outcome = repair(s, "merge_coincident_vertices")
        self.assertTrue(analyze_topology(outcome.mesh).is_watertight)
        self.assertEqual(outcome.mesh.vertex_count, 8)
        self.assertEqual(mesh_signed_volume(outcome.mesh, exact=True), 1.0)
        self.assertEqual(len(outcome.changes.merged_vertices), 28)  # type: ignore[union-attr]
        first: dict[tuple[float, float, float], int] = {}
        for i, v in enumerate(s.vertices):
            first.setdefault(v.to_tuple(), i)
        changed = sum(1 for f in s.faces if any(first[s.vertices[i].to_tuple()] != i for i in f.indices))
        self.assertEqual(outcome.changes.actions[0].faces_modified, changed)  # type: ignore[union-attr]
        coordinates = {v.to_tuple() for v in s.vertices}
        self.assertTrue(all(v.to_tuple() in coordinates for v in outcome.mesh.vertices))

    def test_welding_that_creates_a_non_manifold_edge_or_vertex_is_refused(self) -> None:
        self.assertRefused(RepairRefusal.WELD_CREATES_NON_MANIFOLD, two_cubes_sharing_an_edge(), "merge_coincident_vertices")
        self.assertRefused(RepairRefusal.WELD_CREATES_NON_MANIFOLD, soup(two_cubes_sharing_a_vertex()), "merge_coincident_vertices")

    def test_a_weld_that_collapses_a_zero_area_face_needs_authorization(self) -> None:
        sheet = grid_sheet(1)
        m = rebuilt(sheet, vertices=[v.to_tuple() for v in sheet.vertices] + [(1.0, 0.0, 0.0)], faces=[f.indices for f in sheet.faces] + [(0, 1, 4)])
        self.assertRefused(RepairRefusal.WELD_NEEDS_DEGENERATE_REMOVAL, m, "merge_coincident_vertices")
        outcome = repair(m, "merge_coincident_vertices", "remove_degenerate_faces")
        self.assertEqual(outcome.mesh, sheet)

    def test_tolerance_welding_needs_an_explicit_tolerance_and_uses_it(self) -> None:
        jittered = jittered_soup(cube(), 1e-9, seed=7)
        self.assertFalse(analyze_topology(repair(jittered, "merge_coincident_vertices").mesh).is_watertight)
        outcome = repair(jittered, "merge_near_coincident_vertices", tolerance=TolerancePolicy(coincident_vertex_ratio=1e-6))
        self.assertTrue(analyze_topology(outcome.mesh).is_watertight)
        self.assertEqual(outcome.mesh.vertex_count, 8)
        self.assertLess(outcome.comparison.relative_volume_change or 0.0, 1e-6)
        too_small = repair(jittered, "merge_near_coincident_vertices", tolerance=TolerancePolicy(coincident_vertex_ratio=1e-12))
        self.assertEqual(too_small.applied_actions, ())

    def test_near_coincident_detection_and_welding_agree(self) -> None:
        jittered = jittered_soup(icosphere(1), 1e-8, seed=3)
        tolerance = TolerancePolicy(coincident_vertex_ratio=1e-6)
        self.assertTrue(analyze_integrity(jittered, tolerance=tolerance, check_self_intersection=False).has("near_coincident_vertices"))  # type: ignore[arg-type]
        outcome = repair(jittered, "merge_near_coincident_vertices", tolerance=tolerance)
        self.assertFalse(outcome.integrity_after.has("near_coincident_vertices"))  # type: ignore[arg-type]

    def test_a_thin_structure_is_never_collapsed(self) -> None:
        self.assertRefused(
            RepairRefusal.WELD_COLLAPSES_FACE, thin_plate(0.01), "merge_near_coincident_vertices", "remove_degenerate_faces",
            tolerance=TolerancePolicy(coincident_vertex_ratio=0.02),
        )

    def test_closely_spaced_distinct_surfaces_are_not_joined(self) -> None:
        self.assertRefused(
            RepairRefusal.WELD_CREATES_NON_MANIFOLD, parallel_sheets(0.001), "merge_near_coincident_vertices",
            tolerance=TolerancePolicy(coincident_vertex_ratio=0.01),
        )
        # below the gap the sheets are left alone
        outcome = repair(parallel_sheets(0.001), "merge_near_coincident_vertices", tolerance=TolerancePolicy(coincident_vertex_ratio=1e-4))
        self.assertEqual(outcome.applied_actions, ())

    def test_a_chain_wider_than_the_tolerance_is_refused(self) -> None:
        chain = mesh([(0.0, 0, 0), (0.6, 0, 0), (1.2, 0, 0), (0, 100, 0), (0, 0, 100)], [(0, 3, 4), (1, 4, 3), (2, 3, 4)])
        self.assertRefused(RepairRefusal.WELD_CHAIN, chain, "merge_near_coincident_vertices", tolerance=TolerancePolicy(coincident_vertex_ratio=0.007))

    def test_a_weld_that_flips_a_face_is_refused(self) -> None:
        # The line through vertices 1 and 2 passes between vertex 0 and vertex 3, which are 0.001 apart.
        # Welding 3 into 0 would move a corner of face (3, 1, 2) across that line and flip the face.
        m = mesh([(0.0, 0.0, 0.0), (0.0005, -1.0, 0.0), (0.0005, 1.0, 0.0), (0.001, 0.0, 0.0), (-1.0, 0.0, 0.0)], [(3, 1, 2), (0, 4, 1)])
        self.assertRefused(RepairRefusal.WELD_DISTORTS_FACE, m, "merge_near_coincident_vertices", tolerance=TolerancePolicy(coincident_vertex_ratio=0.001))

    def test_topology_changes_from_a_weld_are_reported(self) -> None:
        outcome = repair(soup(cube()), "merge_coincident_vertices")
        self.assertIn("topology_changed", outcome.warnings)
        self.assertEqual(outcome.comparison.input.topology.component_count, 12)
        self.assertEqual(outcome.comparison.output.topology.component_count, 1)

    def test_the_tolerance_weld_has_a_work_budget(self) -> None:
        self.assertRefused(
            RepairRefusal.WORK_BUDGET, jittered_soup(icosphere(2), 1e-9, seed=1), "merge_near_coincident_vertices",
            kernel=DeterministicRepairKernel(work_budget=50), tolerance=TolerancePolicy(coincident_vertex_ratio=1e-6),
        )


# -- orientation -----------------------------------------------------------------------------------


class OrientationTests(RefusalAssertions):
    def test_consistent_winding_is_left_alone(self) -> None:
        self.assertEqual(repair(cube(), "fix_winding", "orient_outward").applied_actions, ())

    def test_inconsistent_faces_are_flipped_to_the_majority(self) -> None:
        outcome = repair(with_flipped(cube(), {0, 7}), "fix_winding")
        self.assertEqual(outcome.mesh, cube())
        self.assertEqual(outcome.changes.flipped_faces, (0, 7))  # type: ignore[union-attr]

    def test_components_are_fixed_independently(self) -> None:
        sphere = icosphere(1)
        m = merged(with_flipped(cube(), {3}), translated(with_flipped(sphere, {0, 1, 2}), 4, 0, 0), translated(inverted(cube()), 8, 0, 0))
        outcome = repair(m, "fix_winding")
        self.assertTrue(analyze_topology(outcome.mesh).is_consistently_oriented)
        self.assertEqual(outcome.changes.flipped_faces, (3, 12, 13, 14))  # type: ignore[union-attr]
        oriented = repair(m, "fix_winding", "orient_outward")
        self.assertGreater(mesh_signed_volume(oriented.mesh), 0)  # type: ignore[arg-type]
        self.assertEqual(oriented.comparison.output.signed_volume, oriented.comparison.output.signed_volume)

    def test_an_inside_out_mesh_is_only_turned_with_orient_outward(self) -> None:
        self.assertEqual(repair(inverted(cube()), "fix_winding").applied_actions, ())
        outcome = repair(inverted(cube()), "orient_outward")
        self.assertEqual(outcome.mesh, cube())

    def test_equal_halves_are_ambiguous_unless_orient_outward_decides(self) -> None:
        c = cube()
        low_sides = {i for i, f in enumerate(c.faces) if any(all(c.vertices[v].to_tuple()[k] == 0 for v in f.indices) for k in range(3))}
        half = with_flipped(c, low_sides)
        self.assertRefused(RepairRefusal.WINDING_TIE, half, "fix_winding")
        self.assertEqual(repair(half, "fix_winding", "orient_outward").mesh, c)
        two = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)], [(0, 1, 2), (1, 2, 3)])
        self.assertRefused(RepairRefusal.WINDING_TIE, two, "fix_winding", "orient_outward")  # open: orient cannot decide

    def test_orient_outward_needs_consistent_winding(self) -> None:
        self.assertRefused(RepairRefusal.ORIENTATION_NEEDS_CONSISTENT_WINDING, with_flipped(cube(), {0}), "orient_outward")

    def test_open_surfaces_are_not_flipped_and_the_skip_is_reported(self) -> None:
        sheet = inverted(grid_sheet(3))
        outcome = repair(sheet, "orient_outward")
        self.assertEqual(outcome.mesh, sheet)
        (skip,) = outcome.changes.skips  # type: ignore[union-attr]
        self.assertIs(skip.reason, RepairSkipReason.OPEN_COMPONENT_NOT_ORIENTED)
        self.assertIn("parts_left_alone", outcome.warnings)

    def test_nesting_decides_the_direction_of_a_cavity(self) -> None:
        outcome = repair(hollow_cube(), "orient_outward")
        self.assertEqual(mesh_signed_volume(outcome.mesh, exact=True), 1.0 - 0.125)
        nest = repair(three_level_nest(), "orient_outward")
        self.assertEqual(mesh_signed_volume(nest.mesh, exact=True), 9.0**3 - 5.0**3 + 1.0)

    def test_ambiguous_nesting_and_zero_volume_are_refused(self) -> None:
        self.assertRefused(RepairRefusal.NESTING_UNRESOLVED, touching_nested_cubes(), "orient_outward")
        flat = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2), (0, 2, 1)])
        self.assertRefused(RepairRefusal.ZERO_VOLUME, flat, "orient_outward")

    def test_a_non_orientable_surface_is_unsupported(self) -> None:
        self.assertRefused(RepairRefusal.NON_ORIENTABLE, mobius_strip(), "fix_winding")
        self.assertIs(REFUSAL_CODES[RepairRefusal.NON_ORIENTABLE], Code.UNSUPPORTED_OPERATION)

    def test_the_containment_test_has_a_work_budget(self) -> None:
        self.assertRefused(RepairRefusal.WORK_BUDGET, hollow_cube(), "orient_outward", kernel=DeterministicRepairKernel(work_budget=10))


# -- holes ------------------------------------------------------------------------------------------


class HoleFillingTests(RefusalAssertions):
    def test_a_triangular_hole_is_filled_with_the_missing_face(self) -> None:
        c = cube()
        outcome = repair(without(c, {4}), "fill_holes")
        self.assertTrue(analyze_topology(outcome.mesh).is_watertight)
        self.assertEqual(mesh_signed_volume(outcome.mesh, exact=True), 1.0)
        self.assertEqual(outcome.changes.added_faces, (11,))  # type: ignore[union-attr]
        self.assertEqual(outcome.changes.actions[0].faces_added, 1)  # type: ignore[union-attr]
        self.assertEqual(outcome.mesh.vertex_count, 8)

    def test_a_polygonal_hole_needs_a_large_enough_limit(self) -> None:
        box = subdivided_box(4)
        holed = without(box, {0, 1})
        outcome = repair(holed, "fill_holes")
        self.assertEqual(outcome.applied_actions, ())
        self.assertIs(outcome.changes.skips[0].reason, RepairSkipReason.HOLE_ABOVE_LIMIT)  # type: ignore[union-attr]
        filled = repair(holed, "fill_holes", max_hole_boundary_edges=4)
        self.assertEqual(mesh_signed_volume(filled.mesh, exact=True), 1.0)

    def test_several_holes_are_filled_and_large_ones_are_kept(self) -> None:
        box = subdivided_box(4)
        bottom = [i for i, f in enumerate(box.faces) if all(box.vertices[v].z == 0 for v in f.indices)]
        top_pair = [i for i, f in enumerate(box.faces) if all(box.vertices[v].z == 1 for v in f.indices)][:2]
        side = next(i for i, f in enumerate(box.faces) if all(box.vertices[v].x == 1 and 0.25 <= box.vertices[v].y <= 0.75 and 0.25 <= box.vertices[v].z <= 0.75 for v in f.indices))
        holed = without(box, set(bottom) | set(top_pair) | {side})
        outcome = repair(holed, "fill_holes", max_hole_boundary_edges=4)
        sizes_after = outcome.comparison.output.boundary_loop_count
        self.assertEqual(outcome.comparison.input.boundary_loop_count, 3)
        self.assertEqual(sizes_after, 1)  # the missing bottom (16 edges) stays open
        self.assertEqual(outcome.changes.skips[0].count, 1)  # type: ignore[union-attr]
        self.assertEqual(outcome.changes.actions[0].faces_added, 2 + 1)  # type: ignore[union-attr]

    def test_a_non_planar_boundary_is_filled_and_its_effect_measured(self) -> None:
        box = subdivided_box(2)
        corner = [i for i, f in enumerate(box.faces) if any(box.vertices[v].to_tuple() == (0.0, 0.0, 0.0) for v in f.indices)]
        outcome = repair(without(box, set(corner)), "fill_holes", max_hole_boundary_edges=12)
        self.assertTrue(analyze_topology(outcome.mesh).is_watertight)
        self.assertLess(outcome.comparison.output.signed_volume, 1.0)  # type: ignore[operator]
        self.assertGreater(outcome.comparison.surface_deviation.hausdorff_estimate, 0.0)  # type: ignore[union-attr,operator]
        self.assertIn("volume_changed", outcome.warnings)

    def test_open_surfaces_stay_open_without_permission_or_above_the_limit(self) -> None:
        sheet = grid_sheet(4)
        self.assertEqual(repair(sheet, "remove_duplicate_faces", "fix_winding").mesh, sheet)
        self.assertEqual(repair(sheet, "fill_holes", max_hole_boundary_edges=15).mesh, sheet)

    def test_invalid_boundaries_are_refused(self) -> None:
        self.assertRefused(RepairRefusal.HOLE_NOT_SIMPLE, cube_with_hole_through_a_vertex(), "fill_holes", max_hole_boundary_edges=8)
        self.assertRefused(RepairRefusal.HOLE_NOT_TRIANGULABLE, bowtie_cone(), "fill_holes", max_hole_boundary_edges=4)
        lone = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])
        self.assertRefused(RepairRefusal.HOLE_CONFLICTS, lone, "fill_holes")
        self.assertRefused(RepairRefusal.HOLE_CONFLICTS, soup(cube()), "fill_holes")

    def test_filling_that_would_enclose_no_volume_is_refused(self) -> None:
        square = mesh([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [(0, 1, 3), (1, 2, 3)])
        with self.assertRaises(GeometryKernelError) as caught:
            apply_mesh_repair(KERNEL, request(square, "fill_holes", max_hole_boundary_edges=4))
        self.assertIn(caught.exception.hint, (REFUSAL_HINTS[RepairRefusal.HOLE_ENCLOSES_NO_VOLUME], REFUSAL_HINTS[RepairRefusal.HOLE_CONFLICTS]))

    def test_hole_filling_has_a_work_budget(self) -> None:
        box = subdivided_box(8)
        bottom = {i for i, f in enumerate(box.faces) if all(box.vertices[v].z == 0 for v in f.indices)}
        self.assertRefused(RepairRefusal.WORK_BUDGET, without(box, bottom), "fill_holes", kernel=DeterministicRepairKernel(work_budget=100), max_hole_boundary_edges=32)


# -- non-manifold cases --------------------------------------------------------------------------------


class NonManifoldTests(RefusalAssertions):
    def test_a_non_manifold_vertex_is_split(self) -> None:
        m = two_cubes_sharing_a_vertex()
        outcome = repair(m, "split_non_manifold_vertices")
        self.assertFalse(outcome.integrity_after.has("non_manifold_vertex"))  # type: ignore[arg-type]
        self.assertEqual(outcome.changes.actions[0].vertices_added, 1)  # type: ignore[union-attr]
        self.assertEqual(outcome.comparison.output.topology.component_count, 2)  # the cubes no longer share an index
        self.assertIn("topology_changed", outcome.warnings)
        self.assertTrue(outcome.integrity_after.has("coincident_vertices"))  # type: ignore[arg-type]
        self.assertEqual(mesh_signed_volume(outcome.mesh, exact=True), 2.0)

    def test_a_non_manifold_edge_is_not_repaired_by_anything(self) -> None:
        f = fin()
        for action in MeshRepairAction:
            if action is A.MERGE_NEAR_COINCIDENT_VERTICES:
                continue
            with self.subTest(action=action):
                try:
                    outcome = repair(f, action.value)
                except GeometryKernelError:
                    continue
                self.assertTrue(outcome.integrity_after.has("non_manifold_edge"))  # type: ignore[arg-type]


# -- limits and safety -------------------------------------------------------------------------------


class SafetyTests(RefusalAssertions):
    def test_inputs_above_the_limits_are_refused(self) -> None:
        self.assertRefused(RepairRefusal.INPUT_TOO_LARGE, icosphere(2), "fix_winding", kernel=DeterministicRepairKernel(max_faces=319))
        self.assertRefused(RepairRefusal.INPUT_TOO_LARGE, icosphere(2), "fix_winding", kernel=DeterministicRepairKernel(max_vertices=161))

    def test_coordinates_too_extreme_for_the_tolerance(self) -> None:
        m = mesh([(-1.5e308, 0, 0), (1.5e308, 0, 0), (0, 1, 0)], [(0, 1, 2)])
        self.assertRefused(RepairRefusal.NUMERIC_RANGE, m, "merge_near_coincident_vertices", tolerance=TolerancePolicy(coincident_vertex_ratio=0.1))

    def test_the_input_is_never_changed(self) -> None:
        cases = [
            (soup(cube()), ("merge_coincident_vertices", "remove_unreferenced_vertices")),
            (with_flipped(cube(), {1}), ("fix_winding", "orient_outward")),
            (without(cube(), {2}), ("fill_holes",)),
            (two_cubes_sharing_a_vertex(), ("split_non_manifold_vertices",)),
            (touching_nested_cubes(), ("orient_outward",)),  # refused
        ]
        for m, actions in cases:
            before = m.model_dump_json()
            r = request(m, *actions)
            try:
                run_mesh_repair(KERNEL, r)
            except GeometryKernelError:
                pass
            self.assertEqual(m.model_dump_json(), before)
            self.assertEqual(r.mesh.model_dump_json(), before)

    def test_only_listed_actions_run_and_in_the_fixed_order(self) -> None:
        m = with_extra_vertices(without(with_flipped(soup(cube()), {0}), {5}), [(9, 9, 9)])
        outcome = repair(m, "remove_unreferenced_vertices", "fix_winding", "merge_coincident_vertices")
        self.assertEqual(outcome.applied_actions, (A.MERGE_COINCIDENT_VERTICES, A.FIX_WINDING, A.REMOVE_UNREFERENCED_VERTICES))
        self.assertTrue(outcome.integrity_after.has("open_boundary"))  # type: ignore[arg-type]  # the hole is not filled
        self.assertEqual(outcome.mesh.face_count, 11)

    def test_the_result_is_deterministic(self) -> None:
        m = merged(jittered_soup(icosphere(1), 1e-9, seed=5), translated(with_flipped(cube(), {2, 9}), 3, 0, 0))
        r = request(m, "merge_near_coincident_vertices", "fix_winding", "orient_outward", tolerance=TolerancePolicy(coincident_vertex_ratio=1e-6))
        first, second = run_mesh_repair(KERNEL, r), run_mesh_repair(DeterministicRepairKernel(), r)
        self.assertEqual(first, second)
        self.assertEqual(first.model_dump_json(), second.model_dump_json())

    def test_seeded_random_defects_never_give_an_unchecked_result(self) -> None:
        rng = random.Random(20261118)
        allowed = {Code.AMBIGUOUS_OPERATION, Code.UNSUPPORTED_OPERATION, Code.RESOURCE_LIMIT_EXCEEDED, Code.INVALID_GEOMETRY_INPUT}
        bases = [cube(), icosphere(1), subdivided_box(2), grid_sheet(3), two_cubes_sharing_a_vertex(), hollow_cube()]
        outcomes: Counter[str] = Counter()
        for case in range(40):
            m = rng.choice(bases)
            faces = [f.indices for f in m.faces]
            faces = [tuple(reversed(f)) if rng.random() < 0.1 else f for f in faces]
            faces = [f for f in faces if rng.random() > 0.05] or faces[:1]
            faces += [rng.choice(faces) for _ in range(rng.randrange(3))]
            m = rebuilt(m, faces=faces)
            if rng.random() < 0.4:
                m = soup(m)
            actions = sorted(rng.sample([a.value for a in MeshRepairAction if a not in (A.MERGE_NEAR_COINCIDENT_VERTICES, A.SPLIT_NON_MANIFOLD_VERTICES)], rng.randrange(1, 5)))
            parameters = {"max_hole_boundary_edges": rng.choice((3, 4, 8))} if "fill_holes" in actions else {}
            with self.subTest(case=case, actions=actions):
                try:
                    outcome = repair(m, *actions, **parameters)
                except GeometryKernelError as error:
                    self.assertIn(error.code, allowed, error)
                    outcomes["refused"] += 1
                    continue
                outcomes["ok"] += 1
                coordinates = {v.to_tuple() for v in m.vertices}
                self.assertTrue(all(v.to_tuple() in coordinates for v in outcome.mesh.vertices))
                self.assertLessEqual(outcome.integrity_after.get("non_manifold_edge").count if outcome.integrity_after.has("non_manifold_edge") else 0,  # type: ignore[arg-type,union-attr]
                                     outcome.integrity_before.get("non_manifold_edge").count if outcome.integrity_before.has("non_manifold_edge") else 0)  # type: ignore[arg-type,union-attr]
        self.assertGreater(outcomes["ok"], 10)
        self.assertGreater(outcomes["refused"], 0)


if __name__ == "__main__":
    unittest.main()
