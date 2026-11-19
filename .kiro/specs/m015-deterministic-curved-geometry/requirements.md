# M015: Platform-independent curved geometry (correctly rounded trigonometry)

Status: **implemented on `feat/m015-deterministic-curved-geometry`, awaiting review.** Decision record: ADR-007.

## Problem statement

The SDK promises deterministic output, but every sphere, cylinder, cone, tube and rotation depends on the C library's
`math.sin` and `math.cos`. CI evidence (post-merge run 44512994622 of PR #23): Ubuntu and Windows agree on all 24 exact
entries of the determinism report and disagree on 8 of the 11 curved entries. Curved mesh digests cannot be pinned,
so plans with curved parts are not reproducible across machines, and every downstream result (exports, measurements,
placement, interference, clearance) inherits the platform dependence.

## Architectural context

- `geometry/primitives.py` computes ring and sphere coordinates as `radius * math.cos(angle)` and
  `radius * math.sin(angle)` on angles formed with IEEE basic operations.
- `contracts/spatial.py`, `Transform3D.from_axis_angle`, is the only rotation constructor; the executor's `rotate`
  operation and the instruction parser's rotations go through it.
- `scripts/determinism_report.py` keeps three groups: `exact` (pinned), `libm` (bounded against a `decimal`
  reference, not pinned) and `engine`.
- `contracts` has no SDK dependency; `geometry` may import `contracts` (ADR boundary rules).

## Goals

1. Curved tessellation and rotations bit-identical on every platform.
2. No change to angles, tessellation topology, float expressions, APIs or plan digests.
3. Pure Python, no dependency, no measurable effect on the cost of normal tessellation.

## Non-goals

- Exact (rational) curved geometry, analytic surfaces or solids.
- Changing `math.atan2` uses that are not geometry (repair winding number, simplification quality angles).
- A public trigonometry API; the module is private.
- Re-measuring the M014-T02 benchmarks.

## Requirements

1. `sin_cos(x)` SHALL return `(sin x, cos x)`, each the float nearest to the exact value, for every finite float,
   including tiny, subnormal and huge arguments and arguments near multiples of pi/2. It SHALL keep the sign of zero
   (`sin_cos(-0.0) == (-0.0, 1.0)`), reject NaN and infinities (`ValueError`) and non-numbers and booleans
   (`TypeError`), and accept `int`.
2. It SHALL use no C-library transcendental function and SHALL terminate: a precision cap raises `ArithmeticError`.
3. `tessellate_sphere`, `tessellate_cylinder`, `tessellate_cone`, `tessellate_tube` and
   `Transform3D.from_axis_angle` SHALL use it and keep their angles and expressions.
4. The determinism report SHALL pin the sphere, cylinder, rotated cylinder, sphere exports and rod measurements in the
   exact group; existing pinned values SHALL be unchanged; the `libm` group SHALL remain in the report format.
5. Acceptance: an independent `decimal` reference (Gauss-Legendre pi, reduction by 2 pi) agrees with every result on
   tessellation angles up to 1,024 segments, random and rotation angles, arguments next to multiples of pi/2, and
   huge and tiny arguments; tessellated coordinates and rotation matrices equal the SDK's float expressions applied to
   reference values, bit for bit; replacing `sin_cos` with the C library fails these tests on a platform whose library
   is not correctly rounded; the CI determinism comparison of Ubuntu and Windows passes with the new exact entries.
