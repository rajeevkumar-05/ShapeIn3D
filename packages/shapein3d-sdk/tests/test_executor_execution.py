"""Execution of compiled plans: primitives, transforms, Booleans, references, determinism, provenance (M009-T02)."""

import math
import unittest

from executor_samples import HAS_ENGINES, V, DictResolver, FakeBooleanKernel, bracket, move, plan_of, ref_plan
from geometry_samples import cube
from shapein3d.compiler import (
    BooleanNode,
    BoxNode,
    CylinderNode,
    RotateNode,
    ScaleNode,
    SphereNode,
    compile_geometry,
)
from shapein3d.contracts import ContentDigest, LengthUnit
from shapein3d.executor import ExecutionCode, ExecutionSettings, PlanExecutionError, execute_plan
from shapein3d.geometry import (
    TessellationSettings,
    analyze_topology,
    mesh_digest,
    mesh_signed_volume,
    tessellate_box,
)



class PrimitiveAndTransformTests(unittest.TestCase):
    def test_primitives_execute_without_any_engine(self) -> None:
        for node, volume, tolerance in (
            (BoxNode(id="a", size_x=2, size_y=3, size_z=4), 24.0, 1e-12),
            (SphereNode(id="a", radius=1), 4 / 3 * math.pi, 0.03),
            (CylinderNode(id="a", radius=1, height=2), 2 * math.pi, 0.01),
        ):
            with self.subTest(op=node.op):
                result = execute_plan(plan_of([node], "a")).raise_for_errors()
                mesh = result.output("out").mesh
                topology = analyze_topology(mesh)
                self.assertTrue(topology.is_closed and topology.is_edge_manifold and topology.is_consistently_oriented)
                self.assertLessEqual(abs(mesh_signed_volume(mesh) / volume - 1), tolerance + 1e-15)
                self.assertEqual(result.provenance.kernels, ())

    def test_settings_choose_the_resolution(self) -> None:
        plan = plan_of([SphereNode(id="a", radius=1)], "a")
        coarse = execute_plan(plan, settings=ExecutionSettings(tessellation=TessellationSettings(sphere_rings=4, sphere_sectors=6)))
        fine = execute_plan(plan)
        self.assertEqual(coarse.output("out").mesh.vertex_count, 2 + 6 * 3)
        self.assertGreater(fine.output("out").mesh.vertex_count, coarse.output("out").mesh.vertex_count)
        self.assertNotEqual(coarse.output("out").digest, fine.output("out").digest)
        self.assertEqual(coarse.provenance.settings.tessellation.sphere_rings, 4)

    def test_transform_chain_uses_the_builtin_kernel(self) -> None:
        nodes = [
            BoxNode(id="b", size_x=2, size_y=2, size_z=2),
            ScaleNode(id="s", input="b", factor_x=2, factor_y=1, factor_z=1),
            RotateNode(id="r", input="s", axis=V(0, 0, 1), angle=math.pi / 2),
            move("t", "r", x=10, z=1),
        ]
        result = execute_plan(plan_of(nodes, "t")).raise_for_errors()
        bounds = result.output("out").mesh.bounds
        self.assertAlmostEqual(bounds.min_corner.x, 9.0, places=12)
        self.assertAlmostEqual(bounds.max_corner.x, 11.0, places=12)
        self.assertAlmostEqual(bounds.max_corner.y, 2.0, places=12)
        self.assertAlmostEqual(bounds.min_corner.z, 0.0, places=12)
        self.assertEqual([k.kernel_id for k in result.provenance.kernels], ["builtin-transform"])
        self.assertEqual([s.kernel_id for s in result.provenance.steps], [None, "builtin-transform", "builtin-transform", "builtin-transform"])

    def test_translation_is_in_the_documents_unit(self) -> None:
        plan = plan_of([BoxNode(id="b", size_x=1, size_y=1, size_z=1), move("t", "b", x=5)], "t", unit="in")
        mesh = execute_plan(plan).raise_for_errors().output("out").mesh
        self.assertEqual(mesh.unit, LengthUnit.IN)
        self.assertEqual(mesh.bounds.max_corner.x, 5.5)

    def test_mirroring_scale_keeps_a_valid_solid(self) -> None:
        nodes = [BoxNode(id="b", size_x=1, size_y=2, size_z=3), ScaleNode(id="m", input="b", factor_x=-1, factor_y=1, factor_z=1)]
        mesh = execute_plan(plan_of(nodes, "m")).raise_for_errors().output("out").mesh
        self.assertEqual(mesh_signed_volume(mesh), 6.0)

    def test_every_output_is_returned_sorted_with_its_digest(self) -> None:
        from compiler_samples import branching

        plan = compile_geometry(branching()).plan_or_raise()
        result = execute_plan(plan, kernels=[FakeBooleanKernel()]).raise_for_errors()
        self.assertEqual([o.name for o in result.outputs], [o.name for o in plan.outputs])
        for output in result.outputs:
            self.assertEqual(output.digest, mesh_digest(output.mesh))
            self.assertEqual(output.step, plan.output(output.name).step)


