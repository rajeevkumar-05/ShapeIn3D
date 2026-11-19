# Requirements Document

Status: **proposed, revision 3 (owner decisions recorded), awaiting implementation approval.** Nothing is
implemented.

## Introduction

M014-T02 measures the exact minimum squared distance between the surfaces of two meshes and verifies, for every
requested pair of an assembly, that the parts keep a required clearance. It builds on M014-T01 (ADR-005): the
interference classification decides whether the volumes share space and always takes precedence; clearance decides
whether parts that do not share space are far enough apart. Every decision is exact for the **stored finite float
coordinates** (each an exact dyadic rational), not for an ideal physical shape, and for the **exact decimal value** of
the requirement. It runs locally in pure Python with no optional dependency (ADR-003).

## Owner decisions (final)

- **D3**: the exact minimum is always measured; this milestone provides measurement and threshold verification; a
  threshold-only fast path is deferred. On a limit, valid bounds are kept and clearance is decided only if proven.
- **D5**: requirements are `Decimal`, `int` or decimal strings; `float`, `bool`, NaN, infinities and negative values are
  rejected; JSON uses decimal strings.
- **Overrides**: in scope; keyed by an unordered component pair; the assembly-wide requirement is the default and an
  override takes precedence; duplicate or contradictory definitions are rejected; no rules engine, no inheritance.
- **Limits**: provisional; task 2 measures the benchmark before defaults are fixed.

## Glossary

- **Stored geometry**: the closed triangles formed by the stored coordinates. A zero-area triangle contributes its
  points (a point or a segment).
- **`d2`**: the minimum squared Euclidean distance between a point of the stored geometry of A and one of B. It is
  rational. The distance `sqrt(d2)` is in general irrational and is never called exact.
- **`R`**: the required clearance as an exact rational in the meshes' unit; `R2 = R * R`.
- **`L2`, `U2`**: exact rationals proven by the search with `L2 <= d2 <= U2`.

## Requirements

### Requirement 1: Exact squared distance between two shapes

1. Each triangle SHALL be classified as a **triangle** (positive area), a **point** (three equal vertices) or a
   **segment** (otherwise: between its two farthest vertices). Zero-area triangles SHALL never be skipped.
2. WHEN two shapes share a point (exact test: `_exact.classify(ta, tb, 0, axis) != NONE` for two triangles,
   `_exact.segment_meets_triangle` for a segment or point against a triangle, exact segment and point distances
   otherwise), THE squared distance SHALL be exactly 0. This includes crossing triangles whose 15 boundary candidates
   are all positive.
3. WHEN two triangles share no point, THE squared distance SHALL be the minimum over the 3 vertices of each triangle to
   the other triangle (6 values) and the 9 edge pairs.
4. All values SHALL be exact rationals computed from integer-scaled stored coordinates; no float takes part.
5. Acceptance (task 1): hand-derived rationals for each case of the test plan; an edge piercing a triangle's interior
   gives 0; 10,000 seeded random shape pairs (coplanar, parallel edges, touching, crossing, point-like, segment-like)
   equal an independent reference; no point of a rational lattice on either shape is closer than the result.

### Requirement 2: Squared-distance bounds and results

1. THE result SHALL report `lower_squared_distance` (`L2`), `upper_squared_distance` (`U2`) and, only when
   `L2 = U2`, `exact_squared_distance`, each as an exact reduced fraction `(numerator, denominator)`.
2. `approximate_distance` SHALL be the float nearest to `sqrt(exact_squared_distance)`, correctly rounded, and SHALL
   be documented and named as a floating-point approximation. It SHALL be None unless the measurement is complete.
3. `L2 <= d2 <= U2` SHALL hold for every result, complete or not.
4. Acceptance: for every limit, a fixture reaching it gives `indeterminate` with bounds that bracket the exact `d2`
   of the unlimited run.

### Requirement 3: Exact pruning and deterministic search

