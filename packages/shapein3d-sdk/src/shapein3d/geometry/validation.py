"""Deeper validation of a mesh, reported and never repaired.

``Mesh3D`` already refuses meshes that are structurally meaningless (see
``shapein3d.geometry.mesh``). This module looks for problems in meshes that are
structurally valid. It is optional: call ``validate_mesh`` when you want to know.

Structural validation and topology analysis are different things
----------------------------------------------------------------
- **Structural validation** (``Mesh3D`` construction) decides whether the data is
  a mesh at all: finite coordinates, valid indices, a unit and a convention.
- **Quality validation** (``validate_mesh``, here) looks for defects that most
  consumers would want to know about: an empty mesh, vertices no face uses,
  triangles with zero area, duplicate faces.
- **Topology analysis** (``shapein3d.geometry.topology.analyze_topology``)
  describes how faces connect: boundary edges, non-manifold edges, components,
  whether the mesh is watertight. A mesh that is open or has several parts is
  not defective by itself, so topology is a description and not a list of issues.

The checks never modify, reorder or drop anything, and they do not fail on an open
mesh.

Quality checks
--------------
``empty_mesh``
    There are no vertices.
``unreferenced_vertex``
    A vertex is used by no face. Reported as vertex indices.
``degenerate_triangle``
    A triangle has exactly zero area: its three points are collinear or
    coincide. The test is exact (it uses exact arithmetic on the stored floats),
    so it needs no tolerance. A sliver with a tiny but nonzero area is **not**
    reported; judging nearly degenerate triangles depends on the application. For an
    explicit, scale-independent test use ``TolerancePolicy.thin_triangle_ratio`` with
    ``shapein3d.geometry.integrity.analyze_integrity``. Reported as face indices.
``duplicate_face``
    A face has the same three vertex indices, in the same cyclic order, as an
    earlier face. A rotation of the indices, such as ``(1, 2, 0)`` for
    ``(0, 1, 2)``, is the same face. Reported as the indices of the later faces.
``reversed_duplicate_face``
    A face uses the same three vertex indices as an earlier face in the opposite
    order. Repeated and reversed faces are both treated as duplicates, with
    separate codes because a reversed pair makes a zero-thickness double wall and
    is usually a different mistake. Reported as the indices of the later faces.

Duplicates are found by vertex *index*. Two faces with identical coordinates but
different indices are not duplicates here, because the SDK does not weld vertices.

Each issue carries the number of affected items and up to ten example indices, so
a report stays small however large the mesh is.

Cost: the checks are linear in the number of faces, except that the exact test
runs only for triangles whose floating point area is too small to be sure.

Metadata consistency
--------------------
``validate_against_metadata`` compares a mesh with a ``GeometryMetadata`` that is
supposed to describe it and reports disagreements with the codes
``representation_mismatch``, ``unit_mismatch``, ``bounds_mismatch`` and
``count_mismatch``. Bounds are compared exactly, because the mesh's own bounds
are exact minima and maxima. A metadata field that is ``None`` is not compared.
"""

import math
from enum import StrEnum
from fractions import Fraction

from pydantic import Field

from shapein3d.contracts import ContractModel, GeometryMetadata, GeometryRepresentation, Vector3D
from shapein3d.geometry.mesh import Mesh3D

_MAX_EXAMPLES = 10
_FLOAT_MARGIN = 1e-9


class MeshIssueCode(StrEnum):
    """Which problem an issue reports. The values are stable identifiers."""

    EMPTY_MESH = "empty_mesh"
    UNREFERENCED_VERTEX = "unreferenced_vertex"
    DEGENERATE_TRIANGLE = "degenerate_triangle"
    DUPLICATE_FACE = "duplicate_face"
    REVERSED_DUPLICATE_FACE = "reversed_duplicate_face"
    REPRESENTATION_MISMATCH = "representation_mismatch"
    UNIT_MISMATCH = "unit_mismatch"
    BOUNDS_MISMATCH = "bounds_mismatch"
    COUNT_MISMATCH = "count_mismatch"


class MeshIssue(ContractModel):
    """One kind of problem found in a mesh, with how many items it affects."""

    code: MeshIssueCode = Field(description="Which problem this is.")
    count: int = Field(strict=True, ge=1, description="How many items (faces or vertices) are affected.")
    examples: tuple[int, ...] = Field(
        default=(),
        description=(
            "Up to ten indices of affected items, in increasing order: face indices for triangle and duplicate "
            "issues, vertex indices for 'unreferenced_vertex'. Empty for issues that are not about indexed items."
        ),
    )


class MeshValidationReport(ContractModel):
    """The result of a validation: the issues found, in a fixed order. No issues means none found."""

    issues: tuple[MeshIssue, ...] = Field(default=(), description="The problems found. Empty when there are none.")

    @property
    def ok(self) -> bool:
        """Whether no issue was found."""
        return not self.issues

    def has(self, code: MeshIssueCode) -> bool:
        """Whether an issue with this code was found."""
        return any(issue.code == code for issue in self.issues)

    def get(self, code: MeshIssueCode) -> MeshIssue | None:
        """Return the issue with this code, or None."""
        return next((issue for issue in self.issues if issue.code == code), None)


def _issue(code: MeshIssueCode, indices: list[int]) -> MeshIssue:
    return MeshIssue(code=code, count=len(indices), examples=tuple(indices[:_MAX_EXAMPLES]))


