"""Correctly rounded sine and cosine, independent of the platform's C library. Private (M015, ADR-007).

``math.sin`` and ``math.cos`` come from the C library, and C libraries are not required to round correctly: the
same angle can give values one ulp apart on Linux and Windows. Every curved coordinate and every rotation of the SDK
uses ``sin_cos`` instead, so curved geometry is bit-identical on every platform.

``sin_cos(x)`` returns ``(sin(x), cos(x))``, each the float nearest to the exact value (ties cannot occur: the sine
and cosine of a nonzero rational are transcendental). The computation uses integers only:

1. ``x`` is an integer times a power of two, so ``x * 2**b`` is formed exactly (or floored, below ``2**-b``).
2. ``pi * 2**b`` comes from Machin's formula ``pi = 16 atan(1/5) - 4 atan(1/239)`` in integers, with 32 guard bits.
3. ``k = round(x / (pi/2))`` and ``r = x - k pi/2`` (``|r|`` at most a little above ``pi/4``), at ``w`` fractional bits.
4. The Taylor series of ``sin r`` and ``cos r``, summed in integers until the terms vanish; the quadrant ``k mod 4``
   gives the signs and order.
5. Ziv's test: with ``E`` a proven bound on the absolute error (in units of ``2**-w``), if ``(v - E) / 2**w`` and
   ``(v + E) / 2**w`` round to the same float, the exact value, which lies between them, rounds to it as well.
   Otherwise ``w`` is doubled and the value recomputed. The test fails only when the result is extremely close to a
   rounding boundary; ``w`` starts at 128 bits beyond the scale of ``x``, which almost always suffices.

Error bound
-----------
In units of ``2**-w``: the reduced argument ``r`` is within 3 (the dyadic ``x`` is exact or floored, ``pi * 2**b`` is
within 2, and ``b`` exceeds ``w`` by at least the bits of ``k`` plus 8). Then ``r*r`` is within 7, every series term
is within 4 (each floored division adds at most 1, and the factorial denominators shrink the propagated errors),
and the sum is within ``3 + 4 N`` for ``N`` terms. The code uses ``E = 64 + 16 N``, a generous margin: a larger ``E``
can only make the test fail more often (and ``w`` double), never accept a wrong float.

Only finite floats are accepted (the contracts reject NaN and infinity). ``sin_cos(-0.0)`` is ``(-0.0, 1.0)``.

What is and is not proven: the bound above is a hand derivation, checked empirically (the largest measured error is
about 1 % of ``E``) and by comparison with an independent ``decimal`` reference on many thousands of arguments,
including every quadrant, the float neighbours of multiples of pi/2, huge and subnormal arguments and the hardest of
200,000 random ones. It is not a machine-checked proof. Termination for every finite float follows from the
transcendence of the sine and cosine of a nonzero rational (no result is ever exactly a rounding midpoint), so the
precision cap is only a guard against a defect.
"""

import math

_GUARD = 32
_START = 128
_LIMIT = 1 << 16
"""Precision cap in bits. Never reached for a float argument (the hardest doubles need a few hundred bits); a
defensive bound so that a defect cannot turn into an endless loop."""

_PI_CACHE: dict[int, int] = {}


def _atan_inverse(m: int, bits: int) -> int:
    """``atan(1/m) * 2**bits``, floored term by term (error below 2 per term)."""
    term = (1 << bits) // m
    total = term
    square = m * m
    n = 1
    while term:
        term //= square
        part = term // (2 * n + 1)
        total = total - part if n % 2 else total + part
        n += 1
    return total


def _pi(bits: int) -> int:
    """``pi * 2**bits`` within 2 (Machin's formula with guard bits)."""
    found = _PI_CACHE.get(bits)
    if found is None:
        g = bits + _GUARD
        found = (16 * _atan_inverse(5, g) - 4 * _atan_inverse(239, g)) >> _GUARD
        if len(_PI_CACHE) < 64:
            _PI_CACHE[bits] = found
    return found


def _series(x: float, w: int) -> tuple[int, int, int]:
    """``(sin x, cos x)`` times ``2**w`` and the error bound ``E`` (see the module documentation)."""
    numerator, denominator = x.as_integer_ratio()
    shift = denominator.bit_length() - 1  # denominator == 2**shift
    exponent = max(0, math.frexp(x)[1])  # |x| < 2**exponent
    b = w + exponent + 8
    pi_b = _pi(b)
    x_b = (numerator << b) >> shift if shift <= b else (numerator << b) // denominator
    k = (2 * x_b + pi_b // 2) // pi_b  # round(x / (pi/2))
    reduced = 2 * x_b - k * pi_b  # r * 2**(b + 1)
    negative = reduced < 0
    r = abs(reduced) >> (b + 1 - w)
    r2 = (r * r) >> w
    sine = term = r
    j, terms = 1, 0
    while term:
        term = ((term * r2) >> w) // ((2 * j) * (2 * j + 1))
        sine = sine - term if j % 2 else sine + term
        j, terms = j + 1, terms + 1
    cosine = term = 1 << w
    j = 1
    while term:
        term = ((term * r2) >> w) // ((2 * j - 1) * (2 * j))
        cosine = cosine - term if j % 2 else cosine + term
        j += 1
    terms = max(terms, j)
    if negative:
        sine = -sine
    quadrant = k % 4
    if quadrant == 0:
        values = (sine, cosine)
    elif quadrant == 1:
        values = (cosine, -sine)
    elif quadrant == 2:
        values = (-sine, -cosine)
    else:
        values = (-cosine, sine)
    return values[0], values[1], 64 + 16 * terms


def _nearest(value: int, error: int, w: int) -> float | None:
    """The float that every number within ``error`` of ``value / 2**w`` rounds to, or None if they differ."""
    scale = 1 << w
    low, high = (value - error) / scale, (value + error) / scale  # integer true division rounds correctly
    if low == high and math.copysign(1.0, low) == math.copysign(1.0, high):
        return low
    return None


def sin_cos(x: float) -> tuple[float, float]:
    """``(sin(x), cos(x))``, each correctly rounded to the nearest float, on every platform. ``x`` in radians.

    Raises:
        ValueError: If ``x`` is NaN or infinite (``math.sin`` returns NaN for NaN; the contracts never pass either).
        TypeError: If ``x`` is not a float or an int (``bool`` is rejected).
        OverflowError: If ``x`` is an int too large for a float, as with ``math.sin``.
    """
    if isinstance(x, bool) or not isinstance(x, (float, int)):
        raise TypeError(f"x must be a float, not {type(x).__name__}")
    x = float(x)
    if not math.isfinite(x):
        raise ValueError("x must be finite")
    if x == 0.0:
        return x, 1.0  # keeps the sign of zero, as math.sin does
    w = _START + max(0, -math.frexp(x)[1])  # tiny arguments need as many bits as they are small
    while w <= _LIMIT:
        s, c, error = _series(x, w)
        sine, cosine = _nearest(s, error, w), _nearest(c, error, w)
        if sine is not None and cosine is not None:
            return sine, cosine
        w *= 2
    raise ArithmeticError("sin_cos did not converge")  # unreachable for finite floats; see _LIMIT
