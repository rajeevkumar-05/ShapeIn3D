"""The geometry-kernel protocols and the guarded calls that use them.

A *geometry kernel* is an engine that can do geometry work on SDK data: a library
adapter that an application (or a later SDK task) supplies. This module defines
what a kernel looks like to the SDK. It contains no kernel, imports no geometry
library and implements no geometry algorithm. The SDK does not depend on any
particular engine; engines depend on these interfaces.

Protocols
---------
``GeometryKernel`` is the base protocol: a kernel has an ``info`` property that
returns its ``KernelInfo`` (a stable ``kernel_id``, an optional version and the
capabilities it declares). Each operation has its own small protocol, so a kernel
implements only what it supports:

==========================  ===============================  ============================
Capability                  Protocol                         Method
==========================  ===============================  ============================
``mesh_transform``          ``MeshTransformKernel``          ``transform_mesh(request)``
``mesh_boolean``            ``MeshBooleanKernel``            ``boolean_mesh(request)``
``mesh_simplification``     ``MeshSimplificationKernel``     ``simplify_mesh(request)``
``mesh_repair``             ``MeshRepairKernel``             ``repair_mesh(request)``
==========================  ===============================  ============================

The protocols are structural and ``runtime_checkable``: a class satisfies one by
having the members, with no base class to inherit and nothing to register.
``isinstance`` checks only that the members exist, not their signatures, and not
that the capability is declared. The request and result types are in
``shapein3d.geometry.operations``.

Capabilities are declared, not assumed
--------------------------------------
``KernelInfo.capabilities`` is the kernel's own, explicit statement of what it
supports. A capability in ``KernelCapability`` that no kernel in this SDK
provides is not implemented by the SDK. Three capabilities are *reserved*
(``RESERVED_CAPABILITIES``): ``solid_boolean``, ``step_import`` and
``step_export``. They name future work, and no operation contract or protocol
exists for them yet, so declaring one gives a kernel no callable operation.

Guarded calls
-------------
``apply_mesh_transform``, ``apply_mesh_boolean``, ``apply_mesh_simplification``
and ``apply_mesh_repair`` are the one safe way to call a kernel. Each:

1. checks the request type (a wrong type raises ``TypeError``, a programming
   error),
2. reads ``kernel.info`` and requires the capability, otherwise raises
   ``GeometryKernelError`` with ``unsupported_operation``,
3. calls the kernel method once. It does not retry, cache or log,
4. maps failures to ``GeometryKernelError`` with a stable code (below),
5. checks the postconditions of the result that need no geometry: the result type,
   the unit, and the documented counts. It does **not** check that a Boolean is
   geometrically correct.

Failure mapping, with the original exception kept as ``__cause__``:

- a ``GeometryKernelError`` the kernel raised itself passes through unchanged,
- ``ImportError`` (a missing optional library) becomes ``kernel_unavailable``,
- ``MemoryError`` and ``TimeoutError`` become ``resource_limit_exceeded``,
- ``pydantic.ValidationError`` (the kernel built an invalid mesh or result)
  becomes ``invalid_kernel_result``,
- any other ``Exception`` becomes ``kernel_execution_failed``.

A ``BaseException`` that is not an ``Exception``, such as ``KeyboardInterrupt``,
is never caught. A kernel that cannot be described (reading ``info`` raises)
becomes ``kernel_unavailable``.

Writing an adapter
------------------
An adapter for a third-party library is a class with an ``info`` property and the
methods for the capabilities it supports. It imports its library inside its
methods or constructor, so importing the SDK never imports the library. It
converts the request's ``Mesh3D`` to the library's types, calls the library,
converts the result back to ``Mesh3D`` in the same unit and returns it. It
raises ``GeometryKernelError`` with ``invalid_geometry_input`` when it rejects
the input, and it lets library exceptions escape: the guarded call wraps them. It
returns no library object. Its input and output are SDK contracts only.
"""

import re
from enum import StrEnum
from typing import Annotated, Protocol, runtime_checkable

from pydantic import Field, StringConstraints, ValidationError, field_validator

from shapein3d.contracts import ContractModel
from shapein3d.geometry.errors import GeometryKernelError, GeometryKernelErrorCode
from shapein3d.geometry.mesh import Mesh3D
from shapein3d.geometry.operations import (
    MeshBooleanRequest,
    MeshRepairRequest,
    MeshRepairResult,
    MeshSimplificationRequest,
    MeshTransformRequest,
)

_KERNEL_ID = re.compile(r"^[a-z][a-z0-9._-]{0,63}$")
_Version = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, strict=True)]


