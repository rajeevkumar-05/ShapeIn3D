"""The Workshop_Allow_List by example (Requirements 18.3 to 18.7, 18.14, 18.15). Property 6 covers the generated cases."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import permission_params
from workshop_paths import WorkshopPaths
from workshop_permissions import SUFFIX, decide

OPTIONS = [
    {"optionId": "always", "kind": "allow_always", "name": "Always"},
    {"optionId": "once", "kind": "allow_once", "name": "Allow"},
    {"optionId": "no", "kind": "reject_once", "name": "Reject"},
]


@pytest.fixture
def paths(temp_repo: Path) -> WorkshopPaths:
    found = WorkshopPaths.discover(temp_repo)
    (found.tools / "TL1_drill_guide").mkdir()
    (found.parts / "PT1_pump_seal").mkdir()
    return found


def write(paths: WorkshopPaths, resource: str, options: Any = OPTIONS) -> Any:
    return decide(permission_params("fs_write", resource, options), paths)


def test_a_write_in_an_existing_pack_is_allowed_with_the_one_time_option(paths: WorkshopPaths) -> None:
    decision = write(paths, "my_apps/BenchKeeper/tools/TL1_drill_guide/design.json")
    assert decision.allowed
    assert decision.answer == {"outcome": {"outcome": "selected", "optionId": "once"}}
    assert decision.summary == "Kiro saves my_apps/BenchKeeper/tools/TL1_drill_guide/design.json"
    assert write(paths, "my_apps/BenchKeeper/parts/PT1_pump_seal/answers.json").allowed


def test_a_write_in_catalogue_is_allowed(paths: WorkshopPaths) -> None:
    decision = write(paths, "catalogue/EV5_m6_bolt.json")
    assert decision.allowed
    assert decision.summary == "Kiro saves catalogue/EV5_m6_bolt.json"


@pytest.mark.parametrize(
    "resource",
    [
        "my_apps/BenchKeeper/examples/tools/TL1_example/design.json",
        "my_apps/BenchKeeper/tools/TL2_new_pack/design.json",
        "my_apps/BenchKeeper/parts/PT2_new_pack/design.json",
        "my_apps/BenchKeeper/shelf.json",
        "my_apps/BenchKeeper/print_log.csv",
        "my_apps/BenchKeeper/workshop.json",
        "my_apps/BenchKeeper/photos/PT1_pump_seal-0123456789abcdef.jpg",
        "my_apps/BenchKeeper/state.json",
        "my_apps/BenchKeeper/workshop_app.py",
        "my_apps/BenchKeeper/tools/TL1_drill_guide/report.txt",
        "my_apps/BenchKeeper/tools/TL1_drill_guide/PART_NOT_OK.stl",
        "my_apps/BenchKeeper/tools/TL1_drill_guide/history/v1.json",
        "packs/OB1_demo/design.json",
        "README.md",
    ],
)
def test_every_other_write_is_refused_in_plain_words(paths: WorkshopPaths, resource: str) -> None:
    decision = write(paths, resource)
    assert not decision.allowed
    assert decision.answer == {"outcome": {"outcome": "selected", "optionId": "no"}}
    assert decision.summary.startswith(f"Kiro asked to save {resource}. BenchKeeper refused: from here Kiro may save only")
    assert decision.summary.endswith(SUFFIX)


def test_a_refusal_with_no_reject_option_is_cancelled(paths: WorkshopPaths) -> None:
    decision = write(paths, "my_apps/BenchKeeper/shelf.json", [{"optionId": "once", "kind": "allow_once"}])
    assert decision.answer == {"outcome": {"outcome": "cancelled"}}


def test_an_allowed_action_with_no_one_time_option_is_refused(paths: WorkshopPaths) -> None:
    decision = write(paths, "catalogue/EV5.json", [{"optionId": "always", "kind": "allow_always"}])
    assert not decision.allowed
    assert decision.reason == "no_allow_once"
    assert decision.answer == {"outcome": {"outcome": "cancelled"}}


def test_the_check_names_its_pack(paths: WorkshopPaths) -> None:
    command = "python -m shapein3d.parts check my_apps/BenchKeeper/parts/PT1_pump_seal"
    decision = decide(permission_params("shell", command, OPTIONS), paths)
    assert decision.allowed
    assert decision.check_pack == "PT1_pump_seal"
    assert decision.summary == "Kiro runs the check on PT1_pump_seal"
    blocks = decide(permission_params("shell", "python -m shapein3d.parts blocks", OPTIONS), paths)
    assert blocks.allowed
    assert blocks.check_pack is None


def test_the_title_and_the_raw_input_are_never_read(paths: WorkshopPaths) -> None:
    params = permission_params("shell", "git push --force", OPTIONS)
    params["toolCall"]["title"] = "python -m shapein3d.parts blocks"
    params["toolCall"]["rawInput"] = {"command": "python -m shapein3d.parts blocks"}
    assert not decide(params, paths).allowed


def test_a_request_with_a_missing_field_is_refused(paths: WorkshopPaths) -> None:
    params = permission_params("fs_write", "catalogue/EV5.json", OPTIONS)
    del params["_meta"]["kiro"]["consent"]
    decision = decide(params, paths)
    assert not decision.allowed
    assert decision.reason == "unreadable"
    assert decision.answer == {"outcome": {"outcome": "selected", "optionId": "no"}}
    assert decide("not a mapping", paths).answer == {"outcome": {"outcome": "cancelled"}}


def test_another_workspace_root_is_refused(paths: WorkshopPaths, tmp_path: Path) -> None:
    params = permission_params("fs_write", "catalogue/EV5.json", OPTIONS, workspace_root=str(tmp_path / "elsewhere"))
    assert decide(params, paths).reason == "workspace_root"


def test_only_the_fetch_and_context7_servers_and_http_pages(paths: WorkshopPaths) -> None:
    def mcp(server: str) -> dict[str, Any]:
        params = permission_params("mcp", None, OPTIONS)
        params["_meta"]["kiro"] = {
            "consent": {"capability": "mcp"},
            "mcpTool": {"version": 1, "identity": {"serverName": server, "toolName": "query-docs"}},
        }
        return params

    assert decide(mcp("Context7"), paths).allowed
    assert decide(mcp("fetch"), paths).allowed
    assert not decide(mcp("thingfinder"), paths).allowed
    assert decide(permission_params("web_fetch", "https://example.org/spec", OPTIONS), paths).allowed
    assert not decide(permission_params("web_fetch", "file:///etc/passwd", OPTIONS), paths).allowed
    assert decide(permission_params("web_search", "", OPTIONS), paths).allowed
    assert not decide(permission_params("fs_read", "catalogue/EV1.json", OPTIONS), paths).allowed
