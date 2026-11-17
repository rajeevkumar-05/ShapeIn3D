"""Constrained quadric-error edge collapse, in pure Python. Private: use ``QuadricSimplificationKernel``.

The algorithm is Garland and Heckbert's (1997) with area-weighted plane quadrics, plus the
constraints that make its output safe to hand to the rest of the SDK. Every rule below is checked
before a collapse is applied, so a rejected collapse never changes anything.

Collapse of the edge (u, v)
---------------------------
One endpoint, the *survivor*, stays and moves to the target position; the other is removed. The
one or two faces that contain the edge are removed, and every other face of the removed vertex
is attached to the survivor in place, so its winding is unchanged.

- **Locked vertices** (boundary vertices with ``preserve_boundary``, feature vertices) never move
  and are never removed. A collapse into a locked vertex is allowed; an edge between two locked
  vertices is never collapsed. Edges are only destroyed when an endpoint is removed, so every edge
  between two locked vertices survives.
- **Frozen vertices** (vertices where several fans of faces meet) take part in no collapse.
- **Boundary.** Without ``preserve_boundary``, a collapse of an interior vertex into a boundary
  vertex leaves the boundary vertex where it is, and boundary edges get extra constraint planes
  perpendicular to their face, so the boundary is simplified but followed.
- **Topology.** The link condition of Dey et al. (with a virtual vertex joined to the boundary):
  the common neighbours of u and v must be exactly the opposite vertices of the faces on the edge,
  and two boundary vertices may only be joined along a boundary edge. A collapse that would create
  a duplicate face (a tetrahedron collapsing flat), leave a vertex without faces or delete the last
  faces of a component is rejected. Together these keep the mesh edge-manifold and keep its
  components, Euler characteristic and boundary loops.
- **Geometry.** No face may flip its normal, and no face may become thinner than ``MIN_QUALITY``
  (``2 * area / longest_edge**2``) unless it was already thinner. This rejects zero-area triangles.

Ordering and stopping
---------------------
Candidates sit in a heap ordered by ``(cost, u, v)``, with stale entries recognised by per-vertex
stamps. Equal costs, which are common on flat regions, go to the shorter edge first, which keeps
the triangles there well shaped; remaining ties are broken by vertex index. Floats are evaluated
in a fixed order, so the same
input gives the same output on every run. With a face-count goal the loop stops at the first count
at or below the goal; with an error bound it collapses every edge whose error stays within the bound
and stops when none is left. A collapse rejected by a constraint is retried when its neighbourhood
changes.

The error of a collapse is ``sqrt(cost / area)``: the area-weighted root mean square distance of the
new position to the planes of the original faces merged into it. It is a proxy for surface
deviation, not a bound on it; the SDK measures the real deviation separately.

Numerics
--------
Coordinates are shifted to the centre of the bounding box and scaled by a power of two (exact) to
lie in [-1, 1]. Vertices that never move are copied from the input bit for bit; moved vertices are
mapped back with one rounding per coordinate.
"""

import heapq
import math
from collections.abc import Callable
from dataclasses import dataclass

Point = tuple[float, float, float]

MIN_QUALITY = 1e-3
"""Smallest ``2 * area / longest_edge**2`` a collapse may create (a smallest angle of about 0.06 degrees)."""

BOUNDARY_WEIGHT = 100.0
"""Weight of a boundary constraint plane, per squared edge length."""

_FAR_FACTOR = 2.0
"""An optimal position farther than this many edge lengths from the edge's midpoint is not trusted."""


class WorkBudgetExceeded(Exception):
    """The collapse loop needed more heap operations than its budget allows."""


@dataclass(frozen=True)
class QemOptions:
    target_faces: int | None
    max_error: float | None
    preserve_boundary: bool
    max_steps: int


@dataclass(frozen=True)
class QemOutcome:
    vertices: list[Point]
    faces: list[tuple[int, int, int]]
    collapses: int
    steps: int


def _sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Point, b: Point) -> Point:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _plane_quadric(normal: Point, point: Point, weight: float, area: float) -> list[float]:
    """``weight * p p^T`` for the plane through ``point`` with unit `
ormal``: 10 coefficients, then ``area``.

    The 11th slot accumulates the face area behind the quadric, so that an error bound can be
    expressed as a distance.
    """
    a, b, c = normal
    d = -_dot(normal, point)
    return [
        weight * a * a, weight * a * b, weight * a * c, weight * a * d,
        weight * b * b, weight * b * c, weight * b * d,
        weight * c * c, weight * c * d,
        weight * d * d,
        area,
    ]


