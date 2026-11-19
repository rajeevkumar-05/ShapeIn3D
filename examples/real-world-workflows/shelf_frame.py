"""Workflow C: a shelf frame described as a geometry document, generated and checked end to end (M019).

The engineering problem
    A storage frame stands on a 460 x 360 x 40 mm plinth: four 30 x 30 mm posts at the corners, two 18 mm shelves
    fitted between the posts, and an 18 mm top panel on the posts. Instead of computing coordinates by hand, the
    layout is written as relationships ("post on top of the plinth, flush with its left and front sides", "shelf
    centred on the plinth, 250 mm above it"), which the SDK resolves from the parts' real bounding boxes. The
    design is then compiled to a reproducible plan, executed, checked part by part and as an assembly, and exported
    through the application's own file sinks, all in one ``GeometryGenerationWorkflow`` run.

What the script does
    1. writes the frame as a ``GeometryDocument`` (box nodes and ``PlaceNode`` relationships) from the parameters;
    2. compiles it and prints the plan digest: the same parameters always give the same digest;
    3. runs ``GeometryGenerationWorkflow`` with per-part dimension specs, an assembly interference check that blocks
       export on failure, and STL export to files through a sink factory;
    4. checks that every shelf rests between the posts (touching, not intersecting) and measures the usable height
       between shelves against a required 230 mm (``ClearanceRequirement``);
    5. reads every written file back and compares it with the executed mesh;
    6. repeats the run with shelves 10 mm too wide for the posts: the workflow stops with
       ``assembly_interference_failed`` and writes no file.

Modelling assumptions: posts are solid square sections (a hollow tube section would need a mesh Boolean, the optional
``geometry-mesh`` extra); shelves are plain boards whose ends meet the inner faces of the posts; there are no
brackets, screws or cross-braces; gravity, loads and joints are not modelled. Placement relates axis-aligned
bounding boxes (ADR-004); "on top of" sets the lowest point of a part to the highest point of another.

This is a geometric layout check. It is not a structural, load-bearing, stability or tip-over analysis.

Usage::

    python shelf_frame.py                     # writes shelf-frame-out/
    python shelf_frame.py OUTPUT_DIR

Exit status 0 when the nominal frame verifies, its files validate and the over-wide shelves are rejected.
Needs only ``pip install shapein3d-sdk``: no extra, no network. See docs/sdk/REAL_WORLD_WORKFLOWS.md.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path

from _workflow_tools import ArtifactError, WorkflowInputError, require_positive, validate_file, write_svg

from shapein3d.compiler import (
    AxisPlacement,
    BoxNode,
    GeometryDocument,
    OutputSelection,
    PlaceNode,
    PlacementMode,
    TranslateNode,
    compile_geometry,
)
from shapein3d.contracts import ExportFormat, LengthUnit, Vector3D
from shapein3d.geometry import InterferenceKind, Mesh3D
from shapein3d.verification import (
    AssemblySpec,
    AssemblyVerificationReport,
    ClearanceRequirement,
    ScalarConstraint,
    Tolerance,
    VerificationSpec,
    verify_assembly,
)
from shapein3d.workflows import GenerationResult, GeometryGenerationWorkflow

POSTS = ("post_front_left", "post_front_right", "post_back_left", "post_back_right")
SHELVES = ("shelf_lower", "shelf_upper")


@dataclass(frozen=True)
class FrameDesign:
    """Dimensions in millimetres."""

    plinth_length: float = 460.0  # X
    plinth_depth: float = 360.0  # Y
    plinth_height: float = 40.0
    post_section: float = 30.0  # square
    post_height: float = 800.0
    board_thickness: float = 18.0
    shelf_length: float = 400.0  # must equal the clear span between posts: 460 - 2 x 30
    shelf_depth: float = 360.0  # the full depth of the frame: the shelf ends sit against the posts' inner faces
    lower_shelf_gap: float = 250.0  # plinth top to the shelf's underside
    upper_shelf_gap: float = 520.0
    usable_height: Decimal = Decimal("230")  # required clear height above each shelf (exact decimal)

    def validate(self) -> None:
        require_positive(**{k: v for k, v in vars(self).items() if isinstance(v, float)})
        if not self.lower_shelf_gap + self.board_thickness < self.upper_shelf_gap < self.post_height - self.board_thickness:
            raise WorkflowInputError("the shelves must be in order, inside the height of the posts")


def document(design: FrameDesign) -> GeometryDocument:
    """The frame as geometry IR: primitives plus placement relationships, no coordinates."""
    design.validate()
    after, center = PlacementMode.AFTER, PlacementMode.CENTER
    nodes: list[object] = [
        BoxNode(id="plinth_box", size_x=design.plinth_length, size_y=design.plinth_depth, size_z=design.plinth_height),
        # Primitives are centred on the origin; lift the plinth so the frame stands on the floor (z = 0).
        TranslateNode(id="plinth", input="plinth_box", offset=Vector3D(x=0, y=0, z=design.plinth_height / 2)),
        BoxNode(id="post", size_x=design.post_section, size_y=design.post_section, size_z=design.post_height),
        BoxNode(id="shelf", size_x=design.shelf_length, size_y=design.shelf_depth, size_z=design.board_thickness),
        BoxNode(id="top_board", size_x=design.plinth_length, size_y=design.plinth_depth, size_z=design.board_thickness),
    ]
    corners = {
        "post_front_left": (PlacementMode.MIN, PlacementMode.MIN),
        "post_front_right": (PlacementMode.MAX, PlacementMode.MIN),
        "post_back_left": (PlacementMode.MIN, PlacementMode.MAX),
        "post_back_right": (PlacementMode.MAX, PlacementMode.MAX),
    }
    for name, (x_mode, y_mode) in corners.items():
        # On top of the plinth, flush with two of its sides.
        nodes.append(PlaceNode(id=name, input="post", reference="plinth", axes=(AxisPlacement(axis="z", mode=after), AxisPlacement(axis="x", mode=x_mode), AxisPlacement(axis="y", mode=y_mode))))
    for name, gap in (("shelf_lower", design.lower_shelf_gap), ("shelf_upper", design.upper_shelf_gap)):
        nodes.append(PlaceNode(id=name, input="shelf", reference="plinth", axes=(AxisPlacement(axis="z", mode=after, distance=gap), AxisPlacement(axis="x", mode=center), AxisPlacement(axis="y", mode=center))))
    # The top board rests on the posts and is centred on the plinth.
    nodes.append(PlaceNode(id="top_on_posts", input="top_board", reference="post_front_left", axes=(AxisPlacement(axis="z", mode=after),)))
    nodes.append(PlaceNode(id="top", input="top_on_posts", reference="plinth", axes=(AxisPlacement(axis="x", mode=center), AxisPlacement(axis="y", mode=center))))
    outputs: list[object] = [OutputSelection(name=n, node=n) for n in ("plinth", *POSTS, *SHELVES, "top")]
    return GeometryDocument.create(nodes=nodes, outputs=outputs, name="shelf frame")


def specs(design: FrameDesign) -> dict[str, VerificationSpec]:
    """Drawing dimensions of the boards, +-0.5 mm (a sawn panel)."""
    sawn = Tolerance(absolute=0.5, relative=0.0)

    def board(length: float, depth: float) -> VerificationSpec:
        return VerificationSpec(
            unit=LengthUnit.MM,
            extent_x=ScalarConstraint(expected=length, tolerance=sawn),
            extent_y=ScalarConstraint(expected=depth, tolerance=sawn),
            extent_z=ScalarConstraint(expected=design.board_thickness, tolerance=sawn),
        )

    return {name: board(design.shelf_length, design.shelf_depth) for name in SHELVES} | {"top": board(design.plinth_length, design.plinth_depth)}


class FileSink:
    """An ``ExportSink`` that writes the bytes to one file. The SDK calls ``write`` once, after every check passed."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def write(self, data: bytes) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(data)


