"""Smoke checks for an installed shapein3d-sdk. Run it with the interpreter of the environment under test.

Usage: python distribution_smoke.py none|mesh [--installed]

``none``: the geometry-mesh extra is NOT installed. Everything except Booleans must work, and a Boolean
must fail with the documented structured error (``kernel_unavailable``).
``mesh``: the geometry-mesh extra is installed. A Boolean must run and give the documented volume, and its
result must export to STL, OBJ, PLY and GLB and read back.

In both modes, importing every SDK module must not import numpy, trimesh, manifold3d or Pillow, and a box
must compile, execute, verify, export to every mesh format and read back.

With --installed the script also requires shapein3d to be imported from site-packages (not from a source tree).
Run it from outside the source tree.
"""

from __future__ import annotations

import importlib
import math
import pkgutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

if TYPE_CHECKING:
    from shapein3d.compiler import GeometryDocument
    from shapein3d.geometry import Mesh3D

OPTIONAL_MODULES = ("numpy", "trimesh", "manifold3d", "PIL")

# 20 x 20 x 10 block minus a cylinder of radius 3 through its full height. The default tessellation
# inscribes a 32-sided polygon in the circle, whose area is (32 / 2) * 3**2 * sin(2 * pi / 32).
BOOLEAN_VOLUME = 20 * 20 * 10 - 10 * 16 * 9 * math.sin(math.pi / 16)
BOOLEAN_TOLERANCE = 1e-6


def fail(message: str) -> NoReturn:
    raise SystemExit(f"SMOKE FAILED: {message}")


def check(condition: bool, message: str) -> None:
    if not condition:
        fail(message)


def import_every_module(require_installed: bool) -> int:
    import shapein3d

    root = Path(shapein3d.__file__).resolve()
    if require_installed:
        check("site-packages" in root.parts, f"shapein3d is not imported from an installed location: {root}")
    count = 0
    for info in pkgutil.walk_packages(shapein3d.__path__, "shapein3d."):
        importlib.import_module(info.name)
        count += 1
    # Importing must not load the optional engines or Pillow.
    for name in OPTIONAL_MODULES:
        check(name not in sys.modules, f"importing the SDK imported the optional dependency {name}")
    return count


def export_and_read_back(mesh: Mesh3D, label: str) -> None:
    """Export ``mesh`` in every mesh format with read-back verification, and re-read the formats the SDK reads."""
    from shapein3d.contracts import ExportFormat, LengthUnit
    from shapein3d.exporters import ExportOptions, MeshExportError, export_mesh
    from shapein3d.geometry import MeshFileFormat, read_mesh

    readable = {ExportFormat.STL: MeshFileFormat.STL, ExportFormat.OBJ: MeshFileFormat.OBJ, ExportFormat.PLY: MeshFileFormat.PLY}
    for fmt in (ExportFormat.STL, ExportFormat.OBJ, ExportFormat.PLY, ExportFormat.GLB):
        exported = export_mesh(mesh, fmt)
        check(exported.result.verified, f"{label}: {fmt.value} export was not verified")
        check(len(exported.data) > 0, f"{label}: {fmt.value} export is empty")
        if fmt in readable:
            again = read_mesh(exported.data, format=readable[fmt], unit=LengthUnit.MM)
            check(len(again.faces) == len(mesh.faces), f"{label}: {fmt.value} read-back face count")
    for fmt in (ExportFormat.STL, ExportFormat.PLY):
        text = export_mesh(mesh, fmt, options=ExportOptions(ascii=True))
        check(text.result.verified, f"{label}: ASCII {fmt.value} export was not verified")
    try:
        export_mesh(mesh, ExportFormat.STEP)
    except MeshExportError as error:
        check(error.code.value == "unsupported_format", f"{label}: STEP must be reported as unsupported")
    else:
        fail(f"{label}: STEP export must be refused for meshes")


