"""Shared helpers for the real-world workflow examples (M019). Not an example itself.

Everything here uses public ShapeIn3D APIs and the Python standard library only:

- ``box_from_min`` and ``tube_from_base``: primitives positioned by a corner or a base point, so that a drawing's
  dimensions (``x from 0 to 120``) map directly to code. The SDK's primitives are centred on the origin; these move
  them with the built-in deterministic transform kernel.
- ``moved`` and ``turned_about_z``: rigid motions through ``apply_mesh_transform``.
- ``export_and_validate``: export one mesh, write the file, and check the file independently of the exporter (size,
  SHA-256, a read-back with the SDK's reader for STL/OBJ/PLY, the glTF container for GLB).
- ``write_svg``: an orthographic outline drawing (front or top view) of named parts, from their real vertices.
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
from dataclasses import dataclass
from pathlib import Path

from shapein3d.contracts import ExportFormat, LengthUnit, Transform3D, Vector3D
from shapein3d.exporters import MeshExportError, export_mesh
from shapein3d.geometry import (
    DeterministicTransformKernel,
    Mesh3D,
    MeshFileFormat,
    MeshReadError,
    MeshTransformRequest,
    TessellationSettings,
    apply_mesh_transform,
    read_mesh,
    tessellate_box,
    tessellate_cylinder,
    tessellate_tube,
    unit_factor,
)

KERNEL = DeterministicTransformKernel()
READERS = {ExportFormat.STL: MeshFileFormat.STL, ExportFormat.OBJ: MeshFileFormat.OBJ, ExportFormat.PLY: MeshFileFormat.PLY}
# float32 formats (binary STL, GLB) keep about 7 significant digits; 1e-6 of the largest coordinate is the SDK's own
# read-back tolerance for them. OBJ, ASCII STL and PLY (float64) are exact.
FLOAT32_RELATIVE = 1e-6


class WorkflowInputError(ValueError):
    """A workflow parameter is outside the range the workflow is designed for."""


def require_positive(**values: float) -> None:
    """Raise ``WorkflowInputError`` naming every parameter that is not a finite number greater than zero."""
    bad = [name for name, value in values.items() if not (isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value) and value > 0)]
    if bad:
        raise WorkflowInputError(f"must be finite and greater than zero: {', '.join(bad)}")


def moved(mesh: Mesh3D, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> Mesh3D:
    """``mesh`` translated by ``(x, y, z)`` in its own unit."""
    return apply_mesh_transform(KERNEL, MeshTransformRequest(mesh=mesh, transform=Transform3D.from_translation(Vector3D(x=x, y=y, z=z))))


def turned_about_z(mesh: Mesh3D, quarter_turns: int) -> Mesh3D:
    """``mesh`` turned by ``quarter_turns`` x 90 degrees about the Z axis through the origin (right-hand rule)."""
    turn = Transform3D.from_axis_angle(Vector3D(x=0, y=0, z=1), quarter_turns * math.pi / 2)
    return apply_mesh_transform(KERNEL, MeshTransformRequest(mesh=mesh, transform=turn))


# Why parts are positioned by their faces, not by a translation of their centre: interference and clearance are exact
# on the stored coordinates (ADR-005), so two parts designed to touch must have *the same float* on the shared face.
# ``14.8 + (-0.8)`` need not equal ``14.0`` exactly, while a face set directly to ``z0`` and the next part's face set
# to the same ``z0`` always match. The helpers below take the topology of an SDK primitive and put each of its
# extreme faces exactly where the drawing says.


def box_between(lo: tuple[float, float, float], hi: tuple[float, float, float]) -> Mesh3D:
    """The box from corner ``lo`` to corner ``hi`` (each coordinate of ``hi`` greater than that of ``lo``)."""
    if not all(a < b for a, b in zip(lo, hi, strict=True)):
        raise WorkflowInputError("a box needs lo < hi on every axis")
    template = tessellate_box(1, 1, 1)  # vertices at +-0.5: the sign says which face a vertex is on
    vertices = tuple(
        Vector3D(x=hi[0] if v.x > 0 else lo[0], y=hi[1] if v.y > 0 else lo[1], z=hi[2] if v.z > 0 else lo[2]) for v in template.vertices
    )
    return Mesh3D(vertices=vertices, faces=template.faces, unit=template.unit, coordinate_convention=template.coordinate_convention)


def _standing(round_part: Mesh3D, x: float, y: float, z_bottom: float, z_top: float) -> Mesh3D:
    vertices = tuple(Vector3D(x=v.x + x, y=v.y + y, z=z_top if v.z > 0 else z_bottom) for v in round_part.vertices)
    return Mesh3D(vertices=vertices, faces=round_part.faces, unit=round_part.unit, coordinate_convention=round_part.coordinate_convention)


def seated(mesh: Mesh3D, z_bottom: float, z_top: float) -> Mesh3D:
    """``mesh`` (a prism with flat, horizontal bottom and top faces) with its bottom at ``z_bottom`` and top at ``z_top``.

    Use it after a rotation about Z and a horizontal translation, to put a part exactly on a surface.
    """
    bounds = mesh.bounds
    assert bounds is not None
    lo, hi = bounds.min_corner.z, bounds.max_corner.z
    if any(v.z not in (lo, hi) for v in mesh.vertices):
        raise WorkflowInputError("seated() needs a part whose vertices all lie on its bottom or top face")
    vertices = tuple(Vector3D(x=v.x, y=v.y, z=z_top if v.z == hi else z_bottom) for v in mesh.vertices)
    return Mesh3D(vertices=vertices, faces=mesh.faces, unit=mesh.unit, coordinate_convention=mesh.coordinate_convention)


def tube_standing(outer_radius: float, inner_radius: float, x: float, y: float, z_bottom: float, z_top: float, segments: int = 32) -> Mesh3D:
    """A tube with its axis on the vertical line through ``(x, y)``, from height ``z_bottom`` to ``z_top``."""
    tube = tessellate_tube(outer_radius, inner_radius, z_top - z_bottom, TessellationSettings(cylinder_segments=segments))
    return _standing(tube, x, y, z_bottom, z_top)


def cylinder_standing(radius: float, x: float, y: float, z_bottom: float, z_top: float, segments: int = 32) -> Mesh3D:
    """A solid cylinder with its axis on the vertical line through ``(x, y)``, from ``z_bottom`` to ``z_top``."""
    cylinder = tessellate_cylinder(radius, z_top - z_bottom, TessellationSettings(cylinder_segments=segments))
    return _standing(cylinder, x, y, z_bottom, z_top)


# --- export and independent validation ------------------------------------------------------------------------


@dataclass(frozen=True)
class Artifact:
    """One exported file and what was checked about it."""

    path: Path
    format: ExportFormat
    byte_size: int
    sha256: str
    exporter_verified: bool
    independent_check: str


class ArtifactError(RuntimeError):
    """An exported file failed an independent check."""


def _close(a: float, b: float, scale: float, relative: float) -> bool:
    return abs(a - b) <= relative * scale


def _check_bounds(mesh: Mesh3D, lo: tuple[float, float, float], hi: tuple[float, float, float], relative: float, what: str) -> None:
    bounds = mesh.bounds
    assert bounds is not None
    expected = (bounds.min_corner.x, bounds.min_corner.y, bounds.min_corner.z, bounds.max_corner.x, bounds.max_corner.y, bounds.max_corner.z)
    scale = max(abs(v) for v in expected) or 1.0
    if not all(_close(a, b, scale, relative) for a, b in zip((*lo, *hi), expected, strict=True)):
        raise ArtifactError(f"{what}: bounds {lo}..{hi} differ from the mesh's {expected}")


def _check_glb(data: bytes, mesh: Mesh3D) -> str:
    """Parse the GLB container with the standard library and compare its position bounds (metres) with the mesh."""
    if len(data) < 20:
        raise ArtifactError("GLB: shorter than its header")
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF" or version != 2 or length != len(data):
        raise ArtifactError("GLB: bad header (magic, version or length)")
    chunk_length, chunk_type = struct.unpack_from("<II", data, 12)
    if chunk_type != 0x4E4F534A:  # 'JSON'
        raise ArtifactError("GLB: the first chunk is not JSON")
    document = json.loads(data[20 : 20 + chunk_length])
    (primitive,) = document["meshes"][0]["primitives"]
    accessor = document["accessors"][primitive["attributes"]["POSITION"]]
    indices = document["accessors"][primitive["indices"]]
    if indices["count"] != 3 * mesh.face_count:
        raise ArtifactError("GLB: the index count does not match the face count")
    # GLB positions are always in metres; convert them back to the mesh's unit with the SDK's exact factor.
    factor = float(unit_factor(LengthUnit.M, mesh.unit))
    lo = (accessor["min"][0] * factor, accessor["min"][1] * factor, accessor["min"][2] * factor)
    hi = (accessor["max"][0] * factor, accessor["max"][1] * factor, accessor["max"][2] * factor)
    _check_bounds(mesh, lo, hi, FLOAT32_RELATIVE, "GLB")
    return f"glTF 2.0 container parsed: {indices['count'] // 3} triangles, position bounds match (float32, metres)"


def export_and_validate(name: str, mesh: Mesh3D, out_dir: Path, formats: tuple[ExportFormat, ...]) -> list[Artifact]:
    """Export ``mesh`` in each format to ``out_dir/name.ext`` and check every file independently.

    Raises ``MeshExportError`` if the SDK refuses the export and ``ArtifactError`` if a written file fails a check.
    A successful return means each file exists, is non-empty, has the size and SHA-256 the exporter reported, and
    was parsed back (STL, OBJ, PLY with ``read_mesh``; GLB with the container check above) with the mesh's face count
    and bounds.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    artifacts = []
    for export_format in formats:
        exported = export_mesh(mesh, export_format)  # raises MeshExportError with a stable code
        path = out_dir / f"{name}.{export_format.value.lower()}"
        path.write_bytes(exported.data)
        check = validate_file(path, export_format, mesh, byte_size=exported.result.byte_size, sha256=exported.result.sha256)
        artifacts.append(Artifact(path, export_format, exported.result.byte_size, exported.result.sha256, exported.result.verified, check))
    return artifacts