def _is_degenerate(a: Vector3D, b: Vector3D, c: Vector3D) -> bool:
    """Whether the triangle has exactly zero area."""
    e1 = (b.x - a.x, b.y - a.y, b.z - a.z)
    e2 = (c.x - a.x, c.y - a.y, c.z - a.z)
    cross = (
        e1[1] * e2[2] - e1[2] * e2[1],
        e1[2] * e2[0] - e1[0] * e2[2],
        e1[0] * e2[1] - e1[1] * e2[0],
    )
    scale = max(abs(v) for v in e1) * max(abs(v) for v in e2)
    biggest = max(abs(v) for v in cross)
    if math.isfinite(scale) and math.isfinite(biggest) and biggest > _FLOAT_MARGIN * scale:
        return False  # clearly nonzero: the rounding error is far smaller than the margin
    ax, ay, az = Fraction(a.x), Fraction(a.y), Fraction(a.z)
    u = (Fraction(b.x) - ax, Fraction(b.y) - ay, Fraction(b.z) - az)
    w = (Fraction(c.x) - ax, Fraction(c.y) - ay, Fraction(c.z) - az)
    return (
        u[1] * w[2] - u[2] * w[1] == 0
        and u[2] * w[0] - u[0] * w[2] == 0
        and u[0] * w[1] - u[1] * w[0] == 0
    )


def _canonical_cycle(indices: tuple[int, int, int]) -> tuple[int, int, int]:
    """Rotate the indices so the smallest comes first, keeping the cyclic order."""
    start = indices.index(min(indices))
    return (indices[start], indices[(start + 1) % 3], indices[(start + 2) % 3])


def validate_mesh(mesh: Mesh3D) -> MeshValidationReport:
    """Report quality problems in ``mesh``. See the module documentation.

    The mesh is not changed. The report lists only the problems found, in the
    fixed order of ``MeshIssueCode``.

    Raises:
        TypeError: If ``mesh`` is not a ``Mesh3D``.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    issues: list[MeshIssue] = []
    if mesh.is_empty:
        issues.append(MeshIssue(code=MeshIssueCode.EMPTY_MESH, count=1))

    used = {index for face in mesh.faces for index in face.indices}
    unused = [i for i in range(mesh.vertex_count) if i not in used]
    if unused:
        issues.append(_issue(MeshIssueCode.UNREFERENCED_VERTEX, unused))

    degenerate = [
        position
        for position, face in enumerate(mesh.faces)
        if _is_degenerate(mesh.vertices[face.v0], mesh.vertices[face.v1], mesh.vertices[face.v2])
    ]
    if degenerate:
        issues.append(_issue(MeshIssueCode.DEGENERATE_TRIANGLE, degenerate))

    # The first face with a given vertex set is the original; later ones are duplicates.
    repeated: list[int] = []
    reversed_: list[int] = []
    originals: dict[tuple[int, ...], tuple[int, int, int]] = {}
    for position, face in enumerate(mesh.faces):
        key = tuple(sorted(face.indices))
        cycle = _canonical_cycle(face.indices)
        if key not in originals:
            originals[key] = cycle
        elif originals[key] == cycle:
            repeated.append(position)
        else:
            reversed_.append(position)
    if repeated:
        issues.append(_issue(MeshIssueCode.DUPLICATE_FACE, repeated))
    if reversed_:
        issues.append(_issue(MeshIssueCode.REVERSED_DUPLICATE_FACE, reversed_))
    return MeshValidationReport(issues=tuple(issues))


def validate_against_metadata(mesh: Mesh3D, metadata: GeometryMetadata) -> MeshValidationReport:
    """Report where ``metadata`` does not describe ``mesh``.

    Checked: the representation must be ``mesh``; the units must be equal (never
    converted); ``bounds``, when given, must equal the mesh's own bounds exactly
    (and a mesh with no vertices has none); ``vertex_count`` and ``face_count``,
    when given, must equal the mesh's. The coordinate convention cannot differ,
    because both contracts accept only one value. The reference is not checked.

    Raises:
        TypeError: If the arguments have the wrong types.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")
    if not isinstance(metadata, GeometryMetadata):
        raise TypeError(f"metadata must be a GeometryMetadata, not {type(metadata).__name__}")
    issues: list[MeshIssue] = []
    if metadata.representation != GeometryRepresentation.MESH:
        issues.append(MeshIssue(code=MeshIssueCode.REPRESENTATION_MISMATCH, count=1))
    if metadata.unit != mesh.unit:
        issues.append(MeshIssue(code=MeshIssueCode.UNIT_MISMATCH, count=1))
    if metadata.bounds is not None and metadata.bounds != mesh.bounds:
        issues.append(MeshIssue(code=MeshIssueCode.BOUNDS_MISMATCH, count=1))
    mismatched = [
        name
        for name, declared, actual in (
            ("vertex_count", metadata.vertex_count, mesh.vertex_count),
            ("face_count", metadata.face_count, mesh.face_count),
        )
        if declared is not None and declared != actual
    ]
    if mismatched:
        issues.append(MeshIssue(code=MeshIssueCode.COUNT_MISMATCH, count=len(mismatched)))
    return MeshValidationReport(issues=tuple(issues))
