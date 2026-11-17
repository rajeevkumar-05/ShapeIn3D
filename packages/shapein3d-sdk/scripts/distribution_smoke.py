"""Smoke checks for an installed shapein3d-sdk. Run it with the interpreter of the environment under test.

Usage: python distribution_smoke.py none|mesh [--installed]

``none``: the geometry-mesh extra is NOT installed. Everything except Booleans must work, and a Boolean
must fail with the documented structured error (``kernel_unavailable``).
``mesh``: the geometry-mesh extra is installed. A Boolean must run and give the documented volume.

With --installed the script also requires shapein3d to be imported from site-packages (not from a source tree).
Run it from outside the source tree.
"""

from __future__ import annotations

import importlib
import pkgutil
import sys
from pathlib import Path


def fail(message: str) -> None:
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
    for name in ("numpy", "trimesh", "manifold3d", "PIL"):
        check(name not in sys.modules, f"importing the SDK imported the optional dependency {name}")
    return count


def pure_python_checks() -> None:
    from shapein3d.compiler import BoxNode, GeometryDocument, OutputSelection, TranslateNode, compile_geometry
    from shapein3d.contracts import ExportFormat, LengthUnit, Vector3D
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
        outputs=[OutputSelection(name="part", node="placed", representation="solid")],
    )
    plan = compile_geometry(document).plan_or_raise()
    result = execute_plan(plan).raise_for_errors()
    mesh = result.output("part").mesh
    check(abs(mesh_signed_volume(mesh) - 19200) < 1e-6, "volume of the executed box")

    spec = VerificationSpec(
        unit=LengthUnit.MM, volume=ScalarConstraint(expected=19200, tolerance=Tolerance(absolute=1e-6, relative=0))
    )
    check(verify_mesh(mesh, spec).verified, "verification of the executed box")

    exported = export_mesh(mesh, ExportFormat.STL)
    check(exported.result.verified and len(exported.data) > 84, "STL export")
    again = read_mesh(exported.data, format=MeshFileFormat.STL, unit=LengthUnit.MM)
    check(len(again.faces) == 12, "STL read-back")


def boolean_document():
    from shapein3d.compiler import BooleanNode, BoxNode, CylinderNode, GeometryDocument, OutputSelection

    return GeometryDocument.create(
        nodes=[
            BoxNode(id="block", size_x=20, size_y=20, size_z=10),
            CylinderNode(id="bore", radius=3, height=30),
            BooleanNode(id="part", operation="difference", inputs=("block", "bore")),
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


def boolean_with_extra() -> None:
    from shapein3d.compiler import compile_geometry
    from shapein3d.executor import execute_plan
    from shapein3d.geometry import mesh_signed_volume
    from shapein3d.geometry.adapters import TrimeshManifoldKernel

    plan = compile_geometry(boolean_document()).plan_or_raise()
    result = execute_plan(plan, kernels=[TrimeshManifoldKernel()]).raise_for_errors()
    volume = mesh_signed_volume(result.output("part").mesh)
    # The 20 x 20 x 10 block minus a polygonal bore of radius 3 through its full height.
    check(3600 < volume < 4000 - 1e-9, f"unexpected volume after the Boolean: {volume}")


def main(argv: list[str]) -> None:
    if not argv or argv[0] not in ("none", "mesh") or argv[1:] not in ([], ["--installed"]):
        raise SystemExit(__doc__)
    modules = import_every_module(require_installed=argv[1:] == ["--installed"])
    pure_python_checks()
    if argv[0] == "none":
        boolean_without_extra()
    else:
        boolean_with_extra()
    import shapein3d

    print(f"smoke ok ({argv[0]}): shapein3d {shapein3d.__version__}, {modules} modules imported")


if __name__ == "__main__":
    main(sys.argv[1:])
