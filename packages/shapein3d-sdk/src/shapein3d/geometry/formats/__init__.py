"""Pure-Python readers for STL, OBJ and PLY meshes.

Each reader takes the file's bytes, a required ``unit`` (these formats are unitless) and optional
``MeshReadLimits``, and returns a ``Mesh3D``. Input is untrusted: limits are enforced before memory
is allocated, and every failure is a ``MeshReadError`` with a stable ``MeshReadErrorCode`` and a fixed
message. The readers read nothing from disk or the network; the application supplies the bytes.
"""

from enum import StrEnum

from shapein3d.contracts import LengthUnit
from shapein3d.geometry.formats.errors import MeshReadError, MeshReadErrorCode, MeshReadLimits
from shapein3d.geometry.formats.obj import read_obj
from shapein3d.geometry.formats.ply import read_ply
from shapein3d.geometry.formats.stl import read_stl
from shapein3d.geometry.mesh import Mesh3D


class MeshFileFormat(StrEnum):
    """The mesh file formats ``read_mesh`` can read."""

    STL = "stl"
    OBJ = "obj"
    PLY = "ply"


def read_mesh(data: bytes, *, format: MeshFileFormat, unit: LengthUnit, limits: MeshReadLimits | None = None) -> Mesh3D:
    """Read ``data`` as the given format. The format is stated by the caller and never guessed.

    Raises:
        ValueError: If ``format`` is not a ``MeshFileFormat``.
        TypeError, MeshReadError: As the reader of that format.
    """
    try:
        chosen = MeshFileFormat(format)
    except ValueError:
        raise ValueError("format must be a MeshFileFormat") from None
    reader = {MeshFileFormat.STL: read_stl, MeshFileFormat.OBJ: read_obj, MeshFileFormat.PLY: read_ply}[chosen]
    return reader(data, unit=unit, limits=limits)


__all__ = [
    "MeshFileFormat",
    "MeshReadError",
    "MeshReadErrorCode",
    "MeshReadLimits",
    "read_mesh",
    "read_obj",
    "read_ply",
    "read_stl",
]
