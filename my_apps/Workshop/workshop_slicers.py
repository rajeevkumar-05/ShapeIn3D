"""Slicer_Finder: finds installed slicers at fixed locations and starts one with a part's STL.

Each location below comes from the slicer maker's installer or documentation; the sources are named beside it. The
finder only checks that a file or folder exists (``os.path.isfile`` / ``os.path.isdir``) and reads no file. The one
folder it lists is the Windows program-files folder, to find UltiMaker Cura's versioned folder.

Open in slicer (Tool_Packs) and Reprint (Part_Packs) both use it.

Locations were re-read on 2026-11-30:

* Bambu Studio, Windows: ``C:\\Program Files\\Bambu Studio`` (maker's forum, topic "Make Studio portable") and
  ``bambu-studio.exe`` (maker's forum, topic "Makerworld opens Orca-Slicer"); macOS ``BambuStudio.app`` (maker's
  tracker, issue 7422); Linux Flatpak ``com.bambulab.BambuStudio`` (maker's tracker, issue 10183).
* PrusaSlicer, Windows: ``C:\\Program Files\\Prusa3D\\PrusaSlicer\\prusa-slicer.exe`` (maker's tracker, issue 13327);
  macOS ``PrusaSlicer.app``; Linux Flatpak ``com.prusa3d.PrusaSlicer`` (the maker's download page says Linux builds
  come through Flathub).
* OrcaSlicer: install folder ``OrcaSlicer``, program ``orca-slicer.exe``, bundle ``OrcaSlicer.app``, Flatpak
  ``com.orcaslicer.OrcaSlicer`` (the project's ``CMakeLists.txt`` and Flatpak manifest).
* UltiMaker Cura: ``UltiMaker Cura <version>\\UltiMaker-Cura.exe`` on Windows and ``UltiMaker Cura.app`` on macOS (the
  project's packaging scripts); not looked for on Linux (an AppImage can be kept anywhere).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath

#: Official download page of a free slicer (confirmed with Fetch on 2026-11-30).
FREE_SLICER_URL = "https://www.prusa3d.com/en/prusaslicer/"
FREE_SLICER_NAME = "PrusaSlicer"

SYSTEMS = ("windows", "macos", "linux")

_FLATPAK_EXPORTS = ("/var/lib/flatpak/exports/bin", "~/.local/share/flatpak/exports/bin")
_CURA_FOLDER = re.compile(r"^UltiMaker Cura ([0-9]+)\.([0-9]+)\.([0-9]+)(-[0-9A-Za-z.]+)?$")

_DETACHED_PROCESS = 0x00000008
_CREATE_NEW_PROCESS_GROUP = 0x00000200


class SlicerStartError(Exception):
    """The slicer could not be started. ``code`` is a reason code, never shown to the person as it is."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class _Spec:
    id: str
    name: str
    windows: tuple[str, ...]  # path below <ProgramFiles>, as segments
    macos: str  # bundle name below /Applications
    flatpak: str  # app id; empty when not looked for


_SPECS: tuple[_Spec, ...] = (
    _Spec("bambu-studio", "Bambu Studio", ("Bambu Studio", "bambu-studio.exe"), "BambuStudio.app",
          "com.bambulab.BambuStudio"),
    _Spec("prusaslicer", "PrusaSlicer", ("Prusa3D", "PrusaSlicer", "prusa-slicer.exe"), "PrusaSlicer.app",
          "com.prusa3d.PrusaSlicer"),
    _Spec("orcaslicer", "OrcaSlicer", ("OrcaSlicer", "orca-slicer.exe"), "OrcaSlicer.app",
          "com.orcaslicer.OrcaSlicer"),
)
_CURA_ID = "cura"
_CURA_NAME = "UltiMaker Cura"
_CURA_EXE = "UltiMaker-Cura.exe"
_CURA_BUNDLE = "UltiMaker Cura.app"

#: The slicers the finder knows, in the order it reports them.
SLICER_IDS: tuple[str, ...] = tuple(s.id for s in _SPECS) + (_CURA_ID,)


@dataclass(frozen=True)
class SlicerRoots:
    """The base folders to look in. Tests pass temporary folders."""

    system: str
    program_files: str = ""  # Windows
    applications: str = ""  # macOS
    flatpak_exports: tuple[str, ...] = ()  # Linux

    @classmethod
    def from_environment(cls, system: str | None = None, environ: Mapping[str, str] | None = None) -> SlicerRoots:
        env = os.environ if environ is None else environ
        name = system or _system_name()
        if name == "windows":
            return cls(name, program_files=env.get("ProgramW6432") or env.get("ProgramFiles") or "")
        if name == "macos":
            return cls(name, applications="/Applications")
        return cls(name, flatpak_exports=tuple(os.path.expanduser(p) for p in _FLATPAK_EXPORTS))


