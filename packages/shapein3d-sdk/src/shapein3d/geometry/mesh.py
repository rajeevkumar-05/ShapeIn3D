"""The SDK's in-memory triangle mesh.

``Mesh3D`` is an immutable value: a tuple of vertices, a tuple of triangle faces,
an explicit length unit and an explicit coordinate convention. It is plain Python
data. It does not use NumPy, and it knows nothing about any geometry library.
Kernels and adapters convert to and from their own types at their boundary.

Coordinates and units
---------------------
Vertices are ``Vector3D`` points in the SDK frame (right-handed, +X right,
+Y forward, +Z up; see ``shapein3d.contracts.spatial``). ``MeshVertex`` is
another name for ``Vector3D``: a vertex is a point, and the SDK does not keep a
second point type. The mesh holds numbers in ``unit``, which is required and has
no default, so a missing unit is an error and is never silently millimetres.
Nothing converts between units. ``coordinate_convention`` is required too, and
``shapein3d_rh_z_up_v1`` is the only value; it is the identifier that
``GeometryMetadata`` uses, so a mesh and its metadata always agree on it.

Faces, indexing and winding
---------------------------
Indexing is zero-based: a face names vertices by their position in
``vertices``. A ``TriangleFace`` holds three distinct, non-negative integer
indices. The order of the three indices is the **winding**: seen from outside
the surface, the vertices ``v0, v1, v2`` run **counterclockwise**, so the face
normal ``(p1 - p0) x (p2 - p0)`` (a right-handed cross product) points out of
the solid. A closed mesh with this winding has a positive signed volume.
Reversing two indices flips the face. A mirroring transform (negative
determinant) reverses handedness, so a kernel that applies one must also flip
every face to keep the normals pointing outward.

What is checked at construction
-------------------------------
Only structural rules, because they are cheap and a mesh that breaks them has no
meaning:

- every coordinate is a finite strict float (``Vector3D`` already guarantees it),
- every face has three distinct non-negative integer indices (booleans rejected),
- every index is smaller than the number of vertices,
- ``unit`` and ``coordinate_convention`` are present and valid.

Everything else is *not* a construction error, because real meshes break these
rules and a caller may want to look at them: an open mesh, a mesh with
non-manifold edges, a triangle with zero area, duplicate faces, unused
vertices, or no faces at all. ``shapein3d.geometry.validation.validate_mesh``
reports the first group of problems and ``shapein3d.geometry.topology.analyze_topology``
describes the connectivity. Neither one repairs or changes anything.

Empty meshes
------------
A mesh with no vertices and no faces is valid. It is what a Boolean intersection
of disjoint solids can legitimately produce. ``validate_mesh`` reports it as
``empty_mesh`` so that a caller who does not expect one can notice. A mesh can
also have vertices and no faces (a single vertex is valid).

Bounds
------
The mesh stores no bounding box, so the box cannot disagree with the vertices.
``bounds`` computes it from the vertices each time (exact, because it only takes
minima and maxima) and is ``None`` for a mesh with no vertices.
``to_geometry_metadata`` fills ``GeometryMetadata.bounds`` from it.
``shapein3d.geometry.validation.validate_against_metadata`` checks metadata that
came from somewhere else.

Hashing and cost
----------------
A mesh is hashable and compares by value. Both read every vertex and face, so
they cost time proportional to the mesh size. Serialization is deterministic:
fields in declaration order, vertices and faces in their stored order.

Relation to assets
------------------
A ``Mesh3D`` is data, not an asset. An application that stores a mesh stores
bytes under an asset (``AssetMetadata``, ``AssetRevision``) and refers to it with
a ``GeometryRef``. ``to_geometry_metadata`` describes the mesh for that
reference. No identity, path, URL or revision is part of the mesh, and nothing
here creates a revision.
"""

from typing import Final, Literal, Self

from pydantic import Field, model_validator

from shapein3d.contracts import (
    BoundingBox3D,
    ContractModel,
    GeometryMetadata,
    GeometryRef,
    GeometryRepresentation,
    LengthUnit,
    Vector3D,
)

COORDINATE_CONVENTION: Final = "shapein3d_rh_z_up_v1"
"""The only coordinate convention identifier, the same as ``GeometryMetadata`` uses."""

MeshVertex = Vector3D
"""A mesh vertex is a point in the SDK frame, so it is a ``Vector3D``."""