def pure_python_checks() -> None:
    from shapein3d.compiler import (
        BoxNode,
        GeometryDocument,
        OutputSelection,
        TranslateNode,
        compile_geometry,
    )
    from shapein3d.contracts import ExportFormat, GeometryRepresentation, LengthUnit, Vector3D
    from shapein3d.executor import execute_plan
    from shapein3d.exporters import export_mesh
    from shapein3d.geometry import (
        DeterministicTransformKernel,
        MeshFileFormat,
        mesh_signed_volume,
        read_mesh,
        tessellate_box,
        tessellate_cylinder,
        tessellate_sphere,
    )
    from shapein3d.verification import ScalarConstraint, Tolerance, VerificationSpec, verify_mesh

    check(len(tessellate_box(1, 2, 3).faces) == 12, "box tessellation")
    check(len(tessellate_sphere(5).faces) > 0 and len(tessellate_cylinder(2, 4).faces) > 0, "sphere or cylinder")
    check(DeterministicTransformKernel is not None, "transform kernel")
    document = GeometryDocument.create(
        nodes=[
            BoxNode(id="plate", size_x=60, size_y=40, size_z=8),
            TranslateNode(id="placed", input="plate", offset=Vector3D(x=0, y=0, z=4)),
        ],
        outputs=[OutputSelection(name="part", node="placed", representation=GeometryRepresentation.SOLID)],
    )
    plan = compile_geometry(document).plan_or_raise()
    result = execute_plan(plan).raise_for_errors()
    output = result.output("part")
    check(output is not None, "the executed plan has the output 'part'")
    assert output is not None
    mesh = output.mesh
    volume = mesh_signed_volume(mesh)
    check(volume is not None and abs(volume - 19200) < 1e-6, "volume of the executed box")
    spec = VerificationSpec(
        unit=LengthUnit.MM, volume=ScalarConstraint(expected=19200, tolerance=Tolerance(absolute=1e-6, relative=0))
    )
    check(verify_mesh(mesh, spec).verified, "verification of the executed box")
    exported = export_mesh(mesh, ExportFormat.STL)
    check(exported.result.verified and len(exported.data) > 84, "STL export")
    again = read_mesh(exported.data, format=MeshFileFormat.STL, unit=LengthUnit.MM)
    check(len(again.faces) == 12, "STL read-back")
    export_and_read_back(mesh, "box")
    instruction_checks()


def instruction_checks() -> None:
    """Local text-to-geometry from the installed wheel: no network, no credentials, no AI service."""
    from shapein3d.instructions import InstructionErrorCode, parse_instructions
    from shapein3d.workflows import generate_from_instructions

    text = "a tube with outer diameter 40 mm, wall thickness 3 mm and height 20 mm. move it up 10 mm. a 20 mm cube"
    generated = generate_from_instructions(text)
    check(generated.ok, "generation from text instructions")
    assert generated.generation is not None
    check(all(o.verification.verified for o in generated.generation.outputs), "text-generated geometry is verified")
    rejected = parse_instructions("a box with length 10 mm")
    check(rejected.document is None and rejected.diagnostics[0].code is InstructionErrorCode.MISSING_PARAMETER, "a missing dimension is reported")


