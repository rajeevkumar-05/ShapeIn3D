"""The meshes and expected objects behind the integrity golden fixtures (``fixtures/integrity_v1``).

Shared by ``test_geometry_integrity_fixtures`` and by the one-off script that wrote the files.
"""

from geometry_samples import cube, mesh, translated
from shapein3d.geometry import (
    ReadinessProfile,
    SelfIntersectionAnalysis,
    TolerancePolicy,
    analyze_integrity,
    analyze_self_intersections,
    check_operation_readiness,
)
from pydantic import BaseModel


def _open_cube():  # type: ignore[no-untyped-def]
    return mesh(cube().vertices, cube().faces[:-2])


def _two_cubes():  # type: ignore[no-untyped-def]
    a, b = cube(), translated(cube(), 0.5, 0.5, 0.5)
    return mesh(
        [v.to_tuple() for v in a.vertices] + [v.to_tuple() for v in b.vertices],
        [f.indices for f in a.faces] + [tuple(i + 8 for i in f.indices) for f in b.faces],
    )


def _piercing_triangles():  # type: ignore[no-untyped-def]
    return mesh([(0, 0, 0), (2, 0, 0), (0, 2, 0), (0.5, 0.5, -1), (0.5, 0.5, 1), (1.5, 0.5, 0)], [(0, 1, 2), (3, 4, 5)])


CASES: dict[str, tuple[type[BaseModel], BaseModel]] = {
    "integrity_report_cube.json": (type(analyze_integrity(cube())), analyze_integrity(cube())),
    "integrity_report_open_cube.json": (type(analyze_integrity(_open_cube())), analyze_integrity(_open_cube())),
    "integrity_report_two_cubes_with_tolerance.json": (
        type(analyze_integrity(_two_cubes(), tolerance=TolerancePolicy(thin_triangle_ratio=0.1, coincident_vertex_ratio=0.01))),
        analyze_integrity(_two_cubes(), tolerance=TolerancePolicy(thin_triangle_ratio=0.1, coincident_vertex_ratio=0.01)),
    ),
    "readiness_open_cube_boolean_operand.json": (
        type(check_operation_readiness(_open_cube(), ReadinessProfile.MESH_BOOLEAN_OPERAND)),
        check_operation_readiness(_open_cube(), ReadinessProfile.MESH_BOOLEAN_OPERAND),
    ),
    "self_intersection_piercing_triangles.json": (SelfIntersectionAnalysis, analyze_self_intersections(_piercing_triangles())),
}
