"""Shared helpers for the executor tests."""

import importlib.util
from uuid import UUID

from compiler_samples import PINNED, V, bracket, document, move  # noqa: F401
from shapein3d.compiler import (
    BooleanNode,
    BoxNode,
    CylinderNode,
    GeometryRefNode,
    OutputSelection,
    SphereNode,
    compile_geometry,
)
from shapein3d.geometry import (
    GeometryKernelError,
    GeometryKernelErrorCode,
    KernelCapability,
    KernelInfo,
    Mesh3D,
    tessellate_box,
)

HAS_ENGINES = importlib.util.find_spec("manifold3d") is not None and importlib.util.find_spec("trimesh") is not None


def plan_of(nodes, output: str, representation: str | None = "solid", **fields):  # type: ignore[no-untyped-def]
    selection = OutputSelection(name="out", node=output, representation=representation)
    return compile_geometry(document(nodes, [selection], **fields)).plan_or_raise()


class FakeBooleanKernel:
    """A scripted Boolean kernel: returns ``result`` or raises ``error``."""

    def __init__(self, result: object = None, error: BaseException | None = None, kernel_id: str = "fake-boolean") -> None:
        self.calls: list[object] = []
        self._result, self._error = result, error
        self.info_value = KernelInfo(kernel_id=kernel_id, version="9", capabilities=(KernelCapability.MESH_BOOLEAN,))

    @property
    def info(self) -> KernelInfo:
        return self.info_value

    def boolean_mesh(self, request):  # type: ignore[no-untyped-def]
        self.calls.append(request)
        if self._error is not None:
            raise self._error
        return self._result if self._result is not None else request.left


class DictResolver:
    def __init__(self, meshes: dict[UUID, Mesh3D] | None = None, error: BaseException | None = None, returns: object = None) -> None:
        self.meshes, self.error, self.returns, self.calls = meshes or {}, error, returns, []

    def resolve(self, geometry):  # type: ignore[no-untyped-def]
        self.calls.append(geometry)
        if self.error is not None:
            raise self.error
        if self.returns is not None:
            return self.returns
        return self.meshes[geometry.asset_id]


def ref_plan(representation: str = "solid", unit: str = "mm"):  # type: ignore[no-untyped-def]
    node = GeometryRefNode(id="stored", geometry=PINNED, representation=representation, unit=unit)
    return plan_of([node], "stored", representation, unit=unit)


def kernel_error(code: GeometryKernelErrorCode) -> GeometryKernelError:
    return GeometryKernelError(code)
