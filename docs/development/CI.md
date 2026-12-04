# Continuous integration and quality gates

The SDK in `packages/shapein3d-sdk` is checked by one GitHub Actions workflow, [`.github/workflows/sdk-ci.yml`](../../.github/workflows/sdk-ci.yml). It runs on every pull request to `main`, on every push to `main`, and on demand (Actions tab, "SDK CI", "Run workflow"). Every command it runs can be run locally; the commands are listed below.

Status of this document: the commands were first run locally on Windows x64 with Python 3.12.10 (M013). The workflow now runs 13 jobs: lint and type check; tests on Ubuntu and Windows (base, images, full) and on macOS Apple Silicon arm64 (base, full); distribution on Ubuntu, Windows and macOS; and the Ubuntu, Windows and macOS determinism comparison. All 13 passed on `main` in run 44678121836; results per milestone are in [SDK_ROADMAP.md](SDK_ROADMAP.md).

## Jobs

| Job (check name) | Runner | What it checks |
|---|---|---|
| `Lint and type check` | Ubuntu | Ruff, mypy (strict, against the baseline), `compileall` with warnings as errors |
| `Tests (Ubuntu, base)`, `Tests (Windows, base)` | Ubuntu, Windows | The complete suite with no extra installed |
| `Tests (Ubuntu, images)`, `Tests (Windows, images)` | Ubuntu, Windows | The complete suite with the `images` extra (Pillow) |
| `Tests (Ubuntu, full)`, `Tests (Windows, full)` | Ubuntu, Windows | The complete suite with the `images` and `geometry-mesh` extras (Pillow, NumPy, Trimesh, Manifold3D), and a determinism report |
| `Tests (macOS, base)`, `Tests (macOS, full)` | macOS (`macos-latest`, Apple Silicon arm64) | The complete suite with no extra, and with every extra plus a determinism report (M016). `images` is not repeated on macOS: `full` installs Pillow too, and `base` covers the absence of every extra |
| `Cross-platform determinism (Ubuntu, Windows and macOS)` | Ubuntu | Compares Windows' and macOS' determinism reports with Ubuntu's; both comparisons always run, and the job fails if a bit-exact result differs on either |
| `Distribution (Ubuntu)`, `Distribution (Windows)`, `Distribution (macOS)` | Ubuntu, Windows, macOS | Builds the wheel, installs it into fresh environments outside the source tree, and runs the smoke checks |

Python 3.12 is the only version tested, because `requires-python = ">=3.12"` and 3.12 is the only version the optional dependencies were evaluated with (ADR-001). macOS was added by M016 on GitHub's `macos-latest` runner (Apple Silicon); the macOS jobs first ran, and passed, in run 44537218242 (M016, recorded in the roadmap). Intel macOS is not tested.

Every test job uses `fail-fast: false`, so one failing configuration does not hide the others, and no step uses `continue-on-error`. A failing command fails its job.

### Installation configurations

The extras are the ones defined in `pyproject.toml`:

| Configuration | Install command (from `packages/shapein3d-sdk`) | Expected optional modules |
|---|---|---|
| base | `python -m pip install -c requirements/constraints.txt -r requirements/test.txt -e .` | none of Pillow, NumPy, Trimesh, Manifold3D |
| images | `... -e ".[images]"` | Pillow only |
| full | `... -e ".[images,geometry-mesh]"` | all four |

`scripts/check_test_environment.py <config>` fails if the environment does not match its configuration, so a job cannot silently test the wrong thing (for example, a base job in which NumPy arrived as a transitive dependency).

### Dependency versions and caching

`requirements/constraints.txt` pins the exact version of every package CI installs: the runtime dependencies, the extras, and the test, lint and type-check tools. The ranges in `pyproject.toml` are unchanged; the constraints only make CI runs reproducible. Change a pin deliberately and run the checks below.

The distribution job installs the built wheel without these constraints, from PyPI, as a user would. It is the job that notices a new upstream release that breaks the SDK.

`actions/setup-python` caches pip's download cache, keyed on `pyproject.toml` and `requirements/*.txt`. No virtual environment or build output is cached. Third-party actions are pinned to full commit SHAs, with the release tag in a comment.

## Running the checks locally

All commands run from `packages/shapein3d-sdk` in a Python 3.12 virtual environment. On Windows use `.venv\Scripts\python.exe` for `python`.

### Tests in each configuration

```bash
python -m pip install -c requirements/constraints.txt -r requirements/test.txt -e ".[images,geometry-mesh]"  # or -e . / -e ".[images]"
python scripts/check_test_environment.py full                                                              # or base / images
python -W error::DeprecationWarning -m pytest -q -p no:cacheprovider --junitxml=junit.xml
python scripts/check_test_environment.py full --junit junit.xml
```

Use a separate virtual environment for each configuration; removing an extra from an environment is not the same as never installing it.

### Expected skips

A test that needs something the configuration does not install skips with a fixed reason. `check_test_environment.py --junit` accepts exactly these reasons and rejects any other skip, a failure or an error:

