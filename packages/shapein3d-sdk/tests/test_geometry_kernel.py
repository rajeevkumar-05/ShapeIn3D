"""Tests for the kernel protocols, capabilities, guarded calls and errors, using fake kernels only.

The fakes below implement the SDK protocols in plain Python. They do no real geometry (a "Boolean"
returns a trivial mesh) because what is tested is the boundary: capability checks, error mapping,
exception chaining and postcondition checks. No geometry library is imported or needed.
"""

import pickle
import unittest
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from geometry_samples import cube, mesh, tetrahedron
from shapein3d.contracts import Transform3D, Vector3D
from shapein3d.core.exceptions import GeometryError, ShapeIn3DError
from shapein3d.geometry import (
    RESERVED_CAPABILITIES,
    GeometryKernel,
    GeometryKernelError,
    GeometryKernelErrorCode,
    KernelCapability,
    KernelInfo,
    Mesh3D,
    MeshBooleanKernel,
    MeshBooleanRequest,
    MeshRepairAction,
    MeshRepairKernel,
    MeshRepairRequest,
    MeshRepairResult,
    MeshSimplificationKernel,
    MeshSimplificationRequest,
    MeshTransformKernel,
    MeshTransformRequest,
    TriangleFace,
    apply_mesh_boolean,
    apply_mesh_repair,
    apply_mesh_simplification,
    apply_mesh_transform,
    validate_mesh,
)

Code = GeometryKernelErrorCode
Cap = KernelCapability
ALL_MESH = (Cap.MESH_TRANSFORM, Cap.MESH_BOOLEAN, Cap.MESH_SIMPLIFICATION, Cap.MESH_REPAIR)


def determinant(t: Transform3D) -> float:
    (a, b, c, _), (d, e, f, _), (g, h, i, _), _ = t.matrix
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


class FakeKernel:
    """A kernel that implements all four mesh protocols with trivial behaviour and records its calls."""

    def __init__(self, capabilities: tuple[KernelCapability, ...] = ALL_MESH, kernel_id: str = "fake-kernel") -> None:
        self._info = KernelInfo(kernel_id=kernel_id, version="1.0", capabilities=capabilities)
        self.calls: list[tuple[str, object]] = []
        self.overrides: dict[str, Callable[[Any], object]] = {}

    @property
    def info(self) -> KernelInfo:
        return self._info

    def _run(self, name: str, request: Any, default: Callable[[Any], object]) -> Any:
        self.calls.append((name, request))
        return self.overrides.get(name, default)(request)

    def transform_mesh(self, request: MeshTransformRequest, /) -> Mesh3D:
        def default(r: MeshTransformRequest) -> Mesh3D:
            faces = tuple(f.flipped() for f in r.mesh.faces) if determinant(r.transform) < 0 else r.mesh.faces
            return Mesh3D(
                vertices=tuple(r.transform.transform_point(v) for v in r.mesh.vertices),
                faces=faces,
                unit=r.mesh.unit,
                coordinate_convention=r.mesh.coordinate_convention,
            )

        return self._run("transform_mesh", request, default)

    def boolean_mesh(self, request: MeshBooleanRequest, /) -> Mesh3D:
        # Not a Boolean: returns the left operand, or an empty mesh for an intersection.
        def default(r: MeshBooleanRequest) -> Mesh3D:
            if r.operation == "intersection":
                return Mesh3D(vertices=(), unit=r.left.unit, coordinate_convention=r.left.coordinate_convention)
            return r.left

        return self._run("boolean_mesh", request, default)

    def simplify_mesh(self, request: MeshSimplificationRequest, /) -> Mesh3D:
        def default(r: MeshSimplificationRequest) -> Mesh3D:
            keep = r.target_face_count if r.target_face_count is not None else r.mesh.face_count
            return Mesh3D(
                vertices=r.mesh.vertices,
                faces=r.mesh.faces[:keep],
                unit=r.mesh.unit,
                coordinate_convention=r.mesh.coordinate_convention,
            )

        return self._run("simplify_mesh", request, default)

    def repair_mesh(self, request: MeshRepairRequest, /) -> MeshRepairResult:
        return self._run("repair_mesh", request, lambda r: MeshRepairResult(mesh=r.mesh, applied_actions=()))


