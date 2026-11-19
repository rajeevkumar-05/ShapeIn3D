# Implementation Plan

Status: **tasks 1-6 implemented and verified locally; task 7 (PR, CI, review) open.** Not merged. Stacked on M017.

- [x] 1. Generator: extend `scripts/public_api.py` (categories, canonical entries, signatures, descriptions, members,
  related names, usage, `GenerationError`, `--coverage`); generate `docs/sdk/PUBLIC_API.md` and 19 pages in
  `docs/sdk/reference/`; attribute docstrings for four constants.
- [x] 2. Guides: `docs/sdk/guides/{geometry,transformations,assemblies,verification,exporting,error-handling}.md` and
  the index `docs/sdk/README.md`.
- [x] 3. Examples: `examples/geometry-basics/create_and_measure.py`, `examples/transformations/transform_parts.py`,
  `examples/exporting/export_formats.py`; `docs/sdk/examples.md` (nine examples, the extra each needs).
- [x] 4. Documentation checks: `tests/test_docs.py`.
- [x] 5. Onboarding: root README (Getting started, Repository structure, Documentation), SDK README (introduction,
  Quickstart "Next", a stale "no file format" claim in the module table corrected).
- [x] 6. Tracking: roadmap (M018 row and section), RELEASING.md, CI.md, this specification.
- [ ] 7. Delivery: pull request (after M017's, or including it), CI on every job, review.

## Results

**Categories** (distinct objects; the index shows the counts): geometry 35, transformations 6, assemblies 12,
verification 43, import and export 16, exceptions and error codes 28, generation (IR, compiler, executor,
instructions, workflows) 69, mesh kernels (Booleans, repair, simplification, readiness) 63, media and detection 87,
assets 15, core 4.

**The 74 names missing from the SDK README** (M017 audit, top-level packages; 75 package entries because
`COORDINATE_CONVENTION` is exported by `compiler` and `geometry`):

- All 74 have a generated reference entry with signature and source docstring.
- 42 are also explained in a guide: `AnalysisStatus`, `AssetErrorCode`, `CHECK_LABELS`, `COORDINATE_CONVENTION`,
  `CheckSeverity`, `DiagnosticCategory`, `DiagnosticSeverity`, `DistanceAnalysis`, `ExportEncoding`, `ExportError`,
  `ExportSink`, `ExportedMesh`, `INTERFERING_KINDS`, `IndeterminateReason`, `InstructionError`,
  `InstructionGenerationResult`, `InstructionParseResult`, `IntegrityCode`, `IntegrityIssue`, `IntegrityLevel`,
  `IntegrityReport`, `InterferenceSession`, `MAX_CYLINDER_SEGMENTS`, `MAX_SPHERE_RINGS`, `MAX_SPHERE_SECTORS`,
  `MeshExportErrorCode`, `MeshIssue`, `MeshIssueCode`, `MeshValidationReport`, `PointLocation`, `SUPPORTED_FORMATS`,
  `SelfIntersectionAnalysis`, `VersioningErrorCode`, `box_size`, `canonical_mesh_bytes`, `cone_size`,
  `cylinder_size`, `dimension_checks`, `sphere_size`, `tessellate_cone`, `tessellate_tube`, `tube_size`.
- 32 are reference-only (remaining gaps): IR and instruction internals (`BooleanOperation`, `GeometryNode`,
  `OPERATIONS`, `CATEGORIES`, `MESSAGES`, `SHAPES`, `InstructionAction`, `InterpretedStatement`, `InterpretedValue`,
  `GeneratedOutput`, `EXECUTOR_VERSION`, `REQUIRED_CAPABILITY`), kernel and readiness types (`GeometryKernel`,
  `OperationReadinessReport`, `ReadinessRequirement`, `RequirementResult`, `RequirementStatus`,
  `RepairActionAssessment`, `RepairSkipReason`, `SimplificationConstraint`, `SimplificationConstraintResult`,
  `SurfaceDeviation`), media and review contracts (`IdentityStatus`, `ReviewDecision`,
  `PhysicalMeasurementProvenance`, `PlanarReferenceProvenance`, `SingleViewEstimateProvenance`,
  `SpecificationProvenance`, `UserInputProvenance`, `SNIFF_BYTES`), `AssetReader` and `SDK_LOGGER_NAME`.

`python scripts/public_api.py --coverage` recomputes the per-name record (category, described, in a guide, in the
README, used by examples). Every one of the 409 names has a source description (verified by `test_docs.py`); that is
not complete guide coverage.

**Examples executed by tests:** quickstart, geometry-basics, transformations, exporting (`test_docs.py`,
`test_quickstart.py`), spatial-composition, assembly-verification, assembly-clearance, text-to-geometry (their
existing tests), parametric-model-generation (`test_package_installation.py`, `geometry-mesh` only).

**Local validation (Windows, Python 3.12.10):** base 4,075 passed, 266 skipped; `images` 4,212 passed, 129 skipped;
full (`images,geometry-mesh`) 4,340 passed, 1 skipped (every skip expected by `check_test_environment.py`);
distribution verification 10 passed; `public_api.py --check` current; Ruff clean; mypy no new errors (33 baseline
entries); compileall clean; determinism report runs; `git diff --check` clean.

**Other remaining gaps:** no guide for mesh repair, simplification, Booleans, the IR and compiler in depth, or the
media, detection and review contracts (all documented in the SDK README); the reference is Markdown on GitHub, not a
searchable site.
