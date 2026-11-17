"""The geometry resolver: how an application supplies referenced geometry.

A ``geometry_ref`` node names stored geometry by ``GeometryRef``. The executor reads no file and no
network: the application implements ``GeometryResolver`` and returns a ``Mesh3D`` it has already
loaded and verified (for example with ``shapein3d.assets.read_verified_asset``). The executor checks the
result: it must be a ``Mesh3D`` in the unit the node declares (nothing is converted), and a node that
declares a ``solid`` must get a closed, consistently wound solid of positive volume. Resolver
exceptions are reported as ``geometry_resolution_failed`` without their message.
"""

from typing import Protocol, runtime_checkable

from shapein3d.contracts import GeometryRef
from shapein3d.geometry import Mesh3D


@runtime_checkable
class GeometryResolver(Protocol):
    """Anything that returns the mesh a ``GeometryRef`` names."""

    def resolve(self, geometry: GeometryRef, /) -> Mesh3D:
        """Return the verified mesh for ``geometry``. Raise any exception if it cannot be provided."""
        ...
