"""Correctly rounded sine and cosine (``shapein3d.contracts._trig``, M015, ADR-007) and the curved geometry built on it.

The reference shares no code with the module under test: it works in ``decimal`` (not integers), gets pi from the
Gauss-Legendre iteration (not Machin's formula), reduces the argument by ``2 pi`` and sums the Taylor series to far
more digits than a float has; ``float(Decimal)`` then rounds correctly. Every expected coordinate below is built from
such reference floats with the same float expression the SDK uses, so the comparisons are bit-exact and do not depend
on the platform's C library: the same assertions hold on Linux and Windows.
"""

import math
import random
import unittest
from decimal import Decimal, localcontext
from unittest import mock

from shapein3d.contracts import Transform3D, Vector3D
from shapein3d.contracts import _trig
from shapein3d.contracts._trig import sin_cos
from shapein3d.geometry import (
    TessellationSettings,
    tessellate_cone,
    tessellate_cylinder,
    tessellate_sphere,
    tessellate_tube,
)

_PI_CACHE: dict[int, Decimal] = {}


def reference_pi(digits: int) -> Decimal:
    """Pi to ``digits`` digits by the Gauss-Legendre (Brent-Salamin) iteration."""
    found = _PI_CACHE.get(digits)
    if found is None:
        with localcontext() as context:
            context.prec = digits + 10
            a, b, t, p = Decimal(1), Decimal(1) / Decimal(2).sqrt(), Decimal(1) / 4, Decimal(1)
            for _ in range(int(math.log2(digits)) + 3):
                a, b, t, p = (a + b) / 2, (a * b).sqrt(), t - p * ((a - b) / 2) ** 2, 2 * p
            found = +((a + b) ** 2 / (4 * t))
        _PI_CACHE[digits] = found
    return found


def reference(x: float) -> tuple[float, float]:
    """The correctly rounded ``(sin x, cos x)``, independently of the module under test."""
    magnitude = max(0, math.frexp(x)[1])
    digits = 60 + int(magnitude * 0.302) + max(0, -math.frexp(x)[1]) // 3
    with localcontext() as context:
        context.prec = digits
        pi = reference_pi(digits + 20)
        value = Decimal(x)
        turns = (value / (2 * pi)).to_integral_value()
        r = value - turns * 2 * pi
        sine = term = r
        n = 1
        while True:
            term = -term * r * r / ((n + 1) * (n + 2))
            n += 2
            if sine + term == sine:
                break
            sine += term
        cosine = term = Decimal(1)
        n = 0
        while True:
            term = -term * r * r / ((n + 1) * (n + 2))
            n += 2
            if cosine + term == cosine:
                break
            cosine += term
    return float(sine), float(cosine)


def angles(n: int) -> list[float]:
    return [2 * math.pi * i / n for i in range(n)]


