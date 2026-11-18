"""Check the clearance between the parts of an assembly, exactly and entirely on this machine.

Four boxes are placed with exactly representable coordinates and checked pairwise with
``shapein3d.verification.verify_assembly`` and a ``ClearanceRequirement``: the exact minimum distance between every
pair of surfaces is compared with the required clearance (a decimal, converted exactly between units). The script
shows a satisfied pair, a violated pair, a per-pair override, a touching pair, and an undetermined result caused by a
deliberately tiny limit. No AI service, API key, account, network connection or optional geometry engine is used.

Usage::

    python verify_clearance.py                 # required clearance 2.5 mm, with the built-in override
    python verify_clearance.py --minimum 0.1   # a smaller requirement (in mm)
    python verify_clearance.py --unit in --minimum 0.1
    python verify_clearance.py --no-override

Exit status: 0 when the assembly is verified, 1 when a check fails or cannot be decided.
"""

from __future__ import annotations

import argparse
import sys
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from shapein3d.contracts import LengthUnit, Vector3D
from shapein3d.geometry import ClearanceLimits, Mesh3D, tessellate_box
from shapein3d.verification import (
    AssemblySpec,
    ClearanceOverride,
    ClearanceRequirement,
    verify_assembly,
)


def box(sx: float, sy: float, sz: float, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> Mesh3D:
    """A box of ``sx`` x ``sy`` x ``sz`` mm centred on ``(x, y, z)``."""
    mesh = tessellate_box(sx, sy, sz)
    return mesh.model_copy(update={"vertices": tuple(Vector3D(x=v.x + x, y=v.y + y, z=v.z + z) for v in mesh.vertices)})


COMPONENTS = {
    "housing": box(40, 40, 10),  # x from -20 to 20, z from -5 to 5
    "board": box(30, 30, 2, z=8),  # 2 mm above the housing (z from 7 to 9)
    "cover": box(40, 40, 2, z=10),  # rests on the board (z from 9 to 11): touching
    "connector": box(4, 6, 6, x=23),  # 1 mm to the right of the housing (x from 21 to 25)
}
OVERRIDE = ClearanceOverride(pair=("housing", "connector"), minimum="1")
"""The connector is designed to sit 1 mm from the housing, so that pair needs only 1 mm (in the requirement's unit)."""


def describe(value: tuple[int, int] | None) -> str:
    return "-" if value is None else f"{Fraction(*value)}"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--minimum", default="2.5", help="The required clearance, a decimal (default 2.5).")
    parser.add_argument("--unit", default="mm", choices=[u.value for u in LengthUnit], help="The unit of --minimum.")
    parser.add_argument("--no-override", action="store_true", help="Apply the default to the housing/connector pair too.")
    args = parser.parse_args(argv)
    try:
        minimum = Decimal(args.minimum)
    except InvalidOperation:
        print(f"not a decimal number: {args.minimum!r}")
        return 1
    overrides = () if args.no_override else (OVERRIDE,)
    requirement = ClearanceRequirement(minimum=minimum, unit=LengthUnit(args.unit), overrides=overrides)
    report = verify_assembly(COMPONENTS, AssemblySpec(clearance=requirement))

    print(f"required clearance: {requirement.minimum} {requirement.unit.value}" + ("" if args.no_override else f", {OVERRIDE.pair[0]}/{OVERRIDE.pair[1]} {OVERRIDE.minimum}"))
    width = max(len(f"{p.first} / {p.second}") for p in report.pairs)
    for pair in report.pairs:
        m = pair.clearance
        assert m is not None and pair.clearance_check is not None
        d = m.distance
        measured = "not measured" if d is None else f"d2 {describe(d.exact_squared_distance or d.lower_squared_distance)}"
        if d is not None and d.approximate_distance is not None:
            measured += f" (~{d.approximate_distance:g} mm)"
        print(
            f"{f'{pair.first} / {pair.second}':<{width}}  {pair.kind.value:<12} required {m.required}{' (override)' if m.overridden else ''}"
            f"  {measured:<24} {m.outcome.value:<12} {pair.clearance_check.status.value}"
        )
    print(f"assembly: {report.outcome.value}")

    # A limit that stops every measurement before it starts: the result is undetermined, never a pass.
    limited = ClearanceRequirement(minimum=minimum, unit=LengthUnit(args.unit), limits=ClearanceLimits(max_rational_bits=1))
    pair = verify_assembly({"housing": COMPONENTS["housing"], "connector": COMPONENTS["connector"]}, AssemblySpec(clearance=limited)).pairs[0]
    assert pair.clearance is not None and pair.clearance.distance is not None and pair.clearance_check is not None
    reason = pair.clearance.distance.reason
    print(
        f"with max_rational_bits=1: housing / connector {pair.clearance.outcome.value} "
        f"({pair.clearance_check.reason.value if pair.clearance_check.reason else '-'}, {reason.value if reason else '-'}), "
        f"L2 {describe(pair.clearance.distance.lower_squared_distance)}"
    )
    return 0 if report.verified else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
