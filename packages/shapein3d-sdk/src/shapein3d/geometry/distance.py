"""Exact minimum distance between two triangle meshes (M014-T02, ADR-006).

``minimum_distance(a, b)`` measures the smallest Euclidean distance between the surfaces of two meshes, from their
stored coordinates and with no tolerance. ``ClearanceSession`` runs several measurements against one shared work
budget and keeps each mesh's hierarchy for the session. Pure Python; no float takes part in any decision.

Squared distances
-----------------
The squared distance ``d2`` of two meshes is the minimum, over every face of ``a`` and every face of ``b``, of the
exact squared distance between the two faces (``shapein3d.geometry._distance``): a face of positive area is a
triangle, a zero-area face the segment or point it really is; no face is skipped. Faces that meet give ``0``. A result
reports the bounds ``L2 <= d2 <= U2`` as reduced fractions ``(numerator, denominator)`` in the meshes' unit squared:

``lower_squared_distance`` (``L2``)
    Always a valid lower bound, whether the measurement finished or not.
``upper_squared_distance`` (``U2``)
    The smallest exact face-pair value found; ``None`` if no face pair was evaluated.
``exact_squared_distance``
    Set only when the measurement is complete; then ``L2 = U2 = d2``.
``approximate_distance``
    A floating-point **approximation** of ``sqrt(exact_squared_distance)``, the nearest float (correctly rounded,
    computed with integer square roots). The distance itself is usually irrational; decisions use the squared
    fractions, never this value.

What it is not: the distance is between the stored surfaces. It is not a collision test, a clearance along a motion,
a physical simulation or a measurement of the ideal (untessellated) shapes. Inside one closed solid a second one has
a positive surface distance; whether one contains the other is decided by ``analyze_interference``.

Procedure
---------
1. An empty mesh, different units or more faces than ``max_faces`` give ``indeterminate``. Nothing is converted.
2. Every coordinate of both meshes is an integer in one common power-of-two unit (exact, since a float is an integer
   times a power of two). Let ``B`` be the bit length of the largest such integer. If
   ``_distance.rational_bits_bound(B)`` exceeds ``max_rational_bits`` the result is ``numeric_range`` before any
   arithmetic of the pair.
3. Each mesh gets a bounding-volume hierarchy (built once per session, in the mesh's own unit; a common unit only
   multiplies every integer by a power of two, which changes no comparison). Faces are first put in a canonical order:
   by the sorted tuple of their three integer vertices, then by original index. A node's faces are split at the median
   of ``lo + hi`` along the longest axis of its box (ties: the lower axis, then the canonical position); leaves hold at
   most four faces; node ids are assigned in creation order (breadth first). The order of vertices, of faces and of
   the vertices of a face changes nothing but the reported face indices.
4. Best-first search over node pairs. The priority of a pair is ``(LB, id_a, id_b)``: ``LB`` is the exact squared
   distance between the two integer boxes (``sum max(0, q0 - p1, p0 - q1)^2`` over the axes), which no face pair below
   the two nodes can beat. The smallest entry is examined first. If ``U2`` exists and ``LB >= U2``, every entry left is
   at least ``U2`` (the heap order is exact): the search is complete. A pair of leaves evaluates its face pairs in
   canonical order and keeps a strictly smaller value as ``U2`` (so the closest pair is the first one, in that order,
   that reaches the final value). Otherwise the node with the larger box (squared diagonals; tie: the node of ``a``)
   is split, or the one that is not a leaf, and each child pair is queued unless its ``LB`` is already ``>= U2``.

Limits
------
``ClearanceLimits`` bounds the work by counts, never by time, so results do not depend on the machine. Every limit is
checked **before** the step it bounds, and a step that would exceed it is not started:

- ``max_faces`` (per mesh) and ``max_rational_bits`` (per value, from ``B``): before anything is built.
- ``max_bvh_nodes`` (shared): ``2F - 1`` nodes are reserved for each hierarchy not yet built before building; the
  nodes actually built are charged.
- ``max_node_pairs`` (shared): before each pop of a node pair.
- ``max_exact_tests`` (shared): before a leaf pair, for all its face pairs (at most 16).
- ``max_queue_entries`` (per measurement): before a split, which needs one more entry than the queue holds.

So the queue always represents every face pair not yet evaluated or pruned, and ``L2 = min(U2, smallest LB in the
queue)`` stays valid when a limit stops the search. The shared budgets are spent by all the measurements of a session
in the order they run. Reasons (``InterferenceReason``): ``empty_mesh``, ``unit_mismatch``, ``face_limit``,
``numeric_range``, ``memory_budget`` (hierarchy nodes or queue entries) and ``work_budget`` (node pairs or exact tests).
``L2`` is ``None`` for an empty mesh or different units (no distance in one unit exists), and ``0`` when the limit was
reached before the search started.

Coordinates are the stored floats: a transform or a tessellation has rounded them, and nothing is snapped.
"""

