"""``placement_translation``: the translation a ``place`` node applies, from two bounding boxes.

The rules are those of ``shapein3d.compiler.PlacementMode``. With the moved object's bounds ``[s0, s1]``
and the reference's ``[r0, r1]`` on one axis and the rule's distance ``d``:

- ``after``: ``r1 + d - s0``; ``before``: ``r0 - d - s1``;
- ``center``: ``(r0 + r1) / 2 + d - (s0 + s1) / 2``;
- ``min``: ``r0 + d - s0``; ``max``: ``r1 + d - s1``.

Each component is computed exactly with ``fractions.Fraction`` and rounded once to a float, so it is the
same on every platform for the same bounds. Axes without a rule get 0.
"""

from fractions import Fraction

from shapein3d.compiler import PlaceNode, PlacementMode
from shapein3d.contracts import BoundingBox3D, Vector3D


def placement_translation(node: PlaceNode, subject: BoundingBox3D, reference: BoundingBox3D) -> Vector3D:
    """The translation that moves bounds ``subject`` into the relation ``node`` describes with ``reference``.

    Raises:
        TypeError: If ``node`` is not a ``PlaceNode``.
        ValueError: If the bounds have different units, or a component is too large for a float.
    """
    if not isinstance(node, PlaceNode):
        raise TypeError(f"node must be a PlaceNode, not {type(node).__name__}")
    if subject.unit != reference.unit:
        raise ValueError("the bounds must have the same unit")
    offset = {"x": 0.0, "y": 0.0, "z": 0.0}
    for rule in node.axes:
        s0, s1 = Fraction(getattr(subject.min_corner, rule.axis)), Fraction(getattr(subject.max_corner, rule.axis))
        r0, r1 = Fraction(getattr(reference.min_corner, rule.axis)), Fraction(getattr(reference.max_corner, rule.axis))
        d = Fraction(rule.distance)
        if rule.mode is PlacementMode.AFTER:
            exact = r1 + d - s0
        elif rule.mode is PlacementMode.BEFORE:
            exact = r0 - d - s1
        elif rule.mode is PlacementMode.CENTER:
            exact = (r0 + r1) / 2 + d - (s0 + s1) / 2
        elif rule.mode is PlacementMode.MIN:
            exact = r0 + d - s0
        else:
            exact = r1 + d - s1
        try:
            offset[rule.axis] = float(exact) + 0.0
        except OverflowError:
            raise ValueError(f"the {rule.axis} translation is too large") from None
    return Vector3D(x=offset["x"], y=offset["y"], z=offset["z"])
