"""Workflow A: mount a circuit board on standoffs under a cover, and check the fit before export (M019).

The engineering problem
    A 100 x 70 mm control board (FR-4, 1.6 mm) is mounted on four M3 standoffs on a 4 mm aluminium base plate. Three
    tall components sit on the board: an electrolytic capacitor, a heatsink and a connector turned 90 degrees to face
    the board edge. A flat cover closes the unit above the board. Before the parts go to manufacturing, the layout is
    checked: nothing may interpenetrate; the only contacts are the intended mounting contacts; the components keep
    2 mm from each other and 3 mm from the cover; the board and plate have their drawing dimensions.

What the script does
    1. builds every part from the parameters below (base installation only: boxes, tubes, cylinders);
    2. turns and places the connector (a rotation about Z and a translation), then checks its footprint;
    3. checks each part's integrity and the board and plate against their drawing dimensions (``verify_mesh``);
    4. checks every pair of parts for interference (``verify_assembly``) and that the touching pairs are exactly the
       designed mounting contacts;
    5. checks the keep-out clearances between components and to the cover (``ClearanceRequirement``);
    6. exports each part to STL, OBJ, PLY and GLB and validates every written file independently;
    7. runs two deliberately wrong variants (a capacitor too tall for the cover, and a cover set too low) and shows
       how each is detected and reported; nothing is exported for a variant that fails.

Modelling assumptions (stated, not inferred): standoffs are round tubes (outer 6 mm, bore 2.5 mm, the tap drill of an
M3 thread) rather than hexagonal; the screws and the board's mounting holes are not modelled (a hole needs a mesh
Boolean, which needs the optional ``geometry-mesh`` extra, and the contact check does not depend on it); the cover
is a plate whose height is set by the enclosure design and is not attached to anything here; curved surfaces are
tessellated with 32 segments, so they lie slightly inside the ideal cylinder.

This is a geometric fit check of the stored, tessellated geometry. It is not a tolerance stack-up, thermal,
electrical, structural or manufacturability analysis, and it does not certify a design.

Usage::

    python electronics_mounting.py                # writes electronics-mounting-out/
    python electronics_mounting.py OUTPUT_DIR

Exit status 0 when the nominal design verifies, its exports validate and both wrong variants are detected.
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
    cylinder_standing,
    export_and_validate,
    moved,
    require_positive,
    seated,
    tube_standing,
    turned_about_z,
    write_svg,
)

from shapein3d.contracts import ExportFormat, LengthUnit
from shapein3d.geometry import InterferenceKind, Mesh3D, values_close
from shapein3d.verification import (
    AssemblySpec,
    AssemblyVerificationReport,
    ClearanceOverride,
    ClearanceRequirement,
    ScalarConstraint,
    Tolerance,
    VerificationReport,
    VerificationSpec,
    verify_assembly,
    verify_mesh,
)

FORMATS = (ExportFormat.STL, ExportFormat.OBJ, ExportFormat.PLY, ExportFormat.GLB)
COMPONENTS = ("capacitor_c1", "heatsink_u1", "connector_j1")


@dataclass(frozen=True)
class MountingDesign:
    """Every dimension of the unit, in millimetres. The origin is the front-left-bottom corner of the base plate."""

    plate_length: float = 120.0  # X
    plate_width: float = 90.0  # Y
    plate_thickness: float = 4.0
    board_length: float = 100.0
    board_width: float = 70.0
    board_thickness: float = 1.6  # standard FR-4
    hole_inset: float = 4.0  # mounting-hole centres from the board edges
    standoff_height: float = 10.0
    standoff_outer_radius: float = 3.0
    standoff_bore_radius: float = 1.25  # 2.5 mm tap drill for M3
    capacitor_radius: float = 5.0  # 10 mm diameter can
    capacitor_height: float = 16.0
    heatsink_size: float = 30.0  # square footprint
    heatsink_height: float = 20.0
    connector_length: float = 20.0  # along its own X before it is turned
    connector_depth: float = 10.0
    connector_height: float = 12.0
    cover_gap_above_board: float = 24.0  # board top to cover underside, set by the enclosure
    cover_thickness: float = 3.0
    component_spacing: Decimal = Decimal("2")  # required clearance between components (exact decimal)
    cover_clearance: Decimal = Decimal("3")  # required clearance from any component to the cover
    segments: int = 32  # tessellation of the round parts (standoffs, capacitor): divisions around the axis

    def validate(self) -> None:
        """Reject values the layout below is not designed for (raises ``WorkflowInputError``)."""
        require_positive(**{k: v for k, v in vars(self).items() if isinstance(v, float)})
        if self.board_length >= self.plate_length or self.board_width >= self.plate_width:
            raise WorkflowInputError("the board must be smaller than the base plate")
        if self.standoff_bore_radius >= self.standoff_outer_radius or self.standoff_outer_radius > self.hole_inset:
            raise WorkflowInputError("the standoff bore must be inside the standoff, and the standoff inside the board")
        if not (isinstance(self.segments, int) and 3 <= self.segments <= 1024):
            raise WorkflowInputError("segments must be an integer from 3 to 1024")


@dataclass(frozen=True)
class FitCheck:
    """The verification results for one design."""

    parts: dict[str, Mesh3D]
    part_reports: dict[str, VerificationReport]
    interference: AssemblyVerificationReport
    clearance: AssemblyVerificationReport
    designed_contacts: frozenset[tuple[str, str]]
    unexpected_contacts: tuple[tuple[str, str], ...]
    missing_contacts: tuple[tuple[str, str], ...]

    @property
    def verified(self) -> bool:
        return (
            all(report.verified for report in self.part_reports.values())
            and self.interference.verified
            and self.clearance.verified
            and not self.unexpected_contacts
            and not self.missing_contacts
        )


def build(design: MountingDesign) -> dict[str, Mesh3D]:
    """Create and position every part. Heights are accumulated once, so touching faces share the same float."""
    design.validate()
    plate_top = design.plate_thickness
    board_bottom = plate_top + design.standoff_height
    board_top = board_bottom + design.board_thickness
    x0 = (design.plate_length - design.board_length) / 2  # the board is centred on the plate
    y0 = (design.plate_width - design.board_width) / 2

    parts: dict[str, Mesh3D] = {
        "base_plate": box_between((0, 0, 0), (design.plate_length, design.plate_width, plate_top)),
        "board": box_between((x0, y0, board_bottom), (x0 + design.board_length, y0 + design.board_width, board_top)),
    }
    holes = [(x0 + dx, y0 + dy) for dy in (design.hole_inset, design.board_width - design.hole_inset) for dx in (design.hole_inset, design.board_length - design.hole_inset)]
    for index, (x, y) in enumerate(holes, start=1):
        parts[f"standoff_{index}"] = tube_standing(design.standoff_outer_radius, design.standoff_bore_radius, x, y, plate_top, board_bottom, design.segments)

    # Components on the board's top face.
    parts["capacitor_c1"] = cylinder_standing(design.capacitor_radius, x0 + 25, y0 + 35, board_top, board_top + design.capacitor_height, design.segments)
    hx, hy = x0 + 50, y0 + 20
    parts["heatsink_u1"] = box_between((hx, hy, board_top), (hx + design.heatsink_size, hy + design.heatsink_size, board_top + design.heatsink_height))

    # The connector is modelled along X, turned a quarter turn about Z so its long side runs along the board edge
    # (Y), moved to the edge, then seated on the board. Rotation and translation are the SDK's transform kernel.
    half = (design.connector_length / 2, design.connector_depth / 2, design.connector_height / 2)
    connector = box_between((-half[0], -half[1], -half[2]), half)
    connector = turned_about_z(connector, 1)
    connector = moved(connector, x=x0 + design.board_length - 4 - half[1], y=y0 + design.board_width / 2)
    parts["connector_j1"] = seated(connector, board_top, board_top + design.connector_height)

    cover_bottom = board_top + design.cover_gap_above_board
    parts["cover"] = box_between((0, 0, cover_bottom), (design.plate_length, design.plate_width, cover_bottom + design.cover_thickness))
    return parts


def designed_contacts(parts: dict[str, Mesh3D]) -> frozenset[tuple[str, str]]:
    """The mounting contacts the design intends: plate-standoffs, standoffs-board, board-components."""
    pairs = {("base_plate", n) for n in parts if n.startswith("standoff_")}
    pairs |= {("board", n) for n in parts if n.startswith("standoff_")}
    pairs |= {("board", n) for n in COMPONENTS}
    return frozenset(tuple(sorted(pair)) for pair in pairs)  # type: ignore[misc]


def check(design: MountingDesign, parts: dict[str, Mesh3D]) -> FitCheck:
    """Run every verification and return the reports. Nothing here raises for a failed check."""
    exact = Tolerance(absolute=0.05, relative=0.0)  # a drawing tolerance of +-0.05 mm
    board_spec = VerificationSpec(
        unit=LengthUnit.MM,
        extent_x=ScalarConstraint(expected=design.board_length, tolerance=exact),
        extent_y=ScalarConstraint(expected=design.board_width, tolerance=exact),
        extent_z=ScalarConstraint(expected=design.board_thickness, tolerance=exact),
    )
    plate_spec = VerificationSpec(
        unit=LengthUnit.MM,
        extent_x=ScalarConstraint(expected=design.plate_length, tolerance=exact),
        extent_y=ScalarConstraint(expected=design.plate_width, tolerance=exact),
        extent_z=ScalarConstraint(expected=design.plate_thickness, tolerance=exact),
    )
    specs = {"board": board_spec, "base_plate": plate_spec}
    part_reports = {name: verify_mesh(mesh, specs.get(name)) for name, mesh in parts.items()}

    # Interference over every pair: touching is a warning by default, and is compared with the intended contacts.
    interference = verify_assembly(parts)
    touching = {(p.first, p.second) for p in interference.pairs if p.kind is InterferenceKind.TOUCHING}
    intended = designed_contacts(parts)

    # Keep-out rules apply between components and from components to the cover.
    keepout_pairs = [tuple(sorted((a, b))) for i, a in enumerate(COMPONENTS) for b in COMPONENTS[i + 1 :]]
    keepout_pairs += [tuple(sorted((c, "cover"))) for c in COMPONENTS]
    requirement = ClearanceRequirement(
        minimum=design.component_spacing,
        unit=LengthUnit.MM,
        overrides=tuple(ClearanceOverride(pair=(c, "cover"), minimum=design.cover_clearance) for c in COMPONENTS),
    )
    clearance = verify_assembly(parts, AssemblySpec(pairs=tuple(keepout_pairs), clearance=requirement))  # type: ignore[arg-type]
    return FitCheck(
        parts=parts,
        part_reports=part_reports,
        interference=interference,
        clearance=clearance,
        designed_contacts=intended,
        unexpected_contacts=tuple(sorted(touching - intended)),
        missing_contacts=tuple(sorted(intended - touching)),
    )


def connector_footprint(design: MountingDesign, parts: dict[str, Mesh3D]) -> tuple[float, float]:
    """The connector's extents along X and Y after the quarter turn (expected: depth along X, length along Y)."""
    bounds = parts["connector_j1"].bounds
    assert bounds is not None
    size = bounds.size
    if not (values_close(size.x, design.connector_depth, absolute=1e-9) and values_close(size.y, design.connector_length, absolute=1e-9)):
        raise AssertionError(f"the turned connector is {size.x} x {size.y} mm, not {design.connector_depth} x {design.connector_length}")
    return size.x, size.y


