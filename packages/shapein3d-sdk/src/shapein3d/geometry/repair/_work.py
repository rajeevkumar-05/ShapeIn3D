"""The repair algorithms of ``DeterministicRepairKernel``. Private: use the kernel.

The working state keeps, for every current vertex, the input vertex whose coordinates it has
(``vorig``), and for every current face the input face it came from (``forig``, None for an added
face) and whether its winding has been reversed (``flipped``). No step moves a coordinate or
invents one, so the output's coordinates are a subset of the input's, bit for bit. The state is a
private working copy: a ``Refusal`` abandons the whole repair, and the input mesh is never changed.
"""

import math
from collections import Counter
from collections.abc import Iterable

from shapein3d.geometry.measure import mesh_volume_sign
from shapein3d.geometry.mesh import Mesh3D, TriangleFace
from shapein3d.geometry.operations import (
    MeshRepairAction,
    RepairActionReport,
    RepairSkip,
    RepairSkipReason,
)
from shapein3d.geometry.repair.policy import RepairRefusal
from shapein3d.geometry.validation import _canonical_cycle, _is_degenerate

Point = tuple[float, float, float]
_A = MeshRepairAction

_WINDING_TIE_RELATIVE = 1e-12
"""Two orientation classes whose areas differ by at most this fraction of their sum are a tie."""

_WINDING_NUMBER_SLACK = 0.1
"""A winding number farther than this from 0 or 1 means the containment test is not conclusive."""


class Refusal(Exception):
    """A requested action cannot be carried out safely. Nothing has been changed by it."""

    def __init__(self, reason: RepairRefusal) -> None:
        super().__init__(reason.value)
        self.reason = reason