@dataclass(frozen=True)
class Slicer:
    """One installed slicer. ``path`` is the program (or the Flatpak start script, or the macOS bundle)."""

    id: str
    name: str
    path: str
    system: str


def _system_name() -> str:
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def _join(base: str, *parts: str) -> str:
    return os.path.join(base, *parts)


def _version_key(match: re.Match[str]) -> tuple[int, int, int, int]:
    major, minor, patch = (int(match.group(i)) for i in (1, 2, 3))
    # A release ranks above a pre-release of the same number.
    return (major, minor, patch, 0 if match.group(4) else 1)


def _find_cura_windows(program_files: str) -> list[Slicer]:
    try:
        names = os.listdir(program_files)
    except OSError:
        return []
    found: list[tuple[tuple[int, int, int, int], str, str]] = []
    for name in names:
        match = _CURA_FOLDER.match(name)
        if match is None:
            continue
        exe = _join(program_files, name, _CURA_EXE)
        if os.path.isfile(exe):
            found.append((_version_key(match), name, exe))
    found.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [Slicer(_CURA_ID, _CURA_NAME, exe, "windows") for _key, _name, exe in found[:1]]


def find_slicers(roots: SlicerRoots | None = None) -> list[Slicer]:
    """Return the installed slicers, in the order of ``SLICER_IDS``. Cura is reported once (its highest version)."""
    roots = roots or SlicerRoots.from_environment()
    result: list[Slicer] = []
    if roots.system == "windows":
        base = roots.program_files
        if not base:
            return result
        for spec in _SPECS:
            exe = _join(base, *spec.windows)
            if os.path.isfile(exe):
                result.append(Slicer(spec.id, spec.name, exe, "windows"))
        result.extend(_find_cura_windows(base))
    elif roots.system == "macos":
        base = roots.applications
        if not base:
            return result
        for spec in _SPECS:
            bundle = _join(base, spec.macos)
            if os.path.isdir(bundle):
                result.append(Slicer(spec.id, spec.name, bundle, "macos"))
        cura = _join(base, _CURA_BUNDLE)
        if os.path.isdir(cura):
            result.append(Slicer(_CURA_ID, _CURA_NAME, cura, "macos"))
    else:
        for spec in _SPECS:
            for folder in roots.flatpak_exports:
                export = _join(folder, spec.flatpak)
                if os.path.isfile(export):
                    result.append(Slicer(spec.id, spec.name, export, "linux"))
                    break
    return result


def build_start_args(slicer: Slicer, stl_path: str) -> list[str]:
    """The argument list that starts ``slicer`` with ``stl_path`` as its only file. No shell is involved."""
    if not stl_path or not _is_absolute(stl_path, slicer.system):
        raise SlicerStartError("stl_not_absolute")
    if slicer.system == "macos":
        return ["/usr/bin/open", "-a", slicer.path, stl_path]
    return [slicer.path, stl_path]


def _is_absolute(path: str, system: str) -> bool:
    if "\x00" in path:
        return False
    if system == "windows":
        windows_path = PureWindowsPath(path)
        return windows_path.is_absolute() and bool(windows_path.drive)
    return PurePosixPath(path).is_absolute()


def _default_start(args: list[str]) -> None:
    kwargs: dict[str, object] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        "shell": False,
    }
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = _DETACHED_PROCESS | _CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(args, **kwargs)  # type: ignore[call-overload]


def start_slicer(
    slicer: Slicer,
    stl_path: str,
    *,
    start: Callable[[list[str]], None] | None = None,
) -> list[str]:
    """Start ``slicer`` with ``stl_path``. Returns the argument list that was used.

    The slicer's path must still exist. Raises ``SlicerStartError`` with a reason code when it does not, when
    ``stl_path`` is not absolute, or when the start fails. ``start`` is replaced by a stand-in in tests.
    """
    exists = os.path.isdir if slicer.system == "macos" else os.path.isfile
    if not exists(slicer.path):
        raise SlicerStartError("slicer_gone")
    args = build_start_args(slicer, stl_path)
    try:
        (start or _default_start)(args)
    except SlicerStartError:
        raise
    except (OSError, ValueError) as error:
        raise SlicerStartError("start_failed") from error
    return args