class KernelCapability(StrEnum):
    """Something a kernel can declare that it supports. The values are stable identifiers."""

    MESH_TRANSFORM = "mesh_transform"
    """Apply an affine transform to a mesh."""

    MESH_BOOLEAN = "mesh_boolean"
    """Union, difference and intersection of two meshes."""

    MESH_SIMPLIFICATION = "mesh_simplification"
    """Reduce the number of faces of a mesh."""

    MESH_REPAIR = "mesh_repair"
    """Apply explicitly requested repairs to a mesh."""

    SOLID_BOOLEAN = "solid_boolean"
    """Reserved. Boolean operations on exact solids. No contract or protocol exists yet."""

    STEP_IMPORT = "step_import"
    """Reserved. Reading STEP files. No contract or protocol exists yet."""

    STEP_EXPORT = "step_export"
    """Reserved. Writing STEP files. No contract or protocol exists yet."""


RESERVED_CAPABILITIES = frozenset(
    {KernelCapability.SOLID_BOOLEAN, KernelCapability.STEP_IMPORT, KernelCapability.STEP_EXPORT}
)
"""Capabilities that name future work and have no operation contract in the SDK yet."""

_ORDER = {capability: position for position, capability in enumerate(KernelCapability)}


class KernelInfo(ContractModel):
    """What a kernel says about itself. The capability list is the kernel's own declaration."""

    kernel_id: str = Field(
        strict=True,
        description=(
            "Stable identifier of the kernel: lowercase letters, digits, '.', '_' and '-', "
            "starting with a letter, at most 64 characters. It names the implementation and never changes between versions."
        ),
    )
    version: _Version | None = Field(
        default=None, description="Version of the implementation or of the library it wraps, when known."
    )
    capabilities: tuple[KernelCapability, ...] = Field(
        default=(),
        description=(
            "The capabilities the kernel declares, without repeats. Stored in the order of KernelCapability so "
            "equal declarations serialize identically."
        ),
    )

    @field_validator("kernel_id")
    @classmethod
    def _check_kernel_id(cls, value: str) -> str:
        if _KERNEL_ID.fullmatch(value) is None:
            raise ValueError(
                "kernel_id must start with a lowercase letter and contain only lowercase letters, "
                "digits, '.', '_' and '-' (at most 64 characters)"
            )
        return value

    @field_validator("capabilities")
    @classmethod
    def _check_capabilities(cls, value: tuple[KernelCapability, ...]) -> tuple[KernelCapability, ...]:
        if len(set(value)) != len(value):
            raise ValueError("capabilities must not repeat a capability")
        return tuple(sorted(value, key=_ORDER.__getitem__))

    def supports(self, capability: KernelCapability) -> bool:
        """Whether the kernel declares ``capability``."""
        return capability in self.capabilities


@runtime_checkable
class GeometryKernel(Protocol):
    """Anything that describes itself as a geometry kernel."""

    @property
    def info(self) -> KernelInfo:
        """The kernel's identity and declared capabilities."""
        ...


@runtime_checkable
class MeshTransformKernel(GeometryKernel, Protocol):
    """A kernel that declares ``mesh_transform``."""

    def transform_mesh(self, request: MeshTransformRequest, /) -> Mesh3D:
        """Return the mesh with every vertex transformed. See ``MeshTransformRequest``."""
        ...


@runtime_checkable
class MeshBooleanKernel(GeometryKernel, Protocol):
    """A kernel that declares ``mesh_boolean``."""

    def boolean_mesh(self, request: MeshBooleanRequest, /) -> Mesh3D:
        """Return the Boolean combination of the two meshes. See ``MeshBooleanRequest``."""
        ...


@runtime_checkable
class MeshSimplificationKernel(GeometryKernel, Protocol):
    """A kernel that declares ``mesh_simplification``."""

    def simplify_mesh(self, request: MeshSimplificationRequest, /) -> Mesh3D:
        """Return a mesh with fewer faces. See ``MeshSimplificationRequest``."""
        ...


@runtime_checkable
class MeshRepairKernel(GeometryKernel, Protocol):
    """A kernel that declares ``mesh_repair``."""

    def repair_mesh(self, request: MeshRepairRequest, /) -> MeshRepairResult:
        """Apply exactly the requested repairs. See ``MeshRepairRequest``."""
        ...


def _fail(code: GeometryKernelErrorCode) -> GeometryKernelError:
    return GeometryKernelError(code)


def _read_info(kernel: object) -> KernelInfo:
    try:
        info = kernel.info  # type: ignore[attr-defined]
    except AttributeError:
        raise TypeError("kernel must have an info property") from None
    except GeometryKernelError:
        raise
    except Exception as exc:
        raise _fail(GeometryKernelErrorCode.KERNEL_UNAVAILABLE) from exc
    if not isinstance(info, KernelInfo):
        raise TypeError(f"kernel.info must be a KernelInfo, not {type(info).__name__}")
    return info