1. THE lower bound of a node pair SHALL be the exact squared distance between the two nodes' axis-aligned boxes
   (an integer in the pair's common coordinate unit). A node pair SHALL be pruned only when this bound is at least the
   current `U2`.
2. THE queue priority SHALL be `(exact lower bound, node id of a, node id of b)`; node ids SHALL be assigned from a
   canonical face order (Requirement 3.3). No floating-point value SHALL take part in ordering, splitting, pruning or
   results (only in `approximate_distance`).
3. Faces SHALL be ordered canonically by their exact vertex coordinates (sorted per face), so the hierarchy, the search
   order and all work counters do not depend on the order of vertices or faces in the input. Reported face indices
   SHALL be the caller's original indices.
4. THE reported closest face pair SHALL be the first pair, in the canonical evaluation order, whose squared distance
   equals the final `U2`.
5. Acceptance: repeated runs, runs with shuffled vertex and face order (and rotated face winding starts), and runs on
   Ubuntu and Windows give identical classification, status, `L2`, `U2`, `exact_squared_distance`, work counters and
   closest-pair geometry (the face indices map to the same geometric faces).

### Requirement 4: Safe frontier on every limit

1. Every limit SHALL be checked **before** the work it bounds: a node pair is popped only if the node-pair budget
   allows it and the queue can hold its children; a leaf pair is evaluated only if the exact-test budget covers all of
   its shape pairs; a hierarchy is built only if the node budget covers its node count (a binary tree with at most `F` leaves has at
most `2F - 1` nodes; this bound is reserved before building).
2. WHEN a limit stops the search, every unexplored triangle pair SHALL remain represented by a queue entry, so
   `L2 = min(U2, smallest queue lower bound)` stays valid. No entry is ever dropped.
3. `max_rational_bits` SHALL be checked before any arithmetic of a pair of meshes: from the bit length `B` of the
   largest integer-scaled coordinate, the bit length of every value formed by the primitives is bounded by `k * B + c`
   (constants derived in task 1 from the degree of the formulas); if the bound exceeds the limit, the result is
   `indeterminate` (`numeric_range`) before any shape pair is evaluated, with `L2 = 0` and no `U2`.
4. Acceptance: each limit at its boundary value (exactly enough, one less) gives complete versus indeterminate as
   expected, with valid bounds.

### Requirement 5: Required clearance values and units (D5)

1. `ClearanceRequirement.minimum` and every override's `minimum` SHALL accept `Decimal`, `int` (not `bool`) and decimal
   strings, and SHALL reject `float`, `bool`, NaN, infinities, negative values and other types (`ValidationError`).
2. THE JSON form SHALL be a decimal string; a dumped requirement SHALL validate back to an equal requirement.
3. `R = Fraction(minimum) * unit_factor(unit, mesh_unit)`; `R2 = R * R`; equality (`d2 = R2`) satisfies.
4. Acceptance: `Decimal("0.2")` cm gives exactly `R = 2` (mm); `"1"` in gives `127/5` mm; `0.2` (float) is rejected;
   facing box faces exactly 2 mm apart satisfy `R = 2 mm` and violate `R = "2.000000000000000000001"` mm.

### Requirement 6: Decision rules

| Interference kind (M014-T01) | `d2` | Clearance outcome |
|---|---|---|
| `intersecting` | 0 (the surfaces meet) | violated, for every `R`, including `R = 0` |
| `contains`, `contained` | measured (informational) | violated, for every `R`, including `R = 0` |
| `touching` | 0 | satisfied iff `R = 0`, else violated |
| `separate` | measured | `U2 < R2` violated; `L2 >= R2` satisfied; otherwise undetermined |
| `indeterminate` (any reason except unit mismatch) | measured | `U2 < R2` violated; otherwise undetermined |
| unit mismatch; pair not analysed (pair limit) | not measured | undetermined |

1. Interference SHALL take precedence over every threshold result.
2. The M014-T01 touching policy (`touching_is_failure`) SHALL remain unchanged and applies to the interference check
   only.
3. An undetermined outcome SHALL never be satisfied, and an assembly with any indeterminate interference SHALL never
   be `verified`.

### Requirement 7: Overrides

1. `ClearanceRequirement.overrides` SHALL be a tuple of `ClearanceOverride(pair=(name, name), minimum=...)` in the
   requirement's unit; pairs are normalized to `(smaller, larger)` and sorted.
2. A self-pair, an invalid name, or the same unordered pair twice (whether with equal or different minimums) SHALL
   raise `ValidationError`. An override naming an unknown component, or a pair excluded by an explicit
   `AssemblySpec.pairs`, SHALL raise `ValueError` in `verify_assembly`.
3. For each checked pair the override's minimum, if present, SHALL be used; otherwise the default `minimum`.

### Requirement 8: Report and workflow

1. Each pair SHALL keep its `assembly_interference` check unchanged and gain a separate `assembly_clearance` check:
   satisfied -> `passed`; violated -> `failed` (`execution_error`); undetermined -> `not_run`
   (`clearance_undetermined`; `kernel_limit` when caused by a limit or `numeric_range`).
2. THE report outcome SHALL be `failed` if any check failed, else `incomplete` if any check is `not_run` or there is no
   pair, else `verified`.
3. Workflow codes, in precedence: any failed interference check -> `assembly_interference_failed`; any failed clearance
   check -> `assembly_clearance_failed` (new); otherwise incomplete with pairs -> `assembly_verification_incomplete`
   (reused). Export is blocked by default; `assembly_blocks_export=False` keeps the report and exports. A single-output
   plan is not blocked, as in M014-T01.

### Requirement 9: Backward compatibility

1. WITH `clearance=None`, `model_dump()`, `model_dump(mode="json")` and `model_dump_json()` of `AssemblySpec`,
   `AssemblyPairResult`, `AssemblyVerificationReport` and `GenerationResult` SHALL be byte-identical to M014-T01, and
   M014-T01 JSON SHALL validate. The pinned determinism value `interference.report` SHALL be unchanged.
   *Owner-accepted exception (recorded after review, the requirement text above is unchanged):* "M014-T01 JSON SHALL
   validate" means it validates exactly as it did at M014-T01. JSON of a `CheckResult`, and of anything containing one
   (`AssemblyPairResult`, a non-empty `AssemblyVerificationReport`, `VerificationReport`, `GenerationResult`), includes the
   computed fields `CheckResult.message` and `VerificationReport.outcome`; contracts reject unknown input fields (`extra="forbid"`), so JSON holding them has never validated back unchanged (since fdd7db1, and at M014-T01, 1049ce2). The
   limitation predates M014-T02, is unchanged by it, and changing shared report contracts is outside this milestone.
   `AssemblySpec` JSON and assembly report JSON without pairs validate unchanged; without the computed fields the
   assembly models validate to equal objects.
2. Signatures of `verify_assembly`, `analyze_interference`, `InterferenceSession`, `GeometryGenerationWorkflow` and
   `GenerationResult` SHALL be unchanged; JSON schemas only gain optional properties.
3. Every existing test SHALL pass unchanged, except additive public-API inventory updates.

### Requirement 10: Limits and benchmarks

1. `ClearanceLimits` SHALL bound faces per mesh, hierarchy nodes, node-pair pops, exact shape-pair evaluations, queue
   entries and rational bit length; counted budgets are shared by one assembly verification.
2. No limit SHALL produce `satisfied` unless `L2 >= R2` was proven.
3. Benchmark (task 2, measured before defaults are fixed): `a = tessellate_sphere(1.0,
   TessellationSettings(sphere_rings=50, sphere_sectors=100))` (9,800 faces), `b` = `a` translated by `+3.0` along X,
   unit mm. Counts recorded and identical on Ubuntu and Windows. No completion claim before measurement.
   *Owner-approved clarification (recorded after review):* the benchmark counts were measured on Windows x64 (Python
   3.12) only and are not compared across platforms: the sphere and cylinder coordinates come from `math.sin` and
   `math.cos` (the platform's C library), so their counters are a measurement, not a cross-platform contract.
   Cross-platform determinism is verified by the Ubuntu and Windows CI determinism tests on exact (box) geometry
   (`clearance.report`, `clearance.summary`); the adversarial fixtures of 10.4 run as automated tests on both systems.
4. Adversarial fixtures: (a) two parallel square plates of 60 x 60 quad grids (7,200 facing triangles each), exactly
   1 mm apart, the second offset by half a cell; (b) two coaxial `tessellate_cylinder(5, 10,
   TessellationSettings(cylinder_segments=256))` end to end, 1 mm apart. Each gives the exact `d2` or `indeterminate`
   with valid bounds, never a false `satisfied`.

### Requirement 11: Local-first and documentation

1. Pure Python; no network, credentials, provider or optional dependency; base imports load none of NumPy, Trimesh,
   Manifold3D or Pillow; an exact clearance case pinned in the cross-platform determinism report.
2. SDK README section, root README, architecture document, roadmap, ADR-006 and a runnable example describe the
   semantics, units, limits and limitations.
