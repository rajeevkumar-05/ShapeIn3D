"""Fingerprints of deterministic SDK results, grouped by how far their determinism is guaranteed.

Usage:
    python scripts/determinism_report.py [--output FILE]          # write a JSON report (default: stdout)
    python scripts/determinism_report.py --compare A.json B.json  # compare reports from two platforms

Each entry is the SHA-256 of bytes the SDK produces, or the ``repr`` of measured numbers. Three groups:

``exact``
    Results that use only IEEE 754 basic operations (+, -, *, /, sqrt), exact rational arithmetic,
    ``math.fsum``, ``repr`` of floats and ``struct``: box tessellation, translation and scaling, unit
    conversion, the canonical mesh encoding and digest, plan compilation and its digest, every exporter,
    the readers, the measurements, parsing and placing an assembly of boxes (spatial composition), and the
    exact interference and clearance reports of such an assembly, and, since M015 (ADR-007), sphere and
    cylinder tessellation and rotations, whose sines and cosines are correctly rounded by the SDK itself
    (``shapein3d.contracts._trig``) instead of the platform's C library. They must be bit-identical on every
    platform. The tests pin them (``tests/test_cross_platform_determinism.py``), and ``--compare`` fails if two
    platforms disagree.
``libm``
    Results that call the C library's ``math.sin`` or ``math.cos``. Empty since M015: no SDK result in this
    report depends on the platform's maths library any more. The group is kept so reports stay comparable
    with older ones. ``--compare`` reports differences but does not fail on them.
``engine``
    Results computed by the optional geometry-mesh engines (Manifold3D Booleans). Present only when the
    engines are installed. The tests check their measurements within a tolerance; ``--compare`` reports
    differences but does not fail on them.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import platform
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from shapein3d.compiler import ExecutionPlan, GeometryDocument
    from shapein3d.geometry import Mesh3D

Report = dict[str, dict[str, str]]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _numbers(*values: float | None) -> str:
    return " ".join(repr(v) for v in values)


def exact_document() -> GeometryDocument:
    """A box moved and mirrored with values that are exact in binary: no rounding anywhere."""
    from shapein3d.compiler import BoxNode, GeometryDocument, OutputSelection, ScaleNode, TranslateNode
    from shapein3d.contracts import GeometryRepresentation, Vector3D

    return GeometryDocument.create(
        nodes=[
            BoxNode(id="plate", size_x=60, size_y=40, size_z=8),
            TranslateNode(id="moved", input="plate", offset=Vector3D(x=1.5, y=-2.25, z=4)),
            ScaleNode(id="mirrored", input="moved", factor_x=2, factor_y=0.5, factor_z=-1),
        ],
        outputs=[OutputSelection(name="part", node="mirrored", representation=GeometryRepresentation.SOLID)],
    )


def curved_document() -> GeometryDocument:
    """Spheres, cylinders and a rotation: compiling is exact, executing calls math.sin and math.cos."""
    from shapein3d.compiler import CylinderNode, GeometryDocument, OutputSelection, RotateNode, SphereNode
    from shapein3d.contracts import Vector3D

    return GeometryDocument.create(
        nodes=[
            SphereNode(id="ball", radius=12.5),
            CylinderNode(id="rod", radius=3, height=40),
            RotateNode(id="tilted", input="rod", axis=Vector3D(x=1, y=2, z=3), angle=0.7),
        ],
        outputs=[OutputSelection(name="ball", node="ball"), OutputSelection(name="rod", node="tilted")],
    )


ASSEMBLY_TEXT = (
    "a 100 x 60 x 10 mm plate named base. a 12.5 x 7.25 x 3 mm box named part. a 1 in cube named block_1. "
    "move part by (3.3, -1.1, 0.7) mm. place part on top of base centered. place block_1 2.5 mm to the right of part. "
    "align block_1 with the top and back of part."
)
"""Spatial composition from text: boxes, an inch conversion and placements, all exact arithmetic."""


def assembly_document() -> GeometryDocument:
    from shapein3d.instructions import parse_instructions

    return parse_instructions(ASSEMBLY_TEXT).document_or_raise()


def _plan(document: GeometryDocument) -> ExecutionPlan:
    from shapein3d.compiler import compile_geometry

    return compile_geometry(document).plan_or_raise()


def _output(plan: ExecutionPlan, name: str) -> Mesh3D:
    from shapein3d.executor import execute_plan

    output = execute_plan(plan).raise_for_errors().output(name)
    if output is None:
        raise RuntimeError(f"the plan has no output {name!r}")
    return output.mesh


def _exports(prefix: str, mesh: Mesh3D, entries: dict[str, Callable[[], str]]) -> None:
    from shapein3d.contracts import ExportFormat
    from shapein3d.exporters import ExportOptions, export_mesh

    def exported(fmt: ExportFormat, ascii: bool) -> Callable[[], str]:
        return lambda: _sha(export_mesh(mesh, fmt, options=ExportOptions(ascii=ascii)).data)

    for fmt in (ExportFormat.STL, ExportFormat.OBJ, ExportFormat.PLY, ExportFormat.GLB):
        entries[f"{prefix}.{fmt.value.lower()}"] = exported(fmt, ascii=False)
    for fmt in (ExportFormat.STL, ExportFormat.PLY):
        entries[f"{prefix}.{fmt.value.lower()}_ascii"] = exported(fmt, ascii=True)


def exact_entries() -> dict[str, Callable[[], str]]:
    from shapein3d.contracts import ExportFormat, LengthUnit
    from shapein3d.exporters import export_mesh
    from shapein3d.geometry import MeshFileFormat, convert_mesh_unit, measure_mesh, mesh_digest, read_mesh, tessellate_box

    box = tessellate_box(20, 30, 50)
    plan = _plan(exact_document())
    part = _output(plan, "part")

    def measurements() -> str:
        found = measure_mesh(part)
        centroid = found.centroid
        assert centroid is not None
        return _numbers(found.surface_area, found.signed_volume, centroid.x, centroid.y, centroid.z)

    entries: dict[str, Callable[[], str]] = {
        "box.mesh_digest": lambda: mesh_digest(box).value,
        "box.in_inches.mesh_digest": lambda: mesh_digest(convert_mesh_unit(box, LengthUnit.IN)).value,
        "exact_plan.digest": lambda: plan.digest.value,
        "curved_plan.digest": lambda: _plan(curved_document()).digest.value,
        "exact_plan.part.mesh_digest": lambda: mesh_digest(part).value,
        "exact_plan.part.measurements": measurements,
        "exact_plan.part.stl_read_back": lambda: mesh_digest(
            read_mesh(export_mesh(part, ExportFormat.STL).data, format=MeshFileFormat.STL, unit=LengthUnit.MM)
        ).value,
        "exact_plan.part.ply_read_back": lambda: mesh_digest(
            read_mesh(export_mesh(part, ExportFormat.PLY).data, format=MeshFileFormat.PLY, unit=LengthUnit.MM)
        ).value,
    }
    _exports("exact_plan.part", part, entries)
    entries.update(assembly_entries())
    entries.update(interference_entries())
    entries.update(clearance_entries())
    entries.update(curved_entries())
    return entries


INTERFERENCE_TEXT = (
    "a 100 x 60 x 10 mm plate named base. a 12.5 x 7.25 x 3 mm box named part. place part on top of base centered. "
    "a 1 in cube named block_1. place block_1 on top of base. move block_1 down 0.5 mm. "
    "a 20 x 20 x 5 mm box named shelf. place shelf 2.5 mm to the right of base."
)
"""Assembly interference of boxes placed from text: touching, intersecting and separate pairs, exact arithmetic."""


def interference_entries() -> dict[str, Callable[[], str]]:
    from shapein3d.executor import execute_plan
    from shapein3d.instructions import parse_instructions
    from shapein3d.verification import verify_assembly

    plan = _plan(parse_instructions(INTERFERENCE_TEXT).document_or_raise())
    executed = execute_plan(plan).raise_for_errors()
    report = verify_assembly({o.name: o.mesh for o in executed.outputs})
    return {
        "interference.report": lambda: _sha(report.model_dump_json().encode("utf-8")),
        "interference.kinds": lambda: " ".join(f"{p.first}/{p.second}={p.kind.value}" for p in report.pairs),
    }


CLEARANCE_MINIMUM = "2.5"
"""Default required clearance (mm) of the clearance entries. base/shelf are exactly 2.5 mm apart, which satisfies it;
their override of 2.6 mm is violated. The pairs cover intersecting, touching, contains and separate."""


def clearance_report(reverse: bool = False):  # type: ignore[no-untyped-def]
    """The INTERFERENCE_TEXT assembly verified with a clearance requirement and one override. Exact (M014-T02)."""
    from decimal import Decimal

    from shapein3d.contracts import LengthUnit
    from shapein3d.executor import execute_plan
    from shapein3d.instructions import parse_instructions
    from shapein3d.verification import AssemblySpec, ClearanceOverride, ClearanceRequirement, verify_assembly

    plan = _plan(parse_instructions(INTERFERENCE_TEXT).document_or_raise())
    executed = execute_plan(plan).raise_for_errors()
    components = [(o.name, o.mesh) for o in executed.outputs]
    requirement = ClearanceRequirement(
        minimum=Decimal(CLEARANCE_MINIMUM), unit=LengthUnit.MM, overrides=(ClearanceOverride(pair=("shelf", "base"), minimum=Decimal("2.6")),)
    )
    return verify_assembly(components[::-1] if reverse else components, AssemblySpec(clearance=requirement))


def clearance_entries() -> dict[str, Callable[[], str]]:
    report = clearance_report()

    def summary() -> str:
        parts = []
        for p in report.pairs:
            m = p.clearance
            d = m.distance
            bounds = "-" if d is None else f"{d.lower_squared_distance}..{d.upper_squared_distance}:{d.node_pairs}/{d.exact_tests}/{d.queue_peak}"
            parts.append(f"{p.first}/{p.second}={p.kind.value}:{m.required}:{m.outcome.value}:{bounds}")
        return " ".join(parts) + f" outcome={report.outcome.value}"

    return {
        "clearance.report": lambda: _sha(report.model_dump_json().encode("utf-8")),
        "clearance.summary": summary,
    }


def assembly_entries() -> dict[str, Callable[[], str]]:
    from shapein3d.executor import execute_plan
    from shapein3d.geometry import mesh_digest

    document = assembly_document()
    plan = _plan(document)
    executed = execute_plan(plan).raise_for_errors()
    provenance = executed.provenance
    if provenance is None:
        raise RuntimeError("a successful execution has provenance")
    entries: dict[str, Callable[[], str]] = {
        "assembly.document": lambda: _sha(document.model_dump_json().encode("utf-8")),
        "assembly.plan.digest": lambda: plan.digest.value,
        "assembly.offsets": lambda: " ".join(
            _numbers(s.offset.x, s.offset.y, s.offset.z) for s in provenance.steps if s.offset is not None
        ),
    }
    for output in executed.outputs:
        entries[f"assembly.{output.name}.mesh_digest"] = lambda output=output: mesh_digest(output.mesh).value  # type: ignore[misc]
    return entries


def libm_entries() -> dict[str, Callable[[], str]]:
    """Results that depend on the platform's C library. None since M015 (ADR-007)."""
    return {}


