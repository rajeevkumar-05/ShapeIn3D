"""Build around my parts: the parts library, placement, openings, posts, the sphere's joins and fit, the example pack,
the routes, and the boundaries (no BenchKeeper, the SDK folder unchanged). All offline, no API key."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import studio_body as body
from conftest import REPO_ROOT
from studio_app import StudioApp
from studio_parts_library import LIBRARY_FILE, Library, LibraryError, library_or_error, load_library, match_description, parse_library
from studio_parts_routes import PartsRoutes, blocked_reason, merge_marks, pack_parts_inside
from studio_server import ApiRequest

STUDIO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO_ROOT / "packs" / "OB3_jack_o_lantern_robot_car"
CAR = [("n20_motor", 2), ("holder_2x18650", 1), ("esp32_devkitc", 1), ("slide_switch", 1)]
MIXES = [
    ("box", CAR),
    ("box", [("rpi4b", 1), ("lcd35_pi", 1)]),
    ("box", [("arduino_nano", 1), ("rpizero2w", 1), ("cell_18650", 2)]),
    ("box", [("arduino_uno", 1), ("oled_096", 1), ("usbc_charger", 1), ("sg90", 2), ("tt_motor", 1)]),
    ("cylinder", [("esp32_devkitc", 1), ("lipo_1s_1000", 1)]),
    ("cylinder", [("rpizero2w", 1), ("usbc_charger", 1), ("slide_switch", 1)]),
]
REQUIRED_PARTS = {
    "rpi4b", "rpizero2w", "arduino_uno", "arduino_nano", "esp32_devkitc", "cell_18650", "holder_2x18650",
    "lipo_1s_1000", "n20_motor", "tt_motor", "sg90", "lcd35_pi", "oled_096", "slide_switch", "usbc_charger",
}


@pytest.fixture(scope="module")
def library() -> Library:
    return load_library()


def plan_for(library: Library, kind: str, parts: list[tuple[str, int]], **extra: Any) -> body.Plan:
    spec = body.parse_spec({"name": "t", "body": kind, "parts": [{"id": i, "count": c} for i, c in parts], **extra}, library)
    return body.plan_body(spec, {"bed": [180, 180, 180], "nozzle": 0.4})


def features(plan: body.Plan, part: str) -> list[dict[str, Any]]:
    return next(p["features"] for p in plan.design["parts"] if p["name"] == part)


# --- 1. The library file ---------------------------------------------------------------------------------------------


def test_the_library_holds_every_listed_part_with_all_its_fields(library: Library) -> None:
    assert REQUIRED_PARTS <= set(library.parts)
    for part in library.parts.values():
        assert all(v > 0 for v in part.box), part.id
        assert part.clearance >= 0 and part.wire_exit and part.source, part.id
        for port in part.ports:
            assert port.side in ("-x", "+x", "-y", "+y", "top", "bottom") and min(port.size) > 0, part.id
        if part.holes:
            assert part.hole_diameter and part.hole_diameter > 0


def test_the_library_sizes_match_the_published_drawings(library: Library) -> None:
    pi = library.parts["rpi4b"]
    assert pi.holes == ((3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5)) and pi.hole_diameter == 2.7
    assert library.parts["rpizero2w"].box[:2] == (65.0, 30.0)
    assert library.parts["arduino_nano"].box[:2] == (45.0, 18.0)
    assert library.parts["n20_motor"].shaft is not None and library.parts["n20_motor"].shaft.diameter == 3.0


def _entry(**change: Any) -> dict[str, Any]:
    raw = json.loads(LIBRARY_FILE.read_text(encoding="utf-8"))
    entry = dict(next(p for p in raw["parts"] if p["id"] == "n20_motor"))
    entry.update(change)
    return {"format": 1, "parts": [entry]}


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"box": [26, -1, 10]}, '"n20_motor".box[1]: must be more than 0 mm'),
        ({"box": [26, 12]}, '"n20_motor".box: needs 3 numbers'),
        ({"wire_exit": "up"}, '"n20_motor".wire_exit: must be one of'),
        ({"clearance": "1"}, '"n20_motor".clearance: must be a number'),
        ({"ports": [{"name": "x", "side": "left", "at": [1, 1], "size": [1, 1]}]}, ".ports[0].side"),
        ({"holes": {"diameter": 2, "at": [[100, 1]]}}, "must lie inside the part's outline"),
        ({"source": ""}, '"n20_motor".source: must be some text'),
    ],
)
def test_a_bad_entry_gives_a_clear_error(change: dict[str, Any], words: str) -> None:
    with pytest.raises(LibraryError) as caught:
        parse_library(_entry(**change))
    assert any(words in problem for problem in caught.value.problems), caught.value.problems


def test_a_broken_or_missing_file_gives_text_not_a_crash(tmp_path: Path) -> None:
    (tmp_path / "bad.json").write_text("{not json", encoding="utf-8")
    for path in (tmp_path / "bad.json", tmp_path / "missing.json"):
        found, text = library_or_error(path)
        assert found is None and text and "Parts inside is off" in text
    routes = PartsRoutes(lambda: None, tmp_path / "bad.json")
    answer = routes(ApiRequest("GET", ("api", "parts", "library"), {}, None, None, None, None))  # type: ignore[arg-type]
    assert answer.status == 200 and answer.body["problem"] and answer.body["parts"] == []  # type: ignore[index]


def test_the_app_starts_with_the_library_read_and_checked(tmp_path: Path) -> None:
    from studio_paths import StudioPaths

    app = StudioApp(StudioPaths.discover())
    assert app.parts.library is not None and app.parts.problem is None


# --- 2. Describing parts ---------------------------------------------------------------------------------------------


def test_a_description_maps_to_library_parts_and_names_the_unknown(library: Library) -> None:
    found, unknown = match_description("a Pi 4B with a 3.5-inch LCD on top, two N20 motors and a flux capacitor", library)
    assert [(p.id, n) for p, n in found] == [("rpi4b", 1), ("lcd35_pi", 1), ("n20_motor", 2)]
    assert unknown == ["a flux capacitor"]
    found, _ = match_description("2x18650 holder, 2 x esp32", library)
    assert [(p.id, n) for p, n in found] == [("holder_2x18650", 1), ("esp32_devkitc", 2)]


def test_a_custom_part_with_sizes_by_hand_is_accepted(library: Library) -> None:
    custom = {"id": "my_sensor", "name": "My sensor", "kind": "other", "box": [20, 15, 8], "holes": None, "ports": [],
              "clearance": 0.5, "wire_exit": "+x", "warm": False, "mount": "floor", "source": "measured with calipers"}
    spec = body.parse_spec({"name": "t", "body": "box", "parts": [{"custom": custom}]}, library)
    assert body.plan_body(spec).ok
    with pytest.raises(body.SpecError) as caught:
        body.parse_spec({"name": "t", "parts": [{"id": "flux_capacitor"}]}, library)
    assert "not in the parts library" in str(caught.value)


# --- 3. Placement, openings and posts -------------------------------------------------------------------------------


@pytest.mark.parametrize(("kind", "parts"), MIXES, ids=lambda v: v if isinstance(v, str) else "+".join(i for i, _ in v))
def test_parts_are_placed_without_overlaps_inside_the_body(library: Library, kind: str, parts: list[tuple[str, int]]) -> None:
    plan = plan_for(library, kind, parts)
    assert plan.ok, plan.findings
    assert len(plan.placed) == sum(n for _, n in parts)
    shell = features(plan, "base")[0]
    flat = [p for p in plan.placed if not p.where.startswith("on top of")]
    for i, a in enumerate(flat):
        ka = a.keep_box
        if shell["block"] == "shell":
            half_x, half_y = shell["size"][0] / 2 - shell["wall"], shell["size"][1] / 2 - shell["wall"]
            assert -half_x - 1e-6 <= ka[0] and ka[3] <= half_x + 1e-6 and -half_y - 1e-6 <= ka[1] and ka[4] <= half_y + 1e-6, a.name
        else:
            radius = (shell["diameter"] / 2) - plan.settings.wall
            assert all(math.hypot(x, y) <= radius + 1e-6 for x in (ka[0], ka[3]) for y in (ka[1], ka[4])), a.name
        for b in flat[i + 1 :]:
            kb = b.keep_box
            assert not all(ka[k] < kb[k + 3] - 1e-6 and kb[k] < ka[k + 3] - 1e-6 for k in range(3)), (a.name, b.name)


def _covers(cut: dict[str, Any], point: tuple[float, float, float]) -> bool:
    x, y, z = point
    if cut["block"] == "cutout":
        sx, sy, sz = cut["size"]
        ax, ay, az = cut["at"]
        return abs(x - ax) <= sx / 2 + 1e-6 and abs(y - ay) <= sy / 2 + 1e-6 and az - 1e-6 <= z <= az + sz + 1e-6
    if cut["block"] == "hole" and cut.get("axis") in ("x", "y"):
        ax, ay, az = cut["at"]
        along, across = (y - ay, x - ax) if cut["axis"] == "y" else (x - ax, y - ay)
        return -1e-6 <= along <= cut["depth"] + 1e-6 and math.hypot(across, z - az) <= cut["diameter"] / 2 + 1e-6
    return False


@pytest.mark.parametrize(("kind", "parts"), MIXES, ids=lambda v: v if isinstance(v, str) else "+".join(i for i, _ in v))
def test_every_port_has_an_opening_in_the_body(library: Library, kind: str, parts: list[tuple[str, int]]) -> None:
    plan = plan_for(library, kind, parts)
    cuts = features(plan, "base") + features(plan, "lid")
    for p in plan.placed:
        for port in p.part.ports:
            if port.side == "bottom":
                continue
            opening = next(o for o in plan.openings if o.instance == p.name and o.port == port.name)
            if port.side == "top":
                x, y = p.point(*port.at)
                assert any(_covers(c, (x, y, opening.centre[2])) for c in features(plan, "lid")), (p.name, port.name)
                continue
            x, y, z = body._port_face(p, port.side, port.at)
            # A cut covers the middle of the wall straight out from the port's centre.
            assert any(_covers(c, _on_wall(plan, p.side(port.side), x, y, z)) for c in cuts), (p.name, port.name)


def _on_wall(plan: body.Plan, side: str, x: float, y: float, z: float) -> tuple[float, float, float]:
    """The middle of the wall straight out from (x, y) on ``side``."""
    shell = features(plan, "base")[0]
    wall = plan.settings.wall
    if shell["block"] == "shell":
        half_x, half_y = shell["size"][0] / 2 - wall / 2, shell["size"][1] / 2 - wall / 2
        return {"-y": (x, -half_y, z), "+y": (x, half_y, z), "-x": (-half_x, y, z), "+x": (half_x, y, z)}[side]
    r = shell["diameter"] / 2 - wall / 2
    if side in ("-y", "+y"):
        return (x, math.copysign(math.sqrt(r * r - x * x), 1 if side == "+y" else -1), z)
    return (math.copysign(math.sqrt(r * r - y * y), 1 if side == "+x" else -1), y, z)


@pytest.mark.parametrize(("kind", "parts"), MIXES, ids=lambda v: v if isinstance(v, str) else "+".join(i for i, _ in v))
def test_screw_posts_line_up_with_the_mounting_holes(library: Library, kind: str, parts: list[tuple[str, int]]) -> None:
    plan = plan_for(library, kind, parts)
    posts = [(f["at"][0], f["at"][1], f["at"][2] + f["height"]) for f in features(plan, "base") if f["block"] == "standoff" and f["outer"] != body.BOSS_D]
    expected = 0
    for p in plan.placed:
        if p.part.mount not in ("posts", "top") or not p.part.holes:
            continue
        for hx, hy in p.part.holes:
            x, y = p.point(hx, hy)
            expected += 1
            assert any(abs(x - u) <= 0.05 and abs(y - v) <= 0.05 and abs(top - (p.z + p.part.hole_z)) <= 0.01 for u, v, top in posts), (p.name, hx, hy)
    assert len(posts) == expected


def test_the_motor_shafts_line_up_with_their_holes(library: Library) -> None:
    plan = plan_for(library, "box", CAR)
    base = features(plan, "base")
    motors = [p for p in plan.placed if p.part.id == "n20_motor"]
    assert {p.side("+x") for p in motors} == {"-y", "+y"}
    for p in motors:
        assert p.part.shaft is not None
        x, y, z = body._port_face(p, "+x", p.part.shaft.at)
        wall_point = _on_wall(plan, p.side("+x"), x, y, z)
        hole = next(f for f in base if f["block"] == "hole" and f.get("axis") == "y" and abs(f["at"][0] - x) < 1e-3
                    and abs(f["at"][2] - z) < 1e-3 and _covers(f, wall_point))  # on the shaft's axis, through its wall
        assert hole["diameter"] >= p.part.shaft.diameter + 2 * plan.settings.fit - 1e-9


def test_the_lid_screws_and_wall_come_from_the_printer(library: Library) -> None:
    plan = plan_for(library, "box", CAR)
    assert plan.settings.wall == 2.0 and plan.settings.fit == 0.2
    coarse = body.plan_body(body.parse_spec({"name": "t", "body": "box", "parts": [{"id": "esp32_devkitc"}]}, library), {"bed": [200, 200, 200], "nozzle": 0.8})
    assert coarse.settings.wall == 3.2 and coarse.settings.fit == 0.4
    assert features(coarse, "base")[0]["wall"] == 3.2
    assert body.check_box_joins(plan, [(0, 0)], 2.0) != []  # too tight a lid hole is caught


# --- 4. Sphere -------------------------------------------------------------------------------------------------------


def test_sphere_halves_join_with_pins_and_holes_that_fit(library: Library) -> None:
    plan = plan_for(library, "sphere", [("esp32_devkitc", 1), ("lipo_1s_1000", 1)], diameter=100)
    assert plan.ok, plan.findings
    names = [p["name"] for p in plan.design["parts"]]
    assert names[:4] == ["band_top", "band_bottom", "cap_top", "cap_bottom"] and plan.batches == 7
    s = body.sphere_shape(100, plan.settings)
    band_pins = [f for f in features(plan, "band_top") if f["block"] == "cylinder"]
    cap_holes = [f for f in features(plan, "cap_top") if f["block"] == "hole"]
    assert len(band_pins) == len(cap_holes) == 3
    for f in cap_holes:
        assert f["diameter"] == pytest.approx(s.pin_d + 2 * plan.settings.fit)
    # In print pose every part stands on z = 0, and the parts sit side by side with 10 mm gaps.
    lows = [min(f["at"][2] for f in p["features"]) for p in plan.design["parts"]]
    assert lows == [0.0] * len(lows)


def test_sphere_join_check_catches_a_hole_that_does_not_fit(library: Library) -> None:
    plan = plan_for(library, "sphere", [("esp32_devkitc", 1)], diameter=100)
    for f in features(plan, "cap_top"):
        if f["block"] == "hole":
            f["diameter"] = 3.5
    found = body.check_sphere_joins(plan, body.sphere_shape(100, plan.settings), 7.6)
    assert any("do not fit" in text for _, text in found)


def test_parts_that_do_not_fit_the_sphere_fail_room_for_the_real_item_by_name(library: Library) -> None:
    plan = plan_for(library, "sphere", CAR, diameter=100)
    assert not plan.ok
    (rule, text), = [f for f in plan.findings if f[0] == "no_collision"]
    assert '"holder_2x18650"' in text and "does not fit" in text
    info = body.summary(plan)
    assert any(not row["fits"] and row["part"] == "holder_2x18650" for row in info["rows"])
    marks = [{"rule": "no_collision", "title": "Room for the real item", "mark": "dash", "reason": "", "details": []}]
    merged = merge_marks(marks, info)
    assert merged[0]["mark"] == "cross" and "holder_2x18650" in merged[0]["reason"]
    assert blocked_reason(info) is not None


# --- 4b. Fits your printer, stacking, plain words ---------------------------------------------------------------------


def test_a_part_too_big_for_the_bed_is_a_fits_bed_finding_naming_it_and_its_size(library: Library) -> None:
    spec = body.parse_spec({"name": "t", "body": "sphere", "diameter": 400, "parts": [{"id": "esp32_devkitc"}]}, library)
    plan = body.plan_body(spec, {"bed": [200, 200, 200], "nozzle": 0.4})
    assert not plan.ok
    bed = [text for rule, text in plan.findings if rule == "fits_bed"]
    # The band's widest step is a little under the 400 mm ball: the outside is stepped.
    assert any(text.startswith('"band_top" is 399.6 x 399.6 x ') and "200 x 200 x 200 mm bed" in text for text in bed), bed
    assert not any('"dowel_1"' in text for text in bed), "a small part that fits is not named"
    assert body.plan_body(spec, {"bed": [500, 500, 500], "nozzle": 0.4}).ok
    marks = [{"rule": "fits_bed", "title": "Fits your printer", "mark": "tick", "reason": "", "details": []}]
    assert merge_marks(marks, body.summary(plan))[0]["mark"] == "cross"


def test_check_the_fit_uses_the_saved_printer_for_the_bed() -> None:
    small = PartsRoutes(lambda: {"bed": [200, 200, 200], "nozzle": 0.4})
    big = PartsRoutes(lambda: {"bed": [500, 500, 500], "nozzle": 0.4})
    ask = {"body": "sphere", "diameter": 400, "parts": [{"id": "esp32_devkitc"}]}
    planned = _ask(small, "POST", "plan", ask)
    assert planned.status == 200 and not planned.body["ok"]
    assert any(f["rule"] == "fits_bed" and '"band_top"' in f["text"] for f in planned.body["findings"])
    assert _ask(big, "POST", "plan", ask).body["ok"]


def test_the_bed_check_measures_turned_and_repeated_blocks() -> None:
    assert body.part_size([{"block": "box", "size": [10, 20, 5], "at": [0, 0, 0], "yaw": 90.0}]) == pytest.approx((20, 10, 5))
    stepped = body.part_size([{"block": "box", "size": [10, 10, 2], "at": [0, 0, 0], "repeat": {"count": 3, "step": [20, 0, 0]}}])
    assert stepped == pytest.approx((50, 10, 2))
    assert body.part_size([{"block": "hole", "diameter": 500, "depth": 5, "at": [0, 0, 0]}]) == (0, 0, 0), "cuts add nothing"


@pytest.mark.parametrize("kind", ["box", "car"])
def test_a_second_stacked_part_on_the_same_host_is_a_finding(library: Library, kind: str) -> None:
    parts = [("rpi4b", 1), ("lcd35_pi", 2)] + ([("n20_motor", 2)] if kind == "car" else [])
    plan = plan_for(library, kind, parts)
    assert not plan.ok
    text = next(text for _, text in plan.findings if "nothing to sit on" in text)
    assert text.startswith('"lcd35_pi_2" has nothing to sit on') and '"lcd35_pi_1" is already on "rpi4b"' in text
    assert [p.name for p in plan.placed if p.where.startswith("on top of")] == ["lcd35_pi_1"]


def test_each_stacked_part_on_its_own_host_fits(library: Library) -> None:
    spec = body.parse_spec({"name": "t", "body": "box", "parts": [{"id": "rpi4b", "count": 2}, {"id": "lcd35_pi", "count": 2}]}, library)
    plan = body.plan_body(spec, {"bed": [300, 300, 300], "nozzle": 0.4})
    assert plan.ok, plan.findings
    on_top = {p.name: (p.cx, p.cy) for p in plan.placed if p.where.startswith("on top of")}
    hosts = {(p.cx, p.cy) for p in plan.placed if p.part.id == "rpi4b"}
    assert len(on_top) == 2 and set(on_top.values()) == hosts


def test_a_stacked_part_without_its_host_says_what_to_add(library: Library) -> None:
    plan = plan_for(library, "box", [("lcd35_pi", 1)])
    assert ("no_collision", "The 3.5-inch Pi LCD sits on top of a Raspberry Pi: add a Raspberry Pi 4 Model B or Pi Zero 2 W.") in plan.findings


def test_the_summary_rows_use_part_names_and_plain_words(library: Library) -> None:
    rows = {row["part"]: row for row in body.summary(plan_for(library, "box", CAR + [("rpi4b", 1), ("lcd35_pi", 1)]))["rows"]}
    assert rows["n20_motor_1"]["label"] == "N20 micro gear motor 1"
    assert rows["n20_motor_1"]["where"] == "in the base, shaft through the left wall"
    assert rows["n20_motor_2"]["where"] == "in the base, shaft through the right wall"
    assert rows["lcd35_pi"]["where"] == "on top of the Raspberry Pi 4 Model B"
    for row in rows.values():
        assert not any(axis in row["where"] for axis in ("-x", "+x", "-y", "+y", "axle row")), row


# --- 5. The example ----------------------------------------------------------------------------------------------------


def test_the_example_design_is_what_its_parts_list_makes_and_passes_the_app_checks(library: Library) -> None:
    spec = body.read_spec(EXAMPLE, library)
    plan = body.plan_body(spec)
    assert plan.ok, plan.findings
    assert json.loads((EXAMPLE / "design.json").read_text(encoding="utf-8")) == json.loads(json.dumps(plan.design))
    bed = plan.design["printer"]["bed"]
    assert bed[:2] == [180, 180]
    info = pack_parts_inside(EXAMPLE, library, None)
    assert info is not None and info["ok"] and info["designMatches"] and info["batches"] == 5
    assert [p["name"] for p in plan.design["parts"]] == ["base", "lid", "skid", "wheel_left", "wheel_right"]
    # The face is cut right through the lid (from below it to above it), at the front half of the lid.
    lid = features(plan, "lid")
    plate = lid[0]
    bottom, top = plate["at"][2], plate["at"][2] + plate["size"][2]
    face = [f for f in lid if f["block"] == "cutout"]
    assert len(face) >= 20
    assert all(f["at"][2] < bottom and f["at"][2] + f["size"][2] > top and f["at"][0] > 0 for f in face)
    reach = max(abs(f["at"][1]) + f["size"][0] / math.sqrt(2) for f in face)
    assert reach >= 20 and reach <= plate["size"][1] / 2 - 4, "large, with material all around it"


# --- 5b. The car ------------------------------------------------------------------------------------------------------


def test_the_car_is_long_and_low_and_stands_on_three_points(library: Library) -> None:
    plan = plan_for(library, "car", CAR, style="jack_o_lantern")
    assert plan.ok, plan.findings
    shell = features(plan, "base")[0]
    assert shell["size"][0] > 2 * shell["size"][1] and shell["size"][0] <= 180 - 5
    skid = features(plan, "skid")[0]
    assert skid["at"][2] == -body.GROUND_CLEARANCE and skid["height"] == body.GROUND_CLEARANCE and skid["at"][0] > 0
    poses = {p["part"]: p for p in body.summary(plan)["assembled"]}
    assert set(poses) == {"wheel_left", "wheel_right"}
    for p in plan.placed:
        if p.part.id != "n20_motor":
            continue
        assert p.part.shaft is not None
        x, _, z = body._port_face(p, "+x", p.part.shaft.at)
        pose = poses["wheel_left" if p.side("+x") == "-y" else "wheel_right"]
        assert pose["to"][0] == pytest.approx(x) and pose["to"][2] == pytest.approx(z)
        assert z - body.WHEEL_D / 2 == pytest.approx(-body.GROUND_CLEARANCE), "the wheels stand level with the skid"
        assert x - body.WHEEL_D / 2 >= -shell["size"][0] / 2 + plan.settings.wall + body.WHEEL_CLEAR - 1e-6, "clear of the rear posts"


def test_each_wheel_prints_flat_with_a_d_hole_and_tread_grooves(library: Library) -> None:
    plan = plan_for(library, "car", CAR)
    wheel = features(plan, "wheel_left")
    assert min(f["at"][2] for f in wheel if f["block"] in ("tube", "cylinder")) == 0.0
    assert wheel[0]["block"] == "tube" and wheel[0]["outer"] == 42.0
    grooves = next(f for f in wheel if f["block"] == "cutout" and "repeat" in f)
    assert grooves["repeat"]["count"] >= 12
    centre = wheel[0]["at"]
    d_cuts = [f for f in wheel if f["block"] == "cutout" and "repeat" not in f]
    tops = [f["at"][1] - centre[1] + f["size"][1] / 2 for f in d_cuts]
    bottoms = [f["at"][1] - centre[1] - f["size"][1] / 2 for f in d_cuts]
    flat = body.D_ACROSS_FLAT - 1.5 + body.D_FIT
    assert max(tops) == pytest.approx(flat, abs=1e-3) and -min(bottoms) > flat, "a D: one flat side"
    for f in d_cuts:  # every cut stays inside the D's round side
        half_x, half_y = f["size"][0] / 2, f["size"][1] / 2
        cy = f["at"][1] - centre[1]
        assert math.hypot(half_x, abs(cy) + half_y) <= 1.5 + body.D_FIT + 1e-3


def test_a_wheel_is_turned_onto_its_shaft_for_the_view() -> None:
    pose = {"part": "wheel_left", "turn": 90, "from": [10.0, -60.0, 0.0], "to": [-50.0, -33.0, 13.0]}
    moved = body.posed_vertices([10.0, -60.0, 0.0, 10.0, -60.0, 8.0, 31.0, -60.0, 0.0], pose)
    assert moved == [-50.0, -33.0, 13.0, -50.0, -41.0, 13.0, -29.0, -33.0, 13.0]
    right = body.posed_vertices([0.0, 0.0, 8.0], {"turn": -90, "from": [0, 0, 0], "to": [0, 33, 13]})
    assert right == [0.0, 41.0, 13.0]


def test_the_example_passes_every_sdk_check(tmp_path: Path) -> None:
    copy = tmp_path / EXAMPLE.name
    shutil.copytree(EXAMPLE, copy, ignore=shutil.ignore_patterns("history", "report.txt", "part*.stl", "preview.html"))
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    result = subprocess.run([sys.executable, "-m", "shapein3d.parts", "check", str(copy)], capture_output=True, text=True, timeout=900, env=env, check=False)
    assert result.returncode == 0, result.stdout + result.stderr + (copy / "report.txt").read_text(encoding="utf-8")
    assert (copy / "report.txt").read_text(encoding="utf-8").splitlines()[0] == "PASSES EVERY CHECK"


def test_the_command_line_check_agrees(tmp_path: Path) -> None:
    assert body.main(["check", str(EXAMPLE)]) == 0
    assert body.main(["nonsense"]) == 2


# --- 6. Routes and page -----------------------------------------------------------------------------------------------


def _ask(routes: PartsRoutes, method: str, name: str, data: dict[str, Any] | None = None) -> Any:
    return routes(ApiRequest(method, ("api", "parts", name), {}, data, None, None, None))  # type: ignore[arg-type]


def test_the_routes_describe_and_plan_without_writing(tmp_path: Path) -> None:
    routes = PartsRoutes(lambda: {"bed": [180, 180, 180], "nozzle": 0.4})
    listed = _ask(routes, "GET", "library")
    assert listed.status == 200 and len(listed.body["parts"]) >= 15 and "does not simulate" in listed.body["limits"]
    described = _ask(routes, "POST", "describe", {"text": "an ESP32 and a slide switch"})
    assert [p["id"] for p in described.body["parts"]] == ["esp32_devkitc", "slide_switch"]
    planned = _ask(routes, "POST", "plan", {"body": "box", "parts": [{"id": i, "count": n} for i, n in CAR]})
    assert planned.status == 200 and planned.body["ok"] and planned.body["batchesText"].startswith("Prints in 2 batches")
    assert _ask(routes, "POST", "plan", {"body": "box", "parts": [{"id": "nope"}]}).status == 400
    assert _ask(routes, "GET", "plan").status == 405


def test_the_page_states_the_limits_plainly() -> None:
    text = (STUDIO / "Assets" / "studio-parts.js").read_text(encoding="utf-8")
    assert "does not simulate motion, balance or motor torque" in text
    assert "Parts inside" in text and "import('/assets/studio-parts.js')" in (STUDIO / "Assets" / "studio.js").read_text(encoding="utf-8")


def test_the_steering_doc_describes_the_flow() -> None:
    text = (REPO_ROOT / ".kiro" / "steering" / "design-interview.md").read_text(encoding="utf-8")
    assert "## Build around my parts (Mold & Magic)" in text and "studio_body.py make" in text


# --- 7. Boundaries ----------------------------------------------------------------------------------------------------


def test_nothing_in_mold_and_magic_imports_from_benchkeeper() -> None:
    for path in [*STUDIO.glob("*.py"), *STUDIO.glob("Assets/*.js"), *STUDIO.glob("tests/*.py")]:
        text = path.read_text(encoding="utf-8")
        if path.name == "test_studio_parts.py":
            continue
        assert "BenchKeeper" not in text and "benchkeeper" not in text.lower(), path.name


def test_the_sdk_folder_is_unchanged() -> None:
    git = shutil.which("git")
    if git is None or not (REPO_ROOT / ".git").exists():
        pytest.skip("git is not available")
    result = subprocess.run([git, "status", "--porcelain", "--", "packages/shapein3d-sdk"], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0 and result.stdout.strip() == "", result.stdout