import heapq
import math
from fractions import Fraction
from typing import Self

from pydantic import Field, model_validator

from shapein3d.contracts import ContractModel
from shapein3d.geometry import _distance
from shapein3d.geometry.interference import InterferenceReason
from shapein3d.geometry.intersections import AnalysisStatus
from shapein3d.geometry.mesh import Mesh3D

LEAF_SIZE = 4
"""The most faces a leaf of a hierarchy holds."""

_Box = tuple[int, int, int, int, int, int]
_SquaredFraction = tuple[int, int]


class ClearanceLimits(ContractModel):
    """Bounds of distance measurements, by counts. ``max_bvh_nodes``, ``max_node_pairs`` and ``max_exact_tests`` are
    shared by one ``ClearanceSession``; ``max_queue_entries`` applies to each measurement. Defaults are provisional."""

    max_faces: int = Field(default=100_000, strict=True, ge=1, description="Most faces a mesh may have to be measured.")
    max_bvh_nodes: int = Field(default=400_000, strict=True, ge=1, description="Most hierarchy nodes built, in total.")
    max_node_pairs: int = Field(default=2_000_000, strict=True, ge=1, description="Most node pairs examined, in total.")
    max_exact_tests: int = Field(default=200_000, strict=True, ge=1, description="Most exact face-pair distances, in total.")
    max_queue_entries: int = Field(default=1_000_000, strict=True, ge=1, description="Most queued node pairs of one measurement.")
    max_rational_bits: int = Field(
        default=20_000, strict=True, ge=1, description="Most bits an integer of the exact arithmetic may need (checked from the coordinates)."
    )


DEFAULT_CLEARANCE_LIMITS = ClearanceLimits()


def _check_fraction(name: str, value: _SquaredFraction | None) -> None:
    if value is None:
        return
    numerator, denominator = value
    if numerator < 0 or denominator <= 0 or math.gcd(numerator, denominator) != 1:
        raise ValueError(f"{name} must be a reduced non-negative fraction with a positive denominator")


