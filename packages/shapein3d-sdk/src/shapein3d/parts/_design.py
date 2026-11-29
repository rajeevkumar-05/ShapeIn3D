"""The design file: its Pydantic models, ``load_design`` and the translation of validation errors into problems.

All lengths are millimetres and every number is a strict JSON number (``10`` or ``10.5``, never ``"10"`` or
``true``). See the package documentation for the format and the position convention.
"""

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal, Self, get_args

from pydantic import ConfigDict, Field, StringConstraints, ValidationError, model_validator
from pydantic_core import ErrorDetails, PydanticCustomError

from shapein3d.contracts import ContractModel
from shapein3d.parts._problems import DesignError, Problem, ProblemCode

MAX_MM = 10_000.0
"""The largest length or coordinate a design may use, in mm (10 m)."""
MAX_DESIGN_BYTES = 1_000_000
"""The largest design file ``load_design`` reads, in bytes."""
MAX_REPEAT = 100
"""The most copies one ``repeat`` may make."""
MAX_FEATURES = 200
"""The most blocks one part may list."""
MAX_PARTS = 50
"""The most parts one design may have."""
MAX_COMPONENTS = 200
"""The most components one design may have."""

_P = ProblemCode
Length = Annotated[float, Field(strict=True, gt=0, le=MAX_MM)]
Coordinate = Annotated[float, Field(strict=True, ge=-MAX_MM, le=MAX_MM)]
Degrees = Annotated[float, Field(strict=True, ge=-360, le=360)]
Point3 = tuple[Coordinate, Coordinate, Coordinate]
Point2 = tuple[Coordinate, Coordinate]
Size3 = tuple[Length, Length, Length]
Name = Annotated[str, StringConstraints(strict=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")]
Text = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=500)]


def _mm(value: float) -> str:
    return f"{value:g} mm"


def _size_error(field: str, text: str) -> PydanticCustomError:
    """A size relation that leaves no material, reported at ``field`` (braces are not allowed in ``text``)."""
    return PydanticCustomError(_P.NON_POSITIVE_SIZE.value, text, {"field": field})


class Repeat(ContractModel):
    """Copies of a block: ``count`` copies ``step`` apart, or spread evenly over 360 degrees ``around`` a centre."""

    count: int = Field(strict=True, ge=1, le=MAX_REPEAT, description="How many copies, the block itself included.")
    step: Point3 | None = Field(default=None, description="[dx, dy, dz] in mm from one copy to the next.")
    around: Point2 | None = Field(
        default=None, description="[cx, cy] in mm: copies turn about the vertical axis through this point, each turned too."
    )

    @model_validator(mode="after")
    def _one_pattern(self) -> Self:
        if (self.step is None) == (self.around is None):
            raise PydanticCustomError(_P.INVALID_VALUE.value, 'a repeat needs exactly one of "step" or "around"')
        return self


class _Block(ContractModel):
    kind: ClassVar[Literal["join", "cut"]]
    repeat: Repeat | None = Field(
        default=None, description="Optional copies: count and step [dx, dy, dz], or count and around [cx, cy]."
    )


class BoxBlock(_Block):
    """Join: a solid box."""

    kind: ClassVar[Literal["join", "cut"]] = "join"
    block: Literal["box"]
    size: Size3 = Field(description="[length along x, width along y, height] in mm, before the yaw turn.")
    at: Point3 = Field(description="[x, y, z] in mm: the centre of the bottom face.")
    yaw: Degrees = Field(default=0.0, description="Degrees it turns about the vertical axis through at.")


class CylinderBlock(_Block):
    """Join: a solid vertical cylinder."""

    kind: ClassVar[Literal["join", "cut"]] = "join"
    block: Literal["cylinder"]
    diameter: Length = Field(description="Diameter in mm.")
    height: Length = Field(description="Height in mm.")
    at: Point3 = Field(description="[x, y, z] in mm: the centre of the bottom face.")


