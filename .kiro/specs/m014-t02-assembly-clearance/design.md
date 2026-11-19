# M014-T02 Assembly Clearance Design

Status: **proposed, revision 3 (owner decisions D3, D5, overrides, limits recorded), awaiting implementation
approval.** Decision record: ADR-006.

## Overview

```
verify_assembly(components, AssemblySpec(clearance=ClearanceRequirement(...)))      verification/assembly.py
  for each requested pair (name order, pair limit and budgets as in M014-T01):
    InterferenceSession.analyze(a, b)          M014-T01, unchanged
    ClearanceSession.measure(a, b)             new, geometry/distance.py, when the decision table needs it
    decide(kind, L2, U2, R2)                   new, verification/clearance.py, exact
  -> AssemblyPairResult(check=<interference, unchanged>, clearance=ClearanceMeasurement, clearance_check=<clearance>)
GeometryGenerationWorkflow(assembly=spec): existing assembly stage; export blocked on failure by default
```

## Facts from the code this design relies on (inspected at 1049ce2)

- `geometry/_exact.py`: `side`, `orient2d`, `project`, `projection_axis(tri) -> int | None` (None exactly for zero
  area), `segment_meets_triangle(p, q, tri) -> bool` (exact, closed), `classify(ta, tb, shared, axis)` returning
  `NONE`, `TOUCH`, `OVERLAP` or `CROSS` for **non-degenerate** triangles, `_integers(*floats)`.
- `geometry/interference.py`: `InterferenceSession(limits, *, integrity_limits)`, `.analyze(a, b)`; `InterferenceKind`;
  `InterferenceReason` (`empty_mesh`, `unit_mismatch`, `face_limit`, `work_budget`, `memory_budget`,
  `numeric_range`, ..., `pair_limit`); `InterferenceLimits.max_pairs`; `AnalysisStatus` (from `intersections.py`).
- `geometry/units.py`: `MILLIMETRES_PER_UNIT` (exact `Fraction`s: mm 1, cm 10, m 1000, in 127/5, ft 1524/5) and
  `unit_factor(source, target) -> Fraction`. Checked: `Fraction(Decimal("0.2")) * unit_factor(cm, mm) == 2` is true;
  `Fraction(0.2) * unit_factor(cm, mm) == 2` is false.
- `geometry/simplification/deviation.py`: `point_triangle_distance2(p, a, b, c) -> float`, a float routine of the
  sampled deviation estimate with no rounding control. Not used by this design.
- `verification/report.py`: `CheckCode`, `CheckStatus`, `NotRunReason`, `FailureClass`, `check_result(...)`,
  `VerificationOutcome`. `verification/assembly.py`: `AssemblySpec(pairs, touching_is_failure, limits)`,
  `AssemblyPairResult(first, second, analysis, check)`, `AssemblyVerificationReport(...)` with `outcome` a property,
  `verify_assembly(components, spec=None, *, integrity_limits=None)`.
