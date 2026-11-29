"""Problems: what is wrong with a design or a built part, with a stable code and plain words."""

from enum import StrEnum

from pydantic import Field

from shapein3d.contracts import ContractModel


class ProblemCode(StrEnum):
    """What kind of problem a ``Problem`` reports. The values are stable identifiers."""

    UNREADABLE_FILE = "unreadable_file"
    """The design file cannot be read (missing, too large or not accessible)."""
    INVALID_JSON = "invalid_json"
    """The design file is not one JSON object (bad syntax, a repeated key, NaN or Infinity)."""
    UNKNOWN_BLOCK = "unknown_block"
    """A feature names a block that does not exist, or names none."""
    UNKNOWN_SHAPE = "unknown_shape"
    """A component names a shape other than box or cylinder, or names none."""
    MISSING_SIZE = "missing_size"
    """A size (a length, diameter, height, wall and so on) is missing."""
    NON_POSITIVE_SIZE = "non_positive_size"
    """A size is zero or less, or two sizes leave no material (for example an inner diameter not below the outer)."""
    MISSING_VALUE = "missing_value"
    """A required value that is not a size (a name, a position, a source) is missing."""
    INVALID_VALUE = "invalid_value"
    """A value has the wrong type or range, or a field is not known."""
    DUPLICATE_NAME = "duplicate_name"
    """Two parts, or two components, have the same name."""
    UNKNOWN_PART = "unknown_part"
    """A join names a part that the design does not have."""
    CUT_TOUCHES_NOTHING = "cut_touches_nothing"
    """A cut does not share any volume with the joins of its part, so it removes nothing."""
    EMPTY_PART = "empty_part"
    """A part has no join, or its cuts remove all of its material."""
    PART_NOT_CLOSED = "part_not_closed"
    """A built part is not a closed, consistently wound solid."""
    ENGINE_UNAVAILABLE = "engine_unavailable"
    """A part needs the mesh engine (the ``geometry-mesh`` extra) and it is not installed."""
    BUILD_FAILED = "build_failed"
    """The mesh engine could not build a part."""


class Problem(ContractModel):
    """One problem in a design or a built part: a stable code, where it is in the design, and what is wrong."""

    code: ProblemCode = Field(description="What kind of problem it is.")
    path: str = Field(
        description="Where in the design, for example 'parts[0].features[2].diameter'. Empty for the design as a whole."
    )
    text: str = Field(description="What is wrong, in plain words, with the values involved.")


class DesignError(ValueError):
    """A design could not be loaded. ``problems`` lists every problem found, in the order found."""

    def __init__(self, problems: tuple[Problem, ...]) -> None:
        self.problems = tuple(problems)
        first = f" The first: {self.problems[0].text}" if self.problems else ""
        super().__init__(f"The design has {len(self.problems)} problem(s).{first}")

    def __reduce__(self) -> tuple[object, tuple[tuple[Problem, ...]]]:
        return (DesignError, (self.problems,))
