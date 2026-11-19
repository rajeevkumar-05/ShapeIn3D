# ADR-004: Spatial composition as an IR operation resolved from executed bounds

- Status: Accepted (M012B-T01).
- Date: 2026-11-18
- Scope: `shapein3d.compiler` (IR), `shapein3d.executor`, `shapein3d.instructions`. Specification:
  `.kiro/specs/m012b-t01-spatial-composition/`.

## Context

The SDK could create named objects and move them by explicit offsets, but not position one object relative
to another ("the post on top of the base"). Doing that by hand needs the extent of each object after its
transforms, which the user should not have to compute and the parser cannot know for a rotated cylinder or
a Boolean result without building the mesh. M012B-T01 is the foundation of the larger M012B (design
interpretation); it must stay local, deterministic and engine-neutral (ADR-003).

## Decision

Placement is a new operation of IR version 1, `place` (`PlaceNode`), resolved by the executor from the
axis-aligned bounds of the meshes it has just executed.

- `PlaceNode` has an `input` (moved), a `reference` (measured against, not moved, not consumed) and one to
  three `AxisPlacement` rules, at most one per axis, stored in x, y, z order. A rule's `mode` is `after`
  (input minimum = reference maximum + gap), `before` (input maximum = reference minimum − gap), `center`,
  `min` or `max` (centres, minima or maxima coincide, plus a signed offset). Axes without a rule do not move.
- The compiler treats the reference as a second input (`node_inputs`), so the existing ordering, cycle
  reporting, dependency depth, unused-node analysis and plan digest apply. It still computes no geometry.
  Distances are bounded by `CompilerLimits.max_length`.
- The executor computes the translation with `fractions.Fraction`, rounds each component once, applies it
  through the `mesh_transform` kernel path (the built-in `DeterministicTransformKernel` by default) and
  records it in `StepRecord.offset`.
- The parser maps a fixed vocabulary (right of, left of, in front of, behind, above, below, on top of,
  under, centered, center ... on/in, align ... with) onto these rules and rejects anything else with
  `unsupported_relationship`.

## Alternatives considered

1. **Compute translations in the parser and emit `translate` nodes.** Rejected: the parser would need a
   second, analytic model of every primitive, transform and Boolean, which could disagree with the executed
   mesh (tessellation, rotation of curved shapes) and cannot handle referenced or Boolean geometry.
2. **A separate assembly solver over finished meshes.** Rejected: a parallel system with its own ordering,
   diagnostics, provenance and verification, which the IR and executor already provide.
3. **A constraint solver (simultaneous equations, conflicting constraints resolved by priority).**
   Rejected for this subtask: placements are sequential and each axis is set by exactly one rule, so there is
   nothing to solve and no hidden choice; conflicting rules are rejected instead of reconciled.

## Consequences

- Additive: `OPERATIONS` gains `place`; `IR_VERSION`, `COMPILER_VERSION`, `PLAN_DIGEST_VERSION` and
  `EXECUTOR_VERSION` are unchanged, and every document valid before compiles to the same plan digest
  (`tests/test_compiler_compatibility.py`). `StepRecord` gains an optional `offset`.
- The plan digest identifies the placement rules, not the resulting coordinates; the coordinates follow
  from executing the plan and are covered by the mesh digests and the provenance.
- Placement uses the reference as it is at that point: moving it later does not move what was placed
  against it.
- Translations are platform-independent for the same input meshes. Bounds of curved shapes depend on
  tessellation; since M015 (ADR-007) curved tessellation is platform-independent as well, so these bounds are too.

## Limitations (not provided)

Bounding-box relations only: no oriented bounding boxes, no surface contact, no collision detection or
avoidance, no physics, load or strength analysis, no manufacturability check, no relations to more than one
object at a time, no absolute positioning, no automatic layout. Free-form text, images and multi-view
reconstruction remain M012B and M012B-T02, which need their own requirements and owner decisions.
