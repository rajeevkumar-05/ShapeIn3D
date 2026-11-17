"""Self-intersection analysis of a triangle mesh, and the resource limits of the analyses.

``analyze_self_intersections`` looks for pairs of triangles of one mesh that meet where they
should not. It is exact: it decides each pair with rational arithmetic on the stored
coordinates (see ``shapein3d.geometry._exact``), so it needs no tolerance and cannot be fooled
by rounding. It is also **conservative about what it can finish**: when the mesh is bigger than
the configured limits it says ``indeterminate`` and never reports "no intersections".

What counts as a pair
---------------------
Two faces are *adjacent* when they share a vertex **index**. The SDK does not weld vertices,
so two triangles with equal coordinates but different indices are not adjacent, and their
contact is reported (an unwelded cube, for example, reports every touching edge). The rule for
adjacent faces is:

- Sharing an edge (two indices): allowed unless they are coplanar and lie on the *same* side
  of the shared edge, which is a fold-back overlap and is reported as ``overlapping``.
- Sharing one vertex: allowed unless they also meet somewhere else. Two faces that share only
  a vertex and touch again elsewhere (an edge of one meets the other) are reported.
- Sharing all three indices (a duplicate face): reported as ``overlapping``.
- Sharing nothing: any contact is reported.

Triangles with exactly zero area have no plane. They are skipped and counted in
``skipped_degenerate_face_count``; ``validate_mesh`` reports them as ``degenerate_triangle``.

Kinds of contact
----------------
``crossing``
    The triangles are not coplanar and pass through each other along a segment of positive
    length: each has vertices strictly on both sides of the other's plane. Surfaces that cross.
``overlapping``
    The triangles are coplanar and their intersection has positive area (or they are the
    same face).
``touching``
    They meet, but one triangle can be moved an arbitrarily small distance to remove the
    contact: a vertex on a face, an edge on an edge, a coplanar edge-to-edge contact, a
    point contact. Surfaces that touch without passing through each other.

The classification is of pairs of triangles. Whether the *solid* is acceptable depends on the
operation (see ``check_operation_readiness``).

How the pairs are found
-----------------------
Testing every pair would cost time quadratic in the number of faces, so a uniform grid finds the
candidates. Each face that is not degenerate gets its bounding box once, and the grid cell size is the
mean size of those boxes, which puts a typical face into one to eight cells (measured: cells of 0.5 to
3 times the mean size cost about the same time, and smaller cells store more entries). A face is stored
in every cell its box covers. Within a cell, two faces become a candidate pair when their closed boxes
overlap, and the pair is tested in one cell only: the cell that holds the low corner of the overlap of
their boxes, which both faces always cover. This needs no set of pairs, so nothing grows with the number
of candidates. A face that would cover more than 64 cells is kept aside and compared with every other
face instead.

Every pair that is tested exactly is a pair whose boxes overlap, each once, and every such pair is
tested: the broad phase never rejects a pair that could meet. (The tests compare it with an exhaustive
search.) In a mesh with a surface, nearly all candidates are faces that share a vertex or an edge. Those
are cheap to dismiss: a vertex that two faces share lies in both planes, so only the *other* corners
decide, and when they all lie strictly on one side of the other face's plane, the faces meet only in what
they share. Coplanar faces that share one corner are decided from the two wedges at that corner (four
orientation tests). A pair that really needs rational arithmetic is rare except in flat regions, where the
float filter cannot tell "exactly coplanar" from "almost coplanar"; four points that share a coordinate
are coplanar without any arithmetic.

Typical meshes cost close to linear time. A mesh whose triangles are huge and overlapping, or a
cell crowded with faces (for example many concentric shells), costs close to quadratic time, which the
limits cut off.

Limits and the ``indeterminate`` result
---------------------------------------
``IntegrityLimits`` bound the work deterministically (counts, never clock time, so a result
does not depend on the machine). When a limit is reached, the analysis stops and returns
``status=indeterminate`` with the reason. The counts it holds are then lower bounds, not
totals. ``is_verified_crossing_free`` is true only for a complete analysis that found nothing.
What each limit counts:

- ``max_faces``: the faces of the mesh, checked first.
- ``max_grid_entries``: the (face, cell) entries stored. This bounds the memory of the grid, which is the
  only structure that grows with the mesh; the analysis keeps no list of candidate pairs.
- ``max_bbox_checks``: the pairs of faces that share a grid cell. A cell with ``n`` faces is charged
  ``n * (n - 1) / 2`` *before* it is searched, so a crowded cell is refused up front instead of after
  quadratic work. A large face is charged one per other face.
- ``max_pair_tests``: the pairs whose boxes overlap and that are tested exactly.

Cost: see the benchmarks in the README. As a guide, measured in CPython 3.12 on one laptop, a
candidate pair costs about 5 to 15 microseconds when the faces are adjacent, and about 10 to 40
microseconds when they cross. The defaults (100,000 faces, 500,000 candidate pairs) keep an analysis
to well under a minute. This is pure Python on purpose, so it needs no optional library.
"""

