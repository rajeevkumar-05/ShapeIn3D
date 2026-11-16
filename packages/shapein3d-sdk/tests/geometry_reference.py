"""Independent reference implementations used to check the geometry integrity code.

Nothing here imports ``shapein3d.geometry._exact``. The reference uses a different method on
purpose, so that agreement between the two is evidence and not an echo:

- Triangle contact is decided by cutting each triangle with the other's plane and comparing the
  two cut segments along the line where the planes meet, and, for coplanar triangles, by
  clipping one polygon with the other's half-planes and measuring the area that is left.
- All arithmetic is ``fractions.Fraction``, so the reference has no rounding at all.
"""

from fractions import Fraction
from itertools import product

Pt = tuple[Fraction, Fraction, Fraction]


def fr(p) -> Pt:  # type: ignore[no-untyped-def]
    return (Fraction(p[0]), Fraction(p[1]), Fraction(p[2]))


def sub(a, b):  # type: ignore[no-untyped-def]
    return tuple(x - y for x, y in zip(a, b, strict=True))


def add(a, b):  # type: ignore[no-untyped-def]
    return tuple(x + y for x, y in zip(a, b, strict=True))


def dot(a, b):  # type: ignore[no-untyped-def]
    return sum(x * y for x, y in zip(a, b, strict=True))


def cross(a, b):  # type: ignore[no-untyped-def]
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def normal(tri):  # type: ignore[no-untyped-def]
    a, b, c = (fr(p) for p in tri)
    return cross(sub(b, a), sub(c, a))


def is_flat(tri) -> bool:  # type: ignore[no-untyped-def]
    return all(v == 0 for v in normal(tri))


def distances(tri, plane):  # type: ignore[no-untyped-def]
    n = normal(plane)
    origin = fr(plane[0])
    return [dot(n, sub(fr(p), origin)) for p in tri]


def cut(tri, plane):  # type: ignore[no-untyped-def]
    """Points where the triangle meets the plane: its vertices on the plane and its edge crossings."""
    d = distances(tri, plane)
    pts = [fr(tri[k]) for k in range(3) if d[k] == 0]
    for k in range(3):
        u, v = d[k], d[(k + 1) % 3]
        if u * v < 0:
            t = u / (u - v)
            a, b = fr(tri[k]), fr(tri[(k + 1) % 3])
            pts.append(add(a, tuple((y - x) * t for x, y in zip(a, b, strict=True))))
    return pts


def drop_axis(tri):  # type: ignore[no-untyped-def]
    n = normal(tri)
    axis = max(range(3), key=lambda k: abs(n[k]))
    keep = [k for k in range(3) if k != axis]
    return [(Fraction(p[keep[0]]), Fraction(p[keep[1]])) for p in tri]


def area2(poly):  # type: ignore[no-untyped-def]
    """Twice the signed area of a 2D polygon."""
    return sum(poly[k][0] * poly[(k + 1) % len(poly)][1] - poly[(k + 1) % len(poly)][0] * poly[k][1] for k in range(len(poly)))


def clip(poly, a, b):  # type: ignore[no-untyped-def]
    """Keep the part of the polygon on the left of the directed line a->b (closed half-plane)."""
    def left(p):  # type: ignore[no-untyped-def]
        return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])

    out = []
    for k in range(len(poly)):
        p, q = poly[k], poly[(k + 1) % len(poly)]
        lp, lq = left(p), left(q)
        if lp >= 0:
            out.append(p)
        if lp * lq < 0:
            t = lp / (lp - lq)
            out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
    return out


def coplanar_overlap_area2(ta, tb) -> Fraction:  # type: ignore[no-untyped-def]
    """Twice the area of the intersection of two coplanar triangles (zero when they only touch or are apart)."""
    pa, pb = drop_axis(ta), drop_axis(tb)
    if area2(pb) < 0:
        pb = [pb[0], pb[2], pb[1]]
    if area2(pa) < 0:
        pa = [pa[0], pa[2], pa[1]]
    poly = pa
    for k in range(3):
        if not poly:
            return Fraction(0)
        poly = clip(poly, pb[k], pb[(k + 1) % 3])
    return abs(area2(poly)) if len(poly) >= 3 else Fraction(0)


