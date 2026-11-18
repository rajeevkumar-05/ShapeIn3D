"""Failure handling of plan execution: structured codes, limits, atomicity (M009-T02)."""

import unittest
from unittest import mock

from pydantic import ValidationError

from executor_samples import (
    PINNED,
    DictResolver,
    FakeBooleanKernel,
    bracket,
    kernel_error,
    move,
    plan_of,
    ref_plan,
)
from geometry_samples import cube, tetrahedron
from shapein3d.compiler import BooleanNode, BoxNode, CylinderNode, SphereNode, compile_geometry
from shapein3d.executor import (
    CATALOG,
    ExecutionCode,
    ExecutionDiagnostic,
    ExecutionLimits,
    ExecutionResult,
    ExecutionSettings,
    execute_plan,
)
from shapein3d.geometry import GeometryKernelErrorCode, Mesh3D, TessellationSettings

BRACKET = compile_geometry(bracket()).plan_or_raise()
SECRET = "SECRET-VALUE-/etc/passwd"


def code_of(result: ExecutionResult) -> ExecutionCode:
    assert len(result.diagnostics) == 1, result.diagnostics
    return result.diagnostics[0].code


def two_boxes(operation: str = "union"):  # type: ignore[no-untyped-def]
    nodes = [
        BoxNode(id="a", size_x=2, size_y=2, size_z=2),
        move("b", "a", x=1),
        BooleanNode(id="u", operation=operation, inputs=("a", "b")),
    ]
    return plan_of(nodes, "u")


class ResultShapeTests(unittest.TestCase):
    def test_a_failure_has_no_partial_result(self) -> None:
        # The cylinder, rotate, box and translate steps all succeed before the Boolean fails.
        result = execute_plan(BRACKET, kernels=[FakeBooleanKernel(error=kernel_error(GeometryKernelErrorCode.INVALID_GEOMETRY_INPUT))])
        self.assertEqual((result.outputs, result.provenance), ((), None))
        self.assertEqual(code_of(result), ExecutionCode.INVALID_GEOMETRY_INPUT)
        diagnostic = result.diagnostics[0]
        self.assertEqual((diagnostic.step, diagnostic.node_id, diagnostic.op), (4, "bracket", "boolean"))
        self.assertEqual(diagnostic.cause, "invalid_geometry_input")

    def test_a_result_cannot_be_both(self) -> None:
        ok = execute_plan(plan_of([BoxNode(id="a", size_x=1, size_y=1, size_z=1)], "a"))
        with self.assertRaises(ValidationError):
            ExecutionResult(outputs=ok.outputs, provenance=ok.provenance, diagnostics=(ExecutionDiagnostic(code="empty_result", message=CATALOG[ExecutionCode.EMPTY_RESULT]),))
        with self.assertRaises(ValidationError):
            ExecutionResult()

    def test_messages_are_fixed_by_the_code(self) -> None:
        for code in ExecutionCode:
            self.assertIn(code, CATALOG)
        with self.assertRaises(ValidationError):
            ExecutionDiagnostic(code=ExecutionCode.EMPTY_RESULT, message="something else")

    def test_argument_errors_are_type_errors(self) -> None:
        for kwargs in ({"settings": 1}, {"limits": 1}, {"geometry_resolver": object()}, {"kernels": [object()]}):
            with self.subTest(kwargs=kwargs), self.assertRaises(TypeError):
                execute_plan(BRACKET, **kwargs)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            execute_plan("plan")  # type: ignore[arg-type]


class KernelFailureTests(unittest.TestCase):
    def test_every_kernel_error_code_is_reported_with_its_own_code(self) -> None:
        plan = two_boxes()
        for kernel_code in GeometryKernelErrorCode:
            with self.subTest(code=kernel_code.value):
                result = execute_plan(plan, kernels=[FakeBooleanKernel(error=kernel_error(kernel_code))])
                self.assertEqual(code_of(result).value, kernel_code.value)
                self.assertEqual(result.diagnostics[0].cause, kernel_code.value)

    def test_unexpected_kernel_failures_leak_nothing(self) -> None:
        plan = two_boxes()
        cases = (
            (RuntimeError(SECRET), ExecutionCode.KERNEL_EXECUTION_FAILED),
            (ImportError(SECRET), ExecutionCode.KERNEL_UNAVAILABLE),
            (MemoryError(SECRET), ExecutionCode.RESOURCE_LIMIT_EXCEEDED),
        )
        for error, expected in cases:
            with self.subTest(error=type(error).__name__):
                result = execute_plan(plan, kernels=[FakeBooleanKernel(error=error)])
                self.assertEqual(code_of(result), expected)
                self.assertNotIn(SECRET, result.model_dump_json())

    def test_a_kernel_that_returns_the_wrong_type(self) -> None:
        self.assertEqual(code_of(execute_plan(two_boxes(), kernels=[FakeBooleanKernel(result="mesh")])), ExecutionCode.INVALID_KERNEL_RESULT)

    def test_an_unreadable_kernel_is_unavailable(self) -> None:
        class Broken:
            @property
            def info(self):  # type: ignore[no-untyped-def]
                raise RuntimeError(SECRET)

        result = execute_plan(two_boxes(), kernels=[Broken(), FakeBooleanKernel()])
        self.assertIs(result.diagnostics[0].code, ExecutionCode.KERNEL_UNAVAILABLE)
        self.assertNotIn(SECRET, result.model_dump_json())


