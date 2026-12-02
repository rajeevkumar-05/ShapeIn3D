"""ShapeIn3D Workshop: the command that starts, reuses or stops the Workshop.

This file must parse on Python 3.6 or later, so that an old Python can still print the setup message. It uses only
annotations that exist at run time on 3.6 (and string annotations, which are never evaluated), no ``X | None``, no
walrus and no ``match``. It checks the running Python and whether ``shapein3d.parts`` can be found, restarts with the
repository's ``.venv`` Python when it cannot (Requirement 1.7) or prints the setup message, and then calls
``workshop_launcher.main``.
"""

import importlib.util
import os
import signal
import subprocess
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

#: The oldest Python that can run the Workshop's design engine.
MIN_PYTHON = (3, 12)

SETUP_MESSAGE = (
    "ShapeIn3D Workshop needs its setup first. In the repository folder run: python -m venv .venv, then "
    '.venv\\Scripts\\python.exe -m pip install -e "packages/shapein3d-sdk[geometry-mesh]" '
    '(on macOS and Linux: .venv/bin/python -m pip install -e "packages/shapein3d-sdk[geometry-mesh]"), '
    "then start the Workshop again."
)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))


def venv_python(root: str) -> str:
    """The ``.venv`` Python of the repository at ``root``, or an empty string when there is none."""
    if os.name == "nt":
        candidate = os.path.join(root, ".venv", "Scripts", "python.exe")
    else:
        candidate = os.path.join(root, ".venv", "bin", "python")
    return candidate if os.path.isfile(candidate) else ""


def same_program(first: str, second: str) -> bool:
    """True when both paths name the same file. Links are not followed: a venv's ``python`` is a link to its base."""
    return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def python_is_old() -> bool:
    return tuple(sys.version_info[:2]) < MIN_PYTHON


def can_find_parts() -> bool:
    """True when ``shapein3d.parts`` can be found by this Python (looked up, not imported)."""
    try:
        return importlib.util.find_spec("shapein3d.parts") is not None
    except (ImportError, ValueError, AttributeError):
        return False


def restart_with(target: str, args: "Sequence[str]") -> int:
    """Run this file again with ``target``. POSIX replaces the process; Windows runs a child and passes its code on."""
    command = [target, os.path.join(HERE, "main.py")] + list(args)
    if os.name != "nt":
        os.execv(target, command)
    # Ctrl+C belongs to the child; the parent waits and exits with the child's code.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    return int(subprocess.call(command))


def main(argv: "Sequence[str] | None" = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if python_is_old() or not can_find_parts():
        target = venv_python(ROOT)
        if target and not same_program(target, sys.executable):
            return restart_with(target, args)
        print(SETUP_MESSAGE)
        return 1
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import workshop_launcher

    return int(workshop_launcher.main(args))


if __name__ == "__main__":
    sys.exit(main())
