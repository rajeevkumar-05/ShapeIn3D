# M012B-T01 Spatial Composition Design

## Overview

Placement becomes one new IR operation, `place`, resolved by the executor from the bounds of the meshes it
has just built. The text parser gains placement statements that produce `place` nodes. Everything else
(compilation, ordering, cycle detection, verification, export, provenance) is the existing machinery.

```
text --parse_instructions--> GeometryDocument (with place nodes)
     --compile_geometry-----> ExecutionPlan (ordered, digest)
     --execute_plan---------> meshes; each place step reads the bounds of its two inputs
     --verify_mesh----------> every output verified
     --export_mesh (opt.)---> files
```

## Decision: resolve placement at execution time

Alternatives considered:

| Option | Where bounds come from | Verdict |
|---|---|---|
| A. Parser computes translations analytically and emits `translate` nodes | Formulas per primitive and transform | Rejected. Bounds of a rotated cylinder or a Boolean result are not known without building the mesh; the parser would duplicate geometry and could disagree with the executed mesh. |
| B. New `place` IR node, resolved by the executor | `Mesh3D.bounds` of the executed inputs | Chosen. Uses the real geometry after every transform and Boolean, needs no new engine, and keeps the compiler pure. |
| C. A separate assembly solver outside the plan | A second geometry pipeline | Rejected. A parallel system with its own ordering, provenance and verification. |

Consequences: the compiler validates `place` nodes (references, cycles, magnitudes) without computing
geometry; the plan digest identifies the placement rules, not the resulting coordinates; the executor's
provenance records the translation it applied.

## Components and interfaces

### IR (`shapein3d.compiler.ir`)

```python
class PlacementMode(StrEnum):  # after, before, center, min, max
class AxisPlacement(ContractModel):
    axis: Literal["x", "y", "z"]
    mode: PlacementMode
    distance: float = 0.0  # a gap (>= 0) for after/before; a signed offset for center/min/max
class PlaceNode(_Node):
    op: Literal["place"] = "place"
    input: NodeId          # moved
    reference: NodeId      # measured against; unchanged, not consumed
    axes: tuple[AxisPlacement, ...]  # 1 to 3 rules, distinct axes, normalised to x, y, z order

# shapein3d.executor (the compiler stays data-only and imports no arithmetic module)
def placement_translation(node: PlaceNode, subject: BoundingBox3D, reference: BoundingBox3D) -> Vector3D
```

`node_inputs(place)` is `(input, reference)`, so the compiler's existing ordering (Kahn's algorithm, smallest
id first), cycle reporting, dependency depth and unused-node analysis apply unchanged. `input == reference`
is rejected by IR validation (`invalid_parameter` from the compiler), not reported as the `repeated_input`
warning, because a node cannot be placed relative to itself. Distances are bounded by `CompilerLimits.max_length`. The result's
representation is the subject's. `"place"` is appended to `OPERATIONS`; `COMPILER_VERSION`,
`PLAN_DIGEST_VERSION`, `IR_VERSION` and `EXECUTOR_VERSION` are unchanged because the change is additive.

### Translation rule

For each rule on axis `a`, with subject bounds `[s0, s1]` and reference bounds `[r0, r1]`, distance `d`:

| Mode | Target | Translation |
|---|---|---|
| after | subject min = r1 + d | r1 + d − s0 |
| before | subject max = r0 − d | r0 − d − s1 |
| center | subject centre = (r0 + r1)/2 + d | (r0 + r1)/2 + d − (s0 + s1)/2 |
| min | subject min = r0 + d | r0 + d − s0 |
| max | subject max = r1 + d | r1 + d − s1 |

Each translation is computed exactly with `fractions.Fraction` and rounded once to a float. Applying it adds
one more rounding per coordinate, so the target equality holds exactly whenever the coordinates are exactly
representable (for example millimetre values with few binary digits) and otherwise to within one rounding.
A non-finite translation or a unit mismatch raises `ValueError`, which the executor reports as
`invalid_parameter`.

### Executor (`shapein3d.executor`)

