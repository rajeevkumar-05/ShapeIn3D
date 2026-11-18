# ADR-005: Exact assembly interference verification

- Status: Accepted (M014-T01).
- Date: 2026-11-18
- Scope: `shapein3d.geometry.interference`, `shapein3d.verification.assembly`, `GeometryGenerationWorkflow`.
  Specification: `.kiro/specs/m014-t01-assembly-interference/`.

## Context

Spatial composition (ADR-004) positions parts by bounding boxes and says it does not detect collisions. Per-mesh
verification (`verify_mesh`) checks one mesh at a time. Nothing told an application whether two parts occupy
the same space. The geometry package already decides exactly how two triangles meet (`_exact.classify`) and
finds candidate pairs inside one mesh with a uniform grid (`analyze_self_intersections`).

## Decision

1. **Exact, tolerance-free classification.** `analyze_interference(a, b)` classifies a pair of meshes as
   `separate`, `touching`, `intersecting`, `contains`, `contained` or `indeterminate`, from the stored float
   coordinates, with the existing exact predicates. A gap of one float step and exact contact are different
   results. A tolerance-based policy may come later; v1 has none.
2. **Independent meshes.** Every inter-mesh triangle pair is classified with `shared=0`. The adjacency rules of
   one mesh (shared vertex indices) are never applied across meshes.
3. **A separate inter-mesh broad phase.** `intersections.py` is not refactored: its grid also applies
   shared-index rules and its candidate order is part of its tested behaviour. `interference.py` has its own
   grid over the faces of `b`, with the same cell-size rule and the same "test a pair once, in the cell of the
   low corner of the overlap of the two boxes" rule.
4. **Face contact versus overlap.** Coplanar triangles with a positive common area are a face contact when their
   outward normals are opposite (the solids are on opposite sides) and an overlap (interference) when they agree.
5. **Exact containment.** Surfaces that never meet can still be nested, so the vertices of each mesh are located
   in the other with an exact point-in-solid test (signed segment crossings, deterministic re-tries for
   degenerate segments, winding number 0 or 1 only). A vertex strictly inside together with one strictly outside
   proves an overlap.
6. **Conservative preconditions.** Containment and touching are concluded only for valid solids (closed,
   edge- and vertex-manifold, outward, no self-crossing, one component). Contacts where a surface could pass
   through the other at an edge or vertex without a crossing pair are `indeterminate` (`unresolved_contact`).
7. **Deterministic budgets.** `InterferenceLimits` counts work; the budgets are shared by all pairs of one
   assembly. A limit gives `indeterminate`, never `separate`; a crossing found before the limit stays a
   confirmed `intersecting`.
8. **Verification conventions.** `verify_assembly` reports each pair as a `CheckResult` with the new code
   `assembly_interference`: separate passes, touching warns (or fails with `touching_is_failure`), interference
   fails, indeterminate is `not_run`. The report is `verified` only when every requested pair was analysed and
   nothing failed or is `not_run`.
9. **Opt-in workflow step.** `GeometryGenerationWorkflow(assembly=AssemblySpec())` checks the outputs after
   per-output verification and before export; a failed or incomplete report blocks export unless
   `assembly_blocks_export=False`. Without `assembly` the workflow is unchanged.

## Alternatives considered

- **Refactor the self-intersection grid into a shared helper.** Rejected for this milestone: it risks the results
  and candidate order of `analyze_self_intersections`, and the inter-mesh grid is short.
- **A tolerance (epsilon) for contact.** Rejected: it would change what "touching" means silently and differ
  between unit systems; exact classification of stored coordinates is predictable.
- **Mesh Booleans to measure the interference volume.** Rejected: they need the optional Manifold3D engine and are
  not exact; the verification must work in the base installation.
- **Bounding-box or sampled containment.** Rejected: not exact. Sampling is used only as an independent test
  reference.

## Consequences

- Additive public API: `analyze_interference`, `locate_point`, `InterferenceSession`, `InterferenceKind`,
  `InterferenceReason`, `InterferenceLimits`, `InterferenceAnalysis`, `PointLocation`, `INTERFERING_KINDS`,
  `SOLID_REQUIREMENTS`; `AssemblySpec`, `AssemblyPairResult`, `AssemblyVerificationReport`, `verify_assembly`;
  `CheckCode.ASSEMBLY_INTERFERENCE`, `NotRunReason.INTERFERENCE_INDETERMINATE` and `PAIR_LIMIT`; the workflow's
  `assembly` and `assembly_blocks_export`, `GenerationResult.assembly` and two failure codes.
- `verification` still imports only `core`, `contracts` and `geometry`.
- Results are bit-identical across platforms for the same coordinates (an exact case is pinned).

## Limitations

- Rounded coordinates are classified as stored (transforms, tessellation).
- Cavities and multi-shell meshes are `indeterminate`; open meshes give only `separate` (disjoint bounds) or
  `intersecting` (crossing surfaces).
- Decisions are of triangle pairs and vertices; no formal proof is claimed for every degenerate polyhedral
  configuration. The tests compare them with an exhaustive pair search and with sampled volumes.
- Quadratic worst-case cost, bounded by the limits.
- Not provided: minimum clearance (a distance problem; candidate milestone **M014-T02 — Assembly Clearance
  Verification**), interference volume, collision avoidance, physics, load or manufacturability analysis.
