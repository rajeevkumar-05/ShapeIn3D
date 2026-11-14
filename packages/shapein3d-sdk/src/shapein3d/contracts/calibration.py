"""Calibration contracts: fitted mappings between images and reference planes.

A calibration result records a mapping that calibration code fitted from a
reference observation. It holds the mapping and the links needed to trace
it; it never computes or refits anything.

PlaneHomography
---------------
``image_to_plane`` maps SDK image coordinates of the observation's image
(see ``shapein3d.contracts.common``) to coordinates on the observed
reference's plane, in the reference definition's unit and plane frame (see
``shapein3d.contracts.references``). For an image point (x, y)::

    (u, v, w) = image_to_plane @ (x, y, 1)
    plane point = (u / w, v / w)

w is zero for points on the plane's horizon line in the image, which map to
infinity. The mapping is valid only for points that lie on the reference's
plane. It provides no camera pose, no heights and no 3D reconstruction.

The point correspondences the matrix was fitted from are not stored again:
the image corners are in the ReferenceObservation and the plane corners
follow from its ReferenceDefinition. The reverse mapping, plane to image,
is the inverse matrix; it always exists because singular matrices are
rejected.

Scale. A homography is defined only up to a nonzero factor: H and k * H
describe the same mapping for any k != 0, including k = -1. The contract
stores the matrix exactly as supplied and never rescales it. As a
recommended convention, producers scale the matrix so that m22 = 1 when
m22 is nonzero; this is not enforced, and matrices with m22 = 0 are valid.
Matrices that differ only by scale describe the same mapping but compare
unequal, so consumers must compare mapped points, never raw entries.

Nonsingularity and conditioning. The contract checks only mathematical
nonsingularity: the exact determinant, computed without rounding, must not
be zero. That check is unaffected by the matrix's scale and by the plane's
unit, and it uses no tolerance. Numerical conditioning is a different
property: an exactly nonsingular matrix can still be so close to singular
that mapped points are dominated by rounding error or by small errors in
the fitted corners. Conditioning depends on how the coordinates are scaled
and cannot be judged from the matrix alone. Conditioning checks, residuals
against the reference corners and acceptance thresholds belong to the
calibration implementation, not to this contract.

MeasurementSet checks that the observation exists, that w has the same
nonzero sign at all four of its corners, and that the mapped corners keep
the reference's counterclockwise corner order.

Adapter note: a homography fitted with OpenCV from OpenCV pixel coordinates
(pixel centers at whole numbers) converts to the SDK convention as
H_sdk = H_cv @ [[1, 0, -0.5], [0, 1, -0.5], [0, 0, 1]].
"""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, field_validator

from shapein3d.contracts._base import ContractModel, Identifier
from shapein3d.contracts._exact import determinant_3x3
from shapein3d.contracts.common import ProducerInfo
from shapein3d.contracts.units import CalibrationKind

_Entry = Annotated[float, Field(strict=True)]
_Row = tuple[_Entry, _Entry, _Entry]
Matrix3x3 = tuple[_Row, _Row, _Row]
"""Row-major 3x3 matrix of finite strict floats: ``matrix[row][col]``.

Private to this module; it is not exported from ``shapein3d.contracts``.
"""


class PlaneHomography(ContractModel):
    """A fitted projective mapping from an observation's image to its reference plane.

    See the module documentation for the mapping formula, the scale
    convention and the difference between nonsingularity, which this
    contract checks exactly, and numerical conditioning, which it does not.
    """

    id: Identifier
    kind: Literal[CalibrationKind.PLANE_HOMOGRAPHY] = Field(
        description="Calibration kind. Selects this calibration class."
    )
    observation_id: UUID = Field(
        description="Identifier of the ReferenceObservation the mapping was fitted from."
    )
    image_to_plane: Matrix3x3 = Field(
        description=(
            "Row-major 3x3 matrix mapping SDK image coordinates (x, y) of the "
            "observation's image to reference-plane coordinates: (u, v, w) = "
            "matrix @ (x, y, 1), plane point (u / w, v / w), in the reference "
            "definition's unit and plane frame. Valid only for points on that "
            "plane. Defined up to a nonzero scale factor and stored as supplied; "
            "m22 = 1 is the recommended, unenforced normalization when m22 is "
            "nonzero. Must be exactly nonsingular; numerical conditioning is "
            "not checked."
        )
    )
    producer: ProducerInfo | None = Field(
        default=None, description="Calibration software that produced the mapping."
    )

    @field_validator("image_to_plane")
    @classmethod
    def _require_nonsingular(cls, matrix: Matrix3x3) -> Matrix3x3:
        if determinant_3x3(matrix) == 0:
            raise ValueError(
                "image_to_plane must be nonsingular: its exact determinant is zero"
            )
        return matrix