def assembly_clearance_checks() -> None:
    """Exact assembly interference and clearance from the installed wheel (M014-T02): pure Python, no extra."""
    from decimal import Decimal

    from shapein3d.contracts import LengthUnit
    from shapein3d.geometry import minimum_distance
    from shapein3d.verification import AssemblySpec, ClearanceOutcome, ClearanceRequirement, VerificationOutcome, verify_assembly
    from shapein3d.workflows import generate_from_instructions

    text = "a 20 mm cube named c1. a 20 mm cube named c2. place c2 5 mm to the right of c1. a 10 mm cube named c3. place c3 3 mm to the right of c2."
    generated = generate_from_instructions(text)
    check(generated.ok and generated.generation is not None and generated.generation.execution is not None, "assembly generation")
    assert generated.generation is not None and generated.generation.execution is not None
    meshes = {o.name: o.mesh for o in generated.generation.execution.outputs}
    check(minimum_distance(meshes["c2"], meshes["c3"]).exact_squared_distance == (9, 1), "exact minimum distance")
    report = verify_assembly(meshes, AssemblySpec(clearance=ClearanceRequirement(minimum=Decimal(4), unit=LengthUnit.MM)))
    outcomes = [p.clearance.outcome if p.clearance else None for p in report.pairs]
    check(outcomes == [ClearanceOutcome.SATISFIED, ClearanceOutcome.SATISFIED, ClearanceOutcome.VIOLATED], "clearance outcomes")
    check(report.outcome is VerificationOutcome.FAILED, "a clearance violation fails the assembly")


def boolean_document() -> GeometryDocument:
    from shapein3d.compiler import BooleanNode, BooleanOperation, BoxNode, CylinderNode, GeometryDocument, OutputSelection

    return GeometryDocument.create(
        nodes=[
            BoxNode(id="block", size_x=20, size_y=20, size_z=10),
            CylinderNode(id="bore", radius=3, height=30),
            BooleanNode(id="part", operation=BooleanOperation.DIFFERENCE, inputs=("block", "bore")),
        ],
        outputs=[OutputSelection(name="part", node="part")],
    )


def boolean_without_extra() -> None:
    from shapein3d.compiler import compile_geometry
    from shapein3d.executor import ExecutionCode, execute_plan
    from shapein3d.geometry import GeometryKernelError
    from shapein3d.geometry.adapters import TrimeshManifoldKernel

    result = execute_plan(compile_geometry(boolean_document()).plan_or_raise())
    check(not result.ok and result.outputs == (), "a Boolean without a kernel must fail without outputs")
    check(result.diagnostics[0].code is ExecutionCode.KERNEL_UNAVAILABLE, "documented executor error code")
    try:
        TrimeshManifoldKernel()
    except GeometryKernelError as error:
        check(error.code.value == "kernel_unavailable", "documented kernel error code")
    else:
        fail("TrimeshManifoldKernel() must raise without the geometry-mesh extra")
    for name in OPTIONAL_MODULES:
        check(name not in sys.modules, f"the failed Boolean imported the optional dependency {name}")


def boolean_with_extra() -> None:
    from shapein3d.compiler import compile_geometry
    from shapein3d.executor import execute_plan
    from shapein3d.geometry import mesh_signed_volume
    from shapein3d.geometry.adapters import TrimeshManifoldKernel

    plan = compile_geometry(boolean_document()).plan_or_raise()
    result = execute_plan(plan, kernels=[TrimeshManifoldKernel()]).raise_for_errors()
    output = result.output("part")
    check(output is not None, "the Boolean plan has the output 'part'")
    assert output is not None
    volume = mesh_signed_volume(output.mesh)
    check(volume is not None, "the Boolean result has a volume")
    assert volume is not None
    check(
        abs(volume - BOOLEAN_VOLUME) <= BOOLEAN_TOLERANCE,
        f"unexpected volume after the Boolean: {volume!r}, expected {BOOLEAN_VOLUME!r}",
    )
    export_and_read_back(output.mesh, "Boolean result")


def main(argv: list[str]) -> None:
    if not argv or argv[0] not in ("none", "mesh") or argv[1:] not in ([], ["--installed"]):
        raise SystemExit(__doc__)
    modules = import_every_module(require_installed=argv[1:] == ["--installed"])
    pure_python_checks()
    assembly_clearance_checks()
    if argv[0] == "none":
        boolean_without_extra()
    else:
        boolean_with_extra()
    import shapein3d

    print(f"smoke ok ({argv[0]}): shapein3d {shapein3d.__version__}, {modules} modules imported")


if __name__ == "__main__":
    main(sys.argv[1:])
