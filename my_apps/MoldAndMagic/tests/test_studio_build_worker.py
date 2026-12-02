"""Offline tests for the build worker (in-process; real build_design)."""

from __future__ import annotations

import json
from pathlib import Path

import studio_build_worker as worker


def _write(tmp_path: Path, design: dict) -> str:
    path = tmp_path / "v0001.json"
    path.write_text(json.dumps(design), encoding="utf-8")
    return str(path)


def test_engine_check_works() -> None:
    assert worker.engine_check() == {"format": "studio-engine-1", "ok": True, "text": "The design engine works."}


def test_build_document_for_a_box(tmp_path: Path) -> None:
    design = {"name": "b", "parts": [{"name": "body", "features": [{"block": "box", "size": [20, 10, 5], "at": [0, 0, 0]}]}]}
    doc = worker.build_document(_write(tmp_path, design))
    assert doc["format"] == "studio-build-1"
    part = doc["parts"][0]
    assert part["name"] == "body" and part["size"] == [20.0, 10.0, 5.0]
    assert abs(part["volume_cm3"] - 1.0) < 1e-6 and part["volume_problem"] is None
    assert len(part["vertices"]) % 3 == 0 and len(part["triangles"]) % 3 == 0
    assert doc["triangles"] == len(part["triangles"]) // 3
    assert doc["not_built"] == [] and doc["problems"] == []
    json.dumps(doc, allow_nan=False)


def test_part_not_built_is_named(tmp_path: Path) -> None:
    design = {"name": "d", "parts": [{"name": "plate", "features": [
        {"block": "box", "size": [10, 10, 5], "at": [0, 0, 0]},
        {"block": "hole", "diameter": 3, "depth": 2, "at": [50, 50, 0]},
    ]}]}
    doc = worker.build_document(_write(tmp_path, design))
    assert doc["parts"] == []
    assert [item["name"] for item in doc["not_built"]] == ["plate"]
    assert doc["not_built"][0]["text"]


def test_invalid_design_lists_problems(tmp_path: Path) -> None:
    doc = worker.build_document(_write(tmp_path, {"name": "x", "parts": [{"name": "p", "features": [{"block": "sphere"}]}]}))
    assert doc["parts"] == [] and len(doc["problems"]) >= 1
