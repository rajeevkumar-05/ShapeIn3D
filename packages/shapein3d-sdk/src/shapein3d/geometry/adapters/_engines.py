"""Loading the optional mesh engines, and failing clearly when they are missing.

This is the only module in the SDK that imports NumPy, Trimesh or Manifold3D, and it
imports them only inside ``load_engines``. Importing the module, the adapters package or
``shapein3d.geometry`` therefore never imports an engine. The architecture test in
``tests/test_import_boundaries.py`` enforces both rules.

The engines come from the optional ``geometry-mesh`` extra. The SDK never installs
anything at runtime. If an engine cannot be imported, ``load_engines`` raises
``GeometryKernelError`` with the code ``kernel_unavailable`` and a hint that names the
extra; the original ``ImportError`` is kept as ``__cause__``.
"""

import importlib.metadata
from typing import Any, NamedTuple

from shapein3d.geometry.errors import GeometryKernelError, GeometryKernelErrorCode

EXTRA = "geometry-mesh"
"""The optional dependency extra that provides the engines."""

INSTALL_HINT = 'Install the optional mesh geometry dependencies with: pip install "shapein3d-sdk[geometry-mesh]".'

_OLD_MANIFOLD_HINT = (
    "The installed manifold3d is too old: it has no double-precision Mesh64. "
    'Upgrade the optional dependencies with: pip install --upgrade "shapein3d-sdk[geometry-mesh]".'
)


class Engines(NamedTuple):
    """The imported engine modules. They are implementation details of the adapters."""

    numpy: Any
    trimesh: Any
    manifold3d: Any


def load_engines() -> Engines:
    """Import NumPy, Trimesh and Manifold3D.

    Raises:
        GeometryKernelError: ``kernel_unavailable`` if an engine cannot be imported (for
            example because the extra is not installed) or is too old. The hint names the
            extra to install.
    """
    try:
        import manifold3d
        import numpy
        import trimesh
    except Exception as exc:  # ImportError, or a broken binary install
        raise GeometryKernelError(GeometryKernelErrorCode.KERNEL_UNAVAILABLE, hint=INSTALL_HINT) from exc
    if not hasattr(manifold3d, "Mesh64"):
        raise GeometryKernelError(GeometryKernelErrorCode.KERNEL_UNAVAILABLE, hint=_OLD_MANIFOLD_HINT)
    return Engines(numpy=numpy, trimesh=trimesh, manifold3d=manifold3d)


def engine_versions() -> dict[str, str]:
    """Return the installed versions of the engines, for the kernel's ``info``."""
    return {name: importlib.metadata.version(name) for name in ("trimesh", "manifold3d", "numpy")}
