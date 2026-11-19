"""The assembly objects behind the M014-T01 compatibility fixtures (``fixtures/assembly_v1``).

Built with M014-T01 APIs only, so the same code runs against the M014-T01 sources (commit 1049ce2, where the files
were written) and against the current ones. ``test_verification_clearance`` checks that, without a clearance
requirement, every serialization of these objects is byte-identical to the stored one.

To rewrite the files (only from the M014-T01 sources, never to make a test pass)::

    PYTHONPATH=<1049ce2 checkout>/packages/shapein3d-sdk/src:packages/shapein3d-sdk/tests python -m assembly_compat_cases <dir>
"""

import json
import sys
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel
from shapein3d.contracts import LengthUnit, Vector3D
from shapein3d.geometry import InterferenceLimits, Mesh3D, TriangleFace, tessellate_box
from shapein3d.verification import AssemblySpec, verify_assembly

COMMIT = "1049ce2a984375dec540979d3b39fcb1b9b50738"


def _box(sx: float, sy: float, sz: float, at: tuple[float, float, float] = (0.0, 0.0, 0.0), unit: LengthUnit = LengthUnit.MM) -> Mesh3D:
    m = tessellate_box(sx, sy, sz, unit=unit)
    return m.model_copy(update={"vertices": tuple(Vector3D(x=v.x + at[0], y=v.y + at[1], z=v.z + at[2]) for v in m.vertices)})


def _components() -> dict[str, Mesh3D]:
    return {
        "base": _box(2, 2, 2),
        "lid": _box(2, 2, 1, (0, 0, 1.5)),  # touches the top of base
        "peg": _box(0.5, 0.5, 1, (0, 0, 1)),  # crosses the top of base and the bottom of lid
        "spacer": _box(1, 1, 1, (10, 0, 0)),  # apart
        "shell": _box(6, 6, 6, (0, 0, 0.5)),  # contains base, lid and peg
    }


def _open_box() -> Mesh3D:
    m = _box(1, 1, 1, (0, 4, 0))
    return Mesh3D(vertices=m.vertices, faces=m.faces[:-2], unit=m.unit, coordinate_convention=m.coordinate_convention)


def _faces_example() -> Mesh3D:
    return Mesh3D(
        vertices=(Vector3D(x=0.0, y=0.0, z=5.0), Vector3D(x=1.0, y=0.0, z=5.0), Vector3D(x=0.0, y=1.0, z=5.0)),
        faces=(TriangleFace(v0=0, v1=1, v2=2),),
        unit=LengthUnit.MM,
        coordinate_convention="shapein3d_rh_z_up_v1",
    )


def _mixed_report() -> BaseModel:
    return verify_assembly(_components())


def _strict_report() -> BaseModel:
    return verify_assembly(_components(), AssemblySpec(touching_is_failure=True))


def _pairs_report() -> BaseModel:
    return verify_assembly(_components(), AssemblySpec(pairs=(("spacer", "base"), ("lid", "base"))))


def _pair_limit_report() -> BaseModel:
    return verify_assembly(_components(), AssemblySpec(limits=InterferenceLimits(max_pairs=3)))


def _indeterminate_report() -> BaseModel:
    components = {"base": _box(2, 2, 2), "open": _open_box(), "inches": _box(1, 1, 1, (0, -4, 0), LengthUnit.IN), "sheet": _faces_example()}
    return verify_assembly(components)


def _single_report() -> BaseModel:
    return verify_assembly({"only": _box(1, 1, 1)})


CASES: dict[str, Callable[[], BaseModel]] = {
    "spec_default": AssemblySpec,
    "spec_custom": lambda: AssemblySpec(pairs=(("lid", "base"), ("peg", "base")), touching_is_failure=True, limits=InterferenceLimits(max_pairs=7)),
    "report_mixed": _mixed_report,
    "report_strict": _strict_report,
    "report_pairs": _pairs_report,
    "report_pair_limit": _pair_limit_report,
    "report_indeterminate": _indeterminate_report,
    "report_single": _single_report,
    "pair_touching": lambda: verify_assembly(_components()).pair("base", "lid"),  # type: ignore[attr-defined,no-any-return]
    "pair_not_analysed": lambda: _pair_limit_report().pairs[-1],  # type: ignore[attr-defined,no-any-return]
}
"""Fixture name -> the object to serialize."""


