"""``BLOCKS``: the building blocks a part is made of, with their fields, as data for people and tools.

The list is derived from the block models in ``shapein3d.parts._design`` (names, required fields, defaults and
descriptions), so it cannot disagree with what ``load_design`` accepts.
"""

from typing import Literal

from pydantic import Field
from pydantic_core import PydanticUndefined

from shapein3d.contracts import ContractModel
from shapein3d.parts._design import BLOCK_MODELS, AnyBlock, block_tag

_VALUES = {
    "size": "[l, w, h] mm",
    "at": "[x, y, z] mm",
    "yaw": "degrees",
    "diameter": "mm",
    "height": "mm",
    "outer": "mm",
    "inner": "mm",
    "wall": "mm",
    "from": "[x, y] mm",
    "to": "[x, y] mm",
    "width": "mm",
    "z": "mm",
    "hole": "mm",
    "depth": "mm",
    "length": "mm",
    "axis": '"z", "x" or "y"',
    "repeat": '{"count": n, "step": [dx, dy, dz]} or {"count": n, "around": [cx, cy]}',
}


class BlockField(ContractModel):
    """One field of a block."""

    name: str = Field(description="The field's name in the design file.")
    value: str = Field(description="What it holds, for example '[x, y, z] mm'.")
    required: bool = Field(description="Whether the design must give it.")
    default: str | None = Field(default=None, description="The value used when it is left out, as JSON text. None if required or empty.")
    description: str = Field(description="What it means, in one line.")


class BlockInfo(ContractModel):
    """One building block: its name, whether it adds or removes material, and its fields."""

    name: str = Field(description="The block's name, the value of 'block' in the design file.")
    kind: Literal["join", "cut"] = Field(description="join adds material; cut removes it.")
    description: str = Field(description="What it makes, in one line.")
    fields: tuple[BlockField, ...] = Field(description="Its fields, in the order the design file lists them.")


def _default_text(value: object) -> str | None:
    if value is None or value is PydanticUndefined:
        return None
    return f'"{value}"' if isinstance(value, str) else f"{value:g}" if isinstance(value, float) else str(value)


def _info(model: type[AnyBlock]) -> BlockInfo:
    fields: list[BlockField] = []
    for name, field in model.model_fields.items():
        if name == "block":
            continue
        shown = field.alias or name
        fields.append(
            BlockField(
                name=shown,
                value=_VALUES[shown],
                required=field.is_required(),
                default=None if field.is_required() else _default_text(field.default),
                description=field.description or "",
            )
        )
    # The model declares repeat first (it is shared); the catalogue lists it last, after the block's own fields.
    fields.sort(key=lambda item: item.name == "repeat")
    summary = (model.__doc__ or "").strip().splitlines()[0]
    return BlockInfo(name=block_tag(model), kind=model.kind, description=summary.partition(": ")[2], fields=tuple(fields))


BLOCKS: tuple[BlockInfo, ...] = tuple(_info(model) for model in BLOCK_MODELS)
"""Every building block, joins first (box, cylinder, tube, shell, arm, standoff), then cuts (hole, slot, cutout).

Each part of a design is the union of its join blocks minus the union of its cut blocks. Any block may also have
``repeat``. Round blocks are 64-sided polygons drawn around the circle, so a hole is never smaller than asked."""
