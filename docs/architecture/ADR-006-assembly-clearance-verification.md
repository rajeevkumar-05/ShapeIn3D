# ADR-006: Exact assembly clearance verification

- Status: **Accepted and implemented** (M014-T02, revision 3 decisions), on branch `feat/m014-t02-assembly-clearance`,
  awaiting review and merge. The implementation follows the decisions below; the section "Implementation notes"
  records what implementation added or measured.
- Date: 2026-11-18
- Scope: `shapein3d.geometry` (new `distance` module), `shapein3d.verification` (new `clearance` module, additive
  fields in `assembly`), `GeometryGenerationWorkflow` (one failure code). Specification:
  `.kiro/specs/m014-t02-assembly-clearance/`.
- Numbering: ADR-002 is used on the unmerged `feat/m012a-amazon-bedrock-adapter` branch, so this record is ADR-006.

## Problem

1. Measure the minimum distance between two triangle surfaces without guessing and within bounded work.
2. Decide whether the parts keep a required clearance exactly, at equality and across length units.
3. Never let a positive surface distance hide interference.

## Context

M014-T01 (ADR-005) decides exactly whether parts share space (`InterferenceSession`, shared budgets). The geometry
package has exact contact predicates (`_exact.classify`, `segment_meets_triangle`, `_integers`) and exact unit factors
(`unit_factor`). Its only distance code, `point_triangle_distance2` in the simplification package, is a float routine
of a sampled estimate and is unsuitable for decisions.

## Alternatives

| Approach | Why not chosen |
|---|---|
| Exhaustive triangle pairs | `F_a * F_b` exact evaluations (96 million for two 9,800-face spheres); kept as the test reference |
| Uniform grid (as M014-T01) | Suited to "within R"; the true minimum needs an unbounded radius. A threshold-only fast path is deferred (D3) |
| Floats with epsilon margins | No proof a margin covers every rounding; a wrong prune could pass a violating pair |
| Float priority keys | Exact pruning would still be correct, but budget-limited results could depend on rounding of the order; rejected for determinism |
| Certified float intervals | No directed rounding in Python; more code and risk than integers |
| Sampled distances (`measure_surface_deviation`) | Lower bounds of a maximum, not a minimum |
| Optional engines (Trimesh proximity) | Not exact, not in the base installation (ADR-003) |
| Float requirement values | `Fraction(0.2) * 10 != 2`; the owner chose exact decimals (D5) |
| A separate `verify_assembly_clearance` | Duplicates pair selection, ordering, limits and the interference run |

## Decision

### Geometry algorithm

- Coordinates of a mesh pair are scaled to integers in one dyadic unit; all values are exact.
- Zero-area triangles are measured as the point or segment they are. Contact is tested exactly first (crossing
  triangles have squared distance 0 although their 15 boundary candidates are positive). Disjoint triangles use 6
  vertex-triangle and 9 edge-edge candidates, sufficient by convexity.
- Best-first branch and bound over two BVHs built from a canonical face order. Node-pair lower bounds are exact integer
  squared box distances; the queue key is `(lower bound, node id of a, node id of b)`. No float takes part in ordering,
  splitting, pruning or results.

### Numerical guarantees

- Everything is stated for squared distances: `L2 <= d2 <= U2`, exact reduced fractions. `exact_squared_distance` is
  set only when `L2 = U2`. The distance `sqrt(d2)` is irrational in general; `approximate_distance` is its correctly
  rounded float and is labelled an approximation.
- Requirements are exact decimals (`Decimal`, `int`, decimal strings; floats, bools, non-finite and negative values
  rejected; JSON strings). `R = Fraction(value) * unit_factor(unit, mesh_unit)`, `R2 = R * R`; `0.2 cm` is exactly 2 mm.
- Results are about stored float coordinates, not ideal geometry.

### Bounded-search semantics

- Measurement is always exact-minimum (D3). Every limit is checked before the step it bounds, so a step either completes
  or does not start; the queue always represents every unexplored pair, and `L2` stays valid. A queue limit leaves the
  parent entry in the queue; a bit-length preflight from the largest coordinate bit length refuses a mesh pair before
  any large rational is built.
- Decision: `U2 < R2` proves a violation; `L2 >= R2` proves compliance; anything else is undetermined. No limit can
  produce an unproven pass.

### API choices

