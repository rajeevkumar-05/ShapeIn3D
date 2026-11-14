"""Physical reference contracts: objects of known size that establish scale.

A reference definition describes only the known physical geometry of a
reference. Where the reference appears in an image is described by a
separate observation, and the mapping between the two by calibration.

Reference plane coordinate convention
-------------------------------------
Every reference defines a right-handed two-dimensional coordinate frame on
its front face, in the definition's ``unit``. x runs along the first edge,
from corner 0 to corner 1, and y is 90 degrees counterclockwise from x when
the front face is viewed. Corners are listed counterclockwise in this frame.
This physical frame is separate from the image coordinate convention in
``shapein3d.contracts.common``.

Rectangle (L = long_side, S = short_side): the origin is corner 0 and the
corners are (0, 0), (L, 0), (L, S) and (0, S), so the first edge is a long
side. A rectangle is symmetric, so a detector may start at either end of
either long side and use either face; distances are unaffected.

Fiducial marker (s = side_length): the origin is the marker's center and
"up" follows the marker's bit pattern. The corners are bottom-left
(-s/2, -s/2), bottom-right (s/2, -s/2), top-right (s/2, s/2) and top-left
(-s/2, s/2), on the outer black-border boundary.

Presets and identity
--------------------
``A4_PAPER``, ``US_LETTER_PAPER`` and ``ID1_CARD`` are immutable nominal
definitions with fixed identifiers. A definition that uses a preset's
identifier must equal that preset exactly; validation rejects changed data
under a reserved identifier. Pydantic's ``model_copy(update=...)`` does not
run validation, so a modified copy of a preset is not rejected until its
data is validated again, for example after a JSON round trip. To describe a
similar reference, construct a new definition with its own identifier.

The preset tolerances are None because the applicable standards could not
be checked directly: None means no tolerance is stated, not that the sizes
are exact.
"""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Annotated, Any, Literal, Self
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import Field, model_validator

from shapein3d.contracts._base import ContractModel, Identifier, NonEmptyStr
from shapein3d.contracts.units import (
    LengthUnit,
    MarkerDictionary,
    ReferenceKind,
    ReferenceSizeStatus,
)

_MARKER_DICTIONARY_SIZES: Mapping[MarkerDictionary, int] = MappingProxyType(
    {
        MarkerDictionary.ARUCO_4X4_50: 50,
        MarkerDictionary.ARUCO_5X5_100: 100,
        MarkerDictionary.ARUCO_6X6_250: 250,
        MarkerDictionary.ARUCO_ORIGINAL: 1024,
        MarkerDictionary.APRILTAG_36H11: 587,
    }
)
"""Number of markers in each dictionary. Valid IDs are 0 to size - 1.

Source: OpenCV 4.13 documentation, cv::aruco::PredefinedDictionaryType.
"""

_PRESET_NAMESPACE = uuid5(NAMESPACE_URL, "urn:shapein3d:reference-presets")
"""Fixed namespace for preset identifiers."""

_PRESETS_BY_ID: Mapping[UUID, "_ReferenceBase"] = MappingProxyType({})
"""Read-only preset definitions by identifier. Replaced, once, after the
presets below are created; it is empty while they are being validated."""


class _ReferenceBase(ContractModel):
    """Fields and rules shared by every physical reference definition.

    Each subclass handles exactly one ReferenceKind through its required
    ``kind`` field, which also selects the subclass when the
    ReferenceDefinition union is parsed. ``kind`` has no default, so it is
    always present in serialized output.
    """

    id: Identifier
    name: NonEmptyStr | None = Field(default=None, description="Display label.")
    unit: LengthUnit = Field(description="Unit of every size field of the definition.")
    size_status: ReferenceSizeStatus = Field(
        description=(
            "Where the stated size came from: nominal (published by a standard "
            "or manufacturer), user_provided, or verified (measured on this item)."
        )
    )
    specification: NonEmptyStr | None = Field(
        default=None,
        description=(
            "Standard or product specification the size comes from. Required "
            "when size_status is nominal."
        ),
    )
    tolerance: Annotated[float, Field(strict=True, ge=0.0)] | None = Field(
        default=None,
        description=(
            "Conservative bound on how far each real size dimension may differ "
            "from its stated value, in unit: the published tolerance for nominal "
            "sizes, or the measurement precision otherwise. Does not apply to "
            "corner_radius. None means no tolerance is stated; it does not mean "
            "zero tolerance or exact dimensions."
        ),
    )

    def _size_dimensions(self) -> tuple[float, ...]:
        """Return the size dimensions that tolerance applies to.

        Every concrete reference class overrides this. Direct construction
        of this base class is rejected before validation reaches this
        method.
        """
        raise NotImplementedError

    @model_validator(mode="before")
    @classmethod
    def _reject_direct_construction(cls, data: Any) -> Any:
        if cls is _ReferenceBase:
            raise ValueError(
                "_ReferenceBase cannot be constructed directly; use a concrete "
                "reference class such as RectangleReference or MarkerReference"
            )
        return data

    @model_validator(mode="after")
    def _check_shared_rules(self) -> Self:
        if self.size_status is ReferenceSizeStatus.NOMINAL and self.specification is None:
            raise ValueError("a nominal size requires a specification")
        if self.tolerance is not None:
            smallest = min(self._size_dimensions())
            if not self.tolerance < smallest:
                raise ValueError(
                    f"tolerance ({self.tolerance}) must be less than the smallest "
                    f"size dimension ({smallest})"
                )
        preset = _PRESETS_BY_ID.get(self.id)
        if preset is not None and self != preset:
            raise ValueError(
                f"id {self.id} is reserved for a preset and must be used with "
                "exactly that preset's data"
            )
        return self