def curved_entries() -> dict[str, Callable[[], str]]:
    """Sphere and cylinder tessellation and a rotation: exact since M015 (correctly rounded sin and cos, ADR-007)."""
    from shapein3d.geometry import measure_mesh, mesh_digest, tessellate_cylinder, tessellate_sphere

    plan = _plan(curved_document())
    ball, rod = _output(plan, "ball"), _output(plan, "rod")
    entries: dict[str, Callable[[], str]] = {
        "sphere.mesh_digest": lambda: mesh_digest(tessellate_sphere(12.5)).value,
        "cylinder.mesh_digest": lambda: mesh_digest(tessellate_cylinder(3, 40)).value,
        "curved_plan.ball.mesh_digest": lambda: mesh_digest(ball).value,
        "curved_plan.rod.mesh_digest": lambda: mesh_digest(rod).value,
        "curved_plan.rod.measurements": lambda: _numbers(measure_mesh(rod).surface_area, measure_mesh(rod).signed_volume),
    }
    _exports("curved_plan.ball", ball, entries)
    return entries


def engines_installed() -> bool:
    return all(importlib.util.find_spec(name) is not None for name in ("numpy", "trimesh", "manifold3d"))


def boolean_document() -> GeometryDocument:
    """The documented check: a 20 x 20 x 10 block minus a cylinder of radius 3 through its full height."""
    from shapein3d.compiler import BooleanNode, BooleanOperation, BoxNode, CylinderNode, GeometryDocument, OutputSelection

    return GeometryDocument.create(
        nodes=[
            BoxNode(id="block", size_x=20, size_y=20, size_z=10),
            CylinderNode(id="bore", radius=3, height=30),
            BooleanNode(id="part", operation=BooleanOperation.DIFFERENCE, inputs=("block", "bore")),
        ],
        outputs=[OutputSelection(name="part", node="part")],
    )


