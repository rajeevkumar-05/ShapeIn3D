"""Topology analysis of a mesh: how its faces connect.

``analyze_topology`` describes connectivity. It is a measurement, not a
validation: an open mesh, a mesh of several parts or a mesh with a non-manifold
edge is described, never rejected, because each can be legitimate. Use
``shapein3d.geometry.validation.validate_mesh`` for quality defects such as
zero-area or duplicate triangles.

Everything here works on vertex *indices*. The SDK does not weld vertices, so two
vertices with equal coordinates but different indices are different, and a mesh
stored as an unwelded triangle soup has every edge on the boundary. Weld
coincident vertices first (an explicit kernel operation) if that is not what you
want.

Definitions
-----------
Edge
    An unordered pair of vertex indices that two corners of one triangle share.
    Each triangle has three.
Boundary edge
    An edge used by exactly one face. A mesh with none has no holes or open rims.
Non-manifold edge
    An edge used by three or more faces. Two faces can share an edge in a
    consistent surface; three or more cannot.
Inconsistently oriented edge
    An edge used by exactly two faces that both traverse it in the same
    direction. In a consistently wound surface neighbouring faces traverse their
    shared edge in opposite directions. It means one of the two faces has the
    wrong winding relative to the other (see ``Mesh3D`` for the winding rule).
    Edges used by three or more faces are not judged.
Component
    A set of faces connected through shared vertices. Faces that touch only at a
    vertex are in the same component. Vertices that no face uses are not part of
    any component.
Closed
    There is at least one face and no boundary edge.
Watertight
    There is at least one face, no boundary edge and no non-manifold edge: every
    edge is shared by exactly two faces.

What is *not* detected
----------------------
A vertex shared by two otherwise separate fans of faces (a non-manifold vertex,
like two cones touching at their tips) has only manifold edges, so it is not
reported, and the two cones are one component. Self-intersection is not
detected either. ``shapein3d.geometry.integrity.non_manifold_vertices`` finds such a
vertex, and ``analyze_self_intersections`` finds triangles that cross. Watertight here is an edge-count property, not a guarantee that
the mesh bounds a valid solid. Orientation consistency says nothing about
whether the normals point outward: a consistently wound mesh can be inside out,
which shows as a negative signed volume.

Cost: linear in the number of faces, with dictionaries of edges.
"""

from pydantic import Field

from shapein3d.contracts import ContractModel
from shapein3d.geometry.mesh import Mesh3D


class MeshTopology(ContractModel):
    """Counts that describe how the faces of a mesh connect. See the module documentation."""

    face_count: int = Field(strict=True, ge=0, description="Number of faces.")
    edge_count: int = Field(strict=True, ge=0, description="Number of distinct edges.")
    boundary_edge_count: int = Field(strict=True, ge=0, description="Edges used by exactly one face.")
    non_manifold_edge_count: int = Field(strict=True, ge=0, description="Edges used by three or more faces.")
    inconsistent_edge_count: int = Field(
        strict=True,
        ge=0,
        description="Edges used by exactly two faces that traverse them in the same direction.",
    )
    component_count: int = Field(
        strict=True, ge=0, description="Number of vertex-connected sets of faces. Zero when there are no faces."
    )

    @property
    def is_closed(self) -> bool:
        """Whether there is at least one face and no boundary edge."""
        return self.face_count > 0 and self.boundary_edge_count == 0

    @property
    def is_edge_manifold(self) -> bool:
        """Whether no edge is used by three or more faces."""
        return self.non_manifold_edge_count == 0

    @property
    def is_watertight(self) -> bool:
        """Whether every edge is shared by exactly two faces, and there is at least one face."""
        return self.is_closed and self.is_edge_manifold

    @property
    def is_consistently_oriented(self) -> bool:
        """Whether no edge shared by two faces is traversed in the same direction by both."""
        return self.inconsistent_edge_count == 0


def analyze_topology(mesh: Mesh3D) -> MeshTopology:
    """Describe how the faces of ``mesh`` connect. The mesh is not changed.

    Raises:
        TypeError: If ``mesh`` is not a ``Mesh3D``.
    """
    if not isinstance(mesh, Mesh3D):
        raise TypeError(f"mesh must be a Mesh3D, not {type(mesh).__name__}")

    # For each undirected edge: how many faces use it, and in which directions.
    uses: dict[tuple[int, int], list[int]] = {}
    parent: dict[int, int] = {}

    def find(item: int) -> int:
        root = item
        while parent[root] != root:
            root = parent[root]
        while parent[item] != root:
            parent[item], item = root, parent[item]
        return root

    for face in mesh.faces:
        corners = face.indices
        for corner in corners:
            parent.setdefault(corner, corner)
        for k in range(3):
            start, end = corners[k], corners[(k + 1) % 3]
            edge = (start, end) if start < end else (end, start)
            direction = 1 if start < end else -1
            uses.setdefault(edge, []).append(direction)
        root_a, root_b, root_c = (find(c) for c in corners)
        parent[root_b] = root_a
        parent[find(root_c)] = find(root_a)

    boundary = sum(1 for d in uses.values() if len(d) == 1)
    non_manifold = sum(1 for d in uses.values() if len(d) >= 3)
    inconsistent = sum(1 for d in uses.values() if len(d) == 2 and d[0] == d[1])
    components = len({find(v) for v in parent})
    return MeshTopology(
        face_count=mesh.face_count,
        edge_count=len(uses),
        boundary_edge_count=boundary,
        non_manifold_edge_count=non_manifold,
        inconsistent_edge_count=inconsistent,
        component_count=components,
    )
