"""Adapters that connect third-party geometry engines to the SDK's kernel protocols.

An adapter implements the protocols in ``shapein3d.geometry.kernel`` and exchanges only SDK
contracts with its callers. The engines it uses are optional dependencies, imported lazily
when a kernel is constructed, so importing this package imports no engine.

- ``TrimeshManifoldKernel``: mesh transformation (Trimesh) and mesh Booleans (Manifold3D).
  It needs the ``geometry-mesh`` extra: ``pip install "shapein3d-sdk[geometry-mesh]"``.
"""

from shapein3d.geometry.adapters.trimesh_manifold import TrimeshManifoldKernel

__all__ = ["TrimeshManifoldKernel"]
