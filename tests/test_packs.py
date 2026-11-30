"""Offline re-check of every object pack: each folder in ``packs/`` passes ``python -m shapein3d.parts check``.

The pack folders are found when the test runs, so a new pack needs no edit here. For each pack, in its own subtest,
the folder is copied to a temporary directory and checked there with the interpreter that runs the tests; the check
must exit with 0. Working on a copy keeps the pack's own ``report.txt``, ``part.stl`` and ``preview.html`` unchanged.
The check needs no network connection, and it runs with every ``*_API_KEY`` environment variable removed.

Run from the repository root: ``python -m pytest -q tests/test_packs.py``.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKS = Path(__file__).resolve().parent.parent / "packs"
TIMEOUT = 900
"""The longest one pack's check may take, in seconds."""


def pack_folders() -> list[Path]:
    """Every folder in ``packs/``, in OB-number order (OB2 before OB10)."""
    if not PACKS.is_dir():
        return []

    def number(path: Path) -> tuple[int, str]:
        match = re.match(r"OB([0-9]+)_", path.name)
        return (int(match[1]) if match else sys.maxsize, path.name)

    return sorted((path for path in PACKS.iterdir() if path.is_dir()), key=number)


class PackTests(unittest.TestCase):
    def test_every_pack_passes_the_check(self) -> None:
        folders = pack_folders()
        if not folders:
            self.skipTest(f"no pack folders in {PACKS}")
        environment = {name: value for name, value in os.environ.items() if not name.endswith("_API_KEY")}
        for folder in folders:
            with self.subTest(pack=folder.name), tempfile.TemporaryDirectory() as temporary:
                copy = Path(temporary) / folder.name
                shutil.copytree(folder, copy)
                result = subprocess.run(
                    [sys.executable, "-m", "shapein3d.parts", "check", str(copy)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=TIMEOUT,
                    env=environment,
                    check=False,
                )
                report = copy / "report.txt"
                shown = report.read_text(encoding="utf-8") if report.is_file() else "(no report.txt was written)"
                self.assertEqual(
                    result.returncode,
                    0,
                    f"the check of {folder.name} exited with {result.returncode}\n"
                    f"{result.stdout}{result.stderr}\nreport.txt:\n{shown}",
                )


if __name__ == "__main__":
    unittest.main()