class TubeBlock(_Block):
    """Join: a vertical tube, open at both ends."""

    kind: ClassVar[Literal["join", "cut"]] = "join"
    block: Literal["tube"]
    outer: Length = Field(description="Outer diameter in mm.")
    inner: Length = Field(description="Inner diameter in mm, smaller than outer.")
    height: Length = Field(description="Height in mm.")
    at: Point3 = Field(description="[x, y, z] in mm: the centre of the bottom face.")

    @model_validator(mode="after")
    def _has_a_wall(self) -> Self:
        if not self.inner < self.outer:
            raise _size_error("inner", f"inner ({_mm(self.inner)}) must be smaller than outer ({_mm(self.outer)}) so the tube has a wall")
        return self


class ShellBlock(_Block):
    """Join: an open-top box with a floor and walls of thickness wall."""

    kind: ClassVar[Literal["join", "cut"]] = "join"
    block: Literal["shell"]
    size: Size3 = Field(description="Outside [length along x, width along y, height] in mm, before the yaw turn.")
    wall: Length = Field(description="Thickness of the floor and of every wall, in mm.")
    at: Point3 = Field(description="[x, y, z] in mm: the centre of the bottom face.")
    yaw: Degrees = Field(default=0.0, description="Degrees it turns about the vertical axis through at.")

    @model_validator(mode="after")
    def _has_a_pocket(self) -> Self:
        length, width, height = self.size
        if not (2 * self.wall < length and 2 * self.wall < width and self.wall < height):
            raise _size_error(
                "wall",
                f"a wall of {_mm(self.wall)} leaves no room inside a shell of {length:g} x {width:g} x {height:g} mm",
            )
        return self


class ArmBlock(_Block):
    """Join: a straight bar from one point to another, with square ends."""

    kind: ClassVar[Literal["join", "cut"]] = "join"
    block: Literal["arm"]
    from_: Point2 = Field(alias="from", description="[x, y] in mm: the centre of one end.")
    to: Point2 = Field(description="[x, y] in mm: the centre of the other end.")
    width: Length = Field(description="Width in mm, across the bar.")
    height: Length = Field(description="Height in mm.")
    z: Coordinate = Field(default=0.0, description="The height of the bottom face, in mm.")

    @model_validator(mode="after")
    def _has_a_length(self) -> Self:
        if self.from_ == self.to:
            raise _size_error("to", "from and to are the same point, so the arm has no length")
        return self


class StandoffBlock(_Block):
    """Join: a vertical post with a screw hole through its full height."""

    kind: ClassVar[Literal["join", "cut"]] = "join"
    block: Literal["standoff"]
    outer: Length = Field(description="Outer diameter of the post, in mm.")
    hole: Length = Field(description="Diameter of the screw hole, in mm, smaller than outer.")
    height: Length = Field(description="Height in mm.")
    at: Point3 = Field(description="[x, y, z] in mm: the centre of the bottom face.")

    @model_validator(mode="after")
    def _has_a_wall(self) -> Self:
        if not self.hole < self.outer:
            raise _size_error("hole", f"hole ({_mm(self.hole)}) must be smaller than outer ({_mm(self.outer)}) so the post has a wall")
        return self


class HoleBlock(_Block):
    """Cut: a round hole, vertical or horizontal."""

    kind: ClassVar[Literal["join", "cut"]] = "cut"
    block: Literal["hole"]
    diameter: Length = Field(description="Diameter in mm; the hole is never smaller.")
    depth: Length = Field(description="Depth in mm, from the start face.")
    at: Point3 = Field(description="[x, y, z] in mm: the centre of the start face (the bottom face for a vertical hole).")
    axis: Literal["z", "x", "y"] = Field(
        default="z", description="z: upward from at; x or y: horizontal, toward +x or +y from at."
    )


class SlotBlock(_Block):
    """Cut: a vertical rounded slot (a stadium shape)."""

    kind: ClassVar[Literal["join", "cut"]] = "cut"
    block: Literal["slot"]
    length: Length = Field(description="Overall length in mm, round ends included, along x before the yaw turn.")
    width: Length = Field(description="Width in mm (the diameter of the round ends), smaller than length.")
    depth: Length = Field(description="Depth in mm, upward from at.")
    at: Point3 = Field(description="[x, y, z] in mm: the centre of the bottom face.")
    yaw: Degrees = Field(default=0.0, description="Degrees it turns about the vertical axis through at.")

    @model_validator(mode="after")
    def _is_longer_than_wide(self) -> Self:
        if not self.width < self.length:
            raise _size_error(
                "length", f"length ({_mm(self.length)}) must be more than width ({_mm(self.width)}); use a hole for a round one"
            )
        return self


