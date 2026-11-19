"""Workflow B: a panel-built enclosure for a battery pack, checked against its cut list and fit rules (M019).

The engineering problem
    A 160 x 110 x 70 mm enclosure is assembled from six flat 3 mm panels (floor, lid, front, back, left and right
    walls), the way a laser-cut acrylic or sheet-metal box is. Inside, a 110 x 70 x 40 mm battery pack rests on the
    floor and a terminal block is mounted on the left wall. The checks a designer needs before ordering panels:
    every panel matches its cut-list dimensions and volume; the outer envelope is 160 x 110 x 70 mm; the panels
    meet at their seams and nowhere else; the pack and the terminal block keep 5 mm from each other and from every
    panel they do not rest on (cable and air space).

What the script does
    1. builds the panels and contents from the parameters below (boxes positioned by their faces);
    2. verifies each panel's integrity, extents and volume against the cut list, and the envelope of the whole
       enclosure (``verify_mesh``, ``dimension_checks`` on the merged panels);
    3. checks interference between all parts and compares the touching pairs with the designed seams and seats;
    4. checks the 5 mm clearances (``ClearanceRequirement`` on the listed pairs);
    5. exports the six panels as STL (the cut list for a CAM tool) and the whole enclosure, merged into one mesh of
       separate parts, as GLB and PLY for preview; validates every file; shows that a STEP request is refused;
    6. swaps in a 130 mm battery pack (a deliberate error) and shows that the collision with the terminal block is
       detected and nothing is exported.

Modelling assumptions: panels are butt-jointed (walls stand on the floor, the lid rests on the walls, the left and
right walls fit between the front and back walls); there are no fasteners, tabs, cut-outs, cable glands or
ventilation holes (cut-outs need a mesh Boolean, the optional ``geometry-mesh`` extra); the pack and the block are
modelled as their bounding boxes.

This checks the stored geometry of the panels against the stated rules. It is not a structural, thermal, sealing or
tolerance analysis, and it does not check that a box can be assembled in a particular order.

Usage::

    python panel_enclosure.py                 # writes panel-enclosure-out/
    python panel_enclosure.py OUTPUT_DIR

Exit status 0 when the nominal enclosure verifies, its exports validate and the wrong pack is detected.
Needs only ``pip install shapein3d-sdk``: no extra, no network. See docs/sdk/REAL_WORLD_WORKFLOWS.md.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path

from _workflow_tools import (
    Artifact,
    ArtifactError,
    MeshExportError,
    WorkflowInputError,
    box_between,
    export_and_validate,
    require_positive,
    write_svg,
)

from shapein3d.contracts import ExportFormat, LengthUnit
from shapein3d.exporters import export_mesh
from shapein3d.geometry import InterferenceKind, Mesh3D, merge_meshes
from shapein3d.verification import (
    AssemblySpec,
    AssemblyVerificationReport,
    CheckCode,
    CheckResult,
    ClearanceRequirement,
    ScalarConstraint,
    Tolerance,
    VerificationReport,
    VerificationSpec,
    dimension_checks,
    verify_assembly,
    verify_mesh,
)

PANELS = ("floor", "lid", "wall_front", "wall_back", "wall_left", "wall_right")
CONTENTS = ("battery_pack", "terminal_block")


@dataclass(frozen=True)
class EnclosureDesign:
    """Dimensions in millimetres. The origin is the outer front-left-bottom corner."""

    outer_length: float = 160.0  # X
    outer_width: float = 110.0  # Y
    outer_height: float = 70.0  # Z, floor and lid included
    panel_thickness: float = 3.0
    pack_length: float = 110.0
    pack_width: float = 70.0
    pack_height: float = 40.0
    block_depth: float = 15.0  # from the left wall into the box
    block_width: float = 40.0
    block_height: float = 20.0
    block_mount_height: float = 17.0  # block bottom above the floor's top face
    internal_clearance: Decimal = Decimal("5")  # mm, between contents and from contents to panels they do not rest on
    cut_tolerance: float = 0.1  # mm, laser-cut panel tolerance

    def validate(self) -> None:
        require_positive(**{k: v for k, v in vars(self).items() if isinstance(v, float)})
        inner = (self.outer_length - 2 * self.panel_thickness, self.outer_width - 2 * self.panel_thickness, self.outer_height - 2 * self.panel_thickness)
        if min(inner) <= 0:
            raise WorkflowInputError("the panels are thicker than the box")
        if self.pack_length >= inner[0] or self.pack_width >= inner[1] or self.pack_height >= inner[2]:
            raise WorkflowInputError("the battery pack is larger than the inside of the box")


def panel_sizes(design: EnclosureDesign) -> dict[str, tuple[float, float, float]]:
    """The cut list: each panel's size along X, Y and Z as it sits in the box."""
    t, length, width, height = design.panel_thickness, design.outer_length, design.outer_width, design.outer_height
    wall_height = height - 2 * t
    return {
        "floor": (length, width, t),
        "lid": (length, width, t),
        "wall_front": (length, t, wall_height),
        "wall_back": (length, t, wall_height),
        "wall_left": (t, width - 2 * t, wall_height),
        "wall_right": (t, width - 2 * t, wall_height),
    }