class RectangleReference(_ReferenceBase):
    """A flat rectangle of known size, such as paper, a card or a plate.

    The sides are named long_side and short_side rather than width and
    height, because a flat reference has side lengths, not object height
    or width. A square has equal sides.
    """

    kind: Literal[ReferenceKind.RECTANGLE] = Field(
        description="Reference kind. Selects this definition class."
    )
    long_side: float = Field(
        strict=True, gt=0.0, description="Length of the longer side, in unit."
    )
    short_side: float = Field(
        strict=True,
        gt=0.0,
        description="Length of the shorter side, in unit. At most long_side.",
    )
    corner_radius: Annotated[float, Field(strict=True, ge=0.0)] | None = Field(
        default=None,
        description=(
            "Radius of rounded corners, in unit. Less than half of short_side. "
            "None means not stated. Helps detectors locate the corners where "
            "the straight edges would meet."
        ),
    )

    def _size_dimensions(self) -> tuple[float, ...]:
        return (self.long_side, self.short_side)

    @model_validator(mode="after")
    def _check_geometry(self) -> Self:
        if self.long_side < self.short_side:
            raise ValueError(
                f"long_side ({self.long_side}) must be at least short_side "
                f"({self.short_side})"
            )
        if self.corner_radius is not None and not self.corner_radius < self.short_side / 2:
            raise ValueError(
                f"corner_radius ({self.corner_radius}) must be less than half of "
                f"short_side ({self.short_side})"
            )
        return self


class MarkerReference(_ReferenceBase):
    """One square fiducial marker, identified by dictionary and marker ID.

    side_length is the edge length of the marker's outer black border,
    where its four corners lie. A scene with several markers uses one
    definition per marker. Home-printed markers should be measured after
    printing, because printers often scale pages slightly.
    """

    kind: Literal[ReferenceKind.FIDUCIAL_MARKER] = Field(
        description="Reference kind. Selects this definition class."
    )
    dictionary: MarkerDictionary = Field(description="Marker dictionary.")
    marker_id: int = Field(
        strict=True,
        ge=0,
        description="Marker ID within the dictionary, from 0 to the dictionary size minus 1.",
    )
    side_length: float = Field(
        strict=True,
        gt=0.0,
        description="Edge length of the marker's outer black border, in unit.",
    )

    def _size_dimensions(self) -> tuple[float, ...]:
        return (self.side_length,)

    @model_validator(mode="after")
    def _check_marker_id(self) -> Self:
        size = _MARKER_DICTIONARY_SIZES[self.dictionary]
        if not self.marker_id < size:
            raise ValueError(
                f"marker_id ({self.marker_id}) must be less than {size}, the "
                f"size of dictionary {self.dictionary.value!r}"
            )
        return self


ReferenceDefinition = Annotated[
    RectangleReference | MarkerReference,
    Field(discriminator="kind"),
]
"""A physical reference definition. The ``kind`` field selects the class."""


def _preset_id(key: str) -> UUID:
    return uuid5(_PRESET_NAMESPACE, key)


A4_PAPER: RectangleReference = RectangleReference(
    id=_preset_id("a4_paper"),
    kind=ReferenceKind.RECTANGLE,
    name="A4 paper",
    unit=LengthUnit.MM,
    size_status=ReferenceSizeStatus.NOMINAL,
    specification="ISO 216 A4",
    long_side=297.0,
    short_side=210.0,
)
"""A4 paper, 297 x 210 mm (ISO 216). Tolerance not stated."""

US_LETTER_PAPER: RectangleReference = RectangleReference(
    id=_preset_id("us_letter_paper"),
    kind=ReferenceKind.RECTANGLE,
    name="US Letter paper",
    unit=LengthUnit.IN,
    size_status=ReferenceSizeStatus.NOMINAL,
    specification="ANSI/ASME Y14.1 ANSI A (US Letter)",
    long_side=11.0,
    short_side=8.5,
)
"""US Letter paper, 11 x 8.5 in (ANSI/ASME Y14.1 ANSI A). Tolerance not stated."""

ID1_CARD: RectangleReference = RectangleReference(
    id=_preset_id("id1_card"),
    kind=ReferenceKind.RECTANGLE,
    name="ID-1 card",
    unit=LengthUnit.MM,
    size_status=ReferenceSizeStatus.NOMINAL,
    specification="ISO/IEC 7810 ID-1",
    long_side=85.6,
    short_side=53.98,
    corner_radius=3.18,
)
"""ID-1 card such as a bank card, 85.60 x 53.98 mm with 3.18 mm corner radius
(ISO/IEC 7810). Tolerance not stated."""

_PRESETS_BY_ID = MappingProxyType(
    {preset.id: preset for preset in (A4_PAPER, US_LETTER_PAPER, ID1_CARD)}
)
