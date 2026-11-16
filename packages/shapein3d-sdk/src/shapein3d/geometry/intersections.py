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
Testing every pair would cost time quadratic in the number of faces. Faces are put in a
uniform grid whose cell size is the mean size of a face's bounding box, and only faces that
share a cell, and whose bounding boxes overlap, are tested exactly. Each pair is tested once.
A face that would cover more than 64 cells is kept aside and compared against every other
face instead. Typical meshes cost close to linear time; a mesh whose triangles are all huge
and overlapping costs close to quadratic time, which the limits cut off.

Limits and the ``indeterminate`` result
---------------------------------------
``IntegrityLimits`` bound the work deterministically (counts, never clock time, so a result
does not depend on the machine). When a limit is reached, the analysis stops and returns
``status=indeterminate`` with the reason. The counts it holds are then lower bounds, not
totals. ``is_verified_crossing_free`` is true only for a complete analysis that found nothing.

Cost: measured in CPython 3.12 on a laptop, a candidate pair takes about 15 to 40
microseconds when the faces are adjacent and coplanar or well separated, and about 150
microseconds when they cross (the classification of a crossing needs rational arithmetic).
A closed sphere of 20,000 faces is analysed in about 2 seconds and a flat sheet of 50,000
faces in about 14 seconds. The default limits (100,000 faces, 500,000 candidate pairs) keep
an analysis to roughly a minute in the worst case; lower them for interactive use. This is
pure Python on purpose, so it needs no optional library.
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


class _Run:
    def __init__(self, mesh: Mesh3D, limits: IntegrityLimits) -> None:
        self.mesh = mesh
        self.limits = limits
        self.points = [(v.x, v.y, v.z) for v in mesh.vertices]
        self.indices = [face.indices for face in mesh.faces]
        self.tally = {_exact.TOUCH: 0, _exact.OVERLAP: 0, _exact.CROSS: 0}
        self.examples: dict[int, list[tuple[int, int]]] = {_exact.TOUCH: [], _exact.OVERLAP: [], _exact.CROSS: []}
        self.pair_tests = 0
        self.bbox_checks = 0
        self.skipped = 0
        self.lows: dict[int, tuple[float, float, float]] = {}
        self.highs: dict[int, tuple[float, float, float]] = {}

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
        for index, corners in enumerate(self.indices):
            triangle = tuple(self.points[k] for k in corners)
            if _exact.projection_axis(triangle) is None:  # type: ignore[arg-type]
                self.skipped += 1
                continue
            self.lows[index] = tuple(min(p[k] for p in triangle) for k in range(3))  # type: ignore[assignment]
            self.highs[index] = tuple(max(p[k] for p in triangle) for k in range(3))  # type: ignore[assignment]
        if len(self.lows) < 2:
            return
        extents = [max(self.highs[i][k] - self.lows[i][k] for k in range(3)) for i in self.lows]
        cell = math.fsum(extents) / len(extents)
        origin = tuple(min(self.lows[i][k] for i in self.lows) for k in range(3))
        if not (math.isfinite(cell) and cell > 0):
            raise _Stop(IndeterminateReason.NUMERIC_RANGE)

        def cell_of(point: tuple[float, float, float]) -> tuple[int, int, int]:
            try:
                return tuple(math.floor((point[k] - origin[k]) / cell) for k in range(3))  # type: ignore[return-value]
            except (OverflowError, ValueError):
                raise _Stop(IndeterminateReason.NUMERIC_RANGE) from None

        grid: dict[tuple[int, int, int], list[int]] = {}
        large: list[int] = []
        entries = 0
        for index in self.lows:
            first, last = cell_of(self.lows[index]), cell_of(self.highs[index])
            count = math.prod(last[k] - first[k] + 1 for k in range(3))
            if count > _MAX_CELLS_PER_FACE:
                large.append(index)
                continue
            entries += count
            if entries > self.limits.max_grid_entries:
                raise _Stop(IndeterminateReason.MEMORY_BUDGET)
            for i in range(first[0], last[0] + 1):
                for j in range(first[1], last[1] + 1):
                    for k in range(first[2], last[2] + 1):
                        grid.setdefault((i, j, k), []).append(index)

        for key, members in grid.items():
            for position, first_face in enumerate(members):
                for second_face in members[position + 1 :]:
                    if self.boxes_overlap(first_face, second_face) and self.owns(key, first_face, second_face, cell_of):
                        self.test(first_face, second_face)
        # Large faces are compared with every other face. Pairs of two small faces were done above.
        small = sorted({index for members in grid.values() for index in members})
        for position, big in enumerate(large):
            for other in large[position + 1 :]:
                if self.boxes_overlap(big, other):
                    self.test(min(big, other), max(big, other))
            for other in small:
                if self.boxes_overlap(big, other):
                    self.test(min(big, other), max(big, other))

    def boxes_overlap(self, first: int, second: int) -> bool:
        self.bbox_checks += 1
        if self.bbox_checks > self.limits.max_bbox_checks:
            raise _Stop(IndeterminateReason.WORK_BUDGET)
        lo1, hi1, lo2, hi2 = self.lows[first], self.highs[first], self.lows[second], self.highs[second]
        return (
            lo1[0] <= hi2[0] and lo2[0] <= hi1[0]
            and lo1[1] <= hi2[1] and lo2[1] <= hi1[1]
            and lo1[2] <= hi2[2] and lo2[2] <= hi1[2]
        )

    def owns(self, key: tuple[int, int, int], first: int, second: int, cell_of) -> bool:  # type: ignore[no-untyped-def]
        """Whether this cell is the one that tests the pair: the cell holding the low corner of the boxes' overlap."""
        lo1, lo2 = self.lows[first], self.lows[second]
        corner = (max(lo1[0], lo2[0]), max(lo1[1], lo2[1]), max(lo1[2], lo2[2]))
        return cell_of(corner) == key

    # -- exact test of one pair ----------------------------------------------------

    def test(self, first: int, second: int) -> None:
        self.pair_tests += 1
        if self.pair_tests > self.limits.max_pair_tests:
            raise _Stop(IndeterminateReason.WORK_BUDGET)
        a, b = self.indices[first], self.indices[second]
        shared = [v for v in a if v in b]
        rest_a = [v for v in a if v not in shared]
        rest_b = [v for v in b if v not in shared]
        triangle_a = tuple(self.points[v] for v in shared + rest_a)
        triangle_b = tuple(self.points[v] for v in shared + rest_b)
        kind = _exact.classify(triangle_a, triangle_b, len(shared))  # type: ignore[arg-type]
        if kind == _exact.NONE:
            return
        self.tally[kind] += 1
        found = self.examples[kind]
        found.append((first, second))
        found.sort()
        del found[_MAX_EXAMPLES:]