`geometry.minimum_distance`, `ClearanceSession`, `ClearanceLimits`, `DistanceAnalysis`; `verification`:
`ClearanceRequirement` (default `minimum`, required `unit`, `overrides`), `ClearanceOverride` (unordered pair key,
duplicates rejected, override takes precedence, no inheritance or rules), `ClearanceOutcome`, `ClearanceMeasurement`;
optional `AssemblySpec.clearance`; a separate `assembly_clearance` check per pair next to the unchanged
`assembly_interference` check.

### Interference precedence

Intersecting, contains and contained fail clearance for every `R`, including 0; touching passes only `R = 0`; separate
uses the squared-distance comparison; indeterminate interference can only fail (`U2 < R2`) or stay undetermined, and
never lets the assembly be verified. `touching_is_failure` is unchanged and applies to the interference check.

### Workflow integration

The existing assembly stage. Precedence: `assembly_interference_failed`, then the new `assembly_clearance_failed`,
then the reused `assembly_verification_incomplete`. Export is blocked by default; `assembly_blocks_export=False`
reports only; a single-output plan is not blocked.

## Backward compatibility

Optional Pydantic fields are serialized as `null`, which would change `model_dump()`, `model_dump_json()` and the
pinned `interference.report`. A wrap serializer on the three assembly models omits the new keys when `None`. With
`clearance=None`, serializations of `AssemblySpec`, `AssemblyPairResult`, `AssemblyVerificationReport` and
`GenerationResult` are byte-identical to M014-T01, legacy JSON validates, signatures are unchanged, and schemas only gain
optional properties. Confirmed in task 4 (see Implementation notes).

## Performance tradeoffs

Exact integers cost more than floats, but only box bounds (cheap integer arithmetic on 12 coordinates) and surviving
leaf shape pairs are evaluated; exact ties are removed by the termination rule (`LB >= U2`). The worst case stays
quadratic (offset parallel grids, where many boxes are as close as the minimum); limits turn it into `indeterminate`
with bounds. Defaults stay provisional; the measured fixtures (see Implementation notes) all complete well within them.

## Implementation notes

- Bit bound: every integer formed while one shape pair is evaluated, including inside the `_exact` contact predicates,
  has at most `11 (B + 1) + 13` bits (`B`: the largest scaled coordinate's bit length). The preflight compares this with
  `max_rational_bits`; tests trace the integers actually formed on extreme inputs (up to 99.9 % of the bound).
- Search: hierarchies are built once per mesh in its own power-of-two unit and shifted exactly into a pair's unit; a
  child pair whose bound is already `>= U2` is not queued. `queue_peak` counts reserved entries, so
  `max_queue_entries = queue_peak` is exactly enough.
- Requirement values: in addition to D5, a minimum has at most 100 digits and an exponent within +-100, which bounds
  the exact arithmetic.
- Workflow: an override for a pair outside explicit `pairs` raises `ValueError` in the `GeometryGenerationWorkflow`
  constructor (the `verify_assembly` rule, applied before anything runs); an override naming an unknown output gives
  `unknown_spec_output`. `assembly_clearance_failed` sits between the interference and incomplete codes.
- Compatibility: confirmed. Ten fixtures generated from the M014-T01 sources (1049ce2) are byte-identical in
  `model_dump()`, `model_dump(mode="json")` and `model_dump_json()`, and `interference.report` is unchanged. One
  pre-existing behaviour is recorded rather than changed: a dump that contains a `CheckResult` carries its computed
  `message`, which the forbid-extra contracts never accepted back, so such M014-T01 JSON did not and does not validate
  as is (it does without the `message` keys). The clearance report of the determinism set is pinned
  (`clearance.report`).
- Measured (Windows, Python 3.12, default limits, all complete): two 9,800-face spheres 1 mm apart, 14,622 hierarchy
  nodes, 318 node pairs, 180 exact tests, about 0.25 s search plus 0.25 s building; two 7,200-triangle plates 1 mm
  apart offset by half a cell, 21,215 node pairs and 9 exact tests (0.15 s); two 1,024-face cylinders end to end,
  4,508 node pairs and 16 exact tests (0.03 s). The provisional defaults are kept.

## Known limitations

- Stored coordinates only: inscribed tessellation and rounded transforms are measured as stored.
- No tolerance; equality satisfies.
- Euclidean surface distance only; no swept, directional or motion clearance; the threshold-only fast path is deferred.
- Quadratic worst case (many equally distant faces), bounded by limits.
- Swapping the two meshes gives the same distance but can change the work counters (the split tie-break favours `a`).
