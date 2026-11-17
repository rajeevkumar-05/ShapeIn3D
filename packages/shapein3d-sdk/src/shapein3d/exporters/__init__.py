"""Exporters: write a ``Mesh3D`` to STL, OBJ, PLY or GLB bytes, or to an application-supplied sink.

- ``export_mesh(mesh, format)`` returns an ``ExportedMesh`` (``data`` and an ``ExportResult`` with the format,
  byte size, SHA-256, unit note and counts).
- ``export_mesh_to_sink(mesh, format, sink)`` passes the bytes to an ``ExportSink`` and returns the result.
- ``ExportOptions`` (ASCII, explicit target unit, allow empty or invalid, verify) and ``ExportLimits`` are
  plain data. Failures are ``MeshExportError`` with a stable ``MeshExportErrorCode`` and a fixed message.

Output is deterministic and, by default, read back and compared before it is returned. The package depends only
on ``shapein3d.core``, ``shapein3d.contracts`` and ``shapein3d.geometry``, is synchronous and does no filesystem
or network access. See each format module for what is written and with which precision.
"""

from shapein3d.exporters.errors import MeshExportError, MeshExportErrorCode
from shapein3d.exporters.export import SUPPORTED_FORMATS, export_mesh, export_mesh_to_sink
from shapein3d.exporters.limits import ExportLimits
from shapein3d.exporters.result import ExportedMesh, ExportEncoding, ExportOptions, ExportResult, ExportSink

__all__ = [
    "SUPPORTED_FORMATS",
    "ExportEncoding",
    "ExportLimits",
    "ExportOptions",
    "ExportResult",
    "ExportSink",
    "ExportedMesh",
    "MeshExportError",
    "MeshExportErrorCode",
    "export_mesh",
    "export_mesh_to_sink",
]
