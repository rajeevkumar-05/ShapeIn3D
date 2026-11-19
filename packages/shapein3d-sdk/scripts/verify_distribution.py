"""Build the wheel, inspect it and smoke-test it in fresh virtual environments.

Usage (from anywhere, with Python 3.12 and the ``build`` package; needs network access for the
dependencies of the wheel and, with --with-extras, the geometry-mesh extra):

    python scripts/verify_distribution.py [--work-dir DIR] [--keep] [--skip-extras]

Steps:
1. ``python -m build --wheel`` of this package into a temporary directory.
2. Inspect the wheel: every package under ``src/shapein3d`` is present, ``py.typed`` is present, and no
   tests, scripts, caches or other source-tree files are included.
3. Create a fresh venv WITHOUT extras (uv if available, otherwise venv and pip), install the wheel,
   and run ``distribution_smoke.py none --installed`` from a directory outside the source tree.
   In the same venv, check that ``shapein3d`` is imported from that venv's ``site-packages`` and that the installed
   metadata version equals ``shapein3d.__version__``, then run the Quickstart example
   (``examples/quickstart/quickstart.py``) with ``python -I`` from outside the source tree, as a new user would.
4. Create a second fresh venv, install the wheel WITH the ``geometry-mesh`` extra and run
   ``distribution_smoke.py mesh --installed`` (skipped with --skip-extras).
5. Build the source distribution, inspect it (pyproject, README, every source file, no caches or build output) and
   build a wheel from it: that wheel must contain exactly the files of the wheel from step 1.

Exit status 0 only when every step passed. Build artefacts live under the work directory and are
never written into the repository.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent.parent
SOURCE_ROOT = PACKAGE_DIR / "src" / "shapein3d"
SMOKE = Path(__file__).resolve().parent / "distribution_smoke.py"
QUICKSTART = PACKAGE_DIR.parent.parent / "examples" / "quickstart" / "quickstart.py"
QUICKSTART_LINES = ("plate: verified", "clearance satisfied", "assembly verified", "plate.stl: 684 bytes, verified True")
SDIST_REQUIRED = ("pyproject.toml", "README.md", "src/shapein3d/__init__.py", "src/shapein3d/py.typed", "PKG-INFO")
SDIST_FORBIDDEN_PARTS = ("__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist/", ".egg-info")
LOCATION = "import importlib.metadata as m, shapein3d; print(shapein3d.__file__); print(m.version('shapein3d-sdk')); print(shapein3d.__version__)"
FORBIDDEN_PREFIXES = ("tests/", "scripts/", "benchmarks/", "src/")
FORBIDDEN_PARTS = ("__pycache__", ".pytest_cache")


def run(command: list[str], *, cwd: Path | None = None) -> str:
    completed = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if completed.returncode != 0:
        raise SystemExit(f"command failed ({completed.returncode}): {' '.join(command)}\n{completed.stdout}\n{completed.stderr}")
    return completed.stdout.strip()


def build_wheel(out_dir: Path) -> Path:
    run([sys.executable, "-m", "build", "--wheel", "--outdir", str(out_dir)], cwd=PACKAGE_DIR)
    (wheel,) = out_dir.glob("shapein3d_sdk-*.whl")
    return wheel


def expected_source_files() -> set[str]:
    return {
        path.relative_to(SOURCE_ROOT.parent).as_posix()
        for path in SOURCE_ROOT.rglob("*")
        if path.is_file() and not any(part in FORBIDDEN_PARTS for part in path.parts) and path.suffix != ".pyc"
    }


def inspect_wheel(wheel: Path) -> list[str]:
    """Return a list of problems (empty when the wheel contents are right)."""
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
    problems: list[str] = []
    package_files = {name for name in names if name.startswith("shapein3d/")}
    expected = expected_source_files()
    for missing in sorted(expected - package_files):
        problems.append(f"missing from the wheel: {missing}")
    for extra in sorted(package_files - expected):
        problems.append(f"unexpected file in the wheel: {extra}")
    if "shapein3d/py.typed" not in names:
        problems.append("shapein3d/py.typed is missing")
    for name in sorted(names):
        top = name.split("/", 1)[0]
        if top not in ("shapein3d",) and not top.endswith(".dist-info"):
            problems.append(f"file outside the package: {name}")
        if name.startswith(FORBIDDEN_PREFIXES) or any(part in name for part in FORBIDDEN_PARTS):
            problems.append(f"source-tree file in the wheel: {name}")
    for package in sorted({path.parent for path in SOURCE_ROOT.rglob("__init__.py")}):
        relative = package.relative_to(SOURCE_ROOT.parent).as_posix()
        if f"{relative}/__init__.py" not in names:
            problems.append(f"subpackage missing: {relative}")
    return problems


def build_sdist(out_dir: Path) -> Path:
    run([sys.executable, "-m", "build", "--sdist", "--outdir", str(out_dir)], cwd=PACKAGE_DIR)
    (sdist,) = out_dir.glob("shapein3d_sdk-*.tar.gz")
    return sdist


def inspect_sdist(sdist: Path) -> list[str]:
    """Return a list of problems (empty when the source distribution contents are right)."""
    with tarfile.open(sdist) as archive:
        members = [name.split("/", 1)[1] for name in archive.getnames() if "/" in name]
    names = set(members)
    problems = [f"missing from the sdist: {required}" for required in SDIST_REQUIRED if required not in names]
    expected = {f"src/{name}" for name in expected_source_files()}
    problems += [f"source file missing from the sdist: {missing}" for missing in sorted(expected - names)]
    problems += [f"build or cache file in the sdist: {name}" for name in sorted(names) if any(part in name for part in SDIST_FORBIDDEN_PARTS)]
    return problems


def wheel_names(wheel: Path) -> set[str]:
    """The package files of a wheel (its ``.dist-info`` metadata excluded)."""
    with zipfile.ZipFile(wheel) as archive:
        return {name for name in archive.namelist() if not name.split("/", 1)[0].endswith(".dist-info")}


def wheel_from_sdist(sdist: Path, out_dir: Path) -> Path:
    run([sys.executable, "-m", "build", "--wheel", "--outdir", str(out_dir), str(sdist)], cwd=out_dir.parent)
    (wheel,) = out_dir.glob("shapein3d_sdk-*.whl")
    return wheel


def check_installed(python: Path, venv: Path, outside: Path) -> str:
    """Fail unless ``shapein3d`` comes from the venv's site-packages and the metadata version matches."""
    location, metadata_version, module_version = run([str(python), "-I", "-c", LOCATION], cwd=outside).splitlines()
    path = Path(location).resolve()
    if venv.resolve() not in path.parents or "site-packages" not in path.parts:
        raise SystemExit(f"shapein3d is not imported from the fresh environment: {path}")
    if metadata_version != module_version:
        raise SystemExit(f"installed metadata version {metadata_version} differs from shapein3d.__version__ {module_version}")
    return f"installed shapein3d {module_version} from {path.parent}"


