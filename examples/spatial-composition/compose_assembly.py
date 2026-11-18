"""Compose an assembly of named parts positioned relative to one another, entirely on this machine.

The instructions are read by the SDK's rule-based parser (``shapein3d.instructions``). Each placement
("place drawer on top of shelf centered") becomes a ``PlaceNode``: when the plan executes, the SDK reads
the bounding boxes of the parts it has just built and moves the part so that its box stands in the stated
relation to the other part's box. No AI service, API key, account or network connection is used, and
no optional geometry engine is needed.

Placement is a relation between axis-aligned bounding boxes. It does not detect collisions, find surface
contact or check whether the assembly could stand or be manufactured.

Usage::

    python compose_assembly.py -o out                   # the built-in example
    python compose_assembly.py "a 40 x 40 x 5 mm plate named base. a 10 mm cube named cap. center cap on base." -o out
    python compose_assembly.py --file assembly.txt -o out --format obj

Every part is verified and written as its own file. ``assembly.<format>`` holds all parts together for
viewing: they stay separate solids (this is not a Boolean union). Exit status: 0 on success, 1 when the
instructions are rejected or generation fails.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from shapein3d.contracts import ExportFormat
from shapein3d.exporters import export_mesh
from shapein3d.geometry import merge_meshes
from shapein3d.workflows import GeometryGenerationWorkflow, generate_from_instructions

EXAMPLE = (
    "Create a 120 x 60 x 4 mm plate named shelf. "
    "Create a cylinder with radius 4 mm and height 80 mm named leg. "
    "Place leg under shelf. Align leg with the left and back of shelf. "
    "Create a 30 x 20 x 15 mm box named drawer. Place drawer on top of shelf centered. "
    "Create a sphere with radius 6 mm named knob. Place knob 2 mm in front of drawer centered."
)
FORMATS = {"stl": ExportFormat.STL, "obj": ExportFormat.OBJ, "ply": ExportFormat.PLY, "glb": ExportFormat.GLB}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("instructions", nargs="?", help="The instructions; omit to use --file or the built-in example.")
    parser.add_argument("--output", "-o", type=Path, default=Path("assembly-output"), help="Output directory (default: assembly-output).")
    parser.add_argument("--file", type=Path, help="Read the instructions from a UTF-8 text file.")
    parser.add_argument("--format", choices=sorted(FORMATS), default="stl")
    args = parser.parse_args(argv)
    text = args.file.read_text(encoding="utf-8") if args.file else (args.instructions or EXAMPLE)
    fmt = FORMATS[args.format]

    result = generate_from_instructions(text, workflow=GeometryGenerationWorkflow(export_format=fmt))
    interpretation = result.interpretation
    if not interpretation.ok:
        for d in interpretation.diagnostics:
            where = f" at {d.found!r}" if d.found else ""
            print(f"rejected ({d.category.value}): {d.code.value}{where}: {d.detail or d.message}")
        return 1
    generation = result.generation
    assert generation is not None
    if not generation.ok or generation.execution is None or generation.execution.provenance is None:
        assert generation.failure is not None
        codes = ", ".join(d.code.value for d in (generation.execution.diagnostics if generation.execution else ()))
        print(f"generation failed at {generation.failure.stage.value}: {generation.failure.code.value} {codes}".rstrip())
        return 1

    unit = interpretation.unit.value if interpretation.unit else ""
    offsets = {step.node_id: step.offset for step in generation.execution.provenance.steps if step.offset is not None}
    for statement in interpretation.statements:
        if statement.action.value != "place":
            continue
        rules = ", ".join(f"{r.axis} {r.mode.value}" + (f" {r.distance:g} {unit}" if r.distance else "") for r in statement.placement)
        moved = offsets[statement.node_id or ""]
        print(f"[{statement.index}] {statement.object} relative to {statement.reference}: {rules}; moved by ({moved.x:g}, {moved.y:g}, {moved.z:g}) {unit}")

    args.output.mkdir(parents=True, exist_ok=True)
    meshes = {o.name: o.mesh for o in generation.execution.outputs}
    for output in generation.outputs:
        assert output.export is not None
        path = args.output / f"{output.name}.{args.format}"
        path.write_bytes(output.export.data)
        bounds = meshes[output.name].bounds
        assert bounds is not None
        low, high = bounds.min_corner, bounds.max_corner
        print(
            f"{output.name}: x {low.x:g}..{high.x:g}, y {low.y:g}..{high.y:g}, z {low.z:g}..{high.z:g} {unit}, "
            f"verified: {output.verification.verified}, wrote {path.name}"
        )
    combined = export_mesh(merge_meshes([meshes[o.name] for o in generation.outputs]), fmt)
    (args.output / f"assembly.{args.format}").write_bytes(combined.data)
    print(f"assembly: {len(generation.outputs)} parts, wrote assembly.{args.format}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
