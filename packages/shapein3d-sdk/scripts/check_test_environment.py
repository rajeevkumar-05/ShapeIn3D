"""Check that a test environment is the configuration it claims to be, and that its skips are expected.

Usage:
    python scripts/check_test_environment.py base|images|full [--junit FILE] [--distribution]

Configurations (the extras of pyproject.toml):

``base``    no extra: neither Pillow nor numpy, trimesh and manifold3d may be importable.
``images``  the ``images`` extra: Pillow importable, the geometry-mesh libraries not.
``full``    the ``images`` and ``geometry-mesh`` extras: all of them importable.

With ``--junit`` the JUnit XML report of a pytest run is read and every skipped test must carry one of
the documented skip reasons that the configuration allows:

``images``        "Pillow (the images extra) is not installed"    allowed in ``base``
``geometry-mesh`` a reason that names the geometry-mesh extra       allowed in ``base`` and ``images``
``distribution``  "set SHAPEIN3D_VERIFY_DISTRIBUTION=1 ..."         allowed unless ``--distribution``

Any other skip, or a failing or erroring test in the report, fails the check, so a test cannot be
skipped silently for an undocumented reason.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
import xml.etree.ElementTree as ElementTree
from collections import Counter
from importlib import metadata
from pathlib import Path

IMAGE_MODULES = ("PIL",)
MESH_MODULES = ("numpy", "trimesh", "manifold3d")
DISTRIBUTIONS = {"PIL": "pillow", "numpy": "numpy", "trimesh": "trimesh", "manifold3d": "manifold3d"}

ALLOWED = {
    "base": {"images", "geometry-mesh", "distribution"},
    "images": {"geometry-mesh", "distribution"},
    "full": {"distribution"},
}


def skip_category(message: str) -> str | None:
    if message.startswith("Pillow (the images extra) is not installed"):
        return "images"
    if "geometry-mesh extra" in message:
        return "geometry-mesh"
    if message.startswith("set SHAPEIN3D_VERIFY_DISTRIBUTION=1"):
        return "distribution"
    return None


def check_modules(config: str) -> list[str]:
    expected = {
        "base": (False, False),
        "images": (True, False),
        "full": (True, True),
    }[config]
    problems: list[str] = []
    for modules, wanted in zip((IMAGE_MODULES, MESH_MODULES), expected, strict=True):
        for name in modules:
            present = importlib.util.find_spec(name) is not None
            if present != wanted:
                problems.append(f"{name} is {'installed' if present else 'missing'}, but configuration {config!r} expects it {'installed' if wanted else 'absent'}")
            elif present:
                print(f"  {DISTRIBUTIONS[name]} {metadata.version(DISTRIBUTIONS[name])}")
    return problems


def check_report(path: Path, config: str, distribution: bool) -> list[str]:
    allowed = set(ALLOWED[config])
    if distribution:
        allowed.discard("distribution")
    root = ElementTree.parse(path).getroot()
    problems: list[str] = []
    counts: Counter[str] = Counter()
    total = 0
    for case in root.iter("testcase"):
        total += 1
        name = f"{case.get('classname')}.{case.get('name')}"
        for outcome in ("failure", "error"):
            if case.find(outcome) is not None:
                problems.append(f"{name}: {outcome}")
        skipped = case.find("skipped")
        if skipped is None:
            continue
        message = skipped.get("message") or ""
        category = skip_category(message)
        if category is None or category not in allowed:
            problems.append(f"{name}: unexpected skip in {config!r}: {message!r}")
        else:
            counts[category] += 1
    if total == 0:
        problems.append(f"{path} contains no test cases")
    print(f"  {total} test cases; skipped by reason: {dict(sorted(counts.items())) or 'none'}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("config", choices=sorted(ALLOWED))
    parser.add_argument("--junit", type=Path, help="JUnit XML report of the pytest run to check.")
    parser.add_argument("--distribution", action="store_true", help="The opt-in distribution test must have run.")
    args = parser.parse_args()
    print(f"configuration {args.config!r} on Python {sys.version.split()[0]}")
    problems = check_modules(args.config)
    if args.junit is not None:
        problems += check_report(args.junit, args.config, args.distribution)
    if problems:
        print("\n".join(f"ERROR: {problem}" for problem in problems))
        return 1
    print("environment ok" + (" and every skip is expected" if args.junit is not None else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