- `workflows/generation.py`: `GenerationFailureCode.ASSEMBLY_INTERFERENCE_FAILED`, `ASSEMBLY_VERIFICATION_INCOMPLETE`.
- `contracts._base.ContractModel`: frozen, `extra="forbid"`, no custom serializer.
- `tests/test_cross_platform_determinism.py` pins `interference.report` (SHA-256 of a report's `model_dump_json()`).

## 1. Exact arithmetic base

For one pair of meshes, every stored coordinate of both meshes is converted once to an integer in one common dyadic
unit `2^-e` (`e` from the smallest exponent of any coordinate; the same method as `_exact._integers`). Box bounds are
then integers, and every shape-pair squared distance is a rational with integer numerator and denominator.

**Bit-length preflight.** Let `B` be the largest bit length of a scaled coordinate. Each primitive (design 2) is a
fixed formula: numerators and denominators are polynomials of bounded degree in coordinate differences, so their bit
lengths are at most `k * (B + 1) + c` for constants `k`, `c` derived and tested in task 1 (the test asserts the bound
against the bit lengths actually produced on extreme inputs). Before any shape pair of a mesh pair is evaluated,
`k * (B + 1) + c <= max_rational_bits` is checked; otherwise the measurement is `indeterminate` (`numeric_range`) with
`L2 = 0` and no `U2`. No rational is built first and inspected afterwards.

## 2. Shape-pair squared distance

### 2.1 Shapes and contact

`projection_axis(t) is not None` -> triangle; three equal vertices -> point; otherwise segment between the two
farthest vertices (the third, collinear, lies on it). Contact (`d2 = 0`):

| Pair | Exact test |
|---|---|
| triangle, triangle | `_exact.classify(ta, tb, 0, axis) != NONE`: crossing, coplanar overlap and touching all meet; independent meshes, so `shared = 0` |
| triangle, segment / point | `_exact.segment_meets_triangle(p, q, t)` (`p == q` for a point) |
| segment, segment / point; point, point | the exact squared distance below equals 0 |

The 15 boundary candidates are **not** enough for meeting triangles: an edge can pierce the other triangle's interior
while every vertex-triangle and edge-edge distance is positive. Hence the contact test comes first.

### 2.2 Disjoint shapes

- Triangle, triangle: minimum over 3 + 3 vertex-triangle and 9 edge-edge squared distances. *Sufficiency:* `|p - q|^2`
  is convex on the compact convex set `A x B`, so a minimizer exists. If both points were interior, `p - q` would be
  normal to both planes, the planes parallel, and a translation of both points within the planes keeps the value while
  inside both triangles; moving until one reaches its boundary gives a minimizer with a point on an edge `e`. Then
  `d2 = dist2(e, B)`; for a segment disjoint from a triangle the same argument on `e x B` puts the minimizer at an
  endpoint of `e` (vertex to triangle) or on an edge of `B` (edge to edge).
- Triangle, segment: 2 endpoints to the triangle and the segment to 3 edges. Triangle, point: point to triangle.
  Segment, segment / point; point, point: direct.

### 2.3 Primitives

Exact rational versions of Ericson 2005: point-triangle (5.1.5 Voronoi regions), segment-segment (5.1.9, with the
parallel case taken explicitly and all endpoint clamps), point-segment (clamped projection). Results are reduced
fractions.

## 3. Hierarchy, exact pruning and deterministic queue

### 3.1 Canonical face order

Each face's key is the sorted tuple of its three scaled vertex coordinate triples; faces are ordered by
`(key, original index)`. Geometrically identical faces are interchangeable, so the hierarchy, the queue order and the
counters depend only on the geometry, not on the order of vertices, faces or the starting vertex of a face. Results
report original indices.

### 3.2 BVH

Built iteratively over the canonical order: a node's faces are sorted by `(lo_k + hi_k on the longest axis of the
node box, canonical position)` in integers, split at the median, leaves of at most 4 faces, node ids in creation
order. Boxes are integer min/max. No float is used. A tree over `F` faces has at most `2F - 1` nodes; that count is
reserved against `max_bvh_nodes` before building.

### 3.3 Exact lower bound

`gap_k = max(0, q0_k - p1_k, p0_k - q1_k)`, `LB = sum gap_k^2`: an integer, exact. For any `x` in box P and `y` in
box Q, `|x - y|^2 >= LB`; every shape of a node lies in its box, so `LB` never exceeds the squared distance of a shape
pair below the two nodes.

### 3.4 Search (measurement mode, D3)

The queue is a `heapq` of `(LB, id_a, id_b)`: an exact integer followed by stable node ids, so the order is a total
order identical on every platform. `U2` starts as None.

1. If the queue is empty: complete, `L2 = U2 = d2`.
2. Peek the smallest entry (without removing it). If `U2` is not None and `LB >= U2`: every remaining entry has
   `LB >= U2` (the heap is ordered exactly), so the search is complete.
3. Preflight the next step against the limits (Section 4); if any would be exceeded, stop with the queue intact.
4. Pop it. Leaf with leaf: evaluate all shape pairs exactly in canonical order; a value `< U2` replaces `U2` and the
   closest pair. Otherwise split the node with the larger box (exact comparison of squared box diagonals; tie: node
   of a) and push both children with their exact `LB`.

Ties: entries with equal `LB` are ordered by node ids; the closest pair is the first in canonical evaluation order
whose value equals the final `U2`; equal shape-pair values never replace `U2` (strict `<`). Shuffling the input
cannot change any of this (3.1).

### 3.5 Bounds

Invariant: every shape pair is either evaluated (and `U2 <= its value`), or lies below exactly one queue entry, or lay
below an entry removed in step 2 with `LB >= U2`. Hence at every step
`L2 = min(U2, LB of the smallest queue entry)` (or `LB` of the root pair before any evaluation) satisfies
`L2 <= d2 <= U2`. The root entry's `LB` is computed in the preflight so `L2` exists even when nothing else runs.

## 4. Safe frontier on every limit

| Limit (`ClearanceLimits`) | Proposed default | Scope | Checked before | Frontier on stop |
|---|---|---|---|---|
| `max_faces` | 100,000 | per mesh | anything | nothing built; `L2 = 0`, no `U2` (`face_limit`) |
| `max_bvh_nodes` | 400,000 | shared | building a hierarchy (reserves `2F - 1`) | nothing built for this pair; `L2 = 0` (`memory_budget`) |
| `max_rational_bits` | 20,000 | per value | the first shape-pair evaluation (preflight 1) | `L2` = root `LB` if its bits fit, else 0 (`numeric_range`) |
| `max_node_pairs` | 2,000,000 | shared | each pop | queue intact (`work_budget`) |
| `max_exact_tests` | 200,000 | shared | evaluating a leaf pair (reserves all its shape pairs, at most 16) | queue intact, the leaf entry still in it (`work_budget`) |
| `max_queue_entries` | 1,000,000 | per measurement | splitting (needs one more slot: pop one, push two) | the parent entry is not popped and stays in the queue (`memory_budget`) |

Because no step starts unless it can finish, the queue always represents every unexplored pair, and `L2` remains
valid. Counters are integers advanced by fixed rules. Defaults are provisional (Section 9).

## 5. Results (geometry)

```python
# shapein3d.geometry, new module geometry/distance.py
class ClearanceLimits(ContractModel): ...                       # Section 4
class DistanceAnalysis(ContractModel):
    status: AnalysisStatus                                      # complete | indeterminate
    reason: InterferenceReason | None                           # empty_mesh, unit_mismatch, face_limit, work_budget,
                                                                # memory_budget, numeric_range
    lower_squared_distance: tuple[int, int] | None              # L2 (numerator, denominator), reduced
    upper_squared_distance: tuple[int, int] | None              # U2; None if no shape pair was evaluated
    exact_squared_distance: tuple[int, int] | None              # set iff complete (then L2 = U2 = it)
    approximate_distance: float | None                          # float approximation of sqrt(exact_squared_distance)
    closest_faces: tuple[int, int] | None                       # original indices (face of a, face of b) giving U2
    node_pairs: int; exact_tests: int; bvh_nodes: int; queue_peak: int
