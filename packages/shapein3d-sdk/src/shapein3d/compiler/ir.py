"""The geometry intermediate representation (IR), version 1: geometry described as typed data.

A ``GeometryDocument`` is a set of named nodes and a selection of outputs. Each node is one
operation with typed parameters; operations that consume geometry name their inputs by node id.
The IR is data only: it holds no code, no expressions and no engine objects, and nothing in it is
evaluated, imported or executed. Building a document does not build geometry.

Well-formed and valid
---------------------
Constructing a document checks that it is *well-formed*: every node and parameter has the right
type and range on its own. Whether it is *valid* as a graph (every reference resolves, ids are
unique, there is no cycle, the inputs of each node are compatible) is decided by
``compile_geometry``, which reports every problem as a structured diagnostic. This is the same
split as ``Mesh3D`` and ``validate_mesh``.

Conventions
-----------
- **Coordinates.** ``coordinate_convention`` is ``shapein3d_rh_z_up_v1``, the only convention:
  right-handed, +X right, +Y forward, +Z up (see ``shapein3d.contracts.spatial``).
- **Units.** ``unit`` is the length unit of every length in the document: primitive dimensions,
  translations and referenced geometry. It defaults to millimetres and is always serialized, so a
  stored document states its unit. Nothing is converted: a geometry reference in another unit is
  an error, never a silent conversion.
- **Angles.** Radians. A positive angle turns counterclockwise looking at the origin from the
  positive end of the axis (right-hand rule).
- **Numbers.** Finite strict floats; NaN, infinity, booleans and numeric strings are rejected.

Node identifiers
----------------
1 to 64 characters: a letter, then letters, digits, ``_``, ``.`` or ``-``. Ids are explicit,
stable identity: they appear in the plan and contribute to its digest, so renaming a node changes
the digest. Inputs refer to nodes by id, never by position.

Operations (``op``)
-------------------
``box``
    An axis-aligned box ``size_x`` by ``size_y`` by ``size_z``, centred on the origin: it spans
    ``[-size_x / 2, size_x / 2]`` on X, and likewise on Y and Z.
``sphere``
    A sphere of ``radius`` centred on the origin.
``cylinder``
    A circular cylinder of ``radius`` whose axis is the Z axis, centred on the origin: it spans
    ``[-height / 2, height / 2]`` on Z.
``cone``
    A right circular cone of base ``radius`` along the Z axis, centred on the origin: the base circle
    is at ``z = -height / 2`` and the apex at ``z = height / 2``.
``tube``
    A hollow circular cylinder along the Z axis, centred on the origin, with ``outer_radius``, an
    ``inner_radius`` (the through hole, less than ``outer_radius``) and ``height``.
``geometry_ref``
    Existing geometry held by an asset (``GeometryRef``), with its ``representation`` and ``unit``
    declared. The compiler does not load it; the declaration is what it type-checks.
``translate``
    Moves ``input`` by ``offset``, in the document's unit.
``rotate``
    Rotates ``input`` by ``angle`` radians about ``axis`` through the origin. The axis must not be the
    zero vector; it need not be a unit vector.
``scale``
    Scales ``input`` about the origin by ``factor_x``, ``factor_y`` and ``factor_z``. A zero factor is
    rejected (it would flatten the geometry and is not invertible). A negative factor mirrors that
    axis, which the compiler accepts and reports as a ``mirroring_transform`` warning.
``boolean``
    ``union``, ``difference`` or ``intersection`` of two or more ``inputs``. A difference is the
    first input minus all the others. The order of inputs is kept as written.
``place``
    Moves ``input`` so that its axis-aligned bounds stand in the relation ``axes`` describes to the
    bounds of ``reference``, both as executed at this point (after every transform before it). Only
    ``input`` moves, and only along the axes that have a rule. See ``PlaceNode``. The relation is
    between bounding boxes: it is not surface contact or collision detection.

Every node may carry an ``annotation`` (a label and a source note) for people and tools. It never
affects the plan's digest.

Outputs
-------
``outputs`` names the results the document produces: at least one, each with a unique ``name`` and
the ``node`` it selects, and optionally the ``representation`` the caller expects. Only nodes that
some output depends on are compiled; others are reported as unused.

Versioning
----------
``ir_version`` is required and must be ``1``. There is no default, so a document never claims a
version it was not written for, and the compiler rejects any other value with
``unsupported_version`` instead of reinterpreting it. A change to the meaning of a field gets a new
version.
"""

