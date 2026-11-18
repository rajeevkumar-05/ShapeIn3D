"""GLB (glTF 2.0 binary) writer, using only ``struct`` and ``json``.

Content: one scene, one node, one mesh with one triangle primitive. Positions are a ``VEC3`` accessor of
32-bit floats (with the required ``min`` and ``max``) and indices are a ``SCALAR`` accessor of unsigned
32-bit integers, in the mesh's winding (counterclockwise is front-facing in glTF too). Nothing else is
written: no normals, materials or textures.

Units: glTF defines its unit as the **metre**, so the mesh is converted to metres explicitly with the exact
factors of ``shapein3d.geometry.units`` (``convert_mesh_unit``) before it is written, and then rounded to
float32. The unit of the mesh is recorded in ``asset.extras.shapein3d`` (``source_unit``, ``unit`` and
``scale_to_metres`` as an exact ``[numerator, denominator]`` pair), so the original unit can be recovered.

Axes: the SDK frame is Z up and glTF is conventionally Y up. **No axis conversion is applied**: vertices keep
the SDK frame, and ``asset.extras.shapein3d.coordinate_convention`` names it, with ``axes_converted`` false.
A viewer that assumes Y up shows the model rotated. The application rotates it on import if it needs to.

The output is deterministic: sorted JSON keys with fixed separators, fixed padding and no timestamps. A mesh
without faces is written as a scene with no geometry.
"""

import json
import struct

from shapein3d.contracts import LengthUnit
from shapein3d.exporters._common import Corners, clean, pack
from shapein3d.exporters.errors import MeshExportError, MeshExportErrorCode
from shapein3d.geometry import COORDINATE_CONVENTION, Mesh3D
from shapein3d.geometry.units import unit_factor

_MAGIC = 0x46546C67  # "glTF"
_JSON_CHUNK = 0x4E4F534A
_BIN_CHUNK = 0x004E4942
_FLOAT = 5126
_UNSIGNED_INT = 5125
_ARRAY_BUFFER = 34962
_ELEMENT_ARRAY_BUFFER = 34963
_MAX_GLB_BYTES = (1 << 32) - 1


def _pad(data: bytes, fill: bytes) -> bytes:
    return data + fill * (-len(data) % 4)


def binary_chunk_size(vertex_count: int, face_count: int) -> int:
    return 12 * vertex_count + 12 * face_count


def estimated_size(vertex_count: int, face_count: int) -> int:
    """A safe upper bound of the size before anything is built (the JSON chunk is below 1 KiB)."""
    return 12 + 8 + 1024 + 8 + binary_chunk_size(vertex_count, face_count)


def _extras(source: LengthUnit) -> dict[str, object]:
    factor = unit_factor(source, LengthUnit.M)
    return {
        "shapein3d": {
            "axes_converted": False,
            "coordinate_convention": COORDINATE_CONVENTION,
            "scale_to_metres": [factor.numerator, factor.denominator],
            "source_unit": LengthUnit(source).value,
            "unit": LengthUnit.M.value,
        }
    }


