"""Parts: read a design file and build each printed part as one closed solid mesh, from simple blocks.

``load_design`` reads and validates a design (a ``design.json`` file, its folder, or a mapping). ``build_design``
builds it and returns a ``BuildResult``: every part as one closed solid ``Mesh3D``, every component (a real item
the design holds) as a plain mesh for checking, and every ``Problem`` found. ``check_design`` builds it and runs
every rule on it. ``BLOCKS`` lists the building blocks and ``RULES`` the rules.

The design file
---------------
One JSON object; all lengths in millimetres, angles in degrees::

    {
      "name": "pen_holder",
      "printer": {"bed": [250, 210, 220], "nozzle": 0.4},                      optional
      "components": [                                                         the real items it holds
        {"name": "pen_1", "shape": "cylinder", "diameter": 10, "height": 140,
         "at": [18, 0, 3], "yaw": 0, "source": "catalogue/EV1_pen.json"}
      ],
      "parts": [{"name": "body", "features": [{"block": "shell", "size": [60, 40, 50], "wall": 2, "at": [0, 0, 0]}]}],
      "joins": [{"parts": ["body", "lid"], "by": "screws", "screws": 4}],        optional, checked by check_design
      "rules": [{"rule": "strength", "force": 50, "stress": 20}]                 optional, checked by check_design
    }

A component is a ``box`` (``size``) or a ``cylinder`` (``diameter``, ``height``), with ``at``, an optional
``yaw`` and a ``source`` that says where its size comes from.

Position convention
-------------------
``at`` is ``[x, y, z]``, the centre of a block's footprint at its bottom face. ``yaw`` (degrees, default 0)
turns the block about the vertical axis through ``at``, counterclockwise seen from above. Z is up and the bed is
``z = 0`` (the SDK frame ``shapein3d_rh_z_up_v1``).

Blocks
------
Joins add material: ``box``, ``cylinder``, ``tube``, ``shell`` (an open-top box with a floor and walls of
thickness ``wall``), ``arm`` (a straight bar from ``from`` to ``to``) and ``standoff`` (a post with a screw hole).
Cuts remove it: ``hole`` (vertical, or horizontal with ``axis`` ``x`` or ``y``, when ``at`` is the centre of its
start face and it runs toward +x or +y), ``slot`` (a rounded stadium) and ``cutout`` (a box-shaped opening).
Any block may have ``"repeat": {"count": n, "step": [dx, dy, dz]}`` or ``{"count": n, "around": [cx, cy]}``
(copies spread evenly over 360 degrees about that centre, each turned too). ``BLOCKS`` gives every field.

Building
--------
Each part is the union of its joins minus the union of its cuts, through the mesh engine. Round blocks are
64-sided polygons drawn around the circle (vertices on ``r / cos(pi / 64)``), so a hole is never smaller than
asked. A join resting on another join of the same part starts 0.001 mm lower (its top stays where asked); a cut
that ends exactly at a surface goes 0.01 mm beyond it. Components are never part of a printed part. The same
design always gives byte-identical meshes. See ``shapein3d.parts._build`` for the procedure.

Problems
--------
Expected failures are ``Problem`` values with a ``ProblemCode``, the path in the design and plain words: an
unknown block, a missing or non-positive size, a cut that touches no join, a part that ends up empty or not
closed, and the others ``ProblemCode`` lists. ``load_design`` raises ``DesignError`` with them; ``build_design``
returns them, and a part with a problem is not returned as built.

Checking
--------
``check_design(design)`` builds a design and runs every rule of ``RULES`` on it: ``sound_mesh``, ``fits_bed`` (with
a printer), ``flat_base``, ``overhang``, ``min_wall``, ``hole_edge``, ``no_collision``, ``joins`` (for each join) and
``strength`` (for each arm). It returns a ``CheckReport``: ``ok`` is True only when there is no ``Finding``. Each
finding names its rule, the parts or components involved, what is wrong in plain words and the measured and
required value with their unit. A check that cannot decide is itself a finding ("could not verify ..."), so
nothing passes silently. See ``shapein3d.parts._check`` for each rule's procedure and thresholds.

Command line
------------
``python -m shapein3d.parts blocks`` prints every block and rule with its fields, from ``BLOCKS`` and ``RULES``.
``python -m shapein3d.parts check <folder>`` checks ``<folder>/design.json`` and writes ``report.txt`` (first line
``PASSES EVERY CHECK`` or ``FAILS: <n> findings``, then one finding per line), ``part.stl`` when it passes or
``part_NOT_OK.stl`` when it was built but fails (all parts merged), and ``preview.html`` (three.js 0.160.0 from
cdn.jsdelivr.net, with the meshes in the page). Both take ``--json``. ``check`` exits with 0 when the design passes,
1 when it fails and 2, with one line on stderr, when the folder or design is missing or invalid. See
``shapein3d.parts._cli``.

The functions read only the file they are given and the command line writes only into the pack folder; neither needs
a network or an API key (only the preview page loads three.js in the browser). The optional mesh engine
(``geometry-mesh`` extra) is imported only when a part needs a Boolean. The package is built on
``shapein3d.geometry``, ``shapein3d.verification``, ``shapein3d.exporters`` (the command line's STL files) and
``shapein3d.contracts``, and changes none of them.
"""

from shapein3d.parts._blocks import BLOCKS, BlockField, BlockInfo
from shapein3d.parts._build import BuildResult, build_design
from shapein3d.parts._check import CheckReport, Finding, check_design
from shapein3d.parts._design import Design, load_design
from shapein3d.parts._problems import DesignError, Problem, ProblemCode
from shapein3d.parts._rules import RULES, RuleField, RuleInfo

__all__ = [
    "BLOCKS",
    "BlockField",
    "BlockInfo",
    "BuildResult",
    "CheckReport",
    "Design",
    "DesignError",
    "Finding",
    "Problem",
    "ProblemCode",
    "RULES",
    "RuleField",
    "RuleInfo",
    "build_design",
    "check_design",
    "load_design",
]
