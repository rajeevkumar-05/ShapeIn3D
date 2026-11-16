# ADR-001: Geometry technology selection

**Status:** Proposed. Not approved by the owner. This record is the result of an investigation (task M007-T00). It is not an implementation, and it is not a legal review.

**Investigation date:** 2026-11-17 (system clock of the test machine). All package versions, PyPI metadata and web pages are as of that date.

**What this ADR decides:** nothing yet. It gathers evidence for owner decisions D-04 (geometry technology stack) and D-14 (supported platforms) and gives conditional recommendations. D-01, D-02, D-05 and D-07 are not decided here (section 23).

**How to read the evidence tags**

| Tag | Meaning |
|---|---|
| **[REPO]** | Observed in the repository. |
| **[EXP]** | Observed in an experiment run for this ADR. The method is in section 8 and Appendix A. |
| **[DOC]** | Taken from external documentation or a web page listed in section 24. Not re-tested. |
| **[INF]** | An inference from evidence. It is not an observation. |
| **[REC]** | An engineering recommendation. |
| **[OWN]** | A decision only the owner can make. |
| **[NOT TESTED]** | A measurement or experiment that was not performed. |

---

## 1. Summary

1. **Mesh stack.** `trimesh` 5.2.1 with `manifold3d` 3.5.5 is small (3 packages, 58 MB installed), imports in about 0.45 s, and ran every mesh Boolean in the benchmark in under 0.5 s, including a 327,680-face pair **[EXP]**. Both are permissively licensed (MIT and Apache-2.0) **[EXP: wheel metadata]**. It cannot read or write STEP, and it cannot model exact solids **[EXP]**.
2. **Solid CAD stack.** Exact solids, Booleans and STEP round trips work through OCP (Open CASCADE bindings), CadQuery and build123d **[EXP]**. The footprint differs a lot: OCP alone is 167 MB and 2 packages, build123d is 661 MB and 57 packages, CadQuery is 1,145 MB and 44 packages **[EXP]**. The kernel, Open CASCADE Technology (OCCT), is LGPL-2.1 with an exception **[DOC]**. The OCP wheel declares Apache-2.0, ships no licence text, and bundles 71 shared libraries, including FreeImage and LibRaw **[EXP]**. That needs legal review before any distribution.
3. **Neither stack validates its input for you.** Direct `manifold3d` returned empty or wrong results without an exception for several invalid meshes. OCCT returned plausible results for an open shell and for a reversed solid. A tested build123d version returned an invalid, wrong result for a valid sphere-sphere intersection **[EXP]**. The SDK must validate inputs and outputs itself.
4. **Native parsers need isolation.** A 40 KB STEP file with 20,000 nested parentheses crashed the OCCT reader process with a stack overflow on Windows **[EXP]**. A 50 MB binary STL used about 10 times its size in memory **[EXP]**.
5. **Recommendation [REC].** Treat the mesh stack as the first candidate, behind SDK-owned protocols and optional extras. **Defer the solid CAD decision.** If solid CAD is later required, the evidence favours a thin SDK-owned adapter over `cadquery-ocp-novtk` rather than a dependency on CadQuery or build123d. Both depend on the owner's answers to D-01 (licence stance on LGPL components), D-14 and the product requirement for STEP (section 23).
6. **Not verified.** Only Windows x64 with Python 3.12 was executed. Linux, macOS, ARM, other Python versions and conda were not run (section 20).

---

## 2. Context and problem statement

ShapeIn3D is an SDK for AI-assisted 3D design. Two future applications, PartScout (engineering parts) and SpaceFit (rooms and furniture), will consume it. The SDK needs geometry capabilities for triangle meshes (loading, inspection, validation, Booleans, repair, simplification), possibly exact solids (CAD), and file interchange (STL, OBJ, GLB, STEP). Later packages (`compiler`, `verification`, `exporters`) will build on those capabilities.

The question: which third-party technologies, if any, should the SDK use for each responsibility, and how should the SDK isolate them? This ADR does not implement any geometry API.

## 3. Existing ShapeIn3D constraints

Taken from the task brief and the repository **[REPO]**:

- The SDK never depends on application code. Applications own storage and persistence.
- `requires-python = ">=3.12"`. Base runtime dependencies are Pydantic v2 and idna. Pillow is an optional extra (`images`) and is imported only inside one module, inside a function. A test (`tests/test_import_boundaries.py`) enforces this.
- Heavy dependencies must be optional and lazily imported. The base install stays light.
- SDK APIs are synchronous. AI-generated or user-provided code is never executed.
- Contracts are strict, validated and versioned. Third-party library types must not appear in the public API.
- Behaviour should be deterministic where practical.
- Uploaded 3D files are untrusted. Size and resource limits apply before expensive parsing.
- Today the `geometry` package is an empty scaffold allowed to import only `core` and `contracts`. `compiler`, `verification` and `exporters` are also empty scaffolds with the same ceiling.
- M006 asset and versioning contracts (commit `5974eb9`) exist. This ADR does not change them.

## 4. Candidates investigated

| Role | Candidate | Why investigated |
|---|---|---|
| Mesh I/O and inspection | **Trimesh** | Named in the brief |
| Mesh Boolean | **Manifold3D** (`manifold3d`) | Named in the brief |
| Solid CAD | **CadQuery** | Named in the brief |
| Solid CAD | **Direct OCP** (`cadquery-ocp-novtk`, the Python binding of OCCT) | Named in the brief |
| Solid CAD | **build123d** | Named in the brief |
| Solid CAD | **pythonocc-core** | Named in the brief |
| Additional | `cascadio` | Trimesh's route to read STEP. Investigated because it addresses a concrete limitation: Trimesh cannot read STEP alone. |
| Additional | `fast-simplification`, `networkx`, `scipy` | Optional packages that Trimesh needs for quadric simplification, hole filling and winding repair, and colour export (found by experiment, sections 10 and 12). |

Other libraries were not investigated.

## 5. Experimental environment and exact versions

**Machine [EXP]:** Windows 11 Home 10.0.26200 (64-bit); Intel Core i5-12450H (8 cores, 12 threads); 15.7 GB RAM. Python 3.12.10 (CPython, AMD64). pip 25.0.1 in all benchmark virtual environments. Node.js v24.18.0 (used only to run the Khronos glTF validator).

**Isolation [EXP]:** every environment was a disposable virtual environment under `%TEMP%`, outside the repository. Nothing was installed into the repository environment. The repository environment, `pyproject.toml` files and source were not changed.

**Environments and the versions pip resolved [EXP]:**

| Environment | Install request | Key resolved versions |
|---|---|---|
| mesh-min | `trimesh` | trimesh 5.2.1, numpy 2.5.5 |
| mesh | `trimesh manifold3d` | + manifold3d 3.5.5 |
| mesh-simp | `trimesh manifold3d fast-simplification` (+ `networkx` later) | + fast-simplification 0.2.0, networkx 3.7 |
| mesh-full | `trimesh manifold3d scipy networkx lxml pillow` | + scipy 1.18.1, networkx 3.7, lxml 6.1.3, pillow 13.0.0 |
| mesh-easy | `trimesh[easy]` | 32 distributions, see section 6 |
| mesh-casc | `trimesh cascadio` | cascadio 0.1.1 |
| ocp | `cadquery-ocp-novtk` | cadquery-ocp-novtk 8.0.1.1.0 and cadquery-ocp-proxy 8.0.1.1.0. The DLL `TKernel` reports product "Open CASCADE Technology", version 8.0.1. |
| cadquery | `cadquery` | cadquery 2.8.0, cadquery-ocp 7.9.3.1.1 (OCCT 7.9, from the STEP file header "Open CASCADE STEP processor 7.9"), vtk 9.6.2, numba 0.68.1, scipy 1.18.1, casadi 3.8.2, nlopt 2.11.0 and others |
| build123d | `build123d` | build123d 0.13.0, cadquery-ocp-novtk 8.0.1.1.0 (OCCT 8.0.1), numpy 2.5.5, scipy 1.18.1, scikit-learn 1.9.1, sympy 1.14.0, ipython 9.18.1, lib3mf 2.5.0 and others |
| pythonocc | `pythonocc-core` | pip failed: no matching distribution (section 7) |

Note that CadQuery 2.8.0 pins `cadquery-ocp<8.0`, so CadQuery ran on OCCT 7.9 while OCP-direct and build123d ran on OCCT 8.0.1. Results for CadQuery and the other two are therefore not a like-for-like kernel comparison **[EXP]**.

## 6. Installation and dependency comparison