def transform_request(m: Mesh3D | None = None, t: Transform3D | None = None) -> MeshTransformRequest:
    return MeshTransformRequest(mesh=m or tetrahedron(), transform=t or Transform3D.from_translation(Vector3D(x=1, y=0, z=0)))


def boolean_request(op: str = "union") -> MeshBooleanRequest:
    return MeshBooleanRequest(operation=op, left=tetrahedron(), right=cube())  # type: ignore[arg-type]


def simplify_request() -> MeshSimplificationRequest:
    return MeshSimplificationRequest(mesh=cube(), target_face_count=6)


def repair_request() -> MeshRepairRequest:
    return MeshRepairRequest(mesh=cube(), actions=(MeshRepairAction.FIX_WINDING, MeshRepairAction.FILL_HOLES))


GUARDS: list[tuple[str, Callable[..., Any], Callable[[], Any], Cap, str]] = [
    ("transform", apply_mesh_transform, transform_request, Cap.MESH_TRANSFORM, "transform_mesh"),
    ("boolean", apply_mesh_boolean, boolean_request, Cap.MESH_BOOLEAN, "boolean_mesh"),
    ("simplify", apply_mesh_simplification, simplify_request, Cap.MESH_SIMPLIFICATION, "simplify_mesh"),
    ("repair", apply_mesh_repair, repair_request, Cap.MESH_REPAIR, "repair_mesh"),
]


class CapabilityTests(unittest.TestCase):
    def test_members_and_values(self) -> None:
        self.assertEqual(
            [(c.name, c.value) for c in Cap],
            [
                ("MESH_TRANSFORM", "mesh_transform"),
                ("MESH_BOOLEAN", "mesh_boolean"),
                ("MESH_SIMPLIFICATION", "mesh_simplification"),
                ("MESH_REPAIR", "mesh_repair"),
                ("SOLID_BOOLEAN", "solid_boolean"),
                ("STEP_IMPORT", "step_import"),
                ("STEP_EXPORT", "step_export"),
            ],
        )

    def test_reserved_capabilities_have_no_operation_in_the_sdk(self) -> None:
        self.assertEqual(RESERVED_CAPABILITIES, {Cap.SOLID_BOOLEAN, Cap.STEP_IMPORT, Cap.STEP_EXPORT})
        operational = set(Cap) - RESERVED_CAPABILITIES
        self.assertEqual(operational, set(ALL_MESH))
        self.assertEqual({capability for _, _, _, capability, _ in GUARDS}, operational)

    def test_unknown_capabilities_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            KernelInfo(kernel_id="k", capabilities=("mesh_magic",))  # type: ignore[arg-type]