def _add_into(target: list[float], source: list[float]) -> None:
    for k in range(11):
        target[k] += source[k]


def _cost(q: list[float], p: Point) -> float:
    x, y, z = p
    value = (
        q[0] * x * x + 2 * q[1] * x * y + 2 * q[2] * x * z + 2 * q[3] * x
        + q[4] * y * y + 2 * q[5] * y * z + 2 * q[6] * y
        + q[7] * z * z + 2 * q[8] * z
        + q[9]
    )
    return value if value > 0.0 else 0.0


def _thinness(a: Point, b: Point, c: Point, n: Point) -> float:
    longest = max(_dot(e, e) for e in (_sub(b, a), _sub(c, b), _sub(a, c)))
    if longest == 0.0:
        return 0.0
    return math.sqrt(_dot(n, n)) / longest


def simplify(
    points: list[Point],
    faces: list[tuple[int, int, int]],
    frozen_vertices: set[int],
    feature_vertices: set[int],
    options: QemOptions,
) -> QemOutcome:
    """Simplify a mesh given as coordinates and faces. See the module documentation.

    The input must be edge-manifold, consistently oriented and free of zero-area triangles and
    duplicate faces; the kernel checks this before calling. ``frozen_vertices`` are the vertices where
    several fans meet (``integrity.non_manifold_vertices``); no collapse touches them.
    ``feature_vertices`` are the end points of feature edges (``quality.feature_edges``); they are locked.

    Raises:
        WorkBudgetExceeded: If the loop would take more than ``options.max_steps`` heap operations.
    """
    vertex_count = len(points)
    if not faces:
        return QemOutcome(vertices=list(points), faces=list(faces), collapses=0, steps=0)

    # -- normalise: centre on the bounding box and scale by a power of two ----------------------
    used = sorted({i for f in faces for i in f})
    low = [min(points[i][k] for i in used) for k in range(3)]
    high = [max(points[i][k] for i in used) for k in range(3)]
    centre = (low[0] / 2.0 + high[0] / 2.0, low[1] / 2.0 + high[1] / 2.0, low[2] / 2.0 + high[2] / 2.0)
    half = max(max(abs(points[i][k] - centre[k]) for i in used) for k in range(3))
    exponent = math.frexp(half)[1] if half > 0 else 0
    pos: list[Point] = [
        (
            math.ldexp(p[0] - centre[0], -exponent),
            math.ldexp(p[1] - centre[1], -exponent),
            math.ldexp(p[2] - centre[2], -exponent),
        )
        for p in points
    ]
    max_error = None if options.max_error is None else math.ldexp(options.max_error, -exponent)
    max_squared_error = None if max_error is None else max_error * max_error

    face_list = [list(f) for f in faces]
    face_alive = [True] * len(faces)
    alive = len(faces)
    vertex_faces: list[set[int]] = [set() for _ in range(vertex_count)]
    for index, (a, b, c) in enumerate(faces):
        vertex_faces[a].add(index)
        vertex_faces[b].add(index)
        vertex_faces[c].add(index)

    # -- edges, boundary, features --------------------------------------------------------------
    edge_faces: dict[tuple[int, int], list[int]] = {}
    for index, (a, b, c) in enumerate(faces):
        for s, t in ((a, b), (b, c), (c, a)):
            edge_faces.setdefault((s, t) if s < t else (t, s), []).append(index)
    normals = [_cross(_sub(pos[b], pos[a]), _sub(pos[c], pos[a])) for a, b, c in faces]

    boundary = [False] * vertex_count
    locked = [False] * vertex_count
    for (s, t), owners in edge_faces.items():
        if len(owners) == 1:
            boundary[s] = boundary[t] = True
    for v in feature_vertices:
        locked[v] = True
    if options.preserve_boundary:
        for v in range(vertex_count):
            if boundary[v]:
                locked[v] = True
    frozen = [False] * vertex_count
    for v in frozen_vertices:
        frozen[v] = True

    # -- quadrics -------------------------------------------------------------------------------
    quadric: list[list[float]] = [[0.0] * 11 for _ in range(vertex_count)]
    for index, (a, b, c) in enumerate(faces):
        n = normals[index]
        length = math.sqrt(_dot(n, n))
        if length == 0.0:
            continue
        q = _plane_quadric((n[0] / length, n[1] / length, n[2] / length), pos[a], length / 2.0, length / 2.0)
        _add_into(quadric[a], q)
        _add_into(quadric[b], q)
        _add_into(quadric[c], q)
    if not options.preserve_boundary:
        for (s, t), owners in sorted(edge_faces.items()):
            if len(owners) != 1:
                continue
            edge = _sub(pos[t], pos[s])
            m = _cross(edge, normals[owners[0]])
            length = math.sqrt(_dot(m, m))
            if length == 0.0:
                continue
            q = _plane_quadric((m[0] / length, m[1] / length, m[2] / length), pos[s], BOUNDARY_WEIGHT * _dot(edge, edge), 0.0)
            _add_into(quadric[s], q)
            _add_into(quadric[t], q)

    stamp = [0] * vertex_count
    removed = [False] * vertex_count
    moved = [False] * vertex_count
    heap: list[tuple[float, float, int, int, int, int, int, float, float, float]] = []
    rejected: dict[int, set[int]] = {}

    def neighbours(v: int) -> set[int]:
        found: set[int] = set()
        for f in vertex_faces[v]:
            found.update(face_list[f])
        found.discard(v)
        return found

    def placement(a: int, b: int, q: list[float]) -> tuple[int, Point]:
        if locked[a]:
            return a, pos[a]
        if locked[b]:
            return b, pos[b]
        if boundary[a] != boundary[b]:
            keep = a if boundary[a] else b
            return keep, pos[keep]
        keep = a if a < b else b
        pa, pb = pos[a], pos[b]
        mid = ((pa[0] + pb[0]) / 2.0, (pa[1] + pb[1]) / 2.0, (pa[2] + pb[2]) / 2.0)
        a00, a01, a02, a11, a12, a22 = q[0], q[1], q[2], q[4], q[5], q[7]
        b0, b1, b2 = -q[3], -q[6], -q[8]
        c00 = a11 * a22 - a12 * a12
        c01 = a02 * a12 - a01 * a22
        c02 = a01 * a12 - a02 * a11
        det = a00 * c00 + a01 * c01 + a02 * c02
        trace = a00 + a11 + a22
        if trace > 0 and abs(det) > 1e-9 * trace * trace * trace:
            c11 = a00 * a22 - a02 * a02
            c12 = a01 * a02 - a00 * a12
            c22 = a00 * a11 - a01 * a01
            optimum = (
                (c00 * b0 + c01 * b1 + c02 * b2) / det,
                (c01 * b0 + c11 * b1 + c12 * b2) / det,
                (c02 * b0 + c12 * b1 + c22 * b2) / det,
            )
            edge = _sub(pb, pa)
            offset = _sub(optimum, mid)
            if _dot(offset, offset) <= _FAR_FACTOR * _FAR_FACTOR * _dot(edge, edge):
                return keep, optimum
        best = pa
        best_cost = _cost(q, pa)
        for candidate in (pb, mid):
            value = _cost(q, candidate)
            if value < best_cost:
                best, best_cost = candidate, value
        return keep, best

    def push(a: int, b: int) -> None:
        if a > b:
            a, b = b, a
        if frozen[a] or frozen[b] or (locked[a] and locked[b]):
            return
        qa, qb = quadric[a], quadric[b]
        q = [qa[k] + qb[k] for k in range(11)]
        keep, p = placement(a, b, q)
        edge = _sub(pos[b], pos[a])
        heapq.heappush(heap, (_cost(q, p), _dot(edge, edge), a, b, stamp[a], stamp[b], keep, p[0], p[1], p[2]))

    for s, t in sorted(edge_faces):
        push(s, t)

    steps = 0
    collapses = 0
    compact_at = 4 * len(heap) + 1024
    while heap:
        if options.target_faces is not None and alive <= options.target_faces:
            break
        steps += 1
        if steps > options.max_steps:
            raise WorkBudgetExceeded
        cost, _, a, b, sa, sb, keep, x, y, z = heapq.heappop(heap)
        if removed[a] or removed[b] or stamp[a] != sa or stamp[b] != sb:
            continue  # stale entry
        if not (vertex_faces[a] & vertex_faces[b]):
            continue  # no longer an edge
        if max_squared_error is not None and cost > max_squared_error * (quadric[a][10] + quadric[b][10]):
            continue  # above the error bound; it is pushed again if a neighbour changes
        drop = b if keep == a else a
        target = (x, y, z)
        if not _allowed(drop, keep, target, face_list, vertex_faces, pos, boundary, neighbours):
            rejected.setdefault(a, set()).add(b)
            rejected.setdefault(b, set()).add(a)
            continue

        # -- apply ------------------------------------------------------------------------------
        shared = vertex_faces[drop] & vertex_faces[keep]
        for f in shared:
            face_alive[f] = False
            alive -= 1
            for corner in face_list[f]:
                vertex_faces[corner].discard(f)
        for f in vertex_faces[drop]:
            corners = face_list[f]
            corners[corners.index(drop)] = keep
            vertex_faces[keep].add(f)
        vertex_faces[drop] = set()
        removed[drop] = True
        if target != pos[keep]:
            pos[keep] = target
            moved[keep] = True
        _add_into(quadric[keep], quadric[drop])
        boundary[keep] = boundary[keep] or boundary[drop]
        stamp[keep] += 1
        collapses += 1
        ring = neighbours(keep)
        for w in sorted(ring):
            push(keep, w)
        for w in (keep, drop, *sorted(ring)):
            retry = rejected.pop(w, None)
            if retry:
                for other in sorted(retry):
                    if not removed[other] and not removed[w]:
                        push(w, other)
        if len(heap) > compact_at:
            heap = [
                e for e in heap
                if not removed[e[2]] and not removed[e[3]] and stamp[e[2]] == e[4] and stamp[e[3]] == e[5]
            ]
            heapq.heapify(heap)
            compact_at = 4 * len(heap) + 1024

    # -- output: surviving vertices in input order, live faces in input order --------------------
    new_index = [-1] * vertex_count
    out_vertices: list[Point] = []
    for v in range(vertex_count):
        if removed[v]:
            continue
        new_index[v] = len(out_vertices)
        if moved[v]:
            p = pos[v]
            out_vertices.append(
                (
                    math.ldexp(p[0], exponent) + centre[0],
                    math.ldexp(p[1], exponent) + centre[1],
                    math.ldexp(p[2], exponent) + centre[2],
                )
            )
        else:
            out_vertices.append(points[v])
    out_faces = [
        (new_index[f[0]], new_index[f[1]], new_index[f[2]]) for index, f in enumerate(face_list) if face_alive[index]
    ]
    return QemOutcome(vertices=out_vertices, faces=out_faces, collapses=collapses, steps=steps)