import math
from enum import StrEnum

from pydantic import Field

from shapein3d.contracts import ContractModel
from shapein3d.geometry import _exact
from shapein3d.geometry.mesh import Mesh3D

_MAX_EXAMPLES = 10
_MAX_CELLS_PER_FACE = 64


class AnalysisStatus(StrEnum):
    """Whether an analysis ran to the end."""

    COMPLETE = "complete"
    """The analysis examined everything it was asked to."""

    INDETERMINATE = "indeterminate"
    """The analysis stopped early. What it reports is partial, and nothing is concluded from what it did not see."""


class IndeterminateReason(StrEnum):
    """Why an analysis stopped early. The values are stable identifiers."""

    FACE_LIMIT = "face_limit"
    """The mesh has more faces than ``IntegrityLimits.max_faces``."""

    WORK_BUDGET = "work_budget"
    """The analysis reached ``max_pair_tests``, ``max_bbox_checks`` or ``max_vertex_checks``."""

    MEMORY_BUDGET = "memory_budget"
    """The analysis would have stored more than ``max_grid_entries`` entries."""

    NUMERIC_RANGE = "numeric_range"
    """The coordinates are too extreme for the spatial grid to be formed."""


class IntegrityLimits(ContractModel):
    """Limits for the analyses whose cost is more than linear. Counts, so results are deterministic.

    The linear analyses (``validate_mesh``, ``analyze_topology``, volume) are not limited:
    their cost is proportional to the size of a mesh that already exists in memory.
    """

    max_faces: int = Field(
        default=100_000,
        strict=True,
        ge=1,
        description="Largest number of faces for which self-intersection analysis is attempted.",
    )
    max_pair_tests: int = Field(
        default=500_000,
        strict=True,
        ge=1,
        description="Most candidate triangle pairs that may be tested exactly.",
    )
    max_bbox_checks: int = Field(
        default=30_000_000,
        strict=True,
        ge=1,
        description="Most cheap bounding-box comparisons that may be made while looking for candidate pairs.",
    )
    max_grid_entries: int = Field(
        default=2_000_000,
        strict=True,
        ge=1,
        description="Most (face, grid cell) entries that may be stored. Bounds the memory of the spatial grid.",
    )
    max_vertex_checks: int = Field(
        default=10_000_000,
        strict=True,
        ge=1,
        description="Most vertex-to-vertex distance checks that may be made when looking for near-coincident vertices.",
    )


DEFAULT_LIMITS = IntegrityLimits()