class ResultCheckTests(unittest.TestCase):
    def run_with(self, mesh: Mesh3D) -> ExecutionResult:
        return execute_plan(two_boxes(), kernels=[FakeBooleanKernel(result=mesh)])

    def test_empty_result(self) -> None:
        empty = Mesh3D(vertices=(), faces=(), unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")
        self.assertEqual(code_of(self.run_with(empty)), ExecutionCode.EMPTY_RESULT)

    def test_open_result_is_not_a_solid(self) -> None:
        open_mesh = Mesh3D(vertices=cube().vertices, faces=cube().faces[:-1], unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")
        self.assertEqual(code_of(self.run_with(open_mesh)), ExecutionCode.NOT_A_SOLID)

    def test_inside_out_result_is_not_a_solid(self) -> None:
        inside_out = Mesh3D(vertices=cube().vertices, faces=tuple(f.flipped() for f in cube().faces), unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")
        self.assertEqual(code_of(self.run_with(inside_out)), ExecutionCode.NOT_A_SOLID)

    def test_degenerate_result(self) -> None:
        tetra = tetrahedron()
        flat = tuple(v if i else tetra.vertices[1] for i, v in enumerate(tetra.vertices))  # vertex 0 moved onto vertex 1
        degenerate = Mesh3D(vertices=flat, faces=tetra.faces, unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")
        self.assertEqual(code_of(self.run_with(degenerate)), ExecutionCode.DEGENERATE_RESULT)

    def test_a_valid_result_passes(self) -> None:
        self.assertTrue(self.run_with(cube()).ok)


class ResolverTests(unittest.TestCase):
    def test_missing_resolver_is_reported_before_any_work(self) -> None:
        with mock.patch("shapein3d.executor.operations.tessellate_box") as build:
            result = execute_plan(plan_of([BoxNode(id="b", size_x=1, size_y=1, size_z=1), *_ref_nodes()], "u"), kernels=[FakeBooleanKernel()])
        self.assertEqual(code_of(result), ExecutionCode.GEOMETRY_RESOLVER_MISSING)
        build.assert_not_called()

    def test_resolver_errors_leak_nothing(self) -> None:
        for error in (KeyError(SECRET), OSError(SECRET), RuntimeError(SECRET)):
            with self.subTest(error=type(error).__name__):
                result = execute_plan(ref_plan(), geometry_resolver=DictResolver(error=error))
                self.assertEqual(code_of(result), ExecutionCode.GEOMETRY_RESOLUTION_FAILED)
                self.assertNotIn(SECRET, result.model_dump_json())

    def test_resolver_must_return_a_mesh(self) -> None:
        for value in ("mesh", 1, {"vertices": []}):
            with self.subTest(value=value):
                result = execute_plan(ref_plan(), geometry_resolver=DictResolver(returns=value))
                self.assertEqual(code_of(result), ExecutionCode.INVALID_RESOLVED_GEOMETRY)

    def test_unit_is_never_converted(self) -> None:
        result = execute_plan(ref_plan(), geometry_resolver=DictResolver({PINNED.asset_id: cube(unit="cm")}))
        self.assertEqual(code_of(result), ExecutionCode.UNIT_MISMATCH)
        result = execute_plan(ref_plan(unit="cm"), geometry_resolver=DictResolver({PINNED.asset_id: cube(unit="mm")}))
        self.assertEqual(code_of(result), ExecutionCode.UNIT_MISMATCH)
        self.assertTrue(execute_plan(ref_plan(unit="cm"), geometry_resolver=DictResolver({PINNED.asset_id: cube(unit="cm")})).ok)

    def test_a_solid_reference_must_be_a_solid(self) -> None:
        inside_out = Mesh3D(vertices=cube().vertices, faces=tuple(f.flipped() for f in cube().faces), unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")
        result = execute_plan(ref_plan(), geometry_resolver=DictResolver({PINNED.asset_id: inside_out}))
        self.assertEqual(code_of(result), ExecutionCode.REPRESENTATION_MISMATCH)

    def test_an_empty_mesh_reference_fails(self) -> None:
        empty = Mesh3D(vertices=(), faces=(), unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")
        self.assertEqual(code_of(execute_plan(ref_plan("mesh"), geometry_resolver=DictResolver({PINNED.asset_id: empty}))), ExecutionCode.EMPTY_RESULT)


def _ref_nodes():  # type: ignore[no-untyped-def]
    from shapein3d.compiler import GeometryRefNode

    return [GeometryRefNode(id="r", geometry=PINNED, representation="solid", unit="mm"), BooleanNode(id="u", operation="union", inputs=("b", "r"))]


class LimitTests(unittest.TestCase):
    box = plan_of([BoxNode(id="a", size_x=1, size_y=1, size_z=1)], "a")

    def limited(self, plan, **limits):  # type: ignore[no-untyped-def]
        return execute_plan(plan, limits=ExecutionLimits(**limits))

    def test_each_limit_names_itself_and_nothing_is_built(self) -> None:
        sphere = plan_of([SphereNode(id="s", radius=1)], "s")
        cylinder = plan_of([CylinderNode(id="c", radius=1, height=1)], "c")
        cases = (
            (self.box, {"max_vertices_per_step": 7}, "max_vertices_per_step"),
            (self.box, {"max_faces_per_step": 11}, "max_faces_per_step"),
            (self.box, {"max_total_vertices": 7}, "max_total_vertices"),
            (self.box, {"max_total_faces": 11}, "max_total_faces"),
            (self.box, {"max_total_work": 19}, "max_total_work"),
            (plan_of([BoxNode(id="a", size_x=1, size_y=1, size_z=1), move("b", "a", x=1)], "b"), {"max_steps": 1}, "max_steps"),
            (sphere, {"max_sphere_rings": 8}, "max_sphere_rings"),
            (sphere, {"max_sphere_sectors": 16}, "max_sphere_sectors"),
            (cylinder, {"max_cylinder_segments": 16}, "max_cylinder_segments"),
        )
        for plan, limits, name in cases:
            with self.subTest(limit=name), mock.patch("shapein3d.executor.operations.tessellate_box") as box, mock.patch(
                "shapein3d.executor.operations.tessellate_sphere"
            ) as ball, mock.patch("shapein3d.executor.operations.tessellate_cylinder") as tube:
                result = self.limited(plan, **limits)
                self.assertEqual(code_of(result), ExecutionCode.RESOURCE_LIMIT_EXCEEDED)
                self.assertEqual(result.diagnostics[0].limit, name)
                box.assert_not_called(), ball.assert_not_called(), tube.assert_not_called()

    def test_exactly_at_the_limit_passes(self) -> None:
        self.assertTrue(self.limited(self.box, max_vertices_per_step=8, max_faces_per_step=12, max_total_work=20).ok)

    def test_total_limits_accumulate_over_steps(self) -> None:
        plan = plan_of([BoxNode(id="a", size_x=1, size_y=1, size_z=1), move("b", "a", x=1)], "b")
        self.assertEqual(self.limited(plan, max_total_vertices=15).diagnostics[0].limit, "max_total_vertices")
        self.assertTrue(self.limited(plan, max_total_vertices=16, max_total_faces=24).ok)

    def test_a_large_resolved_mesh_is_refused(self) -> None:
        resolver = DictResolver({PINNED.asset_id: cube()})
        result = execute_plan(ref_plan(), geometry_resolver=resolver, limits=ExecutionLimits(max_faces_per_step=11))
        self.assertEqual(result.diagnostics[0].limit, "max_faces_per_step")

    def test_a_large_boolean_result_is_refused(self) -> None:
        big = Mesh3D(vertices=cube().vertices, faces=cube().faces, unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")
        result = execute_plan(two_boxes(), kernels=[FakeBooleanKernel(result=big)], limits=ExecutionLimits(max_faces_per_step=11))
        self.assertEqual(result.diagnostics[0].limit, "max_faces_per_step")

    def test_limits_reject_bad_values(self) -> None:
        for bad in (0, -1, True, 1.5):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                ExecutionLimits(max_steps=bad)


class DefectTests(unittest.TestCase):
    def test_unknown_operation_is_reported_before_any_work(self) -> None:
        from shapein3d.executor import OPERATION_TABLE

        without_box = {k: v for k, v in OPERATION_TABLE.items() if k != "box"}
        with mock.patch("shapein3d.executor.execute.OPERATION_TABLE", without_box):
            result = execute_plan(BRACKET, kernels=[FakeBooleanKernel()])
        self.assertTrue(any(d.code is ExecutionCode.UNKNOWN_OPERATION and d.op == "box" for d in result.diagnostics))
        self.assertEqual(result.outputs, ())

    def test_an_unexpected_defect_is_reported_without_its_message(self) -> None:
        with mock.patch("shapein3d.executor.operations.tessellate_box", side_effect=RuntimeError(SECRET)):
            result = execute_plan(plan_of([BoxNode(id="a", size_x=1, size_y=1, size_z=1)], "a"))
        self.assertEqual(code_of(result), ExecutionCode.EXECUTION_FAILURE)
        self.assertNotIn(SECRET, result.model_dump_json())

    def test_settings_are_validated(self) -> None:
        with self.assertRaises(ValidationError):
            ExecutionSettings(tessellation=TessellationSettings(sphere_rings=1))


if __name__ == "__main__":
    unittest.main()