def build(design: EnclosureDesign) -> dict[str, Mesh3D]:
    design.validate()
    t, length, width, height = design.panel_thickness, design.outer_length, design.outer_width, design.outer_height
    z_floor_top, z_lid_bottom = t, height - t
    parts = {
        "floor": box_between((0, 0, 0), (length, width, z_floor_top)),
        "lid": box_between((0, 0, z_lid_bottom), (length, width, height)),
        "wall_front": box_between((0, 0, z_floor_top), (length, t, z_lid_bottom)),
        "wall_back": box_between((0, width - t, z_floor_top), (length, width, z_lid_bottom)),
        "wall_left": box_between((0, t, z_floor_top), (t, width - t, z_lid_bottom)),
        "wall_right": box_between((length - t, t, z_floor_top), (length, width - t, z_lid_bottom)),
    }
    # The pack is centred on the floor; the block is screwed to the inside of the left wall, centred along Y.
    px, py = (length - design.pack_length) / 2, (width - design.pack_width) / 2
    parts["battery_pack"] = box_between((px, py, z_floor_top), (px + design.pack_length, py + design.pack_width, z_floor_top + design.pack_height))
    by = (width - design.block_width) / 2
    bz = z_floor_top + design.block_mount_height
    parts["terminal_block"] = box_between((t, by, bz), (t + design.block_depth, by + design.block_width, bz + design.block_height))
    return parts


SEAMS = (
    ("floor", "wall_front"), ("floor", "wall_back"), ("floor", "wall_left"), ("floor", "wall_right"),
    ("lid", "wall_front"), ("lid", "wall_back"), ("lid", "wall_left"), ("lid", "wall_right"),
    ("wall_front", "wall_left"), ("wall_front", "wall_right"), ("wall_back", "wall_left"), ("wall_back", "wall_right"),
)  # fmt: skip
SEATS = (("battery_pack", "floor"), ("terminal_block", "wall_left"))


@dataclass(frozen=True)
class EnclosureCheck:
    parts: dict[str, Mesh3D]
    panel_reports: dict[str, VerificationReport]
    envelope_checks: tuple[CheckResult, ...]
    interference: AssemblyVerificationReport
    clearance: AssemblyVerificationReport
    unexpected_contacts: tuple[tuple[str, str], ...]
    missing_contacts: tuple[tuple[str, str], ...]

    @property
    def verified(self) -> bool:
        return (
            all(r.verified for r in self.panel_reports.values())
            and all(c.status.value == "passed" for c in self.envelope_checks)
            and self.interference.verified
            and self.clearance.verified
            and not self.unexpected_contacts
            and not self.missing_contacts
        )


def check(design: EnclosureDesign, parts: dict[str, Mesh3D]) -> EnclosureCheck:
    cut = Tolerance(absolute=design.cut_tolerance, relative=0.0)
    panel_reports = {}
    for name, (sx, sy, sz) in panel_sizes(design).items():
        spec = VerificationSpec(
            unit=LengthUnit.MM,
            extent_x=ScalarConstraint(expected=sx, tolerance=cut),
            extent_y=ScalarConstraint(expected=sy, tolerance=cut),
            extent_z=ScalarConstraint(expected=sz, tolerance=cut),
            volume=ScalarConstraint(expected=sx * sy * sz, tolerance=Tolerance(absolute=0.0, relative=1e-9)),
        )
        panel_reports[name] = verify_mesh(parts[name], spec)
    envelope = VerificationSpec(
        unit=LengthUnit.MM,
        extent_x=ScalarConstraint(expected=design.outer_length, tolerance=cut),
        extent_y=ScalarConstraint(expected=design.outer_width, tolerance=cut),
        extent_z=ScalarConstraint(expected=design.outer_height, tolerance=cut),
    )
    envelope_checks = dimension_checks(merge_meshes([parts[p] for p in PANELS]), envelope)

    interference = verify_assembly(parts)
    touching = {(p.first, p.second) for p in interference.pairs if p.kind is InterferenceKind.TOUCHING}
    designed = {(min(a, b), max(a, b)) for a, b in SEAMS + SEATS}  # pairs are reported smaller name first
    # Clearance applies between the contents, and from each content to every panel it is not mounted on.
    rest_on = {name: {b for a, b in SEATS if a == name} for name in CONTENTS}
    pairs = [tuple(sorted(CONTENTS))] + [tuple(sorted((c, p))) for c in CONTENTS for p in PANELS if p not in rest_on[c]]
    clearance = verify_assembly(parts, AssemblySpec(pairs=tuple(pairs), clearance=ClearanceRequirement(minimum=design.internal_clearance, unit=LengthUnit.MM)))  # type: ignore[arg-type]
    return EnclosureCheck(
        parts=parts,
        panel_reports=panel_reports,
        envelope_checks=envelope_checks,
        interference=interference,
        clearance=clearance,
        unexpected_contacts=tuple(sorted(touching - designed)),
        missing_contacts=tuple(sorted(designed - touching)),
    )