class Budget:
    """A count of elementary steps shared by the steps whose cost is more than linear."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.used = 0

    def spend(self, amount: int = 1) -> None:
        self.used += amount
        if self.used > self.limit:
            raise Refusal(RepairRefusal.WORK_BUDGET)


def _sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Point, b: Point) -> Point:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _edges(face: list[int]) -> Iterable[tuple[int, int]]:
    a, b, c = face
    return ((a, b), (b, c), (c, a))


def _key(s: int, t: int) -> tuple[int, int]:
    return (s, t) if s < t else (t, s)


class Work:
    """The mesh being repaired. See the module documentation."""

    def __init__(self, mesh: Mesh3D, requested: frozenset[MeshRepairAction], budget: Budget) -> None:
        self.source = mesh.vertices
        self.points: list[Point] = [v.to_tuple() for v in mesh.vertices]
        self.unit = mesh.unit
        self.convention = mesh.coordinate_convention
        self.vorig: list[int] = list(range(mesh.vertex_count))
        self.faces: list[list[int]] = [list(f.indices) for f in mesh.faces]
        self.forig: list[int | None] = list(range(mesh.face_count))
        self.flipped: list[bool] = [False] * mesh.face_count
        self.rep: dict[int, int] = {}
        self.removed_faces: list[int] = []
        self.removed_vertices: list[int] = []
        self.requested = requested
        self.budget = budget
        self.reports: list[RepairActionReport] = []
        self.skips: list[RepairSkip] = []

    # -- helpers -------------------------------------------------------------------------

    def point(self, v: int) -> Point:
        return self.points[self.vorig[v]]

    def degenerate(self, face: list[int]) -> bool:
        a, b, c = face
        if a == b or b == c or a == c:
            return True
        return _is_degenerate(self.source[self.vorig[a]], self.source[self.vorig[b]], self.source[self.vorig[c]])

    def area(self, face: list[int]) -> float:
        a, b, c = (self.point(v) for v in face)
        return math.sqrt(_dot(n := _cross(_sub(b, a), _sub(c, a)), n)) / 2.0

    def edge_uses(self, faces: Iterable[list[int]]) -> dict[tuple[int, int], list[int]]:
        uses: dict[tuple[int, int], list[int]] = {}
        for position, face in enumerate(faces):
            if len(set(face)) < 3:
                continue
            for s, t in _edges(face):
                uses.setdefault(_key(s, t), []).append(position)
        return uses

    def drop_faces(self, positions: set[int]) -> None:
        for position in sorted(positions):
            origin = self.forig[position]
            if origin is not None:
                self.removed_faces.append(origin)
        keep = [i for i in range(len(self.faces)) if i not in positions]
        self.faces = [self.faces[i] for i in keep]
        self.forig = [self.forig[i] for i in keep]
        self.flipped = [self.flipped[i] for i in keep]

    def flip(self, position: int) -> None:
        a, b, c = self.faces[position]
        self.faces[position] = [a, c, b]
        self.flipped[position] = not self.flipped[position]

    def report(self, action: MeshRepairAction, **counts: int) -> None:
        self.reports.append(RepairActionReport(action=action, **counts))

    # -- welding ---------------------------------------------------------------------------

    def merge_coincident(self) -> bool:
        return self.merge_coincident_as(_A.MERGE_COINCIDENT_VERTICES)

    def merge_near(self, ratio: float) -> bool:
        count = len(self.vorig)
        if count < 2:
            return False
        pts = [self.point(v) for v in range(count)]
        low = [min(p[k] for p in pts) for k in range(3)]
        extent = max(max(p[k] for p in pts) - low[k] for k in range(3))
        reach = ratio * extent
        if not math.isfinite(reach):
            raise Refusal(RepairRefusal.NUMERIC_RANGE)
        if reach == 0.0:
            return self.merge_coincident_as(_A.MERGE_NEAR_COINCIDENT_VERTICES)
        parent = list(range(count))

        def find(item: int) -> int:
            while parent[item] != item:
                parent[item] = parent[parent[item]]
                item = parent[item]
            return item

        grid: dict[tuple[int, int, int], list[int]] = {}
        for v, p in enumerate(pts):
            try:
                cell = (math.floor((p[0] - low[0]) / reach), math.floor((p[1] - low[1]) / reach), math.floor((p[2] - low[2]) / reach))
            except (OverflowError, ValueError):
                raise Refusal(RepairRefusal.NUMERIC_RANGE) from None
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        for other in grid.get((cell[0] + dx, cell[1] + dy, cell[2] + dz), ()):
                            self.budget.spend()
                            if math.dist(p, pts[other]) <= reach:
                                ra, rb = find(v), find(other)
                                if ra != rb:
                                    parent[max(ra, rb)] = min(ra, rb)
            grid.setdefault(cell, []).append(v)
        clusters: dict[int, list[int]] = {}
        for v in range(count):
            clusters.setdefault(find(v), []).append(v)
        target = list(range(count))
        for members in clusters.values():
            if len(members) < 2:
                continue
            for i, a in enumerate(members):
                for b in members[i + 1 :]:
                    self.budget.spend()
                    if math.dist(pts[a], pts[b]) > reach:
                        raise Refusal(RepairRefusal.WELD_CHAIN)
            for v in members:
                target[v] = members[0]
        return self._weld(_A.MERGE_NEAR_COINCIDENT_VERTICES, target, exact=False)

    def merge_coincident_as(self, action: MeshRepairAction) -> bool:
        first: dict[Point, int] = {}
        target = list(range(len(self.vorig)))
        for v in range(len(self.vorig)):
            key = self.point(v)
            target[v] = first.setdefault(key, v)
        return self._weld(action, target, exact=True)

    def _weld(self, action: MeshRepairAction, target: list[int], *, exact: bool) -> bool:
        """Weld every vertex ``v`` into ``target[v]`` (a lower or equal index), after checking safety."""
        merged = [v for v in range(len(target)) if target[v] != v]
        if not merged:
            return False
        new_faces = [[target[v] for v in face] for face in self.faces]
        collapsed = [i for i, face in enumerate(new_faces) if len(set(face)) < 3]
        for i in collapsed:
            if not exact and not self.degenerate(self.faces[i]):
                raise Refusal(RepairRefusal.WELD_COLLAPSES_FACE)
        if collapsed and _A.REMOVE_DEGENERATE_FACES not in self.requested:
            raise Refusal(RepairRefusal.WELD_NEEDS_DEGENERATE_REMOVAL)
        before = self.edge_uses(self.faces)
        after = self.edge_uses(new_faces)
        if sum(len(u) > 2 for u in after.values()) > sum(len(u) > 2 for u in before.values()):
            raise Refusal(RepairRefusal.WELD_CREATES_NON_MANIFOLD)
        live_before = [f for f in self.faces if len(set(f)) == 3]
        live_after = [f for f in new_faces if len(set(f)) == 3]
        if len(_pinched(live_after)) > len(_pinched(live_before)):
            raise Refusal(RepairRefusal.WELD_CREATES_NON_MANIFOLD)
        if not exact:
            # A tolerance weld moves the corners of the faces around a welded vertex by up to the
            # tolerance. None of those faces may flip or lose all its area.
            for old, new in zip(self.faces, new_faces, strict=True):
                if old == new or len(set(new)) < 3 or len(set(old)) < 3:
                    continue
                a, b, c = (self.point(v) for v in old)
                p, q, r = (self.point(v) for v in new)
                if self.degenerate(new) or _dot(_cross(_sub(b, a), _sub(c, a)), _cross(_sub(q, p), _sub(r, p))) <= 0:
                    raise Refusal(RepairRefusal.WELD_DISTORTS_FACE)
        modified = sum(1 for old, new in zip(self.faces, new_faces, strict=True) if old != new)
        for v in merged:
            self.rep[self.vorig[v]] = self.vorig[target[v]]
        keep = [v for v in range(len(target)) if target[v] == v]
        index = {v: i for i, v in enumerate(keep)}
        self.faces = [[index[v] for v in face] for face in new_faces]
        self.vorig = [self.vorig[v] for v in keep]
        self.report(action, vertices_merged=len(merged), faces_modified=modified)
        return True

    # -- face removal ----------------------------------------------------------------------

    def remove_degenerate(self) -> bool:
        positions = {i for i, face in enumerate(self.faces) if self.degenerate(face)}
        if not positions:
            return False
        self.drop_faces(positions)
        self.report(_A.REMOVE_DEGENERATE_FACES, faces_removed=len(positions))
        return True

    def remove_duplicates(self, reversed_: bool) -> bool:
        seen: dict[tuple[int, ...], tuple[int, int, int]] = {}
        positions = set()
        for i, face in enumerate(self.faces):
            key = tuple(sorted(face))
            cycle = _canonical_cycle(tuple(face))  # type: ignore[arg-type]
            if key not in seen:
                seen[key] = cycle
            elif (seen[key] == cycle) != reversed_:
                positions.add(i)
        if not positions:
            return False
        self.drop_faces(positions)
        action = _A.REMOVE_REVERSED_DUPLICATE_FACES if reversed_ else _A.REMOVE_DUPLICATE_FACES
        self.report(action, faces_removed=len(positions))
        return True

    # -- non-manifold vertices ---------------------------------------------------------------

    def split_non_manifold_vertices(self) -> bool:
        fans = _fans(self.faces)
        pinched = sorted(v for v, groups in fans.items() if len(groups) > 1)
        if not pinched:
            return False
        added = 0
        modified: set[int] = set()
        for v in pinched:
            for group in sorted(fans[v], key=min)[1:]:
                copy = len(self.vorig)
                self.vorig.append(self.vorig[v])
                added += 1
                for position in group:
                    face = self.faces[position]
                    face[face.index(v)] = copy
                    modified.add(position)
        self.report(_A.SPLIT_NON_MANIFOLD_VERTICES, vertices_added=added, faces_modified=len(modified))
        return True

    # -- orientation -------------------------------------------------------------------------

    def patches(self) -> tuple[list[list[int]], dict[tuple[int, int], list[int]]]:
        """Sets of faces connected through edges that exactly two faces share, in order of their smallest face."""
        uses = self.edge_uses(self.faces)
        parent = list(range(len(self.faces)))

        def find(item: int) -> int:
            while parent[item] != item:
                parent[item] = parent[parent[item]]
                item = parent[item]
            return item

        for owners in uses.values():
            if len(owners) == 2:
                a, b = find(owners[0]), find(owners[1])
                if a != b:
                    parent[max(a, b)] = min(a, b)
        groups: dict[int, list[int]] = {}
        for i in range(len(self.faces)):
            groups.setdefault(find(i), []).append(i)
        return [groups[k] for k in sorted(groups)], uses

    def _parity(self, patch: list[int], uses: dict[tuple[int, int], list[int]]) -> dict[int, int]:
        """0 or 1 for each face: faces with equal parity agree on winding. Raises NON_ORIENTABLE."""
        direction: dict[tuple[int, int, int], bool] = {}
        for position in patch:
            for s, t in _edges(self.faces[position]):
                direction[(position, *_key(s, t))] = s < t
        parity = {patch[0]: 0}
        stack = [patch[0]]
        while stack:
            position = stack.pop()
            for s, t in _edges(self.faces[position]):
                key = _key(s, t)
                owners = uses[key]
                if len(owners) != 2:
                    continue
                other = owners[0] if owners[1] == position else owners[1]
                same_direction = direction[(position, *key)] == direction[(other, *key)]
                expected = parity[position] ^ (1 if same_direction else 0)
                if other in parity:
                    if parity[other] != expected:
                        raise Refusal(RepairRefusal.NON_ORIENTABLE)
                else:
                    parity[other] = expected
                    stack.append(other)
        return parity

    def _closed(self, patch: list[int], uses: dict[tuple[int, int], list[int]]) -> bool:
        return all(len(uses[_key(s, t)]) == 2 for position in patch for s, t in _edges(self.faces[position]))

    def fix_winding(self) -> bool:
        patches, uses = self.patches()
        to_flip: list[int] = []
        for patch in patches:
            parity = self._parity(patch, uses)
            minority = [p for p in patch if parity[p] == 1]
            if not minority:
                continue
            area0 = math.fsum(self.area(self.faces[p]) for p in patch if parity[p] == 0)
            area1 = math.fsum(self.area(self.faces[p]) for p in minority)
            if abs(area0 - area1) <= _WINDING_TIE_RELATIVE * (area0 + area1):
                if not (_A.ORIENT_OUTWARD in self.requested and self._closed(patch, uses)):
                    raise Refusal(RepairRefusal.WINDING_TIE)
                to_flip += minority  # orient_outward decides the global direction afterwards
            elif area1 > area0:
                to_flip += [p for p in patch if parity[p] == 0]
            else:
                to_flip += minority
        if not to_flip:
            return False
        for position in to_flip:
            self.flip(position)
        self.report(_A.FIX_WINDING, faces_flipped=len(to_flip))
        return True

    def _sub_mesh(self, positions: list[int]) -> Mesh3D:
        return Mesh3D(
            vertices=tuple(self.source[o] for o in self.vorig),
            faces=tuple(TriangleFace(v0=a, v1=b, v2=c) for a, b, c in (self.faces[p] for p in positions)),
            unit=self.unit,
            coordinate_convention=self.convention,
        )

    def orient_outward(self) -> bool:
        patches, uses = self.patches()
        closed: list[list[int]] = []
        open_count = 0
        for patch in patches:
            if not self._closed(patch, uses):
                open_count += 1
                continue
            parity = self._parity(patch, uses)
            if any(parity[p] for p in patch):
                raise Refusal(RepairRefusal.ORIENTATION_NEEDS_CONSISTENT_WINDING)
            closed.append(patch)
        signs = []
        for patch in closed:
            sign = mesh_volume_sign(self._sub_mesh(patch))
            if sign == 0:
                raise Refusal(RepairRefusal.ZERO_VOLUME)
            signs.append(sign)
        depth = self._nesting_depths(closed)
        to_flip = [
            p for patch, sign, d in zip(closed, signs, depth, strict=True) if sign != (1 if d % 2 == 0 else -1) for p in patch
        ]
        if open_count:
            self.skips.append(RepairSkip(action=_A.ORIENT_OUTWARD, reason=RepairSkipReason.OPEN_COMPONENT_NOT_ORIENTED, count=open_count))
        if not to_flip:
            return False
        for position in to_flip:
            self.flip(position)
        self.report(_A.ORIENT_OUTWARD, faces_flipped=len(to_flip))
        return True

    def _nesting_depths(self, closed: list[list[int]]) -> list[int]:
        """How many other closed patches contain each closed patch, by winding numbers of sample vertices."""
        verts = [sorted({v for p in patch for v in self.faces[p]}) for patch in closed]
        boxes = []
        for vs in verts:
            pts = [self.point(v) for v in vs]
            boxes.append(([min(p[k] for p in pts) for k in range(3)], [max(p[k] for p in pts) for k in range(3)]))
        depth = [0] * len(closed)
        for i in range(len(closed)):
            for j, outer in enumerate(closed):
                if i == j:
                    continue
                (ilo, ihi), (olo, ohi) = boxes[i], boxes[j]
                if any(ilo[k] < olo[k] or ihi[k] > ohi[k] for k in range(3)):
                    continue  # not inside the box of ``outer``, so not inside ``outer``
                own = set(verts[j])
                candidates = [v for v in verts[i] if v not in own]
                if not candidates:
                    raise Refusal(RepairRefusal.NESTING_UNRESOLVED)
                samples = sorted({candidates[0], candidates[len(candidates) // 2], candidates[-1]})
                results = set()
                for v in samples:
                    self.budget.spend(len(outer))
                    w = abs(self._winding_number(self.point(v), outer))
                    nearest = round(w)
                    if nearest not in (0, 1) or abs(w - nearest) > _WINDING_NUMBER_SLACK:
                        raise Refusal(RepairRefusal.NESTING_UNRESOLVED)
                    results.add(nearest)
                if len(results) != 1:
                    raise Refusal(RepairRefusal.NESTING_UNRESOLVED)
                depth[i] += results.pop()
        return depth

    def _winding_number(self, p: Point, patch: list[int]) -> float:
        """Generalized winding number of ``p`` with respect to the closed patch (Van Oosterom and Strackee)."""
        total = []
        for position in patch:
            a, b, c = (_sub(self.point(v), p) for v in self.faces[position])
            la, lb, lc = math.sqrt(_dot(a, a)), math.sqrt(_dot(b, b)), math.sqrt(_dot(c, c))
            numerator = _dot(a, _cross(b, c))
            denominator = la * lb * lc + _dot(a, b) * lc + _dot(a, c) * lb + _dot(b, c) * la
            total.append(2.0 * math.atan2(numerator, denominator))
        return math.fsum(total) / (4.0 * math.pi)

    # -- holes -------------------------------------------------------------------------------

    def fill_holes(self, max_edges: int) -> bool:
        uses = self.edge_uses(self.faces)
        directed: list[tuple[int, int]] = []
        for key, owners in uses.items():
            if len(owners) == 1:
                for s, t in _edges(self.faces[owners[0]]):
                    if _key(s, t) == key:
                        directed.append((s, t))
        directed.sort()
        parent: dict[int, int] = {}

        def find(item: int) -> int:
            while parent[item] != item:
                parent[item] = parent[parent[item]]
                item = parent[item]
            return item

        for s, t in directed:
            parent.setdefault(s, s)
            parent.setdefault(t, t)
            a, b = find(s), find(t)
            if a != b:
                parent[max(a, b)] = min(a, b)
        loops: dict[int, list[tuple[int, int]]] = {}
        for s, t in directed:
            loops.setdefault(find(s), []).append((s, t))
        existing_edges = set(uses)
        existing_faces = {frozenset(face) for face in self.faces}
        new_faces: list[list[int]] = []
        above = 0
        for root in sorted(loops):
            edges = loops[root]
            if len(edges) > max_edges:
                above += 1
                continue
            outgoing = Counter(s for s, _ in edges)
            incoming = Counter(t for _, t in edges)
            if any(n != 1 for n in outgoing.values()) or outgoing.keys() != incoming.keys() or any(n != 1 for n in incoming.values()):
                raise Refusal(RepairRefusal.HOLE_NOT_SIMPLE)
            following = dict(edges)
            start = min(following)
            sequence = [start]
            while (nxt := following[sequence[-1]]) != start:
                sequence.append(nxt)
            if len(sequence) != len(edges):
                raise Refusal(RepairRefusal.HOLE_NOT_SIMPLE)
            polygon = list(reversed(sequence))  # new faces run against the boundary edges
            triangles = self._triangulate(polygon)
            for tri in triangles:
                if frozenset(tri) in existing_faces:
                    raise Refusal(RepairRefusal.HOLE_CONFLICTS)
                for s, t in _edges(tri):
                    on_loop = following.get(t) == s  # runs against one of this loop's boundary edges
                    if not on_loop and _key(s, t) in existing_edges:
                        raise Refusal(RepairRefusal.HOLE_CONFLICTS)
                existing_faces.add(frozenset(tri))
            for tri in triangles:
                for s, t in _edges(tri):
                    existing_edges.add(_key(s, t))
            new_faces += triangles
        if above:
            self.skips.append(RepairSkip(action=_A.FILL_HOLES, reason=RepairSkipReason.HOLE_ABOVE_LIMIT, count=above))
        if not new_faces:
            return False
        first_new = len(self.faces)
        self.faces += new_faces
        self.forig += [None] * len(new_faces)
        self.flipped += [False] * len(new_faces)
        # A patch closed by new faces must enclose a volume.
        patches, uses = self.patches()
        for patch in patches:
            if max(patch) >= first_new and self._closed(patch, uses):
                try:
                    parity = self._parity(patch, uses)
                except Refusal:
                    parity = {}
                if parity and not any(parity.values()) and mesh_volume_sign(self._sub_mesh(patch)) == 0:
                    raise Refusal(RepairRefusal.HOLE_ENCLOSES_NO_VOLUME)  # the whole repair is abandoned
        self.report(_A.FILL_HOLES, faces_added=len(new_faces))
        return True

    def _triangulate(self, polygon: list[int]) -> list[list[int]]:
        """Ear-clip a boundary loop in the plane of its Newell normal. Raises HOLE_NOT_TRIANGULABLE."""
        if len(polygon) == 3:
            tri = list(polygon)
            if self.degenerate(tri):
                raise Refusal(RepairRefusal.HOLE_NOT_TRIANGULABLE)
            return [tri]
        pts = [self.point(v) for v in polygon]
        n = len(pts)
        centre = tuple(math.fsum(p[k] for p in pts) / n for k in range(3))
        rel = [_sub(p, centre) for p in pts]  # type: ignore[arg-type]
        normal = (0.0, 0.0, 0.0)
        for i in range(n):
            a, b = rel[i], rel[(i + 1) % n]
            normal = (
                normal[0] + (a[1] - b[1]) * (a[2] + b[2]),
                normal[1] + (a[2] - b[2]) * (a[0] + b[0]),
                normal[2] + (a[0] - b[0]) * (a[1] + b[1]),
            )
        length = math.sqrt(_dot(normal, normal))
        if not (length > 0 and math.isfinite(length)):
            raise Refusal(RepairRefusal.HOLE_NOT_TRIANGULABLE)
        nz = (normal[0] / length, normal[1] / length, normal[2] / length)
        helper = (1.0, 0.0, 0.0) if abs(nz[0]) < 0.9 else (0.0, 1.0, 0.0)
        u = _cross(helper, nz)
        ul = math.sqrt(_dot(u, u))
        u = (u[0] / ul, u[1] / ul, u[2] / ul)
        w = _cross(nz, u)
        flat = [(_dot(p, u), _dot(p, w)) for p in rel]

        # The projected polygon must be simple: no two non-adjacent edges meet, no repeated points.
        if len(set(flat)) != n:
            raise Refusal(RepairRefusal.HOLE_NOT_TRIANGULABLE)
        for i in range(n):
            fa, fb = flat[i], flat[(i + 1) % n]
            for j in range(i + 1, n):
                if j == i or (j + 1) % n == i or j == (i + 1) % n:
                    continue
                self.budget.spend()
                if _segments_meet(fa, fb, flat[j], flat[(j + 1) % n]):
                    raise Refusal(RepairRefusal.HOLE_NOT_TRIANGULABLE)
        remaining = list(range(n))
        triangles: list[list[int]] = []
        while len(remaining) > 3:
            for k in range(len(remaining)):
                i0, i1, i2 = remaining[k - 1], remaining[k], remaining[(k + 1) % len(remaining)]
                fa, fb, fc = flat[i0], flat[i1], flat[i2]
                if _orient2d(fa, fb, fc) <= 0:
                    continue  # reflex or flat corner
                inside = False
                for other in remaining:
                    if other in (i0, i1, i2):
                        continue
                    self.budget.spend()
                    fp = flat[other]
                    if _orient2d(fa, fb, fp) >= 0 and _orient2d(fb, fc, fp) >= 0 and _orient2d(fc, fa, fp) >= 0:
                        inside = True
                        break
                if inside:
                    continue
                triangles.append([polygon[i0], polygon[i1], polygon[i2]])
                del remaining[k]
                break
            else:
                raise Refusal(RepairRefusal.HOLE_NOT_TRIANGULABLE)
        triangles.append([polygon[i] for i in remaining])
        for tri in triangles:
            a, b, c = (self.point(v) for v in tri)
            if self.degenerate(tri) or _dot(_cross(_sub(b, a), _sub(c, a)), nz) <= 0:
                raise Refusal(RepairRefusal.HOLE_NOT_TRIANGULABLE)
        return triangles

    # -- vertices --------------------------------------------------------------------------

    def remove_unreferenced(self) -> bool:
        used = {v for face in self.faces for v in face}
        keep = [v for v in range(len(self.vorig)) if v in used]
        if len(keep) == len(self.vorig):
            return False
        dropped = [self.vorig[v] for v in range(len(self.vorig)) if v not in used]
        self.removed_vertices += dropped
        index = {v: i for i, v in enumerate(keep)}
        self.faces = [[index[v] for v in face] for face in self.faces]
        self.vorig = [self.vorig[v] for v in keep]
        self.report(_A.REMOVE_UNREFERENCED_VERTICES, vertices_removed=len(dropped))
        return True


Flat = tuple[float, float]


def _orient2d(a: Flat, b: Flat, c: Flat) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_meet(a: Flat, b: Flat, c: Flat, d: Flat) -> bool:
    """Whether the closed segments ab and cd share a point (proper crossing or touching)."""
    o1, o2, o3, o4 = _orient2d(a, b, c), _orient2d(a, b, d), _orient2d(c, d, a), _orient2d(c, d, b)
    if ((o1 > 0) != (o2 > 0) and o1 != 0 and o2 != 0) and ((o3 > 0) != (o4 > 0) and o3 != 0 and o4 != 0):
        return True

    def on(p: Flat, q: Flat, r: Flat) -> bool:
        return min(p[0], q[0]) <= r[0] <= max(p[0], q[0]) and min(p[1], q[1]) <= r[1] <= max(p[1], q[1])

    return (o1 == 0 and on(a, b, c)) or (o2 == 0 and on(a, b, d)) or (o3 == 0 and on(c, d, a)) or (o4 == 0 and on(c, d, b))


def _fans(faces: list[list[int]]) -> dict[int, list[list[int]]]:
    """For each vertex, its faces grouped into fans: faces connected through edges at the vertex."""
    around: dict[int, list[tuple[int, int, int]]] = {}
    for position, face in enumerate(faces):
        if len(set(face)) < 3:
            continue
        a, b, c = face
        around.setdefault(a, []).append((position, b, c))
        around.setdefault(b, []).append((position, c, a))
        around.setdefault(c, []).append((position, a, b))
    result: dict[int, list[list[int]]] = {}
    def find(parent: dict[int, int], item: int) -> int:
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    for vertex, entries in around.items():
        parent = {entry[0]: entry[0] for entry in entries}

        first: dict[int, int] = {}
        for position, p, q in entries:
            for neighbour in (p, q):
                if neighbour in first:
                    ra, rb = find(parent, position), find(parent, first[neighbour])
                    if ra != rb:
                        parent[max(ra, rb)] = min(ra, rb)
                else:
                    first[neighbour] = position
        groups: dict[int, list[int]] = {}
        for position in parent:
            groups.setdefault(find(parent, position), []).append(position)
        result[vertex] = [sorted(g) for g in groups.values()]
    return result


def _pinched(faces: list[list[int]]) -> list[int]:
    return sorted(v for v, groups in _fans(faces).items() if len(groups) > 1)