from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, field_validator, model_validator

from shapein3d.contracts import ContractModel, GeometryRef, GeometryRepresentation, LengthUnit, Vector3D

IR_VERSION = 1
"""The IR version this SDK reads and writes."""

SUPPORTED_IR_VERSIONS = frozenset({1})
"""Every IR version the compiler accepts."""

COORDINATE_CONVENTION = "shapein3d_rh_z_up_v1"
"""The only coordinate convention, the same identifier as ``Mesh3D`` and ``GeometryMetadata`` use."""

NODE_ID_PATTERN = r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$"

NodeId = Annotated[str, StringConstraints(strict=True, pattern=NODE_ID_PATTERN)]
"""A node identifier. See the module documentation."""

_Positive = Annotated[float, Field(strict=True, gt=0)]
_Finite = Annotated[float, Field(strict=True)]
_Text = Annotated[str, StringConstraints(strict=True, max_length=200)]


def reject_bool_version(value: object) -> object:
    """A version is exactly an integer: ``True == 1`` and ``1.0 == 1`` in Python, but neither is a version."""
    if type(value) is not int:
        raise ValueError("a version must be an integer")
    return value


def _zero_is_positive(value: float) -> float:
    return value + 0.0  # turns -0.0 into 0.0, so equal values serialize identically


class SourceAnnotation(ContractModel):
    """Free text for people and tools. It never affects compilation or the plan's digest."""

    label: _Text | None = Field(default=None, description="A short human-readable name.")
    source: _Text | None = Field(default=None, description="Where the node came from, for example a design step.")


class _Node(ContractModel):
    id: NodeId = Field(description="Unique identifier of the node in its document.")
    annotation: SourceAnnotation | None = Field(default=None, description="Optional notes. Not part of the digest.")


class BoxNode(_Node):
    """An axis-aligned box centred on the origin."""

    op: Literal["box"] = "box"
    size_x: _Positive = Field(description="Extent along X, in the document's unit. Positive.")
    size_y: _Positive = Field(description="Extent along Y, in the document's unit. Positive.")
    size_z: _Positive = Field(description="Extent along Z, in the document's unit. Positive.")


class SphereNode(_Node):
    """A sphere centred on the origin."""

    op: Literal["sphere"] = "sphere"
    radius: _Positive = Field(description="Radius, in the document's unit. Positive.")


class CylinderNode(_Node):
    """A circular cylinder along Z, centred on the origin."""

    op: Literal["cylinder"] = "cylinder"
    radius: _Positive = Field(description="Radius, in the document's unit. Positive.")
    height: _Positive = Field(description="Length along Z, in the document's unit. Positive.")


class ConeNode(_Node):
    """A right circular cone along Z, centred on the origin: base at ``-height/2``, apex at ``+height/2``."""

    op: Literal["cone"] = "cone"
    radius: _Positive = Field(description="Radius of the base, in the document's unit. Positive.")
    height: _Positive = Field(description="Length along Z from the base to the apex, in the document's unit. Positive.")


class TubeNode(_Node):
    """A hollow circular cylinder (tube) along Z, centred on the origin."""

    op: Literal["tube"] = "tube"
    outer_radius: _Positive = Field(description="Outer radius, in the document's unit. Positive.")
    inner_radius: _Positive = Field(description="Radius of the through hole, in the document's unit. Positive and less than outer_radius.")
    height: _Positive = Field(description="Length along Z, in the document's unit. Positive.")

    @model_validator(mode="after")
    def _hole_fits(self) -> Self:
        if not self.inner_radius < self.outer_radius:
            raise ValueError("inner_radius must be less than outer_radius")
        return self


class GeometryRefNode(_Node):
    """Existing geometry held by an asset, with its declared representation and unit."""

    op: Literal["geometry_ref"] = "geometry_ref"
    geometry: GeometryRef = Field(description="The asset holding the geometry. Pin a revision for reproducible results.")
    representation: GeometryRepresentation = Field(description="What the referenced geometry is: 'mesh' or 'solid'.")
    unit: LengthUnit = Field(description="The unit the referenced geometry is stored in. Must equal the document's unit.")


class TranslateNode(_Node):
    """Move the input by an offset."""

    op: Literal["translate"] = "translate"
    input: NodeId = Field(description="The node whose result is moved.")
    offset: Vector3D = Field(description="The displacement, in the document's unit.")