def write_glb(mesh_in_metres: Mesh3D, source: LengthUnit) -> bytes:
    """Write ``mesh_in_metres`` (already converted by the caller) and record ``source`` as the original unit."""
    if mesh_in_metres.unit != LengthUnit.M:
        raise MeshExportError(MeshExportErrorCode.INVALID_UNIT)
    document: dict[str, object] = {
        "asset": {"extras": _extras(source), "generator": "ShapeIn3D", "version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{}],
    }
    binary = b""
    if mesh_in_metres.faces:
        count = len(mesh_in_metres.vertices)
        positions = [(clean(v.x), clean(v.y), clean(v.z)) for v in mesh_in_metres.vertices]
        position_bytes = b"".join(pack("<3f", *p) for p in positions)
        index_bytes = b"".join(struct.pack("<3I", f.v0, f.v1, f.v2) for f in mesh_in_metres.faces)
        binary = position_bytes + index_bytes
        floats = [struct.unpack("<3f", position_bytes[12 * i : 12 * i + 12]) for i in range(count)]
        lows = [min(p[axis] for p in floats) for axis in range(3)]
        highs = [max(p[axis] for p in floats) for axis in range(3)]
        document["nodes"] = [{"mesh": 0}]
        document["meshes"] = [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "mode": 4}]}]
        document["accessors"] = [
            {"bufferView": 0, "componentType": _FLOAT, "count": count, "max": highs, "min": lows, "type": "VEC3"},
            {"bufferView": 1, "componentType": _UNSIGNED_INT, "count": 3 * len(mesh_in_metres.faces), "type": "SCALAR"},
        ]
        document["bufferViews"] = [
            {"buffer": 0, "byteLength": len(position_bytes), "byteOffset": 0, "target": _ARRAY_BUFFER},
            {
                "buffer": 0,
                "byteLength": len(index_bytes),
                "byteOffset": len(position_bytes),
                "target": _ELEMENT_ARRAY_BUFFER,
            },
        ]
        document["buffers"] = [{"byteLength": len(binary)}]
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    json_chunk = _pad(text.encode("ascii"), b" ")
    chunks = struct.pack("<II", len(json_chunk), _JSON_CHUNK) + json_chunk
    if binary:
        bin_chunk = _pad(binary, b"\0")
        chunks += struct.pack("<II", len(bin_chunk), _BIN_CHUNK) + bin_chunk
    total = 12 + len(chunks)
    if total > _MAX_GLB_BYTES:
        raise MeshExportError(MeshExportErrorCode.OUTPUT_TOO_LARGE)
    return struct.pack("<III", _MAGIC, 2, total) + chunks


def parse_glb(data: bytes) -> tuple[dict[str, object], list[Corners]]:
    """Parse output of ``write_glb``: the ``asset.extras.shapein3d`` mapping and the face corners (float32 values).

    This is a strict parser for what this module writes, used to verify exports. It is not a general glTF reader.
    Any deviation raises ``MeshExportError`` with ``verification_failed``.
    """
    bad = MeshExportError(MeshExportErrorCode.VERIFICATION_FAILED)
    try:
        magic, version, total = struct.unpack_from("<III", data, 0)
        if magic != _MAGIC or version != 2 or total != len(data):
            raise bad
        offset = 12
        chunks: dict[int, bytes] = {}
        while offset < total:
            length, kind = struct.unpack_from("<II", data, offset)
            offset += 8
            if length % 4 or offset + length > total or kind in chunks:
                raise bad
            chunks[kind] = data[offset : offset + length]
            offset += length
        document = json.loads(chunks[_JSON_CHUNK].decode("ascii"))
        extras = document["asset"]["extras"]["shapein3d"]
        if "meshes" not in document:
            return extras, []
        binary = chunks[_BIN_CHUNK]
        accessors, views = document["accessors"], document["bufferViews"]
        primitive = document["meshes"][0]["primitives"][0]
        pos, idx = accessors[primitive["attributes"]["POSITION"]], accessors[primitive["indices"]]
        if pos["componentType"] != _FLOAT or pos["type"] != "VEC3" or idx["componentType"] != _UNSIGNED_INT:
            raise bad
        pview, iview = views[pos["bufferView"]], views[idx["bufferView"]]
        flat = struct.unpack_from(f"<{3 * pos['count']}f", binary, pview["byteOffset"])
        order = struct.unpack_from(f"<{idx['count']}I", binary, iview["byteOffset"])
        if idx["count"] % 3 or max(order) >= pos["count"]:
            raise bad
        pts = [tuple(flat[3 * i : 3 * i + 3]) for i in range(pos["count"])]
        faces = [(pts[order[i]], pts[order[i + 1]], pts[order[i + 2]]) for i in range(0, len(order), 3)]
        return extras, faces
    except MeshExportError:
        raise
    except (KeyError, IndexError, TypeError, ValueError, struct.error, UnicodeDecodeError):
        raise bad from None
