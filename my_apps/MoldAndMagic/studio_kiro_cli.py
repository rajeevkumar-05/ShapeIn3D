"""Kiro_CLI finder (Requirement 26.1) and the install commands (Requirement 26.2).

Only the existence of files is checked; nothing is run to test a file (Requirements 26.1, 21.11). The install
commands come from Kiro's CLI page (https://kiro.dev/docs/cli/).
"""

from __future__ import annotations

import ntpath
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from studio_files import log_event

#: Install command per system, as Requirement 26.2 gives it.
INSTALL_COMMAND_WINDOWS = "irm 'https://cli.kiro.dev/install.ps1' | iex"
INSTALL_COMMAND_UNIX = "curl -fsSL https://cli.kiro.dev/install | bash"
LOGIN_COMMAND = "kiro-cli login"

WHICH_NAME = "kiro-cli"


@dataclass(frozen=True)
class Found:
    """The program to start, and which of the two places it came from (``localappdata`` or ``path``)."""

    path: str
    source: str


@dataclass(frozen=True)
class NotFound:
    """No Kiro_CLI at either place."""


KiroCliResult = Found | NotFound

#: ``which("kiro-cli", path=PATH)`` as ``shutil.which`` gives it.
WhichFn = Callable[..., str | None]


def install_command(system: str) -> str:
    """The install command for ``system`` (``windows``, ``macos`` or ``linux``)."""
    return INSTALL_COMMAND_WINDOWS if system == "windows" else INSTALL_COMMAND_UNIX


def find_kiro_cli(
    environ: Mapping[str, str],
    which: WhichFn,
    system: str,
    isfile: Callable[[str], bool] = os.path.isfile,
) -> KiroCliResult:
    """Return the first Kiro_CLI that exists: the LOCALAPPDATA file, then ``kiro-cli`` on PATH, else NotFound.

    On Windows the PATH program must be an ``.exe``: a ``.cmd`` or ``.bat`` would run through ``cmd.exe``, which
    is a shell, so it is skipped and logged.
    """
    local = environ.get("LOCALAPPDATA", "")
    if local:
        candidate = ntpath.join(local, "Kiro-Cli", "kiro-cli.exe")
        if isfile(candidate):
            return Found(candidate, "localappdata")
    found = which(WHICH_NAME, path=environ.get("PATH"))
    if found:
        if system == "windows" and not found.lower().endswith(".exe"):
            log_event("kiro_cli_skipped", reason="not_exe", extension=ntpath.splitext(found)[1].lower())
        else:
            return Found(found, "path")
    log_event("kiro_cli_not_found", localappdata=bool(local), path_checked=True)
    return NotFound()
