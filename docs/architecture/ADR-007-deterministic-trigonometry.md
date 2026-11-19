# ADR-007: Correctly rounded trigonometry for platform-independent curved geometry

- Status: **Accepted, implemented and merged** (M015, PR #24, merge commit 1a18b60; post-merge CI run 44530788926
  passed). macOS joins the determinism comparison with M016.
- Date: 2026-11-19
- Scope: `shapein3d.contracts` (new private module `_trig`), `geometry.primitives` (sphere, cylinder, cone, tube),
  `contracts.spatial.Transform3D.from_axis_angle`. Specification: `.kiro/specs/m015-deterministic-curved-geometry/`.

## Problem

Every curved primitive and every rotation of the SDK called `math.sin` and `math.cos`. CPython takes these from the
platform's C library, and C libraries are not required to round correctly. The SDK's own CI shows the effect: in the
determinism report of the post-merge run of PR #23 (run 44512994622, Ubuntu against Windows), all 24 exact entries
agree, but 8 of the 11 C-library entries differ (the sphere, cylinder and rotated rod digests and four exports of the
sphere). On Windows, 119 of 2,106 sampled angles (about 6 %) give a `math.sin` or `math.cos` one ulp away from the
correctly rounded value.

Consequences: the same geometry document gives different mesh digests on Linux and Windows as soon as it contains a
sphere, a cylinder, a cone, a tube or a rotation; such digests cannot be pinned; exports, measurements, interference
and clearance results of curved parts are only repeatable on one platform; ADR-004 placements inherit the caveat
through the bounds of curved shapes; and the M014-T02 benchmark counts could not be compared across platforms.

## Alternatives

| Approach | Why not chosen |
|---|---|
| Keep `math.sin` / `math.cos` and document the caveat (status quo) | Leaves every curved digest platform-dependent; the problem above |
| Round the libm result (to fewer bits) | Moves the disagreement to rounding boundaries without removing it; changes all coordinates |
| Exact rational angles in turns with algebraic sin/cos tables | Only some angles have closed forms; no general solution |
| `decimal` arithmetic at high precision, then `float()` | Correct, but slow, and `decimal` precision management is easy to get wrong; integers are simpler to bound |
| A vendored correctly rounded C library (CORE-MATH, CRlibm) | A compiled dependency; the SDK is pure Python (ADR-003) |
| NumPy | Not in the base installation, and not correctly rounded either |

## Decision

- `shapein3d.contracts._trig.sin_cos(x)` returns `(sin x, cos x)`, each the float nearest to the exact value, using
  integers only: the dyadic argument is scaled exactly, pi comes from Machin's formula with guard bits, the argument is
  reduced by multiples of pi/2, the Taylor series is summed in fixed point, and Ziv's test accepts a result only when
  both ends of a proven error interval round to the same float (otherwise the precision doubles). Ties cannot occur
  for nonzero arguments (Lindemann), so the loop ends; a precision cap of 65,536 bits turns a defect into an
  `ArithmeticError` instead of an endless loop.
- The module is private and lives in `contracts`, which has no SDK dependency, because both `contracts.spatial`
  (rotations) and `geometry` (tessellation) need it; `geometry/transform_kernel.py` already imports
  `contracts._exact` the same way.
- Tessellation keeps its angles exactly as before (`2 * math.pi * i / n` and `math.pi * ring / rings`, IEEE basic
  operations) and its float expressions; only the sine and cosine change. The sphere computes each longitude's sine
  and cosine once (the same floats as before, fewer calls). `from_axis_angle` keeps the Rodrigues formula.
- The determinism report moves the sphere, cylinder, rotation and export entries from the `libm` group into the pinned
  `exact` group. The `libm` group stays, empty, so reports remain comparable.

## Consequences

- Curved geometry and rotations are bit-identical on every platform with the same Python float semantics (IEEE 754
  binary64, round-to-nearest), by construction. Verified: SDK CI run 44524730613 on 5fbbcef (Ubuntu and Windows, all 10 jobs) passed the
  cross-platform determinism job with the curved entries in the pinned exact group. Other platforms are not tested.
- Correct rounding rests on a hand-derived error bound (the largest measured error is about 1 % of the bound used)
  and on comparison with an independent `decimal` reference over thousands of arguments, including the hardest of
  200,000 random ones (within 2e-6 ulp of a rounding midpoint). It is not a machine-checked proof.
- Compatibility: a coordinate changes only where the platform's C library was not correctly rounded, and then by one
  ulp; where the library was correctly rounded (most angles) nothing changes. Mesh digests of curved shapes can
  therefore change on some platforms. No curved digest was pinned before (they could not be), and plan digests are
  unchanged because compilation never evaluates sine or cosine.
- Performance (Windows x64, Python 3.12, best of three): `sin_cos` takes 2.6 to 9.4 microseconds per call (6.5 for
  typical tessellation angles, 9.4 for arguments near 1e300) against about 0.1 for `math.sin` plus `math.cos`. The
  largest sphere (256 x 512) needs 767 calls, about 6 ms of the 1.9 s it takes to build; `from_axis_angle` takes
  about 48 microseconds. No argument among 100,895 tried needed a second precision pass.
- Not covered: `math.atan2` in the repair kernel's winding-number test (its result is rounded to an integer with a
  slack, so last bits do not change a decision) and in the simplification quality report's dihedral angles (a
  measurement, not geometry). `math.hypot`, `math.sqrt` and `math.radians` are implemented by CPython itself or
  are basic IEEE operations and are platform-independent.
- The M014-T02 benchmark counts were measured before this change on Windows; they were not re-measured.