def quickstart(python: Path, outside: Path) -> str:
    out = run([str(python), "-I", "-W", "error", str(QUICKSTART), str(outside / "quickstart-out")], cwd=outside)
    missing = [line for line in QUICKSTART_LINES if line not in out]
    if missing or not (outside / "quickstart-out" / "pin.stl").is_file():
        raise SystemExit(f"quickstart output is not as documented (missing {missing}):\n{out}")
    return "quickstart ok"


def make_venv(path: Path) -> Path:
    uv = shutil.which("uv")
    if uv:
        run([uv, "venv", "--python", sys.executable, str(path)])
    else:
        run([sys.executable, "-m", "venv", str(path)])
    bin_dir = "Scripts" if sys.platform == "win32" else "bin"
    return path / bin_dir / ("python.exe" if sys.platform == "win32" else "python")


def install(python: Path, requirement: str) -> None:
    uv = shutil.which("uv")
    if uv:
        run([uv, "pip", "install", "--python", str(python), requirement])
    else:
        run([str(python), "-m", "pip", "install", requirement])


def smoke(python: Path, mode: str, outside: Path) -> str:
    return run([str(python), "-I", str(SMOKE), mode, "--installed"], cwd=outside)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work-dir", type=Path, default=None, help="Directory for the wheel and the venvs (default: a temporary one).")
    parser.add_argument("--keep", action="store_true", help="Keep the work directory.")
    parser.add_argument("--skip-extras", action="store_true", help="Skip the venv with the geometry-mesh extra.")
    args = parser.parse_args()

    work = args.work_dir or Path(tempfile.mkdtemp(prefix="shapein3d-dist-"))
    work.mkdir(parents=True, exist_ok=True)
    outside = work / "outside"
    outside.mkdir(exist_ok=True)
    try:
        wheel = build_wheel(work / "dist")
        print(f"built {wheel.name}")
        problems = inspect_wheel(wheel)
        if problems:
            print("\n".join(problems))
            return 1
        print("wheel contents ok")

        plain = make_venv(work / "venv-noextras")
        install(plain, str(wheel))
        print(smoke(plain, "none", outside))
        print(check_installed(plain, work / "venv-noextras", outside))
        print(quickstart(plain, outside))

        if not args.skip_extras:
            mesh = make_venv(work / "venv-extras")
            install(mesh, f"shapein3d-sdk[geometry-mesh] @ {wheel.resolve().as_uri()}")
            print(smoke(mesh, "mesh", outside))
        sdist = build_sdist(work / "sdist")
        problems = inspect_sdist(sdist)
        rebuilt = wheel_from_sdist(sdist, work / "sdist-wheel")
        if wheel_names(rebuilt) != wheel_names(wheel):
            problems.append(f"the wheel built from the sdist differs: {sorted(wheel_names(rebuilt) ^ wheel_names(wheel))[:10]}")
        if problems:
            print("\n".join(problems))
            return 1
        print(f"sdist ok: {sdist.name}, and a wheel built from it matches")
        print("distribution verified")
        return 0
    finally:
        if not args.keep and args.work_dir is None:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