def minimum_distance(a: Mesh3D, b: Mesh3D, *, limits: ClearanceLimits | None = None) -> DistanceAnalysis
class ClearanceSession:                                         # shared budgets, hierarchies cached per mesh
    def __init__(self, limits: ClearanceLimits | None = None) -> None
    def measure(self, a: Mesh3D, b: Mesh3D) -> DistanceAnalysis
```

`approximate_distance` is computed with integer square roots (`math.isqrt` of a scaled numerator times denominator)
and rounded to nearest-even: deterministic, no libm, and documented as an approximation of an irrational value.

## 6. Verification contracts

```python
# shapein3d.verification, new module verification/clearance.py
class ClearanceOverride(ContractModel):
    pair: tuple[str, str]                                       # unordered key, normalized to (smaller, larger)
    minimum: Decimal                                            # D5 input rules
class ClearanceRequirement(ContractModel):
    minimum: Decimal                                            # assembly-wide default; D5 input rules
    unit: LengthUnit                                            # required; applies to minimum and every override
    overrides: tuple[ClearanceOverride, ...] = ()               # sorted by pair; duplicates rejected
    limits: ClearanceLimits = ClearanceLimits()
class ClearanceOutcome(StrEnum): SATISFIED = "satisfied"; VIOLATED = "violated"; UNDETERMINED = "undetermined"
class ClearanceMeasurement(ContractModel):
    required: Decimal; unit: LengthUnit                         # the requirement applied to this pair
    overridden: bool                                            # whether an override supplied it
    required_squared: tuple[int, int] | None                    # R2 in the meshes' unit; None when the units differ
    basis: InterferenceKind                                     # the interference kind behind the outcome
    distance: DistanceAnalysis | None                           # None when not measured
    outcome: ClearanceOutcome