class RotateNode(_Node):
    """Rotate the input about an axis through the origin."""

    op: Literal["rotate"] = "rotate"
    input: NodeId = Field(description="The node whose result is rotated.")
    axis: Vector3D = Field(description="The rotation axis through the origin. Not the zero vector; need not be unit length.")
    angle: _Finite = Field(description="The angle in radians, counterclockwise looking from the positive end of the axis.")

    @field_validator("axis")
    @classmethod
    def _axis_is_not_zero(cls, axis: Vector3D) -> Vector3D:
        if axis.x == 0 and axis.y == 0 and axis.z == 0:
            raise ValueError("the rotation axis must not be the zero vector")
        return axis

    @field_validator("angle")
    @classmethod
    def _canonical_angle(cls, angle: float) -> float:
        return _zero_is_positive(angle)


class ScaleNode(_Node):
    """Scale the input about the origin, per axis."""

    op: Literal["scale"] = "scale"
    input: NodeId = Field(description="The node whose result is scaled.")
    factor_x: _Finite = Field(description="Factor along X. Not zero; negative mirrors.")
    factor_y: _Finite = Field(description="Factor along Y. Not zero; negative mirrors.")
    factor_z: _Finite = Field(description="Factor along Z. Not zero; negative mirrors.")

    @field_validator("factor_x", "factor_y", "factor_z")
    @classmethod
    def _not_zero(cls, factor: float) -> float:
        if factor == 0:
            raise ValueError("a scale factor must not be zero")
        return factor

    @property
    def mirrors(self) -> bool:
        """Whether the scale reverses handedness (an odd number of negative factors)."""
        return (self.factor_x < 0) ^ (self.factor_y < 0) ^ (self.factor_z < 0)


class BooleanOperation(StrEnum):
    """Which Boolean operation a ``boolean`` node performs. The values match ``MeshBooleanOperation``."""

    UNION = "union"
    """Everything in any input."""

    DIFFERENCE = "difference"
    """The first input minus every other input."""

    INTERSECTION = "intersection"
    """Everything in all inputs."""


class BooleanNode(_Node):
    """Combine two or more inputs with a Boolean operation."""

    op: Literal["boolean"] = "boolean"
    operation: BooleanOperation = Field(description="union, difference (first minus the rest) or intersection.")
    inputs: tuple[NodeId, ...] = Field(min_length=2, description="The nodes to combine, at least two, in order.")


class PlacementMode(StrEnum):
    """How a ``place`` rule positions the input's bounds against the reference's bounds on one axis.

    ``s0``, ``s1`` are the input's minimum and maximum on the axis, ``r0``, ``r1`` the reference's, and ``d``
    the rule's ``distance``.
    """

    AFTER = "after"
    """On the reference's positive side: ``s0 = r1 + d``, with ``d`` a gap of at least zero."""

    BEFORE = "before"
    """On the reference's negative side: ``s1 = r0 - d``, with ``d`` a gap of at least zero."""

    CENTER = "center"
    """Centres coincide, shifted by ``d``: ``(s0 + s1) / 2 = (r0 + r1) / 2 + d``."""

    MIN = "min"
    """Minimum sides flush, shifted by ``d``: ``s0 = r0 + d``."""

    MAX = "max"
    """Maximum sides flush, shifted by ``d``: ``s1 = r1 + d``."""


_AXES = ("x", "y", "z")


class AxisPlacement(ContractModel):
    """One rule of a ``place`` node: how the input is positioned on one axis."""

    axis: Literal["x", "y", "z"] = Field(description="The axis of the SDK frame: x (right), y (forward) or z (up).")
    mode: PlacementMode = Field(description="after, before, center, min or max. See PlacementMode.")
    distance: _Finite = Field(
        default=0.0,
        description="In the document's unit. For after and before, the gap between facing sides: zero or more. For center, min and max, a signed offset.",
    )

    @field_validator("distance")
    @classmethod
    def _canonical_distance(cls, distance: float) -> float:
        return _zero_is_positive(distance)

    @model_validator(mode="after")
    def _gap_is_not_negative(self) -> Self:
        if self.mode in (PlacementMode.AFTER, PlacementMode.BEFORE) and self.distance < 0:
            raise ValueError("a gap must not be negative")
        return self


