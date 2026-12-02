"""Build worker: builds one design file and prints one JSON document on standard output.

Run as ``python workshop_build_worker.py --design <file>``; it prints one ``workshop-build-1`` document.

Besides each part's volume the document holds ``volume_cm3_total`` for the Cost_Estimate: the sum when every part of
the design has a meaningful volume, otherwise ``null`` together with ``volume_missing_part``, the first part (in the
design's order) that has none.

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

BUILD_FORMAT = "workshop-build-1"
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


def volume_total(names: list[str], volumes: dict[str, float | None]) -> tuple[float | None, str | None]:
    """``(volume_cm3_total, volume_missing_part)`` for the parts ``names`` (the design's order).

    A part that was not built, or has no meaningful volume, has ``None`` in ``volumes`` (or no entry). With no parts
    there is nothing to add up: the total is ``None`` and no part is named.
    """
    if not names:
        return None, None
    total = 0.0
    for name in names:
        volume = volumes.get(name)
        if volume is None:
            return None, name
        total += volume
    return total, None


def build_document(design_path: str) -> dict[str, Any]:
    """Build the design at ``design_path`` and return the ``workshop-build-1`` document."""
    document: dict[str, Any] = {
        "format": BUILD_FORMAT,
        "parts": [],
        "components": [],
        "not_built": [],
        "problems": [],
        "triangles": 0,
        "volume_cm3_total": None,
        "volume_missing_part": None,
    }
    try:
        design = load_design(design_path)
    except DesignError as error:
        document["problems"] = [problem.text for problem in error.problems]
        return document
    result = build_design(design)
    names = [part.name for part in design.parts]
    total = 0
    volumes: dict[str, float | None] = {}
    for name, mesh in result.parts.items():
        vertices, triangles = _mesh_arrays(mesh)
        volume, volume_problem = _volume(mesh)
        volumes[name] = volume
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
    document["volume_cm3_total"], document["volume_missing_part"] = volume_total(names, volumes)
    return document


def _print(document: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(document, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BenchKeeper build worker")
    parser.add_argument("--design", required=True, help="a design file (a history copy)")
    args = parser.parse_args(argv)
    _print(build_document(args.design))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