class CutoutBlock(_Block):
    """Cut: a box-shaped opening or pocket."""

    kind: ClassVar[Literal["join", "cut"]] = "cut"
    block: Literal["cutout"]
    size: Size3 = Field(description="[length along x, width along y, height] in mm, before the yaw turn.")
    at: Point3 = Field(description="[x, y, z] in mm: the centre of the bottom face.")
    yaw: Degrees = Field(default=0.0, description="Degrees it turns about the vertical axis through at.")


AnyBlock = BoxBlock | CylinderBlock | TubeBlock | ShellBlock | ArmBlock | StandoffBlock | HoleBlock | SlotBlock | CutoutBlock
Block = Annotated[AnyBlock, Field(discriminator="block")]
BLOCK_MODELS: tuple[type[AnyBlock], ...] = (
    BoxBlock, CylinderBlock, TubeBlock, ShellBlock, ArmBlock, StandoffBlock, HoleBlock, SlotBlock, CutoutBlock,
)  # fmt: skip


def block_tag(model: type[AnyBlock]) -> str:
    """The ``block`` value of a block model, for example ``"box"``."""
    (tag,) = get_args(model.model_fields["block"].annotation)
    return str(tag)


BLOCK_TAGS: tuple[str, ...] = tuple(block_tag(model) for model in BLOCK_MODELS)


class Part(ContractModel):
    """One printed part: the union of its join blocks minus the union of its cut blocks."""

    name: Name = Field(description="A unique name: letters, digits, '_' and '-', at most 64 characters.")
    features: tuple[Block, ...] = Field(max_length=MAX_FEATURES, description="The blocks, in order.")


class _Component(ContractModel):
    name: Name = Field(description="A unique name: letters, digits, '_' and '-', at most 64 characters.")
    at: Point3 = Field(description="[x, y, z] in mm: the centre of the bottom face.")
    yaw: Degrees = Field(default=0.0, description="Degrees it turns about the vertical axis through at.")
    source: Text = Field(description="Where its size comes from, for example a catalogue file or a measurement.")


class BoxComponent(_Component):
    """A held item modelled as a box."""

    shape: Literal["box"]
    size: Size3 = Field(description="[length, width, height] in mm, before the yaw turn.")


class CylinderComponent(_Component):
    """A held item modelled as a vertical cylinder."""

    shape: Literal["cylinder"]
    diameter: Length = Field(description="Diameter in mm.")
    height: Length = Field(description="Height in mm.")


AnyComponent = BoxComponent | CylinderComponent
Component = Annotated[AnyComponent, Field(discriminator="shape")]
SHAPE_TAGS = ("box", "cylinder")


class Printer(ContractModel):
    """The printer a design is meant for."""

    bed: Size3 = Field(description="Build volume [x, y, z] in mm.")
    nozzle: Length = Field(description="Nozzle diameter in mm.")


class Join(ContractModel):
    """How two or more parts are fastened together. Read and kept; not used to build parts."""

    parts: tuple[Name, ...] = Field(min_length=2, description="The names of the parts it joins.")
    by: Name = Field(description="How, for example 'screws'.")
    screws: int | None = Field(default=None, strict=True, ge=1, le=100, description="How many screws, when by is 'screws'.")


class Rule(ContractModel):
    """A rule a later check applies, with its own values, for example a strength rule. Read and kept; not used to build parts."""

    model_config = ConfigDict(extra="allow")

    rule: Name = Field(description="The rule's name, for example 'strength'.")


class Design(ContractModel):
    """A design: the components it holds, the parts to print and, optionally, the printer, joins and rules."""

    name: Name = Field(description="The design's name: letters, digits, '_' and '-'.")
    printer: Printer | None = Field(default=None, description="Optional: the printer it is meant for.")
    components: tuple[Component, ...] = Field(
        default=(), max_length=MAX_COMPONENTS, description="The real items it holds, built for checking only."
    )
    parts: tuple[Part, ...] = Field(min_length=1, max_length=MAX_PARTS, description="The parts to print.")
    joins: tuple[Join, ...] = Field(default=(), description="Optional: how parts are fastened together.")
    rules: tuple[Rule, ...] = Field(default=(), description="Optional: rules for later checks.")