def describe(result: FitCheck) -> list[str]:
    """Human-readable findings: what failed, and why."""
    lines = []
    for name, report in result.part_reports.items():
        if not report.verified:
            lines.append(f"  part {name}: {report.outcome.value}; failed {[c.code.value for c in report.failed]}")
    for pair in result.interference.pairs:
        if pair.kind not in (InterferenceKind.SEPARATE, InterferenceKind.TOUCHING):
            lines.append(f"  interference {pair.first} / {pair.second}: {pair.kind.value}")
    lines += [f"  unexpected contact {a} / {b}" for a, b in result.unexpected_contacts]
    lines += [f"  missing designed contact {a} / {b}" for a, b in result.missing_contacts]
    for pair in result.clearance.pairs:
        measurement = pair.clearance
        assert measurement is not None
        distance = measurement.distance
        shown = "the parts interfere" if distance is None or distance.approximate_distance is None else f"measured {distance.approximate_distance:.3f} mm"
        if measurement.outcome.value != "satisfied":
            lines.append(f"  clearance {pair.first} / {pair.second}: {measurement.outcome.value} (required {measurement.required} mm; {shown})")
    return lines


def summary(result: FitCheck) -> str:
    keepout = [p.clearance.distance.approximate_distance for p in result.clearance.pairs if p.clearance and p.clearance.distance]
    smallest = min(d for d in keepout if d is not None)
    return (
        f"{len(result.parts)} parts, {len(result.interference.pairs)} pairs: "
        f"{len(result.designed_contacts)} designed contacts touching, others separate; "
        f"smallest keep-out distance {smallest:.3f} mm; outcome {'verified' if result.verified else 'FAILED'}"
    )