def serializations(model: BaseModel) -> dict[str, object]:
    """The three serializations the compatibility promise covers, in storable form, and whether the JSON validates.

    ``validates`` records the M014-T01 behaviour: a dump that contains a ``CheckResult`` carries its computed
    ``message``, which the forbid-extra contracts do not accept back, so such JSON never validated.
    """
    text = model.model_dump_json()
    try:
        type(model).model_validate_json(text)
        validates = True
    except ValueError:
        validates = False
    return {
        "model_dump_repr": repr(model.model_dump()),
        "model_dump_json_mode": model.model_dump(mode="json"),
        "model_dump_json": text,
        "validates": validates,
    }


SCHEMA_MODELS = ("AssemblySpec", "AssemblyPairResult", "AssemblyVerificationReport", "GenerationResult")
SCHEMA_FILE = "assembly_schemas_v1.json"
"""The JSON schemas of the M014-T01 models, in both modes, stored next to (not in) ``fixtures/assembly_v1``."""


def schemas() -> dict[str, object]:
    from shapein3d import verification, workflows

    out: dict[str, object] = {}
    for name in SCHEMA_MODELS:
        model = getattr(verification, name, None) or getattr(workflows, name)
        for mode in ("validation", "serialization"):
            out[f"{name}.{mode}"] = model.model_json_schema(mode=mode)
    return out


def write_schemas(path: Path) -> None:
    path.write_text(json.dumps({"generated_from": COMMIT, "schemas": schemas()}, indent=2, sort_keys=True) + "\n", encoding="utf-8")


GENERATION_FILE = "assembly_generation_v1.json"
GENERATION_TEXT = (
    "a 20 mm cube named alpha. a 20 mm cube named beta. place beta 5 mm to the right of alpha. "
    "a 10 mm cube named cap. place cap on top of alpha. move cap down 2 mm."
)
"""Boxes only (exact on every platform): alpha/beta separate, alpha/cap intersecting, beta/cap separate."""


def _generation(assembly: bool) -> BaseModel:
    from shapein3d.instructions import parse_instructions
    from shapein3d.workflows import GeometryGenerationWorkflow

    workflow = GeometryGenerationWorkflow(assembly=AssemblySpec() if assembly else None)
    return workflow.run(parse_instructions(GENERATION_TEXT).document_or_raise())


GENERATION_CASES: dict[str, Callable[[], BaseModel]] = {
    "generation_with_assembly": lambda: _generation(True),  # assembly_interference_failed, report kept
    "generation_without_assembly": lambda: _generation(False),
}


def generation_record(model: BaseModel) -> dict[str, object]:
    """Digests of the three serializations (the full dumps hold every mesh, so only digests are stored) and how the
    JSON validates: at M014-T01 a dump that holds a ``CheckResult`` or ``VerificationReport`` carries computed fields
    (``message``, ``outcome``) that the forbid-extra contracts reject on input."""
    import hashlib

    from pydantic import ValidationError

    text = model.model_dump_json()
    try:
        type(model).model_validate_json(text)
        rejected: list[str] = []
    except ValidationError as error:
        rejected = sorted({f"{e['loc'][-1]}:{e['type']}" for e in error.errors()})
    return {
        "model_dump_repr_sha256": hashlib.sha256(repr(model.model_dump()).encode("utf-8")).hexdigest(),
        "model_dump_json_mode_sha256": hashlib.sha256(json.dumps(model.model_dump(mode="json"), sort_keys=False).encode("utf-8")).hexdigest(),
        "model_dump_json_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "model_dump_json_length": len(text),
        "rejected_on_input": rejected,
    }


def write_generation(path: Path) -> None:
    data = {"generated_from": COMMIT, "text": GENERATION_TEXT, "cases": {name: generation_record(build()) for name, build in GENERATION_CASES.items()}}
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def write(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, build in CASES.items():
        data = {"generated_from": COMMIT, **serializations(build())}
        (directory / f"{name}.json").write_text(json.dumps(data, indent=2, sort_keys=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--schemas"]:
        write_schemas(Path(sys.argv[2]))
    elif sys.argv[1:2] == ["--generation"]:
        write_generation(Path(sys.argv[2]))
    else:
        write(Path(sys.argv[1]))