# additive enum members: CheckCode.ASSEMBLY_CLEARANCE = "assembly_clearance";
#   NotRunReason.CLEARANCE_UNDETERMINED = "clearance_undetermined";
#   GenerationFailureCode.ASSEMBLY_CLEARANCE_FAILED = "assembly_clearance_failed"
# additive optional fields: AssemblySpec.clearance; AssemblyPairResult.clearance and .clearance_check;
#   AssemblyVerificationReport.clearance (the requirement used)
```

D5 validation (a `mode="before"` validator on `minimum`): `bool` -> rejected (checked before `int`); `float` ->
rejected; `int` -> `Decimal(value)`; `str` -> `Decimal(value)`, rejected if not a finite number; `Decimal` -> rejected
if not finite; negative -> rejected. JSON serialization is the decimal string (`str(Decimal)`), and dumping then
validating gives an equal model. `R = Fraction(minimum) * unit_factor(unit, mesh_unit)`, `R2 = R * R`.

Overrides: `pair` normalized like `AssemblySpec.pairs`; a self-pair, an invalid name, or a pair listed twice (equal or
different minimums) is a `ValidationError`; `verify_assembly` raises `ValueError` for an override naming an unknown
component or a pair excluded by an explicit `AssemblySpec.pairs`. Precedence: override, else the default.

## 7. Decision and aggregation

`decide(kind, analysis, R2)`, exact:

| Interference | Search | Clearance outcome | `assembly_interference` | `assembly_clearance` |
|---|---|---|---|---|
| intersecting | none; `d2 = 0` is implied (the surfaces meet: a crossing, an overlap, or a surface point inside the other on a connected surface) | violated, any `R` incl. 0 | failed | failed |
| contains / contained | measured, informational | violated, any `R` incl. 0 | failed | failed |
| touching | none; `d2 = 0` | satisfied iff `R = 0` | warning (failed with `touching_is_failure`) | passed iff `R = 0`, else failed |
| separate | measured | `U2 < R2` violated; `L2 >= R2` satisfied; else undetermined | passed | passed / failed / not_run |
| indeterminate, units agree | measured | `U2 < R2` violated; else undetermined | not_run | failed / not_run |
| unit mismatch | none | undetermined | not_run | not_run |
| pair limit | none | undetermined | not_run (`pair_limit`) | not_run (`pair_limit`) |
| no pair in the assembly | - | - | - | - (report incomplete; a single-output plan is not blocked) |

`not_run` clearance checks carry `clearance_undetermined` (or `pair_limit`), with `kernel_limit` when a limit or
`numeric_range` caused them. Report outcome over **all** checks of all pairs: any failed -> `failed`; else any
`not_run` or no pair -> `incomplete`; else `verified`. So any indeterminate interference keeps the report from
`verified`, and so does any undetermined clearance. Helpers `failed`, `not_run` and `touching` keep their M014-T01
meaning (interference check); `clearance_failed` and `clearance_not_run` are added.

Workflow precedence (existing stage): any failed interference check -> `assembly_interference_failed`; else any
failed clearance check -> `assembly_clearance_failed`; else incomplete with pairs -> `assembly_verification_incomplete`
(reused: "could not be verified for every pair" covers an undetermined clearance). Blocking and
`assembly_blocks_export=False` as in M014-T01.

## 8. Backward compatibility

Pydantic serializes optional fields as `null`, so new fields would change `model_dump()` and `model_dump_json()` of
`AssemblySpec`, `AssemblyPairResult`, `AssemblyVerificationReport` and `GenerationResult`, and the pinned
`interference.report`. Strategy: a `model_serializer(mode="wrap")` on the three assembly models removes exactly the
new keys when their value is `None`. Guarantee with `clearance=None`: byte-identical `model_dump()`,
`model_dump(mode="json")` and `model_dump_json()` to M014-T01; M014-T01 JSON validates as it did at M014-T01 (owner-accepted
exception: dumps holding a `CheckResult` carry the computed `message`, and `VerificationReport` also `outcome`, which have never
validated back unchanged; see requirement 9.1); signatures unchanged; JSON schemas, in validation and serialization mode,
gain optional properties only. Task 4 verifies this against stored M014-T01 serializations; if the serializer
cannot meet it with `ContractModel`, implementation stops and returns to the owner.

## 9. Benchmark and adversarial fixtures (measured in task 2; no claim before)

- Benchmark: `a = tessellate_sphere(1.0, TessellationSettings(sphere_rings=50, sphere_sectors=100))` (9,800 faces,
  4,902 vertices), `b` = `a` translated by `+3.0` along X, unit mm. Record `node_pairs`, `exact_tests`, `bvh_nodes`,
  `queue_peak` and the status.
- Adversarial (a): two square plates built from 60 x 60 quad grids (7,200 triangles on the facing side), parallel and
  exactly 1 mm apart, the second grid offset by half a cell: many node pairs have `LB` equal to `d2`.
- Adversarial (b): two coaxial `tessellate_cylinder(5, 10, TessellationSettings(cylinder_segments=256))` end to end
  with a 1 mm gap: 256-triangle caps facing each other, all at `d2 = 1`.
- After measurement the defaults are proposed to the owner; each fixture must give the exact `d2` or `indeterminate`
  with valid bounds, never a false `satisfied`.
- Evidence (owner-approved clarification): counts measured on Windows x64 only (libm-dependent geometry, not compared
  across platforms); the plate and cylinder fixtures run as automated tests (`AdversarialFixtureTests`) on Ubuntu and
  Windows; cross-platform determinism rests on the exact box assembly pinned in the determinism report.

## 10. Test plan (written in the implementation tasks; none now)

| Area | Tests |
|---|---|
| Triangle intersection | piercing edge (all 15 candidates positive, `d2 = 0`); crossing; coplanar overlap; touching at vertex, edge, face; equal vertex values with different indices |
| Degenerate | point-like and segment-like triangles against triangles, segments, points: inside, on the boundary, disjoint; collinear triangle with the closest point at its middle vertex |
| Exact `d2` | parallel faces 2 mm apart (`d2 = 4`); perpendicular faces; skew edges with a hand-derived rational; vertex to face; coplanar in-plane gap; parallel and collinear edges; scales 1e-150 and 1e150; offset 2^40 |
| Bit preflight | the constants `k`, `c` bound the bits produced on extreme inputs; a limit just below the need gives `numeric_range` before evaluation |
| Requirement values (D5) | `Decimal("0.2")` cm -> `R = 2`; `"1"` in -> `127/5`; `int`; float, bool, NaN, inf, negative rejected; JSON round trip as a string |
| Threshold | `d2 = R2` satisfies; `R = "2.000000000000000000001"` mm violates at 2 mm; `R = 0` with separate, touching, intersecting, contains, contained |
| Exact pruning | every pruned entry had `LB >= U2` (instrumented test); 300 random small mesh pairs equal the exhaustive rational reference |
| Determinism | identical status, bounds, counters and closest-pair geometry on repeated runs, shuffled vertex and face order and rotated winding starts; CI on Ubuntu and Windows; a pinned determinism entry |
| Frontier | each limit at the exact boundary (enough versus one less): complete versus indeterminate, bounds bracket the unlimited `d2`, entry counts conserved |
| Partial decisions | `U2 < R2` violation and `L2 >= R2` compliance proven from incomplete searches |
| Overrides | precedence, unordered keys, duplicate (equal and different values), self-pair, unknown component, pair excluded by `pairs` |
| Aggregation | every row of the table in Section 7; touching policy unchanged; indeterminate interference never verified |
| Compatibility | serialization of spec, pair, report and generation result identical to stored M014-T01 outputs with `clearance=None`; `interference.report` unchanged; M014-T01 tests unchanged |
| Workflow | each failure code and its precedence; report-only export; single-output plan; sinks never called when blocked |
| Benchmark | Section 9 fixtures, counts recorded |
| Local-first | offline workload; base-only wheel import isolation; optional-dependency isolation |

## 11. Limitations

- Distances of stored coordinates: inscribed tessellation and rounded transforms are measured as stored.
- No tolerance; equality satisfies.
- Worst case quadratic (adversarial offset grids), bounded by limits; defaults provisional until measured.
- Euclidean surface distance only: no swept, directional or motion clearance; no threshold-only fast path (deferred).