class DistanceAnalysis(ContractModel):
    """The result of ``minimum_distance(a, b)``. Squared distances are reduced fractions in the meshes' unit squared."""

    status: AnalysisStatus = Field(description="'complete' if the minimum was proven; 'indeterminate' otherwise.")
    reason: InterferenceReason | None = Field(default=None, description="Why the measurement is indeterminate. None when complete.")
    lower_squared_distance: tuple[int, int] | None = Field(
        default=None, description="L2: a proven lower bound of the squared distance. None for an empty mesh or different units."
    )
    upper_squared_distance: tuple[int, int] | None = Field(
        default=None, description="U2: the smallest exact face-pair squared distance found. None if no face pair was evaluated."
    )
    exact_squared_distance: tuple[int, int] | None = Field(default=None, description="The squared distance, set only when complete.")
    approximate_distance: float | None = Field(
        default=None,
        description="Floating-point approximation: the float nearest to sqrt(exact_squared_distance). None unless complete "
        "(or if it exceeds the float range). Not used for decisions.",
    )
    closest_faces: tuple[int, int] | None = Field(default=None, description="Original indices (face of a, face of b) giving U2.")
    node_pairs: int = Field(default=0, strict=True, ge=0, description="Node pairs examined by this measurement.")
    exact_tests: int = Field(default=0, strict=True, ge=0, description="Exact face-pair distances evaluated by this measurement.")
    bvh_nodes: int = Field(default=0, strict=True, ge=0, description="Nodes of the two hierarchies (0 if they were not built).")
    queue_peak: int = Field(
        default=0, strict=True, ge=0, description="Most queue entries this measurement reserved (a split reserves one more than the queue holds)."
    )

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        for name in ("lower_squared_distance", "upper_squared_distance", "exact_squared_distance"):
            _check_fraction(name, getattr(self, name))
        lower, upper = self.lower_squared_distance, self.upper_squared_distance
        if self.status is AnalysisStatus.COMPLETE:
            if self.reason is not None:
                raise ValueError("a complete measurement has no reason")
            if self.exact_squared_distance is None or not (lower == upper == self.exact_squared_distance):
                raise ValueError("a complete measurement has equal lower, upper and exact squared distances")
            if self.closest_faces is None:
                raise ValueError("a complete measurement names its closest faces")
        else:
            if self.reason is None:
                raise ValueError("an indeterminate measurement needs a reason")
            if self.exact_squared_distance is not None or self.approximate_distance is not None:
                raise ValueError("an indeterminate measurement has no exact or approximate distance")
        if lower is not None and upper is not None and Fraction(*lower) > Fraction(*upper):
            raise ValueError("the lower bound exceeds the upper bound")
        if (upper is None) != (self.closest_faces is None):
            raise ValueError("closest_faces is given exactly when an upper bound is")
        return self

    @property
    def is_complete(self) -> bool:
        """Whether the minimum was proven."""
        return self.status is AnalysisStatus.COMPLETE


# -- per-mesh preparation -----------------------------------------------------------------------------------


class _MeshData:
    """One mesh as integers in its own power-of-two unit, its canonical face order and, once built, its hierarchy."""

    def __init__(self, mesh: Mesh3D) -> None:
        self.mesh = mesh
        self.floats = [(v.x, v.y, v.z) for v in mesh.vertices]
        (self.points,), self.unit, self.bits = _distance.scale_pair(self.floats)
        self.faces = [face.indices for face in mesh.faces]
        self.shapes: list[_distance.Shape | None] = [None] * len(self.faces)
        self.built = False
        # hierarchy (filled by build)
        self.boxes: list[_Box] = []
        self.children: list[tuple[int, int] | None] = []
        self.leaves: list[tuple[int, ...]] = []
        self.diagonal2: list[int] = []

    def shape(self, face: int) -> _distance.Shape:
        found = self.shapes[face]
        if found is None:
            a, b, c = self.faces[face]
            p = self.points
            found = _distance.Shape((self.floats[a], self.floats[b], self.floats[c]), (p[a], p[b], p[c]))
            self.shapes[face] = found
        return found

    def build(self) -> None:
        """The canonical order and the hierarchy (see the module documentation). Integers only."""
        p = self.points
        keys = []
        boxes: list[_Box] = []
        for a, b, c in self.faces:
            pa, pb, pc = p[a], p[b], p[c]
            keys.append(tuple(sorted((pa, pb, pc))))
            boxes.append((
                min(pa[0], pb[0], pc[0]), min(pa[1], pb[1], pc[1]), min(pa[2], pb[2], pc[2]),
                max(pa[0], pb[0], pc[0]), max(pa[1], pb[1], pc[1]), max(pa[2], pb[2], pc[2]),
            ))  # fmt: skip
        order = sorted(range(len(self.faces)), key=lambda f: (keys[f], f))
        rank = [0] * len(order)
        for position, face in enumerate(order):
            rank[face] = position
        node_boxes: list[_Box] = []
        children: list[tuple[int, int] | None] = []
        leaves: list[tuple[int, ...]] = []
        diagonal2: list[int] = []
        pending = [order]  # members of the nodes still to be shaped, by node id
        index = 0
        while index < len(pending):
            members = pending[index]
            pending[index] = []  # release
            box = (
                min(boxes[f][0] for f in members), min(boxes[f][1] for f in members), min(boxes[f][2] for f in members),
                max(boxes[f][3] for f in members), max(boxes[f][4] for f in members), max(boxes[f][5] for f in members),
            )  # fmt: skip
            extent = (box[3] - box[0], box[4] - box[1], box[5] - box[2])
            node_boxes.append(box)
            diagonal2.append(extent[0] * extent[0] + extent[1] * extent[1] + extent[2] * extent[2])
            if len(members) <= LEAF_SIZE:
                children.append(None)
                leaves.append(tuple(sorted(members, key=rank.__getitem__)))
            else:
                axis = 0 if extent[0] >= extent[1] and extent[0] >= extent[2] else (1 if extent[1] >= extent[2] else 2)
                ordered = sorted(members, key=lambda f: (boxes[f][axis] + boxes[f][axis + 3], rank[f]))
                middle = len(ordered) // 2
                first = len(pending)
                pending.append(ordered[:middle])
                pending.append(ordered[middle:])
                children.append((first, first + 1))
                leaves.append(())
            index += 1
        self.boxes, self.children, self.leaves, self.diagonal2 = node_boxes, children, leaves, diagonal2
        self.built = True