`OPERATION_TABLE["place"]` computes the translation from the two input meshes and applies it through the
same `mesh_transform` kernel path as `translate` (the built-in `DeterministicTransformKernel` by default).
`REQUIRED_CAPABILITY["place"]` is `mesh_transform`. `StepRecord.offset` (new, optional) holds the applied
translation for a place step and is None otherwise.

### Parser (`shapein3d.instructions`)

New statements (verbs `place`, `put`, `position`, `center`, `centre`, `align`):

```
place S <relationship> R [<relationship> R]... [centered [along|on <axes>]] [with a gap of D | with a D gap]
<relationship> := [D] [to the] right of | [D] [to the] left of | [D] in front of | [D] behind
                | [D] above | [D] below | on top of | on | onto | under | underneath | beneath
center S on R [along <axes>]          rest on top, centre on X and Y (or the axes)
center S in|with R [along <axes>]     centre on X, Y and Z (or the axes)
align S with R along <axes>           centre on the axes
align S with the <side> [and <side>]... of R   side in left, right, front, back, top, bottom
```

`place` stays a create verb when it is followed by an article, a number, or when the statement contains no
relationship word (outside a `named`/`called` name), so `place a 10 mm cube` and `place cube with side 5 mm`
keep their meaning. `another` is accepted as an article. No word becomes reserved, so every name that was
valid stays valid, and no new verb is added to the statement splitter.

Each statement produces one `PlaceNode` with id `<object>.place<n>`, recorded as an `InterpretedStatement`
with `action=place`, `reference` and `placement` (the `AxisPlacement` rules, distances in the document unit).
New diagnostic code: `unsupported_relationship` (category `unsupported`).

## Data flow and ordering

Statements are sequential: a placement uses the reference as it is at that statement. Moving the reference
later does not move objects placed against it. Because a statement can only refer to earlier objects, text
cannot create a cycle; documents built directly can, and the compiler reports `circular_dependency`.

## Error handling

| Problem | Where | Code |
|---|---|---|
| Unknown, ambiguous or consumed object | parser | `unknown_reference`, `ambiguous_reference`, `consumed_reference` |
| Same axis twice, gap on a contact relation, two gaps, object relative to itself, two references | parser | `conflicting_parameter` |
| Negative gap, non-finite or out-of-range distance | parser | `invalid_dimension` |
| Relationship word outside the vocabulary | parser | `unsupported_relationship` |
| Nothing to place against | parser | `missing_parameter` |
| Duplicate axes, negative gap, input equal to reference (document API) | IR validation | `invalid_parameter` |
| Missing node, cycle, distance above `max_length` | compiler | `missing_dependency`, `circular_dependency`, `invalid_parameter` |
| Non-finite translation | executor | `invalid_parameter` |

## Correctness properties

1. For every rule, after execution the subject's bound on that axis equals the target (exactly for
   representable values, otherwise within one rounding).
2. Axes without a rule are unchanged; the reference's mesh is unchanged.
3. Placement after rotation or scaling uses the transformed bounds.
4. Same input, same plan digest, mesh digests, provenance and diagnostics.
5. Every existing document compiles to the same digest.

## Testing strategy

- `tests/test_spatial_composition.py`: IR validation and translation arithmetic; compiler handling (missing
  reference, cycle, repeated input, magnitude limit, representation); executor (every mode on every axis,
  differing sizes, non-origin, rotated, scaled, fractional, chains, provenance offset); parser (every
  relationship, gaps and units, centring, alignment, diagnostics, determinism, compatibility of `place`);
  workflow examples A to D with verification.
- Existing suites unchanged; `test_compiler_compatibility.py` still pins the old digests.
- `tests/test_local_first.py`: spatial composition in the offline workload.
- `scripts/determinism_report.py` and `tests/test_cross_platform_determinism.py`: an exact placement case.

## Limitations

- Axis-aligned bounds only: no oriented bounding boxes, no surface contact, no collision detection or
  avoidance, no physics, strength or manufacturability.
- For curved shapes the bounds are those of the tessellated mesh, slightly inside the ideal surface.
- One reference object per statement; no relationships between three objects (`between`), no
  containment (`inside`), no proximity words (`next to`, `near`).
- No absolute positioning (`move to`), as before.
