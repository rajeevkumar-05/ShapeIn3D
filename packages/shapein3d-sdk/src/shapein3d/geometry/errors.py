"""Errors raised at the geometry-kernel boundary.

A geometry kernel is any engine that implements the protocols in
``shapein3d.geometry.kernel``. Every failure of a kernel call that the SDK
reports on purpose raises ``GeometryKernelError``, which carries a stable,
machine-readable ``code`` from ``GeometryKernelErrorCode``. Applications should
branch on ``code``, not on the message text. Third-party exceptions are never
part of the SDK's public error contract.

``unsupported_operation``
    The kernel does not declare the capability the operation needs (or declares
    it but has no such method).
``invalid_geometry_input``
    The kernel rejected the geometry it was given, for example because a
    Boolean operand is not closed. A kernel raises this itself when it knows the
    input is the problem. The SDK never repairs input silently.
``kernel_execution_failed``
    The kernel raised an unexpected exception while running the operation.
``kernel_unavailable``
    The kernel cannot run here, for example because an optional library it needs
    is not installed (it raised ``ImportError``) or its description could not be
    read.
``resource_limit_exceeded``
    The kernel ran out of memory or time (``MemoryError`` or ``TimeoutError``),
    or enforced one of its own limits.
``invalid_kernel_result``
    The kernel returned something that is not a valid result for the request:
    the wrong type, a result that breaks a documented postcondition such as the
    unit, or a mesh that fails validation.
``ambiguous_operation``
    The operation could be carried out in more than one way and the input does not say
    which is intended, for example which of two equal halves of a surface has the right
    winding. The kernel refuses rather than guess. Added in M008-T04.

``unsupported_operation`` is also raised by a kernel that declares a capability but cannot
carry it out on this particular input, for example a repair of a non-orientable surface.

Messages are fixed text chosen by the code. They never include geometry,
identifiers or any value from the request. A kernel adapter may add a ``hint``: a
fixed sentence written by the adapter's author, such as how to install the optional
dependencies the kernel needs. A hint is a constant of the adapter and never
contains request data. When the SDK wraps an exception that
the kernel raised, the original is kept as ``__cause__``, so the kernel's own
diagnostics stay available. That original comes from the application's kernel
adapter, so applications must take care when they log it.
"""

from enum import StrEnum
from types import MappingProxyType

from shapein3d.core.exceptions import GeometryError


class GeometryKernelErrorCode(StrEnum):
    """Why a geometry-kernel call failed. The values are stable identifiers."""

    UNSUPPORTED_OPERATION = "unsupported_operation"
    """The kernel does not support the operation."""

    INVALID_GEOMETRY_INPUT = "invalid_geometry_input"
    """The kernel rejected the geometry it was given."""

    KERNEL_EXECUTION_FAILED = "kernel_execution_failed"
    """The kernel raised an unexpected exception."""

    KERNEL_UNAVAILABLE = "kernel_unavailable"
    """The kernel cannot run in this environment."""

    RESOURCE_LIMIT_EXCEEDED = "resource_limit_exceeded"
    """The kernel ran out of memory or time, or hit a limit."""

    INVALID_KERNEL_RESULT = "invalid_kernel_result"
    """The kernel returned a result that is not valid for the request."""

    AMBIGUOUS_OPERATION = "ambiguous_operation"
    """The input does not determine how the operation should be carried out."""


_MESSAGES = MappingProxyType(
    {
        GeometryKernelErrorCode.UNSUPPORTED_OPERATION: "The geometry kernel does not support this operation.",
        GeometryKernelErrorCode.INVALID_GEOMETRY_INPUT: "The geometry kernel rejected the input geometry.",
        GeometryKernelErrorCode.KERNEL_EXECUTION_FAILED: "The geometry kernel failed while running the operation.",
        GeometryKernelErrorCode.KERNEL_UNAVAILABLE: "The geometry kernel is not available.",
        GeometryKernelErrorCode.RESOURCE_LIMIT_EXCEEDED: "The geometry kernel exceeded a resource limit.",
        GeometryKernelErrorCode.INVALID_KERNEL_RESULT: "The geometry kernel returned a result that is not valid.",
        GeometryKernelErrorCode.AMBIGUOUS_OPERATION: "The geometry kernel cannot tell from the input how to carry out the operation.",
    }
)
"""Fixed message for each code. None of them contains geometry or request values."""


class GeometryKernelError(GeometryError):
    """A geometry-kernel call failed for the reason given by ``code``.

    It derives from ``shapein3d.core.exceptions.GeometryError``, so code that
    catches ``GeometryError`` also catches it.

    Attributes:
        code: Why the call failed.

    The message is fixed by the code; see the module documentation. A kernel
    may raise it directly when it knows which failure occurred, for example
    ``invalid_geometry_input``; the SDK's guarded calls let it through unchanged.
    """

    def __init__(self, code: GeometryKernelErrorCode, *, hint: str | None = None) -> None:
        """Create an error for code.

        Args:
            code: A ``GeometryKernelErrorCode`` member or its string value.
            hint: An optional fixed sentence added to the message, written by the
                adapter's author (never built from request data).

        Raises:
            ValueError: If code is not a geometry-kernel error code.
            TypeError: If hint is not a string or None.
        """
        self.code = GeometryKernelErrorCode(code)
        if hint is not None and not isinstance(hint, str):
            raise TypeError("hint must be a string or None")
        self.hint = hint
        message = _MESSAGES[self.code]
        super().__init__(f"{message} {hint}" if hint else message)

    def __reduce__(self) -> tuple[object, tuple[GeometryKernelErrorCode, str | None]]:
        # Rebuild from the code and hint, so pickled errors keep both.
        return (_rebuild, (self.code, self.hint))


def _rebuild(code: GeometryKernelErrorCode, hint: str | None) -> GeometryKernelError:
    return GeometryKernelError(code, hint=hint)
