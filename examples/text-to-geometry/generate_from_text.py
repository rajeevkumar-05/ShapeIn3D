"""Generate verified 3D geometry from plain-text instructions, entirely on this machine.

No AI service, API key, account or network connection is used: the instructions are read by the SDK's
rule-based parser (``shapein3d.instructions``), and the geometry is built, verified and exported by the
SDK's own pure-Python code. Booleans (subtract, combine, intersect) use the optional local engine of the
``geometry-mesh`` extra when it is installed; without it they are reported as ``kernel_unavailable``.

Usage::

    python generate_from_text.py "a 100 x 50 x 30 mm box named base. a cylinder of diameter 10 mm and height 40 mm called pin. subtract the pin from the base." -o out
    python generate_from_text.py --file instructions.txt -o out --format glb
    python generate_from_text.py -o out          # the built-in example

With no instructions the script uses a built-in example. Exit status: 0 on success, 1 when the
instructions are rejected or generation fails.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

from shapein3d.contracts import ExportFormat
from shapein3d.geometry import GeometryKernel, measure_mesh
from shapein3d.workflows import GeometryGenerationWorkflow, generate_from_instructions

EXAMPLE = (
    "Create a tube with outer diameter 40 mm, wall thickness 3 mm and height 60 mm named sleeve. "
    "Rotate it 90 degrees about the x axis. Move it up 20 mm. "
    "Add a cone with radius 10 mm and height 15 mm. Move the cone right 50 mm. "
    "A plate of 120 x 60 x 4 mm called base."
)
FORMATS = {"stl": ExportFormat.STL, "obj": ExportFormat.OBJ, "ply": ExportFormat.PLY, "glb": ExportFormat.GLB}


def kernels() -> list[GeometryKernel]:
    """The local Boolean engine when the geometry-mesh extra is installed, otherwise none."""
    if all(importlib.util.find_spec(name) is not None for name in ("numpy", "trimesh", "manifold3d")):
        from shapein3d.geometry.adapters import TrimeshManifoldKernel

        return [TrimeshManifoldKernel()]
    return []


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("instructions", nargs="?", help="The instructions; omit to use --file or the built-in example.")
    parser.add_argument("--output", "-o", type=Path, default=Path("text-geometry-output"), help="Output directory (default: text-geometry-output).")
    parser.add_argument("--file", type=Path, help="Read the instructions from a UTF-8 text file.")
    parser.add_argument("--format", choices=sorted(FORMATS), default="stl")
    parser.add_argument("--unit", help="Default unit for values written without one, for example mm.")
    args = parser.parse_args(argv)
    text = args.file.read_text(encoding="utf-8") if args.file else (args.instructions or EXAMPLE)

    workflow = GeometryGenerationWorkflow(kernels=kernels(), export_format=FORMATS[args.format])
    result = generate_from_instructions(text, workflow=workflow, default_unit=args.unit)

    interpretation = result.interpretation
    for statement in interpretation.statements:
        values = ", ".join(f"{v.name}={v.given}" for v in statement.values)
        subject = statement.shape or ", ".join(statement.operands) or ""
        print(f"[{statement.index}] {statement.action.value} {statement.object or ''} {subject} {values}".rstrip())
    if not interpretation.ok:
        for d in interpretation.diagnostics:
            where = f" at {d.found!r}" if d.found else ""
            print(f"rejected ({d.category.value}): {d.code.value}{where}: {d.detail or d.message}")
        return 1
    generation = result.generation
    assert generation is not None
    if not generation.ok:
        assert generation.failure is not None
        codes = ", ".join(d.code.value for d in (generation.execution.diagnostics if generation.execution else ()))
        print(f"generation failed at {generation.failure.stage.value}: {generation.failure.code.value} {codes}".rstrip())
        return 1

    args.output.mkdir(parents=True, exist_ok=True)
    meshes = {o.name: o.mesh for o in generation.execution.outputs} if generation.execution else {}
    for output in generation.outputs:
        assert output.export is not None
        path = args.output / f"{output.name}.{args.format}"
        path.write_bytes(output.export.data)
        measured = measure_mesh(meshes[output.name])
        print(
            f"{output.name}: {meshes[output.name].face_count} faces, volume {measured.signed_volume:.1f} "
            f"{interpretation.unit.value if interpretation.unit else ''}3, verified: {output.verification.verified}, wrote {path.name}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