def _point_in_2d(p, tri2):  # type: ignore[no-untyped-def]
    tri = tri2 if area2(tri2) > 0 else [tri2[0], tri2[2], tri2[1]]
    return all(
        (tri[(k + 1) % 3][0] - tri[k][0]) * (p[1] - tri[k][1]) - (tri[(k + 1) % 3][1] - tri[k][1]) * (p[0] - tri[k][0]) >= 0
        for k in range(3)
    )


def _segments_meet_2d(p1, p2, q1, q2) -> bool:  # type: ignore[no-untyped-def]
    d1 = (p2[0] - p1[0], p2[1] - p1[1])
    d2 = (q2[0] - q1[0], q2[1] - q1[1])
    denominator = d1[0] * d2[1] - d1[1] * d2[0]
    w = (q1[0] - p1[0], q1[1] - p1[1])
    if denominator != 0:
        t = (w[0] * d2[1] - w[1] * d2[0]) / denominator
        u = (w[0] * d1[1] - w[1] * d1[0]) / denominator
        return 0 <= t <= 1 and 0 <= u <= 1
    if w[0] * d1[1] - w[1] * d1[0] != 0:
        return False  # parallel and apart
    # collinear: compare the parameter ranges along p1->p2
    length2 = d1[0] ** 2 + d1[1] ** 2
    t0 = (w[0] * d1[0] + w[1] * d1[1]) / length2
    t1 = t0 + (d2[0] * d1[0] + d2[1] * d1[1]) / length2
    return max(min(t0, t1), 0) <= min(max(t0, t1), 1)


def coplanar_meet(ta, tb) -> bool:  # type: ignore[no-untyped-def]
    pa, pb = drop_axis(ta), drop_axis(tb)
    # use the same projection for both (they are coplanar, so the dominant axis of one works for both)
    n = normal(ta)
    axis = max(range(3), key=lambda k: abs(n[k]))
    keep = [k for k in range(3) if k != axis]
    pa = [(fr(p)[keep[0]], fr(p)[keep[1]]) for p in ta]
    pb = [(fr(p)[keep[0]], fr(p)[keep[1]]) for p in tb]
    if any(_point_in_2d(p, pb) for p in pa) or any(_point_in_2d(p, pa) for p in pb):
        return True
    return any(_segments_meet_2d(pa[i], pa[(i + 1) % 3], pb[j], pb[(j + 1) % 3]) for i, j in product(range(3), range(3)))


def meet(ta, tb) -> bool:  # type: ignore[no-untyped-def]
    """Whether two closed, non-degenerate triangles share a point. Exact, by cutting each with the other's plane."""
    da, db = distances(ta, tb), distances(tb, ta)
    if all(v > 0 for v in da) or all(v < 0 for v in da) or all(v > 0 for v in db) or all(v < 0 for v in db):
        return False
    if all(v == 0 for v in da):
        return coplanar_meet(ta, tb)
    direction = cross(normal(ta), normal(tb))
    s1, s2 = cut(ta, tb), cut(tb, ta)
    if not s1 or not s2:
        return False
    p1 = [dot(direction, p) for p in s1]
    p2 = [dot(direction, p) for p in s2]
    return max(min(p1), min(p2)) <= min(max(p1), max(p2))


def translate(tri, offset):  # type: ignore[no-untyped-def]
    return tuple(add(fr(p), offset) for p in tri)


def contact_is_removable(ta, tb, eps: Fraction) -> bool:  # type: ignore[no-untyped-def]
    """Whether moving one of two non-coplanar, meeting triangles a tiny distance along the other's normal removes the contact."""
    na, nb = normal(ta), normal(tb)
    for sign in (1, -1):
        if not meet(translate(ta, tuple(sign * eps * x for x in nb)), tb):
            return True
        if not meet(ta, translate(tb, tuple(sign * eps * x for x in na))):
            return True
    return False
