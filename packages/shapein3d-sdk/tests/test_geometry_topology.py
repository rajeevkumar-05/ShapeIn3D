"""Tests for analyze_topology: connectivity is described, never judged or repaired."""

import json
import random
import unittest

from pydantic import ValidationError

from geometry_samples import cube, icosphere, mesh, signed_volume, tetrahedron, translated
from shapein3d.geometry import Mesh3D, MeshIssueCode, MeshTopology, analyze_topology, validate_mesh


def counts(t: MeshTopology) -> tuple[int, int, int, int, int, int]:
    return (
        t.face_count,
        t.edge_count,
        t.boundary_edge_count,
        t.non_manifold_edge_count,
        t.inconsistent_edge_count,
        t.component_count,
    )


def merge(a: Mesh3D, b: Mesh3D) -> Mesh3D:
    offset = a.vertex_count
    faces = list(a.faces) + [type(f)(v0=f.v0 + offset, v1=f.v1 + offset, v2=f.v2 + offset) for f in b.faces]
    return Mesh3D(vertices=a.vertices + b.vertices, faces=tuple(faces), unit=a.unit, coordinate_convention=a.coordinate_convention)


class ClosedMeshTests(unittest.TestCase):
    def test_tetrahedron(self) -> None:
        t = analyze_topology(tetrahedron())
        self.assertEqual(counts(t), (4, 6, 0, 0, 0, 1))
        self.assertTrue(t.is_closed and t.is_edge_manifold and t.is_watertight and t.is_consistently_oriented)

    def test_cube(self) -> None:
        t = analyze_topology(cube())
        self.assertEqual(counts(t), (12, 18, 0, 0, 0, 1))
        self.assertTrue(t.is_watertight)

    def test_spheres_satisfy_eulers_formula(self) -> None:
        for level in range(4):
            m = icosphere(level)
            t = analyze_topology(m)
            with self.subTest(level=level):
                self.assertEqual(m.vertex_count - t.edge_count + t.face_count, 2)  # V - E + F = 2 for a sphere
                self.assertEqual(t.edge_count * 2, t.face_count * 3)  # every edge has two faces
                self.assertTrue(t.is_watertight and t.is_consistently_oriented)
                self.assertEqual(t.component_count, 1)
                self.assertGreater(signed_volume(m), 0)

    def test_an_inside_out_mesh_is_still_closed_and_consistent(self) -> None:
        m = tetrahedron()
        inside_out = Mesh3D(vertices=m.vertices, faces=tuple(f.flipped() for f in m.faces), unit="mm", coordinate_convention=m.coordinate_convention)
        t = analyze_topology(inside_out)
        self.assertTrue(t.is_watertight and t.is_consistently_oriented)
        self.assertLess(signed_volume(inside_out), 0)  # topology cannot tell; the signed volume does


class OpenMeshTests(unittest.TestCase):
    def test_a_single_triangle_has_three_boundary_edges(self) -> None:
        t = analyze_topology(mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)]))
        self.assertEqual(counts(t), (1, 3, 3, 0, 0, 1))
        self.assertFalse(t.is_closed)
        self.assertFalse(t.is_watertight)
        self.assertTrue(t.is_edge_manifold)

    def test_a_square_of_two_triangles(self) -> None:
        t = analyze_topology(mesh([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [(0, 1, 2), (0, 2, 3)]))
        self.assertEqual(counts(t), (2, 5, 4, 0, 0, 1))

    def test_a_tetrahedron_with_a_missing_face_has_a_hole(self) -> None:
        m = tetrahedron()
        open_ = Mesh3D(vertices=m.vertices, faces=m.faces[:3], unit="mm", coordinate_convention=m.coordinate_convention)
        t = analyze_topology(open_)
        self.assertEqual(counts(t), (3, 6, 3, 0, 0, 1))
        self.assertFalse(t.is_watertight)

    def test_every_missing_face_of_a_cube_adds_boundary_edges(self) -> None:
        m = cube()
        for dropped in range(12):
            faces = tuple(f for i, f in enumerate(m.faces) if i != dropped)
            t = analyze_topology(Mesh3D(vertices=m.vertices, faces=faces, unit="mm", coordinate_convention=m.coordinate_convention))
            with self.subTest(dropped=dropped):
                self.assertEqual(t.boundary_edge_count, 3)
                self.assertFalse(t.is_closed)

    def test_open_meshes_are_valid_meshes(self) -> None:
        open_ = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])
        self.assertTrue(validate_mesh(open_).ok)

    def test_an_unwelded_triangle_soup_has_only_boundary_edges(self) -> None:
        # The same tetrahedron with every face given its own three vertices: closed in space, open by index.
        m = tetrahedron()
        soup_vertices = [m.vertices[i] for f in m.faces for i in f.indices]
        soup = mesh(soup_vertices, [(3 * k, 3 * k + 1, 3 * k + 2) for k in range(4)])
        t = analyze_topology(soup)
        self.assertEqual(counts(t), (4, 12, 12, 0, 0, 4))
        self.assertFalse(t.is_closed)