class CorrectRoundingTests(unittest.TestCase):
    def check(self, xs: list[float]) -> int:
        differ_from_libm = 0
        for x in xs:
            got = sin_cos(x)
            expected = reference(x)
            self.assertEqual(got[0], expected[0], f"sin({x!r}) = {got[0]!r}, correctly rounded {expected[0]!r}")
            self.assertEqual(got[1], expected[1], f"cos({x!r}) = {got[1]!r}, correctly rounded {expected[1]!r}")
            differ_from_libm += got != (math.sin(x), math.cos(x))
        return differ_from_libm

    def test_tessellation_angles(self) -> None:
        xs = [a for n in (3, 4, 5, 7, 8, 16, 24, 32, 64, 100, 128, 256, 512, 1024) for a in angles(n)]
        xs += [math.pi * ring / rings for rings in (2, 5, 16, 24, 50, 256) for ring in range(1, rings)]
        self.check(xs)

    def test_random_arguments_and_rotation_angles(self) -> None:
        rng = random.Random(15)
        xs = [rng.uniform(-10, 10) for _ in range(800)] + [rng.uniform(-1e4, 1e4) for _ in range(100)]
        xs += [math.radians(d) for d in range(-720, 721, 5)] + [x / 2.0 for x in xs[:200]]
        self.check(xs)

    def test_arguments_near_multiples_of_half_pi(self) -> None:
        xs = []
        for k in (1, 2, 3, 4, 10, 100, 710, 1000, 104348, 2**20):
            near = k * math.pi / 2
            xs += [near, math.nextafter(near, 0.0), math.nextafter(near, math.inf)]
        xs += [355.0, 103993.0 / 33102.0, 6381956970095103 * 2.0**-48]
        self.check(xs)

    def test_every_quadrant_and_its_boundaries_for_both_signs(self) -> None:
        # k pi/2 for k in -16..16 (every quadrant, both signs, the neighbours of every multiple of 2 pi) and the
        # octant midpoints k pi/4, where the reduced argument is largest; each with its float neighbours.
        xs = []
        for k in range(-16, 17):
            for base in (k * math.pi / 2, k * math.pi / 4 + math.pi / 8):
                x = base
                for _ in range(3):
                    x = math.nextafter(x, -math.inf)
                y = x
                for _ in range(7):
                    xs.append(y)
                    y = math.nextafter(y, math.inf)
        self.check(xs)
        self.assertEqual({_trig._series(x, 128)[0] > 0 for x in (0.5, 2.0, 3.5, 5.0)}, {True, False})  # signs vary by quadrant

    def test_inputs_closest_to_a_rounding_boundary_found_by_search(self) -> None:
        # The worst of 200,000 seeded random arguments (|x| <= 7, <= 1e6, and every binade): their sine or cosine lies
        # within 2e-6 to 1.3e-5 ulp of the midpoint between two floats. All must still round correctly.
        self.check([
            -4.349287359597845, -4.69601199423254, -1.0986254216407438, 5.161132764199502, -4.942171456884905,
            -7.916200300622563e137, 1.8925069423009844e81, 0.7954554405709162, 40813.53712871706, 6.575190560533985,
            -976484.6529428184, 1.4859128725688748,
        ])  # fmt: skip

    def test_huge_and_tiny_arguments(self) -> None:
        self.check([1e22, -1e22, 1e100, 6381956970095103 * 2.0**797, 1.7976931348623157e308])
        self.check([1e-8, -1e-20, 1e-300, 5e-324, -5e-324, 2.2250738585072014e-308])

    def test_special_values_and_types(self) -> None:
        self.assertEqual(sin_cos(0.0), (0.0, 1.0))
        s, c = sin_cos(-0.0)
        self.assertEqual((math.copysign(1.0, s), c), (-1.0, 1.0))  # the sign of zero is kept, as math.sin does
        self.assertEqual(sin_cos(1), sin_cos(1.0))
        with self.assertRaises(OverflowError):  # an int beyond the float range, as math.sin does
            sin_cos(10**400)
        for bad in (math.inf, -math.inf, math.nan):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                sin_cos(bad)
        for bad in (True, "1", None, Decimal(1)):
            with self.subTest(value=bad), self.assertRaises(TypeError):
                sin_cos(bad)  # type: ignore[arg-type]

    def test_symmetries_hold_exactly(self) -> None:
        rng = random.Random(3)
        for x in [rng.uniform(-100, 100) for _ in range(300)]:
            s, c = sin_cos(x)
            self.assertEqual(sin_cos(-x), (-s, c))  # odd and even: the rounding is symmetric
            self.assertLessEqual(abs(s), 1.0)
            self.assertLessEqual(abs(c), 1.0)


class ProcedureTests(unittest.TestCase):
    def test_ziv_doubling_gives_the_same_values(self) -> None:
        # Starting from too few bits forces the test to fail and the precision to double, repeatedly.
        xs = angles(64) + [math.pi / 2, 1e22, 1e-300]
        expected = [sin_cos(x) for x in xs]
        with mock.patch.object(_trig, "_START", 4):
            self.assertEqual([sin_cos(x) for x in xs], expected)

    def test_values_do_not_depend_on_the_pi_cache(self) -> None:
        xs = angles(32) + [1e22]
        expected = [sin_cos(x) for x in xs]
        with mock.patch.dict(_trig._PI_CACHE, clear=True):
            self.assertEqual([sin_cos(x) for x in xs], expected)

    def test_the_precision_cap_raises_instead_of_looping(self) -> None:
        with mock.patch.object(_trig, "_START", 4), mock.patch.object(_trig, "_LIMIT", 8):
            with self.assertRaises(ArithmeticError):
                sin_cos(1.0)

    def test_the_c_library_is_not_used(self) -> None:
        def forbidden(x: float) -> float:
            raise AssertionError("math.sin or math.cos was called")

        with mock.patch.object(math, "sin", forbidden), mock.patch.object(math, "cos", forbidden):
            sin_cos(0.7)
            tessellate_sphere(1.0)
            tessellate_cylinder(1.0, 2.0)
            tessellate_cone(1.0, 2.0)
            tessellate_tube(2.0, 1.0, 2.0)
            Transform3D.from_axis_angle(Vector3D(x=1.0, y=2.0, z=3.0), 0.7)