class PlaceNode(_Node):
    """Move the input so that its bounds stand in a given relation to the reference's bounds.

    Both bounds are the axis-aligned bounds of the executed meshes in world space, after every transform
    applied before this node, so a rotated or scaled object is placed by its actual extent. Each rule in
    ``axes`` fixes the translation along its axis; an axis without a rule is unchanged. The reference is
    not moved or consumed. This is a relation between bounding boxes: two objects whose boxes touch need
    not touch, and nothing checks for collisions. The node is data only: the executor computes the
    translation (``shapein3d.executor.placement_translation``) when the plan runs.
    """

    op: Literal["place"] = "place"
    input: NodeId = Field(description="The node whose result is moved.")
    reference: NodeId = Field(description="The node whose bounds the input is placed against. Not changed. Must differ from input.")
    axes: tuple[AxisPlacement, ...] = Field(min_length=1, max_length=3, description="One rule per constrained axis, at most one per axis. Stored in x, y, z order.")

    @field_validator("axes")
    @classmethod
    def _one_rule_per_axis(cls, axes: tuple[AxisPlacement, ...]) -> tuple[AxisPlacement, ...]:
        names = [rule.axis for rule in axes]
        if len(set(names)) != len(names):
            raise ValueError("each axis may have at most one rule")
        return tuple(sorted(axes, key=lambda rule: _AXES.index(rule.axis)))

    @model_validator(mode="after")
    def _not_relative_to_itself(self) -> Self:
        if self.input == self.reference:
            raise ValueError("a node cannot be placed relative to itself")
        return self


GeometryNode = Annotated[
    BoxNode
    | SphereNode
    | CylinderNode
    | ConeNode
    | TubeNode
    | GeometryRefNode
    | TranslateNode
    | RotateNode
    | ScaleNode
    | BooleanNode
    | PlaceNode,
    Field(discriminator="op"),
]
"""Any IR node, told apart by its ``op``."""

OPERATIONS = ("box", "sphere", "cylinder", "cone", "tube", "geometry_ref", "translate", "rotate", "scale", "boolean", "place")
"""Every operation of IR version 1. ``cone``, ``tube`` and ``place`` were added later, as additive changes:
every document that was valid before is still valid and compiles to the same plan and digest."""


def node_inputs(node: object) -> tuple[str, ...]:
    """The ids a node consumes, in order: none for a primitive or reference; input then reference for a placement."""
    if isinstance(node, BooleanNode):
        return node.inputs
    if isinstance(node, (TranslateNode, RotateNode, ScaleNode)):
        return (node.input,)
    if isinstance(node, PlaceNode):
        return (node.input, node.reference)
    return ()


class OutputSelection(ContractModel):
    """One named result of a document."""

    name: NodeId = Field(description="The output's name, unique in the document. Same syntax as node ids.")
    node: NodeId = Field(description="The node whose result this output is.")
    representation: GeometryRepresentation | None = Field(
        default=None, description="The representation the caller expects, checked by the compiler. None: any."
    )


class GeometryDocument(ContractModel):
    """A geometry description in the IR. See the module documentation."""

    ir_version: Literal[1] = Field(description="The IR version. Required; 1 is the only supported value.")
    coordinate_convention: Literal["shapein3d_rh_z_up_v1"] = Field(
        description="The coordinate convention. Required; 'shapein3d_rh_z_up_v1' is the only value."
    )
    unit: LengthUnit = Field(default=LengthUnit.MM, description="Unit of every length in the document. Default millimetres.")
    nodes: tuple[GeometryNode, ...] = Field(description="The nodes, in any order.")
    outputs: tuple[OutputSelection, ...] = Field(min_length=1, description="The selected results, at least one.")
    name: _Text | None = Field(default=None, description="A name for people. Not part of the digest.")

    @field_validator("ir_version", mode="before")
    @classmethod
    def _version_is_an_integer(cls, value: object) -> object:
        return reject_bool_version(value)

    @classmethod
    def create(cls, nodes: tuple[object, ...] | list[object], outputs: tuple[object, ...] | list[object], **fields: object) -> Self:
        """A version-1 document in the SDK convention: a shorthand for passing the two fixed fields."""
        return cls(ir_version=IR_VERSION, coordinate_convention=COORDINATE_CONVENTION, nodes=nodes, outputs=outputs, **fields)  # type: ignore[arg-type]