class BooleanTests(unittest.TestCase):
    def test_without_a_boolean_kernel_is_a_structured_error_before_any_work(self) -> None:
        plan = compile_geometry(bracket()).plan_or_raise()
        result = execute_plan(plan)
        self.assertFalse(result.ok)
        self.assertEqual(result.outputs, ())
        self.assertIsNone(result.provenance)
        (error,) = result.diagnostics
        self.assertIs(error.code, ExecutionCode.KERNEL_UNAVAILABLE)
        self.assertEqual((error.node_id, error.op), ("bracket", "boolean"))
        with self.assertRaises(PlanExecutionError) as caught:
            result.raise_for_errors()
        self.assertEqual(caught.exception.diagnostics, result.diagnostics)

    def test_a_kernel_without_the_capability_is_not_a_boolean_kernel(self) -> None:
        from shapein3d.geometry import DeterministicTransformKernel

        result = execute_plan(compile_geometry(bracket()).plan_or_raise(), kernels=[DeterministicTransformKernel()])
        self.assertIs(result.diagnostics[0].code, ExecutionCode.KERNEL_UNAVAILABLE)

    @unittest.skipUnless(HAS_ENGINES, "needs the geometry-mesh extra")
    def test_bracket_end_to_end_with_the_manifold_kernel(self) -> None:
        from shapein3d.geometry.adapters.trimesh_manifold import TrimeshManifoldKernel

        plan = compile_geometry(bracket()).plan_or_raise()
        result = execute_plan(plan, kernels=[TrimeshManifoldKernel()]).raise_for_errors()
        mesh = result.output("part").mesh
        topology = analyze_topology(mesh)
        self.assertTrue(topology.is_closed and topology.is_edge_manifold and topology.is_consistently_oriented)
        plate = 60 * 40 * 8
        bore_cut = mesh_signed_volume(mesh)
        self.assertLess(bore_cut, plate)
        # a 10 mm wide bore through an 8 mm plate, tilted: it removes about pi * 5^2 * 8 / cos(0.25), inscribed polygon
        removed = plate - bore_cut
        self.assertAlmostEqual(removed, math.pi * 25 * 8 / math.cos(0.25), delta=0.03 * removed)
        self.assertEqual(result.provenance.steps[-1].operation, "difference")
        self.assertEqual(result.provenance.steps[-1].inputs, plan.steps[-1].inputs)

    @unittest.skipUnless(HAS_ENGINES, "needs the geometry-mesh extra")
    def test_multi_input_difference_subtracts_all_others(self) -> None:
        from shapein3d.geometry.adapters.trimesh_manifold import TrimeshManifoldKernel

        nodes = [
            BoxNode(id="base", size_x=10, size_y=10, size_z=10),
            BoxNode(id="h1", size_x=2, size_y=2, size_z=20),
            move("h2", "h1", x=3),
            move("h3", "h1", x=-3),
            BooleanNode(id="cut", operation="difference", inputs=("base", "h1", "h2", "h3")),
        ]
        mesh = execute_plan(plan_of(nodes, "cut"), kernels=[TrimeshManifoldKernel()]).raise_for_errors().output("out").mesh
        self.assertAlmostEqual(mesh_signed_volume(mesh), 1000 - 3 * 2 * 2 * 10, places=6)

    @unittest.skipUnless(HAS_ENGINES, "needs the geometry-mesh extra")
    def test_union_and_intersection(self) -> None:
        from shapein3d.geometry.adapters.trimesh_manifold import TrimeshManifoldKernel

        for operation, volume in (("union", 8 + 8 - 1), ("intersection", 1)):
            nodes = [
                BoxNode(id="a", size_x=2, size_y=2, size_z=2),
                BoxNode(id="b", size_x=2, size_y=2, size_z=2),
                move("b2", "b", x=1, y=1, z=1),
                BooleanNode(id="c", operation=operation, inputs=("a", "b2")),
            ]
            with self.subTest(operation=operation):
                mesh = execute_plan(plan_of(nodes, "c"), kernels=[TrimeshManifoldKernel()]).raise_for_errors().output("out").mesh
                self.assertAlmostEqual(mesh_signed_volume(mesh), volume, places=9)

    def test_folds_left_to_right_through_a_supplied_kernel(self) -> None:
        nodes = [
            BoxNode(id="a", size_x=2, size_y=2, size_z=2),
            move("b", "a", x=10),
            move("c", "a", x=20),
            BooleanNode(id="u", operation="difference", inputs=("c", "a", "b")),
        ]
        kernel = FakeBooleanKernel()
        result = execute_plan(plan_of(nodes, "u"), kernels=[kernel]).raise_for_errors()
        self.assertEqual(len(kernel.calls), 2)
        first, second = kernel.calls
        self.assertEqual(first.operation.value, "difference")
        self.assertEqual(first.left.bounds.min_corner.x, 19.0)  # c
        self.assertEqual(first.right.bounds.min_corner.x, -1.0)  # a
        self.assertEqual(second.right.bounds.min_corner.x, 9.0)  # b
        self.assertEqual([k.kernel_id for k in result.provenance.kernels], ["builtin-transform", "fake-boolean"])
        self.assertEqual(result.provenance.steps[-1].kernel_id, "fake-boolean")

    def test_a_non_solid_operand_is_refused_before_the_kernel(self) -> None:
        from uuid import UUID

        from executor_samples import PINNED
        from shapein3d.compiler import GeometryRefNode
        from shapein3d.contracts import GeometryRef

        open_mesh = type(cube())(vertices=cube().vertices, faces=cube().faces[:-1], unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")
        other = GeometryRef(asset_id=UUID(int=3), revision_id=UUID(int=4))
        nodes = [
            GeometryRefNode(id="r", geometry=PINNED, representation="mesh", unit="mm"),
            GeometryRefNode(id="q", geometry=other, representation="mesh", unit="mm"),
            BooleanNode(id="u", operation="union", inputs=("r", "q")),
        ]
        plan = plan_of(nodes, "u", representation=None)
        kernel = FakeBooleanKernel()
        resolver = DictResolver({PINNED.asset_id: open_mesh, other.asset_id: cube()})
        result = execute_plan(plan, kernels=[kernel], geometry_resolver=resolver)
        self.assertIs(result.diagnostics[0].code, ExecutionCode.OPERAND_NOT_READY)
        self.assertEqual(kernel.calls, [])


class ReferenceTests(unittest.TestCase):
    def test_a_resolved_solid_is_used_and_recorded(self) -> None:
        from executor_samples import PINNED

        resolver = DictResolver({PINNED.asset_id: cube()})
        result = execute_plan(ref_plan(), geometry_resolver=resolver).raise_for_errors()
        self.assertEqual(result.output("out").mesh, cube())
        step = result.provenance.steps[0]
        self.assertEqual((step.geometry, step.resolved_digest), (PINNED, mesh_digest(cube())))
        self.assertEqual(resolver.calls, [PINNED])

    def test_transform_of_a_reference(self) -> None:
        from executor_samples import PINNED
        from shapein3d.compiler import GeometryRefNode

        nodes = [GeometryRefNode(id="r", geometry=PINNED, representation="solid", unit="mm"), move("t", "r", x=100)]
        result = execute_plan(plan_of(nodes, "t"), geometry_resolver=DictResolver({PINNED.asset_id: cube()}))
        self.assertGreaterEqual(result.raise_for_errors().output("out").mesh.bounds.min_corner.x, 99.0)

    def test_an_open_mesh_reference_is_fine_when_declared_a_mesh(self) -> None:
        from executor_samples import PINNED

        open_mesh = type(cube())(vertices=cube().vertices, faces=cube().faces[:-1], unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")
        plan = ref_plan("mesh")
        self.assertTrue(execute_plan(plan, geometry_resolver=DictResolver({PINNED.asset_id: open_mesh})).ok)
        solid_plan = ref_plan("solid")
        result = execute_plan(solid_plan, geometry_resolver=DictResolver({PINNED.asset_id: open_mesh}))
        self.assertIs(result.diagnostics[0].code, ExecutionCode.REPRESENTATION_MISMATCH)


class DeterminismAndProvenanceTests(unittest.TestCase):
    def test_same_inputs_give_identical_results_and_digests(self) -> None:
        plan = compile_geometry(bracket()).plan_or_raise()
        kernel = FakeBooleanKernel()
        first = execute_plan(plan, kernels=[kernel])
        second = execute_plan(plan, kernels=[FakeBooleanKernel()])
        self.assertTrue(first.ok)
        self.assertEqual(first, second)
        self.assertEqual(first.model_dump_json(), second.model_dump_json())
        self.assertEqual([o.digest for o in first.outputs], [o.digest for o in second.outputs])

    def test_provenance_identifies_plan_versions_and_steps(self) -> None:
        plan = compile_geometry(bracket()).plan_or_raise()
        result = execute_plan(plan, kernels=[FakeBooleanKernel()]).raise_for_errors()
        provenance = result.provenance
        self.assertEqual(provenance.plan_digest, plan.digest)
        self.assertEqual((provenance.compiler_version, provenance.ir_version, provenance.unit), ("1", 1, LengthUnit.MM))
        self.assertEqual([s.node_id for s in provenance.steps], [s.node_id for s in plan.steps])
        self.assertEqual([s.inputs for s in provenance.steps], [s.inputs for s in plan.steps])
        self.assertEqual({k.kernel_id: k.version for k in provenance.kernels}, {"builtin-transform": "1", "fake-boolean": "9"})
        self.assertIsInstance(result.outputs[0].digest, ContentDigest)

    def test_a_different_plan_or_resolution_changes_the_digest(self) -> None:
        one = execute_plan(plan_of([BoxNode(id="a", size_x=1, size_y=1, size_z=1)], "a")).outputs[0].digest
        two = execute_plan(plan_of([BoxNode(id="a", size_x=1, size_y=1, size_z=2)], "a")).outputs[0].digest
        self.assertNotEqual(one, two)
        self.assertEqual(one, mesh_digest(tessellate_box(1, 1, 1)))


if __name__ == "__main__":
    unittest.main()
