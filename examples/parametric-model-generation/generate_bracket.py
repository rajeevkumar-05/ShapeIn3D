"""Generate an L-shaped bracket from a parametric geometry document.

The script builds a ``GeometryDocument`` from a few parameters, runs the SDK's generation
workflow (compile, execute, verify, export) and writes ``bracket.stl`` to the output directory.
The bracket is two boxes joined with a Boolean union and drilled with a Boolean difference,
so the script needs the optional ``geometry-mesh`` extra (``pip install "shapein3d-sdk[geometry-mesh]"``).
Without it the script prints a message and exits with status 2.

Usage:
    python generate_bracket.py [output_directory]
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

from shapein3d.contracts import ExportFormat, LengthUnit
from shapein3d.geometry import GeometryKernelError, mesh_signed_volume
from shapein3d.verification import ScalarConstraint, Tolerance, VerificationSpec
from shapein3d.workflows import GeometryGenerationWorkflow

WIDTH = 30.0
BASE_LENGTH = 60.0
WALL_HEIGHT = 40.0
THICKNESS = 5.0
HOLE_RADIUS = 4.0


def bracket_document(*, with_hole: bool) -> dict:
    """An L bracket: a base plate and an upright wall that overlap along one edge."""
    nodes: list[dict] = [
        {"id": "base", "op": "box", "size_x": BASE_LENGTH, "size_y": WIDTH, "size_z": THICKNESS},
        {"id": "wall_box", "op": "box", "size_x": THICKNESS, "size_y": WIDTH, "size_z": WALL_HEIGHT},
        {
            "id": "wall",
            "op": "translate",
            "input": "wall_box",
            "offset": {"x": -(BASE_LENGTH - THICKNESS) / 2, "y": 0, "z": (WALL_HEIGHT - THICKNESS) / 2},
        },
    ]
    result_node = "base"
    if with_hole:
        nodes += [
            {"id": "hole_cylinder", "op": "cylinder", "radius": HOLE_RADIUS, "height": THICKNESS * 3},
            {"id": "hole", "op": "translate", "input": "hole_cylinder", "offset": {"x": 15, "y": 0, "z": 0}},
            {"id": "base_with_hole", "op": "boolean", "operation": "difference", "inputs": ["base", "hole"]},
        ]
        result_node = "base_with_hole"
    nodes.append({"id": "bracket", "op": "boolean", "operation": "union", "inputs": [result_node, "wall"]})
    return {
        "ir_version": 1,
        "coordinate_convention": "shapein3d_rh_z_up_v1",
        "nodes": nodes,
        "outputs": [{"name": "bracket", "node": "bracket", "representation": "solid"}],
    }


def mesh_kernels() -> list:
    """The optional Boolean kernel, or an empty list when the geometry-mesh extra is missing."""
    try:
        from shapein3d.geometry.adapters import TrimeshManifoldKernel

        return [TrimeshManifoldKernel()]
    except GeometryKernelError:
        return []


def generate(output_directory: Path) -> Path:
    kernels = mesh_kernels()
    if not kernels:
        print("geometry-mesh extra not installed: Booleans are unavailable, so no bracket can be built.")
        raise SystemExit(2)

    # Volume of the L: base plate + wall, minus the overlap of the two boxes, minus the bolt hole
    # (a cylinder is tessellated, so the hole is compared with a tolerance).
    overlap = THICKNESS * WIDTH * THICKNESS
    solid_volume = BASE_LENGTH * WIDTH * THICKNESS + THICKNESS * WIDTH * WALL_HEIGHT - overlap
    hole_volume = math.pi * HOLE_RADIUS**2 * THICKNESS
    spec = VerificationSpec(
        unit=LengthUnit.MM,
        volume=ScalarConstraint(expected=solid_volume - hole_volume, tolerance=Tolerance(absolute=0, relative=0.02)),
    )

    class FileSink:
        def __init__(self, path: Path) -> None:
            self._path = path
            self._path.write_bytes(b"")

        def write(self, data: bytes) -> None:
            with self._path.open("ab") as handle:
                handle.write(data)

    output_directory.mkdir(parents=True, exist_ok=True)
    target = output_directory / "bracket.stl"
    workflow = GeometryGenerationWorkflow(
        kernels=kernels,
        specs={"bracket": spec},
        export_format=ExportFormat.STL,
        sink_factory=lambda name: FileSink(target),
    )
    result = workflow.run(bracket_document(with_hole=True))
    if not result.ok:
        failure = result.failure
        raise SystemExit(f"generation failed at stage {failure.stage.value}: {failure.code.value}")
    output = result.output("bracket")
    mesh = result.execution.output("bracket").mesh
    print(f"bracket: {len(mesh.faces)} faces, volume {mesh_signed_volume(mesh):.1f} mm3")
    print(f"verified: {output.verification.verified}; wrote {target.name} ({target.stat().st_size} bytes)")
    return target


if __name__ == "__main__":
    generate(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("bracket-output"))