def boolean_mesh() -> Mesh3D:
    from shapein3d.executor import execute_plan
    from shapein3d.geometry.adapters import TrimeshManifoldKernel

    output = execute_plan(_plan(boolean_document()), kernels=[TrimeshManifoldKernel()]).raise_for_errors().output("part")
    if output is None:
        raise RuntimeError("the Boolean plan has no output 'part'")
    return output.mesh


def engine_entries() -> dict[str, Callable[[], str]]:
    if not engines_installed():
        return {}
    from shapein3d.geometry import mesh_digest, mesh_signed_volume

    part = boolean_mesh()
    return {
        "boolean.mesh_digest": lambda: mesh_digest(part).value,
        "boolean.volume": lambda: _numbers(mesh_signed_volume(part)),
        "boolean.counts": lambda: f"{len(part.vertices)} {len(part.faces)}",
    }


def build_report() -> Report:
    import shapein3d

    groups = {"exact": exact_entries(), "libm": libm_entries(), "engine": engine_entries()}
    report: Report = {
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": sys.version.split()[0],
            "implementation": platform.python_implementation(),
            "shapein3d": shapein3d.__version__,
            "engines": str(engines_installed()).lower(),
        }
    }
    for group, entries in groups.items():
        report[group] = {name: compute() for name, compute in sorted(entries.items())}
    return report