# -- loading ----------------------------------------------------------------------------------------------------


def load_design(source: Mapping[str, Any] | str | os.PathLike[str]) -> Design:
    """Read and validate a design.

    Args:
        source: The design as a mapping (for example parsed JSON), or the path of a ``design.json`` file, or the
            path of a folder that holds one.

    Returns:
        The validated ``Design``.

    Raises:
        DesignError: With every problem found: the file cannot be read or is not one JSON object, a block or
            shape is unknown, a size is missing or not positive, a value is invalid, or names clash.
        TypeError: If ``source`` is neither a mapping nor a path.
    """
    if isinstance(source, (str, os.PathLike)):
        data: object = _read(Path(source))
    elif isinstance(source, Mapping):
        data = dict(source)
    else:
        raise TypeError(f"source must be a mapping or a path, not {type(source).__name__}")
    try:
        design = Design.model_validate(data)
    except ValidationError as error:
        raise DesignError(tuple(_problem(item) for item in _first_causes(error.errors(include_url=False)))) from None
    problems = cross_check(design)
    if problems:
        raise DesignError(problems)
    return design


def cross_check(design: Design) -> tuple[Problem, ...]:
    """Problems that involve more than one value: repeated part or component names, joins naming unknown parts."""
    problems: list[Problem] = []
    for kind, names in (("parts", [p.name for p in design.parts]), ("components", [c.name for c in design.components])):
        first: dict[str, int] = {}
        for index, name in enumerate(names):
            if name in first:
                problems.append(
                    Problem(
                        code=_P.DUPLICATE_NAME,
                        path=f"{kind}[{index}].name",
                        text=f'the name "{name}" is already used by {kind}[{first[name]}]',
                    )
                )
            else:
                first[name] = index
    known = {part.name for part in design.parts}
    for index, join in enumerate(design.joins):
        for position, name in enumerate(join.parts):
            if name not in known:
                problems.append(
                    Problem(code=_P.UNKNOWN_PART, path=f"joins[{index}].parts[{position}]", text=f'the design has no part named "{name}"')
                )
    return tuple(problems)


def _read(path: Path) -> object:
    if path.is_dir():
        path = path / "design.json"
    try:
        with path.open("rb") as file:
            raw = file.read(MAX_DESIGN_BYTES + 1)
    except OSError as error:
        raise _file_error(_P.UNREADABLE_FILE, f"cannot read {path}: {error.strerror or error}") from None
    if len(raw) > MAX_DESIGN_BYTES:
        raise _file_error(_P.UNREADABLE_FILE, f"{path.name} is larger than {MAX_DESIGN_BYTES} bytes")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _file_error(_P.INVALID_JSON, f"{path.name} is not UTF-8 text") from None
    try:
        data = json.loads(text, object_pairs_hook=_no_repeated_keys, parse_constant=_no_constants)
    except json.JSONDecodeError as error:
        raise _file_error(_P.INVALID_JSON, f"{path.name}, line {error.lineno}, column {error.colno}: {error.msg}") from None
    except (ValueError, RecursionError) as error:
        raise _file_error(_P.INVALID_JSON, f"{path.name}: {error}") from None
    if not isinstance(data, dict):
        raise _file_error(_P.INVALID_JSON, f"{path.name} must hold one JSON object, not a {type(data).__name__}")
    return data


def _file_error(code: ProblemCode, text: str) -> DesignError:
    return DesignError((Problem(code=code, path="", text=text),))


def _no_repeated_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'the key "{key}" appears twice in one object')
        result[key] = value
    return result


def _no_constants(name: str) -> object:
    raise ValueError(f"{name} is not a number a design may use")


# -- validation errors as problems -----------------------------------------------------------------------------

_SIZE_FIELDS = frozenset({"size", "diameter", "height", "outer", "inner", "wall", "width", "length", "depth", "hole", "bed", "nozzle"})
_TAGGED = {"features": frozenset(BLOCK_TAGS), "components": frozenset(SHAPE_TAGS)}
_CUSTOM = frozenset(code.value for code in ProblemCode)