def export(parts: dict[str, Mesh3D], out_dir: Path) -> list[Artifact]:
    artifacts: list[Artifact] = []
    for name, mesh in parts.items():
        artifacts += export_and_validate(name, mesh, out_dir / "parts", FORMATS)
    return artifacts


def main(argv: list[str]) -> int:
    out_dir = Path(argv[0] if argv else "electronics-mounting-out")
    nominal = MountingDesign()
    try:
        parts = build(nominal)
    except WorkflowInputError as error:
        print(f"invalid design parameters: {error}")
        return 2

    width, depth = connector_footprint(nominal, parts)
    print(f"connector after a quarter turn: {width:g} x {depth:g} mm footprint (expected {nominal.connector_depth:g} x {nominal.connector_length:g})")
    result = check(nominal, parts)
    print("nominal design:", summary(result))
    if not result.verified:
        print("\n".join(describe(result)))
        print("nothing exported")
        return 1

    try:
        artifacts = export(parts, out_dir)
    except (MeshExportError, ArtifactError) as error:
        print(f"export failed: {error}")
        return 1
    print(f"exported {len(artifacts)} files to {(out_dir / 'parts').as_posix()}, every one read back and checked:")
    for fmt in FORMATS:
        files = [a for a in artifacts if a.format is fmt]
        how = "glTF container parsed" if fmt is ExportFormat.GLB else "read back with read_mesh"
        print(f"  {fmt.value}: {len(files)} files, {sum(a.byte_size for a in files)} bytes; each {how}, face count and bounds match")
    write_svg(out_dir / "electronics-mounting-front.svg", "Workflow A: board on standoffs", parts, "front")
    write_svg(out_dir / "electronics-mounting-top.svg", "Workflow A: board on standoffs", {k: v for k, v in parts.items() if k != "cover"}, "top")

    # Deliberately wrong variants. A developer reads the failure, does not export, and changes the design.
    detected = 0
    for label, variant in (
        ("capacitor too tall (25 mm can)", replace(nominal, capacitor_height=25.0)),
        ("cover set too low (22 mm above the board)", replace(nominal, cover_gap_above_board=22.0)),
    ):
        wrong = check(variant, build(variant))
        print(f"variant '{label}': {'verified' if wrong.verified else 'FAILED, not exported'}")
        print("\n".join(describe(wrong)))
        if label.startswith("capacitor"):
            write_svg(out_dir / "electronics-mounting-tall-capacitor-front.svg", "Workflow A variant: capacitor too tall", wrong.parts, "front", highlight=("capacitor_c1", "cover"))
        detected += not wrong.verified
    return 0 if detected == 2 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
