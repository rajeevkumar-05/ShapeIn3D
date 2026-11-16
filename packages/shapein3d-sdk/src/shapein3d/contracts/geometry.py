"""Geometry asset contracts: how the SDK refers to and describes stored geometry.

Geometry is content that an application stores as an asset (see
``shapein3d.contracts.assets``). These contracts name that content and
describe what it represents. They hold no vertices, faces or file bytes, no
file name, path or URL, and they store nothing: the application owns storage.

How the contracts relate
------------------------
``AssetMetadata`` (M006)
    Describes the *stored asset*: its logical asset, media type, byte size
    and content digest. It says nothing about what the bytes mean.
``GeometryMetadata``
    Describes the *geometry* that the asset holds: what kind of
    representation it is, in which unit and coordinate convention, how big it
    is and, for meshes, how many vertices and faces. It does not repeat the
    byte size, media type or digest; those stay in ``AssetMetadata`` and are
    reached through the reference.
``AssetRef`` (M006)
    Pins one revision of one asset. It is the general-purpose reference.
``GeometryRef``
    The same two identifiers, used where an asset must hold geometry. It is
    not a second identity system: ``asset_id`` is the M006 logical asset
    identity and ``revision_id`` is an ``AssetRevision.id``. It adds one
    thing, an optional revision, and converts to and from ``AssetRef``.
``AssetRevision`` (M006)
    The immutable revision a pinned reference points at.

Whether a reference names an existing asset, whether that asset really holds
geometry, and whether the metadata matches the content are not checked here.
Only the application knows what it has stored.

Coordinate convention
---------------------
Geometry described by ``GeometryMetadata`` is stored in the SDK convention
(right-handed, +X right, +Y forward, +Z up; see
``shapein3d.contracts.spatial``). ``coordinate_convention`` records this
explicitly so that a future convention is a deliberate, visible change.
Content from a format with another convention is converted by an adapter
before it is stored as SDK geometry.
"""

from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from shapein3d.contracts._base import ContractModel
from shapein3d.contracts.assets import AssetRef
from shapein3d.contracts.spatial import BoundingBox3D
from shapein3d.contracts.units import GeometryRepresentation, LengthUnit

_CONVENTION = "shapein3d_rh_z_up_v1"


class GeometryRef(ContractModel):
    """A reference to a geometry asset, optionally pinned to one revision.

    With ``revision_id`` set, the reference names exact content and is
    reproducible, exactly like ``AssetRef``. With ``revision_id`` None it names
    the logical asset and leaves the choice of revision to whoever resolves
    it, so it can mean different content at different times. Use a pinned
    reference wherever results must be reproducible or traceable; ``pinned``
    and ``to_asset_ref`` make that check explicit.

    Only identifiers are accepted. A file path, URL or bytes is rejected,
    because a path or URL names a place, which can change without the
    geometry changing.
    """

    asset_id: UUID = Field(description="Logical identity of the asset that holds the geometry (the M006 asset_id).")
    revision_id: UUID | None = Field(
        default=None,
        description=(
            "Identity of one revision of that asset (an AssetRevision id), or None to refer "
            "to the logical asset without pinning a revision."
        ),
    )

    @property
    def pinned(self) -> bool:
        """Whether the reference names one exact revision."""
        return self.revision_id is not None

    @classmethod
    def from_asset_ref(cls, ref: AssetRef) -> Self:
        """Return the pinned geometry reference for an asset reference."""
        if not isinstance(ref, AssetRef):
            raise TypeError(f"expected an AssetRef, not {type(ref).__name__}")
        return cls(asset_id=ref.asset_id, revision_id=ref.revision_id)

    def to_asset_ref(self) -> AssetRef:
        """Return the equivalent ``AssetRef``.

        Raises:
            ValueError: If the reference is not pinned, because an ``AssetRef``
                always names an exact revision.
        """
        if self.revision_id is None:
            raise ValueError("an unpinned GeometryRef has no revision, so it cannot become an AssetRef")
        return AssetRef(asset_id=self.asset_id, revision_id=self.revision_id)


class GeometryMetadata(ContractModel):
    """Storage-neutral description of the geometry held by one asset.

    ``representation`` says what kind of geometry it is. ``vertex_count`` and
    ``face_count`` describe a mesh and are allowed only for the ``mesh``
    representation, because a solid's faces are not mesh faces. ``bounds``,
    when given, must use the same unit as the metadata. All of these are
    optional descriptions that a producer fills in when it knows them; none is
    computed or checked against the content here.
    """

    geometry: GeometryRef = Field(description="The asset that holds the geometry, optionally pinned to a revision.")
    representation: GeometryRepresentation = Field(
        description="'mesh' for a polygon surface mesh, 'solid' for an exact solid (boundary representation)."
    )
    unit: LengthUnit = Field(description="Unit of the geometry's coordinates. Required: there is no default.")
    coordinate_convention: Literal["shapein3d_rh_z_up_v1"] = Field(
        description=(
            "Coordinate convention of the stored geometry. 'shapein3d_rh_z_up_v1' is the only "
            "one: right-handed, +X right, +Y forward, +Z up."
        )
    )
    bounds: BoundingBox3D | None = Field(
        default=None,
        description="Axis-aligned bounds of the geometry in 'unit', when known. Its unit must equal 'unit'.",
    )
    vertex_count: int | None = Field(
        default=None,
        strict=True,
        ge=0,
        description="Number of vertices of a mesh, when known. Only for the 'mesh' representation.",
    )
    face_count: int | None = Field(
        default=None,
        strict=True,
        ge=0,
        description="Number of faces (polygons, normally triangles) of a mesh, when known. Only for the 'mesh' representation.",
    )

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if self.bounds is not None and self.bounds.unit != self.unit:
            raise ValueError(
                f"bounds.unit ({self.bounds.unit.value}) must equal unit ({self.unit.value}); units are never converted"
            )
        counts_given = self.vertex_count is not None or self.face_count is not None
        if counts_given and self.representation != GeometryRepresentation.MESH:
            raise ValueError("vertex_count and face_count describe a mesh and are allowed only for the 'mesh' representation")
        if self.vertex_count is not None and self.face_count is not None:
            if self.face_count > 0 and self.vertex_count < 3:
                raise ValueError(f"a mesh with {self.face_count} faces needs at least 3 vertices, got {self.vertex_count}")
        if self.vertex_count == 0 and self.bounds is not None:
            raise ValueError("a mesh with no vertices has no bounds")
        return self
