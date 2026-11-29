"""``RULES``: the rules ``check_design`` applies, with the design fields each one reads, as data for people and tools.

The thresholds live in ``shapein3d.parts._check`` as named constants; the descriptions here state the same values.
"""

from pydantic import Field

from shapein3d.contracts import ContractModel


class RuleField(ContractModel):
    """One design field a rule reads."""

    name: str = Field(description="Where it is in the design file, for example 'printer.bed'.")
    value: str = Field(description="What it holds, for example '[l, w, h] mm'.")
    required: bool = Field(description="Whether the rule needs it to run at all.")
    description: str = Field(description="What the rule does with it, in one line.")


class RuleInfo(ContractModel):
    """One rule of ``check_design``: its name, what it checks, when it runs and the design fields it reads."""

    name: str = Field(description="The rule's name, the value of 'rule' in a Finding.")
    description: str = Field(description="What it checks, in one line.")
    applies: str = Field(description="When it runs, for example 'always' or 'when \"printer\" is given'.")
    fields: tuple[RuleField, ...] = Field(default=(), description="The design fields it reads, if any.")


RULES: tuple[RuleInfo, ...] = (
    RuleInfo(
        name="sound_mesh",
        description="Every part is one closed solid piece without self-intersections.",
        applies="always",
    ),
    RuleInfo(
        name="fits_bed",
        description="Every part's bounding box fits the printer bed, also turned 90 degrees on the bed.",
        applies='when "printer" is given',
        fields=(RuleField(name="printer.bed", value="[l, w, h] mm", required=True, description="The build volume every part must fit."),),
    ),
    RuleInfo(
        name="flat_base",
        description="Every part has flat bottom faces at its lowest z covering at least 10% of its footprint (bounding box l x w).",
        applies="always",
    ),
    RuleInfo(
        name="overhang",
        description=(
            "No region of more than 4 mm2 faces down more steeply than 45 degrees from vertical, more than 0.2 mm above "
            "the part's lowest z; ceilings of holes and slots up to 10 mm across are allowed (they bridge)."
        ),
        applies="always",
    ),
    RuleInfo(
        name="min_wall",
        description=(
            "Every block's own thin size, and every wall a cut leaves (measured from its faces to 0.01 mm), is at least "
            "max(0.8, 2 x nozzle) mm."
        ),
        applies="always",
        fields=(
            RuleField(
                name="printer.nozzle", value="mm", required=False, description="The minimum is 2 x nozzle when that is above 0.8 mm."
            ),
        ),
    ),
    RuleInfo(
        name="hole_edge",
        description="Every hole and slot has at least 0.05 mm of material all around it, so it does not break through the side of the part.",
        applies="for each hole and slot",
    ),
    RuleInfo(
        name="no_collision",
        description="No component intersects or is inside any part; touching is fine.",
        applies='for each entry in "components"',
    ),
    RuleInfo(
        name="joins",
        description=(
            "The parts of a join touch (within 0.001 mm) and do not overlap; joined by screws, at least that many vertical "
            "holes line up across them (same x, y within 0.05 mm)."
        ),
        applies='for each entry in "joins"',
        fields=(
            RuleField(name="joins[].parts", value="[name, name, ...]", required=True, description="The parts that must touch."),
            RuleField(name="joins[].by", value='"screws" or another word', required=True, description='"screws" also checks the screw holes.'),
            RuleField(name="joins[].screws", value="count", required=False, description='How many screw holes must line up; needed with "screws".'),
        ),
    ),
    RuleInfo(
        name="strength",
        description="Every arm carries the force at its far end: 6 x force x length / (width x height^2) is at most the allowed stress.",
        applies="for each arm",
        fields=(
            RuleField(name="rules[].rule", value='"strength"', required=True, description="Names the rule."),
            RuleField(name="rules[].force", value="N", required=True, description="The load each arm carries at its far end."),
            RuleField(
                name="rules[].stress", value="MPa", required=True, description="The stress the material allows (PLA about 20 MPa with a margin)."
            ),
        ),
    ),
)
"""Every rule ``check_design`` applies, in the order its findings are reported."""