| Skip reason | Allowed in | Count on Windows (M013) |
|---|---|---|
| `Pillow (the images extra) is not installed` | base (every system) | 137 |
| A reason naming the `geometry-mesh` extra | base, images | 127 |
| `set SHAPEIN3D_VERIFY_DISTRIBUTION=1 (needs network)` | every test job (the distribution job runs it) | 1 |

So a full job has exactly one skip, an images job skips only engine tests and that one, and a base job skips image and engine tests and that one. To add a new optional-dependency skip, use one of these reasons, or extend `scripts/check_test_environment.py` and this table in the same change.

### Lint

```bash
python -m pip install -c requirements/constraints.txt -r requirements/lint.txt -e ".[images,geometry-mesh]"
python -m ruff check --config pyproject.toml . ../../examples
```

Ruff (configured in `pyproject.toml`) checks `src`, `tests`, `scripts`, `benchmarks` and `examples` with the rule families `E4`, `E7`, `E9`, `F` (pyflakes: undefined names, unused imports), `W`, `B` (bugbear: likely bugs) and `UP` (pyupgrade for 3.12). Tests are held to `E4`, `E7`, `E9`, `F` and `W` only: bugbear and pyupgrade report 53 findings in the tests (mostly `zip()` without `strict=` and closures in `subTest` loops), which are a separate cleanup. No formatter and no import sorting are enforced; both would rewrite most files.

### Type checking

```bash
python scripts/check_types.py
```

mypy runs in strict mode with the Pydantic plugin over `src` and `scripts` (configured in `pyproject.toml`), in an environment with both extras so that it sees the types of Pillow, NumPy and Trimesh. Manifold3D ships no type information and is the one module whose missing types are ignored.

With this configuration, the code at the start of M013 (`main` at b06a886) has 136 errors: 126 in `src` and 10 in `scripts`. M013 fixed 103 of them with type-only or behaviour-preserving changes: every error in the modules added by M008 to M011 (executor, exporters, PLY reader, mesh merge, primitives) and in the scripts, plus the mesh coordinate-convention constant used by the readers and the engine adapter. The 33 remaining errors are in older modules (contracts, ingestion, intelligence, checkpoints, the detection workflow, core configuration). They are listed in `mypy-baseline.txt`. Most are one pattern: mypy does not see the `default_factory` of the shared `Identifier` field type and reports `Missing named argument "id"`.

`scripts/check_types.py` compares mypy's errors with the baseline by file, code and message (not line number):

- a new error, or one more occurrence of a listed one, fails the check;
- a listed error that no longer occurs also fails, with the instruction to run `python scripts/check_types.py --update`, so the baseline only shrinks;
- `tests/test_quality_scripts.py` checks that the baseline has no entry for the M008 to M011 packages or the scripts.

Do not add entries for new code; fix the error instead.

### Compile check

```bash
python -W error -m compileall -q src tests scripts benchmarks ../../examples
```

### Distribution

```bash
python -m pip install -c requirements/constraints.txt -r requirements/test.txt -e .
SHAPEIN3D_VERIFY_DISTRIBUTION=1 python -W error::DeprecationWarning -m pytest -q -p no:cacheprovider tests/test_package_installation.py
```

On Windows PowerShell: `$env:SHAPEIN3D_VERIFY_DISTRIBUTION = "1"` before the second command. The test runs `scripts/verify_distribution.py`, which needs network access:

1. builds the wheel with `python -m build --wheel`;
2. inspects it: every subpackage of `src/shapein3d` and `py.typed` present, no tests, scripts, caches or files outside the package;
3. creates a fresh virtual environment, installs the wheel without extras, and runs `scripts/distribution_smoke.py none --installed` with `python -I` from a directory outside the source tree;
   In that environment it also checks that `shapein3d` is imported from the environment's own `site-packages` and that the installed metadata version equals `shapein3d.__version__`, and runs the Quickstart example (`examples/quickstart/quickstart.py`) with `python -I -W error`, requiring its documented output (M017);
4. creates a second fresh environment with the `geometry-mesh` extra and runs `distribution_smoke.py mesh --installed`;
5. builds the source distribution, checks that it holds `pyproject.toml`, `README.md`, `PKG-INFO` and every source file and no cache or build output, builds a wheel from it and requires exactly the files of the wheel from step 1 (M017).

The smoke script checks that the SDK is imported from `site-packages`, imports every module and confirms that this loads none of NumPy, Trimesh, Manifold3D or Pillow, then compiles, executes, verifies and exports a box to STL, OBJ, PLY (binary and ASCII) and GLB with read-back, and confirms that STEP is refused. Without the extra, a Boolean must fail with `kernel_unavailable` and still load no optional module. With the extra, a 20 x 20 x 10 block minus a 32-sided cylinder of radius 3 must have volume `4000 - 10 * 16 * 9 * sin(pi / 16)` within `1e-6`, and the result must export and read back in every format.

`python scripts/verify_distribution.py --work-dir DIR --keep` runs the same procedure directly and keeps the wheel and environments for inspection.

