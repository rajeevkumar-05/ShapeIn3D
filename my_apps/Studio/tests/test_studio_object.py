"""Properties 12 and 13 of the design: applicability and findings outside the panel.

Properties 9, 10 and 11 are in ``test_studio_report.py`` (Property 9 uses the ``report.txt`` that the public check
command writes). No private SDK name is imported here.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import studio_build_worker as worker
from hypothesis import given
from hypothesis import strategies as st
from studio_builds import (
    COMPONENT_COLOUR,
    BuildManager,
    PART_COLOURS,
    build_payload,
    format_size,
    format_volume,
    parse_worker_output,
)
from studio_harness import Env, running, write_pack
from studio_report import (
    WORDING,
    DesignFacts,
    ParsedFinding,
    ParsedReport,
    build_marks,
    non_panel_findings,
    parse_report,
    rule_applies,
    rule_names,
    status_findings,
)

NON_PANEL = ("build", "design", "export")
FACTS = st.builds(DesignFacts, st.booleans(), st.booleans(), st.booleans(), st.booleans(), st.booleans())
ANY_RULE = st.one_of(
    st.sampled_from(rule_names() + NON_PANEL),
    st.from_regex(r"[a-z][a-z0-9_]{0,12}", fullmatch=True),
)
MESSAGES = st.from_regex(r"[a-z][a-z ]{0,30}[a-z]", fullmatch=True)
FINDINGS = st.builds(ParsedFinding, ANY_RULE, MESSAGES)


def _report(items: list[ParsedFinding]) -> ParsedReport:
    text = "\n".join([f"FAILS: {len(items)} findings", *(f.line() for f in items)]) + "\n"
    parsed = parse_report(text)
    assert isinstance(parsed, ParsedReport)
    return parsed


@given(FACTS)
def test_applicability_matches_the_wording_table(facts: DesignFacts) -> None:
    """**Property 12: Applicability matches the Wording table** **Validates: Requirements 6.5**"""
    table = {
        "fits_bed": facts.has_printer,
        "hole_edge": facts.has_hole_or_slot,
        "no_collision": facts.has_component,
        "joins": facts.has_join,
        "strength": facts.has_arm,
    }
    passing = parse_report("PASSES EVERY CHECK")
    assert isinstance(passing, ParsedReport)
    for mark in build_marks(passing, facts):
        applies = table.get(mark.rule, True)
        assert rule_applies(mark.rule, facts) is applies
        assert mark.state == ("tick" if applies else "dash")
        if not applies:
            assert mark.reason == WORDING[mark.rule].dash_reason != ""


@given(FACTS, st.lists(FINDINGS, min_size=1, max_size=5))
def test_a_finding_makes_a_cross_even_when_the_rule_does_not_apply(facts: DesignFacts, items: list[ParsedFinding]) -> None:
    """**Property 12** (a finding outranks applicability) **Validates: Requirements 6.5**"""
    marks = {m.rule: m for m in build_marks(_report(items), facts)}
    for name, mark in marks.items():
        has_finding = any(f.rule == name for f in items)
        assert (mark.state == "cross") == has_finding


@given(st.lists(FINDINGS, max_size=6), FACTS)
def test_non_panel_findings_go_under_the_status_line_only(items: list[ParsedFinding], facts: DesignFacts) -> None:
    """**Property 13: Non-panel findings go under the status line only** **Validates: Requirements 6.10**"""
    if not items:
        return
    parsed = _report(items)
    panel = set(rule_names()) - set(NON_PANEL)
    outside = non_panel_findings(parsed)
    assert [f.rule for f in outside] == [f.rule for f in parsed.findings if f.rule not in panel]
    marks = build_marks(parsed, facts)
    assert {m.rule for m in marks} <= set(rule_names())
    shown = {m.rule for m in marks if m.state == "cross"}
    assert shown == {f.rule for f in parsed.findings if f.rule in panel}
    status = status_findings(parsed)
    assert [s.text for s in status] == [f.text for f in parsed.findings]
    assert all(s.in_panel == (s.rule in panel) for s in status)
    assert not any(s.text.startswith(f"{s.rule}: ") for s in status)


# --- Properties 14 and 15: the build payload ---------------------------------------------------------------------------

COORD = st.floats(min_value=-500, max_value=500, allow_nan=False, allow_infinity=False).map(lambda x: round(x, 4))
NAMES = st.from_regex(r"[a-z][a-z0-9_]{0,8}", fullmatch=True)


@st.composite
def meshes(draw: st.DrawFn, name: str) -> dict[str, Any]:
    count = draw(st.integers(min_value=3, max_value=12))
    vertices = [draw(COORD) for _ in range(count * 3)]
    triangles = draw(st.lists(st.integers(min_value=0, max_value=count - 1), min_size=0, max_size=30).map(
        lambda items: items[: len(items) // 3 * 3]
    ))
    return {"name": name, "vertices": vertices, "triangles": triangles}


def _span(vertex_lists: list[list[float]]) -> list[float]:
    flat = [v for vertices in vertex_lists for v in (vertices[i : i + 3] for i in range(0, len(vertices), 3))]
    return [max(p[a] for p in flat) - min(p[a] for p in flat) for a in range(3)]


@st.composite
def documents(draw: st.DrawFn) -> dict[str, Any]:
    names = draw(st.lists(NAMES, min_size=0, max_size=10, unique=True))
    parts = []
    for name in names:
        mesh = draw(meshes(name))
        mesh["size"] = [round(v, 4) for v in _span([mesh["vertices"]])]
        mesh["volume_cm3"] = draw(st.one_of(st.none(), st.floats(min_value=0, max_value=500, allow_nan=False).map(lambda x: round(x, 4))))
        mesh["volume_problem"] = None if mesh["volume_cm3"] is not None else worker.VOLUME_PROBLEM
        parts.append(mesh)
    component_names = draw(st.lists(NAMES, min_size=0, max_size=3, unique=True))
    return {
        "format": "studio-build-1",
        "parts": parts,
        "components": [draw(meshes(name)) for name in component_names],
        "not_built": [{"name": n, "text": f"{n} has a problem"} for n in draw(st.lists(NAMES, max_size=3, unique=True))],
        "problems": draw(st.lists(st.text(max_size=20), max_size=2)),
        "triangles": 0,
    }


@given(documents())
def test_size_and_volume_are_formatted_from_the_meshes(document: dict[str, Any]) -> None:
    """**Property 14: Size and volume are formatted from the meshes** **Validates: Requirements 5.4, 5.5**"""
    payload = build_payload(parse_worker_output(json.dumps(document).encode()))
    parts = document["parts"]
    if not parts:
        assert payload["size"]["text"] is None and payload["volume"]["total"] is None
        return
    assert payload["size"]["text"] == format_size(_span([p["vertices"] for p in parts]))
    if len(parts) > 1:
        assert payload["size"]["parts"] == [{"name": p["name"], "text": format_size(p["size"])} for p in parts]
    else:
        assert payload["size"]["parts"] == []
    shown = {item["name"]: item["text"] for item in payload["volume"]["parts"]}
    for part in parts:
        if part["volume_cm3"] is None:
            assert shown[part["name"]] == worker.VOLUME_PROBLEM
        else:
            assert shown[part["name"]] == format_volume(part["volume_cm3"])
    volumes = [p["volume_cm3"] for p in parts]
    if all(v is not None for v in volumes):
        assert payload["volume"]["total"] == format_volume(sum(volumes))
    else:
        missing = [p["name"] for p in parts if p["volume_cm3"] is None]
        assert payload["volume"]["totalCm3"] is None
        assert all(f'"{name}"' in payload["volume"]["total"] for name in missing)


def test_size_and_volume_of_a_real_build(tmp_path: Path) -> None:
    """One example with a real ``build_design`` result: a 20 x 10 x 5 mm box is 1.0 cm3."""
    design = {"name": "b", "parts": [{"name": "body", "features": [{"block": "box", "size": [20, 10, 5], "at": [0, 0, 0]}]}]}
    path = tmp_path / "v0001.json"
    path.write_text(json.dumps(design), encoding="utf-8")
    payload = build_payload(parse_worker_output(json.dumps(worker.build_document(str(path))).encode()))
    assert payload["size"]["text"] == "20.0 x 10.0 x 5.0 mm"
    assert payload["volume"]["parts"] == [{"name": "body", "text": "1.0 cm\u00b3"}]
    assert payload["volume"]["total"] == "1.0 cm\u00b3"


@given(documents(), st.booleans())
def test_the_mesh_payload_matches_the_built_meshes(document: dict[str, Any], use_names: bool) -> None:
    """**Property 15: The mesh payload matches the built meshes** **Validates: Requirements 4.5, 4.8**"""
    design_order = [p["name"] for p in document["parts"]][::-1] if use_names else None
    payload = build_payload(parse_worker_output(json.dumps(document).encode()), design_order)
    assert [p["name"] for p in payload["parts"]] == [p["name"] for p in document["parts"]]
    assert [c["name"] for c in payload["components"]] == [c["name"] for c in document["components"]]
    for built, item in zip(document["parts"], payload["parts"], strict=True):
        position = design_order.index(built["name"]) if design_order else document["parts"].index(built)
        assert item["colour"] == PART_COLOURS[position % len(PART_COLOURS)]
    for item in payload["parts"] + payload["components"]:
        assert len(item["vertices"]) % 3 == 0 and len(item["triangles"]) % 3 == 0
        assert all(0 <= i < len(item["vertices"]) // 3 for i in item["triangles"])
    assert all(c["colour"] == COMPONENT_COLOUR and c["opacity"] == 0.3 for c in payload["components"])
    assert payload["notBuilt"] == document["not_built"]
    assert payload["triangles"] == sum(len(m["triangles"]) // 3 for m in document["parts"] + document["components"])


def test_colours_repeat_after_the_eighth_part() -> None:
    parts = [{"name": f"p{i}", "vertices": [0.0, 0.0, 0.0] * 3, "triangles": [0, 1, 2], "size": [0, 0, 0],
              "volume_cm3": None, "volume_problem": "x"} for i in range(10)]
    document = {"format": "studio-build-1", "parts": parts, "components": [], "not_built": [], "problems": [], "triangles": 10}
    payload = build_payload(parse_worker_output(json.dumps(document).encode()))
    assert payload["parts"][8]["colour"] == PART_COLOURS[0] and payload["parts"][9]["colour"] == PART_COLOURS[1]


# --- Examples of Requirement 22.4: a tiny passing and a tiny failing design, through the real worker and check -------

PRINTER = {"bed": [220, 220, 250], "nozzle": 0.4}


def _box_design(height: float) -> bytes:
    design = {
        "name": "tiny",
        "printer": PRINTER,
        "parts": [{"name": "body", "features": [{"block": "box", "size": [20, 20, height], "at": [0, 0, 0]}]}],
    }
    return (json.dumps(design) + "\n").encode("utf-8")


def _wait(condition: Any, seconds: float, what: str) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.2)


@pytest.fixture(scope="module")
def checked(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Env]:
    """A real server with the real worker and the real Check_Command, run once for each of the two designs."""
    root = tmp_path_factory.mktemp("object") / "repo"
    write_pack(root, "OB1_passing", design=_box_design(5), report=None)
    write_pack(root, "OB2_failing", design=_box_design(0.5), report=None)
    from studio_app import _default_loader

    with running(root, loader=_default_loader, real_checker=True, builds=BuildManager()) as env:
        for pack in ("OB1_passing", "OB2_failing"):
            status, body, _ = env.ask("POST", f"/api/packs/{pack}/check", {})
            assert status == 202 and body == {"checking": True}
            _wait(lambda pack=pack: not env.app.checker.is_running(pack), 300, f"the check of {pack}")  # type: ignore[misc]
        env.app.watcher.look_once()
        env.app.watcher.look_once()
        yield env


def _view_when_built(env: Env, pack: str) -> dict[str, Any]:
    holder: dict[str, Any] = {}

    def built() -> bool:
        holder["view"] = env.ask("GET", f"/api/packs/{pack}")[1]
        return bool(holder["view"]["build"]["state"] != "building")

    _wait(built, 120, f"the build of {pack}")
    return holder["view"]


def test_a_tiny_passing_design_through_the_real_check_and_worker(checked: Env) -> None:
    """**Validates: Requirements 22.4, 7.6**"""
    view = _view_when_built(checked, "OB1_passing")
    assert view["state"] == "passes" and view["gate"]["holds"] is True and view["findings"] == []
    marks = {m["rule"]: m for m in view["checks"]}
    assert len(marks) == 9
    for rule in ("sound_mesh", "fits_bed", "flat_base", "overhang", "min_wall"):
        assert marks[rule]["mark"] == "tick", rule
    for rule in ("hole_edge", "no_collision", "joins", "strength"):
        assert marks[rule]["mark"] == "dash" and marks[rule]["reason"].startswith("Not needed here"), rule
    build = view["build"]
    assert build["state"] == "ready" and build["size"] == "20.0 x 20.0 x 5.0 mm"
    assert build["totalVolume"] is not None and build["totalVolume"].startswith("2.0")
    sha = view["version"]["sha256"]
    status, meshes, _ = checked.ask("GET", f"/api/packs/OB1_passing/meshes/{sha}")
    assert status == 200 and meshes["parts"][0]["name"] == "body"
    assert len(meshes["parts"][0]["vertices"]) >= 24 and len(meshes["parts"][0]["triangles"]) >= 36
    assert checked.ask("GET", "/api/packs/OB1_passing/part.stl")[0] == 200


def test_a_tiny_failing_design_through_the_real_check_and_worker(checked: Env) -> None:
    """**Validates: Requirements 22.4, 7.6**"""
    view = _view_when_built(checked, "OB2_failing")
    assert view["state"] == "fails" and view["gate"]["holds"] is False
    assert [f["rule"] for f in view["findings"]] == ["min_wall"]
    marks = {m["rule"]: m for m in view["checks"]}
    assert marks["min_wall"]["mark"] == "cross" and marks["flat_base"]["mark"] == "tick"
    assert marks["hole_edge"]["mark"] == "dash" and marks["hole_edge"]["reason"].startswith("Not needed here")
    assert view["build"]["state"] == "ready" and view["build"]["size"] == "20.0 x 20.0 x 0.5 mm"
    status, body, _ = checked.ask("GET", "/api/packs/OB2_failing/part.stl")
    assert status == 409 and body["error"]["code"] == "not_ready"