def _allowed(
    drop: int,
    keep: int,
    target: Point,
    face_list: list[list[int]],
    vertex_faces: list[set[int]],
    pos: list[Point],
    boundary: list[bool],
    neighbours: Callable[[int], set[int]],
) -> bool:
    """Whether collapsing ``drop`` into ``keep`` at ``target`` satisfies every constraint."""
    faces_drop, faces_keep = vertex_faces[drop], vertex_faces[keep]
    shared = faces_drop & faces_keep
    if len(shared) > 2:
        return False
    if boundary[drop] and boundary[keep] and len(shared) != 1:
        return False  # joins two boundary vertices through the interior: pinches the surface
    opposite = set()
    for f in shared:
        for corner in face_list[f]:
            if corner != drop and corner != keep:
                opposite.add(corner)
    if neighbours(drop) & neighbours(keep) != opposite:
        return False  # link condition
    for x in opposite:
        if not (vertex_faces[x] - shared):
            return False  # x would be left without faces
    remaining_keep = faces_keep - shared
    remaining_drop = faces_drop - shared
    if not remaining_keep and not remaining_drop:
        return False  # the component would disappear
    existing = {frozenset(face_list[f]) for f in remaining_keep}
    for f in remaining_drop:
        if frozenset(keep if c == drop else c for c in face_list[f]) in existing:
            return False  # would duplicate a face
    # Geometry: no flipped normal, no new sliver.
    for f in (*remaining_drop, *remaining_keep):
        corners = face_list[f]
        old = [pos[c] for c in corners]
        new = [target if (c == drop or c == keep) else pos[c] for c in corners]
        n_old = _cross(_sub(old[1], old[0]), _sub(old[2], old[0]))
        n_new = _cross(_sub(new[1], new[0]), _sub(new[2], new[0]))
        if _dot(n_old, n_new) <= 0.0:
            return False
        quality = _thinness(new[0], new[1], new[2], n_new)
        if quality < MIN_QUALITY and quality < _thinness(old[0], old[1], old[2], n_old):
            return False
    return True