class CurvedGeometryTests(unittest.TestCase):
    """Every coordinate equals the SDK's float expression applied to correctly rounded reference values."""

    def test_sphere(self) -> None:
        for radius, rings, sectors in ((1.0, 16, 32), (12.5, 24, 40), (0.3, 5, 3), (7.25, 50, 100)):
            with self.subTest(radius=radius, rings=rings, sectors=sectors):
                mesh = tessellate_sphere(radius, TessellationSettings(sphere_rings=rings, sphere_sectors=sectors))
                around = [reference(2 * math.pi * sector / sectors) for sector in range(sectors)]
                expected = [(0.0, 0.0, radius)]
                for ring in range(1, rings):
                    sin_theta, cos_theta = reference(math.pi * ring / rings)
                    z, r = radius * cos_theta, radius * sin_theta
                    expected += [(r * c + 0.0, r * s + 0.0, z + 0.0) for s, c in around]
                expected.append((0.0, 0.0, -radius))
                self.assertEqual([(v.x, v.y, v.z) for v in mesh.vertices], expected)

    def test_cylinder_cone_and_tube_rings(self) -> None:
        for radius, n in ((5.0, 256), (3.0, 32), (1e-3, 7), (250.0, 1024)):
            ring = [(radius * c + 0.0, radius * s + 0.0) for s, c in (reference(a) for a in angles(n))]
            with self.subTest(radius=radius, n=n):
                cylinder = tessellate_cylinder(radius, 2.0, TessellationSettings(cylinder_segments=n))
                self.assertEqual([(v.x, v.y) for v in cylinder.vertices[:n]], ring)
                self.assertEqual([(v.x, v.y) for v in cylinder.vertices[n : 2 * n]], ring)
                cone = tessellate_cone(radius, 2.0, TessellationSettings(cylinder_segments=n))
                self.assertEqual([(v.x, v.y) for v in cone.vertices[:n]], ring)
                tube = tessellate_tube(2 * radius, radius, 2.0, TessellationSettings(cylinder_segments=n))
                outer = [(2 * radius * c + 0.0, 2 * radius * s + 0.0) for s, c in (reference(a) for a in angles(n))]
                rings = [[(v.x, v.y) for v in tube.vertices[q * n : (q + 1) * n]] for q in range(4)]
                self.assertEqual(rings, [outer, outer, ring, ring])  # outer bottom, outer top, inner bottom, inner top
                self.assertEqual([v.z for v in tube.vertices], [-1.0] * n + [1.0] * n + [-1.0] * n + [1.0] * n)

    def test_rotation_matrix(self) -> None:
        for axis, angle in (((0.0, 0.0, 1.0), math.pi / 2), ((1.0, 2.0, 3.0), 0.7), ((0.0, 1.0, 0.0), -2.5), ((1.0, 1.0, 0.0), 1e-9)):
            with self.subTest(axis=axis, angle=angle):
                unit = Vector3D(x=axis[0], y=axis[1], z=axis[2]).normalized()
                ax, ay, az = unit.x, unit.y, unit.z
                s, c = reference(angle)
                t = 2.0 * reference(angle / 2.0)[0] ** 2
                expected = (
                    (t * ax * ax + c, t * ax * ay - s * az, t * ax * az + s * ay, 0.0),
                    (t * ax * ay + s * az, t * ay * ay + c, t * ay * az - s * ax, 0.0),
                    (t * ax * az - s * ay, t * ay * az + s * ax, t * az * az + c, 0.0),
                    (0.0, 0.0, 0.0, 1.0),
                )
                self.assertEqual(Transform3D.from_axis_angle(Vector3D(x=axis[0], y=axis[1], z=axis[2]), angle).matrix, expected)

    def test_a_quarter_turn_keeps_its_documented_residue(self) -> None:
        # cos(pi/2) of the float pi/2 is 6.123233995736766e-17, not 0: the angle is not exactly a quarter turn.
        self.assertEqual(sin_cos(math.pi / 2), (1.0, 6.123233995736766e-17))


if __name__ == "__main__":
    unittest.main()