def generate(design: FrameDesign, out_dir: Path) -> GenerationResult:
    workflow = GeometryGenerationWorkflow(
        specs=specs(design),
        export_format=ExportFormat.STL,
        sink_factory=lambda name: FileSink(out_dir / f"{name}.stl"),
        assembly=AssemblySpec(),  # interference between every pair; blocks export on failure
    )
    return workflow.run(document(design))


def meshes(result: GenerationResult) -> dict[str, Mesh3D]:
    assert result.execution is not None
    return {output.name: output.mesh for output in result.execution.outputs}


def usable_height(design: FrameDesign, parts: dict[str, Mesh3D]) -> AssemblyVerificationReport:
    """Clear height above the plinth, between the shelves and below the top, against the required minimum."""
    pairs = (("plinth", "shelf_lower"), ("shelf_lower", "shelf_upper"), ("shelf_upper", "top"))
    requirement = ClearanceRequirement(minimum=design.usable_height, unit=LengthUnit.MM)
    return verify_assembly(parts, AssemblySpec(pairs=pairs, clearance=requirement))


def main(argv: list[str]) -> int:
    out_dir = Path(argv[0] if argv else "shelf-frame-out")
    nominal = FrameDesign()
    try:
        plan = compile_geometry(document(nominal)).plan_or_raise()
    except WorkflowInputError as error:
        print(f"invalid design parameters: {error}")
        return 2
    print(f"plan: {len(plan.steps)} steps, digest {plan.digest.value[:16]} (the same parameters always give this digest)")

    result = generate(nominal, out_dir / "nominal")
    if result.failure is not None:
        print(f"nominal frame: FAILED at {result.failure.stage.value} ({result.failure.code.value})")
        return 1
    parts = meshes(result)
    assert result.assembly is not None
    kinds = {(p.first, p.second): p.kind for p in result.assembly.pairs}
    resting = [pair for pair, kind in kinds.items() if kind is InterferenceKind.TOUCHING]
    print(f"nominal frame: {len(parts)} parts pass integrity checks ({len(specs(nominal))} also their drawing dimensions); assembly {result.assembly.outcome.value}, {len(resting)} contacts, no interference")
    shelves_fit = all(kinds[tuple(sorted((s, p)))] is InterferenceKind.TOUCHING for s in SHELVES for p in POSTS)  # type: ignore[index]
    print(f"every shelf end meets all four posts: {shelves_fit}")

    heights = usable_height(nominal, parts)
    for pair in heights.pairs:
        m = pair.clearance
        assert m is not None and m.distance is not None
        print(f"  clear height {pair.first} / {pair.second}: {m.distance.approximate_distance:g} mm (required {m.required}) {m.outcome.value}")

    try:
        checks = [validate_file(out_dir / "nominal" / f"{name}.stl", ExportFormat.STL, mesh) for name, mesh in parts.items()]
    except ArtifactError as error:
        print(f"export validation failed: {error}")
        return 1
    print(f"wrote {len(checks)} STL files through the sinks in {(out_dir / 'nominal').as_posix()}; each read back with read_mesh, face count and bounds match")
    write_svg(out_dir / "shelf-frame-front.svg", "Workflow C: shelf frame", parts, "front")

    # A deliberate error: the shelves are cut 10 mm too long for the span between the posts.
    wide = replace(nominal, shelf_length=nominal.shelf_length + 10)
    rejected = generate(wide, out_dir / "too-wide")
    failure = rejected.failure
    written = sorted(p.name for p in (out_dir / "too-wide").glob("*")) if (out_dir / "too-wide").exists() else []
    print(f"variant 'shelves 10 mm too long': {'FAILED' if failure else 'verified'}" + (f" at {failure.stage.value} ({failure.code.value}); files written: {len(written)}" if failure else ""))
    if rejected.assembly is not None:
        for p in rejected.assembly.pairs:
            if p.kind is InterferenceKind.INTERSECTING:
                print(f"  interference {p.first} / {p.second}: {p.kind.value}")
        write_svg(out_dir / "shelf-frame-too-wide-front.svg", "Workflow C variant: shelves too long", meshes(rejected), "front", highlight=SHELVES)
    ok = shelves_fit and heights.verified and failure is not None and failure.code.value == "assembly_interference_failed" and not written
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
