# M014-T01 Assembly Interference Design

## Overview

```
components {name: Mesh3D}
   --verify_assembly(spec)-----> pairs in name order, shared InterferenceLimits budget
        --analyze_interference(a, b)--> InterferenceAnalysis (kind, counts, examples, reason)
        --check_result----------------> CheckResult(assembly_interference)
   --> AssemblyVerificationReport (outcome verified / failed / incomplete)

GeometryGenerationWorkflow(assembly=spec): compile -> execute -> verify each output
   -> verify_assembly(outputs) -> export only if the assembly report allows it
```

## Where the code goes

- `shapein3d.geometry.interference` (new, public): `InterferenceKind`, `InterferenceReason`,
  `InterferenceLimits`, `InterferenceAnalysis`, `PointLocation`, `analyze_interference`,
  `locate_point`. Pure Python; imports `_exact`, `mesh`, `topology`, `validation`, `integrity`.
- `shapein3d.verification.assembly` (new): `AssemblySpec`, `AssemblyPairResult`,
  `AssemblyVerificationReport`, `verify_assembly`. `CheckCode.ASSEMBLY_INTERFERENCE` and
  `NotRunReason.INDETERMINATE_INTERFERENCE` / `PAIR_LIMIT` are added to `verification.report`.
- `shapein3d.workflows.generation`: optional `assembly` and `assembly_blocks_export` arguments, an optional
  `GenerationResult.assembly`, two failure codes.

`intersections.py` is not changed. Its grid finds pairs inside one mesh and applies shared-index adjacency
rules; refactoring it would risk its results and candidate order. The inter-mesh broad phase is a separate,
smaller grid in `interference.py` that reuses the same cell-size rule and the "test a pair in the cell of the
low corner of the overlap of its boxes" rule, and calls `_exact.classify(..., shared=0)` for every pair.

## Pairwise algorithm

1. Type checks; empty mesh -> `indeterminate/empty_mesh`; unit mismatch -> `unit_mismatch`; more faces than
   `max_faces` -> `face_limit`.
2. Closed bounding boxes do not meet -> `separate` (complete). They share no point, so no contact and no
   containment is possible.
3. Surface search: grid over the faces of `b`; each face of `a` queries the cells its box covers. Degenerate
   faces are skipped and counted. Every candidate is classified exactly with `shared=0`:
   - `CROSS` -> crossing; `OVERLAP` -> same outward normal (projected orientations agree) -> overlapping,
     opposite -> face contact; `TOUCH` -> touching. Touching pairs and face contacts get the pass-through
     test (Requirement 3.1).
   - Design note: a first rule ("one triangle on the closed outer side of the other's plane") rejected
     ordinary face-to-face contact of two boxes (a bottom triangle of one against a side triangle of the
     other) and was replaced, during implementation, by the pass-through test.
4. Any crossing or overlapping pair -> `intersecting` (also when a limit stops the search later).
5. A limit reached with no crossing or overlap -> `indeterminate` with the limit's reason.
6. Validity of both meshes (`check_operation_readiness(MESH_BOOLEAN_OPERAND)` with self-intersection,
   `analyze_topology().component_count == 1`, `non_manifold_vertices == []`). Invalid -> `invalid_solid`
   or `multiple_components`.
7. Containment (below). If it proves an overlap the result is `intersecting`; otherwise a pass-through
   contact -> `indeterminate/unresolved_contact`.
8. Containment: every vertex of `a` that lies in the closed box of `b` is located in `b`, and every vertex of
   `b` in the box of `a` in `a` (vertices outside the box are outside). A vertex strictly inside together
   with one strictly outside -> `intersecting` (a surface point in the other's interior means the volumes
   overlap). Vertices of `a` inside `b` and none of `b` inside `a` -> `contained`; the reverse ->
   `contains`; both -> `intersecting`. An unresolved vertex -> `unresolved_containment`. If every vertex of
   a mesh is on the other's boundary the relation is not decided -> `unresolved_containment`.
9. Otherwise `touching` if there was any touching or face contact, else `separate`.

### Point location

`locate_point(mesh, point)` returns `inside`, `outside`, `boundary` or `unresolved`. It casts the segment
from the point to `q = (x_max + extent + 1, y + dy_k, z + dz_k)` for a fixed list of offsets `(dy_k, dz_k)`
(the first is `(0, 0)`), using a 2D grid over the faces' Y-Z boxes so that only faces whose boxes meet the
segment are tested. For each face: the point on the face -> `boundary`; the segment crossing the plane
through the face's interior -> +1 when leaving the outer side, -1 when entering; touching an edge or a
vertex, or lying in the plane where it meets the face -> try the next direction. The sum is the winding
number: 1 inside, 0 outside; any other value (an invalid solid) -> unresolved. All predicates are exact
(`_exact.side`, `segment_meets_triangle`).

## Limits (`InterferenceLimits`)

| Field | Default | Scope |
|---|---|---|
| `max_pairs` | 10,000 | pairs of one assembly; the rest are not analysed |
| `max_faces` | 100,000 | faces of each mesh |
| `max_bbox_checks` | 30,000,000 | shared by the whole operation |
| `max_pair_tests` | 500,000 | shared |
| `max_grid_entries` | 2,000,000 | per pair |
| `max_point_tests` | 5,000,000 | shared: faces examined while locating points |

Self-intersection checks of component validity use `IntegrityLimits` and run once per component.

## Policies (final for M014-T01)

- Touching is a `warning` by default; `AssemblySpec.touching_is_failure` makes it a failure.
- Intersecting, contains and contained are failures.
- No tolerance: a gap of one float step and exact contact are different results.
- No clearance measurement (M014-T02 candidate).
- Workflow: a failed or incomplete assembly blocks export unless `assembly_blocks_export=False`.

## Error handling

| Problem | Where | Result |
|---|---|---|
| Wrong argument types | all | `TypeError` |
| Self-pair, duplicate pair, unknown name, duplicate component | `AssemblySpec`, `verify_assembly` | `ValueError` |
| Unit mismatch, empty mesh, invalid solid, limits, unresolved | `analyze_interference` | `indeterminate` + reason |
| More pairs than `max_pairs` | `verify_assembly` | extra pairs `not_run` / `pair_limit` |

## Testing strategy

`tests/test_geometry_interference.py`: the classification cases of the requirements, point location
including degenerate rays, limits, determinism, and an exhaustive all-pairs reference (written
independently: no grid, direct `classify` on every pair) on seeded random meshes, plus a sampled reference
for volume overlap (random points located in both solids with the exact locator: a common interior point
must never coexist with `separate`, `touching`, `contains` or `contained` reported the wrong way).
`tests/test_verification_assembly.py`: pair selection, validation, policies, limits, report outcome.
Workflow tests: disabled by default (identical results), ordering, blocking, report-only. Offline workload,
determinism report entry, README tests.

## Limitations

- Exact on stored coordinates: rotated or tessellated meshes are rounded, so contacts intended to be exact
  can become tiny gaps or crossings.
- Containment and touching need valid single-component solids; cavities and multi-shell meshes are
  indeterminate.
- The classification is of triangle pairs and vertices; the pass-through rule makes contacts where a surface
  goes through the other at an edge or vertex indeterminate rather than guessed. No formal proof is claimed for every degenerate
  polyhedral configuration; the sampled reference test checks the decisions.
- Cost is quadratic in the worst case; limits make it indeterminate instead.
- No clearance, no interference volume, no collision avoidance, no physics.
