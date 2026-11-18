"""``parse_instructions``: deterministic, rule-based translation of plain-text geometry instructions.

The parser understands a small, fixed vocabulary (``SHAPES``, ``PARAMETERS`` and the actions below) and
nothing else. It is not a language model: it does not guess, it does not invent a dimension, and any word
it does not know is reported. It runs locally, makes no network request, calls no AI service and executes
no code from the text.

Statements
----------
Text is split into statements at ``.``, ``;``, ``!``, ``?``, line breaks, ``then``, and before an action
verb that follows ``and`` or a comma. Each statement does one thing:

create (``create``, ``make``, ``add``, ``build``, ``generate``, ``draw``, ``model``, ``place``, ``insert``, or none)
    ``create a box with length 100 mm, width 50 mm and height 30 mm``,
    ``a 100 x 50 x 30 mm box named base``, ``a cylinder of diameter 10 mm and height 40 mm called pin``.
move (``move``, ``translate``, ``shift``)
    ``move it up 10 mm``, ``move the pin by x 20 mm, y -5 mm``, ``translate base by (0, 0, 15) mm``,
    ``move the cone 5 mm along x``. Relative moves only. Directions: right/left (+X/-X),
    forward/back (+Y/-Y), up/down (+Z/-Z).
rotate (``rotate``, ``turn``)
    ``rotate it 90 degrees about the z axis``, ``rotate the plate by 0.5 rad around x clockwise``.
    Positive angles are counterclockwise looking from the positive end of the axis.
scale (``scale``, ``resize``)
    ``scale it by 2``, ``scale the box by x 2, z 0.5`` (an axis that is not mentioned keeps factor 1),
    ``scale it by 150%``.
subtract (``subtract``, ``cut``, ``remove``)
    ``subtract the pin from the base`` (the result keeps the name ``base``).
union (``union``, ``combine``, ``join``, ``unite``, ``fuse``)
    ``combine base and pin`` (the result keeps the first name, or ``named <name>``).
intersect
    ``intersect the box with the sphere``.
place (``place``, ``put``, ``position``)
    ``place post on top of base centered``, ``place the cylinder 10 mm to the right of the box``,
    ``place support above base with a gap of 10 mm``, ``put lid on box centered along x``. Relationships
    (``RELATIONSHIPS``): right of (+X), left of, in front of (+Y), behind, above (+Z), below, and the
    touching on top of / on / onto / atop and under / underneath / beneath, which take no gap. A distance
    before a relationship, or ``with a gap of D``, is the gap between the facing sides (zero by default,
    never negative). ``centered`` centres on every axis the statement does not otherwise set, or on the
    axes named (``centered along x``). Every relationship of one statement names the same object.
    ``place a ...``, ``place 10 mm ...`` and a ``place`` statement without a relationship word still
    create an object.
center (``center``, ``centre``)
    ``center component on base`` rests it on top and centres it on X and Y (or on the axes named:
    ``center component on base along x``); ``center hole in block`` and ``center a with b`` centre it on
    X, Y and Z (or on the axes named).
align
    ``align a with b along x and y`` centres on those axes; ``align lid with the top of box`` and
    ``align a with the left and back of b`` make those sides flush (left, right, back, front, bottom, top).

A placement moves only the named object, only along the axes it sets, so that its axis-aligned bounding box
stands in the stated relation to the other object's bounding box, both measured on the executed geometry
after every earlier statement (``PlaceNode``). It uses the other object as it is at that statement: moving
that object later does not move what was placed against it. It is a bounding-box relation: it does not
detect collisions, find surface contact or check physical feasibility.
default unit
    ``units: mm``, ``use inches``, ``all dimensions in cm``: values that follow without a unit use it.

Objects are named with ``named <name>`` or ``called <name>``; otherwise they get the shape and a number
(``box_1``); ``another`` may stand for the article. Later statements refer to an object by its name, by ``the
<shape>`` when exactly one live object has that shape, or by ``it`` (the object of the previous statement). An
object used as an extra operand of
a Boolean is consumed and cannot be referred to again.

Shapes and dimensions
---------------------
See ``SHAPES``. Lengths need a unit (mm, cm, m, in, ft and their spellings) unless a default unit is set.
Nothing is assumed: a missing dimension is ``missing_parameter``, a zero or negative one is
``invalid_dimension``. ``plane``, ``plate``, ``slab`` and ``sheet`` are generated as a thin box and need a
thickness: ShapeIn3D generates verified closed solids, and a surface with no thickness is not one. Box axes:
length along X, width along Y, height along Z, centred on the origin, in the SDK's right-handed, Z-up
convention ``shapein3d_rh_z_up_v1``. Cylinders, cones and tubes stand on the Z axis.

The document unit is the caller's ``default_unit`` when given, otherwise the first unit the text uses.
Values in other units are converted with exact factors and rounded once. Angles are converted from
degrees to radians.

Result
------
``parse_instructions`` returns an ``InstructionParseResult``: the interpretation of every statement (what
was understood, with the given and the converted values), the ``GeometryDocument`` it builds, and every
problem found. The document is compiled with ``compile_geometry`` before it is returned, so a result with a
document is a valid geometry specification. Problems never raise.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import NoReturn

from pydantic import Field

from shapein3d.compiler import (
    AxisPlacement,
    BooleanNode,
    BooleanOperation,
    BoxNode,
    CompilerDiagnostic,
    ConeNode,
    CylinderNode,
    GeometryDocument,
    GeometryNode,
    OutputSelection,
    PlaceNode,
    PlacementMode,
    RotateNode,
    ScaleNode,
    SourceAnnotation,
    SphereNode,
    TranslateNode,
    TubeNode,
    compile_geometry,
)
from shapein3d.contracts import ContractModel, GeometryRepresentation, LengthUnit, Vector3D
from shapein3d.geometry import convert_length
from shapein3d.instructions._tokens import NUMBER, SYMBOL, WORD, Statement, Token, split_statements, tokenize
from shapein3d.instructions.errors import (
    InstructionDiagnostic,
    InstructionError,
    InstructionErrorCode,
    make_diagnostic,
)

_E = InstructionErrorCode


# -- vocabulary ------------------------------------------------------------------------------------

SHAPES = MappingProxyType(
    {
        "box": (("length",), ("width",), ("height",)),
        "cube": (("side",),),
        "cylinder": (("radius", "diameter"), ("height",)),
        "sphere": (("radius", "diameter"),),
        "cone": (("radius", "diameter"), ("height",)),
        "tube": (("outer_radius", "outer_diameter"), ("inner_radius", "inner_diameter", "wall_thickness"), ("height",)),
        "plate": (("length",), ("width",), ("thickness",)),
    }
)
"""Every supported shape and its required parameters: one value from each group, exactly once."""

SHAPE_WORDS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("rectangular", "box"), "box"),
    (("rectangular", "prism"), "box"),
    (("rectangular", "block"), "box"),
    (("hollow", "cylinder"), "tube"),
    (("hollow", "tube"), "tube"),
    (("flat", "plate"), "plate"),
    (("box",), "box"),
    (("cuboid",), "box"),
    (("block",), "box"),
    (("cube",), "cube"),
    (("cylinder",), "cylinder"),
    (("sphere",), "sphere"),
    (("ball",), "sphere"),
    (("cone",), "cone"),
    (("tube",), "tube"),
    (("pipe",), "tube"),
    (("plate",), "plate"),
    (("plane",), "plate"),
    (("slab",), "plate"),
    (("sheet",), "plate"),
)
"""Words for each shape, longest first."""

UNSUPPORTED_SHAPES = frozenset(
    {
        "torus", "ring", "donut", "pyramid", "wedge", "prism", "gear", "screw", "bolt", "nut", "thread", "spring",
        "helix", "star", "polygon", "polyhedron", "ellipsoid", "capsule", "hemisphere", "dome", "frustum", "shell",
        "hollow", "text", "letter", "logo", "mesh", "surface", "curve", "line", "point", "arc", "circle", "square",
        "rectangle", "triangle", "spline", "fillet", "chamfer", "hole", "bracket", "house", "car", "chair", "table",
    }
)  # fmt: skip
"""Shape words that are recognised as shapes but not supported, so they get ``unsupported_shape``."""

PARAMETERS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("outer", "radius"), "outer_radius"),
    (("outer", "diameter"), "outer_diameter"),
    (("inner", "radius"), "inner_radius"),
    (("inner", "diameter"), "inner_diameter"),
    (("wall", "thickness"), "wall_thickness"),
    (("base", "radius"), "radius"),
    (("base", "diameter"), "diameter"),
    (("side", "length"), "side"),
    (("edge", "length"), "side"),
    (("radius",), "radius"),
    (("diameter",), "diameter"),
    (("height",), "height"),
    (("length",), "length"),
    (("width",), "width"),
    (("thickness",), "thickness"),
    (("side",), "side"),
    (("edge",), "side"),
    (("depth",), "depth"),
)
"""Parameter words, longest first. ``depth`` is recognised only to explain that it is not supported."""

ADJECTIVES = MappingProxyType(
    {"long": "length", "wide": "width", "high": "height", "tall": "height", "thick": "thickness", "deep": "depth"}
)
"""Words that name a dimension after its value: ``100 mm long``."""

_SHAPE_ALIASES = MappingProxyType(
    {
        "cube": {"size": "side", "length": "side"},
        "cylinder": {"length": "height"},
        "cone": {"length": "height"},
        "tube": {"length": "height", "radius": "outer_radius", "diameter": "outer_diameter"},
    }
)
"""Shape-specific meanings: the length of a cylinder is its height, the radius of a tube its outer radius."""

UNITS = MappingProxyType(
    {
        "mm": LengthUnit.MM, "millimeter": LengthUnit.MM, "millimeters": LengthUnit.MM, "millimetre": LengthUnit.MM,
        "millimetres": LengthUnit.MM,
        "cm": LengthUnit.CM, "centimeter": LengthUnit.CM, "centimeters": LengthUnit.CM, "centimetre": LengthUnit.CM,
        "centimetres": LengthUnit.CM,
        "m": LengthUnit.M, "meter": LengthUnit.M, "meters": LengthUnit.M, "metre": LengthUnit.M, "metres": LengthUnit.M,
        "in": LengthUnit.IN, "inch": LengthUnit.IN, "inches": LengthUnit.IN,
        "ft": LengthUnit.FT, "foot": LengthUnit.FT, "feet": LengthUnit.FT,
    }
)  # fmt: skip
"""Length unit words. ``in`` directly after a number is inches."""

ANGLE_UNITS = MappingProxyType(
    {"degree": "deg", "degrees": "deg", "deg": "deg", "degs": "deg", "radian": "rad", "radians": "rad", "rad": "rad", "rads": "rad"}
)

AXES = MappingProxyType({"x": 0, "y": 1, "z": 2, "x-axis": 0, "y-axis": 1, "z-axis": 2})

DIRECTIONS = MappingProxyType(
    {
        "right": (0, 1.0), "left": (0, -1.0),
        "forward": (1, 1.0), "forwards": (1, 1.0), "back": (1, -1.0), "backward": (1, -1.0), "backwards": (1, -1.0),
        "up": (2, 1.0), "upward": (2, 1.0), "upwards": (2, 1.0), "down": (2, -1.0), "downward": (2, -1.0), "downwards": (2, -1.0),
    }
)  # fmt: skip
"""Direction words of a move, in the SDK frame: +X right, +Y forward, +Z up."""

CREATE_VERBS = frozenset({"create", "make", "add", "build", "generate", "draw", "model", "place", "insert"})
MOVE_VERBS = frozenset({"move", "translate", "shift"})
ROTATE_VERBS = frozenset({"rotate", "turn"})
SCALE_VERBS = frozenset({"scale", "resize"})
SUBTRACT_VERBS = frozenset({"subtract", "cut", "remove"})
UNION_VERBS = frozenset({"union", "combine", "join", "unite", "fuse"})
INTERSECT_VERBS = frozenset({"intersect"})
PLACE_VERBS = frozenset({"place", "put", "position"})
CENTER_VERBS = frozenset({"center", "centre"})
ALIGN_VERBS = frozenset({"align"})

RELATIONSHIPS: tuple[tuple[tuple[str, ...], tuple[str, PlacementMode, bool]], ...] = (
    (("to", "the", "right", "of"), ("x", PlacementMode.AFTER, False)),
    (("to", "the", "left", "of"), ("x", PlacementMode.BEFORE, False)),
    (("right", "of"), ("x", PlacementMode.AFTER, False)),
    (("left", "of"), ("x", PlacementMode.BEFORE, False)),
    (("in", "front", "of"), ("y", PlacementMode.AFTER, False)),
    (("behind",), ("y", PlacementMode.BEFORE, False)),
    (("above",), ("z", PlacementMode.AFTER, False)),
    (("below",), ("z", PlacementMode.BEFORE, False)),
    (("on", "top", "of"), ("z", PlacementMode.AFTER, True)),
    (("on",), ("z", PlacementMode.AFTER, True)),
    (("onto",), ("z", PlacementMode.AFTER, True)),
    (("atop",), ("z", PlacementMode.AFTER, True)),
    (("underneath",), ("z", PlacementMode.BEFORE, True)),
    (("beneath",), ("z", PlacementMode.BEFORE, True)),
    (("under",), ("z", PlacementMode.BEFORE, True)),
)
"""Relationship phrases, longest first: (axis, mode, contact). A contact relationship has gap zero and takes none.