def _gap2(p: _Box, q: _Box) -> int:
    """The exact squared distance between two closed integer boxes."""
    total = 0
    for k in range(3):
        gap = q[k] - p[k + 3]
        if gap <= 0:
            gap = p[k] - q[k + 3]
            if gap <= 0:
                continue
        total += gap * gap
    return total


def _shifted(box: _Box, shift: int) -> _Box:
    """``box`` in a unit ``2**shift`` times finer (exact)."""
    return (box[0] << shift, box[1] << shift, box[2] << shift, box[3] << shift, box[4] << shift, box[5] << shift)


def _reduced(numerator: int, denominator: int) -> _SquaredFraction:
    value = Fraction(numerator, denominator)
    return (value.numerator, value.denominator)


def _approximate_sqrt(value: _SquaredFraction) -> float | None:
    """The float nearest to ``sqrt(n / d)`` (ties to even), or None beyond the float range. Integers only.

    ``r = isqrt(floor(n 4^k / d)) = floor(sqrt(n / d) 2^k)`` has at least 55 bits, so no rounding boundary of a float
    lies strictly between ``r / 2^k`` and ``(r + 1) / 2^k``; ``(2r + sticky) / 2^(k+1)``, with ``sticky`` set when the
    root is inexact, then rounds like the true value, and Python's integer division rounds correctly.
    """
    numerator, denominator = value
    if numerator == 0:
        return 0.0
    k = max(0, 58 + (denominator.bit_length() - numerator.bit_length()) // 2)
    scaled = (numerator << (2 * k)) // denominator
    root = math.isqrt(scaled)
    sticky = 0 if root * root * denominator == numerator << (2 * k) else 1
    try:
        return (2 * root + sticky) / (1 << (k + 1))
    except OverflowError:
        return None


# -- session --------------------------------------------------------------------------------------------------


class ClearanceSession:
    """Distance measurements that share one work budget and keep each mesh's hierarchy.

    ``measure(a, b)`` is ``minimum_distance`` against the session's remaining budget. The counters ``bvh_nodes``,
    ``node_pairs`` and ``exact_tests`` show the shared budget used so far; they advance by fixed rules, so the same
    measurements in the same order give the same results.
    """

    def __init__(self, limits: ClearanceLimits | None = None) -> None:
        if limits is not None and not isinstance(limits, ClearanceLimits):
            raise TypeError(f"limits must be a ClearanceLimits, not {type(limits).__name__}")
        self.limits = limits or DEFAULT_CLEARANCE_LIMITS
        self.bvh_nodes = 0
        self.node_pairs = 0
        self.exact_tests = 0
        self._data: dict[int, _MeshData] = {}

    def _mesh_data(self, mesh: Mesh3D) -> _MeshData:
        found = self._data.get(id(mesh))
        if found is None or found.mesh is not mesh:
            found = _MeshData(mesh)
            self._data[id(mesh)] = found
        return found

    def measure(self, a: Mesh3D, b: Mesh3D) -> DistanceAnalysis:
        """``minimum_distance(a, b)`` within this session's budget."""
        if not isinstance(a, Mesh3D) or not isinstance(b, Mesh3D):
            raise TypeError("a and b must be Mesh3D values")
        if a.is_empty or b.is_empty or not a.faces or not b.faces:
            return _indeterminate(InterferenceReason.EMPTY_MESH, None)
        if a.unit != b.unit:
            return _indeterminate(InterferenceReason.UNIT_MISMATCH, None)
        limits = self.limits
        if a.face_count > limits.max_faces or b.face_count > limits.max_faces:
            return _indeterminate(InterferenceReason.FACE_LIMIT, (0, 1))
        da, db = self._mesh_data(a), self._mesh_data(b)
        unit = max(da.unit, db.unit)
        shift_a, shift_b = (unit // da.unit).bit_length() - 1, (unit // db.unit).bit_length() - 1
        bits = max(da.bits + shift_a if da.bits else 0, db.bits + shift_b if db.bits else 0)
        if _distance.rational_bits_bound(bits) > limits.max_rational_bits:
            return _indeterminate(InterferenceReason.NUMERIC_RANGE, (0, 1))
        unbuilt = [d for d in ({id(da): da, id(db): db}).values() if not d.built]
        if self.bvh_nodes + sum(2 * len(d.faces) - 1 for d in unbuilt) > limits.max_bvh_nodes:
            return _indeterminate(InterferenceReason.MEMORY_BUDGET, (0, 1))
        for d in unbuilt:
            d.build()
            self.bvh_nodes += len(d.boxes)
        return _Search(self, da, db, shift_a, shift_b, unit).run()


def _indeterminate(reason: InterferenceReason, lower: _SquaredFraction | None) -> DistanceAnalysis:
    return DistanceAnalysis(status=AnalysisStatus.INDETERMINATE, reason=reason, lower_squared_distance=lower)


class _Search:
    """One best-first measurement of a against b, in the pair's common unit."""

    pruned: list[tuple[int, _distance.Ratio]] | None = None
    """Tests only: when a list, every child pair pruned instead of queued is appended as ``(LB, U2 then)``."""
    popped: list[tuple[int, int, int]] | None = None
    """Tests only: when a list, every entry taken from the queue is appended."""

    def __init__(self, session: ClearanceSession, a: _MeshData, b: _MeshData, shift_a: int, shift_b: int, unit: int) -> None:
        self.session = session
        self.a, self.b = a, b
        self.shift_a, self.shift_b = shift_a, shift_b
        self.unit2 = unit * unit
        self.boxes_a = a.boxes if not shift_a else [_shifted(box, shift_a) for box in a.boxes]
        self.boxes_b = b.boxes if not shift_b else [_shifted(box, shift_b) for box in b.boxes]
        self.scaled: dict[tuple[int, int], _distance.Shape] = {}
        self.node_pairs = 0
        self.exact_tests = 0
        self.queue_peak = 0
        self.upper: _distance.Ratio | None = None
        self.closest: tuple[int, int] | None = None

    def shape(self, side: int, face: int) -> _distance.Shape:
        data, shift = (self.a, self.shift_a) if side == 0 else (self.b, self.shift_b)
        if not shift:
            return data.shape(face)
        found = self.scaled.get((side, face))
        if found is None:
            found = data.shape(face).scaled(shift)
            self.scaled[(side, face)] = found
        return found

    def run(self) -> DistanceAnalysis:
        session, limits = self.session, self.session.limits
        a, b = self.a, self.b
        boxes_a, boxes_b = self.boxes_a, self.boxes_b
        children_a, children_b = a.children, b.children
        heap: list[tuple[int, int, int]] = [(_gap2(boxes_a[0], boxes_b[0]), 0, 0)]
        self.queue_peak = 1
        reason: InterferenceReason | None = None
        while heap:
            bound, ia, ib = heap[0]
            upper = self.upper
            if upper is not None and bound * upper[1] >= upper[0]:
                break  # every remaining entry is at least U2
            split_a = children_a[ia]
            split_b = children_b[ib]
            if session.node_pairs + 1 > limits.max_node_pairs:
                reason = InterferenceReason.WORK_BUDGET
                break
            if split_a is None and split_b is None:
                faces_a, faces_b = a.leaves[ia], b.leaves[ib]
                if session.exact_tests + len(faces_a) * len(faces_b) > limits.max_exact_tests:
                    reason = InterferenceReason.WORK_BUDGET
                    break
                self.take(heap)
                self.evaluate(faces_a, faces_b)
                continue
            needed = len(heap) + 1  # a split takes one entry and may add two
            if needed > limits.max_queue_entries:
                reason = InterferenceReason.MEMORY_BUDGET
                break
            if needed > self.queue_peak:
                self.queue_peak = needed
            self.take(heap)
            if split_b is None or (
                split_a is not None and (a.diagonal2[ia] << (2 * self.shift_a)) >= (b.diagonal2[ib] << (2 * self.shift_b))
            ):
                assert split_a is not None
                pairs = [(child, ib) for child in split_a]
            else:
                pairs = [(ia, child) for child in split_b]
            for ja, jb in pairs:
                child_bound = _gap2(boxes_a[ja], boxes_b[jb])
                if upper is not None and child_bound * upper[1] >= upper[0]:
                    if self.pruned is not None:
                        self.pruned.append((child_bound, upper))
                    continue
                heapq.heappush(heap, (child_bound, ja, jb))
        return self.result(heap, reason)

    def take(self, heap: list[tuple[int, int, int]]) -> None:
        entry = heapq.heappop(heap)
        self.session.node_pairs += 1
        self.node_pairs += 1
        if self.popped is not None:
            self.popped.append(entry)

    def evaluate(self, faces_a: tuple[int, ...], faces_b: tuple[int, ...]) -> None:
        session = self.session
        count = len(faces_a) * len(faces_b)
        session.exact_tests += count
        self.exact_tests += count
        less, distance2 = _distance.less, _distance.shape_distance2
        for i in faces_a:
            shape_a = self.shape(0, i)
            for j in faces_b:
                value = distance2(shape_a, self.shape(1, j))
                if self.upper is None or less(value, self.upper):
                    self.upper = value
                    self.closest = (i, j)

    def result(self, heap: list[tuple[int, int, int]], reason: InterferenceReason | None) -> DistanceAnalysis:
        unit2 = self.unit2
        upper = None if self.upper is None else _reduced(self.upper[0], self.upper[1] * unit2)
        if reason is None:
            assert upper is not None
            lower, status, exact = upper, AnalysisStatus.COMPLETE, upper
        else:
            frontier = _reduced(heap[0][0], unit2)  # a stop leaves the smallest entry in the queue
            lower = frontier if upper is None or Fraction(*frontier) < Fraction(*upper) else upper
            status, exact = AnalysisStatus.INDETERMINATE, None
        return DistanceAnalysis(
            status=status,
            reason=reason,
            lower_squared_distance=lower,
            upper_squared_distance=upper,
            exact_squared_distance=exact,
            approximate_distance=None if exact is None else _approximate_sqrt(exact),
            closest_faces=self.closest,
            node_pairs=self.node_pairs,
            exact_tests=self.exact_tests,
            bvh_nodes=len(self.a.boxes) + len(self.b.boxes),
            queue_peak=self.queue_peak,
        )


def minimum_distance(a: Mesh3D, b: Mesh3D, *, limits: ClearanceLimits | None = None) -> DistanceAnalysis:
    """The exact minimum distance between the surfaces of ``a`` and ``b``. See the module documentation.

    Args:
        a, b: The meshes, in the same unit. Neither is changed. ``closest_faces`` is ``(face of a, face of b)``.
        limits: Bounds of the measurement. Default ``ClearanceLimits()``.

    Returns:
        A ``DistanceAnalysis``. Expected problems (empty meshes, units, limits) are reported in it, never raised.

    Raises:
        TypeError: If an argument has the wrong type.
    """
    return ClearanceSession(limits).measure(a, b)
