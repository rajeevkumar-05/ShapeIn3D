"""ShapeIn3D Quickstart: create, transform, assemble, verify and export geometry with the base installation.

    python quickstart.py                # writes quickstart-out/plate.stl and quickstart-out/pin.stl
    python quickstart.py OUTPUT_DIR

Needs only ``pip install shapein3d-sdk`` (no extra, no network, no account). Every API used here is public and
tested. The same code is the Quickstart section of the SDK README.
"""

import math
import sys
from pathlib import Path

from shapein3d.contracts import ExportFormat, Transform3D, Vector3D
from shapein3d.exporters import export_mesh
from shapein3d.geometry import (
    DeterministicTransformKernel,
    MeshTransformRequest,
    apply_mesh_transform,
    measure_mesh,
    tessellate_box,
    tessellate_cylinder,
)
from shapein3d.verification import (
    AssemblySpec,
    ClearanceRequirement,
    ScalarConstraint,
    Tolerance,
    VerificationSpec,
    verify_assembly,
    verify_mesh,
)

# 1. Create primitives (millimetres by default; +Z is up). Both are centred on the origin.
plate = tessellate_box(60, 40, 5)
pin = tessellate_cylinder(4, 20)

# 2. Transform: turn the pin a quarter turn about Z, then lift it so it stands 3 mm above the plate.
#    (plate top at z = 2.5, pin bottom at z = -10 before the move: 2.5 + 3 + 10 = 15.5). A rotation is floating point
#    (cos of the float pi/2 is 6e-17, not 0), so the gap comes out 3 mm to within a few float steps, the same on every
#    platform; boxes and translations are exact.
kernel = DeterministicTransformKernel()
turn = Transform3D.from_axis_angle(Vector3D(x=0, y=0, z=1), math.pi / 2)
lift = Transform3D.from_translation(Vector3D(x=0, y=0, z=15.5))
pin = apply_mesh_transform(kernel, MeshTransformRequest(mesh=pin, transform=turn.then(lift)))

# 3. Verify one part: integrity (closed, manifold, outward, no self-intersection) and its dimensions.
tolerance = Tolerance(absolute=1e-9, relative=0.0)
spec = VerificationSpec(
    unit="mm",
    extent_x=ScalarConstraint(expected=60, tolerance=tolerance),
    extent_y=ScalarConstraint(expected=40, tolerance=tolerance),
    extent_z=ScalarConstraint(expected=5, tolerance=tolerance),
)
report = verify_mesh(plate, spec)
print("plate:", report.outcome.value, f"volume {measure_mesh(plate).signed_volume} mm^3")

# 4. Check the assembly: interference (exact) and a required clearance of 2.5 mm between the surfaces.
assembly = verify_assembly({"plate": plate, "pin": pin}, AssemblySpec(clearance=ClearanceRequirement(minimum="2.5", unit="mm")))
(pair,) = assembly.pairs
print(f"{pair.first}/{pair.second}: {pair.kind.value}, clearance {pair.clearance.outcome.value},",
      f"distance {pair.clearance.distance.approximate_distance:.6f} mm; assembly {assembly.outcome.value}")  # fmt: skip

# 5. Export each part to STL; every export is read back and verified before the bytes are returned.
out = Path(sys.argv[1] if len(sys.argv) > 1 else "quickstart-out")
out.mkdir(parents=True, exist_ok=True)
for name, mesh in (("plate", plate), ("pin", pin)):
    exported = export_mesh(mesh, ExportFormat.STL)
    (out / f"{name}.stl").write_bytes(exported.data)
    print(f"wrote {out / (name + '.stl')}: {len(exported.data)} bytes, verified {exported.result.verified}")

assert report.verified and assembly.verified, "the quickstart assembly should verify"
