"""Property 6: Kiro may write only inside a Pack and run only the exact commands (Requirements 18.3, 18.5, 18.14, 19.8).

For any write resource over a temporary repository (relative or absolute, with ``.`` and ``..``, links pointing in and
out, letter-case variants, share and device prefixes, alternate data streams, trailing dots or spaces, short names and
URIs), ``decide`` allows it only when its real path lies strictly inside the real ``catalogue/``, or strictly inside an
existing Tool_Pack directly in the real ``tools/`` or an existing Part_Pack directly in the real ``parts/`` and is not
that Pack's ``report.txt``, ``part.stl``, ``part_NOT_OK.stl`` or ``preview.html`` in any letter case nor inside its
``history/``. Every other path is refused. For any command string, it is allowed only when it is exactly
``<python> -m shapein3d.parts check <folder>`` with ``<folder>`` an existing Tool_Pack or Part_Pack, or
``<python> -m shapein3d.parts blocks``. Every refusal uses ``reject_once`` when offered and otherwise ``cancelled``.

The temporary repository is built once for the module (links are symbolic links, or directory junctions where
symbolic links are not allowed). The reference model below is written with ``pathlib`` and plain rules, apart from
``workshop_permissions``.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import (
    CHECK_FILE_NAMES,
    PermissionRepo,
    command_texts,
    make_permission_repo,
    permission_options,
    permission_params,
    write_resource_texts,
)
from hypothesis import given, settings
from hypothesis import strategies as st
from workshop_permissions import decide

REFERENCE_DEVICES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
LOWER_CHECK_FILES = {name.lower() for name in CHECK_FILE_NAMES}
PACK_RE = {"TL": re.compile(r"TL[1-9][0-9]*_[a-z0-9_]+"), "PT": re.compile(r"PT[1-9][0-9]*_[a-z0-9_]+")}


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Iterator[PermissionRepo]:
    yield make_permission_repo(tmp_path_factory.mktemp("prop06") / "repo")


# --- The reference model -------------------------------------------------------------------------------------------------


def _text_is_refused(text: str) -> bool:
    """The text forms that may never be a path: control characters, shares, URIs, streams, Windows names, short names."""
    if not text or any(ord(c) < 0x20 or ord(c) == 0x7F for c in text):
        return True
    if text.startswith(("\\\\", "//")) or re.match(r"[A-Za-z][A-Za-z0-9+.\-]+:", text):
        return True
    if ":" in text and not (text[1:2] == ":" and text[0].isalpha() and text.count(":") == 1):
        return True
    for segment in re.split(r"[\\/]", text):
        if segment in ("", ".", ".."):
            continue
        if segment.endswith((".", " ")) or segment.split(".", 1)[0].rstrip(" ").lower() in REFERENCE_DEVICES:
            return True
        if re.search(r"~[0-9]", segment):
            return True
    return False


def _real(repo: PermissionRepo, text: str) -> Path:
    return Path(os.path.realpath(text if os.path.isabs(text) else os.path.join(repo.paths.root, text)))


def _in_pack_or_catalogue(repo: PermissionRepo, real: Path) -> bool:
    for folder, prefix in ((repo.paths.tools, "TL"), (repo.paths.parts, "PT")):
        base = Path(os.path.realpath(folder))
        try:
            parts = real.relative_to(base).parts
        except ValueError:
            continue
        if len(parts) < 2 or not PACK_RE[prefix].fullmatch(parts[0]) or not (base / parts[0]).is_dir():
            return False
        second = parts[1].lower()
        return not (second == "history" or (len(parts) == 2 and second in LOWER_CHECK_FILES))
    try:
        return len(real.relative_to(Path(os.path.realpath(repo.paths.catalogue))).parts) >= 1
    except ValueError:
        return False


def write_allowed(repo: PermissionRepo, text: str) -> bool:
    return not _text_is_refused(text) and _in_pack_or_catalogue(repo, _real(repo, text))


def command_allowed_by_reference(repo: PermissionRepo, text: str) -> bool:
    """The exact forms, by plain token rules (single spaces; the quoted forms are checked as labelled examples)."""
    tokens = text.split(" ")
    if "" in tokens or len(tokens) not in (4, 5) or tokens[1:3] != ["-m", "shapein3d.parts"]:
        return False
    if any(c in text for c in "\"&|;<>`$%^\n\r\t\x00"):
        return False
    paths = repo.paths
    pythons = {"python", "python3", "python.exe"}
    venv = [paths.venv / "Scripts" / "python.exe", paths.venv / "bin" / "python"]
    token = tokens[0].replace("\\", "/")
    resolved = os.path.normcase(os.path.normpath(token if os.path.isabs(token) else os.path.join(paths.root, token)))
    if tokens[0] not in pythons and resolved not in {os.path.normcase(os.path.normpath(p)) for p in venv}:
        return False
    if len(tokens) == 4:
        return tokens[3] == "blocks"
    if tokens[3] != "check" or _text_is_refused(tokens[4].rstrip("/\\")):
        return False
    folder = tokens[4].rstrip("/\\")
    real = _real(repo, folder)
    name = real.name
    for parent, prefix in ((paths.tools, "TL"), (paths.parts, "PT")):
        if PACK_RE[prefix].fullmatch(name) and real.is_dir() and os.path.normcase(str(real.parent)) == os.path.normcase(
            os.path.realpath(parent)
        ):
            return True
    return False


# --- What every decision must look like ------------------------------------------------------------------------------------


def check_answer(decision: Any, options: list[dict[str, str]], expected_allowed: bool) -> None:
    """Allowed means ``allow_once``, which needs that option; every refusal is ``reject_once``, else ``cancelled``."""
    first_allow = next((o["optionId"] for o in options if o["kind"] == "allow_once"), None)
    first_reject = next((o["optionId"] for o in options if o["kind"] == "reject_once"), None)
    should_allow = expected_allowed and first_allow is not None
    assert decision.allowed is should_allow
    assert set(decision.answer) == {"outcome"}  # no `_meta`, no saved consent
    if should_allow:
        assert decision.answer == {"outcome": {"outcome": "selected", "optionId": first_allow}}
    elif first_reject is not None:
        assert decision.answer == {"outcome": {"outcome": "selected", "optionId": first_reject}}
    else:
        assert decision.answer == {"outcome": {"outcome": "cancelled"}}
    chosen = decision.answer["outcome"].get("optionId")
    assert chosen is None or next(o["kind"] for o in options if o["optionId"] == chosen) in ("allow_once", "reject_once")
    assert decision.summary and "\n" not in decision.summary


# --- The properties -------------------------------------------------------------------------------------------------------


@settings(max_examples=100)
@given(data=st.data())
def test_a_write_is_allowed_only_inside_a_pack_or_catalogue(repo: PermissionRepo, data: st.DataObject) -> None:
    text = data.draw(write_resource_texts(repo))
    options = data.draw(permission_options())
    allowed_example = data.draw(st.sampled_from([p for p, ok in sorted(repo.labelled.items()) if ok]))
    shape = data.draw(st.sampled_from(["one", "one_list", "with_allowed_first", "with_allowed_last"]))
    resource: Any = {
        "one": text,
        "one_list": [text],
        "with_allowed_first": [allowed_example, text],
        "with_allowed_last": [text, allowed_example],
    }[shape]
    root = str(repo.paths.root) if data.draw(st.booleans()) else None
    params = permission_params("fs_write", resource, options, workspace_root=root)
    expected = write_allowed(repo, text) and (shape in ("one", "one_list") or write_allowed(repo, allowed_example))
    check_answer(decide(params, repo.paths), options, expected)


@settings(max_examples=100)
@given(data=st.data())
def test_a_command_is_allowed_only_in_its_exact_forms(repo: PermissionRepo, data: st.DataObject) -> None:
    text, expected = data.draw(command_texts(repo))
    options = data.draw(permission_options())
    same_trigger = data.draw(st.booleans())
    params = permission_params(
        "shell", [text] if data.draw(st.booleans()) else text, options, triggering=text if same_trigger else None
    )
    if "\"" not in text:
        # Where the reference model reads the form (no quotes), it must agree with the generator's own label.
        assert command_allowed_by_reference(repo, text) == expected
    check_answer(decide(params, repo.paths), options, expected)


# --- The labelled paths and the exact forms, once each ----------------------------------------------------------------------


@pytest.mark.parametrize("absolute", [False, True])
def test_every_labelled_path_is_decided_as_labelled(repo: PermissionRepo, absolute: bool) -> None:
    assert repo.labelled
    options = [{"optionId": "a", "kind": "allow_once"}, {"optionId": "r", "kind": "reject_once"}]
    for relative, expected in repo.labelled.items():
        text = str(repo.paths.root / relative) if absolute else relative
        assert write_allowed(repo, text) is expected, text
        assert decide(permission_params("fs_write", text, options), repo.paths).allowed is expected, text


def test_the_links_of_the_repository_were_made(repo: PermissionRepo) -> None:
    """On a system with no link at all, the link cases are left out and this says so in the report."""
    if not repo.links:
        pytest.skip("no symbolic link or junction could be made on this system")
    assert repo.labelled["my_apps/BenchKeeper/tools/TL1_drill_guide/ln_catalogue/EV9_via_link.json"] is True


def test_the_exact_commands_are_allowed(repo: PermissionRepo) -> None:
    options = [{"optionId": "a", "kind": "allow_once"}, {"optionId": "r", "kind": "reject_once"}]
    paths = repo.paths
    python = str(paths.venv / "Scripts" / "python.exe")
    allowed = [
        "python -m shapein3d.parts blocks",
        "python3 -m shapein3d.parts blocks",
        f"{python} -m shapein3d.parts blocks",
        f'"{python}" -m shapein3d.parts blocks',
        "python -m shapein3d.parts check my_apps/BenchKeeper/tools/TL1_drill_guide",
        "python -m shapein3d.parts check my_apps/BenchKeeper/tools/TL1_drill_guide/",
        "python -m shapein3d.parts check my_apps\\BenchKeeper\\parts\\PT1_pump_seal",
        f'python -m shapein3d.parts check "{paths.tools / "TL2_second"}"',
        f"{python} -m shapein3d.parts check {paths.parts / 'PT1_pump_seal'}",
    ]
    for command in allowed:
        assert decide(permission_params("shell", command, options), paths).allowed, command
    refused = [
        "python -m shapein3d.parts check my_apps/BenchKeeper/examples/tools/TL1_example_guide",
        "python -m shapein3d.parts check packs/OB1_demo",
        "python -m shapein3d.parts check my_apps/BenchKeeper/tools/TL9_missing",
        "python -m shapein3d.parts check my_apps/BenchKeeper/tools",
        "python -m shapein3d.parts check my_apps/BenchKeeper/tools/TL1_drill_guide && dir",
        "python -m shapein3d.parts blocks; dir",
    ]
    for command in refused:
        assert not decide(permission_params("shell", command, options), paths).allowed, command


def test_a_check_is_allowed_only_when_every_named_command_is_the_same_one(repo: PermissionRepo) -> None:
    options = [{"optionId": "a", "kind": "allow_once"}]
    check = "python -m shapein3d.parts check my_apps/BenchKeeper/tools/TL1_drill_guide"
    other = "python -m shapein3d.parts blocks"
    paths = repo.paths
    assert decide(permission_params("shell", check, options, triggering=check), paths).check_pack == "TL1_drill_guide"
    assert not decide(permission_params("shell", check, options, triggering=other), paths).allowed
    assert not decide(permission_params("shell", check, options, triggering="rm -rf /"), paths).allowed