class TriangleFace(ContractModel):
    """One triangle, as three indices into a mesh's vertices.

    The order is the winding: counterclockwise seen from outside (see the module
    documentation). The three indices must be distinct, so an index-degenerate
    triangle cannot exist. Whether the indices are in range depends on the mesh
    and is checked by ``Mesh3D``. A triangle whose vertices lie on one line is
    allowed here and is reported by ``validate_mesh``.
    """

    v0: int = Field(strict=True, ge=0, description="Index of the first vertex (zero-based).")
    v1: int = Field(strict=True, ge=0, description="Index of the second vertex (zero-based).")
    v2: int = Field(strict=True, ge=0, description="Index of the third vertex (zero-based).")

    @model_validator(mode="after")
    def _require_distinct_indices(self) -> Self:
        if len({self.v0, self.v1, self.v2}) != 3:
            raise ValueError(f"a triangle needs three distinct vertex indices, got ({self.v0}, {self.v1}, {self.v2})")
        return self

    @property
    def indices(self) -> tuple[int, int, int]:
        """The three vertex indices in winding order."""
        return (self.v0, self.v1, self.v2)

    def flipped(self) -> "TriangleFace":
        """Return the same triangle with the opposite winding (``v1`` and ``v2`` swapped)."""
        return TriangleFace(v0=self.v0, v1=self.v2, v2=self.v1)


class Mesh3D(ContractModel):
    """An immutable triangle mesh. See the module documentation for every rule."""

    vertices: tuple[Vector3D, ...] = Field(
        description="Vertex positions in 'unit', in the SDK frame. May be empty. Faces refer to them by zero-based index."
    )
    faces: tuple[TriangleFace, ...] = Field(
        default=(),
        description=(
            "Triangles as three vertex indices each, counterclockwise seen from outside. "
            "May be empty. Every index must be smaller than the number of vertices."
        ),
    )
    unit: LengthUnit = Field(description="Unit of the vertex coordinates. Required: there is no default.")
    coordinate_convention: Literal["shapein3d_rh_z_up_v1"] = Field(
        description=(
            "Coordinate convention of the vertices. 'shapein3d_rh_z_up_v1' is the only one: "
            "right-handed, +X right, +Y forward, +Z up."
        )
    )

    @model_validator(mode="after")
    def _require_valid_indices(self) -> Self:
        count = len(self.vertices)
        for position, face in enumerate(self.faces):
            for index in face.indices:
                if index >= count:
                    raise ValueError(
                        f"faces[{position}] refers to vertex {index}, but the mesh has {count} vertices"
                    )
        return self

    @property
    def vertex_count(self) -> int:
        """The number of vertices."""
        return len(self.vertices)

    @property
    def face_count(self) -> int:
        """The number of triangles."""
        return len(self.faces)

    @property
    def is_empty(self) -> bool:
        """Whether the mesh has no vertices (and therefore no faces)."""
        return not self.vertices

    @property
    def bounds(self) -> BoundingBox3D | None:
        """The axis-aligned bounds of the vertices in 'unit', or None if there are none.

        Computed on every call from the vertices, so it is always consistent with
        them. It includes vertices that no face uses.
        """
        if not self.vertices:
            return None
        xs = [v.x for v in self.vertices]
        ys = [v.y for v in self.vertices]
        zs = [v.z for v in self.vertices]
        return BoundingBox3D(
            min_corner=Vector3D(x=min(xs), y=min(ys), z=min(zs)),
            max_corner=Vector3D(x=max(xs), y=max(ys), z=max(zs)),
            unit=self.unit,
        )

    def to_geometry_metadata(self, geometry: GeometryRef) -> GeometryMetadata:
        """Describe this mesh as the geometry held by the asset that ``geometry`` refers to.

        The metadata has the ``mesh`` representation, this mesh's unit and
        convention, its derived bounds (None when empty) and its counts. The
        reference is used as given; nothing checks that it names an existing
        asset, and nothing is stored.
        """
        if not isinstance(geometry, GeometryRef):
            raise TypeError(f"geometry must be a GeometryRef, not {type(geometry).__name__}")
        return GeometryMetadata(
            geometry=geometry,
            representation=GeometryRepresentation.MESH,
            unit=self.unit,
            coordinate_convention=self.coordinate_convention,
            bounds=self.bounds,
            vertex_count=self.vertex_count,
            face_count=self.face_count,
        )
