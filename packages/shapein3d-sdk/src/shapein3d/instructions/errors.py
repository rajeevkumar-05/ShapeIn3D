"""Diagnostics of the instruction parser.

Every problem is an ``InstructionDiagnostic`` with a stable ``code``. The ``category`` separates the two
kinds of failure that a caller must treat differently:

``unsupported``
    The parser does not understand the text: a verb, shape, parameter, spatial relationship or phrase
    outside its fixed vocabulary. Rephrasing with the supported vocabulary can help.
``invalid``
    The parser understood the instruction, but what it asks for is not a valid geometry specification:
    a missing or repeated parameter, a dimension that is not positive, a missing unit, a reference to an
    object that does not exist. Rephrasing does not help; the values must change.
``limit``
    The input is larger than ``InstructionLimits`` allows.

``message`` is fixed text for the code. ``found`` repeats at most 40 characters of the input where the
problem is, and ``detail`` is a short explanation written by the parser; both come from the caller's own
text, which the parser never sends anywhere.
"""

from enum import StrEnum
from types import MappingProxyType

from pydantic import Field

from shapein3d.contracts import ContractModel
from shapein3d.core.exceptions import ValidationError


class InstructionErrorCategory(StrEnum):
    """Whether the text was not understood, understood but invalid, or too large."""

    UNSUPPORTED = "unsupported"
    INVALID = "invalid"
    LIMIT = "limit"


class InstructionErrorCode(StrEnum):
    """Why an instruction was rejected. The values are stable identifiers."""

    EMPTY_INPUT = "empty_input"
    UNSUPPORTED_INSTRUCTION = "unsupported_instruction"
    UNSUPPORTED_SHAPE = "unsupported_shape"
    UNSUPPORTED_PARAMETER = "unsupported_parameter"
    UNSUPPORTED_RELATIONSHIP = "unsupported_relationship"
    MISSING_PARAMETER = "missing_parameter"
    CONFLICTING_PARAMETER = "conflicting_parameter"
    INVALID_DIMENSION = "invalid_dimension"
    MISSING_UNIT = "missing_unit"
    INVALID_UNIT = "invalid_unit"
    INVALID_NAME = "invalid_name"
    DUPLICATE_NAME = "duplicate_name"
    UNKNOWN_REFERENCE = "unknown_reference"
    AMBIGUOUS_REFERENCE = "ambiguous_reference"
    CONSUMED_REFERENCE = "consumed_reference"
    NO_GEOMETRY = "no_geometry"
    INVALID_SPECIFICATION = "invalid_specification"
    LIMIT_EXCEEDED = "limit_exceeded"


_U = InstructionErrorCategory.UNSUPPORTED
_I = InstructionErrorCategory.INVALID

CATEGORIES = MappingProxyType(
    {
        InstructionErrorCode.EMPTY_INPUT: _I,
        InstructionErrorCode.UNSUPPORTED_INSTRUCTION: _U,
        InstructionErrorCode.UNSUPPORTED_SHAPE: _U,
        InstructionErrorCode.UNSUPPORTED_PARAMETER: _U,
        InstructionErrorCode.UNSUPPORTED_RELATIONSHIP: _U,
        InstructionErrorCode.MISSING_PARAMETER: _I,
        InstructionErrorCode.CONFLICTING_PARAMETER: _I,
        InstructionErrorCode.INVALID_DIMENSION: _I,
        InstructionErrorCode.MISSING_UNIT: _I,
        InstructionErrorCode.INVALID_UNIT: _I,
        InstructionErrorCode.INVALID_NAME: _I,
        InstructionErrorCode.DUPLICATE_NAME: _I,
        InstructionErrorCode.UNKNOWN_REFERENCE: _I,
        InstructionErrorCode.AMBIGUOUS_REFERENCE: _I,
        InstructionErrorCode.CONSUMED_REFERENCE: _I,
        InstructionErrorCode.NO_GEOMETRY: _I,
        InstructionErrorCode.INVALID_SPECIFICATION: _I,
        InstructionErrorCode.LIMIT_EXCEEDED: InstructionErrorCategory.LIMIT,
    }
)
"""The category of every code."""

