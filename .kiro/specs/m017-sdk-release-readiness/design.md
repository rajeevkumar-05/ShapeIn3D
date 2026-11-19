# M017 Design

## Version

`[tool.hatch.version] path = "src/shapein3d/__init__.py"` makes `__version__` the only version source. Hatchling reads
it at build time; the wheel and sdist metadata therefore always equal `shapein3d.__version__`. Checked statically
(`test_package_metadata.py`) and in a fresh installation (`verify_distribution.py`).

## Public API inventory

`scripts/public_api.py` walks every package under `shapein3d` whose dotted name has no `_` part and records its
`__all__`, sorted. `--write` stores the snapshot (`tests/fixtures/public_api.json`) and generates
`docs/sdk/PUBLIC_API.md` (name, kind, first docstring paragraph); `--check` fails if either is stale.
`test_public_api.py` reports removed names (breaking) and unrecorded additions separately, so the failure says which
policy applies. The inventory reflects the existing `__all__` lists; nothing was renamed, added or removed.

## Quickstart

One file is the source: `examples/quickstart/quickstart.py`. The README section embeds its code after the module
docstring; `test_quickstart.py` requires the block to equal the file and the printed output to equal the README's
expected output. The example uses the base installation only, so it runs in every CI configuration and in the
distribution job's environment without extras. Its geometry is a box and a rotated, translated cylinder; the clearance
(3 mm against 2.5 mm required) is decided exactly, the printed distance is rounded for display.

## Distribution verification

Added to the existing `verify_distribution.py` (run by the existing distribution jobs on every system):

1. `python -I -c ...` in the fresh venv prints the location, metadata version and `__version__`: the location must be
   inside that venv's `site-packages`, and the versions equal (no false positive from the source tree).
2. The Quickstart runs with `python -I -W error` from a directory outside the repository and must print the documented
   lines and write the STL files.
3. `python -m build --sdist`; the archive must contain `pyproject.toml`, `README.md`, `PKG-INFO`, every source file of
   `src/shapein3d` and no cache or build output; a wheel built from the sdist must contain exactly the package files of
   the wheel built directly.

## CI

No workflow change: the new unit tests run in every test job, and the new distribution steps run in the existing
`Distribution (...)` jobs through `tests/test_package_installation.py`. The sdist build adds one isolated build to each
distribution job.

## Risks and limitations

- The sdist keeps its current contents (tests, scripts and benchmarks included, as a source archive normally does);
  only caches and build output are rejected.
- The README and the example could drift only together with a failing test.
- Licence, authors and PyPI name remain owner decisions (RELEASING.md).
