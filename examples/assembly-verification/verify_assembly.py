"""Compose an assembly from text and check its parts for interference, entirely on this machine.

The parts are positioned with spatial composition ("place post on top of base centered"), generated and
verified one by one, and then checked pairwise with ``shapein3d.verification.verify_assembly``, which
classifies every pair exactly from the stored coordinates: separate, touching (a warning), intersecting,
contains or contained (failures), or indeterminate with a reason. No AI service, API key, account, network
connection or optional geometry engine is used.

Usage::

    python verify_assembly.py                     # the built-in example: touching and interfering parts
    python verify_assembly.py "a 40 x 40 x 5 mm plate named base. a 10 mm cube named cap. center cap on base."
    python verify_assembly.py --strict-touching   # touching parts fail too

Exit status: 0 when the assembly is verified (touching is only a warning unless --strict-touching), 1 when a
pair fails or cannot be decided, or the instructions are rejected.
"""

from __future__ import annotations

import argparse
import sys

from shapein3d.verification import AssemblySpec, verify_assembly
from shapein3d.workflows import generate_from_instructions

EXAMPLE = (
    "Create a 120 x 60 x 4 mm plate named shelf. "
    "Create a 30 x 20 x 15 mm box named drawer. Place drawer on top of shelf centered. "
    "Create a sphere with radius 6 mm named knob. Place knob 2 mm in front of drawer centered. "
    "Create a 10 mm cube named bracket. Place bracket 20 mm to the right of drawer. Place bracket on top of shelf. "
    "Move bracket down 1 mm."
)
"""The drawer rests on the shelf (touching), the knob floats 2 mm in front of the drawer (separate), and the
bracket was pushed 1 mm into the shelf (intersecting)."""


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("instructions", nargs="?", help="The instructions; omit to use the built-in example.")
    parser.add_argument("--strict-touching", action="store_true", help="Treat touching parts as a failure.")
    args = parser.parse_args(argv)

    result = generate_from_instructions(args.instructions or EXAMPLE)
    if not result.interpretation.ok:
        for d in result.interpretation.diagnostics:
            print(f"rejected ({d.category.value}): {d.code.value} at {d.found!r}: {d.detail or d.message}")
        return 1
    generation = result.generation
    assert generation is not None
    if not generation.ok or generation.execution is None:
        assert generation.failure is not None
        print(f"generation failed at {generation.failure.stage.value}: {generation.failure.code.value}")
        return 1

    components = {o.name: o.mesh for o in generation.execution.outputs}
    report = verify_assembly(components, AssemblySpec(touching_is_failure=args.strict_touching))
    width = max(len(f"{p.first} / {p.second}") for p in report.pairs) if report.pairs else 0
    for pair in report.pairs:
        analysis = pair.analysis
        detail = ""
        if analysis is not None:
            detail = (
                f"crossing {analysis.crossing_count}, overlapping {analysis.overlapping_count}, "
                f"face contact {analysis.face_contact_count}, touching {analysis.touching_count}"
            )
            if analysis.reason is not None:
                detail += f", reason {analysis.reason.value}"
        print(f"{f'{pair.first} / {pair.second}':<{width}}  {pair.kind.value:<13} {pair.check.status.value:<8} {detail}")
    print(f"assembly: {report.outcome.value} ({report.analysed_pair_count} pairs analysed, {report.unanalysed_pair_count} not analysed)")
    return 0 if report.verified else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