Method [EXP]: a fresh venv (`python -m venv`), then one `pip install`, with the default pip cache enabled. "Installed size" is the growth of `Lib\site-packages` over the empty venv. "Time" is wall-clock for the whole `pip install` and includes downloads, so it is indicative only. "Distributions" counts installed packages excluding pip.

| Install request | Distributions | Installed size | Install time | NumPy | Notes |
|---|---:|---:|---:|---|---|
| `trimesh` | 2 | 55.4 MB | 29.8 s | required (`numpy>=1.21`) | Pure-Python wheel. Only NumPy is pulled in. |
| `trimesh manifold3d` | 3 | 58.2 MB | 33.7 s | required | `manifold3d` wheel is 1.04 MB for cp312 win-amd64. |
| + `scipy networkx lxml pillow` | 7 | 227.0 MB | 64.7 s | required | What the repair and colour experiments needed. |
| `trimesh[easy]` | 32 | 282.2 MB | 89.2 s | required | Pulls scipy, shapely, lxml, pycollada, rtree, embreex, vhacdx, xxhash, httpx, pillow and others. |
| `trimesh cascadio` | 3 | 97.5 MB | 19.3 s | required | `cascadio` wheel is cp312-abi3 win-amd64. |
| `cadquery-ocp-novtk` | 2 | 167.2 MB | 14.1 s | **not required** | The OCP directory is 103 MB. 71 DLLs in `cadquery_ocp_novtk.libs`. No NumPy, SciPy, VTK or Numba. |
| `build123d` | 57 | 660.7 MB | 201.8 s | required | Pulls scipy, scikit-learn, sympy, ipython, requests, lib3mf, fonttools, ezdxf and more. No VTK. |
| `cadquery` | 44 | 1,145.1 MB | 150.1 s | required | Pulls vtk, numba, llvmlite, scipy, casadi, nlopt, matplotlib, trame (7 packages), aiohttp and more. |

**Import cost [EXP].** Fresh process, six runs per module, median of runs 2 to 6 (run 1 was colder):

| Import | Median | Working set after import |
|---|---:|---:|
| `numpy` | 0.150 s | not measured separately |
| `trimesh` (includes NumPy) | 0.434 s | about 46 MB (measured with NumPy, trimesh and manifold3d all imported) |
| `manifold3d` | 0.012 s | |
| `OCP` | 0.552 s | about 204 MB |
| `cadquery` | 2.162 s | about 342 MB |
| `build123d` | 4.268 s | about 355 MB |

The first `import cadquery` and `import build123d` after installation took 32 s and 33 s in the benchmark runs **[EXP]**. The cause was not investigated.

**Observations on install reliability [EXP].** Every install except `pythonocc-core` succeeded on the first attempt on Windows x64 and Python 3.12. `pip install pythonocc-core` fails with "No matching distribution found" (section 7).

**Optional packages needed for individual Trimesh features [EXP]:** `trimesh.repair.fill_holes`, `fix_winding` and `fix_normals` raise `ModuleNotFoundError: networkx` without `networkx`. Exporting face colours to GLB, OBJ or PLY raised `ModuleNotFoundError: scipy` without `scipy`. `simplify_quadric_decimation` raised `ModuleNotFoundError: fast_simplification` without that package. Some malformed STL inputs raised `ModuleNotFoundError: charset_normalizer` without that package (section 14). In other words, the behaviour of a "minimal" Trimesh install depends on which of these packages are present.

## 7. Platform and wheel availability

Source: PyPI JSON metadata, read 2026-11-17 **[EXP: metadata]**. This shows which wheels exist. Only Windows x64 with Python 3.12 was executed.

| Package (version) | `requires-python` | Wheels |
|---|---|---|
| trimesh 5.2.1 | `>=3.10` | One pure-Python wheel (`py3-none-any`) |
| manifold3d 3.5.5 | `>=3.9` | cp39 to cp315, including free-threaded cp314t and cp315t. Windows x64 and arm64. Linux x86_64 and aarch64 (manylinux). macOS x86_64 and arm64. No musllinux wheel listed. |
| cadquery-ocp and cadquery-ocp-novtk 8.0.1.1.0 | `>=3.11,<3.15` | cp311 to cp314. Windows x64, Linux x86_64 and aarch64 (manylinux_2_28), macOS x86_64 and arm64. **No** Windows arm64, no musllinux, no free-threaded build, no Python 3.15. Wheels are 48 to 68 MB. |
| cadquery 2.8.0 | `>=3.11` | Pure Python. Requires `cadquery-ocp<8.0` (resolved to 7.9.3.1.1), `vtk`, `numba`, `scipy`, `casadi`, `nlopt` and others. |
| build123d 0.13.0 | `>=3.11,<3.15` | Pure Python. Requires `cadquery-ocp-novtk>=8.0,<8.1`. |
| vtk (latest on PyPI: 9.7.2; the OCP 7.9 packages pin 9.6.2) | | Wheels of the latest release are 80 MB (Windows) to 140 MB (Linux x86_64) for cp312. The size of 9.6.2 was not checked. |
| numba 0.68.1 | `>=3.10` | cp312 wheels for Windows x64 and arm64, Linux x86_64 and aarch64, macOS **arm64 only** |
| pythonocc-core | | PyPI lists version 0.16 with **no files**. `pip install pythonocc-core` failed with "from versions: none" **[EXP]**. The project documents conda packages as its install path **[DOC]**. |

**[INF]** CadQuery requires `numba`, and `numba` has no macOS x86_64 wheel for Python 3.12 in the metadata read. A CadQuery install on Intel macOS would therefore need a source build or would fail. This was not tested.

**Python 3.14 resolution check [EXP].** On the same machine, `pip install --dry-run` under Python 3.14.6 (pip 26.1.2) resolved wheels for `trimesh`, `manifold3d`, `cadquery-ocp-novtk`, `cadquery-ocp`, `cadquery` and `build123d`. Nothing was installed or imported under 3.14. Resolution is not a run.

## 8. Benchmark methodology

All benchmark scripts and sample data lived outside the repository and were deleted afterwards. Appendix A gives enough detail to rebuild them.

- **One process per case.** Each case ran in a fresh Python process. Each measured operation was repeated 3 times and the **median** is reported. No other heavy process was started deliberately during timing runs, but this is a single Windows desktop with no CPU pinning, so run-to-run noise was not measured. Differences under about 2 times between rows should not be treated as significant.
- **Peak memory.** The process "peak working set" read through the Windows API (`GetProcessMemoryInfo`, `PeakWorkingSetSize`) at the end of the case. It covers the whole process, including interpreter, imports, model building, exports and loads, so it is an upper bound for any single operation. "After import" is the working set once the libraries were imported.
- **Models.** Dimensions are in arbitrary units (millimetres for `mech`, metres for `furniture`).
  1. `cube`: 1 x 1 x 1 box.
  2. `sphere`: radius 1. Mesh: icosphere with 4 subdivisions (5,120 faces). Solid: exact sphere.
  3. `cylinder`: radius 0.5, height 2. Mesh: 128 sections (512 faces).
  4. `box_sphere`: a unit box and a sphere of radius 0.7 whose centre is offset by (0.4, 0.2, 0.1). Mesh sphere: icosphere with 4 subdivisions.
  5. `mech`: a 100 x 60 x 10 plate with 14 holes (radius 4, in a 7 by 2 grid with spacings of 12 and 36), a boss (radius 14, height 20) and a bore (radius 7). Mesh: built with Manifold, 3,524 faces. Solid: built with OCCT cuts and fuses.
  6. `furniture`: a 1.2 x 0.8 m table: top, 4 conical legs, apron. Mesh: built with Manifold, 2,620 faces.
  7. `large`: icosphere with 7 subdivisions (163,842 vertices, 327,680 faces). Mesh stack only.
  8. `many_holes` (solids only): a 200 x 200 x 10 plate with 100 holes (radius 3). It stands in for a heavier CAD model.
  All models are synthetic. No third-party model files were used, so no sample-file licence applies. Because the mesh versions of `mech` and `furniture` were generated by Manifold, they are manifold by construction and favour the mesh stack.