In the SDK frame: right is +X, in front is +Y (forward), above is +Z. ``after`` puts the moved object's minimum
at the reference's maximum plus the gap, ``before`` its maximum at the reference's minimum minus the gap."""

SIDES = MappingProxyType(
    {
        "left": ("x", PlacementMode.MIN), "right": ("x", PlacementMode.MAX),
        "back": ("y", PlacementMode.MIN), "front": ("y", PlacementMode.MAX),
        "bottom": ("z", PlacementMode.MIN), "top": ("z", PlacementMode.MAX),
    }
)  # fmt: skip
"""Sides for ``align <object> with the <side> of <object>``: which bound is made flush."""

UNSUPPORTED_RELATIONSHIPS = frozenset(
    {
        "next", "beside", "besides", "near", "nearby", "inside", "within", "around", "between", "against", "over",
        "across", "outside", "adjacent", "touching", "opposite", "facing", "alongside", "among", "surrounding",
    }
)  # fmt: skip
"""Relationship words that are recognised but not supported, so they get ``unsupported_relationship``."""

_CENTERED = frozenset({"centered", "centred"})
_RELATION_WORDS = (
    frozenset(words[0] for words, _ in RELATIONSHIPS if words[0] not in ("to", "in")) | {"right", "left", "front"} | _CENTERED | UNSUPPORTED_RELATIONSHIPS
)
"""Words that make a ``place`` statement a placement rather than a creation. No valid creation contains one
outside its name (``in`` is not one of them: it is also the inch)."""

_SIDE_NOUNS = frozenset({"side", "sides", "face", "faces", "edge", "edges", "surface", "surfaces"})
_ARTICLES = frozenset({"a", "an", "one"})
_CONNECTORS = frozenset({"and", "with", "of", "the", "a", "an", "is", "are", "measuring", "dimensions", "size", "has", "having"})
_UNIT_STATEMENT_WORDS = frozenset({"units", "unit", "use", "all", "dimensions", "lengths", "values", "are", "in", "is", "the", "default", "set", "to"})
_NAME_PATTERN_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_-")
MAX_NAME_LENGTH = 40

_RESERVED = (
    CREATE_VERBS | MOVE_VERBS | ROTATE_VERBS | SCALE_VERBS | SUBTRACT_VERBS | UNION_VERBS | INTERSECT_VERBS
    | _ARTICLES | _CONNECTORS | _UNIT_STATEMENT_WORDS | frozenset(UNITS) | frozenset(ANGLE_UNITS) | frozenset(AXES)
    | frozenset(DIRECTIONS) | frozenset(ADJECTIVES)
    | frozenset(words[0] for words, _ in SHAPE_WORDS if len(words) == 1) | frozenset(words[0] for words, _ in PARAMETERS if len(words) == 1)
    | frozenset({"it", "named", "called", "by", "from", "into", "as", "along", "about", "around", "on", "to", "axis", "times",
                "factor", "uniformly", "clockwise", "counterclockwise", "anticlockwise", "then", "at"})
)  # fmt: skip
"""Words that cannot be object names. Words that appear only inside a phrase (``base`` of ``base radius``) can be."""


# -- results ----------------------------------------------------------------------------------------


class InstructionAction(StrEnum):
    """What one statement does."""

    CREATE = "create"
    MOVE = "move"
    ROTATE = "rotate"
    SCALE = "scale"
    SUBTRACT = "subtract"
    UNION = "union"
    INTERSECT = "intersect"
    PLACE = "place"
    SET_UNIT = "set_unit"


class InterpretedValue(ContractModel):
    """One value the parser read: as given, and as it enters the document."""

    name: str = Field(description="The parameter, for example 'length', 'offset_z', 'angle' or 'factor_x'.")
    value: float = Field(description="The value in the document: lengths in the document's unit, angles in radians, factors as numbers.")
    unit: LengthUnit | None = Field(default=None, description="The document unit for lengths; None for angles and factors.")
    given: str = Field(description="The value as written, with its unit, for example '100 mm' or '90 deg'.")


class InterpretedStatement(ContractModel):
    """What one statement was understood to ask for."""

    index: int = Field(description="Position of the statement, from 0.")
    start: int = Field(description="Offset of its first character in the input.")
    end: int = Field(description="Offset after its last character.")
    action: InstructionAction = Field(description="What the statement does.")
    object: str | None = Field(default=None, description="The object created or changed. None for a unit statement.")
    shape: str | None = Field(default=None, description="The shape of a created object, a key of SHAPES.")
    operands: tuple[str, ...] = Field(default=(), description="The objects a Boolean combines, in order.")
    axis: str | None = Field(default=None, description="The rotation axis: 'x', 'y' or 'z'.")
    unit: LengthUnit | None = Field(default=None, description="The default unit a unit statement sets.")
    reference: str | None = Field(default=None, description="For a placement, the object it is measured against.")
    placement: tuple[AxisPlacement, ...] = Field(default=(), description="For a placement, its rules in x, y, z order, distances in the document's unit.")
    values: tuple[InterpretedValue, ...] = Field(default=(), description="The values read, in a fixed order.")
    node_id: str | None = Field(default=None, description="The id of the document node the statement produced.")


class InstructionLimits(ContractModel):
    """Bounds of one parse."""

    max_characters: int = Field(default=20_000, strict=True, ge=1, description="Longest accepted text.")
    max_statements: int = Field(default=500, strict=True, ge=1, description="Most statements.")
    max_objects: int = Field(default=200, strict=True, ge=1, description="Most objects created.")


class InstructionParseResult(ContractModel):
    """The outcome of ``parse_instructions``."""

    unit: LengthUnit | None = Field(default=None, description="The document unit, when one was determined.")
    statements: tuple[InterpretedStatement, ...] = Field(default=(), description="The statements understood, in order.")
    document: GeometryDocument | None = Field(default=None, description="The validated geometry specification; None if there is any error.")
    diagnostics: tuple[InstructionDiagnostic, ...] = Field(default=(), description="Every problem found, in order.")
    compiler_diagnostics: tuple[CompilerDiagnostic, ...] = Field(default=(), description="The compiler's errors and warnings for the document.")

    @property
    def ok(self) -> bool:
        """Whether a valid document was produced."""
        return self.document is not None

    def document_or_raise(self) -> GeometryDocument:
        """The document.

        Raises:
            InstructionError: With every diagnostic, if the instructions were rejected.
        """
        if self.document is None:
            raise InstructionError(self.diagnostics)
        return self.document


# -- parsing ----------------------------------------------------------------------------------------


class _Reject(Exception):
    def __init__(self, diagnostic: InstructionDiagnostic) -> None:
        self.diagnostic = diagnostic


class _Skip(Exception):
    """The statement depends on an object whose creation failed; that failure is already reported."""


@dataclass
class _Length:
    value: float
    unit: LengthUnit
    given: str
    start: int
    end: int


@dataclass
class _Object:
    name: str
    shape: str
    node: str
    steps: int = 0


@dataclass
class _State:
    default_unit: LengthUnit | None
    document_unit: LengthUnit | None
    limits: InstructionLimits
    live: dict[str, _Object] = field(default_factory=dict)
    consumed: set[str] = field(default_factory=set)
    failed: set[str] = field(default_factory=set)
    used_names: set[str] = field(default_factory=set)
    counters: dict[str, int] = field(default_factory=dict)
    nodes: list[GeometryNode] = field(default_factory=list)
    order: list[str] = field(default_factory=list)
    last: str | None = None
    last_failed: bool = False


class _Cursor:
    """Read the tokens of one statement."""

    def __init__(self, statement: Statement, text: str) -> None:
        self.statement = statement
        self.text = text
        self.tokens = statement.tokens
        self.i = 0

    def peek(self, offset: int = 0) -> Token | None:
        j = self.i + offset
        return self.tokens[j] if j < len(self.tokens) else None

    def word(self, offset: int = 0) -> str | None:
        token = self.peek(offset)
        return token.text if token is not None and token.kind == WORD else None

    def symbol(self, offset: int = 0) -> str | None:
        token = self.peek(offset)
        return token.text if token is not None and token.kind == SYMBOL else None

    def take(self) -> Token:
        token = self.tokens[self.i]
        self.i += 1
        return token

    def done(self) -> bool:
        return self.i >= len(self.tokens)

    def match_words[M](self, phrases: tuple[tuple[tuple[str, ...], M], ...]) -> tuple[M, Token, Token] | None:
        """The longest phrase at the cursor: (meaning, first token, last token), consuming it."""
        for words, meaning in phrases:
            if all(self.word(k) == w for k, w in enumerate(words)):
                first = self.peek()
                assert first is not None
                self.i += len(words)
                return meaning, first, self.tokens[self.i - 1]
        return None

    def number_ahead(self, offset: int = 0) -> bool:
        """Whether a number, or a sign and a number, starts ``offset`` tokens ahead."""
        token = self.peek(offset)
        if token is not None and token.kind == SYMBOL and token.text in ("-", "+"):
            token = self.peek(offset + 1)
        return token is not None and token.kind == NUMBER

    def fail(self, code: InstructionErrorCode, detail: str, token: Token | None = None, last: Token | None = None) -> NoReturn:
        token = token if token is not None else (self.peek() or self.tokens[-1])
        last = last if last is not None else token
        raise _Reject(
            make_diagnostic(
                code,
                statement=self.statement.index,
                start=token.start,
                end=last.end,
                found=self.text[token.start : last.end],
                detail=detail,
            )
        )


def _number_text(value: float) -> str:
    """``100`` for whole numbers, ``2.5`` otherwise: the shortest exact text."""
    if value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return repr(value)


class _Parser:
    def __init__(self, text: str, state: _State) -> None:
        self.text = text
        self.state = state
        self.interpreted: list[InterpretedStatement] = []

    # -- values ---------------------------------------------------------------------------------

    def signed_number(self, cur: _Cursor) -> tuple[float, Token, Token] | None:
        sign = 1.0
        first = cur.peek()
        if cur.symbol() in ("-", "+") and cur.number_ahead(1):
            sign = -1.0 if cur.take().text == "-" else 1.0
        token = cur.peek()
        if token is None or token.kind != NUMBER:
            return None
        cur.take()
        assert token.value is not None and first is not None
        value = sign * token.value
        if not math.isfinite(value):
            cur.fail(_E.INVALID_DIMENSION, "the number is too large", first, token)
        return value, first, token

    def length(self, cur: _Cursor, *, positive: bool, what: str, unit_override: LengthUnit | None = None) -> _Length:
        number = self.signed_number(cur)
        if number is None:
            cur.fail(_E.UNSUPPORTED_INSTRUCTION, f"expected a number for {what}")
        value, first, last = number
        unit_word = cur.word()
        unit: LengthUnit | None = None
        if unit_word is not None and unit_word in UNITS:
            unit = UNITS[unit_word]
            last = cur.take()
        elif unit_word in ANGLE_UNITS or cur.symbol() == "°":
            cur.fail(_E.INVALID_UNIT, f"{what} is a length, not an angle", first, cur.peek())
        if unit is None:
            unit = unit_override or self.state.default_unit
            if unit is None:
                cur.fail(_E.MISSING_UNIT, f"give a unit for {what}, for example '{_number_text(value)} mm', or set one with 'units: mm'", first, last)
        if positive and not value > 0:
            cur.fail(_E.INVALID_DIMENSION, f"{what} must be greater than zero", first, last)
        if self.state.document_unit is None:
            self.state.document_unit = unit
        return _Length(value, unit, f"{_number_text(value)} {unit.value}", first.start, last.end)

    def to_document(self, cur: _Cursor, length: _Length, what: str) -> float:
        target = self.state.document_unit
        assert target is not None
        if length.unit == target:
            return length.value
        try:
            converted = convert_length(length.value, length.unit, target)
        except ValueError:
            cur.fail(_E.INVALID_DIMENSION, f"{what} is out of range after conversion to {target.value}")
        if length.value != 0 and converted == 0:
            cur.fail(_E.INVALID_DIMENSION, f"{what} is too small to represent in {target.value}")
        return converted

    # -- names and references -------------------------------------------------------------------

    def new_name(self, cur: _Cursor, token: Token) -> str:
        name = token.text
        valid = (
            token.kind == WORD
            and name[0].isalpha()
            and len(name) <= MAX_NAME_LENGTH
            and set(name) <= _NAME_PATTERN_CHARS
            and name not in _RESERVED
        )
        if not valid:
            cur.fail(_E.INVALID_NAME, f"a name is a letter followed by letters, digits, '_' or '-', at most {MAX_NAME_LENGTH} characters, and not a reserved word", token)
        if name in self.state.used_names:
            cur.fail(_E.DUPLICATE_NAME, f"'{name}' is already used", token)
        return name

    def auto_name(self, shape: str) -> str:
        count = self.state.counters.get(shape, 0)
        while True:
            count += 1
            name = f"{shape}_{count}"
            if name not in self.state.used_names:
                self.state.counters[shape] = count
                return name

    def reference(self, cur: _Cursor) -> str:
        """An object reference: ``it``, ``the <shape>``, ``the <name>`` or ``<name>``."""
        token = cur.peek()
        if token is None:
            cur.fail(_E.MISSING_PARAMETER, "name the object, for example 'it', 'the box' or its name")
        if token.kind == WORD and token.text == "it":
            cur.take()
            if self.state.last_failed:
                raise _Skip
            if self.state.last is None or self.state.last not in self.state.live:
                if self.state.last in self.state.consumed:
                    cur.fail(_E.CONSUMED_REFERENCE, f"'it' is '{self.state.last}', which a Boolean already used", token)
                cur.fail(_E.UNKNOWN_REFERENCE, "'it' refers to the object of the previous statement, and there is none", token)
            return self.state.last
        if token.kind == WORD and token.text == "the":
            cur.take()
            token = cur.peek()
            if token is None:
                cur.fail(_E.MISSING_PARAMETER, "name the object after 'the'")
        if token.kind == WORD and token.text in self.state.failed and token.text not in self.state.live:
            raise _Skip  # the name of an object whose creation failed (possibly a reserved word): already reported
        if token.kind == WORD and token.text not in self.state.live:
            # A shape word ("the box", or just "box") refers to the one live object of that shape. Shape
            # words are reserved, so they are never object names.
            shape_match = cur.match_words(SHAPE_WORDS)
            if shape_match is not None:
                shape, first, last = shape_match
                live = [o.name for o in self.state.live.values() if o.shape == shape]
                if len(live) == 1:
                    return live[0]
                if len(live) > 1:
                    cur.fail(_E.AMBIGUOUS_REFERENCE, f"there are {len(live)} {shape} objects ({', '.join(live)}); use a name", first, last)
                if self.state.failed:
                    raise _Skip
                cur.fail(_E.UNKNOWN_REFERENCE, f"there is no {shape}", first, last)
        if token.kind != WORD:
            cur.fail(_E.UNSUPPORTED_INSTRUCTION, "expected an object: 'it', 'the box' or a name", token)
        cur.take()
        name = token.text
        if name in self.state.live:
            return name
        if name in self.state.consumed:
            cur.fail(_E.CONSUMED_REFERENCE, f"'{name}' was already used by a Boolean", token)
        if name in self.state.failed:
            raise _Skip
        cur.fail(_E.UNKNOWN_REFERENCE, f"there is no object named '{name}'", token)

    # -- statements ------------------------------------------------------------------------------

    def statement(self, statement: Statement) -> None:
        cur = _Cursor(statement, self.text)
        first = cur.word()
        handlers: dict[frozenset[str], Callable[[_Cursor], None]] = {
            MOVE_VERBS: self.move,
            ROTATE_VERBS: self.rotate,
            SCALE_VERBS: self.scale,
            SUBTRACT_VERBS: self.subtract,
            UNION_VERBS: lambda c: self.combine(c, BooleanOperation.UNION, InstructionAction.UNION),
            INTERSECT_VERBS: lambda c: self.combine(c, BooleanOperation.INTERSECTION, InstructionAction.INTERSECT),
        }
        for verbs, handler in handlers.items():
            if first in verbs:
                cur.take()
                handler(cur)
                return
        placement: dict[frozenset[str], Callable[[_Cursor], None]] = {PLACE_VERBS: self.place, CENTER_VERBS: self.center, ALIGN_VERBS: self.align}
        for verbs, handler in placement.items():
            if first in verbs and self.is_placement(cur):
                cur.take()
                if cur.done():
                    cur.fail(_E.MISSING_PARAMETER, "name the object to place, for example 'place post on top of base'", cur.tokens[0])
                handler(cur)
                return
        if first in CREATE_VERBS:
            cur.take()
            self.create(cur)
            return
        if first in _ARTICLES or first == "another" or cur.number_ahead():
            self.create(cur)
            return
        if first is not None and any(first == words[0] for words, _ in SHAPE_WORDS):
            self.create(cur)
            return
        if first in _UNIT_STATEMENT_WORDS:
            self.set_unit(cur)
            return
        if first in UNSUPPORTED_SHAPES:
            cur.fail(_E.UNSUPPORTED_SHAPE, f"'{first}' is not a supported shape; supported: {', '.join(SHAPES)}")
        cur.fail(_E.UNSUPPORTED_INSTRUCTION, "a statement starts with create, move, rotate, scale, place, center, align, subtract, combine, intersect or units", cur.peek())

    def record(self, cur: _Cursor, **fields: object) -> None:
        self.interpreted.append(
            InterpretedStatement(index=cur.statement.index, start=cur.statement.start, end=cur.statement.end, **fields)  # type: ignore[arg-type]
        )

    def set_unit(self, cur: _Cursor) -> None:
        words = [t for t in cur.tokens if not (t.kind == SYMBOL and t.text in (":", "="))]
        last = words[-1] if words else None
        if last is None or last.kind != WORD or last.text not in UNITS:
            cur.fail(_E.UNSUPPORTED_INSTRUCTION, "a unit statement ends with a length unit, for example 'units: mm'", last)
        for token in words[:-1]:
            if token.kind != WORD or token.text not in _UNIT_STATEMENT_WORDS:
                cur.fail(_E.UNSUPPORTED_INSTRUCTION, "write a unit statement as 'units: mm', 'use inches' or 'all dimensions in cm'", token)
        unit = UNITS[last.text]
        self.state.default_unit = unit
        self.record(cur, action=InstructionAction.SET_UNIT, unit=unit)

    # create -------------------------------------------------------------------------------------

    def create(self, cur: _Cursor) -> None:
        statement_name_token: Token | None = None
        # The name, when one is given, is reserved even if the statement fails, so later references do
        # not produce a second error for the same mistake.
        for k, token in enumerate(cur.tokens[:-1]):
            if token.kind == WORD and token.text in ("named", "called"):
                statement_name_token = cur.tokens[k + 1]
        try:
            self._create(cur)
        except _Reject:
            if statement_name_token is not None and statement_name_token.kind == WORD:
                self.state.failed.add(statement_name_token.text)
            self.state.last_failed = True
            raise

    def _create(self, cur: _Cursor) -> None:
        if cur.word() in _ARTICLES or cur.word() == "another":  # "another" is an article here only; it stays a valid name
            cur.take()
        lengths: dict[str, _Length] = {}
        tokens_of: dict[str, tuple[Token, Token]] = {}
        pre: list[_Length] = []
        if cur.number_ahead():
            pre = self.dimension_group(cur)
        shape_match = cur.match_words(SHAPE_WORDS)
        if shape_match is None:
            token = cur.peek()
            word = cur.word()
            if word is not None and (word in UNSUPPORTED_SHAPES or word not in _RESERVED):
                cur.fail(_E.UNSUPPORTED_SHAPE, f"'{word}' is not a supported shape; supported: {', '.join(SHAPES)}", token)
            cur.fail(_E.UNSUPPORTED_INSTRUCTION, f"expected a shape: {', '.join(SHAPES)}", token)
        shape, shape_first, shape_last = shape_match
        name: str | None = None
        if pre:
            self.assign_group(cur, shape, pre, lengths, tokens_of, shape_first)
        while not cur.done():
            word = cur.word()
            if word in ("named", "called"):
                name_word = cur.take()
                token = cur.peek()
                if token is None:
                    cur.fail(_E.INVALID_NAME, "give a name after 'named'", name_word)
                if name is not None:
                    cur.fail(_E.CONFLICTING_PARAMETER, "the object is named twice", token)
                name = self.new_name(cur, cur.take())
                continue
            if word in _CONNECTORS or cur.symbol() in (",", ":", "="):
                cur.take()
                continue
            matched = cur.match_words(PARAMETERS)
            if matched is not None:
                parameter, first, last = matched
                while cur.word() in ("of", "is", "at") or cur.symbol() in ("=", ":"):
                    cur.take()
                value = self.length(cur, positive=True, what=parameter.replace("_", " "))
                self.assign(cur, shape, parameter, value, lengths, tokens_of, first, last)
                continue
            token = cur.peek()
            if token is not None and cur.number_ahead():
                group = self.dimension_group(cur)
                if len(group) > 1:
                    self.assign_group(cur, shape, group, lengths, tokens_of, token)
                    continue
                adjective = cur.word()
                after = cur.match_words(PARAMETERS)
                if after is None and adjective is not None and adjective in ADJECTIVES:
                    word_token = cur.take()
                    after = (ADJECTIVES[adjective], word_token, word_token)
                if after is None and shape == "cube":
                    # "a cube of size 5 mm" ("size" is a connector): a cube's one value is its side.
                    self.assign(cur, shape, "side", group[0], lengths, tokens_of, token, token)
                    continue
                if after is None:
                    cur.fail(_E.UNSUPPORTED_INSTRUCTION, "say which dimension a value is, for example 'radius 5 mm'", token)
                parameter, _, last = after
                self.assign(cur, shape, parameter, group[0], lengths, tokens_of, token, last)
                continue
            if word in UNITS or word in ANGLE_UNITS:
                cur.fail(_E.UNSUPPORTED_INSTRUCTION, "a unit must follow a number", token)
            if word is not None and any(word == words[0] for words, _ in SHAPE_WORDS):
                cur.fail(_E.UNSUPPORTED_INSTRUCTION, "create one object per statement", token)
            if word is not None and word in _RELATION_WORDS:
                cur.fail(_E.UNSUPPORTED_INSTRUCTION, "create the object first, then place it in another statement: 'a 10 mm cube named c. place c on top of base'", token)
            cur.fail(_E.UNSUPPORTED_PARAMETER if word is not None else _E.UNSUPPORTED_INSTRUCTION,
                     f"the parameters of a {shape} are: {self.describe(shape)}", token)  # fmt: skip
        self.check_required(cur, shape, lengths, shape_first, shape_last)
        if len(self.state.live) + len(self.state.consumed) >= self.state.limits.max_objects:
            cur.fail(_E.LIMIT_EXCEEDED, f"more than {self.state.limits.max_objects} objects", shape_first)
        if name is None:
            name = self.auto_name(shape)
        node, values = self.build_primitive(cur, shape, name, lengths, shape_first)
        self.state.used_names.add(name)
        self.state.live[name] = _Object(name, shape, node.id)
        self.state.nodes.append(node)
        self.state.order.append(name)
        self.state.last, self.state.last_failed = name, False
        self.record(cur, action=InstructionAction.CREATE, object=name, shape=shape, values=values, node_id=node.id)

    def dimension_group(self, cur: _Cursor) -> list[_Length]:
        """``a [unit] x b [unit] x c unit`` or a single length; a trailing unit applies to unitless members."""
        raw: list[tuple[float, LengthUnit | None, Token, Token]] = []
        while True:
            number = self.signed_number(cur)
            if number is None:
                cur.fail(_E.UNSUPPORTED_INSTRUCTION, "expected a number after 'x'")
            value, first, last = number
            unit: LengthUnit | None = None
            if cur.word() in UNITS:
                unit = UNITS[cur.word()]  # type: ignore[index]
                last = cur.take()
            raw.append((value, unit, first, last))
            if cur.symbol() == "x" or (cur.word() == "x" and cur.number_ahead(1)):
                cur.take()
                continue
            break
        trailing = raw[-1][1]
        group: list[_Length] = []
        for value, unit, first, last in raw:
            effective = unit or trailing or self.state.default_unit
            if effective is None:
                cur.fail(_E.MISSING_UNIT, "give a unit, for example '100 x 50 x 30 mm'", first, last)
            if not value > 0:
                cur.fail(_E.INVALID_DIMENSION, "a dimension must be greater than zero", first, last)
            if self.state.document_unit is None:
                self.state.document_unit = effective
            group.append(_Length(value, effective, f"{_number_text(value)} {effective.value}", first.start, last.end))
        return group

    def assign_group(
        self, cur: _Cursor, shape: str, group: list[_Length], lengths: dict[str, _Length],
        tokens_of: dict[str, tuple[Token, Token]], token: Token,
    ) -> None:  # fmt: skip
        if len(group) == 1 and shape == "cube":
            self.assign(cur, shape, "side", group[0], lengths, tokens_of, token, token)
            return
        if len(group) == 2 and shape == "plate":
            # "a plane of 100 x 50 mm": length and width; the missing thickness is then reported.
            for parameter, value in zip(("length", "width"), group, strict=True):
                self.assign(cur, shape, parameter, value, lengths, tokens_of, token, token)
            return
        if len(group) == 3 and shape in ("box", "plate"):
            names = ("length", "width", "height") if shape == "box" else ("length", "width", "thickness")
            for parameter, value in zip(names, group, strict=True):
                self.assign(cur, shape, parameter, value, lengths, tokens_of, token, token)
            return
        if len(group) == 1:
            cur.fail(_E.UNSUPPORTED_INSTRUCTION, f"say which dimension the value is, for example 'radius {group[0].given}'", token)
        cur.fail(_E.UNSUPPORTED_PARAMETER, f"'a x b x c' gives length, width and {'thickness' if shape == 'plate' else 'height'} of a box or plate only", token)

    def assign(
        self, cur: _Cursor, shape: str, parameter: str, value: _Length, lengths: dict[str, _Length],
        tokens_of: dict[str, tuple[Token, Token]], first: Token, last: Token,
    ) -> None:  # fmt: skip
        parameter = _SHAPE_ALIASES.get(shape, {}).get(parameter, parameter)
        groups = SHAPES[shape]
        group = next((g for g in groups if parameter in g), None)
        if group is None:
            hint = " (use length for X, width for Y and height for Z)" if parameter == "depth" else ""
            cur.fail(_E.UNSUPPORTED_PARAMETER, f"a {shape} has no {parameter.replace('_', ' ')}{hint}; its parameters are: {self.describe(shape)}", first, last)
        given = [p for p in group if p in lengths]
        if given:
            detail = f"{parameter.replace('_', ' ')} is given twice" if given[0] == parameter else (
                f"give either {given[0].replace('_', ' ')} or {parameter.replace('_', ' ')}, not both"
            )
            cur.fail(_E.CONFLICTING_PARAMETER, detail, first, last)
        lengths[parameter] = value
        tokens_of[parameter] = (first, last)

    def describe(self, shape: str) -> str:
        return "; ".join(" or ".join(p.replace("_", " ") for p in group) for group in SHAPES[shape])

    def check_required(self, cur: _Cursor, shape: str, lengths: dict[str, _Length], first: Token, last: Token) -> None:
        missing = [" or ".join(p.replace("_", " ") for p in group) for group in SHAPES[shape] if not any(p in lengths for p in group)]
        if missing:
            extra = " (a plane is generated as a thin plate, so it needs a thickness)" if shape == "plate" and "thickness" in missing else ""
            cur.fail(_E.MISSING_PARAMETER, f"a {shape} needs {', '.join(missing)}{extra}", first, last)

    def build_primitive(self, cur: _Cursor, shape: str, name: str, lengths: dict[str, _Length], token: Token) -> tuple[GeometryNode, tuple[InterpretedValue, ...]]:
        unit = self.state.document_unit
        assert unit is not None
        doc = {p: self.to_document(cur, v, p.replace("_", " ")) for p, v in lengths.items()}

        def value(parameter: str, number: float) -> InterpretedValue:
            return InterpretedValue(name=parameter, value=number, unit=unit, given=lengths[parameter].given)

        values = tuple(value(p, doc[p]) for group in SHAPES[shape] for p in group if p in doc)
        annotation = SourceAnnotation(label=name, source=f"statement {cur.statement.index}: {shape}")
        if "diameter" in doc:
            doc["radius"] = doc["diameter"] / 2
        if "outer_diameter" in doc:
            doc["outer_radius"] = doc["outer_diameter"] / 2
        if "inner_diameter" in doc:
            doc["inner_radius"] = doc["inner_diameter"] / 2
        if "wall_thickness" in doc:
            inner = doc["outer_radius"] - doc["wall_thickness"]
            if not inner > 0:
                cur.fail(_E.INVALID_DIMENSION, "the wall thickness must be less than the outer radius", token)
            doc["inner_radius"] = inner
        node: GeometryNode
        if shape in ("box", "plate"):
            z = doc["height"] if shape == "box" else doc["thickness"]
            node = BoxNode(id=name, size_x=doc["length"], size_y=doc["width"], size_z=z, annotation=annotation)
        elif shape == "cube":
            node = BoxNode(id=name, size_x=doc["side"], size_y=doc["side"], size_z=doc["side"], annotation=annotation)
        elif shape == "cylinder":
            node = CylinderNode(id=name, radius=doc["radius"], height=doc["height"], annotation=annotation)
        elif shape == "sphere":
            node = SphereNode(id=name, radius=doc["radius"], annotation=annotation)
        elif shape == "cone":
            node = ConeNode(id=name, radius=doc["radius"], height=doc["height"], annotation=annotation)
        else:
            if not doc["inner_radius"] < doc["outer_radius"]:
                cur.fail(_E.INVALID_DIMENSION, "the inner radius must be less than the outer radius", token)
            node = TubeNode(id=name, outer_radius=doc["outer_radius"], inner_radius=doc["inner_radius"], height=doc["height"], annotation=annotation)
        return node, values

    # transforms -----------------------------------------------------------------------------------

    def transformed(self, cur: _Cursor, name: str, action: InstructionAction, make: Callable[[str, str], GeometryNode],
                    values: tuple[InterpretedValue, ...], axis: str | None = None, **extra: object) -> None:  # fmt: skip
        target = self.state.live[name]
        target.steps += 1
        node_id = f"{name}.{action.value}{target.steps}"
        node = make(node_id, target.node)
        self.state.nodes.append(node)
        target.node = node_id
        self.state.last, self.state.last_failed = name, False
        self.record(cur, action=action, object=name, values=values, node_id=node_id, axis=axis, **extra)

    def axis_word(self, cur: _Cursor) -> tuple[int, Token] | None:
        word = cur.word()
        if word is not None and word in AXES:
            token = cur.take()
            if cur.word() == "axis":
                cur.take()
            return AXES[word], token
        return None

    def move(self, cur: _Cursor) -> None:
        name = self.reference(cur)
        if cur.word() == "to":
            cur.fail(_E.UNSUPPORTED_INSTRUCTION, "only relative moves are supported, for example 'move it by 10 mm along x' or 'move it up 5 mm'")
        components: list[_Length | None] = [None, None, None]
        signs = [1.0, 1.0, 1.0]
        labels: list[str | None] = [None, None, None]

        def put(axis: int, length: _Length, sign: float, token: Token, label: str | None = None) -> None:
            if components[axis] is not None:
                cur.fail(_E.CONFLICTING_PARAMETER, f"the {'xyz'[axis]} distance is given twice", token)
            components[axis], signs[axis], labels[axis] = length, sign, label

        while not cur.done():
            token = cur.peek()
            assert token is not None
            word = cur.word()
            if word in ("by", "and", "of", "along", "in", "on", "the") or cur.symbol() in (",", ":", "="):
                cur.take()
                continue
            if word is not None and word in DIRECTIONS:
                axis, sign = DIRECTIONS[word]
                cur.take()
                while cur.word() == "by":
                    cur.take()
                put(axis, self.length(cur, positive=False, what=f"the {word} distance"), sign, token, word)
                continue
            axis_match = self.axis_word(cur)
            if axis_match is not None:
                while cur.word() in ("by", "of") or cur.symbol() in ("=", ":"):
                    cur.take()
                put(axis_match[0], self.length(cur, positive=False, what=f"the {'xyz'[axis_match[0]]} distance"), 1.0, token)
                continue
            if cur.symbol() == "(":
                self.vector(cur, put)
                continue
            if cur.number_ahead():
                length = self.length(cur, positive=False, what="the distance")
                while cur.word() in ("along", "in", "on", "the"):
                    cur.take()
                direction = cur.word()
                if direction is not None and direction in DIRECTIONS:
                    axis, sign = DIRECTIONS[direction]
                    put(axis, length, sign, cur.take(), direction)
                    continue
                axis_match = self.axis_word(cur)
                if axis_match is None:
                    cur.fail(_E.MISSING_PARAMETER, "say where to move: along x, y or z, or up, down, left, right, forward or back", token)
                put(axis_match[0], length, 1.0, token)
                continue
            cur.fail(_E.UNSUPPORTED_INSTRUCTION, "a move is 'by x 10 mm, y 0 mm, z 5 mm', 'by (10, 0, 5) mm', '10 mm along x' or 'up 5 mm'", token)
        if all(c is None for c in components):
            cur.fail(_E.MISSING_PARAMETER, "give a distance, for example 'move it up 10 mm'", cur.tokens[0], cur.tokens[-1])
        offset = [0.0, 0.0, 0.0]
        values: list[InterpretedValue] = []
        for axis, component in enumerate(components):
            if component is not None:
                offset[axis] = signs[axis] * self.to_document(cur, component, f"the {'xyz'[axis]} distance") + 0.0
                given = component.given if labels[axis] is None else f"{labels[axis]} {component.given}"
                values.append(InterpretedValue(name=f"offset_{'xyz'[axis]}", value=offset[axis], unit=self.state.document_unit, given=given))
        vector = Vector3D(x=offset[0], y=offset[1], z=offset[2])
        self.transformed(cur, name, InstructionAction.MOVE, lambda node_id, source: TranslateNode(id=node_id, input=source, offset=vector), tuple(values))

    def vector(self, cur: _Cursor, put: Callable[[int, _Length, float, Token], None]) -> None:
        opening = cur.take()
        raw: list[tuple[float, LengthUnit | None, Token, Token]] = []
        while True:
            number = self.signed_number(cur)
            if number is None:
                cur.fail(_E.UNSUPPORTED_INSTRUCTION, "a vector is '(x, y, z)' with three numbers", cur.peek() or opening)
            value, first, last = number
            unit = None
            if cur.word() in UNITS:
                unit = UNITS[cur.word()]  # type: ignore[index]
                last = cur.take()
            raw.append((value, unit, first, last))
            if cur.symbol() == ",":
                cur.take()
                continue
            break
        if cur.symbol() != ")" or len(raw) != 3:
            cur.fail(_E.UNSUPPORTED_INSTRUCTION, "a vector is '(x, y, z)' with three numbers", opening)
        closing = cur.take()
        trailing: LengthUnit | None = None
        if cur.word() in UNITS:
            trailing = UNITS[cur.word()]  # type: ignore[index]
            cur.take()
        for axis, (value, unit, first, last) in enumerate(raw):
            effective = unit or trailing or self.state.default_unit
            if effective is None:
                cur.fail(_E.MISSING_UNIT, "give a unit, for example '(10, 0, 5) mm'", opening, closing)
            if self.state.document_unit is None:
                self.state.document_unit = effective
            put(axis, _Length(value, effective, f"{_number_text(value)} {effective.value}", first.start, last.end), 1.0, first)

    def rotate(self, cur: _Cursor) -> None:
        name = self.reference(cur)
        angle: tuple[float, str] | None = None
        axis: int | None = None
        sign = 1.0
        while not cur.done():
            token = cur.peek()
            assert token is not None
            word = cur.word()
            if word in ("by", "about", "around", "on", "along", "the", "and", "through") or cur.symbol() == ",":
                cur.take()
                continue
            if word == "clockwise":
                cur.take()
                sign = -1.0
                continue
            if word in ("counterclockwise", "anticlockwise", "counter-clockwise", "anti-clockwise"):
                cur.take()
                continue
            axis_match = self.axis_word(cur)
            if axis_match is not None:
                if axis is not None:
                    cur.fail(_E.CONFLICTING_PARAMETER, "the axis is given twice", token)
                axis = axis_match[0]
                continue
            number = self.signed_number(cur)
            if number is not None:
                if angle is not None:
                    cur.fail(_E.CONFLICTING_PARAMETER, "the angle is given twice", token)
                value, first, last = number
                unit_word = cur.word()
                if cur.symbol() == "°":
                    cur.take()
                    angle = (value, "deg")
                elif unit_word is not None and unit_word in ANGLE_UNITS:
                    cur.take()
                    angle = (value, ANGLE_UNITS[unit_word])
                elif unit_word in UNITS:
                    cur.fail(_E.INVALID_UNIT, "an angle needs degrees or radians, not a length unit", first, cur.peek())
                else:
                    cur.fail(_E.MISSING_UNIT, "give the angle in degrees or radians, for example '90 degrees'", first, last)
                continue
            cur.fail(_E.UNSUPPORTED_INSTRUCTION, "a rotation is '<angle> degrees about the x, y or z axis'", token)
        if angle is None:
            cur.fail(_E.MISSING_PARAMETER, "give an angle, for example '90 degrees'", cur.tokens[0], cur.tokens[-1])
        if axis is None:
            cur.fail(_E.MISSING_PARAMETER, "give the axis: about the x, y or z axis", cur.tokens[0], cur.tokens[-1])
        value, kind = angle
        radians = sign * (math.radians(value) if kind == "deg" else value) + 0.0
        if not math.isfinite(radians):
            cur.fail(_E.INVALID_DIMENSION, "the angle is too large", cur.tokens[0], cur.tokens[-1])
        direction = [0.0, 0.0, 0.0]
        direction[axis] = 1.0
        values = (InterpretedValue(name="angle", value=radians, given=f"{'-' if sign < 0 else ''}{_number_text(value)} {kind}"),)
        self.transformed(
            cur, name, InstructionAction.ROTATE,
            lambda node_id, source: RotateNode(id=node_id, input=source, axis=Vector3D(x=direction[0], y=direction[1], z=direction[2]), angle=radians),
            values, axis="xyz"[axis],
        )  # fmt: skip

    def factor(self, cur: _Cursor, what: str) -> tuple[float, str]:
        number = self.signed_number(cur)
        if number is None:
            cur.fail(_E.UNSUPPORTED_INSTRUCTION, f"expected a number for {what}")
        value, first, last = number
        given = _number_text(value)
        if cur.symbol() == "%":
            cur.take()
            given += "%"
            value = value / 100
        elif cur.word() in UNITS or cur.word() in ANGLE_UNITS:
            cur.fail(_E.INVALID_UNIT, f"{what} is a plain number and has no unit", first, cur.peek())
        if cur.word() == "times" or cur.symbol() == "x" or (cur.word() == "x" and not cur.number_ahead(1)):
            cur.take()
        if value == 0:
            cur.fail(_E.INVALID_DIMENSION, f"{what} must not be zero", first, last)
        return value, given

    def scale(self, cur: _Cursor) -> None:
        name = self.reference(cur)
        factors: list[tuple[float, str] | None] = [None, None, None]
        uniform: tuple[float, str] | None = None
        while not cur.done():
            token = cur.peek()
            assert token is not None
            word = cur.word()
            if word in ("by", "a", "factor", "of", "and", "uniformly", "the", "along", "in") or cur.symbol() in (",", ":", "="):
                cur.take()
                continue
            axis_match = self.axis_word(cur)
            if axis_match is not None:
                while cur.word() in ("by", "of") or cur.symbol() in ("=", ":"):
                    cur.take()
                if factors[axis_match[0]] is not None:
                    cur.fail(_E.CONFLICTING_PARAMETER, f"the {'xyz'[axis_match[0]]} factor is given twice", token)
                factors[axis_match[0]] = self.factor(cur, f"the {'xyz'[axis_match[0]]} factor")
                continue
            if cur.number_ahead():
                if uniform is not None:
                    cur.fail(_E.CONFLICTING_PARAMETER, "the factor is given twice", token)
                uniform = self.factor(cur, "the scale factor")
                continue
            cur.fail(_E.UNSUPPORTED_INSTRUCTION, "a scale is 'by 2', 'by 150%' or 'by x 2, y 1, z 0.5'", token)
        if uniform is not None and any(f is not None for f in factors):
            cur.fail(_E.CONFLICTING_PARAMETER, "give one factor for all axes or factors per axis, not both", cur.tokens[0], cur.tokens[-1])
        if uniform is None and all(f is None for f in factors):
            cur.fail(_E.MISSING_PARAMETER, "give a factor, for example 'scale it by 2'", cur.tokens[0], cur.tokens[-1])
        chosen = [uniform] * 3 if uniform is not None else [f if f is not None else (1.0, "1 (unchanged)") for f in factors]
        values = tuple(InterpretedValue(name=f"factor_{'xyz'[k]}", value=f[0], given=f[1]) for k, f in enumerate(chosen) if f is not None)
        fx, fy, fz = (f[0] for f in chosen if f is not None)
        self.transformed(
            cur, name, InstructionAction.SCALE,
            lambda node_id, source: ScaleNode(id=node_id, input=source, factor_x=fx, factor_y=fy, factor_z=fz),
            values,
        )  # fmt: skip

    # placement ----------------------------------------------------------------------------------------

    def is_placement(self, cur: _Cursor) -> bool:
        """Whether a ``place`` statement positions an object rather than creating one.

        ``place a ...``, ``place 10 mm ...`` and a statement with no relationship word (outside its name)
        create, as before placement existed. ``put`` and ``position`` always place.
        """
        if cur.word() != "place":
            return True
        following = cur.word(1)
        if following in _ARTICLES or following == "another" or cur.number_ahead(1) or cur.peek(1) is None:
            return False
        state = self.state
        if following in ("it", "the") or following in state.live or following in state.consumed or following in state.failed:
            return True  # an object, never a shape word: shape words are reserved, and a creation takes no "the"
        names = {k + 1 for k, t in enumerate(cur.tokens) if t.kind == WORD and t.text in ("named", "called")}
        return any(t.kind == WORD and t.text in _RELATION_WORDS and k not in names for k, t in enumerate(cur.tokens))

    def placement_axes(self, cur: _Cursor) -> list[tuple[str, Token]] | None:
        """``along x``, ``on the x and y axes``, ``in z``: the axes, consuming them; None if none follow."""
        start = cur.i
        if cur.word() not in ("along", "on", "in"):
            return None
        cur.take()
        if cur.word() == "the":
            cur.take()
        found: list[tuple[str, Token]] = []
        while True:
            token = cur.peek()
            match = self.axis_word(cur)
            if match is None or token is None:
                break
            found.append(("xyz"[match[0]], token))
            if cur.word() == "axes":
                cur.take()
            if cur.word() == "and" or cur.symbol() == ",":
                if self.axis_ahead(cur, 1):
                    cur.take()
                    continue
            break
        if not found:
            cur.i = start
            return None
        seen = [axis for axis, _ in found]
        if len(set(seen)) != len(seen):
            cur.fail(_E.CONFLICTING_PARAMETER, "an axis is named twice", found[0][1], found[-1][1])
        return found

    def axis_ahead(self, cur: _Cursor, offset: int) -> bool:
        word = cur.word(offset)
        if word == "the":
            word = cur.word(offset + 1)
        return word is not None and word in AXES

    def placement_reference(self, cur: _Cursor, subject: str, current: tuple[str, Token] | None, what: str) -> tuple[str, Token]:
        token = cur.peek()
        if token is None:
            cur.fail(_E.MISSING_PARAMETER, f"name the object after '{what}'", cur.tokens[-1])
        name = self.reference(cur)
        if name == subject:
            cur.fail(_E.CONFLICTING_PARAMETER, f"'{name}' cannot be placed relative to itself", token, cur.tokens[cur.i - 1])
        if current is not None and current[0] != name:
            cur.fail(_E.CONFLICTING_PARAMETER, f"a statement places against one object; '{current[0]}' and '{name}' are two (use a second statement)", token, cur.tokens[cur.i - 1])
        return name, token

    def emit_placement(self, cur: _Cursor, subject: str, reference: str, rules: dict[str, tuple[PlacementMode, _Length | None]]) -> None:
        unit = self.state.document_unit
        placements: list[AxisPlacement] = []
        values: list[InterpretedValue] = []
        for axis in ("x", "y", "z"):
            if axis not in rules:
                continue
            mode, length = rules[axis]
            distance = 0.0
            if length is not None:
                distance = self.to_document(cur, length, f"the {axis} distance") + 0.0
                values.append(InterpretedValue(name=f"gap_{axis}", value=distance, unit=unit, given=length.given))
            placements.append(AxisPlacement(axis=axis, mode=mode, distance=distance))
        reference_node = self.state.live[reference].node
        rules_tuple = tuple(placements)
        self.transformed(
            cur, subject, InstructionAction.PLACE,
            lambda node_id, source: PlaceNode(id=node_id, input=source, reference=reference_node, axes=rules_tuple),
            tuple(values), reference=reference, placement=rules_tuple,
        )  # fmt: skip

    def centred_rules(self, cur: _Cursor, rules: dict[str, tuple[PlacementMode, _Length | None]], axes: list[tuple[str, Token]] | None,
                      default: tuple[str, ...], token: Token) -> None:  # fmt: skip
        if axes is None:
            chosen = [a for a in default if a not in rules]
            if not chosen:
                cur.fail(_E.CONFLICTING_PARAMETER, "every axis is already set; there is nothing left to centre", token)
        else:
            chosen = [a for a, _ in axes]
            for axis, axis_token in axes:
                if axis in rules:
                    cur.fail(_E.CONFLICTING_PARAMETER, f"the {axis} position is given twice", axis_token)
        for axis in chosen:
            rules[axis] = (PlacementMode.CENTER, None)

    def unsupported_relationship(self, cur: _Cursor, token: Token) -> NoReturn:
        supported = "right of, left of, in front of, behind, above, below, on top of, under, centered"
        if token.kind == WORD:
            cur.fail(_E.UNSUPPORTED_RELATIONSHIP, f"'{token.text}' is not a supported relationship; supported: {supported}", token)
        cur.fail(_E.UNSUPPORTED_INSTRUCTION, f"expected a relationship: {supported}", token)

    def place(self, cur: _Cursor) -> None:
        if cur.word() in _ARTICLES or cur.word() == "another":
            cur.fail(_E.UNSUPPORTED_INSTRUCTION, "create the object first, then place it: 'a 10 mm cube named c. place c on top of base'")
        subject = self.reference(cur)
        rules: dict[str, tuple[PlacementMode, _Length | None]] = {}
        contact: set[str] = set()
        reference: tuple[str, Token] | None = None
        pending: tuple[_Length, Token] | None = None
        gap: tuple[_Length, Token] | None = None
        centred: tuple[Token, list[tuple[str, Token]] | None] | None = None
        while not cur.done():
            token = cur.peek()
            assert token is not None
            word = cur.word()
            if word == "and" or cur.symbol() == ",":
                cur.take()
                continue
            if cur.number_ahead():
                if pending is not None:
                    cur.fail(_E.CONFLICTING_PARAMETER, "two distances for one relationship", token)
                pending = (self.length(cur, positive=False, what="the distance"), token)
                continue
            match = cur.match_words(RELATIONSHIPS)
            if match is not None:
                (axis, mode, touching), first, last = match
                phrase = self.text[first.start : last.end]
                if axis in rules:
                    cur.fail(_E.CONFLICTING_PARAMETER, f"the {axis} position is given twice", first, last)
                if touching and pending is not None:
                    cur.fail(_E.CONFLICTING_PARAMETER, f"'{phrase}' means touching and takes no distance; use 'above' or 'below' with a gap", pending[1], last)
                reference = self.placement_reference(cur, subject, reference, phrase)
                rules[axis] = (mode, pending[0] if pending is not None else None)
                if touching:
                    contact.add(axis)
                pending = None
                continue
            if word in _CENTERED:
                if centred is not None:
                    cur.fail(_E.CONFLICTING_PARAMETER, "'centered' is given twice", token)
                cur.take()
                centred = (token, self.placement_axes(cur))
                continue
            if word == "with":
                if gap is not None:
                    cur.fail(_E.CONFLICTING_PARAMETER, "the gap is given twice", token)
                gap = (self.gap_phrase(cur), token)
                continue
            self.unsupported_relationship(cur, token)
        if pending is not None:
            cur.fail(_E.MISSING_PARAMETER, "a distance must come before a relationship, for example '5 mm to the right of base'", pending[1])
        if reference is None:
            cur.fail(_E.MISSING_PARAMETER, "say where to place it, for example 'on top of base' or '5 mm to the right of base'", cur.tokens[0], cur.tokens[-1])
        if gap is not None:
            free = [a for a in rules if a not in contact]
            if not free:
                cur.fail(_E.CONFLICTING_PARAMETER, "a touching relationship takes no gap; use 'above' or 'below' with a gap", gap[1])
            if len(free) > 1:
                cur.fail(_E.CONFLICTING_PARAMETER, "with two relationships, put each distance before its relationship", gap[1])
            mode, given = rules[free[0]]
            if given is not None:
                cur.fail(_E.CONFLICTING_PARAMETER, "the distance is given twice", gap[1])
            rules[free[0]] = (mode, gap[0])
        for axis, (_, length) in rules.items():
            if length is not None and length.value < 0:
                cur.fail(_E.INVALID_DIMENSION, f"the {axis} gap must not be negative; overlapping placements are not supported", cur.tokens[0], cur.tokens[-1])
        if centred is not None:
            self.centred_rules(cur, rules, centred[1], ("x", "y", "z"), centred[0])
        self.emit_placement(cur, subject, reference[0], rules)

    def gap_phrase(self, cur: _Cursor) -> _Length:
        """``with a gap of 10 mm``, ``with a 10 mm gap``, ``with gap 10 mm``: the gap."""
        with_token = cur.take()
        if cur.word() in ("a", "an"):
            cur.take()
        if cur.word() == "gap":
            cur.take()
            while cur.word() in ("of", "is") or cur.symbol() in ("=", ":"):
                cur.take()
            return self.length(cur, positive=False, what="the gap")
        if cur.number_ahead():
            length = self.length(cur, positive=False, what="the gap")
            if cur.word() != "gap":
                cur.fail(_E.UNSUPPORTED_INSTRUCTION, "write the gap as 'with a gap of 10 mm' or 'with a 10 mm gap'", with_token, cur.peek())
            cur.take()
            return length
        cur.fail(_E.UNSUPPORTED_INSTRUCTION, "write the gap as 'with a gap of 10 mm' or 'with a 10 mm gap'", with_token, cur.peek())

    def center(self, cur: _Cursor) -> None:
        subject = self.reference(cur)
        preposition = cur.peek()
        if preposition is None or preposition.kind != WORD or preposition.text not in ("on", "onto", "in", "with"):
            if preposition is not None and preposition.kind == WORD and preposition.text in UNSUPPORTED_RELATIONSHIPS:
                self.unsupported_relationship(cur, preposition)
            cur.fail(_E.MISSING_PARAMETER, "write 'center <object> on <object>' (resting on top) or 'center <object> in <object>'", preposition or cur.tokens[-1])
        cur.take()
        reference, _ = self.placement_reference(cur, subject, None, preposition.text)
        axes = self.placement_axes(cur)
        if not cur.done():
            self.unsupported_relationship(cur, cur.peek())  # type: ignore[arg-type]
        rules: dict[str, tuple[PlacementMode, _Length | None]] = {}
        if preposition.text in ("on", "onto"):
            rules["z"] = (PlacementMode.AFTER, None)  # resting on top
            self.centred_rules(cur, rules, axes, ("x", "y"), preposition)
        else:
            self.centred_rules(cur, rules, axes, ("x", "y", "z"), preposition)
        self.emit_placement(cur, subject, reference, rules)

    def align(self, cur: _Cursor) -> None:
        subject = self.reference(cur)
        with_token = cur.peek()
        if cur.word() not in ("with", "to"):
            cur.fail(_E.MISSING_PARAMETER, "write 'align <object> with <object> along x' or 'align <object> with the left of <object>'", with_token or cur.tokens[-1])
        cur.take()
        rules: dict[str, tuple[PlacementMode, _Length | None]] = {}
        sides = self.side_list(cur)
        if sides is not None:
            for side, token in sides:
                axis, mode = SIDES[side]
                if axis in rules:
                    cur.fail(_E.CONFLICTING_PARAMETER, f"two sides on the {axis} axis", token)
                rules[axis] = (mode, None)
            of_token = cur.take()  # side_list checked that 'of' follows
            reference, _ = self.placement_reference(cur, subject, None, of_token.text)
            if not cur.done():
                self.unsupported_relationship(cur, cur.peek())  # type: ignore[arg-type]
            self.emit_placement(cur, subject, reference, rules)
            return
        reference, _ = self.placement_reference(cur, subject, None, "with")
        axes = self.placement_axes(cur)
        if axes is None:
            if cur.done():
                cur.fail(_E.MISSING_PARAMETER, "say which axes to align, for example 'along x' or 'along x and y'", cur.tokens[0], cur.tokens[-1])
            self.unsupported_relationship(cur, cur.peek())  # type: ignore[arg-type]
        if not cur.done():
            self.unsupported_relationship(cur, cur.peek())  # type: ignore[arg-type]
        assert with_token is not None
        self.centred_rules(cur, rules, axes, (), with_token)
        self.emit_placement(cur, subject, reference, rules)

    def side_list(self, cur: _Cursor) -> list[tuple[str, Token]] | None:
        """``the left side and the bottom of``: the sides, consuming them up to ``of``; None if this is not a side list."""
        j = 0
        found: list[tuple[str, Token]] = []
        while True:
            if cur.word(j) == "the":
                j += 1
            word, token = cur.word(j), cur.peek(j)
            if word is None or word not in SIDES or token is None:
                return None
            found.append((word, token))
            j += 1
            if cur.word(j) in _SIDE_NOUNS:
                j += 1
            if cur.word(j) == "and" or cur.symbol(j) == ",":
                j += 1
                continue
            break
        if cur.word(j) != "of":
            return None
        cur.i += j
        return found

    # Booleans ---------------------------------------------------------------------------------------

    def operand_list(self, cur: _Cursor, stop: frozenset[str]) -> list[str]:
        names: list[str] = []
        while not cur.done() and cur.word() not in stop:
            if cur.word() in ("and", "with") or cur.symbol() == ",":
                cur.take()
                continue
            names.append(self.reference(cur))
        return names

    def result_name(self, cur: _Cursor) -> str | None:
        if cur.done():
            return None
        token = cur.take()
        if token.kind != WORD or token.text not in ("named", "called", "into", "as"):
            cur.fail(_E.UNSUPPORTED_INSTRUCTION, "end a Boolean with 'named <name>' or nothing", token)
        if cur.word() == "the":
            cur.take()
        if cur.done():
            cur.fail(_E.INVALID_NAME, "give a name", token)
        name = self.new_name(cur, cur.take())
        if not cur.done():
            cur.fail(_E.UNSUPPORTED_INSTRUCTION, "nothing may follow the name", cur.peek())
        return name

    def boolean(self, cur: _Cursor, operation: BooleanOperation, action: InstructionAction, operands: list[str], name: str | None) -> None:
        if len(operands) < 2:
            cur.fail(_E.MISSING_PARAMETER, "a Boolean needs at least two objects", cur.tokens[0], cur.tokens[-1])
        if len(set(operands)) != len(operands):
            cur.fail(_E.CONFLICTING_PARAMETER, "an object is used twice in one Boolean", cur.tokens[0], cur.tokens[-1])
        keep = operands[0]
        result = name or keep
        target = self.state.live[keep]
        target.steps += 1
        node_id = f"{result}.{action.value}{target.steps}" if name is None else result
        node = BooleanNode(id=node_id, operation=operation, inputs=tuple(self.state.live[o].node for o in operands))
        self.state.nodes.append(node)
        for consumed in operands[1:] if name is None else operands:
            self.state.live.pop(consumed)
            self.state.consumed.add(consumed)
            self.state.order.remove(consumed)
        if name is None:
            target.node = node_id
        else:
            self.state.used_names.add(name)
            self.state.live[name] = _Object(name, target.shape, node_id)
            self.state.order.append(name)
        self.state.last, self.state.last_failed = result, False
        self.record(cur, action=action, object=result, operands=tuple(operands), node_id=node_id)

    def subtract(self, cur: _Cursor) -> None:
        tools = self.operand_list(cur, frozenset({"from"}))
        if cur.word() != "from":
            cur.fail(_E.MISSING_PARAMETER, "say what to subtract from: 'subtract the pin from the base'", cur.tokens[0], cur.tokens[-1])
        cur.take()
        target = self.reference(cur)
        self.boolean(cur, BooleanOperation.DIFFERENCE, InstructionAction.SUBTRACT, [target, *tools], self.result_name(cur))

    def combine(self, cur: _Cursor, operation: BooleanOperation, action: InstructionAction) -> None:
        operands = self.operand_list(cur, frozenset({"named", "called", "into", "as"}))
        self.boolean(cur, operation, action, operands, self.result_name(cur))


# -- entry point -----------------------------------------------------------------------------------


def parse_instructions(
    text: str, *, default_unit: LengthUnit | str | None = None, limits: InstructionLimits | None = None
) -> InstructionParseResult:
    """Interpret ``text`` as geometry instructions. See the module documentation.

    Args:
        text: The instructions.
        default_unit: The unit of values written without one, and of the document. None: values need a unit
            (or a unit statement), and the document uses the first unit the text uses.
        limits: Bounds of the parse. Default ``InstructionLimits()``.

    Returns:
        An ``InstructionParseResult``. Problems are reported in it, never raised.

    Raises:
        TypeError: If an argument has the wrong type (a programming error).
        ValueError: If ``default_unit`` is not a length unit.
    """
    if not isinstance(text, str):
        raise TypeError(f"text must be a str, not {type(text).__name__}")
    limits = InstructionLimits() if limits is None else limits
    if not isinstance(limits, InstructionLimits):
        raise TypeError(f"limits must be an InstructionLimits, not {type(limits).__name__}")
    unit = None if default_unit is None else LengthUnit(default_unit)
    if len(text) > limits.max_characters:
        return InstructionParseResult(
            diagnostics=(make_diagnostic(_E.LIMIT_EXCEEDED, detail=f"{len(text)} characters, more than {limits.max_characters}"),)
        )
    if not text.strip():
        return InstructionParseResult(diagnostics=(make_diagnostic(_E.EMPTY_INPUT),))
    statements = split_statements(tokenize(text))
    if len(statements) > limits.max_statements:
        return InstructionParseResult(
            diagnostics=(make_diagnostic(_E.LIMIT_EXCEEDED, detail=f"{len(statements)} statements, more than {limits.max_statements}"),)
        )
    state = _State(default_unit=unit, document_unit=unit, limits=limits)
    parser = _Parser(text, state)
    diagnostics: list[InstructionDiagnostic] = []
    for statement in statements:
        try:
            parser.statement(statement)
        except _Reject as rejected:
            diagnostics.append(rejected.diagnostic)
            state.last_failed = True
        except _Skip:
            state.last_failed = True
    interpreted = tuple(parser.interpreted)
    if not diagnostics and not state.order:
        diagnostics.append(make_diagnostic(_E.NO_GEOMETRY, detail="create at least one object, for example 'a 20 mm cube'"))
    if diagnostics:
        return InstructionParseResult(unit=state.document_unit, statements=interpreted, diagnostics=tuple(diagnostics))
    assert state.document_unit is not None
    outputs = [OutputSelection(name=name, node=state.live[name].node, representation=GeometryRepresentation.SOLID) for name in state.order]
    document = GeometryDocument.create(nodes=tuple(state.nodes), outputs=tuple(outputs), unit=state.document_unit)
    compiled = compile_geometry(document)
    if not compiled.succeeded:
        return InstructionParseResult(
            unit=state.document_unit,
            statements=interpreted,
            diagnostics=(make_diagnostic(_E.INVALID_SPECIFICATION, detail=", ".join(sorted({d.code.value for d in compiled.errors}))),),
            compiler_diagnostics=compiled.diagnostics,
        )
    return InstructionParseResult(
        unit=state.document_unit, statements=interpreted, document=document, compiler_diagnostics=compiled.diagnostics
    )
