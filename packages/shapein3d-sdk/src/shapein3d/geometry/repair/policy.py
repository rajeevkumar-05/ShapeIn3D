"""Repair safety classes and refusal reasons: the policy vocabulary of mesh repair.

Every ``MeshRepairAction`` has a ``RepairSafety``:

``conservative``
    The action changes no coordinate and removes no surface, and the SDK kernel refuses it when
    its safety condition does not hold. ``remove_unreferenced_vertices`` and
    ``remove_duplicate_faces`` drop only data that no surface depends on. ``merge_coincident_vertices``
    joins vertices that are at exactly the same position, and is refused if that would create a
    non-manifold edge or vertex or collapse a face. ``fix_winding`` flips the faces of a surface
    that disagree with the orientation covering the larger area, and is refused when the two
    orientations cover equal areas.
``authorization_required``
    The action rests on an assumption about the intended geometry, so the caller must name it
    knowingly: removing zero-area faces (can open the surface), removing reversed duplicates
    (which winding was intended), tolerance welding (which gaps are errors), splitting non-manifold
    vertices (that touching parts are separate), orienting outward (that each closed surface
    bounds a solid, nested ones alternating) and filling holes (that a boundary is a defect and
    what the missing surface looked like).

Both classes are requested the same way, by listing the action in ``MeshRepairRequest.actions``;
nothing is ever applied that is not listed. The class is information for the caller and for
``assess_mesh_repair``, which lists the conservative actions that would change the mesh.

``RepairRefusal`` is why the SDK kernel refused a requested action. Each reason has a fixed error
code (``REFUSAL_CODES``) and a fixed hint (``REFUSAL_HINTS``), neither of which contains request data.
"""

from enum import StrEnum
from types import MappingProxyType

from shapein3d.geometry.errors import GeometryKernelErrorCode
from shapein3d.geometry.operations import MeshRepairAction


class RepairSafety(StrEnum):
    """Whether an action rests on an assumption about the intended geometry. The values are stable identifiers."""

    CONSERVATIVE = "conservative"
    AUTHORIZATION_REQUIRED = "authorization_required"


_A = MeshRepairAction
ACTION_SAFETY = MappingProxyType(
    {
        _A.REMOVE_UNREFERENCED_VERTICES: RepairSafety.CONSERVATIVE,
        _A.REMOVE_DUPLICATE_FACES: RepairSafety.CONSERVATIVE,
        _A.MERGE_COINCIDENT_VERTICES: RepairSafety.CONSERVATIVE,
        _A.FIX_WINDING: RepairSafety.CONSERVATIVE,
        _A.REMOVE_DEGENERATE_FACES: RepairSafety.AUTHORIZATION_REQUIRED,
        _A.REMOVE_REVERSED_DUPLICATE_FACES: RepairSafety.AUTHORIZATION_REQUIRED,
        _A.MERGE_NEAR_COINCIDENT_VERTICES: RepairSafety.AUTHORIZATION_REQUIRED,
        _A.SPLIT_NON_MANIFOLD_VERTICES: RepairSafety.AUTHORIZATION_REQUIRED,
        _A.ORIENT_OUTWARD: RepairSafety.AUTHORIZATION_REQUIRED,
        _A.FILL_HOLES: RepairSafety.AUTHORIZATION_REQUIRED,
    }
)
"""The safety class of every action."""

CONSERVATIVE_ACTIONS = tuple(action for action in MeshRepairAction if ACTION_SAFETY[action] is RepairSafety.CONSERVATIVE)
"""The conservative actions, in the order of ``MeshRepairAction``."""


class RepairRefusal(StrEnum):
    """Why the SDK repair kernel refused a requested action. The values are stable identifiers."""

    WELD_COLLAPSES_FACE = "weld_collapses_face"
    WELD_NEEDS_DEGENERATE_REMOVAL = "weld_needs_degenerate_removal"
    WELD_CHAIN = "weld_chain"
    WELD_CREATES_NON_MANIFOLD = "weld_creates_non_manifold"
    WELD_DISTORTS_FACE = "weld_distorts_face"
    WINDING_TIE = "winding_tie"
    NON_ORIENTABLE = "non_orientable"
    ORIENTATION_NEEDS_CONSISTENT_WINDING = "orientation_needs_consistent_winding"
    ZERO_VOLUME = "zero_volume"
    NESTING_UNRESOLVED = "nesting_unresolved"
    HOLE_NOT_SIMPLE = "hole_not_simple"
    HOLE_NOT_TRIANGULABLE = "hole_not_triangulable"
    HOLE_CONFLICTS = "hole_conflicts"
    HOLE_ENCLOSES_NO_VOLUME = "hole_encloses_no_volume"
    NUMERIC_RANGE = "numeric_range"
    WORK_BUDGET = "work_budget"
    INPUT_TOO_LARGE = "input_too_large"


