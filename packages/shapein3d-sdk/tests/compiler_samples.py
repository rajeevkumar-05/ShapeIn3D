"""Deterministic geometry documents for the compiler tests."""

from uuid import UUID

from shapein3d.compiler import (
    BooleanNode,
    BoxNode,
    CylinderNode,
    GeometryDocument,
    GeometryRefNode,
    OutputSelection,
    RotateNode,
    ScaleNode,
    SourceAnnotation,
    SphereNode,
    TranslateNode,
)
from shapein3d.contracts import GeometryRef, Vector3D

PINNED = GeometryRef(asset_id=UUID(int=1), revision_id=UUID(int=2))


def V(x: float, y: float, z: float) -> Vector3D:
    return Vector3D(x=x, y=y, z=z)


def box(node_id: str = "box", x: float = 10.0, y: float = 20.0, z: float = 30.0) -> BoxNode:
    return BoxNode(id=node_id, size_x=x, size_y=y, size_z=z)


def move(node_id: str, source: str, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> TranslateNode:
    return TranslateNode(id=node_id, input=source, offset=V(x, y, z))


def document(nodes, outputs, **fields) -> GeometryDocument:  # type: ignore[no-untyped-def]
    return GeometryDocument.create(nodes=nodes, outputs=[o if isinstance(o, OutputSelection) else OutputSelection(name=o[0], node=o[1]) for o in outputs], **fields)


def bracket() -> GeometryDocument:
    """A plate moved onto the floor with a tilted bore cut out of it."""
    return document(
        [
            BoxNode(id="plate", size_x=60, size_y=40, size_z=8, annotation=SourceAnnotation(label="base plate")),
            move("plate_on_floor", "plate", z=4),
            CylinderNode(id="bore", radius=5, height=20),
            RotateNode(id="bore_tilted", input="bore", axis=V(1, 0, 0), angle=0.25),
            BooleanNode(id="bracket", operation="difference", inputs=("plate_on_floor", "bore_tilted")),
        ],
        [OutputSelection(name="part", node="bracket", representation="solid")],
        name="bracket",
    )


def branching() -> GeometryDocument:
    """One box used by two branches, two outputs, and a shared union."""
    return document(
        [
            box("core"),
            move("left", "core", x=-50),
            move("right", "core", x=50),
            SphereNode(id="ball", radius=8),
            BooleanNode(id="pair", operation="union", inputs=("left", "right")),
            BooleanNode(id="cut", operation="intersection", inputs=("pair", "ball")),
            ScaleNode(id="big", input="pair", factor_x=2, factor_y=2, factor_z=2),
        ],
        [("cut", "cut"), ("big", "big")],
    )


def chain(length: int, prefix: str = "n") -> GeometryDocument:
    """A box followed by ``length - 1`` translations, each consuming the previous node."""
    nodes = [box(f"{prefix}0")] + [move(f"{prefix}{i}", f"{prefix}{i - 1}", x=1) for i in range(1, length)]
    return document(nodes, [("out", f"{prefix}{length - 1}")])


def mesh_ref(node_id: str = "scan", unit: str = "mm", pinned: bool = True) -> GeometryRefNode:
    geometry = PINNED if pinned else GeometryRef(asset_id=UUID(int=1))
    return GeometryRefNode(id=node_id, geometry=geometry, representation="mesh", unit=unit)  # type: ignore[arg-type]