class KernelInfoTests(unittest.TestCase):
    def test_valid_info(self) -> None:
        info = KernelInfo(kernel_id="trimesh-manifold", version="3.5.5", capabilities=(Cap.MESH_BOOLEAN,))
        self.assertTrue(info.supports(Cap.MESH_BOOLEAN))
        self.assertFalse(info.supports(Cap.MESH_REPAIR))

    def test_defaults_declare_nothing(self) -> None:
        info = KernelInfo(kernel_id="empty")
        self.assertEqual(info.capabilities, ())
        self.assertIsNone(info.version)
        self.assertFalse(any(info.supports(c) for c in Cap))

    def test_kernel_id_rules(self) -> None:
        for good in ("a", "fake-kernel", "trimesh.manifold_v2", "k1", "a" * 64):
            with self.subTest(good=good):
                self.assertEqual(KernelInfo(kernel_id=good).kernel_id, good)
        for bad in ("", "1abc", "Fake", "has space", "slash/x", "-x", "_x", "a" * 65, "ünï", None, 5, b"k"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    KernelInfo(kernel_id=bad)  # type: ignore[arg-type]

    def test_version_rules(self) -> None:
        self.assertEqual(KernelInfo(kernel_id="k", version="  1.2 ").version, "1.2")
        for bad in ("", "   ", 1, 1.5):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    KernelInfo(kernel_id="k", version=bad)  # type: ignore[arg-type]

    def test_capabilities_are_unique_and_stored_in_a_fixed_order(self) -> None:
        a = KernelInfo(kernel_id="k", capabilities=(Cap.MESH_REPAIR, Cap.MESH_TRANSFORM, Cap.STEP_IMPORT))
        b = KernelInfo(kernel_id="k", capabilities=(Cap.STEP_IMPORT, Cap.MESH_TRANSFORM, Cap.MESH_REPAIR))
        self.assertEqual(a, b)
        self.assertEqual(a.capabilities, (Cap.MESH_TRANSFORM, Cap.MESH_REPAIR, Cap.STEP_IMPORT))
        self.assertEqual(a.model_dump_json(), b.model_dump_json())
        with self.assertRaisesRegex(ValidationError, "repeat"):
            KernelInfo(kernel_id="k", capabilities=(Cap.MESH_REPAIR, Cap.MESH_REPAIR))

    def test_json_round_trip_and_immutability(self) -> None:
        info = KernelInfo(kernel_id="fake", version="2", capabilities=ALL_MESH)
        self.assertEqual(
            info.model_dump_json(),
            '{"kernel_id":"fake","version":"2","capabilities":["mesh_transform","mesh_boolean","mesh_simplification","mesh_repair"]}',
        )
        self.assertEqual(KernelInfo.model_validate_json(info.model_dump_json()), info)
        with self.assertRaises(ValidationError):
            info.kernel_id = "other"  # type: ignore[misc]
        with self.assertRaises(ValidationError):
            KernelInfo(kernel_id="k", engine="x")  # type: ignore[call-arg]


class ProtocolTests(unittest.TestCase):
    def test_a_full_fake_satisfies_every_protocol_without_inheriting(self) -> None:
        kernel = FakeKernel()
        for protocol in (GeometryKernel, MeshTransformKernel, MeshBooleanKernel, MeshSimplificationKernel, MeshRepairKernel):
            with self.subTest(protocol=protocol.__name__):
                self.assertIsInstance(kernel, protocol)
        self.assertNotIn(GeometryKernel, type(kernel).__mro__)

    def test_a_partial_kernel_satisfies_only_the_protocols_it_implements(self) -> None:
        class OnlyBoolean:
            @property
            def info(self) -> KernelInfo:
                return KernelInfo(kernel_id="only-boolean", capabilities=(Cap.MESH_BOOLEAN,))

            def boolean_mesh(self, request: MeshBooleanRequest, /) -> Mesh3D:
                return request.left

        kernel = OnlyBoolean()
        self.assertIsInstance(kernel, GeometryKernel)
        self.assertIsInstance(kernel, MeshBooleanKernel)
        self.assertNotIsInstance(kernel, MeshTransformKernel)
        self.assertNotIsInstance(kernel, MeshSimplificationKernel)
        self.assertNotIsInstance(kernel, MeshRepairKernel)

    def test_objects_without_info_are_not_kernels(self) -> None:
        class NoInfo:
            def boolean_mesh(self, request: MeshBooleanRequest, /) -> Mesh3D:
                return request.left

        for candidate in (NoInfo(), object(), None, "kernel", 5):
            self.assertNotIsInstance(candidate, GeometryKernel)
        self.assertNotIsInstance(NoInfo(), MeshBooleanKernel)

    def test_the_protocols_name_their_methods(self) -> None:
        for protocol, method in (
            (MeshTransformKernel, "transform_mesh"),
            (MeshBooleanKernel, "boolean_mesh"),
            (MeshSimplificationKernel, "simplify_mesh"),
            (MeshRepairKernel, "repair_mesh"),
        ):
            self.assertTrue(callable(getattr(protocol, method)), method)

    def test_declaring_a_capability_does_not_make_an_implementation(self) -> None:
        class DeclaresOnly:
            @property
            def info(self) -> KernelInfo:
                return KernelInfo(kernel_id="liar", capabilities=ALL_MESH)

        kernel = DeclaresOnly()
        self.assertIsInstance(kernel, GeometryKernel)
        self.assertNotIsInstance(kernel, MeshBooleanKernel)
        with self.assertRaises(GeometryKernelError) as caught:
            apply_mesh_boolean(kernel, boolean_request())  # type: ignore[arg-type]
        self.assertIs(caught.exception.code, Code.UNSUPPORTED_OPERATION)


class SuccessfulCallTests(unittest.TestCase):
    def test_transform_returns_the_kernels_mesh(self) -> None:
        kernel = FakeKernel()
        result = apply_mesh_transform(kernel, transform_request())
        self.assertEqual(result.vertices[1], Vector3D(x=2, y=0, z=0))
        self.assertEqual(result.faces, tetrahedron().faces)
        self.assertEqual(len(kernel.calls), 1)
        self.assertEqual(kernel.calls[0][0], "transform_mesh")

    def test_a_mirroring_transform_with_a_cooperating_kernel_flips_the_winding(self) -> None:
        mirror = Transform3D.from_scale(-1, 1, 1)
        result = apply_mesh_transform(FakeKernel(), transform_request(t=mirror))
        self.assertEqual(result.faces, tuple(f.flipped() for f in tetrahedron().faces))

    def test_boolean_returns_the_kernels_mesh_and_may_be_empty(self) -> None:
        kernel = FakeKernel()
        self.assertEqual(apply_mesh_boolean(kernel, boolean_request("union")), tetrahedron())
        self.assertTrue(apply_mesh_boolean(kernel, boolean_request("intersection")).is_empty)

    def test_simplification_and_repair(self) -> None:
        kernel = FakeKernel()
        self.assertEqual(apply_mesh_simplification(kernel, simplify_request()).face_count, 6)
        repaired = apply_mesh_repair(kernel, repair_request())
        self.assertEqual(repaired.applied_actions, ())

    def test_results_are_the_kernels_objects_not_copies_or_repairs(self) -> None:
        marker = tetrahedron()
        kernel = FakeKernel()
        kernel.overrides["boolean_mesh"] = lambda r: marker
        self.assertIs(apply_mesh_boolean(kernel, boolean_request()), marker)

    def test_a_kernel_may_return_geometry_with_problems_and_the_sdk_does_not_repair_it(self) -> None:
        defective = mesh([(0, 0, 0), (1, 0, 0), (2, 0, 0)], [(0, 1, 2)])  # a degenerate triangle
        kernel = FakeKernel()
        kernel.overrides["boolean_mesh"] = lambda r: defective
        result = apply_mesh_boolean(kernel, boolean_request())
        self.assertIs(result, defective)
        self.assertFalse(validate_mesh(result).ok)  # the caller can look; nothing was silently fixed

    def test_each_call_invokes_the_kernel_exactly_once(self) -> None:
        for name, guard, make_request, _capability, method in GUARDS:
            kernel = FakeKernel()
            guard(kernel, make_request())
            with self.subTest(guard=name):
                self.assertEqual([c[0] for c in kernel.calls], [method])

    def test_kernels_with_only_the_needed_capability_work(self) -> None:
        for name, guard, make_request, capability, _method in GUARDS:
            with self.subTest(guard=name):
                guard(FakeKernel(capabilities=(capability,)), make_request())


class CapabilityCheckTests(unittest.TestCase):
    def test_a_missing_capability_is_unsupported_and_the_kernel_is_not_called(self) -> None:
        for name, guard, make_request, capability, _method in GUARDS:
            others = tuple(c for c in ALL_MESH if c != capability)
            kernel = FakeKernel(capabilities=others)
            with self.subTest(guard=name):
                with self.assertRaises(GeometryKernelError) as caught:
                    guard(kernel, make_request())
                self.assertIs(caught.exception.code, Code.UNSUPPORTED_OPERATION)
                self.assertIsNone(caught.exception.__cause__)
                self.assertEqual(kernel.calls, [])

    def test_a_kernel_that_declares_nothing_supports_nothing(self) -> None:
        for _name, guard, make_request, _capability, _method in GUARDS:
            with self.assertRaises(GeometryKernelError) as caught:
                guard(FakeKernel(capabilities=()), make_request())
            self.assertIs(caught.exception.code, Code.UNSUPPORTED_OPERATION)

    def test_reserved_capabilities_give_no_callable_operation(self) -> None:
        kernel = FakeKernel(capabilities=tuple(RESERVED_CAPABILITIES))
        for _name, guard, make_request, _capability, _method in GUARDS:
            with self.assertRaises(GeometryKernelError) as caught:
                guard(kernel, make_request())
            self.assertIs(caught.exception.code, Code.UNSUPPORTED_OPERATION)

    def test_a_declared_capability_with_no_method_is_unsupported(self) -> None:
        class Declares:
            @property
            def info(self) -> KernelInfo:
                return KernelInfo(kernel_id="half", capabilities=(Cap.MESH_BOOLEAN,))

            boolean_mesh = None

        with self.assertRaises(GeometryKernelError) as caught:
            apply_mesh_boolean(Declares(), boolean_request())  # type: ignore[arg-type]
        self.assertIs(caught.exception.code, Code.UNSUPPORTED_OPERATION)


class FailureMappingTests(unittest.TestCase):
    def failing(self, exc: BaseException) -> FakeKernel:
        kernel = FakeKernel()

        def boom(_request: object) -> object:
            raise exc

        for method in ("transform_mesh", "boolean_mesh", "simplify_mesh", "repair_mesh"):
            kernel.overrides[method] = boom
        return kernel

    def check(self, exc: Exception, code: GeometryKernelErrorCode) -> None:
        for name, guard, make_request, _capability, _method in GUARDS:
            kernel = self.failing(exc)
            with self.subTest(guard=name, exc=type(exc).__name__):
                with self.assertRaises(GeometryKernelError) as caught:
                    guard(kernel, make_request())
                error = caught.exception
                self.assertIs(error.code, code)
                self.assertIs(error.__cause__, exc)  # the original is kept, never exposed as the public error
                self.assertNotIsInstance(error, type(exc))
                self.assertEqual(len(kernel.calls), 1)  # no retry

    def test_unexpected_exceptions_become_execution_failures(self) -> None:
        for exc in (RuntimeError("engine crashed"), ValueError("bad"), ZeroDivisionError(), KeyError("k"), RecursionError()):
            self.check(exc, Code.KERNEL_EXECUTION_FAILED)

    def test_import_errors_mean_the_kernel_is_unavailable(self) -> None:
        self.check(ImportError("No module named 'manifold3d'"), Code.KERNEL_UNAVAILABLE)
        self.check(ModuleNotFoundError("trimesh"), Code.KERNEL_UNAVAILABLE)

    def test_memory_and_time_limits_are_resource_failures(self) -> None:
        self.check(MemoryError(), Code.RESOURCE_LIMIT_EXCEEDED)
        self.check(TimeoutError("30 s"), Code.RESOURCE_LIMIT_EXCEEDED)

    def test_a_validation_error_while_building_the_result_is_an_invalid_result(self) -> None:
        try:
            Mesh3D(vertices=(), faces=(TriangleFace(v0=0, v1=1, v2=2),), unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")
        except ValidationError as exc:
            self.check(exc, Code.INVALID_KERNEL_RESULT)
        else:  # pragma: no cover
            self.fail("expected a ValidationError")

    def test_a_kernels_own_sdk_error_passes_through_unchanged(self) -> None:
        for code in Code:
            original = GeometryKernelError(code)
            for name, guard, make_request, _capability, _method in GUARDS:
                kernel = self.failing(original)
                with self.subTest(code=code, guard=name):
                    with self.assertRaises(GeometryKernelError) as caught:
                        guard(kernel, make_request())
                    self.assertIs(caught.exception, original)

    def test_a_kernel_can_report_invalid_input_itself(self) -> None:
        kernel = FakeKernel()

        def reject(_request: object) -> object:
            raise GeometryKernelError(Code.INVALID_GEOMETRY_INPUT)

        kernel.overrides["boolean_mesh"] = reject
        with self.assertRaises(GeometryKernelError) as caught:
            apply_mesh_boolean(kernel, boolean_request())
        self.assertIs(caught.exception.code, Code.INVALID_GEOMETRY_INPUT)

    def test_exceptions_that_are_not_errors_are_never_caught(self) -> None:
        for exc in (KeyboardInterrupt(), SystemExit(2), GeneratorExit()):
            kernel = self.failing(exc)
            with self.subTest(exc=type(exc).__name__):
                with self.assertRaises(type(exc)):
                    apply_mesh_boolean(kernel, boolean_request())

    def test_the_wrapped_errors_never_contain_the_original_text_or_geometry(self) -> None:
        secret = "SECRET-geometry-detail-123"
        kernel = self.failing(RuntimeError(secret))
        with self.assertRaises(GeometryKernelError) as caught:
            apply_mesh_boolean(kernel, boolean_request())
        self.assertNotIn(secret, str(caught.exception))
        self.assertNotIn(secret, repr(caught.exception))
        self.assertIn(secret, str(caught.exception.__cause__))  # but it is kept for diagnosis


class InvalidResultTests(unittest.TestCase):
    def returns(self, method: str, value: object) -> FakeKernel:
        kernel = FakeKernel()
        kernel.overrides[method] = lambda _r: value
        return kernel

    def assertInvalid(self, guard: Callable[..., Any], kernel: FakeKernel, request: object) -> None:
        with self.assertRaises(GeometryKernelError) as caught:
            guard(kernel, request)
        self.assertIs(caught.exception.code, Code.INVALID_KERNEL_RESULT)

    def test_a_result_of_the_wrong_type(self) -> None:
        for bad in (None, "mesh", {"vertices": []}, 5, tetrahedron().vertices, MeshRepairResult(mesh=cube(), applied_actions=())):
            for name, guard, make_request, _c, method in GUARDS[:3]:
                with self.subTest(guard=name, bad=type(bad).__name__):
                    self.assertInvalid(guard, self.returns(method, bad), make_request())
        for bad in (None, cube(), {"mesh": {}}):
            with self.subTest(guard="repair", bad=type(bad).__name__):
                self.assertInvalid(apply_mesh_repair, self.returns("repair_mesh", bad), repair_request())

    def test_a_result_in_another_unit_is_rejected_and_never_converted(self) -> None:
        for name, guard, make_request, _c, method in GUARDS[:3]:
            with self.subTest(guard=name):
                self.assertInvalid(guard, self.returns(method, tetrahedron("m")), make_request())
        self.assertInvalid(
            apply_mesh_repair,
            self.returns("repair_mesh", MeshRepairResult(mesh=cube("m"), applied_actions=())),
            repair_request(),
        )

    def test_a_transform_must_keep_the_vertex_and_face_counts(self) -> None:
        self.assertInvalid(apply_mesh_transform, self.returns("transform_mesh", cube()), transform_request())
        fewer_faces = Mesh3D(vertices=tetrahedron().vertices, faces=tetrahedron().faces[:3], unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")
        self.assertInvalid(apply_mesh_transform, self.returns("transform_mesh", fewer_faces), transform_request())
        self.assertInvalid(apply_mesh_transform, self.returns("transform_mesh", mesh([])), transform_request())

    def test_simplification_must_not_add_faces(self) -> None:
        bigger = cube()
        request = MeshSimplificationRequest(mesh=tetrahedron(), max_error=1.0)
        self.assertInvalid(apply_mesh_simplification, self.returns("simplify_mesh", bigger), request)
        equal = tetrahedron()
        self.assertIs(apply_mesh_simplification(self.returns("simplify_mesh", equal), request), equal)

    def test_repair_may_only_report_requested_actions(self) -> None:
        request = MeshRepairRequest(mesh=cube(), actions=(MeshRepairAction.FIX_WINDING,))
        claimed = MeshRepairResult(mesh=cube(), applied_actions=(MeshRepairAction.FIX_WINDING, MeshRepairAction.FILL_HOLES))
        self.assertInvalid(apply_mesh_repair, self.returns("repair_mesh", claimed), request)
        subset = MeshRepairResult(mesh=cube(), applied_actions=())
        self.assertIs(apply_mesh_repair(self.returns("repair_mesh", subset), request), subset)
        exact = MeshRepairResult(mesh=cube(), applied_actions=(MeshRepairAction.FIX_WINDING,))
        self.assertIs(apply_mesh_repair(self.returns("repair_mesh", exact), request), exact)

    def test_a_result_built_without_validation_is_not_trusted_blindly(self) -> None:
        # A result that skipped validation and has a bad index is still a Mesh3D to isinstance; reusing it
        # in any contract revalidates and fails, which is how the SDK catches it downstream.
        broken = Mesh3D.model_construct(
            vertices=(), faces=(TriangleFace(v0=0, v1=1, v2=2),), unit=tetrahedron().unit, coordinate_convention="shapein3d_rh_z_up_v1"
        )
        with self.assertRaises(ValidationError):
            MeshRepairResult(mesh=broken, applied_actions=())


class KernelDescriptionTests(unittest.TestCase):
    def test_a_kernel_whose_info_fails_is_unavailable(self) -> None:
        class BrokenInfo:
            @property
            def info(self) -> KernelInfo:
                raise OSError("library missing")

        with self.assertRaises(GeometryKernelError) as caught:
            apply_mesh_boolean(BrokenInfo(), boolean_request())  # type: ignore[arg-type]
        self.assertIs(caught.exception.code, Code.KERNEL_UNAVAILABLE)
        self.assertIsInstance(caught.exception.__cause__, OSError)

    def test_programming_errors_are_type_errors_and_never_reach_the_kernel(self) -> None:
        kernel = FakeKernel()
        for _name, guard, make_request, _c, _m in GUARDS:
            for bad in (None, "request", {"mesh": 1}, tetrahedron()):
                with self.subTest(guard=guard.__name__, bad=type(bad).__name__):
                    with self.assertRaises(TypeError):
                        guard(kernel, bad)
            with self.assertRaises(TypeError):
                guard(object(), make_request())
            class WrongInfo:
                info = "not a KernelInfo"

            with self.assertRaises(TypeError):
                guard(WrongInfo(), make_request())
        self.assertEqual(kernel.calls, [])

    def test_a_request_for_a_different_operation_is_rejected(self) -> None:
        with self.assertRaises(TypeError):
            apply_mesh_boolean(FakeKernel(), transform_request())  # type: ignore[arg-type]


class ErrorTests(unittest.TestCase):
    def test_codes_are_stable_strings(self) -> None:
        self.assertEqual(
            [c.value for c in Code],
            [
                "unsupported_operation",
                "invalid_geometry_input",
                "kernel_execution_failed",
                "kernel_unavailable",
                "resource_limit_exceeded",
                "invalid_kernel_result",
                "ambiguous_operation",  # added in M008-T04; the six above are unchanged and in order
            ],
        )

    def test_the_error_is_part_of_the_sdk_hierarchy(self) -> None:
        error = GeometryKernelError(Code.KERNEL_UNAVAILABLE)
        self.assertIsInstance(error, GeometryError)
        self.assertIsInstance(error, ShapeIn3DError)
        self.assertIs(error.code, Code.KERNEL_UNAVAILABLE)

    def test_codes_may_be_given_as_strings_and_unknown_codes_are_rejected(self) -> None:
        self.assertIs(GeometryKernelError("invalid_kernel_result").code, Code.INVALID_KERNEL_RESULT)  # type: ignore[arg-type]
        for bad in ("nope", "", None, 3):
            with self.assertRaises(ValueError):
                GeometryKernelError(bad)  # type: ignore[arg-type]

    def test_messages_are_fixed_per_code_and_distinct(self) -> None:
        messages = {code: str(GeometryKernelError(code)) for code in Code}
        self.assertEqual(len(set(messages.values())), len(Code))
        for code, message in messages.items():
            self.assertTrue(message.endswith("."), code)
            self.assertEqual(str(GeometryKernelError(code)), message)

    def test_errors_survive_pickling_with_their_code(self) -> None:
        for code in Code:
            copy = pickle.loads(pickle.dumps(GeometryKernelError(code)))
            self.assertIs(copy.code, code)
            self.assertEqual(str(copy), str(GeometryKernelError(code)))

    def test_the_error_can_be_caught_as_the_core_geometry_error(self) -> None:
        with self.assertRaises(GeometryError):
            apply_mesh_boolean(FakeKernel(capabilities=()), boolean_request())


if __name__ == "__main__":
    unittest.main()