MESSAGES = MappingProxyType(
    {
        InstructionErrorCode.EMPTY_INPUT: "The instructions are empty.",
        InstructionErrorCode.UNSUPPORTED_INSTRUCTION: "The instruction is not in the supported vocabulary.",
        InstructionErrorCode.UNSUPPORTED_SHAPE: "The shape is not supported.",
        InstructionErrorCode.UNSUPPORTED_PARAMETER: "The parameter is not supported for this shape or action.",
        InstructionErrorCode.UNSUPPORTED_RELATIONSHIP: "The spatial relationship is not in the supported vocabulary.",
        InstructionErrorCode.MISSING_PARAMETER: "A required parameter is missing.",
        InstructionErrorCode.CONFLICTING_PARAMETER: "A parameter is given more than once or contradicts another.",
        InstructionErrorCode.INVALID_DIMENSION: "A dimension or factor is not valid.",
        InstructionErrorCode.MISSING_UNIT: "A value has no unit and no default unit is set.",
        InstructionErrorCode.INVALID_UNIT: "A unit is not valid for this value.",
        InstructionErrorCode.INVALID_NAME: "The name is not a valid object name.",
        InstructionErrorCode.DUPLICATE_NAME: "An object with this name already exists.",
        InstructionErrorCode.UNKNOWN_REFERENCE: "The instruction refers to an object that does not exist.",
        InstructionErrorCode.AMBIGUOUS_REFERENCE: "The reference matches more than one object.",
        InstructionErrorCode.CONSUMED_REFERENCE: "The object was already used up by a Boolean operation.",
        InstructionErrorCode.NO_GEOMETRY: "The instructions create no geometry.",
        InstructionErrorCode.INVALID_SPECIFICATION: "The geometry specification did not pass validation; see the compiler diagnostics.",
        InstructionErrorCode.LIMIT_EXCEEDED: "The instructions exceed a configured limit.",
    }
)
"""Fixed text of every code."""


class InstructionDiagnostic(ContractModel):
    """One problem found in the instructions."""

    code: InstructionErrorCode = Field(description="Which problem this is.")
    category: InstructionErrorCategory = Field(description="unsupported (not understood), invalid (understood, not valid) or limit.")
    message: str = Field(description="Fixed text for the code.")
    statement: int | None = Field(default=None, description="Index of the statement, from 0, when the problem is in one.")
    start: int | None = Field(default=None, description="Offset of the first character concerned in the input.")
    end: int | None = Field(default=None, description="Offset after the last character concerned.")
    found: str | None = Field(default=None, description="Up to 40 characters of the input at the problem.")
    detail: str | None = Field(default=None, description="A short explanation, for example the parameter that is missing.")


def make_diagnostic(
    code: InstructionErrorCode,
    *,
    statement: int | None = None,
    start: int | None = None,
    end: int | None = None,
    found: str | None = None,
    detail: str | None = None,
) -> InstructionDiagnostic:
    """A diagnostic with the category and message that belong to ``code``."""
    return InstructionDiagnostic(
        code=code,
        category=CATEGORIES[code],
        message=MESSAGES[code],
        statement=statement,
        start=start,
        end=end,
        found=None if found is None else found[:40],
        detail=detail,
    )


class InstructionError(ValidationError):
    """Raised by ``InstructionParseResult.document_or_raise`` when the instructions were rejected.

    ``diagnostics`` holds every problem. It derives from ``shapein3d.core.exceptions.ValidationError``.
    """

    def __init__(self, diagnostics: tuple[InstructionDiagnostic, ...]) -> None:
        self.diagnostics = tuple(diagnostics)
        first = self.diagnostics[0].message if self.diagnostics else "The instructions were rejected."
        super().__init__(f"{first} ({len(self.diagnostics)} problem(s))")