def validate_file(path: Path, export_format: ExportFormat, mesh: Mesh3D, *, byte_size: int | None = None, sha256: str | None = None) -> str:
    """Check a written file against the mesh it should contain; return what was checked, or raise ``ArtifactError``.

    The file must exist and be non-empty, match ``byte_size`` and ``sha256`` when given, and parse back: STL, OBJ
    and PLY with ``read_mesh`` (same face count, same bounds: exactly, or within float32 precision for binary STL),
    GLB as a glTF 2.0 container whose index count and position bounds match.
    """
    if not path.is_file():
        raise ArtifactError(f"{path.name}: no file was written")
    data = path.read_bytes()  # read the file, not the bytes in memory
    if not data:
        raise ArtifactError(f"{path.name}: the file is empty")
    if (byte_size is not None and len(data) != byte_size) or (sha256 is not None and hashlib.sha256(data).hexdigest() != sha256):
        raise ArtifactError(f"{path.name}: the file differs from what the exporter reported")
    if export_format not in READERS:
        return _check_glb(data, mesh)
    try:
        again = read_mesh(data, format=READERS[export_format], unit=mesh.unit)
    except MeshReadError as error:
        raise ArtifactError(f"{path.name}: not readable ({error.code.value})") from None
    if again.face_count != mesh.face_count:
        raise ArtifactError(f"{path.name}: {again.face_count} faces read back, {mesh.face_count} expected")
    bounds = again.bounds
    assert bounds is not None
    relative = FLOAT32_RELATIVE if export_format is ExportFormat.STL else 0.0
    lo = (bounds.min_corner.x, bounds.min_corner.y, bounds.min_corner.z)
    hi = (bounds.max_corner.x, bounds.max_corner.y, bounds.max_corner.z)
    _check_bounds(mesh, lo, hi, relative, path.name)
    return f"read back with read_mesh: {again.face_count} faces, bounds match" + (" (float32)" if relative else " exactly")


