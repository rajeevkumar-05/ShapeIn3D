"""Local, rule-based geometry instructions: plain text in, a validated ``GeometryDocument`` out.

``parse_instructions("Create a box with length 100 mm, width 50 mm and height 30 mm.")`` interprets a fixed,
documented vocabulary of shapes (``SHAPES``), dimensions, transforms and Booleans, and builds a
``GeometryDocument`` for the existing compiler, executor and ``GeometryGenerationWorkflow``. Every
problem is a structured ``InstructionDiagnostic`` whose ``category`` says whether the text was not
understood (``unsupported``) or understood but not valid (``invalid``).

This is not natural-language understanding. The parser recognises only the vocabulary in
``shapein3d.instructions.parser`` and rejects everything else; it never guesses a dimension. It is
deterministic, runs entirely in this process, makes no network request, uses no AI model or service,
needs no credentials and never executes text. ``shapein3d.workflows.generate_from_instructions`` runs the
whole path: parse, compile, execute, verify and optionally export.

The package depends on ``shapein3d.core``, ``shapein3d.contracts``, ``shapein3d.compiler`` and
``shapein3d.geometry`` (exact unit conversion), and on the standard library and Pydantic.
"""

from shapein3d.instructions.errors import (
    CATEGORIES,
    MESSAGES,
    InstructionDiagnostic,
    InstructionError,
    InstructionErrorCategory,
    InstructionErrorCode,
)
from shapein3d.instructions.parser import (
    SHAPES,
    InstructionAction,
    InstructionLimits,
    InstructionParseResult,
    InterpretedStatement,
    InterpretedValue,
    parse_instructions,
)

__all__ = [
    "CATEGORIES",
    "MESSAGES",
    "SHAPES",
    "InstructionAction",
    "InstructionDiagnostic",
    "InstructionError",
    "InstructionErrorCategory",
    "InstructionErrorCode",
    "InstructionLimits",
    "InstructionParseResult",
    "InterpretedStatement",
    "InterpretedValue",
    "parse_instructions",
]