class SelfIntersectionAnalysis(ContractModel):
    """The result of ``analyze_self_intersections``. Counts are of triangle pairs."""

    status: AnalysisStatus = Field(description="Whether the analysis finished. If not, the counts are lower bounds.")
    reason: IndeterminateReason | None = Field(
        default=None, description="Why the analysis stopped, when its status is 'indeterminate'. None otherwise."
    )
    face_count: int = Field(strict=True, ge=0, description="Number of faces in the mesh.")
    skipped_degenerate_face_count: int = Field(
        strict=True, ge=0, description="Faces with exactly zero area, which have no plane and were not examined."
    )
    candidate_pair_count: int = Field(
        strict=True, ge=0, description="Pairs of faces whose bounding boxes overlap and that were tested exactly."
    )
    crossing_count: int = Field(strict=True, ge=0, description="Pairs of faces that cross.")
    overlapping_count: int = Field(strict=True, ge=0, description="Pairs of coplanar faces with overlapping interiors.")
    touching_count: int = Field(strict=True, ge=0, description="Pairs of faces that touch without crossing.")
    crossing_examples: tuple[tuple[int, int], ...] = Field(
        default=(), description="Up to ten crossing pairs of face indices, in increasing order."
    )
    overlapping_examples: tuple[tuple[int, int], ...] = Field(
        default=(), description="Up to ten overlapping pairs of face indices, in increasing order."
    )
    touching_examples: tuple[tuple[int, int], ...] = Field(
        default=(), description="Up to ten touching pairs of face indices, in increasing order."
    )

    @property
    def is_complete(self) -> bool:
        """Whether the analysis ran to the end."""
        return self.status == AnalysisStatus.COMPLETE

    @property
    def has_crossings_or_overlaps(self) -> bool:
        """Whether at least one crossing or overlapping pair was found (true even for an incomplete analysis)."""
        return self.crossing_count > 0 or self.overlapping_count > 0

    @property
    def is_verified_crossing_free(self) -> bool:
        """Whether the analysis finished and found no crossing and no overlapping pair. False if it is incomplete."""
        return self.is_complete and not self.has_crossings_or_overlaps


def analyze_self_intersections(mesh: Mesh3D, *, limits: IntegrityLimits | None = None) -> SelfIntersectionAnalysis:
    """Find pairs of triangles of ``mesh`` that meet where they should not. See the module documentation.

    The mesh is not changed. The analysis does not read files, use the network, or call any
    library other than the Python standard library.

    Raises:
        TypeError: If the arguments have the wrong types.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    if limits is not None and not isinstance(limits, IntegrityLimits):
        raise TypeError(f"limits must be an IntegrityLimits, not {type(limits).__name__}")
    return _Run(mesh, limits or DEFAULT_LIMITS).execute()


class _Stop(Exception):
    """Internal: a limit was reached."""

    def __init__(self, reason: IndeterminateReason) -> None:
        super().__init__(reason.value)
        self.reason = reason


CELL_SIZE_FACTOR = 1.0
"""Grid cell size as a multiple of the mean size of a face's bounding box. Chosen by measurement; see the benchmarks."""