_R = RepairRefusal
_C = GeometryKernelErrorCode
REFUSAL_CODES = MappingProxyType(
    {
        _R.WELD_COLLAPSES_FACE: _C.AMBIGUOUS_OPERATION,
        _R.WELD_NEEDS_DEGENERATE_REMOVAL: _C.AMBIGUOUS_OPERATION,
        _R.WELD_CHAIN: _C.AMBIGUOUS_OPERATION,
        _R.WELD_CREATES_NON_MANIFOLD: _C.AMBIGUOUS_OPERATION,
        _R.WELD_DISTORTS_FACE: _C.AMBIGUOUS_OPERATION,
        _R.WINDING_TIE: _C.AMBIGUOUS_OPERATION,
        _R.NON_ORIENTABLE: _C.UNSUPPORTED_OPERATION,
        _R.ORIENTATION_NEEDS_CONSISTENT_WINDING: _C.AMBIGUOUS_OPERATION,
        _R.ZERO_VOLUME: _C.AMBIGUOUS_OPERATION,
        _R.NESTING_UNRESOLVED: _C.AMBIGUOUS_OPERATION,
        _R.HOLE_NOT_SIMPLE: _C.AMBIGUOUS_OPERATION,
        _R.HOLE_NOT_TRIANGULABLE: _C.AMBIGUOUS_OPERATION,
        _R.HOLE_CONFLICTS: _C.AMBIGUOUS_OPERATION,
        _R.HOLE_ENCLOSES_NO_VOLUME: _C.AMBIGUOUS_OPERATION,
        _R.NUMERIC_RANGE: _C.INVALID_GEOMETRY_INPUT,
        _R.WORK_BUDGET: _C.RESOURCE_LIMIT_EXCEEDED,
        _R.INPUT_TOO_LARGE: _C.RESOURCE_LIMIT_EXCEEDED,
    }
)
"""The error code raised for each refusal."""

REFUSAL_HINTS = MappingProxyType(
    {
        _R.WELD_COLLAPSES_FACE: "Welding would collapse a face of positive area, which a weld never does.",
        _R.WELD_NEEDS_DEGENERATE_REMOVAL: "Welding would collapse a face of zero area; also authorize remove_degenerate_faces.",
        _R.WELD_CHAIN: "Vertices within the tolerance form a chain wider than the tolerance, so the weld is not well defined.",
        _R.WELD_CREATES_NON_MANIFOLD: "Welding would join surfaces at a non-manifold edge or vertex.",
        _R.WELD_DISTORTS_FACE: "Welding would flip a face or reduce it to zero area.",
        _R.WINDING_TIE: "Two orientations of a surface cover equal areas, so the intended winding cannot be chosen.",
        _R.NON_ORIENTABLE: "A surface is non-orientable, so it has no consistent winding.",
        _R.ORIENTATION_NEEDS_CONSISTENT_WINDING: "A closed surface is not consistently wound; also authorize fix_winding.",
        _R.ZERO_VOLUME: "A closed surface encloses no volume, so it has no outward direction.",
        _R.NESTING_UNRESOLVED: "Closed surfaces touch or cross each other, so their nesting cannot be established.",
        _R.HOLE_NOT_SIMPLE: "A boundary loop passes through a vertex more than once or is not consistently wound.",
        _R.HOLE_NOT_TRIANGULABLE: "A boundary loop does not project to a simple polygon, so it cannot be filled without assumptions.",
        _R.HOLE_CONFLICTS: "Filling a boundary loop would repeat an existing edge or face.",
        _R.HOLE_ENCLOSES_NO_VOLUME: "Filling would close a surface that encloses no volume.",
        _R.NUMERIC_RANGE: "The coordinates are too extreme for the tolerance to be applied.",
        _R.WORK_BUDGET: "A repair step reached its work budget.",
        _R.INPUT_TOO_LARGE: "The mesh is larger than the repair kernel's limits.",
    }
)
"""The fixed hint for each refusal. None contains request data."""
