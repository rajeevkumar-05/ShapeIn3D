# Design: shapein3d.parts, part 2

## Modules

| File | Holds |
|---|---|
| `parts/_rules.py` | `RULES`, `RuleInfo`, `RuleField`: the rules as data (name, one-line description, when it runs, the design fields it reads). |
| `parts/_check.py` | `check_design`, `CheckReport`, `Finding`, the thresholds as named constants, and one method per rule. Its docstring gives each rule's procedure. |
| `parts/_measure.py` | Mesh helpers: faces with normals and areas, separate pieces, signed volume, and `Solid.inside`, the point-in-solid test of the wall probes. |

## Decisions

- **Import rule.** `parts` imports `{"contracts", "geometry", "verification"}`. The checks need no executor, so it is
  not allowed; `exporters` was allowed later, for the STL files of the command line (`parts-03-command-line`).
- **Only listed functions.** `check_mesh_integrity`, `verify_assembly` (rules 7, 8), `minimum_distance` (rule 8),
  `apply_mesh_transform` (shrinking a part), `merge_meshes` (tests). `geometry.locate_point` exists but is not on the
  list, so the wall probes use `Solid.inside`, a floating-point ray-parity test with three fixed tilted directions;
  a degenerate ray on all three is `None` (undecided), which becomes a "could not verify" finding.
- **Shrunk component first (rules 7, 8).** The exact touching analysis costs about 9 s per pair on a 1,800-face part
  (pass-through checks of every contact), while the shrunk check that the spec asks for after it takes about 0.3 s.
  Checking the shrunk solid first, and the full-size one only when that is undecided, gives the same decisions
  (barring a part thinner than 0.001 mm inside the component's skin) and keeps the pen holder at about 5 s.
- **Shrinking a part (rule 8).** Scaled about its bounding-box centre so the box is 0.001 mm smaller on every side;
  faces inside the box move inward by less, which is enough to separate rounding contacts.
- **Turned 90 degrees (rule 2).** Comparing sorted horizontal sizes with the sorted bed sizes is the same test.
- **Thin size (rule 5a).** A box's and a cylinder's smallest size count, not only a box's height, so a vertical
  fin is caught too.
- **Probe depth (rule 5b).** Steps of 0.1 mm up to the minimum + 0.01 mm; a wall at least that thick is not measured
  further. Hole samples sit at side midpoints of the 64-gon (20 sides, evenly spread), so they lie on the real
  surface; side normals come from `Transform3D.from_axis_angle`, not the C library.
- **Hole edge (rule 6).** Probed at every side of the polygon at 5 heights, 0.001 and 0.05 mm behind the surface. A
  height where the hole cuts no material is skipped, so long holes and holes through several walls pass.
- **Bridging (rule 4).** Hole (any axis) and slot ceilings up to 10 mm across are left out; cutout ceilings are not,
  because their bridge length depends on the supports.
- **Pieces (rule 1).** A part in several pieces is a `sound_mesh` finding (check_mesh_integrity reports it only as a
  warning). A piece wound inward is a closed hollow, reported separately.
- **Pseudo-rules.** A build problem is a finding of rule `build`; an unknown `rules` entry one of rule `design`.

## Known limits

- The probes sample: a wall thinner than 0.1 mm between two layers, or narrower than the sample spacing, can be
  missed; the floor of a blind hole is not probed (the spec samples around holes only).
- A hole leaving the part through a sloped or curved face can count as breaking through at that height.
