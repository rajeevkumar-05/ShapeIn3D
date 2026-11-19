# Implementation Plan

Status: **revision 3, approved; tasks 1-8 complete; merged.** PR #23 was merged into `main` on 19 November 2026 as
377efc2 (final PR head c3d9b57); CI run 44511619807 on the PR head and post-merge run 44512994622 on 377efc2 each
passed all 10 jobs. See task 8 for the evidence and for what it does not show.
Each task ends with its focused tests, Ruff, the type baseline and the existing suites that touch the changed modules; task 8 runs everything.

- [x] 1. Exact shape-pair squared distance
  - Objective: integer scaling of a mesh pair, the bit-length preflight constants, shape classification (triangle,
    segment, point), exact contact tests, exact squared-distance primitives (design 1 and 2).
  - Files: new `geometry/_distance.py` (private); new `tests/test_geometry_distance_primitives.py`.
  - Depends on: `_exact` only.
  - Acceptance: requirement 1.5; the derived constants `k`, `c` bound the bits produced on extreme inputs; a piercing
    edge gives `d2 = 0` with all 15 candidates positive.
  - Risk: parallel-edge and degenerate branches; dedicated cases.
  - Result: `k = 11`, `c = 13` (bound `11 (B + 1) + 13`; it also covers the integers formed by the `_exact` contact
    predicates, whose crossing-range comparison reaches `11D + 12`). `scale_pair` returns `(lists, unit, bits)`.
  - _Requirements: 1, 4.3_

