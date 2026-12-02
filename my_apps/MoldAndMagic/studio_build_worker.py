"""Build worker: builds one design file and prints one JSON document on standard output.

Run as ``python studio_build_worker.py --design <file>`` (prints ``studio-build-1``) or
``python studio_build_worker.py --engine-check`` (prints ``studio-engine-1``).

Only public ``shapein3d.parts`` names and ``shapein3d.geometry.measure_mesh`` are used.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

from shapein3d.geometry import measure_mesh
from shapein3d.parts import DesignError, build_design, load_design

BUILD_FORMAT = "studio-build-1"
ENGINE_FORMAT = "studio-engine-1"
ENGINE_OK_TEXT = "The design engine works."
ENGINE_FAILED_TEXT = "The design engine does not work. Run the setup script again and restart Mold & Magic."
VOLUME_PROBLEM = "The volume of this part can't be measured: it is not one closed solid."

_PART_PATH = re.compile(r"^parts\[(\d+)\]")


def _round(value: float) -> float:
    return round(float(value), 4) + 0.0  # + 0.0 turns -0.0 into 0.0


def _mesh_arrays(mesh: Any) -> tuple[list[float], list[int]]:
    vertices: list[float] = []
    for vertex in mesh.vertices:
        vertices.extend((_round(vertex.x), _round(vertex.y), _round(vertex.z)))
    triangles: list[int] = []
    for face in mesh.faces:
        triangles.extend(int(index) for index in face.indices)
    return vertices, triangles


def _size(mesh: Any) -> list[float] | None:
    bounds = mesh.bounds
    if bounds is None:
        return None
    low, high = bounds.min_corner, bounds.max_corner
    return [_round(high.x - low.x), _round(high.y - low.y), _round(high.z - low.z)]


def _volume(mesh: Any) -> tuple[float | None, str | None]:
    """The volume in cm3, or a reason. The rule: unit mm, meaningful volume, and a volume that is not None."""
    try:
        measured = measure_mesh(mesh)
    except Exception:  # noqa: BLE001 - a part that cannot be measured still gets drawn
        return None, VOLUME_PROBLEM
    if str(measured.unit) == "mm" and measured.volume_is_meaningful and measured.absolute_volume is not None:
        return measured.absolute_volume / 1000, None
    return None, VOLUME_PROBLEM


def build_document(design_path: str) -> dict[str, Any]:
    """Build the design at ``design_path`` and return the ``studio-build-1`` document."""
    document: dict[str, Any] = {
        "format": BUILD_FORMAT,
        "parts": [],
        "components": [],
        "not_built": [],
        "problems": [],
        "triangles": 0,
    }
    try:
        design = load_design(design_path)
    except DesignError as error:
        document["problems"] = [problem.text for problem in error.problems]
        return document
    result = build_design(design)
    names = [part.name for part in design.parts]
    total = 0
    for name, mesh in result.parts.items():
        vertices, triangles = _mesh_arrays(mesh)
        volume, volume_problem = _volume(mesh)
        document["parts"].append(
            {
                "name": name,
                "vertices": vertices,
                "triangles": triangles,
                "size": _size(mesh),
                "volume_cm3": volume,
                "volume_problem": volume_problem,
            }
        )
        total += len(triangles) // 3
    for name, mesh in result.components.items():
        vertices, triangles = _mesh_arrays(mesh)
        document["components"].append({"name": name, "vertices": vertices, "triangles": triangles})
        total += len(triangles) // 3
    not_built: dict[str, list[str]] = {}
    for problem in result.problems:
        match = _PART_PATH.match(problem.path)
        index = int(match.group(1)) if match else -1
        if 0 <= index < len(names):
            not_built.setdefault(names[index], []).append(problem.text)
        else:
            document["problems"].append(problem.text)
    document["not_built"] = [{"name": name, "text": " ".join(texts)} for name, texts in not_built.items()]
    document["triangles"] = total
    return document


def engine_design() -> dict[str, Any]:
    """The built-in design: a 10 x 10 x 5 mm box with a 4 mm hole through it."""
    return {
        "name": "engine_check",
        "parts": [
            {
                "name": "plate",
                "features": [
                    {"block": "box", "size": [10, 10, 5], "at": [0, 0, 0]},
                    {"block": "hole", "diameter": 4, "depth": 7, "at": [0, 0, -1]},
                ],
            }
        ],
    }


def engine_check() -> dict[str, Any]:
    """Build the built-in design with ``build_design(mapping)`` and return the ``studio-engine-1`` document."""
    try:
        result = build_design(engine_design())
        ok = not result.problems and "plate" in result.parts
    except Exception:  # noqa: BLE001 - any failure means the engine does not work
        ok = False
    return {"format": ENGINE_FORMAT, "ok": ok, "text": ENGINE_OK_TEXT if ok else ENGINE_FAILED_TEXT}


def _print(document: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(document, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mold & Magic build worker")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--design", help="a design file (a history copy)")
    group.add_argument("--engine-check", action="store_true")
    args = parser.parse_args(argv)
    if args.engine_check:
        document = engine_check()
        _print(document)
        return 0 if document["ok"] else 1
    _print(build_document(args.design))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