class NonManifoldTests(unittest.TestCase):
    BOOK_VERTICES = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)]

    def test_three_faces_on_one_edge(self) -> None:
        t = analyze_topology(mesh(self.BOOK_VERTICES, [(0, 1, 2), (0, 1, 3), (0, 1, 4)]))
        self.assertEqual(t.non_manifold_edge_count, 1)
        self.assertEqual(t.boundary_edge_count, 6)
        self.assertFalse(t.is_edge_manifold)
        self.assertFalse(t.is_watertight)

    def test_an_edge_with_four_faces_counts_once(self) -> None:
        verts = self.BOOK_VERTICES + [(0, 0, -1)]
        t = analyze_topology(mesh(verts, [(0, 1, 2), (0, 1, 3), (0, 1, 4), (0, 1, 5)]))
        self.assertEqual(t.non_manifold_edge_count, 1)

    def test_a_duplicated_face_makes_its_edges_non_manifold(self) -> None:
        m = tetrahedron()
        duplicated = Mesh3D(vertices=m.vertices, faces=m.faces + (m.faces[0],), unit="mm", coordinate_convention=m.coordinate_convention)
        t = analyze_topology(duplicated)
        self.assertEqual(t.non_manifold_edge_count, 3)
        self.assertFalse(t.is_watertight)
        self.assertTrue(validate_mesh(duplicated).has(MeshIssueCode.DUPLICATE_FACE))

    def test_two_closed_meshes_sharing_an_edge_make_that_edge_non_manifold(self) -> None:
        # Tetrahedron A and a second tetrahedron B built on A's edge (0, 1); B's vertices 2 and 3 are new (4 and 5).
        a = tetrahedron()
        b_faces = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]
        remap = {0: 0, 1: 1, 2: 4, 3: 5}
        faces = list(a.faces) + [type(a.faces[0])(v0=remap[x], v1=remap[y], v2=remap[z]) for x, y, z in b_faces]
        vertices = a.vertices + (a.vertices[0].__class__(x=0, y=-1, z=0), a.vertices[0].__class__(x=0, y=0, z=-1))
        welded = Mesh3D(vertices=vertices, faces=tuple(faces), unit="mm", coordinate_convention="shapein3d_rh_z_up_v1")
        t = analyze_topology(welded)
        self.assertEqual(t.non_manifold_edge_count, 1)  # edge (0, 1) is used by four faces
        self.assertFalse(t.is_watertight)
        self.assertEqual(t.component_count, 1)
        self.assertEqual(t.boundary_edge_count, 0)


class OrientationTests(unittest.TestCase):
    def test_a_flipped_face_is_reported_on_its_three_edges(self) -> None:
        m = tetrahedron()
        faces = (m.faces[0].flipped(),) + m.faces[1:]
        t = analyze_topology(Mesh3D(vertices=m.vertices, faces=faces, unit="mm", coordinate_convention=m.coordinate_convention))
        self.assertEqual(t.inconsistent_edge_count, 3)
        self.assertFalse(t.is_consistently_oriented)
        self.assertTrue(t.is_watertight)  # edge counts alone do not know about winding

    def test_flipping_every_face_keeps_the_mesh_consistent(self) -> None:
        for m in (tetrahedron(), cube(), icosphere(1)):
            flipped = Mesh3D(vertices=m.vertices, faces=tuple(f.flipped() for f in m.faces), unit="mm", coordinate_convention=m.coordinate_convention)
            self.assertTrue(analyze_topology(flipped).is_consistently_oriented)

    def test_random_single_flips_each_break_consistency(self) -> None:
        rng = random.Random(1)
        m = icosphere(1)
        for _ in range(20):
            k = rng.randrange(m.face_count)
            faces = tuple(f.flipped() if i == k else f for i, f in enumerate(m.faces))
            t = analyze_topology(Mesh3D(vertices=m.vertices, faces=faces, unit="mm", coordinate_convention=m.coordinate_convention))
            self.assertEqual(t.inconsistent_edge_count, 3)
            self.assertTrue(t.is_watertight)

    def test_rotating_the_indices_of_a_face_does_not_change_its_winding(self) -> None:
        m = cube()
        faces = tuple(type(f)(v0=f.v1, v1=f.v2, v2=f.v0) for f in m.faces)
        rotated = Mesh3D(vertices=m.vertices, faces=faces, unit="mm", coordinate_convention=m.coordinate_convention)
        t = analyze_topology(rotated)
        self.assertTrue(t.is_consistently_oriented and t.is_watertight)
        self.assertAlmostEqual(signed_volume(rotated), signed_volume(m), places=12)


