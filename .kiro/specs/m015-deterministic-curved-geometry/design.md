# M015 Design: correctly rounded trigonometry

## Selection

Assessed after M014-T02 merged (main at 377efc2):

| Candidate | Assessment |
|---|---|
| M012A cloud provider adapter (local, unpushed) | An optional, isolated integration; no other milestone depends on it; needs live cloud-service evidence the project cannot produce offline |
| M012B design interpretation, M011B STEP export | Blocked on owner decisions (recorded in the roadmap) |
| Application work (PartScout, SpaceFit) | Premature: the SDK documents unresolved determinism caveats in its core geometry |
| `GenerationResult.model_dump_json()` with binary exports | A real limitation, but localized to one serialization path |
| **Platform-independent curved geometry** | Selected: a correctness defect in a core guarantee, proven by the SDK's own CI (8 of 11 curved determinism entries differ between Ubuntu and Windows); affects every curved primitive and rotation and everything built on them (exports, measurements, placement, interference, clearance); unblocks pinned curved digests, reproducible plans across machines, cross-platform benchmark comparison and content-addressed assets of curved parts |

## Algorithm (`contracts/_trig.py`)

1. `x = n / 2**q` exactly (`float.as_integer_ratio`). Choose `b = w + e + 8`, where `|x| < 2**e` and `w` is the working
   precision (128 bits plus the binary exponent of a tiny `x`). `x_b = x * 2**b`, exact when `q <= b`, else floored.
2. `pi_b = pi * 2**b` from Machin's formula `16 atan(1/5) - 4 atan(1/239)` with 32 guard bits (error below 2),
   cached per precision.
3. `k = round(2 x_b / pi_b)`, reduced argument `2 x_b - k pi_b` = `r * 2**(b+1)`; `r` taken at `w` bits on its
   magnitude (sign applied afterwards, so floor shifts of negative numbers cannot stall the series).
4. Taylor series of `sin r` and `cos r` in fixed point, terms floored, until a term is 0.
5. Quadrant `k mod 4` selects `(s, c)`, `(c, -s)`, `(-s, -c)` or `(-c, s)`.
6. Ziv: `E = 64 + 16 N` (proven bound `3 + 4 N`, see the module documentation). If `(v - E) / 2**w` and `(v + E) / 2**w`
   round to the same float (Python's integer true division rounds correctly), that float is the answer; otherwise
   `w` doubles, up to 65,536 bits.

## Integration

- `primitives.py`: the sphere computes `(sin, cos)` once per longitude and once per latitude; `_ring` (shared by the
  cylinder, the cone and the tube) uses `sin_cos`; the cylinder now calls `_ring` instead of an identical inline copy.
- `spatial.py`: `from_axis_angle` uses `sin_cos(angle)` and `sin_cos(angle / 2)[0]` in the unchanged Rodrigues formula.
- `determinism_report.py`: `curved_entries()` (the former `libm_entries` content) joins the exact group;
  `libm_entries()` returns nothing.

## Testing

- `tests/test_contracts_trig.py`: correct rounding against an independent `decimal` reference; special values and
  types; symmetry; the Ziv doubling path (forced by a tiny start precision); independence from the pi cache; the
  precision cap; no call to `math.sin` or `math.cos` from tessellation or rotation; bit-exact sphere, cylinder, cone,
  tube and rotation coordinates against reference values.
- `tests/test_cross_platform_determinism.py`: 11 new pinned exact entries (additive); the compare test uses a
  synthetic libm entry because the group is empty; `LibmBoundTests` unchanged as a second, independent bound.
- Full suite in the base, images and full configurations; CI on Ubuntu and Windows compares the reports.

## Risks and limitations

- A coordinate can change by one ulp where a platform's C library was not correctly rounded, so curved digests
  computed before M015 can differ (none were pinned).
- Python floats must be IEEE binary64 with round-to-nearest (true for CPython on all supported platforms).
- `math.atan2` remains in two non-geometry measurements (ADR-007).