- **Boolean operands.** Each operand pair is the model A and a copy B translated by an offset that overlaps A. The three results are union, difference (A - B) and intersection.
- **Result validity.** Two checks need no reference model: inclusion-exclusion `|V(A u B) + V(A n B) - V(A) - V(B)| / (V(A) + V(B))` and `|V(A - B) - (V(A) - V(A n B))| / V(A)`. Solid results were also checked with `BRepCheck_Analyzer` (or the wrapper's `is_valid`); mesh results with `is_watertight`.
- **Mesh load tests.** The model was exported once per format (STL, OBJ, GLB) and loaded 3 times with `trimesh.load(..., force="mesh")`. Vertices were merged and the volume compared with the original.
- **STEP round trip.** The solid was written to STEP and read back. Compared: volume, bounding box, validity.
- **Tessellation.** The solid was meshed at linear deflection of 10 % and then 1 % of the X extent (angular deflection 0.5 rad) and written to binary STL. The triangle count was taken from the file size.
- **Determinism.** The same Boolean was run in 3 separate processes and the output hashed (section 9).
- **Not done [NOT TESTED]:** multi-threaded scaling, Linux or macOS timings, Python 3.13 and 3.14 execution, models from real parts or scans, and statistical analysis of noise.
- **Harness faults found and corrected.** (1) The first CadQuery run built a hemisphere because `Solid.makeSphere` defaults to a 0 to 90 degree range. The sphere and box-sphere cases were rerun with the correct angles and only the rerun is reported. (2) My first OCP script used `HasErrors()`, which the OCP 8.0 binding does not expose, and a `Bnd_Box.Get()` call whose return type is not convertible to Python. Both were replaced (`IsDone()`, `CornerMin()` and `CornerMax()`). These are API changes between OCP series, not library defects, but they show that code written against OCP 7.9 may not run on 8.0.

## 9. Benchmark results

### 9.1 Mesh stack (trimesh 5.2.1 and manifold3d 3.5.5) [EXP]

Median time in milliseconds. "trimesh" is `trimesh.boolean.*(engine="manifold")`. "direct" is `manifold3d` called directly (mesh conversion excluded).

| Model (faces of A) | Union trimesh / direct | Difference trimesh / direct | Intersection trimesh / direct | Peak working set |
|---|---|---|---|---:|
| cube (12) | 0.6 / 0.2 | 0.4 / 0.2 | 0.3 / 0.1 | 50 MB |
| sphere (5,120) | 19.6 / 7.7 | 19.3 / 6.3 | 16.7 / 5.0 | 72 MB |
| cylinder (512) | 4.0 / 2.6 | 3.7 / 2.3 | 2.9 / 2.2 | 53 MB |
| box and sphere (12 and 5,120) | 9.7 / 4.3 | 8.3 / 2.5 | 8.8 / 2.7 | 58 MB |
| mech (3,524) | 30.2 / 23.1 | 32.4 / 21.8 | 32.4 / 23.1 | 73 MB |
| furniture (2,620) | 15.1 / 9.4 | 13.4 / 7.8 | 11.3 / 5.6 | 63 MB |
| large (327,680) | 476 / 234 | 449 / 179 | 486 / 123 | 1,212 MB |

- Every result mesh was watertight. The inclusion-exclusion residual was at most 2.1e-8, and 7.5e-11 for `large`.
- **Deviation from the exact shape.** The tessellation itself is the dominant error. For the 5,120-face sphere, the mesh volume is 4.17974 and the exact sphere is 4.18879 (0.22 % low). The mesh union of the two spheres is 6.7556 against 6.7686 for exact solids (0.19 % low). The mesh stack cannot be more accurate than its input tessellation.
- **Float32 input.** `manifold3d` takes vertex coordinates as `float32` (`vert_properties.dtype` is `float32`), so coordinates are quantised on the way in. For a value near 123, `float32` spacing is about 7.6e-6 **[INF]**.
- **Determinism.** Three separate processes produced identical SHA-256 hashes for the output arrays of the same Boolean (a pair of 81,920-face spheres, 117,008 result triangles), both direct and through trimesh. Same machine and build only **[EXP]**.

### 9.2 Solid stacks [EXP]

Median time in milliseconds for union, difference and intersection (U / D / I).

| Model | OCP direct (OCCT 8.0.1) | CadQuery 2.8.0 (OCCT 7.9) | build123d 0.13.0 (OCCT 8.0.1) |
|---|---|---|---|
| cube | 4.9 / 4.3 / 4.5 | 19.4 / 14.4 / 16.8 | 30.6 / 16.3 / 15.8 |
| sphere | 11.8 / 10.2 / 9.9 | 6.7 / 5.9 / 5.9 | 38.4 / 25.3 / 32.3 (**intersection result invalid**, see 11.3) |
| cylinder | 3.6 / 3.2 / 3.3 | 3.1 / 2.7 / 2.8 | 23.1 / 16.5 / 22.4 |
| box and sphere | 7.8 / 6.5 / 6.3 | 4.0 / 4.1 / 4.2 | 7.7 / 5.9 / 6.2 |
| mech | 71.4 / 64.1 / 62.3 | 41.4 / 36.6 / 36.8 | 69.9 / 68.4 / 80.0 |
| furniture | 17.5 / 14.9 / 16.5 | 11.4 / 9.6 / 9.2 | 21.7 / 17.6 / 15.5 |
| many_holes (100 holes) | 226.8 / 214.8 / 219.2 | 893.5 / 932.3 / 918.4 | 232.3 / 209.5 / 224.4 |
| `many_holes` model build time | 1.17 s | 2.89 s | 1.40 s |
| Peak working set (all cases) | 214 to 258 MB (204 after import) | 353 to 403 MB (342 after import) | 369 to 426 MB (355 after import) |

- The CadQuery `many_holes` Booleans were about 4 times slower than the other two. The cause was not investigated. The kernel version differs (7.9 against 8.0.1) and so does the wrapper, so the evidence cannot separate them.
- Cube timings for CadQuery and build123d include first-call warm-up in the first repeat. The median hides some of it.
- All union, difference and intersection results passed `BRepCheck_Analyzer` or `is_valid` with one exception (build123d sphere intersection). Inclusion-exclusion residuals were at most 2e-9, except the invalid result above (0.31).
- Exact sphere volume agreed with the analytic 4/3 pi r^3 to 2e-16 (relative).

### 9.3 STEP round trip [EXP]

| Model | STEP file (OCP) | Volume relative error after round trip | Bounding box change | Valid after read | Write / read time (OCP) |
|---|---:|---|---|---|---|
| cube | 15.5 KB | 0 | 0 | yes | 6.6 ms / 78 ms |
| sphere | 2.1 KB | 0 | 0 | yes | 4.3 ms / 23 ms |
| cylinder | 5.7 KB | 0 | 0 | yes | 5.3 ms / 27 ms |
| mech | 89.3 KB | 6.2e-15 | 0 | yes | 12.9 ms / 71 ms |
| furniture | 82.7 KB | 1.1e-12 | 0 | yes | 12.1 ms / 72 ms |
| many_holes | 394 KB | 4.7e-15 | 0 | yes | 43 ms / 220 ms |

CadQuery and build123d gave the same validity and volume errors of at most 1.1e-12.

### 9.4 Mesh loading of larger files [EXP]

For the 327,680-face sphere: binary STL 16.4 MB loaded in 0.54 s; OBJ 12.9 MB in 0.90 s (export 0.76 s); GLB 5.9 MB in 0.07 s. Volume relative error after load: 3.0e-10 (STL, GLB) and 7.9e-11 (OBJ).

### 9.5 Tessellating solids [EXP]

OCP, binary STL triangles at 10 % and 1 % linear deflection: sphere 306 and 450; furniture 1,690 and 1,954; many_holes 4,412 and 10,812. Meshing a solid is fast (under 0.1 s here). It produces the tessellated mesh that the mesh stack would take.

## 10. Geometry capability comparison

"V" means verified in this investigation (the experiment named in the cell). "D" means taken from documentation and not re-tested. "-" means not available as far as tested. "NT" means not tested.

| Capability | Trimesh | Manifold3D | OCP / OCCT | CadQuery | build123d |
|---|---|---|---|---|---|
| Load STL, OBJ, GLB | V: all three (and PLY) | NT. The README says its OBJ I/O is limited and recommends Trimesh [DOC]. | NT for loading. `StlAPI_Reader` exists. | NT | NT |
| Write STL | V | - | V (`StlAPI_Writer`) | V | V |
| Write GLB | V | - | NT (class `RWGltf_CafWriter` present) | NT | V (`export_gltf`; validated, see section 12) |
| Inspect vertices, faces, bounds, volume | V | V (`to_mesh`, `volume`, `num_tri`) | V (bounds via `Bnd_Box`, volume via `GProp`) | V | V |
| Validate mesh: watertight, winding, degenerate faces | V (`is_watertight`, `is_winding_consistent`, `is_volume`, `nondegenerate_faces`) | V (`status()` enum such as `NotManifold`, `NonFiniteVertex`) | - | - | - |
| Mesh Boolean | V, through the `manifold3d` engine (needs it installed) | V | NT (OCCT works on B-rep shapes, not on arbitrary meshes) | - | - |
| Mesh repair | V partly (below) | NT. README documents a `Merge` function for slightly non-manifold input [DOC]. | - | - | - |
| Mesh simplification | V with `fast-simplification` installed (quadric) | V (`simplify(tolerance)`) | NT | NT | NT |
| Exact solid model | - | - | V | V | V |
| Solid Booleans (union, cut, intersection) | - | - | V | V | V (one wrong result, 11.3) |
| STEP export and import | - (no STEP exporter; import only with `cascadio`) | - | V | V | V |
| Geometry validity check | mesh checks only | `status()` | V (`BRepCheck_Analyzer`) | V (`isValid`) | V (`is_valid`) |

**Mesh repair findings (Trimesh, V).** On a unit box with a defect:

| Defect | Operation | Result |
|---|---|---|
| 1 missing triangle (open) | `repair.fill_holes` (needs `networkx`) | watertight, volume 1.0 |
| 2 missing triangles (one face) | `fill_holes` | watertight, volume 1.0 |
| All triangles reversed (volume -1) | `repair.fix_inversion` | volume +1.0 |
| 1 flipped triangle | `repair.fix_winding` and `fix_normals` (need `networkx`) | winding consistent, volume 1.0 |
| Every face listed twice | `update_faces(unique_faces())` | 12 faces, volume 1.0 |
| 1 zero-area face added | `update_faces(nondegenerate_faces())` | 12 faces, volume 1.0 |
| Triangle soup (36 vertices) | `merge_vertices()` | 8 vertices, watertight |
| Two overlapping boxes in one mesh (self-intersection) | none | `is_watertight` and `is_volume` report **true**, volume 2.0. Nothing detects the overlap. |
| Two boxes touching at one vertex | none | reported watertight and `is_volume`, volume 2.0 |

Repair is an explicit function call in all cases above. Nothing was repaired silently. Repairs that need `networkx` fail with `ModuleNotFoundError` when it is missing.

**Simplification findings (V).** Unit icosphere with 20,480 faces:

| Method | Setting | Faces | Volume change | Note |
|---|---|---:|---:|---|
| `manifold3d` `simplify` | tolerance 1e-4 | 20,480 | 5e-10 | no reduction |
| | 1e-3 | 5,120 | 0.16 % | |
| | 1e-2 | 1,868 | 1.15 % | |
| | 5e-2 | 382 | 7.3 % | |
| `trimesh` quadric (with `fast-simplification`) | keep 50 % | 10,240 | 0.03 % | max vertex radius error 0.001 |
| | keep 10 % | 2,046 | 0.19 % | max vertex radius error 0.004 |

All results stayed watertight. The vertex radius error is measured on the remaining vertices only, so it understates surface deviation. `manifold3d` has no target-count decimation (no attribute with "decimat" or "target" in `Manifold`). The two methods have different controls (tolerance against face-count ratio), so this is a trade-off, not a ranking.

## 11. Boolean robustness findings

All cases used a unit box A unless stated. Expected volumes are exact. "Correct" means within 1e-4 (mesh) or 1e-6 (solid) relative to max(1, expected). "Silent" means no exception and no error status was raised to the caller. Raw output was checked against the expected value.

### 11.1 Valid input geometry [EXP]

| Case | Trimesh (manifold engine) | `manifold3d` direct | OCP (OCCT 8.0.1) |
|---|---|---|---|
| Disjoint | correct | correct | correct |
| Fully contained | correct | correct | correct |
| Partial overlap | correct | correct | correct |
| Identical | correct | correct | correct |
| Face-touching (coplanar shared face) | correct | correct | correct |
| Coplanar top faces | correct | correct | correct |
| Overlap of 1e-5 | correct | correct | correct |
| Overlap or gap of 1e-9 | treated as touching (below `float32` resolution) | same | treated as touching within 1e-7 tolerance; union volume 1.999999999 (overlap) and 2.000000001 (gap) |

CadQuery 2.8.0 and build123d 0.13.0 also returned correct, valid results for the seven geometric cases above that were repeated through them (disjoint, contained, partial, identical, touching, coplanar top, 1e-5 sliver). The 1e-9 cases were not repeated through the wrappers.

### 11.2 Degenerate and invalid input [EXP]

| Input A | Trimesh | `manifold3d` direct | OCP (OCCT 8.0.1) |
|---|---|---|---|
| Box plus 2 zero-area triangles (repeated index) | exception: `ValueError: Not all meshes are volumes!` | correct result | n/a |
| Box plus 1 collinear triangle | exception | status `NotManifold`; **silent empty result** (volume 0, expected 1.875) | n/a |
| Empty mesh | exception | no error; treated as the empty set (union is B) | null shape: `IsDone()` false, null result (safe failure) |
| Single triangle | exception | status `NotManifold`; **silent empty result** | n/a |
| NaN vertex | exception | status `NonFiniteVertex`; **silent empty result** | n/a |
| Every face duplicated | exception | status `NoError`; **silent wrong volume** (union 2.75, expected 1.875) | n/a |
| One triangle missing (open box) | exception | status `NotManifold`; **silent empty result** | open shell (5 of 6 faces): union `IsDone()` false (null result); difference and intersection `IsDone()` true with plausible volumes (0.729, 0.021), **silent** |
| All triangles reversed (inside-out) | exception | status `NoError`; **silent negative volumes** (union 0.125, difference -0.875) | reversed solid: `IsDone()` true, shape valid, **negative volumes** (union -0.875) |
| Two overlapping boxes in one mesh or compound | **accepted**, plausible result (union 2.156) | **accepted**, same result | **accepted** (union 2.156), valid |
| Boxes touching at one vertex | **accepted** | **accepted** | n/a |
| Open quad (surface) | exception | status `NotManifold`; **silent empty result** | n/a |
| Closed box as triangle soup (unmerged vertices) | exception | status `NotManifold`; **silent empty result** | n/a |
| Zero-thickness box | n/a | n/a | exception at construction (`Standard_DomainError`) |
| Solid made from an open shell | n/a | n/a | **not completed**: my harness used an OCP cast that does not exist in this binding |

**What this shows [INF].** Trimesh's `boolean` wrappers refuse any input that is not `is_volume`, which is safe but also rejects benign inputs (zero-area triangles). Direct `manifold3d` reports its verdict only through `status()`, and an application that does not check it gets an empty or wrong mesh. Neither library detects self-overlapping input. OCCT's `IsDone()` and `BRepCheck_Analyzer` do not flag a reversed solid, an open shell used as an argument, or a self-overlapping compound. No tested library silently repaired an input. The SDK therefore has to run its own pre-checks (finite coordinates, non-empty, closed, consistently oriented, positive volume, no duplicate faces) and post-checks (validity, expected volume relation), and must not trust `done` or "no exception" as success.

### 11.3 A wrong result from a wrapper [EXP]

With build123d 0.13.0, `Sphere(1.0) & (Pos(0.8, 0.3, 0.2) * Sphere(1.0))` returned a shape with `is_valid` false and a volume equal to the whole sphere (4.18879), three times in a row. The correct volume is 1.60894. Raw OCP `BRepAlgoAPI_Common` called on the same underlying shapes returned 1.60894, valid. The union and difference of the same operands were correct. `clean()` did not change the result. A sphere of radius 1 against a sphere of radius 0.9999 at the same offset returned 4.1875, which cannot be right. The cause was not investigated, and a defect in my use of the API cannot be ruled out, although the operator is the documented form. It is reported as an observation for upstream confirmation, not as a confirmed bug. The practical conclusion holds either way: Boolean results must be validated by the SDK.

## 12. Format interoperability findings

**Method [EXP]:** a 642-vertex, 1,280-face sphere of radius 123.456789012345 with 1e-3 noise added to the vertices (so coordinates are not round), units set to millimetres, a name, nested metadata and a red face colour, written and reloaded by Trimesh (mesh-full environment). For each file, a small independent reader (pure Python plus NumPy, written for this test, not Trimesh) re-parsed the vertices. GLB output was also checked with the Khronos glTF-Validator (npm `gltf-validator` 2.0.0-dev.3.10).

| Format | Max vertex deviation after round trip | Units preserved | Colour preserved | Metadata | Independent check |
|---|---|---|---|---|---|
| STL (binary) | 5.3e-6 (`float32`) | no | no | header and name only | Pure-Python parse: file length equals 84 + 50 x triangles, 1,280 triangles, deviation 5.2e-6 |
| OBJ | 8.3e-9 | no | yes (as vertex colours, through `scipy`) | name only | Parse: 642 vertices, 1,280 faces, deviation 8.3e-9 |
| GLB | 5.3e-6 (`float32`) | **only inside Trimesh** (see below) | yes | kept in glTF `extras` | glTF-Validator: 0 errors, 0 warnings, 3 hints (`BUFFER_VIEW_TARGET_MISSING`). Own parse: valid header and length, deviation 5.2e-6 |
| PLY | 5.3e-6 | no | yes | partial | Not independently parsed |

- **Units and GLB.** Trimesh wrote the raw millimetre numbers into the GLB and stored `"units": "mm"` in `extras`. The glTF 2.0 specification defines linear distances as metres and +Y as up **[DOC]**. A reader that ignores `extras` would see a model 1,000 times too large **[INF]**.
- **Contrast with the OCCT glTF writer.** build123d's `export_gltf` wrote a 10 x 20 x 30 mm box as 0.01 x 0.03 x 0.02 in the file, which Trimesh read back as metres: a scale of 0.001 and an exchange of the Y and Z axes. The glTF-Validator found 0 errors, 0 warnings and 6 information messages (`UNUSED_OBJECT`) for it. So two GLB writers handled units and axes differently.
- **STL.** The format has no units, colours or materials **[DOC]**. Manifold's README advises against STL for manifold meshes because topology is lost **[DOC]**. A closed box stored as an unmerged triangle soup, which is how STL stores geometry, was not watertight until `merge_vertices()` was called (section 10).
- **STEP and Trimesh.** Trimesh alone cannot import or export STEP: `load` raised `ModuleNotFoundError: cascadio`, and `export("x.step")` raised `ValueError: step exporter not available`. With `cascadio` 0.1.1, `trimesh.load` of a STEP file returned a scene in metres (the 10 x 20 x 30 mm box measured 0.01 x 0.02 x 0.03). The mesh volume was 5.9999996e-6 (relative error 6.7e-8, `float32`), and the mesh was **not** watertight as loaded (merging vertices was not tried) **[EXP]**.
- **STEP units [EXP].** The STEP file carries its unit (`.MILLI.,.METRE.` by default, `.METRE.` when written with `write.step.unit=M`). OCCT converts to millimetres on reading by default (a box of 10 x 20 x 30 read back as 10 x 20 x 30). Setting `xstep.cascade.unit=M` read it as 0.01 x 0.02 x 0.03. A file written in metres and read with the default had its numeric size restored to 10 x 20 x 30. Unit handling is explicit but depends on process-wide OCCT parameters, which matters for thread safety **[INF]**.
- **STEP labels and colours [EXP].** build123d wrote an assembly of two parts with labels ("assembly", "base_block", "pin") and colours (red, green) to STEP and read it back. Child labels and colours came back identical and the volume was identical. The assembly colour was not preserved on the top-level compound (`None`). All three label strings were present in the file text.
- **Independent STEP reader [NOT TESTED].** No STEP reader independent of OCCT was available in the test environment. `cascadio` also uses OCCT. The STEP round trips therefore prove consistency of OCCT with itself, not interoperability with other CAD systems. The file header and schema (`AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }`, AP214) were inspected as text.
- **Not tested:** 3MF, material and texture fidelity beyond a single colour, other metadata, and GLB written by a source other than Trimesh and OCCT.

## 13. Licensing assessment

**This section is a technical reading, not legal advice, and it does not approve any technology for distribution.** D-01 (the ShapeIn3D licence) is open, and `LICENSE` was not touched. The repository audit (`docs/LICENCE_PROVENANCE_AUDIT.md`) considers Apache-2.0 as a possible licence. This section is therefore written as a conditional compatibility assessment: it asks what would need review if ShapeIn3D were to link, bundle or redistribute each component.

| Component | Declared licence | Evidence | Relevant observations |
|---|---|---|---|
| trimesh 5.2.1 | MIT | [EXP] wheel metadata and `LICENSE.md` | Pure Python. Low obligation: keep the notice. |
| manifold3d 3.5.5 | Apache-2.0 | [EXP] wheel metadata and `LICENSE` (Apache text) | Compiled extension. The README says Manifold has no required dependencies and lists TBB and nanobind as optional [DOC]. Which third-party code is statically linked into the shipped `.pyd` was **not inspected**; no third-party notice file ships in the wheel. |
| numpy 2.5.5 | `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0` | [EXP] wheel metadata | Required by trimesh and manifold3d. Ships its own licence files. |
| cascadio 0.1.1 | MIT (wrapper) | [EXP] wheel metadata | It wraps OCCT. The wheel ships only `LICENSE-cascadio.md`. How OCCT is linked into the 97 MB environment was not inspected. |
| Open CASCADE Technology 7.9 and 8.0 | LGPL-2.1 with the "Open CASCADE exception" | [DOC] OCCT wiki, README, SPDX `OCCT-exception-1.0` | The exception lets you distribute object code that incorporates OCCT header material under terms of your choice, if you give prominent notice that it uses OCCT. It does not remove LGPL obligations for the OCCT library itself. |
| cadquery-ocp(-novtk) 7.9.3.1.1 and 8.0.1.1.0 | metadata says `Apache-2.0` | [EXP] | The wheels contain OCCT libraries (`TK*.dll`, 71 DLLs in `.libs`, built with delvewheel which renames them with hashes) but **no licence or notice file at all** in the dist-info. The metadata licence describes the binding, not the OCCT binaries. |
| Other libraries bundled in the OCP wheels | not individually researched | [EXP] file names and embedded strings | Includes `FreeImage` (contains the strings "FreeImage" and "LibRaw"), `raw` (contains "LibRaw"), `freetype` 2.12.1, `lcms2` 2.19, OpenEXR, Imath, libwebp, libtiff, libpng, jpeg, zlib, zstd, lzma and others. FreeImage is dual-licensed: GPL-2.0 or GPL-3.0, or the FreeImage Public License (FIPL), at the user's choice. Using it requires distributing the chosen licence text and an acknowledgement **[DOC]**. LibRaw is licensed under LGPL-2.1 or CDDL-1.0 **[DOC]**. Whether the bundled FreeImage build is used under FIPL or a GPL is not stated in the wheel. |
| cadquery 2.8.0 | Apache-2.0 (as `Apache Public License 2.0`) | [EXP] metadata | Its transitive tree includes `casadi` 3.8.2 (**LGPL-3.0-or-later**), `vtk` (BSD), `numba` (BSD), `llvmlite` (BSD-2-Clause and Apache-2.0 with LLVM exception), `nlopt` (MIT), `trame` packages (Apache-2.0, MIT, BSD). |
| build123d 0.13.0 | Apache-2.0 | [EXP] metadata | Transitive tree includes `certifi` (**MPL-2.0**) and `ocpsvg` 0.7.0, whose package metadata declares **no licence**. The rest were permissive in metadata (MIT, BSD, Apache-2.0, PSF-2.0, MIT-CMU). |
| trimesh[easy] extras | mixed | [EXP] metadata | `vhacdx` declares no licence in metadata. `embreex` has a long licence text. `mapbox_earcut` is ISC. Others permissive. |
| pythonocc-core | LGPL (v3 or later in source headers) | [DOC] project page and source headers | Not installable from PyPI. Not tested. |

**Questions requiring legal review before any distribution [OWN, REC]:**

1. **Stance on LGPL components (D-01).** OCCT is LGPL-2.1-only plus an exception. LGPL-2.1 and Apache-2.0 are generally discussed as combinable when OCCT is a separate, replaceable shared library, but that depends on how the SDK is distributed and whether users can relink or replace the OCCT DLLs. Hash-renamed DLLs inside a wheel may complicate replacement. This needs counsel.
2. **Missing licence texts in the OCP wheels.** A wheel that bundles LGPL-2.1 and other third-party binaries but ships no licence or notice file raises the question of who is responsible for the notices when ShapeIn3D lists the wheel as a dependency or redistributes it.
3. **FreeImage and LibRaw inside the OCP wheels.** GPL, LGPL and CDDL alternatives exist for these libraries. Which terms apply to the bundled copies is unknown to this investigation.
4. **CadQuery's `casadi` (LGPL-3.0+) and build123d's `certifi` (MPL-2.0).** These are transitive and avoidable by not depending on those packages.
5. **`manifold3d` static components.** Needs a look at the shipped binary's third-party notices.
6. **Dependency versions can change licences.** The checks here are for the versions installed on 2026-11-17.

**Conditional compatibility reading [INF, REC]:** the mesh stack (Trimesh MIT, Manifold Apache-2.0) is the simplest to reason about under a permissive project licence. Anything involving OCCT needs the LGPL review above. The repository audit (`docs/LICENCE_PROVENANCE_AUDIT.md`, action A-10) already requires repeating its dependency and similarity checks before geometry libraries are added.

## 14. Security assessment

### 14.1 Experiments on untrusted-style inputs [EXP]

Each probe ran in its own process on Windows. "Peak" is the peak working set.

**Trimesh 5.2.1 (mesh environment, trimesh and manifold3d, unless noted):**

| Input | Outcome |
|---|---|
| Binary STL, header claims 4,294,967,295 triangles, file has 134 bytes | Without `charset_normalizer`: `ModuleNotFoundError`. With it installed (mesh-easy): loaded as an **empty mesh** (0 faces, 0.96 s, no error). |
| Binary STL, header claims 1,000,000 triangles, one triangle present | loaded as an **empty mesh**, no error |
| Truncated ASCII STL | loaded as an **empty mesh**, no error |
| ASCII STL with `nan` and `inf` coordinates | loaded with 1 face and **non-finite vertices**, no error |
| 5 KB random bytes saved as `.stl` | Without `charset_normalizer`: `ModuleNotFoundError`. With it: **empty mesh**, no error. |
| Valid binary STL, 1,000,000 triangles (50 MB) | loaded in 0.67 s; peak 492 MB (46 MB before): about 9.8 times the file size |
| Valid OBJ, 500,000 faces (55 MB) | loaded in 8.2 s; peak 390 MB: about 7 times the file size |
| OBJ face index 999,999,999 | `IndexError` |
| OBJ with an out-of-range negative index (`-99`; a zero index was also present) | `IndexError` |
| GLB accessor `count` of 2,000,000,000 with a 36-byte buffer | `ValueError: cannot reshape array` (safe, no allocation) |
| GLB header length 0x7FFFFFFF but a short file | loaded as an **empty mesh** (no error) |
| GLB JSON chunk nested 100,000 levels | `RecursionError` (a Python exception, not a crash) |
| GLB with a node cycle (A -> B -> A) | loaded as an empty mesh (no hang) |
| `.glb` and `.gltf` external buffer URI that points outside the file's directory (`../..`) | `ValueError: ... escapes resolver root` (path traversal blocked by Trimesh 5.2.1) |

**OCCT STEP reader (OCP 8.0.1) [EXP]:**

| Input | Outcome |
|---|---|
| Empty file, truncated header, 5 KB random bytes, 20 MB string value | read status "not done" in under 25 ms; no crash |
| Self-referencing entity, two-entity reference cycle, dangling and overflowing entity numbers, `1.0E999999` and `NaN` coordinates | read status "done", 0 roots, null shape; no crash or hang |
| 200,000 `CARTESIAN_POINT` entities (10.6 MB) | 0.39 s; peak 295 MB |
| Chain of 100,000 entities (3.2 MB) | 0.36 s; peak 349 MB |
| **Parentheses nested 20,000, 50,000, 100,000 or 200,000 deep (40 KB to 400 KB)** | **process terminated with exit code 0xC00000FD (stack overflow)** every time. Nesting of 1,000 and 5,000 was handled. |

These peaks include the OCP import (about 190 MB). The 16 MB baseline in the raw output was taken before the import.

The crash is native: no Python exception was raised, and the interpreter did not get to handle it. It happened on Windows, where the main thread stack is small by default. Linux and macOS were not tested, and their stack sizes differ **[INF]**.

### 14.2 Risk analysis [REC]

- **Native parsers can kill the process.** The STEP crash shows that a small hostile file can terminate the process that reads it. If that process is the application server, the result is denial of service. STL, OBJ and GLB parsing in Trimesh runs in Python and NumPy, so the failures seen were Python exceptions, but NumPy and `manifold3d` are native code too.
- **"Loaded" does not mean "valid".** Several malformed files returned an empty mesh, and one returned non-finite coordinates, without any error. The SDK must reject empty, non-finite and index-out-of-range results explicitly.
- **Memory grows with file size.** The 50 MB STL needed about 10 times its size. Limits must be set on declared counts and file size before parsing, because a 134-byte STL header can claim 4 billion triangles (Trimesh did not allocate for it, but another reader might).
- **Behaviour depends on installed extras.** Missing `charset_normalizer`, `scipy` or `networkx` changes whether a call raises or returns something. Pin and test the exact extras.
- **Native vulnerabilities.** OCCT, `manifold3d` and the bundled image libraries (FreeImage, LibRaw, libtiff, libpng and others) are large native code bases. No vulnerability scan was run **[NOT TESTED]**. Fuzzing was not run.

### 14.3 Recommended controls and starting limits [REC]

The numbers below are starting points derived from the measurements above and have not been tuned. They need owner review (and probably a lower cap for the hosted case).

1. **Reject before parsing:**
   - Total upload size: mesh formats 50 MiB, STEP 20 MiB (the 20 MB STEP string was read in 22 ms, but entity counts matter more than size).
   - Binary STL: require `file_size == 84 + 50 * n` and `n <= 1,000,000`.
   - GLB: header length equals file length, JSON chunk at most 1 MiB, and for each accessor `count * component size * components` must fit inside its buffer view.
   - OBJ: cap the number of `v` and `f` lines at 1,000,000 and check indices while reading.
   - STEP: cap maximum parenthesis nesting depth (a pre-scan at a few hundred levels would have avoided the crash) and the entity count (500,000).
2. **Run native parsers and Booleans in a separate, killable process** with a wall-clock timeout (30 s as a starting point) and a memory cap (2 GiB as a starting point; Windows Job Objects or Linux `RLIMIT_AS` or cgroups). This is the only control that survives a stack overflow. In-process threads or `try/except` cannot.
3. **Check after loading:** non-empty, all coordinates finite, face indices within range, vertex and face counts within the limits, bounding box within a sane range, then the mesh pre-checks of section 11.2.
4. **Check after each operation:** result valid (`status()` or `BRepCheck_Analyzer`), result non-empty when the operation should give one, and the volume relations of section 9.
5. **Never follow external references** in glTF or STEP. Trimesh 5.2.1 blocked path escape in the test, but the SDK should set this as a rule, not rely on a library default.
6. **Do not import native libraries at SDK import time.** This also reduces exposure.
7. **Run a vulnerability scan and a short fuzz campaign** before accepting uploads from the internet. Not done here.

## 15. Proposed SDK architecture

This is a proposal only. Nothing below was implemented.

```text
shapein3d.contracts      Pure 3D value contracts. Where they live is the separate D-02 decision.
shapein3d.geometry       Protocols, SDK-owned representations, limits, validators. Imports no third-party geometry library.
shapein3d.geometry.adapters (or a separate package; see below)
    mesh adapter         Optional: implements the mesh protocols with trimesh and manifold3d.
    solid adapter        Conditional, deferred: implements solid protocols with OCP.
shapein3d.compiler       Later: depends on the geometry protocols only.
shapein3d.verification   Later: depends on the geometry protocols and the validators only.
shapein3d.exporters      Later: depends on the geometry protocols only.
```

Rules [REC]:

1. **No third-party type crosses a protocol.** The SDK protocols exchange SDK-owned types: immutable vertex and triangle data, plain Python numbers or tuples, bytes. NumPy arrays are an adapter-internal detail. This follows constraint 12.
2. **Lazy, function-level imports** of `trimesh`, `manifold3d` and `OCP`, only inside adapter modules, mirroring the existing Pillow rule in `tests/test_import_boundaries.py` (Pillow is allowed only in `intelligence/images.py` and only inside functions). The boundary test would gain equivalent rules for the new libraries. That change is not made here.
3. **Importing `shapein3d` or `shapein3d.geometry` must not import any optional geometry library.** A missing extra yields a clear SDK error at the point of use, never an `ImportError` at import time.
4. **Protocols are small and capability-oriented**, for example: load a mesh from bytes with limits; validate; Boolean; simplify; tessellate a solid; read or write STEP. An adapter implements only what its library supports, and the SDK reports the others as unsupported.
5. **Validation lives in `geometry`, not in the adapters.** The SDK's pre-checks and post-checks (sections 11 and 14) are applied by SDK code around every adapter call, so behaviour does not depend on which library is installed.
6. **Parsing and Booleans run through a process-isolation runner** (section 14.3). The SDK API stays synchronous. A synchronous call can wait on a worker process.
7. **Dependency direction.** `geometry` may import `core` and `contracts` today. Allowing `compiler`, `verification` and `exporters` to import `geometry` is a future change to `ALLOWED_IMPORTS`, to be made when those packages are designed.
8. **Where the adapters live** (inside `geometry` or in a separate distribution so a heavy native dependency never sits in the base wheel) is open. A separate distribution would make licence and security boundaries clearer; the cost is a second package to build and version. This is for the owner (section 23).

## 16. Recommended mesh technology

**[REC] Trimesh plus Manifold3D, behind SDK-owned mesh protocols, as optional dependencies.**

Evidence for: small install (3 packages, 58 MB); fast imports (0.45 s); Boolean times of 0.1 to 0.5 s at 327,680 faces; watertight outputs with inclusion-exclusion residuals of at most 2.1e-8; permissive licences; wheels for Windows, Linux and macOS on x86_64 and arm64 for Manifold, pure Python for Trimesh; deterministic output in a 3-process check.

Evidence against, which the SDK has to cover:

- Both require NumPy (section 19).
- Inputs must be validated by the SDK. The direct Manifold API fails silently (11.2) and the Trimesh wrapper is conservative (it rejects benign zero-area faces). A decision is needed on whether the SDK calls Manifold directly after its own validation or goes through Trimesh's wrapper.
- Trimesh's feature set depends on optional packages (`networkx`, `scipy`, `charset_normalizer`, `fast-simplification`). Only those the SDK needs should be allowed, and the SDK should test the exact set.
- Trimesh loaders can return empty or non-finite meshes without error (14.1).
- `float32` input to Manifold limits coordinate precision to about 1e-7 relative.
- Trimesh alone has no STEP.
- The Trimesh licence file names one copyright holder. The number of maintainers was not investigated, so project continuity is an open question. Manifold3D is maintained under the `elalish/manifold` project and is used by Blender, OpenSCAD and others **[DOC]**.

Alternatives for the SDK's own use of Trimesh: use Trimesh only for loading and exporting and call Manifold directly, or write the few loaders the SDK needs. Both are decisions for the design task that follows, not this one.

## 17. Recommended solid CAD technology: defer

**[REC] Defer the solid CAD decision**, and record the conditional preference below.

Why defer:

- **The requirement is open.** Whether PartScout needs exact STEP import, export or Booleans, or only reading STEP into a mesh, has not been stated. If the need is to read STEP files into meshes, `cascadio` or OCP tessellation is far lighter than a full CAD stack (97 MB against 660 to 1,145 MB).
- **The licensing path depends on D-01.** OCCT is LGPL-2.1 with an exception, and the OCP wheel ships no licence files (section 13).
- **Platform coverage depends on D-14.** OCP wheels cover Windows x64, Linux and macOS on 64-bit, but not Windows arm64, musllinux, free-threaded Python or Python 3.15.
- **The OCP API changes between series** (section 8, fault 2). A pinned adapter is possible, but the SDK would own a migration cost on each OCP major version.

Conditional preference if a solid stack is later required:

| Option | For | Against |
|---|---|---|
| **A thin SDK-owned adapter over `cadquery-ocp-novtk`** (preferred) | 167 MB and 2 packages. No NumPy, SciPy, VTK or Numba. Import 0.55 s. Correct results in every valid-geometry test. No Python dependency tree to audit (the bundled native libraries still need review). | The SDK writes and maintains the OCP calls (this investigation used about twenty OCP classes and functions for modelling, Booleans, STEP, volume, bounds, validity and tessellation). OCP-specific knowledge is needed. Labels and colours in STEP were not tested with OCP directly. They would need XCAF document handling **[INF]**. |
| build123d | Convenient API. STEP labels and colours worked. 661 MB, 57 packages. | One wrong Boolean result observed (11.3). Heavy tree (SciPy, scikit-learn, sympy, ipython, requests). One transitive dependency declares no licence and one is MPL-2.0. Import 4.3 s. Python `<3.15`. Needs OCP 8.0.x. |
| CadQuery | Mature API. | 1,145 MB, 44 packages. Pulls `vtk`, `numba`, `casadi` (LGPL-3.0+). Pinned to the older OCP 7.9. No numba wheel for Intel macOS (inference). Import 2.2 s. First import 32 s. |
| pythonocc-core | Direct OCCT binding. | Not installable with pip (conda only). Not tested. |

The SDK should not expose CadQuery, build123d or OCP types in any case.

## 18. Optional dependency layout (proposal)

Not implemented. Names are placeholders. Version ranges would be set when the extras are created, using the versions in section 5 as the tested baseline.

| Extra | Contents | Purpose |
|---|---|---|
| (base) | `pydantic`, `idna` | Unchanged. No geometry library. |
| `mesh` | `trimesh`, `manifold3d`, `numpy` | Mesh loading, validation, Booleans |
| `mesh-repair` | `networkx`, `fast-simplification` (and `scipy` only if colour export is needed) | Hole filling, winding repair, quadric simplification |
| `step-import` | `cascadio` (pulls Trimesh and NumPy) | Read STEP into meshes, if a full CAD stack is not needed |
| `cad` | `cadquery-ocp-novtk` | Deferred. Solid modelling and STEP through an SDK adapter. |

Constraints [REC]: pin an upper bound for each (`trimesh<6`, `manifold3d<4`, `cadquery-ocp-novtk<8.1`); keep `numpy` constrained as one range across extras to avoid resolver conflicts; document that `cad` is unavailable on platforms without OCP wheels.

## 19. NumPy dependency implications

**[EXP]** `trimesh` requires `numpy>=1.21`; `manifold3d` requires `numpy>=1.26.0b1` on Python 3.12 or later; `cadquery-ocp-novtk` requires no NumPy; `build123d` requires `numpy>=2,<3`; `cadquery` pulls NumPy through SciPy and others.

**[INF]** Consequences:

- Any mesh extra implies NumPy. NumPy 2.5.5 adds 31 MB plus 20 MB of bundled native libraries on Windows **[EXP]**, and its ABI requirements constrain every other native package in the same environment.
- A mandatory NumPy dependency in the base install would enlarge it with no benefit to the contracts, ingestion or intelligence layers. The current base is Pydantic and idna.
- If the SDK's own value types (D-02) hold vertex and triangle data as plain tuples of numbers, they need no NumPy, and NumPy stays inside the adapters. This costs conversion time for large meshes. The 327,680-face case has about 164,000 vertices, so conversion is not free.
- **[OWN]** D-07: whether NumPy is mandatory or optional. This evidence suggests it can stay optional if SDK value types are NumPy-free.

## 20. Supported-platform limitations

- **Executed [EXP]:** Windows 11 x64, Python 3.12.10, CPython. Nothing else.
- **Wheel existence only [EXP: metadata]:** sections 7 and 18. Existence is not proof that the code runs correctly on that platform.
- **Python 3.14 [EXP, resolution only]:** wheels resolved. Not run.
- **Not covered by any tested candidate (from the wheel lists):** OCP on Windows arm64, musllinux and free-threaded Python. Manifold has no musllinux wheel listed. Python 3.15 is excluded by the OCP and build123d metadata (`<3.15`); Manifold lists cp315 wheels.
- **SDK floor:** `requires-python >=3.12` is compatible with all tested candidates. An upper bound would apply to any extra that includes OCP.
- **Behaviour differences expected but not measured [INF]:** thread stack size on Linux and macOS for the STEP crash; timings; `float32` handling; filesystem and path behaviour in glTF loading.
- **Free-threaded Python:** Manifold documents support [DOC]. Nothing else was checked.

## 21. Rejected and not-recommended alternatives

| Alternative | Reason (evidence) |
|---|---|
| **Single integrated stack (Option C)** using only OCCT for everything | OCCT works on B-rep shapes. Mesh Booleans on arbitrary triangle meshes through OCCT were not tested. The mesh stack's size, speed and licences are much better for mesh work (sections 6 and 9). The evidence does not show that one stack covers both. |
| **Single integrated stack** using only the mesh stack | It cannot read or write STEP and has no exact solids (sections 10 and 12). It does not meet a STEP requirement if one exists. |
| **CadQuery as a dependency** | 1,145 MB and 44 packages. Pulls `vtk`, `numba`, `casadi` (LGPL-3.0+). Pinned to OCP 7.9. First import 32 s (section 6). |
| **build123d as a dependency** | 661 MB and 57 packages. One invalid and wrong Boolean result observed. One transitive dependency without a declared licence. Python `<3.15` (sections 6, 11.3, 13). |
| **pythonocc-core** | Not available through pip. Out of line with the SDK's pip-extras model. Not tested. |
| **`trimesh[easy]` as the mesh extra** | 32 distributions and 282 MB for features that the SDK does not need on day one (section 6). Choose specific extras. |
| **OCCT through `cascadio` for all CAD work** | Import only, and it returns tessellated meshes. No exact solids (section 12). |
| **Silent input repair before Booleans** | Forbidden by the brief. Also unnecessary: explicit, opt-in repair functions exist (section 10). |

Alternatives that were **not** evaluated (so not rejected on evidence): Open3D, PyMeshLab, CGAL bindings, libigl, PyVista, MeshLab, FreeCAD, gmsh, Blender. The brief limits additional candidates to those that address a concrete gap; no gap required them.

## 22. Risks and unresolved questions

1. **Licence review (high).** Section 13. Cannot be closed by technical work.
2. **Native crash and denial of service (high).** Section 14. Mitigation needs process isolation and pre-scan limits that do not exist yet.
3. **Silent wrong results (high).** Sections 11.2 and 11.3. Needs the SDK's own validation layer and tests with these cases.
4. **Test coverage of this investigation (medium).** One machine, one OS, one Python version. No Linux, macOS, ARM or Python 3.13 and 3.14 execution.
5. **Benchmark limits (medium).** Synthetic models. Mesh models were built by Manifold. Single-machine timing noise not quantified. Large CAD assemblies and real scans were not tested.
6. **Library continuity (medium).** Trimesh maintainer depth was not investigated. OCP tracks OCCT releases and changes its API between series (section 8). `manifold3d` and `trimesh` released on 2026-11-12 and 2026-11-13, so the versions tested are days old. Behaviour of future versions is unknown. Pin and re-test.
7. **OCCT global state (medium).** Units on STEP read and write are process-wide parameters. Concurrent use by threads was not tested **[NOT TESTED]**.
8. **Unverified claims in this ADR.** (a) the cause of the 32 s first import; (b) the cause of the slower CadQuery `many_holes` Booleans; (c) the cause of the build123d wrong result; (d) the licence status of the bundled FreeImage and LibRaw copies; (e) the statically linked components of `manifold3d`.
9. **Open question:** does PartScout need exact STEP, or only STEP-to-mesh? Does SpaceFit need anything beyond meshes and GLB?
10. **Open question:** which coordinate system and unit should the SDK use internally (D-05)? The evidence shows that glTF is metres and +Y up, STEP carries units with millimetres as the OCCT default, STL has none, and the two GLB writers tested disagreed on units and axes (section 12).

## 23. Owner decisions required before implementation

None of these is decided by this ADR. The recommendations are conditional.

| ID | Decision | What this ADR contributes | Needed before |
|---|---|---|---|
| **D-01** | ShapeIn3D project licence and stance on LGPL components | Section 13 lists which components involve LGPL, MPL, GPL-or-alternative libraries or missing licence files. The mesh stack has none of these. | Any solid CAD work, any release that bundles OCP |
| **D-02** | Whether pure 3D value types belong in `contracts` or `geometry` | Section 15 and 19: NumPy-free value types keep NumPy out of the base. | Before pure 3D value types are implemented |
| **D-04** | Geometry technology stack | Sections 16 and 17: mesh stack recommended as the first candidate; solid CAD deferred, with a conditional preference for a thin OCP adapter. | Before any geometry dependency is added |
| **D-05** | Coordinate system, handedness, up axis, default unit | Section 12 observations. Formats disagree; the SDK must define its own and convert at the adapter boundary. | Before value types or adapters are implemented |
| **D-07** | NumPy mandatory or optional | Section 19: NumPy is required by every mesh candidate and not required by OCP. It can stay optional if value types are NumPy-free. | Before the first geometry extra is added |
| **D-14** | Supported operating systems, CPU architectures and Python versions for native extras | Sections 7 and 20: wheel coverage and the executed-platform limit. | Publishing any native extra |
| **New** | Product requirement: STEP import, export, or exact solid operations for PartScout or SpaceFit | Section 17: decides whether the solid CAD decision can stay deferred. | Closing the deferral |
| **New** | Where adapters live (inside `geometry` or in a separate distribution) | Section 15 item 8. | Before adapters are implemented |
| **New** | Initial resource limits and process-isolation approach | Section 14.3. | Any file upload feature that reaches a native parser |

## 24. References and research dates

All pages were read on 2026-11-17 unless noted. Links were checked for a successful response during the verification gate for this ADR.

**Package metadata (PyPI JSON API, read 2026-11-17):**

- trimesh: https://pypi.org/project/trimesh/
- manifold3d: https://pypi.org/project/manifold3d/
- cadquery: https://pypi.org/project/cadquery/
- cadquery-ocp: https://pypi.org/project/cadquery-ocp/
- cadquery-ocp-novtk: https://pypi.org/project/cadquery-ocp-novtk/
- build123d: https://pypi.org/project/build123d/
- pythonocc-core (no files): https://pypi.org/project/pythonocc-core/
- cascadio: https://pypi.org/project/cascadio/
- numba: https://pypi.org/project/numba/
- vtk: https://pypi.org/project/vtk/
- gltf-validator (npm; the npm website blocked the automated link check with HTTP 403, so existence was confirmed with `npm view gltf-validator`: version 2.0.0-dev.3.10, licence Apache-2.0): https://www.npmjs.com/package/gltf-validator

**Documentation and licences:**

- Open CASCADE Technology licence (OCCT wiki): https://github.com/Open-Cascade-SAS/OCCT/wiki/license
- OCCT README: https://github.com/Open-Cascade-SAS/OCCT/blob/master/README.md
- SPDX, Open CASCADE Exception 1.0: https://spdx.org/licenses/OCCT-exception-1.0.html
- pythonocc-core README (conda packages): https://github.com/tpaviot/pythonocc-core/blob/master/README.md
- pythonocc-core source header showing LGPL (version 3 or later): https://github.com/tpaviot/pythonocc-core/issues/422
- Manifold README (dependencies, input requirements, 3D formats): https://github.com/elalish/manifold/blob/master/README.md
- glTF 2.0 specification (units in metres, +Y up): https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html
- FreeImage dual licence and usage requirements: https://freeimage.sourceforge.io/license.html
- FreeImage Public License text: https://freeimage.sourceforge.io/freeimage-license.txt
- LibRaw README (LGPL-2.1 or CDDL-1.0): https://github.com/LibRaw/LibRaw/blob/master/README.md
- Library of Congress, binary STL format description: https://www.loc.gov/preservation/digital/formats/fdd/fdd000505.shtml
- Kaitai Struct STL format (no units or colours): https://formats.kaitai.io/stl/nim.html
- ShapeIn3D licence audit: `docs/LICENCE_PROVENANCE_AUDIT.md`

**Content note:** web content was summarised in my own words.

---

## Appendix A: Reproduction notes

These notes are enough to rebuild the experiments. The scripts themselves were not committed.

1. **Environments.** `python -m venv env_X` then `env_X\Scripts\python -m pip install <spec>` for each row of section 5. Record `pip list --format=freeze`.
2. **Memory.** Call `K32GetProcessMemoryInfo` through `ctypes` on the current process handle and read `PeakWorkingSetSize` and `WorkingSetSize`.
3. **Mesh benchmark.** Build the models as in section 8. For each model, `A` is the model and `B = A` translated by (0.5, 0.5, 0.5) (cube), (0.8, 0.3, 0.2) (sphere), (0.4, 0, 0.5) (cylinder), (10, 5, 2) (mech), (0.3, 0.2, 0.1) (furniture), (0.7, 0.3, 0.2) (large). `box_sphere` is a unit box and an icosphere of radius 0.7 translated by (0.4, 0.2, 0.1). Time `trimesh.boolean.union`, `difference` and `intersection` with `engine="manifold"`, and `manifold3d` `+`, `-` and `^` on `Manifold(Mesh(vert_properties=float32, tri_verts=uint32))`.
4. **Solid benchmark.** The same offsets (sphere, box_sphere, cylinder, mech, furniture); `many_holes` uses an offset of (7, 3, 1). OCP calls: `BRepPrimAPI_MakeBox`, `MakeSphere`, `MakeCylinder`, `MakeCone`; `BRepBuilderAPI_Transform` with `gp_Trsf.SetTranslation`; `BRepAlgoAPI_Fuse`, `Cut`, `Common`; `BRepGProp.VolumeProperties_s`; `BRepCheck_Analyzer`; `STEPControl_Writer` and `STEPControl_Reader`; `BRepMesh_IncrementalMesh` and `StlAPI_Writer`.
5. **Robustness.** The inputs of section 11 are a unit box and variations; each case ran all three operations through each API.
6. **Security probes.** Section 14.1 gives each input. STEP files were built from a standard header, `DATA;` section and footer, with the changed content in one entity.
7. **glTF validation.** `npm install gltf-validator` in a temporary directory outside the repository, then `validateBytes` on each file.
8. **Clean-up.** All virtual environments, node modules, generated files and scripts were deleted from `%TEMP%` after the ADR was written.
