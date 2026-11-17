"""A plain-data specification that a mesh is verified against.

``VerificationSpec`` is a frozen contract made of numbers. It has no link to the compiler, the
executor or any review decision: an application builds it from its design data and passes it to
``verify_mesh``. Every value is in ``unit`` (areas in ``unit**2``, volumes in ``unit**3``); a mesh in
another unit is compared after an exact conversion of the *measured* numbers (the mesh is not changed).

Tolerances are always explicit
------------------------------
A ``ScalarConstraint`` has no default tolerance. Its ``Tolerance`` has an ``absolute`` and a
``relative`` part (both may be 0 for an exact comparison). A measured value ``a`` meets an expected
value ``e`` when ``abs(a - e) <= max(absolute, relative * abs(e))``. The comparison is exact (rational
arithmetic on the floats), so the boundary itself passes and nothing past it does.
"""

from typing import Self

from pydantic import Field, model_validator

from shapein3d.contracts import ContractModel, LengthUnit


class Tolerance(ContractModel):
    """How far a measured value may be from the expected one. Both parts are required."""

    absolute: float = Field(strict=True, ge=0, description="Largest allowed deviation, in the specification's unit (or count).")
    relative: float = Field(strict=True, ge=0, description="Largest allowed deviation as a fraction of the expected value.")


class ScalarConstraint(ContractModel):
    """A value the mesh should have, and the tolerance that applies."""

    expected: float = Field(strict=True, ge=0, description="The expected value.")
    tolerance: Tolerance = Field(description="The explicit tolerance. There is no default.")


class VerificationSpec(ContractModel):
    """What the mesh should measure. A field left as None is not checked."""

    unit: LengthUnit = Field(description="The unit of every length, area and volume below. Required.")
    extent_x: ScalarConstraint | None = Field(default=None, description="Bounding-box size along X (must be positive).")
    extent_y: ScalarConstraint | None = Field(default=None, description="Bounding-box size along Y (must be positive).")
    extent_z: ScalarConstraint | None = Field(default=None, description="Bounding-box size along Z (must be positive).")
    volume: ScalarConstraint | None = Field(default=None, description="Enclosed volume (must be positive).")
    surface_area: ScalarConstraint | None = Field(default=None, description="Total surface area (must be positive).")
    vertex_count: ScalarConstraint | None = Field(default=None, description="Number of vertices.")
    face_count: ScalarConstraint | None = Field(default=None, description="Number of triangles.")

    @model_validator(mode="after")
    def _geometric_values_are_positive(self) -> Self:
        for name in ("extent_x", "extent_y", "extent_z", "volume", "surface_area"):
            constraint: ScalarConstraint | None = getattr(self, name)
            if constraint is not None and constraint.expected <= 0:
                raise ValueError(f"{name} must be positive")
        return self