def _invoke[Request: ContractModel](
    kernel: object,
    capability: KernelCapability,
    method_name: str,
    request: Request,
    request_type: type[Request],
) -> object:
    """Call ``kernel.<method_name>(request)`` once and map its failures. See the module documentation."""
    if not isinstance(request, request_type):
        raise TypeError(f"request must be a {request_type.__name__}, not {type(request).__name__}")
    info = _read_info(kernel)
    if not info.supports(capability):
        raise _fail(GeometryKernelErrorCode.UNSUPPORTED_OPERATION)
    method = getattr(kernel, method_name, None)
    if not callable(method):
        raise _fail(GeometryKernelErrorCode.UNSUPPORTED_OPERATION)
    try:
        return method(request)
    except GeometryKernelError:
        raise
    except ValidationError as exc:
        raise _fail(GeometryKernelErrorCode.INVALID_KERNEL_RESULT) from exc
    except ImportError as exc:
        raise _fail(GeometryKernelErrorCode.KERNEL_UNAVAILABLE) from exc
    except (MemoryError, TimeoutError) as exc:
        raise _fail(GeometryKernelErrorCode.RESOURCE_LIMIT_EXCEEDED) from exc
    except Exception as exc:
        raise _fail(GeometryKernelErrorCode.KERNEL_EXECUTION_FAILED) from exc


def _require_mesh_result(result: object, unit_source: Mesh3D) -> Mesh3D:
    if not isinstance(result, Mesh3D) or result.unit != unit_source.unit:
        raise _fail(GeometryKernelErrorCode.INVALID_KERNEL_RESULT)
    return result


def apply_mesh_transform(kernel: MeshTransformKernel, request: MeshTransformRequest) -> Mesh3D:
    """Transform a mesh through ``kernel``. See the module documentation for the guarded call.

    Postconditions checked: the result is a ``Mesh3D`` in the input's unit with the
    same number of vertices and faces.

    Raises:
        GeometryKernelError: With the code that describes the failure.
        TypeError: If ``request`` has the wrong type or ``kernel`` has no ``info``.
    """
    result = _require_mesh_result(
        _invoke(kernel, KernelCapability.MESH_TRANSFORM, "transform_mesh", request, MeshTransformRequest),
        request.mesh,
    )
    if result.vertex_count != request.mesh.vertex_count or result.face_count != request.mesh.face_count:
        raise _fail(GeometryKernelErrorCode.INVALID_KERNEL_RESULT)
    return result


def apply_mesh_boolean(kernel: MeshBooleanKernel, request: MeshBooleanRequest) -> Mesh3D:
    """Combine two meshes through ``kernel``. See the module documentation for the guarded call.

    Postconditions checked: the result is a ``Mesh3D`` in the operands' unit. It may
    be empty. Geometric correctness is not checked.

    Raises:
        GeometryKernelError: With the code that describes the failure.
        TypeError: If ``request`` has the wrong type or ``kernel`` has no ``info``.
    """
    return _require_mesh_result(
        _invoke(kernel, KernelCapability.MESH_BOOLEAN, "boolean_mesh", request, MeshBooleanRequest),
        request.left,
    )


def apply_mesh_simplification(kernel: MeshSimplificationKernel, request: MeshSimplificationRequest) -> Mesh3D:
    """Simplify a mesh through ``kernel``. See the module documentation for the guarded call.

    Postconditions checked: the result is a ``Mesh3D`` in the input's unit with no
    more faces than the input.

    Raises:
        GeometryKernelError: With the code that describes the failure.
        TypeError: If ``request`` has the wrong type or ``kernel`` has no ``info``.
    """
    result = _require_mesh_result(
        _invoke(kernel, KernelCapability.MESH_SIMPLIFICATION, "simplify_mesh", request, MeshSimplificationRequest),
        request.mesh,
    )
    if result.face_count > request.mesh.face_count:
        raise _fail(GeometryKernelErrorCode.INVALID_KERNEL_RESULT)
    return result


def apply_mesh_repair(kernel: MeshRepairKernel, request: MeshRepairRequest) -> MeshRepairResult:
    """Repair a mesh through ``kernel``. See the module documentation for the guarded call.

    Postconditions checked: the result is a ``MeshRepairResult`` whose mesh is in the
    input's unit and whose applied actions are a subset of the requested ones.

    Raises:
        GeometryKernelError: With the code that describes the failure.
        TypeError: If ``request`` has the wrong type or ``kernel`` has no ``info``.
    """
    result = _invoke(kernel, KernelCapability.MESH_REPAIR, "repair_mesh", request, MeshRepairRequest)
    if not isinstance(result, MeshRepairResult) or result.mesh.unit != request.mesh.unit:
        raise _fail(GeometryKernelErrorCode.INVALID_KERNEL_RESULT)
    if not set(result.applied_actions) <= set(request.actions):
        raise _fail(GeometryKernelErrorCode.INVALID_KERNEL_RESULT)
    return result