class _Run:
    """One analysis. The counters (``bbox_checks``, ``pair_tests``, ``grid_entries``) are what the budgets limit."""

    def __init__(self, mesh: Mesh3D, limits: IntegrityLimits) -> None:
        self.mesh = mesh
        self.limits = limits
        self.points = [(v.x, v.y, v.z) for v in mesh.vertices]
        self.indices = [face.indices for face in mesh.faces]
        self.tally = {_exact.TOUCH: 0, _exact.OVERLAP: 0, _exact.CROSS: 0}
        self.examples: dict[int, list[tuple[int, int]]] = {_exact.TOUCH: [], _exact.OVERLAP: [], _exact.CROSS: []}
        self.pair_tests = 0
        self.bbox_checks = 0
        self.grid_entries = 0
        self.skipped = 0
        self.axes: list[int | None] = [None] * len(self.indices)

    def result(self, reason: IndeterminateReason | None) -> SelfIntersectionAnalysis:
        return SelfIntersectionAnalysis(
            status=AnalysisStatus.COMPLETE if reason is None else AnalysisStatus.INDETERMINATE,
            reason=reason,
            face_count=self.mesh.face_count,
            skipped_degenerate_face_count=self.skipped,
            candidate_pair_count=self.pair_tests,
            crossing_count=self.tally[_exact.CROSS],
            overlapping_count=self.tally[_exact.OVERLAP],
            touching_count=self.tally[_exact.TOUCH],
            crossing_examples=tuple(self.examples[_exact.CROSS]),
            overlapping_examples=tuple(self.examples[_exact.OVERLAP]),
            touching_examples=tuple(self.examples[_exact.TOUCH]),
        )

    def execute(self) -> SelfIntersectionAnalysis:
        if self.mesh.face_count > self.limits.max_faces:
            return self.result(IndeterminateReason.FACE_LIMIT)
        try:
            self.search()
        except _Stop as stop:
            return self.result(stop.reason)
        return self.result(None)

    # -- candidate search ----------------------------------------------------------

    def search(self) -> None:
        points, indices, axes, limits = self.points, self.indices, self.axes, self.limits
        count = len(indices)
        x0, y0, z0, x1, y1, z1 = ([0.0] * count for _ in range(6))
        live: list[int] = []
        extent_sum: list[float] = []
        for index, (a, b, c) in enumerate(indices):
            pa, pb, pc = points[a], points[b], points[c]
            axis = _exact.projection_axis((pa, pb, pc))
            if axis is None:
                self.skipped += 1
                continue
            axes[index] = axis
            live.append(index)
            lx, ly, lz = min(pa[0], pb[0], pc[0]), min(pa[1], pb[1], pc[1]), min(pa[2], pb[2], pc[2])
            hx, hy, hz = max(pa[0], pb[0], pc[0]), max(pa[1], pb[1], pc[1]), max(pa[2], pb[2], pc[2])
            x0[index], y0[index], z0[index], x1[index], y1[index], z1[index] = lx, ly, lz, hx, hy, hz
            extent_sum.append(max(hx - lx, hy - ly, hz - lz))
        if len(live) < 2:
            return
        cell = CELL_SIZE_FACTOR * math.fsum(extent_sum) / len(live)
        ox, oy, oz = (min(values[i] for i in live) for values in (x0, y0, z0))
        if not (math.isfinite(cell) and cell > 0):
            raise _Stop(IndeterminateReason.NUMERIC_RANGE)

        floor = math.floor
        cx0, cy0, cz0, cx1, cy1, cz1 = ([0] * count for _ in range(6))
        try:
            for index in live:
                cx0[index], cy0[index], cz0[index] = floor((x0[index] - ox) / cell), floor((y0[index] - oy) / cell), floor((z0[index] - oz) / cell)
                cx1[index], cy1[index], cz1[index] = floor((x1[index] - ox) / cell), floor((y1[index] - oy) / cell), floor((z1[index] - oz) / cell)
        except (OverflowError, ValueError):
            raise _Stop(IndeterminateReason.NUMERIC_RANGE) from None

        grid: dict[tuple[int, int, int], list[int]] = {}
        large: list[int] = []
        small: list[int] = []
        entries = 0
        for index in live:
            first_x, first_y, first_z = cx0[index], cy0[index], cz0[index]
            span_x, span_y, span_z = cx1[index] - first_x + 1, cy1[index] - first_y + 1, cz1[index] - first_z + 1
            cells = span_x * span_y * span_z
            if cells > _MAX_CELLS_PER_FACE:
                large.append(index)
                continue
            small.append(index)
            entries += cells
            if entries > limits.max_grid_entries:
                self.grid_entries = entries
                raise _Stop(IndeterminateReason.MEMORY_BUDGET)
            for i in range(first_x, first_x + span_x):
                for j in range(first_y, first_y + span_y):
                    for k in range(first_z, first_z + span_z):
                        key = (i, j, k)
                        members = grid.get(key)
                        if members is None:
                            grid[key] = [index]
                        else:
                            members.append(index)
        self.grid_entries = entries

        max_boxes = limits.max_bbox_checks
        for (kx, ky, kz), members in grid.items():
            size = len(members)
            if size < 2:
                continue
            # Every pair that shares this cell is looked at once here: that is the work the budget counts.
            self.bbox_checks += size * (size - 1) // 2
            if self.bbox_checks > max_boxes:
                raise _Stop(IndeterminateReason.WORK_BUDGET)
            for position in range(size - 1):
                first = members[position]
                fx0, fy0, fz0, fx1, fy1, fz1 = x0[first], y0[first], z0[first], x1[first], y1[first], z1[first]
                flx, fly, flz = cx0[first], cy0[first], cz0[first]
                for second in members[position + 1 :]:
                    if x0[second] > fx1 or fx0 > x1[second] or y0[second] > fy1 or fy0 > y1[second] or z0[second] > fz1 or fz0 > z1[second]:
                        continue
                    # The pair is tested in the one cell that holds the low corner of its boxes' overlap.
                    slx, sly, slz = cx0[second], cy0[second], cz0[second]
                    if (flx if flx > slx else slx) != kx or (fly if fly > sly else sly) != ky or (flz if flz > slz else slz) != kz:
                        continue
                    self.test(first, second)

        # Large faces are compared with every other face. Pairs of two small faces were done above.
        for position, big in enumerate(large):
            others = large[position + 1 :] + small
            self.bbox_checks += len(others)
            if self.bbox_checks > max_boxes:
                raise _Stop(IndeterminateReason.WORK_BUDGET)
            bx0, by0, bz0, bx1, by1, bz1 = x0[big], y0[big], z0[big], x1[big], y1[big], z1[big]
            for other in others:
                if x0[other] > bx1 or bx0 > x1[other] or y0[other] > by1 or by0 > y1[other] or z0[other] > bz1 or bz0 > z1[other]:
                    continue
                self.test(big, other) if big < other else self.test(other, big)

    # -- exact test of one pair ----------------------------------------------------

    def test(self, first: int, second: int) -> None:
        self.pair_tests += 1
        if self.pair_tests > self.limits.max_pair_tests:
            raise _Stop(IndeterminateReason.WORK_BUDGET)
        points = self.points
        a, b = self.indices[first], self.indices[second]
        a0, a1, a2 = a
        b0, b1, b2 = b
        count = (a0 in b) + (a1 in b) + (a2 in b)
        if count == 0:
            triangle_a = (points[a0], points[a1], points[a2])
            triangle_b = (points[b0], points[b1], points[b2])
        elif count == 1:
            # Rotate each triangle, which keeps its winding, so that the shared vertex comes first.
            i = 0 if a0 in b else (1 if a1 in b else 2)
            j = b.index(a[i])
            triangle_a = (points[a[i]], points[a[(i + 1) % 3]], points[a[(i + 2) % 3]])
            triangle_b = (points[b[j]], points[b[(j + 1) % 3]], points[b[(j + 2) % 3]])
        elif count == 2:
            # The shared edge comes first and the remaining vertex last.
            i = 0 if a0 not in b else (1 if a1 not in b else 2)
            j = 0 if b0 not in a else (1 if b1 not in a else 2)
            triangle_a = (points[a[(i + 1) % 3]], points[a[(i + 2) % 3]], points[a[i]])
            triangle_b = (points[b[(j + 1) % 3]], points[b[(j + 2) % 3]], points[b[j]])
        else:
            triangle_a = (points[a0], points[a1], points[a2])
            triangle_b = triangle_a
        kind = _exact.classify(triangle_a, triangle_b, count, self.axes[first])  # type: ignore[arg-type]
        if kind == _exact.NONE:
            return
        self.tally[kind] += 1
        found = self.examples[kind]
        found.append((first, second))
        found.sort()
        del found[_MAX_EXAMPLES:]
