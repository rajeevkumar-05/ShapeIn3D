# Requirements Document

## Introduction

M014-T01 adds exact, local, deterministic interference verification between the components of an
assembly. Spatial composition (M012B-T01, ADR-004) positions components by bounding boxes and documents
that it does not detect collisions; this milestone detects them. It builds on the exact triangle predicates
of `shapein3d.geometry._exact` and the conventions of `shapein3d.verification`. It does not measure
clearance (a separate distance problem, recorded as the candidate M014-T02), does not avoid collisions and
does not judge physical or manufacturing feasibility.

## Glossary

- **Component**: a named `Mesh3D` of an assembly.
- **Valid solid**: a mesh that is non-empty, has no degenerate or duplicate faces, is closed, edge- and
  vertex-manifold, consistently and outwardly oriented (positive volume), free of self-crossings and
  self-overlaps, and is one connected component.
- **Contact**: a pair of triangles, one from each mesh, that meet (exact classification of the stored
  coordinates).
- **Face contact**: two coplanar triangles whose intersection has positive area and whose outward normals
  are opposite (the solids are on opposite sides of the shared plane).

## Requirements

### Requirement 1: Pairwise interference

**User Story:** As an SDK user, I want to know exactly how two meshes relate, so that I can tell touching
parts from parts that occupy the same space.

1. `analyze_interference(a, b)` SHALL classify the pair as `separate`, `touching`, `intersecting`,
   `contains` (a contains b), `contained` (a is contained in b) or `indeterminate`.
2. The classification SHALL use the stored coordinates exactly, with no tolerance.
3. Triangles of the two meshes SHALL be compared with independent-mesh semantics: equal vertex indices in
   the two meshes never mean a shared vertex.
4. The result SHALL report counts of crossing, overlapping (coplanar, same normal), face-contact and
   touching triangle pairs, and up to ten example face pairs of each, in increasing order.
5. A crossing or overlapping pair SHALL make the pair `intersecting`, even if a work limit is reached later
   (the counts are then lower bounds and the status is `indeterminate`).
6. WHEN the analysis cannot conclude, THE result SHALL be `indeterminate` with a stable reason. An
   incomplete analysis SHALL never be `separate`, `touching`, `contains` or `contained`.
7. Meshes in different units SHALL give `indeterminate` with reason `unit_mismatch`; nothing is converted.
8. `analyze_self_intersections` SHALL keep its behaviour, API and results.

### Requirement 2: Containment

1. Containment SHALL be decided by an exact point-in-solid test (signed crossings of a segment from the
   point to a point outside the mesh's bounds), not by bounding boxes.
2. A segment that meets an edge or a vertex, or lies in a face's plane where it meets the face, SHALL be
   rejected and another deterministic direction tried; if every direction is degenerate the point is
   unresolved.
3. Containment, touching and separation of overlapping bounding boxes SHALL be concluded only for two valid
   solids; otherwise the result is `indeterminate` (`invalid_solid` or `multiple_components`).
4. Two meshes whose closed bounding boxes do not meet SHALL be `separate` without further analysis (they
   share no point).

### Requirement 3: Touching

1. A touching contact SHALL be rejected as a possible pass-through when a vertex or edge of one triangle lies
   in the other's plane and meets it while the surrounding faces of its mesh have corners strictly on both
   sides of that plane. Unless the vertex test proves an overlap, the pair is then `indeterminate`
   (`unresolved_contact`).
2. Face contacts SHALL count as touching; coplanar positive-area overlap with the same outward normal SHALL
   count as overlap (interference).

### Requirement 4: Limits

1. `InterferenceLimits` SHALL bound pairs, faces per mesh, bounding-box checks, exact triangle tests, grid
   entries per pair and point-classification face tests, by counts only.
2. The work budgets SHALL be shared by all pairs of one assembly verification.

### Requirement 5: Assembly verification

1. `verify_assembly(components, spec)` SHALL check every unordered pair of distinct components by default,
   or the pairs listed in `AssemblySpec.pairs`.
2. Pairs SHALL be ordered by component name, independent of input order.
3. Self-pairs, duplicate pairs, unknown names and duplicate component names SHALL be rejected with
   `ValueError` (caller errors).
4. Each pair result SHALL carry the analysis and a `CheckResult` (`assembly_interference`): `passed` for
   separate, `warning` for touching (`failed` when `touching_is_failure`), `failed` for intersecting,
   contains and contained, `not_run` for indeterminate or unanalysed pairs.
5. The report SHALL be `verified` only if every requested pair was analysed and none failed or is
   indeterminate; it SHALL report analysed and unanalysed pair counts.

### Requirement 6: Workflow

1. `GeometryGenerationWorkflow(assembly=AssemblySpec(...))` SHALL verify the plan's outputs as an assembly
   after per-output verification and before export. Without `assembly` the workflow SHALL behave exactly as
   before.
2. A failed or incomplete assembly report SHALL block export (stage `verify`, codes
   `assembly_interference_failed` and `assembly_verification_incomplete`) and no sink SHALL be called. A plan
   with a single output has no pair; its empty report SHALL not block export (decided during implementation).
3. `assembly_blocks_export=False` SHALL export anyway and keep the report in the result.

### Requirement 7: Local-first

1. Everything SHALL run in pure Python with no optional library, no network, no credentials and no AI
   service; `shapein3d.verification` SHALL not import the compiler or the executor.

### Requirement 8: Documentation and evidence

1. The SDK README, root README, architecture document, roadmap and ADR-005 SHALL describe the semantics,
   limits, policies and limitations, and record clearance as the future candidate M014-T02.
2. A runnable example SHALL compose an assembly with spatial composition and verify it.