- [x] 2. Canonical hierarchy, exact search, frontier limits and `minimum_distance`
  - Objective: canonical face order, integer BVH, exact box bounds, `(LB, id_a, id_b)` queue, measurement search with
    peek termination, preflight of every limit, `ClearanceLimits`, `DistanceAnalysis` (squared-distance fields,
    `approximate_distance`), `ClearanceSession`.
  - Files: new `geometry/distance.py`; `geometry/__init__.py` exports; new `tests/test_geometry_distance.py`;
    additive update of the inventories in `tests/test_geometry_exports.py`.
  - Depends on: 1.
  - Acceptance: requirements 2, 3 and 4 (exhaustive reference on 300 random pairs; instrumented pruning check;
    identical results on shuffled inputs; each limit at its boundary). The benchmark and adversarial fixtures run;
    their counters are recorded in this task's notes and final default limits are proposed to the owner.
  - Risk: exact leaf cost on the offset-grid fixture; measured here.
  - Result: `geometry/distance.py` (`ClearanceLimits`, `DistanceAnalysis`, `ClearanceSession`, `minimum_distance`),
    `benchmarks/clearance_distance_benchmark.py`. Hierarchies are built once per mesh in its own power-of-two unit and
    shifted exactly to the pair's unit; child pairs whose `LB >= U2` are not queued; `queue_peak` counts reserved
    entries, so `max_queue_entries = queue_peak` is exactly enough. Tests: 51 in `test_geometry_distance.py`
    (300 random pairs against the brute force, 150 against the task 1 reference, every limit at its boundary).
  - Measured (Windows x64, Python 3.12, default limits, all complete; Windows only, not compared across platforms: the
    sphere and cylinder coordinates come from the C library's sin and cos):
    sphere 9,800 x 9,800 faces: `bvh_nodes` 14,622, `node_pairs` 318, `exact_tests` 180, `queue_peak` 233,
    B = 113 bits (bound 1,267), 0.25 s search + 0.25 s build. Plates 7,200 x 7,200: 8,190 / 21,215 / 9 / 21,215,
    `d2 = 1`, 0.15 s. Cylinders 1,024 x 1,024: 1,022 / 4,508 / 16 / 4,508, `d2 = 1`, 0.03 s. Equal bounds are
    expanded in node-id order (breadth first) before a leaf pair is reached, which is what drives the plate counts.
    Proposal to the owner: keep the provisional defaults (the largest fixture uses about 1 % of `max_node_pairs`).
  - _Requirements: 2, 3, 4, 10_

- [x] 3. Requirement values, overrides and the decision rules
  - Objective: `ClearanceRequirement`, `ClearanceOverride`, `ClearanceOutcome`, `ClearanceMeasurement`, D5 validation,
    exact unit conversion, `decide`, `CheckCode.ASSEMBLY_CLEARANCE`, `NotRunReason.CLEARANCE_UNDETERMINED`.
  - Files: new `verification/clearance.py`; `verification/report.py` (two members and a label);
    `verification/__init__.py`; new `tests/test_verification_clearance.py`; the README verification section names the
    new code (its existing test requires every `CheckCode` to be named).
  - Depends on: 2.
  - Acceptance: requirements 5, 6 and 7.1-7.2 (every row of the decision table, D5 inputs, override validation).
  - Result: `verification/clearance.py` (`ClearanceRequirement`, `ClearanceOverride`, `ClearanceOutcome`,
    `ClearanceMeasurement`, `decide`, `required_squared`); `CheckCode.ASSEMBLY_CLEARANCE`,
    `NotRunReason.CLEARANCE_UNDETERMINED` and a label in `report.py`; README names `assembly_clearance`. Addition
    beyond D5, for review: a minimum has at most 100 digits and an exponent within +-100 (bounds the exact arithmetic).
  - _Requirements: 5, 6, 7_

- [x] 4. Assembly integration and serialization compatibility
  - Objective: the additive fields, override lookup and precedence, report outcome over both checks, shared clearance
    budget, the wrap serializers.
  - Files: `verification/assembly.py`; additions to `tests/test_verification_assembly.py`; stored M014-T01
    serializations as a test fixture (generated from `main` at 1049ce2 before any change).
  - Depends on: 3.
  - Acceptance: requirement 9 (byte-identical serialization with `clearance=None`; `interference.report` unchanged;
    M014-T01 tests unchanged); requirements 7.3 and 8.1-8.2.
  - Risk: the wrap serializer with `ContractModel`; if it cannot preserve output, stop and return to the owner.
  - Result: wrap serializers drop the new keys when None; the 10 fixtures in `tests/fixtures/assembly_v1` (written by
    `tests/assembly_compat_cases.py` from a `git archive` of 1049ce2) are byte-identical in `model_dump()` (repr),
    `model_dump(mode="json")` and `model_dump_json()`; `interference.report` unchanged. Pre-existing and unchanged:
    a dump that holds a `CheckResult` carries its computed `message` and does not validate back (the fixtures record
    this per case); owner-accepted exception to requirement 9.1, which predates M014-T02. Added after review: serialization
    schemas kept (fix 007e5d8; `assembly_schemas_v1.json`), `GenerationResult` digests from 1049ce2
    (`assembly_generation_v1.json`), adversarial plate and cylinder tests. Tests: 43 in `tests/test_verification_clearance.py`; 521 tests of the affected suites pass.
  - _Requirements: 7, 8, 9_

- [x] 5. Workflow integration
  - Objective: `GenerationFailureCode.ASSEMBLY_CLEARANCE_FAILED`, the precedence rule, report-only export.
  - Files: `workflows/generation.py`; additions to `tests/test_verification_assembly.py`; the README generation workflow
    code table.
  - Depends on: 4.
  - Acceptance: requirement 8.3; sinks never called when blocked; unchanged without clearance.
  - Result: `GenerationFailureCode.ASSEMBLY_CLEARANCE_FAILED` (between interference and incomplete, matching the
    README table); blocking uses `report.failed` then `report.clearance_failed` then incomplete; override names
    join the `unknown_spec_output` check; an override outside explicit `pairs` raises `ValueError` in the
    constructor. 11 tests added in `ClearanceWorkflowTests` (`tests/test_verification_assembly.py`); M014-T01 tests
    unchanged.
  - _Requirements: 8_

- [x] 6. Determinism, offline and isolation
  - Objective: an exact clearance entry in `scripts/determinism_report.py`, pinned (additively) in
    `tests/test_cross_platform_determinism.py`; a clearance workload in `tests/test_local_first.py`.
  - Depends on: 4 (5 for the workflow part).
  - Acceptance: base and full environments identical locally; base-only wheel import isolation.
  - Result: `clearance.report` = `a6d09e2bd9c58296ba10277b0ee1468438fb93296d209daecd0468280e0fa77a` and
    `clearance.summary` pinned (the INTERFERENCE_TEXT boxes, 2.5 mm default, 2.6 mm override for base/shelf);
    `interference.report` unchanged. `--compare` of base and full reports: every exact entry identical (engine
    entries absent in base, as before). Offline workload extended with a clearance run (distance, report, blocked and
    report-only export). Base and images installs: 99 passed, 2 skipped (engine-only, pre-existing). Ubuntu and Windows: passed in CI
    run 44436866327, including the cross-platform determinism comparison.
  - _Requirements: 3.5, 11_

- [x] 7. Example and documentation
  - Objective: SDK README "Assembly clearance" section with a tested example, root README, architecture document,
    roadmap, ADR-006 accepted, `examples/assembly-clearance/`.
  - Depends on: 5.
  - Result: README section with an executed example and tables checked against the code; root README; SDK-ARCHITECTURE
    section; ADR-006 accepted with implementation notes and measurements; roadmap section;
    `examples/assembly-clearance/verify_clearance.py` (tested: output, options, exit codes; runs in the base install
    and in the offline workload).
  - _Requirements: 11_

- [x] 8. Quality gates and delivery
  - Three installation configurations, Ruff, type baseline, compileall, wheel distribution, `git diff --check`; PR;
    CI on Ubuntu and Windows (10 jobs).
  - Local (Windows x64, Python 3.12): base 4,016 passed / 266 skipped, images 4,153 / 129, full 4,281 / 1 (every skip
    expected per `check_test_environment.py`); Ruff clean; no new type errors (33 baseline); compileall clean;
    distribution verification (wheel contents, fresh installs without extras and with geometry-mesh, smoke script with a
    clearance check) 7 passed; determinism base vs full identical.
  - GitHub Actions: PR #23, workflow SDK CI, run 44436866327 (https://github.com/rajeevkumar-05/ShapeIn3D/actions/runs/44436866327) on commit
    a9388b9911f899d469d424eb604b3948c90fd944: success, all 10 jobs passed (Tests on Ubuntu and Windows in the base, images
    and full configurations, Distribution on Ubuntu and Windows, Lint and type check, Cross-platform determinism).
    That run was on an earlier commit of the PR; the review fixes followed (007e5d8, then c3d9b57).
  - Final PR head: c3d9b57bab0a46ad7276e9e05e5d96577cf724ea. SDK CI run 44511619807
    (https://github.com/rajeevkumar-05/ShapeIn3D/actions/runs/44511619807, `pull_request`): success, 10 of 10 jobs.
  - Delivery: PR #23 merged on 19 November 2026; merge commit 377efc2dd208f2525462bd610887da3085be2e43. Post-merge
    run 44512994622 (`push` on 377efc2): success, 10 of 10 jobs. Its determinism report is the one that showed the
    curved-geometry differences between Ubuntu and Windows that M015 then removed.
  - Review evidence: GitHub records no submitted review and no inline review comment on PR #23 (reviews and review-comments APIs,
    checked when this record was reconciled). The merge and the CI run are evidence of delivery and of passing checks,
    not of a separate formal review. The findings raised and decided during delivery are
    recorded in ADR-006 ("Review disposition", including "Final review of PR #23, owner decisions") and in task 4
    above ("Added after review"); no separate written review report was located in the repository.