def _clean(loc: tuple[int | str, ...]) -> tuple[int | str, ...]:
    """The location without the union tags Pydantic inserts after a feature or component index."""
    kept: list[int | str] = []
    for position, item in enumerate(loc):
        if (
            position >= 2
            and isinstance(item, str)
            and isinstance(loc[position - 1], int)
            and item in _TAGGED.get(str(loc[position - 2]), frozenset())
        ):
            continue
        kept.append(item)
    return tuple(kept)


def path_text(loc: tuple[int | str, ...]) -> str:
    """``("parts", 0, "features", 2, "diameter")`` as ``"parts[0].features[2].diameter"``."""
    text = ""
    for item in loc:
        text += f"[{item}]" if isinstance(item, int) else (f".{item}" if text else item)
    return text


def _field_name(loc: tuple[int | str, ...]) -> str:
    """The last named field with any element index after it, for example ``size[1]``; ``design`` for the root."""
    for position in range(len(loc) - 1, -1, -1):
        if isinstance(loc[position], str):
            return path_text(loc[position:])
    return "design"


def _last_field(loc: tuple[int | str, ...]) -> str | None:
    return next((item for item in reversed(loc) if isinstance(item, str)), None)


def _shown(value: object) -> str:
    text = repr(value)
    return text if len(text) <= 60 else text[:57] + "..."


def _first_causes(errors: list[ErrorDetails]) -> list[ErrorDetails]:
    """The errors without a list's 'too short' that only follows from errors in its own items."""
    locations = [tuple(error["loc"]) for error in errors]
    return [
        error
        for error, loc in zip(errors, locations, strict=True)
        if not (error["type"] == "too_short" and any(other[: len(loc)] == loc and len(other) > len(loc) for other in locations))
    ]


def _problem(error: ErrorDetails) -> Problem:
    loc = _clean(tuple(error["loc"]))
    kind, ctx = error["type"], error.get("ctx") or {}
    name, last = _field_name(loc), _last_field(loc)
    if kind in _CUSTOM:
        field = ctx.get("field")
        where = (*loc, field) if isinstance(field, str) else loc
        return Problem(code=ProblemCode(kind), path=path_text(where), text=error["msg"])
    if kind in ("union_tag_invalid", "union_tag_not_found"):
        shape = ctx.get("discriminator") == "'shape'"
        what, choices = ("shape", "box or cylinder") if shape else ("block", ", ".join(BLOCK_TAGS))
        code = _P.UNKNOWN_SHAPE if shape else _P.UNKNOWN_BLOCK
        if kind == "union_tag_invalid":
            text = f'"{ctx.get("tag")}" is not a {what}; use one of: {choices}'
        else:
            text = f'it does not say which {what} it is: add "{what}" with one of: {choices}'
        return Problem(code=code, path=path_text((*loc, what)), text=text)
    if kind == "missing":
        if loc and isinstance(loc[-1], int):
            count = 2 if last in ("from", "to", "around") else 3
            code = _P.MISSING_SIZE if last in _SIZE_FIELDS else _P.MISSING_VALUE
            return Problem(code=code, path=path_text(loc[:-1]), text=f'"{last}" needs {count} numbers')
        code = _P.MISSING_SIZE if last in _SIZE_FIELDS else _P.MISSING_VALUE
        unit = " (in mm)" if code is _P.MISSING_SIZE else ""
        return Problem(code=code, path=path_text(loc), text=f'"{name}" is missing{unit}')
    if kind == "greater_than" and ctx.get("gt") == 0:
        return Problem(
            code=_P.NON_POSITIVE_SIZE, path=path_text(loc), text=f'"{name}" must be more than 0 mm; it is {_shown(error.get("input"))}'
        )
    if kind == "extra_forbidden":
        return Problem(code=_P.INVALID_VALUE, path=path_text(loc), text=f'"{name}" is not a known field here; check the spelling')
    if kind == "too_short":
        return Problem(code=_P.INVALID_VALUE, path=path_text(loc), text=f'"{name}" needs at least {ctx.get("min_length")} item(s)')
    if kind == "too_long":
        return Problem(code=_P.INVALID_VALUE, path=path_text(loc), text=f'"{name}" may have at most {ctx.get("max_length")} item(s)')
    message = error["msg"]
    message = message[:1].lower() + message[1:]
    return Problem(code=_P.INVALID_VALUE, path=path_text(loc), text=f'"{name}": {message} (given: {_shown(error.get("input"))})')
