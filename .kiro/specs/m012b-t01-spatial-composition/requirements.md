# Requirements Document

## Introduction

M012B-T01 adds deterministic, local-first spatial composition to the ShapeIn3D SDK: several named objects,
each positioned relative to another by the axis-aligned bounds of its actual, executed geometry. It is a
foundational subtask of M012B (design interpretation). It does not deliver general natural-language design
interpretation, image-to-geometry interpretation, multi-view reconstruction (M012B-T02) or provider-backed
design intelligence; those remain blocked on their own requirements and owner decisions.

The work builds on LF-001 (PR #20, merge commit fb2ada8): the rule-based instruction parser
(`shapein3d.instructions`), the geometry IR and compiler (`shapein3d.compiler`), the executor
(`shapein3d.executor`) and the generation workflow (`shapein3d.workflows`). ADR-003 (local-first, zero paid
API) applies without change.

## Glossary

- **Subject**: the object a placement moves.
- **Reference**: the object a placement is measured against. It is not moved or consumed.
- **Bounds**: the axis-aligned bounding box (`BoundingBox3D`) of an object's executed mesh in world space,
  after every transform applied to it so far. For curved shapes it is the bounds of the tessellated mesh.
- **Gap**: a non-negative distance between facing bounds along one axis.
- **Frame**: `shapein3d_rh_z_up_v1`: right-handed, +X right, +Y forward, +Z up. Lengths in the document's
  unit (millimetres by default), angles in radians.

## Requirements

### Requirement 1: Placement as a geometry operation

**User Story:** As an SDK user, I want to describe that one object is positioned relative to another, so
that the SDK computes the translation from the real geometry instead of me guessing coordinates.

#### Acceptance Criteria

1. THE IR SHALL provide a `place` operation with an `input` (the subject), a `reference` and one to three
   per-axis placement rules, each on a distinct axis.
2. WHEN a `place` step executes, THE executor SHALL compute the bounds of the subject's mesh and of the
   reference's mesh as they are at that point in the plan, and translate the subject only.
3. THE executor SHALL leave every axis without a rule unchanged.
4. THE translation SHALL be computed with exact rational arithmetic and rounded once per axis, so that it
   is identical on every platform for the same input meshes.
5. WHEN the subject or reference has existing translations, rotations or scales, THE placement SHALL use
   the bounds after those transforms.
6. THE executor SHALL record the applied translation in the step's provenance.
7. THE operation SHALL be additive: every document that was valid before SHALL compile to the same plan and
   the same digest.

### Requirement 2: Exact relationship semantics

**User Story:** As an SDK user, I want every supported relationship to have one documented meaning, so
that results are predictable.

#### Acceptance Criteria

1. THE rules SHALL be: `after` (subject minimum = reference maximum + gap), `before` (subject maximum =
   reference minimum − gap), `center` (subject centre = reference centre + offset), `min` (subject minimum
   = reference minimum + offset) and `max` (subject maximum = reference maximum + offset).
2. THE text relationships SHALL map to rules: right of → X after; left of → X before; in front of → Y after;
   behind → Y before; above → Z after; below → Z before; on top of, on, onto → Z after with gap 0; under,
   underneath, beneath → Z before with gap 0.
3. THE gap SHALL default to zero, and a gap SHALL NOT be negative.
4. WHEN `centered` follows a relationship without axes, THE subject SHALL be centred on the reference on
   every axis the statement does not otherwise constrain; with axes, on those axes only.
5. `center S on R` SHALL rest S on top of R and centre it on X and Y (or on the axes given); `center S in R`
   and `center S with R` SHALL centre it on all three axes (or on the axes given).
6. `align S with R along <axes>` SHALL centre S on R on those axes; `align S with the <side> of R` SHALL make
   that side of S flush with the same side of R.
7. THE documentation SHALL state that placement is a bounding-box relationship, not surface contact,
   collision detection, physics, structural analysis or manufacturing feasibility.

### Requirement 3: Text instructions

**User Story:** As a user of `parse_instructions`, I want to write placements in the fixed vocabulary, so
that assemblies can be described in plain text without an AI service.

#### Acceptance Criteria

1. THE parser SHALL accept `place`, `put` and `position` statements with one or more relationships to one
   reference, `center`/`centre` statements and `align` statements, as documented.
2. THE parser SHALL read explicit distances (`10 mm to the right of`, `above base with a gap of 10 mm`,
   `with a 5 mm gap`) in any supported length unit and convert them exactly to the document unit.
3. WHEN a statement constrains one axis twice, gives a gap to a contact relationship, gives two gaps, or
   places an object relative to itself, THE parser SHALL report `conflicting_parameter`.
4. WHEN a relationship word outside the vocabulary is used (for example `next to`, `inside`, `between`),
   THE parser SHALL report `unsupported_relationship`.
5. WHEN a statement names more than one reference object, THE parser SHALL report a structured diagnostic
   and not guess.
6. Missing, ambiguous and consumed references SHALL use the existing reference diagnostics.
7. Existing statements SHALL keep their meaning: `place a ...` and `place <shape> with ...` still create
   an object, and every text that parsed before SHALL produce the same document.
8. THE parser SHALL NOT raise for malformed input, and SHALL respect the existing input limits.

### Requirement 4: Workflow, verification and determinism

**User Story:** As an application developer, I want assemblies to go through the existing compile,
execute, verify and export path, so that I get verified, reproducible components.

#### Acceptance Criteria

1. `generate_from_instructions` and `GeometryGenerationWorkflow` SHALL generate placed components without
   any new parameter, provider or credential.
2. EVERY component of an assembly SHALL be verified; a failure in any step SHALL return no partial result as
   verified.
3. Repeated runs SHALL produce identical plans, mesh digests and diagnostics.
4. THE cross-platform determinism report SHALL include an exact placement case, pinned in the tests.

### Requirement 5: Local-first and safety

**User Story:** As the project owner, I want the feature to keep the zero-paid-API guarantee.

#### Acceptance Criteria

1. THE feature SHALL run with no network, no API keys, no cloud account, no AI SDK and no optional geometry
   engine (except for Booleans, as before).
2. THE offline tests SHALL exercise spatial composition under the network and subprocess audit guard.
3. THE parser SHALL NOT evaluate, import or execute anything derived from the text.

### Requirement 6: Documentation and evidence

1. THE SDK README, root README, architecture document, roadmap and an ADR SHALL describe the feature, its
   semantics and its limitations, and distinguish deterministic composition from AI design interpretation.
2. A runnable example SHALL build an assembly from text and write verified files.
3. THE roadmap SHALL show M012B-T01 as a subtask, with M012B and M012B-T02 still open.
