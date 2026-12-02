"""Offline tests for the build worker (in-process; real ``build_design``)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import workshop_build_worker as worker
from workshop_builds import build_payload, parse_worker_output

BOX = {"block": "box", "size": [20, 10, 5], "at": [0, 0, 0]}
BAD_HOLE = {"block": "hole", "diameter": 3, "depth": 2, "at": [50, 50, 0]}


def _write(tmp_path: Path, design: dict) -> str:
    path = tmp_path / "v0001.json"
    path.write_text(json.dumps(design), encoding="utf-8")
    return str(path)


def test_build_document_for_a_box(tmp_path: Path) -> None:
    design = {"name": "b", "parts": [{"name": "body", "features": [BOX]}]}
    doc = worker.build_document(_write(tmp_path, design))
    assert doc["format"] == "workshop-build-1"
    part = doc["parts"][0]
    assert part["name"] == "body" and part["size"] == [20.0, 10.0, 5.0]
    assert abs(part["volume_cm3"] - 1.0) < 1e-6 and part["volume_problem"] is None
    assert len(part["vertices"]) % 3 == 0 and len(part["triangles"]) % 3 == 0
    assert doc["triangles"] == len(part["triangles"]) // 3
    assert doc["not_built"] == [] and doc["problems"] == []
    assert abs(doc["volume_cm3_total"] - 1.0) < 1e-6 and doc["volume_missing_part"] is None
    json.dumps(doc, allow_nan=False)


def test_the_total_volume_is_the_sum_of_every_part(tmp_path: Path) -> None:
    other = {"block": "box", "size": [10, 10, 10], "at": [0, 0, 0]}
    design = {"name": "two", "parts": [{"name": "a", "features": [BOX]}, {"name": "b", "features": [other]}]}
    doc = worker.build_document(_write(tmp_path, design))
    volumes = [part["volume_cm3"] for part in doc["parts"]]
    assert volumes == pytest.approx([1.0, 1.0])
    assert doc["volume_cm3_total"] == pytest.approx(2.0)
    assert doc["volume_missing_part"] is None
    payload = build_payload(parse_worker_output(json.dumps(doc).encode()), ["a", "b"])
    assert payload["volume"]["totalCm3"] == pytest.approx(2.0)


def test_a_part_that_is_not_built_is_named_and_gives_no_total(tmp_path: Path) -> None:
    design = {
        "name": "d",
        "parts": [
            {"name": "good", "features": [BOX]},
            {"name": "plate", "features": [{"block": "box", "size": [10, 10, 5], "at": [0, 0, 0]}, BAD_HOLE]},
        ],
    }
    doc = worker.build_document(_write(tmp_path, design))
    assert [part["name"] for part in doc["parts"]] == ["good"]
    assert [item["name"] for item in doc["not_built"]] == ["plate"]
    assert doc["not_built"][0]["text"]
    assert doc["volume_cm3_total"] is None
    assert doc["volume_missing_part"] == "plate"


def test_part_not_built_is_named(tmp_path: Path) -> None:
    design = {"name": "d", "parts": [{"name": "plate", "features": [{"block": "box", "size": [10, 10, 5], "at": [0, 0, 0]}, BAD_HOLE]}]}
    doc = worker.build_document(_write(tmp_path, design))
    assert doc["parts"] == []
    assert [item["name"] for item in doc["not_built"]] == ["plate"]
    assert doc["volume_cm3_total"] is None and doc["volume_missing_part"] == "plate"


def test_invalid_design_lists_problems(tmp_path: Path) -> None:
    doc = worker.build_document(_write(tmp_path, {"name": "x", "parts": [{"name": "p", "features": [{"block": "sphere"}]}]}))
    assert doc["parts"] == [] and len(doc["problems"]) >= 1
    assert doc["volume_cm3_total"] is None and doc["volume_missing_part"] is None


def test_volume_total_follows_the_design_order() -> None:
    assert worker.volume_total(["a", "b"], {"a": 1.5, "b": 2.0}) == (3.5, None)
    assert worker.volume_total(["a", "b", "c"], {"a": 1.0, "b": None, "c": None}) == (None, "b")
    assert worker.volume_total(["a", "b"], {"b": 1.0}) == (None, "a")  # not built: no entry
    assert worker.volume_total([], {}) == (None, None)


def test_main_prints_one_json_document(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    design = {"name": "b", "parts": [{"name": "body", "features": [BOX]}]}
    assert worker.main(["--design", _write(tmp_path, design)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1
    assert parse_worker_output(lines[0].encode())["format"] == "workshop-build-1"


def test_there_is_no_engine_check_mode() -> None:
    assert not hasattr(worker, "engine_check")
    with pytest.raises(SystemExit):
        worker.main(["--engine-check"])