class ComponentTests(unittest.TestCase):
    def test_no_faces_means_no_components(self) -> None:
        for m in (mesh([]), mesh([(0, 0, 0), (1, 1, 1)])):
            t = analyze_topology(m)
            self.assertEqual(counts(t), (0, 0, 0, 0, 0, 0))
            self.assertFalse(t.is_closed)
            self.assertFalse(t.is_watertight)
            self.assertTrue(t.is_edge_manifold and t.is_consistently_oriented)

    def test_two_separate_solids_are_two_components(self) -> None:
        a = tetrahedron()
        both = merge(a, translated(a, 10, 0, 0))
        t = analyze_topology(both)
        self.assertEqual(t.component_count, 2)
        self.assertTrue(t.is_watertight)
        self.assertEqual(t.face_count, 8)

    def test_many_separate_pieces(self) -> None:
        m = tetrahedron()
        for k in range(1, 6):
            m = merge(m, translated(tetrahedron(), 5 * k, 0, 0))
        self.assertEqual(analyze_topology(m).component_count, 6)

    def test_unused_vertices_are_not_components(self) -> None:
        m = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (7, 7, 7), (8, 8, 8)], [(0, 1, 2)])
        self.assertEqual(analyze_topology(m).component_count, 1)

    def test_faces_touching_only_at_a_vertex_are_one_component_and_the_pinch_is_not_reported(self) -> None:
        # Two triangles that share vertex 0 only. This is a documented limit: vertex pinches are not detected.
        m = mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)], [(0, 1, 2), (0, 3, 4)])
        t = analyze_topology(m)
        self.assertEqual(t.component_count, 1)
        self.assertEqual(t.non_manifold_edge_count, 0)

    def test_components_of_chained_faces(self) -> None:
        verts = [(float(i), float(j), 0.0) for i in range(4) for j in range(2)]
        faces = [(0, 2, 1), (1, 2, 3), (4, 6, 5), (5, 6, 7)]  # two strips with no shared vertex
        self.assertEqual(analyze_topology(mesh(verts, faces)).component_count, 2)
        joined = faces + [(2, 4, 3)]
        self.assertEqual(analyze_topology(mesh(verts, joined)).component_count, 1)

    def test_union_find_handles_a_long_chain(self) -> None:
        n = 400
        verts = [(float(i), float(i % 2), 0.0) for i in range(n + 2)]
        faces = [(i, i + 1, i + 2) for i in range(n)]
        t = analyze_topology(mesh(verts, faces))
        self.assertEqual(t.component_count, 1)
        self.assertEqual(t.edge_count, 2 * n + 1)
        self.assertEqual(t.boundary_edge_count, n + 2)  # all but the n - 1 interior edges


class ResultTests(unittest.TestCase):
    def test_the_mesh_is_not_changed(self) -> None:
        m = icosphere(1)
        before = m.model_dump_json()
        analyze_topology(m)
        self.assertEqual(m.model_dump_json(), before)

    def test_results_are_immutable_and_serialize_without_derived_properties(self) -> None:
        t = analyze_topology(tetrahedron())
        with self.assertRaises(ValidationError):
            t.face_count = 0  # type: ignore[misc]
        self.assertEqual(
            json.loads(t.model_dump_json()),
            {"face_count": 4, "edge_count": 6, "boundary_edge_count": 0, "non_manifold_edge_count": 0, "inconsistent_edge_count": 0, "component_count": 1},
        )
        self.assertEqual(MeshTopology.model_validate_json(t.model_dump_json()), t)

    def test_negative_counts_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            MeshTopology(face_count=-1, edge_count=0, boundary_edge_count=0, non_manifold_edge_count=0, inconsistent_edge_count=0, component_count=0)

    def test_the_input_must_be_a_mesh(self) -> None:
        for bad in (None, "x", {"vertices": []}):
            with self.assertRaises(TypeError):
                analyze_topology(bad)  # type: ignore[arg-type]

    def test_counts_are_consistent_for_random_triangle_sets(self) -> None:
        rng = random.Random(2)
        for _ in range(100):
            n = rng.randint(3, 12)
            faces = list({tuple(rng.sample(range(n), 3)) for _ in range(rng.randint(1, 25))})
            verts = [(float(i), float(i * i % 7), 0.0) for i in range(n)]
            t = analyze_topology(mesh(verts, faces))
            usage: dict[frozenset[int], int] = {}
            for f in faces:
                for a, b in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
                    usage[frozenset((a, b))] = usage.get(frozenset((a, b)), 0) + 1
            self.assertEqual(t.edge_count, len(usage))
            self.assertEqual(t.boundary_edge_count, sum(1 for c in usage.values() if c == 1))
            self.assertEqual(t.non_manifold_edge_count, sum(1 for c in usage.values() if c >= 3))
            self.assertEqual(sum(usage.values()), 3 * len(faces))


if __name__ == "__main__":
    unittest.main()