def compare(first: Report, second: Report) -> tuple[list[str], list[str]]:
    """Return (lines of a Markdown report, names of differing exact entries)."""
    lines = [
        "| Group | Entry | Result |",
        "|---|---|---|",
    ]
    exact_differences: list[str] = []
    for group in ("exact", "libm", "engine"):
        a, b = first.get(group, {}), second.get(group, {})
        for name in sorted(set(a) | set(b)):
            if name not in a or name not in b:
                result = "missing on one platform"
            elif a[name] == b[name]:
                result = "identical"
            else:
                result = "DIFFERENT"
            if group == "exact" and result != "identical":
                exact_differences.append(name)
            lines.append(f"| {group} | `{name}` | {result} |")
    return lines, exact_differences


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, help="Write the JSON report here instead of standard output.")
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("A", "B"), help="Compare two reports.")
    args = parser.parse_args()
    if args.compare:
        first, second = (json.loads(path.read_text(encoding="utf-8")) for path in args.compare)
        lines, differences = compare(first, second)
        print(f"A: {first['environment']['platform']} (Python {first['environment']['python']})")
        print(f"B: {second['environment']['platform']} (Python {second['environment']['python']})\n")
        print("\n".join(lines))
        if differences:
            print(f"\n{len(differences)} exact result(s) differ between the platforms: {', '.join(differences)}")
            return 1
        print("\nEvery exact result is identical on both platforms.")
        return 0
    text = json.dumps(build_report(), indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