__all__ = [
    "Artifact",
    "ArtifactError",
    "MeshExportError",
    "WorkflowInputError",
    "box_between",
    "cylinder_standing",
    "export_and_validate",
    "moved",
    "require_positive",
    "seated",
    "tube_standing",
    "turned_about_z",
    "validate_file",
    "write_svg",
]


# --- drawings --------------------------------------------------------------------------------------------------


def _hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Convex hull (Andrew's monotone chain), counterclockwise, without repeated points."""
    pts = sorted(set(points))
    if len(pts) <= 2:
        return pts

    def cross(o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[tuple[float, float]] = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


PALETTE = ("#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#76b7b2", "#edc948", "#b07aa1", "#9c755f", "#bab0ac", "#ff9da7")


def write_svg(path: Path, title: str, parts: dict[str, Mesh3D], view: str, highlight: tuple[str, ...] = ()) -> None:
    """Write an orthographic outline drawing of ``parts``: ``view`` is ``"front"`` (X right, Z up) or ``"top"`` (X right, Y up).

    Each part is drawn as the convex hull of its projected vertices (exact for the convex parts these workflows use,
    an outline for anything else), filled with a translucent colour and labelled in a legend. Parts named in
    ``highlight`` get a red outline. Coordinates are written with two decimals, so the same geometry always gives
    the same file. This is a schematic drawing, not a rendering.
    """
    if view not in ("front", "top"):
        raise ValueError("view must be 'front' or 'top'")
    axis = 2 if view == "front" else 1
    hulls = {}
    for name, mesh in parts.items():
        hulls[name] = _hull([(v.x, v.z if axis == 2 else v.y) for v in mesh.vertices])
    xs = [p[0] for hull in hulls.values() for p in hull]
    ys = [p[1] for hull in hulls.values() for p in hull]
    margin, scale, legend_width = 10.0, 4.0, 190.0
    width = (max(xs) - min(xs)) * scale + 2 * margin
    height = max((max(ys) - min(ys)) * scale + 2 * margin, 18.0 * len(parts) + 10)

    def to_svg(p: tuple[float, float]) -> str:
        return f"{(p[0] - min(xs)) * scale + margin:.2f},{(max(ys) - p[1]) * scale + margin + 24:.2f}"

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width + legend_width:.0f}" height="{height + 34:.0f}" font-family="sans-serif" font-size="12">',
        f'<text x="{margin:.0f}" y="16" font-weight="bold">{title} ({view} view, {"X right, Z up" if view == "front" else "X right, Y up"}; 1 mm = {scale:g} px)</text>',
    ]
    # Draw larger parts first so that small parts stay visible on top of them.
    order = sorted(hulls, key=lambda n: -abs(_area(hulls[n])))
    for name in order:
        colour = PALETTE[list(parts).index(name) % len(PALETTE)]
        stroke = "#d00000" if name in highlight else "#333333"
        points = " ".join(to_svg(p) for p in hulls[name])
        lines.append(f'<polygon points="{points}" fill="{colour}" fill-opacity="0.45" stroke="{stroke}" stroke-width="{2 if name in highlight else 1}"><title>{name}</title></polygon>')
    for index, name in enumerate(parts):
        colour = PALETTE[index % len(PALETTE)]
        y = 34 + 18 * index
        mark = " (flagged)" if name in highlight else ""
        lines.append(f'<rect x="{width + 8:.0f}" y="{y - 10}" width="12" height="12" fill="{colour}" fill-opacity="0.6" stroke="#333333"/>')
        lines.append(f'<text x="{width + 26:.0f}" y="{y}">{name}{mark}</text>')
    lines.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _area(hull: list[tuple[float, float]]) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(hull, hull[1:] + hull[:1], strict=True)) / 2