The offline parts run in every test job: `tests/test_quickstart.py` (the example and its README copy), `tests/test_package_metadata.py` (one version source, metadata, and the `Apache-2.0` licence matching `LICENSE`), `tests/test_public_api.py` (the public API snapshot and the generated [docs/sdk/PUBLIC_API.md](../sdk/PUBLIC_API.md) and `docs/sdk/reference/` pages) and `tests/test_docs.py` (every guide code block runs, documentation imports only public names, relative links and anchors resolve, the examples added for the guides run, and every example is listed in [docs/sdk/examples.md](../sdk/examples.md) with the extra it needs) and `tests/test_real_world_workflows.py` (the three [real-world workflows](../sdk/REAL_WORLD_WORKFLOWS.md) end to end: parts, transforms, assembly checks, the deliberate errors, exported files validated from disk, pinned digests and the committed drawings). `benchmarks/real_world_workflows_benchmark.py` times the same workflows; it is not run in CI and has no threshold. Versioning and the release checklist are in [RELEASING.md](RELEASING.md).

## Cross-platform determinism

`scripts/determinism_report.py` computes SHA-256 fingerprints of SDK results in three groups, and `tests/test_cross_platform_determinism.py` tests each group in the way its guarantee allows:

| Group | What | Why | How it is tested |
|---|---|---|---|
| exact | Box tessellation, translation and scaling, unit conversion, canonical mesh digest, plan compilation, every exporter, the readers, measurements, assembly interference and clearance reports, and since M015 sphere and cylinder tessellation, rotations and their exports | Only IEEE 754 basic operations, exact rationals, `math.fsum`, float `repr`, `struct`, and sine and cosine correctly rounded by the SDK in integers (ADR-007) | Digests pinned in the test; the `Cross-platform determinism` job fails if Windows or macOS differs from Ubuntu |
| libm | Results that call the C library's `math.sin` or `math.cos`: none since M015 (kept so reports stay comparable) | The last bit can differ between C libraries | Not pinned. `LibmBoundTests` still bounds curved coordinates and rotations against a `decimal` reference (4 ulp of the radius, 8 ulp of the largest coordinate), now as an independent second check |
| engine | Manifold3D Boolean results | Third-party engine | Not pinned. Volume within `1e-6` of the analytic value, area within `1e-9` relative, bounds within `1e-9` |

On one platform, every group is repeatable: the test runs the report in fresh interpreters with different `PYTHONHASHSEED` values and requires identical output. The determinism job writes a table of every entry (identical or different) to the workflow run's summary. Differences in the libm and engine groups are reported there but do not fail. Before M015 that table showed 8 of 11 curved entries differing between Ubuntu and Windows (run 44512994622); with M015 those entries are in the exact group and must agree. Since M016 the macOS report is compared with Ubuntu's in the same job, under the same rule.

## Local-first checks

`tests/test_local_first.py` runs in every test job. It executes the core workloads (every module, text-to-geometry for every shape with transforms and every export format, the README geometry examples, and the local Boolean engine in the full configuration) in a fresh interpreter whose audit hook blocks network and subprocess events, with credentials removed and proxies pointed at a closed port, and checks statically that no cloud AI SDK is a base dependency and that no SDK module imports a network library. See [ADR-003](../architecture/ADR-003-local-first-zero-paid-api.md).

## Required checks before merging

Recommended required status checks for `main` (Settings, Branches, branch protection rule for `main`, "Require status checks to pass before merging"):

- `Lint and type check`
- `Tests (Ubuntu, base)`, `Tests (Ubuntu, images)`, `Tests (Ubuntu, full)`
- `Tests (Windows, base)`, `Tests (Windows, images)`, `Tests (Windows, full)`
- `Tests (macOS, base)`, `Tests (macOS, full)` (M016)
- `Cross-platform determinism (Ubuntu, Windows and macOS)` (renamed by M016 from `Cross-platform determinism (Ubuntu and Windows)`)
- `Distribution (Ubuntu)`, `Distribution (Windows)`, `Distribution (macOS)`

Also recommended: "Require branches to be up to date before merging", so the checks ran against the current `main`. These settings have not been changed; they need a repository administrator. A check name only appears in the settings after the workflow has run once.

## Known limitations

- Only Python 3.12 is tested, on Ubuntu x64, Windows x64 and (M016) macOS on Apple Silicon arm64; the macOS jobs passed in run 44537218242 (M016, recorded in the roadmap). No Intel macOS, no Linux or Windows ARM, no other Python version. The `images` configuration does not run on macOS (its dependencies are a subset of `full`).
- The type-check baseline holds 33 errors in older modules. They are real typing gaps, mostly the `Identifier` default that mypy cannot see, and are not fixed by M013.
- Ruff checks tests with the correctness rules only; 53 bugbear and pyupgrade findings in tests remain. No formatter or import order is enforced.
- The distribution job installs from PyPI without constraints, so it can fail when an upstream release changes behaviour. That is intended, but such a failure is not caused by the pull request under test.
- Bit-identical curved geometry is claimed on the systems the determinism job compares (ADR-007): Ubuntu and Windows since M015, and macOS since M016 (run 44537218242). Other systems are untested.