def describe(result: EnclosureCheck) -> list[str]:
    lines = []
    for name, report in result.panel_reports.items():
        if not report.verified:
            lines.append(f"  panel {name}: {report.outcome.value}; failed {[c.code.value for c in report.failed]}")
    lines += [f"  envelope {c.code.value}: {c.status.value} (expected {c.expected}, actual {c.actual})" for c in result.envelope_checks if c.status.value != "passed"]
    lines += [f"  interference {p.first} / {p.second}: {p.kind.value}" for p in result.interference.pairs if p.kind not in (InterferenceKind.SEPARATE, InterferenceKind.TOUCHING)]
    lines += [f"  unexpected contact {a} / {b}" for a, b in result.unexpected_contacts]
    lines += [f"  missing seam or seat {a} / {b}" for a, b in result.missing_contacts]
    for pair in result.clearance.pairs:
        m = pair.clearance
        assert m is not None
        if m.outcome.value != "satisfied":
            d = m.distance
            shown = "the parts interfere" if d is None or d.approximate_distance is None else f"measured {d.approximate_distance:.3f} mm"
            lines.append(f"  clearance {pair.first} / {pair.second}: {m.outcome.value} (required {m.required} mm; {shown})")
    return lines


def free_space(result: EnclosureCheck) -> float:
    """The smallest measured distance among the clearance pairs (mm)."""
    distances = [p.clearance.distance.approximate_distance for p in result.clearance.pairs if p.clearance and p.clearance.distance]
    return min(d for d in distances if d is not None)


def export(parts: dict[str, Mesh3D], out_dir: Path) -> list[Artifact]:
    artifacts: list[Artifact] = []
    for name in PANELS:  # the cut list, one STL per panel
        artifacts += export_and_validate(name, parts[name], out_dir / "cut-list", (ExportFormat.STL,))
    whole = merge_meshes(list(parts.values()))  # separate components in one mesh, for preview; not a union
    artifacts += export_and_validate("enclosure", whole, out_dir, (ExportFormat.GLB, ExportFormat.PLY))
    return artifacts


def main(argv: list[str]) -> int:
    out_dir = Path(argv[0] if argv else "panel-enclosure-out")
    nominal = EnclosureDesign()
    try:
        parts = build(nominal)
    except WorkflowInputError as error:
        print(f"invalid design parameters: {error}")
        return 2
    result = check(nominal, parts)
    volumes = [r.get(CheckCode.VOLUME) for r in result.panel_reports.values()]
    material = sum(v.actual for v in volumes if v is not None and v.actual is not None)
    print(f"panel material: {material / 1000:.1f} cm^3 from the measured panel volumes")
    print(
        f"nominal enclosure: {len(PANELS)} panels match the cut list, envelope "
        f"{nominal.outer_length:g} x {nominal.outer_width:g} x {nominal.outer_height:g} mm "
        f"{'passed' if all(c.status.value == 'passed' for c in result.envelope_checks) else 'FAILED'}; "
        f"{len(SEAMS)} seams and {len(SEATS)} seats touching, nothing else; smallest internal clearance {free_space(result):.3f} mm; "
        f"outcome {'verified' if result.verified else 'FAILED'}"
    )
    if not result.verified:
        print("\n".join(describe(result)))
        print("nothing exported")
        return 1

    try:
        artifacts = export(parts, out_dir)
    except (MeshExportError, ArtifactError) as error:
        print(f"export failed: {error}")
        return 1
    for artifact in artifacts:
        print(f"  {artifact.path.relative_to(out_dir).as_posix()}: {artifact.byte_size} bytes; {artifact.independent_check}")
    write_svg(out_dir / "panel-enclosure-front.svg", "Workflow B: panel enclosure (lid and front wall omitted)", {k: v for k, v in parts.items() if k not in ("lid", "wall_front")}, "front")
    write_svg(out_dir / "panel-enclosure-top.svg", "Workflow B: panel enclosure (lid omitted)", {k: v for k, v in parts.items() if k != "lid"}, "top")

    # An export the SDK cannot produce is refused with a stable code; the application decides what to do.
    try:
        export_mesh(parts["floor"], ExportFormat.STEP)
    except MeshExportError as error:
        print(f"STEP export of the floor panel: refused ({error.code.value}); the cut list stays STL")

    # A deliberate error: a 130 mm pack is ordered instead of the 110 mm one.
    variant = replace(nominal, pack_length=130.0)
    wrong = check(variant, build(variant))
    print(f"variant 'battery pack 130 mm long': {'verified' if wrong.verified else 'FAILED, not exported'}")
    print("\n".join(describe(wrong)))
    write_svg(out_dir / "panel-enclosure-long-pack-top.svg", "Workflow B variant: 130 mm pack", {k: v for k, v in wrong.parts.items() if k != "lid"}, "top", highlight=("battery_pack", "terminal_block"))
    return 0 if not wrong.verified else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
